import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import subprocess
import sys
import zipfile

PROJECT_ROOT_PATH = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT_PATH) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT_PATH))

from scripts.apply_release import (
    ALLOWED_CODE_DIRS,
    ALLOWED_ROOT_FILES,
    VERSION_RE,
    is_allowed_code_rel_path,
    sha256_bytes,
    sha256_file,
)


def _git_metadata(project_root):
    try:
        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=str(project_root),
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        status_output = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=str(project_root),
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown", []

    uncommitted = []
    for line in status_output.splitlines():
        if len(line) < 4:
            continue
        rel_path = line[3:].strip().strip('"').replace("\\", "/")
        if " -> " in rel_path:
            rel_path = rel_path.split(" -> ", 1)[1].strip('"')
        if is_allowed_code_rel_path(rel_path):
            uncommitted.append(rel_path)
    return revision or "unknown", sorted(set(uncommitted))


def _collect_allowlisted_files(project_root):
    root = Path(project_root).resolve()
    collected = {}
    for root_file in ALLOWED_ROOT_FILES:
        candidate = root / root_file
        if candidate.is_file() and not candidate.is_symlink():
            collected[root_file] = candidate
    for code_dir in ALLOWED_CODE_DIRS:
        dir_path = root / code_dir
        if not dir_path.is_dir() or dir_path.is_symlink():
            continue
        for file_path in sorted(dir_path.rglob("*")):
            if file_path.is_symlink() or not file_path.is_file():
                continue
            rel_posix = file_path.relative_to(root).as_posix()
            if is_allowed_code_rel_path(rel_posix):
                collected[rel_posix] = file_path
    return dict(sorted(collected.items()))


def _build_release_notes(version, source_revision, requirements_list):
    req_summary = ", ".join(requirements_list) if requirements_list else "None"
    return (
        f"# NPI Data Collection Release v{version}\n\n"
        f"- Source revision: `{source_revision}`\n"
        f"- Tested Python: `{platform.python_version()}`\n"
        f"- Requirements: `{req_summary}`\n"
        "- Migrations: Idempotent SQLite migrations run automatically at server startup.\n"
        "- Preserved on update: `data/`, `storage/`, `config/`, `backups/`, `data/secret_key.txt`, `.venv/`, `python_portable/`.\n\n"
        "## Update command\n\n"
        "```powershell\n"
        f"python scripts\\apply_release.py update release\\NPI-v{version}.zip --host <server-ip> --port 9172\n"
        "```\n\n"
        "## Rollback command\n\n"
        "```powershell\n"
        "python scripts\\apply_release.py rollback backups\\code-backup-v<old>-<timestamp> --host <server-ip> --port 9172\n"
        "```\n"
    )


def build_release(version=None, output_dir=None, project_root=None):
    root = Path(project_root or PROJECT_ROOT_PATH).resolve()
    if version is None:
        version_file = root / "VERSION"
        if not version_file.is_file():
            raise FileNotFoundError(f"VERSION file not found in {root}")
        version = version_file.read_text(encoding="utf-8").strip()
    version = str(version).strip()
    if not VERSION_RE.fullmatch(version):
        raise ValueError(f"Version must match MAJOR.MINOR.PATCH: {version!r}")

    target_output_dir = Path(output_dir or (root / "release")).resolve()
    target_output_dir.mkdir(parents=True, exist_ok=True)
    archive_path = target_output_dir / f"NPI-v{version}.zip"
    checksum_path = target_output_dir / f"NPI-v{version}.zip.sha256"
    if archive_path.exists():
        raise FileExistsError(
            f"Release archive already exists and cannot be overwritten: {archive_path}"
        )

    collected = _collect_allowlisted_files(root)
    if not collected:
        raise ValueError("No allowlisted code files found to package.")

    req_file = root / "requirements.txt"
    requirements_list = (
        [
            line.strip()
            for line in req_file.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        if req_file.is_file()
        else []
    )
    source_revision, uncommitted_code_files = _git_metadata(root)

    file_entries = {}
    with zipfile.ZipFile(archive_path, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for rel_posix, source_path in collected.items():
            if rel_posix == "VERSION":
                content = f"{version}\n".encode("utf-8")
                archive.writestr("VERSION", content)
            else:
                content = source_path.read_bytes()
                archive.write(source_path, rel_posix)
            file_entries[rel_posix] = {
                "sha256": sha256_bytes(content),
                "size": len(content),
            }

        if "VERSION" not in file_entries:
            version_bytes = f"{version}\n".encode("utf-8")
            archive.writestr("VERSION", version_bytes)
            file_entries["VERSION"] = {
                "sha256": sha256_bytes(version_bytes),
                "size": len(version_bytes),
            }

        manifest = {
            "version": version,
            "builtAtUtc": datetime.now(timezone.utc).isoformat(),
            "sourceRevision": source_revision,
            "uncommittedCodeFiles": uncommitted_code_files,
            "testedPythonVersion": platform.python_version(),
            "requirements": requirements_list,
            "migrationNotes": (
                "Idempotent SQLite schema migrations execute automatically on startup "
                "via ensure_core_schema, ensure_account_deletion_schema, "
                "ensure_activity_schema, and ensure_session_management_schema."
            ),
            "preservedPaths": [
                "data",
                "storage",
                "config",
                "backups",
                ".venv",
                "python_portable",
                "wheels",
            ],
            "files": dict(sorted(file_entries.items())),
        }
        archive.writestr("manifest.json", json.dumps(manifest, indent=2))
        archive.writestr(
            "RELEASE_NOTES.md",
            _build_release_notes(version, source_revision, requirements_list),
        )

    archive_sha256 = sha256_file(archive_path)
    checksum_path.write_text(
        f"{archive_sha256}  {archive_path.name}\n",
        encoding="utf-8",
    )
    return archive_path, checksum_path, archive_sha256


def main():
    parser = argparse.ArgumentParser(
        description="Build an allowlisted, versioned NPI server release ZIP."
    )
    parser.add_argument("--version", default=None)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--project-root", type=Path, default=PROJECT_ROOT_PATH)
    args = parser.parse_args()

    archive_path, checksum_path, archive_sha256 = build_release(
        version=args.version,
        output_dir=args.output_dir,
        project_root=args.project_root,
    )
    print(f"Release package created: {archive_path}")
    print(f"SHA-256 file: {checksum_path}")
    print(f"SHA-256: {archive_sha256}")


if __name__ == "__main__":
    main()
