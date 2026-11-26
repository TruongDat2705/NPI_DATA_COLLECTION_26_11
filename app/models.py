from flask_login import UserMixin

from src.database import get_connection


class User(UserMixin):
    def __init__(
        self,
        user_id,
        username,
        email,
        display_name,
        requested_role,
        approved_role,
        account_status,
        is_active=True,
        auth_version=1,
    ):
        self.user_id = int(user_id)
        self.id = str(user_id)

        self.username = username
        self.email = email
        self.display_name = display_name

        self.requested_role = requested_role
        self.approved_role = approved_role
        self.account_status = account_status

        self._account_is_active = bool(
            is_active
        )
        self.auth_version = int(auth_version)

    @property
    def is_active(self):
        return (
            self._account_is_active
            and self.account_status == "ACTIVE"
        )

    @classmethod
    def from_row(cls, row):
        if row is None:
            return None

        return cls(
            user_id=row["user_id"],
            username=row["username"],
            email=row["email"],
            display_name=row["display_name"],
            requested_role=row["requested_role"],
            approved_role=row["approved_role"],
            account_status=row["account_status"],
            is_active=row["is_active"],
            auth_version=row["auth_version"],
        )

    @classmethod
    def get_by_id(cls, user_id):
        try:
            numeric_user_id = int(user_id)
        except (TypeError, ValueError):
            return None

        with get_connection() as connection:
            row = connection.execute(
                """
                SELECT
                    user_id,
                    username,
                    email,
                    display_name,
                    requested_role,
                    approved_role,
                    account_status,
                    is_active,
                    auth_version
                FROM users
                WHERE user_id = ?
                  AND deleted_at_utc IS NULL
                """,
                (numeric_user_id,),
            ).fetchone()

        return cls.from_row(row)

    @classmethod
    def get_by_username(
        cls,
        username,
    ):
        with get_connection() as connection:
            row = connection.execute(
                """
                SELECT
                    user_id,
                    username,
                    email,
                    display_name,
                    requested_role,
                    approved_role,
                    account_status,
                    is_active,
                    auth_version
                FROM users
                WHERE username = ?
                COLLATE NOCASE
                  AND deleted_at_utc IS NULL
                """,
                (username,),
            ).fetchone()

        return cls.from_row(row)