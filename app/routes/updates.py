"""Admin-only bridge to the separately running host supervisor."""

import hmac
import logging
from uuid import UUID

from flask import Blueprint, jsonify, request, session
from flask_login import current_user

from app.decorators import require_role
from app.security import get_csrf_token
from scripts.release_app import HASH_PATTERN, check_version


updates_blueprint = Blueprint("updates", __name__, url_prefix="/api/admin/updates")
logger = logging.getLogger(__name__)


def request_control(message, timeout=10):
    from src.host_control import request_control as send
    return send(message, timeout=timeout)


def _csrf():
    return get_csrf_token()


def _protected_json():
    expected = session.get("csrf_token")
    supplied = request.headers.get("X-CSRF-Token", "")
    if (not isinstance(expected, str) or not supplied.isascii() or len(supplied) > 256
            or not hmac.compare_digest(expected, supplied)):
        return None, (jsonify(status="FORBIDDEN", message="Invalid update CSRF token."), 403)
    if not request.is_json or request.content_length is None or request.content_length > 4096:
        return None, (jsonify(message="A bounded JSON object is required."), 400)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, (jsonify(message="A JSON object is required."), 400)
    return data, None


def _send(message):
    try:
        result = request_control(message)
    except (OSError, RuntimeError, TimeoutError, ValueError) as error:
        logger.error("Supervisor operation %s failed: %s", message["operation"], error)
        return jsonify(message="Host supervisor unavailable or operation refused. Check host logs."), 503
    if not isinstance(result, dict):
        logger.error("Invalid supervisor response for %s", message["operation"])
        return jsonify(message="Invalid host supervisor response."), 502
    if result.get("error"):
        logger.warning("Supervisor refused %s: %s", message["operation"], result.get("message"))
        return jsonify(message=result.get("message", "Host operation refused.")), 409
    return jsonify(result)


@updates_blueprint.get("/status")
@require_role("ADMIN")
def status():
    token = _csrf()
    try:
        result = request_control({"operation": "status"})
        if not isinstance(result, dict) or result.get("error"):
            raise ValueError("Invalid supervisor status.")
    except (OSError, RuntimeError, TimeoutError, ValueError) as error:
        logger.warning("Supervisor status unavailable: %s", error)
        result = {"available": False, "active": None, "previous": None,
                  "currentJob": None, "lastJob": None,
                  "message": "Start the adopted host supervisor to enable web updates."}
    return jsonify(dict(result, csrfToken=token))


@updates_blueprint.post("/check")
@require_role("ADMIN")
def check():
    data, error = _protected_json()
    if error:
        return error
    if data and (set(data) != {"includeSupervisor"} or data["includeSupervisor"] is not True):
        return jsonify(message="Check does not accept paths or other parameters."), 400
    return _send({"operation": "check", **data})


@updates_blueprint.post("/apply")
@require_role("ADMIN")
def apply():
    data, error = _protected_json()
    if error:
        return error
    try:
        if set(data) != {"type", "version", "checksum", "idempotencyKey"}:
            raise ValueError("Unexpected update fields.")
        if data["type"] not in {"ui", "backend", "pair", "supervisor"}:
            raise ValueError("Select UI, Backend, Supervisor or a release pair.")
        check_version(data["version"])
        if not isinstance(data["checksum"], str) or not HASH_PATTERN.fullmatch(data["checksum"]):
            raise ValueError("Invalid catalog checksum.")
        if not isinstance(data["idempotencyKey"], str) or str(UUID(data["idempotencyKey"])) != data["idempotencyKey"]:
            raise ValueError("Invalid idempotency key.")
    except (ValueError, TypeError, AttributeError) as error:
        return jsonify(message=str(error)), 400
    message = dict(data, operation="apply", actor={
        "id": current_user.user_id, "name": current_user.display_name,
    })
    logger.info("Admin %s requested %s version %s", current_user.user_id, data["type"], data["version"])
    response = _send(message)
    if isinstance(response, tuple):
        return response
    return response, 202


@updates_blueprint.get("/jobs/<job_id>")
@require_role("ADMIN")
def job(job_id):
    try:
        if str(UUID(job_id)) != job_id:
            raise ValueError("Invalid job ID.")
    except ValueError as error:
        return jsonify(message=str(error)), 400
    return _send({"operation": "job", "jobId": job_id})


@updates_blueprint.after_request
def prevent_status_caching(response):
    response.headers["Cache-Control"] = "no-store"
    return response
