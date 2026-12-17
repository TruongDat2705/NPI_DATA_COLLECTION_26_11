from datetime import datetime
import math
import re
import sqlite3
from urllib.parse import quote
from flask import current_app, jsonify, request
from flask_login import current_user
import json
import uuid
from app.decorators import require_role
from src.chipping_form_parser import get_fixed_template_profile
from src.process_group_engine import (
    load_process_groups,
    resolve_group_for_process,
    resolve_rules_for_processes,
)
from src.process_template_engine import load_template_metadata
from src.request_metadata_store import (
    add_process_operator_note,
    add_request_process_note,
    load_group_metadata,
    load_request_metadata,
    normalize_operator_notes,
    normalize_process_notes,
    save_group_metadata,
    save_process_operator_note,
    save_request_metadata,
    update_request_assigned_operators,
    update_request_process_note,
    update_request_templates,
)
from app.routes.submissions import load_previous_commented_submissions
from src.activity import (
    notify_request_participants,
    notify_user,
    operator_assigned_to_group,
    operator_assigned_to_request,
    record_audit,
    utc_now_text,
)
from app.routes.requests import (
    current_user_display_name,
    database,
    forbidden_other_owner_response,
    owner_can_access,
    request_blueprint,
    request_engine,
)

OPEN_REQUEST_STATUSES = {
    "PENDING_REQUEST",
    "ASSIGNED",
    "PENDING_REVIEW",
    "REJECTED",
}


def _validate_optional_due_date(value):
    """Validate optional YYYY-MM-DD date text, returning empty string when blank."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("Due Date must be a string")
    due_date = value.strip()
    if not due_date:
        return ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due_date):
        raise ValueError("Invalid date format")
    datetime.strptime(due_date, "%Y-%m-%d")
    return due_date


def _compute_group_due_date(rows):
    """Return earliest open process due date, falling back to earliest overall due date."""
    open_dates = []
    all_dates = []
    for row in rows:
        due = str(row["due_date"] or "").strip() if isinstance(row, dict) or hasattr(row, "keys") else ""
        status = str(row["status"] or "").strip().upper()
        if not due:
            continue
        all_dates.append(due)
        if status in OPEN_REQUEST_STATUSES:
            open_dates.append(due)
    if open_dates:
        return min(open_dates)
    return min(all_dates) if all_dates else ""


_PRIORITY_RANK = {"High": 0, "Medium": 1, "Low": 2}


def _compute_group_priority(rows):
    """Return highest urgency priority across open processes, or all processes as fallback."""
    open_prios = []
    all_prios = []
    for row in rows:
        prio = str(row["priority"] or "").strip().title()
        status = str(row["status"] or "").strip().upper()
        if prio not in _PRIORITY_RANK:
            continue
        all_prios.append(prio)
        if status in OPEN_REQUEST_STATUSES:
            open_prios.append(prio)
    candidates = open_prios or all_prios
    if not candidates:
        return "Medium"
    return min(candidates, key=lambda p: _PRIORITY_RANK[p])


def _sync_group_priority(connection, group_id):
    """Recompute and persist request_groups.priority from its child process rows."""
    rows = connection.execute(
        "SELECT status, priority FROM requests WHERE request_group_id = ?",
        (group_id,),
    ).fetchall()
    priority = _compute_group_priority(rows)
    connection.execute(
        "UPDATE request_groups SET priority = ? WHERE group_id = ?",
        (priority, group_id),
    )
    return priority


def _sync_group_operators(connection, group_id, db_path=None, override_operators=None):
    """Recompute union of child process assigned operators on request_group_operators."""
    rows = connection.execute(
        """
        SELECT request_id, assigned_operator_user_id, assigned_operator_name
        FROM requests
        WHERE request_group_id = ?
        ORDER BY request_id
        """,
        (group_id,),
    ).fetchall()
    overrides = override_operators or {}
    union_ids = []
    seen = set()
    for row in rows:
        req_id = row["request_id"]
        if req_id in overrides:
            ids = list(overrides[req_id])
        else:
            meta = (
                load_request_metadata(req_id, database_path=db_path)
                if db_path is not None
                else {"assignedOperatorUserIds": []}
            )
            ids = meta.get("assignedOperatorUserIds") or []
        if not ids and row["assigned_operator_user_id"]:
            ids = [int(row["assigned_operator_user_id"])]
        for op_id in ids:
            if op_id not in seen:
                seen.add(op_id)
                union_ids.append(op_id)
    connection.execute("DELETE FROM request_group_operators WHERE group_id = ?", (group_id,))
    if not union_ids:
        return []
    op_rows = connection.execute(
        """
        SELECT user_id, COALESCE(NULLIF(TRIM(display_name), ''), username) AS name
        FROM users
        WHERE user_id IN (SELECT CAST(value AS INTEGER) FROM json_each(?))
        ORDER BY user_id
        """,
        (json.dumps(union_ids),),
    ).fetchall()
    names_by_id = {int(r["user_id"]): r["name"] for r in op_rows}
    ordered = [(oid, names_by_id[oid]) for oid in union_ids if oid in names_by_id]
    for oid, oname in ordered:
        connection.execute(
            """
            INSERT OR IGNORE INTO request_group_operators
                (group_id, operator_user_id, operator_name)
            VALUES (?, ?, ?)
            """,
            (group_id, oid, oname),
        )
    if ordered:
        connection.execute(
            """
            UPDATE request_groups
            SET assigned_operator_user_id = ?, assigned_operator_name = ?
            WHERE group_id = ?
            """,
            (ordered[0][0], ", ".join(name for _, name in ordered), group_id),
        )
    return ordered


def _sync_group_due_date(connection, group_id):
    """Recompute and persist request_groups.due_date from its child process rows."""
    rows = connection.execute(
        "SELECT status, due_date FROM requests WHERE request_group_id = ?",
        (group_id,),
    ).fetchall()
    due_date = _compute_group_due_date(rows)
    connection.execute(
        "UPDATE request_groups SET due_date = ? WHERE group_id = ?",
        (due_date, group_id),
    )
    return due_date


def _build_selected_templates(
    product_code,
    process_code,
    request_id,
    template_ids=None,
    fallback_profile="",
):
    """Build ordered descriptor dicts for all selected templates on a process."""
    ids = list(template_ids or [])
    if not ids and fallback_profile:
        ids = [fallback_profile]
    if not ids or not product_code or not process_code:
        return []
    enc_prod = quote(str(product_code), safe="")
    enc_proc = quote(str(process_code), safe="")
    enc_req = quote(str(request_id or ""), safe="")
    req_suffix = f"requestId={enc_req}&" if enc_req else ""
    descriptors = []
    seen = set()
    for raw_id in ids:
        tpl_id = str(raw_id or "").strip()
        if not tpl_id or tpl_id in seen:
            continue
        seen.add(tpl_id)
        fixed = get_fixed_template_profile(tpl_id.upper())
        if fixed is not None:
            enc_prof = quote(fixed["code"], safe="")
            descriptors.append({
                "id": fixed["code"],
                "label": fixed["label"],
                "kind": "fixed",
                "downloadUrl": f"/api/process-templates/{enc_prod}/{enc_proc}/download?{req_suffix}templateProfile={enc_prof}",
                "previewUrl": f"/api/process-templates/{enc_prod}/{enc_proc}/preview?{req_suffix}templateProfile={enc_prof}",
            })
            continue
        try:
            meta = load_template_metadata(product_code, process_code, template_id=tpl_id)
        except ValueError:
            meta = None
        if meta is not None:
            enc_tid = quote(tpl_id, safe="")
            descriptors.append({
                "id": tpl_id,
                "label": meta.get("templateName") or meta.get("fileName") or tpl_id,
                "fileName": meta.get("fileName") or "",
                "kind": "uploaded",
                "downloadUrl": f"/api/process-templates/{enc_prod}/{enc_proc}/download?{req_suffix}templateId={enc_tid}",
                "previewUrl": f"/api/process-templates/{enc_prod}/{enc_proc}/preview?{req_suffix}templateId={enc_tid}",
            })
    return descriptors


def _load_process_submissions(
    connection,
    request_id,
    active_ids=None,
    submission_templates=None,
    submission_comments=None,
):
    """Fetch active submissions for a process (respecting activeSubmissionIds and Owner gate)."""
    rows = [
        dict(row)
        for row in connection.execute(
            """
            SELECT submission_id, status, version, original_name,
                   uploaded_by, uploaded_at
            FROM submissions
            WHERE request_id=? AND status != 'REMOVED'
            ORDER BY version DESC
            """,
            (request_id,),
        ).fetchall()
    ]
    if active_ids is not None:
        id_set = set(active_ids)
        filtered = [row for row in rows if row["submission_id"] in id_set]
        if filtered:
            rows = filtered
        elif not active_ids:
            rows = []
        else:
            rows = rows[:1]
    else:
        rows = rows[:1]
    if getattr(current_user, "approved_role", None) == "OWNER":
        rows = [row for row in rows if row["status"] == "SUBMITTED"]
    matches = submission_templates if isinstance(submission_templates, dict) else {}
    comments_map = submission_comments if isinstance(submission_comments, dict) else {}
    for row in rows:
        match_info = matches.get(row["submission_id"])
        row["matched_template"] = dict(match_info) if isinstance(match_info, dict) else None
        row["comments"] = list(comments_map.get(row["submission_id"]) or [])
    return rows


_LIST_GROUPS_SQL = """
    SELECT g.*,
           COUNT(p.id) AS process_count,
           SUM(CASE WHEN r.status = 'PENDING_REVIEW' THEN 1 ELSE 0 END)
               AS pending_review_process_count,
           GROUP_CONCAT(DISTINCT r.status) AS process_statuses,
           (
               SELECT GROUP_CONCAT(operator_name, ', ')
               FROM request_group_operators AS assigned_operator
               WHERE assigned_operator.group_id = g.group_id
           ) AS assigned_operators,
           SUM(CASE WHEN EXISTS (
               SELECT 1 FROM submissions s
               WHERE s.request_id = p.request_id
           ) THEN 1 ELSE 0 END) AS uploaded_process_count
    FROM request_groups AS g
    LEFT JOIN request_group_processes AS p
      ON p.group_id = g.group_id
    LEFT JOIN requests AS r
      ON r.request_id = p.request_id
    WHERE (
        ? = ''
        OR (
            ? IN ('PENDING_REVIEW', 'PENDING_REQUEST', 'REJECTED')
            AND EXISTS (
                SELECT 1
                FROM request_group_processes AS review_process
                JOIN requests AS review_request
                  ON review_request.request_id = review_process.request_id
                WHERE review_process.group_id = g.group_id
                  AND review_request.status = ?
            )
            AND (? = 'PENDING_REVIEW' OR g.status NOT IN ('APPROVED', 'CANCELLED'))
        )
        OR (? NOT IN ('PENDING_REVIEW', 'PENDING_REQUEST', 'REJECTED') AND g.status = ?)
    )
      AND (
        ?
        OR g.created_by_user_id = ?
    )
    GROUP BY g.group_id
"""

_LIST_GROUPS_BY_PRODUCT_SQL = """
    SELECT g.*,
           COUNT(p.id) AS process_count,
           SUM(CASE WHEN r.status = 'PENDING_REVIEW' THEN 1 ELSE 0 END)
               AS pending_review_process_count,
           GROUP_CONCAT(DISTINCT r.status) AS process_statuses,
           (
               SELECT GROUP_CONCAT(operator_name, ', ')
               FROM request_group_operators AS assigned_operator
               WHERE assigned_operator.group_id = g.group_id
           ) AS assigned_operators,
           SUM(CASE WHEN EXISTS (
               SELECT 1 FROM submissions s
               WHERE s.request_id = p.request_id
           ) THEN 1 ELSE 0 END) AS uploaded_process_count
    FROM request_groups AS g
    LEFT JOIN request_group_processes AS p
      ON p.group_id = g.group_id
    LEFT JOIN requests AS r
      ON r.request_id = p.request_id
    WHERE g.product_code = ?
      AND (
        ? = ''
        OR (
            ? IN ('PENDING_REVIEW', 'PENDING_REQUEST', 'REJECTED')
            AND EXISTS (
                SELECT 1
                FROM request_group_processes AS review_process
                JOIN requests AS review_request
                  ON review_request.request_id = review_process.request_id
                WHERE review_process.group_id = g.group_id
                  AND review_request.status = ?
            )
            AND (? = 'PENDING_REVIEW' OR g.status NOT IN ('APPROVED', 'CANCELLED'))
        )
        OR (? NOT IN ('PENDING_REVIEW', 'PENDING_REQUEST', 'REJECTED') AND g.status = ?)
    )
      AND (
        ?
        OR g.created_by_user_id = ?
    )
    GROUP BY g.group_id
"""

_LIST_STANDALONE_SQL = """
    SELECT r.*
    FROM requests AS r
    WHERE r.request_group_id IS NULL
      AND (? = '' OR r.status = ?)
      AND (
        ?
        OR r.created_by_user_id = ?
    )
"""

_LIST_STANDALONE_BY_PRODUCT_SQL = """
    SELECT r.*
    FROM requests AS r
    WHERE r.request_group_id IS NULL
      AND r.product_code = ?
      AND (? = '' OR r.status = ?)
      AND (
        ?
        OR r.created_by_user_id = ?
    )
