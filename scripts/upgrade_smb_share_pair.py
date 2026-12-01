"""Upgrade or roll back the reviewed SMB share UI/Backend pair."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import upgrade_host_pair


upgrade_host_pair.OLD_PAIR = ("1.0.3", "1.0.2")
upgrade_host_pair.NEW_PAIR = ("1.0.4", "1.0.3")
upgrade_host_pair.RECORD_NAME = "manual-smb-share-pair.json"

if __name__ == "__main__":
    upgrade_host_pair.main()