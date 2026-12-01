from flask_login import UserMixin

from app.security import database_path_from_connection, is_password_change_required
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
        must_change_password=False,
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
        self.must_change_password = bool(must_change_password)

    @property
    def is_active(self):
        return (
            self._account_is_active
            and self.account_status == "ACTIVE"
        )

    @classmethod
    def from_row(cls, row, *, database_path=None):
        if row is None:
            return None

        must_change = (
            bool(row["must_change_password"])
            if "must_change_password" in row.keys()
            else is_password_change_required(
                row["user_id"],
                auth_version=row["auth_version"],
                database_path=database_path,
            )
        )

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
            must_change_password=must_change,
        )

    @classmethod
    def get_by_id(cls, user_id):
        try:
            numeric_user_id = int(user_id)
        except (TypeError, ValueError):
            return None

        with get_connection() as connection:
            db_path = database_path_from_connection(connection)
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

        return cls.from_row(row, database_path=db_path)

    @classmethod
    def get_by_username(
        cls,
        username,
    ):
        with get_connection() as connection:
            db_path = database_path_from_connection(connection)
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

        return cls.from_row(row, database_path=db_path)