from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from argon2 import PasswordHasher

import app as app_factory
import app.decorators as app_decorators
import app.models as app_models
from app.routes import (
    admin_users,
    auth as auth_route,
    request_groups,
    request_records,
)
from app.security import CSRF_HEADER_NAME, ensure_rate_limit_schema
from scripts.init_database import initialize_database
from src.database import Database
from src.supervised_runtime import schema_digest


class _TrackedDb(Database):
    def __init__(self, path):
        super().__init__(path)
        self._connections = []

    def connect(self):
        conn = super().connect()
        self._connections.append(conn)
        return conn

    def close_all(self):
        while self._connections:
            conn = self._connections.pop()
            try:
                conn.close()
            except sqlite3.Error:
                pass


class AdminUserLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="npi-user-lifecycle-")
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "lifecycle.db"
        initialize_database(self.db_path)
        ensure_rate_limit_schema(self.db_path)
        self.db = _TrackedDb(self.db_path)
        self.hasher = PasswordHasher()
        self.password = "StrongTestPassword!123"
        pw_hash = self.hasher.hash(self.password)
        now = datetime.now(timezone.utc).isoformat()

        with self.db.connect() as conn:
            conn.executemany(
                """
                INSERT INTO users (
                    user_id, username, email, password_hash, display_name,
                    requested_role, approved_role, account_status,
                    requested_at_utc, approved_at_utc, is_active,
                    auth_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?, 1, 1)
                """,
                [
                    (1, "admin1", "admin1@test.local", pw_hash, "Admin One", "ADMIN", "ADMIN", now, now),
                    (2, "owner1", "owner1@test.local", pw_hash, "Owner One", "OWNER", "OWNER", now, now),
                    (3, "operator1", "op1@test.local", pw_hash, "Operator One", "OPERATOR", "OPERATOR", now, now),
                    (4, "operator2", "op2@test.local", pw_hash, "Operator Two", "OPERATOR", "OPERATOR", now, now),
                ],
            )
            conn.commit()

        patches = [
            patch.object(app_models, "get_connection", self.db.connect),
            patch.object(auth_route, "get_connection", self.db.connect),
            patch.object(admin_users, "get_connection", self.db.connect),
            patch("src.session_management.get_connection", self.db.connect),
            patch("app.security.get_connection", self.db.connect),
            patch.object(request_groups, "database", self.db),
            patch.object(request_records, "database", self.db),
            patch.object(app_factory, "ensure_account_deletion_schema"),
            patch.object(app_factory, "ensure_activity_schema"),
            patch.object(app_factory, "ensure_session_management_schema"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        self.app = app_factory.create_app()
        self.app.config["SECRET_KEY"] = "lifecycle-test-secret"
        self.base_url = "https://npi.local"

    def tearDown(self):
        self.db.close_all()
        self.tmp.cleanup()

    def _login(self, username, password=None):
        client = self.app.test_client()
        csrf_resp = client.get("/api/auth/csrf-token", base_url=self.base_url)
        csrf_token = csrf_resp.get_json()["csrfToken"]
        resp = client.post(
            "/api/auth/login",
            base_url=self.base_url,
            headers={CSRF_HEADER_NAME: csrf_token},
            json={"username": username, "password": password or self.password},
        )
        if resp.status_code == 200:
            csrf_token = resp.get_json()["csrfToken"]
        return client, csrf_token, resp

    def test_suspend_and_reactivate_user_lifecycle(self):
        admin_client, admin_csrf, login_admin = self._login("admin1")
        self.assertEqual(login_admin.status_code, 200)

        op_client, _, login_op = self._login("operator1")
        self.assertEqual(login_op.status_code, 200)
        self.assertEqual(
            op_client.get("/api/request-groups", base_url=self.base_url).status_code,
            200,
        )

        # Cannot suspend self
        self_resp = admin_client.post(
            "/api/admin/users/1/suspend",
            base_url=self.base_url,
            headers={CSRF_HEADER_NAME: admin_csrf},
            json={},
        )
        self.assertEqual(self_resp.status_code, 400)

        # Suspending a second admin succeeds while admin1 remains active
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE users SET approved_role='ADMIN' WHERE user_id=4"
            )
            conn.commit()
        suspend_other_admin = admin_client.post(
            "/api/admin/users/4/suspend",
            base_url=self.base_url,
            headers={CSRF_HEADER_NAME: admin_csrf},
            json={"reason": "Leave"},
        )
        self.assertEqual(suspend_other_admin.status_code, 200)

        # Now suspend operator1 -> revokes old session & blocks login with SUSPENDED
        suspend_resp = admin_client.post(
            "/api/admin/users/3/suspend",
            base_url=self.base_url,
            headers={CSRF_HEADER_NAME: admin_csrf},
            json={"reason": "Temporary suspension"},
        )
        self.assertEqual(suspend_resp.status_code, 200)

        # Existing operator session is immediately rejected
        self.assertEqual(
            op_client.get("/api/request-groups", base_url=self.base_url).status_code,
            401,
        )
        # New login attempt gets 403 SUSPENDED
        _, _, suspended_login = self._login("operator1")
        self.assertEqual(suspended_login.status_code, 403)
        self.assertEqual(suspended_login.get_json()["status"], "SUSPENDED")

        # Reactivate operator1 -> login works again
        reactivate_resp = admin_client.post(
            "/api/admin/users/3/reactivate",
            base_url=self.base_url,
            headers={CSRF_HEADER_NAME: admin_csrf},
        )
        self.assertEqual(reactivate_resp.status_code, 200)
        _, _, reactivated_login = self._login("operator1")
        self.assertEqual(reactivated_login.status_code, 200)

    def test_cannot_suspend_last_active_admin(self):
        acting_admin = SimpleNamespace(
            user_id=99,
            approved_role="ADMIN",
            account_status="ACTIVE",
            is_authenticated=True,
            must_change_password=False,
        )
        with patch.object(app_decorators, "current_user", acting_admin), \
             patch.object(admin_users, "current_user", acting_admin), \
             self.app.test_request_context(
                 "/api/admin/users/1/suspend",
                 method="POST",
                 json={},
             ):
            response, status_code = admin_users.suspend_user(1)
        self.assertEqual(status_code, 409)
        self.assertEqual(response.get_json()["status"], "LAST_ADMIN")

    def test_change_role_blocks_open_work_and_succeeds_when_clear(self):
        admin_client, admin_csrf, _ = self._login("admin1")
        owner_client, owner_csrf, _ = self._login("owner1")

        # Create an open request assigned to operator1 (user_id=3) by owner1 (user_id=2)
        created = owner_client.post(
            "/api/request-groups",
            base_url=self.base_url,
            headers={CSRF_HEADER_NAME: owner_csrf},
            json={
                "packageCode": "PKG",
                "productCode": "PROD",
                "productName": "Product Name",
                "assignedOperatorUserIds": [3],
                "build": "Qual",
                "priority": "High",
                "processes": [{
                    "processCode": "P1",
                    "processName": "Process 1",
                    "items": [{"DataCode": "D1", "DataName": "Data 1"}],
                }],
            },
        )
        self.assertEqual(created.status_code, 201, created.get_json())

        # Both operator1 and owner1 have open work -> 409 CONFLICT
        op_blocked = admin_client.post(
            "/api/admin/users/3/change-role",
            base_url=self.base_url,
            headers={CSRF_HEADER_NAME: admin_csrf},
            json={"role": "OWNER"},
        )
        owner_blocked = admin_client.post(
            "/api/admin/users/2/change-role",
            base_url=self.base_url,
            headers={CSRF_HEADER_NAME: admin_csrf},
            json={"role": "OPERATOR"},
        )
        self.assertEqual(op_blocked.status_code, 409)
        self.assertEqual(owner_blocked.status_code, 409)

        # Operator2 (user_id=4) has NO open work -> succeeds and records audit
        op2_client, _, _ = self._login("operator2")
        changed = admin_client.post(
            "/api/admin/users/4/change-role",
            base_url=self.base_url,
            headers={CSRF_HEADER_NAME: admin_csrf},
            json={"role": "OWNER"},
        )
        self.assertEqual(changed.status_code, 200, changed.get_json())
        # Old session of operator2 was revoked
        self.assertEqual(
            op2_client.get("/api/me", base_url=self.base_url).status_code,
            401,
        )
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT approved_role FROM users WHERE user_id=4"
            ).fetchone()
            audit = conn.execute(
                """
                SELECT action_code, detail_json
                FROM audit_logs
                WHERE action_code='USER_ROLE_CHANGED' AND entity_id='4'
                """
            ).fetchone()
        self.assertEqual(row["approved_role"], "OWNER")
        self.assertIsNotNone(audit)
        self.assertIn('"newRole": "OWNER"', audit["detail_json"])

    def test_reset_password_forces_password_change_before_role_routes(self):
        admin_client, admin_csrf, _ = self._login("admin1")

        reset_resp = admin_client.post(
            "/api/admin/users/3/reset-password",
            base_url=self.base_url,
            headers={CSRF_HEADER_NAME: admin_csrf},
        )
        self.assertEqual(reset_resp.status_code, 200)
        temp_password = reset_resp.get_json()["temporaryPassword"]

        op_client, op_csrf, op_login = self._login("operator1", temp_password)
        self.assertEqual(op_login.status_code, 200)
        self.assertTrue(op_login.get_json()["user"]["mustChangePassword"])

        # /api/me remains accessible and flags mustChangePassword
        me_resp = op_client.get("/api/me", base_url=self.base_url)
        self.assertEqual(me_resp.status_code, 200)
        self.assertTrue(me_resp.get_json()["user"]["mustChangePassword"])

        # @require_role and @login_required routes (outside auth/me/change-password/logout)
        # are blocked with PASSWORD_CHANGE_REQUIRED
        for method, path, body in (
            ("GET", "/api/request-groups", None),
            ("GET", "/api/notifications", None),
            ("GET", "/api/requirement/packages", None),
            ("POST", "/api/auth/profile-change-request", {
                "displayName": "Hacked Name",
                "username": "operator1",
                "email": "op1@test.local",
            }),
        ):
            blocked = op_client.open(
                path,
                method=method,
                base_url=self.base_url,
                headers={CSRF_HEADER_NAME: op_csrf},
                json=body,
            )
            self.assertEqual(blocked.status_code, 403, path)
            self.assertEqual(blocked.get_json()["status"], "PASSWORD_CHANGE_REQUIRED", path)

        # Changing password clears must_change_password and restores access
        new_pw = "NewStrongPassword!456"
        cp_resp = op_client.post(
            "/api/auth/change-password",
            base_url=self.base_url,
            headers={CSRF_HEADER_NAME: op_csrf},
            json={
                "currentPassword": temp_password,
                "newPassword": new_pw,
                "confirmPassword": new_pw,
            },
        )
        self.assertEqual(cp_resp.status_code, 200, cp_resp.get_json())
        me_after = op_client.get("/api/me", base_url=self.base_url)
        self.assertFalse(me_after.get_json()["user"]["mustChangePassword"])
        self.assertEqual(
            op_client.get("/api/request-groups", base_url=self.base_url).status_code,
            200,
        )

    def test_security_state_uses_sibling_db_without_mutating_main_schema(self):
        digest_before = schema_digest(self.db_path)
        ensure_rate_limit_schema(self.db_path)
        self._login("operator1", "WrongPassword!")
        admin_client, admin_csrf, _ = self._login("admin1")
        reset_resp = admin_client.post(
            "/api/admin/users/3/reset-password",
            base_url=self.base_url,
            headers={CSRF_HEADER_NAME: admin_csrf},
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertEqual(schema_digest(self.db_path), digest_before)
        self.assertTrue((self.root / "auth_security.db").is_file())

    def test_non_admin_cannot_call_user_lifecycle_endpoints(self):
        owner_client, owner_csrf, _ = self._login("owner1")
        for path, payload in (
            ("/api/admin/users/3/suspend", {}),
            ("/api/admin/users/3/reactivate", None),
            ("/api/admin/users/3/change-role", {"role": "OWNER"}),
        ):
            resp = owner_client.post(
                path,
                base_url=self.base_url,
                headers={CSRF_HEADER_NAME: owner_csrf},
                json=payload,
            )
            self.assertEqual(resp.status_code, 403, path)


if __name__ == "__main__":
    unittest.main()
