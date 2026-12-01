import csv
import io

from flask import Blueprint, Response, jsonify, request
from flask_login import current_user

from app.decorators import require_role
from src.database import DATABASE_PATH, Database


dashboard_blueprint = Blueprint("dashboard", __name__)
database = Database(DATABASE_PATH)
REPORT_STATUSES = {
    "PENDING_REQUEST",
    "ASSIGNED",
    "PENDING_REVIEW",
    "APPROVED",
    "REJECTED",
    "CANCELLED",
}


def _csv_safe(value):
    text = "" if value is None else str(value)
    if (
        text.startswith(("=", "+", "-", "@", "\t", "\r", "\n"))
        or text.lstrip().startswith(("=", "+", "-", "@"))
    ):
        return "'" + text
    return text


_OWNER_WORKLOAD_SQL = """
    SELECT *
    FROM (
        SELECT r.status,
               r.request_id AS group_id,
               r.request_id,
               r.process_name AS group_name,
               r.product_code,
               r.product_name,
               r.lot_id,
               r.due_date,
               r.priority,
               1 AS process_count
        FROM requests AS r
        WHERE r.request_group_id IS NULL
          AND r.created_by_user_id = ?
        UNION ALL
        SELECT g.status,
               g.group_id,
               g.group_id AS request_id,
               g.group_name,
               g.product_code,
               g.product_name,
               g.lot_id,
               g.due_date,
               g.priority,
               (
                   SELECT COUNT(*)
                   FROM request_group_processes AS process
                   WHERE process.group_id = g.group_id
               ) AS process_count
        FROM request_groups AS g
        WHERE g.created_by_user_id = ?
    )
    WHERE priority IN ('High', 'Medium', 'Low')
    ORDER BY priority, group_name, group_id
"""

_OPERATOR_WORKLOAD_SQL = """
    SELECT *
    FROM (
        SELECT r.status,
               r.request_id AS group_id,
               r.request_id,
               r.process_name AS group_name,
               r.product_code,
               r.product_name,
               r.lot_id,
               r.due_date,
               r.priority,
               1 AS process_count
        FROM requests AS r
        WHERE r.request_group_id IS NULL
          AND (
              r.assigned_operator_user_id = ?
              OR r.request_group_id IN (
                  SELECT group_id
                  FROM request_group_operators
                  WHERE operator_user_id = ?
              )
          )
        UNION ALL
        SELECT g.status,
               g.group_id,
               g.group_id AS request_id,
               g.group_name,
               g.product_code,
               g.product_name,
               g.lot_id,
               g.due_date,
               g.priority,
               (
                   SELECT COUNT(*)
                   FROM request_group_processes AS process
                   WHERE process.group_id = g.group_id
               ) AS process_count
        FROM request_groups AS g
        WHERE EXISTS (
            SELECT 1
            FROM request_group_operators AS assigned
            WHERE assigned.group_id = g.group_id
              AND assigned.operator_user_id = ?
        )
    )
    WHERE priority IN ('High', 'Medium', 'Low')
    ORDER BY priority, group_name, group_id
"""

_OWNER_ACTION_ITEMS_SQL = """
    WITH actionable AS (
        SELECT r.request_id,
               COALESCE(r.request_group_id, r.request_id) AS group_id,
               r.process_name,
               g.group_name,
               r.product_code,
               r.product_name,
               r.lot_id,
               r.due_date,
               r.priority,
               r.status
        FROM requests AS r
        LEFT JOIN request_groups AS g
          ON g.group_id = r.request_group_id
        WHERE r.created_by_user_id = ?
          AND r.status = 'PENDING_REVIEW'
    )
    SELECT group_id,
           MIN(request_id) AS request_id,
           COALESCE(MAX(group_name), MAX(process_name)) AS request_name,
           MAX(product_code) AS product_code,
           MAX(product_name) AS product_name,
           MAX(lot_id) AS lot_id,
           MIN(due_date) AS due_date,
           MAX(priority) AS priority,
           CASE WHEN COUNT(DISTINCT status) = 1
                THEN MIN(status) ELSE 'MULTIPLE' END AS status,
           COUNT(*) AS process_count,
           COUNT(*) OVER() AS total_count
    FROM actionable
    GROUP BY group_id
    ORDER BY
        CASE WHEN MIN(due_date) IS NULL OR MIN(due_date) = '' THEN 1 ELSE 0 END,
        MIN(due_date),
        CASE MAX(priority)
            WHEN 'High' THEN 0
            WHEN 'Medium' THEN 1
            WHEN 'Low' THEN 2
            ELSE 3
        END,
        group_id
"""

