from contextlib import contextmanager
from pathlib import Path
import sqlite3
import tempfile
import unittest

from src.request_engine import RequestConflictError, RequestEngine


class ClosingDatabase:
    def __init__(self, database_path):
        self.database_path = Path(database_path)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(
            self.database_path,
            timeout=30,
        )
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()


class RequestConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(
            prefix="npi-request-concurrency-"
        )
        self.database = ClosingDatabase(
            Path(self.temporary.name) / "requests.db"
        )
        with self.database.connect() as connection:
            connection.executescript(
                """
                CREATE TABLE requests (
                    request_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    reviewed_by TEXT,
                    reviewed_at TEXT,
                    review_note TEXT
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
                CREATE TABLE request_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    request_id TEXT NOT NULL
                );
                CREATE TABLE submissions (
                    submission_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    version INTEGER NOT NULL
                );
                INSERT INTO requests (request_id, status)
                VALUES ('REQ-TEST', 'PENDING_REVIEW');
                """
            )
        self.engine = RequestEngine(self.database)

    def tearDown(self):
        self.temporary.cleanup()

    def test_stale_review_cannot_overwrite_first_review(self):
        self.engine.status(
            "REQ-TEST",
            "APPROVED",
            "First Owner",
            expected_status="PENDING_REVIEW",
        )

        with self.assertRaises(RequestConflictError):
            self.engine.status(
                "REQ-TEST",
                "REJECTED",
                "Second Owner",
                expected_status="PENDING_REVIEW",
            )

        with self.database.connect() as connection:
            request_status = connection.execute(
                "SELECT status FROM requests WHERE request_id='REQ-TEST'"
            ).fetchone()["status"]
            history_count = connection.execute(
                "SELECT COUNT(*) AS count FROM history"
            ).fetchone()["count"]

        self.assertEqual(request_status, "APPROVED")
        self.assertEqual(history_count, 1)


if __name__ == "__main__":
    unittest.main()
