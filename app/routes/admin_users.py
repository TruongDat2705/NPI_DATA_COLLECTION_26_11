import sqlite3
import json
import secrets
from argon2 import PasswordHasher
from flask import jsonify, make_response, request
from flask_login import current_user
from app.decorators import require_role
from app.security import set_password_change_required
from src.database import get_connection
from src.account_deletion import anonymize_account, anonymize_account_in_connection
from src.activity import notify_user, record_audit
from src.session_management import revoke_all_user_sessions
from app.routes.admin import ALLOWED_ACCOUNT_ROLES, admin_blueprint, utc_now_text

password_hasher = PasswordHasher()


@admin_blueprint.post("/api/admin/users/<int:user_id>/reset-password")
@require_role("ADMIN")
def reset_user_password(user_id):
    if user_id == current_user.user_id:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Use My Profile to change your own password.",
        }), 400

    temporary_password = secrets.token_urlsafe(24)
    now = utc_now_text()
    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        user_row = connection.execute(
            """
            SELECT user_id, username, account_status, is_active,
                   deleted_at_utc, auth_version
            FROM users
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()
        if user_row is None or user_row["deleted_at_utc"] is not None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "User was not found.",
            }), 404
        if (
            user_row["account_status"] != "ACTIVE"
            or not user_row["is_active"]
        ):
            return jsonify({
                "status": "INVALID_STATUS",
                "message": "Only active accounts can have their password reset.",
            }), 409

        new_auth_version = int(user_row["auth_version"]) + 1
        connection.execute(
            """
            UPDATE users
            SET password_hash = ?,
                auth_version = ?,
                failed_login_count = 0,
                locked_until_utc = NULL
            WHERE user_id = ?
            """,
            (
                password_hasher.hash(temporary_password),
                new_auth_version,
                user_id,
            ),
        )
        connection.execute(
            """
            UPDATE user_sessions
            SET revoked_at_utc = ?
            WHERE user_id = ? AND revoked_at_utc IS NULL
            """,
            (now, user_id),
        )
        record_audit(
            connection,
            current_user.user_id,
            "USER_PASSWORD_RESET",
            "USER",
            user_id,
            {"username": user_row["username"], "sessionsRevoked": True},
            now,
        )
        connection.commit()
        set_password_change_required(
            user_id,
            True,
            auth_version=new_auth_version,
            connection=connection,
        )

    response = make_response(jsonify({
        "status": "COMPLETED",
        "username": user_row["username"],
        "temporaryPassword": temporary_password,
        "message": (
            "Temporary password created. It is shown only once; share it "
            "securely and have the user change it after signing in."
        ),
    }), 200)
    response.headers["Cache-Control"] = "no-store"
    return response


@admin_blueprint.get("/api/admin/users/pending")
@require_role("ADMIN")
def pending_users():
    with get_connection() as connection:
        rows = connection.execute(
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
                requested_at_utc
            FROM users
            WHERE account_status = 'PENDING_APPROVAL'
              AND deleted_at_utc IS NULL
            ORDER BY requested_at_utc, user_id
            """
        ).fetchall()

    return jsonify({
        "status": "COMPLETED",
        "users": [dict(row) for row in rows],
    }), 200
