from flask import jsonify, request
from flask_login import current_user
from app.decorators import require_role
from src.activity import (
    notify_request_participants,
    operator_assigned_to_request,
    record_audit,
    utc_now_text,
)
from app.routes.requests import (
    current_user_display_name,
    database,
    forbidden_other_owner_response,
    operator_owns_request,
    owner_owns_request_in_connection,
    record_request_activity,
    request_blueprint,
    request_engine,
)
from src.request_engine import RequestConflictError

@request_blueprint.get(
    "/api/operators"
)
@require_role("OWNER", "ADMIN")
def list_active_operators():
    """
    Return Operator accounts that:
    - Were approved as OPERATOR.
    - Have ACTIVE account status.
    - Are enabled.
    """

    with database.connect() as connection:
        operator_rows = connection.execute(
            """
            SELECT
                user_id,
                username,
                display_name
            FROM users
            WHERE approved_role = 'OPERATOR'
              AND account_status = 'ACTIVE'
              AND is_active = 1
            ORDER BY
                display_name COLLATE NOCASE,
                username COLLATE NOCASE
            """
        ).fetchall()

    return jsonify({
        "status": "COMPLETED",
        "operators": [
            dict(operator_row)
            for operator_row
            in operator_rows
        ],
    }), 200
@request_blueprint.get(
    "/api/requests"
)
@require_role("ADMIN", "OWNER", "OPERATOR")
def list_requests():
    """
    Owner and Admin can view requests normally.

    Operator can only view requests assigned to
    the current Operator account.
    """

    product_code = request.args.get(
        "product",
        "",
    ).strip()

    status = request.args.get(
        "status",
        "",
    ).strip().upper()

    rows = request_engine.list(
        product=product_code,
        status=status,
    )

    if (
        current_user.approved_role
        != "ADMIN"
    ):
        rows = [
            row
            for row in rows
            if operator_owns_request(row)
        ]

    return jsonify(rows), 200


@request_blueprint.get("/api/request-counts")
@require_role("ADMIN", "OWNER", "OPERATOR")
def request_counts():
    role = current_user.approved_role
    user_id = current_user.user_id
    with database.connect() as connection:
        if role == "OPERATOR":
            counts, total = _operator_request_counts(connection, user_id)
            return jsonify({
                "status": "COMPLETED",
                "counts": counts,
                "total": total,
            }), 200
        rows = connection.execute(
            """
                SELECT r.status,
                       COUNT(DISTINCT COALESCE(r.request_group_id, r.request_id)) AS count
                FROM requests AS r
                WHERE (
                    ? != 'OPERATOR'
                    OR (
                        r.request_group_id IS NOT NULL
                        AND EXISTS (
                            SELECT 1
                            FROM request_group_operators AS assigned_operator
                            WHERE assigned_operator.group_id = r.request_group_id
                              AND assigned_operator.operator_user_id = ?
                        )
                    )
                    OR (
                        (
                            r.request_group_id IS NULL
                            OR NOT EXISTS (
                                SELECT 1
                                FROM request_group_operators AS assigned_operator
                                WHERE assigned_operator.group_id = r.request_group_id
                            )
                        )
                        AND r.assigned_operator_user_id = ?
                    )
                )
                  AND (
                      ? != 'OWNER'
                      OR r.created_by_user_id = ?
                  )
                  AND NOT EXISTS (
                      SELECT 1
                      FROM request_tab_reads AS seen
                      WHERE seen.user_id = ?
                        AND seen.tab_key = r.status
                        AND seen.request_id = r.request_id
                  )
                GROUP BY r.status
                """,
            (role, user_id, user_id, role, user_id, user_id),
        ).fetchall()
        total = connection.execute(
            """
                SELECT COUNT(DISTINCT COALESCE(r.request_group_id, r.request_id)) AS count
                FROM requests AS r
                WHERE (
                    ? != 'OPERATOR'
                    OR (
                        r.request_group_id IS NOT NULL
                        AND EXISTS (
                            SELECT 1
                            FROM request_group_operators AS assigned_operator
                            WHERE assigned_operator.group_id = r.request_group_id
                              AND assigned_operator.operator_user_id = ?
                        )
                    )
                    OR (
                        (
                            r.request_group_id IS NULL
                            OR NOT EXISTS (
                                SELECT 1
                                FROM request_group_operators AS assigned_operator
                                WHERE assigned_operator.group_id = r.request_group_id
                            )
                        )
                        AND r.assigned_operator_user_id = ?
                    )
                )
                  AND (
                      ? != 'OWNER'
                      OR r.created_by_user_id = ?
                  )
                  AND NOT EXISTS (
                      SELECT 1
                      FROM request_tab_reads AS seen
                      WHERE seen.user_id = ?
                        AND seen.tab_key = 'TOTAL'
                        AND seen.request_id = r.request_id
                  )
                """,
            (role, user_id, user_id, role, user_id, user_id),
        ).fetchone()["count"]

    counts = {row["status"]: row["count"] for row in rows}
    return jsonify({
        "status": "COMPLETED",
        "counts": counts,
        "total": total,
    }), 200


