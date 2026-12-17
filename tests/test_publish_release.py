import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile


PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from scripts import publish_release
from src.release_packages import build_typed_release
from src.supervisor_packages import build_supervisor_release
from src.web_update_engine import build_pair_descriptor


SCHEMA = "npi-fresh-baseline-1"


def manifest(package):
    with zipfile.ZipFile(package) as archive:
        return json.loads(archive.read("release.json"))


class PublishReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.share, self.output = root / "share", root / "out"
        packages = [build_typed_release(PROJECT, self.share, kind, "1.1.4", "Fixture", "Fixture tests",
                                        SCHEMA, ["1.1.3", "1.1.4"], source_revision="fixture")
                    for kind in ("ui", "backend")]
        build_pair_descriptor("1.1.4", packages[0], packages[1], self.share)
        build_supervisor_release(PROJECT, self.share, "1.0.1", "Fixture", "Fixture tests", SCHEMA,
                                 [{"ui": "1.1.4", "backend": "1.1.4"}], source_revision="fixture")

    def tearDown(self):
        self.temporary.cleanup()

    def publish(self, **arguments):
        return publish_release.publish(PROJECT, self.share, self.output,
                                       test_runner=lambda source: "fixture tests: OK", **arguments)

    def test_batch_default_does_not_skip_tests_or_install_automatically(self):
        wrapper = (PROJECT / "publish_release.bat").read_text(encoding="utf-8")
        default = wrapper.split('if "%~1"=="" (', 1)[1].split(") else (", 1)[0]
        self.assertNotIn("--skip-tests", default)
        self.assertNotIn("--install", default)

    def test_interrupted_upload_does_not_expose_partial_release(self):
        source = self.output / "source.zip"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(b"complete fixture")
        target = self.share / "new.zip"

        def fail_copy(reader, writer, length):
            writer.write(b"partial")
            raise OSError("connection lost")

        with mock.patch.object(publish_release.shutil, "copyfileobj", side_effect=fail_copy):
            with self.assertRaisesRegex(OSError, "connection lost"):
                publish_release._copy_new(source, target)
        self.assertFalse(target.exists())
        self.assertFalse(any(path.name.endswith(".new") for path in self.share.iterdir()))

    def test_publishes_one_app_and_advances_without_a_new_pair(self):
        before = set(self.share.iterdir())
        result = self.publish(notes="UI polish")
        self.assertEqual(result["version"], "1.1.5")
        self.assertIsNone(result["supervisorVersion"])
        package = self.share / "NPI-App-v1.1.5.zip"
        self.assertEqual(set(self.share.iterdir()) - before, {package, package.with_suffix('.zip.sha256')})
        app = manifest(package)
        self.assertEqual((app["schemaId"], app["notes"], app["tests"]), (SCHEMA, "UI polish", "fixture tests: OK"))
        self.assertTrue(any(name.startswith('static/') for name in app['files']))
        self.assertTrue(any(name.startswith('app/') for name in app['files']))
        self.assertEqual(self.publish()['version'], '1.1.6')
        self.assertFalse((self.share / "NPI-supervisor-v1.0.2.zip").exists())

    def test_changed_supervisor_requires_explicit_host_only_publish(self):
        original = publish_release.read_share_state
        with mock.patch.object(publish_release, "read_share_state",
                               side_effect=lambda share: {**original(share), "supervisorHash": "0" * 64}):
            self.assertIsNone(self.publish()["supervisorVersion"])
            result = self.publish(host_only=True)
        self.assertFalse((self.share / 'NPI-App-v1.1.6.zip').exists())
        self.assertEqual(result["supervisorVersion"], "1.0.2")
        self.assertEqual(manifest(self.share / "NPI-supervisor-v1.0.2.zip")["compatiblePairs"],
                         [{"ui": "1.1.5", "backend": "1.1.5"}])

    def test_failed_tests_publish_nothing(self):
        def failing(source):
            raise RuntimeError("tests failed")
        before = sorted(path.name for path in self.share.iterdir())
        with self.assertRaisesRegex(RuntimeError, "tests failed"):
            publish_release.publish(PROJECT, self.share, self.output, test_runner=failing)
        self.assertEqual(sorted(path.name for path in self.share.iterdir()), before)

    def test_refuses_existing_or_older_versions(self):
        with self.assertRaises(ValueError):
            self.publish(version="1.1.4")
        (self.share / "NPI-ui-v1.1.6.zip").write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            self.publish(version="1.1.6")

    def test_build_only_leaves_the_share_unchanged(self):
        before = sorted(path.name for path in self.share.iterdir())
        result = self.publish(upload=False)
        self.assertEqual(sorted(path.name for path in self.share.iterdir()), before)
        self.assertTrue((result["folder"] / "NPI-App-v1.1.5.zip").is_file())


class SharedPythonBundleTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows batch required")
    def test_one_click_launcher_checks_checksum_before_running_bundle(self):
        import hashlib
        with tempfile.TemporaryDirectory(prefix="npi update ") as temporary:
            root = Path(temporary)
            package = root / "bundle.zip"
            with zipfile.ZipFile(package, "x") as archive:
                archive.writestr("NPI_Migrate.bat", "@echo off\r\nif /i \"%~1\"==\"--check\" echo VERIFIED-BUNDLE\r\nexit /b 0\r\n")
            checksum = hashlib.sha256(package.read_bytes()).hexdigest()
            original = (PROJECT / "packaging/Update_NPI_1.1.32.bat").read_text(encoding="utf-8")
            lines = [f'set "NPI_PACKAGE={package}"' if line.startswith('set "NPI_PACKAGE=') else
                     f'set "NPI_CHECKSUM={checksum}"' if line.startswith('set "NPI_CHECKSUM=') else line
                     for line in original.splitlines()]
            launcher = root / "launcher.bat"
            launcher.write_text("\n".join(lines) + "\n", encoding="utf-8")
            appdata = root / "app data"
            appdata.mkdir()
            environment = dict(os.environ, LOCALAPPDATA=str(appdata))
            result = subprocess.run(["cmd.exe", "/d", "/c", str(launcher), "--check"],
                                    env=environment, input="", capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("VERIFIED-BUNDLE", result.stdout)
            package.write_bytes(b"corrupt")
            result = subprocess.run(["cmd.exe", "/d", "/c", str(launcher), "--check"],
                                    env=environment, input="", capture_output=True, text=True, timeout=60)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("VERIFIED-BUNDLE", result.stdout)

    def test_batch_installs_and_verifies_before_cleanup(self):
        wrapper = (PROJECT / "packaging/migrate_shared_python.bat").read_text(encoding="utf-8")
        prepare = wrapper.split(":prepare\n", 1)[1].split(":verify\n", 1)[0]
        self.assertIn("install-manager --host-root", prepare)
        self.assertIn("if errorlevel 1 goto failed", prepare)
        self.assertIn("%LOCALAPPDATA%\\NPI Host Manager\\NPI Host Manager.exe", prepare)
        verify = wrapper.split(":verify\n", 1)[1].split(":rollback\n", 1)[0]
        self.assertLess(verify.index(" verify --host-root"), verify.index(" cleanup --host-root"))
        self.assertIn("--wait-seconds 90", verify)

    def test_build_bundle_is_allowlisted_and_refuses_overwrite(self):
        from scripts.build_shared_python_migration import BUNDLE_MODULES, FRESH_FILES, build_bundle
        from scripts.migrate_shared_python import TOOLING_FILES, UNCHANGED_FILES
        from scripts.release_app import digest
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fresh, controller = root / "fresh.zip", root / "controller.zip"
            with zipfile.ZipFile(fresh, "x") as archive:
                for name in FRESH_FILES:
                    archive.writestr(name, ("fresh " + name).encode())
            with zipfile.ZipFile(controller, "x") as archive:
                for name in set(TOOLING_FILES + UNCHANGED_FILES) - set(FRESH_FILES):
                    archive.writestr("payload/" + name, ("old " + name).encode())
            package = build_typed_release(PROJECT, root / "app", "app", "1.1.5", "Fixture", "Fixture tests",
                                          SCHEMA, ["1.1.5"], source_revision="fixture")
            manager = root / "manager.exe"
            manager.write_bytes(b"MZ fixture manager")
            output = root / "output"
            arguments = (PROJECT, fresh, controller, package, manager, output,
                         {"ui": "1.1.4", "backend": "1.1.4"}, "Fixture", "Fixture tests")
            result = build_bundle(*arguments, baseline_hashes=(digest(fresh), digest(controller)),
                                  source_revision="fixture")
            with zipfile.ZipFile(result) as archive:
                expected = set(BUNDLE_MODULES) | {"app.zip", "migration.json", "bundle.json",
                           "NPI Host Manager.exe", "NPI_Migrate.bat"} | {"payload/" + n for n in TOOLING_FILES}
                self.assertEqual(set(archive.namelist()), expected)
                details = json.loads(archive.read("migration.json"))
                self.assertEqual(details["expectedActive"], {"ui": "1.1.4", "backend": "1.1.4"})
                self.assertEqual(details["appChecksum"], digest(package))
                recorded = json.loads(archive.read("bundle.json"))["files"]
                self.assertEqual(set(recorded), expected - {"bundle.json"})
                import hashlib
                for name, checksum in recorded.items():
                    self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), checksum)
            with self.assertRaises(FileExistsError):
                build_bundle(*arguments, baseline_hashes=(digest(fresh), digest(controller)),
                             source_revision="fixture")
            output_other = root / "other"
            changed_arguments = arguments[:5] + (output_other,) + arguments[6:]
            with self.assertRaisesRegex(ValueError, "baseline archive checksum"):
                build_bundle(*changed_arguments, baseline_hashes=("0" * 64, digest(controller)),
                             source_revision="fixture")
            self.assertFalse(output_other.exists())
            package.write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "App archive checksum"):
                build_bundle(*changed_arguments, baseline_hashes=(digest(fresh), digest(controller)),
                             source_revision="fixture")
            self.assertFalse(output_other.exists())


if __name__ == "__main__":
    unittest.main()
