"""Authenticated, bounded JSON control channel for local supervisor processes."""

import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import threading
import time
from multiprocessing.connection import AuthenticationError, Client, Listener


MAX_MESSAGE = 65536
_TIMEOUT = 10
RELEASE_SHARE_TIMEOUT = 60
RELEASE_CHECK_CONTROL_TIMEOUT = RELEASE_SHARE_TIMEOUT + 10
_FAMILY = "AF_PIPE" if os.name == "nt" else "AF_UNIX"
_CLIENT_SLOTS = threading.BoundedSemaphore(16)

if os.name == "nt":
    import csv
    import ctypes
    from ctypes import wintypes
    import _winapi
    from multiprocessing.connection import PipeListener, BUFSIZE

    class _SecurityAttributes(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("descriptor", ctypes.c_void_p),
                    ("inherit", wintypes.BOOL)]

    class _PrivatePipeListener(PipeListener):
        def __init__(self, address):
            if not address.lower().startswith("\\\\.\\pipe\\"):
                raise ValueError("Control pipe must use a local named-pipe address.")
            identity = subprocess.run(
                ["whoami.exe", "/user", "/fo", "csv", "/nh"],
                capture_output=True, text=True, timeout=5, check=True,
                creationflags=_winapi.CREATE_NO_WINDOW,
            )
            rows = list(csv.reader(identity.stdout.splitlines()))
            if len(rows) != 1 or len(rows[0]) != 2 or not re.fullmatch(r"S-1-(?:\d+-)*\d+", rows[0][1]):
                raise RuntimeError("Cannot determine current Windows user SID.")
            self._sid = rows[0][1]
            super().__init__(address)

        def _new_handle(self, first=False):
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            security = ctypes.WinDLL("advapi32", use_last_error=True)
            security.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
                wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
                ctypes.POINTER(wintypes.DWORD)]
            security.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
            kernel.CreateNamedPipeW.argtypes = [
                wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                ctypes.POINTER(_SecurityAttributes)]
            kernel.CreateNamedPipeW.restype = wintypes.HANDLE
            kernel.LocalFree.argtypes = [ctypes.c_void_p]
            descriptor = ctypes.c_void_p()
            sddl = f"O:{self._sid}D:P(A;;GA;;;{self._sid})"
            if not security.ConvertStringSecurityDescriptorToSecurityDescriptorW(
                    sddl, 1, ctypes.byref(descriptor), None):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                attributes = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes),
                                                 descriptor, False)
                flags = _winapi.PIPE_ACCESS_DUPLEX | _winapi.FILE_FLAG_OVERLAPPED
                if first:
                    flags |= _winapi.FILE_FLAG_FIRST_PIPE_INSTANCE
                # PIPE_REJECT_REMOTE_CLIENTS is required in addition to the DACL.
                mode = (_winapi.PIPE_TYPE_MESSAGE | _winapi.PIPE_READMODE_MESSAGE
                        | _winapi.PIPE_WAIT | 0x8)
                handle = kernel.CreateNamedPipeW(
                    self._address, flags, mode, _winapi.PIPE_UNLIMITED_INSTANCES,
                    MAX_MESSAGE + 4096, MAX_MESSAGE + 4096, _winapi.NMPWAIT_WAIT_FOREVER,
                    ctypes.byref(attributes))
                if handle == ctypes.c_void_p(-1).value:
                    raise ctypes.WinError(ctypes.get_last_error())
                return handle
            finally:
                kernel.LocalFree(descriptor)


def _key(value):
    try:
        result = bytes.fromhex(value)
    except (TypeError, ValueError) as error:
        raise ValueError("Invalid control key.") from error
    if len(result) != 32:
        raise ValueError("Control key must contain 32 bytes.")
    return result


