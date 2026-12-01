"""Install or roll back the 1.1.2 web pair-update baseline."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import upgrade_host_pair


upgrade_host_pair.OLD_PAIR = ("1.1.1", "1.1.1")
upgrade_host_pair.NEW_PAIR = ("1.1.2", "1.1.2")
upgrade_host_pair.RECORD_NAME = "manual-web-pair-111.json"

if __name__ == "__main__":
    upgrade_host_pair.main()