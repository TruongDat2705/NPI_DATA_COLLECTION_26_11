"""Install or roll back the initial web pair-update UI/Backend baseline."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import upgrade_host_pair


upgrade_host_pair.OLD_PAIR = ("1.0.4", "1.0.3")
upgrade_host_pair.NEW_PAIR = ("1.0.5", "1.0.4")
upgrade_host_pair.RECORD_NAME = "manual-web-pair-baseline.json"

if __name__ == "__main__":
    upgrade_host_pair.main()