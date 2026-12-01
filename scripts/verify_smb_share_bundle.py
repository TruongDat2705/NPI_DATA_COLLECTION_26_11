"""Exercise the exact offline SMB update on a disposable portable host."""

import hashlib
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen
import zipfile


PROJECT = Path(__file__).resolve().parents[1]
RELEASE = PROJECT / "release"
OLD_SHARE = r"\\10.240.32.42\osv\NPI\SharedData\NPI_DATA_COLLECTION\releases"
NEW_SHARE = r"\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases"


def run(python, host, *arguments):
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith("NPI_") and key not in {"SECRET_KEY", "HOST", "PORT"}}
    result = subprocess.run([str(python), "-B", *map(str, arguments)], cwd=host,
                            env=environment, text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(f"Command failed: {arguments}\n{result.stdout}\n{result.stderr}")
    return result


def verify_start(python, host, port, expected, share=None):
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith("NPI_") and key not in {"SECRET_KEY", "HOST", "PORT"}}
    process = subprocess.Popen([str(python), "-B", "scripts/host_supervisor.py", "run",
                                "--runtime", str(host / "runtime")], cwd=host, env=environment,
                               creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"Disposable supervisor exited: {process.returncode}")
            try:
                with urlopen(f"http://127.0.0.1:{port}/health/ready", timeout=2) as response:
                    result = json.load(response)
                if (result["ui"], result["backend"]) == expected:
                    break
            except (OSError, URLError, ValueError):
                pass
            time.sleep(0.2)
        else:
            raise RuntimeError("Disposable supervisor did not become ready.")
        opener = build_opener(HTTPCookieProcessor(CookieJar()))
        base = f"http://127.0.0.1:{port}"
        request = Request(base + "/api/auth/login",
                          data=json.dumps({"username": "fixture", "password": "fixture-password"}).encode(),
                          headers={"Content-Type": "application/json"}, method="POST")
        with opener.open(request, timeout=10) as response:
            if response.status != 200:
                raise RuntimeError("Disposable admin login failed.")
        with opener.open(base + "/admin", timeout=10) as response:
            if b'id="updatesShare"' not in response.read() and share:
                raise RuntimeError("Updated Admin page is missing the SMB share field.")
        if share:
            with opener.open(base + "/api/admin/updates/status", timeout=10) as response:
                if json.load(response).get("share") != share:
                    raise RuntimeError("Admin status did not report the active SMB share.")
    finally:
        if process.poll() is None:
            process.send_signal(signal.CTRL_BREAK_EVENT)
            process.wait(timeout=70)
        if process.returncode:
            raise RuntimeError(f"Disposable supervisor failed to stop cleanly: {process.returncode}")


def main():
    bundle = RELEASE / "NPI-smb-share-update-v1.0.4.zip"
    expected_hash = bundle.with_suffix(".zip.sha256").read_text(encoding="ascii").split()[0]
    if hashlib.sha256(bundle.read_bytes()).hexdigest() != expected_hash:
        raise ValueError("Offline bundle checksum mismatch.")
    with tempfile.TemporaryDirectory(prefix="npi-share-verify-") as temporary:
        root = Path(temporary)
        host, patch, update = root / "host", root / "old-patch", root / "update"
        for archive, destination in ((RELEASE / "NPI-host-fresh-v1.0.0.zip", host),
                                     (RELEASE / "NPI-host-smb-fix-v1.0.0.zip", patch),
                                     (bundle, update)):
            with zipfile.ZipFile(archive) as source:
                if source.testzip() is not None:
                    raise ValueError(f"Corrupt archive: {archive.name}")
                source.extractall(destination)
        manifest = json.loads((update / "bundle.json").read_text(encoding="utf-8"))["files"]
        for name, expected in manifest.items():
            if hashlib.sha256((update / name).read_bytes()).hexdigest() != expected:
                raise ValueError(f"Offline bundle file hash mismatch: {name}")
        python = host / "python_portable" / "python.exe"
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        setup = r'''
import argparse, os, sys
from pathlib import Path
host, ui, backend, share, port = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], int(sys.argv[5])
runtime = host / "runtime"
for name in ("data", "config", "storage"):
    (runtime / name).mkdir(parents=True, exist_ok=True)
(runtime / "data" / "secret_key.txt").write_text("s" * 64, encoding="ascii")
(runtime / "storage" / "fixture.txt").write_text("preserved upload", encoding="utf-8")
os.environ["NPI_APP_ROOT"] = str(runtime)
from scripts.init_database import initialize_database
initialize_database()
from app import create_app
create_app()
from unittest.mock import patch
from scripts.create_admin import create_admin
with patch("builtins.input", side_effect=["fixture", "fixture@example.test", "Fixture"]), \
     patch("scripts.create_admin.getpass", side_effect=["fixture-password", "fixture-password"]):
    create_admin()
from src.release_packages import stage_typed_release
from scripts.host_supervisor import adopt
ui_dir = stage_typed_release(ui, host / "releases")
backend_dir = stage_typed_release(backend, host / "releases")
adopt(argparse.Namespace(runtime=runtime, ui_directory=ui_dir, backend_directory=backend_dir,
    schema_id="npi-fresh-baseline-1", host="127.0.0.1", port=port, share=share, confirm_reviewed=True))
'''
        run(python, host, "-c", setup, host, RELEASE / "NPI-ui-v1.0.3.zip",
            RELEASE / "NPI-backend-v1.0.2.zip", OLD_SHARE, port)
        state_dir = host / "runtime" / ".npi-supervisor"
        old_record = state_dir / "manual-workspace-pair.json"
        old_record.write_text("previous record", encoding="ascii")
        run(python, host, patch / "patch_host_smb.py", "--host-root", host)
        run(python, host, update / "patch_host_share.py", "--host-root", host)
        run(python, host, update / "upgrade_smb_share_pair.py", "--host-root", host)
        status = run(python, host, "-c", "import json,sys; from pathlib import Path; "
                     "from scripts.host_supervisor import Supervisor; "
                     "print(json.dumps(Supervisor(Path(sys.argv[1])).handle({'operation':'status'})))",
                     host / "runtime")
        if json.loads(status.stdout)["share"] != NEW_SHARE:
            raise AssertionError("Updated supervisor did not report the new share.")
        verify_start(python, host, port, ("1.0.4", "1.0.3"), NEW_SHARE)
        run(python, host, update / "upgrade_smb_share_pair.py", "--host-root", host, "--rollback")
        run(python, host, update / "patch_host_share.py", "--host-root", host, "--rollback")
        verify_start(python, host, port, ("1.0.3", "1.0.2"))
        state = json.loads((state_dir / "state.json").read_text(encoding="utf-8"))
        if (state["share"] != OLD_SHARE or old_record.read_text() != "previous record"
                or not (host / ".npi-smb-tooling-patch.json").is_file()
                or (host / "runtime" / "data" / "secret_key.txt").read_text() != "s" * 64
                or (host / "runtime" / "storage" / "fixture.txt").read_text() != "preserved upload"):
            raise AssertionError("Rollback changed preserved host state.")
        print("Verified exact bundle: portable host upgrade, admin login/status, rollback, and preserved state.")


if __name__ == "__main__":
    main()