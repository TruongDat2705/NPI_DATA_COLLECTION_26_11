"""Option A JSON metadata store for request and process group extensions."""

import json
import os
from pathlib import Path
import re
import threading
import uuid

from src.database import get_application_root

_VALID_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,95}$")
_METADATA_LOCK = threading.RLock()


def _validate_identifier(identifier, kind="identifier"):
    value = str(identifier or "").strip()
    if not _VALID_ID_RE.fullmatch(value):
        raise ValueError(f"Invalid {kind}: {identifier!r}")
    return value


def get_request_metadata_root(database_path=None):
    """Resolve the request metadata directory, keeping production under storage/."""
    configured = os.getenv("NPI_REQUEST_METADATA_ROOT", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    if database_path:
        db = Path(database_path).expanduser().resolve()
        if db.parent.name.lower() == "data":
            return (db.parent.parent / "storage" / "request_metadata").resolve()
        return (db.parent / "request_metadata").resolve()
    return (get_application_root() / "storage" / "request_metadata").resolve()


def _resolve_metadata_path(bucket, identifier, database_path=None):
    safe_id = _validate_identifier(identifier, kind=bucket)
    root = get_request_metadata_root(database_path=database_path)
    bucket_dir = (root / bucket).resolve()
    target = (bucket_dir / f"{safe_id}.json").resolve()
    if not target.is_relative_to(root):
        raise ValueError("Metadata path escapes root directory.")
    return target


def _write_json_atomic(target, payload):
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f"{target.stem}.{uuid.uuid4().hex}.tmp"
    try:
        tmp_path.write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        os.replace(tmp_path, target)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _read_json_safe(target):
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _clean_extra_fields(extra_fields):
    if not isinstance(extra_fields, dict):
        return {}
    cleaned = {}
    for key, val in extra_fields.items():
        k = str(key or "").strip()
        if not k:
            continue
        if isinstance(val, str):
            v = val.strip()
            if v:
                cleaned[k] = v
        elif val is not None:
            cleaned[k] = val
    return cleaned


def _clean_process_profiles(process_profiles):
    if not isinstance(process_profiles, dict):
        return {}
    cleaned = {}
    for key, val in process_profiles.items():
        k = str(key or "").strip()
        v = str(val or "").strip().upper()
        if k and v:
            cleaned[k] = v
    return cleaned


def save_group_metadata(
    group_id,
    laserscribe="",
    extra_fields=None,
    process_profiles=None,
    database_path=None,
):
    """Persist group-level optional metadata atomically when non-empty."""
    target = _resolve_metadata_path("groups", group_id, database_path=database_path)
    clean_laserscribe = str(laserscribe or "").strip()
    clean_extra = _clean_extra_fields(extra_fields)
    clean_profiles = _clean_process_profiles(process_profiles)

    with _METADATA_LOCK:
        if not clean_laserscribe and not clean_extra and not clean_profiles:
            if target.exists():
                target.unlink(missing_ok=True)
            return None
        payload = {
            "laserscribe": clean_laserscribe,
            "extraFields": clean_extra,
            "processProfiles": clean_profiles,
        }
        _write_json_atomic(target, payload)
        return target


def load_group_metadata(group_id, database_path=None):
    """Load group-level optional metadata, returning empty defaults if absent."""
    target = _resolve_metadata_path("groups", group_id, database_path=database_path)
    with _METADATA_LOCK:
        data = _read_json_safe(target)
    if not data:
        return {"laserscribe": "", "extraFields": {}, "processProfiles": {}}
    return {
        "laserscribe": str(data.get("laserscribe") or "").strip(),
        "extraFields": _clean_extra_fields(data.get("extraFields")),
        "processProfiles": _clean_process_profiles(data.get("processProfiles")),
    }


def save_request_metadata(
    request_id,
    laserscribe="",
    extra_fields=None,
    template_profile="",
    database_path=None,
):
    """Persist request-level optional metadata atomically when non-empty."""
    target = _resolve_metadata_path("requests", request_id, database_path=database_path)
    clean_laserscribe = str(laserscribe or "").strip()
    clean_extra = _clean_extra_fields(extra_fields)
    clean_profile = str(template_profile or "").strip().upper()

    with _METADATA_LOCK:
        if not clean_laserscribe and not clean_extra and not clean_profile:
            if target.exists():
                target.unlink(missing_ok=True)
            return None
        payload = {
            "laserscribe": clean_laserscribe,
            "extraFields": clean_extra,
            "templateProfile": clean_profile,
        }
        _write_json_atomic(target, payload)
        return target


def load_request_metadata(request_id, database_path=None):
    """Load request-level optional metadata, returning empty defaults if absent."""
    target = _resolve_metadata_path("requests", request_id, database_path=database_path)
    with _METADATA_LOCK:
        data = _read_json_safe(target)
    if not data:
        return {"laserscribe": "", "extraFields": {}, "templateProfile": ""}
    return {
        "laserscribe": str(data.get("laserscribe") or "").strip(),
        "extraFields": _clean_extra_fields(data.get("extraFields")),
        "templateProfile": str(data.get("templateProfile") or "").strip().upper(),
    }
