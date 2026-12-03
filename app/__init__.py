from contextlib import closing
from datetime import timedelta
import os
import secrets
import sqlite3
from pathlib import Path

from flask import (
    Flask,
    jsonify,
    make_response,
    redirect,
    request,
    send_from_directory,
    session,
)
from flask_login import current_user

from app.routes.admin import (
    admin_blueprint,
)
from app.routes.dashboard import (
    dashboard_blueprint,
)
from app.routes.auth import (
    auth_blueprint,
)
from app.extensions import login_manager
from app.models import User
from app.routes.notifications import notification_blueprint
from app.routes.requirements import (
    requirement_blueprint,
)
from app.routes.requests import (
    request_blueprint,
)
from app.routes.submissions import (
    submission_blueprint,
)
from app.routes.tickets import ticket_blueprint
from app.security import (
    apply_security_headers,
    enforce_csrf_protection,
    get_csrf_token,
    sync_csrf_cookie,
)
from src.account_deletion import (
    ensure_account_deletion_schema,
)
from src.activity import ensure_activity_schema
from src.database import DATABASE_PATH, Database
from src.session_management import (
    ensure_session_management_schema,
    touch_session,
)


PROJECT_ROOT = Path(
    __file__
).resolve().parent.parent

STATIC_DIRECTORY = (
    PROJECT_ROOT
    / "static"
)

VERSION_FILE = PROJECT_ROOT / "VERSION"


def get_app_version():
    try:
        version_text = VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0-dev"
    return version_text or "0.0.0-dev"


def create_app():
    from src.supervised_runtime import validate_supervised_schema
    validate_supervised_schema(DATABASE_PATH)
    ensure_account_deletion_schema()
    ensure_activity_schema(DATABASE_PATH)
    ensure_session_management_schema(DATABASE_PATH)

    app = Flask(
        __name__,
        static_folder=str(
            STATIC_DIRECTORY
        ),
        static_url_path="/static",
    )

    configured_secret = os.getenv("SECRET_KEY")
    if not configured_secret:
        app.logger.warning(
            "SECRET_KEY is not set; using an ephemeral key that invalidates "
            "sessions across server restarts."
        )

    app.config.update(
        SECRET_KEY=configured_secret
        or secrets.token_hex(32),
        SESSION_COOKIE_SECURE=(
            os.getenv("NPI_ALLOW_INSECURE_LAN_HTTP") != "1"
        ),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        MAX_CONTENT_LENGTH=(
            50 * 1024 * 1024
        ),
    )

    login_manager.init_app(app)
    login_manager.login_view = (
        "auth.login_page"
    )

    _PASSWORD_CHANGE_ALLOWED_API_PATHS = frozenset({
        "/api/health",
        "/api/me",
        "/api/auth/csrf-token",
        "/api/auth/login",
        "/api/auth/logout",
        "/api/auth/change-password",
    })

    @app.before_request
    def _csrf_guard():
        return enforce_csrf_protection()

    @app.before_request
    def _must_change_password_guard():
        if (
            request.path.startswith("/api/")
            and request.path not in _PASSWORD_CHANGE_ALLOWED_API_PATHS
            and current_user.is_authenticated
            and getattr(current_user, "must_change_password", False)
        ):
            return jsonify({
                "status": "PASSWORD_CHANGE_REQUIRED",
                "message": "Change your temporary password before continuing.",
            }), 403

    @app.after_request
    def _security_response_headers(response):
        sync_csrf_cookie(response)
        return apply_security_headers(response)

    @app.errorhandler(404)
    def _handle_not_found(error):
        if request.path.startswith("/api/"):
            return jsonify({
                "status": "NOT_FOUND",
                "message": "The requested resource was not found.",
            }), 404
        return error

    @app.errorhandler(405)
    def _handle_method_not_allowed(error):
        if request.path.startswith("/api/"):
            return jsonify({
                "status": "METHOD_NOT_ALLOWED",
                "message": "HTTP method is not allowed for this endpoint.",
            }), 405
        return error

    @app.errorhandler(413)
    def _handle_payload_too_large(error):
        if request.path.startswith("/api/"):
            return jsonify({
                "status": "FILE_TOO_LARGE",
                "message": "The uploaded payload exceeds the maximum permitted size.",
            }), 413
        return error

    @app.errorhandler(500)
    def _handle_internal_error(error):
        app.logger.exception("Unhandled server error on %s", request.path)
        if request.path.startswith("/api/"):
            return jsonify({
                "status": "INTERNAL_ERROR",
                "message": "An unexpected server error occurred.",
            }), 500
        return ("Internal Server Error", 500)

    app.register_blueprint(
        auth_blueprint
    )

    app.register_blueprint(
        notification_blueprint
    )

    app.register_blueprint(
        admin_blueprint
    )

    app.register_blueprint(
        dashboard_blueprint
    )

    app.register_blueprint(
        requirement_blueprint
    )

    app.register_blueprint(
        request_blueprint
    )

    app.register_blueprint(
        submission_blueprint
    )

    app.register_blueprint(
        ticket_blueprint
    )
    from app.routes.updates import updates_blueprint
    app.register_blueprint(updates_blueprint)
    from src.supervised_runtime import attach_supervised_runtime
    attach_supervised_runtime(app, DATABASE_PATH, STATIC_DIRECTORY)

    @login_manager.user_loader
    def load_user(user_id):
        if os.environ.get("NPI_CONTROL_PIPE"):
            from src.update_maintenance import is_read_only_control
            if is_read_only_control(request.path, request.method):
                from src.supervised_runtime import read_control_user
                return read_control_user(DATABASE_PATH, user_id, session)
        user = User.get_by_id(user_id)
        if user is None:
            return None
        session_auth_version = session.get("auth_version")
        if session_auth_version != user.auth_version:
            return None
        if not touch_session(
            session.get("session_management_id"),
            user.user_id,
        ):
            return None
        return user

    @app.get("/api/health")
    def health_check():
        version = get_app_version()
        database_status = "UNAVAILABLE"
        status_code = 503
        if Path(DATABASE_PATH).is_file():
            try:
                with closing(Database(DATABASE_PATH).connect()) as connection:
                    connection.execute("SELECT 1").fetchone()
                database_status = "OK"
                status_code = 200
            except (sqlite3.Error, OSError):
                app.logger.exception("Health check database probe failed.")
        response = make_response(
            jsonify({
                "status": "OK" if status_code == 200 else "ERROR",
                "version": version,
                "database": database_status,
            }),
            status_code,
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/favicon.ico")
    def favicon():
        response = make_response(
            send_from_directory(
                str(STATIC_DIRECTORY),
                "npi_app.ico",
                mimetype="image/x-icon",
            )
        )
        response.headers["Cache-Control"] = "public, max-age=86400"
        return response

    @app.get("/")
    def application_page():
        if not current_user.is_authenticated:
            return redirect("/login")

        get_csrf_token()
        response = make_response(
            send_from_directory(
                str(STATIC_DIRECTORY),
                "index.html",
            )
        )
        response.headers["Cache-Control"] = "no-cache"
        return response

    return app
