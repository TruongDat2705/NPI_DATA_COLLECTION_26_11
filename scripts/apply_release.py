import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import zipfile


VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")

ALLOWED_CODE_DIRS = (
    "app",
    "src",
    "static",
    "scripts",
    "docs",
    ".github/instructions",
)
ALLOWED_ROOT_FILES = (
    "VERSION",
    "server.py",
    "requirements.txt",
    "run_demo.bat",
    "run_lan_http.bat",
    "README.md",
    "PROJECT_CONTEXT.md",
)
METADATA_FILES = ("manifest.json", "RELEASE_NOTES.md")

FORBIDDEN_TOP_DIRS = frozenset({
    "data",
    "storage",
    "config",
    "backups",
    "release",
    ".git",
    ".venv",
    "python_portable",
    "wheels",
    "node_modules",
    "src-tauri",
})
FORBIDDEN_SUFFIXES = (
    ".db",
    ".db-wal",
    ".db-shm",
    ".key",
    ".pem",
    ".pfx",
    ".p12",
    ".exe",
)
SKIPPED_BASENAMES = frozenset({"Thumbs.db", ".DS_Store"})

MAX_RELEASE_ENTRIES = 5000
MAX_RELEASE_TOTAL_BYTES = 200 * 1024 * 1024
MAX_RELEASE_COMPRESSION_RATIO = 100
RATIO_THRESHOLD_BYTES = 1 * 1024 * 1024

PROJECT_ROOT_PATH = Path(__file__).resolve().parents[1]


def is_forbidden_rel_path(rel_posix):
    parts = PurePosixPath(rel_posix).parts
    if not parts:
        return True
    if parts[0].lower() in FORBIDDEN_TOP_DIRS:
        return True
    name = parts[-1]
    lower_name = name.lower()
    if lower_name.startswith(".env") and lower_name != ".env.example":
        return True
    if lower_name.endswith(FORBIDDEN_SUFFIXES):
        return True
    if "__pycache__" in parts or lower_name.endswith((".pyc", ".pyo", ".tmp")):
        return True
    if name.startswith("~$") or name in SKIPPED_BASENAMES:
        return True
    return False


def is_allowed_code_rel_path(rel_posix):
    if is_forbidden_rel_path(rel_posix):
        return False
    if rel_posix in ALLOWED_ROOT_FILES:
        return True
    return any(
        rel_posix == prefix or rel_posix.startswith(prefix + "/")
        for prefix in ALLOWED_CODE_DIRS
    )


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_zip_member_path(filename):
    if "\\" in filename or "\x00" in filename:
        raise ValueError(f"Unsafe path in release archive: {filename}")
    relative = PurePosixPath(filename)
    if (
        not relative.parts
        or relative.is_absolute()
        or ".." in relative.parts
        or "." in relative.parts
        or any(":" in part for part in relative.parts)
    ):
        raise ValueError(f"Unsafe path in release archive: {filename}")
    return relative.as_posix()


