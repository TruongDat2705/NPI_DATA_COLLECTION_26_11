"""Build the one-time reviewed web pair-update host bundle."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from scripts.release_app import digest, local_path
from src.release_packages import build_typed_release


OLD_BUNDLE_SHA256 = "a1c5676587c6b271779463d03713603246f004a905e86cf670255b661fd400ff"
FRESH_BUNDLE_SHA256 = "53d45408eeaa15cbdd1c041d7b8838dabe6cddcca3d98acd95c98f17d1703a8d"
SCHEMA = "npi-fresh-baseline-1"
FILES = (
    "scripts/patch_host_smb.py", "scripts/patch_host_pair_updates.py",
    "scripts/upgrade_host_pair.py", "scripts/upgrade_web_pair_baseline.py",
    "scripts/apply_web_pair_updates.bat", "scripts/rollback_web_pair_baseline.bat",
    "scripts/rollback_web_pair_tooling.bat", "docs/WEB_PAIR_UPDATES.md",
)


def build(output, tests):
    if not tests.strip():
        raise ValueError("Actual test results are required.")
    output = local_path(output)
    output.mkdir(parents=True, exist_ok=True)
    package = output / "NPI-web-pair-baseline-v1.0.5.zip"
    checksum = package.with_suffix(".zip.sha256")
    if package.exists() or checksum.exists():
        raise FileExistsError("Release already exists; do not overwrite it.")
    old_bundle = PROJECT / "release" / "NPI-smb-share-update-v1.0.4.zip"
    fresh_bundle = PROJECT / "release" / "NPI-host-fresh-v1.0.0.zip"
    if digest(old_bundle) != OLD_BUNDLE_SHA256 or digest(fresh_bundle) != FRESH_BUNDLE_SHA256:
        raise ValueError("Delivered baseline bundle checksum mismatch.")
    with zipfile.ZipFile(old_bundle) as archive:
        old_supervisor = hashlib.sha256(archive.read("payload/scripts/host_supervisor.py")).hexdigest()
    with zipfile.ZipFile(fresh_bundle) as archive:
        old_engine = hashlib.sha256(archive.read("src/web_update_engine.py")).hexdigest()
    with tempfile.TemporaryDirectory(prefix=".npi-web-pair-build-", dir=output) as temporary:
        root = Path(temporary) / "bundle"
        root.mkdir()
        for name in FILES:
            shutil.copyfile(PROJECT / name, root / Path(name).name)
        patch = {}
        for name, previous in (("scripts/host_supervisor.py", old_supervisor),
                               ("src/web_update_engine.py", old_engine)):
            target = root / "payload" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(PROJECT / name, target)
            patch[name] = {"before": previous, "after": digest(target)}
        (root / "patch.json").write_text(json.dumps({"files": patch}, indent=2), encoding="utf-8")
        notes = "Recommend and activate a reviewed UI/Backend pair in one web update."
        release_dir = root / "release"
        ui = build_typed_release(PROJECT, release_dir, "ui", "1.0.5", notes, tests,
                                 SCHEMA, ["1.0.4"])
        backend = build_typed_release(PROJECT, release_dir, "backend", "1.0.4", notes, tests,
                                      SCHEMA, ["1.0.5"])
        (root / "pair.json").write_text(json.dumps({"ui": digest(ui), "backend": digest(backend)}, indent=2),
                                        encoding="utf-8")
        manifest = {path.relative_to(root).as_posix(): digest(path)
                    for path in sorted(root.rglob("*")) if path.is_file()}
        (root / "bundle.json").write_text(json.dumps({"format": 1, "files": manifest}, indent=2),
                                          encoding="utf-8")
        snapshot = Path(temporary) / "bundle.zip"
        with zipfile.ZipFile(snapshot, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(root).as_posix())
        with zipfile.ZipFile(snapshot) as archive:
            if archive.testzip() is not None:
                raise ValueError("Offline bundle ZIP integrity check failed.")
        os.link(snapshot, package)
        with checksum.open("x", encoding="ascii") as stream:
            stream.write(digest(package) + "  " + package.name + "\n")
    return package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=PROJECT / "release")
    parser.add_argument("--tests", required=True, help="Actual test commands and results.")
    args = parser.parse_args()
    package = build(args.output, args.tests)
    print(f"Offline bundle (not deployed): {package}\nSHA-256: {digest(package)}")


if __name__ == "__main__":
    main()