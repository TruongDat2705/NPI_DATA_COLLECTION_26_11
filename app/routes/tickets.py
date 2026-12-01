import json
import uuid
from pathlib import Path

from flask import (
    Blueprint,
    jsonify,
    make_response,
    render_template_string,
    request,
    send_file,
    url_for,
)
from flask_login import current_user
from werkzeug.utils import secure_filename

from app.decorators import require_role
from app.security import resolve_path_within, sanitize_download_name
from src.activity import notify_user, record_audit, utc_now_text
from src.database import get_application_root, get_connection
from src.excel_safety import validate_ooxml_archive


ticket_blueprint = Blueprint("tickets", __name__)
PROJECT_ROOT = get_application_root()
TICKET_ATTACHMENT_DIRECTORY = PROJECT_ROOT / "storage" / "ticket_attachments"
ALLOWED_ATTACHMENT_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp",
    ".pdf", ".txt", ".csv", ".xlsx", ".xls",
    ".doc", ".docx", ".ppt", ".pptx",
}
IMAGE_MIME_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
OOXML_ATTACHMENT_EXTENSIONS = {".xlsx", ".docx", ".pptx"}
MAX_ATTACHMENT_COUNT = 5
MAX_ATTACHMENT_SIZE = 10 * 1024 * 1024


