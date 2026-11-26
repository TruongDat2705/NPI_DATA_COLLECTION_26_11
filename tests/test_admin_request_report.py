from contextlib import contextmanager
from pathlib import Path
import csv
import io
import sqlite3
import tempfile
import unittest

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes import dashboard


class ReportTestUser(UserMixin):
    account_status = "ACTIVE"

    def __init__(self, user_id, role):
        self.id = str(user_id)
        self.user_id = user_id
        self.approved_role = role


class ClosingDatabase:
    def __init__(self, database_path):
        self.database_path = Path(database_path)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()


class AdminRequestReportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(
            prefix="npi-report-test-"
        )
        self.database_path = Path(self.temporary.name) / "report.db"
        connection = sqlite3.connect(self.database_path)
        connection.executescript(
            """
                CREATE TABLE requests (
                    request_id TEXT PRIMARY KEY,
                    request_group_id TEXT,
                    package_code TEXT,
                    product_code TEXT,
                    product_name TEXT,
                    process_code TEXT,
                    process_name TEXT,
                    lot_id TEXT,
                    quantity TEXT,
                    due_date TEXT,
                    status TEXT,
                    created_by TEXT,
                    created_at TEXT,
                    assigned_operator_name TEXT,
                    reviewed_by TEXT,
                    reviewed_at TEXT,
                    review_note TEXT
                );
                CREATE TABLE submissions (
                    submission_id TEXT PRIMARY KEY,
                    request_id TEXT,
                    version INTEGER,
                    original_name TEXT,
                    status TEXT,
                    uploaded_by TEXT,
                    uploaded_at TEXT
                );
                INSERT INTO requests VALUES (
                    'REQ-1', 'GRP-1', 'PKG-1', 'P-1', 'Product',
                    'PROC-1', 'Process', 'LOT-1', '10', '2026-10-30',
                    'APPROVED', '=Owner', '2026-10-20',
                    'Operator', 'Owner', '2026-10-21', '+note'
                );
                INSERT INTO requests VALUES (
                    'REQ-2', NULL, 'PKG-1', 'P-2', 'Product 2',
                    'PROC-2', 'Other Process', 'LOT-2', '4', '2026-11-01',
                    'REJECTED', 'Owner 2', '2026-10-22',
                    'Operator 2', 'Owner 2', '2026-10-23', 'Revise data'
                );
                INSERT INTO submissions VALUES (
                    'SUB-1', 'REQ-1', 1, 'data.xlsx', 'SUBMITTED',
                    'Operator', '2026-10-21'
                );
            """
        )
        connection.close()

        self.previous_database = dashboard.database
        dashboard.database = ClosingDatabase(self.database_path)
        users = {
            "1": ReportTestUser(1, "ADMIN"),
            "2": ReportTestUser(2, "OWNER"),
        }
        app = Flask(__name__)
        app.secret_key = "report-test"
        login_manager = LoginManager(app)
        login_manager.user_loader(lambda user_id: users.get(user_id))
        app.register_blueprint(dashboard.dashboard_blueprint)
        self.client = app.test_client()

    def tearDown(self):
        dashboard.database = self.previous_database
        self.temporary.cleanup()

    def request_as(self, user_id, path):
        with self.client.session_transaction() as session:
            session["_user_id"] = str(user_id)
            session["_fresh"] = True
        return self.client.get(path)

    def test_request_report_is_admin_only(self):
        response = self.request_as(2, "/api/admin/reports/requests.csv")
        self.assertEqual(response.status_code, 403)

    def test_admin_can_export_filtered_process_rows_safely(self):
        response = self.request_as(
            1,
            "/api/admin/reports/requests.csv?status=APPROVED&product=P-1",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment;", response.headers["Content-Disposition"])
        self.assertTrue(response.get_data().startswith(b"\xef\xbb\xbf"))
        rows = list(csv.reader(io.StringIO(
            response.get_data(as_text=True).lstrip("\ufeff")
        )))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][0], "REQ-1")
        self.assertEqual(rows[1][1], "GRP-1")
        self.assertEqual(rows[1][11], "'=Owner")
        self.assertEqual(rows[1][16], "'+note")
        self.assertEqual(rows[1][17:22], [
            "1",
            "data.xlsx",
            "SUBMITTED",
            "Operator",
            "2026-10-21",
        ])

    def test_invalid_status_filter_is_rejected(self):
        response = self.request_as(
            1,
            "/api/admin/reports/requests.csv?status=UNKNOWN",
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
