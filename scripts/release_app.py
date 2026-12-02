"""Build reviewed releases and stage SMB packages on a local web host."""

import argparse
import ctypes
from contextlib import closing
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path, PurePosixPath
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener
import zipfile


PROJECT = Path(__file__).resolve().parents[1]
VERSION_PATTERN = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
HASH_PATTERN = re.compile(r"[0-9a-f]{64}")
CODE_ROOTS = {"app", "src", "static"}
SUFFIXES = {".py", ".html", ".css", ".js", ".json", ".svg", ".png", ".jpg",
            ".jpeg", ".gif", ".webp", ".ico", ".woff", ".woff2", ".ttf"}
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10))}
REQUIRED = {"server.py", "requirements.txt", "app/__init__.py",
            "src/database.py", "static/index.html"}
MAX_BYTES = 256 * 1024 * 1024


def check_version(version):
    if not isinstance(version, str) or not VERSION_PATTERN.fullmatch(version):
        raise ValueError("Release version must be MAJOR.MINOR.PATCH.")


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def allowed_path(name):
    if not isinstance(name, str):
        return False
    path = PurePosixPath(name)
    if (not name or "\\" in name or ":" in name or path.is_absolute()
            or str(path) != name or any(
                part in {".", ".."} or part.endswith((" ", "."))
                or part.split(".")[0].upper() in RESERVED
                or any(ord(char) < 32 or char in '<>"|?*' for char in part)
                for part in path.parts)):
        return False
    return name in {"server.py", "requirements.txt"} or (
        path.parts[0] in CODE_ROOTS and len(path.parts) > 1
        and "__pycache__" not in path.parts and path.suffix.lower() in SUFFIXES
    )


def local_path(path):
    path = Path(path)
    if str(path).startswith("\\\\"):
        raise ValueError("Runtime and release cache must be on a local disk, not SMB.")
    path = path.resolve()
    if str(path).startswith("\\\\"):
        raise ValueError("Runtime and release cache must be on a local disk, not SMB.")
    if os.name == "nt" and ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) == 4:
        raise ValueError("Mapped network drives are not local runtime/cache storage.")
    return path


