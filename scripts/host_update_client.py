"""Install the latest published Supervisor and UI/Backend pair on the host through the Admin web API."""

from http.cookiejar import CookieJar
import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener
import uuid


DEFAULT_HOST_URL = "http://10.240.31.112:9172"
TERMINAL = {"succeeded", "rolled_back", "failed", "blocked"}


class Unavailable(Exception):
    """The host is restarting or briefly unreachable."""


class HostClient:
    def __init__(self, base_url, timeout=30):
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        self.token = ""
        # LAN host: never route through a corporate proxy.
        self.opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = Request(self.base + path, data=data, method=method)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
            request.add_header("X-CSRF-Token", self.token)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                status, raw = response.status, response.read()
        except HTTPError as error:
            status, raw = error.code, error.read()
        except (URLError, OSError) as error:
            raise Unavailable(str(error)) from error
        if status in {502, 503, 504}:
            raise Unavailable(f"HTTP {status}")
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise Unavailable(f"Non-JSON response (HTTP {status})") from None
        if isinstance(payload, dict) and isinstance(payload.get("csrfToken"), str):
            self.token = payload["csrfToken"]
        return status, payload

    def login(self, username, password):
        self.call("GET", "/api/auth/csrf-token")
        status, payload = self.call("POST", "/api/auth/login", {"username": username, "password": password})
        if status != 200:
            raise RuntimeError(f"Sign-in failed: {payload.get('message', f'HTTP {status}')}")
        if (payload.get("user") or {}).get("role") != "ADMIN":
            raise RuntimeError("This account is not an Administrator.")


def _key(version):
    return tuple(int(part) for part in version.split("."))


def describe_status(status):
    active = status.get("active") or {}
    text = f"UI {active.get('ui', '?')} · Backend {active.get('backend', '?')}"
    return text + (f" · Supervisor {status['supervisorVersion']}" if status.get("supervisorVersion") else "")


def _retry(action, log, sleep, deadline, what):
    while True:
        try:
            return action()
        except Unavailable as error:
            if time.monotonic() > deadline:
                raise RuntimeError(f"Host did not come back while {what}: {error}") from None
            log(f"  Host unavailable ({error}); retrying...")
            sleep(5)


def next_step(status, catalog, done):
    supervisor_version = status.get("supervisorVersion")
    if status.get("supervisorUpdateAvailable") is True and supervisor_version:
        candidates = [item for item in catalog.get("packages", [])
                      if item.get("type") == "supervisor" and item.get("compatible") is True
                      and _key(item["version"]) > _key(supervisor_version)
                      and f"supervisor:{item['version']}" not in done]
        if candidates:
            return max(candidates, key=lambda item: _key(item["version"]))
    pair = catalog.get("recommendation")
    if pair and f"pair:{pair['version']}" not in done:
        return dict(pair, type="pair")
    return None


def install_latest(client, log=print, sleep=time.sleep, timeout=1800):
    deadline = time.monotonic() + timeout
    done = []
    while True:
        status = _retry(lambda: client.call("GET", "/api/admin/updates/status")[1], log, sleep, deadline,
                        "reading status")
        if not status.get("available"):
            raise RuntimeError(status.get("message") or "Host supervisor is not running.")
        body = {"includeSupervisor": True} if status.get("supervisorUpdateAvailable") is True else {}
        code, catalog = _retry(lambda: client.call("POST", "/api/admin/updates/check", body), log, sleep,
                               deadline, "checking packages")
        if code != 200:
            raise RuntimeError(f"Check failed: {catalog.get('message', f'HTTP {code}')}")
        step = next_step(status, catalog, done)
        if not step:
            return status
        label = (f"release {step['version']} (UI {step['ui']['version']}, Backend {step['backend']['version']})"
                 if step["type"] == "pair" else f"Supervisor {step['version']}")
        log(f"Installing {label}...")
        done.append(f"{step['type']}:{step['version']}")
        request = {"type": step["type"], "version": step["version"], "checksum": step["checksum"],
                   "idempotencyKey": str(uuid.uuid4())}
        try:
            code, accepted = client.call("POST", "/api/admin/updates/apply", request)
        except Unavailable as error:
            raise RuntimeError(f"Submission outcome is uncertain ({error}); check Admin > Updates.") from None
        if code != 202 or not isinstance(accepted.get("jobId"), str):
            raise RuntimeError(f"Update refused: {accepted.get('message', f'HTTP {code}')}")
        job_id, last = accepted["jobId"], None
        while True:
            sleep(3)
            code, payload = _retry(lambda: client.call("GET", f"/api/admin/updates/jobs/{job_id}"), log, sleep,
                                   deadline, "waiting for the update")
            job = payload.get("job") or {}
            if code != 200 or job.get("id") != job_id:
                raise RuntimeError(f"Cannot read job {job_id}: {payload.get('message', f'HTTP {code}')}")
            if job.get("state") != last:
                last = job.get("state")
                log(f"  {last}: {job.get('message') or ''}".rstrip(": "))
            if last in TERMINAL:
                break
            if time.monotonic() > deadline:
                raise RuntimeError(f"Update {job_id} did not finish in time; check Admin > Updates.")
        if last != "succeeded":
            raise RuntimeError(f"{label} ended as {last}; remaining steps were not started.")
