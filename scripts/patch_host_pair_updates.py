"""Apply or undo the reviewed paired-update host tooling patch."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import patch_host_smb


patch_host_smb.FILES = ("scripts/host_supervisor.py", "src/web_update_engine.py")
patch_host_smb.MARKER = ".npi-pair-tooling-patch.json"
patch_host_smb.BACKUP_PREFIX = "web-pair"

if __name__ == "__main__":
    patch_host_smb.main()