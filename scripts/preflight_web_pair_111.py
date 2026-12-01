"""Verify the existing host before applying the 1.1.1 manager integration."""

import argparse
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-root", required=True, type=Path)
    args = parser.parse_args()
    root = args.host_root.resolve()
    sys.path.insert(0, str(root))
    from scripts.host_supervisor import Supervisor, host_lock
    from scripts.release_app import local_path
    from src.release_packages import check_host_pair

    root = local_path(root)
    runtime = root / "runtime"
    with host_lock(runtime):
        supervisor = Supervisor(runtime)
        active = supervisor.data["active"]
        if (active["ui"], active["backend"]) != ("1.1.1", "1.1.1"):
            raise ValueError("Host active pair changed during preflight.")
        check_host_pair(active["uiDirectory"], active["backendDirectory"], supervisor.data["schemaId"])
        supervisor._verify_deployment(active)
        supervisor._port_available()
    print("Existing host baseline, deployment, schema, dependencies, lock and port verified.")


if __name__ == "__main__":
    main()