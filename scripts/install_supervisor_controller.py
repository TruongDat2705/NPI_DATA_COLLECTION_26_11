"""Install reviewed controller tooling on an existing, stopped host."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import sys
import uuid


EXISTING_FILES = ("scripts/host_supervisor.py", "src/host_control.py",
                  "src/web_update_engine.py", "src/release_packages.py")
NEW_FILES = ("scripts/host_controller.py", "src/supervisor_packages.py", "src/supervisor_state.py")
INSTALL_ORDER = NEW_FILES + ("src/host_control.py", "src/release_packages.py",
                             "src/web_update_engine.py", "scripts/host_supervisor.py")
MARKER = "runtime/.npi-supervisor/controller-bootstrap.json"
DEPLOYMENT_CONTROL = re.compile(r"runtime/\.npi-supervisor/deployments/[0-9a-f]{32}/src/host_control\.py")


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _safe_path(root, name, must_exist=True):
    path = root.joinpath(*name.split("/"))
    for candidate in (path, *path.parents):
        if not candidate.is_relative_to(root):
            break
        if candidate.exists() or candidate.is_symlink():
            if candidate.is_symlink() or getattr(candidate.lstat(), "st_file_attributes", 0) & 0x400:
                raise ValueError("Tooling paths cannot contain links or junctions.")
    if path.resolve() != path or (must_exist and not path.is_file()):
        raise ValueError(f"Missing or redirected tooling file: {name}")
    return path


def _deployment_controls(root):
    directory = root / "runtime" / ".npi-supervisor" / "deployments"
    result = []
    for item in directory.iterdir():
        if not item.is_dir() or item.is_symlink() or not re.fullmatch(r"[0-9a-f]{32}", item.name):
            raise ValueError("Invalid composed deployment directory.")
        name = f"runtime/.npi-supervisor/deployments/{item.name}/src/host_control.py"
        _safe_path(root, name)
        result.append(name)
    return result


def _replace(path, content):
    temporary = path.with_name(path.name + ".controller-" + uuid.uuid4().hex)
    try:
        with temporary.open("xb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def install(root, bundle, rollback=False):
    from scripts.host_supervisor import Supervisor, UnsafeStopError, host_lock
    from scripts.release_app import HASH_PATTERN, local_path
    from src.release_packages import check_host_pair
    from src.web_update_engine import protect_path

    root = local_path(root)
    bundle = local_path(bundle)
    state_path = _safe_path(root, "runtime/.npi-supervisor/state.json")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if (state.get("format") != 1 or state.get("currentJob") or state.get("halted")
            or Path(state.get("runtime", "")).resolve() != root / "runtime"):
        raise ValueError("Host state is not eligible for controller installation.")
    marker = _safe_path(root, MARKER, must_exist=False)
    if rollback:
        record = json.loads(_safe_path(root, MARKER).read_text(encoding="utf-8"))
        phase = record.get("phase")
        if phase not in {"installing", "installed", "rolling_back"}:
            raise ValueError("Invalid controller installation phase.")
        identifier = record.get("backupId")
        if not isinstance(identifier, str) or not re.fullmatch(r"[0-9a-f]{32}", identifier):
            raise ValueError("Invalid controller backup identity.")
        backup_name = "runtime/.npi-supervisor/backups/controller-" + identifier
        plan = json.loads(_safe_path(root, backup_name + "/plan.json").read_text(encoding="utf-8"))
    else:
        if marker.exists():
            raise FileExistsError("Controller installation record already exists.")
        patch = json.loads(_safe_path(bundle, "patch.json").read_text(encoding="utf-8"))
        if not isinstance(patch, dict) or set(patch) != {"files"}:
            raise ValueError("Invalid controller patch manifest.")
        plan = patch["files"]
        if not isinstance(plan, dict) or set(plan) != set(EXISTING_FILES + NEW_FILES):
            raise ValueError("Invalid controller patch file list.")
        identifier = uuid.uuid4().hex
        backup_name = "runtime/.npi-supervisor/backups/controller-" + identifier

    if not isinstance(plan, dict) or not set(EXISTING_FILES + NEW_FILES).issubset(plan):
        raise ValueError("Invalid controller backup plan.")
    for name, hashes in plan.items():
        if (name not in EXISTING_FILES + NEW_FILES and not DEPLOYMENT_CONTROL.fullmatch(name)
                or not isinstance(hashes, dict) or set(hashes) != {"before", "after"}
                or not isinstance(hashes["after"], str) or not HASH_PATTERN.fullmatch(hashes["after"])
                or (name in NEW_FILES and hashes["before"] is not None)
                or (name not in NEW_FILES and (not isinstance(hashes["before"], str)
                                                or not HASH_PATTERN.fullmatch(hashes["before"])) )):
            raise ValueError("Invalid controller patch entry.")
    controls = _deployment_controls(root)
    for name in controls:
        if name not in plan:
            plan[name] = dict(plan["src/host_control.py"])
    replacements = {}
    observed = {}
    for name, hashes in plan.items():
        target = _safe_path(root, name, must_exist=name not in NEW_FILES)
        current = _hash(target.read_bytes()) if target.exists() else None
        observed[name] = current
        if not rollback and name in NEW_FILES:
            if target.exists() or target.is_symlink():
                raise FileExistsError(f"New tooling file already exists: {name}")
        elif rollback and phase in {"installing", "rolling_back"} and current in (hashes["before"], hashes["after"]):
            pass
        elif current != hashes["after" if rollback else "before"]:
            raise ValueError(f"Tooling hash mismatch: {name}. No files changed.")
        if rollback:
            if name in NEW_FILES:
                replacements[name] = None
            else:
                backup_item = "src/host_control.py" if DEPLOYMENT_CONTROL.fullmatch(name) else name
                backup_file = hashlib.sha256(backup_item.encode("utf-8")).hexdigest() + ".bin"
                source = _safe_path(root, backup_name + "/" + backup_file)
                replacements[name] = source.read_bytes()
                if _hash(replacements[name]) != hashes["before"]:
                    raise ValueError("Controller backup hash mismatch.")
        else:
            source_name = "src/host_control.py" if DEPLOYMENT_CONTROL.fullmatch(name) else name
            source = _safe_path(bundle, "payload/" + source_name)
            replacements[name] = source.read_bytes()
            if _hash(replacements[name]) != hashes["after"]:
                raise ValueError("Controller payload hash mismatch.")

    with host_lock(root / "runtime"):
        if json.loads(state_path.read_text(encoding="utf-8")) != state:
            raise ValueError("Host state changed during controller preparation.")
        if not rollback:
            supervisor = Supervisor(root / "runtime")
            check_host_pair(state["active"]["uiDirectory"], state["active"]["backendDirectory"], state["schemaId"])
            supervisor._verify_deployment(state["active"])
        with socket.socket() as probe:
            if sys.platform == "win32":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind((state["host"], state["port"]))
        originals = {}
        for name, hashes in plan.items():
            target = _safe_path(root, name, must_exist=name not in NEW_FILES)
            originals[name] = target.read_bytes() if target.exists() else None
            if (None if originals[name] is None else _hash(originals[name])) != observed[name]:
                raise ValueError("Tooling changed during controller preparation.")
        if not rollback:
            backup = _safe_path(root, backup_name, must_exist=False)
            backup.mkdir(parents=True, exist_ok=False)
            protect_path(backup, directory=True)
            for name, content in originals.items():
                if content is not None and name in EXISTING_FILES:
                    target = backup / (hashlib.sha256(name.encode("utf-8")).hexdigest() + ".bin")
                    with target.open("xb") as stream:
                        stream.write(content)
                        stream.flush()
                        os.fsync(stream.fileno())
                    if _hash(target.read_bytes()) != _hash(content):
                        raise ValueError("Controller tooling backup verification failed.")
            with (backup / "plan.json").open("x", encoding="utf-8") as stream:
                json.dump(plan, stream)
                stream.flush()
                os.fsync(stream.fileno())
            _replace(marker, json.dumps({"backupId": identifier, "phase": "installing"}).encode("utf-8"))
        else:
            _replace(marker, json.dumps({"backupId": identifier, "phase": "rolling_back"}).encode("utf-8"))
        try:
            ordered_names = list(INSTALL_ORDER) + sorted(name for name in replacements if name not in INSTALL_ORDER)
            if rollback:
                ordered_names.reverse()
            for name in ordered_names:
                content = replacements[name]
                target = _safe_path(root, name, must_exist=False)
                if content is None:
                    if target.exists():
                        target.unlink()
                else:
                    _replace(target, content)
            if rollback:
                marker.unlink()
            else:
                _replace(marker, json.dumps({"backupId": identifier, "phase": "installed"}).encode("utf-8"))
        except BaseException as error:
            if not isinstance(error, Exception):
                raise UnsafeStopError("Controller installation interrupted; host lock retained for review.") from error
            try:
                for name, content in originals.items():
                    target = _safe_path(root, name, must_exist=False)
                    if content is None:
                        if target.exists():
                            target.unlink()
                    else:
                        _replace(target, content)
                if not rollback and marker.exists():
                    marker.unlink()
            except Exception as restore_error:
                raise UnsafeStopError("Controller installation recovery failed; host lock retained.") from restore_error
            raise
    return root / backup_name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-root", required=True, type=Path)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--rollback", action="store_true")
    arguments = parser.parse_args()
    sys.path.insert(0, str(arguments.host_root.resolve()))
    backup = install(arguments.host_root, arguments.bundle, rollback=arguments.rollback)
    print(f"Controller tooling {'rolled back' if arguments.rollback else 'installed'}; backup: {backup}")


if __name__ == "__main__":
    main()