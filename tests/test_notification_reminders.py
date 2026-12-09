import sqlite3
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes import notifications as notifications_route
from src.activity import create_overdue_review_reminders


class NotificationReminderTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(
            """
            CREATE TABLE requests (
                request_id TEXT PRIMARY KEY,
                created_by_user_id INTEGER,
                request_group_id TEXT,
                process_name TEXT,
                status TEXT
            );
            CREATE TABLE history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id TEXT,
                new_status TEXT,
                changed_at TEXT
            );
            CREATE TABLE request_groups (
                group_id TEXT PRIMARY KEY,
                group_name TEXT,
                status TEXT
            );
            CREATE TABLE notification_reminders (
                reminder_key TEXT PRIMARY KEY,
                sent_at_utc TEXT NOT NULL
            );
            CREATE TABLE notifications (
                notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                request_id TEXT,
                ticket_id TEXT,
                notification_type TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                is_read INTEGER NOT NULL DEFAULT 0,
                created_at_utc TEXT NOT NULL,
                read_at_utc TEXT
            );
            INSERT INTO requests VALUES
                ('REQ-OLD', 1, NULL, 'Assembly', 'PENDING_REVIEW'),
                ('REQ-RECENT', 1, NULL, 'Inspection', 'PENDING_REVIEW'),
                ('REQ-DONE', 1, NULL, 'Packaging', 'APPROVED'),
                ('REQ-OTHER-OWNER', 2, NULL, 'Testing', 'PENDING_REVIEW'),
                ('REQ-PROCESS-1', 1, 'REQ-GROUP-1', 'Assembly', 'PENDING_REVIEW'),
                ('REQ-PROCESS-2', 1, 'REQ-GROUP-1', 'Testing', 'PENDING_REVIEW');
            INSERT INTO request_groups VALUES ('REQ-GROUP-1', 'Combined request', 'PENDING_REVIEW');
            """
        )
        self.now = datetime(2026, 10, 20, 12, tzinfo=timezone.utc)
        old_time = (self.now - timedelta(hours=25)).isoformat()
        recent_time = (self.now - timedelta(hours=12)).isoformat()
        self.connection.executemany(
            """
            INSERT INTO history (request_id, new_status, changed_at)
            VALUES (?, 'PENDING_REVIEW', ?)
            """,
            [
                ("REQ-OLD", old_time),
                ("REQ-RECENT", recent_time),
                ("REQ-DONE", old_time),
                ("REQ-OTHER-OWNER", old_time),
            ],
        )

    def tearDown(self):
        self.connection.close()

    def test_only_overdue_pending_reviews_are_reminded_once_per_submission(self):
        sent = create_overdue_review_reminders(
            self.connection,
            owner_user_id=1,
            now=self.now,
        )
        self.assertEqual(sent, 1)
        self.assertEqual(
            create_overdue_review_reminders(
                self.connection,
                owner_user_id=1,
                now=self.now + timedelta(hours=1),
            ),
            0,
        )
        notifications = self.connection.execute(
            "SELECT request_id, notification_type FROM notifications"
        ).fetchall()
        self.assertEqual(
            [(row["request_id"], row["notification_type"]) for row in notifications],
            [("REQ-OLD", "OWNER_REVIEW_REMINDER")],
        )

    def test_new_resubmission_cycle_can_receive_a_new_reminder(self):
        create_overdue_review_reminders(
            self.connection,
            owner_user_id=1,
            now=self.now,
        )
        second_submit_time = (self.now - timedelta(hours=26)).isoformat()
        self.connection.execute(
            """
            INSERT INTO history (request_id, new_status, changed_at)
            VALUES ('REQ-OLD', 'PENDING_REVIEW', ?)
            """,
            (second_submit_time,),
        )
        self.assertEqual(
            create_overdue_review_reminders(
                self.connection,
                owner_user_id=1,
                now=self.now,
            ),
            1,
        )

    def test_combined_request_receives_one_group_reminder(self):
        old_time = (self.now - timedelta(hours=25)).isoformat()
        self.connection.executemany(
            """
            INSERT INTO history (request_id, new_status, changed_at)
            VALUES (?, 'PENDING_REVIEW', ?)
            """,
            [
                ("REQ-PROCESS-1", old_time),
                ("REQ-PROCESS-2", old_time),
            ],
        )

        self.assertEqual(
            create_overdue_review_reminders(
                self.connection,
                owner_user_id=1,
                now=self.now,
            ),
            2,
        )
        notifications = self.connection.execute(
            """
            SELECT request_id, message
            FROM notifications
            WHERE notification_type='OWNER_REVIEW_REMINDER'
            ORDER BY notification_id
            """
        ).fetchall()
        group_notifications = [
            row for row in notifications
            if row["request_id"] == "REQ-GROUP-1"
        ]
        self.assertEqual(len(group_notifications), 1)
        self.assertIn("2 process(es)", group_notifications[0]["message"])
        self.assertNotIn("REQ-PROCESS-", group_notifications[0]["message"])
        self.assertEqual(
            create_overdue_review_reminders(
                self.connection,
                owner_user_id=1,
                now=self.now + timedelta(hours=1),
            ),
            0,
        )

    def test_group_review_reminder_waits_for_the_latest_process_submission(self):
        self.connection.execute("UPDATE requests SET status='APPROVED' WHERE request_id='REQ-RECENT'")
        self.connection.execute(
            "UPDATE request_groups SET status='PENDING_REQUEST' WHERE group_id='REQ-GROUP-1'"
        )
        self.connection.execute(
            "INSERT INTO history (request_id, new_status, changed_at) VALUES (?, 'PENDING_REVIEW', ?)",
            ("REQ-PROCESS-1", (self.now - timedelta(hours=25)).isoformat()),
        )
        self.assertEqual(create_overdue_review_reminders(self.connection, 1, now=self.now), 1)

        self.connection.execute(
            "UPDATE request_groups SET status='PENDING_REVIEW' WHERE group_id='REQ-GROUP-1'"
        )
        self.connection.execute(
            "INSERT INTO history (request_id, new_status, changed_at) VALUES (?, 'PENDING_REVIEW', ?)",
            ("REQ-PROCESS-2", self.now.isoformat()),
        )
        self.assertEqual(create_overdue_review_reminders(self.connection, 1, now=self.now), 0)
        self.assertEqual(
            create_overdue_review_reminders(self.connection, 1, now=self.now + timedelta(hours=25)),
            1,
        )

    def test_get_notifications_throttles_maintenance_writes(self):
        notifications_route._last_reminder_run.clear()
        notifications_route._last_cleanup_run["at"] = None

        class OwnerUser(UserMixin):
            id = "1"
            user_id = 1
            approved_role = "OWNER"
            account_status = "ACTIVE"

        @contextmanager
        def connect_ctx():
            yield self.connection

        app = Flask(__name__)
        app.secret_key = "notif-throttle-test"
        login_manager = LoginManager(app)
        login_manager.user_loader(lambda _: OwnerUser())
        app.register_blueprint(notifications_route.notification_blueprint)
        client = app.test_client()
        with client.session_transaction() as session:
            session["_user_id"] = "1"
            session["_fresh"] = True

        with patch.object(notifications_route, "get_connection", connect_ctx), \
             patch.object(notifications_route, "create_overdue_review_reminders", return_value=0) as mock_remind:
            self.assertEqual(client.get("/api/notifications").status_code, 200)
            self.assertEqual(client.get("/api/notifications").status_code, 200)
            self.assertEqual(mock_remind.call_count, 1)


if __name__ == "__main__":
    unittest.main()
