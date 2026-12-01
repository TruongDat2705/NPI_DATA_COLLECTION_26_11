import argparse
from datetime import datetime, timezone
import json
from pathlib import Path, PurePosixPath
import sqlite3
import stat
import sys
import tempfile
import zipfile

MAX_BACKUP_ENTRIES = 50000
MAX_BACKUP_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
MAX_BACKUP_COMPRESSION_RATIO = 100
BACKUP_RATIO_THRESHOLD_BYTES = 10 * 1024 * 1024

PROJECT_ROOT_PATH = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT_PATH) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT_PATH))

from src.database import DATABASE_PATH, PROJECT_ROOT


DEFAULT_BACKUP_DIRECTORY = PROJECT_ROOT / "backups"
RUNTIME_DIRECTORIES = ("config", "storage")


def create_backup(database_path, project_root, backup_directory):
    database_path = Path(database_path)
    project_root = Path(project_root)
    backup_directory = Path(backup_directory)
    if not database_path.is_file():
        raise FileNotFoundError(f"Database file not found: {database_path}")
    for directory in RUNTIME_DIRECTORIES:
        if not (project_root / directory).is_dir():
            raise FileNotFoundError(
                f"Runtime directory not found: {project_root / directory}"
            )

    backup_directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    archive_path = backup_directory / f"npi-backup-{timestamp}.zip"
    if archive_path.exists():
        raise FileExistsError(f"Backup already exists: {archive_path}")

    with tempfile.TemporaryDirectory(prefix="npi-backup-") as temporary:
        snapshot_path = Path(temporary) / "npi_requests.db"
        source = sqlite3.connect(f"file:{database_path.resolve().as_posix()}?mode=ro", uri=True)
        destination = sqlite3.connect(snapshot_path)
        try:
            source.backup(destination)
        finally:
            destination.close()
            source.close()

        manifest = {
            "createdAtUtc": datetime.now(timezone.utc).isoformat(),
            "database": "data/npi_requests.db",
            "runtimeDirectories": list(RUNTIME_DIRECTORIES),
            "databaseSource": str(database_path.resolve()),
            "projectRoot": str(project_root.resolve()),
            "policy": "The database and all files under config/ and storage/ are backed up.",
        }
        with zipfile.ZipFile(archive_path, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(snapshot_path, "data/npi_requests.db")
            for directory in RUNTIME_DIRECTORIES:
                runtime_path = project_root / directory
                for file_path in sorted(runtime_path.rglob("*")):
                    if file_path.is_file():
                        archive.write(
                            file_path,
                            file_path.relative_to(project_root).as_posix(),
                        )
            archive.writestr("manifest.json", json.dumps(manifest, indent=2))
    verify_backup(archive_path)
    return archive_path


def verify_backup(archive_path):
    archive_path = Path(archive_path)
    with zipfile.ZipFile(archive_path, "r") as archive:
        bad_member = archive.testzip()
        if bad_member:
            raise ValueError(f"Corrupt backup member: {bad_member}")
        required = {"data/npi_requests.db", "manifest.json"}
        missing = required - set(archive.namelist())
        if missing:
            raise ValueError(f"Backup is missing required entries: {', '.join(sorted(missing))}")
        with tempfile.TemporaryDirectory(prefix="npi-backup-verify-") as temporary:
            database_path = Path(temporary) / "npi_requests.db"
            database_path.write_bytes(archive.read("data/npi_requests.db"))
            connection = sqlite3.connect(f"file:{database_path.as_posix()}?mode=ro", uri=True)
            try:
                result = connection.execute("PRAGMA integrity_check").fetchone()[0]
            finally:
                connection.close()
            if result != "ok":
                raise ValueError(f"SQLite integrity check failed: {result}")
    return True


def restore_backup(archive_path, destination):
    archive_path = Path(archive_path)
    destination = Path(destination).resolve()
    database_path = destination / "data" / "npi_requests.db"
    runtime_paths = [
        destination / directory
        for directory in RUNTIME_DIRECTORIES
    ]
    if database_path.exists() or any(path.exists() for path in runtime_paths):
        raise FileExistsError(
            "Restore destination already contains a database, config, or storage. "
            "Choose an empty destination to avoid overwriting data."
        )
    verify_backup(archive_path)
    destination.mkdir(parents=True, exist_ok=True)
    for path in runtime_paths:
        path.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path, "r") as archive:
        infos = archive.infolist()
        if len(infos) > MAX_BACKUP_ENTRIES:
            raise ValueError("Backup archive contains too many entries.")
        total_uncompressed = 0
        members = []
        for info in infos:
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise ValueError(f"Unsafe symlink in backup: {info.filename}")
            if "\\" in info.filename or "\x00" in info.filename:
                raise ValueError(f"Unsafe path in backup: {info.filename}")
            relative = PurePosixPath(info.filename)
            if (
                not relative.parts
                or relative.is_absolute()
                or ".." in relative.parts
                or ":" in relative.parts[0]
            ):
                raise ValueError(f"Unsafe path in backup: {info.filename}")
            if info.file_size < 0 or info.compress_size < 0:
                raise ValueError(f"Invalid size in backup: {info.filename}")
            total_uncompressed += info.file_size
            if total_uncompressed > MAX_BACKUP_TOTAL_BYTES:
                raise ValueError("Backup archive exceeds maximum safe restore size.")
            if info.file_size > BACKUP_RATIO_THRESHOLD_BYTES and (
                info.compress_size == 0
                or (info.file_size / info.compress_size) > MAX_BACKUP_COMPRESSION_RATIO
            ):
                raise ValueError(f"Unsafe compression ratio in backup: {info.filename}")
            if info.filename == "manifest.json":
                continue
            if info.filename != "data/npi_requests.db" and not any(
                info.filename.startswith(f"{directory}/")
                for directory in RUNTIME_DIRECTORIES
            ):
                raise ValueError(f"Unexpected path in backup: {info.filename}")
            target_path = (destination / Path(*relative.parts)).resolve()
            if not target_path.is_relative_to(destination):
                raise ValueError(f"Unsafe path in backup: {info.filename}")
            members.append(info)
        archive.extractall(destination, members=members)
        return database_path, destination / "storage"


def main():
    parser = argparse.ArgumentParser(
        description="Back up or verify/restore the NPI database and runtime files."
    )
    parser.add_argument("action", choices=("backup", "verify", "restore"))
    parser.add_argument("archive", nargs="?", type=Path)
    parser.add_argument("--database", type=Path, default=DATABASE_PATH)
    parser.add_argument("--project-root", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--output-directory", type=Path, default=DEFAULT_BACKUP_DIRECTORY)
    parser.add_argument("--restore-to", type=Path)
    arguments = parser.parse_args()

    if arguments.action == "backup":
        archive_path = create_backup(
            arguments.database,
            arguments.project_root,
            arguments.output_directory,
        )
        print(f"Backup created and verified: {archive_path}")
    elif arguments.action == "verify":
        if arguments.archive is None:
            parser.error("verify requires a backup archive path.")
        verify_backup(arguments.archive)
        print(f"Backup verified: {arguments.archive}")
    else:
        if arguments.archive is None or arguments.restore_to is None:
            parser.error("restore requires an archive path and --restore-to destination.")
        database_path, storage_path = restore_backup(
            arguments.archive,
            arguments.restore_to,
        )
        print(f"Restored database: {database_path}")
        print(f"Restored runtime files: {storage_path.parent / 'config'} and {storage_path}")
        print("The restore destination is separate; switch the application to it only after reviewing the restored data.")


if __name__ == "__main__":
    main()
