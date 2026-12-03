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

    if not username or len(username) > 80:
        raise ValueError("Admin username must be 1 to 80 characters.")
    if not email or "@" not in email or len(email) > 254:
        raise ValueError("A valid admin email is required.")
    if not display_name or len(display_name) > 120:
        raise ValueError("Display name must be 1 to 120 characters.")
    if len(password) < 10 or len(password) > 256:
        raise ValueError("Admin password must contain between 10 and 256 characters.")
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