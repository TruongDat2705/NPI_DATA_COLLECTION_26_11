from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from flask import Flask
from flask_login import LoginManager, UserMixin
from openpyxl import Workbook
from PIL import Image

from app.routes import submissions as submissions_route
from src.activity import ensure_activity_schema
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

    def __init__(self, user_id, role, name):
        self.id = str(user_id)
        self.user_id = user_id
        self.approved_role = role
        self.display_name = name


def _xlsx_bytes():
    wb = Workbook()
    ws = wb.active
    ws.append(["DATA_A"])
    ws.append([1.23])
    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _png_bytes():
    buf = BytesIO()
    Image.new("RGB", (12, 8), color=(20, 90, 180)).save(buf, format="PNG")
    return buf.getvalue()


def _docx_bytes():
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/>'
            "</Types>",
        )
        archive.writestr("_rels/.rels", "<Relationships/>")
        archive.writestr("word/document.xml", "<w:document/>")
    return buf.getvalue()


class MultiFileSubmissionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="npi-multifile-")
        self.root = Path(self.tmp.name)
        self.db = _ClosingDatabase(self.root / "npi.db")
        ensure_activity_schema(self.db.database_path)
        with self.db.connect() as conn:
            for uid, uname, name, role in (
                (1, "admin", "Admin User", "ADMIN"),
                (2, "owner1", "Owner One", "OWNER"),
                (3, "owner2", "Owner Two", "OWNER"),
                (4, "op1", "Operator One", "OPERATOR"),
                (5, "op2", "Operator Two", "OPERATOR"),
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
            conn.execute(
                """
                INSERT INTO requests(
                    request_id, product_code, process_code, process_name, lot_id, quantity,
                    assigned_operator_user_id, assigned_operator_name,
                    created_by_user_id, created_by, status, request_group_id
                ) VALUES (
                    'REQ-MF-1', 'P1', 'PROC1', 'Wire Bond', 'LOT1', 10,
                    4, 'Operator One',
                    2, 'Owner One', 'PENDING_REQUEST', 'REQ-MF-1'
                )
                """
            )
            conn.execute(
                "INSERT INTO request_items(request_id, data_code, data_name, lsl, target, usl) VALUES ('REQ-MF-1', 'DATA_A', 'Data A', 1.0, 1.2, 1.5)"
            )

        self.storage = self.root / "submissions"
        self.engine = SubmissionEngine(self.db, self.storage)
        self.actors = {
            "1": _Actor(1, "ADMIN", "Admin User"),
            "2": _Actor(2, "OWNER", "Owner One"),
            "3": _Actor(3, "OWNER", "Owner Two"),
            "4": _Actor(4, "OPERATOR", "Operator One"),
            "5": _Actor(5, "OPERATOR", "Operator Two"),
        }
        self.app = Flask(__name__)
        self.app.secret_key = "multi-file-test"
        LoginManager(self.app).user_loader(lambda uid: self.actors.get(uid))
        self.app.register_blueprint(submissions_route.submission_blueprint)

        self.patches = [
            patch.object(submissions_route, "database", self.db),
            patch.object(submissions_route, "submission_engine", self.engine),
            patch.object(submissions_route, "STORAGE_PATH", self.storage),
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

    def _upload(self, client, content, filename):
        return client.post(
            "/api/requests/REQ-MF-1/upload",
            data={"file": (BytesIO(content), filename)},
            content_type="multipart/form-data",
        )

    def test_upload_preview_download_and_analysis_gate_across_file_types(self):
        op_client = self._client_as(4)

        # PNG upload -> image preview + inline file stream + download, no analysis
        res_png = self._upload(op_client, _png_bytes(), "evidence.png")
        self.assertEqual(res_png.status_code, 201)
        png_id = res_png.get_json()["submissionId"]

        prev_png = op_client.get(f"/api/submissions/{png_id}/preview")
        self.assertEqual(prev_png.status_code, 200)
        self.assertEqual(prev_png.get_json()["previewType"], "image")
        self.assertFalse(prev_png.get_json()["analysisSupported"])

        inline_png = op_client.get(f"/api/submissions/{png_id}/preview/file")
        self.assertEqual(inline_png.status_code, 200)
        self.assertEqual(inline_png.mimetype, "image/png")
        self.assertEqual(inline_png.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(inline_png.headers.get("Content-Security-Policy"), "sandbox")
        inline_png.close()

        analysis_png = op_client.get(f"/api/submissions/{png_id}/analysis")
        self.assertEqual(analysis_png.status_code, 400)
        self.assertEqual(analysis_png.get_json()["status"], "ANALYSIS_UNSUPPORTED")

        # PDF upload -> pdf preview + inline stream
        res_pdf = self._upload(op_client, b"%PDF-1.4\n%test\n%%EOF", "report.pdf")
        self.assertEqual(res_pdf.status_code, 201)
        pdf_id = res_pdf.get_json()["submissionId"]
        prev_pdf = op_client.get(f"/api/submissions/{pdf_id}/preview")
        self.assertEqual(prev_pdf.get_json()["previewType"], "pdf")
        inline_pdf = op_client.get(f"/api/submissions/{pdf_id}/preview/file")
        self.assertEqual(inline_pdf.status_code, 200)
        self.assertEqual(inline_pdf.mimetype, "application/pdf")
        self.assertIn("object-src 'self'", inline_pdf.headers.get("Content-Security-Policy", ""))
        inline_pdf.close()

        # CSV & TXT upload -> structured CSV rows and plain text snippet, no inline raw endpoint
        res_csv = self._upload(op_client, b"col1,col2\n10,<b>ok</b>\n", "log.csv")
        self.assertEqual(res_csv.status_code, 201)
        csv_id = res_csv.get_json()["submissionId"]
        prev_csv = op_client.get(f"/api/submissions/{csv_id}/preview").get_json()
        self.assertEqual(prev_csv["previewType"], "csv")
        self.assertEqual(prev_csv["rows"], [["col1", "col2"], ["10", "<b>ok</b>"]])
        self.assertEqual(op_client.get(f"/api/submissions/{csv_id}/preview/file").status_code, 415)

        res_txt = self._upload(op_client, b"line1\nline2", "notes.txt")
        self.assertEqual(res_txt.status_code, 201)
        txt_id = res_txt.get_json()["submissionId"]
        prev_txt = op_client.get(f"/api/submissions/{txt_id}/preview").get_json()
        self.assertEqual(prev_txt["previewType"], "text")
        self.assertEqual(prev_txt["text"], "line1\nline2")

        # DOCX upload -> download_only preview + Download Original still works
        res_docx = self._upload(op_client, _docx_bytes(), "summary.docx")
        self.assertEqual(res_docx.status_code, 201)
        docx_id = res_docx.get_json()["submissionId"]
        prev_docx = op_client.get(f"/api/submissions/{docx_id}/preview").get_json()
        self.assertEqual(prev_docx["previewType"], "download_only")
        self.assertFalse(prev_docx["analysisSupported"])
        dl_docx = op_client.get(f"/api/submissions/{docx_id}/download")
        self.assertEqual(dl_docx.status_code, 200)
        self.assertIn("attachment", dl_docx.headers.get("Content-Disposition", ""))
        dl_docx.close()

        # XLSX upload -> excel preview + Data Analysis enabled
        res_xlsx = self._upload(op_client, _xlsx_bytes(), "data.xlsx")
        self.assertEqual(res_xlsx.status_code, 201)
        xlsx_id = res_xlsx.get_json()["submissionId"]
        prev_xlsx = op_client.get(f"/api/submissions/{xlsx_id}/preview").get_json()
        self.assertEqual(prev_xlsx["previewType"], "excel")
        self.assertTrue(prev_xlsx["analysisSupported"])
        self.assertEqual(op_client.get(f"/api/submissions/{xlsx_id}/analysis").status_code, 200)

    def test_rejects_unsafe_extensions_spoofed_content_and_unauthorized_preview_file(self):
        op_client = self._client_as(4)

        for filename, payload in (
            ("xss.html", b"<script>alert(1)</script>"),
            ("xss.svg", b"<svg onload=alert(1)/>"),
            ("script.js", b"alert(1)"),
            ("run.exe", b"MZ\x90\x00"),
            ("spoof.png", b"<html>not-a-png</html>"),
            ("spoof.pdf", b"plain text not pdf"),
            ("binary.txt", b"hello\x00world"),
        ):
            res = self._upload(op_client, payload, filename)
            self.assertEqual(res.status_code, 400, f"Expected 400 for {filename}")
            self.assertEqual(res.get_json()["status"], "INVALID_FILE_TYPE")

        # IDOR / access check on /preview/file
        res_png = self._upload(op_client, _png_bytes(), "valid.png")
        png_id = res_png.get_json()["submissionId"]

        # Unassigned operator -> 403
        self.assertEqual(
            self._client_as(5).get(f"/api/submissions/{png_id}/preview/file").status_code,
            403,
        )
        # Owner before SUBMITTED -> 403
        self.assertEqual(
            self._client_as(2).get(f"/api/submissions/{png_id}/preview/file").status_code,
            403,
        )

        # Submit so requesting Owner can view, but unrelated Owner still gets 403
        self.engine.submit(png_id, "Operator One")
        ok_owner = self._client_as(2).get(f"/api/submissions/{png_id}/preview/file")
        self.assertEqual(ok_owner.status_code, 200)
        ok_owner.close()
        self.assertEqual(
            self._client_as(3).get(f"/api/submissions/{png_id}/preview/file").status_code,
            403,
        )


if __name__ == "__main__":
    unittest.main()
