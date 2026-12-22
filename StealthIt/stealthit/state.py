"""Session-state persistence for StealthIt.

Stores libtorrent session state (DHT routing table, etc.) and the list of
magnet links that had no metadata yet, so restarts resume cleanly.
"""
from __future__ import annotations

import json
import os
import tempfile


class StateStore:
    """Writes small JSON files atomically into the state directory."""

    def __init__(self, state_dir: str) -> None:
        self.state_dir = state_dir
        os.makedirs(state_dir, exist_ok=True)

    def _path(self, name: str) -> str:
        return os.path.join(self.state_dir, name)

    def write_bytes(self, name: str, data: bytes) -> None:
        path = self._path(name)
        fd, tmp = tempfile.mkstemp(dir=self.state_dir, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def read_bytes(self, name: str) -> bytes | None:
        path = self._path(name)
        if not os.path.isfile(path):
            return None
        with open(path, "rb") as f:
            return f.read()

    def write_json(self, name: str, obj) -> None:
        self.write_bytes(name, json.dumps(obj, ensure_ascii=False, indent=1).encode("utf-8"))

    def read_json(self, name: str):
        data = self.read_bytes(name)
        if data is None:
            return None
        try:
            return json.loads(data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None
