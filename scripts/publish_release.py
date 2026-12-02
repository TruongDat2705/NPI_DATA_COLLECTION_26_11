"""Test, build and publish the next UI/Backend pair (and supervisor when changed) to SMB."""

import argparse
import getpass
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from scripts.host_update_client import DEFAULT_HOST_URL, HostClient, Unavailable, describe_status, install_latest
from scripts.release_app import check_version, digest, local_path
from src.release_packages import build_typed_release, verify_typed_archive
from src.supervisor_packages import build_supervisor_release, verify_supervisor_archive
from src.web_update_engine import PAIR_NAME, SUPERVISOR_NAME, _checksum, build_pair_descriptor


DEFAULT_SHARE = r"\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases"


def _key(version):
    check_version(version)
    return tuple(int(part) for part in version.split("."))


def _bump(version):
    major, minor, patch = _key(version)
    return f"{major}.{minor}.{patch + 1}"


def _latest(share, pattern):
    matches = [(path, pattern.fullmatch(path.name).group(1)) for path in share.iterdir()
               if pattern.fullmatch(path.name)]
    return max(matches, key=lambda item: _key(item[1]), default=(None, None))


def _verified(package):
    if digest(package) != _checksum(package):
        raise ValueError(f"Published checksum mismatch: {package.name}")
    return package


def read_share_state(share):
    pair_path, _ = _latest(share, PAIR_NAME)
    if pair_path is None:
        raise ValueError("No published release pair found on the share.")
    pair = json.loads(pair_path.read_text(encoding="utf-8"))
    ui = verify_typed_archive(_verified(share / f"NPI-ui-v{pair['ui']['version']}.zip"))
    supervisor_path, supervisor_version = _latest(share, SUPERVISOR_NAME)
    supervisor = verify_supervisor_archive(_verified(supervisor_path)) if supervisor_path else None
    return {"pair": pair, "schemaId": ui["schemaId"], "supervisorVersion": supervisor_version,
            "supervisorHash": supervisor["files"]["scripts/host_supervisor.py"] if supervisor else None}


PYTHON_TEST_RUNNER = """
import os, sys, unittest
progress = os.fdopen(os.dup(1), "w")
os.dup2(2, 1)  # test prints and child processes go to the log, not the progress pipe
sys.stdout = sys.stderr
suite = unittest.defaultTestLoader.discover("tests")
total = suite.countTestCases()
class Result(unittest.TextTestResult):
    def stopTest(self, test):
        super().stopTest(test)
        print(f"{self.testsRun}/{total}", file=progress, flush=True)
result = unittest.TextTestRunner(stream=sys.stderr, resultclass=Result).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
"""


