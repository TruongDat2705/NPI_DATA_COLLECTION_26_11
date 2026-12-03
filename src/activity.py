import json
from datetime import datetime, timedelta, timezone


def utc_now_text():
    return datetime.now(timezone.utc).isoformat()


def ensure_activity_schema(database_path):
    from contextlib import closing
    from src.database import Database, ensure_core_schema

    ensure_core_schema(database_path)
    with closing(Database(database_path).connect()) as connection, connection:
        request_tab_reads_exists = connection.execute(
            """
            SELECT 1
            FROM sqlite_master
            WHERE type = 'table'
              AND name = 'request_tab_reads'
            """
        ).fetchone() is not None
        columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(requests)"
            ).fetchall()
        }
        if "created_by_user_id" not in columns:
            connection.execute(
                """
                ALTER TABLE requests
                ADD COLUMN created_by_user_id INTEGER NULL
                """
            )

        connection.execute(
            """
            UPDATE requests
            SET created_by_user_id = (
                SELECT user_id
                FROM users
                WHERE users.display_name = requests.created_by
                   OR users.username = requests.created_by
                ORDER BY user_id
                LIMIT 1
            )
            WHERE created_by_user_id IS NULL
            """
        )

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS notifications
            (
                notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                request_id TEXT NULL,
                notification_type TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                is_read INTEGER NOT NULL DEFAULT 0,
                created_at_utc TEXT NOT NULL,
                read_at_utc TEXT NULL,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS notification_reminders
            (
                reminder_key TEXT PRIMARY KEY,
                sent_at_utc TEXT NOT NULL
            )
            """
        )
        notification_columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(notifications)"
            ).fetchall()
        }
        if "ticket_id" not in notification_columns:
            connection.execute(
                "ALTER TABLE notifications ADD COLUMN ticket_id TEXT NULL"
            )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_logs
            (
                audit_log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NULL,
                action_code TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                entity_id TEXT NULL,
                detail_json TEXT NULL,
                created_at_utc TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS request_tickets
            (
                ticket_id TEXT PRIMARY KEY,
                created_by_user_id INTEGER NOT NULL,
                created_by_name TEXT NOT NULL,
                created_by_role TEXT NOT NULL,
                subject TEXT NOT NULL,
                message TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'OPEN',
                admin_response TEXT NULL,
                created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL,
                updated_by_user_id INTEGER NULL,
                FOREIGN KEY (created_by_user_id) REFERENCES users(user_id),
                FOREIGN KEY (updated_by_user_id) REFERENCES users(user_id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS request_ticket_attachments
            (
                attachment_id TEXT PRIMARY KEY,
                ticket_id TEXT NOT NULL,
                original_name TEXT NOT NULL,
                stored_name TEXT NOT NULL,
                mimetype TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                created_at_utc TEXT NOT NULL,
                FOREIGN KEY (ticket_id) REFERENCES request_tickets(ticket_id)
                    ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS history
            (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id TEXT NOT NULL,
                old_status TEXT NULL,
                new_status TEXT NOT NULL,
                changed_by TEXT NOT NULL,
                changed_at TEXT NOT NULL,
                note TEXT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS request_tab_reads
            (
                user_id INTEGER NOT NULL,
                tab_key TEXT NOT NULL,
                request_id TEXT NOT NULL,
                read_at_utc TEXT NOT NULL,
                PRIMARY KEY (user_id, tab_key, request_id),
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS request_groups
            (
                group_id TEXT PRIMARY KEY,
                package_code TEXT NOT NULL,
                product_code TEXT NOT NULL,
                product_name TEXT NOT NULL,
                group_name TEXT NOT NULL,
                lot_id TEXT NULL,
                quantity TEXT NULL,
                due_date TEXT NULL,
                note TEXT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING_REQUEST',
                created_by TEXT NOT NULL,
                created_by_user_id INTEGER NULL,
                assigned_operator_user_id INTEGER NOT NULL,
                assigned_operator_name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                reviewed_by TEXT NULL,
                reviewed_at TEXT NULL,
                review_note TEXT NULL,
                build TEXT NULL,
                priority TEXT NULL,
                FOREIGN KEY (created_by_user_id) REFERENCES users(user_id),
                FOREIGN KEY (assigned_operator_user_id) REFERENCES users(user_id)
            )
            """
        )
        request_group_columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(request_groups)"
            ).fetchall()
        }
        if "build" not in request_group_columns:
            connection.execute(
                "ALTER TABLE request_groups ADD COLUMN build TEXT NULL"
            )
        if "priority" not in request_group_columns:
            connection.execute(
                "ALTER TABLE request_groups ADD COLUMN priority TEXT NULL"
            )
        request_columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(requests)"
            ).fetchall()
        }
        if "request_group_id" not in request_columns:
            connection.execute(
                "ALTER TABLE requests ADD COLUMN request_group_id TEXT NULL"
            )
        if "build" not in request_columns:
            connection.execute(
                "ALTER TABLE requests ADD COLUMN build TEXT NULL"
            )
        if "priority" not in request_columns:
            connection.execute(
                "ALTER TABLE requests ADD COLUMN priority TEXT NULL"
            )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS request_group_processes
            (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id TEXT NOT NULL,
                process_order INTEGER NOT NULL,
                process_code TEXT NOT NULL,
                process_name TEXT NOT NULL,
                items_json TEXT NOT NULL,
                request_id TEXT NULL,
                FOREIGN KEY (group_id) REFERENCES request_groups(group_id)
                    ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS request_group_operators
            (
                group_id TEXT NOT NULL,
                operator_user_id INTEGER NOT NULL,
                operator_name TEXT NOT NULL,
                PRIMARY KEY (group_id, operator_user_id),
                FOREIGN KEY (group_id) REFERENCES request_groups(group_id)
                    ON DELETE CASCADE,
                FOREIGN KEY (operator_user_id) REFERENCES users(user_id)
            )
            """
        )
        group_process_columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(request_group_processes)"
            ).fetchall()
        }
        if "request_id" not in group_process_columns:
            connection.execute(
                "ALTER TABLE request_group_processes ADD COLUMN request_id TEXT NULL"
            )
        if "requires_excel" not in group_process_columns:
            connection.execute(
                """
                ALTER TABLE request_group_processes
                ADD COLUMN requires_excel INTEGER NOT NULL DEFAULT 1
                """
            )
        connection.execute(
            """
            INSERT OR IGNORE INTO request_group_operators
                (group_id, operator_user_id, operator_name)
            SELECT group_id, assigned_operator_user_id, assigned_operator_name
            FROM request_groups
            WHERE assigned_operator_user_id IS NOT NULL
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS ix_requests_group_id
            ON requests(request_group_id)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS ix_request_groups_operator_status
            ON request_groups(assigned_operator_user_id, status)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS ix_request_group_operators_operator
            ON request_group_operators(operator_user_id, group_id)
            """
        )
        if not request_tab_reads_exists:
            existing_read_at = utc_now_text()
            connection.execute(
                """
                INSERT OR IGNORE INTO request_tab_reads
                    (user_id, tab_key, request_id, read_at_utc)
                SELECT users.user_id, 'TOTAL', requests.request_id, ?
                FROM users
                CROSS JOIN requests
                """,
                (existing_read_at,),
            )
            connection.execute(
                """
                INSERT OR IGNORE INTO request_tab_reads
                    (user_id, tab_key, request_id, read_at_utc)
                SELECT users.user_id, requests.status, requests.request_id, ?
                FROM users
                CROSS JOIN requests
                """,
                (existing_read_at,),
            )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS ix_notifications_user_unread
            ON notifications(user_id, is_read, created_at_utc)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS ix_request_tab_reads_user_tab
            ON request_tab_reads(user_id, tab_key)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS ix_history_request_time
            ON history(request_id, changed_at, id)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS ix_audit_entity_time
            ON audit_logs(entity_type, entity_id, created_at_utc)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS ix_notifications_read_retention
            ON notifications(is_read, read_at_utc)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS ix_request_tickets_created
            ON request_tickets(created_by_user_id, created_at_utc)
            """
        )
        expired_read_cutoff = (
            datetime.now(timezone.utc) - timedelta(days=3)
        ).isoformat()
        connection.execute(
            """
            DELETE FROM notifications
            WHERE is_read = 1
              AND read_at_utc IS NOT NULL
              AND read_at_utc <= ?
            """,
            (expired_read_cutoff,),
        )
        connection.commit()


