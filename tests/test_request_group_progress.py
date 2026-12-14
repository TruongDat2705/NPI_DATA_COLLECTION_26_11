from contextlib import contextmanager
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes import notifications as notifications_route, request_groups


class ClosingDatabase:
    def __init__(self, database_path):
        self.database_path = Path(database_path)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
        finally:
            connection.close()


class TestUser(UserMixin):
    id = "7"
    user_id = 7
    approved_role = "OWNER"
    account_status = "ACTIVE"
    display_name = "Test Owner"
    username = "test-owner"


class RequestGroupProgressTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="npi-group-progress-")
        database_path = Path(self.temporary.name) / "requests.db"
        connection = sqlite3.connect(database_path)
        connection.executescript(
            """
            CREATE TABLE request_groups (
                group_id TEXT PRIMARY KEY,
                assigned_operator_user_id INTEGER,
                created_by_user_id INTEGER,
                group_name TEXT,
                status TEXT,
                note TEXT,
                reviewed_by TEXT,
                reviewed_at TEXT,
                review_note TEXT,
                due_date TEXT,
                build TEXT,
                priority TEXT
            );
            CREATE TABLE request_group_operators (
                group_id TEXT,
                operator_user_id INTEGER,
                operator_name TEXT,
                PRIMARY KEY (group_id, operator_user_id)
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
            CREATE TABLE requests (
                request_id TEXT PRIMARY KEY,
                status TEXT,
                request_group_id TEXT,
                package_code TEXT,
                product_code TEXT,
                product_name TEXT,
                process_code TEXT,
                process_name TEXT,
                lot_id TEXT,
                quantity TEXT,
                due_date TEXT,
                note TEXT,
                created_by TEXT,
                created_by_user_id INTEGER,
                created_at TEXT,
                assigned_operator_user_id INTEGER,
                assigned_operator_name TEXT,
                reviewed_by TEXT,
                reviewed_at TEXT,
                review_note TEXT,
                build TEXT,
                priority TEXT
            );
            CREATE TABLE submissions (
                submission_id TEXT,
                request_id TEXT,
                status TEXT,
                version INTEGER,
                original_name TEXT,
                uploaded_by TEXT,
                uploaded_at TEXT
            );
            CREATE TABLE history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id TEXT NOT NULL,
                old_status TEXT,
                new_status TEXT,
                changed_by TEXT,
                changed_at TEXT,
                note TEXT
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
                created_at_utc TEXT,
                is_read INTEGER NOT NULL DEFAULT 0,
                read_at_utc TEXT
            );
            CREATE TABLE notification_reminders (
                reminder_key TEXT PRIMARY KEY,
                sent_at_utc TEXT NOT NULL
            );
            INSERT INTO request_groups
                (group_id, assigned_operator_user_id, created_by_user_id,
                 group_name, status, note)
            VALUES ('GRP-1', 7, 7, 'Combined collection', 'PENDING_REVIEW',
                    'Please check the lot labels.');
            INSERT INTO request_group_operators
                (group_id, operator_user_id, operator_name)
            VALUES ('GRP-1', 8, 'Assigned Operator');
            INSERT INTO request_group_processes
                (group_id, process_order, process_code, process_name,
                 items_json, request_id)
            VALUES ('GRP-1', 1, 'P1', 'Process One', '[]', 'REQ-1');
            INSERT INTO request_group_processes
                (group_id, process_order, process_code, process_name,
                 items_json, request_id)
            VALUES ('GRP-1', 2, 'P2', 'Process Two', '[]', 'REQ-2');
            INSERT INTO requests (request_id, status, request_group_id)
            VALUES ('REQ-1', 'PENDING_REVIEW', 'GRP-1');
            INSERT INTO requests (request_id, status, request_group_id)
            VALUES ('REQ-2', 'PENDING_REQUEST', 'GRP-1');
            INSERT INTO submissions VALUES (
                'SUB-1', 'REQ-1', 'SUBMITTED', 2,
                'revised.xlsx', 'Operator One', '2026-10-20T10:00:00'
            );
            """
        )
        connection.commit()
        connection.close()
        self.previous_database = request_groups.database
        request_groups.database = ClosingDatabase(database_path)

        app = Flask(__name__)
        app.secret_key = "test-secret"
        login_manager = LoginManager(app)
        login_manager.user_loader(lambda _: TestUser())
        app.register_blueprint(request_groups.request_blueprint)
        app.register_blueprint(notifications_route.notification_blueprint)
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session["_user_id"] = "7"
            session["_fresh"] = True

    def tearDown(self):
        request_groups.database = self.previous_database
        self.temporary.cleanup()

    def test_group_detail_reports_per_process_status_progress_and_upload_trace(self):
        response = self.client.get("/api/request-groups/GRP-1")
        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result["process_count"], 2)
        self.assertEqual(result["note"], "Please check the lot labels.")
        self.assertEqual(result["uploaded_process_count"], 1)
        self.assertEqual(result["pending_review_process_count"], 1)
        self.assertEqual(result["processes"][0]["status"], "PENDING_REVIEW")
        self.assertEqual(result["processes"][0]["submission_version"], 2)
        self.assertEqual(
            result["processes"][0]["submission_original_name"],
            "revised.xlsx",
        )
        self.assertEqual(result["processes"][1]["status"], "PENDING_REQUEST")

    def test_list_preserves_status_and_upload_count_without_approval_count(self):
        with request_groups.database.connect() as connection:
            connection.execute("UPDATE requests SET status='APPROVED' WHERE request_id='REQ-2'")
            connection.commit()
        response = self.client.get("/api/request-groups")
        self.assertEqual(response.status_code, 200)
        item = response.get_json()[0]
        self.assertNotIn("approved_process_count", item)
        self.assertEqual(item["processes"][1]["status"], "APPROVED")
        self.assertEqual(item["process_count"], 2)
        self.assertEqual(item["uploaded_process_count"], 1)
        self.assertEqual(item["pending_review_process_count"], 1)

    def test_standalone_approved_request_keeps_status_without_approval_count(self):
        with request_groups.database.connect() as connection:
            connection.execute(
                "INSERT INTO requests (request_id,status,process_name,created_by_user_id) "
                "VALUES ('REQ-SINGLE','APPROVED','Single process',7)"
            )
            connection.commit()
        response = self.client.get("/api/request-groups")
        self.assertEqual(response.status_code, 200)
        single = next(item for item in response.get_json() if item["group_id"] == "REQ-SINGLE")
        self.assertNotIn("approved_process_count", single)
        self.assertEqual(single["status"], "APPROVED")
        self.assertEqual(single["process_count"], 1)
        self.assertEqual(single["uploaded_process_count"], 0)

    def test_stale_group_review_status_does_not_show_completed_processes_for_review(self):
        with request_groups.database.connect() as connection:
            connection.execute(
                "UPDATE request_groups SET status='PENDING_REVIEW' "
                "WHERE group_id='GRP-1'"
            )
            connection.execute(
                "UPDATE requests SET status='APPROVED' "
                "WHERE request_id IN ('REQ-1', 'REQ-2')"
            )
            connection.commit()

        pending_response = self.client.get(
            "/api/request-groups?status=PENDING_REVIEW"
        )
        self.assertEqual(pending_response.status_code, 200)
        self.assertEqual(pending_response.get_json(), [])

        history_response = self.client.get("/api/request-groups")
        self.assertEqual(history_response.status_code, 200)
        group = history_response.get_json()[0]
        self.assertEqual(group["status"], "APPROVED")
        self.assertEqual(group["pending_review_process_count"], 0)

    def test_owner_can_review_all_processes_with_one_group_action(self):
        with request_groups.database.connect() as connection:
            connection.execute(
                "UPDATE requests SET status='PENDING_REVIEW' "
                "WHERE request_id='REQ-2'"
            )
            connection.execute(
                """
                INSERT INTO submissions
                    (submission_id, request_id, status, version,
                     original_name, uploaded_by, uploaded_at)
                VALUES ('SUB-2', 'REQ-2', 'SUBMITTED', 1,
                        'second.xlsx', 'Operator One', '2026-10-22T10:00:00')
                """
            )
            connection.commit()

        response = self.client.post(
            "/api/request-groups/GRP-1/review",
            json={"decision": "APPROVED", "note": ""},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json()["requestIds"],
            ["REQ-1", "REQ-2"],
        )
        with request_groups.database.connect() as connection:
            statuses = connection.execute(
                "SELECT status FROM requests ORDER BY request_id"
            ).fetchall()
            group_status = connection.execute(
                "SELECT status FROM request_groups WHERE group_id='GRP-1'"
            ).fetchone()["status"]
            notifications = connection.execute(
                """
                SELECT user_id, request_id, notification_type
                FROM notifications
                """
            ).fetchall()
        self.assertEqual(
            [row["status"] for row in statuses],
            ["APPROVED", "APPROVED"],
        )
        self.assertEqual(group_status, "APPROVED")
        self.assertEqual(
            [
                (row["user_id"], row["request_id"], row["notification_type"])
                for row in notifications
            ],
            [(8, "GRP-1", "REQUEST_GROUP_REVIEWED")],
        )

    def test_group_notification_points_to_combined_request(self):
        with request_groups.database.connect() as connection:
            connection.execute(
                """
                INSERT INTO notifications
                    (user_id, request_id, notification_type, title, message,
                     created_at_utc)
                VALUES (7, 'REQ-1', 'REQUEST_GROUP_PENDING_REVIEW', 'Ready',
                        'Combined request ready.', '2026-10-22T10:00:00')
                """
            )
            connection.commit()

        with patch.object(
            notifications_route,
            "get_connection",
            request_groups.database.connect,
        ):
            response = self.client.get("/api/notifications")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json()["notifications"][0]["request_group_id"],
            "GRP-1",
        )

    def test_group_review_handles_mixed_approved_and_pending_processes(self):
        with request_groups.database.connect() as connection:
            connection.execute(
                "UPDATE requests SET status='APPROVED' "
                "WHERE request_id='REQ-2'"
            )
            connection.execute(
                """
                INSERT INTO submissions
                    (submission_id, request_id, status, version,
                     original_name, uploaded_by, uploaded_at)
                VALUES ('SUB-2', 'REQ-2', 'SUBMITTED', 1,
                        'second.xlsx', 'Operator One', '2026-10-22T10:00:00')
                """
            )
            connection.commit()

        response = self.client.post(
            "/api/request-groups/GRP-1/review",
            json={"decision": "REJECTED", "note": "Reject all processes."},
        )

        self.assertEqual(response.status_code, 200)
        with request_groups.database.connect() as connection:
            statuses = connection.execute(
                "SELECT status FROM requests ORDER BY request_id"
            ).fetchall()
            group_status = connection.execute(
                "SELECT status FROM request_groups WHERE group_id='GRP-1'"
            ).fetchone()["status"]
            prior_statuses = connection.execute(
                """
                SELECT old_status
                FROM history
                WHERE request_id IN ('REQ-1', 'REQ-2')
                ORDER BY id
                """
            ).fetchall()
        self.assertEqual(
            [row["status"] for row in statuses],
            ["REJECTED", "REJECTED"],
        )
        self.assertEqual(group_status, "REJECTED")
        self.assertEqual(
            [row["old_status"] for row in prior_statuses],
            ["PENDING_REVIEW", "APPROVED"],
        )

    def test_owner_can_review_single_request_with_group_review_action(self):
        with request_groups.database.connect() as connection:
            connection.execute(
                """
                INSERT INTO requests
                    (request_id, status, request_group_id, process_name,
                     created_by_user_id, assigned_operator_user_id)
                VALUES ('REQ-SINGLE', 'PENDING_REVIEW', NULL, 'Single process',
                        7, 7)
                """
            )
            connection.execute(
                """
                INSERT INTO submissions
                    (submission_id, request_id, status, version,
                     original_name, uploaded_by, uploaded_at)
                VALUES ('SUB-SINGLE', 'REQ-SINGLE', 'SUBMITTED', 1,
                        'single.xlsx', 'Operator One', '2026-10-22T10:00:00')
                """
            )
            connection.commit()

        response = self.client.post(
            "/api/request-groups/REQ-SINGLE/review",
            json={"decision": "REJECTED", "note": "Please correct the data."},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "REJECTED")
        with request_groups.database.connect() as connection:
            status = connection.execute(
                "SELECT status FROM requests WHERE request_id='REQ-SINGLE'"
            ).fetchone()["status"]
        self.assertEqual(status, "REJECTED")

    def test_owner_can_list_and_review_partially_submitted_group_but_not_before_any_submission(self):
        pending_response = self.client.get(
            "/api/request-groups?status=PENDING_REVIEW"
        )
        self.assertEqual(pending_response.status_code, 200)
        self.assertEqual([g["group_id"] for g in pending_response.get_json()], ["GRP-1"])

        response = self.client.post(
            "/api/request-groups/GRP-1/review",
            json={"decision": "APPROVED", "note": ""},
        )
        self.assertEqual(response.status_code, 200)
        with request_groups.database.connect() as connection:
            statuses = connection.execute(
                "SELECT status FROM requests ORDER BY request_id"
            ).fetchall()
            group_status = connection.execute(
                "SELECT status FROM request_groups WHERE group_id='GRP-1'"
            ).fetchone()["status"]
        self.assertEqual([row["status"] for row in statuses], ["APPROVED", "APPROVED"])
        self.assertEqual(group_status, "APPROVED")

        with request_groups.database.connect() as connection:
            connection.execute("UPDATE requests SET status='PENDING_REQUEST' WHERE request_id IN ('REQ-1', 'REQ-2')")
            connection.execute("UPDATE request_groups SET status='PENDING_REQUEST' WHERE group_id='GRP-1'")
            connection.commit()

        unready_response = self.client.post(
            "/api/request-groups/GRP-1/review",
            json={"decision": "APPROVED", "note": ""},
        )
        self.assertEqual(unready_response.status_code, 409)

    def test_group_and_single_detail_include_review_note_and_deduped_timeline(self):
        with request_groups.database.connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS request_items (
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
                    standard_unit TEXT
                )
                """
            )
            connection.execute(
                "UPDATE requests SET status='PENDING_REVIEW' WHERE request_id='REQ-2'"
            )
            connection.execute(
                """
                INSERT INTO submissions
                    (submission_id, request_id, status, version,
                     original_name, uploaded_by, uploaded_at)
                VALUES ('SUB-2', 'REQ-2', 'SUBMITTED', 1,
                        'second.xlsx', 'Operator One', '2026-10-22T10:00:00')
                """
            )
            connection.execute(
                """
                INSERT INTO requests
                    (request_id, status, request_group_id, process_name,
                     created_by_user_id, assigned_operator_user_id)
                VALUES ('REQ-SINGLE-2', 'PENDING_REVIEW', NULL, 'Single process',
                        7, 7)
                """
            )
            connection.execute(
                """
                INSERT INTO submissions
                    (submission_id, request_id, status, version,
                     original_name, uploaded_by, uploaded_at)
                VALUES ('SUB-SINGLE-2', 'REQ-SINGLE-2', 'SUBMITTED', 1,
                        'single.xlsx', 'Operator One', '2026-10-22T10:00:00')
                """
            )
            connection.commit()

        self.client.post(
            "/api/request-groups/GRP-1/review",
            json={"decision": "REJECTED", "note": "Fix sheet 2 header."},
        )
        group_detail = self.client.get("/api/request-groups/GRP-1").get_json()
        self.assertEqual(group_detail["review_note"], "Fix sheet 2 header.")
        self.assertEqual(group_detail["reviewed_by"], "Test Owner")
        self.assertEqual(len(group_detail["timeline"]), 1)
        self.assertEqual(group_detail["timeline"][0]["note"], "Fix sheet 2 header.")

        self.client.post(
            "/api/request-groups/REQ-SINGLE-2/review",
            json={"decision": "REJECTED", "note": "Missing lot ID."},
        )
        single_detail = self.client.get("/api/request-groups/REQ-SINGLE-2").get_json()
        self.assertEqual(single_detail["review_note"], "Missing lot ID.")
        self.assertEqual(single_detail["reviewed_by"], "Test Owner")
        self.assertEqual(len(single_detail["timeline"]), 1)
        self.assertEqual(single_detail["timeline"][0]["note"], "Missing lot ID.")

    def test_owner_can_cancel_open_combined_and_standalone_requests(self):
        empty_note = self.client.post(
            "/api/request-groups/GRP-1/cancel",
            json={"note": "   "},
        )
        self.assertEqual(empty_note.status_code, 400)

        group_cancel = self.client.post(
            "/api/request-groups/GRP-1/cancel",
            json={"note": "Lot cancelled due to engineering change."},
        )
        self.assertEqual(group_cancel.status_code, 200)
        self.assertEqual(group_cancel.get_json()["status"], "CANCELLED")
        self.assertEqual(group_cancel.get_json()["requestIds"], ["REQ-1", "REQ-2"])

        with request_groups.database.connect() as connection:
            statuses = connection.execute(
                "SELECT status FROM requests WHERE request_group_id='GRP-1' ORDER BY request_id"
            ).fetchall()
            group_row = connection.execute(
                "SELECT status, review_note FROM request_groups WHERE group_id='GRP-1'"
            ).fetchone()
            notifications = connection.execute(
                "SELECT user_id, request_id, notification_type FROM notifications"
            ).fetchall()
            audit = connection.execute(
                "SELECT action_code, entity_id FROM audit_logs WHERE entity_id='GRP-1'"
            ).fetchone()
        self.assertEqual([row["status"] for row in statuses], ["CANCELLED", "CANCELLED"])
        self.assertEqual(group_row["status"], "CANCELLED")
        self.assertEqual(group_row["review_note"], "Lot cancelled due to engineering change.")
        self.assertEqual(
            [(row["user_id"], row["request_id"], row["notification_type"]) for row in notifications],
            [(8, "GRP-1", "REQUEST_GROUP_CANCELLED")],
        )
        self.assertEqual(audit["action_code"], "REQUEST_GROUP_CANCELLED")

        repeat_cancel = self.client.post(
            "/api/request-groups/GRP-1/cancel",
            json={"note": "Already closed"},
        )
        self.assertEqual(repeat_cancel.status_code, 409)

        with request_groups.database.connect() as connection:
            connection.execute(
                """
                INSERT INTO requests
                    (request_id, status, request_group_id, process_name,
                     created_by_user_id, assigned_operator_user_id)
                VALUES ('REQ-OLD-1', 'PENDING_REQUEST', NULL, 'Legacy', 7, 8)
                """
            )
            connection.commit()

        single_cancel = self.client.post(
            "/api/request-groups/REQ-OLD-1/cancel",
            json={"note": "No longer needed."},
        )
        self.assertEqual(single_cancel.status_code, 200)
        self.assertEqual(single_cancel.get_json()["requestIds"], ["REQ-OLD-1"])

    def test_owner_can_update_due_date_on_open_requests(self):
        bad_date = self.client.post(
            "/api/request-groups/GRP-1/due-date",
            json={"dueDate": "2026-1-5"},
        )
        self.assertEqual(bad_date.status_code, 400)

        updated = self.client.post(
            "/api/request-groups/GRP-1/due-date",
            json={"dueDate": "2027-01-15", "note": "Lot delayed"},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()["dueDate"], "2027-01-15")
        self.assertEqual(updated.get_json()["requestIds"], ["REQ-1", "REQ-2"])

        with request_groups.database.connect() as connection:
            due_dates = connection.execute(
                "SELECT due_date FROM requests WHERE request_group_id='GRP-1' ORDER BY request_id"
            ).fetchall()
            group_due = connection.execute(
                "SELECT due_date FROM request_groups WHERE group_id='GRP-1'"
            ).fetchone()["due_date"]
            history_rows = connection.execute(
                "SELECT note FROM history WHERE request_id='REQ-1'"
            ).fetchall()
            notifications = connection.execute(
                "SELECT user_id, notification_type FROM notifications"
            ).fetchall()
        self.assertEqual([row["due_date"] for row in due_dates], ["2027-01-15", "2027-01-15"])
        self.assertEqual(group_due, "2027-01-15")
        self.assertIn("2027-01-15", history_rows[-1]["note"])
        self.assertIn("Reason: Lot delayed", history_rows[-1]["note"])
        self.assertEqual(
            [(row["user_id"], row["notification_type"]) for row in notifications],
            [(8, "REQUEST_DUE_DATE_UPDATED")],
        )

        unchanged = self.client.post(
            "/api/request-groups/GRP-1/due-date",
            json={"dueDate": "2027-01-15"},
        )
        self.assertEqual(unchanged.status_code, 409)

    def test_owner_approval_with_one_submitted_process_approves_remaining_open_process(self):
        # P0-1 policy: 1 process submitted (PENDING_REVIEW) + 1 process without file (PENDING_REQUEST)
        # -> Owner approval marks both child processes and the group APPROVED.
        response = self.client.post(
            "/api/request-groups/GRP-1/review",
            json={"decision": "APPROVED", "note": "No data needed for Process Two."},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        with request_groups.database.connect() as connection:
            statuses = connection.execute(
                "SELECT request_id, status FROM requests WHERE request_group_id='GRP-1' ORDER BY request_id"
            ).fetchall()
            group_status = connection.execute(
                "SELECT status FROM request_groups WHERE group_id='GRP-1'"
            ).fetchone()["status"]
        self.assertEqual(
            [(row["request_id"], row["status"]) for row in statuses],
            [("REQ-1", "APPROVED"), ("REQ-2", "APPROVED")],
        )
        self.assertEqual(group_status, "APPROVED")

    def test_partial_non_excel_completion_notifies_owner_and_preserves_open_list_visibility(self):
        with request_groups.database.connect() as connection:
            connection.execute("UPDATE request_groups SET status='PENDING_REQUEST' WHERE group_id='GRP-1'")
            connection.execute(
                """
                INSERT INTO requests
                    (request_id, status, request_group_id, process_name,
                     created_by_user_id, assigned_operator_user_id)
                VALUES ('REQ-STANDALONE-NE', 'PENDING_REQUEST', NULL, 'Visual Check', 7, 8)
                """
            )
            connection.execute(
                """
                INSERT INTO request_group_processes
                    (group_id, process_order, process_code, process_name,
                     items_json, request_id, requires_excel)
                VALUES (NULL, 1, 'VIS', 'Visual Check', '[]', 'REQ-STANDALONE-NE', 0)
                """
            )
            connection.commit()

        with self.client.session_transaction() as session:
            session["_user_id"] = "8"

        app = self.client.application
        with app.app_context():
            original_loader = app.login_manager._user_callback
            class OperatorUser(UserMixin):
                id = "8"
                user_id = 8
                approved_role = "OPERATOR"
                account_status = "ACTIVE"
                display_name = "Assigned Operator"
                username = "op8"
            app.login_manager.user_loader(lambda uid: OperatorUser() if str(uid) == "8" else TestUser())
            try:
                # Per-process complete-without-excel is blocked for grouped Requests
                blocked_res = self.client.post("/api/requests/REQ-1/complete-without-excel")
                self.assertEqual(blocked_res.status_code, 409)

                # Legacy standalone non-Excel request still notifies Owner
                complete_res = self.client.post("/api/requests/REQ-STANDALONE-NE/complete-without-excel")
                self.assertEqual(complete_res.status_code, 200)

                pending_list = self.client.get("/api/request-groups?status=PENDING_REQUEST")
                self.assertEqual(pending_list.status_code, 200)
                self.assertIn("GRP-1", [g["group_id"] for g in pending_list.get_json()])

                detail_res = self.client.get("/api/request-groups/GRP-1")
                self.assertEqual(detail_res.status_code, 200)
                self.assertEqual(detail_res.get_json()["status"], "PENDING_REQUEST")
                self.assertTrue(detail_res.get_json()["waiting_for_process_submissions"])
            finally:
                app.login_manager.user_loader(original_loader)

        with request_groups.database.connect() as connection:
            owner_notifs = connection.execute(
                "SELECT user_id, notification_type FROM notifications WHERE user_id=7 AND request_id='REQ-STANDALONE-NE'"
            ).fetchall()
        self.assertEqual(len(owner_notifs), 1)
        self.assertEqual(owner_notifs[0]["notification_type"], "REQUEST_PENDING_REVIEW")

    def test_group_note_applies_to_all_processes_and_confirm_rejects_individual_rejections(self):
        note_res = self.client.post(
            "/api/request-groups/GRP-1/notes",
            json={"note": "Whole request team note"},
        )
        self.assertEqual(note_res.status_code, 201, note_res.get_json())
        with request_groups.database.connect() as connection:
            history_rows = connection.execute(
                "SELECT request_id, note FROM history WHERE request_id IN ('REQ-1', 'REQ-2') ORDER BY request_id"
            ).fetchall()
            notif_rows = connection.execute(
                "SELECT user_id, request_id, notification_type FROM notifications WHERE notification_type='REQUEST_NOTE_ADDED'"
            ).fetchall()
            audit_row = connection.execute(
                "SELECT action_code, entity_id FROM audit_logs WHERE action_code='REQUEST_GROUP_NOTE_ADDED'"
            ).fetchone()
        self.assertEqual(
            [(r["request_id"], r["note"]) for r in history_rows],
            [("REQ-1", "Owner note: Whole request team note"), ("REQ-2", "Owner note: Whole request team note")],
        )
        self.assertEqual(
            [(r["user_id"], r["request_id"]) for r in notif_rows],
            [(8, "GRP-1")],
        )
        self.assertEqual((audit_row["action_code"], audit_row["entity_id"]), ("REQUEST_GROUP_NOTE_ADDED", "GRP-1"))

        bad_confirm = self.client.post(
            "/api/request-groups/GRP-1/confirm",
            json={"rejectedRequestIds": ["REQ-2"], "note": "Reject one"},
        )
        self.assertEqual(bad_confirm.status_code, 400)

    def test_owner_can_approve_when_newer_submission_is_removed_or_uploaded(self):
        with request_groups.database.connect() as connection:
            connection.execute(
                """
                INSERT INTO submissions
                    (submission_id, request_id, status, version,
                     original_name, uploaded_by, uploaded_at)
                VALUES ('SUB-REMOVED-V3', 'REQ-1', 'REMOVED', 3,
                        'deleted.xlsx', 'Operator One', '2026-12-10T11:00:00')
                """
            )
            connection.execute(
                "UPDATE requests SET status='PENDING_REVIEW' WHERE request_id='REQ-2'"
            )
            connection.execute(
                """
                INSERT INTO submissions
                    (submission_id, request_id, status, version,
                     original_name, uploaded_by, uploaded_at)
                VALUES ('SUB-2', 'REQ-2', 'SUBMITTED', 1,
                        'second.xlsx', 'Operator One', '2026-12-10T11:05:00')
                """
            )
            connection.commit()

        response = self.client.post(
            "/api/request-groups/GRP-1/review",
            json={"decision": "APPROVED", "note": ""},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()["status"], "APPROVED")
        with request_groups.database.connect() as connection:
            statuses = connection.execute(
                "SELECT status FROM requests ORDER BY request_id"
            ).fetchall()
            group_status = connection.execute(
                "SELECT status FROM request_groups WHERE group_id='GRP-1'"
            ).fetchone()["status"]
        self.assertEqual([row["status"] for row in statuses], ["APPROVED", "APPROVED"])
        self.assertEqual(group_status, "APPROVED")


if __name__ == "__main__":
    unittest.main()
