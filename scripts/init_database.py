from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.account_deletion import ensure_account_deletion_schema
from src.activity import ensure_activity_schema
from src.database import DATABASE_PATH, ensure_core_schema
from src.session_management import ensure_session_management_schema


def initialize_database(database_path=None):
    target_path = (
        DATABASE_PATH
        if database_path is None
        else Path(database_path)
    )
    ensure_core_schema(target_path)
    ensure_account_deletion_schema(target_path)
    ensure_activity_schema(target_path)
    ensure_session_management_schema(target_path)
    print(
        "Database initialized successfully."
    )


if __name__ == "__main__":
    initialize_database()
