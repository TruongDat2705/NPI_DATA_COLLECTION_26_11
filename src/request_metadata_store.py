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


def _clean_submission_comments(raw):
    if not isinstance(raw, dict):
        return {}
    cleaned = {}
    for sid, entries in list(raw.items())[:50]:
        key = str(sid or "").strip()[:100]
        if not key or not isinstance(entries, list):
            continue
        item_list = []
        for entry in entries[-50:]:
            if not isinstance(entry, dict):
                continue
            text = _clean_note_text(entry.get("text"))
            if not text:
                continue
            item_list.append({
                "commentId": str(entry.get("commentId") or "").strip()[:64],
                "authorUserId": entry.get("authorUserId"),
                "author": str(entry.get("author") or "").strip()[:120],
                "text": text,
                "createdAt": str(entry.get("createdAt") or "").strip()[:64],
            })
        if item_list:
            cleaned[key] = item_list
    return cleaned


def normalize_operator_notes(raw_operator_notes):
    """Normalize legacy dict or list operatorNotes into an ordered list with noteId."""
    entries = []
    if isinstance(raw_operator_notes, list):
        iterable = ((str(idx), item) for idx, item in enumerate(raw_operator_notes[:100]))
    elif isinstance(raw_operator_notes, dict):
        iterable = list(raw_operator_notes.items())[:100]
    else:
        return []
    for key, val in iterable:
        if not isinstance(val, dict):
            continue
        text = _clean_note_text(val.get("text"))
        if not text:
            continue
        updated_at = str(val.get("updatedAt") or "").strip()[:64]
        created_at = str(val.get("createdAt") or updated_at).strip()[:64]
        note_id = str(val.get("noteId") or "").strip()[:64] or f"legacy-{key}"
        entries.append({
            "noteId": note_id,
            "authorUserId": val.get("authorUserId"),
            "author": str(val.get("author") or "").strip()[:120],
            "text": text,
            "createdAt": created_at,
            "updatedAt": updated_at,
        })
    return entries


def extract_commented_removed_submissions(rows, submission_comments=None):
    """Filter REMOVED, previously submitted rows to those carrying Owner comments."""
    comments_map = submission_comments if isinstance(submission_comments, dict) else {}
    if not comments_map:
        return []
    result = []
    for raw_row in rows:
        row = dict(raw_row)
        if row.get("status") != "REMOVED" or not row.get("submitted_at"):
            continue
        thread = comments_map.get(row.get("submission_id"))
        if isinstance(thread, list) and thread:
            row["comments"] = list(thread)
            result.append(row)
    return result


def normalize_process_notes(
    raw_process_notes,
    legacy_process_note="",
    fallback_author="",
    fallback_created_at="",
):
    """Normalize stored processNotes list or legacy processNote string into ordered entries."""
    entries = []
    if isinstance(raw_process_notes, list):
        for idx, val in enumerate(raw_process_notes[:100]):
            if not isinstance(val, dict):
                continue
            text = _clean_note_text(val.get("text"))
            if not text:
                continue
            updated_at = str(val.get("updatedAt") or "").strip()[:64]
            created_at = str(val.get("createdAt") or updated_at).strip()[:64]
            note_id = str(val.get("noteId") or "").strip()[:64] or f"legacy-pnote-{idx}"
            entries.append({
                "noteId": note_id,
                "authorUserId": val.get("authorUserId"),
                "author": str(val.get("author") or "").strip()[:120],
                "text": text,
                "createdAt": created_at,
                "updatedAt": updated_at,
            })
    if not entries:
        clean_legacy = _clean_note_text(legacy_process_note)
        if clean_legacy:
            ts = str(fallback_created_at or "").strip()[:64]
            entries.append({
                "noteId": "legacy-process-note",
                "authorUserId": None,
                "author": str(fallback_author or "").strip()[:120],
                "text": clean_legacy,
                "createdAt": ts,
                "updatedAt": ts,
            })
    return entries


