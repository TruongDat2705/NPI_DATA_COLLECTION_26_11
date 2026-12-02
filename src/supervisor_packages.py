"""Validate supervisor-only releases independently of application data."""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

from scripts.release_app import (
    HASH_PATTERN, MAX_BYTES, _stage_release, check_version, digest, local_path,
    verify_archive, verify_directory,
)
from src.release_packages import (
    MANIFEST_LIMIT, SCHEMA_PATTERN, _is_link, _load_manifest, dependency_fingerprint,
    read_dependency_pins,
)


SUPERVISOR_FILES = {"scripts/host_supervisor.py"}
FIELDS = {"format", "type", "version", "files", "python", "dependencies",
          "dependencyFingerprint", "schemaId", "compatiblePairs", "controllerProtocol",
          "sourceRevision", "workingTreeChanges", "createdAtUtc", "notes", "tests"}


def _validate_manifest(manifest):
    if (not isinstance(manifest, dict)
            or set(manifest) != FIELDS
            or type(manifest["format"]) is not int
            or manifest["format"] != 3
            or manifest["type"] != "supervisor"
            or not isinstance(manifest["files"], dict)
            or set(manifest["files"]) != SUPERVISOR_FILES
            or any(not isinstance(value, str) or not HASH_PATTERN.fullmatch(value)
                   for value in manifest["files"].values())):
        raise ValueError("Invalid supervisor release manifest.")
    check_version(manifest["version"])
    python = manifest["python"]
    if (not isinstance(python, list) or len(python) != 2
            or any(type(value) is not int or value < 0 for value in python)):
        raise ValueError("Invalid Python version.")
    schema = manifest["schemaId"]
    if not isinstance(schema, str) or not SCHEMA_PATTERN.fullmatch(schema):
        raise ValueError("Invalid schema ID.")
    if type(manifest["controllerProtocol"]) is not int or manifest["controllerProtocol"] != 1:
        raise ValueError("Unsupported controller protocol.")
    pins = manifest["dependencies"]
    if (not isinstance(pins, dict) or not 1 <= len(pins) <= 1000
            or any(not isinstance(name, str) or not isinstance(version, str)
                   for name, version in pins.items())):
        raise ValueError("Invalid dependency declaration.")
    canonical = read_dependency_pins("\n".join(f"{name}=={version}" for name, version in pins.items()))
    if pins != canonical or manifest["dependencyFingerprint"] != dependency_fingerprint(canonical):
        raise ValueError("Invalid dependency fingerprint.")
    pairs = manifest["compatiblePairs"]
    if not isinstance(pairs, list) or not 1 <= len(pairs) <= 100:
        raise ValueError("Explicit compatible pairs are required.")
    seen = set()
    for pair in pairs:
        if not isinstance(pair, dict) or set(pair) != {"ui", "backend"}:
            raise ValueError("Invalid compatible pair.")
        check_version(pair["ui"])
        check_version(pair["backend"])
        identity = (pair["ui"], pair["backend"])
        if identity in seen:
            raise ValueError("Duplicate compatible pair.")
        seen.add(identity)
    for field, limit in (("notes", 16384), ("tests", 16384), ("sourceRevision", 256),
                         ("workingTreeChanges", 131072), ("createdAtUtc", 64)):
        value = manifest[field]
        if (not isinstance(value, str) or len(value) > limit
                or field != "workingTreeChanges" and not value.strip()):
            raise ValueError(f"Invalid release metadata: {field}")
    try:
        created = datetime.fromisoformat(manifest["createdAtUtc"])
    except ValueError as error:
        raise ValueError("Invalid release creation timestamp.") from error
    if created.tzinfo is None or created.utcoffset() != timezone.utc.utcoffset(created):
        raise ValueError("Release timestamp must declare UTC.")


def verify_supervisor_archive(package):
    return verify_archive(package, path_validator=SUPERVISOR_FILES.__contains__,
                          required_files=SUPERVISOR_FILES,
                          manifest_validator=_validate_manifest,
                          manifest_loader=_load_manifest)


def verify_supervisor_directory(directory, manifest):
    directory = Path(directory)
    _validate_manifest(manifest)
    if _is_link(directory) or any(_is_link(path) for path in directory.rglob("*")):
        raise ValueError("Supervisor cache cannot contain links or junctions.")
    manifest_path = directory / "release.json"
    if manifest_path.stat().st_size > MANIFEST_LIMIT:
        raise ValueError("Oversized supervisor manifest.")
    if _load_manifest(manifest_path.read_text(encoding="utf-8")) != manifest:
        raise ValueError("Cached supervisor manifest differs from requested package.")
    verify_directory(directory, manifest, path_validator=SUPERVISOR_FILES.__contains__,
                     required_files=SUPERVISOR_FILES, manifest_validator=_validate_manifest)