def build_release(source, output, version, notes, tests, source_revision=None):
    check_version(version)
    if not notes.strip() or not tests.strip():
        raise ValueError("Release notes and actual test results are required.")
    source, output = Path(source).resolve(), Path(output)
    paths = [source / name for name in ("server.py", "requirements.txt")]
    for directory in CODE_ROOTS:
        paths.extend(path for path in (source / directory).rglob("*")
                     if path.is_file() and allowed_path(path.relative_to(source).as_posix()))
    if any(path.is_symlink() or not path.resolve().is_relative_to(source) for path in paths):
        raise ValueError("Release code cannot contain symlinks or paths outside source.")
    if not REQUIRED.issubset({path.relative_to(source).as_posix() for path in paths}):
        raise ValueError("Source is missing required release files.")
    revision = source_revision or subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    changes = "" if source_revision else subprocess.check_output(
        ["git", "-C", str(source), "status", "--porcelain"], text=True).strip()
    manifest = {
        "format": 1, "version": version, "sourceRevision": revision,
        "workingTreeChanges": changes, "createdAtUtc": datetime.now(timezone.utc).isoformat(),
        "python": list(sys.version_info[:2]), "notes": notes, "tests": tests,
        "pythonVersion": sys.version.split()[0],
        "builderPlatform": sys.platform,
        "builderBits": 64 if sys.maxsize > 2**32 else 32,
        "operatorInstructions": (
            f"On the prepared host, run run_smb_release.bat {version}. "
            "Stage first, stop the old app with Ctrl+C, then type YES only after "
            "schema/dependency review and testing. Check READY and smoke-test workflows. "
            "For compatible rollback, stop the new app and use release_app.py run "
            "<previous-version> --runtime <existing-local-root> --cache <local-cache> "
            "--host 10.240.31.112 --port 9172 --confirm-reviewed. Never restore "
            "an old database automatically. See docs/SMB_RELEASES.md."
        ),
        "schemaPolicy": "Operator must review schema compatibility; no automatic migrations.",
        "files": {},
    }
    output.mkdir(parents=True, exist_ok=True)
    package = output / f"NPI-v{version}.zip"
    checksum_file = package.with_suffix(".zip.sha256")
    if package.exists() or checksum_file.exists():
        raise FileExistsError(f"Version already published: {version}")
    with zipfile.ZipFile(package, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(paths):
            name = path.relative_to(source).as_posix()
            data = path.read_bytes()
            manifest["files"][name] = hashlib.sha256(data).hexdigest()
            archive.writestr(name, data)
        archive.writestr("release.json", json.dumps(manifest, indent=2))
    verify_archive(package)
    checksum_file.write_text(digest(package) + "  " + package.name + "\n", encoding="ascii")
    return package


def verify_archive(package, *, path_validator=allowed_path, required_files=REQUIRED,
                   manifest_validator=None, manifest_loader=json.loads):
    with zipfile.ZipFile(package) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if (len(names) > 10000 or len({name.casefold() for name in names}) != len(names)
                or sum(entry.file_size for entry in entries) > MAX_BYTES):
            raise ValueError("Duplicate entries or oversized release archive.")
        for entry in entries:
            if (entry.filename != "release.json" and not path_validator(entry.filename)
                    or entry.is_dir() or entry.flag_bits & 1
                    or (entry.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError(f"Unsafe release path or entry: {entry.filename}")
        if archive.getinfo("release.json").file_size > 4 * 1024 * 1024:
            raise ValueError("Oversized release manifest.")
        manifest = manifest_loader(archive.read("release.json"))
        if manifest_validator is None:
            if not isinstance(manifest, dict) or manifest.get("format") != 1:
                raise ValueError("Unsupported release manifest.")
        else:
            manifest_validator(manifest)
        check_version(manifest.get("version"))
        files = manifest.get("files")
        if not isinstance(files, dict) or set(names) != set(files) | {"release.json"}:
            raise ValueError("Archive contents do not match manifest.")
        if not required_files.issubset(files):
            raise ValueError("Release is missing required files.")
        for name, expected in files.items():
            if (not path_validator(name) or not isinstance(expected, str)
                    or not HASH_PATTERN.fullmatch(expected)
                    or hashlib.sha256(archive.read(name)).hexdigest() != expected):
                raise ValueError(f"Invalid path or file hash: {name}")
        return manifest


def verify_directory(directory, manifest, *, path_validator=allowed_path,
                     required_files=REQUIRED, manifest_validator=None):
    if manifest_validator is not None:
        manifest_validator(manifest)
    if (not isinstance(manifest, dict) or directory.is_symlink()
            or manifest_validator is None and manifest.get("format") != 1
            or not isinstance(manifest.get("files"), dict)
            or not required_files.issubset(manifest["files"])):
        raise ValueError("Invalid cached release manifest or directory.")
    for name, expected in manifest["files"].items():
        if not path_validator(name) or not isinstance(expected, str) or not HASH_PATTERN.fullmatch(expected):
            raise ValueError(f"Invalid cached file path or hash: {name}")
        path = directory / name
        if (path.is_symlink() or not path.resolve().is_relative_to(directory.resolve())
                or not path.is_file() or digest(path) != expected):
            raise ValueError(f"Cached file hash mismatch: {name}")
    actual = {path.relative_to(directory).as_posix() for path in directory.rglob("*")
              if path.is_file()}
    if actual != set(manifest["files"]) | {"release.json"}:
        raise ValueError("Unexpected file in cached release.")


def stage_release(package, cache, checksum=None):
    return _stage_release(package, cache, checksum, verify_archive, verify_directory,
                          lambda manifest: Path(manifest["version"]))


def _stage_release(package, cache, checksum, verify_package, verify_cached, cache_key):
    package = Path(package)
    cache = local_path(cache)
    if checksum is None:
        with package.with_suffix(".zip.sha256").open(encoding="ascii") as stream:
            text = stream.read(4097)
        if len(text) > 4096:
            raise ValueError("Oversized release checksum file.")
        tokens = text.split()
        if not tokens:
            raise ValueError("Missing release checksum.")
        checksum = tokens[0]
    if not isinstance(checksum, str) or not HASH_PATTERN.fullmatch(checksum):
        raise ValueError("Invalid release checksum.")
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".npi-stage-", dir=cache) as temporary:
        temporary = Path(temporary)
        snapshot = temporary / "package.zip"
        # Read a bounded snapshot so changing SMB files cannot affect extraction.
        with package.open("rb") as source, snapshot.open("xb") as destination:
            copied = 0
            while chunk := source.read(1024 * 1024):
                copied += len(chunk)
                if copied > MAX_BYTES:
                    raise ValueError("Release package is too large.")
                destination.write(chunk)
        if digest(snapshot) != checksum:
            raise ValueError("Release ZIP checksum mismatch.")
        manifest = verify_package(snapshot)
        final = cache / cache_key(manifest)
        final.parent.mkdir(parents=True, exist_ok=True)
        if local_path(final.parent) != final.parent:
            raise ValueError("Release cache cannot redirect through a symlink.")
        if final.exists():
            cached_manifest = final / "release.json"
            if cached_manifest.stat().st_size > 4 * 1024 * 1024:
                raise ValueError("Oversized cached release manifest.")
            if json.loads(cached_manifest.read_text(encoding="utf-8")) != manifest:
                raise ValueError("Cached version differs from requested package.")
            verify_cached(final, manifest)
            return final
        staged = temporary / "code"
        staged.mkdir()
        with zipfile.ZipFile(snapshot) as archive:
            for name in manifest["files"]:
                path = staged / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(archive.read(name))
        (staged / "release.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        verify_cached(staged, manifest)
        staged.rename(final)
        return final


def validate_runtime(root):
    root = local_path(root)
    database = root / "data" / "npi_requests.db"
    if not database.is_file():
        raise ValueError("Existing runtime database is required; no blank database is created.")
    local_path(database)
    for name in ("config", "storage"):
        if not (root / name).is_dir():
            raise ValueError(f"Missing runtime directory: {name}")
        local_path(root / name)
    if not (root / "data" / "secret_key.txt").is_file():
        raise ValueError("Existing data/secret_key.txt is required.")
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("Runtime database integrity check failed.")
        connection.execute("SELECT user_id FROM users LIMIT 1").fetchone()
    return root


def check_dependencies(directory):
    requirements = (directory / "requirements.txt").read_text(encoding="utf-8")
    for line in requirements.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)", line)
        if not match:
            raise ValueError("Only exact name==version dependency pins are supported.")
        name, expected = match.groups()
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError as error:
            raise ValueError(f"Missing dependency: {name}=={expected}") from error
        if installed != expected:
            raise ValueError(
                f"Dependency mismatch: {name} needs {expected}, installed {installed}. "
                "Prepare a separately recoverable Python environment; startup will not modify it."
            )


def run_release(directory, runtime, host, port, confirmed=False):
    if not confirmed:
        raise ValueError("Confirm schema compatibility, tested release and stopped writers first.")
    directory = local_path(directory)
    manifest = json.loads((directory / "release.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("Invalid cached release manifest.")
    check_version(manifest.get("version"))
    if manifest.get("python") != list(sys.version_info[:2]):
        raise ValueError("Use the same Python major/minor version recorded in the release.")
    verify_directory(directory, manifest)
    check_dependencies(directory)
    runtime = validate_runtime(runtime)
    configured = os.getenv("NPI_CONFIG_ROOT")
    if configured and Path(configured).resolve() != runtime / "config":
        raise ValueError("This launcher requires NPI_CONFIG_ROOT to match runtime/config.")
    secret = (runtime / "data" / "secret_key.txt").read_text(encoding="utf-8").strip()
    if len(secret) < 32:
        raise ValueError("Existing secret key is empty or too short; do not generate a new key.")
    if not 1 <= port <= 65535:
        raise ValueError("Port must be between 1 and 65535.")
    # Bind before backup/startup; never stop an unrelated port owner.
    with socket.socket() as probe:
        if os.name == "nt":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        probe.bind((host, port))
    lock_path = runtime / ".npi-host.lock"
    process = None
    with lock_path.open("x", encoding="ascii") as lock:
        lock.write(f"pid={os.getpid()}\nversion={manifest['version']}\n")
        lock.flush()
        try:
            sys.path.insert(0, str(PROJECT))
            from scripts.backup_data import create_backup
            backup = create_backup(runtime / "data" / "npi_requests.db",
                                   runtime, runtime / "backups")
            backup.with_suffix(".secret-key.txt").write_text(secret, encoding="utf-8")
            print(f"Verified data backup: {backup}", flush=True)
            print(f"Secret backup: {backup.with_suffix('.secret-key.txt')} (protect access)", flush=True)
            environment = dict(os.environ, NPI_APP_ROOT=str(runtime),
                               SECRET_KEY=secret, HOST=host, PORT=str(port),
                               NPI_ALLOW_INSECURE_LAN_HTTP="1",
                               PYTHONDONTWRITEBYTECODE="1")
            bootstrap = """
import os, runpy, sys
sys.path.insert(0, sys.argv[1])
namespace = runpy.run_path(os.path.join(sys.argv[1], 'server.py'), run_name='npi_release')
@namespace['application'].after_request
def release_header(response):
    response.headers['X-NPI-Release'] = sys.argv[2]
    return response
namespace['run_server']()
"""
            process = subprocess.Popen(
                [sys.executable, "-u", "-c", bootstrap, str(directory), manifest["version"]],
                cwd=directory, env=environment,
            )
            opener = build_opener(ProxyHandler({}))
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f"Release failed to start (exit {process.returncode}).")
                try:
                    with opener.open(f"http://{host}:{port}/login", timeout=2) as response:
                        if (response.status == 200
                                and response.headers.get("X-NPI-Release") == manifest["version"]):
                            break
                except (URLError, TimeoutError):
                    pass
                time.sleep(0.5)
            else:
                raise RuntimeError("Release readiness check timed out.")
            print(f"READY: v{manifest['version']} at http://{host}:{port}/", flush=True)
            print("Keep this window open. Ctrl+C stops this release.", flush=True)
            result = process.wait()
            if result:
                raise RuntimeError(f"Server exited with code {result}.")
        finally:
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            lock.close()
            lock_path.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="Build a reviewed code-only release ZIP.")
    build.add_argument("--version", required=True)
    build.add_argument("--notes", type=Path, required=True)
    build.add_argument("--tests", required=True, help="Actual test command/results, not a promise.")
    build.add_argument("--output", type=Path, default=PROJECT / "release")
    typed = commands.add_parser("build-typed", help="Build a reviewed UI or Backend package (not deploy).")
    typed.add_argument("--type", choices=("ui", "backend"), required=True)
    typed.add_argument("--version", required=True)
    typed.add_argument("--schema-id", required=True, help="Reviewed adopted schema compatibility ID.")
    typed.add_argument("--compatible-version", action="append", required=True,
                       help="Exact supported counterpart version; repeat for multiple versions.")
    typed.add_argument("--notes", type=Path, required=True)
    typed.add_argument("--tests", required=True, help="Actual test command/results.")
    typed.add_argument("--output", type=Path, default=PROJECT / "release")
    supervisor = commands.add_parser("build-supervisor", help="Build a reviewed supervisor package (not deploy).")
    supervisor.add_argument("--version", required=True)
    supervisor.add_argument("--schema-id", required=True)
    supervisor.add_argument("--compatible-pair", nargs=2, action="append", required=True,
                            metavar=("UI", "BACKEND"), help="Exact supported UI/Backend pair; repeat as needed.")
    supervisor.add_argument("--notes", type=Path, required=True)
    supervisor.add_argument("--tests", required=True, help="Actual test command/results.")
    supervisor.add_argument("--output", type=Path, default=PROJECT / "release")
    build_pair = commands.add_parser("build-pair", help="Build a verified pair descriptor (not deploy).")
    build_pair.add_argument("--version", required=True)
    build_pair.add_argument("--ui-package", required=True, type=Path)
    build_pair.add_argument("--backend-package", required=True, type=Path)
    build_pair.add_argument("--output", type=Path, default=PROJECT / "release")
    stage = commands.add_parser("stage", help="Validate and copy a ZIP to local release cache.")
    stage.add_argument("package", type=Path)
    stage.add_argument("--cache", type=Path, default=PROJECT / "releases")
    stage.add_argument("--sha256", help="Trusted checksum; otherwise read adjacent .zip.sha256.")
    typed_stage = commands.add_parser("stage-typed", help="Validate a typed ZIP and stage locally (not run).")
    typed_stage.add_argument("package", type=Path)
    typed_stage.add_argument("--cache", type=Path, default=PROJECT / "releases")
    typed_stage.add_argument("--sha256", help="Trusted checksum; otherwise read adjacent .zip.sha256.")
    pair = commands.add_parser("check-typed-pair", help="Verify two staged components against this Python host.")
    pair.add_argument("ui_directory", type=Path)
    pair.add_argument("backend_directory", type=Path)
    pair.add_argument("--schema-id", required=True, help="Reviewed host schema ID; not a schema migration.")
    run = commands.add_parser("run", help="Run one staged release with existing local runtime data.")
    run.add_argument("version")
    run.add_argument("--cache", type=Path, default=PROJECT / "releases")
    run.add_argument("--runtime", type=Path, default=PROJECT)
    run.add_argument("--host", default="10.240.31.112")
    run.add_argument("--port", type=int, default=9172)
    run.add_argument("--confirm-reviewed", action="store_true",
                     help="Confirm tests, schema compatibility, maintenance and stopped writers.")
    arguments = parser.parse_args()
    try:
        if arguments.command in {"build-typed", "stage-typed", "check-typed-pair"}:
            sys.path.insert(0, str(PROJECT))
            from src.release_packages import build_typed_release, check_host_pair, stage_typed_release
        if arguments.command == "build":
            package = build_release(PROJECT, arguments.output, arguments.version,
                                    arguments.notes.read_text(encoding="utf-8"), arguments.tests)
            print(f"Release: {package}\nSHA-256: {digest(package)}")
        elif arguments.command == "stage":
            print(f"STAGED (not running): {stage_release(arguments.package, arguments.cache, arguments.sha256)}")
        elif arguments.command == "build-typed":
            package = build_typed_release(
                PROJECT, arguments.output, arguments.type, arguments.version,
                arguments.notes.read_text(encoding="utf-8"), arguments.tests,
                arguments.schema_id, arguments.compatible_version,
            )
            print(f"Typed release (not running): {package}\nSHA-256: {digest(package)}")
        elif arguments.command == "build-supervisor":
            sys.path.insert(0, str(PROJECT))
            from src.supervisor_packages import build_supervisor_release
            pairs = [{"ui": ui, "backend": backend} for ui, backend in arguments.compatible_pair]
            package = build_supervisor_release(
                PROJECT, arguments.output, arguments.version,
                arguments.notes.read_text(encoding="utf-8"), arguments.tests,
                arguments.schema_id, pairs,
            )
            print(f"Supervisor release (not running): {package}\nSHA-256: {digest(package)}")
        elif arguments.command == "build-pair":
            sys.path.insert(0, str(PROJECT))
            from src.web_update_engine import build_pair_descriptor
            descriptor = build_pair_descriptor(arguments.version, arguments.ui_package,
                                               arguments.backend_package, arguments.output)
            print(f"Pair descriptor (not deployed): {descriptor}\nSHA-256: {digest(descriptor)}")
        elif arguments.command == "stage-typed":
            print(f"STAGED (not running): {stage_typed_release(arguments.package, arguments.cache, arguments.sha256)}")
        elif arguments.command == "check-typed-pair":
            ui, backend = check_host_pair(arguments.ui_directory, arguments.backend_directory,
                                          arguments.schema_id)
            print(f"COMPATIBLE (not running): UI v{ui['version']}, Backend v{backend['version']}")
        else:
            check_version(arguments.version)
            run_release(arguments.cache / arguments.version, arguments.runtime,
                        arguments.host, arguments.port, arguments.confirm_reviewed)
    except KeyboardInterrupt:
        print("Server stopped by operator.", file=sys.stderr)
        return 130
    except (OSError, ValueError, RuntimeError, KeyError, sqlite3.Error,
            zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
