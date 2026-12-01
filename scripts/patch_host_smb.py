"""Apply or undo the reviewed SMB tooling patch on an existing stopped host."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import socket
import sys
import uuid


FILES = ("scripts/host_supervisor.py", "src/host_control.py")
MARKER = ".npi-smb-tooling-patch.json"
BACKUP_PREFIX = "smb-timeout"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe_file(root, name):
    path = root.joinpath(*name.split("/"))
    if not path.resolve().is_relative_to(root):
        raise ValueError("Patch path escapes the host folder.")
    for part in (path, *path.parents):
        if part.is_relative_to(root) and (
                part.is_symlink() or getattr(part.lstat(), "st_file_attributes", 0) & 0x400):
            raise ValueError("Patch paths must not contain links or junctions.")
    if not path.is_file():
        raise ValueError(f"Missing patch target: {name}")
    return path


def replace_file(path, data):
    temporary = path.with_name(path.name + ".smb-patch-" + uuid.uuid4().hex)
    try:
        with temporary.open("xb") as stream:
            stream.write(data)
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def deployment_helpers(root):
    deployments = root / "runtime" / ".npi-supervisor" / "deployments"
    names = []
    for directory in deployments.iterdir():
        if directory.is_dir():
            if not re.fullmatch(r"[0-9a-f]{32}", directory.name):
                raise ValueError("Unexpected composed deployment directory.")
            names.append(directory.relative_to(root).as_posix() + "/src/host_control.py")
    return names


def patch_host(root, bundle, rollback=False):
    from scripts.host_supervisor import host_lock
    from scripts.release_app import local_path

    root = local_path(root)
    state_path = safe_file(root, "runtime/.npi-supervisor/state.json")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if state.get("format") != 1:
        raise ValueError("Unsupported adopted host state.")
    if state.get("currentJob") or state.get("halted"):
        raise ValueError("An unfinished/blocked update needs review before patching.")
    if Path(state["runtime"]).resolve() != root / "runtime":
        raise ValueError("Runtime is not the existing runtime in this host folder.")
    marker = root / MARKER
    if marker.exists() and not rollback:
        raise FileExistsError("Patch record exists. Do not reapply; use rollback if needed.")
    if rollback:
        record = json.loads(safe_file(root, MARKER).read_text(encoding="utf-8"))
        backup_name = record["backup"]
        if not re.fullmatch(r"host-tooling-backups/" + re.escape(BACKUP_PREFIX) + r"-[0-9a-f]{32}", backup_name):
            raise ValueError("Invalid tooling backup location.")
        backup = root.joinpath(*backup_name.split("/"))
        plan = json.loads(safe_file(root, backup_name + "/files.json").read_text(encoding="utf-8"))
        backed_up_names = set(plan)
        if "src/host_control.py" in FILES:
            original_helper = safe_file(root, backup_name + "/src/host_control.py")
            for name in deployment_helpers(root):
                if name not in plan:
                    plan[name] = dict(plan["src/host_control.py"])
        replacements = {}
        for name, hashes in plan.items():
            if name not in FILES and not ("src/host_control.py" in FILES and re.fullmatch(
                    r"runtime/\.npi-supervisor/deployments/[0-9a-f]{32}/src/host_control\.py", name)):
                raise ValueError("Invalid backup target.")
            target = safe_file(root, name)
            source = (safe_file(root, backup_name + "/" + name) if name in backed_up_names
                      else original_helper)
            if digest(target) != hashes["after"] or digest(source) != hashes["before"]:
                raise ValueError(f"Rollback hash mismatch: {name}. No files changed.")
            replacements[name] = source.read_bytes()
    else:
        spec = json.loads((bundle / "patch.json").read_text(encoding="utf-8"))
        if set(spec["files"]) != set(FILES):
            raise ValueError("Invalid tooling patch file list.")
        replacements = {}
        plan = {}
        targets = [*FILES, *(deployment_helpers(root) if "src/host_control.py" in FILES else [])]
        for name in targets:
            source_name = name if name in FILES else "src/host_control.py"
            hashes = spec["files"][source_name]
            target = safe_file(root, name)
            source = safe_file(bundle.resolve(), "payload/" + source_name)
            if digest(target) != hashes["before"] or digest(source) != hashes["after"]:
                raise ValueError(f"Patch hash mismatch: {name}. No files changed.")
            replacements[name] = source.read_bytes()
            plan[name] = hashes
        backup_name = "host-tooling-backups/" + BACKUP_PREFIX + "-" + uuid.uuid4().hex
        backup = root.joinpath(*backup_name.split("/"))

    with host_lock(root / "runtime"):
        if json.loads(state_path.read_text(encoding="utf-8")) != state:
            raise ValueError("Supervisor state changed while preparing the patch.")
        with socket.socket() as probe:
            # The host lock excludes the supervisor; the port also excludes a stray app child.
            if sys.platform == "win32":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind((state["host"], state["port"]))
        originals = {name: safe_file(root, name).read_bytes() for name in replacements}
        for name, data in originals.items():
            expected = plan[name]["after" if rollback else "before"]
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError(f"Target changed while preparing patch: {name}")
        if not rollback:
            if not backup.resolve().is_relative_to(root):
                raise ValueError("Tooling backup must remain inside the host folder.")
            backup.mkdir(parents=True, exist_ok=False)
            for name, data in originals.items():
                destination = backup.joinpath(*name.split("/"))
                destination.parent.mkdir(parents=True, exist_ok=True)
                with destination.open("xb") as stream:
                    stream.write(data)
            with (backup / "files.json").open("x", encoding="utf-8") as stream:
                json.dump(plan, stream)
        try:
            for name, data in replacements.items():
                target = safe_file(root, name)
                replace_file(target, data)
                if digest(target) != hashlib.sha256(data).hexdigest():
                    raise OSError(f"Patch write verification failed: {name}")
            if rollback:
                marker.unlink()
            else:
                replace_file(marker, json.dumps({"backup": backup_name}).encode("utf-8"))
        except Exception:
            for name, data in originals.items():
                replace_file(safe_file(root, name), data)
            raise
    return backup


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-root", required=True, type=Path)
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(args.host_root.resolve()))
    backup = patch_host(args.host_root, Path(__file__).resolve().parent, args.rollback)
    print("Tooling rollback complete." if args.rollback else "SMB tooling patch complete.")
    print("Tooling backup:", backup)
    print("Database, users, config, uploads, release ZIPs and supervisor state were not changed.")
    print("Start the existing start_host.bat, then check Updates on the web.")


if __name__ == "__main__":
    main()