def _operator_assigned_groups(connection, user_id):
    rows = connection.execute(
        """
        SELECT r.request_id,
               r.request_group_id,
               r.status,
               r.assigned_operator_user_id,
               g.status AS group_status,
               EXISTS (
                   SELECT 1
                   FROM request_tab_reads AS seen
                   WHERE seen.user_id = ?
                     AND seen.tab_key = r.status
                     AND seen.request_id = r.request_id
               ) AS status_read,
               EXISTS (
                   SELECT 1
                   FROM request_tab_reads AS seen
                   WHERE seen.user_id = ?
                     AND seen.tab_key = 'TOTAL'
                     AND seen.request_id = r.request_id
               ) AS total_read
        FROM requests AS r
        LEFT JOIN request_groups AS g
          ON g.group_id = r.request_group_id
        """,
        (user_id, user_id),
    ).fetchall()
    grouped = {}
    for row in rows:
        item = dict(row)
        if operator_assigned_to_request(connection, item, user_id):
            group_key = item["request_group_id"] or item["request_id"]
            grouped.setdefault(group_key, []).append(item)
    return grouped


def _operator_row_matches_tab(row_status, group_status, my_statuses, tab_key):
    if tab_key == "TOTAL":
        return True
    if row_status != tab_key:
        return False
    if row_status in ("PENDING_REQUEST", "REJECTED") and group_status in ("APPROVED", "CANCELLED"):
        return False
    if row_status == "PENDING_REVIEW" and my_statuses.intersection({"PENDING_REQUEST", "REJECTED"}):
        return False
    return True


def _operator_request_counts(connection, user_id):
    grouped = _operator_assigned_groups(connection, user_id)
    status_groups = {}
    unread_total_groups = set()
    for group_key, group_rows in grouped.items():
        group_status = group_rows[0]["group_status"] or group_rows[0]["status"]
        my_statuses = {item["status"] for item in group_rows}
        for item in group_rows:
            if not item["total_read"]:
                unread_total_groups.add(group_key)
            row_status = item["status"]
            if (
                _operator_row_matches_tab(row_status, group_status, my_statuses, row_status)
                and not item["status_read"]
            ):
                status_groups.setdefault(row_status, set()).add(group_key)

    counts = {row_status: len(group_ids) for row_status, group_ids in status_groups.items()}
    return counts, len(unread_total_groups)


ALLOWED_TAB_KEYS = frozenset({
    "TOTAL",
    "PENDING_REQUEST",
    "ASSIGNED",
    "PENDING_REVIEW",
    "APPROVED",
    "REJECTED",
    "CANCELLED",
})


