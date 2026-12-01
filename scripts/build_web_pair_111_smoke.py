"""Build a 1.1.3 pair that exercises web updates from the verified 1.1.1 baseline."""

import argparse
from pathlib import Path
import sys


PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from scripts.build_host_manager_111 import SOURCE_SHA256, prepare_candidate_source
from scripts.release_app import digest, local_path
from src.release_packages import build_typed_release
from src.web_update_engine import build_pair_descriptor


def build(source_bundle, output, tests):
    if not tests.strip():
        raise ValueError("Actual test results are required.")
    output = local_path(output)
    output.mkdir(parents=True, exist_ok=True)
    candidate_source = output / ".NPI-web-pair-v1.1.3-source"
    if candidate_source.exists():
        raise FileExistsError("Temporary source directory already exists; inspect it first.")
    manifests = prepare_candidate_source(source_bundle, candidate_source)
    if any(item["sourceRevision"] != "483ab42251ca2f7dc76a94e3c39005f858b46178"
           for item in manifests.values()):
        raise ValueError("Unexpected source revision.")
    try:
        notes = ("Paired web-update smoke release. The application behavior is unchanged from 1.1.2; "
                 "this package validates the checked latest-pair update flow.")
        packages = {}
        for kind in ("ui", "backend"):
            changes = manifests[kind]["workingTreeChanges"] + "\nPair-update integration; no application behavior change from 1.1.2."
            packages[kind] = build_typed_release(
                candidate_source, output, kind, "1.1.3", notes, tests,
                "npi-fresh-baseline-1", ["1.1.2", "1.1.3"],
                source_revision=manifests[kind]["sourceRevision"],
                working_tree_changes=changes)
        descriptor = build_pair_descriptor("1.1.3", packages["ui"], packages["backend"], output)
        print("UI:", packages["ui"], digest(packages["ui"]))
        print("Backend:", packages["backend"], digest(packages["backend"]))
        print("Pair:", descriptor, digest(descriptor))
        return packages, descriptor
    finally:
        import shutil
        shutil.rmtree(candidate_source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-bundle", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=PROJECT / "release" / "web-pair-v1.1.3")
    parser.add_argument("--tests", required=True)
    args = parser.parse_args()
    build(args.source_bundle, args.output, args.tests)


if __name__ == "__main__":
    main()