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
import uuid
import zipfile

from scripts.release_app import HASH_PATTERN, MAX_BYTES, digest, local_path
from src.release_packages import (check_host_pair, read_typed_directory,
                                  stage_typed_release, validate_pair,
                                  verify_typed_archive)


PACKAGE_NAME = re.compile(r"NPI-(ui|backend)-v((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))\.zip")
STABLE_MODULES = ("host_control.py", "supervised_runtime.py", "update_maintenance.py")
PROJECT = Path(__file__).resolve().parents[1]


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
        return {"archive": str(archive_path), "secret": str(secret_path)}
    finally:
        for path in (snapshot, Path(str(snapshot) + "-wal"), Path(str(snapshot) + "-shm")):
            if path.exists():
                path.unlink()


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


def _catalog(share, ui_directory, backend_directory, schema_id):
    share = Path(share)
    ui = read_typed_directory(ui_directory)
    backend = read_typed_directory(backend_directory)
    installed = _installed(ui)
    packages = []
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
    return {"packages": packages}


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


def _worker(operation, arguments, timeout):
    command = [sys.executable, "-m", "src.web_update_engine", operation,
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


def catalog(share, ui_directory, backend_directory, schema_id, timeout=30):
    return _worker("catalog", [str(share), str(ui_directory),
                               str(backend_directory), schema_id], timeout)


def stage(share, cache, package_type, version, checksum, timeout=30):
    return Path(_worker("stage", [str(share), str(cache), package_type, version,
                                  checksum], timeout)["directory"])


def compose(ui_directory, backend_directory, schema_id, deployments):
    """Create a fresh local composite, overlaying only trusted runtime modules."""
    ui, backend = check_host_pair(ui_directory, backend_directory, schema_id)
    deployments = local_path(deployments)
    deployments.mkdir(parents=True, exist_ok=True)
    target = deployments / (uuid.uuid4().hex)
    target.mkdir()
    try:
        for directory, manifest in ((Path(ui_directory), ui),
                                    (Path(backend_directory), backend)):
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
        elif operation == "stage":
            result = _stage(*arguments)
        else:
            raise ValueError("Unknown release worker operation.")
        print(json.dumps(result, ensure_ascii=True))
    except Exception as error:
        print(json.dumps({"error": str(error)[:1024]}, ensure_ascii=True))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
