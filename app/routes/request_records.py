from flask import jsonify, request
from flask_login import current_user, login_required
from app.decorators import require_role
from src.activity import notify_request_participants, record_audit, utc_now_text
from app.routes.requests import current_user_display_name, database, operator_owns_request, record_request_activity, request_blueprint, request_engine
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
                display_name,
                email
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
@login_required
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
        == "OPERATOR"
    ):
        rows = [
            row
            for row in rows
            if operator_owns_request(row)
        ]

    return jsonify(rows), 200
@request_blueprint.get("/api/request-counts")
@login_required
def request_counts():
    with database.connect() as connection:
        if current_user.approved_role == "OPERATOR":
            visibility = """
                (
                    r.assigned_operator_user_id = ?
                    OR EXISTS (
                        SELECT 1
                        FROM request_group_operators AS assigned_operator
                        WHERE assigned_operator.group_id = r.request_group_id
                          AND assigned_operator.operator_user_id = ?
                    )
                )
            """
            visibility_args = (
                current_user.user_id,
                current_user.user_id,
            )
        else:
            visibility = "1 = 1"
            visibility_args = ()

        rows = connection.execute(
            f"""
                SELECT r.status, COUNT(*) AS count
                FROM requests AS r
                WHERE {visibility}
                  AND NOT EXISTS (
                      SELECT 1
                      FROM request_tab_reads AS seen
                      WHERE seen.user_id = ?
                        AND seen.tab_key = r.status
                        AND seen.request_id = r.request_id
                  )
                GROUP BY r.status
                """,
            (*visibility_args, current_user.user_id),
        ).fetchall()
        total = connection.execute(
            f"""
                SELECT COUNT(*) AS count
                FROM requests AS r
                WHERE {visibility}
                  AND NOT EXISTS (
                      SELECT 1
                      FROM request_tab_reads AS seen
                      WHERE seen.user_id = ?
                        AND seen.tab_key = 'TOTAL'
                        AND seen.request_id = r.request_id
                  )
                """,
                (*visibility_args, current_user.user_id),
            ).fetchone()["count"]

    counts = {row["status"]: row["count"] for row in rows}
    return jsonify({
        "status": "COMPLETED",
        "counts": counts,
        "total": total,
    }), 200
