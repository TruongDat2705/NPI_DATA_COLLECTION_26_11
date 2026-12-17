"""Local, validated building blocks for supervised typed releases."""

from contextlib import closing
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import uuid
import zipfile

from scripts.release_app import HASH_PATTERN, MAX_BYTES, check_version, digest, local_path
from src.release_packages import (_load_manifest, check_host_pair, read_typed_directory,
                                  stage_typed_release, validate_pair,
                                  verify_typed_archive)
from src.supervisor_packages import (read_supervisor_directory, stage_supervisor_release,
                                     validate_supervisor_compatibility, verify_supervisor_archive)


PACKAGE_NAME = re.compile(r"NPI-(ui|backend)-v((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))\.zip")
PAIR_NAME = re.compile(r"NPI-pair-v((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))\.json")
SUPERVISOR_NAME = re.compile(r"NPI-supervisor-v((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))\.zip")
APP_NAME = re.compile(r"NPI-App-v((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))\.zip", re.ASCII)
STABLE_MODULES = ("host_control.py", "supervised_runtime.py", "update_maintenance.py")
PROJECT = Path(__file__).resolve().parents[1]


class PairNotNewer(ValueError):
    pass


def schema_digest(connection):
    rows = connection.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master "
        "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
    ).fetchall()
    encoded = json.dumps(rows, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def database_schema_digest(database):
    path = local_path(database)
    if not path.is_file():
        raise ValueError("Existing database is required.")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
        if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("Database quick_check failed.")
        return schema_digest(connection)


def protect_path(path, directory=False):
    """Replace inherited permissions with a current-user-only ACL."""
    path = Path(path)
    if os.name != "nt":
        os.chmod(path, 0o700 if directory else 0o600)
        return
    import csv
    import ctypes
    from ctypes import wintypes

    identity = subprocess.run(["whoami.exe", "/user", "/fo", "csv", "/nh"],
                              capture_output=True, text=True, timeout=5,
                              check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    rows = list(csv.reader(identity.stdout.splitlines()))
    if len(rows) != 1 or len(rows[0]) != 2 or not re.fullmatch(r"S-1-(?:\d+-)*\d+", rows[0][1]):
        raise RuntimeError("Cannot determine current Windows user SID.")
    sid = rows[0][1]
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.DWORD)]
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    advapi.SetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]
    advapi.SetFileSecurityW.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    descriptor = ctypes.c_void_p()
    inheritance = "OICI" if directory else ""
    sddl = f"D:P(A;{inheritance};FA;;;{sid})"
    if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, 1, ctypes.byref(descriptor), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not advapi.SetFileSecurityW(str(path), 0x00000004 | 0x80000000, descriptor):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.LocalFree(descriptor)


