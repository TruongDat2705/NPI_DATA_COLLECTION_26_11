import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import zipfile

from src.host_control import ControlServer
from tests import test_host_supervisor as fixtures


PROJECT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "nt" and shutil.which("dotnet"), "Windows and .NET SDK required")
class HostManagerProtocolTests(unittest.TestCase):
    def test_csharp_client_authenticates_and_exchanges_framed_messages(self):
        server = ControlServer(lambda message: {"received": message["operation"]}).start()
        self.addCleanup(server.close)
        environment = dict(os.environ, NPI_TEST_CONTROL_KEY=server.key)
        result = subprocess.run(
            ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
             "--", server.address], cwd=PROJECT, env=environment,
            capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("status", result.stdout)
        environment["NPI_TEST_CONTROL_KEY"] = "00" * 32
        rejected = subprocess.run(
            ["dotnet", "run", "--no-build", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
             "--", server.address], cwd=PROJECT, env=environment,
            capture_output=True, text=True, timeout=30)
        self.assertNotEqual(rejected.returncode, 0)

    def test_csharp_bundle_verifier_rejects_path_traversal(self):
        build = subprocess.run(
            ["dotnet", "build", str(PROJECT / "tests" / "HostManager.ProtocolTests")],
            cwd=PROJECT, capture_output=True, text=True, timeout=90)
        self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / "hostile.zip"
            with zipfile.ZipFile(archive, "w") as package:
                package.writestr("bundle.json", '{"format":1,"files":{}}')
                package.writestr("../outside.txt", "unsafe")
            result = subprocess.run(
                ["dotnet", "run", "--no-build", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
                 "--", "verify-bundle", str(archive)], cwd=PROJECT,
                capture_output=True, text=True, timeout=90)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Invalid integration bundle file list", result.stderr)
            self.assertFalse((Path(temporary).parent / "outside.txt").exists())


@unittest.skipUnless(os.name == "nt" and shutil.which("dotnet"), "Windows and .NET SDK required")
class HostManagerLifecycleTests(unittest.TestCase):
    _build = fixtures.SupervisorProcessTests._build

    def setUp(self):
        fixtures.SupervisorProcessTests.setUp(self)

    def test_csharp_manager_starts_and_stops_disposable_supervisor(self):
        import sys
        (self.root / "python_portable").mkdir()
        (self.root / "python_portable" / "python.exe").write_bytes(b"fixture")
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "host_supervisor.py").write_text("fixture", encoding="utf-8")
        result = subprocess.run(
            ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
             "--", "lifecycle", str(self.root), sys.executable,
             str(PROJECT / "scripts" / "host_supervisor.py")],
            cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ready", result.stdout)
        self.assertEqual((self.runtime / "storage" / "upload.txt").read_text(), "upload")

    def test_csharp_manager_checks_and_installs_a_real_paired_release(self):
        import sys
        from src.web_update_engine import build_pair_descriptor
        ui = self._build("ui", "1.1.0", ["1.1.0"])
        backend = self._build("backend", "1.1.0", ["1.1.0"])
        build_pair_descriptor("1.1.0", ui, backend, self.share)
        (self.root / "python_portable").mkdir()
        (self.root / "python_portable" / "python.exe").write_bytes(b"fixture")
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "host_supervisor.py").write_text("fixture", encoding="utf-8")
        result = subprocess.run(
            ["dotnet", "run", "--project", str(PROJECT / "tests" / "HostManager.ProtocolTests"),
             "--", "update", str(self.root), sys.executable,
             str(PROJECT / "scripts" / "host_supervisor.py")],
            cwd=PROJECT, capture_output=True, text=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("succeeded", result.stdout)
        self.assertEqual((self.runtime / "storage" / "upload.txt").read_text(), "upload")


if __name__ == "__main__":
    unittest.main()