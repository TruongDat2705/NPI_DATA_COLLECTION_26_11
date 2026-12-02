"""Own the supervisor process independently of its replaceable code."""

import argparse
import hashlib
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import uuid


PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from scripts.release_app import check_version, digest, validate_runtime
from src.host_control import request_at
from src.release_packages import _is_link, check_host_pair
from src.supervisor_packages import read_supervisor_directory, validate_supervisor_compatibility
from src.supervisor_state import State, now
from src.web_update_engine import database_schema_digest, protect_path


def _save_job(state, job, status, message, **extra):
    job.update(state=status, message=message, updatedAtUtc=now(), **extra)
    state.save()


def _replace_script(script, data):
    temporary = script.parent / (".npi-supervisor-" + uuid.uuid4().hex + ".new")
    try:
        with temporary.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        protect_path(temporary)
        os.replace(temporary, script)
    finally:
        if temporary.exists():
            temporary.unlink()


def _launch(runtime, key, job_id=None):
    environment = dict(os.environ, NPI_SUPERVISOR_CONTROLLER="1",
                       NPI_SUPERVISOR_CONTROLLER_KEY=key)
    if job_id:
        environment["NPI_SUPERVISOR_HANDOFF"] = job_id
    else:
        environment.pop("NPI_SUPERVISOR_HANDOFF", None)
    return subprocess.Popen(
        [sys.executable, "-u", str(PROJECT / "scripts" / "host_supervisor.py"),
         "run", "--runtime", str(runtime)], cwd=PROJECT, env=environment,
    )


def _wait_ready(process, address, control_key, controller_key, job_id, expected_hash):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False
        try:
            status = request_at(address, control_key, {"operation": "status"}, timeout=1)
            job = status.get("currentJob")
            if (status.get("ready") is True and status.get("supervisorHash") == expected_hash
                    and isinstance(job, dict) and job.get("id") == job_id):
                return True
        except (OSError, ValueError, TimeoutError, RuntimeError):
            pass
        time.sleep(0.25)
    try:
        request_at(address, control_key, {"operation": "controller-abort",
                   "key": controller_key, "jobId": job_id}, timeout=5)
        process.wait(timeout=75)
    except (OSError, ValueError, TimeoutError, RuntimeError, subprocess.TimeoutExpired) as error:
        raise RuntimeError("Candidate could not be stopped safely; manual review required.") from error
    return False


def _finish(address, control_key, controller_key, job_id, result):
    for attempt in range(3):
        try:
            response = request_at(address, control_key, {"operation": "controller-complete",
                                  "key": controller_key, "jobId": job_id, "result": result})
            if response.get("completed") is True:
                return
        except (OSError, ValueError, TimeoutError, RuntimeError):
            pass
        try:
            response = request_at(address, control_key, {"operation": "job", "jobId": job_id})
            if response.get("job", {}).get("state") == result:
                return
        except (OSError, ValueError, TimeoutError, RuntimeError):
            pass
    raise RuntimeError("Supervisor outcome is uncertain; manual review required.")


def _wait_ready_or_retain(process, address, control_key, controller_key, job_id, expected_hash):
    try:
        return _wait_ready(process, address, control_key, controller_key, job_id, expected_hash)
    except RuntimeError as error:
        if process.poll() is None:
            print(f"Host controller: {error}", file=sys.stderr, flush=True)
            process.wait()
        raise