_OPERATOR_ACTION_ITEMS_SQL = """
    WITH actionable AS (
        SELECT r.request_id,
               COALESCE(r.request_group_id, r.request_id) AS group_id,
               r.process_name,
               g.group_name,
               r.product_code,
               r.product_name,
               r.lot_id,
               r.due_date,
               r.priority,
               r.status
        FROM requests AS r
        LEFT JOIN request_groups AS g
          ON g.group_id = r.request_group_id
        WHERE (
            r.assigned_operator_user_id = ?
            OR r.request_group_id IN (
                SELECT group_id
                FROM request_group_operators
                WHERE operator_user_id = ?
            )
        )
          AND r.status IN ('PENDING_REQUEST', 'REJECTED')
          AND (g.status IS NULL OR g.status IN ('PENDING_REQUEST', 'REJECTED'))
    )
    SELECT group_id,
           MIN(request_id) AS request_id,
           COALESCE(MAX(group_name), MAX(process_name)) AS request_name,
           MAX(product_code) AS product_code,
           MAX(product_name) AS product_name,
           MAX(lot_id) AS lot_id,
           MIN(due_date) AS due_date,
           MAX(priority) AS priority,
           CASE WHEN COUNT(DISTINCT status) = 1
                THEN MIN(status) ELSE 'MULTIPLE' END AS status,
           COUNT(*) AS process_count,
           COUNT(*) OVER() AS total_count
    FROM actionable
    GROUP BY group_id
    ORDER BY
        CASE WHEN MIN(due_date) IS NULL OR MIN(due_date) = '' THEN 1 ELSE 0 END,
        MIN(due_date),
        CASE MAX(priority)
            WHEN 'High' THEN 0
            WHEN 'Medium' THEN 1
            WHEN 'Low' THEN 2
            ELSE 3
        END,
        group_id
"""

def _dashboard_request_workload(connection, role, user_id):
    if role == "OWNER":
        rows = connection.execute(
            _OWNER_WORKLOAD_SQL,
            (user_id, user_id),
        ).fetchall()
    else:
        rows = connection.execute(
            _OPERATOR_WORKLOAD_SQL,
            (user_id, user_id, user_id),
        ).fetchall()
    requests_by_priority = {}
    for row in rows:
        requests_by_priority.setdefault(
            row["priority"] or "Not set",
            [],
        ).append({
            "groupId": row["group_id"],
            "requestId": row["request_id"],
            "name": row["group_name"],
            "productCode": row["product_code"],
            "productName": row["product_name"],
            "lotId": row["lot_id"],
            "completedDate": row["due_date"],
            "processCount": row["process_count"],
        })
    return requests_by_priority


def _dashboard_action_items(connection, role, user_id):
    if role == "OWNER":
        rows = connection.execute(
            _OWNER_ACTION_ITEMS_SQL,
            (user_id,),
        ).fetchall()
    elif role == "OPERATOR":
        rows = connection.execute(
            _OPERATOR_ACTION_ITEMS_SQL,
            (user_id, user_id),
        ).fetchall()
    else:
        return {"items": [], "total": 0}
    return {
        "items": [dict(row) for row in rows],
        "total": rows[0]["total_count"] if rows else 0,
    }


