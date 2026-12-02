from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts.release_app import stage_release
from src.release_packages import (
    build_typed_release, dependency_fingerprint, read_dependency_pins, stage_typed_release,
    validate_pair, verify_typed_archive, verify_typed_directory,
)


class TypedReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        self.requirements = "Flask==3.1.3\nwaitress==3.0.2\n"
        for name in ("server.py", "app/__init__.py", "src/database.py",
                     "static/index.html", "static/admin.html",
                     "static/login.html", "static/register.html",
                     "static/js/app.js", "static/css/app.css"):
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("sample", encoding="utf-8")
        (self.source / "requirements.txt").write_text(self.requirements)
        (self.source / "data").mkdir()
        (self.source / "data" / "secret_key.txt").write_text("not a release file")
        (self.source / "src" / "release_packages.py").write_text("stable host tooling")
        (self.source / "src" / "supervisor_packages.py").write_text("stable supervisor tooling")
        (self.source / "src" / "supervisor_state.py").write_text("stable supervisor state")

    def build(self, package_type="ui", version="1.0.0", compatible=None):
        return build_typed_release(
            self.source, self.root / "packages", package_type, version,
            "Fixture release", "Disposable fixture tests", "schema-baseline-1",
            compatible or ["1.0.0"], source_revision="fixture",
        )

    def rewrite(self, package, mutate):
        with zipfile.ZipFile(package) as archive:
            contents = {entry.filename: archive.read(entry) for entry in archive.infolist()}
        manifest = json.loads(contents["release.json"])
        mutate(manifest, contents)
        contents["release.json"] = json.dumps(manifest).encode()
        changed = self.root / "changed.zip"
        with zipfile.ZipFile(changed, "w") as archive:
            for name, data in contents.items():
                archive.writestr(name, data)
        return changed

    def pair(self):
        return (verify_typed_archive(self.build("ui")),
                verify_typed_archive(self.build("backend")))

    def validate(self, ui, backend):
        return validate_pair(
            ui, backend, schema_id="schema-baseline-1",
            dependencies=read_dependency_pins(self.requirements),
            python_version=tuple(sys.version_info[:2]),
        )

    def supervisor_manifest(self, supervisor):
        dependencies = read_dependency_pins(self.requirements)
        return {
            "format": 3,
            "type": "supervisor",
            "version": "1.0.0",
            "files": {"scripts/host_supervisor.py": hashlib.sha256(supervisor).hexdigest()},
            "python": list(sys.version_info[:2]),
            "dependencies": dependencies,
            "dependencyFingerprint": dependency_fingerprint(dependencies),
            "schemaId": "schema-baseline-1",
            "compatiblePairs": [{"ui": "1.0.0", "backend": "1.0.0"}],
            "controllerProtocol": 1,
            "sourceRevision": "fixture",
            "workingTreeChanges": "",
            "createdAtUtc": "2026-12-02T00:00:00+00:00",
            "notes": "Fixture release",
            "tests": "Fixture tests",
        }

    def test_supervisor_package_rejects_runtime_files(self):
        from src.supervisor_packages import verify_supervisor_archive

        supervisor = b"reviewed supervisor"
        manifest = self.supervisor_manifest(supervisor)
        package = self.root / "supervisor.zip"
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("scripts/host_supervisor.py", supervisor)
            archive.writestr("release.json", json.dumps(manifest))
        self.assertEqual(verify_supervisor_archive(package)["version"], "1.0.0")

        manifest["files"]["data/secret_key.txt"] = hashlib.sha256(b"secret").hexdigest()
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("scripts/host_supervisor.py", supervisor)
            archive.writestr("data/secret_key.txt", b"secret")
            archive.writestr("release.json", json.dumps(manifest))
        with self.assertRaises(ValueError):
            verify_supervisor_archive(package)

    def test_supervisor_package_rejects_tampering_and_unexpected_manifest_fields(self):
        from src.supervisor_packages import verify_supervisor_archive

        supervisor = b"reviewed supervisor"
        manifest = self.supervisor_manifest(supervisor)
        package = self.root / "supervisor.zip"
        for contents, extra in ((b"modified supervisor", {}), (supervisor, {"command": "run"})):
            with self.subTest(extra=extra, contents=contents):
                with zipfile.ZipFile(package, "w") as archive:
                    archive.writestr("scripts/host_supervisor.py", contents)
                    archive.writestr("release.json", json.dumps({**manifest, **extra}))
                with self.assertRaises(ValueError):
                    verify_supervisor_archive(package)

    def test_supervisor_package_requires_exact_host_compatibility(self):
        from src.supervisor_packages import validate_supervisor_compatibility

        manifest = self.supervisor_manifest(b"reviewed supervisor")
        arguments = {"schema_id": "schema-baseline-1", "ui_version": "1.0.0",
                     "backend_version": "1.0.0", "dependencies": manifest["dependencies"],
                     "python_version": tuple(sys.version_info[:2]), "controller_protocol": 1}
        self.assertIsNone(validate_supervisor_compatibility(manifest, **arguments))
        for field, invalid in (("schema_id", "wrong"), ("ui_version", "1.0.1"),
                               ("backend_version", "1.0.1"), ("dependencies", {}),
                               ("python_version", (99, 0)), ("controller_protocol", 2)):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    validate_supervisor_compatibility(manifest, **{**arguments, field: invalid})

    def test_supervisor_stage_rechecks_checksum_and_cached_files(self):
        from src.supervisor_packages import read_supervisor_directory, stage_supervisor_release

        supervisor = b"reviewed supervisor"
        manifest = self.supervisor_manifest(supervisor)
        package = self.root / "supervisor.zip"
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("scripts/host_supervisor.py", supervisor)
            archive.writestr("release.json", json.dumps(manifest))
        checksum = hashlib.sha256(package.read_bytes()).hexdigest()
        cache = self.root / "cache"
        with self.assertRaisesRegex(ValueError, "checksum"):
            stage_supervisor_release(package, cache, "0" * 64)
        directory = stage_supervisor_release(package, cache, checksum)
        self.assertEqual(read_supervisor_directory(directory), manifest)
        self.assertEqual(stage_supervisor_release(package, cache, checksum), directory)
        (directory / "scripts" / "host_supervisor.py").write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "hash"):
            stage_supervisor_release(package, cache, checksum)

    def test_build_supervisor_package_is_immutable_and_excludes_runtime(self):
        from src.supervisor_packages import build_supervisor_release, verify_supervisor_archive

        script = self.source / "scripts" / "host_supervisor.py"
        script.parent.mkdir()
        script.write_text("reviewed supervisor", encoding="utf-8")
        arguments = (self.source, self.root / "packages", "1.0.0", "Fixture", "Fixture tests",
                     "schema-baseline-1", [{"ui": "1.0.0", "backend": "1.0.0"}])
        package = build_supervisor_release(*arguments, source_revision="fixture")
        manifest = verify_supervisor_archive(package)
        self.assertEqual(set(manifest["files"]), {"scripts/host_supervisor.py"})
        self.assertEqual(package.name, "NPI-supervisor-v1.0.0.zip")
        self.assertEqual(package.with_suffix(".zip.sha256").read_text().split()[0],
                         hashlib.sha256(package.read_bytes()).hexdigest())
        with self.assertRaises(FileExistsError):
            build_supervisor_release(*arguments, source_revision="fixture")

    def test_supervisor_catalog_and_stage_recheck_smb_package(self):
        from src.supervisor_packages import build_supervisor_release, read_supervisor_directory
        from src.web_update_engine import _catalog, _catalog_supervisor, _stage_supervisor

        script = self.source / "scripts" / "host_supervisor.py"
        script.parent.mkdir()
        script.write_text("reviewed supervisor", encoding="utf-8")
        ui = stage_typed_release(self.build("ui"), self.root / "typed-cache")
        backend = stage_typed_release(self.build("backend"), self.root / "typed-cache")
        package = build_supervisor_release(
            self.source, self.root / "packages", "1.1.0", "Fixture", "Fixture tests",
            "schema-baseline-1", [{"ui": "1.0.0", "backend": "1.0.0"}],
            source_revision="fixture")
        with patch("src.web_update_engine._installed", return_value=read_dependency_pins(self.requirements)):
            catalog = _catalog_supervisor(self.root / "packages", ui, backend, "schema-baseline-1")
            combined = _catalog(self.root / "packages", ui, backend, "schema-baseline-1", True)
        item = catalog["packages"][0]
        self.assertIn(item, combined["packages"])
        self.assertEqual(item["type"], "supervisor")
        self.assertTrue(item["compatible"])
        self.assertEqual(item["version"], "1.1.0")
        staged = _stage_supervisor(self.root / "packages", self.root / "cache", "1.1.0", item["checksum"])
        self.assertEqual(read_supervisor_directory(staged["directory"])["version"], "1.1.0")
        package.write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            _stage_supervisor(self.root / "packages", self.root / "cache", "1.1.0", item["checksum"])

    def test_build_supervisor_cli_creates_reviewable_package(self):
        from src.supervisor_packages import verify_supervisor_archive

        notes = self.root / "notes.txt"
        notes.write_text("Fixture notes", encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "scripts/release_app.py", "build-supervisor", "--version", "1.0.1",
             "--schema-id", "schema-baseline-1", "--compatible-pair", "1.0.0", "1.0.0",
             "--notes", str(notes), "--tests", "Fixture tests", "--output", str(self.root / "output")],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        package = self.root / "output" / "NPI-supervisor-v1.0.1.zip"
        self.assertEqual(verify_supervisor_archive(package)["compatiblePairs"],
                         [{"ui": "1.0.0", "backend": "1.0.0"}])

    def test_controller_bootstrap_bundle_uses_only_reviewed_tooling(self):
        from scripts.build_supervisor_controller_bundle import build_controller_bundle
        from scripts.install_supervisor_controller import EXISTING_FILES, NEW_FILES

        project = Path(__file__).resolve().parents[1]
        baseline = self.root / "reviewed-baseline"
        for name in EXISTING_FILES:
            path = baseline / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((project / name).read_bytes() + b"\n# Reviewed baseline.\n")
        package = build_controller_bundle(project, baseline, self.root / "bootstrap", "1.0.0",
                                          "Reviewed baseline", "Fixture tests", source_revision="fixture")
        with zipfile.ZipFile(package) as archive:
            names = set(archive.namelist())
            self.assertEqual(names, {"bundle.json", "patch.json", "install_supervisor_controller.py"}
                             | {"payload/" + name for name in EXISTING_FILES + NEW_FILES})
            patch = json.loads(archive.read("patch.json"))
            self.assertEqual(patch["files"]["scripts/host_controller.py"]["before"], None)
            self.assertEqual(patch["files"]["src/host_control.py"]["before"],
                             hashlib.sha256((baseline / "src" / "host_control.py").read_bytes()).hexdigest())
        self.assertEqual(package.with_suffix(".zip.sha256").read_text().split()[0],
                         hashlib.sha256(package.read_bytes()).hexdigest())

    def test_build_supervisor_release_set_from_verified_host_artifacts(self):
        from scripts.build_supervisor_release_114 import build_release_set

        project = Path(__file__).resolve().parents[1]
        required = ("release/NPI-host-fresh-v1.0.0.zip", "release/NPI-host-smb-fix-v1.0.0.zip",
                    "release/NPI-web-pair-baseline-v1.1.2.zip", "release/HostManager-v1.0.4/NPI Host Manager.exe")
        if not all((project / name).is_file() for name in required):
            self.skipTest("Verified host artifacts and Manager EXE are required")
        output = self.root / "release-set"
        build_release_set(project, output, "Fixture verification passed")
        names = {path.name for path in output.iterdir()}
        self.assertEqual(names, {"NPI-host-manager-v1.0.4.zip", "NPI-host-manager-v1.0.4.zip.sha256",
                                 "NPI-supervisor-controller-v1.0.0.zip", "NPI-supervisor-controller-v1.0.0.zip.sha256",
                                 "NPI-supervisor-v1.0.1.zip", "NPI-supervisor-v1.0.1.zip.sha256",
                                 "NPI-ui-v1.1.4.zip", "NPI-ui-v1.1.4.zip.sha256",
                                 "NPI-backend-v1.1.4.zip", "NPI-backend-v1.1.4.zip.sha256", "NPI-pair-v1.1.4.json"})
        with zipfile.ZipFile(output / "NPI-supervisor-controller-v1.0.0.zip") as archive:
            patch = json.loads(archive.read("patch.json"))["files"]
            self.assertEqual(patch["src/host_control.py"]["before"],
                             "a1bb0746fc06c2e3d1b8ff34955304981464c7c3dbd8445a64c0e97d186ac53b")
            self.assertEqual(patch["scripts/host_supervisor.py"]["before"],
                             "6233212684c265f2e14439ae2f1cc0d0625d4327472fbc378348652611cf13ce")
            self.assertFalse(any(name.startswith(("data/", "config/", "storage/")) for name in archive.namelist()))
        with self.assertRaises(FileExistsError):
            build_release_set(project, output, "Fixture verification passed")

    def test_packages_contain_only_their_type_and_no_runtime_or_host_tools(self):
        for package_type in ("ui", "backend"):
            with self.subTest(package_type=package_type):
                package = self.build(package_type)
                self.assertEqual(package.name, f"NPI-{package_type}-v1.0.0.zip")
                manifest = verify_typed_archive(package)
                self.assertEqual(manifest["format"], 2)
                self.assertEqual(manifest["type"], package_type)
                self.assertNotIn("requirements.txt", manifest["files"])
                self.assertNotIn("data/secret_key.txt", manifest["files"])
                self.assertNotIn("src/release_packages.py", manifest["files"])
                self.assertNotIn("src/supervisor_packages.py", manifest["files"])
                self.assertNotIn("src/supervisor_state.py", manifest["files"])
                for name in manifest["files"]:
                    self.assertTrue(name.startswith("static/") if package_type == "ui"
                                    else name.endswith(".py") and not name.startswith("static/"))
                self.assertEqual(package.with_suffix(".zip.sha256").read_text().split()[0],
                                 hashlib.sha256(package.read_bytes()).hexdigest())

    def test_build_records_reviewed_changes_on_an_explicit_source_revision(self):
        package = build_typed_release(
            self.source, self.root / "packages", "ui", "1.1.2", "Fixture", "Fixture tests",
            "schema-baseline-1", ["1.1.1"], source_revision="baseline-revision",
            working_tree_changes="Reviewed update integration on the 1.1.1 payload",
        )
        manifest = verify_typed_archive(package)
        self.assertEqual(manifest["sourceRevision"], "baseline-revision")
        self.assertEqual(manifest["workingTreeChanges"], "Reviewed update integration on the 1.1.1 payload")

    def test_pair_descriptor_builder_validates_both_packages_and_refuses_overwrite(self):
        from src.web_update_engine import build_pair_descriptor
        ui, backend = self.build("ui"), self.build("backend")
        descriptor = build_pair_descriptor("1.0.1", ui, backend, self.root / "out")
        data = json.loads(descriptor.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], "1.0.1")
        self.assertEqual(data["ui"]["checksum"], hashlib.sha256(ui.read_bytes()).hexdigest())
        self.assertEqual(data["backend"]["checksum"], hashlib.sha256(backend.read_bytes()).hexdigest())
        with self.assertRaises(FileExistsError):
            build_pair_descriptor("1.0.1", ui, backend, self.root / "out")
        backend.write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            build_pair_descriptor("1.0.2", ui, backend, self.root / "out")

    def test_build_pair_cli_produces_a_publishable_descriptor(self):
        ui, backend = self.build("ui"), self.build("backend")
        result = subprocess.run([sys.executable, "scripts/release_app.py", "build-pair",
                                 "--version", "1.0.1", "--ui-package", str(ui),
                                 "--backend-package", str(backend), "--output", str(self.root / "out")],
                                cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.root / "out" / "NPI-pair-v1.0.1.json").is_file())

    def test_one_time_pair_bundle_uses_verified_baselines_and_no_runtime_data(self):
        import scripts.build_web_pair_bundle as builder
        release = self.source / "release"
        release.mkdir()
        for name in builder.FILES:
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture tooling", encoding="utf-8")
        for name in ("scripts/host_supervisor.py", "src/web_update_engine.py"):
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("new stable module", encoding="utf-8")
        old = release / "NPI-smb-share-update-v1.0.4.zip"
        fresh = release / "NPI-host-fresh-v1.0.0.zip"
        with zipfile.ZipFile(old, "w") as archive:
            archive.writestr("payload/scripts/host_supervisor.py", b"old supervisor")
        with zipfile.ZipFile(fresh, "w") as archive:
            archive.writestr("src/web_update_engine.py", b"old engine")
        with patch.object(builder, "PROJECT", self.source), \
             patch.object(builder, "OLD_BUNDLE_SHA256", hashlib.sha256(old.read_bytes()).hexdigest()), \
               patch.object(builder, "FRESH_BUNDLE_SHA256", hashlib.sha256(fresh.read_bytes()).hexdigest()), \
               patch("src.release_packages.subprocess.check_output", return_value="fixture"):
            bundle = builder.build(self.root / "out", "Fixture tests passed")
        with zipfile.ZipFile(bundle) as archive:
            names = archive.namelist()
            self.assertIn("release/NPI-ui-v1.0.5.zip", names)
            self.assertIn("release/NPI-backend-v1.0.4.zip", names)
            self.assertFalse(any(name.startswith(("data/", "config/", "storage/")) for name in names))
            spec = json.loads(archive.read("patch.json"))
            self.assertEqual(spec["files"]["src/web_update_engine.py"]["before"],
                             hashlib.sha256(b"old engine").hexdigest())
        self.assertEqual(bundle.with_suffix(".zip.sha256").read_text().split()[0],
                         hashlib.sha256(bundle.read_bytes()).hexdigest())

    def test_stage_is_immutable_and_types_do_not_collide_at_same_version(self):
        cache = self.root / "cache"
        ui_package = self.build("ui")
        backend_package = self.build("backend")
        ui = stage_typed_release(ui_package, cache)
        backend = stage_typed_release(backend_package, cache)
        self.assertEqual(ui, cache / "ui" / "1.0.0")
        self.assertEqual(backend, cache / "backend" / "1.0.0")
        self.assertEqual(stage_typed_release(ui_package, cache), ui)
        (ui / "static" / "index.html").write_text("tampered")
        with self.assertRaisesRegex(ValueError, "hash"):
            stage_typed_release(ui_package, cache)
        self.assertEqual((backend / "server.py").read_text(), "sample")

    def test_manual_stager_does_not_accept_typed_packages(self):
        with self.assertRaisesRegex(ValueError, "manifest"):
            stage_release(self.build(), self.root / "manual-cache")

    def test_compatibility_requires_both_directions_and_host_schema_environment(self):
        ui, backend = self.pair()
        self.assertIsNone(self.validate(ui, backend))
        for field, replacement, expected in (
            ("compatibleVersions", ["2.0.0"], "compatible"),
            ("schemaId", "schema-other", "schema"),
            ("python", [99, 1], "Python"),
        ):
            for index in (0, 1):
                with self.subTest(field=field, component=index):
                    pair = [deepcopy(ui), deepcopy(backend)]
                    pair[index][field] = replacement
                    with self.assertRaisesRegex(ValueError, expected):
                        self.validate(*pair)
        with self.assertRaisesRegex(ValueError, "dependency"):
            validate_pair(ui, backend, schema_id="schema-baseline-1",
                          dependencies={"flask": "0.0.0"}, python_version=sys.version_info[:2])

    def test_wrong_component_order_and_legacy_manifest_are_not_adopted(self):
        ui, backend = self.pair()
        with self.assertRaisesRegex(ValueError, "UI.*Backend"):
            self.validate(backend, ui)
        ui["format"] = 1
        with self.assertRaisesRegex(ValueError, "format"):
            self.validate(ui, backend)

    def test_manifest_rejects_unknown_commands_invalid_fields_and_fingerprints(self):
        package = self.build()
        cases = [
            ("format", True), ("type", "combined"), ("version", "../bad"),
            ("schemaId", ""), ("notes", ""), ("tests", []),
            ("python", [True, 11]), ("compatibleVersions", []),
            ("compatibleVersions", ["1.0.0", "1.0.0"]),
            ("sourceRevision", ""), ("dependencyFingerprint", "a" * 64),
            ("installCommand", "pip install something"),
        ]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                changed = self.rewrite(package, lambda manifest, _: manifest.update({field: value}))
                with self.assertRaises(ValueError):
                    verify_typed_archive(changed)

    def test_hostile_paths_and_cross_type_contents_are_rejected_before_extracting(self):
        cases = (
            ("ui", "../outside.py"), ("ui", "static\\outside.js"),
            ("ui", "static/app.js:stream"), ("ui", "static/CON.js"),
            ("ui", "static/app.py"), ("ui", "app/__init__.py"),
            ("backend", "requirements.txt"), ("backend", "static/index.html"),
            ("backend", "src/host_control.py"), ("backend", "config/settings.py"),
            ("backend", "src/supervised_runtime.py"), ("backend", "src/update_maintenance.py"),
        )
        for index, (package_type, bad_path) in enumerate(cases):
            with self.subTest(package_type=package_type, path=bad_path):
                package = self.build(package_type, version=f"1.0.{index}")
                def add_file(manifest, contents):
                    contents[bad_path] = b"unsafe"
                    manifest["files"][bad_path] = hashlib.sha256(b"unsafe").hexdigest()
                changed = self.rewrite(package, add_file)
                with self.assertRaises(ValueError):
                    stage_typed_release(changed, self.root / "cache",
                                        hashlib.sha256(changed.read_bytes()).hexdigest())
                self.assertFalse((self.root / "outside.py").exists())

    def test_duplicate_windows_case_names_and_symlink_archive_entries_are_rejected(self):
        package = self.build()
        for symlink in (False, True):
            with self.subTest(symlink=symlink):
                changed = self.root / "hostile.zip"
                with zipfile.ZipFile(package) as source, zipfile.ZipFile(changed, "w") as target:
                    for entry in source.infolist():
                        target.writestr(entry, source.read(entry))
                    entry = zipfile.ZipInfo("static/link.js" if symlink else "STATIC/INDEX.HTML")
                    if symlink:
                        entry.external_attr = 0o120777 << 16
                    target.writestr(entry, "sample")
                with self.assertRaises(ValueError):
                    verify_typed_archive(changed)

    def test_checksum_corruption_and_network_cache_are_rejected(self):
        package = self.build()
        package.write_bytes(package.read_bytes() + b"changed")
        with self.assertRaisesRegex(ValueError, "checksum"):
            stage_typed_release(package, self.root / "cache")
        with self.assertRaisesRegex(ValueError, "local"):
            stage_typed_release(package, Path(r"\\fileserver\share\cache"))

    def test_empty_checksum_and_tampered_cached_manifest_fail_explicitly(self):
        package = self.build()
        package.with_suffix(".zip.sha256").write_text("")
        with self.assertRaisesRegex(ValueError, "checksum"):
            stage_typed_release(package, self.root / "cache")
        checksum = hashlib.sha256(package.read_bytes()).hexdigest()
        staged = stage_typed_release(package, self.root / "cache", checksum)
        manifest = json.loads((staged / "release.json").read_text())
        manifest["notes"] = "changed"
        (staged / "release.json").write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "differs"):
            stage_typed_release(package, self.root / "cache", checksum)
        (staged / "unexpected.txt").write_text("unexpected")
        with self.assertRaises(ValueError):
            verify_typed_directory(staged, manifest)

    def test_build_requires_complete_type_baseline_and_review_metadata(self):
        (self.source / "static" / "login.html").unlink()
        with self.assertRaisesRegex(ValueError, "required"):
            self.build()
        with self.assertRaisesRegex(ValueError, "type"):
            self.build("combined")

    def test_exact_pins_are_canonical_and_reject_install_directives_and_duplicates(self):
        self.assertEqual(read_dependency_pins("Flask_Login==0.6.3\n# comment\n"),
                         {"flask-login": "0.6.3"})
        for requirements in ("Flask>=3", "-r other.txt", "", "Flask==1\nflask==2",
                             "git+https://example.com/code", "Flask==1; python_version>'3'"):
            with self.subTest(requirements=requirements):
                with self.assertRaises(ValueError):
                    read_dependency_pins(requirements)

    def test_existing_version_cannot_be_rebuilt_or_staged_as_different_content(self):
        package = self.build()
        with self.assertRaises(FileExistsError):
            self.build()
        stage_typed_release(package, self.root / "cache")
        changed = self.rewrite(package, lambda manifest, _: manifest.update(notes="different notes"))
        with self.assertRaisesRegex(ValueError, "differs"):
            stage_typed_release(changed, self.root / "cache",
                                hashlib.sha256(changed.read_bytes()).hexdigest())

    def test_real_cli_build_stage_and_host_compatibility_without_starting_app(self):
        project = Path(__file__).resolve().parents[1]
        notes = self.root / "notes.txt"
        notes.write_text("Disposable CLI verification only, not a production release.")
        prefix = [sys.executable, str(project / "scripts" / "release_app.py")]
        cache = self.root / "cli-cache"
        for package_type in ("ui", "backend"):
            result = subprocess.run(
                prefix + ["build-typed", "--type", package_type, "--version", "9.9.9",
                          "--schema-id", "fixture-schema", "--compatible-version", "9.9.9",
                          "--notes", str(notes), "--tests", "CLI fixture validation",
                          "--output", str(self.root / "cli-packages")],
                cwd=project, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            package = self.root / "cli-packages" / f"NPI-{package_type}-v9.9.9.zip"
            result = subprocess.run(
                prefix + ["stage-typed", str(package), "--cache", str(cache)],
                cwd=project, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("not running", result.stdout)
        result = subprocess.run(
            prefix + ["check-typed-pair", str(cache / "ui" / "9.9.9"),
                      str(cache / "backend" / "9.9.9"), "--schema-id", "fixture-schema"],
            cwd=project, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("COMPATIBLE (not running)", result.stdout)
        result = subprocess.run(
            prefix + ["check-typed-pair", str(cache / "ui" / "9.9.9"),
                      str(cache / "backend" / "9.9.9"), "--schema-id", "wrong-schema"],
            cwd=project, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("schema", result.stderr)

    def test_snapshot_and_expanded_archive_limits_are_enforced(self):
        package = self.build()
        with patch("scripts.release_app.MAX_BYTES", 128):
            with self.assertRaisesRegex(ValueError, "too large"):
                stage_typed_release(package, self.root / "cache")
        with patch("scripts.release_app.MAX_BYTES", 1):
            with self.assertRaisesRegex(ValueError, "oversized"):
                verify_typed_archive(package)
        self.assertFalse(any((self.root / "cache").glob(".npi-stage-*")))

    def test_duplicate_json_fields_and_oversized_manifest_are_rejected(self):
        package = self.build()
        for oversized in (False, True):
            with self.subTest(oversized=oversized):
                def alter_manifest(manifest, contents):
                    text = json.dumps(manifest)
                    contents["release.json"] = (
                        (" " * (4 * 1024 * 1024) + text) if oversized
                        else text[:-1] + ', "type": "ui"}'
                    ).encode()
                with zipfile.ZipFile(package) as archive:
                    contents = {entry.filename: archive.read(entry) for entry in archive.infolist()}
                alter_manifest(json.loads(contents["release.json"]), contents)
                changed = self.root / "invalid-manifest.zip"
                with zipfile.ZipFile(changed, "w") as archive:
                    for name, data in contents.items():
                        archive.writestr(name, data)
                with self.assertRaises(ValueError):
                    verify_typed_archive(changed)

    def test_cached_junction_and_source_junction_cannot_redirect_release_files(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "marker.js").write_text("unchanged")
        package = self.build()
        staged = stage_typed_release(package, self.root / "cache")
        for junction in (staged / "static" / "redirect", self.source / "static" / "redirect"):
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(outside), str(junction))
            else:
                junction.symlink_to(outside, target_is_directory=True)
            try:
                if junction.is_relative_to(staged):
                    with self.assertRaisesRegex(ValueError, "junction|symlink"):
                        stage_typed_release(package, self.root / "cache")
                else:
                    with self.assertRaisesRegex(ValueError, "junction|symlink"):
                        self.build(version="1.0.1")
            finally:
                if os.name == "nt":
                    junction.rmdir()
                else:
                    junction.unlink()
        self.assertEqual((outside / "marker.js").read_text(), "unchanged")


if __name__ == "__main__":
    unittest.main()
