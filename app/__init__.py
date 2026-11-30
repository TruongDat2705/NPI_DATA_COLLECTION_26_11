import os
import secrets
from pathlib import Path

from flask import (
    Flask,
    redirect,
    send_from_directory,
)
from flask import request, session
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
from src.account_deletion import (
    ensure_account_deletion_schema,
)
from src.activity import ensure_activity_schema
from src.database import DATABASE_PATH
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

    app.config.update(
        SECRET_KEY=os.getenv("SECRET_KEY")
        or secrets.token_hex(32),
        SESSION_COOKIE_SECURE=(
            os.getenv("NPI_ALLOW_INSECURE_LAN_HTTP") != "1"
        ),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=(
            50 * 1024 * 1024
        ),
    )

    login_manager.init_app(app)
    login_manager.login_view = (
        "auth.login_page"
    )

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

    @app.get("/")
    def application_page():
        if not current_user.is_authenticated:
            return redirect("/login")

        return send_from_directory(
            str(STATIC_DIRECTORY),
            "index.html",
        )

    return app