"""


@request_blueprint.get("/api/request-groups")
@require_role("ADMIN", "OWNER", "OPERATOR")
def list_request_groups():
    status = request.args.get("status", "").strip().upper()
    product = request.args.get("product", "").strip()
    include_other_owners = current_user.approved_role != "OWNER" or (
        not status and request.args.get("scope") == "history"
    )
    user_id = current_user.user_id
    with database.connect() as connection:
        if product:
            groups = connection.execute(
                _LIST_GROUPS_BY_PRODUCT_SQL,
                (
                    product,
                    status,
                    status,
                    status,
                    status,
                    status,
                    status,
                    include_other_owners,
                    user_id,
                ),
            ).fetchall()
        else:
            groups = connection.execute(
                _LIST_GROUPS_SQL,
                (
                    status,
                    status,
                    status,
                    status,
                    status,
                    status,
                    include_other_owners,
                    user_id,
                ),
            ).fetchall()
        group_processes_sql = """
            SELECT gp.process_order, gp.process_code, gp.process_name, gp.request_id,
                   COALESCE(r.due_date, '') AS due_date,
                   COALESCE(r.status, '') AS status,
                   COALESCE(r.priority, '') AS priority,
                   r.assigned_operator_user_id,
                   COALESCE(r.assigned_operator_name, '') AS assigned_operator_name
            FROM request_group_processes AS gp
            LEFT JOIN requests AS r ON r.request_id = gp.request_id
            WHERE gp.group_id = ?
            ORDER BY gp.process_order
            """
        result = []
        for group in groups:
            item = dict(group)
            group_meta = load_group_metadata(
                group["group_id"],
                database_path=database.database_path,
            )
            item["laserscribe"] = group_meta["laserscribe"]
            item["extra_fields"] = group_meta["extraFields"]
            item["extra_field_labels"] = group_meta["fieldLabels"]
            item["assigned_operators"] = item.pop("assigned_operators") or item.get(
                "assigned_operator_name", ""
            )
            process_statuses = set(
                (item.pop("process_statuses") or "").split(",")
            )
            item["waiting_for_process_submissions"] = _waiting_for_process_submissions(
                item["status"], process_statuses
            )
            if (
                item["pending_review_process_count"]
                and not item["waiting_for_process_submissions"]
            ):
                item["status"] = "PENDING_REVIEW"
            elif (
                item["status"] == "PENDING_REVIEW"
                and process_statuses == {"APPROVED"}
            ):
                item["status"] = "APPROVED"
            item["is_single_request"] = False
            processes = []
            group_operator_ids = [
                int(row["operator_user_id"])
                for row in connection.execute(
                    """
                    SELECT operator_user_id
                    FROM request_group_operators
                    WHERE group_id = ?
                    """,
                    (group["group_id"],),
                ).fetchall()
            ]
            for row in connection.execute(
                group_processes_sql,
                (group["group_id"],),
            ).fetchall():
                proc = dict(row)
                proc_meta = (
                    load_request_metadata(
                        proc["request_id"],
                        database_path=database.database_path,
                    )
                    if proc.get("request_id")
                    else {"templateProfile": ""}
                )
                proc["template_profile"] = (
                    proc_meta["templateProfile"]
                    or group_meta["processProfiles"].get(
                        proc.get("process_code", ""),
                        "",
                    )
                )
                proc["assigned_operator_user_ids"] = (
                    proc_meta.get("assignedOperatorUserIds")
                    or group_operator_ids
                    or (
                        [int(proc["assigned_operator_user_id"])]
                        if proc.get("assigned_operator_user_id")
                        else []
                    )
                )
                processes.append(proc)
            item["processes"] = processes
            result.append(item)
        if product:
            standalone_rows = connection.execute(
                _LIST_STANDALONE_BY_PRODUCT_SQL,
                (product, status, status, include_other_owners, user_id),
            ).fetchall()
        else:
            standalone_rows = connection.execute(
                _LIST_STANDALONE_SQL,
                (status, status, include_other_owners, user_id),
            ).fetchall()
        for row in standalone_rows:
            request_data = dict(row)
            req_meta = load_request_metadata(
                request_data["request_id"],
                database_path=database.database_path,
            )
            result.append({
                "group_id": request_data["request_id"],
                "group_name": request_data["process_name"],
                "package_code": request_data["package_code"],
                "product_code": request_data["product_code"],
                "product_name": request_data["product_name"],
                "lot_id": request_data["lot_id"],
                "quantity": request_data["quantity"],
                "due_date": request_data["due_date"],
                "note": request_data["note"],
                "build": request_data["build"],
                "priority": request_data["priority"],
                "laserscribe": req_meta["laserscribe"],
                "extra_fields": req_meta["extraFields"],
                "extra_field_labels": req_meta["fieldLabels"],
                "status": request_data["status"],
                "created_by": request_data.get("created_by"),
                "assigned_operator_name": request_data["assigned_operator_name"],
                "assigned_operators": request_data["assigned_operator_name"],
                "created_at": request_data["created_at"],
                "process_count": 1,
                "pending_review_process_count": int(
                    request_data["status"] == "PENDING_REVIEW"
                ),
                "uploaded_process_count": int(
                    connection.execute(
                        "SELECT 1 FROM submissions WHERE request_id=? LIMIT 1",
                        (request_data["request_id"],),
                    ).fetchone() is not None
                ),
                "is_single_request": True,
                "request_id": request_data["request_id"],
                "processes": [{
                    "process_order": 1,
                    "process_code": request_data["process_code"],
                    "process_name": request_data["process_name"],
                    "requires_excel": 1,
                    "request_id": request_data["request_id"],
                    "due_date": request_data["due_date"] or "",
                    "priority": request_data["priority"] or "",
                    "assigned_operator_name": request_data["assigned_operator_name"] or "",
                    "assigned_operators": request_data["assigned_operator_name"] or "",
                    "assigned_operator_user_ids": (
                        req_meta.get("assignedOperatorUserIds")
                        or (
                            [int(request_data["assigned_operator_user_id"])]
                            if request_data.get("assigned_operator_user_id")
                            else []
                        )
                    ),
                    "status": request_data["status"],
                    "template_profile": req_meta["templateProfile"],
                }],
            })
        if (
            current_user.approved_role == "OPERATOR"
            and status in {"PENDING_REQUEST", "PENDING_REVIEW", "REJECTED"}
        ):
            result = [
                item
                for item in result
                if _operator_matches_status_tab(item, status, user_id)
            ]
        result.sort(
            key=lambda item: item.get("created_at") or "",
            reverse=True,
        )
    return jsonify(result), 200


def _operator_matches_status_tab(item, status, user_id):
    target_id = str(user_id)
    my_processes = [
        proc
        for proc in (item.get("processes") or [])
        if target_id in {
            str(uid)
            for uid in (proc.get("assigned_operator_user_ids") or [])
            if uid is not None
        }
    ]
    if not my_processes:
        return False
    my_statuses = {proc.get("status") for proc in my_processes}
    if status == "PENDING_REQUEST":
        return (
            "PENDING_REQUEST" in my_statuses
            and item.get("status") not in ("APPROVED", "CANCELLED")
        )
    if status == "PENDING_REVIEW":
        return (
            "PENDING_REVIEW" in my_statuses
            and "PENDING_REQUEST" not in my_statuses
            and "REJECTED" not in my_statuses
        )
    if status == "REJECTED":
        return (
            "REJECTED" in my_statuses
            and item.get("status") not in ("APPROVED", "CANCELLED")
        )
    return True


def _waiting_for_process_submissions(group_status, process_statuses):
    return (
        group_status != "PENDING_REVIEW"
        and "PENDING_REVIEW" in process_statuses
        and bool(process_statuses.intersection({"PENDING_REQUEST", "REJECTED"}))
    )


@request_blueprint.get("/api/request-groups/<string:group_id>")
@require_role("ADMIN", "OWNER", "OPERATOR")
def get_request_group(group_id):
    is_owner = current_user.approved_role == "OWNER"
    with database.connect() as connection:
        group = connection.execute(
            "SELECT * FROM request_groups WHERE group_id = ?",
            (group_id,),
        ).fetchone()
        if group is None:
            request_row = connection.execute(
                "SELECT * FROM requests WHERE request_id = ?",
                (group_id,),
            ).fetchone()
            if request_row is None:
                return jsonify({
                    "status": "NOT_FOUND",
                    "message": "Request was not found.",
                }), 404
            request_data = dict(request_row)
            req_meta = load_request_metadata(
                request_data["request_id"],
                database_path=database.database_path,
            )
            profile_meta = get_fixed_template_profile(req_meta["templateProfile"])
            active_subs = _load_process_submissions(
                connection,
                group_id,
                active_ids=req_meta.get("activeSubmissionIds"),
                submission_templates=req_meta.get("submissionTemplates"),
                submission_comments=req_meta.get("submissionComments"),
            )
            submission_row = active_subs[0] if active_subs else None
            selected_templates = _build_selected_templates(
                request_data["product_code"],
                request_data["process_code"],
                request_data["request_id"],
                template_ids=req_meta.get("templateIds"),
                fallback_profile=req_meta["templateProfile"],
            )
            result = {
                "group_id": request_data["request_id"],
                "group_name": request_data["process_name"],
                "product_code": request_data["product_code"],
                "product_name": request_data["product_name"],
                "lot_id": request_data["lot_id"],
                "quantity": request_data["quantity"],
                "due_date": request_data["due_date"],
                "note": request_data.get("note"),
                "build": request_data["build"],
                "priority": request_data["priority"],
                "laserscribe": req_meta["laserscribe"],
                "extra_fields": req_meta["extraFields"],
                "extra_field_labels": req_meta["fieldLabels"],
                "status": request_data["status"],
                "created_by": request_data["created_by"],
                "created_at": request_data["created_at"],
                "can_edit_request": is_owner and owner_can_access(request_data["created_by_user_id"]),
                "assigned_operator_name": request_data["assigned_operator_name"],
                "reviewed_by": request_data.get("reviewed_by"),
                "reviewed_at": request_data.get("reviewed_at"),
                "review_note": request_data.get("review_note"),
                "operator_note": req_meta.get("operatorNote") or "",
                "is_single_request": True,
                "timeline": [
                    dict(row)
                    for row in connection.execute(
                        """
                        SELECT id, old_status, new_status, changed_by, changed_at, note
                        FROM history
                        WHERE request_id=?
                        ORDER BY changed_at DESC, id DESC
                        """,
                        (group_id,),
                    ).fetchall()
                ],
                "processes": [{
                    "process_order": 1,
                    "process_code": request_data["process_code"],
                    "process_name": request_data["process_name"],
                    "request_id": request_data["request_id"],
                    "due_date": request_data["due_date"] or "",
                    "priority": request_data["priority"] or "",
                    "assigned_operator_name": request_data["assigned_operator_name"] or "",
                    "assigned_operators": request_data["assigned_operator_name"] or "",
                    "assigned_operator_user_ids": (
                        req_meta.get("assignedOperatorUserIds")
                        or (
                            [int(request_data["assigned_operator_user_id"])]
                            if request_data.get("assigned_operator_user_id")
                            else []
                        )
                    ),
                    "template_profile": (
                        profile_meta["code"] if profile_meta else req_meta["templateProfile"]
                    ),
                    "template_profile_label": (
                        profile_meta["label"] if profile_meta else ""
                    ),
                    "selected_templates": selected_templates,
                    "process_note": req_meta.get("processNote") or "",
                    "process_notes": normalize_process_notes(
                        req_meta.get("processNotes"),
                        legacy_process_note=req_meta.get("processNote") or "",
                        fallback_author=request_data.get("created_by") or "",
                        fallback_created_at=request_data.get("created_at") or "",
                    ),
                    "operator_note": req_meta.get("operatorNote") or "",
                    "previous_file_comments": load_previous_commented_submissions(
                        connection,
                        group_id,
                        submission_comments=req_meta.get("submissionComments"),
                    ),
                    "status": request_data["status"],
                    "submissions": active_subs,
                    "submission_id": (
                        submission_row["submission_id"]
                        if submission_row else None
                    ),
                    "submission_status": (
                        submission_row["status"]
                        if submission_row else None
                    ),
                    "submission_version": (
                        submission_row["version"]
                        if submission_row else None
                    ),
                    "submission_original_name": (
                        submission_row["original_name"]
                        if submission_row else None
                    ),
                    "submission_uploaded_by": (
                        submission_row["uploaded_by"]
                        if submission_row else None
                    ),
                    "submission_uploaded_at": (
                        submission_row["uploaded_at"]
                        if submission_row else None
                    ),
                    "items": [
                        {
                            "DataCode": item["data_code"],
                            "DataName": item["data_name"],
                            "DataType": item["data_type"],
                            "SampleLevel": item["sample_level"],
                            "SampleSize": item["sample_size"],
                            "LSL": item["lsl"],
                            "Target": item["target"],
                            "USL": item["usl"],
                            "ExpectedValue": item["expected_value"],
                            "StandardUnit": item["standard_unit"],
                        }
                        for item in connection.execute(
                            "SELECT * FROM request_items WHERE request_id=? ORDER BY id",
                            (group_id,),
                        ).fetchall()
                    ],
                }],
            }
            return jsonify(result), 200
        result = dict(group)
        result["can_edit_request"] = is_owner and owner_can_access(group["created_by_user_id"])
        group_meta = load_group_metadata(
            group_id,
            database_path=database.database_path,
        )
        result["laserscribe"] = group_meta["laserscribe"]
        result["extra_fields"] = group_meta["extraFields"]
        result["extra_field_labels"] = group_meta["fieldLabels"]
        result["operator_note"] = group_meta.get("operatorNote") or ""
        operator_rows = connection.execute(
            """
            SELECT operator_user_id, operator_name
            FROM request_group_operators
            WHERE group_id = ?
            ORDER BY operator_name COLLATE NOCASE
            """,
            (group_id,),
        ).fetchall()
        result["assigned_operators"] = ", ".join(
            row["operator_name"] for row in operator_rows
        ) or result.get("assigned_operator_name", "")
        result["assigned_operator_user_ids"] = [
            int(row["operator_user_id"]) for row in operator_rows
        ]
        is_operator = current_user.approved_role == "OPERATOR"
        result["can_edit_operator_note"] = (
            is_operator and current_user.user_id in result["assigned_operator_user_ids"]
        )
        result["processes"] = []
        group_config = load_process_groups()
        for row in connection.execute(
            """
            SELECT *
            FROM request_group_processes
            WHERE group_id = ?
            ORDER BY process_order
            """,
            (group_id,),
        ).fetchall():
            process = dict(row)
            process["items"] = json.loads(process.pop("items_json"))
            proc_meta = (
                load_request_metadata(
                    process["request_id"],
                    database_path=database.database_path,
                )
                if process.get("request_id")
                else {"templateProfile": ""}
            )
            raw_profile = (
                proc_meta["templateProfile"]
                or group_meta["processProfiles"].get(
                    process.get("process_code", ""),
                    "",
                )
            )
            profile_meta = get_fixed_template_profile(raw_profile)
            process["template_profile"] = profile_meta["code"] if profile_meta else raw_profile
            process["template_profile_label"] = profile_meta["label"] if profile_meta else ""
            process["process_note"] = proc_meta.get("processNote") or ""
            process["process_notes"] = normalize_process_notes(
                proc_meta.get("processNotes"),
                legacy_process_note=proc_meta.get("processNote") or "",
                fallback_author=result.get("created_by") or "",
                fallback_created_at=result.get("created_at") or "",
            )
            process["operator_note"] = proc_meta.get("operatorNote") or ""
            if not is_operator or result["can_edit_operator_note"]:
                process["operator_notes"] = normalize_operator_notes(proc_meta.get("operatorNotes"))
            proc_group = resolve_group_for_process(process.get("process_code"), config=group_config)
            process["process_group_code"] = proc_group["groupCode"]
            process["process_group_name"] = proc_group["groupName"]
            request_row = connection.execute(
                """
                SELECT status, due_date, priority, assigned_operator_user_id,
                       assigned_operator_name, reviewed_by, reviewed_at, review_note
                FROM requests
                WHERE request_id=?
                """,
                (process.get("request_id"),),
            ).fetchone()
            process["status"] = (
                request_row["status"]
                if request_row else result["status"]
            )
            process["due_date"] = (
                (request_row["due_date"] or "")
                if request_row else ""
            )
            process["priority"] = (
                (request_row["priority"] or result.get("priority") or "")
                if request_row else (result.get("priority") or "")
            )
            process_op_ids = list(
                proc_meta.get("assignedOperatorUserIds")
                or result["assigned_operator_user_ids"]
            )
            if not process_op_ids and request_row and request_row["assigned_operator_user_id"]:
                process_op_ids = [int(request_row["assigned_operator_user_id"])]
            process_op_name = (
                (request_row["assigned_operator_name"] if request_row else "")
                or result.get("assigned_operators", "")
            )
            process["assigned_operator_user_ids"] = process_op_ids
            process["assigned_operator_name"] = process_op_name
            process["assigned_operators"] = process_op_name
            process["reviewed_by"] = (
                request_row["reviewed_by"]
                if request_row else None
            )
            process["reviewed_at"] = (
                request_row["reviewed_at"]
                if request_row else None
            )
            process["review_note"] = (
                request_row["review_note"]
                if request_row else None
            )
            if (
                not result.get("review_note")
                and request_row
                and request_row["review_note"]
            ):
                result["review_note"] = request_row["review_note"]
                result["reviewed_by"] = request_row["reviewed_by"]
                result["reviewed_at"] = request_row["reviewed_at"]
            active_subs = _load_process_submissions(
                connection,
                process.get("request_id"),
                active_ids=proc_meta.get("activeSubmissionIds"),
                submission_templates=proc_meta.get("submissionTemplates"),
                submission_comments=proc_meta.get("submissionComments"),
            )
            submission_row = active_subs[0] if active_subs else None
            process["selected_templates"] = _build_selected_templates(
                result.get("product_code"),
                process.get("process_code"),
                process.get("request_id"),
                template_ids=proc_meta.get("templateIds"),
                fallback_profile=process["template_profile"],
            )
            process["submissions"] = active_subs
            process["previous_file_comments"] = load_previous_commented_submissions(
                connection,
                process.get("request_id"),
                submission_comments=proc_meta.get("submissionComments"),
            )
            process["submission_id"] = (
                submission_row["submission_id"]
                if submission_row else None
            )
            process["submission_status"] = (
                submission_row["status"]
                if submission_row else None
            )
            process["submission_version"] = (
                submission_row["version"]
                if submission_row else None
            )
            process["submission_original_name"] = (
                submission_row["original_name"]
                if submission_row else None
            )
            process["submission_uploaded_by"] = (
                submission_row["uploaded_by"]
                if submission_row else None
            )
            process["submission_uploaded_at"] = (
                submission_row["uploaded_at"]
                if submission_row else None
            )
            result["processes"].append(process)
        result["pending_review_process_count"] = sum(
            process["status"] == "PENDING_REVIEW"
            for process in result["processes"]
        )
        process_statuses = {
            process["status"] for process in result["processes"]
        }
        result["waiting_for_process_submissions"] = _waiting_for_process_submissions(
            result["status"], process_statuses
        )
        if (
            result["pending_review_process_count"]
            and not result["waiting_for_process_submissions"]
        ):
            result["status"] = "PENDING_REVIEW"
        elif (
            result["status"] == "PENDING_REVIEW"
            and process_statuses == {"APPROVED"}
        ):
            result["status"] = "APPROVED"
        result["process_count"] = len(result["processes"])
        result["uploaded_process_count"] = sum(
            process["submission_id"] is not None
            for process in result["processes"]
        )
        child_request_ids = [
            process["request_id"]
            for process in result["processes"]
            if process.get("request_id")
        ]
        timeline = []
        if child_request_ids:
            seen_events = set()
            for row in connection.execute(
                """
                SELECT h.id, h.request_id, h.old_status, h.new_status,
                       h.changed_by, h.changed_at, h.note
                FROM history AS h
                WHERE h.request_id IN (SELECT value FROM json_each(?))
                ORDER BY h.changed_at DESC, h.id DESC
                """,
                (json.dumps(child_request_ids),),
            ).fetchall():
                event = dict(row)
                dedupe_key = (
                    event.get("old_status"),
                    event.get("new_status"),
                    event.get("changed_by"),
                    event.get("changed_at"),
                    event.get("note"),
                )
                if dedupe_key in seen_events:
                    continue
                seen_events.add(dedupe_key)
                timeline.append(event)
        result["timeline"] = timeline
    return jsonify(result), 200
@request_blueprint.post("/api/request-groups")
@require_role("OWNER")
def create_request_group():
    payload = request.get_json(silent=True) or {}
    processes = payload.get("processes")
    required = {
        "packageCode": "Package Code",
        "productCode": "Product Code",
    }
    missing = [
        label for key, label in required.items()
        if not str(payload.get(key) or "").strip()
    ]
    has_top_operator = bool(
        payload.get("assignedOperatorUserIds")
        or payload.get("assignedOperatorUserId")
    )
    has_process_operator = isinstance(processes, list) and bool(processes) and all(
        isinstance(proc, dict)
        and bool(proc.get("assignedOperatorUserIds") or proc.get("assignedOperatorUserId"))
        for proc in processes
    )
    if not has_top_operator and not has_process_operator:
        missing.append("Operator")
    if missing:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": f"Required fields: {', '.join(missing)}.",
        }), 400
    if (
        len(str(payload.get("packageCode") or "").strip()) > 100
        or len(str(payload.get("productCode") or "").strip()) > 100
        or len(str(payload.get("productName") or "").strip()) > 200
        or len(str(payload.get("groupName") or "").strip()) > 200
        or len(str(payload.get("lotId") or "").strip()) > 100
        or len(str(payload.get("laserscribe") or "").strip()) > 120
        or len(str(payload.get("quantity") or "").strip()) > 100
        or len(str(payload.get("dueDate") or "").strip()) > 30
        or len(str(payload.get("note") or "").strip()) > 2000
    ):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "One or more request fields exceed the maximum permitted length.",
        }), 400
    if not isinstance(processes, list) or not processes or len(processes) > 40:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Select between one and forty processes.",
        }), 400
    try:
        fallback_due_date = _validate_optional_due_date(payload.get("dueDate"))
    except ValueError:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Enter a valid Due Date (YYYY-MM-DD).",
        }), 400
    build = str(payload.get("build") or "").strip()
    fallback_priority = str(payload.get("priority") or "").strip().title()
    allowed_builds = {"Qual", "LAR", "PcZ", "Engineering Build", "DOE"}
    allowed_priorities = {"High", "Medium", "Low"}
    if (
        not build
        or len(build) > 80
        or (build not in allowed_builds and build.casefold() == "other")
        or (fallback_priority and fallback_priority not in allowed_priorities)
    ):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Choose a valid Build and Priority.",
        }), 400
    raw_fallback_ops = payload.get("assignedOperatorUserIds")
    if raw_fallback_ops is None and payload.get("assignedOperatorUserId") is not None:
        raw_fallback_ops = [payload.get("assignedOperatorUserId")]
    if raw_fallback_ops is not None:
        if (
            not isinstance(raw_fallback_ops, list)
            or len(raw_fallback_ops) > 20
        ):
            return jsonify({
                "status": "INVALID_OPERATOR",
                "message": "Select between one and twenty Operators.",
            }), 400
        try:
            fallback_operator_ids = list(dict.fromkeys(
                int(v) if not isinstance(v, bool) else int("bad")
                for v in raw_fallback_ops
            ))
        except (TypeError, ValueError):
            return jsonify({
                "status": "INVALID_OPERATOR",
                "message": "The selected Operator list is invalid.",
            }), 400
    else:
        fallback_operator_ids = []
    all_operator_ids = []
    all_operator_id_set = set()
    clean_processes = []
    allowed_item_fields = {
        "DataCode", "DataName", "DataType", "SampleLevel", "SampleSize",
        "LSL", "Target", "USL", "ExpectedValue", "StandardUnit", "Revision",
    }
    for order, process in enumerate(processes, 1):
        if not isinstance(process, dict):
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": "Each selected process must be an object.",
            }), 400
        code = str(process.get("processCode") or "").strip()
        requires_excel = process.get("requiresExcel", True)
        if not isinstance(requires_excel, bool):
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": "Excel file required must be true or false for each process.",
            }), 400
        items = process.get("items")
        if not isinstance(items, list) or len(items) > 100:
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": "Each selected process must contain at most 100 Data items.",
            }), 400
        clean_items = []
        for item in items:
            if not isinstance(item, dict):
                return jsonify({
                    "status": "INVALID_REQUEST",
                    "message": "Each selected Data item must be an object.",
                }), 400
            clean_item = {
                key: (
                    ""
                    if item.get(key) is None
                    else str(item.get(key)).strip()
                )
                for key in allowed_item_fields
                if key in item
            }
            if (
                not clean_item.get("DataCode")
                or not clean_item.get("DataName")
                or any(len(value) > 200 for value in clean_item.values())
            ):
                return jsonify({
                    "status": "INVALID_REQUEST",
                    "message": "Selected Data requires a Data Code and Name, with values no longer than 200 characters.",
                }), 400
            clean_items.append(clean_item)
        if not code or len(code) > 100:
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": "Each selected process needs a valid Process Code.",
            }), 400
        proc_group = resolve_group_for_process(code)
        allowed_profiles = (proc_group.get("rules") or {}).get("templateProfiles") or []
        template_profile = str(process.get("templateProfile") or "").strip().upper()
        raw_template_ids = process.get("templateIds")
        if raw_template_ids is not None and not isinstance(raw_template_ids, list):
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": f"Selected templates for process '{code}' must be a list.",
            }), 400
        if isinstance(raw_template_ids, list) and len(raw_template_ids) > 20:
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": f"Select at most 20 templates for process '{code}'.",
            }), 400
        selected_template_ids = []
        for raw_tid in (raw_template_ids or []):
            tid = str(raw_tid or "").strip()
            if not tid:
                continue
            tid_upper = tid.upper()
            if get_fixed_template_profile(tid_upper) is not None:
                if tid_upper not in allowed_profiles:
                    return jsonify({
                        "status": "INVALID_REQUEST",
                        "message": f"Template form '{tid_upper}' is not enabled for process '{code}'.",
                    }), 400
                if not template_profile:
                    template_profile = tid_upper
                if tid_upper not in selected_template_ids:
                    selected_template_ids.append(tid_upper)
            else:
                try:
                    product_code = str(payload.get("productCode") or "").strip()
                    tpl_meta = load_template_metadata(product_code, code, template_id=tid)
                except ValueError:
                    tpl_meta = None
                if tpl_meta is None:
                    return jsonify({
                        "status": "INVALID_REQUEST",
                        "message": f"Selected template '{tid}' does not exist for process '{code}'.",
                    }), 400
                if tid not in selected_template_ids:
                    selected_template_ids.append(tid)
        if template_profile:
            if (
                template_profile not in allowed_profiles
                or get_fixed_template_profile(template_profile) is None
            ):
                return jsonify({
                    "status": "INVALID_REQUEST",
                    "message": (
                        f"Template form '{template_profile}' is not enabled for process '{code}'."
                    ),
                }), 400
            if template_profile not in selected_template_ids:
                selected_template_ids.insert(0, template_profile)
        process_note = str(process.get("processNote") or "").strip()
        if len(process_note) > 1000:
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": f"Process note for '{code}' cannot exceed 1000 characters.",
            }), 400
        if "dueDate" in process:
            try:
                process_due_date = _validate_optional_due_date(process.get("dueDate"))
            except ValueError:
                return jsonify({
                    "status": "INVALID_REQUEST",
                    "message": f"Enter a valid Due Date (YYYY-MM-DD) for process '{code}'.",
                }), 400
        else:
            process_due_date = fallback_due_date
        proc_priority = str(process.get("priority") or fallback_priority).strip().title()
        if proc_priority not in allowed_priorities:
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": f"Choose a valid Priority for process '{code}'.",
            }), 400
        raw_proc_ops = process.get("assignedOperatorUserIds")
        if raw_proc_ops is None and process.get("assignedOperatorUserId") is not None:
            raw_proc_ops = [process.get("assignedOperatorUserId")]
        if raw_proc_ops is None:
            proc_operator_ids = list(fallback_operator_ids)
        else:
            if not isinstance(raw_proc_ops, list) or len(raw_proc_ops) > 20:
                return jsonify({
                    "status": "INVALID_OPERATOR",
                    "message": "Select between one and twenty Operators.",
                }), 400
            try:
                proc_operator_ids = list(dict.fromkeys(
                    int(v) if not isinstance(v, bool) else int("bad")
                    for v in raw_proc_ops
                ))
            except (TypeError, ValueError):
                return jsonify({
                    "status": "INVALID_OPERATOR",
                    "message": "The selected Operator list is invalid.",
                }), 400
        if not proc_operator_ids:
            return jsonify({
                "status": "INVALID_OPERATOR",
                "message": "Select between one and twenty Operators.",
            }), 400
        for op_id in proc_operator_ids:
            if op_id not in all_operator_id_set:
                all_operator_id_set.add(op_id)
                all_operator_ids.append(op_id)
        clean_processes.append({
            "order": order,
            "code": code,
            "name": str(process.get("processName") or code).strip()[:200],
            "items": clean_items,
            "requires_excel": requires_excel,
            "template_profile": template_profile,
            "template_ids": selected_template_ids,
            "process_note": process_note,
            "due_date": process_due_date,
            "priority": proc_priority,
            "operator_ids": proc_operator_ids,
        })
    if len({process["code"].casefold() for process in clean_processes}) != len(clean_processes):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A process can only be selected once.",
        }), 400
    combined_rules = resolve_rules_for_processes([p["code"] for p in clean_processes])
    raw_laserscribe = str(payload.get("laserscribe") or "").strip()
    laserscribe = (
        raw_laserscribe
        if "laserscribe" in (combined_rules.get("extraRequestFields") or [])
        else ""
    )
    raw_extra_fields = payload.get("extraFields")
    if raw_extra_fields is not None and not isinstance(raw_extra_fields, dict):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Extra request fields must be an object.",
        }), 400
    extra_fields = {}
    field_labels = {}
    if laserscribe:
        extra_fields["laserscribe"] = laserscribe
        field_labels["laserscribe"] = "Laserscribe"
    custom_defs = combined_rules.get("customFields") or []
    incoming_extra = raw_extra_fields if isinstance(raw_extra_fields, dict) else {}
    for field_def in custom_defs:
        field_code = field_def["code"]
        field_label = field_def["label"]
        val = str(incoming_extra.get(field_code) or "").strip()
        if len(val) > 200:
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": f"'{field_label}' cannot exceed 200 characters.",
            }), 400
        if field_def.get("required") and not val:
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": f"Required field: {field_label}.",
            }), 400
        if val:
            extra_fields[field_code] = val
            field_labels[field_code] = field_label
    extra_fields = extra_fields or None
    field_labels = field_labels or None
    group_id = (
        "REQ-"
        + utc_now_text()[:10].replace("-", "")
        + "-"
        + uuid.uuid4().hex[:10].upper()
    )
    now = utc_now_text()
    owner_name = current_user_display_name()
    child_requests = []
    try:
        with database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            operators = connection.execute(
                """
                SELECT user_id, username, display_name
                FROM users
                WHERE user_id IN (
                    SELECT CAST(value AS INTEGER) FROM json_each(?)
                )
                  AND approved_role = 'OPERATOR'
                  AND account_status = 'ACTIVE'
                  AND is_active = 1
                ORDER BY user_id
                """,
                (json.dumps(all_operator_ids),),
            ).fetchall()
            operators_by_id = {row["user_id"]: row for row in operators}
            if len(operators_by_id) != len(all_operator_ids):
                return jsonify({
                    "status": "INVALID_OPERATOR",
                    "message": "One or more selected Operators are not active.",
                }), 400
            operator_names = {
                operator_id: (
                    operators_by_id[operator_id]["display_name"]
                    or operators_by_id[operator_id]["username"]
                )
                for operator_id in all_operator_ids
            }
            primary_operator = operators_by_id[all_operator_ids[0]]
            operator_name = ", ".join(operator_names[oid] for oid in all_operator_ids)
            group_priority = _compute_group_priority([
                {"status": "PENDING_REQUEST", "priority": process["priority"]}
                for process in clean_processes
            ])
            group_due_date = _compute_group_due_date([
                {"status": "PENDING_REQUEST", "due_date": process["due_date"]}
                for process in clean_processes
            ])
            connection.execute(
                """
                INSERT INTO request_groups
                (
                    group_id, package_code, product_code, product_name,
                    group_name, lot_id, quantity, due_date, note, status,
                    created_by, created_by_user_id, assigned_operator_user_id,
                    assigned_operator_name, created_at, build, priority
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING_REQUEST',
                        ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    group_id,
                    str(payload["packageCode"]).strip(),
                    str(payload["productCode"]).strip(),
                    str(payload.get("productName") or "").strip(),
                    str(payload.get("groupName") or f"Request {group_id}").strip(),
                    str(payload.get("lotId") or "").strip(),
                    str(payload.get("quantity") or "").strip(),
                    group_due_date,
                    str(payload.get("note") or "").strip(),
                    owner_name,
                    current_user.user_id,
                    primary_operator["user_id"],
                    operator_name,
                    now,
                    build,
                    group_priority,
                ),
            )
            for assigned_id in all_operator_ids:
                connection.execute(
                    """
                    INSERT INTO request_group_operators
                        (group_id, operator_user_id, operator_name)
                    VALUES (?, ?, ?)
                    """,
                    (group_id, assigned_id, operator_names[assigned_id]),
                )
            for process in clean_processes:
                connection.execute(
                    """
                    INSERT INTO request_group_processes
                        (group_id, process_order, process_code,
                         process_name, items_json, requires_excel)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        group_id,
                        process["order"],
                        process["code"],
                        process["name"],
                        json.dumps(process["items"]),
                        int(process["requires_excel"]),
                    ),
                )
                proc_op_ids = process["operator_ids"]
                proc_primary_op = operators_by_id[proc_op_ids[0]]
                proc_op_name = ", ".join(operator_names[oid] for oid in proc_op_ids)
                child_request = request_engine.create({
                    "packageCode": str(payload["packageCode"]).strip(),
                    "productCode": str(payload["productCode"]).strip(),
                    "productName": str(payload.get("productName") or "").strip(),
                    "processCode": process["code"],
                    "processName": process["name"],
                    "lotId": str(payload.get("lotId") or "").strip(),
                    "quantity": str(payload.get("quantity") or "").strip(),
                    "dueDate": process["due_date"],
                    "note": str(payload.get("note") or "").strip(),
                    "build": build,
                    "priority": process["priority"],
                    "laserscribe": laserscribe,
                    "extraFields": extra_fields,
                    "templateProfile": process.get("template_profile") or None,
                    "createdBy": owner_name,
                    "createdByUserId": current_user.user_id,
                    "assignedOperatorUserId": proc_primary_op["user_id"],
                    "assignedOperatorName": proc_op_name,
                    "items": process["items"],
                }, connection=connection)
                child_requests.append(child_request)
                connection.execute(
                    """
                    UPDATE request_group_processes
                    SET request_id=?
                    WHERE group_id=? AND process_order=?
                    """,
                    (
                        child_request["request_id"],
                        group_id,
                        process["order"],
                    ),
                )
                connection.execute(
                    """
                    UPDATE requests
                    SET request_group_id=?
                    WHERE request_id=?
                    """,
                    (group_id, child_request["request_id"]),
                )
            for assigned_id in all_operator_ids:
                connection.execute(
                    """
                    INSERT INTO notifications
                        (user_id, request_id, notification_type, title, message,
                         created_at_utc)
                    VALUES (?, ?, 'REQUEST_GROUP_CREATED', ?, ?, ?)
                    """,
                    (
                        assigned_id,
                        group_id,
                        "New request",
                        f"{group_id} contains {len(clean_processes)} process request(s).",
                        now,
                    ),
                )
            record_audit(
                connection,
                current_user.user_id,
                "REQUEST_GROUP_CREATED",
                "REQUEST_GROUP",
                group_id,
                {
                    "processCount": len(clean_processes),
                    "operators": list(operator_names.values()),
                    "build": build,
                    "priority": group_priority,
                },
                now,
            )
            connection.commit()
    except (sqlite3.Error, TypeError, ValueError, KeyError):
        current_app.logger.exception(
            "Unable to create request %s.",
            group_id,
        )
        return jsonify({
            "status": "CREATE_FAILED",
            "message": "Unable to create the request. No changes were saved.",
        }), 500
    save_group_metadata(
        group_id,
        laserscribe=laserscribe,
        extra_fields=extra_fields,
        process_profiles={
            process["code"]: process["template_profile"]
            for process in clean_processes
            if process.get("template_profile")
        },
        field_labels=field_labels,
        database_path=database.database_path,
    )
    for process, child_request in zip(clean_processes, child_requests):
        initial_proc_note = str(process.get("process_note") or "").strip()
        initial_proc_notes = (
            [{
                "noteId": f"PNOTE-{uuid.uuid4().hex[:10].upper()}",
                "authorUserId": current_user.user_id,
                "author": owner_name,
                "text": initial_proc_note,
                "createdAt": now,
                "updatedAt": now,
            }]
            if initial_proc_note
            else []
        )
        save_request_metadata(
            child_request["request_id"],
            laserscribe=laserscribe,
            extra_fields=extra_fields,
            template_profile=process.get("template_profile") or "",
            template_ids=process.get("template_ids") or [],
            field_labels=field_labels,
            process_note=initial_proc_note,
            process_notes=initial_proc_notes,
            assigned_operator_user_ids=process.get("operator_ids") or [],
            database_path=database.database_path,
        )
    return jsonify({
        "status": "COMPLETED",
        "groupId": group_id,
        "processCount": len(clean_processes),
        "requestIds": [item["request_id"] for item in child_requests],
    }), 201
def _update_request_group_review(
    group_id,
    final_status,
    note,
    rejected_request_ids=None,
):
    now = utc_now_text()
    owner_name = current_user_display_name()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group = connection.execute(
            "SELECT * FROM request_groups WHERE group_id=?",
            (group_id,),
        ).fetchone()
        if group is None:
            return None, (
                jsonify({
                    "status": "NOT_FOUND",
                    "message": "Request was not found.",
                }),
                404,
            )
        if not owner_can_access(group["created_by_user_id"]):
            return None, forbidden_other_owner_response()
        processes = connection.execute(
            """
            SELECT p.request_id, p.process_name, r.status
            FROM request_group_processes AS p
            JOIN requests AS r ON r.request_id = p.request_id
            WHERE p.group_id=?
            ORDER BY p.process_order
            """,
            (group_id,),
        ).fetchall()
        if not processes:
            return None, (
                jsonify({
                    "status": "INVALID_REQUEST",
                    "message": "Request has no process requests.",
                }),
                400,
            )
        if final_status == "APPROVED" and any(
            row["status"] not in ("APPROVED", "REJECTED")
            for row in processes
        ):
            return None, (
                jsonify({
                    "status": "INVALID_STATUS",
                    "message": "Approve or reject every process before confirming.",
                }),
                409,
            )
        rejected_request_ids = {
            str(item) for item in (rejected_request_ids or [])
        }
        rejected = []
        for process in processes:
            process_status = process["status"]
            if final_status == "CANCELLED" and process_status == "PENDING_REVIEW":
                process_status = "CANCELLED"
            if final_status == "CANCELLED":
                process_status = (
                    "CANCELLED"
                    if process["status"] == "PENDING_REVIEW"
                    else process["status"]
                )
            if process_status == "REJECTED":
                rejected.append(process["process_name"])
            if process_status != process["status"]:
                cursor = connection.execute(
                    """
                    UPDATE requests
                    SET status=?, reviewed_by=?, reviewed_at=?, review_note=?
                    WHERE request_id=? AND status=?
                    """,
                    (
                        process_status,
                        owner_name,
                        now,
                        note,
                        process["request_id"],
                        process["status"],
                    ),
                )
                if cursor.rowcount != 1:
                    return None, (
                        jsonify({
                            "status": "CONFLICT",
                            "message": "A process changed while this review was being saved. Refresh and try again.",
                        }),
                        409,
                    )
                connection.execute(
                    """
                    INSERT INTO history
                        (request_id, old_status, new_status, changed_by, changed_at, note)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        process["request_id"],
                        process["status"],
                        process_status,
                        owner_name,
                        now,
                        note,
                    ),
                )
        if rejected:
            notify_request_participants(
                connection,
                {
                    "request_id": group_id,
                    "request_group_id": group_id,
                    "created_by_user_id": group["created_by_user_id"],
                    "assigned_operator_user_id": group["assigned_operator_user_id"],
                },
                "REQUEST_GROUP_REJECTED",
                "Processes rejected in Request",
                (
                    f"{len(rejected)} process(es) in {group_id} were rejected. "
                    "Please upload new files for the rejected processes."
                ),
                exclude_user_id=current_user.user_id,
                created_at=now,
            )
        group_status = "REJECTED" if rejected else final_status
        connection.execute(
            """
            UPDATE request_groups
            SET status=?, reviewed_by=?, reviewed_at=?, review_note=?
            WHERE group_id=?
            """,
            (group_status, owner_name, now, note, group_id),
        )
        _sync_group_due_date(connection, group_id)
        _sync_group_priority(connection, group_id)
        record_audit(
            connection,
            current_user.user_id,
            "REQUEST_GROUP_REVIEWED",
            "REQUEST_GROUP",
            group_id,
            {
                "status": group_status,
                "rejectedProcesses": rejected,
            },
            now,
        )
        connection.commit()
    return {
        "status": group_status,
        "groupId": group_id,
        "rejectedProcesses": rejected,
    }, None