def verify_release_archive(archive_path):
    archive_path = Path(archive_path)
    if not archive_path.is_file():
        raise FileNotFoundError(f"Release archive not found: {archive_path}")

    checksum_path = archive_path.with_name(archive_path.name + ".sha256")
    if checksum_path.is_file():
        expected_zip_hash = checksum_path.read_text(encoding="utf-8").strip().split()[0].lower()
        actual_zip_hash = sha256_file(archive_path).lower()
        if expected_zip_hash != actual_zip_hash:
            raise ValueError(
                f"Archive SHA-256 mismatch against {checksum_path.name}."
            )

    with zipfile.ZipFile(archive_path, "r") as archive:
        bad_member = archive.testzip()
        if bad_member:
            raise ValueError(f"Corrupt release archive member: {bad_member}")

        infos = archive.infolist()
        if len(infos) > MAX_RELEASE_ENTRIES:
            raise ValueError("Release archive contains too many entries.")

        names = {info.filename for info in infos if not info.is_dir()}
        for required in METADATA_FILES:
            if required not in names:
                raise ValueError(f"Release archive is missing {required}.")

        try:
            manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("Release manifest.json is invalid.") from error

        version = str(manifest.get("version") or "").strip()
        if not VERSION_RE.fullmatch(version):
            raise ValueError(f"Invalid release manifest version: {version!r}")

        manifest_files = manifest.get("files")
        if not isinstance(manifest_files, dict) or not manifest_files:
            raise ValueError("Release manifest.json has no packaged file entries.")

        total_uncompressed = 0
        seen_code_files = set()
        for info in infos:
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise ValueError(f"Unsafe symlink in release archive: {info.filename}")
            rel_posix = _validate_zip_member_path(info.filename)
            if info.is_dir():
                continue
            if info.file_size < 0 or info.compress_size < 0:
                raise ValueError(f"Invalid member size in release archive: {rel_posix}")
            total_uncompressed += info.file_size
            if total_uncompressed > MAX_RELEASE_TOTAL_BYTES:
                raise ValueError("Release archive exceeds maximum safe uncompressed size.")
            if info.file_size > RATIO_THRESHOLD_BYTES and (
                info.compress_size == 0
                or (info.file_size / info.compress_size) > MAX_RELEASE_COMPRESSION_RATIO
            ):
                raise ValueError(f"Unsafe compression ratio in release archive: {rel_posix}")

            if rel_posix in METADATA_FILES:
                continue

            if not is_allowed_code_rel_path(rel_posix):
                raise ValueError(f"Disallowed path in release archive: {rel_posix}")

            expected_entry = manifest_files.get(rel_posix)
            if not isinstance(expected_entry, dict):
                raise ValueError(f"Unmanifested file in release archive: {rel_posix}")

            content = archive.read(info.filename)
            if len(content) != info.file_size:
                raise ValueError(f"Size mismatch for {rel_posix}.")
            if (
                expected_entry.get("size") != len(content)
                or str(expected_entry.get("sha256") or "").lower() != sha256_bytes(content).lower()
            ):
                raise ValueError(f"Hash verification failed for {rel_posix}.")
            seen_code_files.add(rel_posix)

        missing_from_zip = set(manifest_files.keys()) - seen_code_files
        if missing_from_zip:
            raise ValueError(
                "Manifest entries missing from archive: "
                + ", ".join(sorted(missing_from_zip)[:5])
            )

    return manifest


def _acquire_update_lock(target_dir):
    lock_path = Path(target_dir) / ".npi_update.lock"
    fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.write(fd, f"pid={os.getpid()}\n".encode("ascii"))
    finally:
        os.close(fd)
    return lock_path


def _ensure_port_stopped(host, port):
    try:
        with socket.create_connection((host, int(port)), timeout=1):
            pass
    except OSError:
        return
    raise RuntimeError(
        f"Server appears to be running on {host}:{port}. "
        "Stop the NPI server cleanly before running update or rollback."
    )


def _resolve_runtime_root(target_dir):
    configured = os.getenv("NPI_APP_ROOT", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(target_dir).resolve()


def _verify_existing_database(runtime_root):
    db_path = Path(runtime_root) / "data" / "npi_requests.db"
    if not db_path.is_file():
        raise FileNotFoundError(
            f"Existing database not found: {db_path}. "
            "Refusing to initialize a blank database during update."
        )
    connection = sqlite3.connect(
        f"file:{db_path.resolve().as_posix()}?mode=ro",
        uri=True,
    )
    try:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        connection.close()
    if integrity != "ok":
        raise ValueError(f"Existing database failed integrity check: {integrity}")
    return db_path


def _load_create_backup(target_dir):
    candidate = Path(target_dir) / "scripts" / "backup_data.py"
    if candidate.is_file():
        spec = importlib.util.spec_from_file_location("npi_target_backup_data", candidate)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.create_backup
    if str(PROJECT_ROOT_PATH) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT_PATH))
    from scripts.backup_data import create_backup
    return create_backup


