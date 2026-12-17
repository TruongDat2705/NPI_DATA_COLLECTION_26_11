"""Prepare and recover a reviewed migration to shared Python."""

import argparse
from contextlib import contextmanager
import csv
import ctypes
from ctypes import wintypes
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, build_opener

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from scripts.host_supervisor import DEFAULT_SHARE, LEGACY_SHARE, UnsafeStopError, host_lock
from scripts.install_supervisor_controller import _replace
from scripts.release_app import HASH_PATTERN, MAX_BYTES, digest, local_path
from src.release_packages import (_is_link, _load_manifest, read_typed_directory, stage_typed_release,
                                  validate_pair, verify_typed_archive)
from src.supervisor_state import State
from src.web_update_engine import (STABLE_MODULES, _installed, _version_key, backup_runtime,
                                   database_schema_digest, protect_path, prune_apps)


TOOLING_FILES = ("scripts/host_supervisor.py", "src/release_packages.py", "src/web_update_engine.py")
UNCHANGED_FILES = ("scripts/host_controller.py", "scripts/release_app.py", "src/host_control.py",
                   "src/supervised_runtime.py", "src/update_maintenance.py",
                   "src/supervisor_packages.py", "src/supervisor_state.py")
BUNDLE_MODULES = ("scripts/__init__.py", "scripts/migrate_shared_python.py", "scripts/host_supervisor.py",
                  "scripts/install_supervisor_controller.py", "scripts/release_app.py", "src/__init__.py",
                  "src/host_control.py", "src/release_packages.py", "src/web_update_engine.py",
                  "src/supervisor_packages.py", "src/supervisor_state.py")
JOURNAL = "shared-python-migration.json"


@contextmanager
def _exclusive_manager_mutex(name):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    ctypes.set_last_error(0)
    handle = kernel.CreateMutexW(None, True, name)
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    if error == 183:
        kernel.CloseHandle(handle)
        raise RuntimeError("Host Manager is running; exit it before migration.")
    try:
        yield
    finally:
        kernel.ReleaseMutex(handle)
        kernel.CloseHandle(handle)


