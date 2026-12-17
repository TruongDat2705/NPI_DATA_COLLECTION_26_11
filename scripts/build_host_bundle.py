"""Package a fresh offline Windows host without existing runtime data."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from scripts.release_app import allowed_path, digest, local_path
from src.release_packages import build_typed_release


def check_python(directory, source):
    if sys.version_info[:2] != (3, 15):
        raise ValueError("Build host bundles with Python 3.15.")
    executable = directory / "python.exe"
    subprocess.run([
        str(executable), "-c",
        "import sys\n"
        "if sys.version_info[:2] != (3, 15) or sys.platform != 'win32' or sys.maxsize <= 2**32:\n"
        "    sys.exit('Expected Python 3.15 for Windows x64.')\n"
        "sys.path.insert(0,sys.argv[1]);"
        "from scripts.release_app import check_dependencies;"
        "from pathlib import Path;check_dependencies(Path(sys.argv[1]));"
        "import flask,flask_login,waitress,openpyxl,PIL,argon2",
        str(source),
    ], check=True, timeout=60)


def build_bundle(source, python_directory, output, version, schema_id,
                 notes, tests, source_revision=None, compatible_versions=None):
    source = local_path(source)
    python_directory = local_path(python_directory)
    output = local_path(output)
    check_python(python_directory, source)
    output.mkdir(parents=True, exist_ok=True)
    package = output / f"NPI-host-fresh-v{version}.zip"
    checksum = package.with_suffix(".zip.sha256")
    if package.exists() or checksum.exists():
        raise FileExistsError(f"Host version already published: {version}")
    with tempfile.TemporaryDirectory(prefix=".npi-host-build-", dir=output) as temporary:
        root = Path(temporary) / "host"
        root.mkdir()
        for package_type in ("ui", "backend"):
            build_typed_release(source, root / "release", package_type, version,
                                notes, tests, schema_id, [version, *(compatible_versions or [])],
                                source_revision)
        paths = [source / name for name in
                 ("server.py", "requirements.txt", "start_host.bat",
                  "run_supervised_host.bat", "README.md") if (source / name).is_file()]
        for folder in ("app", "src", "static"):
            paths.extend(path for path in (source / folder).rglob("*")
                         if path.is_file() and allowed_path(path.relative_to(source).as_posix()))
        paths.extend((source / "scripts").glob("*.py"))
        paths.extend(path for path in (source / "docs").rglob("*")
                     if path.is_file() and path.suffix in {".md", ".html"})
        for path in paths:
            if (path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400
                    or not path.resolve().is_relative_to(source)
                    or any(parent.is_symlink()
                           or getattr(parent.lstat(), "st_file_attributes", 0) & 0x400
                           for parent in path.parents if parent.is_relative_to(source))):
                raise ValueError(f"Unsafe source path: {path}")
            target = root / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        if not (root / "start_host.bat").is_file():
            raise ValueError("Fresh host launcher is required.")
        for path in python_directory.rglob("*"):
            if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400:
                raise ValueError(f"Portable Python cannot contain links: {path}")
        shutil.copytree(python_directory, root / "python_portable",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))
        with zipfile.ZipFile(root / "release" / f"NPI-ui-v{version}.zip") as archive:
            baseline = json.loads(archive.read("release.json"))
        manifest = {
            "format": 1, "mode": "fresh", "version": version, "schemaId": schema_id,
            "sourceRevision": baseline["sourceRevision"],
            "workingTreeChanges": baseline["workingTreeChanges"],
            "notes": notes, "tests": tests,
            "files": {path.relative_to(root).as_posix(): digest(path)
                      for path in sorted(root.rglob("*")) if path.is_file()},
        }
        (root / "host-bundle.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        snapshot = Path(temporary) / "bundle.zip"
        with zipfile.ZipFile(snapshot, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(root).as_posix())
        with zipfile.ZipFile(snapshot) as archive:
            if archive.testzip() is not None:
                raise ValueError("Host ZIP integrity verification failed.")
        os.link(snapshot, package)
        with checksum.open("x", encoding="ascii") as stream:
            stream.write(digest(package) + "  " + package.name + "\n")
    return package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-directory", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=PROJECT / "release")
    parser.add_argument("--version", required=True)
    parser.add_argument("--schema-id", required=True)
    parser.add_argument("--compatible-version", action="append", default=[],
                        help="Explicit reviewed next counterpart version, in addition to baseline.")
    parser.add_argument("--notes", required=True, type=Path)
    parser.add_argument("--tests", required=True)
    args = parser.parse_args()
    print(build_bundle(PROJECT, args.python_directory, args.output, args.version,
                       args.schema_id, args.notes.read_text(encoding="utf-8"), args.tests,
                       compatible_versions=args.compatible_version))


if __name__ == "__main__":
    main()
