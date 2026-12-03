import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
from urllib.request import urlopen
import uuid
from unittest.mock import patch

from scripts.host_supervisor import Supervisor, adopt, host_lock
from src.host_control import request_at
from src.release_packages import build_typed_release, stage_typed_release


FIXTURE_SERVER = r'''
import hashlib, json, os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import sqlite3
from src.host_control import ControlServer
from src.supervised_runtime import schema_digest

if (Path(os.environ["NPI_APP_ROOT"]) / "storage" / "fail-start").exists():
    raise SystemExit(4)
index = Path("static/index.html").read_bytes()
if index == b"broken":
    raise SystemExit(4)
if index == b"schema":
    connection = sqlite3.connect(Path(os.environ["NPI_APP_ROOT"]) / "data" / "npi_requests.db")
    connection.execute("CREATE TABLE unexpected_change (id INTEGER)")
    connection.commit()
    connection.close()
    raise SystemExit(4)
identity = {"ui": os.environ["NPI_UI_VERSION"], "backend": os.environ["NPI_BACKEND_VERSION"],
            "schemaDigest": schema_digest(Path(os.environ["NPI_APP_ROOT"]) / "data" / "npi_requests.db"),
            "indexHash": hashlib.sha256(index).hexdigest()}
def control(message):
    if message["operation"] == "identity":
        return identity
    gate = Path(os.environ["NPI_APP_ROOT"]) / "storage" / "quiesced"
    if message["operation"] == "quiesce":
        gate.write_text("yes")
    if message["operation"] == "resume":
        gate.unlink(missing_ok=True)
    if message["operation"] == "drain" and (Path(os.environ["NPI_APP_ROOT"]) / "storage" / "hold").exists():
        return {"inFlight": 1}
    return {"inFlight": 0}
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps(identity).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass
def run_server():
    pipe = ControlServer(control, address=os.environ["NPI_RUNTIME_PIPE"], key=os.environ["NPI_RUNTIME_KEY"])
    pipe.start()
    try:
        HTTPServer((os.environ["HOST"], int(os.environ["PORT"])), Handler).serve_forever()
    finally:
        pipe.close()
'''


def wait_until(predicate, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.1)
    raise AssertionError("Timed out waiting for supervisor.")


class SupervisorProcessTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / ("supervisor-test-" + uuid.uuid4().hex[:8])
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root)
        self.source = self.root / "source"
        for name in ("app/__init__.py", "src/database.py", "static/index.html",
                     "static/admin.html", "static/login.html", "static/register.html"):
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture", encoding="utf-8")
        (self.source / "server.py").write_text(FIXTURE_SERVER, encoding="utf-8")
        (self.source / "requirements.txt").write_text("Flask==3.1.3\n", encoding="utf-8")
        self.share = self.root / "releases"
        self.cache = self.root / "cache"
        ui = self._build("ui", "1.0.0", ["1.0.0", "1.1.0"])
        backend = self._build("backend", "1.0.0", ["1.0.0", "1.1.0", "1.2.0"])
        self.ui = stage_typed_release(ui, self.cache)
        self.backend = stage_typed_release(backend, self.cache)
        self.runtime = self.root / "runtime"
        for name in ("data", "config", "storage"):
            (self.runtime / name).mkdir(parents=True)
        with closing(sqlite3.connect(self.runtime / "data" / "npi_requests.db")) as connection:
            connection.execute("CREATE TABLE users (user_id INTEGER PRIMARY KEY, name TEXT)")
            connection.execute("INSERT INTO users VALUES (1, 'preserved')")
            connection.commit()
        (self.runtime / "data" / "secret_key.txt").write_text("s" * 64, encoding="utf-8")
        (self.runtime / "storage" / "upload.txt").write_text("upload", encoding="utf-8")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        adopt(argparse.Namespace(runtime=self.runtime, ui_directory=self.ui,
                                 backend_directory=self.backend, schema_id="fixture",
                                 host="127.0.0.1", port=self.port, share=str(self.share),
                                 confirm_reviewed=True))

    def _build(self, kind, version, compatible):
        return build_typed_release(self.source, self.share, kind, version,
                                   "Fixture", "Fixture tests", "fixture", compatible,
                                   source_revision="fixture")

    def test_manager_can_supply_an_authenticated_private_control_channel(self):
        address = (r"\\.\pipe\npi-manager-test-" + uuid.uuid4().hex if os.name == "nt"
                   else str(self.root / "manager.sock"))
        key = "ab" * 32
        supervisor = Supervisor(self.runtime, control_address=address, control_key=key)
        supervisor.control.start()
        try:
            self.assertTrue(request_at(address, key, {"operation": "status"})["available"])
            with self.assertRaises((OSError, ValueError)):
                request_at(address, "cd" * 32, {"operation": "status"}, timeout=2)
        finally:
            supervisor.control.close()
        with self.assertRaises(ValueError):
            Supervisor(self.runtime, control_address=address)

    def test_manager_shutdown_drains_and_stops_owned_supervisor(self):
        supervisor, errors = self._start_supervisor()
        child = supervisor.process
        response = request_at(supervisor.control.address, supervisor.control.key,
                              {"operation": "shutdown"})
        self.assertTrue(response["stopping"])
        wait_until(lambda: child.poll() is not None, timeout=30)
        self.assertEqual(errors, [])

    def test_manager_shutdown_refuses_an_active_update(self):
        supervisor = Supervisor(self.runtime)
        supervisor.data["currentJob"] = "active-job"
        with self.assertRaisesRegex(ValueError, "update is active"):
            supervisor.handle({"operation": "shutdown"})
        self.assertFalse(supervisor.stop_event.is_set())

    def test_supervisor_catalog_requires_a_controller(self):
        ui_catalog = {"packages": [], "recommendation": None, "invalidPairCount": 0}
        candidate = {"type": "supervisor", "version": "1.0.1", "checksum": "a" * 64,
                     "compatible": True, "notes": "Fixture", "reason": ""}
        with patch.dict(os.environ, {"NPI_SUPERVISOR_CONTROLLER": "1"}):
            supervisor = Supervisor(self.runtime)
        with patch("scripts.host_supervisor.catalog", return_value={**ui_catalog, "packages": [candidate]}) as reader:
            result = supervisor.handle({"operation": "check", "includeSupervisor": True})
        self.assertIn(candidate, result["packages"])
        self.assertTrue(supervisor.handle({"operation": "status"})["supervisorUpdateAvailable"])
        self.assertTrue(reader.call_args.kwargs["include_supervisor"])
        self.assertEqual(reader.call_args.kwargs["timeout"], 60)
        with patch("scripts.host_supervisor.catalog", return_value=ui_catalog) as reader:
            result = supervisor.handle({"operation": "check"})
        self.assertNotIn(candidate, result["packages"])
        self.assertNotIn("include_supervisor", reader.call_args.kwargs)
        with patch.dict(os.environ, {}, clear=True):
            without_controller = Supervisor(self.runtime)
        with patch("scripts.host_supervisor.catalog", return_value=ui_catalog) as reader:
            result = without_controller.handle({"operation": "check"})
        self.assertNotIn(candidate, result["packages"])
        self.assertFalse(without_controller.handle({"operation": "status"})["supervisorUpdateAvailable"])
        self.assertNotIn("include_supervisor", reader.call_args.kwargs)

    def test_controller_cannot_abort_without_an_active_handoff(self):
        with patch.dict(os.environ, {"NPI_SUPERVISOR_CONTROLLER": "1",
                                     "NPI_SUPERVISOR_CONTROLLER_KEY": "a" * 64}, clear=True):
            supervisor = Supervisor(self.runtime)
        with self.assertRaisesRegex(ValueError, "handoff"):
            supervisor.handle({"operation": "controller-abort", "key": "a" * 64, "jobId": None})
        self.assertFalse(supervisor.stop_event.is_set())

    def test_controller_bootstrap_installs_and_rolls_back_tooling_only(self):
        from scripts import install_supervisor_controller as installer
        from scripts.install_supervisor_controller import EXISTING_FILES, NEW_FILES, install

        project = Path(__file__).resolve().parents[1]
        bundle = self.root / "controller-bundle"
        plan = {}
        originals = {}
        for name in EXISTING_FILES + NEW_FILES:
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            source = (project / name).read_bytes()
            if name in EXISTING_FILES:
                target.write_bytes(source)
                originals[name] = source
            payload = bundle / "payload" / name
            payload.parent.mkdir(parents=True, exist_ok=True)
            payload.write_bytes(source + b"\n# Reviewed fixture.\n")
            plan[name] = {"before": hashlib.sha256(source).hexdigest() if name in EXISTING_FILES else None,
                          "after": hashlib.sha256(payload.read_bytes()).hexdigest()}
        (bundle / "patch.json").write_text(json.dumps({"files": plan}), encoding="utf-8")
        state_path = self.runtime / ".npi-supervisor" / "state.json"
        state_before = state_path.read_bytes()
        deployment_control = Path(json.loads(state_before)["active"]["deployment"]) / "src" / "host_control.py"
        original_control = deployment_control.read_bytes()
        script = self.root / "scripts" / "host_supervisor.py"
        script.write_bytes(b"not the reviewed baseline")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            install(self.root, bundle)
        self.assertFalse((self.root / "scripts" / "host_controller.py").exists())
        script.write_bytes(originals["scripts/host_supervisor.py"])
        with host_lock(self.runtime):
            with self.assertRaisesRegex(RuntimeError, "Host lock exists"):
                install(self.root, bundle)
        self.assertFalse((self.root / "scripts" / "host_controller.py").exists())
        deployment_index = deployment_control.parent.parent / "static" / "index.html"
        reviewed_index = deployment_index.read_bytes()
        deployment_index.write_bytes(b"corrupt deployment")
        with self.assertRaisesRegex(ValueError, "deployment"):
            install(self.root, bundle)
        self.assertFalse((self.root / "scripts" / "host_controller.py").exists())
        deployment_index.write_bytes(reviewed_index)
        with patch("src.release_packages.check_host_pair", side_effect=ValueError("dependency mismatch")):
            with self.assertRaisesRegex(ValueError, "dependency mismatch"):
                install(self.root, bundle)
        self.assertFalse((self.root / "scripts" / "host_controller.py").exists())
        with patch.object(installer, "_replace", wraps=installer._replace) as replace_calls:
            install(self.root, bundle)
        written = [str(call.args[0].relative_to(self.root)).replace("\\", "/") for call in replace_calls.call_args_list]
        for name in NEW_FILES + ("src/web_update_engine.py", "src/release_packages.py"):
            self.assertLess(written.index(name), written.index("scripts/host_supervisor.py"))
        for name in EXISTING_FILES + NEW_FILES:
            self.assertEqual((self.root / name).read_bytes(), (bundle / "payload" / name).read_bytes())
        self.assertEqual(deployment_control.read_bytes(), (bundle / "payload" / "src" / "host_control.py").read_bytes())
        self.assertEqual(state_path.read_bytes(), state_before)
        self.assertEqual((self.runtime / "storage" / "upload.txt").read_text(), "upload")
        replace = installer._replace
        rollback_writes = []

        def interrupt_rollback(path, content):
            rollback_writes.append(path)
            if len(rollback_writes) == 3:
                raise KeyboardInterrupt()
            return replace(path, content)

        with patch.object(installer, "_replace", side_effect=interrupt_rollback):
            with self.assertRaisesRegex(RuntimeError, "host lock retained"):
                install(self.root, bundle, rollback=True)
        self.assertEqual(json.loads((self.root / installer.MARKER).read_text())["phase"], "rolling_back")
        lock = self.runtime / ".npi-host.lock"
        self.assertEqual(int(lock.read_text(encoding="ascii").split()[0]), os.getpid())
        lock.unlink()
        install(self.root, bundle, rollback=True)
        for name in EXISTING_FILES:
            self.assertEqual((self.root / name).read_bytes(), originals[name])
        for name in NEW_FILES:
            self.assertFalse((self.root / name).exists())
        for name in ("scripts/__init__.py", "scripts/release_app.py", "src/__init__.py"):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((project / name).read_bytes())
        def interrupt_after_supervisor(path, content):
            replace(path, content)
            if path == self.root / "scripts" / "host_supervisor.py":
                raise KeyboardInterrupt()

        with patch.object(installer, "_replace", side_effect=interrupt_after_supervisor):
            with self.assertRaisesRegex(RuntimeError, "host lock retained"):
                install(self.root, bundle)
        self.assertTrue(all((self.root / name).is_file() for name in NEW_FILES))
        lock = self.runtime / ".npi-host.lock"
        self.assertEqual(int(lock.read_text(encoding="ascii").split()[0]), os.getpid())
        lock.unlink()
        recovered = subprocess.run(
            [sys.executable, str(project / "scripts" / "install_supervisor_controller.py"),
             "--host-root", str(self.root), "--bundle", str(bundle), "--rollback"],
            cwd=project, capture_output=True, text=True, timeout=30)
        self.assertEqual(recovered.returncode, 0, recovered.stdout + recovered.stderr)
        for name in NEW_FILES:
            self.assertFalse((self.root / name).exists())
        self.assertEqual(deployment_control.read_bytes(), original_control)
        self.assertEqual(state_path.read_bytes(), state_before)
        writes = []

        def interrupt(path, content):
            writes.append(path)
            if len(writes) == 3:
                raise KeyboardInterrupt()
            return replace(path, content)

        with patch.object(installer, "_replace", side_effect=interrupt):
            with self.assertRaisesRegex(RuntimeError, "host lock retained"):
                install(self.root, bundle)
        self.assertTrue((self.root / installer.MARKER).is_file())
        lock = self.runtime / ".npi-host.lock"
        self.assertEqual(int(lock.read_text(encoding="ascii").split()[0]), os.getpid())
        lock.unlink()
        install(self.root, bundle, rollback=True)
        for name in EXISTING_FILES:
            self.assertEqual((self.root / name).read_bytes(), originals[name])
        for name in NEW_FILES:
            self.assertFalse((self.root / name).exists())

    def test_check_recommends_latest_declared_compatible_pair_without_downgrade(self):
        from scripts.release_app import digest
        for version in ("1.2.0", "1.10.0"):
            ui = self._build("ui", version, [version])
            backend = self._build("backend", version, [version])
            descriptor = {"format": 1, "version": version,
                          "ui": {"version": version, "checksum": digest(ui)},
                          "backend": {"version": version, "checksum": digest(backend)}}
            (self.share / f"NPI-pair-v{version}.json").write_text(json.dumps(descriptor), encoding="utf-8")
        result = Supervisor(self.runtime).handle({"operation": "check"})
        self.assertEqual(result["recommendation"]["version"], "1.10.0")
        self.assertEqual(result["recommendation"]["ui"]["version"], "1.10.0")
        self.assertEqual(result["recommendation"]["backend"]["version"], "1.10.0")

    def test_check_skips_corrupt_and_downgrade_pairs_with_warning(self):
        from scripts.release_app import digest
        good_ui = self._build("ui", "1.1.0", ["1.1.0"])
        good_backend = self._build("backend", "1.1.0", ["1.1.0"])
        old_ui = self._build("ui", "0.9.0", ["2.0.0"])
        new_backend = self._build("backend", "2.0.0", ["0.9.0"])
        for release, ui, backend, ui_version, backend_version in (
                ("1.1.0", good_ui, good_backend, "1.1.0", "1.1.0"),
                ("2.0.0", old_ui, new_backend, "0.9.0", "2.0.0")):
            descriptor = {"format": 1, "version": release,
                          "ui": {"version": ui_version, "checksum": digest(ui)},
                          "backend": {"version": backend_version, "checksum": digest(backend)}}
            (self.share / f"NPI-pair-v{release}.json").write_text(json.dumps(descriptor), encoding="utf-8")
        (self.share / "NPI-pair-v3.0.0.json").write_text("invalid", encoding="utf-8")
        result = Supervisor(self.runtime).handle({"operation": "check"})
        self.assertEqual(result["recommendation"]["version"], "1.1.0")
        self.assertEqual(result["invalidPairCount"], 1)

    def test_built_pair_descriptor_is_discovered_by_supervisor(self):
        from src.web_update_engine import build_pair_descriptor
        ui = self._build("ui", "1.1.0", ["1.1.0"])
        backend = self._build("backend", "1.1.0", ["1.1.0"])
        build_pair_descriptor("1.2.0", ui, backend, self.share)
        result = Supervisor(self.runtime).handle({"operation": "check"})
        self.assertEqual(result["recommendation"]["version"], "1.2.0")
        self.assertEqual(result["recommendation"]["ui"]["version"], "1.1.0")
        self.assertEqual(result["recommendation"]["backend"]["version"], "1.1.0")

    def test_pair_update_stages_both_components_and_preserves_runtime(self):
        from scripts.release_app import digest
        (self.source / "static" / "index.html").write_text("updated", encoding="utf-8")
        ui = self._build("ui", "1.1.0", ["1.1.0"])
        backend = self._build("backend", "1.1.0", ["1.1.0"])
        descriptor = {"format": 1, "version": "1.1.0",
                      "ui": {"version": "1.1.0", "checksum": digest(ui)},
                      "backend": {"version": "1.1.0", "checksum": digest(backend)}}
        (self.share / "NPI-pair-v1.1.0.json").write_text(json.dumps(descriptor), encoding="utf-8")
        supervisor, errors = self._start_supervisor()
        def send(message, timeout=10):
            return request_at(supervisor.control.address, supervisor.control.key, message, timeout)
        candidate = send({"operation": "check"})["recommendation"]
        message = {"operation": "apply", "type": "pair", "version": candidate["version"],
                   "checksum": candidate["checksum"], "idempotencyKey": str(uuid.uuid4()),
                   "actor": {"id": 1, "name": "Tester"}}
        result = send(message)
        self.assertEqual(send(message)["jobId"], result["jobId"])
        job = wait_until(lambda: _terminal(send, result["jobId"]))
        self.assertEqual(job["state"], "succeeded", job)
        self.assertEqual(send({"operation": "status"})["active"], {"ui": "1.1.0", "backend": "1.1.0"})
        self.assertEqual((self.runtime / "storage" / "upload.txt").read_text(), "upload")
        self.assertEqual((self.runtime / "data" / "secret_key.txt").read_text(), "s" * 64)
        self.assertEqual(errors, [])

    def test_pair_changed_after_check_is_rejected_before_downtime(self):
        from scripts.release_app import digest
        ui = self._build("ui", "1.1.0", ["1.1.0"])
        backend = self._build("backend", "1.1.0", ["1.1.0"])
        descriptor = {"format": 1, "version": "1.1.0",
                      "ui": {"version": "1.1.0", "checksum": digest(ui)},
                      "backend": {"version": "1.1.0", "checksum": digest(backend)}}
        path = self.share / "NPI-pair-v1.1.0.json"
        path.write_text(json.dumps(descriptor), encoding="utf-8")
        supervisor, errors = self._start_supervisor()
        def send(message, timeout=10):
            return request_at(supervisor.control.address, supervisor.control.key, message, timeout)
        candidate = send({"operation": "check"})["recommendation"]
        path.write_text(json.dumps(descriptor, indent=2), encoding="utf-8")
        original_pid = supervisor.process.pid
        result = send({"operation": "apply", "type": "pair", "version": candidate["version"],
                       "checksum": candidate["checksum"], "idempotencyKey": str(uuid.uuid4()),
                       "actor": {"id": 1, "name": "Tester"}})
        job = wait_until(lambda: _terminal(send, result["jobId"]))
        self.assertEqual(job["state"], "failed")
        self.assertIn("changed", job["message"])
        self.assertEqual(supervisor.process.pid, original_pid)
        self.assertEqual(send({"operation": "status"})["active"], {"ui": "1.0.0", "backend": "1.0.0"})
        self.assertEqual(errors, [])

    def test_failed_pair_start_recovers_previous_pair(self):
        from scripts.release_app import digest
        (self.source / "static" / "index.html").write_text("broken", encoding="utf-8")
        ui = self._build("ui", "1.1.0", ["1.1.0"])
        backend = self._build("backend", "1.1.0", ["1.1.0"])
        descriptor = {"format": 1, "version": "1.1.0",
                      "ui": {"version": "1.1.0", "checksum": digest(ui)},
                      "backend": {"version": "1.1.0", "checksum": digest(backend)}}
        (self.share / "NPI-pair-v1.1.0.json").write_text(json.dumps(descriptor), encoding="utf-8")
        supervisor, errors = self._start_supervisor()
        def send(message, timeout=10):
            return request_at(supervisor.control.address, supervisor.control.key, message, timeout)
        candidate = send({"operation": "check"})["recommendation"]
        result = send({"operation": "apply", "type": "pair", "version": candidate["version"],
                       "checksum": candidate["checksum"], "idempotencyKey": str(uuid.uuid4()),
                       "actor": {"id": 1, "name": "Tester"}})
        job = wait_until(lambda: _terminal(send, result["jobId"]))
        self.assertEqual(job["state"], "rolled_back", job)
        self.assertEqual(send({"operation": "status"})["active"], {"ui": "1.0.0", "backend": "1.0.0"})
        self.assertEqual((self.runtime / "storage" / "upload.txt").read_text(), "upload")
        self.assertEqual(errors, [])

    def test_legacy_share_uses_new_release_location_and_reports_actual_share(self):
        state_path = self.runtime / ".npi-supervisor" / "state.json"
        data = json.loads(state_path.read_text(encoding="utf-8"))
        data["share"] = r"\\10.240.32.42\osv\NPI\SharedData\NPI_DATA_COLLECTION\releases"
        state_path.write_text(json.dumps(data), encoding="utf-8")
        supervisor = Supervisor(self.runtime)
        expected = r"\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases"
        self.assertEqual(supervisor.handle({"operation": "status"})["share"], expected)
        with patch("scripts.host_supervisor.catalog", return_value={"packages": []}) as reader:
            supervisor.handle({"operation": "check"})
        self.assertEqual(reader.call_args.args[0], expected)
        supervisor.state.save()
        self.assertEqual(json.loads(state_path.read_text(encoding="utf-8"))["share"], data["share"])

    def test_slow_share_gets_sixty_seconds_and_failure_clears_previous_catalog(self):
        supervisor = Supervisor(self.runtime)
        self.assertEqual(supervisor.handle({"operation": "status"})["share"], str(self.share))
        result = {"packages": [{"type": "ui", "version": "1.0.0"}]}
        with patch("scripts.host_supervisor.catalog", return_value=result) as reader:
            self.assertEqual(supervisor.handle({"operation": "check"}), result)
            self.assertEqual(reader.call_args.kwargs["timeout"], 60)
        for error in (TimeoutError("Release share operation timed out."),
                      ValueError("[WinError 3] missing share path")):
            supervisor.catalog = result["packages"]
            with patch("scripts.host_supervisor.catalog", side_effect=error):
                response = supervisor.handle({"operation": "check"})
            self.assertTrue(response["error"])
            self.assertIn("SMB", response["message"])
            self.assertIn(str(error), response["message"])
            self.assertEqual(supervisor.catalog, [])

    def _start_supervisor(self):
        supervisor = Supervisor(self.runtime)
        errors = []
        def run():
            try:
                supervisor.run()
            except BaseException as error:
                errors.append(error)
        thread = threading.Thread(target=run)
        thread.start()
        def stop():
            (self.runtime / "storage" / "hold").unlink(missing_ok=True)
            supervisor.stop_event.set()
            thread.join(75)
            if thread.is_alive():
                raise AssertionError("Supervisor failed to stop.")
        self.addCleanup(stop)
        def ready():
            if errors:
                raise errors[0]
            return _ready(supervisor)
        wait_until(ready, timeout=45)
        return supervisor, errors

    def _submit(self, supervisor, version="1.1.0", key=None):
        def send(message, timeout=10):
            return request_at(supervisor.control.address, supervisor.control.key, message, timeout)
        packages = send({"operation": "check"})["packages"]
        candidate = next(p for p in packages if p["type"] == "ui" and p["version"] == version)
        return send, send({"operation": "apply", "type": "ui", "version": version,
                           "checksum": candidate["checksum"], "idempotencyKey": key or str(uuid.uuid4()),
                           "actor": {"id": 1, "name": "Tester"}})

    def test_real_child_restart_update_and_failed_candidate_rollback(self):
        (self.source / "static" / "index.html").write_text("updated", encoding="utf-8")
        self._build("ui", "1.1.0", ["1.0.0", "1.1.0"])
        (self.source / "static" / "index.html").write_text("broken", encoding="utf-8")
        self._build("ui", "1.2.0", ["1.0.0", "1.1.0"])
        with (self.source / "server.py").open("a", encoding="utf-8") as stream:
            stream.write("\n# Second fixture backend release.\n")
        self._build("backend", "1.1.0", ["1.1.0", "1.2.0"])
        supervisor = Supervisor(self.runtime)
        errors = []
        def run():
            try:
                supervisor.run()
            except BaseException as error:
                errors.append(error)
        thread = threading.Thread(target=run)
        thread.start()
        try:
            wait_until(lambda: supervisor.process and supervisor.process.poll() is None)
            def send(message, timeout=10):
                return request_at(supervisor.control.address, supervisor.control.key, message, timeout)
            wait_until(lambda: _ready(supervisor))
            old_pid = supervisor.process.pid
            supervisor.process.kill()
            wait_until(lambda: supervisor.process and supervisor.process.pid != old_pid
                       and supervisor.process.poll() is None)
            wait_until(lambda: _ready(supervisor))
            for kind, version, terminal, active in (
                    ("ui", "1.1.0", "succeeded", {"ui": "1.1.0", "backend": "1.0.0"}),
                    ("backend", "1.1.0", "succeeded", {"ui": "1.1.0", "backend": "1.1.0"}),
                    ("ui", "1.2.0", "rolled_back", {"ui": "1.1.0", "backend": "1.1.0"})):
                candidates = send({"operation": "check"})["packages"]
                candidate = next(p for p in candidates if p["type"] == kind and p["version"] == version)
                self.assertTrue(candidate["compatible"], candidate)
                message = {"operation": "apply", "type": kind, "version": version,
                           "checksum": candidate["checksum"], "idempotencyKey": str(uuid.uuid4()),
                           "actor": {"id": 1, "name": "Tester"}}
                result = send(message)
                job_id = result["jobId"]
                self.assertEqual(send(message)["jobId"], job_id)
                different = dict(message, version="9.9.9")
                self.assertTrue(send(different)["error"])
                job = wait_until(lambda: _terminal(send, job_id))
                self.assertEqual(job["state"], terminal, job)
                self.assertEqual(send({"operation": "status"})["active"], active)
                self.assertTrue(Path(job["backup"]["archive"]).is_file())
                self.assertEqual(Path(job["backup"]["secret"]).read_text(), "s" * 64)
            with closing(sqlite3.connect(self.runtime / "data" / "npi_requests.db")) as connection:
                self.assertEqual(connection.execute("SELECT name FROM users").fetchone()[0], "preserved")
            self.assertEqual((self.runtime / "storage" / "upload.txt").read_text(), "upload")
            self.assertEqual((self.runtime / "data" / "secret_key.txt").read_text(), "s" * 64)
        finally:
            supervisor.stop_event.set()
            thread.join(35)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        restarted, restart_errors = self._start_supervisor()
        status = request_at(restarted.control.address, restarted.control.key,
                            {"operation": "status"})
        self.assertEqual(status["active"], {"ui": "1.1.0", "backend": "1.1.0"})
        self.assertEqual(status["previous"], {"ui": "1.1.0", "backend": "1.0.0"})
        self.assertEqual(status["lastJob"]["state"], "rolled_back")
        self.assertEqual(restart_errors, [])

    def test_inflight_timeout_does_not_stop_child(self):
        (self.source / "static" / "index.html").write_text("updated", encoding="utf-8")
        self._build("ui", "1.1.0", ["1.0.0"])
        supervisor = Supervisor(self.runtime)
        errors = []
        def run():
            try:
                supervisor.run()
            except BaseException as error:
                errors.append(error)
        thread = threading.Thread(target=run)
        thread.start()
        try:
            wait_until(lambda: _ready(supervisor))
            pid = supervisor.process.pid
            hold = self.runtime / "storage" / "hold"
            hold.write_text("active request", encoding="utf-8")
            def send(message, timeout=10):
                return request_at(supervisor.control.address, supervisor.control.key, message, timeout)
            candidates = send({"operation": "check"})["packages"]
            candidate = next(p for p in candidates if p["type"] == "ui" and p["version"] == "1.1.0")
            with patch("scripts.host_supervisor.DRAIN_TIMEOUT", 1):
                result = send({"operation": "apply", "type": "ui", "version": "1.1.0",
                               "checksum": candidate["checksum"], "idempotencyKey": str(uuid.uuid4()),
                               "actor": {"id": 1, "name": "Tester"}})
                job = wait_until(lambda: _terminal(send, result["jobId"]))
            self.assertEqual(job["state"], "failed")
            self.assertIn("did not drain", job["message"])
            self.assertEqual(supervisor.process.pid, pid)
            self.assertIsNone(supervisor.process.poll())
            self.assertEqual(send({"operation": "status"})["active"],
                             {"ui": "1.0.0", "backend": "1.0.0"})
            self.assertFalse((self.runtime / "storage" / "quiesced").exists())
            hold.unlink()
        finally:
            (self.runtime / "storage" / "hold").unlink(missing_ok=True)
            supervisor.stop_event.set()
            thread.join(35)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])

    def test_backup_failure_recovers_old_code_and_preserves_data(self):
        (self.source / "static" / "index.html").write_text("updated", encoding="utf-8")
        self._build("ui", "1.1.0", ["1.0.0"])
        supervisor, errors = self._start_supervisor()
        with patch("scripts.host_supervisor.backup_runtime", side_effect=OSError("disk unavailable")):
            send, result = self._submit(supervisor)
            job = wait_until(lambda: _terminal(send, result["jobId"]))
        self.assertEqual(job["state"], "rolled_back")
        self.assertEqual(send({"operation": "status"})["active"],
                         {"ui": "1.0.0", "backend": "1.0.0"})
        self.assertTrue(supervisor.ready)
        self.assertEqual((self.runtime / "storage" / "upload.txt").read_text(), "upload")
        self.assertEqual(errors, [])

    def test_schema_change_blocks_automatic_rollback(self):
        (self.source / "static" / "index.html").write_text("schema", encoding="utf-8")
        self._build("ui", "1.1.0", ["1.0.0"])
        supervisor, errors = self._start_supervisor()
        send, result = self._submit(supervisor)
        def blocked_job():
            with supervisor.state.lock:
                job = supervisor.data["jobs"][result["jobId"]]
                return dict(job) if job["state"] == "blocked" else None
        job = wait_until(blocked_job)
        self.assertIn("schema changed", job["message"].lower())
        self.assertTrue(supervisor.data["halted"])
        self.assertEqual(supervisor.data["active"]["ui"], "1.0.0")
        with closing(sqlite3.connect(self.runtime / "data" / "npi_requests.db")) as connection:
            self.assertEqual(connection.execute("SELECT name FROM users").fetchone()[0], "preserved")
            self.assertIsNotNone(connection.execute(
                "SELECT name FROM sqlite_master WHERE name='unexpected_change'").fetchone())
        with self.assertRaisesRegex(RuntimeError, "blocked"):
            Supervisor(self.runtime)

    def test_serializes_updates_and_rejects_stale_checksum(self):
        (self.source / "static" / "index.html").write_text("updated", encoding="utf-8")
        package = self._build("ui", "1.1.0", ["1.0.0"])
        supervisor, errors = self._start_supervisor()
        hold = self.runtime / "storage" / "hold"
        hold.write_text("active", encoding="utf-8")
        send, result = self._submit(supervisor)
        wait_until(lambda: supervisor.data["jobs"][result["jobId"]]["state"] == "draining")
        candidate = next(p for p in send({"operation": "check"})["packages"]
                         if p["type"] == "ui" and p["version"] == "1.1.0")
        other = send({"operation": "apply", "type": "ui", "version": "1.1.0",
                      "checksum": candidate["checksum"], "idempotencyKey": str(uuid.uuid4()),
                      "actor": {"id": 1, "name": "Tester"}})
        self.assertTrue(other["error"])
        self.assertIn("already active", other["message"])
        hold.unlink()
        self.assertEqual(wait_until(lambda: _terminal(send, result["jobId"]))["state"], "succeeded")
        candidates = send({"operation": "check"})["packages"]
        selected = next(p for p in candidates if p["type"] == "ui" and p["version"] == "1.1.0")
        package.with_suffix(".zip.sha256").write_text("0" * 64 + "  " + package.name, encoding="ascii")
        result = send({"operation": "apply", "type": "ui", "version": "1.1.0",
                       "checksum": selected["checksum"], "idempotencyKey": str(uuid.uuid4()),
                       "actor": {"id": 1, "name": "Tester"}})
        job = wait_until(lambda: _terminal(send, result["jobId"]))
        self.assertEqual(job["state"], "failed")
        self.assertIn("changed", job["message"])
        self.assertEqual(send({"operation": "status"})["active"]["ui"], "1.1.0")
        self.assertEqual(errors, [])

    def test_unavailable_share_and_corrupt_package_are_explicit(self):
        (self.source / "static" / "index.html").write_text("updated", encoding="utf-8")
        package = self._build("ui", "1.1.0", ["1.0.0"])
        supervisor, errors = self._start_supervisor()
        pid = supervisor.process.pid
        supervisor.data["share"] = str(self.root / "missing-share")
        unavailable = request_at(supervisor.control.address, supervisor.control.key,
                                 {"operation": "check"})
        self.assertTrue(unavailable["error"])
        self.assertIn("missing-share", unavailable["message"])
        self.assertIn("SMB", unavailable["message"])
        supervisor.data["share"] = str(self.share)
        package.write_bytes(b"corrupt")
        result = request_at(supervisor.control.address, supervisor.control.key,
                            {"operation": "check"})
        bad = next(p for p in result["packages"] if p["type"] == "ui" and p["version"] == "1.1.0")
        self.assertFalse(bad["compatible"])
        self.assertIn("checksum", bad["reason"].lower())
        self.assertEqual(supervisor.process.pid, pid)
        self.assertIsNone(supervisor.process.poll())
        self.assertEqual(errors, [])

    def test_crash_retries_are_bounded_and_persist_failure(self):
        supervisor, errors = self._start_supervisor()
        (self.runtime / "storage" / "fail-start").write_text("fail", encoding="utf-8")
        supervisor.process.kill()
        wait_until(lambda: json.loads(supervisor.state.path.read_text(encoding="utf-8")).get("halted"), timeout=30)
        self.assertIn("retry budget", supervisor.data["failure"])
        with self.assertRaisesRegex(RuntimeError, "blocked"):
            Supervisor(self.runtime)

    def test_occupied_port_and_stale_lock_are_never_removed(self):
        lock = self.runtime / ".npi-host.lock"
        lock.write_text("someone else's lock", encoding="ascii")
        with self.assertRaisesRegex(RuntimeError, "never auto-deleted"):
            with host_lock(self.runtime):
                self.fail("stale lock must not be acquired")
        self.assertEqual(lock.read_text(), "someone else's lock")
        lock.unlink()
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", self.port))
            occupied.listen()
            supervisor = Supervisor(self.runtime)
            with self.assertRaises(OSError):
                supervisor.run()
            self.assertIsNone(supervisor.process)
            self.assertEqual(occupied.getsockname()[1], self.port)

    def test_interrupted_journal_requires_manual_review(self):
        supervisor = Supervisor(self.runtime)
        supervisor.data["currentJob"] = str(uuid.uuid4())
        supervisor.state.save()
        with self.assertRaisesRegex(RuntimeError, "Incomplete update journal"):
            Supervisor(self.runtime)


