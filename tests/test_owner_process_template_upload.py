import io
import unittest
from unittest.mock import patch

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes.admin import admin_blueprint


class TemplateUploadUser(UserMixin):
    account_status = "ACTIVE"

    def __init__(self, user_id, role):
        self.id = str(user_id)
        self.approved_role = role
        self.display_name = f"User {user_id}"


class OwnerProcessTemplateUploadTests(unittest.TestCase):
    def setUp(self):
        self.users = {
            "1": TemplateUploadUser(1, "OWNER"),
            "2": TemplateUploadUser(2, "OPERATOR"),
            "3": TemplateUploadUser(3, "ADMIN"),
        }
        app = Flask(__name__)
        app.secret_key = "owner-process-template-upload-test"
        login_manager = LoginManager(app)
        login_manager.user_loader(
            lambda user_id: self.users.get(user_id)
        )
        app.register_blueprint(admin_blueprint)
        self.client = app.test_client()
        self.save_template_patch = patch(
            "app.routes.admin_templates.save_template",
            return_value={"productCode": "PRODUCT-1"},
        )
        self.list_templates_patch = patch(
            "app.routes.admin_templates.list_templates",
            return_value=[{"productCode": "PRODUCT-1", "processCode": "PROCESS-1"}],
        )
        self.delete_template_patch = patch(
            "app.routes.admin_templates.delete_template",
            return_value=True,
        )
        self.current_name_patch = patch(
            "app.routes.admin_templates.current_admin_name",
            return_value="Test User",
        )
        self.save_template = self.save_template_patch.start()
        self.list_templates = self.list_templates_patch.start()
        self.delete_template = self.delete_template_patch.start()
        self.current_name_patch.start()
        self.addCleanup(self.current_name_patch.stop)
        self.addCleanup(self.delete_template_patch.stop)
        self.addCleanup(self.list_templates_patch.stop)
        self.addCleanup(self.save_template_patch.stop)

    def _login(self, user_id):
        with self.client.session_transaction() as session:
            session["_user_id"] = str(user_id)
            session["_fresh"] = True

    def upload_as(self, user_id, filename="template.xlsx"):
        self._login(user_id)
        return self.client.post(
            "/api/admin/process-templates",
            data={
                "productCode": "PRODUCT-1",
                "processCode": "PROCESS-1",
                "file": (io.BytesIO(b"workbook"), filename),
            },
            content_type="multipart/form-data",
        )

    def test_owner_can_upload_excel_process_template(self):
        response = self.upload_as(1)

        self.assertEqual(response.status_code, 201)
        self.save_template.assert_called_once()
        self.assertEqual(self.save_template.call_args.args[1:], (
            "PRODUCT-1",
            "PROCESS-1",
            "Test User",
        ))

    def test_operator_cannot_upload_process_template(self):
        response = self.upload_as(2)

        self.assertEqual(response.status_code, 403)
        self.save_template.assert_not_called()

    def test_owner_and_admin_can_list_and_delete_templates_but_operator_cannot(self):
        for user_id in (1, 3):
            self._login(user_id)
            list_res = self.client.get("/api/admin/process-templates")
            self.assertEqual(list_res.status_code, 200)
            self.assertEqual(len(list_res.get_json()["templates"]), 1)

            del_res = self.client.delete("/api/admin/process-templates/PRODUCT-1/PROCESS-1")
            self.assertEqual(del_res.status_code, 200)
            self.delete_template.assert_called_with("PRODUCT-1", "PROCESS-1")

        self.delete_template.reset_mock()
        self._login(2)
        self.assertEqual(self.client.get("/api/admin/process-templates").status_code, 403)
        self.assertEqual(self.client.delete("/api/admin/process-templates/PRODUCT-1/PROCESS-1").status_code, 403)
        self.assertEqual(self.client.post(
            "/api/process-templates/preview-draft",
            json={"productCode": "PRODUCT-1", "processCode": "PROCESS-1", "items": []},
        ).status_code, 403)
        self.assertEqual(
            self.client.get("/api/process-templates/PRODUCT-1/PROCESS-1/preview").status_code,
            403,
        )
        self.delete_template.assert_not_called()


if __name__ == "__main__":
    unittest.main()
