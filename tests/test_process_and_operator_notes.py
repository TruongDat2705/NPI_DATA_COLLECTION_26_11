from contextlib import contextmanager
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask
from flask_login import LoginManager, UserMixin
from openpyxl import Workbook

from app.routes import (
    request_groups,
    requests as requests_route,
    submissions as submissions_route,
)
from src.activity import create_process_due_date_reminders, ensure_activity_schema
from src.request_engine import RequestEngine
from src.submission_engine import SubmissionEngine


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


def _xlsx_bytes():
    wb = Workbook()
    ws = wb.active
    ws.append(["WAFER_ID", "VALUE"])
    ws.append(["W1", 12.5])
    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


class ProcessAndOperatorNotesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="npi-notes-")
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

        self.sub_dir = self.root / "submissions"
        self.req_engine = RequestEngine(self.db)
        self.sub_engine = SubmissionEngine(self.db, self.sub_dir)
        self.actors = {
            "2": _Actor(2, "OWNER", "Owner One", "owner1"),
            "3": _Actor(3, "OWNER", "Owner Two", "owner2"),
            "4": _Actor(4, "OPERATOR", "Operator One", "op1"),
            "5": _Actor(5, "OPERATOR", "Operator Two", "op2"),
            "6": _Actor(6, "OPERATOR", "Operator Three", "op3"),
        }
        self.app = Flask(__name__)
        self.app.secret_key = "notes-test"
        LoginManager(self.app).user_loader(lambda uid: self.actors.get(uid))
        self.app.register_blueprint(requests_route.request_blueprint)
        self.app.register_blueprint(submissions_route.submission_blueprint)

        self.patches = [
            patch.object(requests_route, "database", self.db),
            patch.object(requests_route, "request_engine", self.req_engine),
            patch.object(request_groups, "database", self.db),
            patch.object(request_groups, "request_engine", self.req_engine),
            patch.object(submissions_route, "database", self.db),
            patch.object(submissions_route, "submission_engine", self.sub_engine),
            patch.object(submissions_route, "STORAGE_PATH", self.sub_dir),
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

    def test_per_process_note_create_edit_and_operator_submit_note_on_group(self):
        owner = self._client_as(2)
        other_owner = self._client_as(3)
        operator = self._client_as(4)

        # Reject processNote exceeding 1000 characters
        r_long = owner.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG-1",
                "productCode": "PRD-1",
                "productName": "Product One",
                "build": "Qual",
                "priority": "High",
                "assignedOperatorUserIds": [4],
                "processes": [{
                    "processCode": "SAW",
                    "processName": "Saw",
                    "requiresExcel": True,
                    "processNote": "x" * 1001,
                    "items": [{"DataCode": "D1", "DataName": "Data 1"}],
                }],
            },
        )
        self.assertEqual(r_long.status_code, 400)

        # Create request with per-process notes
        r_create = owner.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG-1",
                "productCode": "PRD-1",
                "productName": "Product One",
                "groupName": "Notes Flow",
                "build": "Qual",
                "priority": "High",
                "assignedOperatorUserIds": [4],
                "note": "Overall request instruction",
                "processes": [
                    {
                        "processCode": "SAW",
                        "processName": "Saw",
                        "requiresExcel": True,
                        "processNote": "Measure 5 wafers edge-to-edge",
                        "items": [{"DataCode": "D1", "DataName": "Data 1"}],
                    },
                    {
                        "processCode": "AOI",
                        "processName": "AOI",
                        "requiresExcel": False,
                        "processNote": "",
                        "items": [],
                    },
                ],
            },
        )
        self.assertEqual(r_create.status_code, 201)
        group_id = r_create.get_json()["groupId"]

        detail = operator.get(f"/api/request-groups/{group_id}").get_json()
        self.assertEqual(detail["processes"][0]["process_note"], "Measure 5 wafers edge-to-edge")
        self.assertEqual(detail["processes"][1]["process_note"], "")
        saw_req_id = detail["processes"][0]["request_id"]
        aoi_req_id = detail["processes"][1]["request_id"]

        # Abuse checks on process note update
        self.assertEqual(
            other_owner.post(
                f"/api/request-groups/{group_id}/processes/{saw_req_id}/note",
                json={"note": "Tamper"},
            ).status_code,
            403,
        )
        self.assertEqual(
            operator.post(
                f"/api/request-groups/{group_id}/processes/{saw_req_id}/note",
                json={"note": "Operator edit"},
            ).status_code,
            403,
        )
        self.assertEqual(
            owner.post(
                f"/api/request-groups/{group_id}/processes/{saw_req_id}/note",
                json={"note": "y" * 1001},
            ).status_code,
            400,
        )

        # Owner edits existing process note and adds one to second process
        r_upd_1 = owner.post(
            f"/api/request-groups/{group_id}/processes/{saw_req_id}/note",
            json={"note": "Updated: include backside image"},
        )
        self.assertEqual(r_upd_1.status_code, 200)
        self.assertEqual(r_upd_1.get_json()["processNote"], "Updated: include backside image")

        r_upd_2 = owner.post(
            f"/api/request-groups/{group_id}/processes/{aoi_req_id}/note",
            json={"note": "Check edge chipping carefully"},
        )
        self.assertEqual(r_upd_2.status_code, 200)

        # Operator uploads workbook and submits full group with operator note (>1000 rejected first)
        r_up = operator.post(
            f"/api/requests/{saw_req_id}/upload",
            data={"file": (BytesIO(_xlsx_bytes()), "saw_data.xlsx")},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_up.status_code, 201)

        # Reject invalid per-process notes payload, >1000 chars, or targeting foreign/non-open request_id
        self.assertEqual(
            operator.post(
                f"/api/request-groups/{group_id}/submit",
                json={"processNotes": ["not-a-dict"]},
            ).status_code,
            400,
        )
        self.assertEqual(
            operator.post(
                f"/api/request-groups/{group_id}/submit",
                json={"processNotes": {saw_req_id: "x" * 1001}},
            ).status_code,
            400,
        )
        self.assertEqual(
            operator.post(
                f"/api/request-groups/{group_id}/submit",
                json={"processNotes": {"REQ-FOREIGN": "hack"}},
            ).status_code,
            400,
        )

        # Operator submits per-process notes for Saw and AOI separately
        r_sub = operator.post(
            f"/api/request-groups/{group_id}/submit",
            json={
                "processNotes": {
                    saw_req_id: "All 5 wafers measured on station #2",
                    aoi_req_id: "No defect found in AOI",
                }
            },
        )
        self.assertEqual(r_sub.status_code, 200)

        after = owner.get(f"/api/request-groups/{group_id}").get_json()
        self.assertEqual(after["processes"][0]["process_note"], "Updated: include backside image")
        self.assertEqual(after["processes"][1]["process_note"], "Check edge chipping carefully")
        self.assertEqual(after["processes"][0]["operator_note"], "All 5 wafers measured on station #2")
        self.assertEqual(after["processes"][1]["operator_note"], "No defect found in AOI")
        self.assertTrue(
            any("Operator note (Saw): All 5 wafers measured on station #2" in (ev.get("note") or "") for ev in after["timeline"])
        )
        self.assertTrue(
            any("Operator note (AOI): No defect found in AOI" in (ev.get("note") or "") for ev in after["timeline"])
        )

        # Owner cannot edit process note after APPROVED (409)
        with self.db.connect() as conn:
            conn.execute("UPDATE requests SET status='APPROVED' WHERE request_id=?", (saw_req_id,))
        self.assertEqual(
            owner.post(
                f"/api/request-groups/{group_id}/processes/{saw_req_id}/note",
                json={"note": "Late edit"},
            ).status_code,
            409,
        )

    def test_one_assigned_operator_submits_the_full_request(self):
        owner = self._client_as(2)
        workbook_operator = self._client_as(4)
        visual_operator = self._client_as(5)
        created = owner.post("/api/request-groups", json={
            "packageCode": "PKG-1",
            "productCode": "PROD-1",
            "build": "Qual",
            "priority": "Medium",
            "processes": [
                {"processCode": "SAW", "processName": "Wafer Saw", "requiresExcel": True,
                 "dueDate": "2026-12-01",
                 "assignedOperatorUserIds": [4], "items": []},
                {"processCode": "VISUAL", "processName": "Visual Inspection", "requiresExcel": False,
                 "dueDate": "2026-12-05",
                 "assignedOperatorUserIds": [5], "items": []},
            ],
        })
        self.assertEqual(created.status_code, 201, created.get_json())
        group = created.get_json()
        workbook_id, visual_id = group["requestIds"]
        group_url = f"/api/request-groups/{group['groupId']}"
        note_url = f"{group_url}/processes/{workbook_id}/operator-note"
        outsider = self._client_as(6)
        self.assertEqual(outsider.put(note_url, json={"note": "Outside Request"}).status_code, 403)
        self.assertEqual(owner.put(note_url, json={"note": "Not an Operator"}).status_code, 403)
        self.assertEqual(visual_operator.put(
            f"{group_url}/processes/REQ-MISSING/operator-note", json={"note": "Invalid process"},
        ).status_code, 404)
        self.assertEqual(visual_operator.put(note_url, json={"note": " "}).status_code, 400)
        added = visual_operator.put(note_url, json={"note": "Measured on station 2"})
        self.assertEqual(added.status_code, 200, added.get_json())
        original_note = added.get_json()["operatorNotes"][0]
        self.assertEqual(original_note["authorUserId"], 5)
        self.assertEqual(workbook_operator.put(
            note_url, json={"note": "Workbook checked"}
        ).status_code, 200)
        self.assertEqual(workbook_operator.put(note_url, json={
            "note": "Try editing another Operator's note",
            "expectedUpdatedAt": original_note["updatedAt"],
        }).status_code, 409)
        outsider_detail = outsider.get(group_url).get_json()
        self.assertFalse(outsider_detail["can_edit_operator_note"])
        self.assertNotIn("operator_notes", outsider_detail["processes"][0])
        with self.db.connect() as conn:
            for actor, process_name in [(4, "Wafer Saw"), (5, "Visual Inspection")]:
                self.assertEqual(create_process_due_date_reminders(
                    conn, actor, "OPERATOR", now=datetime(2026, 12, 9, tzinfo=timezone.utc)
                ), 1)
                notification = conn.execute(
                    "SELECT message FROM notifications WHERE user_id=? AND notification_type='PROCESS_DUE_REMINDER'",
                    (actor,),
                ).fetchone()
                self.assertIn(process_name, notification["message"])

        def states():
            return [p["status"] for p in owner.get(group_url).get_json()["processes"]]

        visual = visual_operator.post(f"{group_url}/submit", json={
            "expectedSubmissionIds": {},
            "processNotes": {visual_id: "Inspection complete"},
        })
        self.assertEqual(visual.status_code, 400, visual.get_json())
        self.assertEqual(visual.get_json()["status"], "FILES_REQUIRED")
        self.assertEqual(states(), ["PENDING_REQUEST", "PENDING_REQUEST"])
        self.assertNotIn(group["groupId"], [
            item["group_id"] for item in owner.get("/api/request-groups?status=PENDING_REVIEW").get_json()
        ])
        review = owner.post(f"{group_url}/review", json={"decision": "APPROVED"})
        self.assertEqual(review.status_code, 409, review.get_json())
        self.assertEqual(states(), ["PENDING_REQUEST", "PENDING_REQUEST"])

        draft = workbook_operator.post(
            f"/api/requests/{workbook_id}/upload",
            data={"file": (BytesIO(_xlsx_bytes()), "draft.xlsx")},
        )
        self.assertEqual(draft.status_code, 201, draft.get_json())
        draft_url = f"/api/submissions/{draft.get_json()['submissionId']}"
        self.assertEqual(outsider.delete(draft_url).status_code, 403)
        self.assertEqual(owner.delete(draft_url).status_code, 403)
        deleted = visual_operator.delete(draft_url)
        self.assertEqual(deleted.status_code, 200, deleted.get_json())
        self.assertEqual(deleted.get_json()["activeSubmissions"], [])
        self.assertEqual(workbook_operator.get(f"{draft_url}/preview").status_code, 404)

        upload = visual_operator.post(
            f"/api/requests/{workbook_id}/upload",
            data={"file": (BytesIO(_xlsx_bytes()), "measurements.xlsx")},
        )
        self.assertEqual(upload.status_code, 201, upload.get_json())
        uploaded_id = upload.get_json()["submissionId"]
        self.assertEqual(upload.get_json()["activeSubmissions"][0]["uploaded_by"], "Operator Two")
        self.assertTrue(upload.get_json()["canRemove"])
        file_url = f"/api/submissions/{uploaded_id}"
        self.assertEqual(visual_operator.get(f"{file_url}/preview").status_code, 200)
        self.assertEqual(workbook_operator.get(f"{file_url}/preview").status_code, 200)
        self.assertEqual(outsider.get(f"{file_url}/preview").status_code, 403)
        self.assertEqual(outsider.post(
            f"/api/requests/{workbook_id}/upload",
            data={"file": (BytesIO(_xlsx_bytes()), "other.xlsx")},
        ).status_code, 403)
        process = visual_operator.get(group_url).get_json()["processes"][0]
        self.assertEqual(process["assigned_operators"], "Operator One")
        self.assertEqual(process["submissions"][0]["uploaded_by"], "Operator Two")
        self.assertEqual(outsider.post(f"{group_url}/submit").status_code, 403)
        stale = visual_operator.post(f"{group_url}/submit", json={"expectedSubmissionIds": {}})
        self.assertEqual(stale.status_code, 409, stale.get_json())
        self.assertEqual(states(), ["PENDING_REQUEST", "PENDING_REQUEST"])
        submitted = visual_operator.post(f"{group_url}/submit", json={
            "expectedSubmissionIds": {workbook_id: [uploaded_id]},
            "processNotes": {visual_id: "Inspection complete"},
        })
        self.assertEqual(submitted.status_code, 200, submitted.get_json())
        self.assertEqual(submitted.get_json()["processCount"], 2)
        self.assertEqual(submitted.get_json()["remainingProcessCount"], 0)
        self.assertEqual(states(), ["PENDING_REVIEW", "PENDING_REVIEW"])
        # Unassigned visual_operator cannot delete workbook_operator's submitted file
        self.assertEqual(visual_operator.delete(file_url).status_code, 403)
        self.assertEqual(workbook_operator.post(f"{group_url}/submit").status_code, 400)
        with self.db.connect() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM notifications WHERE request_id=? AND user_id=2 "
                "AND notification_type='REQUEST_GROUP_PENDING_REVIEW'",
                (group["groupId"],),
            ).fetchone()[0]
            self.assertEqual(count, 1)
        updated = visual_operator.put(note_url, json={
            "note": "Measured on station 3",
            "expectedUpdatedAt": original_note["updatedAt"],
        })
        self.assertEqual(updated.status_code, 200, updated.get_json())
        self.assertEqual(visual_operator.put(note_url, json={
            "note": "Stale editor",
            "expectedUpdatedAt": original_note["updatedAt"],
        }).status_code, 409)
        detail = owner.get(group_url).get_json()
        self.assertEqual(detail["processes"][0]["status"], "PENDING_REVIEW")
        self.assertEqual(
            {note["authorUserId"]: note["text"] for note in detail["processes"][0]["operator_notes"]},
            {4: "Workbook checked", 5: "Measured on station 3"},
        )
        self.assertEqual(detail["processes"][1]["operator_note"], "Inspection complete")
        self.assertEqual(owner.get(f"{file_url}/preview").status_code, 200)
        self.assertFalse(owner.get(group_url).get_json()["waiting_for_process_submissions"])
        review = owner.post(f"{group_url}/review", json={"decision": "APPROVED"})
        self.assertEqual(review.status_code, 200, review.get_json())
        self.assertEqual(states(), ["APPROVED", "APPROVED"])

    def test_group_submit_completes_a_legacy_partially_submitted_request(self):
        owner = self._client_as(2)
        first_operator = self._client_as(4)
        created = owner.post("/api/request-groups", json={
            "packageCode": "PKG-1",
            "productCode": "PROD-1",
            "build": "Qual",
            "priority": "Medium",
            "processes": [
                {"processCode": "SAW", "processName": "Saw", "requiresExcel": True,
                 "assignedOperatorUserIds": [4], "items": []},
                {"processCode": "AOI", "processName": "AOI", "requiresExcel": True,
                 "assignedOperatorUserIds": [5], "items": []},
            ],
        })
        self.assertEqual(created.status_code, 201, created.get_json())
        group = created.get_json()
        group_url = f"/api/request-groups/{group['groupId']}"
        first_request_id = group["requestIds"][0]
        uploaded = first_operator.post(
            f"/api/requests/{first_request_id}/upload",
            data={"file": (BytesIO(_xlsx_bytes()), "measurements.xlsx")},
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.get_json())
        self.sub_engine.submit(uploaded.get_json()["submissionId"], "Operator One")
        self.assertTrue(owner.get(group_url).get_json()["waiting_for_process_submissions"])

        submitted = first_operator.post(f"{group_url}/submit", json={"expectedSubmissionIds": {}})
        self.assertEqual(submitted.status_code, 200, submitted.get_json())
        detail = owner.get(group_url).get_json()
        self.assertEqual([process["status"] for process in detail["processes"]], ["PENDING_REVIEW"] * 2)
        self.assertFalse(detail["waiting_for_process_submissions"])

    def test_standalone_request_operator_submit_note(self):
        operator = self._client_as(4)
        owner = self._client_as(2)
        created = self.req_engine.create({
            "packageCode": "PKG-1",
            "productCode": "PRD-1",
            "productName": "Product One",
            "processCode": "SAW",
            "processName": "Saw",
            "lotId": "LOT-9",
            "quantity": "3",
            "build": "Qual",
            "priority": "Medium",
            "createdBy": "Owner One",
            "createdByUserId": 2,
            "assignedOperatorUserId": 4,
            "assignedOperatorName": "Operator One",
            "items": [{"DataCode": "D1", "DataName": "Data 1"}],
        })
        rid = created["request_id"]

        r_up = operator.post(
            f"/api/requests/{rid}/upload",
            data={"file": (BytesIO(_xlsx_bytes()), "single_result.xlsx")},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_up.status_code, 201)
        sid = r_up.get_json()["submissionId"]

        self.assertEqual(
            operator.post(f"/api/submissions/{sid}/submit", json={"note": "a" * 1001}).status_code,
            400,
        )
        self.assertEqual(
            operator.post(
                f"/api/submissions/{sid}/submit",
                json={"note": "Wafer 3 broke before final check"},
            ).status_code,
            200,
        )

        single_detail = owner.get(f"/api/request-groups/{rid}").get_json()
        self.assertEqual(single_detail["operator_note"], "Wafer 3 broke before final check")

    def test_per_process_submit_and_abuse_checks(self):
        owner = self._client_as(2)
        op1 = self._client_as(4)
        op2 = self._client_as(5)
        outsider = self._client_as(6)

        created = owner.post("/api/request-groups", json={
            "packageCode": "PKG-1",
            "productCode": "PROD-1",
            "build": "Qual",
            "priority": "Medium",
            "processes": [
                {"processCode": "SAW", "processName": "Saw", "requiresExcel": True,
                 "assignedOperatorUserIds": [4], "items": []},
                {"processCode": "AOI", "processName": "AOI", "requiresExcel": False,
                 "assignedOperatorUserIds": [5], "items": []},
            ],
        })
        self.assertEqual(created.status_code, 201, created.get_json())
        group = created.get_json()
        gid = group["groupId"]
        saw_id, aoi_id = group["requestIds"]

        # Abuse: non-participating operator is forbidden
        self.assertEqual(
            outsider.post(f"/api/request-groups/{gid}/processes/{saw_id}/submit", json={}).status_code,
            403,
        )
        # Abuse: Excel-required process without file fails 400
        missing_file = op1.post(f"/api/request-groups/{gid}/processes/{saw_id}/submit", json={})
        self.assertEqual(missing_file.status_code, 400, missing_file.get_json())

        upload = op2.post(
            f"/api/requests/{saw_id}/upload",
            data={"file": (BytesIO(_xlsx_bytes()), "saw.xlsx")},
        )
        self.assertEqual(upload.status_code, 201, upload.get_json())
        sub_id = upload.get_json()["submissionId"]

        # Abuse: stale expectedSubmissionIds fails 409
        stale = op1.post(
            f"/api/request-groups/{gid}/processes/{saw_id}/submit",
            json={"expectedSubmissionIds": []},
        )
        self.assertEqual(stale.status_code, 409, stale.get_json())

        # Submit process 1 -> Owner immediately sees group in PENDING_REVIEW list & gets notified; review still waits
        sub1 = op1.post(
            f"/api/request-groups/{gid}/processes/{saw_id}/submit",
            json={"expectedSubmissionIds": [sub_id]},
        )
        self.assertEqual(sub1.status_code, 200, sub1.get_json())
        self.assertEqual(sub1.get_json()["remainingProcessCount"], 1)
        self.assertEqual(sub1.get_json()["groupStatus"], "PENDING_REQUEST")
        review_list = owner.get("/api/request-groups?status=PENDING_REVIEW").get_json()
        self.assertIn(gid, [item["group_id"] for item in review_list])
        detail_mid = owner.get(f"/api/request-groups/{gid}").get_json()
        self.assertTrue(detail_mid["waiting_for_process_submissions"])
        self.assertEqual(detail_mid["status"], "PENDING_REQUEST")
        self.assertEqual(
            [p["status"] for p in detail_mid["processes"]],
            ["PENDING_REVIEW", "PENDING_REQUEST"],
        )
        with self.db.connect() as conn:
            notif_mid = conn.execute(
                "SELECT COUNT(*) FROM notifications WHERE request_id=? AND user_id=2 "
                "AND notification_type='REQUEST_GROUP_PENDING_REVIEW'",
                (gid,),
            ).fetchone()[0]
            self.assertEqual(notif_mid, 1)
        self.assertEqual(
            owner.post(f"/api/request-groups/{gid}/review", json={"decision": "APPROVED"}).status_code,
            409,
        )
        # Re-submitting process 1 is blocked
        self.assertEqual(
            op1.post(f"/api/request-groups/{gid}/processes/{saw_id}/submit", json={}).status_code,
            409,
        )

        # Submit process 2 -> group becomes PENDING_REVIEW, Owner notified again and can approve
        sub2 = op2.post(f"/api/request-groups/{gid}/processes/{aoi_id}/submit", json={})
        self.assertEqual(sub2.status_code, 200, sub2.get_json())
        self.assertEqual(sub2.get_json()["remainingProcessCount"], 0)
        self.assertEqual(sub2.get_json()["groupStatus"], "PENDING_REVIEW")
        detail_done = owner.get(f"/api/request-groups/{gid}").get_json()
        self.assertFalse(detail_done["waiting_for_process_submissions"])
        with self.db.connect() as conn:
            notif_count = conn.execute(
                "SELECT COUNT(*) FROM notifications WHERE request_id=? AND user_id=2 "
                "AND notification_type='REQUEST_GROUP_PENDING_REVIEW'",
                (gid,),
            ).fetchone()[0]
            self.assertEqual(notif_count, 2)
        review = owner.post(f"/api/request-groups/{gid}/review", json={"decision": "APPROVED"})
        self.assertEqual(review.status_code, 200, review.get_json())
        final_detail = owner.get(f"/api/request-groups/{gid}").get_json()
        self.assertEqual([p["status"] for p in final_detail["processes"]], ["APPROVED", "APPROVED"])
        # Closed Request rejects process submit (409)
        self.assertEqual(
            op1.post(f"/api/request-groups/{gid}/processes/{saw_id}/submit", json={}).status_code,
            409,
        )

    def test_owner_file_comments_post_submit_file_edits_and_multi_operator_notes(self):
        owner = self._client_as(2)
        other_owner = self._client_as(3)
        op1 = self._client_as(4)
        op2 = self._client_as(5)
        outsider = self._client_as(6)

        created = owner.post("/api/request-groups", json={
            "packageCode": "PKG-1",
            "productCode": "PROD-1",
            "build": "Qual",
            "priority": "High",
            "assignedOperatorUserIds": [4, 5],
            "processes": [
                {
                    "processCode": "SAW",
                    "processName": "Wafer Saw",
                    "requiresExcel": True,
                    "assignedOperatorUserIds": [4],
                    "items": [],
                },
                {
                    "processCode": "AOI",
                    "processName": "AOI",
                    "requiresExcel": False,
                    "assignedOperatorUserIds": [5],
                    "items": [],
                },
            ],
        })
        self.assertEqual(created.status_code, 201, created.get_json())
        gid = created.get_json()["groupId"]
        saw_id, _ = created.get_json()["requestIds"]
        note_url = f"/api/request-groups/{gid}/processes/{saw_id}/operator-note"

        # 1. Multi-note Operator Notes: POST appends below, PUT with noteId edits exact note only
        self.assertEqual(outsider.post(note_url, json={"note": "Blocked"}).status_code, 403)
        self.assertEqual(owner.post(note_url, json={"note": "Owner blocked"}).status_code, 403)
        self.assertEqual(op1.post(note_url, json={"note": " "}).status_code, 400)

        n1_res = op1.post(note_url, json={"note": "First observation"})
        self.assertEqual(n1_res.status_code, 201, n1_res.get_json())
        note1 = n1_res.get_json()["operatorNotes"][0]

        n2_res = op1.post(note_url, json={"note": "Second follow-up note"})
        self.assertEqual(n2_res.status_code, 201, n2_res.get_json())
        notes_list = n2_res.get_json()["operatorNotes"]
        self.assertEqual([n["text"] for n in notes_list], ["First observation", "Second follow-up note"])
        note2 = notes_list[1]

        # Abuse: op2 cannot edit op1's noteId; missing noteId 404; stale updatedAt 409
        self.assertEqual(
            op2.put(note_url, json={"note": "Hijack", "noteId": note1["noteId"], "expectedUpdatedAt": note1["updatedAt"]}).status_code,
            403,
        )
        self.assertEqual(
            op1.put(note_url, json={"note": "Missing", "noteId": "NOTE-MISSING"}).status_code,
            404,
        )
        self.assertEqual(
            op1.put(note_url, json={"note": "Stale", "noteId": note1["noteId"], "expectedUpdatedAt": "stale"}).status_code,
            409,
        )

        edit1_res = op1.put(note_url, json={
            "note": "First observation (edited)",
            "noteId": note1["noteId"],
            "expectedUpdatedAt": note1["updatedAt"],
        })
        self.assertEqual(edit1_res.status_code, 200, edit1_res.get_json())
        self.assertEqual(
            [n["text"] for n in edit1_res.get_json()["operatorNotes"]],
            ["First observation (edited)", "Second follow-up note"],
        )
        self.assertEqual(edit1_res.get_json()["operatorNotes"][1]["noteId"], note2["noteId"])

        # 2. Upload file and verify comment cannot be added until submitted
        up1 = op1.post(f"/api/requests/{saw_id}/upload", data={"file": (BytesIO(_xlsx_bytes()), "saw_v1.xlsx")})
        self.assertEqual(up1.status_code, 201, up1.get_json())
        sub1 = up1.get_json()["submissionId"]
        self.assertEqual(owner.post(f"/api/submissions/{sub1}/comments", json={"comment": "Too early"}).status_code, 403)

        # Submit process 1 -> PENDING_REVIEW
        sub_proc = op1.post(
            f"/api/request-groups/{gid}/processes/{saw_id}/submit",
            json={"expectedSubmissionIds": [sub1]},
        )
        self.assertEqual(sub_proc.status_code, 200, sub_proc.get_json())

        # 3. Owner comments on submitted file & notification sent strictly to assigned operator
        self.assertEqual(other_owner.post(f"/api/submissions/{sub1}/comments", json={"comment": "Not mine"}).status_code, 403)
        self.assertEqual(op1.post(f"/api/submissions/{sub1}/comments", json={"comment": "Operator blocked"}).status_code, 403)
        self.assertEqual(owner.post(f"/api/submissions/{sub1}/comments", json={"comment": ""}).status_code, 400)

        cmt_res = owner.post(f"/api/submissions/{sub1}/comments", json={"comment": "Please replace row 5 values"})
        self.assertEqual(cmt_res.status_code, 201, cmt_res.get_json())
        self.assertEqual(len(cmt_res.get_json()["comments"]), 1)
        self.assertEqual(cmt_res.get_json()["comments"][0]["text"], "Please replace row 5 values")

        with self.db.connect() as conn:
            op1_notifs = conn.execute(
                "SELECT request_id, message FROM notifications WHERE user_id=4 AND notification_type='SUBMISSION_COMMENT_ADDED'"
            ).fetchall()
            op2_notifs = conn.execute(
                "SELECT 1 FROM notifications WHERE user_id=5 AND notification_type='SUBMISSION_COMMENT_ADDED'"
            ).fetchall()
        self.assertEqual(len(op1_notifs), 1)
        self.assertEqual(op1_notifs[0]["request_id"], gid)
        self.assertIn("saw_v1.xlsx", op1_notifs[0]["message"])
        self.assertIn("Please replace row 5 values", op1_notifs[0]["message"])
        self.assertEqual(op2_notifs, [])

        group_detail = op1.get(f"/api/request-groups/{gid}").get_json()
        self.assertEqual(
            group_detail["processes"][0]["submissions"][0]["comments"][0]["text"],
            "Please replace row 5 values",
        )

        # 4. Post-submit editing while PENDING_REVIEW: Add, Replace, Delete (unassigned operator blocked)
        self.assertEqual(
            op2.post(f"/api/requests/{saw_id}/upload", data={"file": (BytesIO(_xlsx_bytes()), "unauth.xlsx")}).status_code,
            403,
        )
        self.assertEqual(
            op2.post(
                f"/api/requests/{saw_id}/upload",
                data={"file": (BytesIO(_xlsx_bytes()), "unauth_rep.xlsx"), "replaceSubmissionId": sub1},
            ).status_code,
            403,
        )
        self.assertEqual(op2.delete(f"/api/submissions/{sub1}").status_code, 403)

        # Add 2nd file while PENDING_REVIEW
        up2 = op1.post(f"/api/requests/{saw_id}/upload", data={"file": (BytesIO(_xlsx_bytes()), "saw_extra.xlsx")})
        self.assertEqual(up2.status_code, 201, up2.get_json())
        sub2 = up2.get_json()["submissionId"]
        self.assertEqual(up2.get_json()["status"], "SUBMITTED")
        self.assertTrue(up2.get_json()["canRemove"])
        self.assertTrue(up2.get_json()["canReplace"])
        self.assertEqual(len(up2.get_json()["activeSubmissions"]), 2)

        # Cross-request / non-existent replaceSubmissionId fails 404
        self.assertEqual(
            op1.post(
                f"/api/requests/{saw_id}/upload",
                data={"file": (BytesIO(_xlsx_bytes()), "bad.xlsx"), "replaceSubmissionId": "SUB-MISSING"},
            ).status_code,
            404,
        )

        # Replace sub1 with saw_fixed.xlsx while PENDING_REVIEW
        rep = op1.post(
            f"/api/requests/{saw_id}/upload",
            data={"file": (BytesIO(_xlsx_bytes()), "saw_fixed.xlsx"), "replaceSubmissionId": sub1},
        )
        self.assertEqual(rep.status_code, 201, rep.get_json())
        sub3 = rep.get_json()["submissionId"]
        self.assertEqual(rep.get_json()["replacedSubmissionId"], sub1)
        self.assertEqual(rep.get_json()["status"], "SUBMITTED")
        self.assertEqual(
            {s["submission_id"] for s in rep.get_json()["activeSubmissions"]},
            {sub2, sub3},
        )
        prev_comments = rep.get_json().get("previousFileComments") or []
        self.assertEqual([item["submission_id"] for item in prev_comments], [sub1])
        self.assertEqual(prev_comments[0]["comments"][0]["text"], "Please replace row 5 values")
        # Commented replaced file allows preview (but not download/analysis) for Owner and assigned Operator only
        other_owner = self._client_as(3)
        prev_preview = owner.get(f"/api/submissions/{sub1}/preview")
        self.assertEqual(prev_preview.status_code, 200)
        self.assertTrue(prev_preview.get_json().get("readOnlyArchive"))
        self.assertEqual(op1.get(f"/api/submissions/{sub1}/preview").status_code, 200)
        self.assertEqual(op2.get(f"/api/submissions/{sub1}/preview").status_code, 403)
        self.assertEqual(other_owner.get(f"/api/submissions/{sub1}/preview").status_code, 403)
        self.assertEqual(owner.get(f"/api/submissions/{sub1}/download").status_code, 404)
        self.assertEqual(owner.get(f"/api/submissions/{sub1}/analysis").status_code, 404)

        # Delete sub2 (without comments) while PENDING_REVIEW -> stays excluded from previousFileComments & 404 preview
        del_post = op1.delete(f"/api/submissions/{sub2}")
        self.assertEqual(del_post.status_code, 200, del_post.get_json())
        self.assertEqual([s["submission_id"] for s in del_post.get_json()["activeSubmissions"]], [sub3])
        self.assertEqual([item["submission_id"] for item in del_post.get_json().get("previousFileComments") or []], [sub1])
        self.assertEqual(owner.get(f"/api/submissions/{sub2}/preview").status_code, 404)
        self.assertEqual(op1.get(f"/api/submissions/{sub2}/preview").status_code, 404)

        group_after_edit = owner.get(f"/api/request-groups/{gid}").get_json()
        self.assertEqual(
            [item["submission_id"] for item in group_after_edit["processes"][0]["previous_file_comments"]],
            [sub1],
        )

        # Owner approves -> closed request blocks any further add / replace / delete (409)
        self.assertEqual(op2.post(f"/api/request-groups/{gid}/processes/{created.get_json()['requestIds'][1]}/submit", json={}).status_code, 200)
        self.assertEqual(owner.post(f"/api/request-groups/{gid}/review", json={"decision": "APPROVED"}).status_code, 200)
        self.assertEqual(
            op1.post(f"/api/requests/{saw_id}/upload", data={"file": (BytesIO(_xlsx_bytes()), "late.xlsx")}).status_code,
            409,
        )
        self.assertEqual(
            op1.post(
                f"/api/requests/{saw_id}/upload",
                data={"file": (BytesIO(_xlsx_bytes()), "late_rep.xlsx"), "replaceSubmissionId": sub3},
            ).status_code,
            409,
        )
        self.assertEqual(op1.delete(f"/api/submissions/{sub3}").status_code, 409)

    def test_multi_note_owner_process_notes_add_edit_and_timestamps(self):
        owner = self._client_as(2)
        other_owner = self._client_as(3)
        created = owner.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG-1",
                "productCode": "PROD-1",
                "lotId": "LOT-PN-1",
                "build": "Qual",
                "priority": "Medium",
                "processes": [
                    {
                        "processCode": "SAW",
                        "processName": "Wafer Saw",
                        "requiresExcel": True,
                        "processNote": "Initial instruction",
                        "assignedOperatorUserIds": [4],
                        "items": [],
                    },
                ],
            },
        )
        self.assertEqual(created.status_code, 201, created.get_json())
        gid = created.get_json()["groupId"]
        rid = created.get_json()["requestIds"][0]

        detail = owner.get(f"/api/request-groups/{gid}").get_json()
        notes = detail["processes"][0]["process_notes"]
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["text"], "Initial instruction")
        self.assertEqual(notes[0]["author"], "Owner One")
        self.assertTrue(notes[0]["createdAt"])
        first_id = notes[0]["noteId"]
        first_created = notes[0]["createdAt"]

        # Reject empty add or bad noteId without mutating
        self.assertEqual(
            owner.post(f"/api/request-groups/{gid}/processes/{rid}/note", json={"note": "   ", "mode": "add"}).status_code,
            400,
        )
        self.assertEqual(
            owner.post(
                f"/api/request-groups/{gid}/processes/{rid}/note",
                json={"note": "Edit", "mode": "edit", "noteId": "PNOTE-MISSING"},
            ).status_code,
            404,
        )
        self.assertEqual(
            other_owner.post(
                f"/api/request-groups/{gid}/processes/{rid}/note",
                json={"note": "Hijack", "mode": "add"},
            ).status_code,
            403,
        )

        # Add 2nd process note below the first
        added = owner.post(
            f"/api/request-groups/{gid}/processes/{rid}/note",
            json={"note": "Measure center wafer too", "mode": "add"},
        )
        self.assertEqual(added.status_code, 200, added.get_json())
        notes_after_add = added.get_json()["processNotes"]
        self.assertEqual(len(notes_after_add), 2)
        self.assertEqual(notes_after_add[0]["noteId"], first_id)
        self.assertEqual(notes_after_add[1]["text"], "Measure center wafer too")
        self.assertTrue(notes_after_add[1]["createdAt"])
        second_id = notes_after_add[1]["noteId"]
        second_created = notes_after_add[1]["createdAt"]

        # Edit 1st note by noteId; 2nd note remains untouched and 1st keeps original createdAt
        edited = owner.post(
            f"/api/request-groups/{gid}/processes/{rid}/note",
            json={"note": "Initial instruction revised", "mode": "edit", "noteId": first_id},
        )
        self.assertEqual(edited.status_code, 200, edited.get_json())
        notes_after_edit = edited.get_json()["processNotes"]
        self.assertEqual(len(notes_after_edit), 2)
        self.assertEqual(notes_after_edit[0]["text"], "Initial instruction revised")
        self.assertEqual(notes_after_edit[0]["createdAt"], first_created)
        self.assertEqual(notes_after_edit[1]["noteId"], second_id)
        self.assertEqual(notes_after_edit[1]["createdAt"], second_created)

        # Re-saving identical text does not bump updatedAt
        first_updated_after = notes_after_edit[0]["updatedAt"]
        noop_edit = owner.post(
            f"/api/request-groups/{gid}/processes/{rid}/note",
            json={"note": "Initial instruction revised", "mode": "edit", "noteId": first_id},
        )
        self.assertEqual(noop_edit.status_code, 200)
        self.assertEqual(noop_edit.get_json()["processNotes"][0]["updatedAt"], first_updated_after)


if __name__ == "__main__":
    unittest.main()
