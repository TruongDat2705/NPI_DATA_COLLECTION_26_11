import sqlite3
import json
import math
import secrets
from datetime import datetime, timedelta, timezone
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

from app.decorators import require_role
from app.models import User
from app.security import (
    check_rate_limit,
    clear_csrf_cookie,
    clear_rate_limit_bucket,
    database_path_from_connection,
    get_csrf_token,
    record_rate_limit_hit,
    set_password_change_required,
)
from src.database import (
    get_connection,
)
from src.activity import (
    notify_user,
    record_audit,
)
from src.session_management import (
    register_session,
    revoke_all_user_sessions,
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
_DUMMY_PASSWORD_HASH = password_hasher.hash(
    "npi-timing-equalizer-not-a-real-secret"
)

LOGIN_IP_RATE_LIMIT = 15
REGISTER_IP_RATE_LIMIT = 10
SENSITIVE_ACTION_RATE_LIMIT = 10
RATE_LIMIT_WINDOW_SECONDS = 900
MAX_FAILED_LOGIN_ATTEMPTS = 5
ACCOUNT_LOCKOUT_SECONDS = 900


def _client_ip():
    return (request.remote_addr or "unknown").strip()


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


def _notify_active_admins(connection, notification_type, title, message, created_at):
    """Send a notification to every active Administrator account."""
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
            notification_type,
            title,
            message,
            created_at,
        )


def _is_valid_email(email):
    if not email or len(email) > 254:
        return False
    if any(ch.isspace() or ord(ch) < 32 for ch in email):
        return False
    local, sep, domain = email.partition("@")
    return bool(sep and local and domain and "@" not in domain)


def _rate_limited_response(retry_after, message=None):
    response = make_response(
        jsonify({
            "status": "RATE_LIMITED",
            "message": (
                message
                or "Too many attempts. Please wait and try again."
            ),
        }),
        429,
    )
    response.headers["Retry-After"] = str(max(1, int(retry_after)))
    response.headers["Cache-Control"] = "no-store"
    return response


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
    get_csrf_token()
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
    get_csrf_token()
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


