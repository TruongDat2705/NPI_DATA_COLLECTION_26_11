import sqlite3
import json
import secrets
from datetime import datetime, timezone
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import (
    InvalidHashError,
    VerificationError,
    VerifyMismatchError,
)
from flask import (
    Blueprint,
    current_app,
    jsonify,
    make_response,
    request,
    session,
    send_from_directory,
)
from flask_login import (
    current_user,
    login_required,
    login_user,
    logout_user,
)

from app.models import User
from src.database import (
    get_connection,
)
from src.activity import (
    notify_user,
    record_audit,
)
from src.session_management import (
    register_session,
    revoke_session,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]

STATIC_DIRECTORY = (
    PROJECT_ROOT
    / "static"
)


auth_blueprint = Blueprint(
    "auth",
    __name__,
)

password_hasher = PasswordHasher()


def utc_now_text():
    return datetime.now(
        timezone.utc
    ).isoformat()


def normalize_username(value):
    if value is None:
        return ""

    return str(value).strip()


def normalize_email(value):
    if value is None:
        return ""

    return str(value).strip().lower()


def session_device_label(user_agent):
    agent = str(user_agent or "").lower()
    if "edg/" in agent:
        browser = "Microsoft Edge"
    elif "opr/" in agent or "opera" in agent:
        browser = "Opera"
    elif "firefox/" in agent:
        browser = "Firefox"
    elif "chrome/" in agent or "chromium/" in agent:
        browser = "Chrome"
    elif "safari/" in agent:
        browser = "Safari"
    else:
        browser = "Unknown browser"

    if "windows" in agent:
        platform = "Windows"
    elif "android" in agent:
        platform = "Android"
    elif "iphone" in agent or "ipad" in agent:
        platform = "iOS"
    elif "mac os" in agent:
        platform = "macOS"
    elif "linux" in agent:
        platform = "Linux"
    else:
        platform = "Unknown device"

    return f"{browser} on {platform}"


@auth_blueprint.get("/login")
def login_page():
    response = make_response(
        send_from_directory(
            str(STATIC_DIRECTORY),
            "login.html",
        )
    )

    response.headers["Cache-Control"] = (
        "no-store, no-cache, "
        "must-revalidate, max-age=0"
    )

    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"

    return response


@auth_blueprint.get("/register")
def register_page():
    response = make_response(
        send_from_directory(
            str(STATIC_DIRECTORY),
            "register.html",
        )
    )

    response.headers["Cache-Control"] = (
        "no-store, no-cache, "
        "must-revalidate, max-age=0"
    )

    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"

    return response


@auth_blueprint.post("/api/auth/register")
def register():
    payload = request.get_json(
        silent=True
    ) or {}

    display_name = str(
        payload.get(
            "displayName",
            "",
        )
    ).strip()

    username = normalize_username(
        payload.get("username")
    )

    email = normalize_email(
        payload.get("email")
    )

    password = str(
        payload.get(
            "password",
            "",
        )
    )

    requested_role = str(
        payload.get(
            "requestedRole",
            "",
        )
    ).strip().upper()

    if not display_name:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Display Name is required."
            ),
        }), 400

    if not username:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Username is required."
            ),
        }), 400

    if not email:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Email is required."
            ),
        }), 400

    if "@" not in email:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Please enter a valid email address."
            ),
        }), 400

    if len(password) < 10:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Password must contain at least "
                "10 characters."
            ),
        }), 400

    if requested_role not in (
        "OWNER",
        "OPERATOR",
    ):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Requested Role must be "
                "Project Owner or Operator."
            ),
        }), 400

    password_hash = password_hasher.hash(
        password
    )

    requested_at_utc = utc_now_text()

    try:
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
                    approved_by_user_id,
                    failed_login_count,
                    locked_until_utc,
                    is_active
                )
                VALUES
                (
                    ?,
                    ?,
                    ?,
                    ?,
                    ?,
                    NULL,
                    'PENDING_APPROVAL',
                    ?,
                    NULL,
                    NULL,
                    0,
                    NULL,
                    1
                )
                """,
                (
                    username,
                    email,
                    password_hash,
                    display_name,
                    requested_role,
                    requested_at_utc,
                ),
            )

            user_id = cursor.lastrowid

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
                VALUES
                (
                    ?,
                    'ACCOUNT_REGISTERED',
                    'USER',
                    ?,
                    NULL,
                    ?
                )
                """,
                (
                    user_id,
                    str(user_id),
                    requested_at_utc,
                ),
            )

            admin_rows = connection.execute(
                """
                SELECT user_id
                FROM users
                WHERE approved_role = 'ADMIN'
                  AND account_status = 'ACTIVE'
                  AND is_active = 1
                  AND deleted_at_utc IS NULL
                """
            ).fetchall()
            for admin_row in admin_rows:
                notify_user(
                    connection,
                    admin_row["user_id"],
                    None,
                    "ACCOUNT_REGISTERED",
                    "New account registration",
                    f"{display_name} ({requested_role}) registered "
                    "and is waiting for approval.",
                    requested_at_utc,
                )

            connection.commit()

    except sqlite3.IntegrityError as error:
        error_text = str(error)

        if "users.username" in error_text:
            return jsonify({
                "status": "CONFLICT",
                "message": (
                    "This username is already registered."
                ),
            }), 409

        if "users.email" in error_text:
            return jsonify({
                "status": "CONFLICT",
                "message": (
                    "This email address is already registered."
                ),
            }), 409

        return jsonify({
            "status": "DATABASE_ERROR",
            "message": (
                "The account could not be created "
                "because of a database conflict."
            ),
        }), 500

    return jsonify({
        "status": "PENDING_APPROVAL",
        "userId": user_id,
        "requestedRole": requested_role,
        "message": (
            "Registration received. Sign-in is available after "
            "Administrator approval."
        ),
    }), 201


