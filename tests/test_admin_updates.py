from unittest.mock import patch
import unittest

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes.updates import updates_blueprint


class UpdateUser(UserMixin):
    def __init__(self, user_id, role, status="ACTIVE", active=True):
        self.id = str(user_id)
        self.user_id = user_id
        self.approved_role = role
        self.account_status = status
        self.display_name = "Fixture Admin"
        self.enabled = active

    @property
    def is_active(self):
        return self.enabled


class AdminUpdateTests(unittest.TestCase):
    def setUp(self):
        self.users = {"1": UpdateUser(1, "ADMIN"), "2": UpdateUser(2, "OWNER"),
                      "3": UpdateUser(3, "ADMIN", "SUSPENDED"),
                      "4": UpdateUser(4, "ADMIN", active=False),
                      "5": UpdateUser(5, "OPERATOR")}
        self.app = Flask(__name__)
        self.app.secret_key = "disposable-update-tests"
        login = LoginManager(self.app)
        login.user_loader(lambda identity: self.users.get(identity))
        self.app.register_blueprint(updates_blueprint)
        self.client = self.app.test_client()
        self.control = patch("app.routes.updates.request_control")
        self.provider = self.control.start()
        self.addCleanup(self.control.stop)
        self.provider.return_value = {"available": True, "active": {"ui": "1.0.0", "backend": "1.0.0"}}

    def login(self, identity="1"):
        with self.client.session_transaction() as session:
            session["_user_id"] = identity
            session["_fresh"] = True

    def token(self):
        self.login()
        response = self.client.get("/api/admin/updates/status")
        self.assertEqual(response.status_code, 200)
        return response.json["csrfToken"]

    def test_all_routes_reject_non_admin_inactive_and_unauthenticated(self):
        routes = [("GET", "/status"), ("POST", "/check"), ("POST", "/apply"),
                  ("GET", "/jobs/12345678-1234-1234-1234-123456789abc")]
        for identity, expected in ((None, 401), ("2", 403), ("3", 403), ("4", 401), ("5", 403)):
            if identity:
                self.login(identity)
            for method, path in routes:
                self.assertEqual(self.client.open("/api/admin/updates" + path, method=method).status_code,
                                 expected)
        self.provider.assert_not_called()

    def test_csrf_required_for_both_mutating_operations(self):
        self.login()
        for path in ("/check", "/apply"):
            response = self.client.post("/api/admin/updates" + path, json={})
            self.assertEqual(response.status_code, 403)
        self.provider.assert_not_called()

    def test_apply_strict_selection_actor_and_idempotency(self):
        token = self.token()
        self.provider.return_value = {"jobId": "test-job", "job": {"state": "queued"}}
        payload = {"type": "ui", "version": "1.0.1", "checksum": "a" * 64,
                   "idempotencyKey": "12345678-1234-1234-1234-123456789abc"}
        response = self.client.post("/api/admin/updates/apply", json=payload,
                                    headers={"X-CSRF-Token": token})
        self.assertEqual(response.status_code, 202)
        message = self.provider.call_args.args[0]
        self.assertEqual(message["actor"], {"id": 1, "name": "Fixture Admin"})
        self.assertEqual(message["operation"], "apply")
        for field, value in (("type", "all"), ("version", "../bad"),
                             ("checksum", ""), ("idempotencyKey", ""),
                             ("path", "C:\\arbitrary")):
            invalid = dict(payload, **{field: value})
            self.assertEqual(self.client.post("/api/admin/updates/apply", json=invalid,
                                              headers={"X-CSRF-Token": token}).status_code, 400)

    def test_apply_accepts_a_checked_pair_identity_with_existing_guards(self):
        token = self.token()
        self.provider.return_value = {"jobId": "test-job", "job": {"state": "queued"}}
        payload = {"type": "pair", "version": "1.0.4", "checksum": "a" * 64,
                   "idempotencyKey": "12345678-1234-1234-1234-123456789abc"}
        response = self.client.post("/api/admin/updates/apply", json=payload,
                                    headers={"X-CSRF-Token": token})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.provider.call_args.args[0]["type"], "pair")
        self.assertEqual(self.client.post("/api/admin/updates/apply", json=payload).status_code, 403)

    def test_supervisor_apply_requires_admin_and_csrf(self):
        token = self.token()
        self.provider.return_value = {"jobId": "test-job", "job": {"state": "queued"}}
        payload = {"type": "supervisor", "version": "1.0.1", "checksum": "a" * 64,
                   "idempotencyKey": "12345678-1234-1234-1234-123456789abc"}
        response = self.client.post("/api/admin/updates/apply", json=payload,
                                    headers={"X-CSRF-Token": token})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.provider.call_args.args[0]["type"], "supervisor")
        self.assertEqual(self.client.post("/api/admin/updates/apply", json=payload).status_code, 403)
        self.login("2")
        self.assertEqual(self.client.post("/api/admin/updates/apply", json=payload,
                                          headers={"X-CSRF-Token": token}).status_code, 403)

    def test_unavailable_supervisor_is_explicit_and_status_not_fake_success(self):
        self.login()
        self.provider.side_effect = RuntimeError("supervisor not configured")
        response = self.client.get("/api/admin/updates/status")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json["available"])
        token = response.json["csrfToken"]
        response = self.client.post("/api/admin/updates/check", json={},
                                    headers={"X-CSRF-Token": token})
        self.assertEqual(response.status_code, 503)
        self.assertIn("message", response.json)

    def test_check_requires_empty_object_and_jobs_validate_identity(self):
        token = self.token()
        self.assertEqual(self.client.post("/api/admin/updates/check", json={"path": "anything"},
                                          headers={"X-CSRF-Token": token}).status_code, 400)
        self.assertEqual(self.client.get("/api/admin/updates/jobs/bad").status_code, 400)
        self.provider.return_value = {"packages": []}
        self.assertEqual(self.client.post("/api/admin/updates/check", json={},
                                          headers={"X-CSRF-Token": token}).json, {"packages": []})

    def test_check_can_explicitly_request_supervisor_catalog(self):
        token = self.token()
        self.provider.return_value = {"packages": []}
        response = self.client.post("/api/admin/updates/check", json={"includeSupervisor": True},
                                    headers={"X-CSRF-Token": token})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.provider.call_args.args[0], {"operation": "check", "includeSupervisor": True})
        for invalid in (False, 1, "true"):
            self.assertEqual(self.client.post("/api/admin/updates/check", json={"includeSupervisor": invalid},
                                              headers={"X-CSRF-Token": token}).status_code, 400)

    def test_share_failure_message_reaches_admin_without_fake_package_success(self):
        token = self.token()
        self.provider.return_value = {
            "error": True, "message": "SMB release check failed (limit 60s): share unavailable"}
        response = self.client.post("/api/admin/updates/check", json={},
                                    headers={"X-CSRF-Token": token})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json["message"], self.provider.return_value["message"])
        self.assertNotIn("packages", response.json)


if __name__ == "__main__":
    unittest.main()
