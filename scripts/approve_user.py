from datetime import datetime, timezone
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.database import get_connection


VALID_ROLES = {
    "OWNER",
    "OPERATOR",
}


def utc_now_text():
    return datetime.now(
        timezone.utc
    ).isoformat()


def approve_user():
    print("=" * 60)
    print("APPROVE NPI USER")
    print("=" * 60)

    username = input(
        "Username to approve: "
    ).strip()

    if not username:
        print("Username is required.")
        return

    with get_connection() as connection:
        user = connection.execute(
            """
            SELECT
                user_id,
                username,
                email,
                display_name,
                requested_role,
                approved_role,
                account_status,
                is_active
            FROM users
            WHERE username = ?
            COLLATE NOCASE
            """,
            (username,),
        ).fetchone()

        if user is None:
            print(
                f"User '{username}' was not found."
            )
            return

        print()
        print(f"User ID        : {user['user_id']}")
        print(f"Display Name   : {user['display_name']}")
        print(f"Email          : {user['email']}")
        print(f"Requested Role : {user['requested_role']}")
        print(f"Approved Role  : {user['approved_role']}")
        print(f"Account Status : {user['account_status']}")
        print()

        requested_role = str(
            user["requested_role"]
        ).upper()

        if requested_role not in VALID_ROLES:
            print(
                "The requested role cannot be "
                "approved by this script."
            )
            return

        admin_username = input(
            "Admin username: "
        ).strip()

        admin = connection.execute(
            """
            SELECT
                user_id,
                username,
                approved_role,
                account_status,
                is_active
            FROM users
            WHERE username = ?
            COLLATE NOCASE
            """,
            (admin_username,),
        ).fetchone()

        if admin is None:
            print("Admin account was not found.")
            return

        if (
            admin["approved_role"] != "ADMIN"
            or admin["account_status"] != "ACTIVE"
            or not bool(admin["is_active"])
        ):
            print(
                "The supplied account is not "
                "an active Administrator."
            )
            return

        confirmation = input(
            f"Approve '{username}' as "
            f"{requested_role}? Type YES: "
        ).strip().upper()

        if confirmation != "YES":
            print("Approval cancelled.")
            return

        approved_at = utc_now_text()

        connection.execute(
            """
            UPDATE users
            SET
                approved_role = ?,
                account_status = 'ACTIVE',
                approved_at_utc = ?,
                approved_by_user_id = ?,
                failed_login_count = 0,
                locked_until_utc = NULL,
                is_active = 1
            WHERE user_id = ?
            """,
            (
                requested_role,
                approved_at,
                admin["user_id"],
                user["user_id"],
            ),
        )

        connection.commit()

    print()
    print(
        f"User '{username}' was approved "
        f"as {requested_role}."
    )


if __name__ == "__main__":
    approve_user()