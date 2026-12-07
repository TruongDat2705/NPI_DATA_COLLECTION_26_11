from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
import sqlite3
import tempfile
import unittest

from unittest.mock import patch

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes import (
    admin_templates,
    request_groups,
    requests as requests_route,
    submissions as submissions_route,
)
from src.account_deletion import ensure_account_deletion_schema
from src.activity import ensure_activity_schema
import src.chipping_form_parser as chipping_form_parser
from src.chipping_form_parser import (
    get_fixed_template_profile,
    parse_chipping_workbook,
)
from src.excel_safety import safe_load_workbook
from src.request_engine import RequestEngine
from src.request_metadata_store import (
    load_group_metadata,
    load_request_metadata,
    save_group_metadata,
    save_request_metadata,
)
from src.session_management import ensure_session_management_schema
from src.submission_engine import SubmissionEngine
from src.supervised_runtime import schema_digest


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

ROOT = Path(__file__).resolve().parent.parent
FORM_STANDARD = ROOT / "Form mẫu đo chipping hàng bình thường.xlsx"
FORM_EXTENDED = ROOT / "KG66Z1DX-08(6-8mm-s).xlsx"


class ChippingActor(UserMixin):
    account_status = "ACTIVE"

    def __init__(self, user_id, role, name):
        self.id = str(user_id)
        self.user_id = user_id
        self.approved_role = role
        self.display_name = name
        self.username = name.lower().replace(" ", "-")


