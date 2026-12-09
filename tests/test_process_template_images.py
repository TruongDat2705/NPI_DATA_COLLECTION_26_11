from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask
from flask_login import LoginManager, UserMixin
from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image as SpreadsheetImage
from PIL import Image
from werkzeug.datastructures import FileStorage

from app.routes.admin import admin_blueprint
from app.routes import admin_templates
import src.process_template_engine as template_engine
from src.process_template_engine import (
    add_request_items_to_template,
    delete_template,
    inspect_workbook,
    read_template_config,
    save_template,
    template_download_path,
    write_template_config,
)


class TemplateDownloadUser(UserMixin):
    account_status = "ACTIVE"

    def __init__(self, user_id="1", role="OWNER"):
        self.id = str(user_id)
        self.user_id = int(user_id) if str(user_id).isdigit() else 1
        self.approved_role = role


class ProcessTemplateImageTests(unittest.TestCase):
    def test_template_availability_endpoint_reports_uploaded_template(self):
        uploaded_workbook = Workbook()
        uploaded_workbook.active.append(["Lot", "Value"])
        uploaded_bytes = BytesIO()
        uploaded_workbook.save(uploaded_bytes)
        uploaded_workbook.close()

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                template_engine,
                "PROCESS_TEMPLATE_DIRECTORY",
                Path(directory),
            ):
                app = Flask(__name__)
                app.secret_key = "template-availability-test"
                login_manager = LoginManager(app)
                login_manager.user_loader(
                    lambda _user_id: TemplateDownloadUser()
                )
                app.register_blueprint(admin_blueprint)
                client = app.test_client()
                with client.session_transaction() as session:
                    session["_user_id"] = "1"
                    session["_fresh"] = True

                url = (
                    "/api/process-templates/PRODUCT/PROCESS/availability"
                )
                response = client.get(url)
                self.assertEqual(response.get_json()["available"], False)

                save_template(
                    FileStorage(
                        stream=BytesIO(uploaded_bytes.getvalue()),
                        filename="Process Template.xlsx",
                    ),
                    "PRODUCT",
                    "PROCESS",
                    "Admin",
                )
                response = client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_json()["available"], True)

    def test_download_preserves_the_uploaded_excel_workbook(self):
        uploaded_workbook = Workbook()
        uploaded_workbook.active.title = "Original Sheet"
        uploaded_workbook.active.append(["Lot", "Value"])
        uploaded_bytes = BytesIO()
        uploaded_workbook.save(uploaded_bytes)
        original_bytes = uploaded_bytes.getvalue()
        uploaded_workbook.close()

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                template_engine,
                "PROCESS_TEMPLATE_DIRECTORY",
                Path(directory),
            ):
                save_template(
                    FileStorage(
                        stream=BytesIO(original_bytes),
                        filename="Customer Template.xlsx",
                    ),
                    "PRODUCT",
                    "PROCESS",
                    "Admin",
                )
                download_path, download_name = template_download_path(
                    "PRODUCT",
                    "PROCESS",
                )

                self.assertEqual(download_name, "Customer Template.xlsx")
                self.assertEqual(download_path.read_bytes(), original_bytes)

                configured_path, _ = template_engine.template_paths(
                    "PRODUCT",
                    "PROCESS",
                )
                configured_workbook = load_workbook(configured_path)
                try:
                    self.assertIn("_AnalysisConfig", configured_workbook.sheetnames)
                finally:
                    configured_workbook.close()

    def test_download_endpoint_sends_original_filename_and_workbook(self):
        uploaded_workbook = Workbook()
        uploaded_workbook.active.title = "Original Sheet"
        uploaded_bytes = BytesIO()
        uploaded_workbook.save(uploaded_bytes)
        original_bytes = uploaded_bytes.getvalue()
        uploaded_workbook.close()

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                template_engine,
                "PROCESS_TEMPLATE_DIRECTORY",
                Path(directory),
            ):
                save_template(
                    FileStorage(
                        stream=BytesIO(original_bytes),
                        filename="Customer Template.xlsx",
                    ),
                    "PRODUCT",
                    "PROCESS",
                    "Admin",
                )
                app = Flask(__name__)
                app.secret_key = "template-download-test"
                login_manager = LoginManager(app)
                login_manager.user_loader(
                    lambda _user_id: TemplateDownloadUser()
                )
                app.register_blueprint(admin_blueprint)
                client = app.test_client()
                with client.session_transaction() as session:
                    session["_user_id"] = "1"
                    session["_fresh"] = True

                response = client.get(
                    "/api/process-templates/PRODUCT/PROCESS/download"
                )
                try:
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.data, original_bytes)
                    self.assertEqual(
                        response.mimetype,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                    self.assertIn(
                        "Customer Template.xlsx",
                        response.headers["Content-Disposition"],
                    )
                finally:
                    response.close()

    def test_request_download_adds_custom_data_as_y_axis_without_changing_master(self):
        uploaded_workbook = Workbook()
        worksheet = uploaded_workbook.active
        worksheet.title = "Measurements"
        worksheet.append(["LOT_ID", "KERF"])
        uploaded_bytes = BytesIO()
        uploaded_workbook.save(uploaded_bytes)
        original_bytes = uploaded_bytes.getvalue()
        uploaded_workbook.close()

        request_data = {
            "request_id": "REQ-TEST",
            "product_code": "PRODUCT",
            "process_code": "PROCESS",
            "created_by_user_id": 1,
            "items": [
                {"data_code": "KERF", "data_name": "Kerf width", "data_type": "NUMBER"},
                {
                    "data_code": "SPECIAL_1",
                    "data_name": "Special measurement",
                    "data_type": "NUMBER",
                    "lsl": 1,
                    "target": 5,
                    "usl": 9,
                    "standard_unit": "mm",
                },
            ],
        }

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                template_engine,
                "PROCESS_TEMPLATE_DIRECTORY",
                Path(directory),
            ):
                save_template(
                    FileStorage(
                        stream=BytesIO(original_bytes),
                        filename="Process Template.xlsx",
                    ),
                    "PRODUCT",
                    "PROCESS",
                    "Admin",
                )
                app = Flask(__name__)
                app.secret_key = "template-custom-data-test"
                login_manager = LoginManager(app)
                login_manager.user_loader(
                    lambda _user_id: TemplateDownloadUser()
                )
                app.register_blueprint(admin_blueprint)
                client = app.test_client()
                with client.session_transaction() as session:
                    session["_user_id"] = "1"
                    session["_fresh"] = True
                with patch.object(
                    admin_templates.request_engine,
                    "get",
                    return_value=request_data,
                ):
                    response = client.get(
                        "/api/process-templates/PRODUCT/PROCESS/download"
                        "?requestId=REQ-TEST"
                    )

                try:
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(
                        "Process Template_REQ-TEST.xlsx",
                        response.headers["Content-Disposition"],
                    )
                    workbook = load_workbook(BytesIO(response.data))
                    try:
                        self.assertEqual(
                            [cell.value for cell in workbook["Measurements"][1]],
                            ["LOT_ID", "KERF", "SPECIAL_1"],
                        )
                        custom_config = next(
                            row for row in workbook["_AnalysisConfig"].iter_rows(
                                min_row=2, values_only=True
                            )
                            if row[1] == "SPECIAL_1"
                        )
                        self.assertEqual(
                            (custom_config[0], custom_config[2], custom_config[4], custom_config[5]),
                            ("Measurements", "Y", "SPECIAL_1", "NUMBER"),
                        )
                    finally:
                        workbook.close()
                finally:
                    response.close()

                configured_path, _ = template_engine.template_paths(
                    "PRODUCT",
                    "PROCESS",
                )
                configured_workbook = load_workbook(configured_path)
                try:
                    self.assertEqual(
                        [cell.value for cell in configured_workbook["Measurements"][1]],
                        ["LOT_ID", "KERF"],
                    )
                finally:
                    configured_workbook.close()

    def test_channel_is_a_grouping_column_with_direction_validation(self):
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = "MEASUREMENT"
        worksheet.append([
            "LOT_ID",
            "WAFER_ID",
            "CHANNEL",
            "POSITION_ID",
            "KERF",
        ])

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wafer-saw-wash.xlsx"
            workbook.save(path)
            write_template_config(path)

            config = read_template_config(path)
            channel_config = next(
                row for row in config
                if row["ColumnName"] == "CHANNEL"
            )
            position_config = next(
                row for row in config
                if row["ColumnName"] == "POSITION_ID"
            )
            self.assertEqual(channel_config["Axis"], "X")
            self.assertEqual(channel_config["GroupBy"], "CHANNEL")
            self.assertEqual(position_config["Axis"], "X")

            saved_workbook = load_workbook(path)
            try:
                sheet = saved_workbook["MEASUREMENT"]
                self.assertIn("Channel 1 = horizontal", sheet["C1"].comment.text)
                channel_validation = next(
                    validation for validation in sheet.data_validations.dataValidation
                    if "C2:C1048576" in str(validation.sqref)
                )
                self.assertEqual(channel_validation.type, "list")
                self.assertEqual(channel_validation.formula1, '"1,2"')
            finally:
                saved_workbook.close()

    def test_images_sheet_is_not_treated_as_a_data_collection(self):
        image_buffer = BytesIO()
        Image.new("RGB", (4, 3), "blue").save(image_buffer, format="PNG")

        workbook = Workbook()
        data_sheet = workbook.active
        data_sheet.title = "Measurements"
        data_sheet.append(["Lot", "Value"])
        images_sheet = workbook.create_sheet("Images")
        images_sheet.add_image(
            SpreadsheetImage(BytesIO(image_buffer.getvalue())),
            "A1",
        )

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "template.xlsx"
            workbook.save(path)
            write_template_config(path)

            self.assertEqual(
                [sheet["name"] for sheet in inspect_workbook(path)],
                ["Measurements"],
            )
            config = read_template_config(path)
            self.assertTrue(config)
            self.assertTrue(all(row["SheetName"] == "Measurements" for row in config))

            saved_workbook = load_workbook(path)
            try:
                self.assertEqual(len(saved_workbook["Images"]._images), 1)
            finally:
                saved_workbook.close()

    def test_write_config_handles_die_id_remarks_and_per_sheet_x_levels(self):
        workbook = Workbook()
        measurement = workbook.active
        measurement.title = "MEASUREMENT"
        measurement.append(["LOT_ID", "UNIT_ID", "DIE_ID", "BLT", "REMARKS"])
        process_test = workbook.create_sheet("PROCESS_TEST")
        process_test.append(["LOT_ID", "STRIP_ID", "VISUAL_INSPECTION", "REMARKS"])

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "multi-sheet.xlsx"
            workbook.save(path)
            workbook.close()
            write_template_config(path)

            config = read_template_config(path)
            by_key = {(row["SheetName"], row["ColumnName"]): row for row in config}
            self.assertEqual(by_key[("MEASUREMENT", "DIE_ID")]["Axis"], "X")
            self.assertEqual(by_key[("MEASUREMENT", "DIE_ID")]["Level"], 3)
            self.assertEqual(by_key[("MEASUREMENT", "REMARKS")]["Axis"], "IGNORE")
            self.assertEqual(by_key[("PROCESS_TEST", "LOT_ID")]["Level"], 1)
            self.assertEqual(by_key[("PROCESS_TEST", "STRIP_ID")]["Level"], 2)
            self.assertEqual(by_key[("PROCESS_TEST", "REMARKS")]["Axis"], "IGNORE")

    def test_option_a_hides_unticked_y_and_styles_added_items_plus_preview_and_delete(self):
        image_buffer = BytesIO()
        Image.new("RGB", (6, 4), "red").save(image_buffer, format="PNG")

        master_wb = Workbook()
        meas = master_wb.active
        meas.title = "MEASUREMENT"
        meas.append(["LOT_ID", "KERF", "SIDEWALL", "REMARKS"])
        pt = master_wb.create_sheet("PROCESS_TEST")
        pt.append(["LOT_ID", "VISUAL_INSPECTION", "REMARKS"])
        images_sheet = master_wb.create_sheet("Images")
        images_sheet.add_image(SpreadsheetImage(BytesIO(image_buffer.getvalue())), "A1")
        master_bytes = BytesIO()
        master_wb.save(master_bytes)
        master_wb.close()

        users = {
            "1": TemplateDownloadUser("1", "OWNER"),
            "2": TemplateDownloadUser("2", "OPERATOR"),
        }
        request_data = {
            "request_id": "REQ-OPT-A",
            "product_code": "PRODUCT",
            "process_code": "PROCESS",
            "items": [
                {"data_code": "KERF", "data_name": "Kerf Width", "data_type": "NUMBER", "lsl": 10, "usl": 45, "standard_unit": "um"},
                {"data_code": "CUSTOM_NUM", "data_name": "Custom Measure", "data_type": "NUMBER", "target": 12, "standard_unit": "um"},
                {"data_code": "CUSTOM_PF", "data_name": "Custom Check", "data_type": "PASS_FAIL", "expected_value": "PASS"},
            ],
        }

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(template_engine, "PROCESS_TEMPLATE_DIRECTORY", Path(directory)):
                app = Flask(__name__)
                app.secret_key = "option-a-preview-delete-test"
                LoginManager(app).user_loader(lambda uid: users.get(uid))
                app.register_blueprint(admin_blueprint)
                client = app.test_client()

                # Draft preview before upload returns 404 (no auto-generation)
                with client.session_transaction() as session:
                    session["_user_id"] = "1"
                    session["_fresh"] = True
                missing_draft = client.post(
                    "/api/process-templates/preview-draft",
                    json={"productCode": "PRODUCT", "processCode": "PROCESS", "items": request_data["items"]},
                )
                self.assertEqual(missing_draft.status_code, 404)

                save_template(
                    FileStorage(stream=BytesIO(master_bytes.getvalue()), filename="Master.xlsx"),
                    "PRODUCT",
                    "PROCESS",
                    "Owner One",
                )

                # Draft preview with selected + custom items hides unticked Y columns and routes PASS_FAIL -> PROCESS_TEST
                draft_res = client.post(
                    "/api/process-templates/preview-draft",
                    json={"productCode": "PRODUCT", "processCode": "PROCESS", "items": request_data["items"]},
                )
                self.assertEqual(draft_res.status_code, 200)
                draft_json = draft_res.get_json()
                self.assertTrue(draft_json["isDraft"])
                self.assertEqual(draft_json["sheetName"], "MEASUREMENT")
                self.assertEqual(draft_json["rows"][0], ["LOT_ID", "KERF", "REMARKS", "CUSTOM_NUM"])
                self.assertEqual(draft_json["hiddenColumns"], ["SIDEWALL"])

                # Empty draft preview returns full master template + notice
                empty_draft = client.post(
                    "/api/process-templates/preview-draft",
                    json={"productCode": "PRODUCT", "processCode": "PROCESS", "items": []},
                )
                self.assertEqual(empty_draft.status_code, 200)
                self.assertTrue(empty_draft.get_json()["draftNotice"])
                self.assertEqual(empty_draft.get_json()["rows"][0], ["LOT_ID", "KERF", "SIDEWALL", "REMARKS"])

                # Verify Option A workbook styling + validation + untouched master on disk
                configured_path, _ = template_engine.template_paths("PRODUCT", "PROCESS")
                customized_io, changed = add_request_items_to_template(
                    configured_path, request_data["items"], product_code="PRODUCT"
                )
                self.assertTrue(changed)
                out_wb = load_workbook(customized_io)
                try:
                    self.assertTrue(out_wb["MEASUREMENT"].column_dimensions["C"].hidden)
                    self.assertFalse(out_wb["MEASUREMENT"].column_dimensions["D"].hidden)
                    self.assertEqual(out_wb["MEASUREMENT"]["E1"].value, "CUSTOM_NUM")
                    self.assertEqual(out_wb["MEASUREMENT"]["E1"].fill.fgColor.rgb, "FF174A70")
                    self.assertTrue(out_wb["PROCESS_TEST"].column_dimensions["B"].hidden)
                    self.assertEqual(out_wb["PROCESS_TEST"]["D1"].value, "CUSTOM_PF")
                    self.assertIn('"PASS,FAIL,OK,NG"', [v.formula1 for v in out_wb["PROCESS_TEST"].data_validations.dataValidation])
                    cfg = {(r[0], r[1]): r[2] for r in out_wb["_AnalysisConfig"].iter_rows(min_row=2, values_only=True)}
                    self.assertEqual(cfg[("MEASUREMENT", "SIDEWALL")], "IGNORE")
                    self.assertEqual(cfg[("PROCESS_TEST", "VISUAL_INSPECTION")], "IGNORE")
                    self.assertEqual(cfg[("MEASUREMENT", "CUSTOM_NUM")], "Y")
                    self.assertEqual(cfg[("PROCESS_TEST", "CUSTOM_PF")], "Y")
                finally:
                    out_wb.close()

                master_disk = load_workbook(configured_path)
                try:
                    self.assertEqual([c.value for c in master_disk["MEASUREMENT"][1]], ["LOT_ID", "KERF", "SIDEWALL", "REMARKS"])
                    self.assertFalse(master_disk["MEASUREMENT"].column_dimensions["C"].hidden)
                finally:
                    master_disk.close()

                # Images sheet preview + embedded image fetch
                images_preview = client.get("/api/process-templates/PRODUCT/PROCESS/preview?sheet=Images")
                self.assertEqual(images_preview.status_code, 200)
                self.assertEqual(len(images_preview.get_json()["images"]), 1)
                img_res = client.get("/api/process-templates/PRODUCT/PROCESS/preview/images/0?sheet=Images")
                try:
                    self.assertEqual(img_res.status_code, 200)
                    self.assertEqual(img_res.mimetype, "image/png")
                finally:
                    img_res.close()

                # Operator request-scoped preview checks Request access
                with client.session_transaction() as session:
                    session["_user_id"] = "2"
                    session["_fresh"] = True
                with patch.object(admin_templates.request_engine, "get", return_value=request_data):
                    with patch.object(admin_templates, "operator_can_access_request_files", return_value=False):
                        denied = client.get("/api/process-templates/PRODUCT/PROCESS/preview?requestId=REQ-OPT-A")
                        self.assertEqual(denied.status_code, 403)
                    with patch.object(admin_templates, "operator_can_access_request_files", return_value=True):
                        allowed = client.get("/api/process-templates/PRODUCT/PROCESS/preview?requestId=REQ-OPT-A")
                        self.assertEqual(allowed.status_code, 200)
                        self.assertEqual(allowed.get_json()["rows"][0], ["LOT_ID", "KERF", "REMARKS", "CUSTOM_NUM"])

                # Owner deletes uploaded template -> availability reverts to False
                with client.session_transaction() as session:
                    session["_user_id"] = "1"
                    session["_fresh"] = True
                del_res = client.delete("/api/admin/process-templates/PRODUCT/PROCESS")
                self.assertEqual(del_res.status_code, 200)
                avail = client.get("/api/process-templates/PRODUCT/PROCESS/availability").get_json()
                self.assertFalse(avail["available"])
                self.assertFalse(delete_template("PRODUCT", "PROCESS"))


if __name__ == "__main__":
    unittest.main()