@contextmanager
def _manager_guard():
    if os.name != "nt":
        yield
        return
    result = subprocess.run(["whoami.exe", "/user", "/fo", "csv", "/nh"], capture_output=True,
                            text=True, timeout=5, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    rows = list(csv.reader(result.stdout.splitlines()))
    if len(rows) != 1 or len(rows[0]) != 2 or not re.fullmatch(r"S-1-(?:\d+-)*\d+", rows[0][1]):
        raise RuntimeError("Cannot determine current Windows user SID.")
    with _exclusive_manager_mutex(r"Local\NPIHostManager-" + rows[0][1]):
        yield


def _local_host(value):
    original = Path(value).absolute()
    root = local_path(original)
    if original != root or not root.is_dir():
        raise ValueError("Existing unredirected local host directory is required.")
    for path in (root, *root.parents):
        if _is_link(path):
            raise ValueError("Host paths cannot contain links or junctions.")
    return root


def _host_path(root, value, *, allow_missing=False):
    path = Path(value)
    if not path.is_absolute() or not path.is_relative_to(root):
        raise ValueError("Host path is outside the existing host.")
    for candidate in (path, *path.parents):
        if not candidate.is_relative_to(root):
            break
        try:
            if _is_link(candidate):
                raise ValueError("Host paths cannot contain links or junctions.")
        except FileNotFoundError:
            if not allow_missing:
                raise
    if path.resolve() != path:
        raise ValueError("Host path is redirected.")
    return path


def _verify_active(root, runtime, state, active):
    manifests = [read_typed_directory(_host_path(root, active[key]))
                 for key in ("uiDirectory", "backendDirectory")]
    validate_pair(*manifests, schema_id=state["schemaId"],
                  dependencies=manifests[0]["dependencies"], python_version=manifests[0]["python"])
    if (active["ui"], active["backend"]) != tuple(item["version"] for item in manifests):
        raise ValueError("Active release identity does not match supervisor state.")
    deployment = _host_path(root, active["deployment"])
    if (deployment.parent != runtime / ".npi-supervisor" / "deployments"
            or not re.fullmatch(r"[0-9a-f]{32}", deployment.name)):
        raise ValueError("Invalid composed deployment location.")
    expected = {}
    for manifest in manifests:
        expected.update(manifest["files"])
    for name in STABLE_MODULES:
        expected["src/" + name] = digest(_host_path(root, root / "src" / name))
    actual = set()
    for path in deployment.rglob("*"):
        if _is_link(path):
            raise ValueError("Composed deployment contains a link or junction.")
        if path.is_file():
            name = path.relative_to(deployment).as_posix()
            actual.add(name)
            if name not in expected or digest(path) != expected[name]:
                raise ValueError("Composed deployment differs from the active release.")
    if actual != set(expected):
        raise ValueError("Composed deployment is incomplete.")


def _work_paths(root, runtime):
    state_directory = runtime / ".npi-supervisor"
    cache = _host_path(root, state_directory / "cache", allow_missing=True)
    backups = _host_path(root, state_directory / "backups", allow_missing=True)
    deployments = _host_path(root, state_directory / "deployments")
    if any(path.exists() and not path.is_dir() for path in (cache, backups, deployments)):
        raise ValueError("Migration cache, backup and deployment paths must be directories.")
    return cache, backups, deployments


def preflight(host_root, package, checksum, version):
    root = _local_host(host_root)
    state_path = _host_path(root, root / "runtime" / ".npi-supervisor" / "state.json")
    if state_path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("Supervisor state exceeds size limit.")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    runtime = _host_path(root, root / "runtime")
    _work_paths(root, runtime)
    if (state.get("format") != 1 or state.get("currentJob") or state.get("halted")
            or state.get("runtime") != str(runtime)):
        raise ValueError("Host state is not eligible for migration.")
    database = _host_path(root, runtime / "data" / "npi_requests.db")
    if database_schema_digest(database) != state.get("schemaDigest"):
        raise ValueError("Database schema differs from the adopted host.")
    active = state["active"]
    _verify_active(root, runtime, state, active)
    package = local_path(package)
    if (not isinstance(checksum, str) or not HASH_PATTERN.fullmatch(checksum)
            or package.stat().st_size > MAX_BYTES or digest(package) != checksum):
        raise ValueError("App package checksum mismatch.")
    candidate = verify_typed_archive(package)
    if candidate["type"] != "app" or candidate["version"] != version:
        raise ValueError("Unexpected App package identity.")
    if any(_version_key(version) <= _version_key(active[key]) for key in ("ui", "backend")):
        raise ValueError("App must be newer than the active release.")
    validate_pair(candidate, candidate, schema_id=state["schemaId"], dependencies=_installed(candidate))
    return {"active": active, "candidate": candidate}


def _runtime_hashes(root):
    directory = _host_path(root, root / "python_portable")
    hashes = {}
    for path in directory.rglob("*"):
        if _is_link(path):
            raise ValueError("Old Python runtime contains a link or junction.")
        if path.is_file() and "__pycache__" not in path.parts:
            hashes[path.relative_to(directory).as_posix()] = digest(path)
    if "python.exe" not in hashes:
        raise ValueError("Old Python runtime is required for rollback.")
    return hashes


def _available_port(state):
    with socket.socket() as probe:
        if sys.platform == "win32":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        probe.bind((state["host"], state["port"]))


def _write_journal(path, record):
    content = json.dumps(record, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    if len(content) > 4 * 1024 * 1024:
        raise ValueError("Migration journal exceeds size limit.")
    _replace(path, content)
    protect_path(path)


def _compose(root, directory, manifest, deployments):
    target = deployments / uuid.uuid4().hex
    target.mkdir()
    try:
        for name in manifest["files"]:
            source = directory.joinpath(*name.split("/"))
            destination = target.joinpath(*name.split("/"))
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        for name in STABLE_MODULES:
            shutil.copyfile(_host_path(root, root / "src" / name), target / "src" / name)
        return target
    except Exception:
        shutil.rmtree(target)
        raise


def _validated_tooling(root, bundle, plan):
    if not isinstance(plan, dict) or set(plan) != set(TOOLING_FILES):
        raise ValueError("Invalid migration tooling list.")
    originals = {}
    replacements = {}
    for name in TOOLING_FILES:
        entry = plan[name]
        if (not isinstance(entry, dict) or set(entry) != {"before", "after"}
                or any(not isinstance(entry[key], str) or not HASH_PATTERN.fullmatch(entry[key])
                       for key in ("before", "after"))):
            raise ValueError("Invalid migration tooling hashes.")
        target = _host_path(root, root.joinpath(*name.split("/")))
        payload = _host_path(bundle, bundle.joinpath("payload", *name.split("/")))
        originals[name], replacements[name] = target.read_bytes(), payload.read_bytes()
        if (hashlib.sha256(originals[name]).hexdigest() != entry["before"]
            or hashlib.sha256(replacements[name]).hexdigest() != entry["after"]):
            raise ValueError("Migration tooling hash mismatch.")
    return originals, replacements


def _validated_host_files(root, expected):
    if not isinstance(expected, dict) or set(expected) != set(UNCHANGED_FILES):
        raise ValueError("Invalid unchanged host tooling list.")
    for name in UNCHANGED_FILES:
        checksum = expected[name]
        if (not isinstance(checksum, str) or not HASH_PATTERN.fullmatch(checksum)
                or digest(_host_path(root, root.joinpath(*name.split("/")))) != checksum):
            raise ValueError(f"Unchanged host tooling hash mismatch: {name}")


def _validate_expected_active(active, expected):
    if not isinstance(expected, dict) or set(expected) != {"ui", "backend"}:
        raise ValueError("Invalid expected active release.")
    for kind in ("ui", "backend"):
        _version_key(expected[kind])
        if active[kind] != expected[kind]:
            raise ValueError("Active host version differs from the reviewed baseline.")


def _startup_manager_path():
    if os.name != "nt":
        raise ValueError("Host Manager startup is supported on Windows only.")
    import winreg
    local_appdata = os.environ.get("LOCALAPPDATA", "")
    if not local_appdata:
        raise ValueError("LOCALAPPDATA is required for Host Manager startup.")
    original = (Path(local_appdata) / "NPI Host Manager" / "NPI Host Manager.exe").absolute()
    target = local_path(original)
    if original != target:
        raise ValueError("Host Manager startup cannot be redirected.")
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
        value, kind = winreg.QueryValueEx(key, "NPI Host Manager")
    if (kind != winreg.REG_SZ or not isinstance(value, str)
            or value.casefold() != f'"{target}" --background'.casefold()):
        raise ValueError("Host Manager startup registration differs from the reviewed path.")
    for path in (target, *target.parents):
        if _is_link(path):
            raise ValueError("Host Manager startup cannot contain links or junctions.")
    if not target.is_file() or target.stat().st_size > MAX_BYTES:
        raise ValueError("Installed Host Manager executable is missing or oversized.")
    return target


def _validate_manager_settings(manager, root):
    settings = manager.parent / "settings.json"
    if (_is_link(settings) or not settings.is_file() or settings.stat().st_size > 65536):
        raise ValueError("Invalid Host Manager startup settings.")
    data = _load_manifest(settings.read_bytes())
    host = data.get("hostRoot") if isinstance(data, dict) else None
    if not isinstance(host, str) or not Path(host).is_absolute() or local_path(host) != root:
        raise ValueError("Host Manager startup settings do not match the host.")


def _rollback_locked(root, record):
    runtime = _host_path(root, root / "runtime")
    state = State(runtime)
    data = state.load()
    if (data.get("currentJob") or data.get("halted") or data.get("schemaDigest") != record["schemaDigest"]
            or database_schema_digest(runtime / "data" / "npi_requests.db") != record["schemaDigest"]):
        raise ValueError("Host state or database schema changed; manual recovery required.")
    if data["active"] not in (record["old"], record["candidate"]):
        raise ValueError("Active release changed; manual recovery required.")
    _validated_host_files(root, record["hostFiles"])
    _verify_active(root, runtime, data, record["old"])
    if _runtime_hashes(root) != record["oldPythonHashes"]:
        raise ValueError("Old Python runtime changed; manual recovery required.")
    config = root / "python-executable.txt"
    if config.exists() and (config.is_symlink() or config.read_text(encoding="utf-8").strip() != record["python"]):
        raise ValueError("Python configuration changed; manual recovery required.")
    backup_id = record["backupId"]
    if not isinstance(backup_id, str) or not re.fullmatch(r"[0-9a-f]{32}", backup_id):
        raise ValueError("Invalid migration backup identity.")
    backup = root / "runtime" / ".npi-supervisor" / "backups" / ("shared-python-" + backup_id)
    manager = record.get("manager")
    manager_original = None
    if manager is not None:
        if (not isinstance(manager, dict) or set(manager) != {"path", "before", "after"}
                or any(not isinstance(manager[key], str) or not HASH_PATTERN.fullmatch(manager[key])
                       for key in ("before", "after"))):
            raise ValueError("Invalid startup Manager recovery record.")
        manager_path = _startup_manager_path()
        if str(manager_path).casefold() != manager["path"].casefold() or digest(manager_path) not in (
                manager["before"], manager["after"]):
            raise ValueError("Startup Manager changed; manual recovery required.")
        saved = _host_path(root, backup / "manager.bin")
        manager_original = saved.read_bytes()
        if hashlib.sha256(manager_original).hexdigest() != manager["before"]:
            raise ValueError("Startup Manager backup hash mismatch.")
    plan = record["tooling"]
    if not isinstance(plan, dict) or set(plan) != set(TOOLING_FILES):
        raise ValueError("Invalid migration rollback plan.")
    originals = {}
    for name in TOOLING_FILES:
        target = _host_path(root, root.joinpath(*name.split("/")))
        entry = plan[name]
        if (not isinstance(entry, dict) or set(entry) != {"before", "after"}
                or any(not isinstance(entry[key], str) or not HASH_PATTERN.fullmatch(entry[key])
                       for key in ("before", "after"))
                or digest(target) not in (entry["before"], entry["after"])):
            raise ValueError("Migration tooling changed; manual recovery required.")
        saved = _host_path(root, backup / (str(TOOLING_FILES.index(name)) + ".bin"))
        originals[name] = saved.read_bytes()
        if digest(saved) != entry["before"]:
            raise ValueError("Migration tooling backup hash mismatch.")
    _available_port(data)
    journal = runtime / ".npi-supervisor" / JOURNAL
    record["phase"] = "rolling_back"
    _write_journal(journal, record)
    for name in reversed(TOOLING_FILES):
        _replace(root.joinpath(*name.split("/")), originals[name])
    if manager_original is not None:
        _replace(manager_path, manager_original)
    data["active"] = record["old"]
    data["previous"] = record["oldPrevious"]
    state.save()
    if config.exists():
        config.unlink()
    journal.unlink()


def prepare(host_root, bundle, plan, package, checksum, version, python_executable, host_files, expected_active):
    root = _local_host(host_root)
    bundle = local_path(bundle)
    executable = local_path(python_executable)
    if not executable.is_file() or not executable.samefile(sys.executable):
        raise ValueError("Run migration using the selected new Python executable.")
    runtime = root / "runtime"
    journal = runtime / ".npi-supervisor" / JOURNAL
    config = root / "python-executable.txt"
    if journal.exists() or config.exists() or journal.is_symlink() or config.is_symlink():
        raise FileExistsError("Migration journal or Python configuration already exists.")
    _validate_expected_active(preflight(root, package, checksum, version)["active"], expected_active)
    _validated_tooling(root, bundle, plan)
    _validated_host_files(root, host_files)
    with _manager_guard(), host_lock(runtime):
        reviewed = preflight(root, package, checksum, version)
        _validate_expected_active(reviewed["active"], expected_active)
        originals, replacements = _validated_tooling(root, bundle, plan)
        _validated_host_files(root, host_files)
        state = State(runtime)
        data = state.load()
        if data["active"] != reviewed["active"] or journal.exists() or config.exists():
            raise ValueError("Host state changed during migration preparation.")
        cache, backups, deployments = _work_paths(root, runtime)
        _available_port(data)
        old_hashes = _runtime_hashes(root)
        directory = stage_typed_release(package, cache, checksum)
        deployment = _compose(root, directory, reviewed["candidate"], deployments)
        candidate = {"ui": version, "backend": version, "uiDirectory": str(directory),
                     "backendDirectory": str(directory), "deployment": str(deployment)}
        data_backup = backup_runtime(runtime, backups)
        backup_id = uuid.uuid4().hex
        backup = backups / ("shared-python-" + backup_id)
        backup.mkdir()
        protect_path(backup, directory=True)
        for index, name in enumerate(TOOLING_FILES):
            saved = backup / (str(index) + ".bin")
            _replace(saved, originals[name])
            protect_path(saved)
            if digest(saved) != plan[name]["before"]:
                raise ValueError("Migration tooling backup verification failed.")
        _replace(backup / "state.json", state.path.read_bytes())
        protect_path(backup / "state.json")
        if _validated_tooling(root, bundle, plan) != (originals, replacements):
            raise ValueError("Migration tooling changed during preparation.")
        _validated_host_files(root, host_files)
        verified_state = state.load()
        if verified_state != data or config.exists() or config.is_symlink():
            raise ValueError("Host state changed during migration preparation.")
        data = verified_state
        record = {"format": 1, "phase": "switching", "backupId": backup_id, "backup": data_backup,
                  "schemaDigest": data["schemaDigest"], "old": data["active"], "oldPrevious": data["previous"],
                  "candidate": candidate, "python": str(executable), "appChecksum": checksum,
                  "oldPythonHashes": old_hashes,
                  "tooling": plan, "hostFiles": host_files}
        _write_journal(journal, record)
        try:
            for name in TOOLING_FILES:
                target = root.joinpath(*name.split("/"))
                _replace(target, replacements[name])
                if digest(target) != plan[name]["after"]:
                    raise OSError("Migration tooling verification failed.")
            data["previous"], data["active"] = data["active"], candidate
            state.save()
            with config.open("x", encoding="utf-8") as stream:
                stream.write(str(executable) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            record["phase"] = "prepared"
            _write_journal(journal, record)
        except BaseException as error:
            if not isinstance(error, Exception):
                raise UnsafeStopError("Migration interrupted; host lock retained for review.") from error
            try:
                _rollback_locked(root, record)
            except Exception as recovery_error:
                raise UnsafeStopError("Migration recovery failed; host lock retained for review.") from recovery_error
            raise
    return {"candidate": candidate, "backup": data_backup}


def rollback(host_root):
    root = _local_host(host_root)
    runtime = root / "runtime"
    with _manager_guard(), host_lock(runtime):
        journal = _host_path(root, runtime / ".npi-supervisor" / JOURNAL)
        record = json.loads(journal.read_text(encoding="utf-8"))
        if record.get("format") != 1 or record.get("phase") not in {
            "switching", "prepared", "manager-installing", "rolling_back"}:
            raise ValueError("Invalid migration recovery journal.")
        try:
            _rollback_locked(root, record)
        except Exception as error:
            raise UnsafeStopError("Migration rollback failed; host lock retained for review.") from error


def install_manager(host_root, bundle, checksum):
    root = _local_host(host_root)
    bundle = _local_host(bundle)
    candidate = _host_path(bundle, bundle / "NPI Host Manager.exe")
    if (not isinstance(checksum, str) or not HASH_PATTERN.fullmatch(checksum)
            or candidate.stat().st_size > MAX_BYTES or digest(candidate) != checksum):
        raise ValueError("Host Manager candidate checksum mismatch.")
    replacement = candidate.read_bytes()
    if hashlib.sha256(replacement).hexdigest() != checksum or replacement[:2] != b"MZ":
        raise ValueError("Invalid Host Manager candidate.")
    runtime = _host_path(root, root / "runtime")
    with _manager_guard(), host_lock(runtime):
        journal = _host_path(root, runtime / ".npi-supervisor" / JOURNAL)
        record = _load_manifest(journal.read_bytes())
        if record.get("format") != 1 or record.get("phase") != "prepared" or "manager" in record:
            raise ValueError("Migration is not ready to install Host Manager.")
        state = State(runtime).load()
        if (state.get("active") != record["candidate"] or state.get("currentJob") or state.get("halted")
                or state.get("schemaDigest") != record["schemaDigest"]
                or database_schema_digest(runtime / "data" / "npi_requests.db") != record["schemaDigest"]):
            raise ValueError("Host state changed; Manager was not installed.")
        _validated_host_files(root, record["hostFiles"])
        _verify_active(root, runtime, state, record["candidate"])
        for name in TOOLING_FILES:
            if digest(_host_path(root, root.joinpath(*name.split("/")))) != record["tooling"][name]["after"]:
                raise ValueError("Active tooling differs from the migration.")
        if _runtime_hashes(root) != record["oldPythonHashes"]:
            raise ValueError("Old Python runtime changed; Manager was not installed.")
        config = _host_path(root, root / "python-executable.txt")
        if (config.read_text(encoding="utf-8").strip() != record["python"]
                or not Path(record["python"]).samefile(sys.executable)):
            raise ValueError("Configured Python differs from the running installer.")
        _available_port(state)
        installed = _startup_manager_path()
        _validate_manager_settings(installed, root)
        original = installed.read_bytes()
        before = hashlib.sha256(original).hexdigest()
        backup_id = record["backupId"]
        if not isinstance(backup_id, str) or not re.fullmatch(r"[0-9a-f]{32}", backup_id):
            raise ValueError("Invalid migration backup identity.")
        backup = _host_path(root, runtime / ".npi-supervisor" / "backups" / ("shared-python-" + backup_id))
        saved = backup / "manager.bin"
        with saved.open("xb") as stream:
            stream.write(original)
            stream.flush()
            os.fsync(stream.fileno())
        protect_path(saved)
        if digest(saved) != before or digest(installed) != before:
            raise ValueError("Startup Manager backup verification failed.")
        record["manager"] = {"path": str(installed), "before": before, "after": checksum}
        record["phase"] = "manager-installing"
        _write_journal(journal, record)
        try:
            _replace(installed, replacement)
            if digest(installed) != checksum:
                raise OSError("Startup Manager verification failed.")
            record["phase"] = "prepared"
            _write_journal(journal, record)
        except BaseException as error:
            if not isinstance(error, Exception):
                raise UnsafeStopError("Manager installation interrupted; host lock retained for review.") from error
            try:
                if digest(installed) not in (before, checksum):
                    raise ValueError("Startup Manager changed during recovery.")
                _replace(installed, original)
                record.pop("manager")
                record["phase"] = "prepared"
                _write_journal(journal, record)
            except Exception as recovery_error:
                raise UnsafeStopError("Manager recovery failed; host lock retained for review.") from recovery_error
            raise
    return installed


def verify(host_root):
    root = _local_host(host_root)
    runtime = _host_path(root, root / "runtime")
    journal = _host_path(root, runtime / ".npi-supervisor" / JOURNAL)
    if journal.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("Migration journal exceeds size limit.")
    record = json.loads(journal.read_text(encoding="utf-8"))
    if record.get("format") != 1 or record.get("phase") != "prepared":
        raise ValueError("Migration is not ready to verify.")
    state_path = _host_path(root, runtime / ".npi-supervisor" / "state.json")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if (state.get("active") != record["candidate"] or state.get("currentJob") or state.get("halted")
            or state.get("schemaDigest") != record["schemaDigest"]):
        raise ValueError("Active host state differs from the prepared migration.")
    manager = record.get("manager")
    if (not isinstance(manager, dict) or set(manager) != {"path", "before", "after"}
            or any(not isinstance(manager[key], str) or not HASH_PATTERN.fullmatch(manager[key])
                   for key in ("before", "after"))):
        raise ValueError("Startup Manager has not been installed.")
    manager_path = _startup_manager_path()
    _validate_manager_settings(manager_path, root)
    if (not isinstance(manager["path"], str) or str(manager_path).casefold() != manager["path"].casefold()
            or digest(manager_path) != manager["after"]):
        raise ValueError("Startup Manager differs from the migration.")
    _validated_host_files(root, record["hostFiles"])
    config = _host_path(root, root / "python-executable.txt")
    if (config.read_text(encoding="utf-8").strip() != record["python"]
            or not Path(record["python"]).samefile(sys.executable)):
        raise ValueError("Configured Python differs from the running verifier.")
    for name in TOOLING_FILES:
        if digest(_host_path(root, root.joinpath(*name.split("/")))) != record["tooling"][name]["after"]:
            raise ValueError("Active tooling differs from the migration.")
    candidate = record["candidate"]
    _verify_active(root, runtime, state, candidate)
    directory = _host_path(root, candidate["uiDirectory"])
    if candidate["uiDirectory"] != candidate["backendDirectory"]:
        raise ValueError("Prepared App directories differ.")
    manifest = read_typed_directory(directory)
    validate_pair(manifest, manifest, schema_id=state["schemaId"], dependencies=_installed(manifest))
    if (manifest["type"] != "app" or manifest["version"] != candidate["ui"]
            or candidate["ui"] != candidate["backend"]
            or database_schema_digest(runtime / "data" / "npi_requests.db") != state["schemaDigest"]):
        raise ValueError("Prepared App identity or schema does not match the host.")
    address = ipaddress.ip_address(state["host"])
    host = f"[{address}]" if address.version == 6 else str(address)
    port = state["port"]
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid host port.")
    opener = build_opener(ProxyHandler({}))
    with opener.open(f"http://{host}:{port}/health/ready", timeout=10) as response:
        content = response.read(8193)
        if response.status != 200 or len(content) > 8192:
            raise ValueError("App readiness response is invalid.")
    identity = json.loads(content.decode("utf-8"))
    expected = {"ui": candidate["ui"], "backend": candidate["backend"],
                "schemaDigest": state["schemaDigest"], "indexHash": manifest["files"]["static/index.html"]}
    if identity != expected:
        raise ValueError("Running App identity does not match the prepared release.")
    current = json.loads(state_path.read_text(encoding="utf-8"))
    if (current.get("active") != candidate or current.get("currentJob") or current.get("halted")
            or current.get("schemaDigest") != state["schemaDigest"]):
        raise ValueError("Host state changed during readiness verification.")
    return identity


def cleanup(host_root):
    identity = verify(host_root)
    root = _local_host(host_root)
    directory = root / "runtime" / ".npi-supervisor"
    record = json.loads(_host_path(root, directory / JOURNAL).read_text(encoding="utf-8"))
    state = json.loads(_host_path(root, directory / "state.json").read_text(encoding="utf-8"))
    if (state.get("active") != record["candidate"] or state.get("currentJob") or state.get("halted")
            or state["active"]["ui"] != identity["ui"]):
        raise ValueError("Host changed before SMB cleanup.")
    share = state["share"]
    if share.rstrip("\\").casefold() == LEGACY_SHARE.casefold():
        share = DEFAULT_SHARE
    return prune_apps(share, identity["ui"], record["appChecksum"], state["schemaId"])


def wait_for_verification(host_root, timeout):
    if type(timeout) is not int or not 1 <= timeout <= 120:
        raise ValueError("Readiness timeout must be between 1 and 120 seconds.")
    deadline = time.monotonic() + timeout
    while True:
        try:
            return verify(host_root)
        except HTTPError as error:
            if error.code != 503:
                raise
        except URLError as error:
            if not isinstance(error.reason, (ConnectionRefusedError, ConnectionResetError, TimeoutError)):
                raise
        if time.monotonic() >= deadline:
            raise TimeoutError("App readiness timed out; inspect Host Manager logs.")
        time.sleep(2)


def _verify_bundle(bundle, *, allow_preliminary=False):
    manifest_path = _host_path(bundle, bundle / "bundle.json")
    if manifest_path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("Bundle manifest exceeds size limit.")
    manifest = _load_manifest(manifest_path.read_bytes())
    names = (set(BUNDLE_MODULES) | {"app.zip", "migration.json", "NPI Host Manager.exe", "NPI_Migrate.bat"}
             | {"payload/" + name for name in TOOLING_FILES})
    if (not isinstance(manifest, dict) or type(manifest.get("format")) is not int
            or manifest["format"] != 1 or manifest.get("type") != "shared-python-migration"
            or not isinstance(manifest.get("files"), dict) or set(manifest["files"]) != names):
        raise ValueError("Invalid migration bundle manifest.")
    notes = manifest.get("notes", "")
    if not isinstance(notes, str) or ("PRELIMINARY" in notes.upper() and not allow_preliminary):
        raise ValueError("Preliminary migration bundles cannot be used for deployment.")
    total = 0
    for name in names:
        path = _host_path(bundle, bundle.joinpath(*name.split("/")))
        total += path.stat().st_size
        checksum = manifest["files"][name]
        if (total > MAX_BYTES or not isinstance(checksum, str) or not HASH_PATTERN.fullmatch(checksum)
                or digest(path) != checksum):
            raise ValueError(f"Migration bundle checksum mismatch: {name}")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "prepare", "install-manager", "verify", "cleanup", "rollback"))
    parser.add_argument("--host-root", required=True, type=Path)
    parser.add_argument("--bundle", type=Path, default=PROJECT)
    parser.add_argument("--confirm-stopped", action="store_true")
    parser.add_argument("--check-startup", action="store_true")
    parser.add_argument("--wait-seconds", type=int, default=0)
    arguments = parser.parse_args()
    if arguments.check_startup and arguments.action != "check":
        raise ValueError("--check-startup is only valid for a read-only check.")
    if arguments.wait_seconds and arguments.action != "verify":
        raise ValueError("--wait-seconds is only valid for readiness verification.")
    bundle = _local_host(arguments.bundle)
    bundle_manifest = _verify_bundle(bundle, allow_preliminary=arguments.action == "check")
    if "PRELIMINARY" in bundle_manifest.get("notes", "").upper():
        print("Preliminary bundle: CHECK ONLY. Do not deploy.")
    if arguments.action in {"prepare", "install-manager", "rollback"} and not arguments.confirm_stopped:
        raise ValueError("Stop the NPI host in Host Manager and supply --confirm-stopped.")
    if arguments.action in {"check", "prepare"}:
        manifest_path = _host_path(bundle, bundle / "migration.json")
        if manifest_path.stat().st_size > 65536:
            raise ValueError("Migration manifest exceeds size limit.")
        manifest = _load_manifest(manifest_path.read_bytes())
        if (not isinstance(manifest, dict) or set(manifest) != {
            "format", "version", "appChecksum", "tooling", "hostFiles", "expectedActive"}
                or type(manifest["format"]) is not int or manifest["format"] != 1):
            raise ValueError("Invalid migration manifest.")
        if manifest["version"] != bundle_manifest.get("version"):
            raise ValueError("Migration and bundle versions differ.")
        package = _host_path(bundle, bundle / "app.zip")
        if arguments.action == "check":
            root = _local_host(arguments.host_root)
            config = root / "python-executable.txt"
            journal = root / "runtime" / ".npi-supervisor" / JOURNAL
            if config.exists() or journal.exists() or config.is_symlink() or journal.is_symlink():
                raise FileExistsError("Migration journal or Python configuration already exists.")
            result = preflight(root, package, manifest["appChecksum"], manifest["version"])
            _validate_expected_active(result["active"], manifest["expectedActive"])
            _validated_tooling(root, bundle, manifest["tooling"])
            _validated_host_files(root, manifest["hostFiles"])
            _runtime_hashes(root)
            if arguments.check_startup:
                manager = _startup_manager_path()
                _validate_manager_settings(manager, root)
                print("Startup Host Manager:", manager)
            print("Preflight passed. Active App:", result["active"]["ui"], result["active"]["backend"])
        else:
            result = prepare(arguments.host_root, bundle, manifest["tooling"], package,
                             manifest["appChecksum"], manifest["version"], sys.executable,
                             manifest["hostFiles"], manifest["expectedActive"])
            print("Migration prepared. Start Host Manager and verify App", result["candidate"]["ui"])
            print("Verified runtime backup:", result["backup"]["archive"])
    elif arguments.action == "rollback":
        rollback(arguments.host_root)
        print("Previous App and tooling restored. Database was not restored.")
    elif arguments.action == "install-manager":
        installed = install_manager(arguments.host_root, bundle, bundle_manifest["files"]["NPI Host Manager.exe"])
        print("Startup Host Manager updated:", installed)
    elif arguments.action == "verify":
        result = (wait_for_verification(arguments.host_root, arguments.wait_seconds)
                  if arguments.wait_seconds else verify(arguments.host_root))
        print("App readiness verified:", result["ui"], result["backend"])
    else:
        result = cleanup(arguments.host_root)
        print("SMB cleanup complete. Files removed:", result["removed"])


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print("Migration failed:", error, file=sys.stderr)
        raise SystemExit(1)