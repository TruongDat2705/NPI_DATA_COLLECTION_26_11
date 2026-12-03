from datetime import datetime
from flask import jsonify, request
from flask_login import current_user
from app.decorators import require_role
from src.database import get_connection
from src.activity import notify_request_participants, record_audit, utc_now_text as activity_utc_now_text
from app.routes.admin import ALLOWED_REQUEST_STATUSES, admin_blueprint, current_admin_name

@admin_blueprint.post("/api/admin/requests/<string:request_id>/status")
@require_role("ADMIN")
def update_request_status(request_id):
    payload = request.get_json(silent=True) or {}
    new_status = str(payload.get("newStatus", "")).strip().upper()
    note = str(payload.get("note", "")).strip()

    if new_status not in ALLOWED_REQUEST_STATUSES:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "The selected Request status is invalid.",
        }), 400

    if not note:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Change Note is required.",
        }), 400
    if len(note) > 2000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Change Note cannot exceed 2,000 characters.",
        }), 400

    now = datetime.now().isoformat(timespec="seconds")
    changed_by = current_admin_name()

    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        request_row = connection.execute(
            "SELECT * FROM requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()

        if request_row is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request was not found.",
            }), 404

        old_status = str(request_row["status"] or "").upper()

        expected_status = payload.get("expectedStatus")
        if (
            expected_status is not None
            and str(expected_status).strip().upper() != old_status
        ):
            return jsonify({
                "status": "CONFLICT",
                "message": (
                    "This Request was updated by someone else. "
                    "Refresh it before trying again."
                ),
                "currentStatus": old_status,
            }), 409

        if old_status == new_status:
            return jsonify({
                "status": "NO_CHANGE",
                "message": "The Request already has the selected status.",
            }), 409

        if request_row["request_group_id"]:
            return _update_request_group_status_in_connection(
                connection,
                request_row["request_group_id"],
                new_status,
                note,
                None,
                changed_by,
                now,
            )

        cursor = connection.execute(
            """
            UPDATE requests
            SET
                status = ?,
                reviewed_by = ?,
                reviewed_at = ?,
                review_note = ?
            WHERE request_id = ?
              AND status = ?
            """,
            (new_status, changed_by, now, note, request_id, old_status),
        )
        if cursor.rowcount != 1:
            return jsonify({
                "status": "CONFLICT",
                "message": (
                    "This Request was updated by someone else. "
                    "Refresh it before trying again."
                ),
            }), 409

        connection.execute(
            """
            INSERT INTO history
            (
                request_id,
                old_status,
                new_status,
                changed_by,
                changed_at,
                note
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (request_id, old_status, new_status, changed_by, now, note),
        )
        request_data = dict(request_row)
        record_audit(
            connection,
            current_user.user_id,
            "ADMIN_REQUEST_STATUS_CHANGED",
            "REQUEST",
            request_id,
            {
                "previousStatus": old_status,
                "newStatus": new_status,
                "note": note,
            },
            activity_utc_now_text(),
        )
        notify_request_participants(
            connection,
            request_data,
            "ADMIN_REQUEST_UPDATED",
            "Request updated by Administrator",
            f"Administrator changed {request_id} from "
            f"{old_status.replace('_', ' ')} to "
            f"{new_status.replace('_', ' ')}.",
            exclude_user_id=current_user.user_id,
        )
        connection.commit()

        updated_request = connection.execute(
            "SELECT * FROM requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()

    return jsonify({
        "status": "COMPLETED",
        "message": (
            f"Request status changed from {old_status} to {new_status}."
        ),
        "request": dict(updated_request),
    }), 200
def _update_request_group_status_in_connection(
    connection,
    group_id,
    new_status,
    note,
    expected_status,
    changed_by,
    now,
):
    group = connection.execute(
        "SELECT * FROM request_groups WHERE group_id=?",
        (group_id,),
    ).fetchone()
    if group is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Request was not found.",
        }), 404
    old_status = str(group["status"] or "").upper()
    if (
        expected_status is not None
        and str(expected_status).strip().upper() != old_status
    ):
        return jsonify({
            "status": "CONFLICT",
            "message": (
                "This Request was updated by someone else. "
                "Refresh it before trying again."
            ),
            "currentStatus": old_status,
        }), 409
    if old_status == new_status:
        return jsonify({
            "status": "NO_CHANGE",
            "message": "The Request already has the selected status.",
        }), 409
    cursor = connection.execute(
        """
        UPDATE request_groups
        SET status=?, reviewed_by=?, reviewed_at=?, review_note=?
        WHERE group_id=? AND status=?
        """,
        (new_status, changed_by, now, note, group_id, old_status),
    )
    if cursor.rowcount != 1:
        return jsonify({
            "status": "CONFLICT",
            "message": (
                "This Request was updated by someone else. "
                "Refresh it before trying again."
            ),
        }), 409
    child_requests = connection.execute(
        "SELECT request_id FROM request_group_processes WHERE group_id=?",
        (group_id,),
    ).fetchall()
    for child in child_requests:
        child_row = connection.execute(
            "SELECT status FROM requests WHERE request_id=?",
            (child["request_id"],),
        ).fetchone()
        if child_row is None:
            continue
        connection.execute(
            """
            UPDATE requests
            SET status=?, reviewed_by=?, reviewed_at=?, review_note=?
            WHERE request_id=?
            """,
            (new_status, changed_by, now, note, child["request_id"]),
        )
        connection.execute(
            """
            INSERT INTO history
                (request_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                child["request_id"],
                child_row["status"],
                new_status,
                changed_by,
                now,
                note,
            ),
        )
    audit_now = activity_utc_now_text()
    record_audit(
        connection,
        current_user.user_id,
        "ADMIN_REQUEST_GROUP_STATUS_CHANGED",
        "REQUEST_GROUP",
        group_id,
        {
            "oldStatus": old_status,
            "newStatus": new_status,
            "note": note,
        },
        audit_now,
    )
    notify_request_participants(
        connection,
        {
            "request_id": group_id,
            "request_group_id": group_id,
            "created_by_user_id": group["created_by_user_id"],
            "assigned_operator_user_id": group["assigned_operator_user_id"],
        },
        "ADMIN_REQUEST_GROUP_STATUS_CHANGED",
        "Request status updated by Administrator",
        (
            f"Request {group_id} status was changed from {old_status} "
            f"to {new_status}. Note: {note}"
        ),
        exclude_user_id=current_user.user_id,
        created_at=audit_now,
    )
    connection.commit()
    return jsonify({
        "status": "COMPLETED",
        "message": "Request status updated.",
    }), 200


@admin_blueprint.post("/api/admin/request-groups/<string:group_id>/status")
@require_role("ADMIN")
def update_request_group_status(group_id):
    payload = request.get_json(silent=True) or {}
    new_status = str(payload.get("newStatus", "")).strip().upper()
    note = str(payload.get("note", "")).strip()
    if new_status not in ALLOWED_REQUEST_STATUSES:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "The selected Request status is invalid.",
        }), 400
    if not note:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Change Note is required.",
        }), 400
    if len(note) > 2000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Change Note cannot exceed 2,000 characters.",
        }), 400
    now = datetime.now().isoformat(timespec="seconds")
    changed_by = current_admin_name()
    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        return _update_request_group_status_in_connection(
            connection,
            group_id,
            new_status,
            note,
            payload.get("expectedStatus"),
            changed_by,
            now,
        )
