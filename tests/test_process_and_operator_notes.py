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
        self.assertEqual(visual_operator.delete(file_url).status_code, 409)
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


if __name__ == "__main__":
    unittest.main()
