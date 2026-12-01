from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hmac
import math
from pathlib import Path
import secrets
import sqlite3
import time
from urllib.parse import urlsplit

from flask import current_app, jsonify, request, session

from src.database import Database, get_connection


CSRF_COOKIE_NAME = "npi_csrf_token"
CSRF_HEADER_NAME = "X-CSRF-Token"
SAFE_HTTP_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})

DEFAULT_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "script-src-elem 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "frame-src 'self'; "
    "frame-ancestors 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)


def get_csrf_token(*, rotate=False):
    token = None if rotate else session.get("csrf_token")
    if not token or not isinstance(token, str):
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def sync_csrf_cookie(response):
    token = session.get("csrf_token")
    if not token or not isinstance(token, str):
        return response
    if request.cookies.get(CSRF_COOKIE_NAME) != token:
        response.set_cookie(
            CSRF_COOKIE_NAME,
            token,
            httponly=False,
            samesite="Lax",
            secure=bool(current_app.config.get("SESSION_COOKIE_SECURE", True)),
            path="/",
        )
    return response


def clear_csrf_cookie(response):
    response.delete_cookie(
        CSRF_COOKIE_NAME,
        path="/",
        samesite="Lax",
        secure=bool(current_app.config.get("SESSION_COOKIE_SECURE", True)),
    )
    return response


def _parse_origin(url_text):
    if not url_text:
        return None
    try:
        parsed = urlsplit(str(url_text).strip())
    except ValueError:
        return None
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        return None
    try:
        explicit_port = parsed.port
    except ValueError:
        return None
    effective_port = explicit_port or (443 if scheme == "https" else 80)
    return scheme, parsed.hostname.lower(), effective_port


def _parse_request_host():
    raw_host = (request.host or "").strip()
    if not raw_host:
        return None
    try:
        parsed = urlsplit(f"{request.scheme}://{raw_host}")
        explicit_port = parsed.port
    except ValueError:
        return None
    if not parsed.hostname:
        return None
    return parsed.hostname.lower(), explicit_port


def is_trusted_request_origin(header_value):
    origin = _parse_origin(header_value)
    request_host = _parse_request_host()
    if origin is None or request_host is None:
        return False
    origin_scheme, origin_host, origin_port = origin
    req_host, req_explicit_port = request_host
    if origin_host != req_host:
        return False
    if request.is_secure and origin_scheme != "https":
        return False
    expected_port = (
        req_explicit_port
        if req_explicit_port is not None
        else (443 if origin_scheme == "https" else 80)
    )
    return origin_port == expected_port


def _csrf_error_response():
    return jsonify({
        "status": "CSRF_ERROR",
        "message": (
            "Security token missing or expired. "
            "Refresh the page and try again."
        ),
    }), 403


def enforce_csrf_protection():
    if request.method.upper() in SAFE_HTTP_METHODS:
        return None

    # Layer 1: Fetch Metadata & Origin / Referer verification.
    sec_fetch_site = (
        request.headers.get("Sec-Fetch-Site") or ""
    ).strip().lower()
    if sec_fetch_site and sec_fetch_site not in {"same-origin", "none"}:
        return _csrf_error_response()

    origin = request.headers.get("Origin")
    if origin is not None:
        if not is_trusted_request_origin(origin):
            return _csrf_error_response()
    else:
        referer = request.headers.get("Referer")
        if referer is not None and not is_trusted_request_origin(referer):
            return _csrf_error_response()

    # Layer 2: Session-bound synchronizer token verification.
    header_token = (
        request.headers.get(CSRF_HEADER_NAME) or ""
    ).strip()
    session_token = session.get("csrf_token")
    if (
        not header_token
        or not isinstance(session_token, str)
        or not session_token
        or not hmac.compare_digest(header_token, session_token)
    ):
        return _csrf_error_response()

    return None


def apply_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault(
        "Referrer-Policy",
        "strict-origin-when-cross-origin",
    )
    response.headers.setdefault(
        "Permissions-Policy",
        "camera=(), microphone=(), geolocation=()",
    )
    response.headers.setdefault("Content-Security-Policy", DEFAULT_CSP)
    if request.is_secure:
        response.headers.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000; includeSubDomains",
        )
    return response


def resolve_path_within(base_directory, target_path, *, allow_root=False):
    base_path = Path(base_directory)
    base_root = base_path.resolve()
    candidate = Path(target_path)
    if candidate.is_symlink():
        raise ValueError("Symlink targets are not permitted.")

    for parent in candidate.parents:
        try:
            if parent == base_path or parent.resolve() == base_root:
                break
        except OSError as error:
            raise ValueError("Invalid path.") from error
        if parent.is_symlink():
            raise ValueError("Symlink directory components are not permitted.")

    resolved = candidate.resolve()
    if not resolved.is_relative_to(base_root):
        raise ValueError("Requested path is outside the allowed directory.")
    if not allow_root and resolved == base_root:
        raise ValueError("Requested path must be inside the allowed directory.")
    return resolved


def sanitize_download_name(name, fallback="download"):
    cleaned = Path(str(name or "")).name
    cleaned = "".join(
        ch for ch in cleaned if ord(ch) >= 32 and ch not in {"\x7f", '"', ";"}
    ).strip()
    return cleaned or fallback


def security_state_database_path(database_path=None):
    """Return sibling auth_security.db path so security state never alters main schema."""
    if database_path is None:
        from src import database as src_database
        base = Path(src_database.DATABASE_PATH)
    elif str(database_path) == ":memory:":
        return ":memory:"
    else:
        base = Path(database_path)
    return base.with_name("auth_security.db")


