"""Own one reviewed application child and its local update state."""

import argparse
from contextlib import contextmanager
import hmac
import json
import logging
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
from urllib.request import ProxyHandler, build_opener
import uuid

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from scripts.release_app import HASH_PATTERN, check_version, digest, local_path, validate_runtime
from src.host_control import ControlServer, RELEASE_SHARE_TIMEOUT, request_at
from src.release_packages import check_host_pair, read_typed_directory
from src.supervisor_packages import read_supervisor_directory, validate_supervisor_compatibility
from src.supervisor_state import State, now
from src.web_update_engine import (backup_runtime, catalog, compose,
                                   database_schema_digest, protect_path, prune_apps, stage, stage_pair,
                                   stage_supervisor)


LEGACY_SHARE = r"\\10.240.32.42\osv\NPI\SharedData\NPI_DATA_COLLECTION\releases"
DEFAULT_SHARE = r"\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases"
logger = logging.getLogger(__name__)
TERMINAL = {"succeeded", "rolled_back", "failed", "blocked"}
DRAIN_TIMEOUT = 60
CHILD_BOOTSTRAP = (
    "import os,runpy,sys;"
    "sys.path.insert(0,sys.argv[2]);"
    "sys.path.insert(0,sys.argv[1]);"
    "app=runpy.run_path(os.path.join(sys.argv[1],'server.py'),run_name='npi_release');"
    "app['run_server']()"
)


class UnsafeStopError(RuntimeError):
    pass


@contextmanager
def host_lock(runtime):
    path = runtime / ".npi-host.lock"
    token = f"{os.getpid()} {secrets.token_hex(16)}"
    try:
        with path.open("x", encoding="ascii") as stream:
            stream.write(token)
            stream.flush()
            os.fsync(stream.fileno())
        protect_path(path)
    except FileExistsError as error:
        raise RuntimeError("Host lock exists; inspect ownership manually; it is never auto-deleted.") from error
    safe_to_remove = True
    try:
        yield
    except UnsafeStopError:
        safe_to_remove = False
        raise
    finally:
        if safe_to_remove and path.is_file() and path.read_text(encoding="ascii") == token:
            path.unlink()


def tuple_from_directories(ui_directory, backend_directory, schema_id, deployments):
    ui, backend = check_host_pair(ui_directory, backend_directory, schema_id)
    deployment = compose(ui_directory, backend_directory, schema_id, deployments)
    return {"ui": ui["version"], "backend": backend["version"],
            "uiDirectory": str(local_path(ui_directory)),
            "backendDirectory": str(local_path(backend_directory)),
            "deployment": str(deployment)}


def adopt(arguments):
    if not arguments.confirm_reviewed:
        raise ValueError("Adoption requires --confirm-reviewed after schema and release review.")
    runtime = validate_runtime(arguments.runtime)
    if not 1 <= arguments.port <= 65535:
        raise ValueError("Port must be between 1 and 65535.")
    secret_path = runtime / "data" / "secret_key.txt"
    if (secret_path.is_symlink()
            or getattr(secret_path.lstat(), "st_file_attributes", 0) & 0x400
            or secret_path.resolve() != secret_path):
        raise ValueError("Runtime secret cannot be a link or junction.")
    secret = secret_path.read_text(encoding="utf-8").strip()
    if len(secret) < 32:
        raise ValueError("Existing secret key is too short.")
    with host_lock(runtime):
        state = State(runtime)
        if state.path.exists():
            raise ValueError("Host already adopted; existing state cannot be overwritten.")
        protect_path(secret_path)
        active = tuple_from_directories(arguments.ui_directory, arguments.backend_directory,
                                        arguments.schema_id, state.directory / "deployments")
        state.data = {"format": 1, "runtime": str(runtime), "schemaId": arguments.schema_id,
                      "schemaDigest": database_schema_digest(runtime / "data" / "npi_requests.db"),
                      "host": arguments.host, "port": arguments.port, "share": arguments.share,
                      "active": active, "previous": None, "jobs": {},
                      "currentJob": None, "lastJob": None}
        state.save()
    print(f"Adopted UI {active['ui']} and Backend {active['backend']}; run the supervisor.")