def _encode(value):
    if not isinstance(value, dict):
        raise ValueError("Control messages must be JSON objects.")
    data = json.dumps(value, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_MESSAGE:
        raise ValueError("Control message exceeds the size limit.")
    return data


def _receive(connection, deadline, limit=MAX_MESSAGE):
    remaining = deadline - time.monotonic()
    if remaining <= 0 or not connection.poll(remaining):
        raise TimeoutError("Control request timed out.")
    return connection.recv_bytes(limit)


def _decode(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON field.")
            result[key] = value
        return result

    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=unique,
                           parse_constant=lambda value: (_ for _ in ()).throw(
                               ValueError("Invalid JSON number.")))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("Invalid control JSON.") from error
    if not isinstance(value, dict):
        raise ValueError("Control messages must be JSON objects.")
    return value


def _proof(key, label, challenge, client_nonce):
    return hmac.digest(key, label + challenge + client_nonce, hashlib.sha256)


def _client_auth(connection, key, deadline):
    challenge = _receive(connection, deadline, 32)
    if len(challenge) != 32:
        raise AuthenticationError("Invalid control challenge.")
    nonce = secrets.token_bytes(32)
    connection.send_bytes(nonce + _proof(key, b"client", challenge, nonce))
    proof = _receive(connection, deadline, 32)
    if not hmac.compare_digest(proof, _proof(key, b"server", challenge, nonce)):
        raise AuthenticationError("Control server authentication failed.")


def _server_auth(connection, key, deadline):
    challenge = secrets.token_bytes(32)
    connection.send_bytes(challenge)
    response = _receive(connection, deadline, 64)
    if len(response) != 64 or not hmac.compare_digest(
            response[32:], _proof(key, b"client", challenge, response[:32])):
        raise AuthenticationError("Control client authentication failed.")
    connection.send_bytes(_proof(key, b"server", challenge, response[:32]))


def request_at(address, key, message, timeout=10):
    """Send a request to an explicitly identified control server."""
    data = _encode(message)
    secret = _key(key)
    if not isinstance(address, str) or not address or timeout <= 0:
        raise ValueError("Invalid control address or timeout.")
    if not _CLIENT_SLOTS.acquire(False):
        raise RuntimeError("Too many pending control requests.")
    deadline = time.monotonic() + timeout
    result = []
    ready = threading.Event()

    def exchange():
        try:
            with Client(address, family=_FAMILY) as connection:
                _client_auth(connection, secret, deadline)
                connection.send_bytes(data)
                response = _decode(_receive(connection, deadline))
                if set(response) == {"result"} and isinstance(response["result"], dict):
                    result.append(response["result"])
                elif set(response) == {"error"} and isinstance(response["error"], str):
                    result.append(ValueError(response["error"]))
                else:
                    result.append(ValueError("Invalid control response."))
        except (AuthenticationError, EOFError) as error:
            result.append(ConnectionError("Control authentication or connection failed."))
        except Exception as error:
            result.append(error)
        finally:
            _CLIENT_SLOTS.release()
            ready.set()

    threading.Thread(target=exchange, daemon=True).start()
    if not ready.wait(timeout):
        raise TimeoutError("Control request timed out.")
    if isinstance(result[0], Exception):
        raise result[0]
    return result[0]


def request_control(message, timeout=10):
    """Checks use a fixed SMB budget; other requests retain their caller deadline."""
    if not isinstance(message, dict):
        raise ValueError("Control messages must be JSON objects.")
    if (message.get("operation") == "check" and timeout > 0
            and (set(message) == {"operation"} or
                 (set(message) == {"operation", "includeSupervisor"}
                  and message["includeSupervisor"] is True))):
        timeout = RELEASE_CHECK_CONTROL_TIMEOUT
    return request_at(os.environ.get("NPI_CONTROL_PIPE", ""),
                      os.environ.get("NPI_CONTROL_KEY", ""), message, timeout)


class ControlServer:
    """Finite-worker JSON server; no pickle is accepted or emitted."""

    def __init__(self, handler, address=None, key=None):
        self.handler = handler
        self.key = key or secrets.token_hex(32)
        self._secret = _key(self.key)
        self.address = address or (
            r"\\.\pipe\npi-control-" + secrets.token_hex(16) if os.name == "nt"
            else str(Path.cwd() / (".npi-control-" + secrets.token_hex(16))))
        self._listener = None
        self._closed = threading.Event()
        self._slots = threading.BoundedSemaphore(16)
        self._thread = None

    def start(self):
        if self._listener is not None or self._closed.is_set():
            raise RuntimeError("Control server already started or closed.")
        self._listener = (_PrivatePipeListener(self.address) if os.name == "nt"
                          else Listener(self.address, family=_FAMILY))
        if os.name != "nt":
            os.chmod(self.address, 0o600)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        return self

    def _serve(self):
        while not self._closed.is_set():
            try:
                connection = self._listener.accept()
            except (OSError, EOFError):
                break
            if self._closed.is_set() or not self._slots.acquire(False):
                connection.close()
                continue
            threading.Thread(target=self._handle, args=(connection,), daemon=True).start()

    def _handle(self, connection):
        try:
            with connection:
                deadline = time.monotonic() + _TIMEOUT
                _server_auth(connection, self._secret, deadline)
                message = _decode(_receive(connection, deadline))
                try:
                    result = self.handler(message)
                    response = _encode({"result": result})
                except Exception as error:
                    response = _encode({"error": str(error)[:1024]})
                connection.send_bytes(response)
        except (OSError, EOFError, ValueError, TimeoutError, AuthenticationError):
            pass
        finally:
            self._slots.release()

    def close(self):
        if self._closed.is_set():
            return
        self._closed.set()
        if self._listener is not None:
            try:
                with Client(self.address, family=_FAMILY):
                    pass
            except OSError:
                pass
            self._listener.close()
            if self._thread is not None:
                self._thread.join(timeout=2)