@request_blueprint.post("/api/request-tabs/<string:tab_key>/read")
@login_required
def mark_request_tab_read(tab_key):
    normalized_tab_key = tab_key.strip().upper()
    if normalized_tab_key != "TOTAL" and not normalized_tab_key.replace(
        "_", ""
    ).isalnum():
        return jsonify({
            "status": "ERROR",
            "message": "Invalid request tab.",
        }), 400

    if current_user.approved_role == "OPERATOR":
        visibility = """
            (
                assigned_operator_user_id = ?
                OR request_group_id IN (
                    SELECT group_id
                    FROM request_group_operators
                    WHERE operator_user_id = ?
                )
            )
        """
        visibility_args = (
            current_user.user_id,
            current_user.user_id,
        )
    else:
        visibility = "1 = 1"
        visibility_args = ()

    status_filter = ""
    if normalized_tab_key != "TOTAL":
        status_filter = " AND status = ?"
        visibility_args = (*visibility_args, normalized_tab_key)

    with database.connect() as connection:
        connection.execute(
            f"""
            INSERT OR IGNORE INTO request_tab_reads
                (user_id, tab_key, request_id, read_at_utc)
            SELECT ?, ?, request_id, ?
            FROM requests
            WHERE {visibility}{status_filter}
            """,
            (
                current_user.user_id,
                normalized_tab_key,
                utc_now_text(),
                *visibility_args,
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
@login_required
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
        return jsonify({
            "status": "FORBIDDEN",
            "message": (
                "This Request is assigned "
                "to another Operator."
            ),
        }), 403

    return jsonify(result), 200
@request_blueprint.post(
    "/api/requests"
)
@require_role("OWNER")
def create_request():
    """
    Create a Data Collection Request.

    Only an Owner can create a Request.
    An active, approved Operator must be assigned.
    """

    payload = request.get_json(
        silent=True
    ) or {}

    package_code = str(
        payload.get(
            "packageCode",
            "",
        )
    ).strip()

    product_code = str(
        payload.get(
            "productCode",
            "",
        )
    ).strip()

    process_code = str(
        payload.get(
            "processCode",
            "",
        )
    ).strip()

    product_name = str(
        payload.get(
            "productName",
            "",
        )
    ).strip()

    process_name = str(
        payload.get(
            "processName",
            process_code,
        )
    ).strip()

    lot_id = str(
        payload.get(
            "lotId",
            "",
        )
    ).strip()

    quantity = str(
        payload.get(
            "quantity",
            "",
        )
    ).strip()

    due_date = str(
        payload.get(
            "dueDate",
            "",
        )
    ).strip()

    request_note = str(
        payload.get(
            "note",
            "",
        )
    ).strip()

    items = payload.get(
        "items",
        [],
    )

    if not package_code:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Package Code is required."
            ),
        }), 400

    if not product_code:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Product Code is required."
            ),
        }), 400

    if not process_code:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Process Code is required."
            ),
        }), 400

    if (
        not isinstance(items, list)
        or not items
    ):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "At least one Data item "
                "must be selected."
            ),
        }), 400

    assigned_operator_user_id = (
        payload.get(
            "assignedOperatorUserId"
        )
    )

    if (
        assigned_operator_user_id
        is None
        or assigned_operator_user_id
        == ""
    ):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "An Operator must be assigned "
                "to the Request."
            ),
        }), 400

    try:
        assigned_operator_user_id = int(
            assigned_operator_user_id
        )
    except (TypeError, ValueError):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "The selected Operator is invalid."
            ),
        }), 400

    with database.connect() as connection:
        operator_row = connection.execute(
            """
            SELECT
                user_id,
                username,
                display_name,
                email,
                approved_role,
                account_status,
                is_active
            FROM users
            WHERE user_id = ?
              AND approved_role = 'OPERATOR'
              AND account_status = 'ACTIVE'
              AND is_active = 1
            """,
            (
                assigned_operator_user_id,
            ),
        ).fetchone()

    if operator_row is None:
        return jsonify({
            "status": "INVALID_OPERATOR",
            "message": (
                "The selected Operator does not "
                "exist, is not active, or has not "
                "been approved as an Operator."
            ),
        }), 400

    assigned_operator_name = (
        operator_row["display_name"]
        or operator_row["username"]
    )

    clean_payload = {
        "packageCode": package_code,
        "productCode": product_code,
        "productName": product_name,
        "processCode": process_code,
        "processName": process_name,
        "lotId": lot_id,
        "quantity": quantity,
        "dueDate": due_date,
        "note": request_note,
        "items": items,

        # Do not trust createdBy from frontend.
        "createdBy": (
            current_user_display_name()
        ),
        "createdByUserId": current_user.user_id,

        # Use the Operator verified by backend.
        "assignedOperatorUserId": (
            operator_row["user_id"]
        ),
        "assignedOperatorName": (
            assigned_operator_name
        ),
    }

    result = request_engine.create(
        clean_payload
    )

    now = utc_now_text()
    with database.connect() as connection:
        request_data = connection.execute(
            "SELECT * FROM requests WHERE request_id = ?",
            (result["request_id"],),
        ).fetchone()
        request_data = dict(request_data)
        record_audit(
            connection,
            current_user.user_id,
            "REQUEST_CREATED",
            "REQUEST",
            result["request_id"],
            {
                "status": "PENDING_REQUEST",
                "assignedOperator": assigned_operator_name,
            },
            now,
        )
        notify_request_participants(
            connection,
            request_data,
            "REQUEST_CREATED",
            "New request assigned",
            f"{result['request_id']} has been assigned to you.",
            exclude_user_id=current_user.user_id,
            include_owner=False,
            include_operator=True,
            include_admins=False,
            created_at=now,
        )
        connection.commit()

    return jsonify(result), 201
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
@login_required
def request_timeline(request_id):
    request_data = request_engine.get(request_id)
    if request_data is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Request was not found.",
        }), 404
    if not operator_owns_request(request_data):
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
