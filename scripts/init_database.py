from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.database import get_connection


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users
(
    user_id INTEGER
        PRIMARY KEY AUTOINCREMENT,

    username TEXT
        NOT NULL UNIQUE,

    email TEXT
        NOT NULL UNIQUE,

    password_hash TEXT
        NOT NULL,

    display_name TEXT
        NOT NULL,

    requested_role TEXT
        NOT NULL,

    approved_role TEXT
        NULL,

    account_status TEXT
        NOT NULL
        DEFAULT 'PENDING_APPROVAL',

    requested_at_utc TEXT
        NOT NULL,

    approved_at_utc TEXT
        NULL,

    approved_by_user_id INTEGER
        NULL,

    last_login_at_utc TEXT
        NULL,

    failed_login_count INTEGER
        NOT NULL
        DEFAULT 0,

    locked_until_utc TEXT
        NULL,

    is_active INTEGER
        NOT NULL
        DEFAULT 1,

    auth_version INTEGER
        NOT NULL
        DEFAULT 1,

    deleted_at_utc TEXT
        NULL,

    FOREIGN KEY
    (
        approved_by_user_id
    )
    REFERENCES users(user_id),

    CHECK
    (
        requested_role IN
        (
            'OWNER',
            'OPERATOR',
            'ADMIN'
        )
    ),

    CHECK
    (
        approved_role IS NULL
        OR approved_role IN
        (
            'OWNER',
            'OPERATOR',
            'ADMIN'
        )
    ),

    CHECK
    (
        account_status IN
        (
            'PENDING_APPROVAL',
            'ACTIVE',
            'REJECTED',
            'SUSPENDED'
        )
    )
);


CREATE TABLE IF NOT EXISTS
account_approval_history
(
    approval_history_id INTEGER
        PRIMARY KEY AUTOINCREMENT,

    user_id INTEGER
        NOT NULL,

    requested_role TEXT
        NOT NULL,

    decision TEXT
        NOT NULL,

    decision_note TEXT
        NULL,

    decided_by_user_id INTEGER
        NOT NULL,

    decided_at_utc TEXT
        NOT NULL,

    FOREIGN KEY
    (
        user_id
    )
    REFERENCES users(user_id),

    FOREIGN KEY
    (
        decided_by_user_id
    )
    REFERENCES users(user_id)
);


CREATE TABLE IF NOT EXISTS
request_status_history
(
    history_id INTEGER
        PRIMARY KEY AUTOINCREMENT,

    request_id INTEGER
        NOT NULL,

    previous_status TEXT
        NULL,

    new_status TEXT
        NOT NULL,

    changed_by_user_id INTEGER
        NOT NULL,

    changed_at_utc TEXT
        NOT NULL,

    change_note TEXT
        NULL,

    FOREIGN KEY
    (
        changed_by_user_id
    )
    REFERENCES users(user_id)
);


CREATE TABLE IF NOT EXISTS notifications
(
    notification_id INTEGER
        PRIMARY KEY AUTOINCREMENT,

    user_id INTEGER
        NOT NULL,

    request_id INTEGER
        NULL,

    ticket_id TEXT
        NULL,

    notification_type TEXT
        NOT NULL,

    title TEXT
        NOT NULL,

    message TEXT
        NOT NULL,

    is_read INTEGER
        NOT NULL
        DEFAULT 0,

    created_at_utc TEXT
        NOT NULL,

    read_at_utc TEXT
        NULL,

    FOREIGN KEY
    (
        user_id
    )
    REFERENCES users(user_id)
);


CREATE TABLE IF NOT EXISTS audit_logs
(
    audit_log_id INTEGER
        PRIMARY KEY AUTOINCREMENT,

    user_id INTEGER
        NULL,

    action_code TEXT
        NOT NULL,

    entity_type TEXT
        NOT NULL,

    entity_id TEXT
        NULL,

    detail_json TEXT
        NULL,

    created_at_utc TEXT
        NOT NULL,

    FOREIGN KEY
    (
        user_id
    )
    REFERENCES users(user_id)
);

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
);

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
);

CREATE TABLE IF NOT EXISTS account_change_request_reads
(
    admin_user_id INTEGER NOT NULL,
    change_request_id INTEGER NOT NULL,
    read_at_utc TEXT NOT NULL,
    PRIMARY KEY (admin_user_id, change_request_id),
    FOREIGN KEY (admin_user_id) REFERENCES users(user_id),
    FOREIGN KEY (change_request_id)
        REFERENCES account_change_requests(change_request_id)
);


CREATE INDEX IF NOT EXISTS
ix_users_account_status
ON users
(
    account_status,
    requested_role
);


CREATE INDEX IF NOT EXISTS
ix_notifications_user_unread
ON notifications
(
    user_id,
    is_read,
    created_at_utc
);

CREATE UNIQUE INDEX IF NOT EXISTS
ix_account_change_pending_user
ON account_change_requests(user_id)
WHERE status = 'PENDING';

CREATE INDEX IF NOT EXISTS
ix_account_change_status_date
ON account_change_requests(status, requested_at_utc);
"""


def initialize_database():
    with get_connection() as connection:
        connection.executescript(
            SCHEMA_SQL
        )

        connection.commit()

    print(
        "Database initialized successfully."
    )


if __name__ == "__main__":
    initialize_database()