class Supervisor:
    def __init__(self, runtime, control_address=None, control_key=None):
        if bool(control_address) != bool(control_key):
            raise ValueError("Manager control address and key must be supplied together.")
        self.runtime = validate_runtime(runtime)
        self.state = State(self.runtime)
        self.data = self.state.load()
        if self.data.get("runtime") != str(self.runtime):
            raise ValueError("Adopted runtime does not match requested runtime.")
        handoff = os.environ.get("NPI_SUPERVISOR_HANDOFF")
        current_job = self.data.get("currentJob")
        if current_job:
            job = self.data.get("jobs", {}).get(current_job, {})
            if (not handoff or handoff != current_job or job.get("type") != "supervisor"
                    or job.get("state") not in {"starting", "recovering"}
                    or os.environ.get("NPI_SUPERVISOR_CONTROLLER") != "1"
                    or not os.environ.get("NPI_SUPERVISOR_CONTROLLER_KEY")):
                raise RuntimeError("Incomplete update journal requires manual review; no automatic recovery.")
        if self.data.get("halted"):
            raise RuntimeError("Supervisor is blocked; manual intervention required.")
        self.database = self.runtime / "data" / "npi_requests.db"
        self.secret_path = self.runtime / "data" / "secret_key.txt"
        if (self.secret_path.is_symlink()
                or getattr(self.secret_path.lstat(), "st_file_attributes", 0) & 0x400
                or self.secret_path.resolve() != self.secret_path):
            raise ValueError("Runtime secret cannot be a link or junction.")
        protect_path(self.secret_path)
        if database_schema_digest(self.database) != self.data["schemaDigest"]:
            raise RuntimeError("Database schema differs from adoption; manual review required.")
        self.lifecycle = threading.RLock()
        self.stop_event = threading.Event()
        self.control = ControlServer(self.handle, address=control_address, key=control_key)
        self.process = None
        self.ready = False
        self.runtime_address = None
        self.runtime_key = None
        self.catalog = []
        self.recommendation = None
        self.update_thread = None
        self.controller_available = os.environ.get("NPI_SUPERVISOR_CONTROLLER") == "1"
        self.controller_key = os.environ.get("NPI_SUPERVISOR_CONTROLLER_KEY", "")
        self.handoff_job = handoff
        self.handoff_requested = False
        self.loaded_supervisor_hash = digest(Path(__file__).resolve())

    def _identity(self, item):
        manifest = read_typed_directory(item["uiDirectory"])
        return {"ui": item["ui"], "backend": item["backend"],
                "schemaDigest": self.data["schemaDigest"],
                "indexHash": manifest["files"]["static/index.html"]}

    def _verify_deployment(self, item):
        root = local_path(item["deployment"])
        deployments = local_path(self.state.directory / "deployments")
        if root.parent != deployments or not root.is_dir():
            raise ValueError("Invalid composed deployment location.")
        expected = {}
        for directory in (item["uiDirectory"], item["backendDirectory"]):
            manifest = read_typed_directory(directory)
            expected.update(manifest["files"])
        for name in ("host_control.py", "supervised_runtime.py", "update_maintenance.py"):
            expected["src/" + name] = digest(PROJECT / "src" / name)
        actual = set()
        for path in root.rglob("*"):
            if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400:
                raise ValueError("Composed deployment contains a link or junction.")
            if path.is_file():
                name = path.relative_to(root).as_posix()
                actual.add(name)
                if name not in expected or digest(path) != expected[name]:
                    raise ValueError("Composed deployment file differs from reviewed release.")
        if actual != set(expected):
            raise ValueError("Composed deployment is incomplete.")

    def _port_available(self):
        with socket.socket() as probe:
            if os.name == "nt":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind((self.data["host"], self.data["port"]))

    def _start(self, item):
        self.ready = False
        check_host_pair(item["uiDirectory"], item["backendDirectory"], self.data["schemaId"])
        self._verify_deployment(item)
        expected = self._identity(item)
        if database_schema_digest(self.database) != self.data["schemaDigest"]:
            raise RuntimeError("Database schema changed; manual intervention required.")
        self._port_available()
        self.runtime_key = secrets.token_hex(32)
        self.runtime_address = (
            r"\\.\pipe\npi-runtime-" + secrets.token_hex(16) if os.name == "nt"
            else str(self.state.directory / ("pipe-" + secrets.token_hex(8))))
        secret = self.secret_path.read_text(encoding="utf-8").strip()
        environment = dict(os.environ, NPI_APP_ROOT=str(self.runtime), SECRET_KEY=secret,
                           HOST=self.data["host"], PORT=str(self.data["port"]),
                           NPI_ALLOW_INSECURE_LAN_HTTP="1", NPI_CONTROL_PIPE=self.control.address,
                           NPI_CONTROL_KEY=self.control.key, NPI_RUNTIME_PIPE=self.runtime_address,
                           NPI_RUNTIME_KEY=self.runtime_key, NPI_UI_VERSION=item["ui"],
                           NPI_BACKEND_VERSION=item["backend"],
                           NPI_SCHEMA_DIGEST=self.data["schemaDigest"],
                           PYTHONDONTWRITEBYTECODE="1")
        for name in ("NPI_SUPERVISOR_CONTROLLER_KEY", "NPI_SUPERVISOR_HANDOFF"):
            environment.pop(name, None)
        configured = environment.get("NPI_CONFIG_ROOT")
        if configured and Path(configured).resolve() != self.runtime / "config":
            raise ValueError("NPI_CONFIG_ROOT must match runtime/config.")
        self.process = subprocess.Popen(
            [sys.executable, "-c", CHILD_BOOTSTRAP, item["deployment"], str(PROJECT)], env=environment,
            cwd=item["deployment"], creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP
                                                    if os.name == "nt" else 0),
            start_new_session=os.name != "nt")
        deadline = time.monotonic() + 45
        opener = build_opener(ProxyHandler({}))
        url = f"http://127.0.0.1:{self.data['port']}/health/ready"
        if self.data["host"] not in ("127.0.0.1", "localhost", "0.0.0.0"):
            url = f"http://{self.data['host']}:{self.data['port']}/health/ready"
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                break
            try:
                with opener.open(url, timeout=1) as response:
                    if response.status == 200 and json.load(response) == expected:
                        identity = request_at(self.runtime_address, self.runtime_key,
                                              {"operation": "identity"}, timeout=2)
                        if identity == expected and database_schema_digest(self.database) == self.data["schemaDigest"]:
                            self.ready = True
                            return
            except (OSError, ValueError, TimeoutError):
                pass
            time.sleep(0.25)
        raise RuntimeError("Child failed readiness or reported a mismatched identity.")

    def _runtime(self, operation, timeout=5):
        return request_at(self.runtime_address, self.runtime_key,
                          {"operation": operation}, timeout=timeout)

    def _drain(self):
        self._runtime("quiesce")
        deadline = time.monotonic() + DRAIN_TIMEOUT
        try:
            while time.monotonic() < deadline:
                result = self._runtime("drain")
                if type(result.get("inFlight")) is int and result["inFlight"] == 0:
                    return
                time.sleep(0.1)
        except Exception:
            self._runtime("resume")
            raise
        self._runtime("resume")
        raise TimeoutError("In-flight requests did not drain; child was not stopped.")

    def _stop(self):
        self.ready = False
        if self.process is None or self.process.poll() is not None:
            return
        self.process.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
        try:
            self.process.wait(timeout=20)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError("Child did not exit gracefully; manual intervention required.") from error

    @staticmethod
    def _public_tuple(item):
        return None if item is None else {"ui": item["ui"], "backend": item["backend"]}

    def _job(self, job_id, state, message, **extra):
        with self.state.lock:
            job = self.data["jobs"][job_id]
            job.update(state=state, message=message, updatedAtUtc=now(), **extra)
            if state in TERMINAL:
                self.data["lastJob"] = job_id
                self.data["currentJob"] = None
            self.state.save()

    @property
    def share(self):
        value = self.data["share"]
        return DEFAULT_SHARE if value.rstrip("\\").casefold() == LEGACY_SHARE.casefold() else value

    def handle(self, message):
        operation = message.get("operation")
        if operation in {"controller-complete", "controller-abort"}:
            key = message.get("key")
            if (not self.controller_available or not self.controller_key or not self.handoff_job
                    or not isinstance(key, str) or not key.isascii() or len(key) != 64
                    or not hmac.compare_digest(self.controller_key, key)
                    or message.get("jobId") != self.handoff_job
                    or self.data.get("currentJob") != self.handoff_job):
                raise ValueError("Invalid controller handoff.")
            if operation == "controller-abort" and set(message) == {"operation", "key", "jobId"}:
                self.stop_event.set()
                return {"stopping": True}
            if (operation == "controller-complete"
                    and set(message) == {"operation", "key", "jobId", "result"}
                    and ((message["result"] == "succeeded" and
                          self.data["jobs"][self.handoff_job]["state"] == "starting") or
                         (message["result"] == "rolled_back" and
                          self.data["jobs"][self.handoff_job]["state"] == "recovering"))
                    and self.ready):
                result = message["result"]
                with self.state.lock:
                    if result == "succeeded":
                        self.data["previousSupervisorVersion"] = self.data.get("supervisorVersion")
                        self.data["supervisorVersion"] = self.data["jobs"][self.handoff_job]["version"]
                        self.data["supervisorHash"] = self.loaded_supervisor_hash
                    self._job(self.handoff_job, result, "Supervisor update completed." if result == "succeeded"
                              else "Supervisor update failed; previous supervisor recovered.")
                    self.handoff_job = None
                return {"completed": True}
            raise ValueError("Invalid controller operation.")
        if operation == "shutdown" and set(message) == {"operation"}:
            with self.state.lock:
                if self.data["currentJob"]:
                    raise ValueError("An update is active; wait for its outcome before stopping.")
                self.stop_event.set()
            return {"stopping": True}
        if operation == "status" and set(message) == {"operation"}:
            with self.state.lock:
                jobs = self.data["jobs"]
                return {"available": True, "ready": self.ready, "share": self.share,
                    "supervisorUpdateAvailable": self.controller_available,
                    "supervisorHash": self.loaded_supervisor_hash,
                    "supervisorVersion": self.data.get("supervisorVersion")
                    if self.data.get("supervisorHash") == self.loaded_supervisor_hash else None,
                    "active": self._public_tuple(self.data["active"]),
                        "previous": self._public_tuple(self.data["previous"]),
                        "currentJob": self._public_job(jobs[self.data["currentJob"]]) if self.data["currentJob"] else None,
                        "lastJob": self._public_job(jobs[self.data["lastJob"]]) if self.data["lastJob"] else None}
        if operation == "job" and set(message) == {"operation", "jobId"}:
            with self.state.lock:
                job = self.data["jobs"].get(message["jobId"])
                if job is None:
                    raise ValueError("Unknown job.")
                return {"job": self._public_job(job)}
        if (operation == "check" and (set(message) == {"operation"}
            or (set(message) == {"operation", "includeSupervisor"}
                and message["includeSupervisor"] is True))):
            include_supervisor = message.get("includeSupervisor") is True
            if include_supervisor and not self.controller_available:
                return {"error": True, "message": "Supervisor update controller is unavailable."}
            active = self.data["active"]
            try:
                options = {"timeout": RELEASE_SHARE_TIMEOUT}
                if include_supervisor:
                    options["include_supervisor"] = True
                result = catalog(self.share, active["uiDirectory"],
                                 active["backendDirectory"], self.data["schemaId"], **options)
            except (OSError, RuntimeError, TimeoutError, ValueError) as error:
                logger.error("SMB release check failed for %s: %s", self.share, error)
                with self.state.lock:
                    self.catalog = []
                    self.recommendation = None
                return {"error": True, "message": (
                    f"SMB release check failed (limit {RELEASE_SHARE_TIMEOUT}s): {error}. "
                    "Check access to the release share on the host using the account "
                    "running start_host.bat, then retry. No update was applied.")}
            with self.state.lock:
                self.catalog = result["packages"]
                self.recommendation = result.get("recommendation")
            return result
        if operation == "apply":
            try:
                return self._apply(message)
            except ValueError as error:
                return {"error": True, "message": str(error)}
        raise ValueError("Unknown operation or invalid fields.")

    def _apply(self, message):
        if set(message) != {"operation", "type", "version", "checksum", "idempotencyKey", "actor"}:
            raise ValueError("Invalid apply fields.")
        kind, version, checksum, key, actor = (message[k] for k in (
            "type", "version", "checksum", "idempotencyKey", "actor"))
        if kind not in {"ui", "backend", "pair", "supervisor"}:
            raise ValueError("Invalid package type.")
        if kind == "supervisor" and (not self.controller_available or not self.controller_key):
            raise ValueError("Supervisor update controller is unavailable.")
        check_version(version)
        if not isinstance(checksum, str) or not HASH_PATTERN.fullmatch(checksum):
            raise ValueError("Invalid checksum.")
        if not isinstance(key, str) or str(uuid.UUID(key)) != key:
            raise ValueError("Invalid idempotency key.")
        if (not isinstance(actor, dict) or set(actor) != {"id", "name"}
                or not isinstance(actor["id"], (int, str)) or isinstance(actor["id"], bool)
                or not isinstance(actor["name"], str) or not 1 <= len(actor["name"]) <= 200):
            raise ValueError("Invalid actor.")
        intent = {"type": kind, "version": version, "checksum": checksum, "actor": actor}
        with self.state.lock:
            if self.stop_event.is_set():
                raise ValueError("Supervisor is stopping.")
            for existing in self.data["jobs"].values():
                if existing["idempotencyKey"] == key:
                    if existing["intent"] != intent:
                        raise ValueError("Idempotency key was already used for a different intent.")
                    return {"jobId": existing["id"], "job": self._public_job(existing)}
            if self.data["currentJob"]:
                raise ValueError("Another update is already active.")
            selected = (self.recommendation and self.recommendation["version"] == version
                        and self.recommendation["checksum"] == checksum) if kind == "pair" else any(
                            item["compatible"] and item["type"] == kind and
                            item["version"] == version and item["checksum"] == checksum
                            for item in self.catalog)
            if not selected:
                raise ValueError("Selection is not present in the compatible checked catalog.")
            identifier = str(uuid.uuid4())
            job = {"id": identifier, "type": kind, "version": version, "state": "queued",
                   "message": "Update queued.", "createdAtUtc": now(), "updatedAtUtc": now(),
                   "actor": actor, "idempotencyKey": key, "intent": intent}
            self.data["jobs"][identifier] = job
            self.data["currentJob"] = identifier
            self.state.save()
            self.update_thread = threading.Thread(target=self._update, args=(identifier,))
            self.update_thread.start()
            return {"jobId": identifier, "job": self._public_job(job)}

    @staticmethod
    def _public_job(job):
        return {key: value for key, value in job.items() if key not in {"intent", "idempotencyKey"}}

    def _update(self, job_id):
        job = self.data["jobs"][job_id]
        old = self.data["active"]
        stopped = False
        lifecycle_owned = False
        try:
            self._job(job_id, "staging", "Validating and staging release.")
            if job["type"] == "supervisor":
                directory = stage_supervisor(self.share, self.state.directory / "cache",
                                             job["version"], job["intent"]["checksum"],
                                             timeout=RELEASE_SHARE_TIMEOUT)
                manifest = read_supervisor_directory(directory)
                ui, backend = check_host_pair(old["uiDirectory"], old["backendDirectory"],
                                              self.data["schemaId"])
                validate_supervisor_compatibility(
                    manifest, schema_id=self.data["schemaId"], ui_version=ui["version"],
                    backend_version=backend["version"], dependencies=ui["dependencies"],
                    python_version=sys.version_info[:2], controller_protocol=1)
                self.lifecycle.acquire()
                lifecycle_owned = True
                if self.stop_event.is_set():
                    raise RuntimeError("Supervisor is stopping; update cancelled before downtime.")
                self._job(job_id, "draining", "Waiting for active requests to finish.")
                self._drain()
                self._stop()
                stopped = True
                self._job(job_id, "backup", "Creating verified runtime backup.")
                backup = backup_runtime(self.runtime, self.state.directory / "backups")
                self._job(job_id, "handoff", "Handing update to host controller.", backup=backup)
                self.handoff_requested = True
                self.stop_event.set()
                return
            if job["type"] == "pair":
                ui, backend = stage_pair(self.share, self.state.directory / "cache",
                                         job["version"], job["intent"]["checksum"],
                                         old["uiDirectory"], old["backendDirectory"],
                                         self.data["schemaId"], timeout=RELEASE_SHARE_TIMEOUT)
            else:
                selected = stage(self.share, self.state.directory / "cache",
                                 job["type"], job["version"], job["intent"]["checksum"],
                                 timeout=RELEASE_SHARE_TIMEOUT)
                ui = selected if job["type"] == "ui" else old["uiDirectory"]
                backend = selected if job["type"] == "backend" else old["backendDirectory"]
            if self.stop_event.is_set():
                raise RuntimeError("Supervisor is stopping; update cancelled before downtime.")
            candidate = tuple_from_directories(ui, backend, self.data["schemaId"],
                                               self.state.directory / "deployments")
            self.lifecycle.acquire()
            lifecycle_owned = True
            if self.stop_event.is_set():
                raise RuntimeError("Supervisor is stopping; update cancelled before downtime.")
            self._job(job_id, "draining", "Waiting for active requests to finish.")
            self._drain()
            self._stop()
            stopped = True
            self._job(job_id, "backup", "Creating verified runtime backup.")
            backup = backup_runtime(self.runtime, self.state.directory / "backups")
            self._job(job_id, "starting", "Starting candidate.", backup=backup)
            self._start(candidate)
            with self.state.lock:
                self.data["previous"] = old
                self.data["active"] = candidate
                self.state.save()
            message = 'Update completed.'
            if job['type'] == 'pair' and ui == backend:
                try:
                    prune_apps(self.share, job['version'], job['intent']['checksum'], self.data['schemaId'])
                except (OSError, RuntimeError, ValueError) as error:
                    logger.warning('App installed; SMB cleanup incomplete: %s', error)
                    message += ' SMB cleanup incomplete. Check host logs and share permissions.'
            self._job(job_id, 'succeeded', message)
        except Exception as error:
            if not stopped:
                if lifecycle_owned and self.process is not None and self.process.poll() is None:
                    try:
                        self._runtime("resume")
                    except (OSError, ValueError, TimeoutError):
                        pass
                self._job(job_id, "failed", str(error)[:512])
                return
            try:
                if self.process is not None and self.process.poll() is None:
                    self._drain()
                    self._stop()
                if database_schema_digest(self.database) != self.data["schemaDigest"]:
                    self.data["halted"] = True
                    self._job(job_id, "blocked", "Database schema changed; manual intervention required.")
                    return
                self._start(old)
                self._job(job_id, "rolled_back", f"Candidate failed; previous code recovered: {error}"[:512])
            except Exception as recovery_error:
                self.data["halted"] = True
                self._job(job_id, "blocked", f"Recovery requires manual intervention: {recovery_error}"[:512])
        finally:
            if lifecycle_owned:
                self.lifecycle.release()

    def run(self):
        self.control.start()
        crashes = []
        healthy_since = time.monotonic()
        needs_start = True
        try:
            while not self.stop_event.wait(0.5):
                with self.lifecycle:
                    if self.data.get("halted"):
                        raise RuntimeError("Supervisor halted; manual intervention required.")
                    if needs_start:
                        self.process = None
                        try:
                            self._start(self.data["active"])
                            healthy_since = time.monotonic()
                            needs_start = False
                            continue
                        except Exception:
                            if self.process is None or self.process.poll() is None:
                                raise
                    elif self.process is not None and self.process.poll() is None:
                        if time.monotonic() - healthy_since >= 60:
                            crashes.clear()
                        continue
                    self.ready = False
                    crashes = [t for t in crashes if time.monotonic() - t < 60]
                    if len(crashes) >= 3:
                        self.data["halted"] = True
                        self.data["failure"] = "Child crash retry budget exhausted."
                        self.state.save()
                        raise RuntimeError("Child crash retry budget exhausted.")
                    delay = (1, 2, 4)[len(crashes)]
                    crashes.append(time.monotonic())
                    if self.stop_event.wait(delay):
                        break
                    needs_start = True
        finally:
            self.stop_event.set()
            with self.state.lock:
                update_thread = self.update_thread
            if update_thread is not None:
                update_thread.join()
            try:
                with self.lifecycle:
                    if self.process is not None and self.process.poll() is None:
                        try:
                            self._drain()
                            self._stop()
                        except Exception as error:
                            raise UnsafeStopError(
                                "Child could not be stopped safely; host lock retained for manual review."
                            ) from error
            finally:
                self.control.close()


