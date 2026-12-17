"""Publish one App release, or explicitly publish only the host supervisor."""

import argparse
import getpass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid


PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from scripts.host_update_client import DEFAULT_HOST_URL, HostClient, Unavailable, describe_status, install_latest
from scripts.release_app import check_version, digest, local_path
from src.release_packages import build_typed_release, verify_typed_archive
from src.supervisor_packages import build_supervisor_release
from src.web_update_engine import APP_NAME, PAIR_NAME, SUPERVISOR_NAME, _checksum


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
    pair_path, previous = _latest(share, PAIR_NAME)
    package, version = _latest(share, APP_NAME)
    if package and (not previous or _key(version) >= _key(previous)):
        manifest = verify_typed_archive(_verified(package))
        if (manifest['type'], manifest['version']) != ('app', version):
            raise ValueError('App identity mismatch.')
        pair = {'version': version, 'ui': {'version': version}, 'backend': {'version': version}}
    elif pair_path:
        pair = json.loads(pair_path.read_text(encoding="utf-8"))
        check_version(pair['ui']['version'])
        check_version(pair['backend']['version'])
        manifest = verify_typed_archive(_verified(share / f"NPI-ui-v{pair['ui']['version']}.zip"))
    else:
        raise ValueError('No App or legacy release found on the share.')
    return {"pair": pair, "schemaId": manifest["schemaId"], "supervisorVersion": _latest(share, SUPERVISOR_NAME)[1]}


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
    temporary = target.with_name("." + target.name + "." + uuid.uuid4().hex + ".new")
    try:
        with source.open("rb") as reader, temporary.open("xb") as writer:
            shutil.copyfileobj(reader, writer, 1024 * 1024)
            writer.flush()
            os.fsync(writer.fileno())
        if digest(temporary) != digest(source):
            raise ValueError(f"Read-back verification failed: {target.name}")
        if os.name == "nt":
            os.rename(temporary, target)
        else:
            os.link(temporary, target)
            temporary.unlink()
        if digest(target) != digest(source):
            raise ValueError(f"Published file verification failed: {target.name}")
    finally:
        if temporary.exists():
            temporary.unlink()


def publish(source, share, output, version=None, notes="", test_runner=run_tests, upload=True, host_only=False):
    source, share, output = Path(source).resolve(), Path(share), local_path(output)
    state = read_share_state(share)
    previous = state["pair"]
    current = state['supervisorVersion'] if host_only else previous['version']
    version = version or (_bump(current) if current else '1.0.0')
    check_version(version)
    if current and _key(version) <= _key(current):
        raise ValueError(f"Version {version} must be newer than published {current}.")
    labels = ('supervisor',) if host_only else ('App', 'ui', 'backend')
    if any((share / f'NPI-{label}-v{version}.zip{suffix}').exists() for label in labels for suffix in ('', '.sha256')):
        raise FileExistsError(f"Version {version} already exists on the share.")
    notes = notes.strip() or f"Release {version}."
    print(f"Publishing {labels[0]} {version} (current {current}).", flush=True)
    tests = test_runner(source)
    print(tests, flush=True)
    target = output / (f"host-v{version}" if host_only else f"publish-v{version}")
    if target.exists():
        raise FileExistsError(f"Local build folder already exists: {target}")
    schema = state["schemaId"]
    supervisor_version = version if host_only else None
    if host_only:
        pairs = [{"ui": previous["ui"]["version"], "backend": previous["backend"]["version"]}]
        package = build_supervisor_release(source, target, version, notes, tests, schema, pairs)
    else:
        package = build_typed_release(source, target, 'app', version, notes, tests, schema, [version])
    if upload:
        for path in (package, package.with_suffix('.zip.sha256')):
            _copy_new(path, share / path.name)
            print(f"Published {path.name}", flush=True)
    return {"version": version, "supervisorVersion": supervisor_version, "folder": target, "tests": tests}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", help="Defaults to the next patch in the selected channel.")
    parser.add_argument("--host-only", action="store_true", help="Publish only the host supervisor.")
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
    if install and arguments.host_only:
        parser.error('Install host updates separately in Admin > Updates.')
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
                             arguments.notes, upload=not arguments.build_only, host_only=arguments.host_only,
                             test_runner=skipped_tests if arguments.skip_tests else run_tests)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            print(f"PUBLISH FAILED: {error}", file=sys.stderr)
            return 1
        label = 'Supervisor' if arguments.host_only else 'App'
        action = "Built (not published)" if arguments.build_only else "Published"
        print(f"{action}: {label} {result['version']}. Files: {result['folder']}")
    if not install:
        if not arguments.build_only:
            print('Next: Admin > Updates > Check updates > select Supervisor.' if arguments.host_only
                else 'Next: Admin > Updates > Update App, or rerun with --install-only.')
        return 0
    try:
        status = install_latest(client, expected_version=None if arguments.install_only else result['version'])
    except (RuntimeError, Unavailable) as error:
        print(f"INSTALL FAILED: {error}", file=sys.stderr)
        return 1
    print(f"Active: {describe_status(status)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
