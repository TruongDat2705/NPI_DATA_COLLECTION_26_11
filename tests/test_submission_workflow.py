import base64
from io import BytesIO
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import tempfile
import unittest

from openpyxl import Workbook
from openpyxl.drawing.image import Image as SpreadsheetImage
from PIL import Image

from src.submission_engine import SubmissionEngine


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


class SubmissionWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="npi-submission-test-")
        self.root = Path(self.temporary.name)
        self.database = ClosingDatabase(self.root / "npi_requests.db")
        with self.database.connect() as connection:
            connection.executescript(
                """
                CREATE TABLE requests (
                    request_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL
                );
                CREATE TABLE submissions (
                    submission_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    original_name TEXT NOT NULL,
                    stored_path TEXT NOT NULL,
                    uploaded_by TEXT NOT NULL,
                    uploaded_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    submitted_at TEXT
                );
                CREATE TABLE history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    request_id TEXT NOT NULL,
                    old_status TEXT,
                    new_status TEXT,
                    changed_by TEXT,
                    changed_at TEXT,
                    note TEXT
                );
                INSERT INTO requests (request_id, status)
                VALUES ('REQ-TEST', 'PENDING_REQUEST');
                """
            )
        self.engine = SubmissionEngine(self.database, self.root / "submissions")
        self.file_data = "data:application/octet-stream;base64," + base64.b64encode(
            b"workbook bytes"
        ).decode("ascii")

    def tearDown(self):
        self.temporary.cleanup()

    def test_pending_upload_can_be_replaced_and_only_latest_version_submitted(self):
        first = self.engine.upload("REQ-TEST", "first.xlsx", self.file_data, "Operator")
        second = self.engine.upload(
            "REQ-TEST",
            "replacement.xlsx",
            self.file_data,
            "Second Operator",
        )

        self.assertEqual((first["version"], second["version"]), (1, 2))
        with self.assertRaisesRegex(ValueError, "latest uploaded version"):
            self.engine.submit(first["submissionId"], "Operator")

        result = self.engine.submit(second["submissionId"], "Operator")
        self.assertEqual(result["status"], "PENDING_REVIEW")

        with self.assertRaisesRegex(ValueError, "uploaded before submission"):
            self.engine.upload("REQ-TEST", "too-late.xlsx", self.file_data, "Operator")

    def test_rejected_request_accepts_a_new_version_for_resubmission(self):
        first = self.engine.upload("REQ-TEST", "first.xlsx", self.file_data, "Operator")
        self.engine.submit(first["submissionId"], "Operator")
        with self.database.connect() as connection:
            connection.execute(
                "UPDATE requests SET status='REJECTED' WHERE request_id='REQ-TEST'"
            )

        replacement = self.engine.upload(
            "REQ-TEST", "revised.xlsx", self.file_data, "Operator"
        )
        self.assertEqual(replacement["version"], 2)
        self.assertEqual(
            self.engine.submit(replacement["submissionId"], "Operator")["status"],
            "PENDING_REVIEW",
        )

    def test_submission_cannot_be_applied_twice(self):
        uploaded = self.engine.upload(
            "REQ-TEST",
            "first.xlsx",
            self.file_data,
            "Operator",
        )
        self.engine.submit(uploaded["submissionId"], "Operator")

        with self.assertRaisesRegex(
            ValueError,
            "no longer accepting submissions",
        ):
            self.engine.submit(uploaded["submissionId"], "Second Operator")

    def test_submit_many_validates_all_files_before_changing_any_request(self):
        with self.database.connect() as connection:
            connection.execute(
                "INSERT INTO requests (request_id, status) "
                "VALUES ('REQ-SECOND', 'PENDING_REQUEST')"
            )
        first = self.engine.upload(
            "REQ-TEST", "first.xlsx", self.file_data, "Operator"
        )
        second = self.engine.upload(
            "REQ-SECOND", "second.xlsx", self.file_data, "Operator"
        )
        with self.database.connect() as connection:
            connection.execute(
                "UPDATE submissions SET status='SUBMITTED' "
                "WHERE submission_id=?",
                (second["submissionId"],),
            )

        with self.assertRaisesRegex(ValueError, "latest uploaded version"):
            self.engine.submit_many(
                [first["submissionId"], second["submissionId"]],
                "Operator",
            )

        with self.database.connect() as connection:
            request_statuses = connection.execute(
                "SELECT request_id, status FROM requests ORDER BY request_id"
            ).fetchall()
            first_submission_status = connection.execute(
                "SELECT status FROM submissions WHERE submission_id=?",
                (first["submissionId"],),
            ).fetchone()["status"]
        self.assertEqual(
            [(row["request_id"], row["status"]) for row in request_statuses],
            [
                ("REQ-SECOND", "PENDING_REQUEST"),
                ("REQ-TEST", "PENDING_REQUEST"),
            ],
        )
        self.assertEqual(first_submission_status, "UPLOADED")

    def test_preview_returns_embedded_images_from_their_worksheet(self):
        image_buffer = BytesIO()
        Image.new("RGB", (4, 3), "red").save(image_buffer, format="PNG")

        workbook = Workbook()
        workbook.active.title = "Data"
        workbook["Data"].append(["Metric", "Value"])
        workbook["Data"].append(["Yield", 98.5])
        image_sheet = workbook.create_sheet("Images")
        image_sheet["A3"] = "Visual inspection"
        image_sheet.add_image(SpreadsheetImage(BytesIO(image_buffer.getvalue())), "B3")
        workbook_buffer = BytesIO()
        workbook.save(workbook_buffer)

        uploaded = self.engine.upload(
            "REQ-TEST",
            "report.xlsx",
            "data:application/octet-stream;base64,"
            + base64.b64encode(workbook_buffer.getvalue()).decode("ascii"),
            "Operator",
        )

        preview = self.engine.preview(uploaded["submissionId"], sheet="Images")
        self.assertEqual(preview["images"][0]["row"], 3)
        self.assertEqual(preview["images"][0]["column"], 2)
        self.assertEqual(preview["images"][0]["width"], 4)
        self.assertEqual(preview["rows"][2], ["Visual inspection", ""])

        image = self.engine.preview_image(uploaded["submissionId"], "Images", 0)
        self.assertEqual(image["mimetype"], "image/png")
        self.assertTrue(image["data"].startswith(b"\x89PNG"))

    def test_preview_rejects_missing_embedded_images(self):
        workbook = Workbook()
        workbook.save(self.root / "empty.xlsx")
        uploaded = self.engine.upload(
            "REQ-TEST",
            "empty.xlsx",
            "data:application/octet-stream;base64,"
            + base64.b64encode((self.root / "empty.xlsx").read_bytes()).decode("ascii"),
            "Operator",
        )

        with self.assertRaisesRegex(IndexError, "Image was not found"):
            self.engine.preview_image(uploaded["submissionId"], "Sheet", 0)


if __name__ == "__main__":
    unittest.main()
