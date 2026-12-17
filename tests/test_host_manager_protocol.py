import os
import json
import argparse
import hashlib
from http.cookiejar import CookieJar
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
import zipfile
from urllib.error import URLError
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

from src.host_control import ControlServer
from tests import test_host_supervisor as fixtures


PROJECT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "nt" and shutil.which("dotnet"), "Windows and .NET SDK required")
class HostManagerProtocolTests(unittest.TestCase):
    def test_activity_log_excludes_untrusted_details_and_reports_write_failure(self):
        with tempfile.TemporaryDirectory(prefix="npi-manager-log-") as temporary:
            command = ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
                       "--", "activity-log-sensitive", temporary]
            result = subprocess.run(command, cwd=PROJECT, capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            contents = (Path(temporary) / "host-manager.jsonl").read_text(encoding="utf-8")
            self.assertNotIn("secret", contents)
            event = json.loads(contents)
            self.assertEqual(event["event"], "OperationFailed")
            self.assertEqual(event["operation"], "Start")
            self.assertEqual(event["errorType"], "InvalidOperationException")
            self.assertEqual(event["exitCode"], "17")
            self.assertNotIn("state", event)
            self.assertNotIn("jobId", event)
            self.assertNotIn("version", event)
            blocked = Path(temporary) / "not-a-directory"
            blocked.write_text("fixture")
            command[-1] = str(blocked)
            failed = subprocess.run(command, cwd=PROJECT, capture_output=True, text=True, timeout=90)
            self.assertNotEqual(failed.returncode, 0)
            self.assertEqual(blocked.read_text(), "fixture")

    def test_activity_log_persists_structured_events_and_rotates(self):
        with tempfile.TemporaryDirectory(prefix="npi-manager-log-") as temporary:
            command = ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
                       "--", "activity-log", temporary]
            for attempt in range(2):
                result = subprocess.run(command, cwd=PROJECT, capture_output=True, text=True, timeout=90)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            directory = Path(temporary)
            current = directory / "host-manager.jsonl"
            previous = directory / "host-manager.1.jsonl"
            self.assertTrue(current.is_file())
            self.assertTrue(previous.is_file())
            self.assertLessEqual(current.stat().st_size, 512)
            self.assertLessEqual(previous.stat().st_size, 512)
            entries = [json.loads(line) for path in (previous, current)
                       for line in path.read_text(encoding="utf-8").splitlines()]
            self.assertTrue(any(event["event"] == "UpdateStateChanged" and event["state"] == "succeeded"
                                and event["jobId"] == "12345678-1234-1234-1234-123456789abc"
                                for event in entries))
            self.assertTrue(all("timestampUtc" in event for event in entries))

    def test_csharp_client_authenticates_and_exchanges_framed_messages(self):
        server = ControlServer(lambda message: {"received": message["operation"]}).start()
        self.addCleanup(server.close)
        environment = dict(os.environ, NPI_TEST_CONTROL_KEY=server.key)
        result = subprocess.run(
            ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
             "--", server.address], cwd=PROJECT, env=environment,
            capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("status", result.stdout)
        environment["NPI_TEST_CONTROL_KEY"] = "00" * 32
        rejected = subprocess.run(
            ["dotnet", "run", "--no-build", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
             "--", server.address], cwd=PROJECT, env=environment,
            capture_output=True, text=True, timeout=30)
        self.assertNotEqual(rejected.returncode, 0)

    def test_csharp_bundle_verifier_rejects_path_traversal(self):
        build = subprocess.run(
            ["dotnet", "build", str(PROJECT / "tests" / "HostManager.ProtocolTests")],
            cwd=PROJECT, capture_output=True, text=True, timeout=90)
        self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / "hostile.zip"
            with zipfile.ZipFile(archive, "w") as package:
                package.writestr("bundle.json", '{"format":1,"files":{}}')
                package.writestr("../outside.txt", "unsafe")
            result = subprocess.run(
                ["dotnet", "run", "--no-build", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
                 "--", "verify-bundle", str(archive)], cwd=PROJECT,
                capture_output=True, text=True, timeout=90)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Invalid integration bundle file list", result.stderr)
            self.assertFalse((Path(temporary).parent / "outside.txt").exists())