def _handoff(runtime, controller_key, address, control_key):
    state = State(runtime)
    data = state.load()
    job_id = data.get("currentJob")
    try:
        if str(uuid.UUID(job_id)) != job_id:
            raise ValueError("Invalid handoff job identity.")
    except (ValueError, TypeError, AttributeError) as error:
        raise ValueError("Invalid handoff job identity.") from error
    job = data.get("jobs", {}).get(job_id, {})
    if job.get("type") != "supervisor" or job.get("state") != "handoff":
        raise ValueError("Invalid supervisor handoff journal.")
    check_version(job.get("version"))
    if (runtime / ".npi-host.lock").exists():
        raise RuntimeError("Host lock remains after supervisor exit; manual review required.")
    directory = state.directory / "cache" / "supervisor" / job["version"]
    manifest = read_supervisor_directory(directory)
    active = data["active"]
    ui, backend = check_host_pair(active["uiDirectory"], active["backendDirectory"], data["schemaId"])
    validate_supervisor_compatibility(
        manifest, schema_id=data["schemaId"], ui_version=ui["version"],
        backend_version=backend["version"], dependencies=ui["dependencies"],
        python_version=sys.version_info[:2], controller_protocol=1)
    if manifest["version"] != job["version"]:
        raise ValueError("Staged supervisor identity differs from job.")
    script = PROJECT / "scripts" / "host_supervisor.py"
    if (_is_link(PROJECT / "scripts") or _is_link(script) or script.resolve() != script):
        raise ValueError("Supervisor script cannot be redirected.")
    old = script.read_bytes()
    backup_dir = state.directory / "backups"
    backup_dir.mkdir(exist_ok=True)
    if _is_link(backup_dir) or backup_dir.resolve() != backup_dir:
        raise ValueError("Supervisor backup directory cannot be redirected.")
    backup = backup_dir / ("supervisor-" + job_id + ".py")
    with backup.open("xb") as stream:
        stream.write(old)
        stream.flush()
        os.fsync(stream.fileno())
    protect_path(backup)
    old_hash = hashlib.sha256(old).hexdigest()
    if digest(backup) != old_hash:
        raise ValueError("Supervisor backup verification failed.")
    candidate = (directory / "scripts" / "host_supervisor.py").read_bytes()
    if hashlib.sha256(candidate).hexdigest() != manifest["files"]["scripts/host_supervisor.py"]:
        raise ValueError("Staged supervisor changed before activation.")
    _save_job(state, job, "switching", "Switching supervisor code.", previousSupervisorHash=old_hash)
    _replace_script(script, candidate)
    _save_job(state, job, "starting", "Starting updated supervisor.")
    process = _launch(runtime, controller_key, job_id)
    if _wait_ready_or_retain(process, address, control_key, controller_key, job_id,
                             manifest["files"]["scripts/host_supervisor.py"]):
        try:
            _finish(address, control_key, controller_key, job_id, "succeeded")
        except RuntimeError as error:
            print(f"Host controller: {error}", file=sys.stderr, flush=True)
        return process
    process.wait()
    if ((runtime / ".npi-host.lock").exists()
            or database_schema_digest(runtime / "data" / "npi_requests.db") != data["schemaDigest"]
            or digest(backup) != old_hash):
        raise RuntimeError("Candidate did not stop safely or schema changed; manual review required.")
    _replace_script(script, backup.read_bytes())
    state.load()
    job = state.data["jobs"][job_id]
    _save_job(state, job, "recovering", "Starting previous supervisor.")
    process = _launch(runtime, controller_key, job_id)
    if not _wait_ready_or_retain(process, address, control_key, controller_key, job_id, old_hash):
        raise RuntimeError("Previous supervisor could not be restarted; manual review required.")
    try:
        _finish(address, control_key, controller_key, job_id, "rolled_back")
    except RuntimeError as error:
        print(f"Host controller: {error}", file=sys.stderr, flush=True)
    return process


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--runtime", required=True, type=Path)
    arguments = parser.parse_args()
    runtime = validate_runtime(arguments.runtime)
    address = os.environ.get("NPI_MANAGER_CONTROL_PIPE", "")
    control_key = os.environ.get("NPI_MANAGER_CONTROL_KEY", "")
    if not address or not control_key:
        raise ValueError("Host Manager control channel is required.")
    controller_key = secrets.token_hex(32)
    process = _launch(runtime, controller_key)
    while True:
        result = process.wait()
        if result != 75:
            return result
        process = _handoff(runtime, controller_key, address, control_key)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, TimeoutError) as error:
        print(f"Host controller error: {error}", file=sys.stderr)
        raise SystemExit(1)