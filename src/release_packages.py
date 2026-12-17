"""Typed release contracts; no app imports, installs, migrations or activation."""

from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import zipfile

from scripts.release_app import (
    HASH_PATTERN, MAX_BYTES, _stage_release, allowed_path, check_version,
    digest, local_path, verify_archive, verify_directory,
)


UI_SUFFIXES = {".html", ".css", ".js", ".json", ".svg", ".png", ".jpg",
               ".jpeg", ".gif", ".webp", ".ico", ".woff", ".woff2", ".ttf"}
HOST_TOOLS = {"src/release_packages.py", "src/host_control.py", "src/web_update_engine.py",
              "src/supervised_runtime.py", "src/update_maintenance.py",
              "src/supervisor_packages.py", "src/supervisor_state.py"}
REQUIRED_FILES = {
    "ui": {"static/index.html", "static/admin.html", "static/login.html", "static/register.html"},
    "backend": {"server.py", "app/__init__.py", "src/database.py"},
}
REQUIRED_FILES["app"] = REQUIRED_FILES["ui"] | REQUIRED_FILES["backend"]
FIELDS = {"format", "type", "version", "files", "sourceRevision", "workingTreeChanges",
          "createdAtUtc", "python", "dependencies", "dependencyFingerprint", "schemaId",
          "compatibleVersions", "notes", "tests"}
SCHEMA_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
PIN_PATTERN = re.compile(r"([A-Za-z0-9][A-Za-z0-9_.-]*)==([A-Za-z0-9][A-Za-z0-9_.+-]*)")
MANIFEST_LIMIT = 4 * 1024 * 1024


def check_package_type(package_type):
    if not isinstance(package_type, str) or package_type not in REQUIRED_FILES:
        raise ValueError("Release type must be app, ui or backend.")


def allowed_typed_path(name, package_type=None):
    if not allowed_path(name):
        return False
    path = Path(name)
    is_ui = name.startswith("static/") and path.suffix.lower() in UI_SUFFIXES
    is_backend = (name == "server.py" or name.startswith(("app/", "src/"))) and (
        path.suffix == ".py" and name not in HOST_TOOLS)
    return is_ui if package_type == "ui" else is_backend if package_type == "backend" else (
        is_ui or is_backend)


def read_dependency_pins(requirements):
    if not isinstance(requirements, str):
        raise ValueError("Exact dependency pins are required.")
    pins = {}
    for line in requirements.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = PIN_PATTERN.fullmatch(line)
        if not match:
            raise ValueError("Only exact name==version dependency pins are supported.")
        name, version = match.groups()
        name = re.sub(r"[-_.]+", "-", name).lower()
        if name in pins:
            raise ValueError(f"Duplicate dependency pin: {name}")
        pins[name] = version
    if not pins:
        raise ValueError("At least one exact dependency pin is required.")
    return dict(sorted(pins.items()))


def dependency_fingerprint(pins):
    return hashlib.sha256(json.dumps(
        pins, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
    ).encode("ascii")).hexdigest()


def validate_manifest(manifest):
    if (not isinstance(manifest, dict) or type(manifest.get("format")) is not int
            or manifest["format"] != 2 or set(manifest) != FIELDS):
        raise ValueError("Unsupported typed release format or manifest fields.")
    check_package_type(manifest["type"])
    check_version(manifest["version"])
    schema = manifest["schemaId"]
    if not isinstance(schema, str) or not SCHEMA_PATTERN.fullmatch(schema):
        raise ValueError("Invalid schema compatibility ID.")
    python = manifest["python"]
    if (not isinstance(python, list) or len(python) != 2
            or any(type(value) is not int or value < 0 for value in python)):
        raise ValueError("Invalid Python major/minor declaration.")
    versions = manifest["compatibleVersions"]
    if manifest["type"] == "app" and versions != [manifest["version"]]:
        raise ValueError("An App release must have a single version.")
    if (not isinstance(versions, list) or not 1 <= len(versions) <= 100
            or any(not isinstance(version, str) for version in versions)
            or len(set(versions)) != len(versions)):
        raise ValueError("Explicit distinct compatible counterpart versions are required.")
    for version in versions:
        check_version(version)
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
        raise ValueError("Release creation timestamp must declare UTC.")
    pins = manifest["dependencies"]
    if (not isinstance(pins, dict) or not 1 <= len(pins) <= 1000
            or any(not isinstance(name, str) or not isinstance(version, str)
                   for name, version in pins.items())):
        raise ValueError("Invalid dependency declaration.")
    canonical = read_dependency_pins("\n".join(f"{name}=={version}" for name, version in pins.items()))
    if pins != canonical or manifest["dependencyFingerprint"] != dependency_fingerprint(canonical):
        raise ValueError("Invalid dependency pins or dependency fingerprint.")
    files = manifest["files"]
    if (not isinstance(files, dict) or not 1 <= len(files) <= 9999
            or not REQUIRED_FILES[manifest["type"]].issubset(files)):
        raise ValueError("Typed release is missing required files.")
    for name, expected in files.items():
        if (not allowed_typed_path(name, manifest["type"]) or not isinstance(expected, str)
                or not HASH_PATTERN.fullmatch(expected)):
            raise ValueError(f"Unsafe typed release path or hash: {name}")