@request_blueprint.post("/api/request-groups/<string:group_id>/confirm")
@require_role("OWNER")
def confirm_request_group(group_id):
    payload = request.get_json(silent=True) or {}
    rejected_request_ids = payload.get("rejectedRequestIds") or []
    if rejected_request_ids:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Processes cannot be rejected individually. Review the full Request instead.",
        }), 400
    note = str(payload.get("note") or "Request confirmed by Owner.").strip()
    if len(note) > 2000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Review note cannot exceed 2,000 characters.",
        }), 400
    result, error = _update_request_group_review(
        group_id,
        "APPROVED",
        note,
        [],
    )
    if error:
        return error
    return jsonify(result), 200


def execute_request_group_review(group_id, decision, note):
    if decision not in ("APPROVED", "REJECTED"):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Choose Approve or Reject.",
        }), 400
    if decision == "REJECTED" and not note:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A rejection reason is required.",
        }), 400
    if len(note) > 2000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Review note cannot exceed 2,000 characters.",
        }), 400

    now = utc_now_text()
    owner_name = current_user_display_name()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group = connection.execute(
            "SELECT * FROM request_groups WHERE group_id=?",
            (group_id,),
        ).fetchone()
        if group is None:
            requests = connection.execute(
                """
                SELECT r.*, 1 AS requires_excel,
                       s.submission_id, s.status AS submission_status
                FROM requests AS r
                LEFT JOIN submissions AS s
                  ON s.submission_id = (
                      SELECT latest.submission_id
                      FROM submissions AS latest
                      WHERE latest.request_id = r.request_id
                        AND latest.status = 'SUBMITTED'
                      ORDER BY latest.version DESC
                      LIMIT 1
                  )
                WHERE r.request_id=?
                  AND r.request_group_id IS NULL
                """,
                (group_id,),
            ).fetchall()
            entity_type = "REQUEST"
        else:
            requests = connection.execute(
                """
                SELECT r.*, p.requires_excel,
                       s.submission_id, s.status AS submission_status
                FROM request_group_processes AS p
                JOIN requests AS r ON r.request_id = p.request_id
                LEFT JOIN submissions AS s
                  ON s.submission_id = (
                      SELECT latest.submission_id
                      FROM submissions AS latest
                      WHERE latest.request_id = r.request_id
                        AND latest.status = 'SUBMITTED'
                      ORDER BY latest.version DESC
                      LIMIT 1
                  )
                WHERE p.group_id=?
                ORDER BY p.process_order
                """,
                (group_id,),
            ).fetchall()
            entity_type = "REQUEST_GROUP"

        if not requests:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        owner_id = (
            group["created_by_user_id"]
            if group is not None
            else requests[0]["created_by_user_id"]
        )
        if not owner_can_access(owner_id):
            return forbidden_other_owner_response()
        if group is not None and _waiting_for_process_submissions(
            group["status"], {row["status"] for row in requests}
        ):
            return jsonify({
                "status": "CONFLICT",
                "message": "Wait for the remaining processes to be submitted before reviewing this Request.",
            }), 409
        allowed_group_statuses = {
            "PENDING_REQUEST",
            "PENDING_REVIEW",
            "APPROVED",
            "REJECTED",
        }
        pending_review_rows = [
            row for row in requests if row["status"] == "PENDING_REVIEW"
        ]
        has_excel_pending = any(
            row["requires_excel"] for row in pending_review_rows
        )
        has_submitted_excel = any(
            row["submission_id"] and row["submission_status"] == "SUBMITTED"
            for row in pending_review_rows
        )
        if (
            not pending_review_rows
            or any(row["status"] not in allowed_group_statuses for row in requests)
            or (has_excel_pending and not has_submitted_excel)
        ):
            return jsonify({
                "status": "CONFLICT",
                "message": (
                    "At least one process must be submitted and waiting for "
                    "Owner review. Refresh the request."
                ),
            }), 409

        for row in requests:
            cursor = connection.execute(
                """
                UPDATE requests
                SET status=?, reviewed_by=?, reviewed_at=?, review_note=?
                WHERE request_id=? AND status=?
                """,
                (
                    decision,
                    owner_name,
                    now,
                    note,
                    row["request_id"],
                    row["status"],
                ),
            )
            if cursor.rowcount != 1:
                return jsonify({
                    "status": "CONFLICT",
                    "message": (
                        "A process changed while this review was being "
                        "saved. Refresh the request."
                    ),
                }), 409

            connection.execute(
                """
                INSERT INTO history
                    (request_id, old_status, new_status, changed_by,
                     changed_at, note)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    row["request_id"],
                    row["status"],
                    decision,
                    owner_name,
                    now,
                    note,
                ),
            )
            if group is None:
                notify_request_participants(
                    connection,
                    dict(row),
                    "REQUEST_GROUP_REVIEWED",
                    (
                        "Request approved by Owner"
                        if decision == "APPROVED"
                        else "Request rejected by Owner"
                    ),
                    (
                        f"{row['request_id']} was "
                        f"{decision.lower()} by the Project Owner."
                    ),
                    exclude_user_id=current_user.user_id,
                    created_at=now,
                )

        if group is not None:
            notify_request_participants(
                connection,
                {
                    "request_id": group_id,
                    "request_group_id": group_id,
                    "created_by_user_id": group["created_by_user_id"],
                    "assigned_operator_user_id": group["assigned_operator_user_id"],
                },
                "REQUEST_GROUP_REVIEWED",
                (
                    "Request approved by Owner"
                    if decision == "APPROVED"
                    else "Request rejected by Owner"
                ),
                (
                    f"Request {group_id} with {len(requests)} process(es) "
                    f"was {decision.lower()} by the Project Owner."
                ),
                exclude_user_id=current_user.user_id,
                created_at=now,
            )
            connection.execute(
                """
                UPDATE request_groups
                SET status=?, reviewed_by=?, reviewed_at=?, review_note=?
                WHERE group_id=?
                """,
                (decision, owner_name, now, note, group_id),
            )
            _sync_group_due_date(connection, group_id)
        _sync_group_priority(connection, group_id)
        record_audit(
            connection,
            current_user.user_id,
            "REQUEST_GROUP_REVIEWED" if group is not None else "REQUEST_REVIEWED",
            entity_type,
            group_id,
            {
                "decision": decision,
                "requestIds": [row["request_id"] for row in requests],
                "note": note,
            },
            now,
        )
        connection.commit()

    return jsonify({
        "status": decision,
        "groupId": group_id if group is not None else None,
        "requestIds": [row["request_id"] for row in requests],
    }), 200


@request_blueprint.post(
    "/api/request-groups/<string:group_id>/review"
)
@require_role("OWNER")
def review_request_group(group_id):
    payload = request.get_json(silent=True) or {}
    decision = str(payload.get("decision") or "").strip().upper()
    note = str(payload.get("note") or "").strip()
    return execute_request_group_review(group_id, decision, note)


def execute_request_group_note(group_id, note):
    note = str(note or "").strip()
    if not note:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A note is required.",
        }), 400
    if len(note) > 1000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A note cannot exceed 1,000 characters.",
        }), 400

    author = current_user_display_name()
    now = utc_now_text()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group = connection.execute(
            "SELECT * FROM request_groups WHERE group_id=?",
            (group_id,),
        ).fetchone()
        if group is None:
            rows = connection.execute(
                """
                SELECT *
                FROM requests
                WHERE request_id=?
                  AND request_group_id IS NULL
                """,
                (group_id,),
            ).fetchall()
            entity_type = "REQUEST"
            action_code = "REQUEST_NOTE_ADDED"
        else:
            rows = connection.execute(
                """
                SELECT r.*
                FROM request_group_processes AS p
                JOIN requests AS r ON r.request_id = p.request_id
                WHERE p.group_id=?
                ORDER BY p.process_order
                """,
                (group_id,),
            ).fetchall()
            if not rows:
                rows = connection.execute(
                    "SELECT * FROM requests WHERE request_group_id=? ORDER BY id",
                    (group_id,),
                ).fetchall()
            entity_type = "REQUEST_GROUP"
            action_code = "REQUEST_GROUP_NOTE_ADDED"

        if not rows and group is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        owner_id = (
            group["created_by_user_id"]
            if group is not None
            else rows[0]["created_by_user_id"]
        )
        if not owner_can_access(owner_id):
            return forbidden_other_owner_response()

        for row in rows:
            connection.execute(
                """
                INSERT INTO history
                    (request_id, old_status, new_status, changed_by,
                     changed_at, note)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    row["request_id"],
                    row["status"],
                    row["status"],
                    author,
                    now,
                    f"Owner note: {note}",
                ),
            )
        notify_data = (
            {
                "request_id": group_id,
                "request_group_id": group_id,
                "created_by_user_id": group["created_by_user_id"],
                "assigned_operator_user_id": group["assigned_operator_user_id"],
            }
            if group is not None
            else dict(rows[0])
        )
        record_audit(
            connection,
            current_user.user_id,
            action_code,
            entity_type,
            group_id,
            {"note": note, "requestIds": [row["request_id"] for row in rows]},
            now,
        )
        notify_request_participants(
            connection,
            notify_data,
            "REQUEST_NOTE_ADDED",
            "New request note",
            f"An Owner added a note to {group_id}.",
            exclude_user_id=current_user.user_id,
            created_at=now,
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": "Note added to the request.",
        "groupId": group_id if group is not None else None,
    }), 201


