"""Initialize a new private runtime and adopt the bundled reviewed baseline."""

import argparse
import ipaddress
import json
import os
from pathlib import Path, PurePosixPath
import secrets
import socket
import subprocess
import sys

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from scripts.host_supervisor import DEFAULT_SHARE
from scripts.release_app import HASH_PATTERN, check_version, digest, local_path
from src.release_packages import SCHEMA_PATTERN, check_host_pair, stage_typed_release
from src.web_update_engine import protect_path


def verify_bundle(root):
    root = local_path(root)
    manifest_path = root / "host-bundle.json"
    if manifest_path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("Oversized host bundle manifest.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (manifest.get("format") != 1 or manifest.get("mode") != "fresh"
            or not isinstance(manifest.get("files"), dict)):
        raise ValueError("Invalid fresh host bundle.")
    check_version(manifest.get("version"))
    if (not isinstance(manifest.get("schemaId"), str)
            or not SCHEMA_PATTERN.fullmatch(manifest["schemaId"])):
        raise ValueError("Invalid baseline schema ID.")
    for name, expected in manifest["files"].items():
        relative = PurePosixPath(name)
        if (relative.is_absolute() or str(relative) != name or "\\" in name or ":" in name
                or ".." in relative.parts or not relative.parts
                or relative.parts[0] not in {"app", "src", "static", "scripts", "docs",
                                            "release", "python_portable", "server.py",
                                            "requirements.txt", "README.md", "start_host.bat",
                                            "run_supervised_host.bat"}):
            raise ValueError(f"Invalid bundle path: {name}")
        path = root.joinpath(*relative.parts)
        if (not path.is_file() or path.is_symlink()
                or not path.resolve().is_relative_to(root)
                or any(getattr(parent.lstat(), "st_file_attributes", 0) & 0x400
                       for parent in (path, *path.parents) if parent.is_relative_to(root))):
            raise ValueError(f"Unsafe or missing bundle path: {name}")
        if not isinstance(expected, str) or not HASH_PATTERN.fullmatch(expected) or digest(path) != expected:
            raise ValueError(f"Bundle file hash mismatch: {name}")
    for folder in ("app", "src", "static", "scripts", "python_portable"):
        for path in (root / folder).rglob("*"):
            if (path.is_file() and "__pycache__" not in path.parts
                    and path.suffix not in {".pyc", ".pyo"}
                    and path.relative_to(root).as_posix() not in manifest["files"]):
                raise ValueError(f"Unlisted bundle file: {path}")
    return manifest


def clean_environment(runtime):
    environment = {name: value for name, value in os.environ.items()
                   if not name.startswith("NPI_") and name != "SECRET_KEY"}
    environment["NPI_APP_ROOT"] = str(runtime)
    environment["SECRET_KEY"] = (runtime / "data" / "secret_key.txt").read_text().strip()
    return environment


def configure_environment(runtime):
    environment = clean_environment(runtime)
    for name in list(os.environ):
        if name.startswith("NPI_") or name == "SECRET_KEY":
            del os.environ[name]
    os.environ.update(environment)


def initialize_fresh_runtime(runtime):
    configure_environment(runtime)
    from src.database import DATABASE_PATH
    if DATABASE_PATH != runtime / "data" / "npi_requests.db":
        raise RuntimeError("Bootstrap must run in a fresh process with the new runtime.")
    from scripts.init_database import initialize_database
    initialize_database()
    from app import create_app
    create_app()
    # Keep confirmation and getpass in one process; piped stdin can be buffered.
    from scripts.create_admin import create_admin
    print("Create your first Admin account. Use non-empty fields and a strong password.", flush=True)
    create_admin()


def prepare_host(root, host, port, share):
    root = local_path(root)
    runtime = root / "runtime"
    if runtime.exists():
        raise FileExistsError(
            "Existing runtime will not be overwritten. If setup was interrupted, "
            "keep it for review and extract the ZIP into another empty folder.")
    address = ipaddress.ip_address(host)
    if (address.version != 4 or not address.is_private or address.is_unspecified
            or address.is_multicast or address.is_link_local or not 1 <= port <= 65535):
        raise ValueError("Use a local private IPv4 address and port 1..65535.")
    with socket.socket() as listener:
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind((host, port))
    manifest = verify_bundle(root)
    directories = [
        stage_typed_release(root / "release" / f"NPI-{kind}-v{manifest['version']}.zip",
                            root / "releases")
        for kind in ("ui", "backend")
    ]
    check_host_pair(*directories, manifest["schemaId"])
    runtime.mkdir()
    protect_path(runtime, directory=True)
    for folder in ("data", "config", "storage"):
        (runtime / folder).mkdir()
    secret = runtime / "data" / "secret_key.txt"
    with secret.open("x", encoding="ascii") as stream:
        stream.write(secrets.token_hex(32) + "\n")
    protect_path(secret)
    initialize_fresh_runtime(runtime)
    environment = clean_environment(runtime)
    subprocess.run([
        sys.executable, str(root / "scripts" / "host_supervisor.py"), "adopt",
        "--ui-directory", str(directories[0]), "--backend-directory", str(directories[1]),
        "--runtime", str(runtime), "--schema-id", manifest["schemaId"],
        "--host", host, "--port", str(port), "--share", share, "--confirm-reviewed",
    ], cwd=root, env=environment, check=True)
    return runtime


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="10.240.31.112")
    parser.add_argument("--port", default=9172, type=int)
    parser.add_argument("--share", default=DEFAULT_SHARE)
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()
    runtime = PROJECT / "runtime"
    state = runtime / ".npi-supervisor" / "state.json"
    if not state.is_file():
        print("Fresh install only. No previous database, accounts or templates are imported.", flush=True)
        if input("Old app stopped and old folder backed up? Type NEW to continue: ").strip() != "NEW":
            raise ValueError("Fresh installation was not confirmed.")
        runtime = prepare_host(PROJECT, args.host, args.port, args.share)
    if args.prepare_only:
        return
    print("Starting adopted supervisor. Keep this window open; Ctrl+C stops it.", flush=True)
    configure_environment(runtime)
    from scripts.host_supervisor import main as supervisor_main
    original_arguments = sys.argv
    try:
        sys.argv = ["host_supervisor.py", "run", "--runtime", str(runtime)]
        supervisor_main()
    finally:
        sys.argv = original_arguments


if __name__ == "__main__":
    main()