def run_tests(source):
    print("Running JavaScript tests...", flush=True)
    node_files = sorted(str(path) for path in (source / "tests").glob("*.js"))
    node = subprocess.run(["node", "--test", *node_files], cwd=source, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    passed = re.search(r"^ℹ pass (\d+)\s*$", node.stdout, re.MULTILINE)
    if node.returncode or not passed:
        raise RuntimeError("JavaScript tests failed:\n" + node.stdout[-4000:] + node.stderr[-2000:])
    print(f"JavaScript tests: {passed.group(1)} passed.", flush=True)
    print("Running Python tests (takes several minutes)...", flush=True)
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as log:
        process = subprocess.Popen([sys.executable, "-c", PYTHON_TEST_RUNNER], cwd=source,
                                   stdout=subprocess.PIPE, stderr=log, text=True,
                                   encoding="utf-8", errors="replace")
        for line in process.stdout:
            print(f"\r  Python tests: {line.strip()}", end="", flush=True)
        returncode = process.wait()
        print(flush=True)
        log.seek(0)
        output = log.read()
    ran = re.search(r"Ran (\d+) tests?", output)
    if returncode or not ran or not re.search(r"^OK\b", output, re.MULTILINE):
        raise RuntimeError("Python tests failed:\n" + output[-6000:])
    return (f"node --test tests/*.js: {passed.group(1)} passed; "
            f"python -m unittest discover -s tests: Ran {ran.group(1)} tests, OK")


def skipped_tests(source):
    return "Not run by publish_release (--skip-tests); developer reported tests were run before publishing."


def _copy_new(source, target):
    # "xb" refuses to replace a version that already exists on the share.
    with source.open("rb") as reader, target.open("xb") as writer:
        shutil.copyfileobj(reader, writer, 1024 * 1024)
    if hashlib.sha256(target.read_bytes()).hexdigest() != digest(source):
        raise ValueError(f"Read-back verification failed: {target.name}")


def publish(source, share, output, version=None, notes="", test_runner=run_tests, upload=True):
    source, share, output = Path(source).resolve(), Path(share), local_path(output)
    state = read_share_state(share)
    previous = state["pair"]
    version = version or _bump(previous["version"])
    if _key(version) <= _key(previous["version"]):
        raise ValueError(f"Version {version} must be newer than published {previous['version']}.")
    if any((share / name).exists() for name in (
            f"NPI-ui-v{version}.zip", f"NPI-backend-v{version}.zip", f"NPI-pair-v{version}.json")):
        raise FileExistsError(f"Version {version} already exists on the share.")
    notes = notes.strip() or f"Release {version}."
    print(f"Publishing {version} (current {previous['version']}).", flush=True)
    tests = test_runner(source)
    print(tests, flush=True)
    target = output / f"publish-v{version}"
    if target.exists():
        raise FileExistsError(f"Local build folder already exists: {target}")
    schema = state["schemaId"]
    ui = build_typed_release(source, target, "ui", version, notes, tests, schema,
                             list(dict.fromkeys([previous["backend"]["version"], version])))
    backend = build_typed_release(source, target, "backend", version, notes, tests, schema,
                                  list(dict.fromkeys([previous["ui"]["version"], version])))
    pair = build_pair_descriptor(version, ui, backend, target)
    files = [ui, ui.with_suffix(".zip.sha256"), backend, backend.with_suffix(".zip.sha256")]
    supervisor_version = None
    current = hashlib.sha256((source / "scripts" / "host_supervisor.py").read_bytes()).hexdigest()
    if current != state["supervisorHash"]:
        supervisor_version = _bump(state["supervisorVersion"]) if state["supervisorVersion"] else "1.0.0"
        if (share / f"NPI-supervisor-v{supervisor_version}.zip").exists():
            raise FileExistsError(f"Supervisor {supervisor_version} already exists on the share.")
        pairs = [{"ui": previous["ui"]["version"], "backend": previous["backend"]["version"]}]
        if pairs[0] != {"ui": version, "backend": version}:
            pairs.append({"ui": version, "backend": version})
        supervisor = build_supervisor_release(source, target, supervisor_version, notes, tests, schema, pairs)
        files += [supervisor, supervisor.with_suffix(".zip.sha256")]
    if upload:
        for path in [*files, pair]:
            _copy_new(path, share / path.name)
            print(f"Published {path.name}", flush=True)
    return {"version": version, "supervisorVersion": supervisor_version, "folder": target, "tests": tests}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", help="Defaults to the next patch after the latest published pair.")
    parser.add_argument("--notes", default="", help="Short release notes.")
    parser.add_argument("--share", type=Path, default=Path(DEFAULT_SHARE))
    parser.add_argument("--output", type=Path, default=PROJECT / "release")
    parser.add_argument("--build-only", action="store_true", help="Build locally without copying to SMB.")
    parser.add_argument("--skip-tests", action="store_true", help="Do not run tests (already run before publishing).")
    parser.add_argument("--install", action="store_true",
                        help="After publishing, install it on the host (asks for an Admin password).")
    parser.add_argument("--install-only", action="store_true",
                        help="Skip publishing; install the latest published release on the host.")
    parser.add_argument("--host-url", default=DEFAULT_HOST_URL)
    arguments = parser.parse_args()
    install = arguments.install or arguments.install_only
    if install and arguments.build_only:
        parser.error("--build-only cannot be combined with --install.")
    client = None
    if install:
        client = HostClient(arguments.host_url)
        try:
            username = input("Admin username: ").strip()
            client.login(username, getpass.getpass("Admin password (not saved): "))
        except (RuntimeError, Unavailable) as error:
            print(f"SIGN-IN FAILED: {error}", file=sys.stderr)
            return 1
        print(f"Signed in to {arguments.host_url}.", flush=True)
    if not arguments.install_only:
        try:
            result = publish(PROJECT, arguments.share, arguments.output, arguments.version,
                             arguments.notes, upload=not arguments.build_only,
                             test_runner=skipped_tests if arguments.skip_tests else run_tests)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            print(f"PUBLISH FAILED: {error}", file=sys.stderr)
            return 1
        supervisor = f", Supervisor {result['supervisorVersion']}" if result["supervisorVersion"] else ""
        action = "Built (not published)" if arguments.build_only else "Published"
        print(f"{action}: release {result['version']}{supervisor}. Files: {result['folder']}")
    if not install:
        if not arguments.build_only:
            print("Next: open Admin > Updates and click Update all, or rerun with --install-only.")
        return 0
    try:
        status = install_latest(client)
    except (RuntimeError, Unavailable) as error:
        print(f"INSTALL FAILED: {error}", file=sys.stderr)
        return 1
    print(f"Host up to date: {describe_status(status)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
