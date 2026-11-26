from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import tempfile
import threading
import unittest

from src.database import Database


class DatabaseConcurrencyTests(unittest.TestCase):
    def test_twenty_concurrent_writers_complete_without_lost_rows(self):
        with tempfile.TemporaryDirectory(prefix="npi-db-concurrency-") as temporary:
            database = Database(Path(temporary) / "requests.db")
            with closing(database.connect()) as connection:
                connection.execute(
                    "CREATE TABLE writes (worker_id INTEGER PRIMARY KEY)"
                )
                connection.commit()

            start_writes = threading.Barrier(20)

            def insert(worker_id):
                with closing(database.connect()) as connection:
                    start_writes.wait(timeout=10)
                    connection.execute(
                        "INSERT INTO writes (worker_id) VALUES (?)",
                        (worker_id,),
                    )
                    connection.commit()

            with ThreadPoolExecutor(max_workers=20) as executor:
                list(executor.map(insert, range(20)))

            with closing(database.connect()) as connection:
                count = connection.execute(
                    "SELECT COUNT(*) FROM writes"
                ).fetchone()[0]

            self.assertEqual(count, 20)


if __name__ == "__main__":
    unittest.main()
