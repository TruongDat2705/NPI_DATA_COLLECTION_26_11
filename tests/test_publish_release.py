import json
from pathlib import Path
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

    def test_publishes_next_patch_with_two_way_compatibility(self):
        result = self.publish(notes="UI polish")
        self.assertEqual(result["version"], "1.1.5")
        self.assertIsNone(result["supervisorVersion"])
        ui = manifest(self.share / "NPI-ui-v1.1.5.zip")
        backend = manifest(self.share / "NPI-backend-v1.1.5.zip")
        self.assertEqual(ui["compatibleVersions"], ["1.1.4", "1.1.5"])
        self.assertEqual(backend["compatibleVersions"], ["1.1.4", "1.1.5"])
        self.assertEqual((ui["schemaId"], ui["notes"], ui["tests"]), (SCHEMA, "UI polish", "fixture tests: OK"))
        pair = json.loads((self.share / "NPI-pair-v1.1.5.json").read_text(encoding="utf-8"))
        self.assertEqual((pair["ui"]["version"], pair["backend"]["version"]), ("1.1.5", "1.1.5"))
        self.assertFalse((self.share / "NPI-supervisor-v1.0.2.zip").exists())

    def test_changed_supervisor_is_published_for_current_and_new_pair(self):
        original = publish_release.read_share_state
        with mock.patch.object(publish_release, "read_share_state",
                               side_effect=lambda share: {**original(share), "supervisorHash": "0" * 64}):
            result = self.publish()
        self.assertEqual(result["supervisorVersion"], "1.0.2")
        self.assertEqual(manifest(self.share / "NPI-supervisor-v1.0.2.zip")["compatiblePairs"],
                         [{"ui": "1.1.4", "backend": "1.1.4"}, {"ui": "1.1.5", "backend": "1.1.5"}])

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
        self.assertTrue((result["folder"] / "NPI-pair-v1.1.5.json").is_file())


if __name__ == "__main__":
    unittest.main()
