import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes.admin import admin_blueprint


class AdminDownloadUser(UserMixin):
    account_status = "ACTIVE"

    def __init__(self, user_id, role):
        self.id = str(user_id)
        self.approved_role = role


class AdminRequirementDownloadTests(unittest.TestCase):
    def setUp(self):
        self.users = {
            "1": AdminDownloadUser(1, "ADMIN"),
            "2": AdminDownloadUser(2, "OWNER"),
        }
        self.temp_dir = tempfile.TemporaryDirectory(
            prefix="npi-admin-req-downloads-"
        )
        root = Path(self.temp_dir.name)
        self.legacy_active = root / "active" / "npi_collection_library.xlsx"
        self.legacy_archive = root / "archive"
        self.staging_dir = root / "staging"
        self.product_active = root / "products"
        self.product_archive = root / "product-archives"
        for directory in (
            self.legacy_active.parent,
            self.legacy_archive,
            self.staging_dir,
            self.product_active,
            self.product_archive / "b1t-igbt",
        ):
            directory.mkdir(parents=True, exist_ok=True)

        self.legacy_active.write_bytes(b"LEGACY_GLOBAL_WORKBOOK")
        (self.product_active / "b1t-igbt.xlsx").write_bytes(
            b"LATEST_B1T_IGBT_WORKBOOK"
        )
        (self.product_active / "OTHER_PROD.xlsx").write_bytes(
            b"OTHER_PROD_WORKBOOK"
        )
        (
            self.product_archive / "b1t-igbt" / "20261120_b1t-igbt.xlsx"
        ).write_bytes(b"ARCHIVED_B1T_IGBT_WORKBOOK")

        patches = [
            patch("app.routes.admin_libraries.ACTIVE_FILE_PATH", self.legacy_active),
            patch("app.routes.admin_libraries.ARCHIVE_DIRECTORY", self.legacy_archive),
            patch(
                "app.routes.admin_libraries.PRODUCT_ACTIVE_DIRECTORY",
                self.product_active,
            ),
            patch(
                "app.routes.admin_libraries.PRODUCT_ARCHIVE_DIRECTORY",
                self.product_archive,
            ),
            patch(
                "src.requirement_file_manager.ACTIVE_DIRECTORY",
                self.legacy_active.parent,
            ),
            patch(
                "src.requirement_file_manager.ARCHIVE_DIRECTORY",
                self.legacy_archive,
            ),
            patch(
                "src.requirement_file_manager.STAGING_DIRECTORY",
                self.staging_dir,
            ),
            patch(
                "src.requirement_file_manager.PRODUCT_ACTIVE_DIRECTORY",
                self.product_active,
            ),
            patch(
                "src.requirement_file_manager.PRODUCT_ARCHIVE_DIRECTORY",
                self.product_archive,
            ),
        ]
        for active_patch in patches:
            active_patch.start()
            self.addCleanup(active_patch.stop)
        self.addCleanup(self.temp_dir.cleanup)

        app = Flask(__name__)
        app.secret_key = "admin-requirement-download-test"
        login_manager = LoginManager(app)
        login_manager.user_loader(lambda user_id: self.users.get(user_id))
        app.register_blueprint(admin_blueprint)
        self.client = app.test_client()

    def request_as(self, user_id, method, path):
        with self.client.session_transaction() as session:
            session["_user_id"] = str(user_id)
            session["_fresh"] = True
        return self.client.open(path, method=method)

    def get_as(self, user_id, path):
        return self.request_as(user_id, "GET", path)

    def test_product_download_serves_product_workbook_not_legacy_file(self):
        response = self.get_as(
            1,
            "/api/admin/requirements/active/download?productCode=b1t-igbt",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"LATEST_B1T_IGBT_WORKBOOK")
        self.assertIn("b1t-igbt.xlsx", response.headers["Content-Disposition"])
        self.assertEqual(response.headers.get("Cache-Control"), "no-store")
        response.close()

        other = self.get_as(
            1,
            "/api/admin/requirements/active/download?productCode=OTHER_PROD",
        )
        self.assertEqual(other.status_code, 200)
        self.assertEqual(other.data, b"OTHER_PROD_WORKBOOK")
        other.close()

        legacy = self.get_as(1, "/api/admin/requirements/active/download")
        self.assertEqual(legacy.status_code, 200)
        self.assertEqual(legacy.data, b"LEGACY_GLOBAL_WORKBOOK")
        legacy.close()

    def test_archive_download_and_admin_role_guard(self):
        archived = self.get_as(
            1,
            "/api/admin/requirements/archive/20261120_b1t-igbt.xlsx/download?productCode=b1t-igbt",
        )
        self.assertEqual(archived.status_code, 200)
        self.assertEqual(archived.data, b"ARCHIVED_B1T_IGBT_WORKBOOK")
        self.assertEqual(archived.headers.get("Cache-Control"), "no-store")
        archived.close()

        forbidden = self.get_as(
            2,
            "/api/admin/requirements/active/download?productCode=b1t-igbt",
        )
        self.assertEqual(forbidden.status_code, 403)

    def test_delete_active_product_requirement_archives_and_removes_active_file(self):
        self.assertEqual(
            self.request_as(
                2,
                "DELETE",
                "/api/admin/requirements/active?productCode=b1t-igbt",
            ).status_code,
            403,
        )
        self.assertEqual(
            self.request_as(
                1,
                "DELETE",
                "/api/admin/requirements/active",
            ).status_code,
            400,
        )
        self.assertEqual(
            self.request_as(
                1,
                "DELETE",
                "/api/admin/requirements/active?productCode=MISSING",
            ).status_code,
            404,
        )

        before_status = self.get_as(1, "/api/admin/requirements/status")
        self.assertEqual(before_status.status_code, 200)
        self.assertEqual(before_status.headers.get("Cache-Control"), "no-store")
        self.assertEqual(
            {item["productCode"] for item in before_status.json["productFiles"]},
            {"OTHER_PROD", "b1t-igbt"},
        )

        deleted = self.request_as(
            1,
            "DELETE",
            "/api/admin/requirements/active?productCode=b1t-igbt",
        )
        self.assertEqual(deleted.status_code, 200)
        archived_name = deleted.json["requirementFile"]["archivedFileName"]
        self.assertFalse((self.product_active / "b1t-igbt.xlsx").exists())
        self.assertTrue((self.product_active / "OTHER_PROD.xlsx").exists())
        archived_backup = self.product_archive / "b1t-igbt" / archived_name
        self.assertTrue(archived_backup.is_file())
        self.assertEqual(archived_backup.read_bytes(), b"LATEST_B1T_IGBT_WORKBOOK")

        after_status = self.get_as(1, "/api/admin/requirements/status")
        self.assertEqual(after_status.status_code, 200)
        self.assertEqual(
            [item["productCode"] for item in after_status.json["productFiles"]],
            ["OTHER_PROD"],
        )
        self.assertIn(
            archived_name,
            [item["fileName"] for item in after_status.json["archivedFiles"]],
        )

        after_delete = self.get_as(
            1,
            "/api/admin/requirements/active/download?productCode=b1t-igbt",
        )
        self.assertEqual(after_delete.status_code, 404)


if __name__ == "__main__":
    unittest.main()
