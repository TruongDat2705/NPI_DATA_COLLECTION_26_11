from datetime import datetime
import sqlite3
from flask import current_app, jsonify, request
from flask_login import current_user
import json
import uuid
from app.decorators import require_role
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

_LIST_GROUPS_SQL = """
    SELECT g.*,
           COUNT(p.id) AS process_count,
           SUM(CASE WHEN r.status = 'PENDING_REVIEW' THEN 1 ELSE 0 END)
               AS pending_review_process_count,
           SUM(CASE WHEN r.status = 'APPROVED' THEN 1 ELSE 0 END)
               AS approved_process_count,
           GROUP_CONCAT(DISTINCT r.status) AS process_statuses,
           (
               SELECT GROUP_CONCAT(operator_name)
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
        ? != 'OPERATOR'
        OR EXISTS (
            SELECT 1
            FROM request_group_operators AS assigned_operator
            WHERE assigned_operator.group_id = g.group_id
              AND assigned_operator.operator_user_id = ?
        )
    )
      AND (
        ? != 'OWNER'
        OR g.created_by_user_id = ?
    )
    GROUP BY g.group_id
"""

_LIST_GROUPS_BY_PRODUCT_SQL = """
    SELECT g.*,
           COUNT(p.id) AS process_count,
           SUM(CASE WHEN r.status = 'PENDING_REVIEW' THEN 1 ELSE 0 END)
               AS pending_review_process_count,
           SUM(CASE WHEN r.status = 'APPROVED' THEN 1 ELSE 0 END)
               AS approved_process_count,
           GROUP_CONCAT(DISTINCT r.status) AS process_statuses,
           (
               SELECT GROUP_CONCAT(operator_name)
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
        ? != 'OPERATOR'
        OR EXISTS (
            SELECT 1
            FROM request_group_operators AS assigned_operator
            WHERE assigned_operator.group_id = g.group_id
              AND assigned_operator.operator_user_id = ?
        )
    )
      AND (
        ? != 'OWNER'
        OR g.created_by_user_id = ?
    )
    GROUP BY g.group_id
"""

_LIST_STANDALONE_SQL = """
    SELECT r.request_id, r.package_code, r.product_code,
           r.product_name, r.process_code, r.process_name,
           r.lot_id, r.quantity, r.due_date, r.note, r.status,
           r.created_by, r.created_by_user_id, r.created_at,
           r.assigned_operator_user_id, r.assigned_operator_name,
           r.build, r.priority
    FROM requests AS r
    WHERE r.request_group_id IS NULL
      AND (? = '' OR r.status = ?)
      AND (
        ? != 'OPERATOR'
        OR r.assigned_operator_user_id = ?
        OR EXISTS (
            SELECT 1
            FROM request_group_operators AS assigned_operator
            WHERE assigned_operator.group_id = r.request_group_id
              AND assigned_operator.operator_user_id = ?
        )
    )
      AND (
        ? != 'OWNER'
        OR r.created_by_user_id = ?
    )
"""

_LIST_STANDALONE_BY_PRODUCT_SQL = """
    SELECT r.request_id, r.package_code, r.product_code,
           r.product_name, r.process_code, r.process_name,
           r.lot_id, r.quantity, r.due_date, r.note, r.status,
           r.created_by, r.created_by_user_id, r.created_at,
           r.assigned_operator_user_id, r.assigned_operator_name,
           r.build, r.priority
    FROM requests AS r
    WHERE r.request_group_id IS NULL
      AND r.product_code = ?
      AND (? = '' OR r.status = ?)
      AND (
        ? != 'OPERATOR'
        OR r.assigned_operator_user_id = ?
        OR EXISTS (
            SELECT 1
            FROM request_group_operators AS assigned_operator
            WHERE assigned_operator.group_id = r.request_group_id
              AND assigned_operator.operator_user_id = ?
        )
    )
      AND (
        ? != 'OWNER'
        OR r.created_by_user_id = ?
    )
"""


