from contextlib import contextmanager
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes import (
    dashboard as dashboard_route,
    request_groups,
    request_records,
    requests as requests_route,
    submissions as submissions_route,
)
from src.activity import ensure_activity_schema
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


class PerProcessOperatorPriorityDashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="npi-proc-op-prio-")
        self.root = Path(self.tmp.name)
        self.db = _ClosingDatabase(self.root / "npi.db")
        ensure_activity_schema(self.db.database_path)
        with self.db.connect() as conn:
            for uid, uname, name, role in (
                (2, "owner1", "Owner One", "OWNER"),
                (3, "owner2", "Owner Two", "OWNER"),
                (4, "op1", "Operator One", "OPERATOR"),
                (5, "op2", "Operator Two", "OPERATOR"),
                (6, "op3", "Operator Three", "OPERATOR"),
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
            "5": _Actor(5, "OPERATOR", "Operator Two", "op2"),
            "6": _Actor(6, "OPERATOR", "Operator Three", "op3"),
        }
        self.app = Flask(__name__)
        self.app.secret_key = "proc-op-prio-test"
        LoginManager(self.app).user_loader(lambda uid: self.actors.get(uid))
        self.app.register_blueprint(requests_route.request_blueprint)
        self.app.register_blueprint(dashboard_route.dashboard_blueprint)
        self.app.register_blueprint(submissions_route.submission_blueprint)

        self.patches = [
            patch.object(requests_route, "database", self.db),
            patch.object(requests_route, "request_engine", self.req_engine),
            patch.object(request_groups, "database", self.db),
            patch.object(request_groups, "request_engine", self.req_engine),
            patch.object(request_records, "database", self.db),
            patch.object(submissions_route, "database", self.db),
            patch.object(dashboard_route, "database", self.db),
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

    def test_per_process_operators_priority_open_view_and_dashboard(self):
        owner = self._client_as(2)
        other_owner = self._client_as(3)
        op1 = self._client_as(4)
        op3 = self._client_as(6)

        created = owner.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG-1",
                "productCode": "PRD-1",
                "productName": "Product Alpha",
                "groupName": "Lot Alpha",
                "build": "Qual",
                "processes": [
                    {
                        "processCode": "SAW",
                        "processName": "Wafer Saw",
                        "requiresExcel": False,
                        "priority": "High",
                        "assignedOperatorUserIds": [4],
                        "dueDate": "2026-12-12",
                        "items": [],
                    },
                    {
                        "processCode": "AOI",
                        "processName": "AOI Post Saw",
                        "requiresExcel": False,
                        "priority": "Low",
                        "assignedOperatorUserIds": [5],
                        "dueDate": "2026-12-18",
                        "items": [],
                    },
                ],
            },
        )
        self.assertEqual(created.status_code, 201, created.get_json())
        group_id = created.get_json()["groupId"]

        # Unassigned Operator Three can view both the list and full group details (unrestricted view)
        list_resp = op3.get("/api/request-groups")
        self.assertEqual(list_resp.status_code, 200)
        self.assertTrue(any(row["group_id"] == group_id for row in list_resp.get_json()))

        detail_resp = op3.get(f"/api/request-groups/{group_id}")
        self.assertEqual(detail_resp.status_code, 200)
        detail = detail_resp.get_json()
        self.assertEqual(detail["priority"], "High")
        self.assertEqual([p["priority"] for p in detail["processes"]], ["High", "Low"])
        self.assertEqual([p["assigned_operators"] for p in detail["processes"]], ["Operator One", "Operator Two"])
        self.assertEqual([p["assigned_operator_user_ids"] for p in detail["processes"]], [[4], [5]])
        listed_group = next(
            row for row in list_resp.get_json() if row["group_id"] == group_id
        )
        self.assertEqual(
            [p["assigned_operator_user_ids"] for p in listed_group["processes"]],
            [[4], [5]],
        )

        saw_id = detail["processes"][0]["request_id"]
        aoi_id = detail["processes"][1]["request_id"]

        # Dashboard returns per-process rows including containing Request name
        op_dash = op3.get("/api/operator/dashboard").get_json()
        high_items = op_dash["requestsByPriority"].get("High", [])
        low_items = op_dash["requestsByPriority"].get("Low", [])
        self.assertEqual(len(high_items), 1)
        self.assertEqual(high_items[0]["processName"], "Wafer Saw")
        self.assertEqual(high_items[0]["requestName"], "Lot Alpha")
        self.assertEqual(high_items[0]["assignedOperator"], "Operator One")
        self.assertEqual(len(low_items), 1)
        self.assertEqual(low_items[0]["processName"], "AOI Post Saw")
        self.assertEqual(low_items[0]["requestName"], "Lot Alpha")
        self.assertEqual(op_dash["actionItems"], {"total": 0, "items": []})
        assigned_items = op1.get("/api/operator/dashboard").get_json()["actionItems"]
        self.assertEqual(assigned_items["total"], 1)
        self.assertEqual(
            [(i["process_name"], i["request_name"]) for i in assigned_items["items"]],
            [("Wafer Saw", "Lot Alpha")],
        )
        self.assertEqual(
            [process["request_id"] for process in op1.get(f"/api/request-groups/{group_id}").get_json()["processes"]],
            [saw_id, aoi_id],
        )

        # RBAC/IDOR checks on per-process Priority & Operators routes
        self.assertEqual(
            op1.post(f"/api/request-groups/{group_id}/processes/{saw_id}/priority", json={"priority": "Low"}).status_code,
            403,
        )
        self.assertEqual(
            other_owner.post(f"/api/request-groups/{group_id}/processes/{saw_id}/operators", json={"assignedOperatorUserIds": [4]}).status_code,
            403,
        )

        # Owner updates AOI priority to Medium and reassigns to Operator Three
        p_upd = owner.post(
            f"/api/request-groups/{group_id}/processes/{aoi_id}/priority",
            json={"priority": "Medium", "note": "Customer urgent"},
        )
        self.assertEqual(p_upd.status_code, 200, p_upd.get_json())
        self.assertEqual(p_upd.get_json()["priority"], "Medium")

        o_upd = owner.post(
            f"/api/request-groups/{group_id}/processes/{aoi_id}/operators",
            json={"assignedOperatorUserIds": [4, 6]},
        )
        self.assertEqual(o_upd.status_code, 200, o_upd.get_json())
        self.assertEqual(o_upd.get_json()["assignedOperatorUserIds"], [4, 6])
        self.assertEqual(o_upd.get_json()["assignedOperators"], "Operator One, Operator Three")

        after = owner.get(f"/api/request-groups/{group_id}").get_json()
        self.assertEqual(after["processes"][1]["priority"], "Medium")
        self.assertEqual(after["processes"][1]["assigned_operators"], "Operator One, Operator Three")
        self.assertEqual(after["processes"][1]["assigned_operator_user_ids"], [4, 6])
        secondary_items = op3.get("/api/operator/dashboard").get_json()["actionItems"]
        self.assertEqual(secondary_items["total"], 1)
        self.assertEqual(secondary_items["items"][0]["request_id"], aoi_id)

        # Cannot modify APPROVED process
        with self.db.connect() as conn:
            conn.execute("UPDATE requests SET status='APPROVED' WHERE request_id=?", (saw_id,))
        self.assertEqual(
            owner.post(f"/api/request-groups/{group_id}/processes/{saw_id}/priority", json={"priority": "Low"}).status_code,
            409,
        )
        self.assertEqual(
            owner.post(f"/api/request-groups/{group_id}/processes/{saw_id}/operators", json={"assignedOperatorUserIds": [5]}).status_code,
            409,
        )

    def test_operator_tabs_and_counts_follow_assigned_process_submission(self):
        owner = self._client_as(2)
        op1 = self._client_as(4)
        op2 = self._client_as(5)
        op3 = self._client_as(6)

        # Scenario A: 2-process group split across Op 1 and Op 2
        res_a = owner.post(
            "/api/request-groups",
            json={
                "packageCode": "APM",
                "productCode": "APM16",
                "productName": "APM16",
                "groupName": "Split Operator Run",
                "lotId": "LOT-SPLIT-1",
                "build": "Qual",
                "priority": "High",
                "assignedOperatorUserIds": [4, 5],
                "processes": [
                    {
                        "processCode": "WAFER_SAW",
                        "processName": "Wafer Saw",
                        "requiresExcel": False,
                        "priority": "High",
                        "assignedOperatorUserIds": [4],
                        "items": [{"DataCode": "KERF", "DataName": "Kerf"}],
                    },
                    {
                        "processCode": "AOI_POST_SAW",
                        "processName": "AOI Post Saw",
                        "requiresExcel": False,
                        "priority": "Low",
                        "assignedOperatorUserIds": [5],
                        "items": [{"DataCode": "DEFECT", "DataName": "Defect"}],
                    },
                ],
            },
        )
        self.assertEqual(res_a.status_code, 201, res_a.get_json())
        grp_a = res_a.get_json()["groupId"]
        saw_id, _ = res_a.get_json()["requestIds"]

        # Scenario B: 2-process group both assigned to Op 3
        res_b = owner.post(
            "/api/request-groups",
            json={
                "packageCode": "APM",
                "productCode": "APM16",
                "productName": "APM16",
                "groupName": "Single Operator Multi Process",
                "lotId": "LOT-MULTI-1",
                "build": "Qual",
                "priority": "Medium",
                "assignedOperatorUserIds": [6],
                "processes": [
                    {
                        "processCode": "PROC_1",
                        "processName": "Process 1",
                        "requiresExcel": False,
                        "assignedOperatorUserIds": [6],
                        "items": [{"DataCode": "D1", "DataName": "Data 1"}],
                    },
                    {
                        "processCode": "PROC_2",
                        "processName": "Process 2",
                        "requiresExcel": False,
                        "assignedOperatorUserIds": [6],
                        "items": [{"DataCode": "D2", "DataName": "Data 2"}],
                    },
                ],
            },
        )
        self.assertEqual(res_b.status_code, 201, res_b.get_json())
        grp_b = res_b.get_json()["groupId"]
        p1_id, p2_id = res_b.get_json()["requestIds"]

        # Before submit: Op 1 & Op 2 see grp_a in PENDING_REQUEST only
        self.assertEqual([g["group_id"] for g in op1.get("/api/request-groups?status=PENDING_REQUEST").get_json()], [grp_a])
        self.assertEqual(op1.get("/api/request-groups?status=PENDING_REVIEW").get_json(), [])
        self.assertEqual(op1.get("/api/request-counts").get_json()["counts"].get("PENDING_REQUEST"), 1)
        self.assertIsNone(op1.get("/api/request-counts").get_json()["counts"].get("PENDING_REVIEW"))

        # Op 1 submits Wafer Saw -> grp_a leaves Op 1's New Assignments and moves to Submitted to Owner
        sub_op1 = op1.post(f"/api/request-groups/{grp_a}/processes/{saw_id}/submit", json={})
        self.assertEqual(sub_op1.status_code, 200, sub_op1.get_json())
        self.assertEqual(op1.get("/api/request-groups?status=PENDING_REQUEST").get_json(), [])
        self.assertEqual([g["group_id"] for g in op1.get("/api/request-groups?status=PENDING_REVIEW").get_json()], [grp_a])
        counts_op1 = op1.get("/api/request-counts").get_json()["counts"]
        self.assertIsNone(counts_op1.get("PENDING_REQUEST"))
        self.assertEqual(counts_op1.get("PENDING_REVIEW"), 1)

        # Op 2 still sees grp_a in New Assignments (not Submitted to Owner)
        self.assertEqual([g["group_id"] for g in op2.get("/api/request-groups?status=PENDING_REQUEST").get_json()], [grp_a])
        self.assertEqual(op2.get("/api/request-groups?status=PENDING_REVIEW").get_json(), [])
        counts_op2 = op2.get("/api/request-counts").get_json()["counts"]
        self.assertEqual(counts_op2.get("PENDING_REQUEST"), 1)
        self.assertIsNone(counts_op2.get("PENDING_REVIEW"))

        # Op 3 submits 1 of 2 -> grp_b stays in New Assignments and does NOT move to Submitted to Owner yet
        self.assertEqual(op3.post(f"/api/request-groups/{grp_b}/processes/{p1_id}/submit", json={}).status_code, 200)
        self.assertEqual([g["group_id"] for g in op3.get("/api/request-groups?status=PENDING_REQUEST").get_json()], [grp_b])
        self.assertEqual(op3.get("/api/request-groups?status=PENDING_REVIEW").get_json(), [])
        counts_op3_mid = op3.get("/api/request-counts").get_json()["counts"]
        self.assertEqual(counts_op3_mid.get("PENDING_REQUEST"), 1)
        self.assertIsNone(counts_op3_mid.get("PENDING_REVIEW"))

        # Clicking Submitted to Owner while Op 3 still has P2 open must NOT mark P1 read early
        self.assertEqual(op3.post("/api/request-tabs/PENDING_REVIEW/read").status_code, 200)
        # Nor should Op 1 marking PENDING_REVIEW mark Op 2's process read if reassigned later
        self.assertEqual(op1.post("/api/request-tabs/PENDING_REVIEW/read").status_code, 200)

        # Op 3 submits 2 of 2 -> grp_b leaves New Assignments and moves to Submitted to Owner with badge 1
        self.assertEqual(op3.post(f"/api/request-groups/{grp_b}/processes/{p2_id}/submit", json={}).status_code, 200)
        self.assertEqual(op3.get("/api/request-groups?status=PENDING_REQUEST").get_json(), [])
        self.assertEqual([g["group_id"] for g in op3.get("/api/request-groups?status=PENDING_REVIEW").get_json()], [grp_b])
        counts_op3_done = op3.get("/api/request-counts").get_json()["counts"]
        self.assertIsNone(counts_op3_done.get("PENDING_REQUEST"))
        self.assertEqual(counts_op3_done.get("PENDING_REVIEW"), 1)


if __name__ == "__main__":
    unittest.main()
