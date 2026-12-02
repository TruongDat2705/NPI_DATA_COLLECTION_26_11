"""Build a host-manager baseline from the verified deployed 1.1.1 pair."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile


PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from scripts.release_app import digest, local_path
from src.release_packages import build_typed_release, read_dependency_pins, validate_pair, verify_typed_archive


SOURCE_SHA256 = "91907d324ecfc774316c503c48aa3752541cc8827f39f21b327dc8b04319252a"
SOURCE_REVISION = "483ab42251ca2f7dc76a94e3c39005f858b46178"
REVIEWED_UI_CONTROLLER = "ea4a0a14753e4d5d1e8e194cce1ea56f646ea0f0531c77e660797f91bcdeb58f"
REVIEWED_UI_ARCHIVE = "5d81bb6e18938abd1f142c855ea17bd059c5b8c50a633c2c9566d5d6a6574511"
REVIEWED_INPUTS = {
    "static/admin.html": "8bb8a598ae81fc57746731cbd97e0be5898610273ee9ac30f3ba73d6c1f536bb",
    "static/js/admin-updates.js": "9053fae8b73eb8973fcc4068a1040cfc494e9acfa8a01ee333e03647e332bf1f",
    "app/routes/updates.py": "c377d50183b860b48bf585ae3c38a9761c40cb1ec10153a8947be7fce2dd9230",
}


def replace_once(content, old, new):
    if content.count(old) != 1:
        raise ValueError("The reviewed baseline does not contain the expected integration point.")
    return content.replace(old, new, 1)


def reviewed_ui_controller():
    content = (PROJECT / "static/js/admin-updates.js").read_bytes()
    if hashlib.sha256(content).hexdigest() == REVIEWED_UI_CONTROLLER:
        return content
    package = PROJECT / "release/web-pair-v1.1.3/NPI-ui-v1.1.3.zip"
    if not package.is_file() or digest(package) != REVIEWED_UI_ARCHIVE:
        raise ValueError("The reviewed pair-update UI controller has changed; reviewed historical artifact required.")
    manifest = verify_typed_archive(package)
    if (manifest["type"] != "ui" or manifest["version"] != "1.1.3"
            or manifest["files"].get("static/js/admin-updates.js") != REVIEWED_UI_CONTROLLER):
        raise ValueError("The historical UI artifact does not contain the reviewed controller.")
    with zipfile.ZipFile(package) as archive:
        return archive.read("static/js/admin-updates.js")


def prepare_candidate_source(bundle_path, source):
    bundle_path = Path(bundle_path)
    if digest(bundle_path) != SOURCE_SHA256:
        raise ValueError("The 1.1.1 source bundle checksum does not match the reviewed artifact.")
    with zipfile.ZipFile(bundle_path) as bundle:
        manifest = json.loads(bundle.read("bundle.json"))
        if (manifest.get("format") != 1 or not isinstance(manifest.get("files"), dict) or
                set(bundle.namelist()) != set(manifest["files"]) | {"bundle.json"} or
                any(hashlib.sha256(bundle.read(name)).hexdigest() != expected
                    for name, expected in manifest["files"].items())):
            raise ValueError("Invalid source bundle manifest or hash.")
        package_bytes = {kind: bundle.read(f"release/NPI-{kind}-v1.1.1.zip") for kind in ("ui", "backend")}
    manifests = {kind: verify_typed_archive(io.BytesIO(data)) for kind, data in package_bytes.items()}
    ui, backend = manifests["ui"], manifests["backend"]
    if any(item["version"] != "1.1.1" or item["sourceRevision"] != SOURCE_REVISION for item in manifests.values()):
        raise ValueError("Unexpected 1.1.1 source identity.")
    validate_pair(ui, backend, schema_id="npi-fresh-baseline-1", dependencies=ui["dependencies"],
                  python_version=(3, 11))
    requirements = (PROJECT / "requirements.txt").read_bytes()
    if read_dependency_pins(requirements.decode("utf-8")) != ui["dependencies"]:
        raise ValueError("Workspace dependency pins differ from the deployed baseline.")
    source = Path(source)
    source.mkdir(parents=True, exist_ok=False)
    for kind, data in package_bytes.items():
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for name in manifests[kind]["files"]:
                content = archive.read(name)
                if name in REVIEWED_INPUTS and hashlib.sha256(content).hexdigest() != REVIEWED_INPUTS[name]:
                    raise ValueError(f"Unexpected reviewed integration input: {name}")
                if name == "static/admin.html":
                    content = replace_once(content, b"Choose a specific UI or Backend package.",
                                           b"Review the latest compatible release.")
                    old = (b'<label class="updates-selector" for="updatesPackage">Package and version\r\n'
                           b'      <select id="updatesPackage" disabled><option value="">Check for packages first</option></select>\r\n'
                           b'    </label>')
                    new = (b'<details><summary>Other packages</summary>\r\n'
                           b'      <label class="updates-selector" for="updatesPackage">Package and version\r\n'
                           b'        <select id="updatesPackage" disabled><option value="">Check for packages first</option></select>\r\n'
                           b'      </label>\r\n    </details>')
                    content = replace_once(content, old, new)
                elif name == "static/js/admin-updates.js":
                    content = reviewed_ui_controller()
                elif name == "app/routes/updates.py":
                    content = replace_once(content, b'data["type"] not in {"ui", "backend"}',
                                           b'data["type"] not in {"ui", "backend", "pair"}')
                    content = replace_once(content, b"Select UI or Backend.", b"Select UI, Backend or a release pair.")
                target = source.joinpath(*name.split("/"))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
    (source / "requirements.txt").write_bytes(requirements)
    return manifests


def build(bundle_path, output, tests):
    if not isinstance(tests, str) or not tests.strip():
        raise ValueError("Actual test results are required.")
    output = local_path(output)
    output.mkdir(parents=True, exist_ok=True)
    package = output / "NPI-web-pair-baseline-v1.1.2.zip"
    checksum = package.with_suffix(".zip.sha256")
    if package.exists() or checksum.exists():
        raise FileExistsError("Release already exists; do not overwrite it.")
    from scripts.build_web_pair_bundle import FRESH_BUNDLE_SHA256, OLD_BUNDLE_SHA256
    old_bundle = PROJECT / "release" / "NPI-smb-share-update-v1.0.4.zip"
    fresh_bundle = PROJECT / "release" / "NPI-host-fresh-v1.0.0.zip"
    if digest(old_bundle) != OLD_BUNDLE_SHA256 or digest(fresh_bundle) != FRESH_BUNDLE_SHA256:
        raise ValueError("Delivered host tooling baseline checksum mismatch.")
    with zipfile.ZipFile(old_bundle) as archive:
        old_supervisor = hashlib.sha256(archive.read("payload/scripts/host_supervisor.py")).hexdigest()
    with zipfile.ZipFile(fresh_bundle) as archive:
        old_engine = hashlib.sha256(archive.read("src/web_update_engine.py")).hexdigest()
    with tempfile.TemporaryDirectory(prefix=".npi-manager-111-build-", dir=output) as temporary:
        root = Path(temporary) / "bundle"
        root.mkdir()
        source = Path(temporary) / "source"
        manifests = prepare_candidate_source(bundle_path, source)
        for name in ("patch_host_smb.py", "patch_host_pair_updates.py", "upgrade_host_pair.py",
                 "upgrade_web_pair_111.py", "preflight_web_pair_111.py"):
            shutil.copyfile(PROJECT / "scripts" / name, root / name)
        shutil.copyfile(PROJECT / "docs" / "HOST_MANAGER_1_0_1.md", root / "HOST_MANAGER_1_0_1.md")
        patch = {}
        for name, previous in (("scripts/host_supervisor.py", old_supervisor),
                               ("src/web_update_engine.py", old_engine)):
            target = root / "payload" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(PROJECT / name, target)
            patch[name] = {"before": previous, "after": digest(target)}
        (root / "patch.json").write_text(json.dumps({"files": patch}, indent=2), encoding="utf-8")
        releases = root / "release"
        notes = "Preserve the deployed 1.1.1 UI and Backend; add reviewed paired updates."
        packages = {}
        for kind in ("ui", "backend"):
            changes = manifests[kind]["workingTreeChanges"] + "\nReviewed pair-update integration on verified 1.1.1 payload."
            packages[kind] = build_typed_release(source, releases, kind, "1.1.2", notes, tests,
                                                 "npi-fresh-baseline-1", ["1.1.1", "1.1.2"],
                                                 source_revision=SOURCE_REVISION, working_tree_changes=changes)
        (root / "pair.json").write_text(json.dumps({kind: digest(path) for kind, path in packages.items()}, indent=2),
                                        encoding="utf-8")
        files = {path.relative_to(root).as_posix(): digest(path)
                 for path in sorted(root.rglob("*")) if path.is_file()}
        (root / "bundle.json").write_text(json.dumps({"format": 1, "files": files}, indent=2), encoding="utf-8")
        snapshot = Path(temporary) / "bundle.zip"
        with zipfile.ZipFile(snapshot, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(root).as_posix())
        with zipfile.ZipFile(snapshot) as archive:
            if archive.testzip() is not None:
                raise ValueError("Baseline ZIP integrity verification failed.")
        os.link(snapshot, package)
        with checksum.open("x", encoding="ascii") as stream:
            stream.write(digest(package) + "  " + package.name + "\n")
    return package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-bundle", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=PROJECT / "release")
    parser.add_argument("--tests", required=True)
    args = parser.parse_args()
    package = build(args.source_bundle, args.output, args.tests)
    print(f"Offline baseline (not deployed): {package}\nSHA-256: {digest(package)}")


if __name__ == "__main__":
    main()