@request_blueprint.post("/api/request-tabs/<string:tab_key>/read")
@require_role("ADMIN", "OWNER", "OPERATOR")
def mark_request_tab_read(tab_key):
    normalized_tab_key = tab_key.strip().upper()
    if normalized_tab_key not in ALLOWED_TAB_KEYS:
        return jsonify({
            "status": "ERROR",
            "message": "Invalid request tab.",
        }), 400

    role = current_user.approved_role
    user_id = current_user.user_id
    now = utc_now_text()
    with database.connect() as connection:
        if role == "OPERATOR":
            grouped = _operator_assigned_groups(connection, user_id)
            rows_to_mark = []
            for group_rows in grouped.values():
                group_status = group_rows[0]["group_status"] or group_rows[0]["status"]
                my_statuses = {item["status"] for item in group_rows}
                for item in group_rows:
                    if _operator_row_matches_tab(
                        item["status"],
                        group_status,
                        my_statuses,
                        normalized_tab_key,
                    ):
                        rows_to_mark.append((
                            user_id,
                            normalized_tab_key,
                            item["request_id"],
                            now,
                        ))
            if rows_to_mark:
                connection.executemany(
                    """
                    INSERT OR IGNORE INTO request_tab_reads
                        (user_id, tab_key, request_id, read_at_utc)
                    VALUES (?, ?, ?, ?)
                    """,
                    rows_to_mark,
                )
        else:
            connection.execute(
                """
                INSERT OR IGNORE INTO request_tab_reads
                    (user_id, tab_key, request_id, read_at_utc)
                SELECT ?, ?, request_id, ?
                FROM requests
                WHERE (? != 'OWNER' OR created_by_user_id = ?)
                  AND (? = 'TOTAL' OR status = ?)
                """,
                (
                    user_id,
                    normalized_tab_key,
                    now,
                    role,
                    user_id,
                    normalized_tab_key,
                    normalized_tab_key,
                ),
            )

    return jsonify({
        "status": "COMPLETED",
        "tab": normalized_tab_key,
    }), 200


@request_blueprint.get(
    "/api/requests/"
    "<string:request_id>"
)
@require_role("ADMIN", "OWNER", "OPERATOR")
def get_request(request_id):
    """
    Get one Request and its requested Data items.

    Operator access is restricted to requests
    assigned to the current Operator account.
    """

    result = request_engine.get(
        request_id
    )

    if result is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": (
                "Request was not found."
            ),
        }), 404

    if not operator_owns_request(
        result
    ):
        if current_user.approved_role == "OWNER":
            return forbidden_other_owner_response()
        return jsonify({
            "status": "FORBIDDEN",
            "message": (
                "This Request is assigned "
                "to another Operator."
            ),
        }), 403

    return jsonify(result), 200