def _validate_attachment_content(extension, content):
    if extension == ".png":
        if not content.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Invalid PNG image content.")
    elif extension in {".jpg", ".jpeg"}:
        if not content.startswith(b"\xff\xd8\xff"):
            raise ValueError("Invalid JPEG image content.")
    elif extension == ".gif":
        if not (content.startswith(b"GIF87a") or content.startswith(b"GIF89a")):
            raise ValueError("Invalid GIF image content.")
    elif extension == ".webp":
        if not (len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP"):
            raise ValueError("Invalid WebP image content.")
    elif extension == ".pdf":
        header = content[:1024].lstrip(b"\xef\xbb\xbf \t\r\n")
        if not header.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF document content.")
    elif extension in OOXML_ATTACHMENT_EXTENSIONS:
        validate_ooxml_archive(content, allow_macros=False)


@ticket_blueprint.get("/api/tickets")
@require_role("ADMIN", "OWNER", "OPERATOR")
def list_tickets():
    with get_connection() as connection:
        if current_user.approved_role == "ADMIN":
            rows = connection.execute(
                """
                SELECT ticket_id, created_by_user_id, created_by_name,
                       created_by_role, subject, message, status,
                       admin_response, created_at_utc, updated_at_utc
                FROM request_tickets
                ORDER BY created_at_utc DESC, ticket_id DESC
                LIMIT 200
                """
            ).fetchall()
            open_count = connection.execute(
                """
                SELECT COUNT(*)
                FROM request_tickets
                WHERE status IN ('OPEN', 'IN_PROGRESS')
                """
            ).fetchone()[0]
        else:
            rows = connection.execute(
                """
                SELECT ticket_id, created_by_user_id, created_by_name,
                       created_by_role, subject, message, status,
                       admin_response, created_at_utc, updated_at_utc
                FROM request_tickets
                WHERE created_by_user_id = ?
                ORDER BY created_at_utc DESC, ticket_id DESC
                LIMIT 100
                """,
                (current_user.user_id,),
            ).fetchall()
            open_count = connection.execute(
                """
                SELECT COUNT(*)
                FROM request_tickets
                WHERE created_by_user_id = ?
                  AND status IN ('OPEN', 'IN_PROGRESS')
                """,
                (current_user.user_id,),
            ).fetchone()[0]
        ticket_ids = [row["ticket_id"] for row in rows]
        attachments = {}
        if ticket_ids:
            attachment_rows = connection.execute(
                """
                SELECT attachment_id, ticket_id, original_name, mimetype,
                       file_size
                FROM request_ticket_attachments
                WHERE ticket_id IN (SELECT value FROM json_each(?))
                ORDER BY created_at_utc, attachment_id
                """,
                (json.dumps(ticket_ids),),
            ).fetchall()
            for attachment in attachment_rows:
                attachments.setdefault(attachment["ticket_id"], []).append({
                    "attachmentId": attachment["attachment_id"],
                    "fileName": attachment["original_name"],
                    "mimeType": attachment["mimetype"],
                    "fileSize": attachment["file_size"],
                    "url": (
                        f"/api/tickets/{attachment['ticket_id']}/attachments/"
                        f"{attachment['attachment_id']}"
                    ),
                    "viewUrl": url_for(
                        "tickets.view_ticket_attachment",
                        ticket_id=attachment["ticket_id"],
                        attachment_id=attachment["attachment_id"],
                    ),
                })

    return jsonify({
        "status": "COMPLETED",
        "tickets": [
            {**dict(row), "attachments": attachments.get(row["ticket_id"], [])}
            for row in rows
        ],
        "openCount": open_count,
    }), 200


@ticket_blueprint.post("/api/tickets")
@require_role("OWNER", "OPERATOR")
def create_ticket():
    payload = request.get_json(silent=True) or {}
    subject = str(
        (payload.get("subject") if request.is_json else request.form.get("subject"))
        or ""
    ).strip()
    message = str(
        (payload.get("message") if request.is_json else request.form.get("message"))
        or ""
    ).strip()
    if not 3 <= len(subject) <= 160:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Subject must be between 3 and 160 characters.",
        }), 400
    if len(message) > 5000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Details cannot exceed 5,000 characters.",
        }), 400
    files = [
        file for file in request.files.getlist("attachments")
        if file.filename
    ]
    if len(files) > MAX_ATTACHMENT_COUNT:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": f"Attach no more than {MAX_ATTACHMENT_COUNT} files.",
        }), 400

    attachments = []
    for uploaded_file in files:
        original_name = secure_filename(uploaded_file.filename or "")
        extension = Path(original_name).suffix.lower()
        if not original_name or extension not in ALLOWED_ATTACHMENT_EXTENSIONS:
            return jsonify({
                "status": "INVALID_FILE_TYPE",
                "message": (
                    "Attachments may be images, PDF, text, spreadsheet, "
                    "Word, or PowerPoint files."
                ),
            }), 400
        content = uploaded_file.read(MAX_ATTACHMENT_SIZE + 1)
        if not content:
            return jsonify({
                "status": "INVALID_REQUEST",
                "message": f"{original_name} is empty.",
            }), 400
        if len(content) > MAX_ATTACHMENT_SIZE:
            return jsonify({
                "status": "FILE_TOO_LARGE",
                "message": f"{original_name} exceeds the 10 MB limit.",
            }), 400
        try:
            _validate_attachment_content(extension, content)
        except ValueError as error:
            return jsonify({
                "status": "INVALID_FILE_TYPE",
                "message": f"{original_name}: {error}",
            }), 400
        attachments.append({
            "attachment_id": uuid.uuid4().hex,
            "original_name": original_name,
            "stored_name": f"{uuid.uuid4().hex}{extension}",
            "mimetype": IMAGE_MIME_TYPES.get(
                extension,
                "application/octet-stream",
            ),
            "content": content,
        })

    ticket_id = f"TKT-{uuid.uuid4().hex[:10].upper()}"
    now = utc_now_text()
    creator_name = current_user.display_name or current_user.username
    TICKET_ATTACHMENT_DIRECTORY.mkdir(parents=True, exist_ok=True)
    saved_paths = []
    try:
        for attachment in attachments:
            path = TICKET_ATTACHMENT_DIRECTORY / attachment["stored_name"]
            path.write_bytes(attachment["content"])
            saved_paths.append(path)

        with get_connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                INSERT INTO request_tickets
                (
                    ticket_id, created_by_user_id, created_by_name,
                    created_by_role, subject, message, status,
                    created_at_utc, updated_at_utc
                )
                VALUES (?, ?, ?, ?, ?, ?, 'OPEN', ?, ?)
                """,
                (
                    ticket_id,
                    current_user.user_id,
                    creator_name,
                    current_user.approved_role,
                    subject,
                    message,
                    now,
                    now,
                ),
            )
            for attachment, path in zip(attachments, saved_paths):
                connection.execute(
                    """
                    INSERT INTO request_ticket_attachments
                        (attachment_id, ticket_id, original_name,
                         stored_name, mimetype, file_size, created_at_utc)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        attachment["attachment_id"],
                        ticket_id,
                        attachment["original_name"],
                        attachment["stored_name"],
                        attachment["mimetype"],
                        len(attachment["content"]),
                        now,
                    ),
                )
            record_audit(
                connection,
                current_user.user_id,
                "REQUEST_TICKET_CREATED",
                "REQUEST_TICKET",
                ticket_id,
                {
                    "subject": subject,
                    "role": current_user.approved_role,
                    "attachmentCount": len(attachments),
                },
                now,
            )
            admins = connection.execute(
                """
                SELECT user_id
                FROM users
                WHERE approved_role = 'ADMIN'
                  AND account_status = 'ACTIVE'
                  AND is_active = 1
                  AND deleted_at_utc IS NULL
                """
            ).fetchall()
            for admin in admins:
                notify_user(
                    connection,
                    admin["user_id"],
                    None,
                    "REQUEST_TICKET_CREATED",
                    "New request ticket",
                    f"{creator_name} submitted: {subject}",
                    now,
                    ticket_id=ticket_id,
                )
            connection.commit()
    except Exception:
        for path in saved_paths:
            path.unlink(missing_ok=True)
        raise

    return jsonify({
        "status": "COMPLETED",
        "ticketId": ticket_id,
        "message": "Your request ticket was sent to the Administrators.",
    }), 201


