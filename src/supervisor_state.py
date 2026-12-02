"""Durable local state shared by the host controller and supervisor."""

from datetime import datetime, timezone
import json
import os
import threading
import uuid

from src.web_update_engine import protect_path


def now():
    return datetime.now(timezone.utc).isoformat()


class State:
    def __init__(self, runtime):
        self.directory = runtime / ".npi-supervisor"
        if self.directory.exists() and (
                self.directory.is_symlink()
                or getattr(self.directory.lstat(), "st_file_attributes", 0) & 0x400
                or self.directory.resolve() != self.directory):
            raise ValueError("Supervisor state cannot be a link or junction.")
        self.directory.mkdir(exist_ok=True)
        protect_path(self.directory, directory=True)
        self.path = self.directory / "state.json"
        self.lock = threading.RLock()
        self.data = None

    def load(self):
        if not self.path.is_file():
            raise ValueError("Host is not adopted; run adopt first.")
        if self.path.stat().st_size > 4 * 1024 * 1024:
            raise ValueError("Supervisor state exceeds size limit.")
        self.data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(self.data, dict) or self.data.get("format") != 1:
            raise ValueError("Invalid supervisor state.")
        return self.data

    def save(self):
        with self.lock:
            path = self.directory / ("state-" + uuid.uuid4().hex + ".new")
            try:
                with path.open("x", encoding="utf-8") as stream:
                    json.dump(self.data, stream, ensure_ascii=True, separators=(",", ":"))
                    stream.flush()
                    os.fsync(stream.fileno())
                protect_path(path)
                os.replace(path, self.path)
            finally:
                if path.exists():
                    path.unlink()