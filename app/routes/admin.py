from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint
from flask_login import current_user

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STATIC_DIRECTORY = PROJECT_ROOT / "static"

admin_blueprint = Blueprint("admin", __name__)

ALLOWED_ACCOUNT_ROLES = {"OWNER", "OPERATOR"}
ALLOWED_REQUEST_STATUSES = {
    "PENDING_REQUEST",
    "ASSIGNED",
    "PENDING_REVIEW",
    "APPROVED",
    "REJECTED",
    "CANCELLED",
}


def requirement_file_information(file_path, metadata=None):
    file_stat = file_path.stat()
    metadata = metadata if isinstance(metadata, dict) else {}
    return {
        "fileName": file_path.name,
        "systemFileName": file_path.name,
        "originalFileName": metadata.get("originalFileName") or file_path.name,
        "fileSize": file_stat.st_size,
        "lastModifiedUtc": datetime.fromtimestamp(file_stat.st_mtime, timezone.utc).isoformat(),
        "activatedAtUtc": metadata.get("activatedAtUtc"),
        "archivedAtUtc": metadata.get("archivedAtUtc"),
        "uploadedBy": metadata.get("uploadedBy"),
        "warningCount": metadata.get("warningCount", 0),
    }


def utc_now_text():
    return datetime.now(timezone.utc).isoformat()


def current_admin_name():
    return (
        getattr(current_user, "display_name", None)
        or getattr(current_user, "username", None)
        or "Administrator"
    )


from app.routes import admin_libraries, admin_requests, admin_templates, admin_users