@auth_blueprint.post("/api/auth/login")
def login():
    payload = request.get_json(
        silent=True
    ) or {}

    username = normalize_username(
        payload.get("username")
    )

    password = str(
        payload.get(
            "password",
            "",
        )
    )

    if not username or not password:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Username and password are required."
            ),
        }), 400

    with get_connection() as connection:
        user_row = connection.execute(
            """
            SELECT
                user_id,
                username,
                email,
                password_hash,
                display_name,
                requested_role,
                approved_role,
                account_status,
                requested_at_utc,
                approved_at_utc,
                approved_by_user_id,
                last_login_at_utc,
                failed_login_count,
                locked_until_utc,
                is_active,
                auth_version
            FROM users
            WHERE username = ?
            COLLATE NOCASE
            """,
            (username,),
        ).fetchone()

    if user_row is None:
        return jsonify({
            "status": "INVALID_LOGIN",
            "message": (
                "Invalid username or password."
            ),
        }), 401

    try:
        password_is_valid = (
            password_hasher.verify(
                user_row["password_hash"],
                password,
            )
        )

    except VerifyMismatchError:
        password_is_valid = False

    except (
        InvalidHashError,
        VerificationError,
    ):
        return jsonify({
            "status": "PASSWORD_HASH_ERROR",
            "message": (
                "The stored password data is invalid. "
                "Please reset the account password."
            ),
        }), 500

    if not password_is_valid:
        with get_connection() as connection:
            connection.execute(
                """
                UPDATE users
                SET failed_login_count =
                    failed_login_count + 1
                WHERE user_id = ?
                """,
                (
                    user_row["user_id"],
                ),
            )

            connection.commit()

        return jsonify({
            "status": "INVALID_LOGIN",
            "message": (
                "Invalid username or password."
            ),
        }), 401

    if not bool(user_row["is_active"]):
        return jsonify({
            "status": "ACCOUNT_DISABLED",
            "message": (
                "This account has been disabled."
            ),
        }), 403

    account_status = user_row[
        "account_status"
    ]

    if account_status == "PENDING_APPROVAL":
        return jsonify({
            "status": "PENDING_APPROVAL",
            "message": (
                "This account is waiting for "
                "Administrator approval."
            ),
        }), 403

    if account_status == "REJECTED":
        return jsonify({
            "status": "REJECTED",
            "message": (
                "This account request was rejected."
            ),
        }), 403

    if account_status == "SUSPENDED":
        return jsonify({
            "status": "SUSPENDED",
            "message": (
                "This account has been suspended."
            ),
        }), 403

    if account_status != "ACTIVE":
        return jsonify({
            "status": "ACCOUNT_NOT_ACTIVE",
            "message": (
                "This account is not active."
            ),
        }), 403

    if not user_row["approved_role"]:
        return jsonify({
            "status": "NO_APPROVED_ROLE",
            "message": (
                "This account does not have "
                "an approved role."
            ),
        }), 403

    user = User.from_row(
        user_row
    )

    if user is None:
        return jsonify({
            "status": "USER_MODEL_ERROR",
            "message": (
                "Unable to create the authenticated "
                "user session."
            ),
        }), 500

    if current_user.is_authenticated:
        revoke_session(
            session.get("session_management_id"),
            current_user.user_id,
        )
    session.clear()
    login_user(
        user,
        remember=False,
        fresh=True,
    )
    session["auth_version"] = user.auth_version
    session_id = secrets.token_urlsafe(32)
    session["session_management_id"] = session_id

    login_time = utc_now_text()
    with get_connection() as connection:
        connection.execute(
            """
            UPDATE users
            SET
                last_login_at_utc = ?,
                failed_login_count = 0,
                locked_until_utc = NULL
            WHERE user_id = ?
            """,
            (
                login_time,
                user.user_id,
            ),
        )
        register_session(
            session_id,
            user.user_id,
            session_device_label(request.headers.get("User-Agent")),
            connection=connection,
        )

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
            VALUES
            (
                ?,
                'USER_LOGIN',
                'USER',
                ?,
                NULL,
                ?
            )
            """,
            (
                user.user_id,
                str(user.user_id),
                login_time,
            ),
        )

        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": (
            "Sign-in completed successfully."
        ),
        "user": {
            "userId": user.user_id,
            "username": user.username,
            "displayName": user.display_name,
            "email": user.email,
            "role": user.approved_role,
            "accountStatus": (
                user.account_status
            ),
        },
    }), 200
@auth_blueprint.get("/api/me")
def current_user_information():
    if not current_user.is_authenticated:
        return jsonify({
            "status": "UNAUTHORIZED",
            "message": "Authentication is required.",
        }), 401

    return jsonify({
        "status": "COMPLETED",
        "user": {
            "userId": current_user.user_id,
            "username": current_user.username,
            "displayName": current_user.display_name,
            "email": current_user.email,
            "requestedRole": current_user.requested_role,
            "role": current_user.approved_role,
            "accountStatus": current_user.account_status,
        },
    }), 200


@auth_blueprint.post("/api/auth/logout")
def logout():
    if current_user.is_authenticated:
        revoke_session(
            session.get("session_management_id"),
            current_user.user_id,
        )
        logout_user()
        session.clear()

    return jsonify({
        "status": "COMPLETED",
        "message": "Sign-out completed successfully.",
    }), 200


@auth_blueprint.post("/api/auth/change-password")
@login_required
def change_password():
    payload = request.get_json(silent=True) or {}
    current_password = str(payload.get("currentPassword") or "")
    new_password = str(payload.get("newPassword") or "")
    confirm_password = str(payload.get("confirmPassword") or "")

    if not current_password:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Enter your current password.",
        }), 400
    if len(new_password) < 10:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "New password must contain at least 10 characters.",
        }), 400
    if len(new_password) > 256:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "New password cannot exceed 256 characters.",
        }), 400
    if new_password != confirm_password:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "New password and confirmation do not match.",
        }), 400
    if current_password == new_password:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "New password must be different from your current password.",
        }), 400

    try:
        with get_connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            user_row = connection.execute(
                """
                SELECT password_hash, auth_version
                FROM users
                WHERE user_id = ?
                  AND deleted_at_utc IS NULL
                  AND account_status = 'ACTIVE'
                  AND is_active = 1
                """,
                (current_user.user_id,),
            ).fetchone()
            if user_row is None:
                return jsonify({
                    "status": "NOT_FOUND",
                    "message": "The active account could not be found.",
                }), 404

            password_hasher.verify(
                user_row["password_hash"],
                current_password,
            )
            new_password_hash = password_hasher.hash(new_password)
            new_auth_version = int(user_row["auth_version"]) + 1
            connection.execute(
                """
                UPDATE users
                SET password_hash = ?, auth_version = ?
                WHERE user_id = ?
                """,
                (
                    new_password_hash,
                    new_auth_version,
                    current_user.user_id,
                ),
            )
            connection.execute(
                """
                UPDATE user_sessions
                SET revoked_at_utc = ?
                WHERE user_id = ?
                  AND session_id != ?
                  AND revoked_at_utc IS NULL
                """,
                (
                    utc_now_text(),
                    current_user.user_id,
                    session.get("session_management_id") or "",
                ),
            )
            record_audit(
                connection,
                current_user.user_id,
                "USER_PASSWORD_CHANGED",
                "USER",
                current_user.user_id,
                {"sessionsRevoked": True},
            )
            connection.commit()
    except VerifyMismatchError:
        return jsonify({
            "status": "INVALID_PASSWORD",
            "message": "The current password is incorrect.",
        }), 403
    except (InvalidHashError, VerificationError):
        current_app.logger.exception(
            "Unable to verify password for password change."
        )
        return jsonify({
            "status": "PASSWORD_HASH_ERROR",
            "message": "The current password could not be verified.",
        }), 500

    session["auth_version"] = new_auth_version
    return jsonify({
        "status": "COMPLETED",
        "message": "Your password was changed. Other active sessions were signed out.",
    }), 200


@auth_blueprint.get("/api/auth/account-change-request")
@login_required
def account_change_request_status():
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT change_request_id, request_type, status, requested_at_utc,
                   review_note
            FROM account_change_requests
            WHERE user_id = ?
            ORDER BY requested_at_utc DESC, change_request_id DESC
            LIMIT 1
            """,
            (current_user.user_id,),
        ).fetchone()
    return jsonify({
        "status": "COMPLETED",
        "request": dict(row) if row else None,
    }), 200