def save_request_metadata(
    request_id,
    laserscribe="",
    extra_fields=None,
    template_profile="",
    template_ids=None,
    active_submission_ids=None,
    submission_templates=None,
    submission_comments=None,
    field_labels=None,
    process_note="",
    operator_note="",
    assigned_operator_user_ids=None,
    database_path=None,
    operator_notes=None,
    process_notes=None,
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
    clean_sub_comments = _clean_submission_comments(submission_comments)
    clean_labels = _clean_field_labels(field_labels)
    clean_proc_note = _clean_note_text(process_note)
    clean_proc_notes = (
        normalize_process_notes(process_notes)
        if isinstance(process_notes, list)
        else []
    )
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
            and not clean_sub_comments
            and not clean_labels
            and not clean_proc_note
            and not clean_proc_notes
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
            "submissionComments": clean_sub_comments,
            "fieldLabels": clean_labels,
            "processNote": clean_proc_note,
            "processNotes": clean_proc_notes,
            "operatorNote": clean_op_note,
            "assignedOperatorUserIds": clean_op_ids,
            "operatorNotes": operator_notes if isinstance(operator_notes, (dict, list)) else {},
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
            "submissionComments": {},
            "fieldLabels": {},
            "processNote": "",
            "processNotes": [],
            "operatorNote": "",
            "operatorNotes": {},
            "assignedOperatorUserIds": [],
        }
    raw_active = data.get("activeSubmissionIds")
    raw_operator_notes = data.get("operatorNotes")
    raw_process_notes = data.get("processNotes")
    clean_legacy_proc_note = _clean_note_text(data.get("processNote"))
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
        "submissionComments": _clean_submission_comments(data.get("submissionComments")),
        "fieldLabels": _clean_field_labels(data.get("fieldLabels")),
        "processNote": clean_legacy_proc_note,
        "processNotes": (
            normalize_process_notes(raw_process_notes)
            if isinstance(raw_process_notes, list)
            else []
        ),
        "operatorNote": _clean_note_text(data.get("operatorNote")),
        "operatorNotes": raw_operator_notes if isinstance(raw_operator_notes, (dict, list)) else {},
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
            submission_comments=overrides.get("submission_comments", existing["submissionComments"]),
            field_labels=overrides.get("field_labels", existing["fieldLabels"]),
            process_note=overrides.get("process_note", existing["processNote"]),
            process_notes=overrides.get("process_notes", existing["processNotes"]),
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


def add_request_process_note(
    request_id,
    author_user_id,
    author_name,
    text,
    now,
    database_path=None,
    legacy_author="",
    legacy_created_at="",
):
    """Atomically append a new Owner Process Note below any existing process notes."""
    clean_text = _clean_note_text(text)
    if not clean_text:
        raise ValueError("Process note cannot be empty.")
    ts = str(now or "").strip()[:64]
    new_entry = {
        "noteId": f"PNOTE-{uuid.uuid4().hex[:10].upper()}",
        "authorUserId": author_user_id,
        "author": str(author_name or "").strip()[:120],
        "text": clean_text,
        "createdAt": ts,
        "updatedAt": ts,
    }
    _resolve_metadata_path("requests", request_id, database_path=database_path)
    with _METADATA_LOCK:
        existing = load_request_metadata(request_id, database_path=database_path)
        notes = normalize_process_notes(
            existing.get("processNotes"),
            legacy_process_note=existing.get("processNote") or "",
            fallback_author=legacy_author,
            fallback_created_at=legacy_created_at,
        )
        notes.append(new_entry)
        _resave_request_metadata(
            request_id,
            database_path=database_path,
            process_note=notes[0]["text"],
            process_notes=notes,
        )
        return notes


def update_request_process_note(
    request_id,
    process_note,
    database_path=None,
    *,
    note_id=None,
    author_user_id=None,
    author_name="",
    now="",
    legacy_author="",
    legacy_created_at="",
):
    """Atomically update or remove a specific Owner Process Note (or legacy primary note)."""
    clean_text = _clean_note_text(process_note)
    clean_note_id = str(note_id or "").strip()
    clean_author = str(author_name or "").strip()[:120]
    clean_now = str(now or "").strip()[:64]
    _resolve_metadata_path("requests", request_id, database_path=database_path)
    with _METADATA_LOCK:
        existing = load_request_metadata(request_id, database_path=database_path)
        notes = normalize_process_notes(
            existing.get("processNotes"),
            legacy_process_note=existing.get("processNote") or "",
            fallback_author=legacy_author,
            fallback_created_at=legacy_created_at,
        )
        if clean_note_id:
            target_idx = next(
                (idx for idx, item in enumerate(notes) if item.get("noteId") == clean_note_id),
                None,
            )
            if target_idx is None:
                return "NOT_FOUND"
            if not clean_text:
                notes.pop(target_idx)
            else:
                target = notes[target_idx]
                if target.get("text") != clean_text:
                    target["text"] = clean_text
                    if clean_author:
                        target["author"] = clean_author
                    if author_user_id is not None and target.get("authorUserId") is None:
                        target["authorUserId"] = author_user_id
                    if clean_now:
                        if not target.get("createdAt"):
                            target["createdAt"] = clean_now
                        target["updatedAt"] = clean_now
        else:
            if not clean_text:
                notes = []
            elif notes:
                target = notes[0]
                if target.get("text") != clean_text:
                    target["text"] = clean_text
                    if clean_author:
                        target["author"] = clean_author
                    if clean_now:
                        if not target.get("createdAt"):
                            target["createdAt"] = clean_now
                        target["updatedAt"] = clean_now
            else:
                notes = [{
                    "noteId": f"PNOTE-{uuid.uuid4().hex[:10].upper()}",
                    "authorUserId": author_user_id,
                    "author": clean_author,
                    "text": clean_text,
                    "createdAt": clean_now,
                    "updatedAt": clean_now,
                }]
        _resave_request_metadata(
            request_id,
            database_path=database_path,
            process_note=(notes[0]["text"] if notes else ""),
            process_notes=notes,
        )
        return notes