def _iter_existing_allowlisted_files(target_dir):
    target_root = Path(target_dir).resolve()
    for root_file in ALLOWED_ROOT_FILES:
        candidate = target_root / root_file
        if candidate.is_file() and not candidate.is_symlink():
            yield root_file, candidate
    for code_dir in ALLOWED_CODE_DIRS:
        dir_path = target_root / code_dir
        if not dir_path.is_dir() or dir_path.is_symlink():
            continue
        for file_path in sorted(dir_path.rglob("*")):
            if file_path.is_symlink() or not file_path.is_file():
                continue
            rel_posix = file_path.relative_to(target_root).as_posix()
            if is_allowed_code_rel_path(rel_posix):
                yield rel_posix, file_path


def _copy_file_safely(source_path, target_root, rel_posix):
    target_root = Path(target_root).resolve()
    parts = PurePosixPath(rel_posix).parts
    cursor = target_root
    for segment in parts[:-1]:
        cursor = cursor / segment
        if cursor.is_symlink():
            raise ValueError(f"Refusing to follow symlink directory: {cursor}")
        cursor.mkdir(parents=True, exist_ok=True)
    destination = (target_root / Path(*parts)).resolve()
    if not destination.is_relative_to(target_root) or destination.is_symlink():
        raise ValueError(f"Refusing unsafe destination path: {destination}")
    shutil.copy2(source_path, destination)


def _read_version_text(target_dir):
    version_file = Path(target_dir) / "VERSION"
    if version_file.is_file():
        return version_file.read_text(encoding="utf-8").strip() or "unknown"
    return "unknown"


def update_from_release(
    archive_path,
    target_dir,
    host="127.0.0.1",
    port=9172,
    skip_port_check=False,
    skip_deps=False,
):
    target_root = Path(target_dir).resolve()
    if not target_root.is_dir():
        raise FileNotFoundError(f"Target directory not found: {target_root}")

    manifest = verify_release_archive(archive_path)
    lock_path = _acquire_update_lock(target_root)
    try:
        if not skip_port_check:
            _ensure_port_stopped(host, port)

        runtime_root = _resolve_runtime_root(target_root)
        db_path = _verify_existing_database(runtime_root)

        create_backup = _load_create_backup(target_root)
        backup_dir = target_root / "backups"
        data_backup_path = create_backup(db_path, runtime_root, backup_dir)

        old_version = _read_version_text(target_root)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        code_backup_dir = backup_dir / f"code-backup-v{old_version}-{timestamp}"
        code_backup_dir.mkdir(parents=True, exist_ok=False)
        for rel_posix, source_file in _iter_existing_allowlisted_files(target_root):
            _copy_file_safely(source_file, code_backup_dir, rel_posix)
        (code_backup_dir / "backup_meta.json").write_text(
            json.dumps({
                "previousVersion": old_version,
                "targetVersion": manifest["version"],
                "createdAtUtc": datetime.now(timezone.utc).isoformat(),
                "dataBackupArchive": str(data_backup_path),
            }, indent=2),
            encoding="utf-8",
        )

        old_requirements = ""
        req_path = target_root / "requirements.txt"
        if req_path.is_file():
            old_requirements = req_path.read_text(encoding="utf-8")

        with tempfile.TemporaryDirectory(prefix="npi-stage-") as stage_tmp:
            stage_root = Path(stage_tmp).resolve()
            staged_files = []
            with zipfile.ZipFile(archive_path, "r") as archive:
                for rel_posix in sorted(manifest["files"].keys()):
                    content = archive.read(rel_posix)
                    staged_path = (stage_root / Path(*PurePosixPath(rel_posix).parts)).resolve()
                    if not staged_path.is_relative_to(stage_root):
                        raise ValueError(f"Unsafe staged path: {rel_posix}")
                    staged_path.parent.mkdir(parents=True, exist_ok=True)
                    staged_path.write_bytes(content)
                    staged_files.append((rel_posix, staged_path))

            for rel_posix, staged_path in staged_files:
                _copy_file_safely(staged_path, target_root, rel_posix)

        new_requirements = req_path.read_text(encoding="utf-8") if req_path.is_file() else ""
        deps_updated = False
        if not skip_deps and new_requirements and new_requirements != old_requirements:
            cmd = [sys.executable, "-m", "pip", "install", "-r", str(req_path)]
            wheels_dir = target_root / "wheels"
            if wheels_dir.is_dir():
                cmd.extend(["--no-index", "--find-links", str(wheels_dir)])
            subprocess.run(cmd, check=True)
            deps_updated = True

        return {
            "previousVersion": old_version,
            "newVersion": manifest["version"],
            "dataBackupArchive": data_backup_path,
            "codeBackupDirectory": code_backup_dir,
            "depsUpdated": deps_updated,
        }
    finally:
        lock_path.unlink(missing_ok=True)


