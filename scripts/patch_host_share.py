"""Apply or undo the reviewed SMB share supervisor patch."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import patch_host_smb


patch_host_smb.FILES = ("scripts/host_supervisor.py",)
patch_host_smb.MARKER = ".npi-share-tooling-patch.json"
patch_host_smb.BACKUP_PREFIX = "smb-share"

if __name__ == "__main__":
    patch_host_smb.main()