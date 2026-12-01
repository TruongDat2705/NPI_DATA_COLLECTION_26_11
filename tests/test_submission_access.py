import sqlite3
import unittest
from contextlib import contextmanager
from io import BytesIO
from unittest.mock import Mock, patch

from flask import Flask
from flask_login import LoginManager, UserMixin
from openpyxl import Workbook

from app.routes import submissions


def _minimal_xlsx_bytes():
    wb = Workbook()
    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


class AccessTestUser(UserMixin):
    account_status = "ACTIVE"

    def __init__(self, user_id, role):
        self.id = str(user_id)
        self.user_id = user_id
        self.approved_role = role
        self.display_name = f"User {user_id}"


class InMemoryDatabase:
    def __init__(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.execute(
            """
            CREATE TABLE requests (
                request_id TEXT PRIMARY KEY,
                assigned_operator_user_id INTEGER,
                created_by_user_id INTEGER,
                status TEXT
            )
            """
        )
        self.connection.execute(
            "INSERT INTO requests VALUES ('REQ-1', 3, 4, 'PENDING_REQUEST')"
        )

    @contextmanager
    def connect(self):
        yield self.connection


class SubmissionAccessTests(unittest.TestCase):
    def setUp(self):
        self.users = {
            "2": AccessTestUser(2, "OPERATOR"),
            "3": AccessTestUser(3, "OPERATOR"),
            "4": AccessTestUser(4, "OWNER"),
            "5": AccessTestUser(5, "ADMIN"),
            "6": AccessTestUser(6, "OWNER"),
        }
        app = Flask(__name__)
        app.secret_key = "submission-access-test"
        login_manager = LoginManager(app)
        login_manager.user_loader(lambda user_id: self.users.get(user_id))
        app.register_blueprint(submissions.submission_blueprint)
        self.client = app.test_client()

        self.database = InMemoryDatabase()
        self.engine = Mock()
        self.engine.get.return_value = {
            "request_id": "REQ-1",
            "status": "SUBMITTED",
        }
        self.engine.preview.return_value = {"fileName": "report.xlsx"}
        self.database_patch = patch.object(
            submissions, "database", self.database
        )
        self.engine_patch = patch.object(
            submissions, "submission_engine", self.engine
        )
        self.database_patch.start()
        self.engine_patch.start()
        self.audit_patch = patch.object(submissions, "record_audit")
        self.notification_patch = patch.object(
            submissions, "notify_request_participants"
        )
        self.audit_patch.start()
        self.notification_patch.start()

    def tearDown(self):
        self.notification_patch.stop()
        self.audit_patch.stop()
        self.database_patch.stop()
        self.engine_patch.stop()
        self.database.connection.close()

    def request_as(self, user_id, method, path, **kwargs):
        with self.client.session_transaction() as session:
            session["_user_id"] = str(user_id)
            session["_fresh"] = True
        return self.client.open(path, method=method, **kwargs)

    def test_unassigned_operator_cannot_access_submission_endpoints(self):
        routes = (
            ("GET", "/api/submissions/SUB-1/analysis"),
            ("POST", "/api/submissions/SUB-1/submit"),
            ("GET", "/api/submissions/SUB-1/preview"),
            (
                "GET",
                "/api/submissions/SUB-1/preview/images/0?sheet=Data",
            ),
            ("GET", "/api/submissions/SUB-1/download"),
        )

        for method, path in routes:
            with self.subTest(path=path):
                response = self.request_as(2, method, path)
                self.assertEqual(response.status_code, 403)

        self.engine.submit.assert_not_called()
        self.engine.preview.assert_not_called()
        self.engine.preview_image.assert_not_called()

    def test_assigned_operator_and_owner_can_preview_submission(self):
        for user_id in (3, 4):
            with self.subTest(user_id=user_id):
                response = self.request_as(
                    user_id,
                    "GET",
                    "/api/submissions/SUB-1/preview",
                )
                self.assertEqual(response.status_code, 200)

    def test_admin_can_preview_submission(self):
        response = self.request_as(
            5,
            "GET",
            "/api/submissions/SUB-1/preview",
        )
        self.assertEqual(response.status_code, 200)

    def test_owner_cannot_view_uploaded_workbook_before_operator_submits(self):
        self.engine.get.return_value = {
            "request_id": "REQ-1",
            "status": "UPLOADED",
        }
        routes = (
            ("GET", "/api/submissions/SUB-1/analysis"),
            ("GET", "/api/submissions/SUB-1/preview"),
            (
                "GET",
                "/api/submissions/SUB-1/preview/images/0?sheet=Data",
            ),
            ("GET", "/api/submissions/SUB-1/download"),
        )

        for method, path in routes:
            with self.subTest(path=path):
                response = self.request_as(4, method, path)
                self.assertEqual(response.status_code, 403)
                self.assertIn("must submit", response.get_json()["message"])

        self.engine.preview.assert_not_called()
        self.engine.preview_image.assert_not_called()

    def test_upload_records_audit_without_creating_routine_notification(self):
        self.engine.upload.return_value = {"submissionId": "SUB-1"}

        response = self.request_as(
            3,
            "POST",
            "/api/requests/REQ-1/upload",
            data={"file": (BytesIO(_minimal_xlsx_bytes()), "report.xlsx")},
            content_type="multipart/form-data",
        )

        self.assertEqual(response.status_code, 201)
        submissions.record_audit.assert_called_once()
        submissions.notify_request_participants.assert_not_called()

    def test_other_owner_cannot_access_submission_endpoints(self):
        routes = (
            ("GET", "/api/submissions/SUB-1/analysis"),
            ("GET", "/api/submissions/SUB-1/preview"),
            ("GET", "/api/submissions/SUB-1/preview/images/0?sheet=Data"),
            ("GET", "/api/submissions/SUB-1/download"),
        )
        for method, path in routes:
            with self.subTest(path=path):
                response = self.request_as(6, method, path)
                self.assertEqual(response.status_code, 403)
                self.assertIn("another Project Owner", response.get_json()["message"])
        self.engine.preview.assert_not_called()
        self.engine.preview_image.assert_not_called()


if __name__ == "__main__":
    unittest.main()