@admin_blueprint.get("/api/admin/users")
@require_role("ADMIN")
def all_users():
    with get_connection() as connection:
        rows = connection.execute(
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
                requested_at_utc
            FROM users
            WHERE deleted_at_utc IS NULL
            ORDER BY requested_at_utc DESC, user_id DESC
            """
        ).fetchall()

    return jsonify({
        "status": "COMPLETED",
        "users": [dict(row) for row in rows],
    }), 200
@admin_blueprint.get("/api/admin/work-queue-counts")
@require_role("ADMIN")
def admin_work_queue_counts():
    with get_connection() as connection:
        pending_users = connection.execute(
            """
            SELECT COUNT(*)
            FROM users
            WHERE account_status = 'PENDING_APPROVAL'
              AND deleted_at_utc IS NULL
            """
        ).fetchone()[0]
        pending_account_changes = connection.execute(
            """
            SELECT COUNT(*)
            FROM account_change_requests AS requests
            JOIN users ON users.user_id = requests.user_id
            WHERE requests.status = 'PENDING'
              AND users.deleted_at_utc IS NULL
              AND NOT EXISTS (
                  SELECT 1
                  FROM account_change_request_reads AS reads
                  WHERE reads.admin_user_id = ?
                    AND reads.change_request_id =
                        requests.change_request_id
              )
            """,
            (current_user.user_id,),
        ).fetchone()[0]
        open_tickets = connection.execute(
            """
            SELECT COUNT(*)
            FROM request_tickets
            WHERE status IN ('OPEN', 'IN_PROGRESS')
            """
        ).fetchone()[0]

    return jsonify({
        "status": "COMPLETED",
        "pendingUsers": pending_users,
        "pendingAccountChanges": pending_account_changes,
        "openTickets": open_tickets,
    }), 200
@admin_blueprint.post("/api/admin/account-change-requests/read")
@require_role("ADMIN")
def mark_account_change_requests_read():
    with get_connection() as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO account_change_request_reads
                (admin_user_id, change_request_id, read_at_utc)
            SELECT ?, change_request_id, ?
            FROM account_change_requests
            WHERE status = 'PENDING'
            """,
            (current_user.user_id, utc_now_text()),
        )

    return jsonify({
        "status": "COMPLETED",
    }), 200