@auth_blueprint.post("/api/auth/profile-change-request")
@login_required
def request_profile_change():
    payload = request.get_json(silent=True) or {}
    username = normalize_username(payload.get("username"))
    email = normalize_email(payload.get("email"))
    display_name = str(payload.get("displayName") or "").strip()
    if not username or len(username) > 80:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Username must contain between 1 and 80 characters.",
        }), 400
    if not display_name or len(display_name) > 120:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Display Name must contain between 1 and 120 characters.",
        }), 400
    if len(email) > 254 or "@" not in email:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Enter a valid email address.",
        }), 400

    now = utc_now_text()
    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        is_admin = current_user.approved_role == "ADMIN"
        existing = connection.execute(
            """
            SELECT change_request_id, request_type
            FROM account_change_requests
            WHERE user_id = ? AND status = 'PENDING'
            """,
            (current_user.user_id,),
        ).fetchone()
        if is_admin:
            conflict = connection.execute(
                """
                SELECT username, email
                FROM users
                WHERE user_id != ?
                  AND deleted_at_utc IS NULL
                  AND (LOWER(username) = LOWER(?) OR LOWER(email) = LOWER(?))
                LIMIT 1
                """,
                (current_user.user_id, username, email),
            ).fetchone()
            if conflict:
                return jsonify({
                    "status": "PROFILE_CONFLICT",
                    "message": "That username or email address is already in use.",
                }), 409

            current_row = connection.execute(
                """
                SELECT username, email, display_name
                FROM users
                WHERE user_id = ?
                  AND deleted_at_utc IS NULL
                """,
                (current_user.user_id,),
            ).fetchone()
            if current_row is None:
                return jsonify({
                    "status": "NOT_FOUND",
                    "message": "The account was not found.",
                }), 404

            current_profile = dict(current_row)
            updated_profile = {
                "username": username,
                "email": email,
                "display_name": display_name,
            }
            if current_profile == updated_profile:
                return jsonify({
                    "status": "NO_CHANGE",
                    "message": "The profile has no changes to save.",
                }), 400

            connection.execute(
                """
                UPDATE users
                SET username = ?, email = ?, display_name = ?
                WHERE user_id = ?
                """,
                (username, email, display_name, current_user.user_id),
            )
            cancelled_request_ids = []
            if existing and existing["request_type"] == "PROFILE_UPDATE":
                connection.execute(
                    """
                    UPDATE account_change_requests
                    SET status = 'CANCELLED',
                        reviewed_at_utc = ?,
                        reviewed_by_user_id = ?,
                        review_note = 'Superseded by direct Administrator profile update.'
                    WHERE change_request_id = ?
                      AND status = 'PENDING'
                    """,
                    (now, current_user.user_id, existing["change_request_id"]),
                )
                cancelled_request_ids.append(existing["change_request_id"])
            record_audit(
                connection,
                current_user.user_id,
                "ADMIN_PROFILE_UPDATED",
                "USER",
                current_user.user_id,
                {
                    "changedFields": [
                        key for key, value in updated_profile.items()
                        if current_profile[key] != value
                    ],
                    "cancelledRequestIds": cancelled_request_ids,
                },
                now,
            )
            connection.commit()
            return jsonify({
                "status": "COMPLETED",
                "message": "Your profile was updated",
                "profile": updated_profile,
            }), 200

        if existing:
            return jsonify({
                "status": "PENDING_REQUEST_EXISTS",
                "message": "An account change request is already awaiting Administrator review.",
            }), 409

        current_row = connection.execute(
            """
            SELECT username, email, display_name
            FROM users
            WHERE user_id = ?
            """,
            (current_user.user_id,),
        ).fetchone()
        current_profile = dict(current_row)
        requested_profile = {
            "username": username,
            "email": email,
            "display_name": display_name,
        }
        if current_profile == requested_profile:
            return jsonify({
                "status": "NO_CHANGE",
                "message": "The profile has no changes to submit.",
            }), 400
        cursor = connection.execute(
            """
            INSERT INTO account_change_requests
            (
                user_id, request_type, current_profile_json,
                requested_profile_json, status, requested_at_utc
            )
            VALUES (?, 'PROFILE_UPDATE', ?, ?, 'PENDING', ?)
            """,
            (
                current_user.user_id,
                json.dumps(current_profile),
                json.dumps(requested_profile),
                now,
            ),
        )
        record_audit(
            connection,
            current_user.user_id,
            "PROFILE_CHANGE_REQUESTED",
            "ACCOUNT_CHANGE_REQUEST",
            cursor.lastrowid,
            {
                "changedFields": [
                    key for key, value in requested_profile.items()
                    if current_profile[key] != value
                ],
            },
            now,
        )
        connection.commit()

    return jsonify({
        "status": "PENDING_APPROVAL",
        "message": "Your profile change request was sent to an Administrator for approval.",
    }), 201


