from contextlib import closing
import json
import secrets
from datetime import datetime, timezone

from argon2 import PasswordHasher

from src.database import (
    Database,
    ensure_core_schema,
    get_connection,
)
from src.session_management import revoke_all_user_sessions


password_hasher = PasswordHasher()


def ensure_account_deletion_schema(database_path=None):
    ensure_core_schema(database_path)
    with closing(
        Database(database_path).connect()
        if database_path is not None
        else get_connection()
    ) as connection, connection:
        columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(users)"
            ).fetchall()
        }

        if "deleted_at_utc" not in columns:
            connection.execute(
                """
                ALTER TABLE users
                ADD COLUMN deleted_at_utc TEXT NULL
                """
            )
        if "auth_version" not in columns:
            connection.execute(
                """
                ALTER TABLE users
                ADD COLUMN auth_version INTEGER NOT NULL DEFAULT 1
                """
            )

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS account_change_requests
            (
                change_request_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                request_type TEXT NOT NULL,
                current_profile_json TEXT NULL,
                requested_profile_json TEXT NULL,
                reason TEXT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                requested_at_utc TEXT NOT NULL,
                reviewed_at_utc TEXT NULL,
                reviewed_by_user_id INTEGER NULL,
                review_note TEXT NULL,
                FOREIGN KEY (user_id) REFERENCES users(user_id),
                FOREIGN KEY (reviewed_by_user_id) REFERENCES users(user_id),
                CHECK (request_type IN ('PROFILE_UPDATE', 'ACCOUNT_DELETION')),
                CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'CANCELLED'))
            )
            """
        )
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ix_account_change_pending_user
            ON account_change_requests(user_id)
            WHERE status = 'PENDING'
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS ix_account_change_status_date
            ON account_change_requests(status, requested_at_utc)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS account_change_request_reads
            (
                admin_user_id INTEGER NOT NULL,
                change_request_id INTEGER NOT NULL,
                read_at_utc TEXT NOT NULL,
                PRIMARY KEY (admin_user_id, change_request_id),
                FOREIGN KEY (admin_user_id) REFERENCES users(user_id),
                FOREIGN KEY (change_request_id)
                    REFERENCES account_change_requests(change_request_id)
            )
            """
        )

        connection.commit()


def anonymize_account_in_connection(
    connection,
    user_id,
    actor_user_id,
    deletion_type,
    now=None,
    exclude_change_request_id=None,
):
    now = now or datetime.now(timezone.utc).isoformat()

    user = connection.execute(
        """
        SELECT user_id, approved_role, account_status, is_active,
               deleted_at_utc
        FROM users
        WHERE user_id = ?
        """,
        (user_id,),
    ).fetchone()

    if user is None or user["deleted_at_utc"] is not None:
        return "NOT_FOUND"

    is_active_admin = (
        user["approved_role"] == "ADMIN"
        and user["account_status"] == "ACTIVE"
        and bool(user["is_active"])
    )

    if is_active_admin:
        admin_count = connection.execute(
            """
            SELECT COUNT(*)
            FROM users
            WHERE approved_role = 'ADMIN'
              AND account_status = 'ACTIVE'
              AND is_active = 1
              AND deleted_at_utc IS NULL
            """
        ).fetchone()[0]

        if admin_count <= 1:
            return "LAST_ADMIN"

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
        VALUES (?, 'ACCOUNT_DELETED', 'USER', ?, ?, ?)
        """,
        (
            actor_user_id,
            str(user_id),
            json.dumps({"deletionType": deletion_type}),
            now,
        ),
    )

    token_table_exists = connection.execute(
        """
        SELECT 1
        FROM sqlite_master
        WHERE type = 'table'
          AND name = 'email_verification_tokens'
        """
    ).fetchone()
    if token_table_exists:
        connection.execute(
            "DELETE FROM email_verification_tokens WHERE user_id = ?",
            (user_id,),
        )
    connection.execute(
        "DELETE FROM notifications WHERE user_id = ?",
        (user_id,),
    )
    revoke_all_user_sessions(user_id, connection=connection, now=now)

    anonymized_id = (
        f"{user_id}-{secrets.token_hex(8)}"
    )
    change_table_exists = connection.execute(
        """
        SELECT 1
        FROM sqlite_master
        WHERE type = 'table'
          AND name = 'account_change_requests'
        """
    ).fetchone()
    if change_table_exists:
        if exclude_change_request_id is None:
            connection.execute(
                """
                UPDATE account_change_requests
                SET status = 'CANCELLED',
                    reviewed_at_utc = ?,
                    reviewed_by_user_id = ?,
                    review_note = COALESCE(
                        review_note,
                        'Cancelled because the account was deleted.'
                    )
                WHERE user_id = ?
                  AND status = 'PENDING'
                """,
                (now, actor_user_id, user_id),
            )
        else:
            connection.execute(
                """
                UPDATE account_change_requests
                SET status = 'CANCELLED',
                    reviewed_at_utc = ?,
                    reviewed_by_user_id = ?,
                    review_note = COALESCE(
                        review_note,
                        'Cancelled because the account was deleted.'
                    )
                WHERE user_id = ?
                  AND status = 'PENDING'
                  AND change_request_id != ?
                """,
                (now, actor_user_id, user_id, exclude_change_request_id),
            )

    connection.execute(
        """
        UPDATE users
        SET
            username = ?,
            email = ?,
            display_name = 'Deleted account',
            password_hash = ?,
            account_status = CASE
                WHEN account_status = 'PENDING_APPROVAL' THEN 'REJECTED'
                ELSE account_status
            END,
            is_active = 0,
            auth_version = COALESCE(auth_version, 1) + 1,
            deleted_at_utc = ?
        WHERE user_id = ?
        """,
        (
            f"deleted-{anonymized_id}",
            f"deleted-{anonymized_id}@invalid.example",
            password_hasher.hash(secrets.token_urlsafe(48)),
            now,
            user_id,
        ),
    )

    return "DELETED"


def anonymize_account(user_id, actor_user_id, deletion_type):
    now = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        result = anonymize_account_in_connection(
            connection,
            user_id,
            actor_user_id,
            deletion_type,
            now,
        )
        if result == "DELETED":
            connection.commit()

    return result
