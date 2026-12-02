"""Build a reviewed one-time controller installation bundle; do not deploy it."""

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

from scripts.install_supervisor_controller import EXISTING_FILES, NEW_FILES
from scripts.release_app import MAX_BYTES, check_version, digest, local_path
from src.release_packages import _is_link


def _read_file(root, name):
    path = root.joinpath(*name.split("/"))
    for candidate in (path, *path.parents):
        if not candidate.is_relative_to(root):
            break
        if _is_link(candidate):
            raise ValueError("Bundle inputs cannot contain links or junctions.")
    if not path.is_file() or path.resolve() != path:
        raise ValueError(f"Missing or redirected bundle input: {name}")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Bundle input is too large.")
    return data


def build_controller_bundle(source, baseline, output, version, notes, tests, source_revision=None):
    check_version(version)
    if not isinstance(notes, str) or not notes.strip() or not isinstance(tests, str) or not tests.strip():
        raise ValueError("Review notes and actual test results are required.")
    source, baseline, output = local_path(source), local_path(baseline), local_path(output)
    if output.is_relative_to(source / "scripts") or output.is_relative_to(source / "src"):
        raise ValueError("Bundle output cannot be inside source tooling.")
    revision = source_revision or subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    changes = "" if source_revision else subprocess.check_output(
        ["git", "-C", str(source), "status", "--porcelain"], text=True).strip()
    files = {"install_supervisor_controller.py": _read_file(source, "scripts/install_supervisor_controller.py")}
    plan = {}
    for name in EXISTING_FILES + NEW_FILES:
        content = _read_file(source, name)
        files["payload/" + name] = content
        before = hashlib.sha256(_read_file(baseline, name)).hexdigest() if name in EXISTING_FILES else None
        plan[name] = {"before": before, "after": hashlib.sha256(content).hexdigest()}
    files["patch.json"] = json.dumps({"files": plan}, indent=2).encode("utf-8")
    manifest = {"format": 1, "type": "supervisor-controller-bootstrap", "version": version,
                "sourceRevision": revision, "workingTreeChanges": changes,
                "createdAtUtc": datetime.now(timezone.utc).isoformat(), "notes": notes, "tests": tests,
                "files": {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}}
    output.mkdir(parents=True, exist_ok=True)
    package = output / f"NPI-supervisor-controller-v{version}.zip"
    checksum_file = package.with_suffix(".zip.sha256")
    if package.exists() or checksum_file.exists():
        raise FileExistsError("Controller bundle version already exists.")
    if sum(len(content) for content in files.values()) > MAX_BYTES:
        raise ValueError("Controller bundle is too large.")
    with tempfile.TemporaryDirectory(prefix=".npi-controller-build-", dir=output) as temporary:
        snapshot = Path(temporary) / "bundle.zip"
        with zipfile.ZipFile(snapshot, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, content in sorted(files.items()):
                archive.writestr(name, content)
            archive.writestr("bundle.json", json.dumps(manifest, indent=2))
        with zipfile.ZipFile(snapshot) as archive:
            if archive.testzip() is not None or set(archive.namelist()) != set(files) | {"bundle.json"}:
                raise ValueError("Controller bundle verification failed.")
            for name, expected in manifest["files"].items():
                if hashlib.sha256(archive.read(name)).hexdigest() != expected:
                    raise ValueError("Controller bundle file hash mismatch.")
        checksum = digest(snapshot)
        os.link(snapshot, package)
        with checksum_file.open("x", encoding="ascii") as stream:
            stream.write(checksum + "  " + package.name + "\n")
    return package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--notes", required=True, type=Path)
    parser.add_argument("--tests", required=True)
    parser.add_argument("--output", type=Path, default=PROJECT / "release")
    arguments = parser.parse_args()
    package = build_controller_bundle(PROJECT, arguments.baseline, arguments.output,
                                      arguments.version, arguments.notes.read_text(encoding="utf-8"),
                                      arguments.tests)
    print(f"Controller bundle (not deployed): {package}\nSHA-256: {digest(package)}")


if __name__ == "__main__":
    main()