@request_blueprint.post("/api/request-groups/<string:group_id>/notes")
@require_role("OWNER")
def add_request_group_note(group_id):
    payload = request.get_json(silent=True) or {}
    return execute_request_group_note(group_id, payload.get("note"))


def _load_group_or_standalone_rows(connection, group_id):
    group = connection.execute(
        "SELECT * FROM request_groups WHERE group_id=?",
        (group_id,),
    ).fetchone()
    if group is None:
        rows = connection.execute(
            """
            SELECT *
            FROM requests
            WHERE request_id=?
              AND request_group_id IS NULL
            """,
            (group_id,),
        ).fetchall()
    else:
        rows = connection.execute(
            """
            SELECT r.*
            FROM request_group_processes AS p
            JOIN requests AS r ON r.request_id = p.request_id
            WHERE p.group_id=?
            ORDER BY p.process_order
            """,
            (group_id,),
        ).fetchall()
    return group, rows


@request_blueprint.post("/api/request-groups/<string:group_id>/cancel")
@require_role("OWNER")
def cancel_request_group(group_id):
    payload = request.get_json(silent=True) or {}
    note = str(payload.get("note") or "").strip()
    if not note:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A cancellation reason is required.",
        }), 400
    if len(note) > 1000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A cancellation reason cannot exceed 1,000 characters.",
        }), 400

    now = utc_now_text()
    owner_name = current_user_display_name()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group, rows = _load_group_or_standalone_rows(connection, group_id)
        if not rows:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        owner_id = (
            group["created_by_user_id"]
            if group is not None
            else rows[0]["created_by_user_id"]
        )
        if not owner_can_access(owner_id):
            return forbidden_other_owner_response()
        open_rows = [
            row for row in rows
            if row["status"] in OPEN_REQUEST_STATUSES
        ]
        if not open_rows:
            return jsonify({
                "status": "CONFLICT",
                "message": "Only open requests can be cancelled.",
            }), 409

        cancelled_ids = []
        for row in open_rows:
            cursor = connection.execute(
                """
                UPDATE requests
                SET status='CANCELLED', reviewed_by=?, reviewed_at=?, review_note=?
                WHERE request_id=? AND status=?
                """,
                (owner_name, now, note, row["request_id"], row["status"]),
            )
            if cursor.rowcount != 1:
                return jsonify({
                    "status": "CONFLICT",
                    "message": (
                        "This request changed while it was being cancelled. "
                        "Refresh and try again."
                    ),
                }), 409
            connection.execute(
                """
                INSERT INTO history
                    (request_id, old_status, new_status, changed_by, changed_at, note)
                VALUES (?, ?, 'CANCELLED', ?, ?, ?)
                """,
                (row["request_id"], row["status"], owner_name, now, note),
            )
            cancelled_ids.append(row["request_id"])

        if group is not None:
            connection.execute(
                """
                UPDATE request_groups
                SET status='CANCELLED', reviewed_by=?, reviewed_at=?, review_note=?
                WHERE group_id=?
                """,
                (owner_name, now, note, group_id),
            )
            notify_data = {
                "request_id": group_id,
                "request_group_id": group_id,
                "created_by_user_id": group["created_by_user_id"],
                "assigned_operator_user_id": group["assigned_operator_user_id"],
            }
            entity_type = "REQUEST_GROUP"
            action_code = "REQUEST_GROUP_CANCELLED"
            title = "Request cancelled by Owner"
            message = (
                f"Request {group_id} ({len(cancelled_ids)} process(es)) "
                f"was cancelled by {owner_name}: {note}"
            )
        else:
            notify_data = dict(open_rows[0])
            entity_type = "REQUEST"
            action_code = "REQUEST_CANCELLED"
            title = "Request cancelled by Owner"
            message = f"Request {group_id} was cancelled by {owner_name}: {note}"

        notify_request_participants(
            connection,
            notify_data,
            action_code,
            title,
            message,
            exclude_user_id=current_user.user_id,
            created_at=now,
        )
        record_audit(
            connection,
            current_user.user_id,
            action_code,
            entity_type,
            group_id,
            {"requestIds": cancelled_ids, "note": note},
            now,
        )
        connection.commit()

    return jsonify({
        "status": "CANCELLED",
        "groupId": group_id if group is not None else None,
        "requestIds": cancelled_ids,
    }), 200