@unittest.skipUnless(os.name == "nt" and shutil.which("dotnet"), "Windows and .NET SDK required")
class HostManagerLifecycleTests(unittest.TestCase):
    _build = fixtures.SupervisorProcessTests._build

    def setUp(self):
        fixtures.SupervisorProcessTests.setUp(self)

    def test_manager_uses_explicit_external_python_without_internal_runtime(self):
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "host_supervisor.py").write_text("fixture", encoding="utf-8")
        (self.root / "python-executable.txt").write_text(sys.executable, encoding="utf-8")
        result = subprocess.run(
            ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
             "--", "configured-lifecycle", str(self.root), str(PROJECT / "scripts" / "host_supervisor.py")],
            cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ready", result.stdout)

    def test_manager_refuses_invalid_explicit_external_python(self):
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "host_supervisor.py").write_text("fixture", encoding="utf-8")
        (self.root / "python_portable").mkdir()
        (self.root / "python_portable" / "python.exe").write_bytes(b"fixture")
        config = self.root / "python-executable.txt"
        command = ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
                   "--", "configured-validate", str(self.root)]
        for value in (r"..\python_portable\python.exe", r"\\server\share\python.exe",
                      str(self.root / "missing" / "python.exe")):
            with self.subTest(value=value):
                config.write_text(value, encoding="utf-8")
                result = subprocess.run(command, cwd=PROJECT, capture_output=True, text=True, timeout=100)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_manager_refuses_incomplete_shared_python_migration(self):
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "host_supervisor.py").write_text("fixture", encoding="utf-8")
        (self.root / "python_portable").mkdir()
        (self.root / "python_portable" / "python.exe").write_bytes(b"fixture")
        journal = self.runtime / ".npi-supervisor" / "shared-python-migration.json"
        command = ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
                   "--", "configured-validate", str(self.root)]
        for phase in ("switching", "rolling_back"):
            journal.write_text(json.dumps({"format": 1, "phase": phase}), encoding="utf-8")
            result = subprocess.run(command, cwd=PROJECT, capture_output=True, text=True, timeout=100)
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        candidate = json.loads((self.runtime / ".npi-supervisor" / "state.json").read_text(encoding="utf-8"))["active"]
        record = {"format": 1, "phase": "prepared", "python": sys.executable, "candidate": candidate}
        journal.write_text(json.dumps(record), encoding="utf-8")
        missing_config = subprocess.run(command, cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertNotEqual(missing_config.returncode, 0, missing_config.stdout + missing_config.stderr)
        (self.root / "python-executable.txt").write_text(sys.executable, encoding="utf-8")
        record["candidate"]["ui"] = "9.9.9"
        journal.write_text(json.dumps(record), encoding="utf-8")
        stale_state = subprocess.run(command, cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertNotEqual(stale_state.returncode, 0, stale_state.stdout + stale_state.stderr)
        record["candidate"]["ui"] = candidate["backend"]
        journal.write_text(json.dumps(record), encoding="utf-8")
        result = subprocess.run(command, cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        state_path = self.runtime / ".npi-supervisor" / "state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["active"]["ui"] = "1.0.1"
        state["active"]["backend"] = "1.0.1"
        state_path.write_text(json.dumps(state), encoding="utf-8")
        newer = subprocess.run(command, cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertEqual(newer.returncode, 0, newer.stdout + newer.stderr)

    def test_csharp_manager_starts_and_stops_disposable_supervisor(self):
        import sys
        (self.root / "python_portable").mkdir()
        (self.root / "python_portable" / "python.exe").write_bytes(b"fixture")
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "host_supervisor.py").write_text("fixture", encoding="utf-8")
        result = subprocess.run(
            ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
             "--", "lifecycle", str(self.root), sys.executable,
             str(PROJECT / "scripts" / "host_supervisor.py")],
            cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ready", result.stdout)
        self.assertEqual((self.runtime / "storage" / "upload.txt").read_text(), "upload")

    def test_manager_lifecycle_records_events_on_disk(self):
        (self.root / "python_portable").mkdir()
        (self.root / "python_portable" / "python.exe").write_bytes(b"fixture")
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "host_supervisor.py").write_text("fixture", encoding="utf-8")
        directory = self.root / "logs"
        result = subprocess.run(
            ["dotnet", "run", "--project", str(PROJECT / "tests/HostManager.ProtocolTests"),
             "--", "lifecycle-log", str(self.root), sys.executable,
             str(PROJECT / "scripts/host_supervisor.py"), str(directory)],
            cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        entries = [json.loads(line) for line in (directory / "host-manager.jsonl").read_text().splitlines()]
        events = [entry["event"] for entry in entries]
        for expected in ("HostStartRequested", "HostStarted", "HostStopRequested", "HostStopped"):
            self.assertIn(expected, events)
        self.assertTrue(any(entry["event"] == "HostProcessExited" and entry.get("exitCode") == "0"
                            for entry in entries))
        self.assertNotIn("s" * 64, json.dumps(entries))

    def test_manager_logs_supervisor_start_failure_without_error_message(self):
        (self.root / "python_portable").mkdir()
        (self.root / "python_portable" / "python.exe").write_bytes(b"fixture")
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "host_supervisor.py").write_text("fixture", encoding="utf-8")
        failed_supervisor = self.root / "failure.py"
        failed_supervisor.write_text("raise SystemExit(7)\n", encoding="utf-8")
        directory = self.root / "logs"
        result = subprocess.run(
            ["dotnet", "run", "--project", str(PROJECT / "tests/HostManager.ProtocolTests"),
             "--", "failure-log", str(self.root), sys.executable, str(failed_supervisor), str(directory)],
            cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        entries = [json.loads(line) for line in (directory / "host-manager.jsonl").read_text().splitlines()]
        self.assertTrue(any(entry["event"] == "HostProcessExited" and entry.get("exitCode") == "7"
                            for entry in entries))
        self.assertTrue(any(entry["event"] == "OperationFailed" and entry.get("operation") == "Start"
                            and entry.get("errorType") for entry in entries))
        self.assertNotIn("Supervisor exited", json.dumps(entries))

    def test_manager_owns_controller_and_supervisor_lifecycle(self):
        import sys
        (self.root / "python_portable").mkdir()
        (self.root / "python_portable" / "python.exe").write_bytes(b"fixture")
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "host_supervisor.py").write_text("fixture", encoding="utf-8")
        result = subprocess.run(
            ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
             "--", "lifecycle", str(self.root), sys.executable,
             str(PROJECT / "scripts" / "host_controller.py")],
            cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ready", result.stdout)
        self.assertFalse((self.runtime / ".npi-host.lock").exists())
        self.assertEqual((self.runtime / "storage" / "upload.txt").read_text(), "upload")

    def test_controller_updates_supervisor_and_keeps_runtime(self):
        self._exercise_supervisor_update(b"\n# Fixture supervisor update.\n", "succeeded")

    def test_controller_recovers_when_candidate_cannot_start(self):
        self._exercise_supervisor_update(b"\nthis is not valid Python!\n", "rolled_back")

    def test_controller_refuses_unsafe_journal_version(self):
        from scripts.host_controller import _handoff

        state_path = self.runtime / ".npi-supervisor" / "state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        identifier = str(uuid.uuid4())
        state["currentJob"] = identifier
        state["jobs"][identifier] = {"type": "supervisor", "state": "handoff", "version": "../outside"}
        state_path.write_text(json.dumps(state), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "version"):
            _handoff(self.runtime, "controller-key", "address", "control-key")

    def test_controller_confirms_completed_job_after_lost_reply(self):
        from unittest.mock import patch
        from scripts.host_controller import _finish

        with patch("scripts.host_controller.request_at", side_effect=[
                TimeoutError("reply lost"), {"job": {"state": "succeeded"}}]):
            self.assertIsNone(_finish("address", "control-key", "controller-key", "job", "succeeded"))

    def test_controller_retains_an_unstoppable_owned_candidate(self):
        from unittest.mock import Mock, patch
        from scripts.host_controller import _wait_ready_or_retain

        process = Mock()
        process.poll.return_value = None
        with patch("scripts.host_controller._wait_ready", side_effect=RuntimeError("unsafe stop")):
            with self.assertRaisesRegex(RuntimeError, "unsafe stop"):
                _wait_ready_or_retain(process, "address", "control-key", "controller-key", "job", "expected")
        process.wait.assert_called_once()

    def test_controller_requires_candidate_hash_and_matching_job(self):
        from unittest.mock import Mock, patch
        from scripts.host_controller import _wait_ready

        process = Mock()
        process.poll.return_value = None
        with patch("scripts.host_controller.time.monotonic", side_effect=[0, 0, 61]), \
             patch("scripts.host_controller.time.sleep"), \
             patch("scripts.host_controller.request_at", side_effect=[
                 {"ready": True, "supervisorHash": "wrong", "currentJob": {"id": "job"}},
                 {"stopping": True}]):
            self.assertFalse(_wait_ready(process, "address", "control", "controller", "job", "expected"))
        process.wait.assert_called_once_with(timeout=75)

    def test_controller_starts_without_importing_broken_supervisor(self):
        tooling = self.root / "broken-tooling"
        tooling.mkdir()
        for directory in ("scripts", "src"):
            shutil.copytree(PROJECT / directory, tooling / directory,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (tooling / "scripts" / "host_supervisor.py").write_text("invalid Python!", encoding="utf-8")
        result = subprocess.run([sys.executable, str(tooling / "scripts" / "host_controller.py"), "--help"],
                                cwd=tooling, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_manager_automatically_uses_installed_controller(self):
        (self.root / "python_portable").mkdir()
        (self.root / "python_portable" / "python.exe").write_bytes(b"fixture")
        for directory in ("scripts", "src"):
            shutil.copytree(PROJECT / directory, self.root / directory,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        result = subprocess.run(
            ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
             "--", "controller-lifecycle", str(self.root), sys.executable],
            cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("controller-ready", result.stdout)
        self.assertFalse((self.runtime / ".npi-host.lock").exists())

    def test_bootstrap_bundle_enables_manager_controller_on_existing_host(self):
        from scripts.build_supervisor_controller_bundle import build_controller_bundle
        from scripts.install_supervisor_controller import install

        (self.root / "python_portable").mkdir()
        (self.root / "python_portable" / "python.exe").write_bytes(b"fixture")
        for directory in ("scripts", "src"):
            shutil.copytree(PROJECT / directory, self.root / directory,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "host_controller.py",
                                                          "supervisor_packages.py", "supervisor_state.py"))
        package = build_controller_bundle(PROJECT, self.root, self.root / "bundles", "1.0.0",
                                          "Fixture", "Fixture tests", source_revision="fixture")
        bundle = self.root / "extracted"
        with zipfile.ZipFile(package) as archive:
            archive.extractall(bundle)
        install(self.root, bundle)
        result = subprocess.run(
            ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
             "--", "controller-lifecycle", str(self.root), sys.executable],
            cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("controller-ready", result.stdout)
        self.assertEqual((self.runtime / "storage" / "upload.txt").read_text(), "upload")
        self.assertEqual((self.runtime / "data" / "secret_key.txt").read_text(), "s" * 64)

    def test_controller_bootstrap_with_released_portable_host_and_113_pair(self):
        from scripts.build_supervisor_controller_bundle import build_controller_bundle
        from scripts.install_supervisor_controller import EXISTING_FILES, NEW_FILES
        from scripts.release_app import digest
        import socket

        artifacts = {
            "NPI-host-fresh-v1.0.0.zip": "53d45408eeaa15cbdd1c041d7b8838dabe6cddcca3d98acd95c98f17d1703a8d",
            "NPI-host-smb-fix-v1.0.0.zip": "b2b0a2f75e8a4962986851239471d08d4941e979de2833b4511c5dffd0afffb4",
            "NPI-web-pair-baseline-v1.1.2.zip": "ee9bf740ef8ec716518f30b24d39c951e9032130ef7d1a2f34946242e9c9c238",
            "web-pair-v1.1.3/NPI-ui-v1.1.3.zip": "5d81bb6e18938abd1f142c855ea17bd059c5b8c50a633c2c9566d5d6a6574511",
            "web-pair-v1.1.3/NPI-backend-v1.1.3.zip": "13042854d876658d82461983e5468a1e4065a67aa6a7ce7c88747354598de68e",
        }
        release = PROJECT / "release"
        for name, expected in artifacts.items():
            path = release / name
            if not path.is_file():
                self.skipTest(f"Released fixture missing: {name}")
            self.assertEqual(digest(path), expected, name)
        with tempfile.TemporaryDirectory(prefix="npi-controller-real-") as temporary:
            root = Path(temporary)
            host, share, output, bundle = (root / name for name in ("host", "share", "output", "bundle"))
            share.mkdir()
            with zipfile.ZipFile(release / "NPI-host-fresh-v1.0.0.zip") as archive:
                self.assertIsNone(archive.testzip())
                archive.extractall(host)
            sources = {
                "src/host_control.py": ("NPI-host-smb-fix-v1.0.0.zip", "payload/src/host_control.py"),
                "src/web_update_engine.py": ("NPI-web-pair-baseline-v1.1.2.zip", "payload/src/web_update_engine.py"),
                "scripts/host_supervisor.py": ("NPI-web-pair-baseline-v1.1.2.zip", "payload/scripts/host_supervisor.py"),
            }
            for name, (archive_name, entry) in sources.items():
                with zipfile.ZipFile(release / archive_name) as archive:
                    (host / name).write_bytes(archive.read(entry))
            python = host / "python_portable" / "python.exe"
            runtime = host / "runtime"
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
from src.release_packages import stage_typed_release
ui_dir = stage_typed_release(ui, host / "releases")
backend_dir = stage_typed_release(backend, host / "releases")
sys.path.insert(0, str(backend_dir))
import src
src.__path__.insert(0, str(backend_dir / "src"))
from scripts.init_database import initialize_database
initialize_database()
from app import create_app
create_app()
from unittest.mock import patch
from scripts.create_admin import create_admin
with patch("builtins.input", side_effect=["fixture", "fixture@example.test", "Fixture"]), \
     patch("scripts.create_admin.getpass", side_effect=["fixture-password", "fixture-password"]):
    create_admin()
from scripts.host_supervisor import adopt
adopt(argparse.Namespace(runtime=runtime, ui_directory=ui_dir, backend_directory=backend_dir,
    schema_id="npi-fresh-baseline-1", host="127.0.0.1", port=port, share=share, confirm_reviewed=True))
'''
            environment = {name: value for name, value in os.environ.items()
                           if not name.startswith("NPI_") and name not in {"SECRET_KEY", "HOST", "PORT"}}
            command = [str(python), "-B", "-c", setup, str(host),
                       str(release / "web-pair-v1.1.3/NPI-ui-v1.1.3.zip"),
                       str(release / "web-pair-v1.1.3/NPI-backend-v1.1.3.zip"), str(share), str(port)]
            result = subprocess.run(command, cwd=host, env=environment, capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            candidate_path = os.environ.get("NPI_RELEASE_TEST_DIRECTORY")
            candidate = Path(candidate_path).resolve() if candidate_path else None
            package = (candidate / "NPI-supervisor-controller-v1.0.0.zip" if candidate else
                       build_controller_bundle(PROJECT, host, output, "1.0.0", "Fixture", "Fixture tests",
                                               source_revision="fixture"))
            self.assertEqual(digest(package), package.with_suffix(".zip.sha256").read_text().split()[0])
            with zipfile.ZipFile(package) as archive:
                allowed = {"bundle.json", "patch.json", "install_supervisor_controller.py"} | {
                    "payload/" + name for name in EXISTING_FILES + NEW_FILES}
                self.assertEqual(set(archive.namelist()), allowed)
                manifest = json.loads(archive.read("bundle.json"))
                self.assertEqual(set(manifest["files"]), allowed - {"bundle.json"})
                for name, expected in manifest["files"].items():
                    self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), expected)
                archive.extractall(bundle)
            install = [str(python), "-B", str(bundle / "install_supervisor_controller.py"),
                       "--host-root", str(host), "--bundle", str(bundle)]
            old_supervisor = (host / "scripts" / "host_supervisor.py").read_bytes()
            control = host / "src" / "host_control.py"
            original_control = control.read_bytes()
            control.write_bytes(original_control + b"\n# Mismatched fixture baseline.\n")
            refused = subprocess.run(install, cwd=host, env=environment, capture_output=True, text=True, timeout=90)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("hash mismatch", refused.stderr)
            self.assertEqual((host / "scripts" / "host_supervisor.py").read_bytes(), old_supervisor)
            control.write_bytes(original_control)
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", port))
                listener.listen()
                refused = subprocess.run(install, cwd=host, env=environment, capture_output=True, text=True, timeout=90)
                self.assertNotEqual(refused.returncode, 0)
            self.assertEqual((host / "scripts" / "host_supervisor.py").read_bytes(), old_supervisor)
            payload = bundle / "payload" / "scripts" / "host_controller.py"
            original_payload = payload.read_bytes()
            payload.write_bytes(b"corrupt payload")
            refused = subprocess.run(install, cwd=host, env=environment, capture_output=True, text=True, timeout=90)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("payload hash mismatch", refused.stderr)
            self.assertEqual((host / "scripts" / "host_supervisor.py").read_bytes(), old_supervisor)
            payload.write_bytes(original_payload)
            result = subprocess.run(install, cwd=host, env=environment, capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run(
                ["dotnet", "run", "--project", str(PROJECT / "tests/HostManager.ProtocolTests"),
                 "--", "controller-lifecycle", str(host), str(python)],
                cwd=PROJECT, capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("controller-ready", result.stdout)
            if candidate:
                for name in ("NPI-ui-v1.1.4.zip", "NPI-backend-v1.1.4.zip", "NPI-supervisor-v1.0.1.zip"):
                    path = candidate / name
                    checksum = path.with_suffix(".zip.sha256")
                    self.assertEqual(digest(path), checksum.read_text().split()[0])
                    shutil.copyfile(path, share / name)
                    shutil.copyfile(checksum, share / checksum.name)
                shutil.copyfile(candidate / "NPI-pair-v1.1.4.json", share / "NPI-pair-v1.1.4.json")
            else:
                from src.release_packages import build_typed_release
                from src.supervisor_packages import build_supervisor_release
                from src.web_update_engine import build_pair_descriptor
                packages = [build_typed_release(PROJECT, share, kind, "1.1.4", "Fixture", "Fixture tests",
                                                "npi-fresh-baseline-1", ["1.1.3", "1.1.4"],
                                                source_revision="fixture") for kind in ("ui", "backend")]
                build_pair_descriptor("1.1.4", packages[0], packages[1], share)
                build_supervisor_release(PROJECT, share, "1.0.1", "Fixture", "Fixture tests",
                                         "npi-fresh-baseline-1", [{"ui": "1.1.4", "backend": "1.1.4"}],
                                         source_revision="fixture")
            self._exercise_portable_web_updates(host, python, environment, port)
            result = subprocess.run(install + ["--rollback"], cwd=host, env=environment,
                                    capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((runtime / "storage" / "fixture.txt").read_text(), "preserved upload")
            self.assertEqual((runtime / "data" / "secret_key.txt").read_text(), "s" * 64)

    def _exercise_portable_web_updates(self, host, python, environment, port):
        from src.host_control import request_at
        address = r"\\.\pipe\npi-portable-test-" + uuid.uuid4().hex
        key = "ab" * 32
        environment = dict(environment, NPI_MANAGER_CONTROL_PIPE=address, NPI_MANAGER_CONTROL_KEY=key)
        process = subprocess.Popen([str(python), "-B", str(host / "scripts" / "host_controller.py"),
                                    "run", "--runtime", str(host / "runtime")], cwd=host, env=environment,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = f"http://127.0.0.1:{port}"
        opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

        def get(path):
            with opener.open(base + path, timeout=5) as response:
                return json.load(response)

        def post(path, payload, token, timeout=10):
            request = Request(base + path, data=json.dumps(payload).encode("utf-8"), method="POST",
                              headers={"Content-Type": "application/json", "X-CSRF-Token": token})
            with opener.open(request, timeout=timeout) as response:
                return json.load(response)

        def ready():
            if process.poll() is not None:
                raise AssertionError(f"Controller exited: {process.returncode}")
            try:
                return request_at(address, key, {"operation": "status"}, timeout=1).get("ready")
            except (OSError, ValueError, TimeoutError):
                return False

        def wait_job(job_id):
            def outcome():
                try:
                    job = get("/api/admin/updates/jobs/" + job_id)["job"]
                    return job if job["state"] in {"succeeded", "failed", "rolled_back", "blocked"} else None
                except (OSError, URLError):
                    return None
            job = fixtures.wait_until(outcome, timeout=120)
            self.assertEqual(job["state"], "succeeded", job)

        try:
            fixtures.wait_until(ready, timeout=60)
            token = get("/api/auth/csrf-token")["csrfToken"]
            post("/api/auth/login", {"username": "fixture", "password": "fixture-password"}, token)
            status = get("/api/admin/updates/status")
            self.assertEqual(status["active"], {"ui": "1.1.3", "backend": "1.1.3"})
            token = status["csrfToken"]
            pair = post("/api/admin/updates/check", {}, token, timeout=75)["recommendation"]
            self.assertEqual(pair["version"], "1.1.4")
            result = post("/api/admin/updates/apply", {"type": "pair", "version": pair["version"],
                          "checksum": pair["checksum"], "idempotencyKey": str(uuid.uuid4())}, token)
            wait_job(result["jobId"])
            status = get("/api/admin/updates/status")
            self.assertEqual(status["active"], {"ui": "1.1.4", "backend": "1.1.4"})
            token = status["csrfToken"]
            candidates = post("/api/admin/updates/check", {"includeSupervisor": True}, token, timeout=75)["packages"]
            supervisor = next(item for item in candidates if item["type"] == "supervisor")
            self.assertTrue(supervisor["compatible"], supervisor)
            result = post("/api/admin/updates/apply", {"type": "supervisor", "version": supervisor["version"],
                          "checksum": supervisor["checksum"], "idempotencyKey": str(uuid.uuid4())}, token)
            wait_job(result["jobId"])
            self.assertEqual(get("/api/admin/updates/status")["supervisorVersion"], "1.0.1")
        finally:
            try:
                request_at(address, key, {"operation": "shutdown"}, timeout=3)
            except (OSError, ValueError, TimeoutError):
                pass
            try:
                process.wait(timeout=45)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=10)

    def test_admin_http_updates_supervisor_on_disposable_host(self):
        from scripts.host_supervisor import adopt
        from src.host_control import request_at
        from src.release_packages import build_typed_release, stage_typed_release
        from src.supervisor_packages import build_supervisor_release
        import socket

        tooling = self.root / "http-tooling"
        tooling.mkdir()
        for directory in ("scripts", "src"):
            shutil.copytree(PROJECT / directory, tooling / directory,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        cache = self.root / "http-cache"
        packages = [build_typed_release(PROJECT, self.share, kind, "2.0.0", "Fixture", "Fixture tests",
                                        "http-fixture", ["2.0.0"], source_revision="fixture")
                    for kind in ("ui", "backend")]
        ui, backend = [stage_typed_release(package, cache) for package in packages]
        runtime = self.root / "http-runtime"
        for directory in ("data", "config", "storage"):
            (runtime / directory).mkdir(parents=True)
        (runtime / "data" / "secret_key.txt").write_text("s" * 64, encoding="ascii")
        (runtime / "storage" / "upload.txt").write_text("preserved", encoding="utf-8")
        environment = {name: value for name, value in os.environ.items()
                       if not name.startswith("NPI_") and name not in {"SECRET_KEY", "HOST", "PORT"}}
        environment.update(NPI_APP_ROOT=str(runtime), SECRET_KEY="s" * 64)
        setup = ("from scripts.init_database import initialize_database;initialize_database();"
                 "from app import create_app;create_app();"
                 "from unittest.mock import patch;import scripts.create_admin as admin;"
                 "patch('builtins.input',side_effect=['fixture','fixture@example.test','Fixture']).start();"
                 "patch('scripts.create_admin.getpass',side_effect=['fixture-password','fixture-password']).start();"
                 "admin.create_admin()")
        initialized = subprocess.run([sys.executable, "-c", setup], cwd=PROJECT, env=environment,
                                     capture_output=True, text=True, timeout=60)
        self.assertEqual(initialized.returncode, 0, initialized.stdout + initialized.stderr)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        adopt(argparse.Namespace(runtime=runtime, ui_directory=ui, backend_directory=backend,
                                 schema_id="http-fixture", host="127.0.0.1", port=port,
                                 share=str(self.share), confirm_reviewed=True))
        candidate_source = self.source / "scripts" / "host_supervisor.py"
        candidate_source.parent.mkdir()
        candidate_source.write_bytes((PROJECT / "scripts" / "host_supervisor.py").read_bytes() + b"\n# HTTP fixture.\n")
        (self.source / "requirements.txt").write_bytes((PROJECT / "requirements.txt").read_bytes())
        build_supervisor_release(self.source, self.share, "1.0.1", "Fixture", "Fixture tests",
                                 "http-fixture", [{"ui": "2.0.0", "backend": "2.0.0"}],
                                 source_revision="fixture")
        address = r"\\.\pipe\npi-http-test-" + uuid.uuid4().hex
        key = "ab" * 32
        environment.update(NPI_MANAGER_CONTROL_PIPE=address, NPI_MANAGER_CONTROL_KEY=key)
        process = subprocess.Popen([sys.executable, "-u", str(tooling / "scripts" / "host_controller.py"),
                                    "run", "--runtime", str(runtime)], cwd=tooling, env=environment,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = f"http://127.0.0.1:{port}"
        opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

        def get(path):
            with opener.open(base + path, timeout=5) as response:
                return json.load(response)

        def post(path, payload, token, timeout=10):
            request = Request(base + path, data=json.dumps(payload).encode("utf-8"), method="POST",
                              headers={"Content-Type": "application/json", "X-CSRF-Token": token})
            with opener.open(request, timeout=timeout) as response:
                return json.load(response)

        def ready():
            if process.poll() is not None:
                raise AssertionError(f"Controller exited: {process.returncode}")
            try:
                return request_at(address, key, {"operation": "status"}, timeout=1).get("ready")
            except (OSError, ValueError, TimeoutError):
                return False

        try:
            fixtures.wait_until(ready, timeout=60)
            token = get("/api/auth/csrf-token")["csrfToken"]
            post("/api/auth/login", {"username": "fixture", "password": "fixture-password"}, token)
            token = get("/api/admin/updates/status")["csrfToken"]
            catalog = post("/api/admin/updates/check", {"includeSupervisor": True}, token, timeout=75)
            candidate = next(item for item in catalog["packages"] if item["type"] == "supervisor")
            self.assertTrue(candidate["compatible"], candidate)
            result = post("/api/admin/updates/apply", {"type": "supervisor", "version": candidate["version"],
                          "checksum": candidate["checksum"], "idempotencyKey": str(uuid.uuid4())}, token)
            job_id = result["jobId"]

            def outcome():
                try:
                    job = get("/api/admin/updates/jobs/" + job_id)["job"]
                    return job if job["state"] in {"succeeded", "failed", "rolled_back", "blocked"} else None
                except (OSError, URLError):
                    return None

            job = fixtures.wait_until(outcome, timeout=90)
            self.assertEqual(job["state"], "succeeded", job)
            self.assertEqual(get("/api/admin/updates/status")["supervisorVersion"], "1.0.1")
            self.assertEqual((runtime / "storage" / "upload.txt").read_text(), "preserved")
            self.assertEqual((runtime / "data" / "secret_key.txt").read_text(), "s" * 64)
        finally:
            try:
                request_at(address, key, {"operation": "shutdown"}, timeout=3)
            except (OSError, ValueError, TimeoutError):
                pass
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=10)

    def _exercise_supervisor_update(self, suffix, expected):
        from src.host_control import request_at
        from src.supervisor_packages import build_supervisor_release

        tooling = self.root / "tooling"
        tooling.mkdir()
        for directory in ("scripts", "src"):
            shutil.copytree(PROJECT / directory, tooling / directory,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        supervisor_source = self.source / "scripts" / "host_supervisor.py"
        supervisor_source.parent.mkdir()
        original = (tooling / "scripts" / "host_supervisor.py").read_bytes()
        supervisor_source.write_bytes(original + suffix)
        build_supervisor_release(
            self.source, self.share, "1.0.1", "Fixture", "Fixture tests", "fixture",
            [{"ui": "1.0.0", "backend": "1.0.0"}], source_revision="fixture")
        address = r"\\.\pipe\npi-controller-test-" + uuid.uuid4().hex
        key = "ab" * 32
        environment = dict(os.environ, NPI_MANAGER_CONTROL_PIPE=address,
                           NPI_MANAGER_CONTROL_KEY=key)
        process = subprocess.Popen(
            [sys.executable, "-u", str(tooling / "scripts" / "host_controller.py"),
             "run", "--runtime", str(self.runtime)], cwd=tooling, env=environment,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def send(message, timeout=5):
            return request_at(address, key, message, timeout=timeout)

        def ready():
            if process.poll() is not None:
                raise AssertionError(f"Controller exited: {process.returncode}")
            try:
                return send({"operation": "status"}, timeout=1).get("ready")
            except (OSError, ValueError, TimeoutError):
                return False

        try:
            fixtures.wait_until(ready, timeout=45)
            candidate = next(item for item in send({"operation": "check", "includeSupervisor": True}, timeout=70)["packages"]
                             if item["type"] == "supervisor" and item["version"] == "1.0.1")
            self.assertTrue(candidate["compatible"], candidate)
            job_id = send({"operation": "apply", "type": "supervisor", "version": "1.0.1",
                           "checksum": candidate["checksum"], "idempotencyKey": str(uuid.uuid4()),
                           "actor": {"id": 1, "name": "Tester"}})["jobId"]

            def outcome():
                if process.poll() is not None:
                    raise AssertionError(f"Controller exited: {process.returncode}")
                try:
                    job = send({"operation": "job", "jobId": job_id}, timeout=1)["job"]
                    return job if job["state"] in {"succeeded", "failed", "rolled_back", "blocked"} else None
                except (OSError, ValueError, TimeoutError):
                    return None

            job = fixtures.wait_until(outcome, timeout=90)
            self.assertEqual(job["state"], expected, job)
            self.assertEqual(send({"operation": "status"})["supervisorVersion"],
                             "1.0.1" if expected == "succeeded" else None)
            self.assertEqual((tooling / "scripts" / "host_supervisor.py").read_bytes(),
                             supervisor_source.read_bytes() if expected == "succeeded" else original)
            self.assertEqual((self.runtime / "storage" / "upload.txt").read_text(), "upload")
            self.assertEqual((self.runtime / "data" / "secret_key.txt").read_text(), "s" * 64)
        finally:
            try:
                send({"operation": "shutdown"}, timeout=3)
            except (OSError, ValueError, TimeoutError):
                pass
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=10)

    def test_csharp_manager_checks_and_installs_a_real_paired_release(self):
        import sys
        from src.web_update_engine import build_pair_descriptor
        ui = self._build("ui", "1.1.0", ["1.1.0"])
        backend = self._build("backend", "1.1.0", ["1.1.0"])
        build_pair_descriptor("1.1.0", ui, backend, self.share)
        (self.root / "python_portable").mkdir()
        (self.root / "python_portable" / "python.exe").write_bytes(b"fixture")
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "host_supervisor.py").write_text("fixture", encoding="utf-8")
        result = subprocess.run(
            ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
             "--", "update", str(self.root), sys.executable,
             str(PROJECT / "scripts" / "host_supervisor.py")],
            cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("succeeded", result.stdout)
        self.assertEqual((self.runtime / "storage" / "upload.txt").read_text(), "upload")

    def test_manager_logs_pair_update_and_terminal_job(self):
        from src.web_update_engine import build_pair_descriptor
        ui = self._build("ui", "1.1.0", ["1.1.0"])
        backend = self._build("backend", "1.1.0", ["1.1.0"])
        build_pair_descriptor("1.1.0", ui, backend, self.share)
        (self.root / "python_portable").mkdir()
        (self.root / "python_portable" / "python.exe").write_bytes(b"fixture")
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "host_supervisor.py").write_text("fixture", encoding="utf-8")
        directory = self.root / "logs"
        result = subprocess.run(
            ["dotnet", "run", "--project", str(PROJECT / "tests/HostManager.ProtocolTests"),
             "--", "update-log", str(self.root), sys.executable,
             str(PROJECT / "scripts/host_supervisor.py"), str(directory)],
            cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        entries = [json.loads(line) for line in (directory / "host-manager.jsonl").read_text().splitlines()]
        self.assertTrue(any(entry["event"] == "UpdateCheckRequested" for entry in entries))
        self.assertTrue(any(entry["event"] == "UpdateAvailable" and entry.get("version") == "1.1.0"
                            for entry in entries))
        self.assertTrue(any(entry["event"] == "UpdateSubmitted" and entry.get("jobId") for entry in entries))
        self.assertEqual(sum(entry["event"] == "UpdateStateChanged" and entry.get("state") == "succeeded"
                     for entry in entries), 1)
        self.assertTrue(any(entry["event"] == "HostVersionsObserved" and entry.get("uiVersion") == "1.1.0"
                    and entry.get("backendVersion") == "1.1.0" for entry in entries))
        observed_directory = self.root / "observed-logs"
        observed = subprocess.run(
            ["dotnet", "run", "--project", str(PROJECT / "tests/HostManager.ProtocolTests"),
             "--", "lifecycle-log", str(self.root), sys.executable,
             str(PROJECT / "scripts/host_supervisor.py"), str(observed_directory)],
            cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertEqual(observed.returncode, 0, observed.stdout + observed.stderr)
        observed_entries = [json.loads(line) for line in
                            (observed_directory / "host-manager.jsonl").read_text().splitlines()]
        self.assertTrue(any(entry["event"] == "UpdateStateChanged" and entry.get("state") == "succeeded"
                            for entry in observed_entries))


if __name__ == "__main__":
    unittest.main()