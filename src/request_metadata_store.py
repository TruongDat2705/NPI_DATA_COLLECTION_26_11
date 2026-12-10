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


def _clean_field_labels(field_labels):
    if not isinstance(field_labels, dict):
        return {}
    cleaned = {}
    for key, val in field_labels.items():
        k = str(key or "").strip()
        v = str(val or "").strip()
        if k and v:
            cleaned[k] = v[:80]
    return cleaned


def _clean_note_text(value):
    return str(value or "").strip()[:1000]


def save_group_metadata(
    group_id,
    laserscribe="",
    extra_fields=None,
    process_profiles=None,
    field_labels=None,
    operator_note="",
    database_path=None,
):
    """Persist group-level optional metadata atomically when non-empty."""
    target = _resolve_metadata_path("groups", group_id, database_path=database_path)
    clean_laserscribe = str(laserscribe or "").strip()
    clean_extra = _clean_extra_fields(extra_fields)
    clean_profiles = _clean_process_profiles(process_profiles)
    clean_labels = _clean_field_labels(field_labels)
    clean_op_note = _clean_note_text(operator_note)

    with _METADATA_LOCK:
        if (
            not clean_laserscribe
            and not clean_extra
            and not clean_profiles
            and not clean_labels
            and not clean_op_note
        ):
            if target.exists():
                target.unlink(missing_ok=True)
            return None
        payload = {
            "laserscribe": clean_laserscribe,
            "extraFields": clean_extra,
            "processProfiles": clean_profiles,
            "fieldLabels": clean_labels,
            "operatorNote": clean_op_note,
        }
        _write_json_atomic(target, payload)
        return target


def load_group_metadata(group_id, database_path=None):
    """Load group-level optional metadata, returning empty defaults if absent."""
    target = _resolve_metadata_path("groups", group_id, database_path=database_path)
    with _METADATA_LOCK:
        data = _read_json_safe(target)
    if not data:
        return {
            "laserscribe": "",
            "extraFields": {},
            "processProfiles": {},
            "fieldLabels": {},
            "operatorNote": "",
        }
    return {
        "laserscribe": str(data.get("laserscribe") or "").strip(),
        "extraFields": _clean_extra_fields(data.get("extraFields")),
        "processProfiles": _clean_process_profiles(data.get("processProfiles")),
        "fieldLabels": _clean_field_labels(data.get("fieldLabels")),
        "operatorNote": _clean_note_text(data.get("operatorNote")),
    }


def update_group_operator_note(group_id, operator_note, database_path=None):
    """Atomically update operatorNote on a request group while preserving other fields."""
    _resolve_metadata_path("groups", group_id, database_path=database_path)
    with _METADATA_LOCK:
        existing = load_group_metadata(group_id, database_path=database_path)
        return save_group_metadata(
            group_id,
            laserscribe=existing["laserscribe"],
            extra_fields=existing["extraFields"],
            process_profiles=existing["processProfiles"],
            field_labels=existing["fieldLabels"],
            operator_note=operator_note,
            database_path=database_path,
        )


def _clean_id_list(values, max_len=20, uppercase=False):
    if not isinstance(values, (list, tuple)):
        return []
    cleaned = []
    seen = set()
    for raw in values[:max_len]:
        val = str(raw or "").strip()
        if uppercase:
            val = val.upper()
        if not val or val in seen:
            continue
        seen.add(val)
        cleaned.append(val[:100])
    return cleaned


def _clean_int_id_list(values, max_len=50):
    if not isinstance(values, (list, tuple, set)):
        return []
    cleaned = []
    seen = set()
    for val in values:
        try:
            num = int(val)
        except (TypeError, ValueError):
            continue
        if num > 0 and num not in seen:
            seen.add(num)
            cleaned.append(num)
        if len(cleaned) >= max_len:
            break
    return cleaned