@request_blueprint.post("/api/request-groups/<string:group_id>/due-date")
@require_role("OWNER")
def update_request_group_due_date(group_id):
    payload = request.get_json(silent=True) or {}
    due_date = str(payload.get("dueDate") or "").strip()
    note = str(payload.get("note") or "").strip()
    try:
        if len(due_date) != 10:
            raise ValueError("Invalid date length")
        datetime.strptime(due_date, "%Y-%m-%d")
    except ValueError:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Enter a valid Completed Date (YYYY-MM-DD).",
        }), 400
    if len(note) > 500:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A reason cannot exceed 500 characters.",
        }), 400

    now = utc_now_text()
    owner_name = current_user_display_name()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group, rows = _load_group_or_standalone_rows(connection, group_id)
        if not rows:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        owner_id = (
            group["created_by_user_id"]
            if group is not None
            else rows[0]["created_by_user_id"]
        )
        if not owner_can_access(owner_id):
            return forbidden_other_owner_response()
        open_rows = [
            row for row in rows
            if row["status"] in OPEN_REQUEST_STATUSES
        ]
        if not open_rows:
            return jsonify({
                "status": "CONFLICT",
                "message": "Only open requests can have their Completed Date updated.",
            }), 409

        current_due = (
            group["due_date"] if group is not None else open_rows[0]["due_date"]
        ) or ""
        if current_due == due_date and all(
            (row["due_date"] or "") == due_date for row in open_rows
        ):
            return jsonify({
                "status": "NO_CHANGE",
                "message": "The request already has that Completed Date.",
            }), 409

        updated_ids = []
        for row in open_rows:
            old_due = row["due_date"] or "None"
            connection.execute(
                "UPDATE requests SET due_date=? WHERE request_id=?",
                (due_date, row["request_id"]),
            )
            history_note = f"Completed Date updated from {old_due} to {due_date}."
            if note:
                history_note += f" Reason: {note}"
            connection.execute(
                """
                INSERT INTO history
                    (request_id, old_status, new_status, changed_by, changed_at, note)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    row["request_id"],
                    row["status"],
                    row["status"],
                    owner_name,
                    now,
                    history_note,
                ),
            )
            updated_ids.append(row["request_id"])

        if group is not None:
            connection.execute(
                "UPDATE request_groups SET due_date=? WHERE group_id=?",
                (due_date, group_id),
            )
            notify_data = {
                "request_id": group_id,
                "request_group_id": group_id,
                "created_by_user_id": group["created_by_user_id"],
                "assigned_operator_user_id": group["assigned_operator_user_id"],
            }
            entity_type = "REQUEST_GROUP"
            action_code = "REQUEST_GROUP_DUE_DATE_UPDATED"
        else:
            notify_data = dict(open_rows[0])
            entity_type = "REQUEST"
            action_code = "REQUEST_DUE_DATE_UPDATED"

        message = f"{group_id} Completed Date updated to {due_date}."
        if note:
            message += f" Reason: {note}"
        notify_request_participants(
            connection,
            notify_data,
            "REQUEST_DUE_DATE_UPDATED",
            "Request Completed Date updated",
            message,
            exclude_user_id=current_user.user_id,
            created_at=now,
        )
        record_audit(
            connection,
            current_user.user_id,
            action_code,
            entity_type,
            group_id,
            {"dueDate": due_date, "requestIds": updated_ids, "note": note},
            now,
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "dueDate": due_date,
        "groupId": group_id if group is not None else None,
        "requestIds": updated_ids,
    }), 200


@request_blueprint.post(
    "/api/requests/<string:request_id>/complete-without-excel"
)
@require_role("OPERATOR", "ADMIN")
def complete_request_without_excel(request_id):
    now = utc_now_text()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        request_row = connection.execute(
            """
            SELECT r.*, p.requires_excel
            FROM requests AS r
            LEFT JOIN request_group_processes AS p
              ON p.request_id = r.request_id
            WHERE r.request_id=?
            """,
            (request_id,),
        ).fetchone()
        if request_row is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        if current_user.approved_role == "OPERATOR":
            assigned = (
                operator_assigned_to_group(
                    connection,
                    request_row["request_group_id"],
                    current_user.user_id,
                )
                if request_row["request_group_id"]
                else operator_assigned_to_request(
                    connection,
                    dict(request_row),
                    current_user.user_id,
                )
            )
            if not assigned:
                return jsonify({
                    "status": "FORBIDDEN",
                    "message": "This request is assigned to another Operator.",
                }), 403
        if request_row["request_group_id"]:
            return jsonify({
                "status": "CONFLICT",
                "message": "Use Submit Request to submit the entire Request.",
            }), 409
        if request_row["requires_excel"] != 0:
            return jsonify({
                "status": "CONFLICT",
                "message": "This process requires an Excel workbook.",
            }), 409
        if request_row["status"] not in ("PENDING_REQUEST", "REJECTED"):
            return jsonify({
                "status": "CONFLICT",
                "message": "This process is not waiting for Operator completion.",
            }), 409
        cursor = connection.execute(
            """
            UPDATE requests
            SET status='PENDING_REVIEW'
            WHERE request_id=? AND status=?
            """,
            (request_id, request_row["status"]),
        )
        if cursor.rowcount != 1:
            return jsonify({
                "status": "CONFLICT",
                "message": "This process was updated by someone else. Refresh it.",
            }), 409
        connection.execute(
            """
            INSERT INTO history
                (request_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (?, ?, 'PENDING_REVIEW', ?, ?, ?)
            """,
            (
                request_id,
                request_row["status"],
                current_user.display_name,
                now,
                "Completed without Excel; workbook not required.",
            ),
        )
        group_id = request_row["request_group_id"]
        if group_id:
            group = connection.execute(
                "SELECT * FROM request_groups WHERE group_id=?",
                (group_id,),
            ).fetchone()
            remaining = connection.execute(
                """
                SELECT COUNT(*)
                FROM request_group_processes AS p
                JOIN requests AS r ON r.request_id=p.request_id
                WHERE p.group_id=?
                  AND r.status NOT IN ('PENDING_REVIEW', 'APPROVED', 'REJECTED')
                """,
                (group_id,),
            ).fetchone()[0]
            if group is not None and remaining == 0:
                connection.execute(
                    "UPDATE request_groups SET status='PENDING_REVIEW' WHERE group_id=?",
                    (group_id,),
                )
                notify_request_participants(
                    connection,
                    {
                        "request_id": group_id,
                        "request_group_id": group_id,
                        "created_by_user_id": group["created_by_user_id"],
                        "assigned_operator_user_id": group["assigned_operator_user_id"],
                    },
                    "REQUEST_GROUP_PENDING_REVIEW",
                    "Request ready for review",
                    f"Request {group_id} has all processes ready for review.",
                    exclude_user_id=current_user.user_id,
                    created_at=now,
                )
            elif group is not None:
                notify_request_participants(
                    connection,
                    {
                        "request_id": group_id,
                        "request_group_id": group_id,
                        "created_by_user_id": group["created_by_user_id"],
                    },
                    "REQUEST_GROUP_PENDING_REVIEW",
                    "Process ready for review",
                    (
                        f"Request {group_id}: {request_row['process_name']} "
                        "was completed without Excel and is ready for review."
                    ),
                    exclude_user_id=current_user.user_id,
                    include_operator=False,
                    created_at=now,
                )
        else:
            notify_request_participants(
                connection,
                dict(request_row),
                "REQUEST_PENDING_REVIEW",
                "Request ready for review",
                (
                    f"Request {request_id} ({request_row['process_name']}) "
                    "was completed without Excel and is ready for review."
                ),
                exclude_user_id=current_user.user_id,
                include_operator=False,
                created_at=now,
            )
        record_audit(
            connection,
            current_user.user_id,
            "REQUEST_COMPLETED_WITHOUT_EXCEL",
            "REQUEST",
            request_id,
            {"groupId": group_id},
            now,
        )
        connection.commit()
    return jsonify({
        "status": "PENDING_REVIEW",
        "requestId": request_id,
        "groupId": group_id,
    }), 200


@request_blueprint.post("/api/request-groups/<string:group_id>/operators")
@require_role("OWNER", "ADMIN")
def update_request_group_operators(group_id):
    payload = request.get_json(silent=True) or {}
    raw_operator_ids = payload.get("operatorUserIds")
    if (
        not isinstance(raw_operator_ids, list)
        or not raw_operator_ids
        or len(raw_operator_ids) > 50
    ):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Select between 1 and 50 active Operators.",
        }), 400

    operator_ids = []
    seen_operator_ids = set()
    for item in raw_operator_ids:
        if isinstance(item, bool) or not isinstance(item, int):
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": "Operator user IDs must be integers.",
            }), 400
        if item not in seen_operator_ids:
            seen_operator_ids.add(item)
            operator_ids.append(item)

    expected_operator_set = None
    if (
        "expectedOperatorUserIds" in payload
        and payload.get("expectedOperatorUserIds") is not None
    ):
        raw_expected = payload.get("expectedOperatorUserIds")
        if not isinstance(raw_expected, list) or any(
            isinstance(item, bool) or not isinstance(item, int)
            for item in raw_expected
        ):
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": "Expected Operator user IDs must be integers.",
            }), 400
        expected_operator_set = set(raw_expected)

    now = utc_now_text()
    actor_name = current_user_display_name()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group = connection.execute(
            "SELECT * FROM request_groups WHERE group_id = ?",
            (group_id,),
        ).fetchone()
        if group is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        if not owner_can_access(group["created_by_user_id"]):
            return forbidden_other_owner_response()

        child_rows = connection.execute(
            """
            SELECT r.*
            FROM request_group_processes AS p
            JOIN requests AS r ON r.request_id = p.request_id
            WHERE p.group_id = ?
            ORDER BY p.process_order
            """,
            (group_id,),
        ).fetchall()
        closed_statuses = {"APPROVED", "CANCELLED"}
        if group["status"] in closed_statuses or (
            child_rows and all(row["status"] in closed_statuses for row in child_rows)
        ):
            return jsonify({
                "status": "CONFLICT",
                "message": "Only open Requests can have their assigned Operators updated.",
            }), 409

        current_rows = connection.execute(
            """
            SELECT operator_user_id, operator_name
            FROM request_group_operators
            WHERE group_id = ?
            ORDER BY operator_name COLLATE NOCASE, operator_user_id
            """,
            (group_id,),
        ).fetchall()
        current_ids = [int(row["operator_user_id"]) for row in current_rows]
        current_set = set(current_ids)
        if expected_operator_set is not None and expected_operator_set != current_set:
            return jsonify({
                "status": "CONFLICT",
                "message": (
                    "The assigned Operators changed on another device. "
                    "Refresh the Request before trying again."
                ),
            }), 409
        if set(operator_ids) == current_set:
            return jsonify({
                "status": "NO_CHANGE",
                "message": "These Operators are already assigned.",
            }), 409

        operator_rows = connection.execute(
            """
            SELECT user_id, username, display_name
            FROM users
            WHERE user_id IN (
                SELECT CAST(value AS INTEGER) FROM json_each(?)
            )
              AND approved_role = 'OPERATOR'
              AND account_status = 'ACTIVE'
              AND is_active = 1
            """,
            (json.dumps(operator_ids),),
        ).fetchall()
        operators_by_id = {int(row["user_id"]): row for row in operator_rows}
        if len(operators_by_id) != len(operator_ids):
            return jsonify({
                "status": "INVALID_OPERATOR",
                "message": "One or more selected Operators are not active.",
            }), 400

        new_names_by_id = {
            op_id: (operators_by_id[op_id]["display_name"] or operators_by_id[op_id]["username"])
            for op_id in operator_ids
        }
        primary_id = operator_ids[0]
        primary_name = new_names_by_id[primary_id]
        old_names_text = ", ".join(
            row["operator_name"] for row in current_rows
        ) or (group["assigned_operator_name"] or "Unassigned")
        new_names_text = ", ".join(new_names_by_id[op_id] for op_id in operator_ids)

        connection.execute(
            "DELETE FROM request_group_operators WHERE group_id = ?",
            (group_id,),
        )
        for op_id in operator_ids:
            connection.execute(
                """
                INSERT INTO request_group_operators
                    (group_id, operator_user_id, operator_name)
                VALUES (?, ?, ?)
                """,
                (group_id, op_id, new_names_by_id[op_id]),
            )
        connection.execute(
            """
            UPDATE request_groups
            SET assigned_operator_user_id = ?, assigned_operator_name = ?
            WHERE group_id = ?
            """,
            (primary_id, primary_name, group_id),
        )
        open_child_ids = {
            row["request_id"]
            for row in child_rows
            if row["status"] not in closed_statuses
        }
        history_note = f"Operators changed: {old_names_text} → {new_names_text}"
        for child in child_rows:
            connection.execute(
                """
                UPDATE requests
                SET assigned_operator_user_id = ?, assigned_operator_name = ?
                WHERE request_id = ?
                """,
                (primary_id, primary_name, child["request_id"]),
            )
            if child["request_id"] in open_child_ids:
                connection.execute(
                    """
                    INSERT INTO history
                        (request_id, old_status, new_status, changed_by, changed_at, note)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        child["request_id"],
                        child["status"],
                        child["status"],
                        actor_name,
                        now,
                        history_note,
                    ),
                )

        record_audit(
            connection,
            current_user.user_id,
            "REQUEST_GROUP_OPERATORS_CHANGED",
            "REQUEST_GROUP",
            group_id,
            {
                "previousOperatorUserIds": current_ids,
                "newOperatorUserIds": operator_ids,
                "previousOperators": old_names_text,
                "newOperators": new_names_text,
            },
            now,
        )
        added_ids = [op_id for op_id in operator_ids if op_id not in current_set]
        removed_ids = [op_id for op_id in current_ids if op_id not in seen_operator_ids]
        for op_id in added_ids:
            if op_id == current_user.user_id:
                continue
            notify_user(
                connection,
                op_id,
                group_id,
                "OPERATOR_REASSIGNED",
                "Assigned to Request",
                f"You were assigned to Request {group_id}.",
                created_at=now,
            )
        for op_id in removed_ids:
            if op_id == current_user.user_id:
                continue
            notify_user(
                connection,
                op_id,
                group_id,
                "OPERATOR_REASSIGNED",
                "Removed from Request",
                f"You were removed from Request {group_id}.",
                created_at=now,
            )
        connection.commit()

    for child in child_rows:
        if child["request_id"] in open_child_ids:
            update_request_assigned_operators(
                child["request_id"],
                operator_ids,
                database_path=database.database_path,
            )

    return jsonify({
        "status": "COMPLETED",
        "message": "Assigned Operators updated.",
        "operatorUserIds": operator_ids,
    }), 200