def operator_assigned_to_group(connection, group_id, user_id):
    row = connection.execute(
        """
        SELECT 1
        FROM request_group_operators
        WHERE group_id = ? AND operator_user_id = ?
        LIMIT 1
        """,
        (group_id, user_id),
    ).fetchone()
    return row is not None


def operator_assigned_to_request(connection, request_data, user_id):
    group_id = request_data.get("request_group_id")
    if group_id:
        if operator_assigned_to_group(connection, group_id, user_id):
            return True
        has_group_operators = connection.execute(
            """
            SELECT 1
            FROM request_group_operators
            WHERE group_id = ?
            LIMIT 1
            """,
            (group_id,),
        ).fetchone()
        if has_group_operators is not None:
            return False
    return str(request_data.get("assigned_operator_user_id") or "") == str(user_id)


def record_audit(
    connection,
    actor_user_id,
    action_code,
    entity_type,
    entity_id,
    details,
    created_at=None,
):
    connection.execute(
        """
        INSERT INTO audit_logs
        (
            user_id,
            action_code,
            entity_type,
            entity_id,
            detail_json,
            created_at_utc
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            actor_user_id,
            action_code,
            entity_type,
            str(entity_id) if entity_id is not None else None,
            json.dumps(details, ensure_ascii=False, default=str),
            created_at or utc_now_text(),
        ),
    )


def notify_user(
    connection,
    user_id,
    request_id,
    notification_type,
    title,
    message,
    created_at=None,
    ticket_id=None,
):
    if user_id is None:
        return
    connection.execute(
        """
        INSERT INTO notifications
        (
            user_id,
            request_id,
            ticket_id,
            notification_type,
            title,
            message,
            created_at_utc
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            request_id,
            ticket_id,
            notification_type,
            title,
            message,
            created_at or utc_now_text(),
        ),
    )


