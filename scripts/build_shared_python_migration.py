"""Build a reviewed offline shared-Python migration bundle."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from scripts.build_supervisor_controller_bundle import _read_file
from scripts.migrate_shared_python import BUNDLE_MODULES, TOOLING_FILES, UNCHANGED_FILES, _validate_expected_active
from scripts.release_app import MAX_BYTES, digest, local_path
from src.release_packages import _is_link, validate_pair, verify_typed_archive
from src.web_update_engine import _checksum, _installed, _version_key


FRESH_HASH = "53d45408eeaa15cbdd1c041d7b8838dabe6cddcca3d98acd95c98f17d1703a8d"
CONTROLLER_HASH = "b6871e3fdcd8ba886dc587ee10104c121fc49061aea68d2f4fe7831b6b1896e6"
FRESH_FILES = ("scripts/release_app.py", "src/supervised_runtime.py", "src/update_maintenance.py")


def build_bundle(source, fresh, controller, app, manager, output, expected_active, notes, tests,
                 baseline_hashes=(FRESH_HASH, CONTROLLER_HASH), source_revision=None):
    if not isinstance(notes, str) or not notes.strip() or not isinstance(tests, str) or not tests.strip():
        raise ValueError("Review notes and actual test results are required.")
    _validate_expected_active(expected_active, expected_active)
    source, fresh, controller, app, manager, output = map(local_path, (source, fresh, controller, app, manager, output))
    if any(_is_link(path) for path in (fresh, controller, app, manager)):
        raise ValueError("Bundle inputs cannot be links or junctions.")
    if output.is_relative_to(source / "scripts") or output.is_relative_to(source / "src"):
        raise ValueError("Bundle output cannot be inside source tooling.")
    if tuple(digest(path) for path in (fresh, controller)) != tuple(baseline_hashes):
        raise ValueError("Reviewed baseline archive checksum mismatch.")
    if app.stat().st_size > MAX_BYTES or digest(app) != _checksum(app):
        raise ValueError("App archive checksum mismatch.")
    manifest = verify_typed_archive(app)
    if manifest["type"] != "app" or manifest["python"] != [3, 15]:
        raise ValueError("Migration requires a Python 3.15 App release.")
    validate_pair(manifest, manifest, schema_id=manifest["schemaId"], dependencies=_installed(manifest))
    if any(_version_key(manifest["version"]) <= _version_key(expected_active[key]) for key in ("ui", "backend")):
        raise ValueError("App release must be newer than the reviewed baseline.")
    if manager.stat().st_size > MAX_BYTES or manager.read_bytes()[:2] != b"MZ":
        raise ValueError("A Windows Host Manager executable is required.")
    files = {name: _read_file(source, name) for name in BUNDLE_MODULES}
    files["NPI_Migrate.bat"] = _read_file(source, "packaging/migrate_shared_python.bat")
    files["NPI Host Manager.exe"] = manager.read_bytes()
    files["app.zip"] = app.read_bytes()
    with zipfile.ZipFile(fresh) as old_fresh, zipfile.ZipFile(controller) as old_controller:
        host_files = {name: hashlib.sha256(old_fresh.read(name)).hexdigest() for name in FRESH_FILES}
        host_files.update({name: hashlib.sha256(old_controller.read("payload/" + name)).hexdigest()
                           for name in UNCHANGED_FILES if name not in FRESH_FILES})
        tooling = {}
        for name in TOOLING_FILES:
            data = _read_file(source, name)
            files["payload/" + name] = data
            tooling[name] = {"before": hashlib.sha256(old_controller.read("payload/" + name)).hexdigest(),
                             "after": hashlib.sha256(data).hexdigest()}
    migration = {"format": 1, "version": manifest["version"], "appChecksum": digest(app),
                 "expectedActive": expected_active, "hostFiles": host_files, "tooling": tooling}
    files["migration.json"] = json.dumps(migration, indent=2).encode("utf-8")
    revision = source_revision or subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    changes = "" if source_revision else subprocess.check_output(
        ["git", "-C", str(source), "status", "--porcelain"], text=True).strip()
    metadata = {"format": 1, "type": "shared-python-migration", "version": manifest["version"],
                "sourceRevision": revision, "workingTreeChanges": changes,
                "createdAtUtc": datetime.now(timezone.utc).isoformat(), "notes": notes, "tests": tests,
                "files": {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}}
    if sum(map(len, files.values())) > MAX_BYTES:
        raise ValueError("Migration bundle is too large.")
    output.mkdir(parents=True, exist_ok=True)
    target = output / f"NPI-shared-python-migration-v{manifest['version']}.zip"
    sidecar = target.with_suffix(".zip.sha256")
    if target.exists() or sidecar.exists():
        raise FileExistsError("Migration bundle already exists.")
    with tempfile.TemporaryDirectory(prefix=".npi-migration-build-", dir=output) as temporary:
        snapshot = Path(temporary) / "bundle.zip"
        with zipfile.ZipFile(snapshot, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, content in sorted(files.items()):
                archive.writestr(name, content)
            archive.writestr("bundle.json", json.dumps(metadata, indent=2))
        with zipfile.ZipFile(snapshot) as archive:
            if archive.testzip() is not None or set(archive.namelist()) != set(files) | {"bundle.json"}:
                raise ValueError("Migration bundle verification failed.")
            for name, checksum in metadata["files"].items():
                if hashlib.sha256(archive.read(name)).hexdigest() != checksum:
                    raise ValueError("Migration bundle file hash mismatch.")
        checksum = digest(snapshot)
        os.link(snapshot, target)
        with sidecar.open("x", encoding="ascii") as stream:
            stream.write(checksum + "  " + target.name + "\n")
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fresh", required=True, type=Path)
    parser.add_argument("--controller", required=True, type=Path)
    parser.add_argument("--app", required=True, type=Path)
    parser.add_argument("--manager", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--active-ui", required=True)
    parser.add_argument("--active-backend", required=True)
    parser.add_argument("--notes", required=True)
    parser.add_argument("--tests", required=True)
    arguments = parser.parse_args()
    package = build_bundle(PROJECT, arguments.fresh, arguments.controller, arguments.app, arguments.manager,
                           arguments.output, {"ui": arguments.active_ui, "backend": arguments.active_backend},
                           arguments.notes, arguments.tests)
    print("Migration bundle (not deployed):", package)
    print("SHA-256:", digest(package))


if __name__ == "__main__":
    main()