@ticket_blueprint.get(
    "/api/tickets/<string:ticket_id>/attachments/<string:attachment_id>/view"
)
@require_role("ADMIN", "OWNER", "OPERATOR")
def view_ticket_attachment(ticket_id, attachment_id):
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT attachments.original_name, attachments.mimetype,
                   tickets.created_by_user_id
            FROM request_ticket_attachments AS attachments
            JOIN request_tickets AS tickets
              ON tickets.ticket_id = attachments.ticket_id
            WHERE tickets.ticket_id = ? AND attachments.attachment_id = ?
            """,
            (ticket_id, attachment_id),
        ).fetchone()
    if row is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Ticket attachment was not found.",
        }), 404
    if (
        current_user.approved_role != "ADMIN"
        and row["created_by_user_id"] != current_user.user_id
    ):
        return jsonify({
            "status": "FORBIDDEN",
            "message": "This ticket belongs to another account.",
        }), 403

    download_url = url_for(
        "tickets.download_ticket_attachment",
        ticket_id=ticket_id,
        attachment_id=attachment_id,
    )
    is_image = row["mimetype"].startswith("image/")
    response = make_response(
        render_template_string(
            """
            <!doctype html>
            <html lang="en">
            <head>
              <meta charset="utf-8">
              <meta name="viewport" content="width=device-width, initial-scale=1">
              <title>{{ file_name }} · Ticket attachment</title>
              <style>
                body { margin: 0; padding: 32px 16px; color: #1f2937; font: 16px Arial, sans-serif; background: #f3f6fa; }
                main { box-sizing: border-box; max-width: 760px; margin: auto; padding: 24px; border: 1px solid #d7e0ea; border-radius: 10px; background: white; }
                h1 { margin-top: 0; font-size: 20px; overflow-wrap: anywhere; }
                img { display: block; max-width: 100%; max-height: 65vh; margin: 20px auto; object-fit: contain; }
                a { display: inline-block; margin-top: 12px; padding: 10px 16px; border-radius: 5px; background: #087e9d; color: white; text-decoration: none; font-weight: 600; }
              </style>
            </head>
            <body>
              <main>
                <h1>{{ file_name }}</h1>
                {% if is_image %}<img src="{{ download_url }}" alt="{{ file_name }}">{% else %}
                <p>This file is ready to open in a compatible application.</p>
                {% endif %}
                <a href="{{ download_url }}" download>Download file</a>
              </main>
            </body>
            </html>
            """,
            file_name=row["original_name"],
            download_url=download_url,
            is_image=is_image,
        )
    )
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
    )
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


@ticket_blueprint.get(
    "/api/tickets/<string:ticket_id>/attachments/<string:attachment_id>"
)
@require_role("ADMIN", "OWNER", "OPERATOR")
def download_ticket_attachment(ticket_id, attachment_id):
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT attachments.original_name, attachments.stored_name,
                   attachments.mimetype, tickets.created_by_user_id
            FROM request_ticket_attachments AS attachments
            JOIN request_tickets AS tickets
              ON tickets.ticket_id = attachments.ticket_id
            WHERE tickets.ticket_id = ? AND attachments.attachment_id = ?
            """,
            (ticket_id, attachment_id),
        ).fetchone()
    if row is None:
        return jsonify({
            "status": "NOT_FOUND",
            "message": "Ticket attachment was not found.",
        }), 404
    if (
        current_user.approved_role != "ADMIN"
        and row["created_by_user_id"] != current_user.user_id
    ):
        return jsonify({
            "status": "FORBIDDEN",
            "message": "This ticket belongs to another account.",
        }), 403

    try:
        path = resolve_path_within(
            TICKET_ATTACHMENT_DIRECTORY,
            TICKET_ATTACHMENT_DIRECTORY / row["stored_name"],
        )
    except ValueError:
        return jsonify({
            "status": "FILE_NOT_FOUND",
            "message": "The ticket attachment is no longer available.",
        }), 404
    if not path.is_file():
        return jsonify({
            "status": "FILE_NOT_FOUND",
            "message": "The ticket attachment is no longer available.",
        }), 404
    is_image = Path(row["original_name"]).suffix.lower() in IMAGE_MIME_TYPES
    response = send_file(
        path,
        mimetype=row["mimetype"],
        as_attachment=not is_image,
        download_name=sanitize_download_name(row["original_name"], "attachment"),
        conditional=True,
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "sandbox"
    response.headers["Cache-Control"] = "no-store"
    return response


@ticket_blueprint.post("/api/admin/tickets/<string:ticket_id>/update")
@require_role("ADMIN")
def update_ticket(ticket_id):
    payload = request.get_json(silent=True) or {}
    status = str(payload.get("status") or "").strip().upper()
    response_text = str(payload.get("adminResponse") or "").strip()
    if status not in ("OPEN", "IN_PROGRESS", "RESOLVED"):
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Select a valid ticket status.",
        }), 400
    if len(response_text) > 5000:
        return jsonify({
            "status": "INVALID_REQUEST",
            "message": "Administrator response cannot exceed 5,000 characters.",
        }), 400

    now = utc_now_text()
    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        ticket = connection.execute(
            """
            SELECT ticket_id, created_by_user_id, subject, status,
                   admin_response
            FROM request_tickets
            WHERE ticket_id = ?
            """,
            (ticket_id,),
        ).fetchone()
        if ticket is None:
            return jsonify({
                "status": "NOT_FOUND",
                "message": "Request ticket was not found.",
            }), 404

        connection.execute(
            """
            UPDATE request_tickets
            SET status = ?, admin_response = ?, updated_at_utc = ?,
                updated_by_user_id = ?
            WHERE ticket_id = ?
            """,
            (
                status,
                response_text or None,
                now,
                current_user.user_id,
                ticket_id,
            ),
        )
        record_audit(
            connection,
            current_user.user_id,
            "REQUEST_TICKET_UPDATED",
            "REQUEST_TICKET",
            ticket_id,
            {
                "previousStatus": ticket["status"],
                "status": status,
                "responded": bool(response_text),
            },
            now,
        )
        notify_user(
            connection,
            ticket["created_by_user_id"],
            None,
            "REQUEST_TICKET_UPDATED",
            "Your request ticket was updated",
            f"{ticket_id} — {status}: "
            + (response_text or "The ticket status has changed."),
            now,
            ticket_id=ticket_id,
        )
        connection.commit()

    return jsonify({"status": "COMPLETED"}), 200