class ActualApplicationTests(unittest.TestCase):
    def test_composed_real_app_reports_readiness_without_schema_changes(self):
        project = Path.cwd()
        root = project / ("real-app-test-" + uuid.uuid4().hex)
        root.mkdir()
        self.addCleanup(shutil.rmtree, root)
        runtime = root / "runtime"
        for name in ("data", "config", "storage"):
            (runtime / name).mkdir(parents=True)
        (runtime / "data" / "secret_key.txt").write_text("k" * 64, encoding="utf-8")
        (runtime / "storage" / "upload.txt").write_text("preserved", encoding="utf-8")
        environment = dict(os.environ, NPI_APP_ROOT=str(runtime), SECRET_KEY="k" * 64)
        for key in ("NPI_CONTROL_PIPE", "NPI_RUNTIME_PIPE", "NPI_SCHEMA_DIGEST", "NPI_CONFIG_ROOT"):
            environment.pop(key, None)
        initialized = subprocess.run(
            [sys.executable, "-c", "from scripts.init_database import initialize_database;"
             "initialize_database();from app import create_app;create_app()"],
            cwd=project, env=environment, capture_output=True, text=True, timeout=30)
        self.assertEqual(initialized.returncode, 0, initialized.stderr)
        share, cache = root / "share", root / "cache"
        packages = {}
        for kind in ("ui", "backend"):
            package = build_typed_release(project, share, kind, "1.0.0", "Fixture",
                                          "Fixture tests", "fixture", ["1.0.0"],
                                          source_revision="fixture")
            packages[kind] = stage_typed_release(package, cache)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        adopt(argparse.Namespace(runtime=runtime, ui_directory=packages["ui"],
                                 backend_directory=packages["backend"], schema_id="fixture",
                                 host="127.0.0.1", port=port, share=str(share),
                                 confirm_reviewed=True))
        supervisor = Supervisor(runtime)
        errors = []
        def run():
            try:
                supervisor.run()
            except BaseException as error:
                errors.append(error)
        thread = threading.Thread(target=run)
        thread.start()
        try:
            wait_until(lambda: _ready(supervisor), timeout=45)
            with urlopen(f"http://127.0.0.1:{port}/health/ready", timeout=5) as response:
                identity = json.load(response)
            self.assertEqual(identity["ui"], "1.0.0")
            self.assertEqual(identity["backend"], "1.0.0")
            self.assertEqual(identity["schemaDigest"], supervisor.data["schemaDigest"])
            self.assertEqual(identity["indexHash"],
                             hashlib.sha256((project / "static" / "index.html").read_bytes()).hexdigest())
            self.assertEqual((runtime / "storage" / "upload.txt").read_text(), "preserved")
        finally:
            supervisor.stop_event.set()
            thread.join(35)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])


def _ready(supervisor):
    try:
        if not supervisor.ready:
            return False
        return request_at(supervisor.runtime_address, supervisor.runtime_key,
                          {"operation": "identity"}, timeout=2)
    except (OSError, ValueError, TimeoutError):
        return False


def _terminal(send, job_id):
    try:
        job = send({"operation": "job", "jobId": job_id}, timeout=2)["job"]
        return job if job["state"] in {"succeeded", "failed", "rolled_back", "blocked"} else None
    except (OSError, ValueError, TimeoutError):
        return None


if __name__ == "__main__":
    unittest.main()
