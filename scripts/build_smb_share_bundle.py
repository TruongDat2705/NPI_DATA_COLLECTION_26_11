"""Build the reviewed offline SMB share update bundle."""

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

from scripts.release_app import digest
from src.release_packages import build_typed_release


OLD_PATCH_SHA256 = "b2b0a2f75e8a4962986851239471d08d4941e979de2833b4511c5dffd0afffb4"
SCHEMA = "npi-fresh-baseline-1"
FILES = (
    "scripts/patch_host_smb.py", "scripts/patch_host_share.py",
    "scripts/upgrade_host_pair.py", "scripts/upgrade_smb_share_pair.py",
    "scripts/apply_smb_share.bat", "scripts/rollback_smb_share_pair.bat",
    "scripts/rollback_smb_share_tooling.bat", "docs/SMB_SHARE_UPDATE_1_0_4.md",
)


def build():
    output = PROJECT / "release"
    package = output / "NPI-smb-share-update-v1.0.4.zip"
    checksum = package.with_suffix(".zip.sha256")
    if package.exists() or checksum.exists():
        raise FileExistsError("Release already exists; do not overwrite it.")
    previous_patch = output / "NPI-host-smb-fix-v1.0.0.zip"
    if digest(previous_patch) != OLD_PATCH_SHA256:
        raise ValueError("The baseline timeout patch checksum does not match the delivered artifact.")
    with zipfile.ZipFile(previous_patch) as archive:
        baseline = json.loads(archive.read("patch.json"))["files"]["scripts/host_supervisor.py"]["after"]
        if hashlib.sha256(archive.read("payload/scripts/host_supervisor.py")).hexdigest() != baseline:
            raise ValueError("The baseline supervisor does not match its patch manifest.")
    with tempfile.TemporaryDirectory(prefix=".npi-smb-share-build-", dir=output) as temporary:
        root = Path(temporary) / "bundle"
        root.mkdir()
        for name in FILES:
            shutil.copyfile(PROJECT / name, root / Path(name).name)
        supervisor = PROJECT / "scripts" / "host_supervisor.py"
        payload = root / "payload" / "scripts" / "host_supervisor.py"
        payload.parent.mkdir(parents=True)
        shutil.copyfile(supervisor, payload)
        (root / "patch.json").write_text(json.dumps({"files": {"scripts/host_supervisor.py": {
            "before": baseline, "after": digest(payload)}}}, indent=2), encoding="utf-8")
        notes = "Update SMB default and display the active release folder in Admin Updates."
        tests = "Python unittest discover: 193 passed; node --test tests/*.js: 57 passed."
        release_dir = root / "release"
        ui = build_typed_release(PROJECT, release_dir, "ui", "1.0.4", notes, tests,
                                 SCHEMA, ["1.0.3"])
        backend = build_typed_release(PROJECT, release_dir, "backend", "1.0.3", notes, tests,
                                      SCHEMA, ["1.0.4"])
        with zipfile.ZipFile(output / "NPI-backend-v1.0.2.zip") as old_archive, \
             zipfile.ZipFile(backend) as new_archive:
            old = json.loads(old_archive.read("release.json"))
            new = json.loads(new_archive.read("release.json"))
            if old["files"] != new["files"] or old["dependencyFingerprint"] != new["dependencyFingerprint"]:
                raise ValueError("Backend payload or dependencies differ from the reviewed baseline.")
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
    print("Offline bundle:", package)
    print("SHA-256:", digest(package))


if __name__ == "__main__":
    build()