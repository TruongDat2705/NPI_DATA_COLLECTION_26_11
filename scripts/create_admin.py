from datetime import datetime, timezone
from getpass import getpass
from pathlib import Path
import sys

from argon2 import PasswordHasher

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.database import get_connection


password_hasher = PasswordHasher()


def utc_now_text():
    return datetime.now(
        timezone.utc
    ).isoformat()


def create_admin():
    username = input(
        "Admin username: "
    ).strip()

    email = input(
        "Admin email: "
    ).strip().lower()

    display_name = input(
        "Display name: "
    ).strip()

    password = getpass(
        "Admin password: "
    )

    confirm_password = getpass(
        "Confirm password: "
    )

    if password != confirm_password:
        raise ValueError(
            "Passwords do not match."
        )

    password_hash = (
        password_hasher.hash(password)
    )

    now = utc_now_text()

    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO users
            (
                username,
                email,
                password_hash,
                display_name,
                requested_role,
                approved_role,
                account_status,
                requested_at_utc,
                approved_at_utc,
                is_active
            )
            VALUES
            (
                ?,
                ?,
                ?,
                ?,
                'ADMIN',
                'ADMIN',
                'ACTIVE',
                ?,
                ?,
                1
            )
            """,
            (
                username,
                email,
                password_hash,
                display_name,
                now,
                now,
            ),
        )

        connection.commit()

    print(
        "Admin created successfully."
    )

    print(
        f"User ID: {cursor.lastrowid}"
    )


if __name__ == "__main__":
    create_admin()