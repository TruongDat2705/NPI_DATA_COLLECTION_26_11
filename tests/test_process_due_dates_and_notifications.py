from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes import (
    notifications as notifications_route,
    request_groups,
    requests as requests_route,
)
from src.activity import create_process_due_date_reminders, ensure_activity_schema
from src.request_engine import RequestEngine


class _ClosingDatabase:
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


class _Actor(UserMixin):
    account_status = "ACTIVE"

    def __init__(self, user_id, role, name, username):
        self.id = str(user_id)
        self.user_id = user_id
        self.approved_role = role
        self.display_name = name
        self.username = username


class ProcessDueDatesAndNotificationsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="npi-due-")
        self.root = Path(self.tmp.name)
        self.db = _ClosingDatabase(self.root / "npi.db")
        ensure_activity_schema(self.db.database_path)
        with self.db.connect() as conn:
            for uid, uname, name, role in (
                (2, "owner1", "Owner One", "OWNER"),
                (3, "owner2", "Owner Two", "OWNER"),
                (4, "op1", "Operator One", "OPERATOR"),
            ):
                conn.execute(
                    """
                    INSERT INTO users(
                        user_id, username, email, password_hash, display_name,
                        requested_role, approved_role, account_status, requested_at_utc, is_active
                    ) VALUES (?, ?, ?, 'hash', ?, ?, ?, 'ACTIVE', '2026-12-09T00:00:00Z', 1)
                    """,
                    (uid, uname, f"{uname}@example.com", name, role, role),
                )

        self.req_engine = RequestEngine(self.db)
        self.actors = {
            "2": _Actor(2, "OWNER", "Owner One", "owner1"),
            "3": _Actor(3, "OWNER", "Owner Two", "owner2"),
            "4": _Actor(4, "OPERATOR", "Operator One", "op1"),
        }
        self.app = Flask(__name__)
        self.app.secret_key = "due-date-test"
        LoginManager(self.app).user_loader(lambda uid: self.actors.get(uid))
        self.app.register_blueprint(requests_route.request_blueprint)
        self.app.register_blueprint(notifications_route.notification_blueprint)

        self.patches = [
            patch.object(requests_route, "database", self.db),
            patch.object(requests_route, "request_engine", self.req_engine),
            patch.object(request_groups, "database", self.db),
            patch.object(request_groups, "request_engine", self.req_engine),
            patch.object(notifications_route, "get_connection", self.db.connect),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def _client_as(self, user_id):
        client = self.app.test_client()
        with client.session_transaction() as sess:
            sess["_user_id"] = str(user_id)
            sess["_fresh"] = True
        return client

    def _create_two_process_group(self, owner_client):
        res = owner_client.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG-1",
                "productCode": "PRD-1",
                "productName": "Product One",
                "groupName": "Lot Alpha",
                "build": "Qual",
                "priority": "High",
                "assignedOperatorUserIds": [4],
                "processes": [
                    {
                        "processCode": "SAW",
                        "processName": "Wafer Saw",
                        "requiresExcel": False,
                        "dueDate": "2026-12-10",
                        "items": [],
                    },
                    {
                        "processCode": "AOI",
                        "processName": "AOI Inspection",
                        "requiresExcel": False,
                        "dueDate": "2026-12-18",
                        "items": [],
                    },
                ],
            },
        )
        self.assertEqual(res.status_code, 201, res.get_json())
        return res.get_json()["groupId"]

    def test_create_and_update_per_process_due_dates_with_rbac_and_sync(self):
        owner = self._client_as(2)
        other_owner = self._client_as(3)
        operator = self._client_as(4)

        bad_create = owner.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG-1",
                "productCode": "PRD-1",
                "build": "Qual",
                "priority": "High",
                "assignedOperatorUserIds": [4],
                "processes": [{
                    "processCode": "SAW",
                    "processName": "Wafer Saw",
                    "requiresExcel": False,
                    "dueDate": "2026-13-40",
                    "items": [],
                }],
            },
        )
        self.assertEqual(bad_create.status_code, 400)

        bad_space_create = owner.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG-1",
                "productCode": "PRD-1",
                "build": "Qual",
                "priority": "High",
                "assignedOperatorUserIds": [4],
                "processes": [{
                    "processCode": "SAW",
                    "processName": "Wafer Saw",
                    "requiresExcel": False,
                    "dueDate": "2026-12- 9",
                    "items": [],
                }],
            },
        )
        self.assertEqual(bad_space_create.status_code, 400)

        mixed_create = owner.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG-1",
                "productCode": "PRD-1",
                "build": "Qual",
                "priority": "High",
                "dueDate": "2026-12-10",
                "assignedOperatorUserIds": [4],
                "processes": [
                    {
                        "processCode": "SAW",
                        "processName": "Wafer Saw",
                        "requiresExcel": False,
                        "dueDate": "2026-12-10",
                        "items": [],
                    },
                    {
                        "processCode": "AOI",
                        "processName": "AOI Inspection",
                        "requiresExcel": False,
                        "dueDate": "",
                        "items": [],
                    },
                ],
            },
        )
        self.assertEqual(mixed_create.status_code, 201, mixed_create.get_json())
        mixed_detail = owner.get(f"/api/request-groups/{mixed_create.get_json()['groupId']}").get_json()
        self.assertEqual(mixed_detail["due_date"], "2026-12-10")
        self.assertEqual([p["due_date"] for p in mixed_detail["processes"]], ["2026-12-10", ""])

        group_id = self._create_two_process_group(owner)
        detail = owner.get(f"/api/request-groups/{group_id}").get_json()
        self.assertEqual(detail["due_date"], "2026-12-10")
        self.assertEqual([p["due_date"] for p in detail["processes"]], ["2026-12-10", "2026-12-18"])
        saw_id = detail["processes"][0]["request_id"]
        aoi_id = detail["processes"][1]["request_id"]

        # Abuse checks: Operator forbidden, another Owner forbidden, invalid date 400
        self.assertEqual(
            operator.post(f"/api/request-groups/{group_id}/processes/{saw_id}/due-date", json={"dueDate": "2026-12-20"}).status_code,
            403,
        )
        self.assertEqual(
            other_owner.post(f"/api/request-groups/{group_id}/processes/{saw_id}/due-date", json={"dueDate": "2026-12-20"}).status_code,
            403,
        )
        self.assertEqual(
            owner.post(f"/api/request-groups/{group_id}/processes/{saw_id}/due-date", json={"dueDate": "2026-1-1"}).status_code,
            400,
        )

        # Owner pushes SAW due date past AOI; group due_date advances to AOI's 2026-12-18
        upd = owner.post(
            f"/api/request-groups/{group_id}/processes/{saw_id}/due-date",
            json={"dueDate": "2026-12-25", "note": "Tool PM"},
        )
        self.assertEqual(upd.status_code, 200, upd.get_json())
        self.assertEqual(upd.get_json()["groupDueDate"], "2026-12-18")

        detail_after = owner.get(f"/api/request-groups/{group_id}").get_json()
        self.assertEqual(detail_after["due_date"], "2026-12-18")
        self.assertEqual([p["due_date"] for p in detail_after["processes"]], ["2026-12-25", "2026-12-18"])

        # Clear AOI due date -> group due_date becomes 2026-12-25
        cleared = owner.post(
            f"/api/request-groups/{group_id}/processes/{aoi_id}/due-date",
            json={"dueDate": ""},
        )
        self.assertEqual(cleared.status_code, 200)
        self.assertEqual(cleared.get_json()["groupDueDate"], "2026-12-25")

        # Cannot update APPROVED process
        with self.db.connect() as conn:
            conn.execute("UPDATE requests SET status='APPROVED' WHERE request_id=?", (saw_id,))
        self.assertEqual(
            owner.post(f"/api/request-groups/{group_id}/processes/{saw_id}/due-date", json={"dueDate": "2026-12-30"}).status_code,
            409,
        )

    def test_due_date_notifications_name_process_and_request_once_per_schedule(self):
        owner = self._client_as(2)
        group_id = self._create_two_process_group(owner)
        detail = owner.get(f"/api/request-groups/{group_id}").get_json()
        saw_id = detail["processes"][0]["request_id"]
        aoi_id = detail["processes"][1]["request_id"]

        # Make AOI APPROVED even if overdue — should never notify
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE requests SET due_date='2026-12-08', status='APPROVED' WHERE request_id=?",
                (aoi_id,),
            )

        due_day = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
        overdue_day = datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc)

        with self.db.connect() as conn:
            # First trigger on due date: notifies both Owner and Operator once
            self.assertEqual(create_process_due_date_reminders(conn, 2, "OWNER", now=due_day), 1)
            self.assertEqual(create_process_due_date_reminders(conn, 4, "OPERATOR", now=due_day), 1)
            # Duplicate call on same schedule must not spam
            self.assertEqual(create_process_due_date_reminders(conn, 2, "OWNER", now=overdue_day), 0)
            self.assertEqual(create_process_due_date_reminders(conn, 4, "OPERATOR", now=overdue_day), 0)

            notifs = conn.execute(
                """
                SELECT user_id, request_id, notification_type, title, message
                FROM notifications
                WHERE notification_type='PROCESS_DUE_REMINDER'
                ORDER BY user_id, notification_id
                """
            ).fetchall()
            self.assertEqual(len(notifs), 2)
            for row in notifs:
                self.assertEqual(row["request_id"], group_id)
                self.assertEqual(row["title"], "Process due today")
                self.assertIn("Wafer Saw", row["message"])
                self.assertIn(group_id, row["message"])
                self.assertIn("Lot Alpha", row["message"])
                self.assertNotIn("AOI Inspection", row["message"])

        # Reschedule SAW to 2026-12-11 (overdue relative to overdue_day=2026-12-12) -> fires new reminder
        self.assertEqual(
            owner.post(f"/api/request-groups/{group_id}/processes/{saw_id}/due-date", json={"dueDate": "2026-12-11"}).status_code,
            200,
        )
        with self.db.connect() as conn:
            self.assertEqual(create_process_due_date_reminders(conn, 4, "OPERATOR", now=overdue_day), 1)
            latest = conn.execute(
                """
                SELECT title, message FROM notifications
                WHERE user_id=4 AND notification_type='PROCESS_DUE_REMINDER'
                ORDER BY notification_id DESC LIMIT 1
                """
            ).fetchone()
            self.assertEqual(latest["title"], "Process overdue")
            self.assertIn("Wafer Saw", latest["message"])
            self.assertIn("1 day(s)", latest["message"])
            self.assertIn(group_id, latest["message"])


if __name__ == "__main__":
    unittest.main()
