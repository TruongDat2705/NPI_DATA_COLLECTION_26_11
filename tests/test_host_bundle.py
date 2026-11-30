import json
import os
from contextlib import closing
from pathlib import Path
import tempfile
import sys
import secrets
import sqlite3
import subprocess
import unittest
from unittest.mock import patch
import zipfile

from scripts.build_host_bundle import build_bundle, check_python
from scripts.install_fresh_host import main, prepare_host, verify_bundle


class HostBundleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        for name in ("server.py", "requirements.txt", "app/__init__.py",
                     "src/database.py", "src/release_packages.py",
                     "scripts/install_fresh_host.py", "start_host.bat",
                     "static/index.html", "static/admin.html",
                     "static/login.html", "static/register.html"):
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("Flask==3.1.3\n" if name == "requirements.txt" else "fixture")
        for name in ("data/npi_requests.db", "data/secret_key.txt",
                     "config/active/private.xlsx", "storage/private.txt",
                     ".env", "src/__pycache__/old.pyc"):
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("private fixture must not ship")
        self.python = self.root / "python"
        self.python.mkdir()
        (self.python / "python.exe").write_text("fixture portable Python")

    def build(self, compatible_versions=None):
        with patch("scripts.build_host_bundle.check_python"):
            return build_bundle(
                self.source, self.python, self.root / "output", "1.0.0",
                "fresh-baseline-1", "Fixture notes", "Fixture tests", "fixture",
                compatible_versions=compatible_versions,
            )

    def extract(self):
        package = self.build()
        destination = self.root / "extracted"
        with zipfile.ZipFile(package) as archive:
            archive.extractall(destination)
        return destination

    def test_bundle_is_self_contained_and_excludes_all_old_runtime(self):
        package = self.build()
        with zipfile.ZipFile(package) as archive:
            names = set(archive.namelist())
            self.assertIn("python_portable/python.exe", names)
            self.assertIn("start_host.bat", names)
            self.assertIn("release/NPI-ui-v1.0.0.zip.sha256", names)
            self.assertIn("release/NPI-backend-v1.0.0.zip", names)
            self.assertFalse(any(name.startswith(("data/", "config/", "storage/"))
                                 or "__pycache__" in name or name == ".env"
                                 for name in names))
        self.assertTrue(package.with_suffix(".zip.sha256").is_file())

    def test_python_preflight_uses_real_interpreter_and_requirement_path(self):
        check_python(Path(sys.executable).parent, Path(__file__).resolve().parents[1])

    def test_published_bundle_cannot_be_overwritten(self):
        self.build()
        with self.assertRaises(FileExistsError):
            self.build()

    def test_baseline_declares_reviewed_next_counterpart_version_in_both_packages(self):
        import io
        package = self.build(["1.0.1"])
        with zipfile.ZipFile(package) as archive:
            for kind in ("ui", "backend"):
                contents = archive.read(f"release/NPI-{kind}-v1.0.0.zip")
                with zipfile.ZipFile(io.BytesIO(contents)) as release:
                    manifest = json.loads(release.read("release.json"))
                self.assertEqual(manifest["compatibleVersions"], ["1.0.0", "1.0.1"])

    def test_verification_detects_changed_file(self):
        root = self.extract()
        verify_bundle(root)
        (root / "server.py").write_text("changed")
        with self.assertRaisesRegex(ValueError, "hash"):
            verify_bundle(root)

    def test_verification_rejects_unlisted_executable_code(self):
        root = self.extract()
        (root / "app" / "extra.py").write_text("unlisted")
        with self.assertRaisesRegex(ValueError, "Unlisted"):
            verify_bundle(root)

    def test_verification_rejects_invalid_baseline_version(self):
        root = self.extract()
        path = root / "host-bundle.json"
        manifest = json.loads(path.read_text())
        manifest["version"] = "../../outside"
        path.write_text(json.dumps(manifest))
        with self.assertRaises(ValueError):
            verify_bundle(root)

    def test_verification_rejects_manifest_path_traversal(self):
        root = self.extract()
        path = root / "host-bundle.json"
        manifest = json.loads(path.read_text())
        manifest["files"]["../outside"] = "0" * 64
        path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "path"):
            verify_bundle(root)

    def test_existing_runtime_is_never_initialized_or_overwritten(self):
        root = self.extract()
        runtime = root / "runtime"
        runtime.mkdir()
        marker = runtime / "keep.txt"
        marker.write_text("preserved")
        with self.assertRaisesRegex(FileExistsError, "runtime"):
            prepare_host(root, "127.0.0.1", 9172, "fixture-share")
        self.assertEqual(marker.read_text(), "preserved")
        self.assertFalse((root / "releases").exists())

    def test_busy_port_aborts_before_creating_runtime(self):
        import socket
        root = self.extract()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            with self.assertRaises(OSError):
                prepare_host(root, "127.0.0.1", listener.getsockname()[1], "fixture-share")
        self.assertFalse((root / "runtime").exists())

    def test_setup_stages_initializes_and_adopts_only_new_runtime(self):
        import socket
        root = self.extract()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        with patch("scripts.install_fresh_host.check_host_pair"), \
                patch("scripts.install_fresh_host.protect_path"), \
                patch("scripts.install_fresh_host.initialize_fresh_runtime"), \
                patch("scripts.install_fresh_host.subprocess.run") as command:
            runtime = prepare_host(root, "127.0.0.1", port, "fixture-share")
        self.assertTrue((runtime / "config").is_dir())
        self.assertTrue((runtime / "storage").is_dir())
        self.assertEqual(len((runtime / "data" / "secret_key.txt").read_text().strip()), 64)
        self.assertEqual(command.call_count, 1)
        for call in command.call_args_list:
            self.assertEqual(call.kwargs["env"]["NPI_APP_ROOT"], str(runtime))
            self.assertTrue(call.kwargs["check"])
        adopt_command = command.call_args.args[0]
        self.assertIn("adopt", adopt_command)
        self.assertIn(str(runtime), adopt_command)

    def test_restart_runs_supervisor_in_process_to_own_graceful_shutdown(self):
        root = self.extract()
        runtime = root / "runtime"
        (runtime / ".npi-supervisor").mkdir(parents=True)
        (runtime / ".npi-supervisor" / "state.json").write_text("{}")
        (runtime / "data").mkdir()
        (runtime / "data" / "secret_key.txt").write_text("fixture-secret")
        observed = []
        with patch("scripts.install_fresh_host.PROJECT", root), \
                patch.object(sys, "argv", ["install_fresh_host.py"]), \
                patch.dict(os.environ, {"NPI_APP_ROOT": "wrong", "NPI_CONTROL_PIPE": "wrong"}), \
                patch("scripts.host_supervisor.main", side_effect=lambda: observed.append(list(sys.argv))), \
                patch("scripts.install_fresh_host.subprocess.run") as child:
            main()
            self.assertEqual(os.environ["NPI_APP_ROOT"], str(runtime))
            self.assertNotIn("NPI_CONTROL_PIPE", os.environ)
        self.assertEqual(observed[0][1:], ["run", "--runtime", str(runtime)])
        child.assert_not_called()

    def test_real_bootstrap_creates_only_new_admin_after_buffered_confirmation(self):
        runtime = self.root / "fresh-runtime"
        for folder in ("data", "config", "storage"):
            (runtime / folder).mkdir(parents=True)
        secret = runtime / "data" / "secret_key.txt"
        secret.write_text(secrets.token_hex(32))
        password = secrets.token_urlsafe(24)
        program = (
            "import io,sys;from pathlib import Path;"
            "sys.stdin=io.TextIOWrapper(sys.stdin.buffer);"
            "assert input()=='NEW';"
            "from scripts.install_fresh_host import initialize_fresh_runtime;"
            "initialize_fresh_runtime(Path(sys.argv[1]))"
        )
        result = subprocess.run(
            [sys.executable, "-c", program, str(runtime)],
            cwd=Path(__file__).resolve().parents[1],
            input=f"NEW\nfixture_admin\nfixture@example.invalid\nFixture Admin\n{password}\n{password}\n",
            text=True, capture_output=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with closing(sqlite3.connect(runtime / "data" / "npi_requests.db")) as connection:
            row = connection.execute(
                "SELECT username, approved_role, account_status FROM users").fetchall()
            self.assertEqual(row, [("fixture_admin", "ADMIN", "ACTIVE")])
            self.assertEqual(connection.execute("PRAGMA quick_check").fetchone()[0], "ok")


if __name__ == "__main__":
    unittest.main()