class ChippingFormParserAndFlowTests(unittest.TestCase):
    def test_parses_standard_reference_file_and_ignores_broken_summary_formulas(self):
        wb = safe_load_workbook(FORM_STANDARD, allow_macros=False, data_only=True, read_only=False)
        try:
            parsed = parse_chipping_workbook(
                wb,
                request_items=[
                    {"data_code": "TOP_SIDE_CHIPPING", "data_name": "Top Side Chipping", "usl": "20", "standard_unit": "um"},
                    {"data_code": "BACK_SIDE_CHIPPING", "data_name": "Back Side Chipping", "usl": "18", "standard_unit": "um"},
                ],
                expected_template_profile="CHIPPING_BACKSIDE_LENGTH",
            )
        finally:
            wb.close()

        summary = parsed["chippingSummary"]
        self.assertEqual(summary["detectedProfile"], "CHIPPING_STANDARD")
        self.assertTrue(any("Template mismatch" in w for w in parsed["warnings"]))
        # Top Side max is 15.71 (CH2 No. 7), PASS vs USL 20
        top = summary["highlights"]["topSide"]
        self.assertAlmostEqual(top["max"], 15.71, places=2)
        self.assertEqual(top["maxChannel"], "CH2")
        self.assertEqual(top["maxSampleNo"], 7)
        self.assertEqual(top["verdict"], "PASS")
        # Back Side max is 20.9 (CH2 No. 25), FAIL vs USL 18 -> overall FAIL
        back = summary["highlights"]["backSide"]
        self.assertAlmostEqual(back["max"], 20.9, places=2)
        self.assertEqual(back["maxChannel"], "CH2")
        self.assertEqual(back["maxSampleNo"], 25)
        self.assertEqual(back["verdict"], "FAIL")
        self.assertIsNone(summary["highlights"]["backSideLength"])
        self.assertEqual(summary["overallVerdict"], "FAIL")
        self.assertEqual(summary["formMetadata"]["bladeThickness"]["limit"], 27.5)
        self.assertEqual(summary["formMetadata"]["scribeLaneRemain"]["value"], "5um")

    def test_parses_extended_backside_length_file_and_photo_sheet(self):
        wb = safe_load_workbook(FORM_EXTENDED, allow_macros=False, data_only=True, read_only=False)
        try:
            parsed = parse_chipping_workbook(
                wb,
                expected_template_profile="CHIPPING_BACKSIDE_LENGTH",
                submission_id="SUB-123",
            )
        finally:
            wb.close()

        summary = parsed["chippingSummary"]
        self.assertEqual(parsed["warnings"], [])
        self.assertEqual(summary["sheetName"], "KG66Z1DX-08(6-8mm-s)")
        self.assertEqual(summary["detectedProfile"], "CHIPPING_BACKSIDE_LENGTH")
        self.assertAlmostEqual(summary["highlights"]["topSide"]["max"], 5.74, places=2)
        self.assertAlmostEqual(summary["highlights"]["backSide"]["max"], 6.94, places=2)
        self.assertAlmostEqual(summary["highlights"]["backSideLength"]["max"], 70.61, places=2)
        self.assertEqual(summary["overallVerdict"], "PASS")
        self.assertEqual(len(summary["photos"]), 6)
        self.assertTrue(
            all(p["imageUrl"].startswith("/api/submissions/SUB-123/preview/images/") for p in summary["photos"])
        )

    def test_sqlite_schema_invariant_for_v1_1_13_compatibility(self):
        with tempfile.TemporaryDirectory(prefix="npi-schema-inv-") as tmp:
            db_path = Path(tmp) / "data" / "npi_requests.db"
            ensure_account_deletion_schema(db_path)
            ensure_activity_schema(db_path)
            ensure_session_management_schema(db_path)
            digest = schema_digest(db_path)
            self.assertTrue(
                digest.startswith("5f5f75ed"),
                f"Expected v1.1.13-compatible schema digest prefix 5f5f75ed, got {digest}",
            )
            conn = sqlite3.connect(db_path)
            try:
                for table in ("requests", "request_groups", "request_group_processes"):
                    cols = {
                        row[1]
                        for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
                    }
                    self.assertNotIn("laserscribe", cols)
                    self.assertNotIn("extra_fields_json", cols)
                    self.assertNotIn("template_profile", cols)
            finally:
                conn.close()

    def test_request_metadata_store_roundtrip_and_path_traversal_guard(self):
        with tempfile.TemporaryDirectory(prefix="npi-meta-store-") as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "data" / "npi_requests.db"
            saved_group = save_group_metadata(
                "REQ-20261207-GRP1",
                laserscribe="LS-88",
                extra_fields={"laserscribe": "LS-88"},
                process_profiles={"WAFER_SAW_WASH": "CHIPPING_STANDARD"},
                database_path=db_path,
            )
            self.assertIsNotNone(saved_group)
            self.assertTrue(
                saved_group.resolve().is_relative_to((tmp_path / "storage" / "request_metadata").resolve())
            )
            loaded_group = load_group_metadata("REQ-20261207-GRP1", database_path=db_path)
            self.assertEqual(loaded_group["laserscribe"], "LS-88")
            self.assertEqual(loaded_group["processProfiles"]["WAFER_SAW_WASH"], "CHIPPING_STANDARD")

            save_request_metadata(
                "REQ-20261207-CHILD1",
                laserscribe="LS-88",
                extra_fields={"laserscribe": "LS-88"},
                template_profile="CHIPPING_BACKSIDE_LENGTH",
                database_path=db_path,
            )
            loaded_req = load_request_metadata("REQ-20261207-CHILD1", database_path=db_path)
            self.assertEqual(loaded_req["laserscribe"], "LS-88")
            self.assertEqual(loaded_req["templateProfile"], "CHIPPING_BACKSIDE_LENGTH")

            for bad_id in ("", "../evil", "a/b", "a\\b", ".hidden"):
                with self.assertRaises(ValueError):
                    save_request_metadata(bad_id, laserscribe="X", database_path=db_path)
                with self.assertRaises(ValueError):
                    load_group_metadata(bad_id, database_path=db_path)

    def test_embedded_fixed_template_materialization_without_disk_assets(self):
        with tempfile.TemporaryDirectory(prefix="npi-embed-tpl-") as tmp:
            tmp_path = Path(tmp)
            with patch.object(
                chipping_form_parser,
                "FIXED_TEMPLATES_DIR",
                tmp_path / "missing_templates",
            ), patch.object(
                chipping_form_parser,
                "get_application_root",
                return_value=tmp_path,
            ):
                for code in ("CHIPPING_STANDARD", "CHIPPING_BACKSIDE_LENGTH"):
                    profile = get_fixed_template_profile(code)
                    self.assertIsNotNone(profile)
                    asset_path = profile["assetPath"]
                    self.assertTrue(asset_path.is_file())
                    self.assertTrue(
                        asset_path.resolve().is_relative_to((tmp_path / "storage" / "_fixed_templates").resolve())
                    )
                    wb = safe_load_workbook(asset_path, data_only=True, read_only=False)
                    try:
                        parsed = parse_chipping_workbook(wb, expected_template_profile=code)
                        self.assertIsNotNone(parsed)
                        self.assertEqual(parsed["chippingSummary"]["detectedProfile"], code)
                    finally:
                        wb.close()

    def test_end_to_end_template_download_submission_and_analysis(self):
        with tempfile.TemporaryDirectory(prefix="npi-chip-e2e-") as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "data" / "app.db"
            storage_dir = tmp_path / "storage" / "submissions"

            ensure_account_deletion_schema(db_path)
            ensure_activity_schema(db_path)
            ensure_session_management_schema(db_path)
            conn2 = sqlite3.connect(db_path)
            try:
                conn2.executemany(
                    """
                    INSERT INTO users (
                        user_id, username, email, password_hash, display_name,
                        requested_role, approved_role, account_status,
                        requested_at_utc, is_active
                    ) VALUES (?, ?, ?, 'x', ?, ?, ?, 'ACTIVE', '2026-01-01T00:00:00Z', 1)
                    """,
                    [
                        (11, "owner1", "o1@example.com", "Owner One", "OWNER", "OWNER"),
                        (21, "op1", "op1@example.com", "Operator One", "OPERATOR", "OPERATOR"),
                    ],
                )
                conn2.commit()
            finally:
                conn2.close()

            db = ClosingDatabase(db_path)
            engine = RequestEngine(db)
            sub_engine = SubmissionEngine(db, storage_dir)
            orig_req_db = requests_route.database
            orig_req_engine = requests_route.request_engine
            orig_sub_db = submissions_route.database
            orig_sub_engine = submissions_route.submission_engine
            try:
                requests_route.database = db
                requests_route.request_engine = engine
                request_groups.database = db
                request_groups.request_engine = engine
                submissions_route.database = db
                submissions_route.submission_engine = sub_engine

                users = {
                    "11": ChippingActor(11, "OWNER", "Owner One"),
                    "12": ChippingActor(12, "OWNER", "Other Owner"),
                    "21": ChippingActor(21, "OPERATOR", "Operator One"),
                    "22": ChippingActor(22, "OPERATOR", "Unassigned Operator"),
                }
                extra_conn = sqlite3.connect(db_path)
                try:
                    extra_conn.executemany(
                        """
                        INSERT INTO users (
                            user_id, username, email, password_hash, display_name,
                            requested_role, approved_role, account_status,
                            requested_at_utc, is_active
                        ) VALUES (?, ?, ?, 'x', ?, ?, ?, 'ACTIVE', '2026-01-01T00:00:00Z', 1)
                        """,
                        [
                            (12, "owner2", "o2@example.com", "Other Owner", "OWNER", "OWNER"),
                            (22, "op2", "op2@example.com", "Unassigned Operator", "OPERATOR", "OPERATOR"),
                        ],
                    )
                    extra_conn.commit()
                finally:
                    extra_conn.close()
                app = Flask(__name__)
                app.secret_key = "chipping-e2e"
                lm = LoginManager(app)
                lm.user_loader(lambda uid: users.get(uid))
                app.register_blueprint(requests_route.request_blueprint)
                app.register_blueprint(submissions_route.submission_blueprint)
                app.register_blueprint(admin_templates.admin_blueprint)
                client = app.test_client()

                def login(uid):
                    with client.session_transaction() as s:
                        s["_user_id"] = str(uid)
                        s["_fresh"] = True

                login(11)
                create_resp = client.post(
                    "/api/request-groups",
                    json={
                        "packageCode": "APM",
                        "productCode": "APM16",
                        "build": "Qual",
                        "priority": "High",
                        "laserscribe": "LS-999",
                        "assignedOperatorUserIds": [21],
                        "processes": [
                            {
                                "processCode": "WAFER_SAW_WASH",
                                "processName": "WAFER SAW WASH",
                                "requiresExcel": True,
                                "templateProfile": "CHIPPING_BACKSIDE_LENGTH",
                                "items": [
                                    {
                                        "DataCode": "BACK_SIDE_CHIPPING_LENGTH",
                                        "DataName": "Back Side Chipping Length",
                                        "DataType": "NUMBER",
                                        "USL": "60",
                                        "StandardUnit": "um",
                                    }
                                ],
                            }
                        ],
                    },
                )
                self.assertEqual(create_resp.status_code, 201, create_resp.get_json())
                group_id = create_resp.get_json()["groupId"]
                request_id = create_resp.get_json()["requestIds"][0]

                # Unassigned Operator & Other Owner blocked on availability with requestId (anti-IDOR)
                login(22)
                self.assertEqual(
                    client.get(
                        f"/api/process-templates/APM16/WAFER_SAW_WASH/availability?requestId={request_id}"
                    ).status_code,
                    403,
                )
                login(12)
                self.assertEqual(
                    client.get(
                        f"/api/process-templates/APM16/WAFER_SAW_WASH/availability?requestId={request_id}"
                    ).status_code,
                    403,
                )

                # Availability & Download fixed template for assigned Operator
                login(21)
                avail = client.get(
                    f"/api/process-templates/APM16/WAFER_SAW_WASH/availability?requestId={request_id}"
                )
                self.assertEqual(avail.status_code, 200)
                self.assertTrue(avail.get_json()["available"])
                self.assertEqual(avail.get_json()["templateProfile"], "CHIPPING_BACKSIDE_LENGTH")

                dl = client.get(
                    f"/api/process-templates/APM16/WAFER_SAW_WASH/download?requestId={request_id}"
                )
                try:
                    self.assertEqual(dl.status_code, 200)
                    self.assertGreater(len(dl.data), 10000)
                finally:
                    dl.close()

                # Upload real extended workbook and submit
                up = client.post(
                    f"/api/requests/{request_id}/upload",
                    data={"file": (BytesIO(FORM_EXTENDED.read_bytes()), "KG66Z1DX-08.xlsx")},
                    content_type="multipart/form-data",
                )
                self.assertEqual(up.status_code, 201)
                sub_id = up.get_json()["submissionId"]
                self.assertEqual(
                    client.post(
                        f"/api/request-groups/{group_id}/submit",
                        json={"expectedSubmissionIds": {request_id: sub_id}},
                    ).status_code,
                    200,
                )

                # Analysis detects FAIL vs USL=60 (Max Length 70.61), then Owner loosens to USL=80 -> PASS!
                login(11)
                ana1 = client.get(f"/api/submissions/{sub_id}/analysis").get_json()
                self.assertEqual(ana1["chippingSummary"]["overallVerdict"], "FAIL")
                img_resp = client.get(ana1["chippingSummary"]["photos"][0]["imageUrl"])
                self.assertEqual(img_resp.status_code, 200)

                self.assertEqual(
                    client.post(
                        f"/api/request-groups/{group_id}/processes/{request_id}/specs",
                        json={"items": [{"DataCode": "BACK_SIDE_CHIPPING_LENGTH", "USL": "80"}]},
                    ).status_code,
                    200,
                )
                ana2 = client.get(f"/api/submissions/{sub_id}/analysis").get_json()
                self.assertEqual(ana2["chippingSummary"]["overallVerdict"], "PASS")
            finally:
                requests_route.database = orig_req_db
                requests_route.request_engine = orig_req_engine
                request_groups.database = orig_req_db
                request_groups.request_engine = orig_req_engine
                submissions_route.database = orig_sub_db
                submissions_route.submission_engine = orig_sub_engine


if __name__ == "__main__":
    unittest.main()