@request_blueprint.post(
    "/api/requests/<string:request_id>/assign-operator"
)
@require_role("OWNER", "ADMIN")
def reassign_operator(request_id):
    payload = request.get_json(silent=True) or {}
    try:
        operator_user_id = int(payload.get("operatorUserId"))
    except (TypeError, ValueError):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Select a valid Operator.",
        }), 400

    now = utc_now_text()
    with database.connect() as connection:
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
        if not owner_owns_request_in_connection(connection, dict(request_row)):
            return forbidden_other_owner_response()
        if request_row["request_group_id"]:
            return jsonify({
                "status": "CONFLICT",
                "message": "Use the Request operator editor.",
            }), 409
        if request_row["status"] in ("APPROVED", "CANCELLED"):
            return jsonify({
                "status": "CONFLICT",
                "message": "Only open requests can be reassigned.",
            }), 409

        expected_operator_id = payload.get("expectedOperatorUserId")
        if (
            "expectedOperatorUserId" in payload
            and str(expected_operator_id or "")
            != str(request_row["assigned_operator_user_id"] or "")
        ):
            return jsonify({
                "status": "CONFLICT",
                "message": (
                    "The assigned Operator changed on another device. "
                    "Refresh the Request before trying again."
                ),
            }), 409

        operator_row = connection.execute(
            """
            SELECT user_id, username, display_name
            FROM users
            WHERE user_id = ?
              AND approved_role = 'OPERATOR'
              AND account_status = 'ACTIVE'
              AND is_active = 1
              AND deleted_at_utc IS NULL
            """,
            (operator_user_id,),
        ).fetchone()
        if operator_row is None:
            return jsonify({
                "status": "INVALID_OPERATOR",
                "message": "The selected Operator is not active.",
            }), 400

        previous_operator_id = request_row["assigned_operator_user_id"]
        previous_operator_name = request_row["assigned_operator_name"] or "Unassigned"
        if previous_operator_id == operator_user_id:
            return jsonify({
                "status": "NO_CHANGE",
                "message": "This Operator is already assigned.",
            }), 409

        operator_name = operator_row["display_name"] or operator_row["username"]
        cursor = connection.execute(
            """
            UPDATE requests
            SET assigned_operator_user_id = ?,
                assigned_operator_name = ?
            WHERE request_id = ?
              AND assigned_operator_user_id IS ?
            """,
            (
                operator_user_id,
                operator_name,
                request_id,
                previous_operator_id,
            ),
        )
        if cursor.rowcount != 1:
            return jsonify({
                "status": "CONFLICT",
                "message": (
                    "The assigned Operator changed on another device. "
                    "Refresh the Request before trying again."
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
            (
                request_id,
                request_row["status"],
                request_row["status"],
                current_user_display_name(),
                now,
                f"Operator reassigned from {previous_operator_name} "
                f"to {operator_name}.",
            ),
        )
        request_data = dict(request_row)
        request_data["assigned_operator_user_id"] = operator_user_id
        request_data["assigned_operator_name"] = operator_name
        record_audit(
            connection,
            current_user.user_id,
            "REQUEST_OPERATOR_REASSIGNED",
            "REQUEST",
            request_id,
            {
                "previousOperatorUserId": previous_operator_id,
                "previousOperator": previous_operator_name,
                "newOperatorUserId": operator_user_id,
                "newOperator": operator_name,
            },
            now,
        )
        notify_request_participants(
            connection,
            request_data,
            "OPERATOR_REASSIGNED",
            "Request Operator changed",
            f"{request_id} is now assigned to {operator_name}.",
            exclude_user_id=current_user.user_id,
            extra_user_ids=(previous_operator_id, operator_user_id),
            created_at=now,
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": f"Request reassigned to {operator_name}.",
    }), 200
@request_blueprint.get(
    "/api/requests/<string:request_id>/timeline"
)
@require_role("ADMIN", "OWNER", "OPERATOR")
def request_timeline(request_id):
    request_data = request_engine.get(request_id)
    if request_data is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Request was not found.",
        }), 404
    if not operator_owns_request(request_data):
        if current_user.approved_role == "OWNER":
            return forbidden_other_owner_response()
        return jsonify({
            "status": "FORBIDDEN",
            "message": "This Request is assigned to another Operator.",
        }), 403
    with database.connect() as connection:
        rows = connection.execute(
            """
            SELECT id, old_status, new_status, changed_by, changed_at, note
            FROM history
            WHERE request_id = ?
            ORDER BY changed_at, id
            """,
            (request_id,),
        ).fetchall()
    return jsonify({
        "status": "COMPLETED",
        "timeline": [dict(row) for row in rows],
    }), 200


