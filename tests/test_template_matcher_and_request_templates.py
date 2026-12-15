from contextlib import contextmanager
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
    admin_templates,
    request_groups,
    requests as requests_route,
    submissions as submissions_route,
)
from src import process_template_engine
from src.activity import ensure_activity_schema
from src.excel_safety import safe_load_workbook, validate_ooxml_archive
from src.request_engine import RequestEngine
from src.request_metadata_store import load_request_metadata
from src.submission_engine import SubmissionEngine
from src.template_matcher import (
    extract_template_stamp,
    identify_submission_template,
    stamp_template_bytes,
)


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


def _make_xlsx(sheet_name, rows, keywords=None):
    wb = Workbook()
    if keywords is not None:
        wb.properties.keywords = keywords
    ws = wb.active
    ws.title = sheet_name
    for row in rows:
        ws.append(row)
    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


class TemplateMatcherAndRequestTemplatesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="npi-tpl-match-")
        self.root = Path(self.tmp.name)
        self.db = _ClosingDatabase(self.root / "npi.db")
        ensure_activity_schema(self.db.database_path)
        with self.db.connect() as conn:
            for uid, uname, name, role in (
                (1, "admin", "Admin One", "ADMIN"),
                (2, "owner1", "Owner One", "OWNER"),
                (3, "owner2", "Owner Two", "OWNER"),
                (4, "op1", "Operator One", "OPERATOR"),
            ):
                conn.execute(
                    """
                    INSERT INTO users(
                        user_id, username, email, password_hash, display_name,
                        requested_role, approved_role, account_status, requested_at_utc, is_active
                    ) VALUES (?, ?, ?, 'hash', ?, ?, ?, 'ACTIVE', '2026-12-08T00:00:00Z', 1)
                    """,
                    (uid, uname, f"{uname}@example.com", name, role, role),
                )

        self.tpl_dir = self.root / "process_templates"
        self.tpl_dir.mkdir(parents=True, exist_ok=True)
        self.sub_dir = self.root / "submissions"
        self.req_engine = RequestEngine(self.db)
        self.sub_engine = SubmissionEngine(self.db, self.sub_dir)
        self.actors = {
            "1": _Actor(1, "ADMIN", "Admin One", "admin"),
            "2": _Actor(2, "OWNER", "Owner One", "owner1"),
            "3": _Actor(3, "OWNER", "Owner Two", "owner2"),
            "4": _Actor(4, "OPERATOR", "Operator One", "op1"),
        }
        self.app = Flask(__name__)
        self.app.secret_key = "tpl-match-test"
        LoginManager(self.app).user_loader(lambda uid: self.actors.get(uid))
        self.app.register_blueprint(admin_templates.admin_blueprint)
        self.app.register_blueprint(requests_route.request_blueprint)
        self.app.register_blueprint(submissions_route.submission_blueprint)

        self.patches = [
            patch.object(process_template_engine, "PROCESS_TEMPLATE_DIRECTORY", self.tpl_dir),
            patch.object(requests_route, "database", self.db),
            patch.object(requests_route, "request_engine", self.req_engine),
            patch.object(request_groups, "database", self.db),
            patch.object(request_groups, "request_engine", self.req_engine),
            patch.object(submissions_route, "database", self.db),
            patch.object(submissions_route, "submission_engine", self.sub_engine),
            patch.object(submissions_route, "STORAGE_PATH", self.sub_dir),
            patch.object(admin_templates, "database", self.db),
            patch.object(admin_templates, "request_engine", self.req_engine),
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

    def test_stamp_round_trip_and_structural_fallback(self):
        raw = _make_xlsx(
            "KerfData",
            [["WAFER_ID", "KERF_WIDTH", "TOP_CHIP"], ["W1", "", ""]],
            keywords="existing_kw",
        )
        stamped = stamp_template_bytes(
            raw,
            "TPL-ABC123",
            product_code="PRD-1",
            process_code="WAFER_SAW",
            request_id="REQ-1",
        )
        validate_ooxml_archive(stamped, allow_macros=False)
        stamp = extract_template_stamp(stamped)
        self.assertIsNotNone(stamp)
        self.assertEqual(stamp["templateId"], "TPL-ABC123")
        self.assertEqual(stamp["productCode"], "PRD-1")
        self.assertEqual(stamp["processCode"], "WAFER_SAW")
        self.assertEqual(stamp["requestId"], "REQ-1")

        wb = safe_load_workbook(BytesIO(stamped), data_only=False)
        try:
            self.assertIn("existing_kw", wb.properties.keywords or "")
        finally:
            wb.close()

        # Upload two distinct templates to owner1 and test structural fallback (no stamp)
        owner = self._client_as(2)
        tpl_a = _make_xlsx(
            "KerfForm",
            [["WAFER_ID", "KERF_WIDTH", "BLADE_SPEED"], ["W1", 10, 6]],
        )
        tpl_b = _make_xlsx(
            "ThicknessForm",
            [["STRIP_ID", "DIE_HEIGHT", "PEEL_AREA", "SCRIBE_REMAIN"], ["S1", 100, 2, 1]],
        )
        r_up = owner.post(
            "/api/admin/process-templates",
            data={
                "productCode": "PRD-1",
                "processCode": "WAFER_SAW",
                "multi": "1",
                "templateName": "Saw Form",
                "files": [
                    (BytesIO(tpl_a), "kerf_form.xlsx"),
                    (BytesIO(tpl_b), "thickness_form.xlsx"),
                ],
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(r_up.status_code, 201)
        templates = r_up.get_json()["templates"]
        self.assertEqual(len(templates), 2)
        tid_a, tid_b = templates[0]["templateId"], templates[1]["templateId"]

        # Unstamped filled copy matching template B but renamed neutrally
        filled_b = _make_xlsx(
            "ThicknessForm",
            [["STRIP_ID", "DIE_HEIGHT", "PEEL_AREA", "SCRIBE_REMAIN"], ["S1", 123.4, 2.5, 1.1]],
        )
        match_b = identify_submission_template(
            filled_b,
            "operator_upload_02.xlsx",
            "PRD-1",
            "WAFER_SAW",
            selected_template_ids=[tid_a, tid_b],
        )
        self.assertTrue(match_b["matched"])
        self.assertEqual(match_b["templateId"], tid_b)
        self.assertEqual(match_b["method"], "structure")

        # Unrelated workbook stays unmatched
        unrelated = _make_xlsx(
            "RandomSheet",
            [["FOO_BAR", "BAZ_QUX", "OTHER"], [1, 2, 3]],
        )
        no_match = identify_submission_template(
            unrelated,
            "random.xlsx",
            "PRD-1",
            "WAFER_SAW",
            selected_template_ids=[tid_a, tid_b],
        )
        self.assertFalse(no_match["matched"])
        self.assertEqual(no_match["method"], "unmatched")

    def test_post_creation_template_management_and_multi_file_upload_matching(self):
        owner = self._client_as(2)
        other_owner = self._client_as(3)
        operator = self._client_as(4)

        tpl1 = _make_xlsx("Chipping", [["NO", "TOP_CHIPPING", "KERF_WIDTH"], [1, "", ""]])
        tpl2 = _make_xlsx("Peeling", [["UNIT_ID", "PEELING_AREA", "SCRIBE_LANE"], [1, "", ""]])
        tpl3 = _make_xlsx("ExtraForm", [["LOT_NO", "WARPAGE", "BLADE_WEAR"], [1, "", ""]])

        r_up = owner.post(
            "/api/admin/process-templates",
            data={
                "productCode": "PRD-M",
                "processCode": "SAW_OP",
                "multi": "1",
                "files": [
                    (BytesIO(tpl1), "chipping_tpl.xlsx"),
                    (BytesIO(tpl2), "peeling_tpl.xlsx"),
                    (BytesIO(tpl3), "extra_tpl.xlsx"),
                ],
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(r_up.status_code, 201)
        tids = [item["templateId"] for item in r_up.get_json()["templates"]]
        tid1, tid2, tid3 = tids[0], tids[1], tids[2]

        # Create request initially with only tid1
        r_create = owner.post(
            "/api/request-groups",
            json={
                "packageCode": "PKG-1",
                "productCode": "PRD-M",
                "productName": "Product M",
                "groupName": "Multi Template Run",
                "build": "Qual",
                "priority": "High",
                "assignedOperatorUserIds": [4],
                "processes": [{
                    "processCode": "SAW_OP",
                    "processName": "Saw Operation",
                    "requiresExcel": True,
                    "templateIds": [tid1],
                    "items": [{"DataCode": "KERF", "DataName": "Kerf"}],
                }],
            },
        )
        self.assertEqual(r_create.status_code, 201)
        group_id = r_create.get_json()["groupId"]

        detail = owner.get(f"/api/request-groups/{group_id}").get_json()
        proc_req_id = detail["processes"][0]["request_id"]
        self.assertEqual([t["id"] for t in detail["processes"][0]["selected_templates"]], [tid1])
        template = detail["processes"][0]["selected_templates"][0]
        self.assertEqual(other_owner.get(template["previewUrl"]).status_code, 200)
        with other_owner.get(template["downloadUrl"]) as download:
            self.assertEqual(download.status_code, 200)

        # Abuse checks before authorized update
        self.assertEqual(
            other_owner.post(
                f"/api/request-groups/{group_id}/processes/{proc_req_id}/templates",
                json={"templateIds": [tid1, tid2]},
            ).status_code,
            403,
        )
        self.assertEqual(
            operator.post(
                f"/api/request-groups/{group_id}/processes/{proc_req_id}/templates",
                json={"templateIds": [tid1, tid2]},
            ).status_code,
            403,
        )
        self.assertEqual(
            owner.post(
                f"/api/request-groups/{group_id}/processes/{proc_req_id}/templates",
                json={"templateIds": ["TPL-DOESNOTEXIST"]},
            ).status_code,
            400,
        )

        # Owner updates request templates post-creation to include [tid1, tid2, tid3]
        r_upd = owner.post(
            f"/api/request-groups/{group_id}/processes/{proc_req_id}/templates",
            json={"templateIds": [tid1, tid2, tid3], "note": "Need all three forms"},
        )
        self.assertEqual(r_upd.status_code, 200)
        self.assertEqual(
            [t["id"] for t in r_upd.get_json()["selectedTemplates"]],
            [tid1, tid2, tid3],
        )

        # Download template 1 via API -> verify hidden stamp embedded
        r_dl = operator.get(
            f"/api/process-templates/PRD-M/SAW_OP/download?requestId={proc_req_id}&templateId={tid1}"
        )
        self.assertEqual(r_dl.status_code, 200)
        downloaded_bytes = r_dl.data
        stamp = extract_template_stamp(downloaded_bytes)
        self.assertIsNotNone(stamp)
        self.assertEqual(stamp["templateId"], tid1)

        # Operator uploads multiple files in one POST: stamped copy (renamed!) + unstamped tpl2 match
        unstamped_2 = _make_xlsx("Peeling", [["UNIT_ID", "PEELING_AREA", "SCRIBE_LANE"], [1, 5.2, 0.8]])
        r_sub_up = operator.post(
            f"/api/requests/{proc_req_id}/upload",
            data={
                "files": [
                    (BytesIO(downloaded_bytes), "renamed_result_one.xlsx"),
                    (BytesIO(unstamped_2), "completely_other_name.xlsx"),
                ],
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(r_sub_up.status_code, 201)
        up_json = r_sub_up.get_json()
        self.assertEqual(len(up_json["uploaded"]), 2)
        self.assertEqual(up_json["uploaded"][0]["matchedTemplate"]["templateId"], tid1)
        self.assertEqual(up_json["uploaded"][0]["matchedTemplate"]["method"], "stamp")
        self.assertEqual(up_json["uploaded"][1]["matchedTemplate"]["templateId"], tid2)
        self.assertEqual(up_json["uploaded"][1]["matchedTemplate"]["method"], "structure")

        # Verify request detail carries matched_template on each submission
        op_detail = operator.get(f"/api/request-groups/{group_id}").get_json()
        subs = op_detail["processes"][0]["submissions"]
        self.assertEqual(len(subs), 2)
        by_name = {s["original_name"]: s["matched_template"] for s in subs}
        self.assertEqual(by_name["renamed_result_one.xlsx"]["templateId"], tid1)
        self.assertEqual(by_name["completely_other_name.xlsx"]["templateId"], tid2)

        # Delete first pending submission and check metadata cleanup
        first_sid = up_json["uploaded"][0]["submissionId"]
        r_del = operator.delete(f"/api/submissions/{first_sid}")
        self.assertEqual(r_del.status_code, 200)
        meta_after = load_request_metadata(proc_req_id, database_path=self.db.database_path)
        self.assertNotIn(first_sid, meta_after["submissionTemplates"])

        # Non-object JSON body returns 400 rather than 500
        self.assertEqual(
            owner.post(
                f"/api/request-groups/{group_id}/processes/{proc_req_id}/templates",
                json=[tid1],
            ).status_code,
            400,
        )

        # Owner clears templates to []
        r_clear = owner.post(
            f"/api/request-groups/{group_id}/processes/{proc_req_id}/templates",
            json={"templateIds": []},
        )
        self.assertEqual(r_clear.status_code, 200)
        self.assertEqual(r_clear.get_json()["selectedTemplates"], [])

        # Removing the remaining pending upload keeps activeSubmissionIds == [] (not None)
        second_sid = up_json["uploaded"][1]["submissionId"]
        self.assertEqual(operator.delete(f"/api/submissions/{second_sid}").status_code, 200)
        meta_empty = load_request_metadata(proc_req_id, database_path=self.db.database_path)
        self.assertEqual(meta_empty["activeSubmissionIds"], [])

        # Approved request blocks template update (409)
        with self.db.connect() as conn:
            conn.execute("UPDATE requests SET status='APPROVED' WHERE request_id=?", (proc_req_id,))
        self.assertEqual(
            owner.post(
                f"/api/request-groups/{group_id}/processes/{proc_req_id}/templates",
                json={"templateIds": [tid1]},
            ).status_code,
            409,
        )

    def test_real_chipping_workbooks_match_without_stamp(self):
        normal_path = Path("Form mẫu đo chipping hàng bình thường.xlsx")
        ext_path = Path("KG66Z1DX-08(6-8mm-s).xlsx")
        filled_path = Path("KH5CZ1HX-01(40mm-s).xlsx")
        if not (normal_path.is_file() and ext_path.is_file() and filled_path.is_file()):
            self.skipTest("Sample chipping Excel files not present in workspace.")

        owner = self._client_as(2)
        r_up = owner.post(
            "/api/admin/process-templates",
            data={
                "productCode": "PRD-SAW",
                "processCode": "WAFER_SAW_WASH",
                "multi": "1",
                "files": [
                    (BytesIO(normal_path.read_bytes()), normal_path.name),
                    (BytesIO(ext_path.read_bytes()), ext_path.name),
                ],
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(r_up.status_code, 201)
        templates = r_up.get_json()["templates"]
        by_file = {t["fileName"]: t["templateId"] for t in templates}
        tid_normal = by_file[normal_path.name]
        tid_ext = by_file[ext_path.name]

        match_filled = identify_submission_template(
            filled_path.read_bytes(),
            filled_path.name,
            "PRD-SAW",
            "WAFER_SAW_WASH",
            selected_template_ids=[tid_normal, tid_ext],
        )
        self.assertTrue(match_filled["matched"], match_filled)
        self.assertEqual(match_filled["templateId"], tid_normal)
        self.assertEqual(match_filled["method"], "structure")

        match_ext = identify_submission_template(
            ext_path.read_bytes(),
            "wafer_result_02.xlsx",
            "PRD-SAW",
            "WAFER_SAW_WASH",
            selected_template_ids=[tid_normal, tid_ext],
        )
        self.assertTrue(match_ext["matched"], match_ext)
        self.assertEqual(match_ext["templateId"], tid_ext)
        self.assertEqual(match_ext["method"], "structure")

    def test_empty_metadata_only_and_header_only_templates_inspect_and_match(self):
        owner = self._client_as(2)
        tpl_meta_only = _make_xlsx(
            "LotMetadata",
            [
                ["Lot ID:", ""],
                ["Wafer ID:", ""],
                ["Device:", ""],
                ["Blade Speed:", ""],
            ],
        )
        tpl_header_only = _make_xlsx(
            "DataSheet",
            [
                ["Lot ID:", ""],
                ["Operator:", ""],
                [],
                ["No.", "KERF_W", "CHIPPING_MAX"],
            ],
        )

        r_up = owner.post(
            "/api/admin/process-templates",
            data={
                "productCode": "PRD-EMPTY",
                "processCode": "META_PROC",
                "multi": "1",
                "files": [
                    (BytesIO(tpl_meta_only), "meta_only.xlsx"),
                    (BytesIO(tpl_header_only), "header_only.xlsx"),
                ],
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(r_up.status_code, 201, r_up.get_json())
        created = {t["fileName"]: t for t in r_up.get_json()["templates"]}
        tid_meta = created["meta_only.xlsx"]["templateId"]
        tid_hdr = created["header_only.xlsx"]["templateId"]

        self.assertGreaterEqual(created["meta_only.xlsx"]["inspection"]["summary"]["metadataCount"], 4)
        self.assertEqual(created["header_only.xlsx"]["inspection"]["sheets"][0]["tables"][0]["headerRows"], 1)
        self.assertEqual(
            [c["label"] for c in created["header_only.xlsx"]["inspection"]["sheets"][0]["tables"][0]["columns"]],
            ["No.", "KERF_W", "CHIPPING_MAX"],
        )

        filled_meta = _make_xlsx(
            "LotMetadata",
            [
                ["Lot ID:", "LOT-1"],
                ["Wafer ID:", "W01"],
                ["Device:", "DEV-9"],
                ["Blade Speed:", "40"],
            ],
        )
        m1 = identify_submission_template(
            filled_meta,
            "lot_result.xlsx",
            "PRD-EMPTY",
            "META_PROC",
            selected_template_ids=[tid_meta, tid_hdr],
        )
        self.assertTrue(m1["matched"], m1)
        self.assertEqual(m1["templateId"], tid_meta)

        filled_hdr = _make_xlsx(
            "DataSheet",
            [
                ["Lot ID:", "LOT-1"],
                ["Operator:", "Op1"],
                [],
                ["No.", "KERF_W", "CHIPPING_MAX"],
                [1, 32.1, 14.2],
            ],
        )
        m2 = identify_submission_template(
            filled_hdr,
            "data_result.xlsx",
            "PRD-EMPTY",
            "META_PROC",
            selected_template_ids=[tid_meta, tid_hdr],
        )
        self.assertTrue(m2["matched"], m2)
        self.assertEqual(m2["templateId"], tid_hdr)


if __name__ == "__main__":
    unittest.main()