def _clean_submission_templates(raw):
    if not isinstance(raw, dict):
        return {}
    cleaned = {}
    for sid, entry in list(raw.items())[:50]:
        key = str(sid or "").strip()[:100]
        if not key or not isinstance(entry, dict):
            continue
        try:
            confidence = round(float(entry.get("confidence") or 0.0), 2)
        except (TypeError, ValueError):
            confidence = 0.0
        cleaned[key] = {
            "matched": bool(entry.get("matched")),
            "templateId": str(entry.get("templateId") or "").strip()[:100],
            "templateName": str(entry.get("templateName") or "").strip()[:160],
            "kind": str(entry.get("kind") or "").strip()[:32],
            "method": str(entry.get("method") or "unmatched").strip()[:32],
            "confidence": confidence,
        }
    return cleaned


def save_request_metadata(
    request_id,
    laserscribe="",
    extra_fields=None,
    template_profile="",
    template_ids=None,
    active_submission_ids=None,
    submission_templates=None,
    field_labels=None,
    process_note="",
    operator_note="",
    assigned_operator_user_ids=None,
    database_path=None,
    operator_notes=None,
):
    """Persist request-level optional metadata atomically when non-empty."""
    target = _resolve_metadata_path("requests", request_id, database_path=database_path)
    clean_laserscribe = str(laserscribe or "").strip()
    clean_extra = _clean_extra_fields(extra_fields)
    clean_profile = str(template_profile or "").strip().upper()
    clean_template_ids = _clean_id_list(template_ids, max_len=20)
    clean_active_subs = (
        _clean_id_list(active_submission_ids, max_len=50)
        if active_submission_ids is not None
        else None
    )
    clean_sub_templates = _clean_submission_templates(submission_templates)
    clean_labels = _clean_field_labels(field_labels)
    clean_proc_note = _clean_note_text(process_note)
    clean_op_note = _clean_note_text(operator_note)
    clean_op_ids = _clean_int_id_list(assigned_operator_user_ids, max_len=50)

    with _METADATA_LOCK:
        if (
            not clean_laserscribe
            and not clean_extra
            and not clean_profile
            and not clean_template_ids
            and clean_active_subs is None
            and not clean_sub_templates
            and not clean_labels
            and not clean_proc_note
            and not clean_op_note
            and not clean_op_ids
            and not operator_notes
        ):
            if target.exists():
                target.unlink(missing_ok=True)
            return None
        payload = {
            "laserscribe": clean_laserscribe,
            "extraFields": clean_extra,
            "templateProfile": clean_profile,
            "templateIds": clean_template_ids,
            "activeSubmissionIds": clean_active_subs,
            "submissionTemplates": clean_sub_templates,
            "fieldLabels": clean_labels,
            "processNote": clean_proc_note,
            "operatorNote": clean_op_note,
            "assignedOperatorUserIds": clean_op_ids,
            "operatorNotes": operator_notes or {},
        }
        _write_json_atomic(target, payload)
        return target


def load_request_metadata(request_id, database_path=None):
    """Load request-level optional metadata, returning empty defaults if absent."""
    target = _resolve_metadata_path("requests", request_id, database_path=database_path)
    with _METADATA_LOCK:
        data = _read_json_safe(target)
    if not data:
        return {
            "laserscribe": "",
            "extraFields": {},
            "templateProfile": "",
            "templateIds": [],
            "activeSubmissionIds": None,
            "submissionTemplates": {},
            "fieldLabels": {},
            "processNote": "",
            "operatorNote": "",
            "operatorNotes": {},
            "assignedOperatorUserIds": [],
        }
    raw_active = data.get("activeSubmissionIds")
    raw_operator_notes = data.get("operatorNotes")
    return {
        "laserscribe": str(data.get("laserscribe") or "").strip(),
        "extraFields": _clean_extra_fields(data.get("extraFields")),
        "templateProfile": str(data.get("templateProfile") or "").strip().upper(),
        "templateIds": _clean_id_list(data.get("templateIds"), max_len=20),
        "activeSubmissionIds": (
            _clean_id_list(raw_active, max_len=50)
            if isinstance(raw_active, list)
            else None
        ),
        "submissionTemplates": _clean_submission_templates(data.get("submissionTemplates")),
        "fieldLabels": _clean_field_labels(data.get("fieldLabels")),
        "processNote": _clean_note_text(data.get("processNote")),
        "operatorNote": _clean_note_text(data.get("operatorNote")),
        "operatorNotes": raw_operator_notes if isinstance(raw_operator_notes, dict) else {},
        "assignedOperatorUserIds": _clean_int_id_list(
            data.get("assignedOperatorUserIds"), max_len=50
        ),
    }