def rollback_from_backup(
    code_backup_dir,
    target_dir,
    host="127.0.0.1",
    port=9172,
    skip_port_check=False,
):
    target_root = Path(target_dir).resolve()
    backup_root = Path(code_backup_dir).resolve()
    if not target_root.is_dir():
        raise FileNotFoundError(f"Target directory not found: {target_root}")
    if not backup_root.is_dir():
        raise FileNotFoundError(f"Code backup directory not found: {backup_root}")

    lock_path = _acquire_update_lock(target_root)
    try:
        if not skip_port_check:
            _ensure_port_stopped(host, port)

        restored_files = []
        for file_path in sorted(backup_root.rglob("*")):
            if file_path.is_symlink() or not file_path.is_file():
                continue
            rel_posix = file_path.relative_to(backup_root).as_posix()
            if rel_posix == "backup_meta.json":
                continue
            if not is_allowed_code_rel_path(rel_posix):
                raise ValueError(f"Unsafe path in code backup directory: {rel_posix}")
            _copy_file_safely(file_path, target_root, rel_posix)
            restored_files.append(rel_posix)

        if not restored_files:
            raise ValueError("Code backup directory contains no restorable code files.")

        return {
            "restoredVersion": _read_version_text(target_root),
            "restoredCount": len(restored_files),
        }
    finally:
        lock_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(
        description="Verify, apply, or roll back a versioned NPI server release ZIP."
    )
    subparsers = parser.add_subparsers(dest="action", required=True)

    verify_parser = subparsers.add_parser("verify")
    verify_parser.add_argument("archive", type=Path)

    update_parser = subparsers.add_parser("update")
    update_parser.add_argument("archive", type=Path)
    update_parser.add_argument("--target", type=Path, default=PROJECT_ROOT_PATH)
    update_parser.add_argument("--host", default="127.0.0.1")
    update_parser.add_argument("--port", type=int, default=9172)
    update_parser.add_argument("--skip-port-check", action="store_true")
    update_parser.add_argument("--skip-deps", action="store_true")

    rollback_parser = subparsers.add_parser("rollback")
    rollback_parser.add_argument("code_backup_dir", type=Path)
    rollback_parser.add_argument("--target", type=Path, default=PROJECT_ROOT_PATH)
    rollback_parser.add_argument("--host", default="127.0.0.1")
    rollback_parser.add_argument("--port", type=int, default=9172)
    rollback_parser.add_argument("--skip-port-check", action="store_true")

    args = parser.parse_args()
    if args.action == "verify":
        manifest = verify_release_archive(args.archive)
        print(
            f"Release verified: v{manifest['version']} "
            f"({len(manifest['files'])} files)"
        )
    elif args.action == "update":
        result = update_from_release(
            args.archive,
            args.target,
            host=args.host,
            port=args.port,
            skip_port_check=args.skip_port_check,
            skip_deps=args.skip_deps,
        )
        print(
            f"Updated from v{result['previousVersion']} to v{result['newVersion']}.\n"
            f"Data backup: {result['dataBackupArchive']}\n"
            f"Code backup: {result['codeBackupDirectory']}\n"
            f"Dependencies updated: {result['depsUpdated']}"
        )
    else:
        result = rollback_from_backup(
            args.code_backup_dir,
            args.target,
            host=args.host,
            port=args.port,
            skip_port_check=args.skip_port_check,
        )
        print(
            f"Rolled back code to v{result['restoredVersion']} "
            f"({result['restoredCount']} files). Runtime data/config/storage untouched."
        )


if __name__ == "__main__":
    main()
