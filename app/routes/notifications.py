from datetime import datetime, timedelta, timezone

from flask import Blueprint, jsonify
from flask_login import current_user, login_required

from src.activity import create_overdue_review_reminders
from src.database import get_connection


notification_blueprint = Blueprint(
    "notifications",
    __name__,
)


@notification_blueprint.get("/api/notifications")
@login_required
def list_notifications():
    retention_cutoff = (
        datetime.now(timezone.utc) - timedelta(days=3)
    ).isoformat()
    with get_connection() as connection:
        if current_user.approved_role == "OWNER":
            create_overdue_review_reminders(
                connection,
                current_user.user_id,
            )
        connection.execute(
            """
            DELETE FROM notifications
            WHERE is_read = 1
              AND read_at_utc IS NOT NULL
              AND read_at_utc <= ?
            """,
            (retention_cutoff,),
        )
        rows = connection.execute(
            """
            SELECT
                n.notification_id,
                n.request_id,
                COALESCE(g.group_id, r.request_group_id) AS request_group_id,
                n.ticket_id,
                n.notification_type,
                n.title,
                n.message,
                n.is_read,
                n.created_at_utc
            FROM notifications AS n
            LEFT JOIN request_groups AS g ON g.group_id = n.request_id
            LEFT JOIN requests AS r ON r.request_id = n.request_id
            WHERE n.user_id = ?
            ORDER BY n.created_at_utc DESC, n.notification_id DESC
            LIMIT 50
            """,
            (current_user.user_id,),
        ).fetchall()

        unread_count = connection.execute(
            """
            SELECT COUNT(*)
            FROM notifications
            WHERE user_id = ?
              AND is_read = 0
            """,
            (current_user.user_id,),
        ).fetchone()[0]
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "unreadCount": unread_count,
        "notifications": [dict(row) for row in rows],
    }), 200


@notification_blueprint.post(
    "/api/notifications/<int:notification_id>/read"
)
@login_required
def mark_notification_read(notification_id):
    now = datetime.now(timezone.utc).isoformat()
    retention_cutoff = (
        datetime.now(timezone.utc) - timedelta(days=3)
    ).isoformat()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE notifications
            SET is_read = 1, read_at_utc = ?
            WHERE notification_id = ?
              AND user_id = ?
            """,
            (now, notification_id, current_user.user_id),
        )
        connection.execute(
            """
            DELETE FROM notifications
            WHERE is_read = 1
              AND read_at_utc IS NOT NULL
              AND read_at_utc <= ?
            """,
            (retention_cutoff,),
        )
        connection.commit()

    if cursor.rowcount == 0:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Notification was not found.",
        }), 404
    return jsonify({"status": "COMPLETED"}), 200


@notification_blueprint.post("/api/notifications/read-all")
@login_required
def mark_all_notifications_read():
    now = datetime.now(timezone.utc).isoformat()
    retention_cutoff = (
        datetime.now(timezone.utc) - timedelta(days=3)
    ).isoformat()
    with get_connection() as connection:
        connection.execute(
            """
            UPDATE notifications
            SET is_read = 1, read_at_utc = ?
            WHERE user_id = ?
              AND is_read = 0
            """,
            (now, current_user.user_id),
        )
        connection.execute(
            """
            DELETE FROM notifications
            WHERE is_read = 1
              AND read_at_utc IS NOT NULL
              AND read_at_utc <= ?
            """,
            (retention_cutoff,),
        )
        connection.commit()
    return jsonify({"status": "COMPLETED"}), 200
