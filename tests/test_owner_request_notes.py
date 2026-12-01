import sqlite3
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes import request_records


class NoteTestUser(UserMixin):
    account_status = "ACTIVE"
    display_name = "Test Owner"
    username = "owner"

    def __init__(self, user_id, role):
        self.id = str(user_id)
        self.user_id = user_id
        self.approved_role = role


class NoteTestDatabase:
    def __init__(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("""
            CREATE TABLE history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id TEXT NOT NULL,
                old_status TEXT,
                new_status TEXT NOT NULL,
                changed_by TEXT NOT NULL,
                changed_at TEXT NOT NULL,
                note TEXT
            )
        """)

    @contextmanager
    def connect(self):
        yield self.connection


class OwnerRequestNoteTests(unittest.TestCase):
    def setUp(self):
        self.users = {
            "1": NoteTestUser(1, "OWNER"),
            "2": NoteTestUser(2, "OPERATOR"),
        }
        app = Flask(__name__)
        app.secret_key = "owner-request-note-test"
        login_manager = LoginManager(app)
        login_manager.user_loader(lambda user_id: self.users.get(user_id))
        app.register_blueprint(request_records.request_blueprint)
        self.client = app.test_client()

        self.database = NoteTestDatabase()
        self.request_engine = Mock()
        self.request_engine.get.return_value = {
            "request_id": "REQ-1",
            "status": "PENDING_REQUEST",
            "created_by_user_id": 1,
        }
        self.patches = [
            patch.object(request_records, "database", self.database),
            patch.object(request_records, "request_engine", self.request_engine),
            patch.object(request_records, "record_request_activity"),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.database.connection.close()

    def request_as(self, user_id, payload):
        with self.client.session_transaction() as session:
            session["_user_id"] = str(user_id)
            session["_fresh"] = True
        return self.client.post("/api/requests/REQ-1/notes", json=payload)

    def test_owner_adds_note_without_changing_request_status(self):
        response = self.request_as(1, {"note": "Please verify the lot label."})

        self.assertEqual(response.status_code, 201)
        entry = self.database.connection.execute(
            "SELECT * FROM history"
        ).fetchone()
        self.assertEqual(entry["old_status"], "PENDING_REQUEST")
        self.assertEqual(entry["new_status"], "PENDING_REQUEST")
        self.assertEqual(entry["changed_by"], "Test Owner")
        self.assertEqual(entry["note"], "Owner note: Please verify the lot label.")
        request_records.record_request_activity.assert_called_once()

    def test_only_owner_can_add_note(self):
        response = self.request_as(2, {"note": "Not allowed"})

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            self.database.connection.execute("SELECT COUNT(*) FROM history").fetchone()[0],
            0,
        )

    def test_note_must_be_nonempty_and_at_most_1000_characters(self):
        for payload in ({"note": "  "}, {"note": "x" * 1001}):
            with self.subTest(length=len(payload["note"])):
                response = self.request_as(1, payload)
                self.assertEqual(response.status_code, 400)

        self.assertEqual(
            self.database.connection.execute("SELECT COUNT(*) FROM history").fetchone()[0],
            0,
        )


if __name__ == "__main__":
    unittest.main()
