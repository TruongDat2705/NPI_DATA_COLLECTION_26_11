from functools import wraps

from flask import jsonify
from flask_login import current_user


def require_role(*allowed_roles):
    def decorator(function):
        @wraps(function)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return jsonify({
                    "status": "UNAUTHORIZED",
                    "message": (
                        "Authentication required."
                    ),
                }), 401

            if (
                current_user.account_status
                != "ACTIVE"
            ):
                return jsonify({
                    "status": "FORBIDDEN",
                    "message": (
                        "The account is not active."
                    ),
                }), 403

            if getattr(current_user, "must_change_password", False):
                return jsonify({
                    "status": "PASSWORD_CHANGE_REQUIRED",
                    "message": (
                        "Change your temporary password before continuing."
                    ),
                }), 403

            if (
                current_user.approved_role
                not in allowed_roles
            ):
                return jsonify({
                    "status": "FORBIDDEN",
                    "message": (
                        "Permission denied."
                    ),
                }), 403

            return function(
                *args,
                **kwargs,
            )

        return wrapper

    return decorator