@request_blueprint.get("/api/request-groups")
@require_role("ADMIN", "OWNER", "OPERATOR")
def list_request_groups():
    status = request.args.get("status", "").strip().upper()
    product = request.args.get("product", "").strip()
    role = current_user.approved_role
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
                    role,
                    user_id,
                    role,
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
                    role,
                    user_id,
                    role,
                    user_id,
                ),
            ).fetchall()
        result = []
        for group in groups:
            item = dict(group)
            item["assigned_operators"] = item.pop("assigned_operators") or item.get(
                "assigned_operator_name", ""
            )
            process_statuses = set(
                (item.pop("process_statuses") or "").split(",")
            )
            if item["pending_review_process_count"]:
                item["status"] = "PENDING_REVIEW"
            elif (
                item["status"] == "PENDING_REVIEW"
                and process_statuses == {"APPROVED"}
            ):
                item["status"] = "APPROVED"
            item["is_single_request"] = False
            item["processes"] = [
                dict(row)
                for row in connection.execute(
                    """
                    SELECT process_order, process_code, process_name, request_id
                    FROM request_group_processes
                    WHERE group_id = ?
                    ORDER BY process_order
                    """,
                    (group["group_id"],),
                ).fetchall()
            ]
            result.append(item)
        if product:
            standalone_rows = connection.execute(
                _LIST_STANDALONE_BY_PRODUCT_SQL,
                (product, status, status, role, user_id, user_id, role, user_id),
            ).fetchall()
        else:
            standalone_rows = connection.execute(
                _LIST_STANDALONE_SQL,
                (status, status, role, user_id, user_id, role, user_id),
            ).fetchall()
        for row in standalone_rows:
            request_data = dict(row)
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
                "status": request_data["status"],
                "created_by": request_data.get("created_by"),
                "assigned_operator_name": request_data["assigned_operator_name"],
                "assigned_operators": request_data["assigned_operator_name"],
                "created_at": request_data["created_at"],
                "process_count": 1,
                "approved_process_count": int(
                    request_data["status"] == "APPROVED"
                ),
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
                }],
            })
        result.sort(
            key=lambda item: item.get("created_at") or "",
            reverse=True,
        )
    return jsonify(result), 200