@dashboard_blueprint.get("/api/admin/reports/requests.csv")
@require_role("ADMIN")
def export_request_report():
    product = request.args.get("product", "").strip()
    status = request.args.get("status", "").strip().upper()
    if status and status not in REPORT_STATUSES:
        return jsonify({
            "status": "INVALID_FILTER",
            "message": "The requested status is not valid.",
        }), 400

    with database.connect() as connection:
        rows = connection.execute(
            """
            SELECT
                request_id,
                request_group_id,
                package_code,
                product_code,
                product_name,
                process_code,
                process_name,
                lot_id,
                quantity,
                due_date,
                status,
                created_by,
                created_at,
                assigned_operator_name,
                reviewed_by,
                reviewed_at,
                review_note,
                submission_version,
                submission_name,
                submission_status,
                submission_uploader,
                submission_uploaded_at
            FROM (
                SELECT r.*,
                       s.version AS submission_version,
                       s.original_name AS submission_name,
                       s.status AS submission_status,
                       s.uploaded_by AS submission_uploader,
                       s.uploaded_at AS submission_uploaded_at
                FROM requests AS r
                LEFT JOIN submissions AS s
                  ON s.submission_id = (
                      SELECT latest.submission_id
                      FROM submissions AS latest
                      WHERE latest.request_id = r.request_id
                      ORDER BY latest.version DESC
                      LIMIT 1
                  )
            )
            WHERE (? = '' OR product_code = ?)
              AND (? = '' OR status = ?)
            ORDER BY created_at, request_id
            """,
            (product, product, status, status),
        ).fetchall()

    output = io.StringIO(newline="")
    report = csv.writer(output)
    report.writerow([
        "Request ID",
        "Combined Request ID",
        "Package Code",
        "Product Code",
        "Product Name",
        "Process Code",
        "Process Name",
        "Lot ID",
        "Quantity",
        "Due Date",
        "Status",
        "Owner",
        "Created At",
        "Assigned Operator",
        "Reviewed By",
        "Reviewed At",
        "Review Note",
        "Latest Submission Version",
        "Latest File Name",
        "Submission Status",
        "Uploaded By",
        "Uploaded At",
    ])
    report.writerows(
        [_csv_safe(value) for value in row]
        for row in rows
    )

    return Response(
        "\ufeff" + output.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="npi-request-report.csv"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@dashboard_blueprint.get("/api/admin/dashboard")
@require_role("ADMIN")
def admin_dashboard():
    with database.connect() as connection:
        role_rows = connection.execute(
            """
            SELECT approved_role AS role, COUNT(*) AS count
            FROM users
            WHERE account_status = 'ACTIVE'
              AND is_active = 1
              AND approved_role IN ('OWNER', 'OPERATOR')
            GROUP BY approved_role
            """
        ).fetchall()
        ticket_rows = connection.execute(
            """
            SELECT status, COUNT(*) AS count
            FROM request_tickets
            GROUP BY status
            ORDER BY status
            """
        ).fetchall()
    return jsonify({
        "status": "COMPLETED",
        "roles": {row["role"]: row["count"] for row in role_rows},
        "tickets": {row["status"]: row["count"] for row in ticket_rows},
    })


@dashboard_blueprint.get("/api/owner/dashboard")
@require_role("OWNER")
def owner_dashboard():
    with database.connect() as connection:
        products = connection.execute(
            """
            SELECT DISTINCT product_code, product_name
            FROM requests
            WHERE created_by_user_id = ?
            ORDER BY product_name, product_code
            """,
            (current_user.user_id,),
        ).fetchall()
        priority_rows = connection.execute(
            """
            SELECT priority, COUNT(*) AS count
            FROM (
                SELECT priority
                FROM requests
                WHERE created_by_user_id = ?
                  AND request_group_id IS NULL
                UNION ALL
                SELECT priority
                FROM request_groups
                WHERE created_by_user_id = ?
            )
            WHERE priority IN ('High', 'Medium', 'Low')
            GROUP BY priority
            """,
            (current_user.user_id, current_user.user_id),
        ).fetchall()
        requests_by_priority = _dashboard_request_workload(
            connection,
            "OWNER",
            current_user.user_id,
        )
        action_items = _dashboard_action_items(
            connection,
            "OWNER",
            current_user.user_id,
        )
    return jsonify({
        "status": "COMPLETED",
        "products": [dict(row) for row in products],
        "priorityCounts": {
            row["priority"] or "Not set": row["count"]
            for row in priority_rows
        },
        "requestsByPriority": requests_by_priority,
        "actionItems": action_items,
    })


@dashboard_blueprint.get("/api/operator/dashboard")
@require_role("OPERATOR")
def operator_dashboard():
    with database.connect() as connection:
        products = connection.execute(
            """
            SELECT DISTINCT product_code, product_name
            FROM requests
            WHERE assigned_operator_user_id = ?
               OR request_group_id IN (
                    SELECT group_id
                    FROM request_group_operators
                    WHERE operator_user_id = ?
               )
            ORDER BY product_name, product_code
            """,
            (current_user.user_id, current_user.user_id),
        ).fetchall()
        priority_rows = connection.execute(
            """
            SELECT priority, COUNT(*) AS count
            FROM (
                SELECT priority
                FROM requests
                WHERE (
                    assigned_operator_user_id = ?
                    OR request_group_id IN (
                        SELECT group_id
                        FROM request_group_operators
                        WHERE operator_user_id = ?
                    )
                )
                  AND request_group_id IS NULL
                UNION ALL
                SELECT priority
                FROM request_groups
                WHERE group_id IN (
                    SELECT group_id
                    FROM request_group_operators
                    WHERE operator_user_id = ?
                )
            )
            WHERE priority IN ('High', 'Medium', 'Low')
            GROUP BY priority
            """,
            (
                current_user.user_id,
                current_user.user_id,
                current_user.user_id,
            ),
        ).fetchall()
        requests_by_priority = _dashboard_request_workload(
            connection,
            "OPERATOR",
            current_user.user_id,
        )
        action_items = _dashboard_action_items(
            connection,
            "OPERATOR",
            current_user.user_id,
        )
    return jsonify({
        "status": "COMPLETED",
        "products": [dict(row) for row in products],
        "priorityCounts": {
            row["priority"] or "Not set": row["count"]
            for row in priority_rows
        },
        "requestsByPriority": requests_by_priority,
        "actionItems": action_items,
    })
