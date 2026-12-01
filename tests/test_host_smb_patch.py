import hashlib
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from scripts.patch_host_smb import FILES, MARKER, patch_host


class HostSmbPatchTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="npi-smb-tooling-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "host"
        self.bundle = Path(temporary.name) / "patch"
        self.names = [*FILES, "runtime/.npi-supervisor/deployments/" + "a" * 32 + "/src/host_control.py"]
        for name in self.names:
            target = self.root.joinpath(*name.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"original")
        spec = {"files": {}}
        for name in FILES:
            source = self.bundle / "payload" / Path(name)
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_bytes(b"patched")
            spec["files"][name] = {"before": hashlib.sha256(b"original").hexdigest(),
                                   "after": hashlib.sha256(b"patched").hexdigest()}
        (self.bundle / "patch.json").write_text(json.dumps(spec))
        self.runtime = self.root / "runtime"
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            self.port = listener.getsockname()[1]
        self.state = self.runtime / ".npi-supervisor" / "state.json"
        self.state.write_text(json.dumps({"format": 1, "runtime": str(self.runtime), "host": "127.0.0.1",
                                         "port": self.port, "currentJob": None}))
        self.original_state = self.state.read_bytes()
        (self.runtime / "preserved-data").write_bytes(b"private runtime fixture")

    def test_patch_and_rollback_preserve_runtime_and_cover_composed_helpers(self):
        backup = patch_host(self.root, self.bundle)
        self.assertTrue((backup / "files.json").is_file())
        for name in self.names:
            self.assertEqual(self.root.joinpath(*name.split("/")).read_bytes(), b"patched")
            self.assertEqual(backup.joinpath(*name.split("/")).read_bytes(), b"original")
        patch_host(self.root, self.bundle, rollback=True)
        for name in self.names:
            self.assertEqual(self.root.joinpath(*name.split("/")).read_bytes(), b"original")
        self.assertFalse((self.root / MARKER).exists())
        self.assertEqual(self.state.read_bytes(), self.original_state)
        self.assertEqual((self.runtime / "preserved-data").read_bytes(), b"private runtime fixture")

    def test_running_host_and_modified_targets_are_refused(self):
        lock = self.runtime / ".npi-host.lock"
        lock.write_text("running")
        with self.assertRaisesRegex(RuntimeError, "Host lock"):
            patch_host(self.root, self.bundle)
        lock.unlink()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", self.port))
            listener.listen()
            with self.assertRaises(OSError):
                patch_host(self.root, self.bundle)
        self.root.joinpath(*FILES[0].split("/")).write_bytes(b"custom tooling")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            patch_host(self.root, self.bundle)
        self.assertFalse((self.root / MARKER).exists())

    def test_failed_write_restores_previous_files(self):
        from scripts.patch_host_smb import replace_file
        calls = 0

        def fail_second_write(path, data):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("injected write failure")
            replace_file(path, data)

        with patch("scripts.patch_host_smb.replace_file", side_effect=fail_second_write):
            with self.assertRaisesRegex(OSError, "injected write failure"):
                patch_host(self.root, self.bundle)
        for name in self.names:
            self.assertEqual(self.root.joinpath(*name.split("/")).read_bytes(), b"original")
        self.assertFalse((self.root / MARKER).exists())

    def test_tooling_rollback_also_restores_helpers_composed_by_later_web_updates(self):
        patch_host(self.root, self.bundle)
        later = self.root / "runtime" / ".npi-supervisor" / "deployments" / ("b" * 32) / "src" / "host_control.py"
        later.parent.mkdir(parents=True)
        later.write_bytes(b"patched")
        patch_host(self.root, self.bundle, rollback=True)
        self.assertEqual(later.read_bytes(), b"original")

    def test_share_patch_preserves_existing_timeout_patch_and_other_helpers(self):
        import scripts.patch_host_smb as tooling
        timeout_marker = self.root / MARKER
        timeout_marker.write_text("existing timeout patch")
        spec_path = self.bundle / "patch.json"
        spec = json.loads(spec_path.read_text())
        del spec["files"]["src/host_control.py"]
        spec_path.write_text(json.dumps(spec))
        with patch.object(tooling, "FILES", ("scripts/host_supervisor.py",)), \
             patch.object(tooling, "MARKER", ".npi-share-tooling-patch.json"), \
             patch.object(tooling, "BACKUP_PREFIX", "smb-share"):
            patch_host(self.root, self.bundle)
            self.assertEqual(self.root.joinpath(*FILES[0].split("/")).read_bytes(), b"patched")
            for name in self.names[1:]:
                self.assertEqual(self.root.joinpath(*name.split("/")).read_bytes(), b"original")
            patch_host(self.root, self.bundle, rollback=True)
        self.assertEqual(timeout_marker.read_text(), "existing timeout patch")
        self.assertEqual(self.root.joinpath(*FILES[0].split("/")).read_bytes(), b"original")
        self.assertEqual(self.state.read_bytes(), self.original_state)

    def test_pair_tooling_patch_replaces_and_restores_only_reviewed_stable_files(self):
        import scripts.patch_host_smb as tooling
        engine = "src/web_update_engine.py"
        target = self.root.joinpath(*engine.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"old engine")
        source = self.bundle / "payload" / Path(engine)
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(b"new engine")
        spec_path = self.bundle / "patch.json"
        spec = json.loads(spec_path.read_text())
        del spec["files"]["src/host_control.py"]
        spec["files"][engine] = {"before": hashlib.sha256(b"old engine").hexdigest(),
                                 "after": hashlib.sha256(b"new engine").hexdigest()}
        spec_path.write_text(json.dumps(spec))
        with patch.object(tooling, "FILES", ("scripts/host_supervisor.py", engine)), \
             patch.object(tooling, "MARKER", ".npi-pair-tooling-patch.json"), \
             patch.object(tooling, "BACKUP_PREFIX", "web-pair"):
            patch_host(self.root, self.bundle)
            self.assertEqual(target.read_bytes(), b"new engine")
            self.assertEqual(self.root.joinpath(*FILES[1].split("/")).read_bytes(), b"original")
            patch_host(self.root, self.bundle, rollback=True)
        self.assertEqual(target.read_bytes(), b"old engine")
        self.assertEqual(self.state.read_bytes(), self.original_state)