@admin_blueprint.get("/api/admin/account-change-requests")
@require_role("ADMIN")
def pending_account_change_requests():
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT
                requests.change_request_id,
                requests.user_id,
                users.username,
                users.email,
                users.display_name,
                users.approved_role,
                requests.request_type,
                requests.current_profile_json,
                requests.requested_profile_json,
                requests.reason,
                requests.requested_at_utc
            FROM account_change_requests AS requests
            JOIN users ON users.user_id = requests.user_id
            WHERE requests.status = 'PENDING'
              AND users.deleted_at_utc IS NULL
            ORDER BY requests.requested_at_utc, requests.change_request_id
            LIMIT 500
            """
        ).fetchall()

    return jsonify({
        "status": "COMPLETED",
        "requests": [dict(row) for row in rows],
    }), 200
@admin_blueprint.post(
    "/api/admin/account-change-requests/<int:change_request_id>/decision"
)
@require_role("ADMIN")
def decide_account_change_request(change_request_id):
    payload = request.get_json(silent=True) or {}
    decision = str(payload.get("decision") or "").strip().upper()
    review_note = str(payload.get("note") or "").strip()
    if decision not in ("APPROVE", "REJECT"):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Decision must be APPROVE or REJECT.",
        }), 400
    if len(review_note) > 1000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Review note cannot exceed 1,000 characters.",
        }), 400

    now = utc_now_text()
    try:
        with get_connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            change_request = connection.execute(
                """
                SELECT change_request_id, user_id, request_type,
                       requested_profile_json, status
                FROM account_change_requests
                WHERE change_request_id = ?
                """,
                (change_request_id,),
            ).fetchone()
            if change_request is None:
                return jsonify({
                    "status": "NOT_FOUND",
                    "message": "Account change request was not found.",
                }), 404
            if change_request["status"] != "PENDING":
                return jsonify({
                    "status": "INVALID_STATUS",
                    "message": "This account change request is no longer pending.",
                }), 409
            if change_request["user_id"] == current_user.user_id:
                return jsonify({
                    "status": "SELF_APPROVAL_FORBIDDEN",
                    "message": "Another Administrator must review your own account change request.",
                }), 403

            if decision == "APPROVE":
                if change_request["request_type"] == "PROFILE_UPDATE":
                    profile = json.loads(
                        change_request["requested_profile_json"] or "{}"
                    )
                    username_conflict = connection.execute(
                        """
                        SELECT 1
                        FROM users
                        WHERE LOWER(username) = LOWER(?)
                          AND user_id != ?
                        LIMIT 1
                        """,
                        (profile["username"], change_request["user_id"]),
                    ).fetchone()
                    if username_conflict is not None:
                        return jsonify({
                            "status": "CONFLICT",
                            "message": "The requested username is already in use.",
                        }), 409
                    email_conflict = connection.execute(
                        """
                        SELECT 1
                        FROM users
                        WHERE LOWER(email) = LOWER(?)
                          AND user_id != ?
                        LIMIT 1
                        """,
                        (profile["email"], change_request["user_id"]),
                    ).fetchone()
                    if email_conflict is not None:
                        return jsonify({
                            "status": "CONFLICT",
                            "message": "The requested email address is already in use.",
                        }), 409
                    updated = connection.execute(
                        """
                        UPDATE users
                        SET username = ?, email = ?, display_name = ?
                        WHERE user_id = ? AND deleted_at_utc IS NULL
                        """,
                        (
                            profile["username"],
                            profile["email"],
                            profile["display_name"],
                            change_request["user_id"],
                        ),
                    )
                    if updated.rowcount != 1:
                        return jsonify({
                            "status": "NOT_FOUND",
                            "message": "The account was not found.",
                        }), 404
                    action_code = "PROFILE_CHANGE_APPROVED"
                else:
                    deletion_result = anonymize_account_in_connection(
                        connection,
                        change_request["user_id"],
                        current_user.user_id,
                        "USER_REQUEST_APPROVED",
                        now,
                        exclude_change_request_id=change_request_id,
                    )
                    if deletion_result == "LAST_ADMIN":
                        return jsonify({
                            "status": "LAST_ADMIN",
                            "message": "The last active Administrator cannot be deleted.",
                        }), 409
                    if deletion_result == "NOT_FOUND":
                        return jsonify({
                            "status": "NOT_FOUND",
                            "message": "The account was not found.",
                        }), 404
                    action_code = "ACCOUNT_DELETION_APPROVED"
            else:
                action_code = (
                    "PROFILE_CHANGE_REJECTED"
                    if change_request["request_type"] == "PROFILE_UPDATE"
                    else "ACCOUNT_DELETION_REJECTED"
                )

            final_status = (
                "APPROVED" if decision == "APPROVE" else "REJECTED"
            )
            connection.execute(
                """
                UPDATE account_change_requests
                SET status = ?, reviewed_at_utc = ?,
                    reviewed_by_user_id = ?, review_note = ?
                WHERE change_request_id = ?
                """,
                (
                    final_status,
                    now,
                    current_user.user_id,
                    review_note or None,
                    change_request_id,
                ),
            )
            record_audit(
                connection,
                current_user.user_id,
                action_code,
                "ACCOUNT_CHANGE_REQUEST",
                change_request_id,
                {
                    "userId": change_request["user_id"],
                    "requestType": change_request["request_type"],
                    "reviewNote": review_note or None,
                },
                now,
            )
            if (
                decision == "REJECT"
                or change_request["request_type"] == "PROFILE_UPDATE"
            ):
                notify_user(
                    connection,
                    change_request["user_id"],
                    None,
                    f"ACCOUNT_CHANGE_{final_status}",
                    "Account change request reviewed",
                    review_note
                    or f"Your {change_request['request_type'].replace('_', ' ').lower()} request was {final_status.lower()}.",
                    now,
                )
            connection.commit()
    except sqlite3.IntegrityError as error:
        message = str(error)
        if "users.username" in message:
            return jsonify({
                "status": "CONFLICT",
                "message": "The requested username is already in use.",
            }), 409
        if "users.email" in message:
            return jsonify({
                "status": "CONFLICT",
                "message": "The requested email address is already in use.",
            }), 409
        return jsonify({
            "status": "CONFLICT",
            "message": "The account change could not be applied due to a conflict.",
        }), 409

    return jsonify({
        "status": "COMPLETED",
        "message": f"Account change request {final_status.lower()}.",
    }), 200
@admin_blueprint.get("/api/admin/audit-history")
@require_role("ADMIN")
def audit_history():
    try:
        limit = min(
            max(int(request.args.get("limit", "100")), 1),
            500,
        )
    except ValueError:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Limit must be a number between 1 and 500.",
        }), 400

    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT
                audit_logs.audit_log_id,
                audit_logs.user_id,
                COALESCE(users.display_name, users.username, 'Deleted account')
                    AS actor_name,
                audit_logs.action_code,
                audit_logs.entity_type,
                audit_logs.entity_id,
                audit_logs.detail_json,
                audit_logs.created_at_utc
            FROM audit_logs
            LEFT JOIN users ON users.user_id = audit_logs.user_id
            ORDER BY audit_logs.created_at_utc DESC,
                     audit_logs.audit_log_id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    return jsonify({
        "status": "COMPLETED",
        "events": [dict(row) for row in rows],
    }), 200
@admin_blueprint.post("/api/admin/users/<int:user_id>/delete")
@require_role("ADMIN")
def delete_user(user_id):
    if user_id == current_user.user_id:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": (
                "Use Delete My Account from the application and confirm "
                "your password to delete your own account."
            ),
        }), 400

    result = anonymize_account(
        user_id,
        current_user.user_id,
        "ADMIN",
    )

    if result == "LAST_ADMIN":
        return jsonify({
            "status": "LAST_ADMIN",
            "message": "The last active Administrator account cannot be deleted.",
        }), 409

    if result == "NOT_FOUND":
        return jsonify({
            "status": "NOT_FOUND",
            "message": "User was not found.",
        }), 404

    return jsonify({
        "status": "COMPLETED",
        "message": (
            "The account was deleted and personal account details "
            "were anonymized. Request and audit history is retained."
        ),
    }), 200
def _load_existing_user(connection, user_id):
    user_row = connection.execute(
        """
        SELECT user_id, username, display_name, approved_role,
               account_status, is_active, deleted_at_utc
        FROM users
        WHERE user_id = ?
        """,
        (user_id,),
    ).fetchone()
    if user_row is None or user_row["deleted_at_utc"] is not None:
        return None, (
            jsonify({
                "status": "NOT_FOUND",
                "message": "User was not found.",
            }),
            404,
        )
    return user_row, None


@admin_blueprint.post("/api/admin/users/<int:user_id>/promote-admin")
@require_role("ADMIN")
def promote_user_to_admin(user_id):
    if user_id == current_user.user_id:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Your account is already an Administrator.",
        }), 400

    now = utc_now_text()
    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        user_row, error_response = _load_existing_user(connection, user_id)
        if error_response is not None:
            return error_response

        if (
            user_row["account_status"] != "ACTIVE"
            or not user_row["is_active"]
            or user_row["approved_role"] not in ALLOWED_ACCOUNT_ROLES
        ):
            return jsonify({
                "status": "INVALID_STATUS",
                "message": (
                    "Only an active, approved Owner or Operator can be "
                    "promoted to Administrator."
                ),
            }), 409

        cursor = connection.execute(
            """
            UPDATE users
            SET approved_role = 'ADMIN',
                auth_version = COALESCE(auth_version, 1) + 1
            WHERE user_id = ?
              AND account_status = 'ACTIVE'
              AND is_active = 1
              AND approved_role = ?
              AND deleted_at_utc IS NULL
            """,
            (user_id, user_row["approved_role"]),
        )
        if cursor.rowcount != 1:
            return jsonify({
                "status": "CONFLICT",
                "message": "The user account changed concurrently. Refresh and try again.",
            }), 409
        revoke_all_user_sessions(user_id, connection=connection, now=now)
        record_audit(
            connection,
            current_user.user_id,
            "USER_PROMOTED_TO_ADMIN",
            "USER",
            user_id,
            {
                "username": user_row["username"],
                "displayName": user_row["display_name"],
                "previousRole": user_row["approved_role"],
                "newRole": "ADMIN",
                "sessionsRevoked": True,
            },
            now,
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": "User promoted to Administrator.",
    }), 200


@admin_blueprint.post("/api/admin/users/<int:user_id>/suspend")
@require_role("ADMIN")
def suspend_user(user_id):
    if user_id == current_user.user_id:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "You cannot suspend your own account.",
        }), 400

    payload = request.get_json(silent=True) or {}
    reason = str(payload.get("reason") or "").strip()
    if len(reason) > 500:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Suspension reason cannot exceed 500 characters.",
        }), 400

    now = utc_now_text()
    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        user_row, error_response = _load_existing_user(connection, user_id)
        if error_response is not None:
            return error_response

        if user_row["account_status"] != "ACTIVE" or not user_row["is_active"]:
            return jsonify({
                "status": "INVALID_STATUS",
                "message": "Only active accounts can be suspended.",
            }), 409

        if user_row["approved_role"] == "ADMIN":
            other_admins = connection.execute(
                """
                SELECT COUNT(*)
                FROM users
                WHERE approved_role = 'ADMIN'
                  AND account_status = 'ACTIVE'
                  AND is_active = 1
                  AND deleted_at_utc IS NULL
                  AND user_id != ?
                """,
                (user_id,),
            ).fetchone()[0]
            if other_admins < 1:
                return jsonify({
                    "status": "LAST_ADMIN",
                    "message": "The last active Administrator account cannot be suspended.",
                }), 409

        cursor = connection.execute(
            """
            UPDATE users
            SET account_status = 'SUSPENDED',
                auth_version = COALESCE(auth_version, 1) + 1
            WHERE user_id = ?
              AND account_status = 'ACTIVE'
              AND is_active = 1
              AND deleted_at_utc IS NULL
            """,
            (user_id,),
        )
        if cursor.rowcount != 1:
            return jsonify({
                "status": "CONFLICT",
                "message": "The user account changed concurrently. Refresh and try again.",
            }), 409

        revoke_all_user_sessions(user_id, connection=connection, now=now)
        record_audit(
            connection,
            current_user.user_id,
            "USER_SUSPENDED",
            "USER",
            user_id,
            {
                "username": user_row["username"],
                "displayName": user_row["display_name"],
                "reason": reason,
                "sessionsRevoked": True,
            },
            now,
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": "User account suspended.",
    }), 200


@admin_blueprint.post("/api/admin/users/<int:user_id>/reactivate")
@require_role("ADMIN")
def reactivate_user(user_id):
    now = utc_now_text()
    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        user_row, error_response = _load_existing_user(connection, user_id)
        if error_response is not None:
            return error_response

        if user_row["account_status"] != "SUSPENDED":
            return jsonify({
                "status": "INVALID_STATUS",
                "message": "Only suspended accounts can be reactivated.",
            }), 409

        cursor = connection.execute(
            """
            UPDATE users
            SET account_status = 'ACTIVE',
                is_active = 1,
                failed_login_count = 0,
                locked_until_utc = NULL,
                auth_version = COALESCE(auth_version, 1) + 1
            WHERE user_id = ?
              AND account_status = 'SUSPENDED'
              AND deleted_at_utc IS NULL
            """,
            (user_id,),
        )
        if cursor.rowcount != 1:
            return jsonify({
                "status": "CONFLICT",
                "message": "The user account changed concurrently. Refresh and try again.",
            }), 409

        record_audit(
            connection,
            current_user.user_id,
            "USER_REACTIVATED",
            "USER",
            user_id,
            {
                "username": user_row["username"],
                "displayName": user_row["display_name"],
            },
            now,
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": "User account reactivated.",
    }), 200


@admin_blueprint.post("/api/admin/users/<int:user_id>/change-role")
@require_role("ADMIN")
def change_user_role(user_id):
    if user_id == current_user.user_id:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "You cannot change your own role.",
        }), 400

    payload = request.get_json(silent=True) or {}
    new_role = str(payload.get("role") or "").strip().upper()
    if new_role not in ALLOWED_ACCOUNT_ROLES:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Role must be OWNER or OPERATOR.",
        }), 400

    now = utc_now_text()
    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        user_row, error_response = _load_existing_user(connection, user_id)
        if error_response is not None:
            return error_response

        current_role = user_row["approved_role"]
        if (
            user_row["account_status"] != "ACTIVE"
            or not user_row["is_active"]
            or current_role not in ALLOWED_ACCOUNT_ROLES
        ):
            return jsonify({
                "status": "INVALID_STATUS",
                "message": "Only an active Owner or Operator role can be changed.",
            }), 409

        if current_role == new_role:
            return jsonify({
                "status": "NO_CHANGE",
                "message": f"User already has the {new_role} role.",
            }), 409

        if current_role == "OPERATOR":
            has_open_direct = connection.execute(
                """
                SELECT 1 FROM requests
                WHERE assigned_operator_user_id = ?
                  AND status NOT IN ('APPROVED', 'CANCELLED')
                LIMIT 1
                """,
                (user_id,),
            ).fetchone() is not None
            has_open_group = connection.execute(
                """
                SELECT 1
                FROM request_group_operators AS o
                JOIN request_group_processes AS p ON p.group_id = o.group_id
                JOIN requests AS r ON r.request_id = p.request_id
                WHERE o.operator_user_id = ?
                  AND r.status NOT IN ('APPROVED', 'CANCELLED')
                LIMIT 1
                """,
                (user_id,),
            ).fetchone() is not None
            has_open_work = has_open_direct or has_open_group
        else:
            has_open_req = connection.execute(
                """
                SELECT 1 FROM requests
                WHERE created_by_user_id = ?
                  AND status NOT IN ('APPROVED', 'CANCELLED')
                LIMIT 1
                """,
                (user_id,),
            ).fetchone() is not None
            has_open_group = connection.execute(
                """
                SELECT 1 FROM request_groups
                WHERE created_by_user_id = ?
                  AND status NOT IN ('APPROVED', 'CANCELLED')
                LIMIT 1
                """,
                (user_id,),
            ).fetchone() is not None
            has_open_work = has_open_req or has_open_group

        if has_open_work:
            return jsonify({
                "status": "CONFLICT",
                "message": "Finish or reassign open requests before changing this user's role.",
            }), 409

        cursor = connection.execute(
            """
            UPDATE users
            SET approved_role = ?,
                auth_version = COALESCE(auth_version, 1) + 1
            WHERE user_id = ?
              AND account_status = 'ACTIVE'
              AND is_active = 1
              AND approved_role = ?
              AND deleted_at_utc IS NULL
            """,
            (new_role, user_id, current_role),
        )
        if cursor.rowcount != 1:
            return jsonify({
                "status": "CONFLICT",
                "message": "The user account changed concurrently. Refresh and try again.",
            }), 409

        revoke_all_user_sessions(user_id, connection=connection, now=now)
        record_audit(
            connection,
            current_user.user_id,
            "USER_ROLE_CHANGED",
            "USER",
            user_id,
            {
                "username": user_row["username"],
                "displayName": user_row["display_name"],
                "previousRole": current_role,
                "newRole": new_role,
                "sessionsRevoked": True,
            },
            now,
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": f"User role changed to {new_role}.",
    }), 200
@admin_blueprint.post("/api/admin/users/<int:user_id>/approve")
@require_role("ADMIN")
def approve_user(user_id):
    payload = request.get_json(silent=True) or {}
    approved_role = str(payload.get("approvedRole", "")).strip().upper()
    note = str(payload.get("note", "")).strip()

    if approved_role not in ALLOWED_ACCOUNT_ROLES:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Approved Role must be OWNER or OPERATOR.",
        }), 400
    if len(note) > 1000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Approval note cannot exceed 1,000 characters.",
        }), 400

    now = utc_now_text()

    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        user_row = connection.execute(
            """
            SELECT
                user_id,
                requested_role,
                account_status
            FROM users
            WHERE user_id = ?
              AND deleted_at_utc IS NULL
            """,
            (user_id,),
        ).fetchone()

        if user_row is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "User was not found.",
            }), 404

        if user_row["account_status"] != "PENDING_APPROVAL":
            return jsonify({
                "status": "INVALID_STATUS",
                "message": "This account is not waiting for approval.",
            }), 409

        cursor = connection.execute(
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
              AND account_status = 'PENDING_APPROVAL'
            """,
            (approved_role, now, current_user.user_id, user_id),
        )
        if cursor.rowcount != 1:
            return jsonify({
                "status": "INVALID_STATUS",
                "message": "This account is no longer waiting for approval.",
            }), 409

        connection.execute(
            """
            INSERT INTO account_approval_history
            (
                user_id,
                requested_role,
                decision,
                decision_note,
                decided_by_user_id,
                decided_at_utc
            )
            VALUES (?, ?, 'APPROVED', ?, ?, ?)
            """,
            (
                user_id,
                user_row["requested_role"],
                note or f"Approved as {approved_role}",
                current_user.user_id,
                now,
            ),
        )
        record_audit(
            connection,
            current_user.user_id,
            "USER_APPROVED",
            "USER",
            str(user_id),
            {"approvedRole": approved_role, "note": note or None},
            now,
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": f"User approved as {approved_role}.",
    }), 200