def main():
    parser = argparse.ArgumentParser(description="Run the reviewed NPI host supervisor.")
    commands = parser.add_subparsers(dest="command", required=True)
    adoption = commands.add_parser("adopt")
    adoption.add_argument("--ui-directory", required=True, type=Path)
    adoption.add_argument("--backend-directory", required=True, type=Path)
    adoption.add_argument("--runtime", required=True, type=Path)
    adoption.add_argument("--schema-id", required=True)
    adoption.add_argument("--host", default="127.0.0.1")
    adoption.add_argument("--port", default=9172, type=int)
    adoption.add_argument("--share", default=DEFAULT_SHARE)
    adoption.add_argument("--confirm-reviewed", action="store_true")
    run = commands.add_parser("run")
    run.add_argument("--runtime", required=True, type=Path)
    arguments = parser.parse_args()
    if arguments.command == "adopt":
        adopt(arguments)
    else:
        runtime = local_path(arguments.runtime)
        with host_lock(runtime):
            supervisor = Supervisor(runtime, control_address=os.environ.get("NPI_MANAGER_CONTROL_PIPE"),
                                    control_key=os.environ.get("NPI_MANAGER_CONTROL_KEY"))
            try:
                def stop_handler(signum, frame):
                    supervisor.stop_event.set()
                signal.signal(signal.SIGINT, stop_handler)
                if os.name == "nt":
                    signal.signal(signal.SIGBREAK, stop_handler)
                supervisor.run()
            except KeyboardInterrupt:
                supervisor.stop_event.set()
        return 75 if supervisor.handoff_requested else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, TimeoutError) as error:
        print(f"Supervisor error: {error}", file=sys.stderr)
        raise SystemExit(1)
