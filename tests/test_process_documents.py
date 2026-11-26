import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes.requirements import requirement_blueprint


class ProcessDocumentUser(UserMixin):
    account_status = "ACTIVE"

    def __init__(self, user_id, role, username=None):
        self.id = str(user_id)
        self.approved_role = role
        self.username = username or role.lower()
        self.display_name = username or role.title()


class ProcessDocumentTests(unittest.TestCase):
    def setUp(self):
        self.users = {
            "1": ProcessDocumentUser(1, "OWNER", "Owner One"),
            "2": ProcessDocumentUser(2, "OPERATOR", "Operator One"),
            "3": ProcessDocumentUser(3, "ADMIN", "Admin One"),
        }
        self.temporary_directory = tempfile.TemporaryDirectory(
            prefix="npi-process-documents-"
        )
        self.directory_patch = patch(
            "app.routes.requirements.PROCESS_DOCUMENT_DIRECTORY",
            Path(self.temporary_directory.name),
        )
        self.directory_patch.start()
        self.addCleanup(self.directory_patch.stop)
        self.addCleanup(self.temporary_directory.cleanup)

        app = Flask(__name__)
        app.secret_key = "process-documents-test"
        login_manager = LoginManager(app)
        login_manager.user_loader(
            lambda user_id: self.users.get(user_id)
        )
        app.register_blueprint(requirement_blueprint)
        self.client = app.test_client()

    def request_as(self, user_id, method, path, **kwargs):
        with self.client.session_transaction() as session:
            session["_user_id"] = str(user_id)
            session["_fresh"] = True
        return self.client.open(path, method=method, **kwargs)

    def upload_as(
        self,
        user_id,
        filename,
        content=b"test document",
        product="PRODUCT-1",
        process="PROCESS-1",
    ):
        return self.request_as(
            user_id,
            "POST",
            f"/api/process-documents/{product}/{process}",
            data={"file": (io.BytesIO(content), filename)},
            content_type="multipart/form-data",
        )

    def test_owner_uploads_and_operator_downloads_process_document(self):
        upload = self.upload_as(1, "Wash Instructions.pdf")
        self.assertEqual(upload.status_code, 201)
        self.assertEqual(upload.json["fileName"], "Wash_Instructions.pdf")
        self.assertEqual(upload.json["count"], 1)
        self.assertEqual(upload.json["document"]["uploadedBy"], "Owner One")

        info = self.request_as(
            2,
            "GET",
            "/api/process-documents/PRODUCT-1/PROCESS-1",
        )
        self.assertEqual(info.status_code, 200)
        self.assertTrue(info.json["available"])
        self.assertEqual(info.json["count"], 1)
        self.assertEqual(info.json["fileName"], "Wash_Instructions.pdf")
        self.assertEqual(len(info.json["documents"]), 1)
        doc_download_url = info.json["documents"][0]["downloadUrl"]

        download = self.request_as(2, "GET", doc_download_url)
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.data, b"test document")
        self.assertIn(
            "Wash_Instructions.pdf",
            download.headers["Content-Disposition"],
        )
        download.close()

        legacy_download = self.request_as(
            2,
            "GET",
            "/api/process-documents/PRODUCT-1/PROCESS-1/download",
        )
        self.assertEqual(legacy_download.status_code, 200)
        self.assertEqual(legacy_download.data, b"test document")
        legacy_download.close()

    def test_owner_can_upload_sequentially_and_delete_documents(self):
        first = self.upload_as(1, "first.pdf", b"first body")
        second = self.upload_as(1, "second.docx", b"second body")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(second.json["count"], 2)

        info = self.request_as(
            2,
            "GET",
            "/api/process-documents/PRODUCT-1/PROCESS-1",
        )
        self.assertEqual(info.status_code, 200)
        docs = info.json["documents"]
        self.assertEqual([doc["fileName"] for doc in docs], ["first.pdf", "second.docx"])

        first_dl = self.request_as(2, "GET", docs[0]["downloadUrl"])
        self.assertEqual(first_dl.status_code, 200)
        self.assertEqual(first_dl.data, b"first body")
        first_dl.close()

        second_dl = self.request_as(2, "GET", docs[1]["downloadUrl"])
        self.assertEqual(second_dl.status_code, 200)
        self.assertEqual(second_dl.data, b"second body")
        second_dl.close()

        # Operator & Admin cannot delete
        self.assertEqual(
            self.request_as(
                2,
                "DELETE",
                f"/api/process-documents/PRODUCT-1/PROCESS-1/{docs[0]['documentId']}",
            ).status_code,
            403,
        )
        self.assertEqual(
            self.request_as(
                3,
                "DELETE",
                f"/api/process-documents/PRODUCT-1/PROCESS-1/{docs[0]['documentId']}",
            ).status_code,
            403,
        )

        # Owner deletes first document; second remains intact
        deleted = self.request_as(
            1,
            "DELETE",
            f"/api/process-documents/PRODUCT-1/PROCESS-1/{docs[0]['documentId']}",
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json["count"], 1)
        self.assertEqual(deleted.json["documents"][0]["fileName"], "second.docx")

        missing_first = self.request_as(2, "GET", docs[0]["downloadUrl"])
        self.assertEqual(missing_first.status_code, 404)
        second_after = self.request_as(2, "GET", docs[1]["downloadUrl"])
        self.assertEqual(second_after.status_code, 200)
        self.assertEqual(second_after.data, b"second body")
        second_after.close()

        # Deleting again or using malformed id returns 404
        self.assertEqual(
            self.request_as(
                1,
                "DELETE",
                f"/api/process-documents/PRODUCT-1/PROCESS-1/{docs[0]['documentId']}",
            ).status_code,
            404,
        )
        self.assertEqual(
            self.request_as(
                1,
                "DELETE",
                "/api/process-documents/PRODUCT-1/PROCESS-1/invalid-id",
            ).status_code,
            404,
        )

    def test_deep_base_directory_stays_under_windows_path_limits(self):
        deep_base = (
            Path(self.temporary_directory.name)
            / ("nested_workspace_dir_" * 4)
            / "storage"
            / "process_documents"
        )
        with patch("app.routes.requirements.PROCESS_DOCUMENT_DIRECTORY", deep_base):
            upload = self.upload_as(
                1,
                "Dat_Truong_Presentation_Final.pptx",
                b"pptx-bytes",
                product="AHPM4_SIC_VERY_LONG_PRODUCT",
                process="WAFER_SAW_WASH_PROCESS",
            )
            self.assertEqual(upload.status_code, 201)
            stored_files = list(deep_base.rglob("*.bin"))
            self.assertEqual(len(stored_files), 1)
            relative_len = len(str(stored_files[0].relative_to(deep_base)))
            self.assertLess(relative_len, 45)

    def test_legacy_single_document_directory_migrates_automatically(self):
        product_key = hashlib.sha256(b"PRODUCT-LEGACY").hexdigest()
        process_key = hashlib.sha256(b"PROCESS-LEGACY").hexdigest()
        legacy_dir = Path(self.temporary_directory.name) / product_key / process_key
        legacy_dir.mkdir(parents=True, exist_ok=True)
        (legacy_dir / "process-document").write_bytes(b"legacy content")
        (legacy_dir / "metadata.json").write_text(
            json.dumps({"fileName": "legacy_guide.pdf", "storedName": "process-document"}),
            encoding="utf-8",
        )

        info = self.request_as(
            2,
            "GET",
            "/api/process-documents/PRODUCT-LEGACY/PROCESS-LEGACY",
        )
        self.assertEqual(info.status_code, 200)
        self.assertTrue(info.json["available"])
        self.assertEqual(info.json["count"], 1)
        doc = info.json["documents"][0]
        self.assertEqual(doc["fileName"], "legacy_guide.pdf")

        dl = self.request_as(2, "GET", doc["downloadUrl"])
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(dl.data, b"legacy content")
        dl.close()

        deleted = self.request_as(
            1,
            "DELETE",
            f"/api/process-documents/PRODUCT-LEGACY/PROCESS-LEGACY/{doc['documentId']}",
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json["count"], 0)

    def test_process_documents_are_separate_and_accept_any_file_type(self):
        missing = self.request_as(
            2,
            "GET",
            "/api/process-documents/PRODUCT-1/PROCESS-2",
        )
        self.assertFalse(missing.json["available"])
        self.assertEqual(missing.json["count"], 0)
        upload = self.upload_as(1, "script.exe")
        self.assertEqual(upload.status_code, 201)
        self.assertEqual(upload.json["fileName"], "script.exe")

        info = self.request_as(
            2,
            "GET",
            "/api/process-documents/PRODUCT-1/PROCESS-1",
        )
        self.assertTrue(info.json["available"])

    def test_only_owner_can_upload_and_only_owner_or_operator_can_access(self):
        self.assertEqual(self.upload_as(2, "guide.pdf").status_code, 403)
        self.assertEqual(self.upload_as(3, "guide.pdf").status_code, 403)
        self.assertEqual(
            self.request_as(
                3,
                "GET",
                "/api/process-documents/PRODUCT-1/PROCESS-1",
            ).status_code,
            403,
        )


if __name__ == "__main__":
    unittest.main()
