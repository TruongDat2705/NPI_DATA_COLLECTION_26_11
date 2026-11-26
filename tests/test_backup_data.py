import sqlite3
from pathlib import Path
import tempfile
import unittest
import zipfile

from scripts.backup_data import create_backup, restore_backup, verify_backup


class BackupDataTests(unittest.TestCase):
    def test_backup_restores_database_and_all_runtime_files(self):
        with tempfile.TemporaryDirectory(prefix="npi-backup-test-") as temporary:
            root = Path(temporary)
            database_path = root / "data" / "npi_requests.db"
            database_path.parent.mkdir()
            connection = sqlite3.connect(database_path)
            connection.execute("CREATE TABLE sample (value TEXT)")
            connection.execute("INSERT INTO sample VALUES ('preserved')")
            connection.commit()
            connection.close()
            runtime_files = {
                "storage/submissions/REQ-TEST/version_001/original.xlsx": b"submission",
                "storage/ticket_attachments/attachment.pdf": b"ticket attachment",
                "storage/process_documents/document.pdf": b"process document",
                "storage/process_templates/template.xlsx": b"process template",
                "config/products/library.xlsx": b"product library",
                "config/active/requirements.xlsx": b"requirement library",
            }
            for relative_path, content in runtime_files.items():
                file_path = root / relative_path
                file_path.parent.mkdir(parents=True, exist_ok=True)
                file_path.write_bytes(content)

            archive = create_backup(
                database_path,
                root,
                root / "backups",
            )
            self.assertTrue(verify_backup(archive))

            restored_database, restored_storage = restore_backup(
                archive,
                root / "restore",
            )
            restored = sqlite3.connect(restored_database)
            try:
                value = restored.execute("SELECT value FROM sample").fetchone()[0]
            finally:
                restored.close()
            self.assertEqual(value, "preserved")
            for relative_path, content in runtime_files.items():
                self.assertEqual(
                    (root / "restore" / relative_path).read_bytes(),
                    content,
                )
            self.assertEqual(restored_storage, root / "restore" / "storage")
            with self.assertRaises(FileExistsError):
                restore_backup(archive, root / "restore")

    def test_restore_rejects_unsafe_archive_paths(self):
        with tempfile.TemporaryDirectory(prefix="npi-backup-test-") as temporary:
            root = Path(temporary)
            archive = root / "unsafe.zip"
            database_path = root / "npi_requests.db"
            connection = sqlite3.connect(database_path)
            connection.execute("CREATE TABLE sample (value TEXT)")
            connection.close()
            with zipfile.ZipFile(archive, "w") as backup:
                backup.write(database_path, "data/npi_requests.db")
                backup.writestr("manifest.json", "{}")
                backup.writestr("storage/../../outside.txt", b"unsafe")

            with self.assertRaisesRegex(ValueError, "Unsafe path"):
                restore_backup(archive, root / "restore")


if __name__ == "__main__":
    unittest.main()
