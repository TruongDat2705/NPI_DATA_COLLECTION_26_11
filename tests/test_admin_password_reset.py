from contextlib import contextmanager
from pathlib import Path
import sqlite3
import tempfile
import unittest

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes import admin_users
from app.routes.admin import admin_blueprint
from app.security import is_password_change_required


class ClosingDatabase:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
        finally:
            connection.close()


class AdminResetUser(UserMixin):
    account_status = "ACTIVE"

    def __init__(self, user_id, role):
        self.id = str(user_id)
        self.user_id = user_id
        self.approved_role = role


class AdminPasswordResetTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(
            prefix="npi-admin-password-reset-"
        )
        self.path = Path(self.temporary.name) / "users.db"
        connection = sqlite3.connect(self.path)
        connection.executescript(
            """
            CREATE TABLE users (
                user_id INTEGER PRIMARY KEY,
                username TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                account_status TEXT NOT NULL,
                is_active INTEGER NOT NULL,
                deleted_at_utc TEXT,
                auth_version INTEGER NOT NULL,
                failed_login_count INTEGER NOT NULL,
                locked_until_utc TEXT
            );
            CREATE TABLE user_sessions (
                session_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                revoked_at_utc TEXT
            );
            CREATE TABLE audit_logs (
                audit_log_id INTEGER PRIMARY KEY,
                user_id INTEGER,
                action_code TEXT,
                entity_type TEXT,
                entity_id TEXT,
                detail_json TEXT,
                created_at_utc TEXT
            );
            """
        )
        connection.execute(
            """
            INSERT INTO users VALUES
                (1, 'admin', 'admin-hash', 'ACTIVE', 1, NULL, 1, 0, NULL),
                (2, 'operator2', 'old-hash', 'ACTIVE', 1, NULL, 4, 5,
                 '2026-11-05T10:00:00')
            """
        )
        connection.executemany(
            "INSERT INTO user_sessions VALUES (?, 2, ?)",
            [("session-active", None), ("session-revoked", "already-revoked")],
        )
        connection.commit()
        connection.close()

        self.previous_database = admin_users.get_connection
        self.previous_hasher = admin_users.password_hasher
        admin_users.get_connection = ClosingDatabase(self.path).connect
        admin_users.password_hasher = self.previous_hasher.__class__()
        self.users = {
            "1": AdminResetUser(1, "ADMIN"),
            "2": AdminResetUser(2, "OPERATOR"),
        }
        app = Flask(__name__)
        app.secret_key = "admin-password-reset-tests"
        login_manager = LoginManager(app)
        login_manager.user_loader(lambda user_id: self.users.get(user_id))
        app.register_blueprint(admin_blueprint)
        self.client = app.test_client()

    def tearDown(self):
        admin_users.get_connection = self.previous_database
        admin_users.password_hasher = self.previous_hasher
        self.temporary.cleanup()

    def request_as(self, user_id, path):
        with self.client.session_transaction() as session:
            session["_user_id"] = str(user_id)
            session["_fresh"] = True
        return self.client.post(path)

    def test_admin_resets_active_user_and_returns_temporary_password_once(self):
        response = self.request_as(1, "/api/admin/users/2/reset-password")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        result = response.get_json()
        self.assertEqual(result["username"], "operator2")
        temporary_password = result["temporaryPassword"]
        self.assertGreaterEqual(len(temporary_password), 10)

        connection = sqlite3.connect(self.path)
        try:
            connection.row_factory = sqlite3.Row
            user = connection.execute(
                """
                SELECT password_hash, auth_version,
                       failed_login_count, locked_until_utc
                FROM users WHERE user_id = 2
                """
            ).fetchone()
            sessions = connection.execute(
                """
                SELECT session_id, revoked_at_utc
                FROM user_sessions WHERE user_id = 2
                ORDER BY session_id
                """
            ).fetchall()
            audit = connection.execute(
                "SELECT action_code, detail_json FROM audit_logs"
            ).fetchone()
        finally:
            connection.close()

        admin_users.password_hasher.verify(
            user["password_hash"],
            temporary_password,
        )
        self.assertEqual(user["auth_version"], 5)
        self.assertTrue(
            is_password_change_required(
                2,
                auth_version=user["auth_version"],
                database_path=self.path,
            )
        )
        self.assertEqual(user["failed_login_count"], 0)
        self.assertIsNone(user["locked_until_utc"])
        self.assertIsNotNone(sessions[0]["revoked_at_utc"])
        self.assertEqual(sessions[1]["revoked_at_utc"], "already-revoked")
        self.assertEqual(audit["action_code"], "USER_PASSWORD_RESET")
        self.assertNotIn(temporary_password, audit["detail_json"])

    def test_admin_cannot_reset_own_password_with_this_action(self):
        response = self.request_as(1, "/api/admin/users/1/reset-password")

        self.assertEqual(response.status_code, 400)

    def test_non_admin_cannot_reset_password(self):
        response = self.request_as(2, "/api/admin/users/1/reset-password")

        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
