"""Offline reviewed pair upgrade on a stopped, already-adopted portable host."""

import argparse
import json
from pathlib import Path
import socket
import sys
import uuid


OLD_PAIR = ("1.0.2", "1.0.1")
NEW_PAIR = ("1.0.3", "1.0.2")
RECORD_NAME = "manual-workspace-pair.json"


def upgrade(root, bundle, rollback=False):
    from scripts.host_supervisor import Supervisor, host_lock, tuple_from_directories
    from scripts.release_app import local_path
    from src.release_packages import check_host_pair, stage_typed_release
    from src.web_update_engine import backup_runtime, protect_path

    root = local_path(root)
    runtime = root / "runtime"
    with host_lock(runtime):
        supervisor = Supervisor(runtime)
        state = supervisor.state
        active = state.data["active"]
        expected = NEW_PAIR if rollback else OLD_PAIR
        if (active["ui"], active["backend"]) != expected:
            raise ValueError(f"Expected active UI/Backend pair {expected}; no state changed.")
        supervisor._verify_deployment(active)
        with socket.socket() as probe:
            if sys.platform == "win32":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind((state.data["host"], state.data["port"]))
        record_path = state.directory / RECORD_NAME
        if rollback:
            record = json.loads(record_path.read_text(encoding="utf-8"))
            if active != record["candidate"]:
                raise ValueError("Active deployment differs from this manual upgrade.")
            candidate = record["old"]
            check_host_pair(candidate["uiDirectory"], candidate["backendDirectory"],
                            state.data["schemaId"])
            supervisor._verify_deployment(candidate)
        else:
            if record_path.exists():
                raise FileExistsError("Manual upgrade record exists; inspect or use rollback.")
            spec = json.loads((bundle / "pair.json").read_text(encoding="utf-8"))
            if set(spec) != {"ui", "backend"}:
                raise ValueError("Invalid offline pair manifest.")
            directories = []
            for kind, version in zip(("ui", "backend"), NEW_PAIR):
                package = bundle / "release" / f"NPI-{kind}-v{version}.zip"
                directory = stage_typed_release(package, state.directory / "cache", spec[kind])
                directories.append(directory)
            candidate = tuple_from_directories(*directories, state.data["schemaId"],
                                               state.directory / "deployments")
            if (candidate["ui"], candidate["backend"]) != NEW_PAIR:
                raise ValueError("Offline packages have unexpected identities.")
            supervisor._verify_deployment(candidate)
        backup = backup_runtime(runtime, state.directory / "backups")
        state_backup = state.directory / ("manual-state-" + uuid.uuid4().hex + ".json")
        with state_backup.open("xb") as stream:
            stream.write(state.path.read_bytes())
        protect_path(state_backup)
        if not rollback:
            with record_path.open("x", encoding="utf-8") as stream:
                json.dump({"old": active, "candidate": candidate, "backup": backup,
                           "stateBackup": str(state_backup)}, stream)
            protect_path(record_path)
        # Keep audit/jobs intact; never restore a saved database or old journal.
        state.data["previous"] = active
        state.data["active"] = candidate
        state.save()
        if rollback:
            record_path.unlink()
        print("Pair code rollback complete." if rollback else "Pair upgrade prepared successfully.")
        print("UI:", candidate["ui"], "Backend:", candidate["backend"])
        print("Verified runtime backup:", backup["archive"])
        print("Private secret backup:", backup["secret"])
        if "security" in backup:
            print("Private security database backup:", backup["security"])
        print("Private supervisor state backup:", state_backup)
        print("Start existing start_host.bat; verify login/version and existing data.")
        return candidate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-root", required=True, type=Path)
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(args.host_root.resolve()))
    upgrade(args.host_root, Path(__file__).resolve().parent, args.rollback)


if __name__ == "__main__":
    main()
