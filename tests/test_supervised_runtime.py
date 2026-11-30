from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import types
import unittest
from unittest.mock import patch

from flask import Flask, send_from_directory

from src.supervised_runtime import (
    attach_supervised_runtime, read_control_user, schema_digest, validate_supervised_schema,
    version_static_urls,
)


class SupervisedRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.database = Path(self.temporary.name) / "sample.db"
        with closing(sqlite3.connect(self.database)) as connection:
            connection.executescript("""
                CREATE TABLE users (
                  user_id INTEGER PRIMARY KEY, username TEXT, email TEXT, display_name TEXT,
                  requested_role TEXT, approved_role TEXT, account_status TEXT, is_active INTEGER,
                  auth_version INTEGER, deleted_at_utc TEXT);
                CREATE TABLE user_sessions (
                  session_id TEXT PRIMARY KEY, user_id INTEGER, revoked_at_utc TEXT,
                  last_activity_at_utc TEXT);
                INSERT INTO users VALUES (
                  1,'fixture','fixture@example.test','Fixture','ADMIN','ADMIN','ACTIVE',1,1,NULL);
                INSERT INTO user_sessions VALUES ('fixture-session',1,NULL,'unchanged');
            """)
            connection.commit()

    def test_schema_digest_does_not_change_from_data_writes_but_detects_migration(self):
        before = schema_digest(self.database)
        with closing(sqlite3.connect(self.database)) as connection:
            connection.execute("UPDATE users SET display_name='Updated' WHERE user_id=1")
            connection.commit()
        self.assertEqual(schema_digest(self.database), before)
        with patch.dict(os.environ, {"NPI_SCHEMA_DIGEST": before}):
            validate_supervised_schema(self.database)
            with closing(sqlite3.connect(self.database)) as connection:
                connection.execute("ALTER TABLE users ADD COLUMN forbidden TEXT")
                connection.commit()
            with self.assertRaisesRegex(RuntimeError, "schema changed"):
                validate_supervised_schema(self.database)

    def test_control_auth_is_read_only_and_checks_session_revocation_and_auth_version(self):
        state = {"auth_version": 1, "session_management_id": "fixture-session"}
        user = read_control_user(self.database, "1", state)
        self.assertEqual(user.approved_role, "ADMIN")
        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(connection.execute("SELECT last_activity_at_utc FROM user_sessions").fetchone()[0],
                             "unchanged")
            connection.execute("UPDATE user_sessions SET revoked_at_utc='revoked'")
            connection.commit()
        self.assertIsNone(read_control_user(self.database, "1", state))
        self.assertIsNone(read_control_user(self.database, "1", dict(state, auth_version=2)))

    def test_missing_database_is_not_created_for_health(self):
        missing = self.database.parent / "missing.db"
        with self.assertRaises(sqlite3.OperationalError):
            schema_digest(missing)
        self.assertFalse(missing.exists())

    def test_health_cache_headers_and_runtime_control_gate(self):
        static = self.database.parent / "static"
        static.mkdir()
        (static / "index.html").write_text('<script src="/static/js/app.js"></script>')
        (static / "image.png").write_bytes(b"fixture asset")
        class Channel:
            def __init__(self, handler, **kwargs):
                self.handler = handler
            def start(self):
                pass
        app = Flask(__name__, static_folder=str(static))
        app.add_url_rule("/", view_func=lambda: send_from_directory(static, "index.html"))
        environment = {
            "NPI_CONTROL_PIPE": "fixture", "NPI_RUNTIME_PIPE": "fixture-runtime",
            "NPI_RUNTIME_KEY": "a" * 64, "NPI_UI_VERSION": "1.0.1",
            "NPI_BACKEND_VERSION": "1.0.0", "NPI_SCHEMA_DIGEST": schema_digest(self.database),
        }
        with patch.dict(os.environ, environment), patch.dict(
                "sys.modules", {"src.host_control": types.SimpleNamespace(ControlServer=Channel)}):
            attach_supervised_runtime(app, self.database, static)
            client = app.test_client()
            self.assertEqual(client.get("/").headers["Cache-Control"], "no-store")
            partial = client.get("/", headers={"Range": "bytes=0-25"})
            self.assertEqual(partial.status_code, 200)
            self.assertNotIn("Content-Range", partial.headers)
            self.assertIn(b"ui=1.0.1", partial.data)
            conditional = client.get("/", headers={
                "If-Modified-Since": client.get("/").headers["Last-Modified"],
            })
            self.assertEqual(conditional.status_code, 200)
            self.assertIn(b"ui=1.0.1", conditional.data)
            self.assertEqual(client.get("/static/image.png").headers["Cache-Control"], "no-store")
            self.assertEqual(client.get("/health/ready").json["ui"], "1.0.1")
            channel = app.extensions["runtime_control"]
            self.assertEqual(channel.handler({"operation": "quiesce"}), {"inFlight": 0})
            self.assertEqual(client.get("/").status_code, 503)
            self.assertEqual(client.get("/health/ready").status_code, 200)
            channel.handler({"operation": "resume"})
            self.assertEqual(client.get("/").status_code, 200)
            with closing(sqlite3.connect(self.database)) as connection:
                connection.execute("CREATE TABLE forbidden (data TEXT)")
                connection.commit()
            self.assertEqual(client.get("/health/ready").status_code, 503)

    def test_static_asset_urls_include_ui_identity_without_losing_existing_parameters(self):
        html = '<script src="/static/js/app.js?v=5"></script><link href="/static/app.css">'
        versioned = version_static_urls(html, "1.2.3")
        self.assertIn('src="/static/js/app.js?v=5&amp;ui=1.2.3"', versioned)
        self.assertIn('href="/static/app.css?ui=1.2.3"', versioned)
        self.assertEqual(version_static_urls(versioned, "1.2.3"), versioned)
        self.assertEqual(version_static_urls('<img src="https://example.test/image">', "1.2.3"),
                         '<img src="https://example.test/image">')


if __name__ == "__main__":
    unittest.main()
