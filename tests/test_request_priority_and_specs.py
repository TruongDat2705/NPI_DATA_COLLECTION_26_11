import base64
from contextlib import contextmanager
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from flask import Flask
from flask_login import LoginManager, UserMixin
from openpyxl import Workbook

from app.routes import (
    request_groups,
    requests as requests_route,
    submissions as submissions_route,
)
from src.activity import ensure_activity_schema
from src.request_engine import RequestEngine
from src.submission_engine import SubmissionEngine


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


class TestActor(UserMixin):
    account_status = "ACTIVE"

    def __init__(self, user_id, role, name, username):
        self.id = str(user_id)
        self.user_id = user_id
        self.approved_role = role
        self.display_name = name
        self.username = username


def _analysis_xlsx_bytes(values):
    wb = Workbook()
    ws = wb.active
    ws.title = "MEASUREMENT"
    ws.append(["CHANNEL", "TOP_SIDE_CHIPPING"])
    for idx, val in enumerate(values, start=1):
        ws.append([f"CH{(idx % 2) + 1}", val])
    cfg = wb.create_sheet("_AnalysisConfig")
    cfg.append(["SheetName", "ColumnName", "Axis", "Level", "DataCode", "DataType", "GroupBy", "TrendOrder"])
    cfg.append(["MEASUREMENT", "CHANNEL", "X", 1, "", "TEXT", "CHANNEL", 1])
    cfg.append(["MEASUREMENT", "TOP_SIDE_CHIPPING", "Y", "", "TOP_SIDE_CHIPPING", "NUMBER", "", 2])
    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


class PriorityAndSpecsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="npi-prio-specs-")
        self.db_path = Path(self.temp_dir.name) / "test.db"
        self.storage_dir = Path(self.temp_dir.name) / "submissions"
        ensure_activity_schema(self.db_path)

        conn = sqlite3.connect(self.db_path)
        try:
            conn.executemany(
                """
                INSERT INTO users (
                    user_id, username, email, password_hash, display_name,
                    requested_role, approved_role, account_status,
                    requested_at_utc, is_active
                ) VALUES (?, ?, ?, 'x', ?, ?, ?, 'ACTIVE', '2026-01-01T00:00:00Z', 1)
                """,
                [
                    (11, "owner1", "owner1@example.com", "Owner One", "OWNER", "OWNER"),
                    (12, "owner2", "owner2@example.com", "Owner Two", "OWNER", "OWNER"),
                    (21, "op1", "op1@example.com", "Operator One", "OPERATOR", "OPERATOR"),
                ],
            )
            conn.commit()
        finally:
            conn.close()

        self.users = {
            "11": TestActor(11, "OWNER", "Owner One", "owner1"),
            "12": TestActor(12, "OWNER", "Owner Two", "owner2"),
            "21": TestActor(21, "OPERATOR", "Operator One", "op1"),
        }
        self.db = ClosingDatabase(self.db_path)
        self.engine = RequestEngine(self.db)
        self.sub_engine = SubmissionEngine(self.db, self.storage_dir)

        self._orig_req_db = requests_route.database
        self._orig_req_engine = requests_route.request_engine
        self._orig_sub_db = submissions_route.database
        self._orig_sub_engine = submissions_route.submission_engine

        requests_route.database = self.db
        requests_route.request_engine = self.engine
        request_groups.database = self.db
        request_groups.request_engine = self.engine
        submissions_route.database = self.db
        submissions_route.submission_engine = self.sub_engine

        app = Flask(__name__)
        app.secret_key = "prio-spec-secret"
        login_manager = LoginManager(app)
        login_manager.user_loader(lambda uid: self.users.get(uid))
        app.register_blueprint(requests_route.request_blueprint)
        app.register_blueprint(submissions_route.submission_blueprint)
        self.client = app.test_client()

    def tearDown(self):
        requests_route.database = self._orig_req_db
        requests_route.request_engine = self._orig_req_engine
        request_groups.database = self._orig_req_db
        request_groups.request_engine = self._orig_req_engine
        submissions_route.database = self._orig_sub_db
        submissions_route.submission_engine = self._orig_sub_engine
        self.temp_dir.cleanup()

    def _login(self, user_id):
        with self.client.session_transaction() as sess:
            sess["_user_id"] = str(user_id)
            sess["_fresh"] = True

    def _create_request(self):
        self._login(11)
        resp = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "APM",
                "productCode": "APM16",
                "productName": "APM16",
                "groupName": "Test Lot",
                "build": "Qual",
                "priority": "Medium",
                "assignedOperatorUserIds": [21],
                "processes": [
                    {
                        "processCode": "WAFER_SAW_WASH",
                        "processName": "Wafer Saw Wash",
                        "requiresExcel": True,
                        "items": [
                            {
                                "DataCode": "TOP_SIDE_CHIPPING",
                                "DataName": "Top Side Chipping",
                                "DataType": "NUMBER",
                                "SampleSize": "30",
                                "LSL": "",
                                "Target": "10",
                                "USL": "25",
                                "StandardUnit": "um",
                            }
                        ],
                    }
                ],
            },
        )
        self.assertEqual(resp.status_code, 201, resp.get_json())
        data = resp.get_json()
        return data["groupId"], data["requestIds"][0]

    def test_owner_can_update_priority_and_idor_or_closed_are_blocked(self):
        group_id, request_id = self._create_request()

        # Operator forbidden
        self._login(21)
        op_resp = self.client.post(
            f"/api/request-groups/{group_id}/priority",
            json={"priority": "High"},
        )
        self.assertEqual(op_resp.status_code, 403)

        # Other Owner forbidden (IDOR)
        self._login(12)
        idor_resp = self.client.post(
            f"/api/request-groups/{group_id}/priority",
            json={"priority": "High"},
        )
        self.assertEqual(idor_resp.status_code, 403)

        # Invalid priority
        self._login(11)
        bad_resp = self.client.post(
            f"/api/request-groups/{group_id}/priority",
            json={"priority": "Urgent"},
        )
        self.assertEqual(bad_resp.status_code, 400)

        # Stale expectedPriority conflict
        conflict_resp = self.client.post(
            f"/api/request-groups/{group_id}/priority",
            json={"priority": "High", "expectedPriority": "Low"},
        )
        self.assertEqual(conflict_resp.status_code, 409)

        # Valid update
        ok_resp = self.client.post(
            f"/api/request-groups/{group_id}/priority",
            json={"priority": "High", "note": "Customer urgent", "expectedPriority": "Medium"},
        )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(ok_resp.get_json()["priority"], "High")

        detail = self.client.get(f"/api/request-groups/{group_id}").get_json()
        self.assertEqual(detail["priority"], "High")
        with self.db.connect() as conn:
            req_prio = conn.execute(
                "SELECT priority FROM requests WHERE request_id=?",
                (request_id,),
            ).fetchone()["priority"]
            self.assertEqual(req_prio, "High")

        # Cancel and verify closed request cannot update priority
        self.client.post(f"/api/request-groups/{group_id}/cancel", json={"note": "No longer needed"})
        closed_resp = self.client.post(
            f"/api/request-groups/{group_id}/priority",
            json={"priority": "Low"},
        )
        self.assertEqual(closed_resp.status_code, 409)

    def test_owner_can_edit_specs_even_in_pending_review_and_analysis_updates(self):
        group_id, request_id = self._create_request()

        # Upload & submit Excel with max value 20 (passes USL=25 initially)
        self._login(21)
        up = self.client.post(
            f"/api/requests/{request_id}/upload",
            data={"file": (BytesIO(_analysis_xlsx_bytes([12.0, 20.0])), "data.xlsx")},
            content_type="multipart/form-data",
        )
        self.assertEqual(up.status_code, 201, up.get_json())
        sub_id = up.get_json()["submissionId"]
        sub_resp = self.client.post(
            f"/api/request-groups/{group_id}/submit",
            json={"expectedSubmissionIds": {request_id: sub_id}},
        )
        self.assertEqual(sub_resp.status_code, 200, sub_resp.get_json())

        # Verify initially outOfSpec == 0 with USL=25
        self._login(11)
        ana1 = self.client.get(f"/api/submissions/{sub_id}/analysis").get_json()
        self.assertEqual(ana1["sheets"][0]["columns"][0]["usl"], 25.0)
        self.assertEqual(ana1["sheets"][0]["columns"][0]["outOfSpec"], 0)

        # Abuse checks while in PENDING_REVIEW
        self._login(21)
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/processes/{request_id}/specs",
                json={"items": [{"DataCode": "TOP_SIDE_CHIPPING", "USL": "18"}]},
            ).status_code,
            403,
        )
        self._login(12)
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/processes/{request_id}/specs",
                json={"items": [{"DataCode": "TOP_SIDE_CHIPPING", "USL": "18"}]},
            ).status_code,
            403,
        )

        # Invalid LSL > USL rejected
        self._login(11)
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/processes/{request_id}/specs",
                json={"items": [{"DataCode": "TOP_SIDE_CHIPPING", "LSL": "30", "USL": "15"}]},
            ).status_code,
            400,
        )
        # Non-finite NaN / Inf spec rejected
        for bad_val in ("nan", "inf", "-inf"):
            self.assertEqual(
                self.client.post(
                    f"/api/request-groups/{group_id}/processes/{request_id}/specs",
                    json={"items": [{"DataCode": "TOP_SIDE_CHIPPING", "USL": bad_val}]},
                ).status_code,
                400,
            )

        # Tighten spec USL=15 while PENDING_REVIEW
        edit_resp = self.client.post(
            f"/api/request-groups/{group_id}/processes/{request_id}/specs",
            json={
                "items": [{"DataCode": "TOP_SIDE_CHIPPING", "USL": "15", "Target": "8"}],
                "note": "Tightened customer spec",
            },
        )
        self.assertEqual(edit_resp.status_code, 200, edit_resp.get_json())

        # Both items_json and analysis reflect USL=15 & outOfSpec=1 immediately
        detail = self.client.get(f"/api/request-groups/{group_id}").get_json()
        self.assertEqual(detail["processes"][0]["items"][0]["USL"], "15")
        ana2 = self.client.get(f"/api/submissions/{sub_id}/analysis").get_json()
        self.assertEqual(ana2["sheets"][0]["columns"][0]["usl"], 15.0)
        self.assertEqual(ana2["sheets"][0]["columns"][0]["outOfSpec"], 1)

        # Approve request, then verify spec edit is blocked (409)
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/review",
                json={"decision": "APPROVED", "note": "OK"},
            ).status_code,
            200,
        )
        closed_edit = self.client.post(
            f"/api/request-groups/{group_id}/processes/{request_id}/specs",
            json={"items": [{"DataCode": "TOP_SIDE_CHIPPING", "USL": "30"}]},
        )
        self.assertEqual(closed_edit.status_code, 409)

    def test_owner_can_toggle_excel_required_after_assignment_with_guards(self):
        self._login(11)
        create_resp = self.client.post(
            "/api/request-groups",
            json={
                "packageCode": "APM",
                "productCode": "APM16",
                "build": "Qual",
                "priority": "Medium",
                "assignedOperatorUserIds": [21],
                "processes": [
                    {
                        "processCode": "WAFER_SAW_WASH",
                        "processName": "Wafer Saw Wash",
                        "requiresExcel": True,
                        "items": [{"DataCode": "TOP_SIDE_CHIPPING", "DataName": "Top", "USL": "25"}],
                    }
                ],
            },
        )
        self.assertEqual(create_resp.status_code, 201, create_resp.get_json())
        group_id = create_resp.get_json()["groupId"]
        request_id = create_resp.get_json()["requestIds"][0]

        # Other owner and Operator forbidden (403)
        self._login(12)
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/processes/{request_id}/excel-required",
                json={"requiresExcel": False},
            ).status_code,
            403,
        )
        self._login(21)
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/processes/{request_id}/excel-required",
                json={"requiresExcel": False},
            ).status_code,
            403,
        )

        # Invalid non-bool requiresExcel rejected (400)
        self._login(11)
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/processes/{request_id}/excel-required",
                json={"requiresExcel": "false"},
            ).status_code,
            400,
        )

        # Transition to ASSIGNED and verify Owner can still toggle True -> False and False -> True
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("UPDATE requests SET status='ASSIGNED' WHERE request_id=?", (request_id,))
            conn.execute("UPDATE request_groups SET status='ASSIGNED' WHERE group_id=?", (group_id,))
            conn.commit()
        finally:
            conn.close()

        off_resp = self.client.post(
            f"/api/request-groups/{group_id}/processes/{request_id}/excel-required",
            json={"requiresExcel": False},
        )
        self.assertEqual(off_resp.status_code, 200, off_resp.get_json())
        self.assertFalse(off_resp.get_json()["requiresExcel"])
        detail_off = self.client.get(f"/api/request-groups/{group_id}").get_json()
        self.assertEqual(detail_off["processes"][0]["requires_excel"], 0)
        self.assertTrue(
            any("Excel file requirement updated: Required → Not required" in (ev.get("note") or "")
                for ev in detail_off["timeline"])
        )

        # Duplicate no-op rejected (409)
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/processes/{request_id}/excel-required",
                json={"requiresExcel": False},
            ).status_code,
            409,
        )

        # Toggle back False -> True succeeds while ASSIGNED
        on_resp = self.client.post(
            f"/api/request-groups/{group_id}/processes/{request_id}/excel-required",
            json={"requiresExcel": True},
        )
        self.assertEqual(on_resp.status_code, 200, on_resp.get_json())
        self.assertTrue(on_resp.get_json()["requiresExcel"])

        # Cannot force requiresExcel=True on PENDING_REVIEW process that has no submitted workbook
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute(
                "UPDATE request_group_processes SET requires_excel=0 WHERE group_id=? AND request_id=?",
                (group_id, request_id),
            )
            conn.execute("UPDATE requests SET status='PENDING_REVIEW' WHERE request_id=?", (request_id,))
            conn.execute("UPDATE request_groups SET status='PENDING_REVIEW' WHERE group_id=?", (group_id,))
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/processes/{request_id}/excel-required",
                json={"requiresExcel": True},
            ).status_code,
            409,
        )

        # Closed APPROVED request rejects edits (409)
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("UPDATE requests SET status='APPROVED' WHERE request_id=?", (request_id,))
            conn.execute("UPDATE request_groups SET status='APPROVED' WHERE group_id=?", (group_id,))
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(
            self.client.post(
                f"/api/request-groups/{group_id}/processes/{request_id}/excel-required",
                json={"requiresExcel": False},
            ).status_code,
            409,
        )


if __name__ == "__main__":
    unittest.main()