@request_blueprint.post("/api/request-groups/<string:group_id>/priority")
@require_role("OWNER")
def update_request_group_priority(group_id):
    payload = request.get_json(silent=True) or {}
    priority = str(payload.get("priority") or "").strip().title()
    note = str(payload.get("note") or "").strip()
    if priority not in {"High", "Medium", "Low"}:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Choose a valid Priority (High, Medium, or Low).",
        }), 400
    if len(note) > 500:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A reason cannot exceed 500 characters.",
        }), 400

    expected_priority = payload.get("expectedPriority")
    now = utc_now_text()
    owner_name = current_user_display_name()

    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group, rows = _load_group_or_standalone_rows(connection, group_id)
        if not rows:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        owner_id = (
            group["created_by_user_id"]
            if group is not None
            else rows[0]["created_by_user_id"]
        )
        if not owner_can_access(owner_id):
            return forbidden_other_owner_response()

        open_rows = [row for row in rows if row["status"] in OPEN_REQUEST_STATUSES]
        if not open_rows:
            return jsonify({
                "status": "CONFLICT",
                "message": "Only open requests can have their Priority updated.",
            }), 409

        current_priority = (
            group["priority"] if group is not None else open_rows[0]["priority"]
        ) or ""
        if expected_priority is not None and str(expected_priority).strip() != current_priority:
            return jsonify({
                "status": "CONFLICT",
                "message": "The request Priority changed on another device. Refresh and try again.",
            }), 409
        if current_priority == priority and all(
            (row["priority"] or "") == priority for row in open_rows
        ):
            return jsonify({
                "status": "NO_CHANGE",
                "message": "The request already has that Priority.",
            }), 409

        updated_ids = []
        for row in rows:
            old_priority = row["priority"] or "None"
            connection.execute(
                "UPDATE requests SET priority=? WHERE request_id=?",
                (priority, row["request_id"]),
            )
            if row["status"] in OPEN_REQUEST_STATUSES:
                history_note = f"Priority updated from {old_priority} to {priority}."
                if note:
                    history_note += f" Reason: {note}"
                connection.execute(
                    """
                    INSERT INTO history
                        (request_id, old_status, new_status, changed_by, changed_at, note)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        row["request_id"],
                        row["status"],
                        row["status"],
                        owner_name,
                        now,
                        history_note,
                    ),
                )
                updated_ids.append(row["request_id"])

        if group is not None:
            connection.execute(
                "UPDATE request_groups SET priority=? WHERE group_id=?",
                (priority, group_id),
            )
            notify_data = {
                "request_id": group_id,
                "request_group_id": group_id,
                "created_by_user_id": group["created_by_user_id"],
                "assigned_operator_user_id": group["assigned_operator_user_id"],
            }
            entity_type = "REQUEST_GROUP"
            action_code = "REQUEST_GROUP_PRIORITY_UPDATED"
        else:
            notify_data = dict(open_rows[0])
            entity_type = "REQUEST"
            action_code = "REQUEST_PRIORITY_UPDATED"

        message = f"{group_id} Priority updated from {current_priority or 'None'} to {priority}."
        if note:
            message += f" Reason: {note}"
        notify_request_participants(
            connection,
            notify_data,
            "REQUEST_PRIORITY_UPDATED",
            "Request Priority updated",
            message,
            exclude_user_id=current_user.user_id,
            created_at=now,
        )
        record_audit(
            connection,
            current_user.user_id,
            action_code,
            entity_type,
            group_id,
            {
                "previousPriority": current_priority,
                "priority": priority,
                "requestIds": updated_ids,
                "note": note,
            },
            now,
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": f"Priority updated to {priority}.",
        "groupId": group_id,
        "priority": priority,
        "requestIds": updated_ids,
    }), 200


def _optional_spec_float(raw_value, field_label, data_code):
    text = "" if raw_value is None else str(raw_value).strip()
    if not text:
        return None
    try:
        num = float(text)
    except ValueError as error:
        raise ValueError(f"{field_label} for '{data_code}' must be numeric.") from error
    if not math.isfinite(num):
        raise ValueError(f"{field_label} for '{data_code}' must be a finite number.")
    return num


@request_blueprint.post(
    "/api/request-groups/<string:group_id>/processes/<string:request_id>/specs"
)
@require_role("OWNER")
def update_request_process_specs(group_id, request_id):
    payload = request.get_json(silent=True) or {}
    incoming_items = payload.get("items")
    note = str(payload.get("note") or "").strip()
    if not isinstance(incoming_items, list) or not incoming_items or len(incoming_items) > 100:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Provide between 1 and 100 data items to update specifications.",
        }), 400
    if len(note) > 500:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A reason cannot exceed 500 characters.",
        }), 400

    editable_map = (
        ("SampleSize", "sample_size"),
        ("LSL", "lsl"),
        ("Target", "target"),
        ("USL", "usl"),
        ("ExpectedValue", "expected_value"),
        ("StandardUnit", "standard_unit"),
    )

    normalized_updates = []
    seen_codes = set()
    try:
        for item in incoming_items:
            if not isinstance(item, dict):
                raise ValueError("Each specification entry must be an object.")
            code = str(item.get("DataCode") or item.get("data_code") or "").strip()
            if not code or len(code) > 200:
                raise ValueError("Each specification entry requires a valid Data Code.")
            code_key = code.casefold()
            if code_key in seen_codes:
                raise ValueError(f"Duplicate Data Code '{code}' in specification update.")
            seen_codes.add(code_key)

            cleaned = {}
            for api_key, _ in editable_map:
                if api_key in item:
                    raw = "" if item[api_key] is None else str(item[api_key]).strip()
                    if len(raw) > 200:
                        raise ValueError(f"{api_key} for '{code}' cannot exceed 200 characters.")
                    cleaned[api_key] = raw

            if not cleaned:
                raise ValueError(f"No editable specification fields were provided for '{code}'.")
            lsl_num = _optional_spec_float(cleaned.get("LSL"), "LSL", code) if "LSL" in cleaned else None
            usl_num = _optional_spec_float(cleaned.get("USL"), "USL", code) if "USL" in cleaned else None
            if lsl_num is not None and usl_num is not None and lsl_num > usl_num:
                raise ValueError(f"LSL cannot exceed USL for '{code}'.")
            normalized_updates.append((code, cleaned))
    except ValueError as error:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": str(error),
        }), 400

    now = utc_now_text()
    owner_name = current_user_display_name()

    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group, rows = _load_group_or_standalone_rows(connection, group_id)
        if not rows:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        owner_id = (
            group["created_by_user_id"]
            if group is not None
            else rows[0]["created_by_user_id"]
        )
        if not owner_can_access(owner_id):
            return forbidden_other_owner_response()

        target_row = next(
            (row for row in rows if row["request_id"] == request_id),
            None,
        )
        if target_row is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "The process request was not found in this Request.",
            }), 404
        if target_row["status"] not in OPEN_REQUEST_STATUSES:
            return jsonify({
                "status": "CONFLICT",
                "message": "Specifications can only be edited before a Request is approved or cancelled.",
            }), 409

        existing_rows = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM request_items WHERE request_id = ? ORDER BY id",
                (request_id,),
            ).fetchall()
        ]
        by_code = {
            str(row.get("data_code") or "").strip().casefold(): row
            for row in existing_rows
            if str(row.get("data_code") or "").strip()
        }

        diff_notes = []
        updated_items_by_code = {}
        for code, cleaned in normalized_updates:
            current_item = by_code.get(code.casefold())
            if current_item is None:
                return jsonify({
                    "status": "INVALID_REQUEST",
                    "message": f"Data item '{code}' does not exist in process '{request_id}'.",
                }), 400

            merged_lsl = cleaned.get("LSL", current_item.get("lsl") or "")
            merged_usl = cleaned.get("USL", current_item.get("usl") or "")
            try:
                lsl_num = _optional_spec_float(merged_lsl, "LSL", code)
                usl_num = _optional_spec_float(merged_usl, "USL", code)
                if lsl_num is not None and usl_num is not None and lsl_num > usl_num:
                    raise ValueError(f"LSL cannot exceed USL for '{code}'.")
            except ValueError as error:
                return jsonify({
                    "status": "INVALID_REQUEST",
                    "message": str(error),
                }), 400

            item_changes = []
            for api_key, db_col in editable_map:
                if api_key not in cleaned:
                    continue
                old_val = "" if current_item.get(db_col) is None else str(current_item.get(db_col)).strip()
                new_val = cleaned[api_key]
                if old_val != new_val:
                    item_changes.append(f"{api_key}: {old_val or '-'} → {new_val or '-'}")
                    current_item[db_col] = new_val
            if item_changes:
                diff_notes.append(f"{current_item['data_code']} ({', '.join(item_changes)})")
                connection.execute(
                    """
                    UPDATE request_items
                    SET sample_size=?, lsl=?, target=?, usl=?,
                        expected_value=?, standard_unit=?
                    WHERE id=? AND request_id=?
                    """,
                    (
                        current_item.get("sample_size") or "",
                        current_item.get("lsl") or "",
                        current_item.get("target") or "",
                        current_item.get("usl") or "",
                        current_item.get("expected_value") or "",
                        current_item.get("standard_unit") or "",
                        current_item["id"],
                        request_id,
                    ),
                )
            updated_items_by_code[current_item["data_code"].casefold()] = current_item

        if not diff_notes:
            return jsonify({
                "status": "NO_CHANGE",
                "message": "No specification values were changed.",
            }), 409

        if group is not None:
            gp_row = connection.execute(
                """
                SELECT id, items_json
                FROM request_group_processes
                WHERE group_id=? AND request_id=?
                """,
                (group_id, request_id),
            ).fetchone()
            if gp_row is not None:
                gp_items = json.loads(gp_row["items_json"])
                for gp_item in gp_items:
                    gp_code = str(gp_item.get("DataCode") or "").strip().casefold()
                    updated = updated_items_by_code.get(gp_code)
                    if updated:
                        gp_item["SampleSize"] = updated.get("sample_size") or ""
                        gp_item["LSL"] = updated.get("lsl") or ""
                        gp_item["Target"] = updated.get("target") or ""
                        gp_item["USL"] = updated.get("usl") or ""
                        gp_item["ExpectedValue"] = updated.get("expected_value") or ""
                        gp_item["StandardUnit"] = updated.get("standard_unit") or ""
                connection.execute(
                    "UPDATE request_group_processes SET items_json=? WHERE id=?",
                    (json.dumps(gp_items), gp_row["id"]),
                )

        history_note = "Specifications updated: " + "; ".join(diff_notes)
        if note:
            history_note += f" Reason: {note}"
        connection.execute(
            """
            INSERT INTO history
                (request_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                target_row["status"],
                target_row["status"],
                owner_name,
                now,
                history_note,
            ),
        )
        notify_data = (
            {
                "request_id": group_id,
                "request_group_id": group_id,
                "created_by_user_id": group["created_by_user_id"],
                "assigned_operator_user_id": group["assigned_operator_user_id"],
            }
            if group is not None
            else dict(target_row)
        )
        notify_request_participants(
            connection,
            notify_data,
            "REQUEST_SPECS_UPDATED",
            "Request specifications updated",
            f"Specifications for {target_row['process_name']} in {group_id} were updated.",
            exclude_user_id=current_user.user_id,
            created_at=now,
        )
        record_audit(
            connection,
            current_user.user_id,
            "REQUEST_SPECS_UPDATED",
            "REQUEST",
            request_id,
            {"groupId": group_id, "changes": diff_notes, "note": note},
            now,
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": "Specifications updated successfully.",
        "groupId": group_id,
        "requestId": request_id,
        "updatedCount": len(diff_notes),
    }), 200


