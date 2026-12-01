import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from flask import Flask
from flask_login import LoginManager, UserMixin

from app.routes import tickets


class TicketUser(UserMixin):
    account_status = "ACTIVE"

    def __init__(self, user_id, role):
        self.id = str(user_id)
        self.user_id = user_id
        self.approved_role = role
        self.display_name = f"User {user_id}"
        self.username = f"user{user_id}"


class TicketDatabase:
    def __init__(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(
            """
            CREATE TABLE users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                display_name TEXT,
                approved_role TEXT,
                account_status TEXT,
                is_active INTEGER,
                deleted_at_utc TEXT
            );
            INSERT INTO users VALUES
                (1, 'owner', 'Owner One', 'OWNER', 'ACTIVE', 1, NULL),
                (2, 'admin', 'Admin One', 'ADMIN', 'ACTIVE', 1, NULL),
                (3, 'other', 'Other Owner', 'OWNER', 'ACTIVE', 1, NULL);
            CREATE TABLE audit_logs (
                audit_log_id INTEGER PRIMARY KEY,
                user_id INTEGER,
                action_code TEXT,
                entity_type TEXT,
                entity_id TEXT,
                detail_json TEXT,
                created_at_utc TEXT
            );
            CREATE TABLE request_tickets (
                ticket_id TEXT PRIMARY KEY,
                created_by_user_id INTEGER,
                created_by_name TEXT,
                created_by_role TEXT,
                subject TEXT,
                message TEXT,
                status TEXT,
                admin_response TEXT,
                created_at_utc TEXT,
                updated_at_utc TEXT,
                updated_by_user_id INTEGER
            );
            CREATE TABLE request_ticket_attachments (
                attachment_id TEXT PRIMARY KEY,
                ticket_id TEXT,
                original_name TEXT,
                stored_name TEXT,
                mimetype TEXT,
                file_size INTEGER,
                created_at_utc TEXT
            );
            """
        )

    @contextmanager
    def connect(self):
        try:
            yield self.connection
        finally:
            pass


class TicketAttachmentTests(unittest.TestCase):
    def setUp(self):
        self.database = TicketDatabase()
        self.temporary = tempfile.TemporaryDirectory(
            prefix="npi-ticket-attachments-"
        )
        self.users = {
            "1": TicketUser(1, "OWNER"),
            "2": TicketUser(2, "ADMIN"),
            "3": TicketUser(3, "OWNER"),
        }
        app = Flask(__name__)
        app.secret_key = "ticket-attachment-test"
        app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024
        login_manager = LoginManager(app)
        login_manager.user_loader(lambda user_id: self.users.get(user_id))
        app.register_blueprint(tickets.ticket_blueprint)
        self.client = app.test_client()
        self.database_patch = patch.object(
            tickets, "get_connection", self.database.connect
        )
        self.directory_patch = patch.object(
            tickets,
            "TICKET_ATTACHMENT_DIRECTORY",
            Path(self.temporary.name),
        )
        self.notify_patch = patch.object(tickets, "notify_user")
        self.audit_patch = patch.object(tickets, "record_audit")
        self.database_patch.start()
        self.directory_patch.start()
        self.notify_patch.start()
        self.audit_patch.start()

    def tearDown(self):
        self.audit_patch.stop()
        self.notify_patch.stop()
        self.directory_patch.stop()
        self.database_patch.stop()
        self.database.connection.close()
        self.temporary.cleanup()

    def request_as(self, user_id, method, path, **kwargs):
        with self.client.session_transaction() as session:
            session["_user_id"] = str(user_id)
            session["_fresh"] = True
        return self.client.open(path, method=method, **kwargs)

    def create_ticket(self, user_id=1, files=None, message="Please review this issue."):
        data = {
            "subject": "Need assistance",
            "message": message,
        }
        if files:
            data["attachments"] = files
        return self.request_as(
            user_id,
            "POST",
            "/api/tickets",
            data=data,
            content_type="multipart/form-data",
        )

    def test_ticket_can_be_created_without_details(self):
        response = self.create_ticket(message="")

        self.assertEqual(response.status_code, 201)
        ticket = self.request_as(1, "GET", "/api/tickets").get_json()["tickets"][0]
        self.assertEqual(ticket["message"], "")

    def test_owner_attaches_image_and_admin_can_view_it(self):
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"image-bytes"
        response = self.create_ticket(
            files=[(BytesIO(png_bytes), "issue.png")]
        )
        self.assertEqual(response.status_code, 201)
        ticket_id = response.get_json()["ticketId"]

        listing = self.request_as(2, "GET", "/api/tickets")
        attachment = listing.get_json()["tickets"][0]["attachments"][0]
        self.assertEqual(attachment["fileName"], "issue.png")
        self.assertEqual(attachment["mimeType"], "image/png")
        self.assertEqual(attachment["fileSize"], len(png_bytes))

        view_response = self.request_as(2, "GET", attachment["viewUrl"])
        self.assertEqual(view_response.status_code, 200)
        self.assertIn(b"Download file", view_response.data)
        self.assertIn(b"issue.png", view_response.data)

        owner_view_response = self.request_as(1, "GET", attachment["viewUrl"])
        self.assertEqual(owner_view_response.status_code, 200)

        file_response = self.request_as(2, "GET", attachment["url"])
        self.assertEqual(file_response.status_code, 200)
        self.assertEqual(file_response.data, png_bytes)
        self.assertIn("inline", file_response.headers.get("Content-Disposition", ""))
        self.assertEqual(
            file_response.headers["X-Content-Type-Options"],
            "nosniff",
        )
        file_response.close()

    def test_only_ticket_owner_or_admin_can_access_attachment(self):
        response = self.create_ticket(
            files=[(BytesIO(b"%PDF-1.4\n%test\n"), "details.pdf")]
        )
        attachment = self.request_as(
            1, "GET", "/api/tickets"
        ).get_json()["tickets"][0]["attachments"][0]

        denied = self.request_as(3, "GET", attachment["url"])
        denied_preview = self.request_as(3, "GET", attachment["viewUrl"])
        allowed = self.request_as(2, "GET", attachment["url"])
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied_preview.status_code, 403)
        self.assertEqual(allowed.status_code, 200)
        self.assertIn("attachment", allowed.headers.get("Content-Disposition", ""))
        self.assertTrue(response.get_json()["ticketId"])
        response.close()
        allowed.close()

    def test_disallowed_file_type_is_rejected(self):
        response = self.create_ticket(
            files=[(BytesIO(b"not allowed"), "run.exe")]
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["status"], "INVALID_FILE_TYPE")
        self.assertEqual(
            self.request_as(2, "GET", "/api/tickets").get_json()["tickets"],
            [],
        )


if __name__ == "__main__":
    unittest.main()
