import http.client
import os
import shutil
import socket
import ssl
import subprocess
import sys
import time
import ctypes
from pathlib import Path
from urllib.parse import urlsplit

import webview


DEFAULT_URL = "http://127.0.0.1:9172"
APP_USER_MODEL_ID = "NPI.DataCollection.RequestSystem"
SERVER_STARTUP_TIMEOUT_SECONDS = 120
SERVER_STARTUP_POLL_INTERVAL_SECONDS = 0.5
webview.settings["ALLOW_DOWNLOADS"] = True


def application_directory():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def application_resource_path(name):
    bundle_directory = getattr(sys, "_MEIPASS", None)
    if bundle_directory:
        bundled_path = Path(bundle_directory) / name
        if bundled_path.exists():
            return bundled_path
    return application_directory() / name


def validate_application_url(url):
    text = str(url or "").strip()
    if not text or any(ord(ch) <= 32 or ord(ch) == 127 for ch in text):
        raise ValueError(
            "NPI_URL.txt must contain a valid http:// or https:// URL."
        )
    parsed_url = urlsplit(text)
    try:
        port = parsed_url.port
    except ValueError as error:
        raise ValueError(
            "NPI_URL.txt must contain a valid http:// or https:// URL."
        ) from error
    if (
        parsed_url.scheme not in {"http", "https"}
        or not parsed_url.hostname
        or parsed_url.username is not None
        or parsed_url.password is not None
        or parsed_url.fragment
        or (port is not None and not 1 <= port <= 65535)
    ):
        raise ValueError(
            "NPI_URL.txt must contain a valid http:// or https:// URL."
        )
    return text.rstrip("/")


def application_url():
    config_path = application_directory() / "NPI_URL.txt"
    if not config_path.exists():
        config_path.write_text(
            DEFAULT_URL + os.linesep,
            encoding="utf-8",
        )

    url = config_path.read_text(
        encoding="utf-8-sig",
    ).strip()

    return validate_application_url(url)


def show_error(message):
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(
            0,
            str(message),
            "NPI Data Collection System",
            0x10,
        )
        return
    print(message, file=sys.stderr)


def local_ip_addresses():
    addresses = set()
    try:
        for result in socket.getaddrinfo(
            socket.gethostname(),
            None,
            socket.AF_UNSPEC,
        ):
            address = result[4][0].split("%", 1)[0].lower()
            if address not in {"127.0.0.1", "::1"}:
                addresses.add(address)
    except OSError:
        pass
    return addresses


def should_start_local_server(url):
    hostname = (urlsplit(url).hostname or "").lower().rstrip(".")
    if not hostname:
        return False
    if hostname in {"localhost", "127.0.0.1", "::1"}:
        return True
    if hostname in {
        socket.gethostname().lower().rstrip("."),
        socket.getfqdn().lower().rstrip("."),
    }:
        return True
    try:
        resolved_addresses = {
            result[4][0].split("%", 1)[0].lower()
            for result in socket.getaddrinfo(
                hostname,
                None,
                socket.AF_UNSPEC,
            )
        }
    except OSError:
        return False
    return bool(resolved_addresses & local_ip_addresses())


def start_local_server():
    app_dir = application_directory()
    server_script = app_dir / "server.py"
    if not server_script.exists():
        raise FileNotFoundError(
            f"Could not find the server script: {server_script}"
        )

    candidates = []
    venv_python = app_dir / ".venv" / "Scripts" / "python.exe"
    if venv_python.exists():
        candidates.append(venv_python)

    python_from_path = os.environ.get("PYTHON")
    if python_from_path:
        candidates.append(Path(python_from_path))
    python_on_path = shutil.which("python")
    if python_on_path:
        candidates.append(Path(python_on_path))
    if not getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve())

    seen = set()
    for candidate in candidates:
        try:
            resolved = str(candidate.resolve())
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if not candidate.is_file():
            continue
        try:
            creationflags = (
                getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
                if os.name == "nt"
                else 0
            )
            return subprocess.Popen(
                [resolved, "-u", str(server_script)],
                cwd=str(app_dir),
                creationflags=creationflags,
                close_fds=True,
            )
        except (OSError, ValueError):
            continue
    raise RuntimeError(
        "Python was not found. Install the project dependencies in "
        ".venv or install Python and add it to PATH."
    )


def login_url(url):
    normalized_url = validate_application_url(url)
    if normalized_url.endswith("/login"):
        return normalized_url
    return f"{normalized_url}/login"


def _probe_http_url(url, timeout):
    target_url = login_url(url)
    parsed = urlsplit(target_url)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    if parsed.scheme == "https":
        connection = http.client.HTTPSConnection(
            parsed.hostname,
            parsed.port or 443,
            timeout=timeout,
            context=ssl.create_default_context(),
        )
    elif parsed.scheme == "http":
        connection = http.client.HTTPConnection(
            parsed.hostname,
            parsed.port or 80,
            timeout=timeout,
        )
    else:
        raise ValueError("Only http:// and https:// URLs are permitted.")
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        response.read(0)
        return response.status
    finally:
        connection.close()


def local_server_is_available(url):
    try:
        return _probe_http_url(url, timeout=2) < 400
    except (OSError, ValueError, http.client.HTTPException):
        return False


def wait_for_local_server(url, process):
    deadline = time.monotonic() + SERVER_STARTUP_TIMEOUT_SECONDS
    while True:
        if local_server_is_available(url):
            return

        exit_code = process.poll()
        if exit_code is not None:
            raise RuntimeError(
                "The local server stopped before it became ready "
                f"(exit code {exit_code})."
            )

        if time.monotonic() >= deadline:
            raise TimeoutError(
                "The local server did not become ready within "
                f"{SERVER_STARTUP_TIMEOUT_SECONDS} seconds."
            )

        time.sleep(SERVER_STARTUP_POLL_INTERVAL_SECONDS)


def open_desktop_window(url):
    webview.create_window(
        "NPI Data Collection System",
        login_url(url),
        width=1280,
        height=820,
        min_size=(900, 600),
        text_select=True,
        confirm_close=True,
    )
    webview.start(
        gui="edgechromium",
        icon=str(application_resource_path("npi_app.ico")),
    )


def main():
    try:
        url = application_url()
        if should_start_local_server(url):
            if not local_server_is_available(url):
                server_process = start_local_server()
                wait_for_local_server(url, server_process)
        status = _probe_http_url(url, timeout=8)
        if status >= 400:
            raise OSError(f"HTTP {status}")

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            APP_USER_MODEL_ID
        )
        try:
            open_desktop_window(url)
        except Exception as error:
            show_error(
                "The NPI desktop window could not start.\n\n"
                "The Microsoft Edge WebView2 Runtime could not start. "
                "Install or repair the WebView2 Runtime, then try again."
                "\n\n"
                f"Details: {error}"
            )
    except (OSError, RuntimeError, ValueError, http.client.HTTPException) as error:
        try:
            url = application_url()
        except (OSError, ValueError):
            url = DEFAULT_URL
        show_error(
            "Cannot connect to the NPI host.\n\n"
            f"URL: {url}\n\n"
            "Make sure the host computer and server are running, "
            "the configured URL is reachable from this computer, and "
            "the host firewall allows the connection.\n\n"
            f"Details: {error}"
        )


if __name__ == "__main__":
    main()
