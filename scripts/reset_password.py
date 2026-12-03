from getpass import getpass
from pathlib import Path
import sys

from argon2 import PasswordHasher

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.database import get_connection
from src.session_management import revoke_all_user_sessions


password_hasher = PasswordHasher()


def reset_password():
    username = input(
        "Username: "
    ).strip()

    new_password = getpass(
        "New password: "
    )

    confirm_password = getpass(
        "Confirm password: "
    )

    if new_password != confirm_password:
        print("Passwords do not match.")
        return

    if len(new_password) < 10:
        print(
            "Password must contain at least "
            "10 characters."
        )
        return

    password_hash = password_hasher.hash(
        new_password
    )

    with get_connection() as connection:
        user = connection.execute(
            """
            SELECT
                user_id,
                username
            FROM users
            WHERE username = ?
            COLLATE NOCASE
            """,
            (username,),
        ).fetchone()

        if user is None:
            print("User was not found.")
            return

        connection.execute(
            """
            UPDATE users
            SET
                password_hash = ?,
                auth_version = COALESCE(auth_version, 1) + 1,
                failed_login_count = 0,
                locked_until_utc = NULL
            WHERE user_id = ?
            """,
            (
                password_hash,
                user["user_id"],
            ),
        )
        revoke_all_user_sessions(user["user_id"], connection=connection)

        connection.commit()

    print(
        f"Password for '{username}' "
        "was reset successfully."
    )


if __name__ == "__main__":
    reset_password()