@request_blueprint.post(
    "/api/request-groups/<string:group_id>/processes/<string:request_id>/excel-required"
)
@require_role("OWNER")
def update_request_process_excel_required(group_id, request_id):
    payload = request.get_json(silent=True) or {}
    requires_excel = payload.get("requiresExcel")
    if type(requires_excel) is not bool:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "requiresExcel must be true or false.",
        }), 400
    note = str(payload.get("note") or "").strip()
    if len(note) > 500:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A reason cannot exceed 500 characters.",
        }), 400

    now = utc_now_text()
    owner_name = current_user_display_name()

    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group, rows = _load_group_or_standalone_rows(connection, group_id)
        if not rows:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        owner_id = (
            group["created_by_user_id"]
            if group is not None
            else rows[0]["created_by_user_id"]
        )
        if not owner_can_access(owner_id):
            return forbidden_other_owner_response()
        if group is None:
            return jsonify({
                "status": "CONFLICT",
                "message": "Excel file requirement can only be changed on grouped requests.",
            }), 409

        target_row = next(
            (row for row in rows if row["request_id"] == request_id),
            None,
        )
        if target_row is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "The process request was not found in this Request.",
            }), 404
        if target_row["status"] not in OPEN_REQUEST_STATUSES:
            return jsonify({
                "status": "CONFLICT",
                "message": "Excel file requirement cannot be changed after a Request is approved or cancelled.",
            }), 409

        gp_row = connection.execute(
            """
            SELECT id, requires_excel
            FROM request_group_processes
            WHERE group_id=? AND request_id=?
            """,
            (group_id, request_id),
        ).fetchone()
        if gp_row is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "The process record was not found in this Request.",
            }), 404
        if bool(gp_row["requires_excel"]) == requires_excel:
            return jsonify({
                "status": "CONFLICT",
                "message": "Excel file requirement is already set to that value.",
            }), 409

        if target_row["status"] == "PENDING_REVIEW" and requires_excel is True:
            submitted_workbook = connection.execute(
                """
                SELECT 1
                FROM submissions
                WHERE request_id=? AND status='SUBMITTED'
                LIMIT 1
                """,
                (request_id,),
            ).fetchone()
            if submitted_workbook is None:
                return jsonify({
                    "status": "CONFLICT",
                    "message": "Reject the request first before requiring an Excel file on a submitted process with no workbook.",
                }), 409

        connection.execute(
            "UPDATE request_group_processes SET requires_excel=? WHERE id=?",
            (int(requires_excel), gp_row["id"]),
        )
        old_label = "Required" if gp_row["requires_excel"] else "Not required"
        new_label = "Required" if requires_excel else "Not required"
        history_note = f"Excel file requirement updated: {old_label} → {new_label}."
        if note:
            history_note += f" Reason: {note}"
        connection.execute(
            """
            INSERT INTO history
                (request_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                target_row["status"],
                target_row["status"],
                owner_name,
                now,
                history_note,
            ),
        )
        notify_request_participants(
            connection,
            {
                "request_id": group_id,
                "request_group_id": group_id,
                "created_by_user_id": group["created_by_user_id"],
                "assigned_operator_user_id": group["assigned_operator_user_id"],
            },
            "REQUEST_PROCESS_EXCEL_REQUIRED_UPDATED",
            "Excel file requirement updated",
            f"Excel file requirement for {target_row['process_name']} in {group_id} is now {new_label}.",
            exclude_user_id=current_user.user_id,
            created_at=now,
        )
        record_audit(
            connection,
            current_user.user_id,
            "REQUEST_PROCESS_EXCEL_REQUIRED_UPDATED",
            "REQUEST",
            request_id,
            {"groupId": group_id, "requiresExcel": requires_excel, "note": note},
            now,
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "groupId": group_id,
        "requestId": request_id,
        "requiresExcel": requires_excel,
    }), 200


@request_blueprint.post(
    "/api/request-groups/<string:group_id>/processes/<string:request_id>/templates"
)
@require_role("OWNER")
def update_request_process_templates(group_id, request_id):
    payload = request.get_json(silent=True)
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Request payload must be a JSON object.",
        }), 400
    raw_template_ids = payload.get("templateIds")
    if not isinstance(raw_template_ids, list):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "templateIds must be a list.",
        }), 400
    if len(raw_template_ids) > 20:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Select at most 20 templates per process.",
        }), 400
    note = str(payload.get("note") or "").strip()
    if len(note) > 500:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A reason cannot exceed 500 characters.",
        }), 400

    now = utc_now_text()
    owner_name = current_user_display_name()

    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group, rows = _load_group_or_standalone_rows(connection, group_id)
        if not rows:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        owner_id = (
            group["created_by_user_id"]
            if group is not None
            else rows[0]["created_by_user_id"]
        )
        if not owner_can_access(owner_id):
            return forbidden_other_owner_response()

        target_row = next(
            (row for row in rows if row["request_id"] == request_id),
            None,
        )
        if target_row is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "The process request was not found in this Request.",
            }), 404
        if target_row["status"] not in OPEN_REQUEST_STATUSES:
            return jsonify({
                "status": "CONFLICT",
                "message": "Templates cannot be changed after a Request is approved or cancelled.",
            }), 409

        product_code = (
            group["product_code"]
            if group is not None
            else target_row["product_code"]
        )
        process_code = target_row["process_code"]
        proc_group = resolve_group_for_process(process_code)
        allowed_profiles = (proc_group.get("rules") or {}).get("templateProfiles") or []

        selected_template_ids = []
        template_profile = ""
        for raw_tid in raw_template_ids:
            tid = str(raw_tid or "").strip()
            if not tid:
                continue
            tid_upper = tid.upper()
            if get_fixed_template_profile(tid_upper) is not None:
                if tid_upper not in allowed_profiles:
                    return jsonify({
                        "status": "INVALID_REQUEST",
                        "message": f"Template form '{tid_upper}' is not enabled for process '{process_code}'.",
                    }), 400
                if not template_profile:
                    template_profile = tid_upper
                if tid_upper not in selected_template_ids:
                    selected_template_ids.append(tid_upper)
            else:
                try:
                    tpl_meta = load_template_metadata(product_code, process_code, template_id=tid)
                except ValueError:
                    tpl_meta = None
                if tpl_meta is None:
                    return jsonify({
                        "status": "INVALID_REQUEST",
                        "message": f"Selected template '{tid}' does not exist for process '{process_code}'.",
                    }), 400
                if tid not in selected_template_ids:
                    selected_template_ids.append(tid)

        selected_descriptors = _build_selected_templates(
            product_code,
            process_code,
            request_id,
            template_ids=selected_template_ids,
            fallback_profile=template_profile,
        )
        labels_summary = ", ".join(item["label"] for item in selected_descriptors) or "None"
        history_note = f"Process templates updated ({len(selected_descriptors)}): {labels_summary}."
        if note:
            history_note += f" Reason: {note}"
        connection.execute(
            """
            INSERT INTO history
                (request_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                target_row["status"],
                target_row["status"],
                owner_name,
                now,
                history_note,
            ),
        )
        notify_target = (
            {
                "request_id": group_id,
                "request_group_id": group_id,
                "created_by_user_id": group["created_by_user_id"],
                "assigned_operator_user_id": group["assigned_operator_user_id"],
            }
            if group is not None
            else dict(target_row)
        )
        notify_request_participants(
            connection,
            notify_target,
            "REQUEST_PROCESS_TEMPLATES_UPDATED",
            "Process templates updated",
            f"Templates for {target_row['process_name']} in {group_id}: {labels_summary}.",
            exclude_user_id=current_user.user_id,
            created_at=now,
        )
        record_audit(
            connection,
            current_user.user_id,
            "REQUEST_PROCESS_TEMPLATES_UPDATED",
            "REQUEST",
            request_id,
            {
                "groupId": group_id,
                "templateIds": selected_template_ids,
                "templateProfile": template_profile,
                "note": note,
            },
            now,
        )
        connection.commit()

    update_request_templates(
        request_id,
        selected_template_ids,
        template_profile=template_profile,
        database_path=database.database_path,
    )
    if group is not None:
        group_meta = load_group_metadata(group_id, database_path=database.database_path)
        updated_profiles = dict(group_meta.get("processProfiles") or {})
        if template_profile:
            updated_profiles[process_code] = template_profile
        else:
            updated_profiles.pop(process_code, None)
        save_group_metadata(
            group_id,
            laserscribe=group_meta.get("laserscribe") or "",
            extra_fields=group_meta.get("extraFields"),
            process_profiles=updated_profiles,
            field_labels=group_meta.get("fieldLabels"),
            operator_note=group_meta.get("operatorNote") or "",
            database_path=database.database_path,
        )

    return jsonify({
        "status": "COMPLETED",
        "groupId": group_id,
        "requestId": request_id,
        "selectedTemplates": selected_descriptors,
    }), 200


@request_blueprint.post(
    "/api/request-groups/<string:group_id>/processes/<string:request_id>/operator-note"
)
@require_role("OPERATOR")
def add_request_group_operator_note(group_id, request_id):
    payload = request.get_json(silent=True)
    note = payload.get("note") if isinstance(payload, dict) else None
    if not isinstance(note, str) or not 1 <= len(note.strip()) <= 1000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Enter an Operator note of 1 to 1000 characters.",
        }), 400
    user_id = current_user.user_id
    author_name = current_user_display_name()
    now = utc_now_text()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if not operator_assigned_to_group(connection, group_id, user_id):
            return jsonify({
                "status": "FORBIDDEN",
                "message": "Only Operators assigned to this Request can add process notes.",
            }), 403
        process = connection.execute(
            "SELECT 1 FROM request_group_processes WHERE group_id=? AND request_id=?",
            (group_id, request_id),
        ).fetchone()
        if process is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "The process was not found in this Request.",
            }), 404
        notes = add_process_operator_note(
            request_id,
            user_id,
            author_name,
            note.strip(),
            now,
            database_path=database.database_path,
        )
    return jsonify({"operatorNotes": notes}), 201


@request_blueprint.put(
    "/api/request-groups/<string:group_id>/processes/<string:request_id>/operator-note"
)
@require_role("OPERATOR")
def save_request_group_operator_note(group_id, request_id):
    payload = request.get_json(silent=True)
    note = payload.get("note") if isinstance(payload, dict) else None
    if not isinstance(note, str) or not 1 <= len(note.strip()) <= 1000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Enter an Operator note of 1 to 1000 characters.",
        }), 400
    expected_updated_at = payload.get("expectedUpdatedAt")
    if expected_updated_at is not None and not isinstance(expected_updated_at, str):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Invalid note version.",
        }), 400
    note_id = payload.get("noteId")
    if note_id is not None and not isinstance(note_id, str):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Invalid note identifier.",
        }), 400

    user_id = current_user.user_id
    saved_note = {
        "authorUserId": user_id,
        "author": current_user_display_name(),
        "text": note.strip(),
        "updatedAt": utc_now_text(),
    }
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if not operator_assigned_to_group(connection, group_id, user_id):
            return jsonify({
                "status": "FORBIDDEN",
                "message": "Only Operators assigned to this Request can add or edit process notes.",
            }), 403
        process = connection.execute(
            "SELECT 1 FROM request_group_processes WHERE group_id=? AND request_id=?",
            (group_id, request_id),
        ).fetchone()
        if process is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "The process was not found in this Request.",
            }), 404
        notes = save_process_operator_note(
            request_id,
            user_id,
            saved_note,
            expected_updated_at,
            database.database_path,
            note_id=note_id,
        )
    if notes == "FORBIDDEN":
        return jsonify({
            "status": "FORBIDDEN",
            "message": "You can only edit your own process notes.",
        }), 403
    if notes == "NOT_FOUND":
        return jsonify({
            "status": "NOT_FOUND",
            "message": "The requested note was not found.",
        }), 404
    if notes is None:
        return jsonify({
            "status": "CONFLICT",
            "message": "Your note changed. Reopen the Request to see the latest version.",
        }), 409
    return jsonify({"operatorNotes": notes}), 200


