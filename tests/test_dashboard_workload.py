from contextlib import contextmanager
from pathlib import Path
import sqlite3
import tempfile
import unittest

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes import dashboard


class DashboardUser(UserMixin):
    account_status = "ACTIVE"

    def __init__(self, user_id, role):
        self.id = str(user_id)
        self.user_id = user_id
        self.approved_role = role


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


class DashboardWorkloadTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(
            prefix="npi-dashboard-workload-"
        )
        database_path = Path(self.temporary.name) / "dashboard.db"
        connection = sqlite3.connect(database_path)
        connection.executescript(
            """
            CREATE TABLE requests (
                request_id TEXT PRIMARY KEY,
                request_group_id TEXT,
                product_code TEXT,
                product_name TEXT,
                process_name TEXT,
                lot_id TEXT,
                due_date TEXT,
                created_by_user_id INTEGER,
                assigned_operator_user_id INTEGER,
                assigned_operator_name TEXT,
                status TEXT,
                priority TEXT
            );
            CREATE TABLE request_groups (
                group_id TEXT PRIMARY KEY,
                product_code TEXT,
                product_name TEXT,
                group_name TEXT,
                lot_id TEXT,
                due_date TEXT,
                created_by_user_id INTEGER,
                status TEXT,
                priority TEXT
            );
            CREATE TABLE request_group_operators (
                group_id TEXT,
                operator_user_id INTEGER
            );
            CREATE TABLE request_group_processes (
                group_id TEXT,
                request_id TEXT
            );
            INSERT INTO requests VALUES
                ('REQ-1', NULL, 'P-1', 'Product', 'Assembly', 'LOT-1', '2026-12-01', 1, 2, 'Operator Two', 'PENDING_REQUEST', 'Urgent'),
                ('REQ-2', NULL, 'P-1', 'Product', 'Inspection', 'LOT-2', '2026-12-02', 1, 2, 'Operator Two', 'REJECTED', 'Low'),
                ('REQ-3', NULL, 'P-2', 'Other Product', 'Assembly', 'LOT-3', '2026-12-03', 1, 2, 'Operator Two', 'APPROVED', 'Urgent'),
                ('REQ-OTHER', NULL, 'P-1', 'Product', 'Testing', 'LOT-4', '2026-12-04', 9, 9, 'Operator Nine', 'REJECTED', 'High'),
                ('REQ-REVIEW', NULL, 'P-1', 'Product', 'Review', 'LOT-5', '2026-11-18', 1, 9, 'Operator Nine', 'PENDING_REVIEW', NULL),
                ('REQ-GROUP-1', 'GRP-1', 'P-1', 'Product', 'Saw', 'LOT-1', '2026-12-05', 1, 2, 'Operator Two', 'PENDING_REVIEW', 'High'),
                ('REQ-GROUP-2', 'GRP-1', 'P-1', 'Product', 'Wash', 'LOT-1', '2026-12-05', 1, 2, 'Operator Two', 'PENDING_REVIEW', 'High');
            INSERT INTO request_groups VALUES
                ('GRP-1', 'P-1', 'Product', 'Combined Wash', 'LOT-1', '2026-12-05', 1, 'PENDING_REVIEW', 'High');
            INSERT INTO request_group_operators VALUES ('GRP-1', 2);
            INSERT INTO request_group_processes VALUES ('GRP-1', 'REQ-GROUP-1');
            INSERT INTO request_group_processes VALUES ('GRP-1', 'REQ-GROUP-2');
            """
        )
        connection.commit()
        connection.close()

        self.previous_database = dashboard.database
        dashboard.database = ClosingDatabase(database_path)
        self.users = {
            "1": DashboardUser(1, "OWNER"),
            "2": DashboardUser(2, "OPERATOR"),
        }
        app = Flask(__name__)
        app.secret_key = "dashboard-workload-test"
        login_manager = LoginManager(app)
        login_manager.user_loader(lambda user_id: self.users.get(user_id))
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

    def test_owner_dashboard_aggregates_priority_across_statuses_and_products(self):
        response = self.request_as(1, "/api/owner/dashboard")

        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        # Owner workload lists per-process open requests (PENDING_REQUEST, ASSIGNED, PENDING_REVIEW, REJECTED)
        self.assertEqual(result["priorityCounts"], {
            "High": 2,
            "Low": 1,
        })
        self.assertNotIn("Urgent", result["requestsByPriority"])
        self.assertEqual(
            [item["groupId"] for item in result["requestsByPriority"]["Low"]],
            ["REQ-2"],
        )
        self.assertEqual(
            [item["groupId"] for item in result["requestsByPriority"]["High"]],
            ["GRP-1", "GRP-1"],
        )
        self.assertEqual(
            [item["processName"] for item in result["requestsByPriority"]["High"]],
            ["Saw", "Wash"],
        )
        self.assertEqual(
            result["requestsByPriority"]["High"][0]["requestName"],
            "Combined Wash",
        )
        self.assertEqual(
            result["requestsByPriority"]["High"][0]["completedDate"],
            "2026-12-05",
        )
        self.assertEqual(
            [item["request_id"] for item in result["actionItems"]["items"]],
            ["REQ-REVIEW", "REQ-GROUP-1", "REQ-GROUP-2"],
        )
        self.assertEqual(result["actionItems"]["total"], 3)

    def test_owner_action_queue_returns_all_requests_for_scrollable_list(self):
        with dashboard.database.connect() as connection:
            connection.executemany(
                """
                INSERT INTO requests
                    (request_id, process_name, product_code, product_name,
                     lot_id, due_date, created_by_user_id, status, priority)
                VALUES (?, 'Review', 'P-1', 'Product', 'LOT', '2026-12-01',
                        1, 'PENDING_REVIEW', 'High')
                """,
                [(f"REQ-EXTRA-{index}",) for index in range(25)],
            )
            connection.commit()

        response = self.request_as(1, "/api/owner/dashboard")

        self.assertEqual(response.status_code, 200)
        action_items = response.get_json()["actionItems"]
        self.assertEqual(action_items["total"], 28)
        self.assertEqual(len(action_items["items"]), 28)

    def test_action_queue_lists_combined_processes_with_request_name(self):
        with dashboard.database.connect() as connection:
            connection.execute(
                """
                INSERT INTO requests
                    (request_id, request_group_id, product_code, product_name,
                     process_name, lot_id, due_date, created_by_user_id,
                     status, priority)
                VALUES
                    ('REQ-G2-1', 'GRP-2', 'P-2', 'Grouped Product',
                     'Process One', 'LOT-G', '2026-12-10', 1,
                     'PENDING_REVIEW', 'High'),
                    ('REQ-G2-2', 'GRP-2', 'P-2', 'Grouped Product',
                     'Process Two', 'LOT-G', '2026-12-10', 1,
                     'PENDING_REVIEW', 'High')
                """
            )
            connection.execute(
                """
                INSERT INTO request_groups
                    (group_id, product_code, product_name, group_name,
                     lot_id, due_date, created_by_user_id, status, priority)
                VALUES ('GRP-2', 'P-2', 'Grouped Product', 'Grouped Request',
                        'LOT-G', '2026-12-10', 1, 'PENDING_REVIEW', 'High')
                """
            )
            connection.commit()

        response = self.request_as(1, "/api/owner/dashboard")

        self.assertEqual(response.status_code, 200)
        action_items = response.get_json()["actionItems"]
        grouped = [item for item in action_items["items"] if item["group_id"] == "GRP-2"]
        self.assertEqual(len(grouped), 2)
        self.assertEqual({item["process_name"] for item in grouped}, {"Process One", "Process Two"})
        self.assertTrue(all(item["request_name"] == "Grouped Request" for item in grouped))

    def test_operator_dashboard_aggregates_priority_across_statuses_and_products(self):
        response = self.request_as(2, "/api/operator/dashboard")

        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        # Operator workload excludes PENDING_REVIEW, APPROVED, and CANCELLED, and allows unrestricted Operator view
        self.assertEqual(result["priorityCounts"], {
            "High": 1,
            "Low": 1,
        })
        self.assertNotIn("Urgent", result["requestsByPriority"])
        self.assertEqual(
            [item["groupId"] for item in result["requestsByPriority"]["Low"]],
            ["REQ-2"],
        )
        self.assertEqual(
            {item["request_id"] for item in result["actionItems"]["items"]},
            {"REQ-1", "REQ-2"},
        )
        self.assertEqual(result["actionItems"]["total"], 2)

    def test_partially_submitted_group_remains_in_operator_action_queue(self):
        with dashboard.database.connect() as connection:
            connection.execute(
                """
                INSERT INTO request_groups
                    (group_id, product_code, product_name, group_name,
                     lot_id, due_date, created_by_user_id, status, priority)
                VALUES ('GRP-PARTIAL', 'P-1', 'Product', 'Partial Group',
                        'LOT-P', '2026-12-09', 1, 'PENDING_REVIEW', 'High')
                """
            )
            connection.execute(
                "INSERT INTO request_group_operators VALUES ('GRP-PARTIAL', 2)"
            )
            connection.execute(
                """
                INSERT INTO requests
                    (request_id, request_group_id, product_code, product_name,
                     process_name, lot_id, due_date, created_by_user_id,
                     status, priority)
                VALUES
                    ('REQ-PARTIAL-1', 'GRP-PARTIAL', 'P-1', 'Product',
                     'P1', 'LOT-P', '2026-12-09', 1, 'PENDING_REVIEW', 'High'),
                    ('REQ-PARTIAL-2', 'GRP-PARTIAL', 'P-1', 'Product',
                     'P2', 'LOT-P', '2026-12-09', 1, 'PENDING_REQUEST', 'High')
                """
            )
            connection.commit()

        owner_items = self.request_as(1, "/api/owner/dashboard").get_json()["actionItems"]["items"]
        operator_items = self.request_as(2, "/api/operator/dashboard").get_json()["actionItems"]["items"]
        self.assertIn("GRP-PARTIAL", [item["group_id"] for item in owner_items])
        self.assertIn("GRP-PARTIAL", [item["group_id"] for item in operator_items])

        with dashboard.database.connect() as connection:
            connection.execute("UPDATE request_groups SET status='PENDING_REQUEST' WHERE group_id='GRP-PARTIAL'")
            connection.commit()
        owner_items = self.request_as(1, "/api/owner/dashboard").get_json()["actionItems"]["items"]
        operator_items = self.request_as(2, "/api/operator/dashboard").get_json()["actionItems"]["items"]
        self.assertNotIn("GRP-PARTIAL", [item["group_id"] for item in owner_items])
        self.assertIn("GRP-PARTIAL", [item["group_id"] for item in operator_items])

    def test_workload_excludes_finished_and_other_role_requests(self):
        with dashboard.database.connect() as connection:
            connection.executemany(
                """
                INSERT INTO request_groups
                    (group_id, product_code, product_name, group_name,
                     lot_id, due_date, created_by_user_id, status, priority)
                VALUES (?, 'P-1', 'Product', ?, 'LOT-W', '2026-12-12', 1, ?, ?)
                """,
                [
                    ("GRP-OPEN", "Open For Op", "PENDING_REQUEST", "Medium"),
                    ("GRP-ASSIGNED", "Assigned For Op", "ASSIGNED", "High"),
                    ("GRP-APPROVED", "Done Approved", "APPROVED", "High"),
                    ("GRP-CANCELLED", "Done Cancelled", "CANCELLED", "Medium"),
                ],
            )
            connection.executemany(
                "INSERT INTO request_group_operators VALUES (?, 2)",
                [("GRP-OPEN",), ("GRP-ASSIGNED",), ("GRP-APPROVED",), ("GRP-CANCELLED",)],
            )
            connection.executemany(
                """
                INSERT INTO requests
                    (request_id, request_group_id, product_code, product_name,
                     process_name, lot_id, due_date, created_by_user_id,
                     assigned_operator_user_id, status, priority)
                VALUES (?, ?, 'P-1', 'Product', ?, 'LOT-S', '2026-12-13', 1, 2, ?, ?)
                """,
                [
                    ("REQ-G-OPEN", "GRP-OPEN", "Open Proc", "PENDING_REQUEST", "Medium"),
                    ("REQ-G-ASSIGNED", "GRP-ASSIGNED", "Assigned Proc", "ASSIGNED", "High"),
                    ("REQ-G-APPROVED", "GRP-APPROVED", "Done Proc", "APPROVED", "High"),
                    ("REQ-G-CANCELLED", "GRP-CANCELLED", "Cancel Proc", "CANCELLED", "Medium"),
                    ("REQ-APPROVED", None, "Solo Approved", "APPROVED", "Medium"),
                    ("REQ-CANCELLED", None, "Solo Cancelled", "CANCELLED", "High"),
                ],
            )
            connection.commit()

        owner_res = self.request_as(1, "/api/owner/dashboard").get_json()
        self.assertEqual(owner_res["priorityCounts"], {"High": 3, "Low": 1, "Medium": 1})
        self.assertEqual(
            [item["groupId"] for item in owner_res["requestsByPriority"]["High"]],
            ["GRP-ASSIGNED", "GRP-1", "GRP-1"],
        )
        self.assertEqual(
            [item["groupId"] for item in owner_res["requestsByPriority"]["Medium"]],
            ["GRP-OPEN"],
        )
        self.assertEqual(
            [item["groupId"] for item in owner_res["requestsByPriority"]["Low"]],
            ["REQ-2"],
        )

        op_res = self.request_as(2, "/api/operator/dashboard").get_json()
        self.assertEqual(op_res["priorityCounts"], {"High": 2, "Low": 1, "Medium": 1})
        self.assertEqual(
            [item["groupId"] for item in op_res["requestsByPriority"]["High"]],
            ["GRP-ASSIGNED", "REQ-OTHER"],
        )
        self.assertEqual(
            [item["groupId"] for item in op_res["requestsByPriority"]["Medium"]],
            ["GRP-OPEN"],
        )
        self.assertEqual(
            [item["groupId"] for item in op_res["requestsByPriority"]["Low"]],
            ["REQ-2"],
        )


if __name__ == "__main__":
    unittest.main()