def backup_runtime(runtime, backup_directory):
    """Snapshot and verify business data and the secret separately."""
    runtime = local_path(runtime)
    backup_directory = local_path(backup_directory)
    backup_directory.mkdir(parents=True, exist_ok=True)
    protect_path(backup_directory, directory=True)
    identifier = uuid.uuid4().hex
    snapshot = backup_directory / (identifier + ".db-snapshot")
    archive_path = backup_directory / (identifier + ".zip")
    secret_path = backup_directory / (identifier + ".secret-key.txt")
    security_backup = backup_directory / (identifier + ".auth-security.db")
    security_verified = False
    try:
        database = runtime / "data" / "npi_requests.db"
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(snapshot)) as destination:
                source.backup(destination)
                destination.execute("PRAGMA journal_mode=DELETE")
        protect_path(snapshot)
        with closing(sqlite3.connect(snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Backup database integrity check failed.")
        security_source = runtime / "data" / "auth_security.db"
        if security_source.exists() or security_source.is_symlink():
            if (not security_source.is_file() or security_source.is_symlink()
                    or getattr(security_source.lstat(), "st_file_attributes", 0) & 0x400
                    or local_path(security_source) != security_source):
                raise ValueError("Security database cannot be missing or redirected.")
            with security_backup.open("xb"):
                pass
            with closing(sqlite3.connect(security_source.as_uri() + "?mode=ro", uri=True)) as source:
                with closing(sqlite3.connect(security_backup)) as destination:
                    source.backup(destination)
                    destination.execute("PRAGMA journal_mode=DELETE")
            protect_path(security_backup)
            with closing(sqlite3.connect(security_backup.as_uri() + "?mode=ro", uri=True)) as connection:
                if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("Security database backup integrity check failed.")
            security_verified = True
        with zipfile.ZipFile(archive_path, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(snapshot, "data/npi_requests.db")
            for directory in ("config", "storage"):
                base = runtime / directory
                if (not base.is_dir() or base.is_symlink()
                        or getattr(base.lstat(), "st_file_attributes", 0) & 0x400
                        or base.resolve() != base):
                    raise ValueError(f"Missing or redirected runtime directory: {directory}")
                for item in sorted(base.rglob("*")):
                    if item.is_symlink() or getattr(item.lstat(), "st_file_attributes", 0) & 0x400:
                        raise ValueError("Runtime backup cannot follow links or junctions.")
                    if item.is_file():
                        archive.write(item, item.relative_to(runtime).as_posix())
            archive.writestr("manifest.json", json.dumps({
                "createdAtUtc": datetime.now(timezone.utc).isoformat(),
                "database": "data/npi_requests.db",
                "runtimeDirectories": ["config", "storage"],
                "databaseSource": str(database.resolve()),
                "projectRoot": str(runtime),
                "policy": "The database and all files under config/ and storage/ are backed up.",
            }, indent=2))
        protect_path(archive_path)
        with zipfile.ZipFile(archive_path) as archive:
            if (archive.testzip() is not None
                    or not {"data/npi_requests.db", "manifest.json"}.issubset(archive.namelist())):
                raise ValueError("Backup archive verification failed.")
        with (runtime / "data" / "secret_key.txt").open("rb") as source:
            secret = source.read(65537)
        if not 32 <= len(secret) <= 65536:
            raise ValueError("Invalid runtime secret.")
        with secret_path.open("xb") as destination:
            destination.write(secret)
            destination.flush()
            os.fsync(destination.fileno())
        protect_path(secret_path)
        if secret_path.read_bytes() != secret:
            raise ValueError("Secret backup verification failed.")
        result = {"archive": str(archive_path), "secret": str(secret_path)}
        if security_verified:
            result["security"] = str(security_backup)
        return result
    finally:
        for path in (snapshot, Path(str(snapshot) + "-wal"), Path(str(snapshot) + "-shm")):
            if path.exists():
                path.unlink()
        if not security_verified and security_backup.exists():
            security_backup.unlink()


def _checksum(package):
    with package.with_suffix(".zip.sha256").open("r", encoding="ascii") as stream:
        text = stream.read(4097)
    if len(text) > 4096:
        raise ValueError("Oversized checksum file.")
    fields = text.split()
    if (len(fields) != 2 or not HASH_PATTERN.fullmatch(fields[0])
            or fields[1] != package.name):
        raise ValueError("Invalid checksum file.")
    return fields[0]


def _installed(manifest):
    versions = {}
    for name in manifest["dependencies"]:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError as error:
            raise ValueError(f"Missing host dependency: {name}") from error
    return versions


def _version_key(version):
    check_version(version)
    return tuple(int(part) for part in version.split("."))


def build_pair_descriptor(version, ui_package, backend_package, output):
    _version_key(version)
    manifests, components = [], {}
    for kind, package in (("ui", ui_package), ("backend", backend_package)):
        package = local_path(package)
        match = PACKAGE_NAME.fullmatch(package.name)
        if not match or match.group(1) != kind or not package.is_file() or package.stat().st_size > MAX_BYTES:
            raise ValueError("Invalid typed package path.")
        checksum = _checksum(package)
        if digest(package) != checksum:
            raise ValueError("Package checksum mismatch.")
        manifest = verify_typed_archive(package)
        if (manifest["type"], manifest["version"]) != (kind, match.group(2)):
            raise ValueError("Package identity does not match filename.")
        manifests.append(manifest)
        components[kind] = {"version": manifest["version"], "checksum": checksum}
    validate_pair(*manifests, schema_id=manifests[0]["schemaId"],
                  dependencies=manifests[0]["dependencies"])
    output = local_path(output)
    output.mkdir(parents=True, exist_ok=True)
    descriptor = output / f"NPI-pair-v{version}.json"
    content = json.dumps({"format": 1, "version": version, **components}, indent=2).encode("utf-8")
    with tempfile.TemporaryDirectory(prefix=".npi-pair-build-", dir=output) as temporary:
        snapshot = Path(temporary) / "pair.json"
        snapshot.write_bytes(content)
        os.link(snapshot, descriptor)
    return descriptor


def _read_pair(share, path, ui, backend, schema_id, installed):
    match = PAIR_NAME.fullmatch(path.name)
    if not match or not path.is_file() or path.stat().st_size > 16384:
        raise ValueError("Invalid pair descriptor.")
    raw = path.read_bytes()
    if len(raw) > 16384:
        raise ValueError("Pair descriptor exceeds size limit.")
    pair = _load_manifest(raw)
    if (not isinstance(pair, dict) or set(pair) != {"format", "version", "ui", "backend"}
            or type(pair["format"]) is not int or pair["format"] != 1
            or pair["version"] != match.group(1)):
        raise ValueError("Invalid pair descriptor fields.")
    _version_key(pair["version"])
    manifests = []
    for kind, active in (("ui", ui), ("backend", backend)):
        item = pair[kind]
        if not isinstance(item, dict) or set(item) != {"version", "checksum"}:
            raise ValueError("Invalid pair component.")
        version = item["version"]
        check_version(version)
        if active is not None and _version_key(version) < _version_key(active["version"]):
            raise PairNotNewer("Pair would downgrade an active component.")
        checksum = item["checksum"]
        if not isinstance(checksum, str) or not HASH_PATTERN.fullmatch(checksum):
            raise ValueError("Invalid pair component checksum.")
        package = share / f"NPI-{kind}-v{version}.zip"
        if not package.is_file() or package.stat().st_size > MAX_BYTES:
            raise ValueError("Invalid pair package file.")
        if _checksum(package) != checksum or digest(package) != checksum:
            raise ValueError("Pair package checksum mismatch.")
        manifest = verify_typed_archive(package)
        if (manifest["type"], manifest["version"]) != (kind, version):
            raise ValueError("Pair package identity mismatch.")
        manifests.append(manifest)
    if ui is not None and backend is not None:
        if (pair["ui"]["version"], pair["backend"]["version"]) == (ui["version"], backend["version"]):
            raise PairNotNewer("Pair is already active.")
    if ui is None and backend is None:
        validate_pair(*manifests, schema_id=schema_id, dependencies=manifests[0]["dependencies"],
                      python_version=manifests[0]["python"])
    else:
        validate_pair(*manifests, schema_id=schema_id, dependencies=installed)
    return dict(pair, checksum=hashlib.sha256(raw).hexdigest())


def _read_app(package, version, schema_id, installed):
    if not package.is_file() or package.stat().st_size > MAX_BYTES:
        raise ValueError('Invalid App package.')
    checksum = _checksum(package)
    if digest(package) != checksum:
        raise ValueError('App checksum mismatch.')
    manifest = verify_typed_archive(package)
    if (manifest['type'], manifest['version']) != ('app', version):
        raise ValueError('App identity mismatch.')
    validate_pair(manifest, manifest, schema_id=schema_id, dependencies=installed)
    return {'version': version, 'checksum': checksum}


def _app_versions(share):
    versions = [match.group(1) for path in share.iterdir() if (match := APP_NAME.fullmatch(path.name))]
    return sorted(versions, key=_version_key, reverse=True)


def _catalog(share, ui_directory, backend_directory, schema_id, include_supervisor=False):
    share = Path(share)
    ui = read_typed_directory(ui_directory)
    backend = read_typed_directory(backend_directory)
    installed = _installed(ui)
    packages = []
    versions = _app_versions(share)
    if versions or ui['type'] == 'app':
        recommendation = None
        invalid = 0
        active = max(_version_key(ui['version']), _version_key(backend['version']))
        for version in versions:
            if _version_key(version) <= active:
                break
            try:
                app = _read_app(share / f'NPI-App-v{version}.zip', version, schema_id, installed)
                recommendation = dict(app, format=1, ui=app, backend=app)
                break
            except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile):
                invalid += 1
        if include_supervisor:
            packages = _catalog_supervisor(share, ui_directory, backend_directory, schema_id)['packages']
        return {'packages': packages, 'recommendation': recommendation, 'invalidPairCount': invalid}
    for package in sorted(share.iterdir()):
        match = PACKAGE_NAME.fullmatch(package.name)
        if not match:
            continue
        if len(packages) >= 200:
            raise ValueError("Release catalog exceeds the supported size.")
        package_type, version = match.groups()
        item = {"type": package_type, "version": version, "checksum": "",
                "notes": "", "compatible": False, "reason": ""}
        try:
            if not package.is_file() or package.stat().st_size > MAX_BYTES:
                raise ValueError("Invalid package file.")
            checksum = _checksum(package)
            if digest(package) != checksum:
                raise ValueError("Package checksum mismatch.")
            manifest = verify_typed_archive(package)
            if (manifest["type"], manifest["version"]) != (package_type, version):
                raise ValueError("Package filename and manifest do not match.")
            item["checksum"] = checksum
            item["notes"] = manifest["notes"]
            validate_pair(manifest if package_type == "ui" else ui,
                          manifest if package_type == "backend" else backend,
                          schema_id=schema_id, dependencies=installed)
            item["compatible"] = True
        except (OSError, ValueError, UnicodeError, KeyError, zipfile.BadZipFile) as error:
            item["reason"] = str(error)[:512]
        packages.append(item)
    pairs = [path for path in share.iterdir() if PAIR_NAME.fullmatch(path.name)]
    if len(pairs) > 200:
        raise ValueError("Pair catalog exceeds the supported size.")
    recommendation = None
    invalid_pairs = 0
    for path in sorted(pairs, key=lambda item: _version_key(PAIR_NAME.fullmatch(item.name).group(1)), reverse=True):
        try:
            recommendation = _read_pair(share, path, ui, backend, schema_id, installed)
            break
        except PairNotNewer:
            continue
        except (OSError, ValueError, UnicodeError, KeyError, TypeError, zipfile.BadZipFile):
            invalid_pairs += 1
            continue
    if include_supervisor:
        packages.extend(_catalog_supervisor(share, ui_directory, backend_directory, schema_id)["packages"])
    return {"packages": packages, "recommendation": recommendation, "invalidPairCount": invalid_pairs}


def _stage(share, cache, package_type, version, checksum):
    filename = f"NPI-{package_type}-v{version}.zip"
    if not PACKAGE_NAME.fullmatch(filename) or not HASH_PATTERN.fullmatch(checksum):
        raise ValueError("Invalid package selection.")
    package = Path(share) / filename
    if _checksum(package) != checksum:
        raise ValueError("Release checksum changed since catalog check.")
    staged = stage_typed_release(package, cache, checksum)
    manifest = read_typed_directory(staged)
    if (manifest["type"], manifest["version"]) != (package_type, version):
        raise ValueError("Package identity does not match selection.")
    return {"directory": str(staged)}


def _catalog_supervisor(share, ui_directory, backend_directory, schema_id):
    ui = read_typed_directory(ui_directory)
    backend = read_typed_directory(backend_directory)
    installed = _installed(ui)
    validate_pair(ui, backend, schema_id=schema_id, dependencies=installed)
    packages = []
    for package in sorted(Path(share).iterdir()):
        match = SUPERVISOR_NAME.fullmatch(package.name)
        if not match:
            continue
        if len(packages) >= 200:
            raise ValueError("Supervisor catalog exceeds the supported size.")
        version = match.group(1)
        item = {"type": "supervisor", "version": version, "checksum": "",
                "notes": "", "compatible": False, "reason": ""}
        try:
            if not package.is_file() or package.stat().st_size > MAX_BYTES:
                raise ValueError("Invalid supervisor package file.")
            checksum = _checksum(package)
            if digest(package) != checksum:
                raise ValueError("Supervisor package checksum mismatch.")
            manifest = verify_supervisor_archive(package)
            if manifest["version"] != version:
                raise ValueError("Supervisor package identity mismatch.")
            item["checksum"] = checksum
            item["notes"] = manifest["notes"]
            validate_supervisor_compatibility(
                manifest, schema_id=schema_id, ui_version=ui["version"],
                backend_version=backend["version"], dependencies=installed,
                python_version=sys.version_info[:2], controller_protocol=1)
            item["compatible"] = True
        except (OSError, ValueError, UnicodeError, KeyError, TypeError, zipfile.BadZipFile) as error:
            item["reason"] = str(error)[:512]
        packages.append(item)
    return {"packages": packages}


def _stage_supervisor(share, cache, version, checksum):
    check_version(version)
    if not isinstance(checksum, str) or not HASH_PATTERN.fullmatch(checksum):
        raise ValueError("Invalid supervisor selection checksum.")
    package = Path(share) / f"NPI-supervisor-v{version}.zip"
    if _checksum(package) != checksum:
        raise ValueError("Supervisor checksum changed since catalog check.")
    staged = stage_supervisor_release(package, cache, checksum)
    manifest = read_supervisor_directory(staged)
    if manifest["version"] != version:
        raise ValueError("Supervisor package identity mismatch.")
    return {"directory": str(staged)}


def _stage_pair(share, cache, version, checksum, ui_directory, backend_directory, schema_id):
    _version_key(version)
    if not isinstance(checksum, str) or not HASH_PATTERN.fullmatch(checksum):
        raise ValueError("Invalid pair selection checksum.")
    share = Path(share)
    ui = read_typed_directory(ui_directory)
    backend = read_typed_directory(backend_directory)
    package = share / f'NPI-App-v{version}.zip'
    if package.exists() or ui['type'] == 'app':
        if _version_key(version) <= max(_version_key(ui['version']), _version_key(backend['version'])):
            raise PairNotNewer('App version must be newer than the active release.')
        if _checksum(package) != checksum:
            raise ValueError('App checksum changed since catalog check.')
        directory = stage_typed_release(package, cache, checksum)
        manifest, _ = check_host_pair(directory, directory, schema_id)
        if (manifest['type'], manifest['version']) != ('app', version):
            raise ValueError('App identity mismatch.')
        return {'uiDirectory': str(directory), 'backendDirectory': str(directory)}
    pair = _read_pair(share, share / f"NPI-pair-v{version}.json", ui, backend,
                      schema_id, _installed(ui))
    if pair["checksum"] != checksum:
        raise ValueError("Pair descriptor changed since catalog check.")
    directories = [_stage(share, cache, kind, pair[kind]["version"], pair[kind]["checksum"])["directory"]
                   for kind in ("ui", "backend")]
    check_host_pair(*directories, schema_id)
    return {"uiDirectory": directories[0], "backendDirectory": directories[1]}


def _prune_apps(share, version, checksum, schema_id):
    share = Path(share)
    versions = _app_versions(share)
    if not versions or versions[0] != version:
        raise ValueError('Share changed; cleanup skipped.')
    current = share / f'NPI-App-v{version}.zip'
    if _checksum(current) != checksum or digest(current) != checksum:
        raise ValueError('Active App checksum changed; cleanup skipped.')
    installed = _installed(verify_typed_archive(current))
    if len(versions) > 1:
        previous = versions[1]
        _read_app(share / f'NPI-App-v{previous}.zip', previous, schema_id, installed)
        cutoff = _version_key(previous)
    else:
        legacy = [match.group(1) for path in share.iterdir() if (match := PAIR_NAME.fullmatch(path.name))
                  and _version_key(match.group(1)) < _version_key(version)]
        if not legacy:
            return {'removed': 0}
        previous = max(legacy, key=_version_key)
        descriptor = share / f'NPI-pair-v{previous}.json'
        pair = _read_pair(share, descriptor, None, None, schema_id, installed)
        cutoff = min(_version_key(previous), _version_key(pair['ui']['version']),
                     _version_key(pair['backend']['version']))
    removed = 0
    for path in share.iterdir():
        name = path.name.removesuffix('.sha256')
        match = APP_NAME.fullmatch(name) or PACKAGE_NAME.fullmatch(name) or PAIR_NAME.fullmatch(path.name)
        if match and _version_key(match.groups()[-1]) < cutoff and path.is_file() and not path.is_symlink():
            path.unlink()
            removed += 1
    return {'removed': removed}


def prune_apps(share, version, checksum, schema_id):
    return _worker('prune-apps', [str(share), version, checksum, schema_id], 30)


def _worker(operation, arguments, timeout):
    bootstrap = ("import sys;sys.path.insert(0,sys.argv.pop(1));"
                 "from src.web_update_engine import main;raise SystemExit(main())")
    command = [sys.executable, "-c", bootstrap, str(PROJECT), operation,
               json.dumps(arguments, ensure_ascii=True)]
    try:
        process = subprocess.run(command, cwd=str(PROJECT), capture_output=True,
                                 timeout=timeout, check=False)
    except subprocess.TimeoutExpired as error:
        raise TimeoutError("Release share operation timed out.") from error
    if len(process.stdout) > 4 * 1024 * 1024:
        raise ValueError("Release worker response exceeds size limit.")
    try:
        response = json.loads(process.stdout.decode("utf-8"))
    except (UnicodeError, ValueError) as error:
        raise RuntimeError("Release worker failed without a valid response.") from error
    if process.returncode or "error" in response:
        raise ValueError(response.get("error", "Release worker failed."))
    return response


def catalog(share, ui_directory, backend_directory, schema_id, timeout=30, include_supervisor=False):
    return _worker("catalog", [str(share), str(ui_directory),
                               str(backend_directory), schema_id, include_supervisor], timeout)


def stage(share, cache, package_type, version, checksum, timeout=30):
    return Path(_worker("stage", [str(share), str(cache), package_type, version,
                                  checksum], timeout)["directory"])


def stage_pair(share, cache, version, checksum, ui_directory, backend_directory, schema_id, timeout=30):
    result = _worker("stage-pair", [str(share), str(cache), version, checksum,
                                    str(ui_directory), str(backend_directory), schema_id], timeout)
    return Path(result["uiDirectory"]), Path(result["backendDirectory"])


def stage_supervisor(share, cache, version, checksum, timeout=30):
    result = _worker("supervisor-stage", [str(share), str(cache), version, checksum], timeout)
    return Path(result["directory"])


def compose(ui_directory, backend_directory, schema_id, deployments):
    """Create a fresh local composite, overlaying only trusted runtime modules."""
    ui, backend = check_host_pair(ui_directory, backend_directory, schema_id)
    deployments = local_path(deployments)
    deployments.mkdir(parents=True, exist_ok=True)
    target = deployments / (uuid.uuid4().hex)
    target.mkdir()
    try:
        for directory, manifest in {Path(ui_directory): ui, Path(backend_directory): backend}.items():
            for name in manifest["files"]:
                source = directory.joinpath(*name.split("/"))
                destination = target.joinpath(*name.split("/"))
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)
        for name in STABLE_MODULES:
            source = PROJECT / "src" / name
            if not source.is_file():
                raise ValueError(f"Stable runtime module is missing: {name}")
            shutil.copyfile(source, target / "src" / name)
        return target
    except Exception:
        shutil.rmtree(target)
        raise


def main():
    try:
        operation, raw = sys.argv[1:]
        arguments = json.loads(raw)
        if operation == "catalog":
            result = _catalog(*arguments)
        elif operation == 'prune-apps':
            result = _prune_apps(*arguments)
        elif operation == "stage":
            result = _stage(*arguments)
        elif operation == "stage-pair":
            result = _stage_pair(*arguments)
        elif operation == "supervisor-stage":
            result = _stage_supervisor(*arguments)
        else:
            raise ValueError("Unknown release worker operation.")
        print(json.dumps(result, ensure_ascii=True))
    except Exception as error:
        print(json.dumps({"error": str(error)[:1024]}, ensure_ascii=True))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