def read_supervisor_directory(directory):
    directory = Path(directory).absolute()
    if _is_link(directory) or local_path(directory) != directory:
        raise ValueError("Supervisor cache cannot be redirected.")
    manifest_path = directory / "release.json"
    if manifest_path.stat().st_size > MANIFEST_LIMIT:
        raise ValueError("Oversized supervisor manifest.")
    manifest = _load_manifest(manifest_path.read_text(encoding="utf-8"))
    verify_supervisor_directory(directory, manifest)
    return manifest


def stage_supervisor_release(package, cache, checksum):
    return _stage_release(package, cache, checksum, verify_supervisor_archive,
                          verify_supervisor_directory,
                          lambda manifest: Path("supervisor") / manifest["version"])


def build_supervisor_release(source, output, version, notes, tests, schema_id,
                             compatible_pairs, source_revision=None, working_tree_changes=None):
    source = local_path(source)
    output = local_path(output)
    script = source / "scripts" / "host_supervisor.py"
    requirements = source / "requirements.txt"
    for path in (source / "scripts", script, requirements):
        if _is_link(path) or not path.resolve().is_relative_to(source):
            raise ValueError("Supervisor source cannot contain links or junctions.")
    if output.is_relative_to(source / "scripts"):
        raise ValueError("Release output cannot be inside the supervisor source directory.")
    pins = read_dependency_pins(requirements.read_text(encoding="utf-8"))
    if working_tree_changes is not None and not source_revision:
        raise ValueError("Explicit source revision is required with supplied working-tree changes.")
    revision = source_revision or subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    changes = working_tree_changes if working_tree_changes is not None else (
        "" if source_revision else subprocess.check_output(
            ["git", "-C", str(source), "status", "--porcelain"], text=True).strip())
    manifest = {
        "format": 3, "type": "supervisor", "version": version,
        "files": {"scripts/host_supervisor.py": "0" * 64},
        "python": list(sys.version_info[:2]), "dependencies": pins,
        "dependencyFingerprint": dependency_fingerprint(pins), "schemaId": schema_id,
        "compatiblePairs": compatible_pairs, "controllerProtocol": 1,
        "sourceRevision": revision, "workingTreeChanges": changes,
        "createdAtUtc": datetime.now(timezone.utc).isoformat(), "notes": notes, "tests": tests,
    }
    _validate_manifest(manifest)
    output.mkdir(parents=True, exist_ok=True)
    package = output / f"NPI-supervisor-v{version}.zip"
    checksum_file = package.with_suffix(".zip.sha256")
    if package.exists() or checksum_file.exists():
        raise FileExistsError(f"Supervisor version already published: {version}")
    with tempfile.TemporaryDirectory(prefix=".npi-supervisor-build-", dir=output) as temporary:
        snapshot = Path(temporary) / "package.zip"
        with script.open("rb") as stream:
            data = stream.read(MAX_BYTES - MANIFEST_LIMIT + 1)
        if len(data) > MAX_BYTES - MANIFEST_LIMIT:
            raise ValueError("Supervisor release is too large.")
        manifest["files"]["scripts/host_supervisor.py"] = hashlib.sha256(data).hexdigest()
        with zipfile.ZipFile(snapshot, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("scripts/host_supervisor.py", data)
            archive.writestr("release.json", json.dumps(manifest, indent=2))
        verify_supervisor_archive(snapshot)
        checksum = digest(snapshot)
        os.link(snapshot, package)
        with checksum_file.open("x", encoding="ascii") as stream:
            stream.write(checksum + "  " + package.name + "\n")
    return package


def validate_supervisor_compatibility(manifest, *, schema_id, ui_version, backend_version,
                                      dependencies, python_version, controller_protocol):
    _validate_manifest(manifest)
    if (manifest["schemaId"] != schema_id
            or {"ui": ui_version, "backend": backend_version} not in manifest["compatiblePairs"]
            or manifest["dependencies"] != dependencies
            or tuple(manifest["python"]) != tuple(python_version)
            or manifest["controllerProtocol"] != controller_protocol):
        raise ValueError("Supervisor release is incompatible with the host.")