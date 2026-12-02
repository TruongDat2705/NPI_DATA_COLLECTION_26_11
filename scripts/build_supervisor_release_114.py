"""Build the reviewed 1.1.4 supervisor-update release set locally."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import zipfile


PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from scripts.build_supervisor_controller_bundle import build_controller_bundle
from scripts.release_app import digest, local_path
from src.release_packages import build_typed_release
from src.supervisor_packages import build_supervisor_release
from src.web_update_engine import build_pair_descriptor


SCHEMA = "npi-fresh-baseline-1"
ARCHIVES = {
    "NPI-host-fresh-v1.0.0.zip": "53d45408eeaa15cbdd1c041d7b8838dabe6cddcca3d98acd95c98f17d1703a8d",
    "NPI-host-smb-fix-v1.0.0.zip": "b2b0a2f75e8a4962986851239471d08d4941e979de2833b4511c5dffd0afffb4",
    "NPI-web-pair-baseline-v1.1.2.zip": "ee9bf740ef8ec716518f30b24d39c951e9032130ef7d1a2f34946242e9c9c238",
}
BASELINE = {
    "src/release_packages.py": ("NPI-host-fresh-v1.0.0.zip", "src/release_packages.py",
                                "79044a99eafa61af471d262ddf397c3bec779bc0cf52184c984fdd786fcbd8b7"),
    "src/host_control.py": ("NPI-host-smb-fix-v1.0.0.zip", "payload/src/host_control.py",
                            "a1bb0746fc06c2e3d1b8ff34955304981464c7c3dbd8445a64c0e97d186ac53b"),
    "src/web_update_engine.py": ("NPI-web-pair-baseline-v1.1.2.zip", "payload/src/web_update_engine.py",
                                 "78aeea51afef2ac6fc56cc24cf45d45c1d8f83596b84b6b3cb44457dbf29792f"),
    "scripts/host_supervisor.py": ("NPI-web-pair-baseline-v1.1.2.zip", "payload/scripts/host_supervisor.py",
                                   "6233212684c265f2e14439ae2f1cc0d0625d4327472fbc378348652611cf13ce"),
}
MANAGER_HASH = "14ff5d11e77ce1de247f66a0ed68246c11752d44e430551bdfe1bca919c39a0a"
OUTPUTS = (
    "NPI-host-manager-v1.0.4.zip", "NPI-supervisor-controller-v1.0.0.zip",
    "NPI-supervisor-v1.0.1.zip", "NPI-ui-v1.1.4.zip", "NPI-backend-v1.1.4.zip",
)


def build_release_set(source, output, tests):
    if not isinstance(tests, str) or not tests.strip():
        raise ValueError("Actual test results are required.")
    source, output = local_path(source), local_path(output)
    release = source / "release"
    for name, expected in ARCHIVES.items():
        if digest(release / name) != expected:
            raise ValueError(f"Published baseline archive mismatch: {name}")
    manager = release / "HostManager-v1.0.4"
    executable = manager / "NPI Host Manager.exe"
    manifest = json.loads((manager / "release.json").read_text(encoding="utf-8"))
    if (digest(executable) != MANAGER_HASH or manifest.get("version") != "1.0.4"
            or manifest.get("executable", {}).get("sha256") != MANAGER_HASH
            or (manager / "NPI Host Manager.exe.sha256").read_text(encoding="ascii").split()[0] != MANAGER_HASH):
        raise ValueError("Host Manager 1.0.4 does not match the reviewed local EXE.")
    output.mkdir(parents=True, exist_ok=True)
    filenames = {name for name in OUTPUTS} | {name + ".sha256" for name in OUTPUTS} | {"NPI-pair-v1.1.4.json"}
    if any((output / name).exists() for name in filenames):
        raise FileExistsError("A supervisor release artifact already exists; do not overwrite it.")
    with tempfile.TemporaryDirectory(prefix=".npi-supervisor-release-", dir=output) as temporary:
        root = Path(temporary)
        baseline = root / "baseline"
        for name, (archive_name, entry, expected) in BASELINE.items():
            with zipfile.ZipFile(release / archive_name) as archive:
                content = archive.read(entry)
            if hashlib.sha256(content).hexdigest() != expected:
                raise ValueError(f"Published baseline file mismatch: {name}")
            target = baseline / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        stage = root / "packages"
        notes = "Supervisor web updates; exact published tooling baseline required."
        build_controller_bundle(source, baseline, stage, "1.0.0", notes, tests)
        ui = build_typed_release(source, stage, "ui", "1.1.4", notes, tests, SCHEMA, ["1.1.3", "1.1.4"])
        backend = build_typed_release(source, stage, "backend", "1.1.4", notes, tests, SCHEMA, ["1.1.3", "1.1.4"])
        build_pair_descriptor("1.1.4", ui, backend, stage)
        build_supervisor_release(source, stage, "1.0.1", "Supervisor update smoke release.", tests,
                                 SCHEMA, [{"ui": "1.1.4", "backend": "1.1.4"}])
        manager_zip = stage / "NPI-host-manager-v1.0.4.zip"
        manager_files = ("NPI Host Manager.exe", "NPI Host Manager.exe.sha256", "release.json")
        with zipfile.ZipFile(manager_zip, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for name in manager_files:
                archive.write(manager / name, name)
        with zipfile.ZipFile(manager_zip) as archive:
            if archive.testzip() is not None or set(archive.namelist()) != set(manager_files):
                raise ValueError("Host Manager ZIP verification failed.")
            with archive.open("NPI Host Manager.exe") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != MANAGER_HASH:
                    raise ValueError("Host Manager ZIP contains an unexpected EXE.")
        manager_zip.with_suffix(".zip.sha256").write_text(
            digest(manager_zip) + "  " + manager_zip.name + "\n", encoding="ascii")
        for name in sorted(filenames):
            os.link(stage / name, output / name)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=PROJECT / "release" / "supervisor-web-v1.0.0")
    parser.add_argument("--tests", required=True, help="Actual test commands and results.")
    arguments = parser.parse_args()
    print(f"Release set (not published): {build_release_set(PROJECT, arguments.output, arguments.tests)}")


if __name__ == "__main__":
    main()