@request_blueprint.post(
    "/api/requests/<string:request_id>/notes"
)
@require_role("OWNER")
def add_request_note(request_id):
    payload = request.get_json(silent=True) or {}
    note = str(payload.get("note") or "").strip()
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

    request_data = request_engine.get(request_id)
    if request_data is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Request was not found.",
        }), 404
    if not operator_owns_request(request_data):
        return forbidden_other_owner_response()
    if request_data.get("request_group_id"):
        from app.routes.request_groups import execute_request_group_note

        return execute_request_group_note(
            request_data["request_group_id"],
            note,
        )

    author = current_user_display_name()
    now = utc_now_text()
    with database.connect() as connection:
        connection.execute(
            """
            INSERT INTO history
                (request_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                request_data["status"],
                request_data["status"],
                author,
                now,
                f"Owner note: {note}",
            ),
        )
        connection.commit()

    record_request_activity(
        request_id,
        "REQUEST_NOTE_ADDED",
        "REQUEST_NOTE_ADDED",
        "New request note",
        f"An Owner added a note to {request_id}.",
        {"note": note},
        current_user.user_id,
    )
    return jsonify({
        "status": "COMPLETED",
        "message": "Note added to the request.",
    }), 201


@request_blueprint.post(
    "/api/requests/"
    "<string:request_id>/approve"
)
@require_role("OWNER")
def approve_request(request_id):
    """
    Approve a Request currently in PENDING_REVIEW.
    Admin is not allowed to perform Owner review.
    """

    payload = request.get_json(
        silent=True
    ) or {}

    note = str(
        payload.get(
            "note",
            "",
        )
    ).strip()
    if len(note) > 2000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Review Note cannot exceed 2,000 characters.",
        }), 400

    existing_request = request_engine.get(
        request_id
    )

    if existing_request is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": (
                "Request was not found."
            ),
        }), 404
    if not operator_owns_request(existing_request):
        return forbidden_other_owner_response()
    if existing_request.get("request_group_id"):
        from app.routes.request_groups import execute_request_group_review

        return execute_request_group_review(
            existing_request["request_group_id"],
            "APPROVED",
            note,
        )

    if (
        existing_request["status"]
        != "PENDING_REVIEW"
    ):
        return jsonify({
            "status": "INVALID_STATUS",
            "message": (
                "Only a Pending Review Request "
                "can be approved."
            ),
        }), 409

    try:
        result = request_engine.status(
            rid=request_id,
            new_status="APPROVED",
            user=current_user_display_name(),
            note=note,
            expected_status="PENDING_REVIEW",
        )
    except RequestConflictError as error:
        return jsonify({
            "status": "CONFLICT",
            "message": str(error),
        }), 409

    if result is None:
        return jsonify({
            "status": "UPDATE_FAILED",
            "message": (
                "Unable to approve the Request."
            ),
        }), 409

    record_request_activity(
        request_id,
        "REQUEST_APPROVED",
        "REQUEST_APPROVED",
        "Request approved",
        f"{request_id} was approved by the Project Owner.",
        {"status": "APPROVED", "note": note},
        current_user.user_id,
    )
    return jsonify(result), 200
@request_blueprint.post(
    "/api/requests/"
    "<string:request_id>/reject"
)
@require_role("OWNER")
def reject_request(request_id):
    """
    Reject a Request currently in PENDING_REVIEW.

    Review Note is required. The note is stored
    in requests.review_note so that the assigned
    Operator can view the rejection reason.
    """

    payload = request.get_json(
        silent=True
    ) or {}

    note = str(
        payload.get(
            "note",
            "",
        )
    ).strip()

    if not note:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Review Note is required "
                "for rejection."
            ),
        }), 400
    if len(note) > 2000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Review Note cannot exceed 2,000 characters.",
        }), 400

    existing_request = request_engine.get(
        request_id
    )

    if existing_request is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": (
                "Request was not found."
            ),
        }), 404
    if not operator_owns_request(existing_request):
        return forbidden_other_owner_response()
    if existing_request.get("request_group_id"):
        from app.routes.request_groups import execute_request_group_review

        return execute_request_group_review(
            existing_request["request_group_id"],
            "REJECTED",
            note,
        )

    if (
        existing_request["status"]
        != "PENDING_REVIEW"
    ):
        return jsonify({
            "status": "INVALID_STATUS",
            "message": (
                "Only a Pending Review Request "
                "can be rejected."
            ),
        }), 409

    try:
        result = request_engine.status(
            rid=request_id,
            new_status="REJECTED",
            user=current_user_display_name(),
            note=note,
            expected_status="PENDING_REVIEW",
        )
    except RequestConflictError as error:
        return jsonify({
            "status": "CONFLICT",
            "message": str(error),
        }), 409

    if result is None:
        return jsonify({
            "status": "UPDATE_FAILED",
            "message": (
                "Unable to reject the Request."
            ),
        }), 409

    record_request_activity(
        request_id,
        "REQUEST_REJECTED",
        "REQUEST_REJECTED",
        "Request rejected",
        f"{request_id} was rejected by the Project Owner.",
        {"status": "REJECTED", "note": note},
        current_user.user_id,
    )
    return jsonify(result), 200