def verify_typed_archive(package):
    return verify_archive(package, path_validator=allowed_typed_path,
                          required_files=set(), manifest_validator=validate_manifest,
                          manifest_loader=_load_manifest)


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate release JSON field: {key}")
        result[key] = value
    return result


def _load_manifest(data):
    try:
        return json.loads(data, object_pairs_hook=_unique_fields)
    except RecursionError as error:
        raise ValueError("Release manifest nesting exceeds supported depth.") from error


def _is_link(path):
    details = path.lstat()
    return path.is_symlink() or bool(
        getattr(details, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def verify_typed_directory(directory, manifest):
    directory = Path(directory)
    validate_manifest(manifest)
    if _is_link(directory):
        raise ValueError("Cached release cannot be a symlink or junction.")
    for path in directory.rglob("*"):
        if _is_link(path):
            raise ValueError("Cached release cannot contain symlinks or junctions.")
    manifest_path = directory / "release.json"
    if manifest_path.stat().st_size > MANIFEST_LIMIT:
        raise ValueError("Oversized cached release manifest.")
    if _load_manifest(manifest_path.read_text(encoding="utf-8")) != manifest:
        raise ValueError("Cached release manifest differs from requested package.")
    verify_directory(directory, manifest, path_validator=allowed_typed_path,
                     required_files=set(), manifest_validator=validate_manifest)


def stage_typed_release(package, cache, checksum=None):
    return _stage_release(package, cache, checksum, verify_typed_archive,
                          verify_typed_directory,
                          lambda manifest: Path(manifest["type"]) / manifest["version"])


def read_typed_directory(directory):
    directory = local_path(directory)
    path = directory / "release.json"
    if path.stat().st_size > MANIFEST_LIMIT:
        raise ValueError("Oversized cached release manifest.")
    manifest = _load_manifest(path.read_text(encoding="utf-8"))
    verify_typed_directory(directory, manifest)
    return manifest


def check_host_pair(ui_directory, backend_directory, schema_id):
    ui = read_typed_directory(ui_directory)
    backend = ui if Path(ui_directory) == Path(backend_directory) else read_typed_directory(backend_directory)
    installed = {}
    for name in ui["dependencies"]:
        try:
            installed[name] = metadata.version(name)
        except metadata.PackageNotFoundError as error:
            raise ValueError(f"Missing host dependency: {name}") from error
    validate_pair(ui, backend, schema_id=schema_id, dependencies=installed)
    return ui, backend


def validate_pair(ui, backend, *, schema_id, dependencies, python_version=None):
    validate_manifest(ui)
    validate_manifest(backend)
    unified = ui['type'] == 'app' and ui == backend
    if not unified and (ui["type"] != "ui" or backend["type"] != "backend"):
        raise ValueError("Expected a UI manifest followed by a Backend manifest.")
    python_version = tuple(sys.version_info[:2]) if python_version is None else tuple(python_version)
    if ui["schemaId"] != schema_id or backend["schemaId"] != schema_id:
        raise ValueError("Release schema does not match the adopted host schema ID.")
    for manifest in (ui, backend):
        if tuple(manifest["python"]) != python_version:
            raise ValueError("Release Python major/minor does not match host.")
        if manifest["dependencies"] != dependencies:
            raise ValueError("Release dependency pins do not match host; automatic installs are forbidden.")
    if (backend["version"] not in ui["compatibleVersions"]
            or ui["version"] not in backend["compatibleVersions"]):
        raise ValueError("UI and Backend versions are not mutually compatible.")


def build_typed_release(source, output, package_type, version, notes, tests,
                        schema_id, compatible_versions, source_revision=None, working_tree_changes=None):
    check_package_type(package_type)
    check_version(version)
    source = Path(source).resolve()
    output = local_path(output)
    if output.is_relative_to(source / "static") or any(
            output.is_relative_to(source / root) for root in ("app", "src")):
        raise ValueError("Release output cannot be inside packaged source directories.")
    roots = {"ui": ("static",), "backend": ("app", "src"), "app": ("static", "app", "src")}[package_type]
    paths = [path for root in roots for path in (source / root).rglob("*")
             if path.is_file() and allowed_typed_path(path.relative_to(source).as_posix(), package_type)]
    if package_type != "ui":
        paths.append(source / "server.py")
    if not REQUIRED_FILES[package_type].issubset(
            {path.relative_to(source).as_posix() for path in paths}):
        raise ValueError("Source is missing required typed release files.")
    for root in roots:
        if _is_link(source / root):
            raise ValueError("Release source cannot contain symlinks or junctions.")
        for path in (source / root).rglob("*"):
            if _is_link(path):
                raise ValueError("Release source cannot contain symlinks or junctions.")
    if any(_is_link(path) or not path.resolve().is_relative_to(source) for path in paths):
        raise ValueError("Release source path escapes source root.")
    requirements = source / "requirements.txt"
    if _is_link(requirements) or not requirements.resolve().is_relative_to(source):
        raise ValueError("Dependency metadata must be a regular source file.")
    pins = read_dependency_pins(requirements.read_text(encoding="utf-8"))
    revision = source_revision or subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    if working_tree_changes is not None and not source_revision:
        raise ValueError("Explicit source revision is required with supplied working-tree changes.")
    changes = working_tree_changes if working_tree_changes is not None else (
        "" if source_revision else subprocess.check_output(
            ["git", "-C", str(source), "status", "--porcelain"], text=True).strip())
    manifest = {
        "format": 2, "type": package_type, "version": version,
        "sourceRevision": revision, "workingTreeChanges": changes,
        "createdAtUtc": datetime.now(timezone.utc).isoformat(),
        "python": list(sys.version_info[:2]), "dependencies": pins,
        "dependencyFingerprint": dependency_fingerprint(pins), "schemaId": schema_id,
        "compatibleVersions": compatible_versions, "notes": notes, "tests": tests,
        "files": {path.relative_to(source).as_posix(): "0" * 64 for path in paths},
    }
    validate_manifest(manifest)
    output.mkdir(parents=True, exist_ok=True)
    label = "App" if package_type == "app" else package_type
    package = output / f"NPI-{label}-v{version}.zip"
    checksum_file = package.with_suffix(".zip.sha256")
    if package.exists() or checksum_file.exists():
        raise FileExistsError(f"Typed version already published: {package_type} {version}")
    with tempfile.TemporaryDirectory(prefix=".npi-build-", dir=output) as temporary:
        snapshot = Path(temporary) / "package.zip"
        total = 0
        with zipfile.ZipFile(snapshot, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(paths):
                with path.open("rb") as stream:
                    data = stream.read(MAX_BYTES - total + 1)
                total += len(data)
                if total > MAX_BYTES - MANIFEST_LIMIT:
                    raise ValueError("Typed release contents are too large.")
                name = path.relative_to(source).as_posix()
                manifest["files"][name] = hashlib.sha256(data).hexdigest()
                archive.writestr(name, data)
            archive.writestr("release.json", json.dumps(manifest, indent=2))
        verify_typed_archive(snapshot)
        checksum = digest(snapshot)
        # Publish only the verified complete file, refusing concurrent replacement.
        os.link(snapshot, package)
        with checksum_file.open("x", encoding="ascii") as stream:
            stream.write(checksum + "  " + package.name + "\n")
    return package
