from flask import Blueprint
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

def operator_owns_request(
    request_data,
):
    if (
        current_user.approved_role
        != "OPERATOR"
    ):
        return True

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
