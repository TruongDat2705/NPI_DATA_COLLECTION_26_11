import tempfile
import unittest
from pathlib import Path

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes.auth import auth_blueprint
from src.database import Database
from src.session_management import (
    ensure_session_management_schema,
    register_session,
    revoke_other_sessions,
    revoke_session,
    touch_session,
)


class SessionManagementTests(unittest.TestCase):
    def setUp(self):
        self.temp_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_directory.name) / "sessions.db"
        connection = Database(self.database_path).connect()
        try:
            connection.execute(
                """
                CREATE TABLE users
                (
                    user_id INTEGER PRIMARY KEY
                )
                """
            )
            connection.executemany(
                "INSERT INTO users (user_id) VALUES (?)",
                [(1,), (2,)],
            )
            connection.commit()
        finally:
            connection.close()
        ensure_session_management_schema(self.database_path)

    def tearDown(self):
        self.temp_directory.cleanup()

    def register(self, session_id, user_id):
        connection = Database(self.database_path).connect()
        try:
            register_session(
                session_id,
                user_id,
                "Chrome on Windows",
                connection=connection,
            )
            connection.commit()
        finally:
            connection.close()

    def test_sessions_are_scoped_to_user_and_revoked_sessions_stop_authenticating(self):
        self.register("user-one-current", 1)
        self.register("user-one-other", 1)
        self.register("user-two-session", 2)

        self.assertTrue(
            touch_session("user-one-current", 1, self.database_path)
        )
        connection = Database(self.database_path).connect()
        try:
            user_sessions = {
                row["session_id"]
                for row in connection.execute(
                    "SELECT session_id FROM user_sessions WHERE user_id = ? AND revoked_at_utc IS NULL",
                    (1,),
                ).fetchall()
            }
        finally:
            connection.close()
        self.assertEqual(
            user_sessions,
            {"user-one-current", "user-one-other"},
        )
        self.assertFalse(
            revoke_session("user-two-session", 1, self.database_path)
        )
        self.assertTrue(
            revoke_session("user-one-other", 1, self.database_path)
        )
        self.assertFalse(
            touch_session("user-one-other", 1, self.database_path)
        )

    def test_revoke_other_sessions_preserves_current_session(self):
        self.register("current-session", 1)
        self.register("other-session-a", 1)
        self.register("other-session-b", 1)

        self.assertEqual(
            revoke_other_sessions(1, "current-session", self.database_path),
            2,
        )
        connection = Database(self.database_path).connect()
        try:
            active_sessions = connection.execute(
                "SELECT session_id FROM user_sessions WHERE user_id = ? AND revoked_at_utc IS NULL",
                (1,),
            ).fetchall()
        finally:
            connection.close()
        self.assertEqual(
            [row["session_id"] for row in active_sessions],
            ["current-session"],
        )


class SessionRouteUser(UserMixin):
    id = "7"
    user_id = 7


class RemovedSessionManagementRouteTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.secret_key = "session-route-test"
        login_manager = LoginManager(app)
        login_manager.user_loader(lambda user_id: SessionRouteUser())
        app.register_blueprint(auth_blueprint)
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session["_user_id"] = "7"
            session["_fresh"] = True
            session["session_management_id"] = "current-session"

    def test_session_management_routes_are_removed(self):
        self.assertEqual(
            self.client.get("/api/auth/sessions").status_code,
            404,
        )
        self.assertEqual(
            self.client.post("/api/auth/sessions/revoke-others").status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                "/api/auth/sessions/other-session/revoke"
            ).status_code,
            404,
        )


if __name__ == "__main__":
    unittest.main()
