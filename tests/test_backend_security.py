import base64
from datetime import datetime, timedelta, timezone
import gc
from io import BytesIO
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from argon2 import PasswordHasher
from flask import Flask
from flask_login import LoginManager, UserMixin
from openpyxl import Workbook
from werkzeug.datastructures import FileStorage

import app as app_factory
import app.models as app_models
from app.routes import (
    admin_libraries,
    admin_requests,
    admin_templates,
    admin_users,
    auth as auth_route,
    dashboard,
    request_groups,
    request_records,
    requests as requests_route,
    requirements as requirements_route,
    submissions as submissions_route,
    tickets as tickets_route,
)
from app.security import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from scripts.backup_data import restore_backup
from scripts.init_database import initialize_database
from src.account_deletion import anonymize_account_in_connection
from src.database import Database
from src.excel_safety import validate_ooxml_archive
import src.process_template_engine as template_engine
from src.request_engine import RequestEngine
from src.session_management import register_session, touch_session
from src.submission_engine import SubmissionEngine
from src.web_update_engine import database_schema_digest


def _make_valid_xlsx_bytes():
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["LOT_ID", "VALUE"])
    ws.append(["L1", 10.5])
    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _make_zip_bytes(entries):
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


class _TrackedDb(Database):
    def __init__(self, path):
        super().__init__(path)
        self._connections = []

    def connect(self):
        conn = super().connect()
        self._connections.append(conn)
        return conn

    def close_all(self):
        while self._connections:
            conn = self._connections.pop()
            try:
                conn.close()
            except sqlite3.Error:
                pass


class _SimpleUser(UserMixin):
    account_status = "ACTIVE"

    def __init__(self, user_id, role):
        self.id = str(user_id)
        self.user_id = int(user_id)
        self.approved_role = role
        self.display_name = f"User {user_id}"
        self.username = f"user{user_id}"


class BackendSecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="npi-sec-test-")
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "sec_test.db"
        initialize_database(self.db_path)
        self.db = _TrackedDb(self.db_path)
        self.hasher = PasswordHasher()

        now = datetime.now(timezone.utc).isoformat()
        with self.db.connect() as conn:
            conn.executemany(
                """
                INSERT INTO users (
                    user_id, username, email, password_hash, display_name,
                    requested_role, approved_role, account_status,
                    requested_at_utc, approved_at_utc, is_active, auth_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1)
                """,
                [
                    (
                        1, "admin", "admin@example.com",
                        self.hasher.hash("AdminPass123!"), "Admin User",
                        "ADMIN", "ADMIN", "ACTIVE", now, now,
                    ),
                    (
                        2, "owner", "owner@example.com",
                        self.hasher.hash("OwnerPass123!"), "Owner User",
                        "OWNER", "OWNER", "ACTIVE", now, now,
                    ),
                    (
                        3, "operator", "operator@example.com",
                        self.hasher.hash("OperatorPass123!"), "Operator User",
                        "OPERATOR", "OPERATOR", "ACTIVE", now, now,
                    ),
                    (
                        4, "pendinguser", "pending@example.com",
                        self.hasher.hash("PendingPass123!"), "Pending User",
                        "OPERATOR", None, "PENDING_APPROVAL", now, None,
                    ),
                ],
            )
            conn.commit()

    def tearDown(self):
        self.db.close_all()
        gc.collect()
        self.tmp.cleanup()

    def _make_full_app(self, *, allow_lan_http=False):
        env = {"SECRET_KEY": "a" * 40}
        if allow_lan_http:
            env["NPI_ALLOW_INSECURE_LAN_HTTP"] = "1"
        else:
            env["NPI_ALLOW_INSECURE_LAN_HTTP"] = "0"

        patches = [
            patch.dict(os.environ, env, clear=False),
            patch.object(app_factory, "DATABASE_PATH", self.db_path),
            patch("src.database.DATABASE_PATH", self.db_path),
            patch.object(app_models, "get_connection", self.db.connect),
            patch.object(auth_route, "get_connection", self.db.connect),
            patch.object(admin_users, "get_connection", self.db.connect),
            patch.object(tickets_route, "get_connection", self.db.connect),
            patch("src.session_management.get_connection", self.db.connect),
            patch("app.security.get_connection", self.db.connect),
            patch.object(app_factory, "ensure_account_deletion_schema"),
            patch.object(app_factory, "ensure_activity_schema"),
            patch.object(app_factory, "ensure_session_management_schema"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return app_factory.create_app()

    # --- 1. Launcher URL / B310 hardening ---
    def test_launcher_rejects_disallowed_url_schemes_and_injections(self):
        if os.name != "nt":
            self.skipTest("Native Windows desktop launcher EXE test requires Windows.")
        exe_path = Path(__file__).resolve().parents[1] / "NPI Data Collection.exe"
        self.assertTrue(exe_path.is_file(), "NPI Data Collection.exe must exist for URL validation tests.")
        bad_urls = [
            "file:///etc/passwd",
            "file://C:/Windows/win.ini",
            "ftp://10.0.0.1/data",
            "javascript:alert(1)",
            "http://",
            "http://user:pass@127.0.0.1:9172",
            "http://127.0.0.1:9172\r\nX-Injected: 1",
            "http://127.0.0.1:9172#frag",
            "http://127.0.0.1:9172/?x=1",
            'http://127.0.0.1:9172/login" --gpu-launcher=calc',
        ]
        for bad in bad_urls:
            with self.subTest(url=bad):
                completed = subprocess.run(
                    [str(exe_path), "--check-url", bad],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=15,
                    check=False,
                )
                self.assertNotEqual(
                    completed.returncode,
                    0,
                    msg=f"Payload unexpectedly accepted: {bad}",
                )

    # --- 2. Security headers & CSP / HSTS ---
    def test_security_headers_and_conditional_hsts(self):
        https_app = self._make_full_app(allow_lan_http=False)
        client = https_app.test_client()

        resp = client.get("/login", base_url="https://npi.local")
        try:
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(resp.headers["X-Frame-Options"], "SAMEORIGIN")
            self.assertEqual(
                resp.headers["Referrer-Policy"],
                "strict-origin-when-cross-origin",
            )
            csp = resp.headers["Content-Security-Policy"]
            self.assertIn("script-src-elem 'self'", csp)
            self.assertIn("frame-src 'self'", csp)
            self.assertIn("frame-ancestors 'self'", csp)
            self.assertIn("object-src 'none'", csp)
            self.assertIn("max-age=31536000", resp.headers["Strict-Transport-Security"])
        finally:
            resp.close()

        lan_app = self._make_full_app(allow_lan_http=True)
        lan_client = lan_app.test_client()
        http_resp = lan_client.get("/login", base_url="http://127.0.0.1:9172")
        try:
            self.assertNotIn("Strict-Transport-Security", http_resp.headers)
        finally:
            http_resp.close()

        # API 404 returns JSON, never HTML stack traces
        not_found = client.get("/api/does-not-exist", base_url="https://npi.local")
        self.assertEqual(not_found.status_code, 404)
        self.assertEqual(not_found.get_json()["status"], "NOT_FOUND")

    # --- 3. Two-layer CSRF protection & reverse-proxy origin handling ---
    def test_csrf_enforces_origin_fetch_metadata_and_session_bound_token(self):
        flask_app = self._make_full_app(allow_lan_http=True)
        client = flask_app.test_client()

        # Missing CSRF token on login -> 403 CSRF_ERROR
        missing = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "AdminPass123!"},
            base_url="http://127.0.0.1:9172",
        )
        self.assertEqual(missing.status_code, 403)
        self.assertEqual(missing.get_json()["status"], "CSRF_ERROR")

        # Obtain valid session-bound CSRF token
        token_resp = client.get(
            "/api/auth/csrf-token",
            base_url="http://127.0.0.1:9172",
        )
        self.assertEqual(token_resp.status_code, 200)
        self.assertEqual(token_resp.headers.get("Cache-Control"), "no-store")
        csrf_token = token_resp.get_json()["csrfToken"]
        self.assertTrue(csrf_token)

        # Cookie-only forgery (header matches forged cookie, NOT session) -> 403
        client.set_cookie(CSRF_COOKIE_NAME, "forged-token-value")
        forged = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "AdminPass123!"},
            headers={CSRF_HEADER_NAME: "forged-token-value"},
            base_url="http://127.0.0.1:9172",
        )
        self.assertEqual(forged.status_code, 403)
        self.assertEqual(forged.get_json()["status"], "CSRF_ERROR")

        # Cross-site Origin blocked even with valid token
        evil_origin = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "AdminPass123!"},
            headers={
                CSRF_HEADER_NAME: csrf_token,
                "Origin": "https://attacker.example",
            },
            base_url="http://127.0.0.1:9172",
        )
        self.assertEqual(evil_origin.status_code, 403)

        # Cross-site Sec-Fetch-Site blocked even with valid token
        cross_site = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "AdminPass123!"},
            headers={
                CSRF_HEADER_NAME: csrf_token,
                "Sec-Fetch-Site": "cross-site",
            },
            base_url="http://127.0.0.1:9172",
        )
        self.assertEqual(cross_site.status_code, 403)

        # TLS-terminating reverse proxy: HTTPS Origin forwarded over HTTP loopback -> allowed
        proxy_token = client.get(
            "/api/auth/csrf-token",
            base_url="http://npi.corp.local",
        ).get_json()["csrfToken"]
        proxied_login = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "AdminPass123!"},
            headers={
                CSRF_HEADER_NAME: proxy_token,
                "Origin": "https://npi.corp.local",
                "Sec-Fetch-Site": "same-origin",
            },
            base_url="http://npi.corp.local",
        )
        self.assertEqual(proxied_login.status_code, 200)
        rotated_token = proxied_login.get_json()["csrfToken"]
        self.assertNotEqual(rotated_token, proxy_token)

        # Pre-login CSRF token no longer valid after login rotation
        stale = client.post(
            "/api/auth/logout",
            headers={CSRF_HEADER_NAME: proxy_token},
            base_url="http://npi.corp.local",
        )
        self.assertEqual(stale.status_code, 403)

        # HTTP downgrade Origin rejected when request.is_secure is True
        downgrade = client.post(
            "/api/auth/logout",
            headers={
                CSRF_HEADER_NAME: rotated_token,
                "Origin": "http://npi.corp.local",
            },
            base_url="https://npi.corp.local",
        )
        self.assertEqual(downgrade.status_code, 403)

        # Valid rotated token logs out cleanly
        logout_resp = client.post(
            "/api/auth/logout",
            headers={
                CSRF_HEADER_NAME: rotated_token,
                "Origin": "https://npi.corp.local",
            },
            base_url="http://npi.corp.local",
        )
        self.assertEqual(logout_resp.status_code, 200)

    # --- 4. Account lockout & brute-force rate limiting ---
    def test_account_lockout_after_five_failed_logins(self):
        flask_app = self._make_full_app(allow_lan_http=True)
        client = flask_app.test_client()
        token = client.get("/api/auth/csrf-token").get_json()["csrfToken"]

        for _ in range(auth_route.MAX_FAILED_LOGIN_ATTEMPTS):
            resp = client.post(
                "/api/auth/login",
                json={"username": "owner", "password": "WrongPassword!"},
                headers={CSRF_HEADER_NAME: token},
            )
            self.assertEqual(resp.status_code, 401)

        # Next attempt blocked with 429 even with the correct password
        locked = client.post(
            "/api/auth/login",
            json={"username": "owner", "password": "OwnerPass123!"},
            headers={CSRF_HEADER_NAME: token},
        )
        self.assertEqual(locked.status_code, 429)
        self.assertEqual(locked.get_json()["status"], "ACCOUNT_LOCKED")
        self.assertIn("Retry-After", locked.headers)

    def test_register_endpoint_is_rate_limited(self):
        flask_app = self._make_full_app(allow_lan_http=True)
        client = flask_app.test_client()
        token = client.get("/api/auth/csrf-token").get_json()["csrfToken"]

        with patch.object(auth_route, "REGISTER_IP_RATE_LIMIT", 2):
            for idx in range(2):
                r = client.post(
                    "/api/auth/register",
                    json={"displayName": "", "username": f"u{idx}"},
                    headers={CSRF_HEADER_NAME: token},
                )
                self.assertEqual(r.status_code, 400)
            blocked = client.post(
                "/api/auth/register",
                json={"displayName": "Third", "username": "u3"},
                headers={CSRF_HEADER_NAME: token},
            )
            self.assertEqual(blocked.status_code, 429)
            self.assertEqual(blocked.get_json()["status"], "RATE_LIMITED")

    # --- 5. Session timeout, role-change revocation & account anonymization ---
    def test_session_idle_and_absolute_timeout_revoke_sessions(self):
        old_time = (datetime.now(timezone.utc) - timedelta(hours=9)).isoformat()
        with self.db.connect() as conn:
            register_session("fresh-sess", 2, "Test", connection=conn)
            conn.execute(
                "INSERT INTO user_sessions VALUES (?, 2, 'Test', ?, ?, NULL)",
                ("expired-idle", old_time, old_time),
            )
            conn.commit()
        self.assertTrue(touch_session("fresh-sess", 2, self.db_path))
        self.assertFalse(touch_session("expired-idle", 2, self.db_path))

        abs_created = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
        recent_act = datetime.now(timezone.utc).isoformat()
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO user_sessions VALUES (?, 2, 'Test', ?, ?, NULL)",
                ("expired-abs", abs_created, recent_act),
            )
            conn.commit()
        self.assertFalse(touch_session("expired-abs", 2, self.db_path))

    def test_promote_to_admin_and_anonymize_revoke_sessions_and_bump_auth_version(self):
        flask_app = self._make_full_app(allow_lan_http=True)
        now = datetime.now(timezone.utc).isoformat()
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO user_sessions VALUES ('op-sess', 3, 'Chrome', ?, ?, NULL)",
                (now, now),
            )
            conn.commit()

        client = flask_app.test_client()
        token = client.get("/api/auth/csrf-token").get_json()["csrfToken"]
        login_res = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "AdminPass123!"},
            headers={CSRF_HEADER_NAME: token},
        )
        self.assertEqual(login_res.status_code, 200)
        admin_csrf = login_res.get_json()["csrfToken"]

        promote = client.post(
            "/api/admin/users/3/promote-admin",
            headers={CSRF_HEADER_NAME: admin_csrf},
        )
        self.assertEqual(promote.status_code, 200)
        with self.db.connect() as conn:
            user = conn.execute(
                "SELECT approved_role, auth_version FROM users WHERE user_id = 3"
            ).fetchone()
            sess = conn.execute(
                "SELECT revoked_at_utc FROM user_sessions WHERE session_id = 'op-sess'"
            ).fetchone()
        self.assertEqual(user["approved_role"], "ADMIN")
        self.assertEqual(user["auth_version"], 2)
        self.assertIsNotNone(sess["revoked_at_utc"])

        # Account anonymization also bumps auth_version and revokes active sessions
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO user_sessions VALUES ('owner-sess', 2, 'Edge', ?, ?, NULL)",
                (now, now),
            )
            result = anonymize_account_in_connection(conn, 2, 1, "ADMIN", now)
            conn.commit()
            self.assertEqual(result, "DELETED")
            owner_row = conn.execute(
                "SELECT auth_version, is_active FROM users WHERE user_id = 2"
            ).fetchone()
            owner_sess = conn.execute(
                "SELECT revoked_at_utc FROM user_sessions WHERE session_id = 'owner-sess'"
            ).fetchone()
        self.assertEqual(owner_row["auth_version"], 2)
        self.assertEqual(owner_row["is_active"], 0)
        self.assertIsNotNone(owner_sess["revoked_at_utc"])

    # --- 6. IDOR on template download without requestId ---
    def test_operator_cannot_download_master_process_template_without_request_id(self):
        with patch.object(
            template_engine,
            "PROCESS_TEMPLATE_DIRECTORY",
            self.root / "templates",
        ):
            (self.root / "templates").mkdir()
            template_engine.save_template(
                FileStorage(
                    stream=BytesIO(_make_valid_xlsx_bytes()),
                    filename="Master.xlsx",
                ),
                "PROD1",
                "PROC1",
                "Admin",
            )
            app = Flask(__name__)
            app.secret_key = "idor-template-test"
            users = {"3": _SimpleUser(3, "OPERATOR")}
            LoginManager(app).user_loader(lambda uid: users.get(uid))
            app.register_blueprint(admin_templates.admin_blueprint)
            client = app.test_client()
            with client.session_transaction() as sess:
                sess["_user_id"] = "3"
                sess["_fresh"] = True

            resp = client.get("/api/process-templates/PROD1/PROC1/download")
            self.assertEqual(resp.status_code, 403)

    # --- 7. Path traversal & symlink escapes ---
    def test_process_template_rejects_empty_safe_segments_and_requirement_traversal(self):
        tpl_root = self.root / "templates"
        tpl_root.mkdir()
        req_root = self.root / "req_products"
        req_root.mkdir()
        outside_xlsx = self.root / "secret.xlsx"
        outside_xlsx.write_bytes(_make_valid_xlsx_bytes())

        with patch.object(template_engine, "PROCESS_TEMPLATE_DIRECTORY", tpl_root), \
             patch.object(template_engine, "PRODUCT_REQUIREMENT_DIRECTORY", req_root), \
             patch.object(template_engine, "ACTIVE_REQUIREMENT_PATH", self.root / "missing.xlsx"):
            with self.assertRaises(ValueError):
                template_engine.template_paths("...", "PROC1")
            with self.assertRaises(ValueError):
                template_engine.delete_template("...", "...")
            self.assertTrue(tpl_root.is_dir())

            # Direct traversal via product_code must NOT resolve outside req_root
            self.assertIsNone(
                template_engine._resolve_requirement_workbook("../secret")
            )

    def test_submission_file_resolution_rejects_path_escape(self):
        storage_root = self.root / "submissions"
        storage_root.mkdir()
        outside = self.root / "outside.xlsx"
        outside.write_bytes(_make_valid_xlsx_bytes())

        engine = SubmissionEngine(self.db, storage_root)
        with self.assertRaises(FileNotFoundError):
            engine._resolve_stored_path(str(outside))
        with self.assertRaises(FileNotFoundError):
            engine._resolve_stored_path("../outside.xlsx")

        with patch.object(submissions_route, "submission_engine", engine):
            self.assertIsNone(
                submissions_route.resolve_submission_file(
                    {"stored_path": str(outside)}
                )
            )

    def test_ticket_attachment_download_rejects_path_traversal_and_spoofed_uploads(self):
        att_root = self.root / "ticket_attachments"
        att_root.mkdir()
        secret_file = self.root / "secret.txt"
        secret_file.write_text("top-secret", encoding="utf-8")

        now = datetime.now(timezone.utc).isoformat()
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO request_tickets (
                    ticket_id, created_by_user_id, created_by_name,
                    created_by_role, subject, message, status,
                    created_at_utc, updated_at_utc
                ) VALUES ('TKT-TRAV', 2, 'Owner', 'OWNER', 'Subj', 'Msg', 'OPEN', ?, ?)
                """,
                (now, now),
            )
            conn.execute(
                """
                INSERT INTO request_ticket_attachments (
                    attachment_id, ticket_id, original_name, stored_name,
                    mimetype, file_size, created_at_utc
                ) VALUES ('ATT-TRAV', 'TKT-TRAV', 'secret.txt', '../secret.txt',
                          'application/octet-stream', 10, ?)
                """,
                (now,),
            )
            conn.commit()

        app = Flask(__name__)
        app.secret_key = "ticket-sec-test"
        users = {"2": _SimpleUser(2, "OWNER")}
        LoginManager(app).user_loader(lambda uid: users.get(uid))
        app.register_blueprint(tickets_route.ticket_blueprint)
        client = app.test_client()
        with client.session_transaction() as sess:
            sess["_user_id"] = "2"
            sess["_fresh"] = True

        with patch.object(tickets_route, "get_connection", self.db.connect), \
             patch.object(tickets_route, "TICKET_ATTACHMENT_DIRECTORY", att_root):
            trav = client.get("/api/tickets/TKT-TRAV/attachments/ATT-TRAV")
            self.assertEqual(trav.status_code, 404)

            # Spoofed HTML disguised as PNG is rejected on upload
            spoofed = client.post(
                "/api/tickets",
                data={
                    "subject": "Spoofed image",
                    "message": "test",
                    "attachments": [(BytesIO(b"<html><script>alert(1)</script></html>"), "evil.png")],
                },
                content_type="multipart/form-data",
            )
            self.assertEqual(spoofed.status_code, 400)
            self.assertEqual(spoofed.get_json()["status"], "INVALID_FILE_TYPE")

            # Ticket view page enforces strict zero-script CSP
            view = client.get("/api/tickets/TKT-TRAV/attachments/ATT-TRAV/view")
            self.assertEqual(view.status_code, 200)
            self.assertIn("default-src 'none'", view.headers["Content-Security-Policy"])
            self.assertEqual(view.headers["X-Frame-Options"], "SAMEORIGIN")

    def test_process_document_download_forces_octet_stream_and_sandbox_and_rejects_empty(self):
        doc_root = self.root / "process_docs"
        app = Flask(__name__)
        app.secret_key = "doc-sec-test"
        users = {"2": _SimpleUser(2, "OWNER")}
        LoginManager(app).user_loader(lambda uid: users.get(uid))
        app.register_blueprint(requirements_route.requirement_blueprint)
        client = app.test_client()
        with client.session_transaction() as sess:
            sess["_user_id"] = "2"
            sess["_fresh"] = True

        with patch.object(requirements_route, "PROCESS_DOCUMENT_DIRECTORY", doc_root):
            empty = client.post(
                "/api/process-documents/P1/PROC1",
                data={"file": (BytesIO(b""), "empty.txt")},
                content_type="multipart/form-data",
            )
            self.assertEqual(empty.status_code, 400)

            up = client.post(
                "/api/process-documents/P1/PROC1",
                data={"file": (BytesIO(b"<svg onload=alert(1)>"), "diagram.svg")},
                content_type="multipart/form-data",
            )
            self.assertEqual(up.status_code, 201)
            dl_url = up.get_json()["document"]["downloadUrl"]
            dl = client.get(dl_url)
            try:
                self.assertEqual(dl.status_code, 200)
                self.assertEqual(dl.mimetype, "application/octet-stream")
                self.assertEqual(dl.headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(dl.headers["Content-Security-Policy"], "sandbox")
            finally:
                dl.close()

    def test_backup_restore_rejects_symlink_members(self):
        archive = self.root / "symlink_backup.zip"
        db_file = self.root / "sample.db"
        conn = sqlite3.connect(db_file)
        conn.execute("CREATE TABLE t (x TEXT)")
        conn.close()
        with zipfile.ZipFile(archive, "w") as zf:
            zf.write(db_file, "data/npi_requests.db")
            zf.writestr("manifest.json", "{}")
            sym_info = zipfile.ZipInfo("storage/evil_link")
            sym_info.create_system = 3
            sym_info.external_attr = 0o120777 << 16
            zf.writestr(sym_info, "/etc/passwd")

        with self.assertRaisesRegex(ValueError, "Unsafe symlink"):
            restore_backup(archive, self.root / "restore_target")

    # --- 8. Excel XXE, zip-bomb & macro-in-xlsx safety ---
    def test_excel_safety_rejects_xxe_macros_in_xlsx_and_spoofed_non_zip(self):
        # Non-zip payload
        with self.assertRaises(ValueError):
            validate_ooxml_archive(b"<html>not an xlsx</html>", allow_macros=False)

        # XXE payload inside XML (UTF-8)
        xxe_zip = _make_zip_bytes({
            "[Content_Types].xml": b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><Types/>',
        })
        with self.assertRaisesRegex(ValueError, "DTD"):
            validate_ooxml_archive(xxe_zip, allow_macros=False)

        # XXE payload encoded as UTF-16-LE
        xxe_utf16 = _make_zip_bytes({
            "[Content_Types].xml": '<?xml version="1.0"?><!DOCTYPE x><Types/>'.encode("utf-16"),
        })
        with self.assertRaisesRegex(ValueError, "DTD"):
            validate_ooxml_archive(xxe_utf16, allow_macros=False)

        # Macro disguised inside .xlsx (allow_macros=False) rejected; .xlsm (allow_macros=True) allowed
        macro_zip = _make_zip_bytes({
            "[Content_Types].xml": b"<Types/>",
            "xl/vbaProject.bin": b"VBA-BYTES",
        })
        with self.assertRaisesRegex(ValueError, "Macro"):
            validate_ooxml_archive(macro_zip, allow_macros=False)
        validate_ooxml_archive(macro_zip, allow_macros=True)

        # Zip slip member inside OOXML rejected
        slip_zip = _make_zip_bytes({
            "[Content_Types].xml": b"<Types/>",
            "../evil.xml": b"<x/>",
        })
        with self.assertRaisesRegex(ValueError, "unsafe entry"):
            validate_ooxml_archive(slip_zip, allow_macros=False)

    def test_corrupt_template_upload_preserves_existing_valid_template(self):
        tpl_root = self.root / "tpl_atomic"
        tpl_root.mkdir()
        valid_bytes = _make_valid_xlsx_bytes()
        with patch.object(template_engine, "PROCESS_TEMPLATE_DIRECTORY", tpl_root):
            template_engine.save_template(
                FileStorage(stream=BytesIO(valid_bytes), filename="good.xlsx"),
                "PROD1",
                "PROC1",
                "Admin",
            )
            with self.assertRaises(ValueError):
                template_engine.save_template(
                    FileStorage(stream=BytesIO(b"not-a-zip"), filename="bad.xlsx"),
                    "PROD1",
                    "PROC1",
                    "Admin",
                )
            path, name = template_engine.template_download_path("PROD1", "PROC1")
            self.assertEqual(name, "good.xlsx")
            self.assertEqual(path.read_bytes(), valid_bytes)

    # --- 9. CSV formula injection edge cases ---
    def test_csv_safe_neutralizes_leading_tab_cr_lf_and_formula_prefixes(self):
        payloads = [
            "=CMD|' /C calc'!A0",
            "+1+1",
            "-2+3",
            "@SUM(A1:A2)",
            "\tABC",
            "\rABC",
            "\n=1+1",
            "   =HYPERLINK(\"http://evil\")",
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                safe = dashboard._csv_safe(payload)
                self.assertTrue(safe.startswith("'"))
        self.assertEqual(dashboard._csv_safe("Normal text"), "Normal text")

    # --- 10. Error path leakage ---
    def test_requirement_errors_do_not_leak_internal_paths(self):
        app = Flask(__name__)
        app.secret_key = "leak-test"
        users = {"1": _SimpleUser(1, "ADMIN")}
        LoginManager(app).user_loader(lambda uid: users.get(uid))
        app.register_blueprint(requirements_route.requirement_blueprint)
        app.register_blueprint(admin_libraries.admin_blueprint)
        client = app.test_client()
        with client.session_transaction() as sess:
            sess["_user_id"] = "1"
            sess["_fresh"] = True

        secret_dir = self.root / "secret_internal_dir_xyz"
        with patch("src.requirement_file_manager.PRODUCT_ACTIVE_DIRECTORY", secret_dir), \
             patch("src.requirement_file_manager.PRODUCT_ARCHIVE_DIRECTORY", secret_dir), \
             patch.object(
                 admin_libraries,
                 "replace_product_catalog",
                 side_effect=OSError(f"failed at {secret_dir / 'file.xlsx'}"),
             ):
            up = client.post(
                "/api/admin/product-library/upload",
                data={"file": (BytesIO(b"x"), "Product_Library.xlsx")},
                content_type="multipart/form-data",
            )
            self.assertEqual(up.status_code, 500)
            self.assertNotIn("secret_internal_dir_xyz", up.get_json()["message"])

    # --- 11. SQL injection resilience on refactored B608 endpoints ---
    def test_sql_injection_payloads_in_filters_and_tab_keys_are_safely_rejected_or_bound(self):
        app = Flask(__name__)
        app.secret_key = "sqli-test"
        users = {"1": _SimpleUser(1, "ADMIN")}
        LoginManager(app).user_loader(lambda uid: users.get(uid))
        app.register_blueprint(request_groups.request_blueprint)
        client = app.test_client()
        with client.session_transaction() as sess:
            sess["_user_id"] = "1"
            sess["_fresh"] = True

        with patch.object(request_groups, "database", self.db), \
             patch.object(request_records, "database", self.db):
            r1 = client.get("/api/request-groups?product=' OR 1=1 --&status=APPROVED' OR '1'='1")
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r1.get_json(), [])

            r2 = client.post("/api/request-tabs/TOTAL' OR 1=1--/read")
            self.assertEqual(r2.status_code, 400)

    # --- 12. Password-change rotation, approve conflict, and spoofed submission ---
    def test_change_password_rotates_csrf_and_double_approve_returns_conflict(self):
        flask_app = self._make_full_app(allow_lan_http=True)
        client = flask_app.test_client()
        init_csrf = client.get("/api/auth/csrf-token").get_json()["csrfToken"]
        login_res = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "AdminPass123!"},
            headers={CSRF_HEADER_NAME: init_csrf},
        )
        self.assertEqual(login_res.status_code, 200)
        csrf = login_res.get_json()["csrfToken"]

        # Approve pending user once succeeds; second attempt conflicts (atomic state check)
        first = client.post(
            "/api/admin/users/4/approve",
            json={"approvedRole": "OPERATOR"},
            headers={CSRF_HEADER_NAME: csrf},
        )
        self.assertEqual(first.status_code, 200)
        second = client.post(
            "/api/admin/users/4/approve",
            json={"approvedRole": "OPERATOR"},
            headers={CSRF_HEADER_NAME: csrf},
        )
        self.assertEqual(second.status_code, 409)

        # Password change rotates CSRF token and invalidates old token
        pw_res = client.post(
            "/api/auth/change-password",
            json={
                "currentPassword": "AdminPass123!",
                "newPassword": "NewAdminPass456!",
                "confirmPassword": "NewAdminPass456!",
            },
            headers={CSRF_HEADER_NAME: csrf},
        )
        self.assertEqual(pw_res.status_code, 200)
        new_csrf = pw_res.get_json()["csrfToken"]
        self.assertNotEqual(new_csrf, csrf)

        stale_logout = client.post(
            "/api/auth/logout",
            headers={CSRF_HEADER_NAME: csrf},
        )
        self.assertEqual(stale_logout.status_code, 403)

    def test_submission_engine_rejects_spoofed_non_zip_xlsx(self):
        storage_root = self.root / "submissions_spoof"
        storage_root.mkdir()
        engine = SubmissionEngine(self.db, storage_root)
        fake_b64 = base64.b64encode(b"<html>fake excel</html>").decode("ascii")
        with self.assertRaises(ValueError):
            engine.upload("REQ-TEST-1", "fake.xlsx", fake_b64, "operator")

    def test_favicon_and_html_shells_expose_npi_icon(self):
        repo_root = Path(__file__).resolve().parents[1]
        static_dir = repo_root / "static"
        expected_ico = (static_dir / "npi_app.ico").read_bytes()
        expected_tag = '<link rel="icon" type="image/x-icon" href="/static/npi_app.ico">'
        for html_name in ("index.html", "admin.html", "login.html", "register.html"):
            with self.subTest(shell=html_name):
                content = (static_dir / html_name).read_text(encoding="utf-8")
                self.assertIn(expected_tag, content)

        flask_app = self._make_full_app(allow_lan_http=True)
        client = flask_app.test_client()
        for route in ("/favicon.ico", "/static/npi_app.ico"):
            with self.subTest(route=route):
                resp = client.get(route)
                try:
                    self.assertEqual(resp.status_code, 200)
                    self.assertEqual(resp.data, expected_ico)
                    self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
                finally:
                    resp.close()

    def test_register_accepts_five_char_password_and_rejects_four(self):
        flask_app = self._make_full_app(allow_lan_http=True)
        client = flask_app.test_client()
        token = client.get("/api/auth/csrf-token").get_json()["csrfToken"]

        too_short = client.post(
            "/api/auth/register",
            json={
                "displayName": "Short Pw",
                "username": "shortpw",
                "email": "short@example.com",
                "password": "abcd",
                "requestedRole": "OPERATOR",
            },
            headers={CSRF_HEADER_NAME: token},
        )
        self.assertEqual(too_short.status_code, 400)
        self.assertIn("5 characters", too_short.get_json()["message"])

        accepted = client.post(
            "/api/auth/register",
            json={
                "displayName": "Five Pw",
                "username": "fivepw",
                "email": "five@example.com",
                "password": "abcde",
                "requestedRole": "OPERATOR",
            },
            headers={CSRF_HEADER_NAME: token},
        )
        self.assertEqual(accepted.status_code, 201)
        self.assertEqual(accepted.get_json()["status"], "PENDING_APPROVAL")

    def test_profile_change_and_deletion_requests_notify_active_admins(self):
        flask_app = self._make_full_app(allow_lan_http=True)
        client = flask_app.test_client()
        init_csrf = client.get("/api/auth/csrf-token").get_json()["csrfToken"]
        login = client.post(
            "/api/auth/login",
            json={"username": "owner", "password": "OwnerPass123!"},
            headers={CSRF_HEADER_NAME: init_csrf},
        )
        self.assertEqual(login.status_code, 200)
        csrf = login.get_json()["csrfToken"]

        profile_res = client.post(
            "/api/auth/profile-change-request",
            json={
                "displayName": "Owner Renamed",
                "username": "owner",
                "email": "owner@example.com",
            },
            headers={CSRF_HEADER_NAME: csrf},
        )
        self.assertEqual(profile_res.status_code, 201)

        cancel_res = client.post(
            "/api/auth/account-change-request/cancel",
            headers={CSRF_HEADER_NAME: csrf},
        )
        self.assertEqual(cancel_res.status_code, 200)

        delete_res = client.post(
            "/api/auth/delete-account",
            json={"password": "OwnerPass123!"},
            headers={CSRF_HEADER_NAME: csrf},
        )
        self.assertEqual(delete_res.status_code, 201)

        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT notification_type, title
                FROM notifications
                WHERE user_id = 1
                ORDER BY notification_id
                """
            ).fetchall()
            audit_actions = [
                row["action_code"]
                for row in conn.execute(
                    """
                    SELECT action_code
                    FROM audit_logs
                    WHERE entity_type = 'ACCOUNT_CHANGE_REQUEST'
                    ORDER BY rowid
                    """
                ).fetchall()
            ]
        self.assertEqual(
            [(r["notification_type"], r["title"]) for r in rows],
            [
                ("ACCOUNT_CHANGE_REQUESTED", "New profile change request"),
                ("ACCOUNT_CHANGE_REQUESTED", "New account deletion request"),
            ],
        )
        self.assertEqual(
            audit_actions,
            [
                "PROFILE_CHANGE_REQUESTED",
                "ACCOUNT_CHANGE_REQUEST_CANCELLED",
                "ACCOUNT_DELETION_REQUESTED",
            ],
        )

    def test_deleting_pending_user_clears_pending_queues_and_change_requests(self):
        flask_app = self._make_full_app(allow_lan_http=True)
        client = flask_app.test_client()
        init_csrf = client.get("/api/auth/csrf-token").get_json()["csrfToken"]
        login = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "AdminPass123!"},
            headers={CSRF_HEADER_NAME: init_csrf},
        )
        self.assertEqual(login.status_code, 200)
        csrf = login.get_json()["csrfToken"]

        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO account_change_requests
                    (user_id, request_type, requested_profile_json, status, requested_at_utc)
                VALUES (4, 'PROFILE_UPDATE', '{"username":"pending2","email":"p2@example.com","displayName":"P2"}', 'PENDING', ?)
                """,
                (datetime.now(timezone.utc).isoformat(),),
            )
            conn.commit()

        before_counts = client.get("/api/admin/work-queue-counts").get_json()
        self.assertEqual(before_counts["pendingUsers"], 1)
        self.assertEqual(before_counts["pendingAccountChanges"], 1)

        del_res = client.post(
            "/api/admin/users/4/delete",
            headers={CSRF_HEADER_NAME: csrf},
        )
        self.assertEqual(del_res.status_code, 200)

        after_counts = client.get("/api/admin/work-queue-counts").get_json()
        self.assertEqual(after_counts["pendingUsers"], 0)
        self.assertEqual(after_counts["pendingAccountChanges"], 0)
        self.assertEqual(client.get("/api/admin/users/pending").get_json()["users"], [])
        self.assertEqual(client.get("/api/admin/account-change-requests").get_json()["requests"], [])

        with self.db.connect() as conn:
            u4 = conn.execute("SELECT account_status, deleted_at_utc FROM users WHERE user_id = 4").fetchone()
            cr = conn.execute("SELECT status FROM account_change_requests WHERE user_id = 4").fetchone()
        self.assertNotEqual(u4["account_status"], "PENDING_APPROVAL")
        self.assertIsNotNone(u4["deleted_at_utc"])
        self.assertEqual(cr["status"], "CANCELLED")

    def test_case_insensitive_username_uniqueness_and_five_char_password_change(self):
        flask_app = self._make_full_app(allow_lan_http=True)
        client = flask_app.test_client()
        token = client.get("/api/auth/csrf-token").get_json()["csrfToken"]

        dup_reg = client.post(
            "/api/auth/register",
            json={
                "displayName": "Owner Case",
                "username": "OWNER",
                "email": "ownercase@example.com",
                "password": "abcde",
                "requestedRole": "OWNER",
            },
            headers={CSRF_HEADER_NAME: token},
        )
        self.assertEqual(dup_reg.status_code, 409)

        login = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "AdminPass123!"},
            headers={CSRF_HEADER_NAME: token},
        )
        csrf = login.get_json()["csrfToken"]
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO account_change_requests
                    (user_id, request_type, requested_profile_json, status, requested_at_utc)
                VALUES (2, 'PROFILE_UPDATE', '{"username":"OPERATOR","email":"owner@example.com","display_name":"Owner User"}', 'PENDING', ?)
                """,
                (datetime.now(timezone.utc).isoformat(),),
            )
            cr_id = cur.lastrowid
            conn.commit()
        conflict_decision = client.post(
            f"/api/admin/account-change-requests/{cr_id}/decision",
            json={"decision": "APPROVE"},
            headers={CSRF_HEADER_NAME: csrf},
        )
        self.assertEqual(conflict_decision.status_code, 409)

        too_short = client.post(
            "/api/auth/change-password",
            json={"currentPassword": "AdminPass123!", "newPassword": "abcd", "confirmPassword": "abcd"},
            headers={CSRF_HEADER_NAME: csrf},
        )
        self.assertEqual(too_short.status_code, 400)
        ok_five = client.post(
            "/api/auth/change-password",
            json={"currentPassword": "AdminPass123!", "newPassword": "abcde", "confirmPassword": "abcde"},
            headers={CSRF_HEADER_NAME: csrf},
        )
        self.assertEqual(ok_five.status_code, 200)

    def test_email_removed_across_register_profile_and_admin(self):
        digest_before = database_schema_digest(self.db_path)
        flask_app = self._make_full_app(allow_lan_http=True)
        client = flask_app.test_client()
        token = client.get("/api/auth/csrf-token").get_json()["csrfToken"]

        # 1. Two users register without email -> distinct internal placeholders, DB schema_digest unchanged
        r1 = client.post(
            "/api/auth/register",
            json={
                "displayName": "No Email One",
                "username": "noemail1",
                "password": "abcde",
                "requestedRole": "OPERATOR",
            },
            headers={CSRF_HEADER_NAME: token},
        )
        self.assertEqual(r1.status_code, 201)
        r2 = client.post(
            "/api/auth/register",
            json={
                "displayName": "No Email Two",
                "username": "noemail2",
                "password": "abcde",
                "requestedRole": "OWNER",
            },
            headers={CSRF_HEADER_NAME: token},
        )
        self.assertEqual(r2.status_code, 201)
        self.assertEqual(database_schema_digest(self.db_path), digest_before)

        with self.db.connect() as conn:
            emails = [
                row["email"]
                for row in conn.execute(
                    "SELECT email FROM users WHERE username IN ('noemail1', 'noemail2') ORDER BY username"
                ).fetchall()
            ]
        self.assertEqual(len(emails), 2)
        self.assertNotEqual(emails[0], emails[1])
        for placeholder in emails:
            self.assertTrue(placeholder.startswith("no-email+"))
            self.assertTrue(placeholder.endswith("@local.invalid"))

        # 2. Login, /api/me, /api/operators, /api/admin/users* do NOT expose email
        admin_client = flask_app.test_client()
        ad_init = admin_client.get("/api/auth/csrf-token").get_json()["csrfToken"]
        ad_login = admin_client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "AdminPass123!"},
            headers={CSRF_HEADER_NAME: ad_init},
        )
        self.assertEqual(ad_login.status_code, 200)
        self.assertNotIn("email", ad_login.get_json()["user"])
        ad_csrf = ad_login.get_json()["csrfToken"]
        self.assertNotIn("email", admin_client.get("/api/me").get_json()["user"])
        for u in admin_client.get("/api/admin/users").get_json()["users"]:
            self.assertNotIn("email", u)
        for u in admin_client.get("/api/admin/users/pending").get_json()["users"]:
            self.assertNotIn("email", u)
        for op in admin_client.get("/api/operators").get_json()["operators"]:
            self.assertNotIn("email", op)

        # Admin direct profile self-update without email succeeds and checks username case-insensitively
        dup_admin = admin_client.post(
            "/api/auth/profile-change-request",
            json={"displayName": "Admin", "username": "OWNER"},
            headers={CSRF_HEADER_NAME: ad_csrf},
        )
        self.assertEqual(dup_admin.status_code, 409)
        ok_admin = admin_client.post(
            "/api/auth/profile-change-request",
            json={"displayName": "Admin Updated", "username": "admin"},
            headers={CSRF_HEADER_NAME: ad_csrf},
        )
        self.assertEqual(ok_admin.status_code, 200)
        self.assertNotIn("email", ok_admin.get_json()["profile"])

        # 3. Non-admin profile change request without email + Admin approval succeeds
        op_client = flask_app.test_client()
        op_init = op_client.get("/api/auth/csrf-token").get_json()["csrfToken"]
        op_login = op_client.post(
            "/api/auth/login",
            json={"username": "operator", "password": "OperatorPass123!"},
            headers={CSRF_HEADER_NAME: op_init},
        )
        self.assertEqual(op_login.status_code, 200)
        op_csrf = op_login.get_json()["csrfToken"]
        op_req = op_client.post(
            "/api/auth/profile-change-request",
            json={"displayName": "Operator Renamed", "username": "operator_new"},
            headers={CSRF_HEADER_NAME: op_csrf},
        )
        self.assertEqual(op_req.status_code, 201)

        pending_reqs = admin_client.get("/api/admin/account-change-requests").get_json()["requests"]
        self.assertEqual(len(pending_reqs), 1)
        self.assertNotIn("email", pending_reqs[0])
        cr_id = pending_reqs[0]["change_request_id"]
        approve_res = admin_client.post(
            f"/api/admin/account-change-requests/{cr_id}/decision",
            json={"decision": "APPROVE"},
            headers={CSRF_HEADER_NAME: ad_csrf},
        )
        self.assertEqual(approve_res.status_code, 200)
        with self.db.connect() as conn:
            op_row = conn.execute(
                "SELECT username, display_name FROM users WHERE user_id = 3"
            ).fetchone()
        self.assertEqual((op_row["username"], op_row["display_name"]), ("operator_new", "Operator Renamed"))

        # 4. Legacy pending PROFILE_UPDATE row containing "email" in JSON still approves cleanly
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO account_change_requests
                    (user_id, request_type, requested_profile_json, status, requested_at_utc)
                VALUES (2, 'PROFILE_UPDATE', '{"username":"owner_v2","email":"legacy@example.com","display_name":"Owner V2"}', 'PENDING', ?)
                """,
                (datetime.now(timezone.utc).isoformat(),),
            )
            legacy_id = cur.lastrowid
            conn.commit()
        legacy_approve = admin_client.post(
            f"/api/admin/account-change-requests/{legacy_id}/decision",
            json={"decision": "APPROVE"},
            headers={CSRF_HEADER_NAME: ad_csrf},
        )
        self.assertEqual(legacy_approve.status_code, 200)
        with self.db.connect() as conn:
            owner_row = conn.execute(
                "SELECT username, display_name FROM users WHERE user_id = 2"
            ).fetchone()
        self.assertEqual((owner_row["username"], owner_row["display_name"]), ("owner_v2", "Owner V2"))

    def test_must_change_password_survives_auth_version_bump_and_admin_page_redirects(self):
        flask_app = self._make_full_app(allow_lan_http=True)
        anon_client = flask_app.test_client()
        anon_admin = anon_client.get("/admin", follow_redirects=False)
        self.assertEqual(anon_admin.status_code, 302)
        self.assertTrue(anon_admin.headers["Location"].endswith("/login"))

        owner_client = flask_app.test_client()
        owner_csrf = owner_client.get("/api/auth/csrf-token").get_json()["csrfToken"]
        owner_client.post(
            "/api/auth/login",
            json={"username": "owner", "password": "OwnerPass123!"},
            headers={CSRF_HEADER_NAME: owner_csrf},
        )
        owner_admin = owner_client.get("/admin", follow_redirects=False)
        self.assertEqual(owner_admin.status_code, 403)

        admin_client = flask_app.test_client()
        init_csrf = admin_client.get("/api/auth/csrf-token").get_json()["csrfToken"]
        admin_login = admin_client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "AdminPass123!"},
            headers={CSRF_HEADER_NAME: init_csrf},
        )
        admin_csrf = admin_login.get_json()["csrfToken"]
        reset_res = admin_client.post(
            "/api/admin/users/3/reset-password",
            headers={CSRF_HEADER_NAME: admin_csrf},
        )
        self.assertEqual(reset_res.status_code, 200)
        temp_pw = reset_res.get_json()["temporaryPassword"]

        op_client = flask_app.test_client()
        op_init = op_client.get("/api/auth/csrf-token").get_json()["csrfToken"]
        op_login = op_client.post(
            "/api/auth/login",
            json={"username": "operator", "password": temp_pw},
            headers={CSRF_HEADER_NAME: op_init},
        )
        self.assertEqual(op_login.status_code, 200)
        self.assertTrue(op_login.get_json()["user"]["mustChangePassword"])
        op_csrf = op_login.get_json()["csrfToken"]

        # Admin bumps operator role (auth_version++) while must_change_password is still pending
        role_res = admin_client.post(
            "/api/admin/users/3/change-role",
            json={"role": "OWNER"},
            headers={CSRF_HEADER_NAME: admin_csrf},
        )
        self.assertEqual(role_res.status_code, 200)
        # Re-login after auth_version revocation -> mustChangePassword MUST still be True
        op_relogin_csrf = op_client.get("/api/auth/csrf-token").get_json()["csrfToken"]
        op_relogin = op_client.post(
            "/api/auth/login",
            json={"username": "operator", "password": temp_pw},
            headers={CSRF_HEADER_NAME: op_relogin_csrf},
        )
        self.assertEqual(op_relogin.status_code, 200)
        self.assertTrue(op_relogin.get_json()["user"]["mustChangePassword"])
        me_res = op_client.get("/api/me")
        self.assertEqual(me_res.status_code, 200)
        self.assertTrue(me_res.get_json()["user"]["mustChangePassword"])
        self.assertEqual(op_client.get("/api/requests").status_code, 403)

        # Promote operator to active admin while must_change_password is set -> /admin redirects to /
        promote_res = admin_client.post(
            "/api/admin/users/3/promote-admin",
            headers={CSRF_HEADER_NAME: admin_csrf},
        )
        self.assertEqual(promote_res.status_code, 200)
        op_admin_csrf = op_client.get("/api/auth/csrf-token").get_json()["csrfToken"]
        op_admin_login = op_client.post(
            "/api/auth/login",
            json={"username": "operator", "password": temp_pw},
            headers={CSRF_HEADER_NAME: op_admin_csrf},
        )
        self.assertEqual(op_admin_login.status_code, 200)
        self.assertTrue(op_admin_login.get_json()["user"]["mustChangePassword"])
        must_admin_page = op_client.get("/admin", follow_redirects=False)
        self.assertEqual(must_admin_page.status_code, 302)
        self.assertTrue(must_admin_page.headers["Location"].endswith("/"))

        # Approval & rejection audit logs are written
        admin_client.post("/api/admin/users/4/approve", json={"approvedRole": "OPERATOR"}, headers={CSRF_HEADER_NAME: admin_csrf})
        with self.db.connect() as conn:
            user_audits = [
                r["action_code"]
                for r in conn.execute(
                    "SELECT action_code FROM audit_logs WHERE entity_type='USER' AND entity_id='4' ORDER BY rowid"
                ).fetchall()
            ]
        self.assertIn("USER_APPROVED", user_audits)

    def test_removed_operator_loses_access_to_approved_group_child_and_admin_group_override_audits(self):
        flask_app = self._make_full_app(allow_lan_http=True)
        patched_engine = RequestEngine(self.db)
        sub_dir = self.root / "sec_submissions"
        sub_dir.mkdir(exist_ok=True)
        patched_sub_engine = SubmissionEngine(self.db, sub_dir)
        with patch.object(request_groups, "database", self.db), \
             patch.object(request_records, "database", self.db), \
             patch.object(request_records, "request_engine", patched_engine), \
             patch.object(requests_route, "database", self.db), \
             patch.object(requests_route, "request_engine", patched_engine), \
             patch.object(submissions_route, "database", self.db), \
             patch.object(submissions_route, "submission_engine", patched_sub_engine), \
             patch.object(admin_requests, "get_connection", self.db.connect):
            with self.db.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO users (
                        user_id, username, email, password_hash, display_name,
                        requested_role, approved_role, account_status,
                        requested_at_utc, approved_at_utc, is_active, auth_version
                    ) VALUES (5, 'operator2', 'op2@example.com', ?, 'Operator Two',
                              'OPERATOR', 'OPERATOR', 'ACTIVE', '2026-10-01', '2026-10-01', 1, 1)
                    """,
                    (self.hasher.hash("Operator2Pass!"),),
                )
                conn.execute(
                    """
                    INSERT INTO request_groups
                        (group_id, package_code, product_code, product_name,
                         group_name, status, created_by, created_by_user_id,
                         assigned_operator_user_id, assigned_operator_name, created_at)
                    VALUES ('GRP-SEC', 'PKG-1', 'PROD-1', 'Prod One',
                            'Security Req', 'PENDING_REQUEST', 'Owner User', 2,
                            3, 'Operator User', '2026-10-01T00:00:00')
                    """
                )
                conn.execute(
                    "INSERT INTO request_group_operators VALUES ('GRP-SEC', 3, 'Operator User')"
                )
                conn.execute(
                    """
                    INSERT INTO request_group_processes
                        (group_id, process_order, process_code, process_name, items_json, request_id, requires_excel)
                    VALUES
                        ('GRP-SEC', 1, 'P1', 'Approved Proc', '[]', 'REQ-SEC-1', 1),
                        ('GRP-SEC', 2, 'P2', 'Open Proc', '[]', 'REQ-SEC-2', 1)
                    """
                )
                conn.execute(
                    """
                    INSERT INTO requests
                        (request_id, status, request_group_id, process_name,
                         created_by_user_id, assigned_operator_user_id, assigned_operator_name)
                    VALUES
                        ('REQ-SEC-1', 'APPROVED', 'GRP-SEC', 'Approved Proc', 2, 3, 'Operator User'),
                        ('REQ-SEC-2', 'PENDING_REQUEST', 'GRP-SEC', 'Open Proc', 2, 3, 'Operator User')
                    """
                )
                conn.commit()

            op_client = flask_app.test_client()
            op_init = op_client.get("/api/auth/csrf-token").get_json()["csrfToken"]
            op_login = op_client.post(
                "/api/auth/login",
                json={"username": "operator", "password": "OperatorPass123!"},
                headers={CSRF_HEADER_NAME: op_init},
            )
            self.assertEqual(op_login.status_code, 200)

            # Before removal: 2-process group counts as 1 request in /api/request-counts
            counts_before = op_client.get("/api/request-counts").get_json()
            self.assertEqual(counts_before["total"], 1)
            self.assertEqual(counts_before["counts"].get("APPROVED"), 1)
            self.assertEqual(counts_before["counts"].get("PENDING_REQUEST"), 1)

            # Owner reassigns group from Operator 3 to Operator 5
            owner_client = flask_app.test_client()
            ow_init = owner_client.get("/api/auth/csrf-token").get_json()["csrfToken"]
            ow_login = owner_client.post(
                "/api/auth/login",
                json={"username": "owner", "password": "OwnerPass123!"},
                headers={CSRF_HEADER_NAME: ow_init},
            )
            ow_csrf = ow_login.get_json()["csrfToken"]
            reassign = owner_client.post(
                "/api/request-groups/GRP-SEC/operators",
                json={"operatorUserIds": [5], "expectedOperatorUserIds": [3]},
                headers={CSRF_HEADER_NAME: ow_csrf},
            )
            self.assertEqual(reassign.status_code, 200)

            # Abuse test: removed operator 3 cannot read already-APPROVED child process REQ-SEC-1
            self.assertEqual(op_client.get("/api/requests/REQ-SEC-1").status_code, 403)
            self.assertEqual(op_client.get("/api/request-counts").get_json()["total"], 0)

            # Abuse test: operator 5 cannot submit an individual grouped process via /api/submissions/<id>/submit
            op2_client = flask_app.test_client()
            op2_init = op2_client.get("/api/auth/csrf-token").get_json()["csrfToken"]
            op2_login = op2_client.post(
                "/api/auth/login",
                json={"username": "operator2", "password": "Operator2Pass!"},
                headers={CSRF_HEADER_NAME: op2_init},
            )
            op2_csrf = op2_login.get_json()["csrfToken"]
            with self.db.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO submissions
                        (submission_id, request_id, version, original_name,
                         stored_path, uploaded_by, uploaded_at, status)
                    VALUES ('SUB-SEC-2', 'REQ-SEC-2', 1, 'sec.xlsx',
                            'REQ-SEC-2/version_001/original.xlsx', 'Operator Two',
                            '2026-10-01T00:00:00', 'UPLOADED')
                    """
                )
                conn.commit()
            single_submit = op2_client.post(
                "/api/submissions/SUB-SEC-2/submit",
                headers={CSRF_HEADER_NAME: op2_csrf},
            )
            self.assertEqual(single_submit.status_code, 409)

            # Admin status override writes audit_logs and notifies Owner + assigned Operator 5
            admin_client = flask_app.test_client()
            ad_init = admin_client.get("/api/auth/csrf-token").get_json()["csrfToken"]
            ad_login = admin_client.post(
                "/api/auth/login",
                json={"username": "admin", "password": "AdminPass123!"},
                headers={CSRF_HEADER_NAME: ad_init},
            )
            ad_csrf = ad_login.get_json()["csrfToken"]
            override = admin_client.post(
                "/api/admin/request-groups/GRP-SEC/status",
                json={"newStatus": "CANCELLED", "note": "Admin audit test"},
                headers={CSRF_HEADER_NAME: ad_csrf},
            )
            self.assertEqual(override.status_code, 200)
            with self.db.connect() as conn:
                auds = [
                    r["action_code"]
                    for r in conn.execute(
                        "SELECT action_code FROM audit_logs WHERE entity_type='REQUEST_GROUP' AND entity_id='GRP-SEC' ORDER BY rowid"
                    ).fetchall()
                ]
                notifs = [
                    r["user_id"]
                    for r in conn.execute(
                        "SELECT user_id FROM notifications WHERE notification_type='ADMIN_REQUEST_GROUP_STATUS_CHANGED' AND request_id='GRP-SEC' ORDER BY user_id"
                    ).fetchall()
                ]
            self.assertEqual(
                auds,
                ["REQUEST_GROUP_OPERATORS_CHANGED", "ADMIN_REQUEST_GROUP_STATUS_CHANGED"],
            )
            self.assertEqual(notifs, [2, 5])

            # Whole-Request unification: calling child /notes, /approve, /reject, or /api/admin/requests/<child>/status mutates the ENTIRE Request
            note_via_child = owner_client.post(
                "/api/requests/REQ-SEC-2/notes",
                json={"note": "Whole request note via child"},
                headers={CSRF_HEADER_NAME: ow_csrf},
            )
            self.assertEqual(note_via_child.status_code, 201)
            with self.db.connect() as conn:
                note_targets = [
                    r["request_id"]
                    for r in conn.execute(
                        "SELECT request_id FROM history WHERE note='Owner note: Whole request note via child' ORDER BY request_id"
                    ).fetchall()
                ]
            self.assertEqual(note_targets, ["REQ-SEC-1", "REQ-SEC-2"])

            # Admin status override on child REQ-SEC-1 updates GRP-SEC and BOTH children to PENDING_REVIEW
            with self.db.connect() as conn:
                conn.execute("UPDATE submissions SET status='SUBMITTED' WHERE submission_id='SUB-SEC-2'")
                conn.commit()
            admin_via_child = admin_client.post(
                "/api/admin/requests/REQ-SEC-1/status",
                json={"newStatus": "PENDING_REVIEW", "note": "Reset full request via child"},
                headers={CSRF_HEADER_NAME: ad_csrf},
            )
            self.assertEqual(admin_via_child.status_code, 200)
            with self.db.connect() as conn:
                child_statuses = [
                    (r["request_id"], r["status"])
                    for r in conn.execute("SELECT request_id, status FROM requests WHERE request_group_id='GRP-SEC' ORDER BY request_id").fetchall()
                ]
                grp_status = conn.execute("SELECT status FROM request_groups WHERE group_id='GRP-SEC'").fetchone()["status"]
            self.assertEqual(child_statuses, [("REQ-SEC-1", "PENDING_REVIEW"), ("REQ-SEC-2", "PENDING_REVIEW")])
            self.assertEqual(grp_status, "PENDING_REVIEW")

            # Owner approving child REQ-SEC-1 approves the ENTIRE Request (GRP-SEC + BOTH children)
            approve_via_child = owner_client.post(
                "/api/requests/REQ-SEC-1/approve",
                json={"note": "Approve whole request via child"},
                headers={CSRF_HEADER_NAME: ow_csrf},
            )
            self.assertEqual(approve_via_child.status_code, 200)
            with self.db.connect() as conn:
                final_statuses = [
                    (r["request_id"], r["status"])
                    for r in conn.execute("SELECT request_id, status FROM requests WHERE request_group_id='GRP-SEC' ORDER BY request_id").fetchall()
                ]
                final_grp = conn.execute("SELECT status FROM request_groups WHERE group_id='GRP-SEC'").fetchone()["status"]
            self.assertEqual(final_statuses, [("REQ-SEC-1", "APPROVED"), ("REQ-SEC-2", "APPROVED")])
            self.assertEqual(final_grp, "APPROVED")

    def test_co_operator_upload_notifies_teammate_and_guards_stale_submit(self):
        flask_app = self._make_full_app(allow_lan_http=True)
        patched_engine = RequestEngine(self.db)
        sub_dir = self.root / "coop_submissions"
        sub_dir.mkdir(exist_ok=True)
        patched_sub_engine = SubmissionEngine(self.db, sub_dir)
        with patch.object(request_groups, "database", self.db), \
             patch.object(request_records, "database", self.db), \
             patch.object(request_records, "request_engine", patched_engine), \
             patch.object(requests_route, "database", self.db), \
             patch.object(requests_route, "request_engine", patched_engine), \
             patch.object(submissions_route, "database", self.db), \
             patch.object(submissions_route, "submission_engine", patched_sub_engine):
            with self.db.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO users (
                        user_id, username, email, password_hash, display_name,
                        requested_role, approved_role, account_status,
                        requested_at_utc, approved_at_utc, is_active, auth_version
                    ) VALUES (5, 'operator2', 'no-email+op2@local.invalid', ?, 'Operator Two',
                              'OPERATOR', 'OPERATOR', 'ACTIVE', '2026-10-01', '2026-10-01', 1, 1)
                    """,
                    (self.hasher.hash("Operator2Pass!"),),
                )
                conn.execute(
                    """
                    INSERT INTO request_groups
                        (group_id, package_code, product_code, product_name, group_name,
                         status, created_by, created_by_user_id, assigned_operator_user_id,
                         assigned_operator_name, created_at)
                    VALUES ('GRP-COOP', 'PKG-1', 'PROD-1', 'Product One', 'Coop Request',
                            'PENDING_REQUEST', 'Owner User', 2, 3, 'Operator User', '2026-10-01')
                    """
                )
                conn.execute(
                    """
                    INSERT INTO request_group_operators (group_id, operator_user_id, operator_name)
                    VALUES ('GRP-COOP', 3, 'Operator User'), ('GRP-COOP', 5, 'Operator Two')
                    """
                )
                conn.execute(
                    """
                    INSERT INTO requests
                        (request_id, package_code, product_code, product_name, process_code,
                         process_name, status, created_by, created_by_user_id,
                         assigned_operator_user_id, assigned_operator_name, created_at,
                         request_group_id)
                    VALUES ('REQ-COOP-1', 'PKG-1', 'PROD-1', 'Product One', 'PROC-1',
                            'Process 1', 'PENDING_REQUEST', 'Owner User', 2, 3,
                            'Operator User', '2026-10-01', 'GRP-COOP')
                    """
                )
                conn.execute(
                    """
                    INSERT INTO request_group_processes
                        (group_id, process_order, process_code, process_name, items_json,
                         request_id, requires_excel)
                    VALUES ('GRP-COOP', 1, 'PROC-1', 'Process 1', '[]', 'REQ-COOP-1', 1)
                    """
                )
                conn.commit()

            op1 = flask_app.test_client()
            op1_init = op1.get("/api/auth/csrf-token").get_json()["csrfToken"]
            op1_csrf = op1.post(
                "/api/auth/login",
                json={"username": "operator", "password": "OperatorPass123!"},
                headers={CSRF_HEADER_NAME: op1_init},
            ).get_json()["csrfToken"]

            op2 = flask_app.test_client()
            op2_init = op2.get("/api/auth/csrf-token").get_json()["csrfToken"]
            op2_csrf = op2.post(
                "/api/auth/login",
                json={"username": "operator2", "password": "Operator2Pass!"},
                headers={CSRF_HEADER_NAME: op2_init},
            ).get_json()["csrfToken"]

            # 1. Op1 uploads v1 -> notifies Op2 (user 5) only, not self (user 3) and not Owner (user 2)
            up1 = op1.post(
                "/api/requests/REQ-COOP-1/upload",
                data={"file": (BytesIO(_make_valid_xlsx_bytes()), "coop_v1.xlsx")},
                content_type="multipart/form-data",
                headers={CSRF_HEADER_NAME: op1_csrf},
            )
            self.assertEqual(up1.status_code, 201)
            sub_v1 = up1.get_json()["submissionId"]

            with self.db.connect() as conn:
                notif_targets = [
                    (r["user_id"], r["notification_type"], r["request_id"])
                    for r in conn.execute(
                        "SELECT user_id, notification_type, request_id FROM notifications ORDER BY notification_id"
                    ).fetchall()
                ]
            self.assertEqual(notif_targets, [(5, "SUBMISSION_UPLOADED", "GRP-COOP")])

            # 2. Op1 uploads newer v2 while Op2 still expects v1 -> Op2's stale submit gets 409 STALE_SUBMISSIONS
            up2 = op1.post(
                "/api/requests/REQ-COOP-1/upload",
                data={"file": (BytesIO(_make_valid_xlsx_bytes()), "coop_v2.xlsx")},
                content_type="multipart/form-data",
                headers={CSRF_HEADER_NAME: op1_csrf},
            )
            self.assertEqual(up2.status_code, 201)
            sub_v2 = up2.get_json()["submissionId"]
            self.assertNotEqual(sub_v1, sub_v2)

            stale_submit = op2.post(
                "/api/request-groups/GRP-COOP/submit",
                json={"expectedSubmissionIds": {"REQ-COOP-1": sub_v1}},
                headers={CSRF_HEADER_NAME: op2_csrf},
            )
            self.assertEqual(stale_submit.status_code, 409)
            self.assertEqual(stale_submit.get_json()["status"], "STALE_SUBMISSIONS")
            with self.db.connect() as conn:
                grp_status = conn.execute(
                    "SELECT status FROM request_groups WHERE group_id = 'GRP-COOP'"
                ).fetchone()["status"]
            self.assertEqual(grp_status, "PENDING_REQUEST")

            # 3. Op2 refreshes and submits with v2 -> 200 PENDING_REVIEW
            ok_submit = op2.post(
                "/api/request-groups/GRP-COOP/submit",
                json={"expectedSubmissionIds": {"REQ-COOP-1": sub_v2}},
                headers={CSRF_HEADER_NAME: op2_csrf},
            )
            self.assertEqual(ok_submit.status_code, 200)
            self.assertEqual(ok_submit.get_json()["status"], "PENDING_REVIEW")


if __name__ == "__main__":
    unittest.main()
