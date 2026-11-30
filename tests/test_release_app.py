import hashlib
from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import socket
import sqlite3
import zipfile

from scripts.release_app import (
    build_release, stage_release, validate_runtime, run_release, check_dependencies,
)


class ReleaseAppTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        for name in ("server.py", "requirements.txt", "app/__init__.py",
                     "src/database.py", "static/index.html"):
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("Flask==3.1.3\n" if name == "requirements.txt" else "sample")
        (self.source / "data").mkdir()
        (self.source / "data" / "secret_key.txt").write_text("never package this")

    def build(self):
        return build_release(self.source, self.root / "packages", "1.0.0",
                             "Sample release", "Disposable fixture tests", source_revision="test")

    def test_package_and_stage_preserve_runtime_and_reuse_identical_version(self):
        package = self.build()
        with zipfile.ZipFile(package) as archive:
            self.assertNotIn("data/secret_key.txt", archive.namelist())
            manifest = json.loads(archive.read("release.json"))
            self.assertEqual(manifest["version"], "1.0.0")
        runtime = self.root / "runtime"
        runtime.mkdir()
        marker = runtime / "keep.txt"
        marker.write_text("unchanged")
        staged = stage_release(package, self.root / "releases")
        self.assertEqual((staged / "static" / "index.html").read_text(), "sample")
        self.assertEqual(marker.read_text(), "unchanged")
        self.assertEqual(stage_release(package, self.root / "releases"), staged)
        (staged / "server.py").write_text("tampered")
        with self.assertRaisesRegex(ValueError, "hash"):
            stage_release(package, self.root / "releases")

    def test_corrupt_checksum_and_duplicate_release_are_rejected(self):
        package = self.build()
        with self.assertRaises(FileExistsError):
            self.build()
        package.write_bytes(package.read_bytes() + b"tampered")
        with self.assertRaisesRegex(ValueError, "checksum"):
            stage_release(package, self.root / "releases")

    def test_unsafe_paths_duplicate_members_and_runtime_files_are_rejected(self):
        for bad_path in ("../outside.py", "data/npi_requests.db",
                         "static/../../outside.txt", "static\\outside.js", "C:/outside.py",
                         "app/CON.py", "static/file.js:stream"):
            with self.subTest(path=bad_path):
                package = self.root / "bad.zip"
                contents = b"bad"
                manifest = {"format": 1, "version": "1.0.0", "files": {
                    bad_path: hashlib.sha256(contents).hexdigest(),
                }}
                with zipfile.ZipFile(package, "w") as archive:
                    archive.writestr("release.json", json.dumps(manifest))
                    archive.writestr(bad_path, contents)
                checksum = hashlib.sha256(package.read_bytes()).hexdigest()
                with self.assertRaises(ValueError):
                    stage_release(package, self.root / "releases", checksum)
                self.assertFalse((self.root / "outside.py").exists())

    def test_nonlocal_runtime_and_missing_database_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "local"):
            validate_runtime(Path(r"\\fileserver\share\runtime"))
        with self.assertRaisesRegex(ValueError, "database"):
            validate_runtime(self.root / "missing")

    def test_invalid_version_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "version"):
            build_release(self.source, self.root / "packages", "../bad",
                          "notes", "tests", source_revision="test")

    def test_dependency_mismatch_is_explicit_and_never_installs_packages(self):
        staged = stage_release(self.build(), self.root / "releases")
        with patch("scripts.release_app.metadata.version", return_value="0.0.0"):
            with self.assertRaisesRegex(ValueError, "Dependency mismatch"):
                check_dependencies(staged)

    def prepare_runtime(self):
        runtime = self.root / "runtime"
        for name in ("data", "config", "storage"):
            (runtime / name).mkdir(parents=True)
        (runtime / "data" / "secret_key.txt").write_text("a" * 64)
        with closing(sqlite3.connect(runtime / "data" / "npi_requests.db")) as connection:
            connection.execute("CREATE TABLE users (user_id INTEGER)")
            connection.commit()
        return runtime

    def test_occupied_port_does_not_touch_runtime_or_start_a_process(self):
        staged = stage_release(self.build(), self.root / "releases")
        runtime = self.prepare_runtime()
        database_hash = hashlib.sha256((runtime / "data" / "npi_requests.db").read_bytes()).hexdigest()
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            with patch("scripts.release_app.subprocess.Popen") as spawn:
                with self.assertRaises(OSError):
                    run_release(staged, runtime, "127.0.0.1",
                                occupied.getsockname()[1], confirmed=True)
                spawn.assert_not_called()
        self.assertEqual(hashlib.sha256((runtime / "data" / "npi_requests.db").read_bytes()).hexdigest(), database_hash)
        self.assertFalse((runtime / "backups").exists())

    def test_failed_startup_keeps_data_secret_and_backup_and_clears_lock(self):
        staged = stage_release(self.build(), self.root / "releases")
        runtime = self.prepare_runtime()
        (runtime / "storage" / "keep.txt").write_text("retained")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        # The fixture is deliberately not a valid app; real Python must fail startup.
        with patch("scripts.release_app.metadata.version", return_value="3.1.3"):
            with self.assertRaisesRegex(RuntimeError, "failed to start"):
                run_release(staged, runtime, "127.0.0.1", port, confirmed=True)
        self.assertEqual((runtime / "storage" / "keep.txt").read_text(), "retained")
        self.assertEqual((runtime / "data" / "secret_key.txt").read_text(), "a" * 64)
        self.assertFalse((runtime / ".npi-host.lock").exists())
        self.assertEqual(len(list((runtime / "backups").glob("*.zip"))), 1)

    def test_schema_confirmation_is_required_before_any_change(self):
        with self.assertRaisesRegex(ValueError, "Confirm schema"):
            run_release(self.root / "missing", self.root / "runtime",
                        "127.0.0.1", 9172)
