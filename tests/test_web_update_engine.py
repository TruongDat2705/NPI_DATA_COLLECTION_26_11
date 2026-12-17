from contextlib import contextmanager, closing
import os
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
import uuid

from scripts.backup_data import restore_backup, verify_backup
from src.web_update_engine import backup_runtime, schema_digest
import sqlite3


class UpdateEngineTests(unittest.TestCase):
    def test_worker_loads_when_python_excludes_working_directory(self):
        from src.web_update_engine import _worker
        with patch.dict(os.environ, {"PYTHONSAFEPATH": "1", "PYTHONPATH": ""}):
            with self.assertRaisesRegex(ValueError, "Unknown release worker operation"):
                _worker("unknown", [], 10)

    def test_schema_digest_changes_only_for_schema_changes(self):
        connection = sqlite3.connect(":memory:")
        try:
            connection.execute("CREATE TABLE example (value TEXT)")
            original = schema_digest(connection)
            connection.execute("INSERT INTO example VALUES ('business data')")
            self.assertEqual(schema_digest(connection), original)
            connection.execute("CREATE INDEX example_value ON example(value)")
            self.assertNotEqual(schema_digest(connection), original)
        finally:
            connection.close()

    def test_backup_is_compatible_with_canonical_verify_and_restore(self):
        root = Path.cwd() / ("backup-test-" + uuid.uuid4().hex)
        root.mkdir()
        self.addCleanup(shutil.rmtree, root, True)
        runtime = root / "runtime"
        for name in ("data", "config", "storage"):
            (runtime / name).mkdir(parents=True)
        with closing(sqlite3.connect(runtime / "data" / "npi_requests.db")) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("CREATE TABLE example (value TEXT)")
            connection.execute("INSERT INTO example VALUES ('preserved')")
            connection.commit()
        (runtime / "data" / "secret_key.txt").write_text("k" * 64, encoding="utf-8")
        (runtime / "storage" / "upload.txt").write_text("upload", encoding="utf-8")
        (runtime / "config" / "settings.txt").write_text("config", encoding="utf-8")
        backup_directory = root / "backups"
        backup = backup_runtime(runtime, backup_directory)
        self.assertEqual({path.name for path in backup_directory.iterdir()},
                         {Path(backup["archive"]).name, Path(backup["secret"]).name})
        workspace = root / "verify-workspace"
        workspace.mkdir()

        @contextmanager
        def verify_workspace(*args, **kwargs):
            yield str(workspace)

        with patch("scripts.backup_data.tempfile.TemporaryDirectory", verify_workspace):
            self.assertTrue(verify_backup(backup["archive"]))
            restored_database, restored_storage = restore_backup(backup["archive"], root / "restore")
        with closing(sqlite3.connect(restored_database)) as connection:
            self.assertEqual(connection.execute("SELECT value FROM example").fetchone()[0], "preserved")
        self.assertEqual((restored_storage / "upload.txt").read_text(), "upload")
        self.assertEqual((root / "restore" / "config" / "settings.txt").read_text(), "config")
        self.assertEqual(Path(backup["secret"]).read_text(), "k" * 64)

    def test_backup_preserves_and_verifies_separate_security_database(self):
        root = Path.cwd() / ("security-backup-test-" + uuid.uuid4().hex)
        root.mkdir()
        self.addCleanup(shutil.rmtree, root, True)
        runtime = root / "runtime"
        for name in ("data", "config", "storage"):
            (runtime / name).mkdir(parents=True)
        for name, value in (("npi_requests.db", "business"), ("auth_security.db", "security")):
            with closing(sqlite3.connect(runtime / "data" / name)) as connection:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute("CREATE TABLE fixture (value TEXT)")
                connection.execute("INSERT INTO fixture VALUES (?)", (value,))
                connection.commit()
        (runtime / "data" / "secret_key.txt").write_text("k" * 64, encoding="utf-8")
        backup = backup_runtime(runtime, root / "backups")
        with closing(sqlite3.connect(Path(backup["security"]).as_uri() + "?mode=ro", uri=True)) as connection:
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(connection.execute("SELECT value FROM fixture").fetchone()[0], "security")
        self.assertTrue(verify_backup(backup["archive"]))

    def test_backup_rejects_a_corrupt_security_database(self):
        root = Path.cwd() / ("security-backup-test-" + uuid.uuid4().hex)
        root.mkdir()
        self.addCleanup(shutil.rmtree, root, True)
        runtime = root / "runtime"
        for name in ("data", "config", "storage"):
            (runtime / name).mkdir(parents=True)
        with closing(sqlite3.connect(runtime / "data" / "npi_requests.db")) as connection:
            connection.execute("CREATE TABLE fixture (value TEXT)")
        (runtime / "data" / "auth_security.db").write_bytes(b"not a SQLite database")
        (runtime / "data" / "secret_key.txt").write_text("k" * 64, encoding="utf-8")
        with self.assertRaises(sqlite3.DatabaseError):
            backup_runtime(runtime, root / "backups")
        self.assertEqual(list((root / "backups").glob("*.auth-security.db")), [])


if __name__ == "__main__":
    unittest.main()
