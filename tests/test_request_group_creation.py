from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
import sqlite3
import tempfile
import unittest
import base64

from flask import Flask
from flask_login import LoginManager, UserMixin
from openpyxl import Workbook

from app.routes import (
    request_groups,
    request_records,
    requests as requests_route,
    submissions as submissions_route,
)
from src.request_engine import RequestEngine
from src.submission_engine import SubmissionEngine


def _sample_xlsx_data_url():
    workbook = Workbook()
    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    return "data:application/octet-stream;base64," + base64.b64encode(
        buffer.getvalue()
    ).decode("ascii")


class GroupCreationUser(UserMixin):
    id = "11"
    user_id = 11
    approved_role = "OWNER"
    account_status = "ACTIVE"
    display_name = "Test Owner"
    username = "test-owner"


class GroupOperatorUser(UserMixin):
    id = "23"
    user_id = 23
    approved_role = "OPERATOR"
    account_status = "ACTIVE"
    display_name = "Second Operator"
    username = "operator-two"


class UnassignedOperatorUser(UserMixin):
    id = "24"
    user_id = 24
    approved_role = "OPERATOR"
    account_status = "ACTIVE"
    display_name = "Unassigned Operator"
    username = "operator-three"


class SecondOwnerUser(UserMixin):
    id = "12"
    user_id = 12
    approved_role = "OWNER"
    account_status = "ACTIVE"
    display_name = "Other Owner"
    username = "other-owner"


class GroupAdminUser(UserMixin):
    id = "13"
    user_id = 13
    approved_role = "ADMIN"
    account_status = "ACTIVE"
    display_name = "Test Admin"
    username = "test-admin"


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


class RequestGroupCreationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(
            prefix="npi-group-create-"
        )
        self.database_path = Path(self.temporary.name) / "requests.db"
        connection = sqlite3.connect(self.database_path)
        connection.executescript(
            """
                CREATE TABLE users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    display_name TEXT,
                    approved_role TEXT,
                    account_status TEXT,
                    is_active INTEGER
                );
                INSERT INTO users VALUES
                    (22, 'operator', 'Test Operator', 'OPERATOR', 'ACTIVE', 1),
                    (23, 'operator-two', 'Second Operator', 'OPERATOR', 'ACTIVE', 1);
                CREATE TABLE request_groups (
                    group_id TEXT PRIMARY KEY,
                    package_code TEXT,
                    product_code TEXT,
                    product_name TEXT,
                    group_name TEXT,
                    lot_id TEXT,
                    quantity TEXT,
                    due_date TEXT,
                    note TEXT,
                    status TEXT,
                    created_by TEXT,
                    created_by_user_id INTEGER,
                    assigned_operator_user_id INTEGER,
                    assigned_operator_name TEXT,
                    created_at TEXT,
                    build TEXT,
                    priority TEXT,
                    reviewed_by TEXT,
                    reviewed_at TEXT,
                    review_note TEXT
                );
                CREATE TABLE request_group_processes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id TEXT,
                    process_order INTEGER,
                    process_code TEXT,
                    process_name TEXT,
                    items_json TEXT,
                    request_id TEXT,
                    requires_excel INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE request_group_operators (
                    group_id TEXT,
                    operator_user_id INTEGER,
                    operator_name TEXT,
                    PRIMARY KEY (group_id, operator_user_id)
                );
                CREATE TABLE requests (
                    request_id TEXT PRIMARY KEY,
                    package_code TEXT,
                    product_code TEXT,
                    product_name TEXT,
                    process_code TEXT,
                    process_name TEXT,
                    lot_id TEXT,
                    quantity TEXT,
                    due_date TEXT,
                    note TEXT,
                    status TEXT,
                    created_by TEXT,
                    created_by_user_id INTEGER,
                    created_at TEXT,
                    assigned_operator_user_id INTEGER,
                    assigned_operator_name TEXT,
                    request_group_id TEXT,
                    build TEXT,
                    priority TEXT,
                    reviewed_by TEXT,
                    reviewed_at TEXT,
                    review_note TEXT
                );
                CREATE TRIGGER fail_second_child
                BEFORE INSERT ON requests
                WHEN NEW.process_code = 'P2'
                BEGIN
                    SELECT RAISE(ABORT, 'forced request failure');
                END;
                CREATE TABLE request_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    request_id TEXT,
                    data_code TEXT,
                    data_name TEXT,
                    data_type TEXT,
                    sample_level TEXT,
                    sample_size TEXT,
                    lsl TEXT,
                    target TEXT,
                    usl TEXT,
                    expected_value TEXT,
                    standard_unit TEXT,
                    spec_revision TEXT
                );
                CREATE TABLE submissions (
                    submission_id TEXT,
                    request_id TEXT,
                    status TEXT,
                    version INTEGER,
                    stored_path TEXT,
                    original_name TEXT,
                    uploaded_by TEXT,
                    uploaded_at TEXT,
                    submitted_at TEXT
                );
                CREATE TABLE history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    request_id TEXT,
                    old_status TEXT,
                    new_status TEXT,
                    changed_by TEXT,
                    changed_at TEXT,
                    note TEXT
                );
                CREATE TABLE request_tab_reads (
                    user_id INTEGER,
                    tab_key TEXT,
                    request_id TEXT,
                    read_at_utc TEXT,
                    PRIMARY KEY (user_id, tab_key, request_id)
                );
                CREATE TABLE audit_logs (
                    audit_log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    action_code TEXT,
                    entity_type TEXT,
                    entity_id TEXT,
                    detail_json TEXT,
                    created_at_utc TEXT
                );
                CREATE TABLE notifications (
                    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    request_id TEXT,
                    ticket_id TEXT,
                    notification_type TEXT,
                    title TEXT,
                    message TEXT,
                    created_at_utc TEXT
                );
            """
        )
        connection.close()
        self.database = ClosingDatabase(self.database_path)
        self.previous_database = request_groups.database
        self.previous_request_engine = request_groups.request_engine
        self.previous_requests_database = requests_route.database
        self.previous_requests_engine = requests_route.request_engine
        self.previous_records_database = request_records.database
        self.previous_records_engine = request_records.request_engine
        self.previous_submissions_database = submissions_route.database
        self.previous_submission_engine = submissions_route.submission_engine
        request_groups.database = self.database
        request_groups.request_engine = RequestEngine(self.database)
        requests_route.database = self.database
        requests_route.request_engine = RequestEngine(self.database)
        request_records.database = self.database
        request_records.request_engine = RequestEngine(self.database)
        submissions_route.database = self.database
        submissions_route.submission_engine = SubmissionEngine(
            self.database,
            Path(self.temporary.name) / "submissions",
        )

        app = Flask(__name__)
        app.secret_key = "group-create-test"
        app.logger.disabled = True
        login_manager = LoginManager(app)
        self.auth_user = GroupCreationUser()
        login_manager.user_loader(lambda _: self.auth_user)
        app.register_blueprint(request_groups.request_blueprint)
        app.register_blueprint(submissions_route.submission_blueprint)
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session["_user_id"] = GroupCreationUser.id
            session["_fresh"] = True

    def tearDown(self):
        request_groups.database = self.previous_database
        request_groups.request_engine = self.previous_request_engine
        requests_route.database = self.previous_requests_database
        requests_route.request_engine = self.previous_requests_engine
        request_records.database = self.previous_records_database
        request_records.request_engine = self.previous_records_engine
        submissions_route.database = self.previous_submissions_database
        submissions_route.submission_engine = self.previous_submission_engine
        self.temporary.cleanup()

    def test_child_request_failure_rolls_back_the_whole_group(self):
        response = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG",
                "productCode": "PRODUCT",
                "assignedOperatorUserId": 22,
                "build": "Qual",
                "priority": "High",
                "processes": [
                    {
                        "processCode": "P1",
                        "processName": "Process 1",
                        "items": [{"DataCode": "D1", "DataName": "Data 1"}],
                    },
                    {
                        "processCode": "P2",
                        "processName": "Process 2",
                        "items": [{"DataCode": "D2", "DataName": "Data 2"}],
                    },
                ],
            },
        )

        self.assertEqual(response.status_code, 500)
        self.assertIn("No changes were saved", response.get_json()["message"])
        with self.database.connect() as connection:
            for table in (
                "request_groups",
                "request_group_processes",
                "requests",
                "request_items",
                "history",
                "audit_logs",
                "notifications",
            ):
                count = connection.execute(
                    f"SELECT COUNT(*) AS count FROM {table}"
                ).fetchone()["count"]
                self.assertEqual(count, 0, table)

    def test_successful_group_creation_links_every_child_request(self):
        with self.database.connect() as connection:
            connection.execute("DROP TRIGGER fail_second_child")

        response = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG",
                "productCode": "PRODUCT",
                "assignedOperatorUserId": 22,
                "build": "Qual",
                "priority": "High",
                "processes": [
                    {
                        "processCode": "P1",
                        "processName": "Process 1",
                        "items": [{"DataCode": "D1", "DataName": "Data 1"}],
                    },
                    {
                        "processCode": "P2",
                        "processName": "Process 2",
                        "items": [{"DataCode": "D2", "DataName": "Data 2"}],
                    },
                ],
            },
        )

        self.assertEqual(response.status_code, 201, response.get_json())
        result = response.get_json()
        self.assertEqual(result["processCount"], 2)
        self.assertEqual(len(result["requestIds"]), 2)
        self.assertRegex(result["groupId"], r"^REQ-\d{8}-[A-F0-9]{10}$")
        with self.database.connect() as connection:
            linked_processes = connection.execute(
                """
                SELECT p.request_id, r.request_group_id, r.status
                FROM request_group_processes AS p
                JOIN requests AS r ON r.request_id = p.request_id
                WHERE p.group_id = ?
                ORDER BY p.process_order
                """,
                (result["groupId"],),
            ).fetchall()
        self.assertEqual(len(linked_processes), 2)
        self.assertEqual(
            [row["request_group_id"] for row in linked_processes],
            [result["groupId"], result["groupId"]],
        )
        self.assertEqual(
            [row["status"] for row in linked_processes],
            ["PENDING_REQUEST", "PENDING_REQUEST"],
        )
        with self.database.connect() as connection:
            group = connection.execute(
                "SELECT build, priority FROM request_groups WHERE group_id=?",
                (result["groupId"],),
            ).fetchone()
            request_items = connection.execute(
                """
                SELECT i.data_code, i.sample_size, i.lsl, i.target, i.usl,
                       r.build, r.priority
                FROM request_items AS i
                JOIN requests AS r ON r.request_id = i.request_id
                WHERE r.request_group_id=?
                ORDER BY i.data_code
                """,
                (result["groupId"],),
            ).fetchall()
        self.assertEqual((group["build"], group["priority"]), ("Qual", "High"))
        self.assertEqual(len(request_items), 2)
        self.assertEqual(
            (request_items[0]["build"], request_items[0]["priority"]),
            ("Qual", "High"),
        )

    def test_optional_excel_process_can_complete_and_be_reviewed_without_a_file(self):
        with self.database.connect() as connection:
            connection.execute("DROP TRIGGER fail_second_child")
        created = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG",
                "productCode": "PRODUCT",
                "assignedOperatorUserIds": [22, 23],
                "build": "Qual",
                "priority": "High",
                "processes": [
                    {
                        "processCode": "P1",
                        "processName": "Required Process",
                        "items": [{"DataCode": "D1", "DataName": "Data 1"}],
                    },
                    {
                        "processCode": "P2",
                        "processName": "Optional Process",
                        "requiresExcel": False,
                        "items": [{"DataCode": "D2", "DataName": "Data 2"}],
                    },
                ],
            },
        )
        self.assertEqual(created.status_code, 201, created.get_json())
        group_id = created.get_json()["groupId"]
        required_id, optional_id = created.get_json()["requestIds"]
        with self.database.connect() as connection:
            requirements = connection.execute(
                """
                SELECT process_code, requires_excel
                FROM request_group_processes
                WHERE group_id=?
                ORDER BY process_order
                """,
                (group_id,),
            ).fetchall()
        self.assertEqual(
            [(row["process_code"], row["requires_excel"]) for row in requirements],
            [("P1", 1), ("P2", 0)],
        )
        details = self.client.get(f"/api/request-groups/{group_id}")
        self.assertEqual(
            [process["requires_excel"] for process in details.get_json()["processes"]],
            [1, 0],
        )

        file_data = _sample_xlsx_data_url()
        self.auth_user = GroupCreationUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = GroupCreationUser.id
        premature_review = self.client.post(
            f"/api/request-groups/{group_id}/review",
            json={"decision": "APPROVED", "note": ""},
        )
        self.assertEqual(premature_review.status_code, 409)

        submissions_route.submission_engine.upload(
            required_id, "required.xlsx", file_data, "Test Operator"
        )
        self.auth_user = UnassignedOperatorUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = UnassignedOperatorUser.id
        denied = self.client.post(
            f"/api/requests/{optional_id}/complete-without-excel"
        )
        self.assertEqual(denied.status_code, 403)

        self.auth_user = GroupOperatorUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = GroupOperatorUser.id
        grouped_blocked = self.client.post(
            f"/api/requests/{optional_id}/complete-without-excel"
        )
        self.assertEqual(grouped_blocked.status_code, 409)

        submitted = self.client.post(f"/api/request-groups/{group_id}/submit")
        self.assertEqual(submitted.status_code, 200, submitted.get_json())
        self.assertEqual(submitted.get_json()["submissionCount"], 1)
        self.assertEqual(submitted.get_json()["processCount"], 2)
        with self.database.connect() as connection:
            statuses = connection.execute(
                "SELECT status FROM requests ORDER BY process_code"
            ).fetchall()
        self.assertEqual(
            [row["status"] for row in statuses],
            ["PENDING_REVIEW", "PENDING_REVIEW"],
        )

        self.auth_user = GroupCreationUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = GroupCreationUser.id
        self.client.application.testing = True
        reviewed = self.client.post(
            f"/api/request-groups/{group_id}/review",
            json={"decision": "APPROVED", "note": ""},
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.get_json())
        with self.database.connect() as connection:
            final_statuses = connection.execute(
                "SELECT status FROM requests ORDER BY process_code"
            ).fetchall()
            history = connection.execute(
                """
                SELECT old_status, new_status, note
                FROM history
                WHERE request_id=?
                ORDER BY id
                """,
                (optional_id,),
            ).fetchall()
            audit = connection.execute(
                """
                SELECT action_code
                FROM audit_logs
                WHERE entity_id=?
                """,
                (group_id,),
            ).fetchall()
        self.assertEqual(
            [row["status"] for row in final_statuses],
            ["APPROVED", "APPROVED"],
        )
        self.assertEqual(
            [(row["old_status"], row["new_status"]) for row in history[1:]],
            [("PENDING_REQUEST", "PENDING_REVIEW"),
             ("PENDING_REVIEW", "APPROVED")],
        )
        self.assertIn("Excel file not required", history[1]["note"])
        self.assertIn("REQUEST_GROUP_SUBMITTED", [row["action_code"] for row in audit])

    def test_single_process_request_supports_custom_data_and_request_only_specs(self):
        response = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG",
                "productCode": "PRODUCT",
                "assignedOperatorUserId": 22,
                "build": "Wafer pilot",
                "priority": "High",
                "processes": [{
                    "processCode": "P1",
                    "processName": "Process 1",
                    "items": [{
                        "DataCode": "CUSTOM-1",
                        "DataName": "Custom measurement",
                        "SampleSize": "8",
                        "LSL": 0,
                        "Target": "2",
                        "USL": "2.8",
                        "StandardUnit": "mm",
                        "UntrustedField": "ignored",
                    }],
                }],
            },
        )

        self.assertEqual(response.status_code, 201)
        group_id = response.get_json()["groupId"]
        with self.database.connect() as connection:
            item = connection.execute(
                """
                SELECT i.data_code, i.data_name, i.sample_size, i.lsl,
                       i.target, i.usl, i.standard_unit, r.build, r.priority
                FROM request_items AS i
                JOIN requests AS r ON r.request_id = i.request_id
                WHERE r.request_group_id=?
                """,
                (group_id,),
            ).fetchone()
        self.assertEqual(
            tuple(item),
            (
                "CUSTOM-1", "Custom measurement", "8", "0", "2", "2.8",
                "mm", "Wafer pilot", "High",
            ),
        )

    def test_urgent_priority_is_rejected(self):
        response = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG",
                "productCode": "PRODUCT",
                "assignedOperatorUserId": 22,
                "build": "Qual",
                "priority": "Urgent",
                "processes": [{
                    "processCode": "P1",
                    "processName": "Process 1",
                    "items": [{"DataCode": "D1", "DataName": "Data 1"}],
                }],
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["status"], "INVALID_REQUEST")

    def test_multiple_operators_share_group_and_child_request_access(self):
        response = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG",
                "productCode": "PRODUCT",
                "assignedOperatorUserIds": [22, 23],
                "build": "Qual",
                "priority": "High",
                "processes": [{
                    "processCode": "P1",
                    "processName": "Process 1",
                    "items": [{"DataCode": "D1", "DataName": "Data 1"}],
                }],
            },
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        result = response.get_json()
        self.auth_user = GroupOperatorUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = GroupOperatorUser.id
        group_response = self.client.get(
            f"/api/request-groups/{result['groupId']}"
        )
        list_response = self.client.get("/api/request-groups")
        request_response = self.client.get(
            f"/api/requests/{result['requestIds'][0]}"
        )
        self.assertEqual(group_response.status_code, 200)
        self.assertEqual(list_response.status_code, 200)
        self.assertIn(
            result["groupId"],
            [group["group_id"] for group in list_response.get_json()],
        )
        listed_group = next(
            group
            for group in list_response.get_json()
            if group["group_id"] == result["groupId"]
        )
        self.assertEqual(listed_group["process_count"], 1)
        self.assertIn("Test Operator", group_response.get_json()["assigned_operators"])
        self.assertIn("Second Operator", group_response.get_json()["assigned_operators"])
        self.assertEqual(request_response.status_code, 200, request_response.get_json())
        self.auth_user = UnassignedOperatorUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = UnassignedOperatorUser.id
        allowed_group_response = self.client.get(
            f"/api/request-groups/{result['groupId']}"
        )
        denied_request_response = self.client.get(
            f"/api/requests/{result['requestIds'][0]}"
        )
        self.assertEqual(allowed_group_response.status_code, 200)
        self.assertEqual(denied_request_response.status_code, 403)
        with self.database.connect() as connection:
            assigned_ids = connection.execute(
                """
                SELECT operator_user_id
                FROM request_group_operators
                WHERE group_id=?
                ORDER BY operator_user_id
                """,
                (result["groupId"],),
            ).fetchall()
            notices = connection.execute(
                """
                SELECT user_id, request_id
                FROM notifications
                WHERE notification_type='REQUEST_GROUP_CREATED'
                ORDER BY user_id
                """
            ).fetchall()
        self.assertEqual([row["operator_user_id"] for row in assigned_ids], [22, 23])
        self.assertEqual([row["user_id"] for row in notices], [22, 23])
        self.assertEqual(
            [row["request_id"] for row in notices],
            [result["groupId"], result["groupId"]],
        )

    def test_operator_can_submit_group_when_at_least_one_process_has_a_file(self):
        with self.database.connect() as connection:
            connection.execute("DROP TRIGGER fail_second_child")
        created = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG",
                "productCode": "PRODUCT",
                "assignedOperatorUserIds": [22, 23],
                "build": "Qual",
                "priority": "High",
                "processes": [
                    {
                        "processCode": "P1",
                        "processName": "Process 1",
                        "items": [{"DataCode": "D1", "DataName": "Data 1"}],
                    },
                    {
                        "processCode": "P2",
                        "processName": "Process 2",
                        "items": [{"DataCode": "D2", "DataName": "Data 2"}],
                    },
                ],
            },
        )
        self.assertEqual(created.status_code, 201, created.get_json())
        group_id = created.get_json()["groupId"]
        request_ids = created.get_json()["requestIds"]
        file_data = _sample_xlsx_data_url()
        self.auth_user = GroupOperatorUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = GroupOperatorUser.id
        self.client.application.testing = True
        empty_submit = self.client.post(
            f"/api/request-groups/{group_id}/submit"
        )
        self.assertEqual(empty_submit.status_code, 400)
        self.assertEqual(empty_submit.get_json()["status"], "FILES_REQUIRED")

        submissions_route.submission_engine.upload(
            request_ids[0], "process-one.xlsx", file_data, "Test Operator"
        )
        whole_submit = self.client.post(
            f"/api/request-groups/{group_id}/submit"
        )
        self.assertEqual(whole_submit.status_code, 200, whole_submit.get_json())
        self.assertEqual(whole_submit.get_json()["submissionCount"], 1)
        self.assertEqual(whole_submit.get_json()["processCount"], 2)
        with self.database.connect() as connection:
            request_statuses = connection.execute(
                "SELECT status FROM requests ORDER BY process_code"
            ).fetchall()
            group_status = connection.execute(
                "SELECT status FROM request_groups WHERE group_id=?",
                (group_id,),
            ).fetchone()["status"]
            submission_statuses = connection.execute(
                "SELECT status FROM submissions ORDER BY request_id"
            ).fetchall()
            notices = connection.execute(
                """
                SELECT request_id, notification_type, message
                FROM notifications
                WHERE notification_type='REQUEST_GROUP_PENDING_REVIEW'
                ORDER BY notification_id
                """
            ).fetchall()
        self.assertEqual(
            [row["status"] for row in request_statuses],
            ["PENDING_REVIEW", "PENDING_REVIEW"],
        )
        self.assertEqual(group_status, "PENDING_REVIEW")
        self.assertEqual(
            [row["status"] for row in submission_statuses],
            ["SUBMITTED"],
        )
        self.assertEqual(
            [(row["request_id"], row["notification_type"]) for row in notices],
            [(group_id, "REQUEST_GROUP_PENDING_REVIEW")] * 2,
        )
        self.assertIn("1 file(s) uploaded, 2 process(es) total", notices[0]["message"])

        repeat_submit = self.client.post(f"/api/request-groups/{group_id}/submit")
        self.assertEqual(repeat_submit.status_code, 400)

        # Also verify an all-non-Excel Request can be submitted with 0 files and approved
        self.auth_user = GroupCreationUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = GroupCreationUser.id
        non_excel_created = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG",
                "productCode": "PRODUCT",
                "assignedOperatorUserIds": [22, 23],
                "build": "Qual",
                "priority": "Medium",
                "processes": [
                    {
                        "processCode": "P1",
                        "processName": "Visual 1",
                        "requiresExcel": False,
                        "items": [{"DataCode": "D1", "DataName": "Visual Check"}],
                    },
                    {
                        "processCode": "P2",
                        "processName": "Visual 2",
                        "requiresExcel": False,
                        "items": [{"DataCode": "D2", "DataName": "Sign Off"}],
                    },
                ],
            },
        )
        self.assertEqual(non_excel_created.status_code, 201, non_excel_created.get_json())
        ne_group_id = non_excel_created.get_json()["groupId"]
        self.auth_user = GroupOperatorUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = GroupOperatorUser.id
        ne_submit = self.client.post(f"/api/request-groups/{ne_group_id}/submit")
        self.assertEqual(ne_submit.status_code, 200, ne_submit.get_json())
        self.assertEqual(ne_submit.get_json()["submissionCount"], 0)
        self.assertEqual(ne_submit.get_json()["processCount"], 2)

        self.auth_user = GroupCreationUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = GroupCreationUser.id
        ne_review = self.client.post(
            f"/api/request-groups/{ne_group_id}/review",
            json={"decision": "APPROVED", "note": ""},
        )
        self.assertEqual(ne_review.status_code, 200, ne_review.get_json())

    def test_owner_history_shares_read_access_without_edits_or_other_owners_badges(self):
        with self.database.connect() as connection:
            connection.execute("DROP TRIGGER fail_second_child")
        created = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG",
                "productCode": "PRODUCT",
                "assignedOperatorUserIds": [22],
                "build": "Qual",
                "priority": "High",
                "processes": [{
                    "processCode": "P1",
                    "processName": "Process 1",
                    "items": [{"DataCode": "D1", "DataName": "Data 1"}],
                }],
            },
        )
        self.assertEqual(created.status_code, 201)
        group_id = created.get_json()["groupId"]
        req_id = created.get_json()["requestIds"][0]

        uploaded = submissions_route.submission_engine.upload(
            req_id, "p1.xlsx", _sample_xlsx_data_url(), "Test Operator"
        )
        submissions_route.submission_engine.submit(uploaded["submissionId"], "Test Operator")

        # Owner B sees the group in shared history only and cannot edit it.
        self.auth_user = SecondOwnerUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = SecondOwnerUser.id
        self.assertEqual(self.client.get("/api/request-groups").get_json(), [])
        history = self.client.get("/api/request-groups?scope=history").get_json()
        self.assertEqual([(g["group_id"], g["created_by"]) for g in history], [(group_id, "Test Owner")])
        self.assertEqual(history, self.client.get("/api/request-groups?scope=history&product=PRODUCT").get_json())
        self.assertEqual(self.client.get("/api/request-groups?scope=history&status=PENDING_REVIEW").get_json(), [])
        detail = self.client.get(f"/api/request-groups/{group_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertFalse(detail.get_json()["can_edit_request"])
        self.assertEqual(self.client.get("/api/request-counts").get_json()["total"], 0)
        self.assertEqual(self.client.post("/api/request-tabs/TOTAL/read").status_code, 200)
        with self.database.connect() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM request_tab_reads").fetchone()[0], 0)
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/review",
                json={"decision": "APPROVED", "note": ""},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/cancel",
                json={"note": "Not mine"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/due-date",
                json={"dueDate": "2027-02-01"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                f"/api/submissions/{uploaded['submissionId']}/preview"
            ).status_code,
            200,
        )
        self.assertEqual(self.client.post(
            f"/api/request-groups/{group_id}/notes", json={"note": "Not mine"}
        ).status_code, 403)
        self.assertEqual(self.client.post(
            f"/api/request-groups/{group_id}/processes/{req_id}/note", json={"note": "Not mine"}
        ).status_code, 403)

        # Admin can list, view detail, and preview submission
        self.auth_user = GroupAdminUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = GroupAdminUser.id
        self.assertEqual(
            [g["group_id"] for g in self.client.get("/api/request-groups").get_json()],
            [group_id],
        )
        self.assertEqual(
            self.client.get(f"/api/request-groups/{group_id}").status_code, 200
        )
        self.assertEqual(
            self.client.get(
                f"/api/submissions/{uploaded['submissionId']}/preview"
            ).status_code,
            200,
        )

        # Owner A retains full access
        self.auth_user = GroupCreationUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = GroupCreationUser.id
        self.assertTrue(self.client.get(f"/api/request-groups/{group_id}").get_json()["can_edit_request"])
        self.assertEqual(self.client.get("/api/request-counts").get_json()["total"], 1)
        self.assertEqual(
            [g["group_id"] for g in self.client.get("/api/request-groups").get_json()],
            [group_id],
        )
        self.assertEqual(
            self.client.get(
                f"/api/submissions/{uploaded['submissionId']}/preview"
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/review",
                json={"decision": "APPROVED", "note": ""},
            ).status_code,
            200,
        )

        standalone = request_records.request_engine.create({
            "packageCode": "PKG",
            "productCode": "PRODUCT",
            "processCode": "P1",
            "createdBy": "Test Owner",
            "createdByUserId": GroupCreationUser.user_id,
        })
        self.auth_user = SecondOwnerUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = SecondOwnerUser.id
        self.assertEqual(
            {group["group_id"] for group in self.client.get("/api/request-groups?scope=history").get_json()},
            {group_id, standalone["request_id"]},
        )
        detail = self.client.get(f"/api/request-groups/{standalone['request_id']}").get_json()
        self.assertTrue(detail["is_single_request"])
        self.assertEqual(detail["created_at"], standalone["created_at"])
        self.assertFalse(detail["can_edit_request"])
        self.assertEqual(self.client.get("/api/request-counts").get_json()["total"], 0)

    def test_owner_can_reassign_multiple_operators_at_group_level(self):
        with self.database.connect() as connection:
            connection.execute("DROP TRIGGER fail_second_child")
            connection.execute(
                "INSERT INTO users VALUES (24, 'operator-three', 'Unassigned Operator', 'OPERATOR', 'ACTIVE', 1)"
            )
        created = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG",
                "productCode": "PRODUCT",
                "assignedOperatorUserIds": [22, 23],
                "build": "Qual",
                "priority": "High",
                "processes": [
                    {
                        "processCode": "P1",
                        "processName": "Process 1",
                        "items": [{"DataCode": "D1", "DataName": "Data 1"}],
                    },
                    {
                        "processCode": "P2",
                        "processName": "Process 2",
                        "items": [{"DataCode": "D2", "DataName": "Data 2"}],
                    },
                ],
            },
        )
        self.assertEqual(created.status_code, 201)
        group_id = created.get_json()["groupId"]
        child_id = created.get_json()["requestIds"][0]

        # Single-request reassign is blocked for group child requests
        legacy_reassign = self.client.post(
            f"/api/requests/{child_id}/assign-operator",
            json={"operatorUserId": 24},
        )
        self.assertEqual(legacy_reassign.status_code, 409)

        # Other owner gets 403
        self.auth_user = SecondOwnerUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = SecondOwnerUser.id
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/operators",
                json={"operatorUserIds": [24]},
            ).status_code,
            403,
        )

        # Inactive/non-existent operator gets 400
        self.auth_user = GroupCreationUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = GroupCreationUser.id
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/operators",
                json={"operatorUserIds": [999]},
            ).status_code,
            400,
        )

        # Stale expectedOperatorUserIds gets 409
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/operators",
                json={"operatorUserIds": [24], "expectedOperatorUserIds": [22]},
            ).status_code,
            409,
        )

        # Valid update replaces [22, 23] with [22, 24]
        updated = self.client.post(
            f"/api/request-groups/{group_id}/operators",
            json={
                "operatorUserIds": [22, 24],
                "expectedOperatorUserIds": [22, 23],
            },
        )
        self.assertEqual(updated.status_code, 200, updated.get_json())

        detail = self.client.get(f"/api/request-groups/{group_id}").get_json()
        self.assertEqual(sorted(detail["assigned_operator_user_ids"]), [22, 24])

        # All Operators can still view GET group details; submission remains 403 when removed (23)
        self.auth_user = GroupOperatorUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = GroupOperatorUser.id
        self.assertEqual(
            self.client.get(f"/api/request-groups/{group_id}").status_code, 200
        )
        self.assertEqual(
            self.client.post(f"/api/request-groups/{group_id}/submit", json={}).status_code, 403
        )
        self.auth_user = UnassignedOperatorUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = UnassignedOperatorUser.id
        self.assertEqual(
            self.client.get(f"/api/request-groups/{group_id}").status_code, 200
        )

        # Closed (APPROVED) group returns 409 on operator change
        with self.database.connect() as connection:
            connection.execute(
                "UPDATE request_groups SET status='APPROVED' WHERE group_id=?",
                (group_id,),
            )
            connection.execute(
                "UPDATE requests SET status='APPROVED' WHERE request_group_id=?",
                (group_id,),
            )
        self.auth_user = GroupCreationUser()
        with self.client.session_transaction() as session:
            session["_user_id"] = GroupCreationUser.id
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/operators",
                json={"operatorUserIds": [22]},
            ).status_code,
            409,
        )

    def test_create_request_group_allows_process_with_zero_data_items(self):
        response = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG-1",
                "productCode": "PROD-1",
                "productName": "Product One",
                "groupName": "No Data Req Group",
                "build": "Qual",
                "priority": "High",
                "assignedOperatorUserIds": [22],
                "processes": [
                    {
                        "processCode": "P-EMPTY",
                        "processName": "Visual Check",
                        "requiresExcel": False,
                        "items": [],
                    }
                ],
            },
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        group_id = response.get_json()["groupId"]

        detail = self.client.get(f"/api/request-groups/{group_id}")
        self.assertEqual(detail.status_code, 200)
        body = detail.get_json()
        self.assertEqual(len(body["processes"]), 1)
        self.assertEqual(body["processes"][0]["items"], [])
        self.assertEqual(body["processes"][0]["requires_excel"], False)


if __name__ == "__main__":
    unittest.main()
