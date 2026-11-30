"""Opt-in child readiness and maintenance channel for the stable supervisor."""

from contextlib import closing
import hashlib
import html
import json
import os
from pathlib import Path
import sqlite3
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from flask import jsonify, request

from src.update_maintenance import MaintenanceGate


def version_static_urls(content, ui_version):
    def replace(match):
        prefix, quote, url = match.groups()
        parsed = urlsplit(html.unescape(url))
        query = [(name, value) for name, value in parse_qsl(parsed.query, keep_blank_values=True)
                 if name != "ui"]
        query.append(("ui", ui_version))
        url = urlunsplit(parsed._replace(query=urlencode(query)))
        return prefix + quote + html.escape(url, quote=True) + quote
    return re.sub(r"""((?:src|href)\s*=\s*)(["'])(/static/[^"']+)\2""", replace, content)


def schema_digest(database):
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro",
                                uri=True, timeout=5)) as connection:
        rows = connection.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"
        ).fetchall()
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def validate_supervised_schema(database):
    expected = os.environ.get("NPI_SCHEMA_DIGEST")
    if expected and schema_digest(database) != expected:
        raise RuntimeError("Supervised runtime schema changed; manual review is required.")


def read_control_user(database, user_id, session_data):
    from app.models import User
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro",
                                uri=True, timeout=5)) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT * FROM users WHERE user_id=? AND deleted_at_utc IS NULL", (user_id,),
        ).fetchone()
        if row is None or row["auth_version"] != session_data.get("auth_version"):
            return None
        active = connection.execute(
            "SELECT 1 FROM user_sessions WHERE session_id=? AND user_id=? AND revoked_at_utc IS NULL",
            (session_data.get("session_management_id"), user_id),
        ).fetchone()
        return User.from_row(row) if active else None


def attach_supervised_runtime(app, database, static_directory):
    if not os.environ.get("NPI_CONTROL_PIPE"):
        return
    from src.host_control import ControlServer
    validate_supervised_schema(database)
    gate = MaintenanceGate(app.wsgi_app)
    app.wsgi_app = gate
    app.extensions["update_maintenance"] = gate
    ui = os.environ["NPI_UI_VERSION"]
    backend = os.environ["NPI_BACKEND_VERSION"]

    @app.before_request
    def serve_versioned_shell_in_full():
        # Shell bytes depend on the UI identity, not just file mtime or ranges.
        if request.path in {"/", "/admin", "/login", "/register"} and request.method in {"GET", "HEAD"}:
            for header in ("HTTP_RANGE", "HTTP_IF_RANGE", "HTTP_IF_NONE_MATCH", "HTTP_IF_MODIFIED_SINCE"):
                request.environ.pop(header, None)

    def identity():
        return {"ui": ui, "backend": backend, "schemaDigest": schema_digest(database),
                "indexHash": hashlib.sha256((Path(static_directory) / "index.html").read_bytes()).hexdigest()}

    def control(message):
        operation = message.get("operation")
        if set(message) != {"operation"}:
            raise ValueError("Runtime control accepts only an operation.")
        if operation == "quiesce":
            gate.quiesce()
        elif operation == "resume":
            gate.resume()
        elif operation == "identity":
            return identity()
        elif operation != "drain":
            raise ValueError("Unknown runtime control operation.")
        return {"inFlight": gate.in_flight}

    channel = ControlServer(control, address=os.environ["NPI_RUNTIME_PIPE"],
                            key=os.environ["NPI_RUNTIME_KEY"])
    channel.start()
    app.extensions["runtime_control"] = channel

    @app.get("/health/ready")
    def ready():
        try:
            validate_supervised_schema(database)
            with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro",
                                        uri=True, timeout=5)) as connection:
                if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise RuntimeError("Database integrity check failed.")
                connection.execute("SELECT user_id FROM users LIMIT 1").fetchone()
            return jsonify(identity())
        except (OSError, RuntimeError, sqlite3.Error) as error:
            app.logger.error("Supervised readiness failed: %s", error)
            return jsonify(message="Runtime readiness failed; check host logs."), 503

    @app.after_request
    def version_headers(response):
        response.headers["X-NPI-UI"] = ui
        response.headers["X-NPI-Backend"] = backend
        if request.path in {"/", "/admin", "/login", "/register"} and response.mimetype == "text/html":
            response.direct_passthrough = False
            response.set_data(version_static_urls(response.get_data(as_text=True), ui))
            response.headers.pop("ETag", None)
        if response.mimetype == "text/html" or request.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response
