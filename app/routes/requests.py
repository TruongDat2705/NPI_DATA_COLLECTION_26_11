from flask import Blueprint, jsonify
from flask_login import current_user

from src.activity import (
    notify_request_participants,
    operator_assigned_to_request,
    record_audit,
    utc_now_text,
)
from src.database import DATABASE_PATH, Database
from src.request_engine import RequestEngine

database = Database(DATABASE_PATH)
request_engine = RequestEngine(database)
request_blueprint = Blueprint("requests", __name__)


def current_user_display_name():
    return (
        current_user.display_name
        or current_user.username
    )


def forbidden_other_owner_response():
    return (
        jsonify({
            "status": "FORBIDDEN",
            "message": "This request belongs to another Project Owner.",
        }),
        403,
    )


def owner_can_access(created_by_user_id):
    if getattr(current_user, "approved_role", None) != "OWNER":
        return True
    return (
        created_by_user_id is not None
        and str(created_by_user_id) != ""
        and str(created_by_user_id) == str(current_user.user_id)
    )


def owner_owns_request_in_connection(connection, request_data):
    if getattr(current_user, "approved_role", None) != "OWNER":
        return True
    owner_id = request_data.get("created_by_user_id")
    if (
        (owner_id is None or str(owner_id) == "")
        and request_data.get("request_group_id")
    ):
        group_row = connection.execute(
            "SELECT created_by_user_id FROM request_groups WHERE group_id = ?",
            (request_data["request_group_id"],),
        ).fetchone()
        if group_row is not None:
            owner_id = group_row["created_by_user_id"]
    return owner_can_access(owner_id)


def operator_owns_request(
    request_data,
):
    role = getattr(current_user, "approved_role", None)
    if role == "ADMIN":
        return True
    if role == "OWNER":
        owner_id = request_data.get("created_by_user_id")
        if owner_id is not None and str(owner_id) != "":
            return owner_can_access(owner_id)
        if not request_data.get("request_group_id"):
            return False
        with database.connect() as connection:
            return owner_owns_request_in_connection(connection, request_data)
    if role != "OPERATOR":
        return False

    with database.connect() as connection:
        return operator_assigned_to_request(
            connection,
            request_data,
            current_user.user_id,
        )

def record_request_activity(
    request_id,
    action_code,
    notification_type,
    title,
    message,
    details,
    exclude_user_id,
):
    now = utc_now_text()
    with database.connect() as connection:
        request_row = connection.execute(
            "SELECT * FROM requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if request_row is None:
            return
        request_data = dict(request_row)
        record_audit(
            connection,
            exclude_user_id,
            action_code,
            "REQUEST",
            request_id,
            details,
            now,
        )
        notify_request_participants(
            connection,
            request_data,
            notification_type,
            title,
            message,
            exclude_user_id=exclude_user_id,
            created_at=now,
        )
        connection.commit()

from app.routes import request_groups, request_records