@request_blueprint.post(
    "/api/request-groups/<string:group_id>/processes/<string:request_id>/note"
)
@require_role("OWNER")
def update_request_process_note_route(group_id, request_id):
    payload = request.get_json(silent=True)
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Request payload must be a JSON object.",
        }), 400
    note = str(payload.get("note") or "").strip()
    if len(note) > 1000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Process note cannot exceed 1000 characters.",
        }), 400
    mode = str(payload.get("mode") or "").strip().lower()
    if mode not in ("", "add", "edit"):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Process note mode must be add or edit.",
        }), 400
    note_id = str(payload.get("noteId") or "").strip()
    if mode == "add" and not note:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Process note cannot be empty.",
        }), 400

    now = utc_now_text()
    owner_name = current_user_display_name()

    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group, rows = _load_group_or_standalone_rows(connection, group_id)
        if not rows:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        owner_id = (
            group["created_by_user_id"]
            if group is not None
            else rows[0]["created_by_user_id"]
        )
        if not owner_can_access(owner_id):
            return forbidden_other_owner_response()

        target_row = next(
            (row for row in rows if row["request_id"] == request_id),
            None,
        )
        if target_row is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "The process request was not found in this Request.",
            }), 404
        if target_row["status"] not in OPEN_REQUEST_STATUSES:
            return jsonify({
                "status": "CONFLICT",
                "message": "Process note cannot be changed after a Request is approved or cancelled.",
            }), 409

        legacy_author = (
            group["created_by"]
            if group is not None
            else target_row["created_by"]
        ) or ""
        legacy_created_at = (
            group["created_at"]
            if group is not None
            else target_row["created_at"]
        ) or ""
        if mode == "add":
            notes = add_request_process_note(
                request_id,
                current_user.user_id,
                owner_name,
                note,
                now,
                database_path=database.database_path,
                legacy_author=legacy_author,
                legacy_created_at=legacy_created_at,
            )
            history_note = f"Process note added: {note}"
            event_type = "REQUEST_PROCESS_NOTE_ADDED"
            notify_title = "Process note added"
            notify_msg = f"Process note added for {target_row['process_name']} in {group_id}."
        else:
            notes = update_request_process_note(
                request_id,
                note,
                database_path=database.database_path,
                note_id=note_id or None,
                author_user_id=current_user.user_id,
                author_name=owner_name,
                now=now,
                legacy_author=legacy_author,
                legacy_created_at=legacy_created_at,
            )
            if notes == "NOT_FOUND":
                connection.rollback()
                return jsonify({
                    "status": "NOT_FOUND",
                    "message": "Process note was not found.",
                }), 404
            history_note = (
                f"Process note updated: {note}"
                if note
                else "Process note cleared."
            )
            event_type = "REQUEST_PROCESS_NOTE_UPDATED"
            notify_title = "Process note updated"
            notify_msg = f"Process note updated for {target_row['process_name']} in {group_id}."
        connection.execute(
            """
            INSERT INTO history
                (request_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                target_row["status"],
                target_row["status"],
                owner_name,
                now,
                history_note,
            ),
        )
        notify_target = (
            {
                "request_id": group_id,
                "request_group_id": group_id,
                "created_by_user_id": group["created_by_user_id"],
                "assigned_operator_user_id": group["assigned_operator_user_id"],
            }
            if group is not None
            else dict(target_row)
        )
        notify_request_participants(
            connection,
            notify_target,
            event_type,
            notify_title,
            notify_msg,
            exclude_user_id=current_user.user_id,
            created_at=now,
        )
        record_audit(
            connection,
            current_user.user_id,
            event_type,
            "REQUEST",
            request_id,
            {"groupId": group_id, "processNote": note, "mode": mode or "edit", "noteId": note_id or None},
            now,
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "groupId": group_id,
        "requestId": request_id,
        "processNote": notes[0]["text"] if notes else "",
        "processNotes": notes,
    }), 200


@request_blueprint.post(
    "/api/request-groups/<string:group_id>/processes/<string:request_id>/due-date"
)
@require_role("OWNER")
def update_request_process_due_date_route(group_id, request_id):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Request body must be a JSON object.",
        }), 400
    try:
        due_date = _validate_optional_due_date(payload.get("dueDate"))
    except ValueError:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Enter a valid Due Date (YYYY-MM-DD).",
        }), 400
    note = str(payload.get("note") or "").strip()
    if len(note) > 500:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A reason cannot exceed 500 characters.",
        }), 400

    now = utc_now_text()
    owner_name = current_user_display_name()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group, rows = _load_group_or_standalone_rows(connection, group_id)
        if not rows:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        owner_id = (
            group["created_by_user_id"]
            if group is not None
            else rows[0]["created_by_user_id"]
        )
        if not owner_can_access(owner_id):
            return forbidden_other_owner_response()
        target_row = next(
            (row for row in rows if row["request_id"] == request_id),
            None,
        )
        if target_row is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Process was not found in this request.",
            }), 404
        if target_row["status"] not in OPEN_REQUEST_STATUSES:
            return jsonify({
                "status": "CONFLICT",
                "message": "Due Date cannot be changed after a Process is approved or cancelled.",
            }), 409

        old_due = target_row["due_date"] or ""
        if old_due == due_date:
            return jsonify({
                "status": "NO_CHANGE",
                "message": "The process already has that Due Date.",
            }), 409

        connection.execute(
            "UPDATE requests SET due_date=? WHERE request_id=?",
            (due_date, request_id),
        )
        group_due_date = (
            _sync_group_due_date(connection, group_id)
            if group is not None
            else due_date
        )
        old_label = old_due or "Not set"
        new_label = due_date or "Not set"
        history_note = (
            f"Due Date for {target_row['process_name']} updated from "
            f"{old_label} to {new_label}."
        )
        if note:
            history_note += f" Reason: {note}"
        connection.execute(
            """
            INSERT INTO history
                (request_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                target_row["status"],
                target_row["status"],
                owner_name,
                now,
                history_note,
            ),
        )
        notify_target = (
            {
                "request_id": group_id,
                "request_group_id": group_id,
                "created_by_user_id": group["created_by_user_id"],
                "assigned_operator_user_id": group["assigned_operator_user_id"],
            }
            if group is not None
            else dict(target_row)
        )
        message = (
            f"{group_id} · {target_row['process_name']} Due Date updated to "
            f"{new_label}."
        )
        if note:
            message += f" Reason: {note}"
        notify_request_participants(
            connection,
            notify_target,
            "REQUEST_DUE_DATE_UPDATED",
            "Process Due Date updated",
            message,
            exclude_user_id=current_user.user_id,
            created_at=now,
        )
        record_audit(
            connection,
            current_user.user_id,
            "REQUEST_PROCESS_DUE_DATE_UPDATED",
            "REQUEST",
            request_id,
            {
                "groupId": group_id if group is not None else None,
                "dueDate": due_date,
                "groupDueDate": group_due_date,
                "note": note,
            },
            now,
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "requestId": request_id,
        "dueDate": due_date,
        "groupId": group_id if group is not None else None,
        "groupDueDate": group_due_date,
    }), 200


@request_blueprint.post(
    "/api/request-groups/<string:group_id>/processes/<string:request_id>/priority"
)
@require_role("OWNER")
def update_request_process_priority_route(group_id, request_id):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Request body must be a JSON object.",
        }), 400
    priority = str(payload.get("priority") or "").strip().title()
    if priority not in _PRIORITY_RANK:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Select High, Medium, or Low priority.",
        }), 400
    note = str(payload.get("note") or "").strip()
    if len(note) > 500:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A reason cannot exceed 500 characters.",
        }), 400

    now = utc_now_text()
    owner_name = current_user_display_name()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group, rows = _load_group_or_standalone_rows(connection, group_id)
        if not rows:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        owner_id = (
            group["created_by_user_id"]
            if group is not None
            else rows[0]["created_by_user_id"]
        )
        if not owner_can_access(owner_id):
            return forbidden_other_owner_response()
        target_row = next(
            (row for row in rows if row["request_id"] == request_id),
            None,
        )
        if target_row is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Process was not found in this request.",
            }), 404
        if target_row["status"] not in OPEN_REQUEST_STATUSES:
            return jsonify({
                "status": "CONFLICT",
                "message": "Priority cannot be changed after a Process is approved or cancelled.",
            }), 409

        old_priority = target_row["priority"] or "Not set"
        if old_priority == priority:
            return jsonify({
                "status": "NO_CHANGE",
                "message": "The process already has that priority.",
            }), 409

        connection.execute(
            "UPDATE requests SET priority=? WHERE request_id=?",
            (priority, request_id),
        )
        group_priority = (
            _sync_group_priority(connection, group_id)
            if group is not None
            else priority
        )
        history_note = (
            f"Priority for {target_row['process_name']} changed from "
            f"{old_priority} to {priority}."
        )
        if note:
            history_note += f" Reason: {note}"
        connection.execute(
            """
            INSERT INTO history
                (request_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                target_row["status"],
                target_row["status"],
                owner_name,
                now,
                history_note,
            ),
        )
        notify_target = (
            {
                "request_id": group_id,
                "request_group_id": group_id,
                "created_by_user_id": group["created_by_user_id"],
                "assigned_operator_user_id": group["assigned_operator_user_id"],
            }
            if group is not None
            else dict(target_row)
        )
        message = f"{group_id} · {target_row['process_name']} Priority updated to {priority}."
        if note:
            message += f" Reason: {note}"
        notify_request_participants(
            connection,
            notify_target,
            "REQUEST_PRIORITY_UPDATED",
            "Process priority updated",
            message,
            exclude_user_id=current_user.user_id,
            created_at=now,
        )
        record_audit(
            connection,
            current_user.user_id,
            "REQUEST_PROCESS_PRIORITY_UPDATED",
            "REQUEST",
            request_id,
            {
                "groupId": group_id if group is not None else None,
                "priority": priority,
                "groupPriority": group_priority,
                "note": note,
            },
            now,
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "requestId": request_id,
        "priority": priority,
        "groupId": group_id if group is not None else None,
        "groupPriority": group_priority,
    }), 200


@request_blueprint.post(
    "/api/request-groups/<string:group_id>/processes/<string:request_id>/operators"
)
@require_role("OWNER")
def update_request_process_operators_route(group_id, request_id):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Request body must be a JSON object.",
        }), 400
    raw_operator_ids = payload.get("assignedOperatorUserIds")
    if not isinstance(raw_operator_ids, list) or not raw_operator_ids or len(raw_operator_ids) > 20:
        return jsonify({
            "status": "INVALID_OPERATOR",
            "message": "Select between one and twenty Operators.",
        }), 400
    try:
        operator_ids = list(dict.fromkeys(
            int(v) if not isinstance(v, bool) else int("bad")
            for v in raw_operator_ids
        ))
    except (TypeError, ValueError):
        return jsonify({
            "status": "INVALID_OPERATOR",
            "message": "The selected Operator list is invalid.",
        }), 400

    now = utc_now_text()
    owner_name = current_user_display_name()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        group, rows = _load_group_or_standalone_rows(connection, group_id)
        if not rows:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404
        owner_id = (
            group["created_by_user_id"]
            if group is not None
            else rows[0]["created_by_user_id"]
        )
        if not owner_can_access(owner_id):
            return forbidden_other_owner_response()
        target_row = next(
            (row for row in rows if row["request_id"] == request_id),
            None,
        )
        if target_row is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Process was not found in this request.",
            }), 404
        if target_row["status"] not in OPEN_REQUEST_STATUSES:
            return jsonify({
                "status": "CONFLICT",
                "message": "Operators cannot be changed after a Process is approved or cancelled.",
            }), 409

        operators = connection.execute(
            """
            SELECT user_id, username, display_name
            FROM users
            WHERE user_id IN (SELECT CAST(value AS INTEGER) FROM json_each(?))
              AND approved_role = 'OPERATOR'
              AND account_status = 'ACTIVE'
              AND is_active = 1
            ORDER BY user_id
            """,
            (json.dumps(operator_ids),),
        ).fetchall()
        operators_by_id = {row["user_id"]: row for row in operators}
        if len(operators_by_id) != len(operator_ids):
            return jsonify({
                "status": "INVALID_OPERATOR",
                "message": "One or more selected Operators are not active.",
            }), 400

        operator_names = [
            operators_by_id[oid]["display_name"] or operators_by_id[oid]["username"]
            for oid in operator_ids
        ]
        joined_names = ", ".join(operator_names)
        connection.execute(
            """
            UPDATE requests
            SET assigned_operator_user_id=?, assigned_operator_name=?
            WHERE request_id=?
            """,
            (operator_ids[0], joined_names, request_id),
        )
        connection.execute(
            """
            INSERT INTO history
                (request_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                target_row["status"],
                target_row["status"],
                owner_name,
                now,
                f"Assigned Operators for {target_row['process_name']} updated to {joined_names}.",
            ),
        )
        if group is not None:
            _sync_group_operators(
                connection,
                group_id,
                db_path=database.database_path,
                override_operators={request_id: operator_ids},
            )
            notify_target = {
                "request_id": group_id,
                "request_group_id": group_id,
                "created_by_user_id": group["created_by_user_id"],
                "assigned_operator_user_id": operator_ids[0],
            }
        else:
            notify_target = {
                **dict(target_row),
                "assigned_operator_user_id": operator_ids[0],
            }
        notify_request_participants(
            connection,
            notify_target,
            "REQUEST_OPERATORS_UPDATED",
            "Process operators updated",
            f"{group_id} · {target_row['process_name']} assigned to {joined_names}.",
            exclude_user_id=current_user.user_id,
            created_at=now,
        )
        record_audit(
            connection,
            current_user.user_id,
            "REQUEST_PROCESS_OPERATORS_UPDATED",
            "REQUEST",
            request_id,
            {
                "groupId": group_id if group is not None else None,
                "assignedOperatorUserIds": operator_ids,
                "assignedOperators": operator_names,
            },
            now,
        )
        connection.commit()

    update_request_assigned_operators(
        request_id,
        operator_ids,
        database_path=database.database_path,
    )

    return jsonify({
        "status": "COMPLETED",
        "requestId": request_id,
        "assignedOperatorUserIds": operator_ids,
        "assignedOperators": joined_names,
    }), 200