def _resave_request_metadata(request_id, database_path=None, **overrides):
    _resolve_metadata_path("requests", request_id, database_path=database_path)
    with _METADATA_LOCK:
        existing = load_request_metadata(request_id, database_path=database_path)
        return save_request_metadata(
            request_id,
            laserscribe=overrides.get("laserscribe", existing["laserscribe"]),
            extra_fields=overrides.get("extra_fields", existing["extraFields"]),
            template_profile=overrides.get("template_profile", existing["templateProfile"]),
            template_ids=overrides.get("template_ids", existing["templateIds"]),
            active_submission_ids=overrides.get("active_submission_ids", existing["activeSubmissionIds"]),
            submission_templates=overrides.get("submission_templates", existing["submissionTemplates"]),
            field_labels=overrides.get("field_labels", existing["fieldLabels"]),
            process_note=overrides.get("process_note", existing["processNote"]),
            operator_note=overrides.get("operator_note", existing["operatorNote"]),
            operator_notes=overrides.get("operator_notes", existing["operatorNotes"]),
            assigned_operator_user_ids=overrides.get(
                "assigned_operator_user_ids", existing["assignedOperatorUserIds"]
            ),
            database_path=database_path,
        )


def update_request_active_submissions(request_id, active_submission_ids, database_path=None):
    """Atomically update activeSubmissionIds on a request without dropping template metadata."""
    clean_active = _clean_id_list(active_submission_ids, max_len=50)
    return _resave_request_metadata(
        request_id,
        database_path=database_path,
        active_submission_ids=clean_active,
    )


def update_request_templates(
    request_id,
    template_ids,
    template_profile="",
    database_path=None,
):
    """Atomically update selected templateIds / templateProfile on an existing request."""
    clean_ids = _clean_id_list(template_ids, max_len=20)
    clean_profile = str(template_profile or "").strip().upper()
    return _resave_request_metadata(
        request_id,
        database_path=database_path,
        template_profile=clean_profile,
        template_ids=clean_ids,
    )


def update_submission_template_matches(
    request_id,
    updates=None,
    remove_ids=None,
    database_path=None,
):
    """Atomically add/update or remove per-submission template identification metadata."""
    _resolve_metadata_path("requests", request_id, database_path=database_path)
    with _METADATA_LOCK:
        existing = load_request_metadata(request_id, database_path=database_path)
        merged = dict(existing.get("submissionTemplates") or {})
        for sid in (remove_ids or []):
            merged.pop(str(sid or "").strip(), None)
        if isinstance(updates, dict):
            cleaned_updates = _clean_submission_templates(updates)
            merged.update(cleaned_updates)
        return _resave_request_metadata(
            request_id,
            database_path=database_path,
            submission_templates=merged,
        )


def update_request_process_note(request_id, process_note, database_path=None):
    """Atomically update processNote on a process request."""
    return _resave_request_metadata(
        request_id,
        database_path=database_path,
        process_note=process_note,
    )


def update_request_operator_note(request_id, operator_note, database_path=None):
    """Atomically update operatorNote on a process request."""
    return _resave_request_metadata(
        request_id,
        database_path=database_path,
        operator_note=operator_note,
    )


def save_process_operator_note(request_id, user_id, note, expected_updated_at, database_path):
    with _METADATA_LOCK:
        metadata = load_request_metadata(request_id, database_path=database_path)
        notes = metadata["operatorNotes"]
        key = str(user_id)
        existing = notes.get(key, {})
        if existing.get("text") == note["text"]:
            return notes
        if existing.get("updatedAt") != expected_updated_at:
            return None
        notes[key] = note
        _resave_request_metadata(request_id, database_path=database_path, operator_notes=notes)
        return notes


def update_request_assigned_operators(request_id, operator_ids, database_path=None):
    """Atomically update assignedOperatorUserIds on a process request."""
    clean_ids = _clean_int_id_list(operator_ids, max_len=50)
    return _resave_request_metadata(
        request_id,
        database_path=database_path,
        assigned_operator_user_ids=clean_ids,
    )
