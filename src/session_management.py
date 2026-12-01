from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.database import Database, get_connection


SESSION_IDLE_TIMEOUT = timedelta(hours=8)
SESSION_ABSOLUTE_TIMEOUT = timedelta(hours=24)


def utc_now_text():
    return datetime.now(timezone.utc).isoformat()


def _parse_utc(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _connect(database_path=None):
    if database_path is not None:
        return Database(Path(database_path)).connect()
    return get_connection()


def ensure_session_management_schema(database_path):
    connection = Database(database_path).connect()
    try:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS user_sessions
            (
                session_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                device_label TEXT NOT NULL,
                created_at_utc TEXT NOT NULL,
                last_activity_at_utc TEXT NOT NULL,
                revoked_at_utc TEXT NULL,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS ix_user_sessions_user_active
            ON user_sessions(user_id, revoked_at_utc, last_activity_at_utc)
            """
        )
        connection.commit()
    finally:
        connection.close()


def register_session(
    session_id,
    user_id,
    device_label,
    connection=None,
):
    now = utc_now_text()
    owns_connection = connection is None
    if owns_connection:
        connection = get_connection()
    try:
        connection.execute(
            """
            INSERT INTO user_sessions
                (session_id, user_id, device_label,
                 created_at_utc, last_activity_at_utc)
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, user_id, device_label, now, now),
        )
        if owns_connection:
            connection.commit()
    finally:
        if owns_connection:
            connection.close()


def touch_session(
    session_id,
    user_id,
    database_path=None,
    *,
    now=None,
):
    if not session_id:
        return False
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    now_text = current_time.isoformat()

    connection = _connect(database_path)
    try:
        row = connection.execute(
            """
            SELECT created_at_utc, last_activity_at_utc
            FROM user_sessions
            WHERE session_id = ?
              AND user_id = ?
              AND revoked_at_utc IS NULL
            """,
            (session_id, user_id),
        ).fetchone()
        if row is None:
            return False

        created_at = _parse_utc(row["created_at_utc"])
        last_activity_at = _parse_utc(row["last_activity_at_utc"])
        expired = (
            (created_at is not None and (current_time - created_at) > SESSION_ABSOLUTE_TIMEOUT)
            or (
                last_activity_at is not None
                and (current_time - last_activity_at) > SESSION_IDLE_TIMEOUT
            )
        )
        if expired:
            connection.execute(
                """
                UPDATE user_sessions
                SET revoked_at_utc = ?
                WHERE session_id = ?
                  AND user_id = ?
                  AND revoked_at_utc IS NULL
                """,
                (now_text, session_id, user_id),
            )
            connection.commit()
            return False

        cursor = connection.execute(
            """
            UPDATE user_sessions
            SET last_activity_at_utc = ?
            WHERE session_id = ?
              AND user_id = ?
              AND revoked_at_utc IS NULL
            """,
            (now_text, session_id, user_id),
        )
        connection.commit()
        return cursor.rowcount == 1
    finally:
        connection.close()


def revoke_all_user_sessions(user_id, connection=None, now=None):
    now_text = now or utc_now_text()
    owns_connection = connection is None
    if owns_connection:
        connection = get_connection()
    try:
        table_exists = connection.execute(
            """
            SELECT 1
            FROM sqlite_master
            WHERE type = 'table'
              AND name = 'user_sessions'
            """
        ).fetchone()
        if not table_exists:
            return 0
        cursor = connection.execute(
            """
            UPDATE user_sessions
            SET revoked_at_utc = ?
            WHERE user_id = ?
              AND revoked_at_utc IS NULL
            """,
            (now_text, user_id),
        )
        if owns_connection:
            connection.commit()
        return cursor.rowcount
    finally:
        if owns_connection:
            connection.close()


def revoke_session(session_id, user_id, database_path=None):
    if not session_id:
        return False
    connection = _connect(database_path)
    try:
        cursor = connection.execute(
            """
            UPDATE user_sessions
            SET revoked_at_utc = ?
            WHERE session_id = ?
              AND user_id = ?
              AND revoked_at_utc IS NULL
            """,
            (utc_now_text(), session_id, user_id),
        )
        connection.commit()
        return cursor.rowcount == 1
    finally:
        connection.close()


def revoke_other_sessions(user_id, current_session_id, database_path=None):
    connection = _connect(database_path)
    try:
        cursor = connection.execute(
            """
            UPDATE user_sessions
            SET revoked_at_utc = ?
            WHERE user_id = ?
              AND session_id != ?
              AND revoked_at_utc IS NULL
            """,
            (utc_now_text(), user_id, current_session_id or ""),
        )
        connection.commit()
        return cursor.rowcount
    finally:
        connection.close()