@auth_blueprint.get("/api/auth/csrf-token")
def csrf_token_endpoint():
    token = get_csrf_token()
    response = make_response(
        jsonify({
            "status": "COMPLETED",
            "csrfToken": token,
        }),
        200,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@auth_blueprint.post("/api/auth/register")
def register():
    register_bucket = f"register_ip:{_client_ip()}"
    allowed, retry_after = check_rate_limit(
        register_bucket,
        REGISTER_IP_RATE_LIMIT,
        RATE_LIMIT_WINDOW_SECONDS,
        connection_factory=get_connection,
    )
    if not allowed:
        return _rate_limited_response(retry_after)
    record_rate_limit_hit(
        register_bucket,
        RATE_LIMIT_WINDOW_SECONDS,
        connection_factory=get_connection,
    )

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

    if not display_name or len(display_name) > 120:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Display Name must contain between 1 and 120 characters."
            ),
        }), 400

    if not username or len(username) > 80:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Username must contain between 1 and 80 characters."
            ),
        }), 400

    if not email:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Email is required."
            ),
        }), 400

    if not _is_valid_email(email):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Please enter a valid email address."
            ),
        }), 400

    if len(password) < 5:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Password must contain at least "
                "5 characters."
            ),
        }), 400

    if len(password) > 256:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Password cannot exceed 256 characters."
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
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute(
                "SELECT 1 FROM users WHERE LOWER(username) = LOWER(?) LIMIT 1",
                (username,),
            ).fetchone() is not None:
                return jsonify({
                    "status": "CONFLICT",
                    "message": "This username is already registered.",
                }), 409
            if connection.execute(
                "SELECT 1 FROM users WHERE LOWER(email) = LOWER(?) LIMIT 1",
                (email,),
            ).fetchone() is not None:
                return jsonify({
                    "status": "CONFLICT",
                    "message": "This email address is already registered.",
                }), 409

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

            _notify_active_admins(
                connection,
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
    login_bucket = f"login_ip:{_client_ip()}"
    allowed, retry_after = check_rate_limit(
        login_bucket,
        LOGIN_IP_RATE_LIMIT,
        RATE_LIMIT_WINDOW_SECONDS,
        connection_factory=get_connection,
    )
    if not allowed:
        return _rate_limited_response(
            retry_after,
            "Too many failed sign-in attempts. Please wait and try again.",
        )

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

    if len(username) > 120 or len(password) > 256:
        record_rate_limit_hit(
            login_bucket,
            RATE_LIMIT_WINDOW_SECONDS,
            connection_factory=get_connection,
        )
        return jsonify({
            "status": "INVALID_LOGIN",
            "message": (
                "Invalid username or password."
            ),
        }), 401

    with get_connection() as connection:
        login_db_path = database_path_from_connection(connection)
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
              AND deleted_at_utc IS NULL
            """,
            (username,),
        ).fetchone()

    if user_row is None:
        try:
            password_hasher.verify(_DUMMY_PASSWORD_HASH, password)
        except (VerifyMismatchError, InvalidHashError, VerificationError):
            pass
        record_rate_limit_hit(
            login_bucket,
            RATE_LIMIT_WINDOW_SECONDS,
            connection_factory=get_connection,
        )
        return jsonify({
            "status": "INVALID_LOGIN",
            "message": (
                "Invalid username or password."
            ),
        }), 401

    now_dt = datetime.now(timezone.utc)
    locked_until = _parse_utc(user_row["locked_until_utc"])
    if locked_until is not None and locked_until > now_dt:
        lock_retry_after = max(
            1,
            int(math.ceil((locked_until - now_dt).total_seconds())),
        )
        with get_connection() as connection:
            record_audit(
                connection,
                user_row["user_id"],
                "LOGIN_BLOCKED_LOCKED",
                "USER",
                user_row["user_id"],
                {"lockedUntilUtc": user_row["locked_until_utc"]},
                now_dt.isoformat(),
            )
            connection.commit()
        response = make_response(
            jsonify({
                "status": "ACCOUNT_LOCKED",
                "message": (
                    "Too many failed sign-in attempts. "
                    "Please wait and try again."
                ),
            }),
            429,
        )
        response.headers["Retry-After"] = str(lock_retry_after)
        response.headers["Cache-Control"] = "no-store"
        return response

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
        current_app.logger.exception(
            "Unable to verify stored password hash for user %s.",
            user_row["user_id"],
        )
        return jsonify({
            "status": "PASSWORD_HASH_ERROR",
            "message": (
                "The stored password data is invalid. "
                "Please reset the account password."
            ),
        }), 500

    if not password_is_valid:
        record_rate_limit_hit(
            login_bucket,
            RATE_LIMIT_WINDOW_SECONDS,
            connection_factory=get_connection,
        )
        with get_connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            current_state = connection.execute(
                """
                SELECT failed_login_count, locked_until_utc
                FROM users
                WHERE user_id = ?
                """,
                (user_row["user_id"],),
            ).fetchone()
            prior_lock = (
                _parse_utc(current_state["locked_until_utc"])
                if current_state is not None
                else None
            )
            prior_count = (
                0
                if (prior_lock is not None and prior_lock <= now_dt)
                else int((current_state["failed_login_count"] if current_state else 0) or 0)
            )
            new_count = prior_count + 1
            new_locked_until = None
            if new_count >= MAX_FAILED_LOGIN_ATTEMPTS:
                new_locked_until = (
                    now_dt + timedelta(seconds=ACCOUNT_LOCKOUT_SECONDS)
                ).isoformat()
            connection.execute(
                """
                UPDATE users
                SET failed_login_count = ?,
                    locked_until_utc = ?
                WHERE user_id = ?
                """,
                (
                    new_count,
                    new_locked_until,
                    user_row["user_id"],
                ),
            )
            if new_locked_until is not None:
                record_audit(
                    connection,
                    user_row["user_id"],
                    "ACCOUNT_LOCKED",
                    "USER",
                    user_row["user_id"],
                    {
                        "failedAttempts": new_count,
                        "lockedUntilUtc": new_locked_until,
                    },
                    now_dt.isoformat(),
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
        user_row,
        database_path=login_db_path,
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
    session.permanent = True
    login_user(
        user,
        remember=False,
        fresh=True,
    )
    session["auth_version"] = user.auth_version
    session_id = secrets.token_urlsafe(32)
    session["session_management_id"] = session_id
    csrf_token = get_csrf_token(rotate=True)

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

    response = make_response(
        jsonify({
            "status": "COMPLETED",
            "message": (
                "Sign-in completed successfully."
            ),
            "csrfToken": csrf_token,
            "user": {
                "userId": user.user_id,
                "username": user.username,
                "displayName": user.display_name,
                "email": user.email,
                "role": user.approved_role,
                "accountStatus": (
                    user.account_status
                ),
                "mustChangePassword": bool(
                    getattr(user, "must_change_password", False)
                ),
            },
        }),
        200,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@auth_blueprint.get("/api/me")
def current_user_information():
    if not current_user.is_authenticated:
        return jsonify({
            "status": "UNAUTHORIZED",
            "message": "Authentication is required.",
        }), 401

    csrf_token = get_csrf_token()
    response = make_response(
        jsonify({
            "status": "COMPLETED",
            "csrfToken": csrf_token,
            "user": {
                "userId": current_user.user_id,
                "username": current_user.username,
                "displayName": current_user.display_name,
                "email": current_user.email,
                "requestedRole": current_user.requested_role,
                "role": current_user.approved_role,
                "accountStatus": current_user.account_status,
                "mustChangePassword": bool(
                    getattr(current_user, "must_change_password", False)
                ),
            },
        }),
        200,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@auth_blueprint.post("/api/auth/logout")
def logout():
    if current_user.is_authenticated:
        revoke_session(
            session.get("session_management_id"),
            current_user.user_id,
        )
        logout_user()
    session.clear()

    response = make_response(
        jsonify({
            "status": "COMPLETED",
            "message": "Sign-out completed successfully.",
        }),
        200,
    )
    clear_csrf_cookie(response)
    response.headers["Cache-Control"] = "no-store"
    return response


@auth_blueprint.post("/api/auth/change-password")
@login_required
def change_password():
    rate_bucket = f"change_pw:{current_user.user_id}"
    allowed, retry_after = check_rate_limit(
        rate_bucket,
        SENSITIVE_ACTION_RATE_LIMIT,
        RATE_LIMIT_WINDOW_SECONDS,
        connection_factory=get_connection,
    )
    if not allowed:
        return _rate_limited_response(retry_after)

    payload = request.get_json(silent=True) or {}
    current_password = str(payload.get("currentPassword") or "")
    new_password = str(payload.get("newPassword") or "")
    confirm_password = str(payload.get("confirmPassword") or "")

    if not current_password:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Enter your current password.",
        }), 400
    if len(current_password) > 256:
        record_rate_limit_hit(
            rate_bucket,
            RATE_LIMIT_WINDOW_SECONDS,
            connection_factory=get_connection,
        )
        return jsonify({
            "status": "INVALID_PASSWORD",
            "message": "The current password is incorrect.",
        }), 403
    if len(new_password) < 5:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "New password must contain at least 5 characters.",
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

    new_session_id = secrets.token_urlsafe(32)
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
            now = utc_now_text()
            connection.execute(
                """
                UPDATE users
                SET password_hash = ?,
                    auth_version = ?
                WHERE user_id = ?
                """,
                (
                    new_password_hash,
                    new_auth_version,
                    current_user.user_id,
                ),
            )
            revoke_all_user_sessions(
                current_user.user_id,
                connection=connection,
                now=now,
            )
            register_session(
                new_session_id,
                current_user.user_id,
                session_device_label(request.headers.get("User-Agent")),
                connection=connection,
            )
            record_audit(
                connection,
                current_user.user_id,
                "USER_PASSWORD_CHANGED",
                "USER",
                current_user.user_id,
                {"sessionsRevoked": True},
                now,
            )
            connection.commit()
            set_password_change_required(
                current_user.user_id,
                False,
                connection=connection,
            )
    except VerifyMismatchError:
        record_rate_limit_hit(
            rate_bucket,
            RATE_LIMIT_WINDOW_SECONDS,
            connection_factory=get_connection,
        )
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

    clear_rate_limit_bucket(rate_bucket, connection_factory=get_connection)
    session["auth_version"] = new_auth_version
    session["session_management_id"] = new_session_id
    csrf_token = get_csrf_token(rotate=True)
    response = make_response(
        jsonify({
            "status": "COMPLETED",
            "csrfToken": csrf_token,
            "message": "Your password was changed. Other active sessions were signed out.",
        }),
        200,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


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
    if not _is_valid_email(email):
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
        _notify_active_admins(
            connection,
            "ACCOUNT_CHANGE_REQUESTED",
            "New profile change request",
            f"{current_profile['display_name'] or current_profile['username']} "
            "submitted a profile change request for approval.",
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
@require_role("ADMIN", "OWNER", "OPERATOR")
def delete_own_account():
    rate_bucket = f"delete_acct:{current_user.user_id}"
    allowed, retry_after = check_rate_limit(
        rate_bucket,
        SENSITIVE_ACTION_RATE_LIMIT,
        RATE_LIMIT_WINDOW_SECONDS,
        connection_factory=get_connection,
    )
    if not allowed:
        return _rate_limited_response(retry_after)

    payload = request.get_json(silent=True) or {}
    password = str(payload.get("password", ""))
    if not password:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Enter your current password to delete the account.",
        }), 400
    if len(password) > 256:
        record_rate_limit_hit(
            rate_bucket,
            RATE_LIMIT_WINDOW_SECONDS,
            connection_factory=get_connection,
        )
        return jsonify({
            "status": "INVALID_PASSWORD",
            "message": "The current password is incorrect.",
        }), 403

    with get_connection() as connection:
        user_row = connection.execute(
            "SELECT password_hash FROM users WHERE user_id = ? AND deleted_at_utc IS NULL",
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
        record_rate_limit_hit(
            rate_bucket,
            RATE_LIMIT_WINDOW_SECONDS,
            connection_factory=get_connection,
        )
        return jsonify({
            "status": "INVALID_PASSWORD",
            "message": "The current password is incorrect.",
        }), 403

    clear_rate_limit_bucket(rate_bucket, connection_factory=get_connection)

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
        _notify_active_admins(
            connection,
            "ACCOUNT_CHANGE_REQUESTED",
            "New account deletion request",
            f"{profile_row['display_name'] or profile_row['username']} "
            "requested account deletion for approval.",
            now,
        )
        connection.commit()

    return jsonify({
        "status": "PENDING_APPROVAL",
        "message": "Your account deletion request was sent to an Administrator for approval.",
    }), 201