def database_path_from_connection(connection):
    try:
        rows = connection.execute("PRAGMA database_list").fetchall()
    except sqlite3.Error:
        return None
    for row in rows:
        name = row["name"] if isinstance(row, sqlite3.Row) else row[1]
        filename = row["file"] if isinstance(row, sqlite3.Row) else row[2]
        if name == "main" and filename:
            return Path(filename)
    return None


def _ensure_rate_limit_table(connection):
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS auth_rate_limits
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bucket_key TEXT NOT NULL,
            hit_at_epoch REAL NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_auth_rate_limits_bucket_time
        ON auth_rate_limits(bucket_key, hit_at_epoch)
        """
    )


def _ensure_password_change_required_table(connection):
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS password_change_required
        (
            user_id INTEGER PRIMARY KEY,
            auth_version INTEGER NOT NULL,
            updated_at_utc TEXT NOT NULL
        )
        """
    )


def set_password_change_required(
    user_id,
    required,
    *,
    auth_version=None,
    database_path=None,
    connection=None,
):
    if database_path is None and connection is not None:
        database_path = database_path_from_connection(connection)
    security_db = security_state_database_path(database_path)
    if security_db == ":memory:":
        return
    if not required and not Path(security_db).is_file():
        return
    with closing(Database(security_db).connect()) as sec_conn:
        _ensure_password_change_required_table(sec_conn)
        if required:
            now_text = datetime.now(timezone.utc).isoformat()
            sec_conn.execute(
                """
                INSERT INTO password_change_required (user_id, auth_version, updated_at_utc)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    auth_version = excluded.auth_version,
                    updated_at_utc = excluded.updated_at_utc
                """,
                (int(user_id), int(auth_version or 1), now_text),
            )
        else:
            sec_conn.execute(
                "DELETE FROM password_change_required WHERE user_id = ?",
                (int(user_id),),
            )
        sec_conn.commit()


def is_password_change_required(user_id, *, auth_version=None, database_path=None):
    security_db = security_state_database_path(database_path)
    if security_db == ":memory:" or not Path(security_db).is_file():
        return False
    try:
        with closing(sqlite3.connect(security_db, timeout=5)) as sec_conn:
            sec_conn.row_factory = sqlite3.Row
            sec_conn.execute("PRAGMA query_only = ON")
            row = sec_conn.execute(
                "SELECT auth_version FROM password_change_required WHERE user_id = ?",
                (int(user_id),),
            ).fetchone()
    except sqlite3.OperationalError:
        return False
    if row is None:
        return False
    if auth_version is not None:
        return int(row["auth_version"]) == int(auth_version)
    return True


def ensure_rate_limit_schema(database_path):
    security_db = security_state_database_path(database_path)
    connection = Database(Path(security_db)).connect()
    try:
        _ensure_rate_limit_table(connection)
        connection.commit()
    finally:
        connection.close()


@contextmanager
def _open_connection(connection_factory):
    resource = connection_factory()
    if isinstance(resource, sqlite3.Connection):
        try:
            yield resource
        except Exception:
            resource.rollback()
            raise
        finally:
            resource.close()
    else:
        with resource as connection:
            yield connection


@contextmanager
def _open_security_connection(connection_factory):
    with _open_connection(connection_factory) as base_conn:
        main_path = database_path_from_connection(base_conn)
    if main_path is None:
        with _open_connection(connection_factory) as mem_conn:
            yield mem_conn
        return
    security_db = security_state_database_path(main_path)
    with closing(Database(security_db).connect()) as sec_conn:
        try:
            yield sec_conn
        except Exception:
            sec_conn.rollback()
            raise


def check_rate_limit(
    bucket_key,
    max_attempts,
    window_seconds,
    *,
    connection_factory=get_connection,
    now_epoch=None,
):
    now = time.time() if now_epoch is None else float(now_epoch)
    cutoff = now - float(window_seconds)
    with _open_security_connection(connection_factory) as connection:
        _ensure_rate_limit_table(connection)
        connection.execute(
            "DELETE FROM auth_rate_limits WHERE hit_at_epoch <= ?",
            (cutoff,),
        )
        rows = connection.execute(
            """
            SELECT hit_at_epoch
            FROM auth_rate_limits
            WHERE bucket_key = ?
              AND hit_at_epoch > ?
            ORDER BY hit_at_epoch ASC
            """,
            (bucket_key, cutoff),
        ).fetchall()
        connection.commit()

    if len(rows) >= max_attempts:
        oldest = float(rows[0]["hit_at_epoch"])
        retry_after = max(1, int(math.ceil((oldest + window_seconds) - now)))
        return False, retry_after
    return True, 0


def record_rate_limit_hit(
    bucket_key,
    window_seconds,
    *,
    connection_factory=get_connection,
    now_epoch=None,
):
    now = time.time() if now_epoch is None else float(now_epoch)
    cutoff = now - float(window_seconds)
    with _open_security_connection(connection_factory) as connection:
        connection.execute("BEGIN IMMEDIATE")
        _ensure_rate_limit_table(connection)
        connection.execute(
            "DELETE FROM auth_rate_limits WHERE hit_at_epoch <= ?",
            (cutoff,),
        )
        connection.execute(
            """
            INSERT INTO auth_rate_limits (bucket_key, hit_at_epoch)
            VALUES (?, ?)
            """,
            (bucket_key, now),
        )
        connection.commit()


def clear_rate_limit_bucket(
    bucket_key,
    *,
    connection_factory=get_connection,
):
    with _open_security_connection(connection_factory) as connection:
        _ensure_rate_limit_table(connection)
        connection.execute(
            "DELETE FROM auth_rate_limits WHERE bucket_key = ?",
            (bucket_key,),
        )
        connection.commit()