@auth_blueprint.post("/api/auth/account-change-request/cancel")
@login_required
def cancel_account_change_request():
    now = utc_now_text()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE account_change_requests
            SET status = 'CANCELLED', reviewed_at_utc = ?,
                review_note = 'Cancelled by requester.'
            WHERE user_id = ? AND status = 'PENDING'
            """,
            (now, current_user.user_id),
        )
        if cursor.rowcount:
            record_audit(
                connection,
                current_user.user_id,
                "ACCOUNT_CHANGE_REQUEST_CANCELLED",
                "ACCOUNT_CHANGE_REQUEST",
                None,
                {},
                now,
            )
        connection.commit()
    if cursor.rowcount == 0:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "No pending account change request was found.",
        }), 404
    return jsonify({
        "status": "COMPLETED",
        "message": "Your pending request was cancelled.",
    }), 200


@auth_blueprint.post("/api/auth/delete-account")
def delete_own_account():
    if not current_user.is_authenticated:
        return jsonify({
            "status": "UNAUTHORIZED",
            "message": "Authentication is required.",
        }), 401

    payload = request.get_json(silent=True) or {}
    password = str(payload.get("password", ""))
    if not password:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Enter your current password to delete the account.",
        }), 400

    with get_connection() as connection:
        user_row = connection.execute(
            "SELECT password_hash FROM users WHERE user_id = ?",
            (current_user.user_id,),
        ).fetchone()

    if user_row is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "The account was not found.",
        }), 404

    try:
        password_is_valid = password_hasher.verify(
            user_row["password_hash"],
            password,
        )
    except VerifyMismatchError:
        password_is_valid = False
    except (InvalidHashError, VerificationError):
        current_app.logger.exception(
            "Unable to verify password for account deletion."
        )
        return jsonify({
            "status": "PASSWORD_HASH_ERROR",
            "message": "The account password could not be verified.",
        }), 500

    if not password_is_valid:
        return jsonify({
            "status": "INVALID_PASSWORD",
            "message": "The current password is incorrect.",
        }), 403

    now = utc_now_text()
    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            """
            SELECT change_request_id
            FROM account_change_requests
            WHERE user_id = ? AND status = 'PENDING'
            """,
            (current_user.user_id,),
        ).fetchone()
        if existing:
            return jsonify({
                "status": "PENDING_REQUEST_EXISTS",
                "message": "An account change request is already awaiting Administrator review.",
            }), 409

        profile_row = connection.execute(
            """
            SELECT username, email, display_name
            FROM users
            WHERE user_id = ?
            """,
            (current_user.user_id,),
        ).fetchone()
        cursor = connection.execute(
            """
            INSERT INTO account_change_requests
            (
                user_id, request_type, current_profile_json, reason,
                status, requested_at_utc
            )
            VALUES (?, 'ACCOUNT_DELETION', ?, ?, 'PENDING', ?)
            """,
            (
                current_user.user_id,
                json.dumps(dict(profile_row)),
                "User requested account deletion.",
                now,
            ),
        )
        record_audit(
            connection,
            current_user.user_id,
            "ACCOUNT_DELETION_REQUESTED",
            "ACCOUNT_CHANGE_REQUEST",
            cursor.lastrowid,
            {},
            now,
        )
        connection.commit()

    return jsonify({
        "status": "PENDING_APPROVAL",
        "message": "Your account deletion request was sent to an Administrator for approval.",
    }), 201