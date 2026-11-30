"""Track business requests through WSGI completion before stopping writers."""

import threading

from werkzeug.wrappers import Response


def is_read_only_control(path, method):
    return method in {"GET", "HEAD"} and (
        path == "/health/ready" or path == "/api/admin/updates/status"
        or path.startswith("/api/admin/updates/jobs/")
    )


class MaintenanceGate:
    def __init__(self, application):
        self.application = application
        self._lock = threading.Lock()
        self._maintenance = False
        self._in_flight = 0

    @property
    def in_flight(self):
        with self._lock:
            return self._in_flight

    def quiesce(self):
        with self._lock:
            self._maintenance = True

    def resume(self):
        with self._lock:
            self._maintenance = False

    def __call__(self, environ, start_response):
        safe = is_read_only_control(environ.get("PATH_INFO", ""), environ.get("REQUEST_METHOD", ""))
        with self._lock:
            denied = self._maintenance and not safe
            if not denied and not safe:
                self._in_flight += 1
        if denied:
            return Response(
                '{"status":"MAINTENANCE","message":"Update maintenance. Retry shortly."}',
                status=503, content_type="application/json",
                headers={"Retry-After": "3", "Cache-Control": "no-store"},
            )(environ, start_response)
        if safe:
            return self.application(environ, start_response)
        try:
            iterable = self.application(environ, start_response)
        except BaseException:
            self._release()
            raise
        return _TrackedResponse(iterable, self._release)

    def _release(self):
        with self._lock:
            self._in_flight -= 1


class _TrackedResponse:
    def __init__(self, iterable, release):
        self.iterable = iterable
        self.release = release
        self._closed = False

    def __iter__(self):
        try:
            yield from self.iterable
        finally:
            self.close()

    def close(self):
        if not self._closed:
            self._closed = True
            try:
                close = getattr(self.iterable, "close", None)
                if close:
                    close()
            finally:
                self.release()
