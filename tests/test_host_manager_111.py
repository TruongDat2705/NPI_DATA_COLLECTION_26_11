import io
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile


SOURCE_BUNDLE = Path.home() / "Downloads" / "NPI-pair-upgrade-v1.1.1.zip"


@unittest.skipUnless(SOURCE_BUNDLE.is_file(), "The supplied 1.1.1 bundle is required")
class HostManager111Tests(unittest.TestCase):
    def test_candidate_uses_the_original_reviewed_ui_after_workspace_changes(self):
        from scripts.build_host_manager_111 import REVIEWED_UI_CONTROLLER, prepare_candidate_source
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source"
            prepare_candidate_source(SOURCE_BUNDLE, source)
            content = (source / "static/js/admin-updates.js").read_bytes()
            self.assertEqual(hashlib.sha256(content).hexdigest(), REVIEWED_UI_CONTROLLER)

    def test_candidate_refuses_modified_historical_ui_artifact(self):
        import scripts.build_host_manager_111 as builder
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            controller = root / "static/js/admin-updates.js"
            controller.parent.mkdir(parents=True)
            controller.write_text("changed", encoding="utf-8")
            package = root / "release/web-pair-v1.1.3/NPI-ui-v1.1.3.zip"
            package.parent.mkdir(parents=True)
            package.write_bytes(b"corrupt")
            with patch.object(builder, "PROJECT", root):
                with self.assertRaisesRegex(ValueError, "historical artifact required"):
                    builder.reviewed_ui_controller()

    def test_candidate_preserves_all_111_files_except_reviewed_update_integration(self):
        from scripts.build_host_manager_111 import prepare_candidate_source
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source"
            prepare_candidate_source(SOURCE_BUNDLE, source)
            with zipfile.ZipFile(SOURCE_BUNDLE) as bundle:
                for kind in ("ui", "backend"):
                    with zipfile.ZipFile(io.BytesIO(bundle.read(f"release/NPI-{kind}-v1.1.1.zip"))) as archive:
                        manifest = json.loads(archive.read("release.json"))
                        for name in manifest["files"]:
                            if name not in {"static/admin.html", "static/js/admin-updates.js", "app/routes/updates.py"}:
                                self.assertEqual((source / name).read_bytes(), archive.read(name), name)
            route = (source / "app/routes/updates.py").read_text(encoding="utf-8")
            self.assertIn("from app.security import get_csrf_token", route)
            self.assertIn('session.get("csrf_token")', route)
            self.assertIn('{"ui", "backend", "pair"}', route)
            admin = (source / "static/admin.html").read_text(encoding="utf-8")
            self.assertIn('onchange="handleTemplateProductChange(this.value)"', admin)
            self.assertIn("Review the latest compatible release.", admin)
            self.assertIn("Latest compatible release", (source / "static/js/admin-updates.js").read_text(encoding="utf-8"))

    def test_candidate_refuses_an_unreviewed_bundle(self):
        from scripts.build_host_manager_111 import prepare_candidate_source
        with tempfile.TemporaryDirectory() as temporary:
            bundle = Path(temporary) / "bad.zip"
            bundle.write_bytes(b"not the reviewed bundle")
            with self.assertRaisesRegex(ValueError, "checksum"):
                prepare_candidate_source(bundle, Path(temporary) / "source")

    def test_build_produces_a_higher_version_with_111_provenance(self):
        from scripts.build_host_manager_111 import build
        from src.release_packages import verify_typed_archive, validate_pair
        with tempfile.TemporaryDirectory() as temporary:
            package = build(SOURCE_BUNDLE, Path(temporary), "Fixture verification")
            with zipfile.ZipFile(package) as bundle:
                ui = verify_typed_archive(io.BytesIO(bundle.read("release/NPI-ui-v1.1.2.zip")))
                backend = verify_typed_archive(io.BytesIO(bundle.read("release/NPI-backend-v1.1.2.zip")))
                validate_pair(ui, backend, schema_id="npi-fresh-baseline-1",
                              dependencies=ui["dependencies"], python_version=(3, 11))
                for manifest in (ui, backend):
                    self.assertEqual(manifest["version"], "1.1.2")
                    self.assertEqual(manifest["sourceRevision"], "483ab42251ca2f7dc76a94e3c39005f858b46178")
                    self.assertIn("Reviewed pair-update integration", manifest["workingTreeChanges"])
                    self.assertIn("1.1.1", manifest["compatibleVersions"])

    def test_build_web_smoke_pair_from_111_baseline(self):
        from scripts.build_web_pair_111_smoke import build as build_smoke
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            packages, descriptor = build_smoke(SOURCE_BUNDLE, output, "Fixture test results")
            self.assertEqual({name: path.name for name, path in packages.items()}, {
                "ui": "NPI-ui-v1.1.3.zip", "backend": "NPI-backend-v1.1.3.zip"})
            self.assertEqual(descriptor.name, "NPI-pair-v1.1.3.json")


if __name__ == "__main__":
    unittest.main()