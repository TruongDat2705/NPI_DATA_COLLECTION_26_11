from contextlib import closing
import json
import shutil
import socket
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from scripts.upgrade_host_pair import upgrade
from tests import test_host_supervisor as fixtures


class ManualPairUpgradeTests(unittest.TestCase):
    _build = fixtures.SupervisorProcessTests._build

    def setUp(self):
        fixtures.SupervisorProcessTests.setUp(self)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        from pathlib import Path
        self.bundle = Path(temporary.name)
        (self.bundle / "release").mkdir()
        hashes = {}
        from scripts.release_app import digest
        for kind in ("ui", "backend"):
            package = self._build(kind, "1.1.0", ["1.1.0"])
            shutil.copyfile(package, self.bundle / "release" / package.name)
            hashes[kind] = digest(package)
        (self.bundle / "pair.json").write_text(json.dumps(hashes))
        self.old = patch("scripts.upgrade_host_pair.OLD_PAIR", ("1.0.0", "1.0.0"))
        self.new = patch("scripts.upgrade_host_pair.NEW_PAIR", ("1.1.0", "1.1.0"))
        self.old.start()
        self.new.start()
        self.addCleanup(self.old.stop)
        self.addCleanup(self.new.stop)

    def test_atomic_pair_upgrade_and_code_rollback_keep_new_data_and_jobs(self):
        state_path = self.runtime / ".npi-supervisor" / "state.json"
        before = json.loads(state_path.read_text())
        upgrade(self.root, self.bundle)
        active = json.loads(state_path.read_text())
        self.assertEqual((active["active"]["ui"], active["active"]["backend"]), ("1.1.0", "1.1.0"))
        self.assertEqual(active["jobs"], before["jobs"])
        with closing(sqlite3.connect(self.runtime / "data" / "npi_requests.db")) as connection:
            connection.execute("INSERT INTO users VALUES (2, 'after upgrade')")
            connection.commit()
        upgrade(self.root, self.bundle, rollback=True)
        restored = json.loads(state_path.read_text())
        self.assertEqual(restored["active"], before["active"])
        self.assertEqual(restored["jobs"], before["jobs"])
        with closing(sqlite3.connect(self.runtime / "data" / "npi_requests.db")) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM users").fetchone()[0], 2)
        self.assertEqual((self.runtime / "storage" / "upload.txt").read_text(), "upload")
        self.assertEqual((self.runtime / "data" / "secret_key.txt").read_text(), "s" * 64)
        from scripts.backup_data import verify_backup
        backups = list((self.runtime / ".npi-supervisor" / "backups").glob("*.zip"))
        self.assertEqual(len(backups), 2)
        for backup in backups:
            verify_backup(backup)

    def test_running_host_and_bad_package_cannot_switch_state(self):
        state_path = self.runtime / ".npi-supervisor" / "state.json"
        before = state_path.read_bytes()
        lock = self.runtime / ".npi-host.lock"
        lock.write_text("running")
        with self.assertRaisesRegex(RuntimeError, "Host lock"):
            upgrade(self.root, self.bundle)
        lock.unlink()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", self.port))
            listener.listen()
            with self.assertRaises(OSError):
                upgrade(self.root, self.bundle)
        (self.bundle / "release" / "NPI-ui-v1.1.0.zip").write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            upgrade(self.root, self.bundle)
        self.assertEqual(state_path.read_bytes(), before)

    def test_new_upgrade_record_does_not_replace_previous_pair_record(self):
        state_directory = self.runtime / ".npi-supervisor"
        old_record = state_directory / "manual-workspace-pair.json"
        old_record.write_text("previous upgrade record")
        with patch("scripts.upgrade_host_pair.RECORD_NAME", "manual-smb-share-pair.json"):
            upgrade(self.root, self.bundle)
            self.assertTrue((state_directory / "manual-smb-share-pair.json").exists())
            upgrade(self.root, self.bundle, rollback=True)
        self.assertEqual(old_record.read_text(), "previous upgrade record")