def notify_request_participants(
    connection,
    request_data,
    notification_type,
    title,
    message,
    exclude_user_id=None,
    include_owner=True,
    include_operator=True,
    include_admins=False,
    extra_user_ids=(),
    created_at=None,
):
    recipient_ids = set(extra_user_ids)
    if include_owner:
        recipient_ids.add(
            request_data.get("created_by_user_id")
        )
    if include_operator:
        recipient_ids.add(
            request_data.get("assigned_operator_user_id")
        )
        group_id = request_data.get("request_group_id")
        if group_id:
            recipient_ids.update(
                row["operator_user_id"]
                for row in connection.execute(
                    """
                    SELECT operator_user_id
                    FROM request_group_operators
                    WHERE group_id = ?
                    """,
                    (group_id,),
                ).fetchall()
            )
    if include_admins:
        recipient_ids.update(
            row["user_id"]
            for row in connection.execute(
                """
                SELECT user_id
                FROM users
                WHERE approved_role = 'ADMIN'
                  AND account_status = 'ACTIVE'
                  AND is_active = 1
                  AND deleted_at_utc IS NULL
                """
            ).fetchall()
        )

    for recipient_id in recipient_ids:
        if recipient_id is None or recipient_id == exclude_user_id:
            continue
        notify_user(
            connection,
            recipient_id,
            request_data.get("request_id"),
            notification_type,
            title,
            message,
            created_at,
        )


def create_overdue_review_reminders(
    connection,
    owner_user_id,
    now=None,
    reminder_after=timedelta(hours=24),
):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    cutoff = now - reminder_after
    requests = connection.execute(
        """
        SELECT r.request_id, r.process_name, r.request_group_id,
               h.id AS submission_history_id, h.changed_at
        FROM requests AS r
        JOIN history AS h
          ON h.id = (
              SELECT MAX(latest.id)
              FROM history AS latest
              WHERE latest.request_id = r.request_id
                AND latest.new_status = 'PENDING_REVIEW'
          )
        WHERE r.status = 'PENDING_REVIEW'
          AND r.created_by_user_id = ?
        """,
        (owner_user_id,),
    ).fetchall()
    sent = 0
    overdue_groups = {}
    for request_row in requests:
        try:
            submitted_at = datetime.fromisoformat(
                str(request_row["changed_at"]).replace("Z", "+00:00")
            )
        except (TypeError, ValueError):
            continue
        if submitted_at.tzinfo is None:
            submitted_at = submitted_at.astimezone(timezone.utc)
        if submitted_at > cutoff:
            continue

        if request_row["request_group_id"]:
            group_id = request_row["request_group_id"]
            overdue_groups.setdefault(group_id, []).append(request_row)
            continue

        reminder_key = (
            f"OWNER_REVIEW_OVERDUE:{request_row['request_id']}:"
            f"{request_row['submission_history_id']}"
        )
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO notification_reminders
                (reminder_key, sent_at_utc)
            VALUES (?, ?)
            """,
            (reminder_key, now.isoformat()),
        )
        if cursor.rowcount == 0:
            continue

        notify_user(
            connection,
            owner_user_id,
            request_row["request_id"],
            "OWNER_REVIEW_REMINDER",
            "Owner review reminder",
            (
                f"{request_row['request_id']} ({request_row['process_name']}) has been "
                "waiting for Owner review for more than 24 hours."
            ),
            created_at=now.isoformat(),
        )
        sent += 1

    for group_id, group_requests in overdue_groups.items():
        latest_history_id = max(
            row["submission_history_id"] for row in group_requests
        )
        reminder_key = (
            f"OWNER_REVIEW_OVERDUE:{group_id}:{latest_history_id}"
        )
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO notification_reminders
                (reminder_key, sent_at_utc)
            VALUES (?, ?)
            """,
            (reminder_key, now.isoformat()),
        )
        if cursor.rowcount == 0:
            continue
        group_row = connection.execute(
            "SELECT group_name FROM request_groups WHERE group_id = ?",
            (group_id,),
        ).fetchone()
        group_name = group_row["group_name"] if group_row else group_id
        notify_user(
            connection,
            owner_user_id,
            group_id,
            "OWNER_REVIEW_REMINDER",
            "Owner review reminder",
            (
                f"Request {group_id} ({group_name}) has "
                f"{len(group_requests)} process(es) waiting for Owner review "
                "for more than 24 hours."
            ),
            created_at=now.isoformat(),
        )
        sent += 1
    return sent
