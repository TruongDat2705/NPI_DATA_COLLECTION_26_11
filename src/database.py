import sqlite3
import os
import sys
from pathlib import Path


class Database:
    def __init__(self, database_path):
        self.database_path = Path(
            database_path
        )

        self.database_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

    def connect(self):
        connection = sqlite3.connect(
            self.database_path,
            timeout=30,
        )

        connection.row_factory = (
            sqlite3.Row
        )

        connection.execute(
            "PRAGMA foreign_keys = ON"
        )

        connection.execute(
            "PRAGMA journal_mode = WAL"
        )

        return connection


def get_application_root():
    configured_root = os.getenv(
        "NPI_APP_ROOT",
        "",
    ).strip()

    if configured_root:
        return Path(
            configured_root
        ).expanduser().resolve()

    if getattr(
        sys,
        "frozen",
        False,
    ):
        return Path(
            sys.executable
        ).resolve().parent

    return Path(
        __file__
    ).resolve().parent.parent


PROJECT_ROOT = get_application_root()

DATABASE_PATH = (
    PROJECT_ROOT
    / "data"
    / "npi_requests.db"
)


CORE_SCHEMA_SQL = """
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


CREATE TABLE IF NOT EXISTS requests
(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT UNIQUE,
    package_code TEXT,
    product_code TEXT,
    product_name TEXT,
    process_code TEXT,
    process_name TEXT,
    lot_id TEXT,
    quantity TEXT,
    due_date TEXT,
    note TEXT,
    status TEXT,
    created_by TEXT,
    created_at TEXT,
    reviewed_by TEXT,
    reviewed_at TEXT,
    review_note TEXT,
    assigned_operator_user_id INTEGER NULL,
    assigned_operator_name TEXT NULL,
    created_by_user_id INTEGER NULL,
    request_group_id TEXT NULL,
    build TEXT NULL,
    priority TEXT NULL
);


CREATE TABLE IF NOT EXISTS request_items
(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT,
    data_code TEXT,
    data_name TEXT,
    data_type TEXT,
    sample_level TEXT,
    sample_size TEXT,
    lsl TEXT,
    target TEXT,
    usl TEXT,
    expected_value TEXT,
    standard_unit TEXT,
    spec_revision TEXT
);


CREATE TABLE IF NOT EXISTS submissions
(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id TEXT UNIQUE,
    request_id TEXT,
    version INTEGER,
    original_name TEXT,
    stored_path TEXT,
    uploaded_by TEXT,
    uploaded_at TEXT,
    submitted_at TEXT,
    status TEXT
);


CREATE TABLE IF NOT EXISTS history
(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT,
    old_status TEXT,
    new_status TEXT,
    changed_by TEXT,
    changed_at TEXT,
    note TEXT
);


CREATE INDEX IF NOT EXISTS
ix_users_account_status
ON users
(
    account_status,
    requested_role
);
"""


def ensure_core_schema(
    database_path=None,
):
    target_path = (
        DATABASE_PATH
        if database_path is None
        else Path(database_path)
    )
    connection = Database(
        target_path
    ).connect()
    try:
        connection.executescript(
            CORE_SCHEMA_SQL
        )
        connection.commit()
    finally:
        connection.close()


def get_connection():
    database = Database(
        DATABASE_PATH
    )

    return database.connect()