@request_blueprint.get("/api/request-groups/<string:group_id>")
@require_role("ADMIN", "OWNER", "OPERATOR")
def get_request_group(group_id):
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
            if not owner_can_access(request_row["created_by_user_id"]):
                return forbidden_other_owner_response()
            if (
                current_user.approved_role == "OPERATOR"
                and not operator_assigned_to_request(
                    connection,
                    dict(request_row),
                    current_user.user_id,
                )
            ):
                return jsonify({
                    "status": "FORBIDDEN",
                    "message": "This request is assigned to another Operator.",
                }), 403
            request_data = dict(request_row)
            submission_row = connection.execute(
                """
                SELECT submission_id, status, version, original_name,
                       uploaded_by, uploaded_at
                FROM submissions
                WHERE request_id=?
                ORDER BY version DESC
                LIMIT 1
                """,
                (group_id,),
            ).fetchone()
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
                "status": request_data["status"],
                "created_by": request_data["created_by"],
                "assigned_operator_name": request_data["assigned_operator_name"],
                "reviewed_by": request_data.get("reviewed_by"),
                "reviewed_at": request_data.get("reviewed_at"),
                "review_note": request_data.get("review_note"),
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
                    "status": request_data["status"],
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
        if not owner_can_access(group["created_by_user_id"]):
            return forbidden_other_owner_response()
        if (
            current_user.approved_role == "OPERATOR"
            and not operator_assigned_to_group(
                connection,
                group_id,
                current_user.user_id,
            )
        ):
            return jsonify({
                "status": "FORBIDDEN",
                "message": "This request is assigned to another Operator.",
            }), 403
        result = dict(group)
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
        result["processes"] = []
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
            request_row = connection.execute(
                """
                SELECT status, reviewed_by, reviewed_at, review_note
                FROM requests
                WHERE request_id=?
                """,
                (process.get("request_id"),),
            ).fetchone()
            process["status"] = (
                request_row["status"]
                if request_row else result["status"]
            )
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
            submission_row = connection.execute(
                """
                SELECT submission_id, status, version, original_name,
                       uploaded_by, uploaded_at
                FROM submissions
                WHERE request_id=?
                ORDER BY version DESC
                LIMIT 1
                """,
                (process.get("request_id"),),
            ).fetchone()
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
        result["approved_process_count"] = sum(
            process["status"] == "APPROVED"
            for process in result["processes"]
        )
        process_statuses = {
            process["status"] for process in result["processes"]
        }
        if result["pending_review_process_count"]:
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
    if not payload.get("assignedOperatorUserIds") and not payload.get(
        "assignedOperatorUserId"
    ):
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
    build = str(payload.get("build") or "").strip()
    priority = str(payload.get("priority") or "").strip().title()
    allowed_builds = {"Qual", "LAR", "PcZ", "Engineering Build", "DOE"}
    allowed_priorities = {"High", "Medium", "Low"}
    if (
        not build
        or len(build) > 80
        or (build not in allowed_builds and build.casefold() == "other")
        or priority not in allowed_priorities
    ):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Choose a valid Build and Priority.",
        }), 400
    raw_operator_ids = payload.get(
        "assignedOperatorUserIds",
        [payload.get("assignedOperatorUserId")],
    )
    if not isinstance(raw_operator_ids, list) or not raw_operator_ids or len(raw_operator_ids) > 20:
        return jsonify({
            "status": "INVALID_OPERATOR",
            "message": "Select between one and twenty Operators.",
        }), 400
    try:
        operator_ids = list(dict.fromkeys(int(value) for value in raw_operator_ids))
    except (TypeError, ValueError):
        return jsonify({
            "status": "INVALID_OPERATOR",
            "message": "The selected Operator list is invalid.",
        }), 400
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
        clean_processes.append({
            "order": order,
            "code": code,
            "name": str(process.get("processName") or code).strip()[:200],
            "items": clean_items,
            "requires_excel": requires_excel,
        })
    if len({process["code"].casefold() for process in clean_processes}) != len(clean_processes):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A process can only be selected once.",
        }), 400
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
                (json.dumps(operator_ids),),
            ).fetchall()
            operators_by_id = {row["user_id"]: row for row in operators}
            if len(operators_by_id) != len(operator_ids):
                return jsonify({
                    "status": "INVALID_OPERATOR",
                    "message": "One or more selected Operators are not active.",
                }), 400
            primary_operator = operators_by_id[operator_ids[0]]
            operator_names = {
                operator_id: (
                    operators_by_id[operator_id]["display_name"]
                    or operators_by_id[operator_id]["username"]
                )
                for operator_id in operator_ids
            }
            operator_name = operator_names[operator_ids[0]]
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
                    str(payload.get("dueDate") or "").strip(),
                    str(payload.get("note") or "").strip(),
                    owner_name,
                    current_user.user_id,
                    primary_operator["user_id"],
                    operator_name,
                    now,
                    build,
                    priority,
                ),
            )
            for assigned_id in operator_ids:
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
                child_request = request_engine.create({
                    "packageCode": str(payload["packageCode"]).strip(),
                    "productCode": str(payload["productCode"]).strip(),
                    "productName": str(payload.get("productName") or "").strip(),
                    "processCode": process["code"],
                    "processName": process["name"],
                    "lotId": str(payload.get("lotId") or "").strip(),
                    "quantity": str(payload.get("quantity") or "").strip(),
                    "dueDate": str(payload.get("dueDate") or "").strip(),
                    "note": str(payload.get("note") or "").strip(),
                    "build": build,
                    "priority": priority,
                    "createdBy": owner_name,
                    "createdByUserId": current_user.user_id,
                    "assignedOperatorUserId": primary_operator["user_id"],
                    "assignedOperatorName": operator_name,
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
            for assigned_id in operator_ids:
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
                    "priority": priority,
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


OPEN_REQUEST_STATUSES = {
    "PENDING_REQUEST",
    "ASSIGNED",
    "PENDING_REVIEW",
    "REJECTED",
}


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

    return jsonify({
        "status": "COMPLETED",
        "message": "Assigned Operators updated.",
        "operatorUserIds": operator_ids,
    }), 200