@admin_blueprint.post("/api/admin/users/<int:user_id>/reject")
@require_role("ADMIN")
def reject_user(user_id):
    payload = request.get_json(silent=True) or {}
    note = str(payload.get("note", "")).strip()

    if not note:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "A rejection note is required.",
        }), 400
    if len(note) > 1000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Rejection note cannot exceed 1,000 characters.",
        }), 400

    now = utc_now_text()

    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        user_row = connection.execute(
            """
            SELECT user_id, requested_role, account_status
            FROM users
            WHERE user_id = ?
              AND deleted_at_utc IS NULL
            """,
            (user_id,),
        ).fetchone()

        if user_row is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "User was not found.",
            }), 404

        if user_row["account_status"] != "PENDING_APPROVAL":
            return jsonify({
                "status": "INVALID_STATUS",
                "message": "This account is not waiting for approval.",
            }), 409

        cursor = connection.execute(
            """
            UPDATE users
            SET
                approved_role = NULL,
                account_status = 'REJECTED',
                approved_at_utc = ?,
                approved_by_user_id = ?,
                is_active = 0
            WHERE user_id = ?
              AND account_status = 'PENDING_APPROVAL'
            """,
            (now, current_user.user_id, user_id),
        )
        if cursor.rowcount != 1:
            return jsonify({
                "status": "INVALID_STATUS",
                "message": "This account is no longer waiting for approval.",
            }), 409

        connection.execute(
            """
            INSERT INTO account_approval_history
            (
                user_id,
                requested_role,
                decision,
                decision_note,
                decided_by_user_id,
                decided_at_utc
            )
            VALUES (?, ?, 'REJECTED', ?, ?, ?)
            """,
            (
                user_id,
                user_row["requested_role"],
                note,
                current_user.user_id,
                now,
            ),
        )
        record_audit(
            connection,
            current_user.user_id,
            "USER_REJECTED",
            "USER",
            str(user_id),
            {"note": note},
            now,
        )
        connection.commit()

    return jsonify({
        "status": "COMPLETED",
        "message": "User rejected.",
    }), 200
