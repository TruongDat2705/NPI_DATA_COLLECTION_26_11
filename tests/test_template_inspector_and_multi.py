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
from src.request_engine import RequestEngine
from src.submission_engine import SubmissionEngine
from src.template_inspector import inspect_excel_template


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


def _xlsx_bytes(rows):
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


class TemplateInspectorAndMultiFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="npi-multi-tpl-")
        self.root = Path(self.tmp.name)
        self.db = _ClosingDatabase(self.root / "npi.db")
        ensure_activity_schema(self.db.database_path)
        with self.db.connect() as conn:
            for uid, uname, name, role in (
                (1, "admin", "Admin One", "ADMIN"),
                (2, "owner1", "Owner One", "OWNER"),
                (3, "op1", "Operator One", "OPERATOR"),
                (4, "op2", "Operator Two", "OPERATOR"),
            ):
                conn.execute(
                    """
                    INSERT INTO users(
                        user_id, username, email, password_hash, display_name,
                        requested_role, approved_role, account_status, requested_at_utc
                    ) VALUES (?, ?, ?, 'hash', ?, ?, ?, 'ACTIVE', '2026-12-08T00:00:00Z')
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
            "3": _Actor(3, "OPERATOR", "Operator One", "op1"),
            "4": _Actor(4, "OPERATOR", "Operator Two", "op2"),
        }
        self.app = Flask(__name__)
        self.app.secret_key = "multi-tpl-test"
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

    def test_inspector_on_real_sample_workbooks_and_generic_form(self):
        sample_a = Path("Form mẫu đo chipping hàng bình thường.xlsx")
        sample_b = Path("KG66Z1DX-08(6-8mm-s).xlsx")
        self.assertTrue(sample_a.is_file(), "Sample A missing")
        self.assertTrue(sample_b.is_file(), "Sample B missing")

        res_a = inspect_excel_template(sample_a)
        self.assertEqual(res_a["summary"]["metadataCount"], 6)
        self.assertEqual(res_a["summary"]["xColumnCount"], 4)
        self.assertGreaterEqual(res_a["summary"]["dataTableCount"], 4)
        self.assertGreaterEqual(res_a["summary"]["formulaTableCount"], 5)

        res_b = inspect_excel_template(sample_b)
        self.assertEqual(res_b["summary"]["metadataCount"], 6)
        self.assertEqual(res_b["summary"]["xColumnCount"], 4)
        sheet_names_b = [s["sheetName"] for s in res_b["sheets"]]
        self.assertIn("PHOTO", sheet_names_b)
        photo_sheet = [s for s in res_b["sheets"] if s["sheetName"] == "PHOTO"][0]
        self.assertEqual(photo_sheet["sheetType"], "image_sheet")

        # Generic flat workbook with metadata block, X/Y columns, formula column, ignore col
        flat_path = self.root / "flat.xlsx"
        flat_path.write_bytes(
            _xlsx_bytes([
                ["Lot ID", "LOT-99"],
                ["Machine", "WB-01"],
                [],
                ["Unit_ID", "Ball_Shear", "Delta", "Remarks"],
                [1, 45.2, "=B5-40", "ok"],
                [2, 46.1, "=B6-40", "ok"],
            ])
        )
        res_flat = inspect_excel_template(flat_path)
        self.assertGreaterEqual(res_flat["summary"]["metadataCount"], 2)
        tables = res_flat["sheets"][0]["tables"]
        self.assertEqual(len(tables), 1)
        axes = {c["label"]: c["axis"] for c in tables[0]["columns"]}
        self.assertEqual(axes["Unit_ID"], "X")
        self.assertEqual(axes["Ball_Shear"], "Y")
        self.assertEqual(axes["Delta"], "FORMULA")
        self.assertEqual(axes["Remarks"], "IGNORE")

    def test_multi_template_upload_inspection_edit_request_selection_and_multi_file_submit(self):
        owner = self._client_as(2)
        admin = self._client_as(1)
        op1 = self._client_as(3)
        op2 = self._client_as(4)

        form1_bytes = _xlsx_bytes([
            ["Lot", ""],
            [],
            ["No.", "KERF_W", "Remark"],
            [1, 10.2, ""],
        ])
        form2_bytes = _xlsx_bytes([
            ["Wafer", ""],
            [],
            ["Point", "SHEAR_GF", "AvgFormula"],
            [1, 55.0, "=AVERAGE(B4:B4)"],
        ])

        # Owner uploads 2 templates at once for APM16 / WIRE_BOND
        up_res = owner.post(
            "/api/admin/process-templates",
            data={
                "productCode": "APM16",
                "processCode": "WIRE_BOND",
                "multi": "1",
                "templateName": "Bond Form",
                "files": [
                    (BytesIO(form1_bytes), "bond_form_a.xlsx"),
                    (BytesIO(form2_bytes), "bond_form_b.xlsx"),
                ],
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(up_res.status_code, 201)
        created_tpls = up_res.get_json()["templates"]
        self.assertEqual(len(created_tpls), 2)
        tid1 = created_tpls[0]["templateId"]
        tid2 = created_tpls[1]["templateId"]

        # Admin also uploads a 3rd template
        admin_up = admin.post(
            "/api/admin/process-templates",
            data={
                "productCode": "APM16",
                "processCode": "WIRE_BOND",
                "multi": "1",
                "templateName": "Extra Pull Form",
                "files": (BytesIO(form1_bytes), "pull_extra.xlsx"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(admin_up.status_code, 201)
        tid3 = admin_up.get_json()["template"]["templateId"]

        # Inspect & edit tid1 structure (and reject Operator from editing inspection or invalid traversal ID)
        insp_get = owner.get(f"/api/admin/process-templates/APM16/WIRE_BOND/{tid1}/inspection")
        self.assertEqual(insp_get.status_code, 200)
        inspection = insp_get.get_json()["template"]["inspection"]
        inspection["sheets"][0]["tables"][0]["columns"][1]["axis"] = "X"

        self.assertEqual(
            op1.put(
                f"/api/admin/process-templates/APM16/WIRE_BOND/{tid1}/inspection",
                json={"inspection": inspection},
            ).status_code,
            403,
        )
        self.assertEqual(
            owner.get("/api/admin/process-templates/APM16/WIRE_BOND/bad..id/inspection").status_code,
            400,
        )

        insp_put = owner.put(
            f"/api/admin/process-templates/APM16/WIRE_BOND/{tid1}/inspection",
            json={"templateName": "Renamed Bond Form", "inspection": inspection},
        )
        self.assertEqual(insp_put.status_code, 200)
        self.assertEqual(insp_put.get_json()["template"]["templateName"], "Renamed Bond Form")

        # Delete tid3 while tid1 & tid2 remain
        self.assertEqual(op1.delete(f"/api/admin/process-templates/APM16/WIRE_BOND/{tid3}").status_code, 403)
        self.assertEqual(admin.delete(f"/api/admin/process-templates/APM16/WIRE_BOND/{tid3}").status_code, 200)

        avail = owner.get("/api/process-templates/APM16/WIRE_BOND/availability").get_json()
        self.assertTrue(avail["available"])
        self.assertEqual(len(avail["templates"]), 2)

        # Create request selecting BOTH tid1 and tid2
        create_res = owner.post(
            "/api/request-groups",
            json={
                "packageCode": "APM",
                "productCode": "APM16",
                "productName": "APM16",
                "lotId": "LOT-MT-1",
                "quantity": 10,
                "assignedOperatorUserIds": [3],
                "build": "Qual",
                "priority": "High",
                "dueDate": "2026-12-20",
                "processes": [{
                    "processCode": "WIRE_BOND",
                    "processName": "Wire Bond",
                    "requiresExcel": True,
                    "templateIds": [tid1, tid2],
                    "items": [{"DataCode": "KERF_W", "DataName": "Kerf Width"}],
                }],
            },
        )
        self.assertEqual(create_res.status_code, 201, create_res.get_json())
        group_id = create_res.get_json()["groupId"]
        req_id = create_res.get_json()["requestIds"][0]

        detail_op = op1.get(f"/api/request-groups/{group_id}").get_json()
        sel_tpls = detail_op["processes"][0]["selected_templates"]
        self.assertEqual([t["id"] for t in sel_tpls], [tid1, tid2])

        # Operator uploads 3 files (2 xlsx + 1 txt), removes 1 draft file, submits 2 remaining files together
        up_files = op1.post(
            f"/api/requests/{req_id}/upload",
            data={
                "files": [
                    (BytesIO(form1_bytes), "run1.xlsx"),
                    (BytesIO(form2_bytes), "run2.xlsx"),
                    (BytesIO(b"operator notes"), "notes.txt"),
                ]
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(up_files.status_code, 201, up_files.get_json())
        active_subs = up_files.get_json()["activeSubmissions"]
        self.assertEqual(len(active_subs), 3)

        sub_ids = [s["submission_id"] for s in active_subs]
        # Unassigned op2 cannot delete
        self.assertEqual(op2.delete(f"/api/submissions/{sub_ids[2]}").status_code, 403)
        # Op1 removes notes.txt
        del_sub = op1.delete(f"/api/submissions/{sub_ids[2]}")
        self.assertEqual(del_sub.status_code, 200)
        self.assertEqual(len(del_sub.get_json()["activeSubmissions"]), 2)

        # Before submit, Owner sees 0 active submissions in request detail
        owner_before = owner.get(f"/api/request-groups/{group_id}").get_json()
        self.assertEqual(owner_before["processes"][0]["submissions"], [])

        # Submit remaining 2 files via group submit
        submit_res = op1.post(f"/api/request-groups/{group_id}/submit", json={})
        self.assertEqual(submit_res.status_code, 200, submit_res.get_json())
        self.assertEqual(submit_res.get_json()["status"], "PENDING_REVIEW")

        # Assigned operator can remove/replace submitted files while PENDING_REVIEW; unassigned op2 cannot
        self.assertEqual(op2.delete(f"/api/submissions/{sub_ids[0]}").status_code, 403)
        del_submitted = op1.delete(f"/api/submissions/{sub_ids[0]}")
        self.assertEqual(del_submitted.status_code, 200)
        self.assertEqual([s["submission_id"] for s in del_submitted.get_json()["activeSubmissions"]], [sub_ids[1]])

        # Owner now sees the remaining submitted file
        owner_after = owner.get(f"/api/request-groups/{group_id}").get_json()
        self.assertEqual(len(owner_after["processes"][0]["submissions"]), 1)

        # Removing after Owner approval is forbidden (409)
        self.assertEqual(owner.post(f"/api/request-groups/{group_id}/review", json={"decision": "APPROVED"}).status_code, 200)
        self.assertEqual(op1.delete(f"/api/submissions/{sub_ids[1]}").status_code, 409)

    def test_template_visibility_is_strictly_per_process_even_within_same_group(self):
        owner = self._client_as(2)
        form_bytes = _xlsx_bytes([["No.", "KERF_W"], [1, 12.3]])

        up_res = owner.post(
            "/api/admin/process-templates",
            data={
                "productCode": "APM16",
                "processCode": "WAFER_SAW_WASH",
                "multi": "1",
                "templateName": "Wafer Saw Only",
                "files": (BytesIO(form_bytes), "saw_only.xlsx"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(up_res.status_code, 201)

        saw_avail = owner.get("/api/process-templates/APM16/WAFER_SAW_WASH/availability").get_json()
        self.assertTrue(saw_avail["available"])
        self.assertEqual(len(saw_avail["templates"]), 1)

        # Sibling process in WAFER_SAW group (AOI_POST_SAW) must NOT inherit template
        aoi_avail = owner.get("/api/process-templates/APM16/AOI_POST_SAW/availability").get_json()
        self.assertFalse(aoi_avail["available"])
        self.assertEqual(aoi_avail["templates"], [])

    def test_auto_analysis_extracts_metadata_merged_headers_x_axes_and_respects_saved_override(self):
        owner = self._client_as(2)
        op1 = self._client_as(3)
        op2 = self._client_as(4)

        def _build_wb_bytes(with_data):
            wb = Workbook()
            ws = wb.active
            ws.title = "InspectData"
            ws["A1"] = "Lot ID:"
            ws["B1"] = "LOT-AUTO-1" if with_data else ""
            ws["A2"] = "Device:"
            ws["B2"] = "DEV-A1" if with_data else ""
            ws["A3"] = "Operator:"
            ws["B3"] = "Op One" if with_data else ""

            ws["A5"] = "Wafer"
            ws["B5"] = "Position"
            ws["C5"] = "Tool"
            ws["D5"] = "Measurement"
            ws["F5"] = "Remarks"
            ws["D6"] = "Width"
            ws["E6"] = "Height"
            ws.merge_cells("A5:A6")
            ws.merge_cells("B5:B6")
            ws.merge_cells("C5:C6")
            ws.merge_cells("D5:E5")
            ws.merge_cells("F5:F6")

            if with_data:
                data = [
                    ("W01", "Top", "SAW-A", 48.0, 18.5, "ok"),
                    (None, "Bot", "SAW-A", 50.0, True, "ok"),
                    ("W02", "Top", "SAW-B", 52.0, "nan", "ok"),
                    (None, "Bot", "SAW-B", 56.0, 21.0, "high"),
                ]
                for idx, row_vals in enumerate(data, start=7):
                    for col_idx, val in enumerate(row_vals, start=1):
                        ws.cell(idx, col_idx, val)
                ws.merge_cells("A7:A8")
                ws.merge_cells("A9:A10")

                ws["A11"] = "Min"
                ws["D11"] = "=MIN(D7:D10)"
                ws["A12"] = "Max"
                ws["D12"] = "=MAX(D7:D10)"
                ws["A13"] = "Ave"
                ws["D13"] = "=AVERAGE(D7:D10)"

            buf = BytesIO()
            wb.save(buf)
            wb.close()
            return buf.getvalue()

        tpl_bytes = _build_wb_bytes(with_data=False)
        tpl_path = self.root / "auto_tpl.xlsx"
        tpl_path.write_bytes(tpl_bytes)
        insp_tpl = inspect_excel_template(tpl_path)
        self.assertGreaterEqual(insp_tpl["summary"]["metadataCount"], 3)
        self.assertEqual(len(insp_tpl["sheets"][0]["tables"]), 1)
        tbl = insp_tpl["sheets"][0]["tables"][0]
        self.assertEqual(tbl["headerRows"], 2)
        self.assertEqual(
            [c["label"] for c in tbl["columns"]],
            ["Wafer", "Position", "Tool", "Measurement - Width", "Measurement - Height", "Remarks"],
        )

        up_tpl = owner.post(
            "/api/admin/process-templates",
            data={
                "productCode": "APM16",
                "processCode": "SAW_AUTO",
                "multi": "1",
                "templateName": "Auto Measure Template",
                "files": (BytesIO(tpl_bytes), "auto_tpl.xlsx"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(up_tpl.status_code, 201, up_tpl.get_json())
        tid = up_tpl.get_json()["template"]["templateId"]

        create_res = owner.post(
            "/api/request-groups",
            json={
                "packageCode": "APM",
                "productCode": "APM16",
                "productName": "APM16",
                "lotId": "LOT-AUTO-1",
                "quantity": 10,
                "assignedOperatorUserIds": [3],
                "build": "Qual",
                "priority": "High",
                "dueDate": "2026-12-20",
                "processes": [{
                    "processCode": "SAW_AUTO",
                    "processName": "Saw Auto",
                    "requiresExcel": True,
                    "templateIds": [tid],
                    "items": [
                        {"DataCode": "WIDTH", "DataName": "Width", "LSL": 45, "USL": 55, "StandardUnit": "um"},
                        {"DataCode": "HEIGHT", "DataName": "Height", "USL": 20, "StandardUnit": "um"},
                    ],
                }],
            },
        )
        self.assertEqual(create_res.status_code, 201, create_res.get_json())
        req_id = create_res.get_json()["requestIds"][0]

        sub_res = op1.post(
            f"/api/requests/{req_id}/upload",
            data={"files": (BytesIO(_build_wb_bytes(with_data=True)), "filled_auto.xlsx")},
            content_type="multipart/form-data",
        )
        self.assertEqual(sub_res.status_code, 201, sub_res.get_json())
        sid = sub_res.get_json()["submissionId"]

        # Unauthorized unassigned operator cannot inspect analysis
        self.assertEqual(op2.get(f"/api/submissions/{sid}/analysis").status_code, 403)

        ana_res = op1.get(f"/api/submissions/{sid}/analysis")
        self.assertEqual(ana_res.status_code, 200, ana_res.get_json())
        ana = ana_res.get_json()
        self.assertEqual(len(ana["sheets"]), 1)
        cols = ana["sheets"][0]["columns"]
        self.assertEqual([c["header"] for c in cols], ["Measurement - Width", "Measurement - Height"])

        width_col, height_col = cols[0], cols[1]
        self.assertEqual(width_col["values"], [48.0, 50.0, 52.0, 56.0])
        self.assertEqual(width_col["lsl"], 45.0)
        self.assertEqual(width_col["usl"], 55.0)
        self.assertEqual(width_col["outOfSpec"], 1)
        self.assertEqual([ax["column"] for ax in width_col["xAxes"]], ["Wafer", "Position", "Tool"])
        self.assertEqual(
            width_col["xHierarchyValues"],
            [
                ["W01", "Top", "SAW-A"],
                ["W01", "Bot", "SAW-A"],
                ["W02", "Top", "SAW-B"],
                ["W02", "Bot", "SAW-B"],
            ],
        )
        # Bool True and "nan" string are excluded; only finite numbers remain
        self.assertEqual(height_col["values"], [18.5, 21.0])
        self.assertEqual(height_col["outOfSpec"], 1)

        # Saved inspection override (mark Height as IGNORE) takes effect on analysis
        insp_data = owner.get(f"/api/admin/process-templates/APM16/SAW_AUTO/{tid}/inspection").get_json()["template"]["inspection"]
        for c in insp_data["sheets"][0]["tables"][0]["columns"]:
            if c["label"] == "Measurement - Height":
                c["axis"] = "IGNORE"
        put_res = owner.put(
            f"/api/admin/process-templates/APM16/SAW_AUTO/{tid}/inspection",
            json={"inspection": insp_data},
        )
        self.assertEqual(put_res.status_code, 200)

        ana_after = op1.get(f"/api/submissions/{sid}/analysis").get_json()
        self.assertEqual([c["header"] for c in ana_after["sheets"][0]["columns"]], ["Measurement - Width"])


if __name__ == "__main__":
    unittest.main()
