from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from http.cookiejar import CookieJar
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener
import zipfile

from scripts.build_web_pair_bundle import build
from scripts.release_app import digest
from scripts.verify_smb_share_bundle import OLD_SHARE, run


PROJECT = Path(__file__).resolve().parents[1]
RELEASE = PROJECT / "release"
REQUIRED = ("NPI-host-fresh-v1.0.0.zip", "NPI-host-smb-fix-v1.0.0.zip",
            "NPI-smb-share-update-v1.0.4.zip", "NPI-ui-v1.0.3.zip", "NPI-backend-v1.0.2.zip")


@unittest.skipUnless(os.name == "nt" and shutil.which("dotnet") and
                     all((RELEASE / name).is_file() for name in REQUIRED),
                     "Windows, .NET SDK, and delivered baseline archives required")
class HostManagerInstallTests(unittest.TestCase):
    @unittest.skipUnless((Path.home() / "Downloads" / "NPI-pair-upgrade-v1.1.1.zip").is_file(),
                         "The verified deployed 1.1.1 source bundle is required")
    def test_csharp_installs_111_based_pair_and_rolls_back_without_downgrade(self):
        from scripts.build_host_manager_111 import build as build_111
        source_bundle = Path.home() / "Downloads" / "NPI-pair-upgrade-v1.1.1.zip"
        with tempfile.TemporaryDirectory(prefix="npi-manager-111-test-") as temporary:
            root = Path(temporary)
            host, timeout_patch, share_patch = root / "host", root / "timeout", root / "share"
            for name, destination in ((REQUIRED[0], host), (REQUIRED[1], timeout_patch),
                                      (REQUIRED[2], share_patch)):
                with zipfile.ZipFile(RELEASE / name) as archive:
                    archive.extractall(destination)
            with zipfile.ZipFile(source_bundle) as archive:
                pair = json.loads(archive.read("pair.json"))
                for kind in ("ui", "backend"):
                    (root / f"NPI-{kind}-v1.1.1.zip").write_bytes(
                        archive.read(f"release/NPI-{kind}-v1.1.1.zip"))
            python = host / "python_portable" / "python.exe"
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            catalog = root / "catalog"
            catalog.mkdir()
            setup = r'''
import argparse, os, sys
from pathlib import Path
host, ui, backend, ui_hash, backend_hash, share, port = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], sys.argv[5], sys.argv[6], int(sys.argv[7])
runtime = host / "runtime"
for name in ("data", "config", "storage"):
    (runtime / name).mkdir(parents=True, exist_ok=True)
(runtime / "data" / "secret_key.txt").write_text("s" * 64, encoding="ascii")
(runtime / "storage" / "fixture.txt").write_text("preserved upload", encoding="utf-8")
os.environ["NPI_APP_ROOT"] = str(runtime)
from src.release_packages import stage_typed_release
ui_dir = stage_typed_release(ui, host / "releases", ui_hash)
backend_dir = stage_typed_release(backend, host / "releases", backend_hash)
sys.path.insert(0, str(backend_dir))
import src
src.__path__.insert(0, str(backend_dir / "src"))
from scripts.init_database import initialize_database
initialize_database()
from app import create_app
create_app()
import sqlite3
with sqlite3.connect(runtime / "data" / "auth_security.db") as connection:
    connection.execute("CREATE TABLE fixture_security (value TEXT)")
    connection.execute("INSERT INTO fixture_security VALUES ('preserved security data')")
    connection.commit()
from unittest.mock import patch
from scripts.create_admin import create_admin
with patch("builtins.input", side_effect=["fixture", "fixture@example.test", "Fixture"]), \
     patch("scripts.create_admin.getpass", side_effect=["fixture-password", "fixture-password"]):
    create_admin()
from scripts.host_supervisor import adopt
adopt(argparse.Namespace(runtime=runtime, ui_directory=ui_dir, backend_directory=backend_dir,
    schema_id="npi-fresh-baseline-1", host="127.0.0.1", port=port, share=share, confirm_reviewed=True))
'''
            run(python, host, "-c", setup, host, root / "NPI-ui-v1.1.1.zip", root / "NPI-backend-v1.1.1.zip",
                pair["ui"], pair["backend"], str(catalog), port)
            run(python, host, timeout_patch / "patch_host_smb.py", "--host-root", host)
            run(python, host, share_patch / "patch_host_share.py", "--host-root", host)
            supplied_candidate = os.environ.get("NPI_MANAGER_TEST_BUNDLE")
            candidate = (Path(supplied_candidate) if supplied_candidate else
                         build_111(source_bundle, root / "candidate", "Disposable host integration test"))
            state_path = host / "runtime" / ".npi-supervisor" / "state.json"
            old_state = json.loads(state_path.read_text(encoding="utf-8"))
            deployed_index = Path(old_state["active"]["deployment"]) / "static" / "index.html"
            original_index = deployed_index.read_bytes()
            supervisor_hash = digest(host / "scripts" / "host_supervisor.py")
            deployed_index.write_bytes(b"corrupt deployment")
            refused = subprocess.run(
                ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
                 "--", "install", str(host), str(candidate), digest(candidate)],
                cwd=PROJECT, capture_output=True, text=True, timeout=180)
            self.assertNotEqual(refused.returncode, 0)
            self.assertEqual(digest(host / "scripts" / "host_supervisor.py"), supervisor_hash)
            self.assertFalse((host / ".npi-pair-tooling-patch.json").exists())
            deployed_index.write_bytes(original_index)
            cached_index = Path(old_state["active"]["uiDirectory"]) / "static" / "index.html"
            cached_original = cached_index.read_bytes()
            cached_index.write_bytes(b"corrupt cached release")
            refused = subprocess.run(
                ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
                 "--", "install", str(host), str(candidate), digest(candidate)],
                cwd=PROJECT, capture_output=True, text=True, timeout=180)
            self.assertNotEqual(refused.returncode, 0)
            self.assertEqual(digest(host / "scripts" / "host_supervisor.py"), supervisor_hash)
            self.assertFalse((host / ".npi-pair-tooling-patch.json").exists())
            cached_index.write_bytes(cached_original)
            result = subprocess.run(
                ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
                 "--", "install", str(host), str(candidate), digest(candidate)],
                cwd=PROJECT, capture_output=True, text=True, timeout=180)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual((state["active"]["ui"], state["active"]["backend"]), ("1.1.2", "1.1.2"))
            record = json.loads((state_path.parent / "manual-web-pair-111.json").read_text(encoding="utf-8"))
            import sqlite3
            with closing(sqlite3.connect(record["backup"]["security"])) as connection:
                self.assertEqual(connection.execute("SELECT value FROM fixture_security").fetchone()[0],
                                 "preserved security data")
            harness = subprocess.run(
                ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
                 "--", "lifecycle", str(host), str(python), str(host / "scripts" / "host_supervisor.py")],
                cwd=PROJECT, capture_output=True, text=True, timeout=100)
            self.assertEqual(harness.returncode, 0, harness.stdout + harness.stderr)
            self._verify_111_admin_api(python, host, port)
            extracted = root / "new"
            with zipfile.ZipFile(candidate) as archive:
                archive.extractall(extracted)
            run(python, host, extracted / "upgrade_web_pair_111.py", "--host-root", host, "--rollback")
            run(python, host, extracted / "patch_host_pair_updates.py", "--host-root", host, "--rollback")
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual((state["active"]["ui"], state["active"]["backend"]), ("1.1.1", "1.1.1"))
            self.assertEqual((host / "runtime" / "storage" / "fixture.txt").read_text(), "preserved upload")
            self.assertEqual((host / "runtime" / "data" / "secret_key.txt").read_text(), "s" * 64)
            with closing(sqlite3.connect(host / "runtime" / "data" / "auth_security.db")) as connection:
                self.assertEqual(connection.execute("SELECT value FROM fixture_security").fetchone()[0],
                                 "preserved security data")
            self.assertTrue((host / ".npi-share-tooling-patch.json").exists())
            result = subprocess.run(
                ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
                 "--", "install", str(host), str(candidate), digest(candidate)],
                cwd=PROJECT, capture_output=True, text=True, timeout=180)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            supplied_web_bundle = os.environ.get("NPI_MANAGER_TEST_WEB_BUNDLE")
            if supplied_web_bundle:
                supplied_web_bundle = Path(supplied_web_bundle)
                if supplied_web_bundle.is_dir():
                    for source in supplied_web_bundle.iterdir():
                        if source.is_file():
                            shutil.copyfile(source, catalog / source.name)
                else:
                    with zipfile.ZipFile(supplied_web_bundle) as bundle:
                        for name in bundle.namelist():
                            if name != "bundle.json":
                                target = catalog / name
                                target.parent.mkdir(parents=True, exist_ok=True)
                                target.write_bytes(bundle.read(name))
            else:
                from scripts.build_web_pair_111_smoke import build as build_smoke
                build_smoke(source_bundle, catalog, "Disposable web update integration test")
            self._verify_111_admin_api(python, host, port, apply_latest=True)
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual((state["active"]["ui"], state["active"]["backend"]), ("1.1.3", "1.1.3"))
            self.assertEqual((host / "runtime" / "storage" / "fixture.txt").read_text(), "preserved upload")

    def _verify_111_admin_api(self, python, host, port, apply_latest=False):
        import signal
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith("NPI_") and key not in {"SECRET_KEY", "HOST", "PORT"}}
        process = subprocess.Popen([str(python), "-B", "scripts/host_supervisor.py", "run",
                                    "--runtime", str(host / "runtime")], cwd=host, env=environment,
                                   creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = f"http://127.0.0.1:{port}"
        opener = build_opener(HTTPCookieProcessor(CookieJar()))
        try:
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    self.fail(f"Supervisor exited before readiness: {process.returncode}")
                try:
                    with opener.open(base + "/health/ready", timeout=2) as response:
                        identity = json.load(response)
                    if (identity["ui"], identity["backend"]) == ("1.1.2", "1.1.2"):
                        break
                except (OSError, URLError, ValueError):
                    pass
                time.sleep(0.2)
            else:
                self.fail("Supervisor did not become ready.")
            with opener.open(base + "/api/auth/csrf-token", timeout=10) as response:
                token = json.load(response)["csrfToken"]
            login = Request(base + "/api/auth/login",
                            data=json.dumps({"username": "fixture", "password": "fixture-password"}).encode(),
                            headers={"Content-Type": "application/json", "X-CSRF-Token": token}, method="POST")
            with opener.open(login, timeout=10) as response:
                self.assertEqual(response.status, 200)
            with opener.open(base + "/api/admin/updates/status", timeout=10) as response:
                status = json.load(response)
            self.assertEqual(status["active"], {"ui": "1.1.2", "backend": "1.1.2"})
            if apply_latest:
                check = Request(base + "/api/admin/updates/check", data=b"{}",
                                headers={"Content-Type": "application/json", "X-CSRF-Token": status["csrfToken"]},
                                method="POST")
                with opener.open(check, timeout=75) as response:
                    recommendation = json.load(response)["recommendation"]
                self.assertEqual(recommendation["version"], "1.1.3")
                payload = {"type": "pair", "version": recommendation["version"],
                           "checksum": recommendation["checksum"],
                           "idempotencyKey": "12345678-1234-1234-1234-123456789abc"}
                submit = Request(base + "/api/admin/updates/apply", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", "X-CSRF-Token": status["csrfToken"]},
                                 method="POST")
                with opener.open(submit, timeout=10) as response:
                    job_id = json.load(response)["jobId"]
                deadline = time.monotonic() + 90
                while time.monotonic() < deadline:
                    try:
                        with opener.open(base + "/api/admin/updates/jobs/" + job_id, timeout=2) as response:
                            job = json.load(response)["job"]
                        if job["state"] in {"succeeded", "failed", "rolled_back", "blocked"}:
                            self.assertEqual(job["state"], "succeeded", job)
                            break
                    except (OSError, URLError):
                        pass
                    time.sleep(0.2)
                else:
                    self.fail("Paired web update did not finish.")
                return
            body = {"type": "pair", "version": "1.1.3", "checksum": "a" * 64,
                    "idempotencyKey": "12345678-1234-1234-1234-123456789abc"}
            request = Request(base + "/api/admin/updates/apply", data=json.dumps(body).encode(),
                              headers={"Content-Type": "application/json", "X-CSRF-Token": status["csrfToken"]},
                              method="POST")
            with self.assertRaises(HTTPError) as error:
                opener.open(request, timeout=10)
            self.assertEqual(error.exception.code, 409)
            self.assertIn("checked catalog", json.load(error.exception)["message"])
            request.remove_header("X-csrf-token")
            with self.assertRaises(HTTPError) as error:
                opener.open(request, timeout=10)
            self.assertEqual(error.exception.code, 403)
        finally:
            if process.poll() is None:
                process.send_signal(signal.CTRL_BREAK_EVENT)
                process.wait(timeout=70)
            self.assertEqual(process.returncode, 0)

    def test_csharp_installs_reviewed_baseline_on_disposable_portable_host_and_rolls_back(self):
        with tempfile.TemporaryDirectory(prefix="npi-manager-install-test-") as temporary:
            root = Path(temporary)
            host, timeout_patch, share_patch = root / "host", root / "timeout", root / "share"
            for name, destination in ((REQUIRED[0], host), (REQUIRED[1], timeout_patch),
                                      (REQUIRED[2], share_patch)):
                with zipfile.ZipFile(RELEASE / name) as archive:
                    self.assertIsNone(archive.testzip())
                    archive.extractall(destination)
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
from src.release_packages import stage_typed_release
from scripts.host_supervisor import adopt
ui_dir = stage_typed_release(ui, host / "releases")
backend_dir = stage_typed_release(backend, host / "releases")
adopt(argparse.Namespace(runtime=runtime, ui_directory=ui_dir, backend_directory=backend_dir,
    schema_id="npi-fresh-baseline-1", host="127.0.0.1", port=port, share=share, confirm_reviewed=True))
'''
            run(python, host, "-c", setup, host, RELEASE / REQUIRED[3], RELEASE / REQUIRED[4], OLD_SHARE, port)
            run(python, host, timeout_patch / "patch_host_smb.py", "--host-root", host)
            run(python, host, share_patch / "patch_host_share.py", "--host-root", host)
            run(python, host, share_patch / "upgrade_smb_share_pair.py", "--host-root", host)
            candidate = build(root / "candidate", "Disposable host integration test")
            result = subprocess.run(
                ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
                 "--", "install", str(host), str(candidate), digest(candidate)],
                cwd=PROJECT, capture_output=True, text=True, timeout=180)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("installed", result.stdout)
            state_path = host / "runtime" / ".npi-supervisor" / "state.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual((state["active"]["ui"], state["active"]["backend"]), ("1.0.5", "1.0.4"))
            harness = subprocess.run(
                ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
                 "--", "lifecycle", str(host), str(python), str(host / "scripts" / "host_supervisor.py")],
                cwd=PROJECT, capture_output=True, text=True, timeout=100)
            self.assertEqual(harness.returncode, 0, harness.stdout + harness.stderr)
            extracted = root / "new"
            with zipfile.ZipFile(candidate) as archive:
                archive.extractall(extracted)
            run(python, host, extracted / "upgrade_web_pair_baseline.py", "--host-root", host, "--rollback")
            run(python, host, extracted / "patch_host_pair_updates.py", "--host-root", host, "--rollback")
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual((state["active"]["ui"], state["active"]["backend"]), ("1.0.4", "1.0.3"))
            self.assertEqual((host / "runtime" / "storage" / "fixture.txt").read_text(), "preserved upload")
            self.assertEqual((host / "runtime" / "data" / "secret_key.txt").read_text(), "s" * 64)
            self.assertTrue((host / ".npi-share-tooling-patch.json").exists())


if __name__ == "__main__":
    unittest.main()