def update_request_operator_note(request_id, operator_note, database_path=None):
    """Atomically update operatorNote on a process request."""
    return _resave_request_metadata(
        request_id,
        database_path=database_path,
        operator_note=operator_note,
    )


def add_submission_comment(
    request_id,
    submission_id,
    author_user_id,
    author_name,
    text,
    created_at,
    database_path=None,
):
    """Atomically append an Owner comment for a submitted file."""
    sid = str(submission_id or "").strip()[:100]
    clean_text = _clean_note_text(text)
    if not sid or not clean_text:
        raise ValueError("Invalid submission comment.")
    entry = {
        "commentId": f"CMT-{uuid.uuid4().hex[:10].upper()}",
        "authorUserId": author_user_id,
        "author": str(author_name or "").strip()[:120],
        "text": clean_text,
        "createdAt": str(created_at or "").strip()[:64],
    }
    _resolve_metadata_path("requests", request_id, database_path=database_path)
    with _METADATA_LOCK:
        existing = load_request_metadata(request_id, database_path=database_path)
        comments_map = dict(existing.get("submissionComments") or {})
        thread = list(comments_map.get(sid) or [])
        thread.append(entry)
        comments_map[sid] = thread[-50:]
        _resave_request_metadata(
            request_id,
            database_path=database_path,
            submission_comments=comments_map,
        )
        return list(comments_map[sid])


def add_process_operator_note(request_id, user_id, author_name, text, now, database_path=None):
    """Atomically append a new Operator note below any existing notes on a process."""
    clean_text = _clean_note_text(text)
    if not clean_text:
        raise ValueError("Operator note cannot be empty.")
    new_entry = {
        "noteId": f"NOTE-{uuid.uuid4().hex[:10].upper()}",
        "authorUserId": user_id,
        "author": str(author_name or "").strip()[:120],
        "text": clean_text,
        "createdAt": str(now or "").strip()[:64],
        "updatedAt": str(now or "").strip()[:64],
    }
    _resolve_metadata_path("requests", request_id, database_path=database_path)
    with _METADATA_LOCK:
        metadata = load_request_metadata(request_id, database_path=database_path)
        notes = normalize_operator_notes(metadata.get("operatorNotes"))
        notes.append(new_entry)
        _resave_request_metadata(request_id, database_path=database_path, operator_notes=notes)
        return notes


def save_process_operator_note(
    request_id,
    user_id,
    note,
    expected_updated_at,
    database_path,
    note_id=None,
):
    with _METADATA_LOCK:
        metadata = load_request_metadata(request_id, database_path=database_path)
        notes = normalize_operator_notes(metadata.get("operatorNotes"))
        clean_note_id = str(note_id or "").strip()
        if clean_note_id:
            target = next((item for item in notes if item.get("noteId") == clean_note_id), None)
            if target is None:
                return "NOT_FOUND"
            if str(target.get("authorUserId")) != str(user_id):
                return "FORBIDDEN"
            if target.get("updatedAt") != expected_updated_at:
                return None
            if target.get("text") != note["text"]:
                target["text"] = note["text"]
                target["author"] = note["author"]
                target["updatedAt"] = note["updatedAt"]
                _resave_request_metadata(request_id, database_path=database_path, operator_notes=notes)
            return notes

        own_matches = [item for item in notes if str(item.get("authorUserId")) == str(user_id)]
        target = own_matches[-1] if own_matches else None
        if target is not None:
            if target.get("text") == note["text"]:
                return notes
            if target.get("updatedAt") != expected_updated_at:
                return None
            target["text"] = note["text"]
            target["author"] = note["author"]
            target["updatedAt"] = note["updatedAt"]
        else:
            if expected_updated_at is not None:
                return None
            notes.append({
                "noteId": f"NOTE-{uuid.uuid4().hex[:10].upper()}",
                "authorUserId": user_id,
                "author": note["author"],
                "text": note["text"],
                "createdAt": note["updatedAt"],
                "updatedAt": note["updatedAt"],
            })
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
