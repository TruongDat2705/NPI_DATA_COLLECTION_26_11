import json
from pathlib import Path
import socket
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import app as app_factory
from scripts.apply_release import (
    rollback_from_backup,
    sha256_file,
    update_from_release,
    verify_release_archive,
)
from scripts.build_release import build_release
from scripts.init_database import initialize_database


def _free_port_socket():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    return sock, sock.getsockname()[1]


class ReleasePackagingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="npi-release-test-")
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _create_source_repo(self, name="src_repo", version="1.1.0", marker="new-code"):
        repo = self.root / name
        for rel in ("app", "src", "static", "scripts", "docs", ".github/instructions"):
            (repo / rel).mkdir(parents=True, exist_ok=True)
        (repo / "VERSION").write_text(f"{version}\n", encoding="utf-8")
        (repo / "server.py").write_text(f"# {marker}\n", encoding="utf-8")
        (repo / "requirements.txt").write_text("Flask==3.1.3\n", encoding="utf-8")
        (repo / "app" / "__init__.py").write_text(f"VERSION = '{version}'\n", encoding="utf-8")
        (repo / "src" / "database.py").write_text("# db\n", encoding="utf-8")
        (repo / "static" / "index.html").write_text(f"<h1>{marker}</h1>\n", encoding="utf-8")
        (repo / "scripts" / "backup_data.py").write_text(
            (Path(__file__).resolve().parents[1] / "scripts" / "backup_data.py").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        (repo / "docs" / "README.md").write_text("# Docs\n", encoding="utf-8")
        (repo / ".github" / "instructions" / "deployment.instructions.md").write_text("# Inst\n", encoding="utf-8")

        # Sensitive / runtime files that MUST NEVER be packaged
        (repo / "data").mkdir(exist_ok=True)
        (repo / "data" / "npi_requests.db").write_bytes(b"fake-prod-db")
        (repo / "data" / "secret_key.txt").write_text("prod-secret-key", encoding="utf-8")
        (repo / "storage").mkdir(exist_ok=True)
        (repo / "storage" / "sub.xlsx").write_bytes(b"prod-upload")
        (repo / "config").mkdir(exist_ok=True)
        (repo / "config" / "prod.xlsx").write_bytes(b"prod-config")
        (repo / ".env").write_text("SECRET_KEY=topsecret\n", encoding="utf-8")
        (repo / "private.key").write_text("private-key\n", encoding="utf-8")
        (repo / "NPI Data Collection.exe").write_bytes(b"exe")
        (repo / "app" / "__pycache__").mkdir(exist_ok=True)
        (repo / "app" / "__pycache__" / "x.pyc").write_bytes(b"pyc")
        return repo

    def _create_disposable_server(self, name="live_server", version="1.0.0"):
        server = self.root / name
        (server / "app").mkdir(parents=True, exist_ok=True)
        (server / "scripts").mkdir(parents=True, exist_ok=True)
        (server / "config").mkdir(parents=True, exist_ok=True)
        (server / "storage" / "submissions").mkdir(parents=True, exist_ok=True)
        (server / "data").mkdir(parents=True, exist_ok=True)

        (server / "VERSION").write_text(f"{version}\n", encoding="utf-8")
        (server / "server.py").write_text("# old-server\n", encoding="utf-8")
        (server / "requirements.txt").write_text("Flask==3.1.3\n", encoding="utf-8")
        (server / "app" / "__init__.py").write_text("VERSION = '1.0.0'\n", encoding="utf-8")
        (server / "scripts" / "backup_data.py").write_text(
            (Path(__file__).resolve().parents[1] / "scripts" / "backup_data.py").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        (server / "data" / "secret_key.txt").write_text("live-prod-secret", encoding="utf-8")
        (server / "config" / "library.txt").write_text("live-config-v1", encoding="utf-8")
        (server / "storage" / "submissions" / "keep.txt").write_text("live-upload-keep", encoding="utf-8")

        db_path = server / "data" / "npi_requests.db"
        conn = sqlite3.connect(db_path)
        conn.execute("CREATE TABLE live_records (id INTEGER PRIMARY KEY, val TEXT)")
        conn.execute("INSERT INTO live_records (val) VALUES ('important-prod-row')")
        conn.commit()
        conn.close()
        return server

    def test_build_release_allowlist_excludes_runtime_and_refuses_overwrite(self):
        repo = self._create_source_repo()
        out_dir = self.root / "release"
        archive_path, checksum_path, sha_hex = build_release(
            version="1.1.0",
            output_dir=out_dir,
            project_root=repo,
        )
        self.assertTrue(archive_path.is_file())
        self.assertTrue(checksum_path.is_file())
        self.assertEqual(sha256_file(archive_path), sha_hex)
        self.assertIn(sha_hex, checksum_path.read_text(encoding="utf-8"))

        manifest = verify_release_archive(archive_path)
        self.assertEqual(manifest["version"], "1.1.0")
        packaged = set(manifest["files"].keys())
        self.assertIn("VERSION", packaged)
        self.assertIn("server.py", packaged)
        self.assertIn("app/__init__.py", packaged)
        for forbidden_prefix in ("data/", "storage/", "config/", ".env", "private.key", "NPI Data Collection.exe"):
            self.assertFalse(
                any(item.startswith(forbidden_prefix) or item == forbidden_prefix for item in packaged),
                forbidden_prefix,
            )
        self.assertFalse(any("__pycache__" in item for item in packaged))

        with self.assertRaises(FileExistsError):
            build_release(version="1.1.0", output_dir=out_dir, project_root=repo)

    def test_update_and_rollback_preserve_runtime_state_and_secret(self):
        repo = self._create_source_repo(version="1.1.0", marker="v1.1.0-code")
        archive_path, _, _ = build_release(
            version="1.1.0",
            output_dir=self.root / "release",
            project_root=repo,
        )
        server = self._create_disposable_server(version="1.0.0")

        with patch.dict("os.environ", {"NPI_APP_ROOT": ""}, clear=False):
            result = update_from_release(
                archive_path,
                server,
                skip_port_check=True,
                skip_deps=True,
            )

        self.assertEqual(result["previousVersion"], "1.0.0")
        self.assertEqual(result["newVersion"], "1.1.0")
        self.assertTrue(Path(result["dataBackupArchive"]).is_file())
        self.assertEqual((server / "VERSION").read_text(encoding="utf-8").strip(), "1.1.0")
        self.assertIn("v1.1.0-code", (server / "server.py").read_text(encoding="utf-8"))

        # Runtime state & secret preserved untouched
        self.assertEqual((server / "data" / "secret_key.txt").read_text(encoding="utf-8"), "live-prod-secret")
        self.assertEqual((server / "config" / "library.txt").read_text(encoding="utf-8"), "live-config-v1")
        self.assertEqual(
            (server / "storage" / "submissions" / "keep.txt").read_text(encoding="utf-8"),
            "live-upload-keep",
        )
        conn = sqlite3.connect(server / "data" / "npi_requests.db")
        try:
            rows = conn.execute("SELECT val FROM live_records").fetchall()
        finally:
            conn.close()
        self.assertEqual(rows, [("important-prod-row",)])

        # Rollback restores v1.0.0 code while leaving DB/storage/secret intact
        rb = rollback_from_backup(
            result["codeBackupDirectory"],
            server,
            skip_port_check=True,
        )
        self.assertEqual(rb["restoredVersion"], "1.0.0")
        self.assertEqual((server / "VERSION").read_text(encoding="utf-8").strip(), "1.0.0")
        self.assertIn("old-server", (server / "server.py").read_text(encoding="utf-8"))
        self.assertEqual((server / "data" / "secret_key.txt").read_text(encoding="utf-8"), "live-prod-secret")

    def test_update_fails_closed_on_missing_database(self):
        repo = self._create_source_repo()
        archive_path, _, _ = build_release(
            version="1.1.0",
            output_dir=self.root / "release",
            project_root=repo,
        )
        server = self._create_disposable_server()
        (server / "data" / "npi_requests.db").unlink()

        with patch.dict("os.environ", {"NPI_APP_ROOT": ""}, clear=False):
            with self.assertRaises(FileNotFoundError):
                update_from_release(
                    archive_path,
                    server,
                    skip_port_check=True,
                    skip_deps=True,
                )
        self.assertFalse((server / "data" / "npi_requests.db").exists())
        self.assertEqual((server / "VERSION").read_text(encoding="utf-8").strip(), "1.0.0")

    def test_verify_rejects_tampered_hash_traversal_and_runtime_dir_writes(self):
        repo = self._create_source_repo()
        archive_path, _, _ = build_release(
            version="1.1.0",
            output_dir=self.root / "release",
            project_root=repo,
        )

        # 1. Tampered file hash
        tampered_zip = self.root / "tampered.zip"
        with zipfile.ZipFile(archive_path, "r") as src, zipfile.ZipFile(tampered_zip, "w") as dst:
            for item in src.infolist():
                data = src.read(item.filename)
                if item.filename == "server.py":
                    data = b"# tampered!\n"
                dst.writestr(item, data)
        with self.assertRaisesRegex(ValueError, "Hash verification failed"):
            verify_release_archive(tampered_zip)

        # 2. Path traversal entry
        trav_zip = self.root / "traversal.zip"
        with zipfile.ZipFile(archive_path, "r") as src, zipfile.ZipFile(trav_zip, "w") as dst:
            for item in src.infolist():
                dst.writestr(item, src.read(item.filename))
            dst.writestr("../evil.py", b"print('pwn')")
        with self.assertRaisesRegex(ValueError, "Unsafe path"):
            verify_release_archive(trav_zip)

        # 3. Write into data/ even if listed in manifest
        data_zip = self.root / "data_write.zip"
        with zipfile.ZipFile(archive_path, "r") as src, zipfile.ZipFile(data_zip, "w") as dst:
            for item in src.infolist():
                if item.filename == "manifest.json":
                    m = json.loads(src.read(item.filename).decode("utf-8"))
                    m["files"]["data/evil.db"] = {"sha256": "0" * 64, "size": 4}
                    dst.writestr(item, json.dumps(m))
                else:
                    dst.writestr(item, src.read(item.filename))
            dst.writestr("data/evil.db", b"evil")
        with self.assertRaisesRegex(ValueError, "Disallowed path"):
            verify_release_archive(data_zip)

    def test_update_refuses_when_port_is_occupied(self):
        repo = self._create_source_repo()
        archive_path, _, _ = build_release(
            version="1.1.0",
            output_dir=self.root / "release",
            project_root=repo,
        )
        server = self._create_disposable_server()
        sock, port = _free_port_socket()
        try:
            with patch.dict("os.environ", {"NPI_APP_ROOT": ""}, clear=False):
                with self.assertRaisesRegex(RuntimeError, "Stop the NPI server"):
                    update_from_release(
                        archive_path,
                        server,
                        host="127.0.0.1",
                        port=port,
                        skip_port_check=False,
                        skip_deps=True,
                    )
        finally:
            sock.close()

    def test_health_endpoint_reports_version_and_database_status(self):
        db_path = self.root / "health.db"
        initialize_database(db_path)
        with patch.object(app_factory, "DATABASE_PATH", db_path), \
             patch.object(app_factory, "ensure_account_deletion_schema"), \
             patch.object(app_factory, "ensure_activity_schema"), \
             patch.object(app_factory, "ensure_session_management_schema"):
            flask_app = app_factory.create_app()
            client = flask_app.test_client()
            resp = client.get("/api/health")
            self.assertEqual(resp.status_code, 200)
            payload = resp.get_json()
            self.assertEqual(payload["status"], "OK")
            self.assertEqual(payload["database"], "OK")
            self.assertEqual(payload["version"], app_factory.get_app_version())

            db_path.unlink()
            down_resp = client.get("/api/health")
            self.assertEqual(down_resp.status_code, 503)
            self.assertEqual(down_resp.get_json()["database"], "UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
