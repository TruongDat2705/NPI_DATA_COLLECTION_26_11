from pathlib import Path
import sys
import unittest


PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from scripts.host_update_client import Unavailable, install_latest


SUM = "a" * 64
PAIR = {"format": 1, "version": "1.1.6", "checksum": SUM,
        "ui": {"version": "1.1.6", "checksum": SUM}, "backend": {"version": "1.1.6", "checksum": SUM}}
SUPERVISOR = {"type": "supervisor", "version": "1.0.2", "checksum": SUM, "compatible": True}


def status(supervisor="1.0.1", ui="1.1.5"):
    return {"available": True, "supervisorUpdateAvailable": True, "supervisorVersion": supervisor,
            "active": {"ui": ui, "backend": ui}, "csrfToken": "t"}


class FakeHost:
    def __init__(self, script):
        self.script, self.calls = list(script), []

    def call(self, method, path, body=None):
        self.calls.append((method, path, body))
        response = self.script.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def job(state, job_id="j1"):
    return 200, {"job": {"id": job_id, "state": state}}


class InstallLatestTests(unittest.TestCase):
    def run_install(self, host):
        return install_latest(host, log=lambda text: None, sleep=lambda seconds: None)

    def test_installs_supervisor_then_pair_and_survives_restarts(self):
        host = FakeHost([
            (200, status()), (200, {"packages": [SUPERVISOR], "recommendation": PAIR}),
            (202, {"jobId": "j1"}), job("running"), Unavailable("restart"), job("succeeded"),
            (200, status("1.0.2")), (200, {"packages": [SUPERVISOR], "recommendation": PAIR}),
            (202, {"jobId": "j2"}), Unavailable("restart"), job("succeeded", "j2"),
            (200, status("1.0.2", "1.1.6")), (200, {"packages": [SUPERVISOR], "recommendation": None}),
        ])
        final = self.run_install(host)
        applied = [body["type"] for method, path, body in host.calls if path.endswith("/apply")]
        self.assertEqual(applied, ["supervisor", "pair"])
        self.assertEqual(final["active"]["ui"], "1.1.6")
        keys = {body["idempotencyKey"] for method, path, body in host.calls if path.endswith("/apply")}
        self.assertEqual(len(keys), 2)

    def test_stops_when_a_step_rolls_back(self):
        host = FakeHost([
            (200, status()), (200, {"packages": [SUPERVISOR], "recommendation": PAIR}),
            (202, {"jobId": "j1"}), job("rolled_back"),
        ])
        with self.assertRaisesRegex(RuntimeError, "rolled_back"):
            self.run_install(host)
        self.assertEqual(sum(path.endswith("/apply") for _, path, _ in host.calls), 1)

    def test_nothing_newer_returns_without_applying(self):
        host = FakeHost([(200, status()), (200, {"packages": [], "recommendation": None})])
        self.assertEqual(self.run_install(host)["active"]["ui"], "1.1.5")
        self.assertFalse(any(path.endswith("/apply") for _, path, _ in host.calls))

    def test_uncertain_submission_is_not_retried(self):
        host = FakeHost([(200, status()), (200, {"packages": [], "recommendation": PAIR}), Unavailable("reset")])
        with self.assertRaisesRegex(RuntimeError, "uncertain"):
            self.run_install(host)
        self.assertEqual(sum(path.endswith("/apply") for _, path, _ in host.calls), 1)

    def test_unavailable_supervisor_stops_before_changes(self):
        host = FakeHost([(200, {"available": False, "message": "Supervisor not running"})])
        with self.assertRaisesRegex(RuntimeError, "Supervisor not running"):
            self.run_install(host)


if __name__ == "__main__":
    unittest.main()
