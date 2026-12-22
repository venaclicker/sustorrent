"""Small HTTP layer for StealthIt daemon (stdlib only, no dependencies)."""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _web_dir() -> str:
    """Locate the web UI folder, including inside a PyInstaller bundle."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        for cand in (os.path.join(base, "stealthit", "web"), os.path.join(base, "web")):
            if os.path.isdir(cand):
                return cand
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


WEB_DIR = _web_dir()


def _json_bytes(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def make_handler(engine, token: str | None):
    """Build a request handler bound to the engine and optional token."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "StealthIt/1.0"

        # ---------------------------------------------------------- helpers

        def log_message(self, fmt, *args):  # quieter logs
            pass

        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _json(self, code: int, obj) -> None:
            self._send(code, _json_bytes(obj))

        def _authorized(self) -> bool:
            if not token:
                return True
            auth = self.headers.get("Authorization", "")
            return auth == "Bearer " + token

        def _body(self) -> bytes:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return b""
            return self.rfile.read(length)

        # ----------------------------------------------------------- routes

        def do_GET(self):  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path.startswith("/api/"):
                if not self._authorized():
                    return self._json(401, {"error": "unauthorized"})
                return self._api_get(path)
            return self._static(path)

        def do_POST(self):  # noqa: N802
            path = self.path.split("?", 1)[0]
            if not path.startswith("/api/"):
                return self._json(404, {"error": "not found"})
            if not self._authorized():
                return self._json(401, {"error": "unauthorized"})
            return self._api_post(path)

        # ------------------------------------------------------------- API

        def _api_get(self, path):
            if path == "/api/status":
                return self._json(200, {
                    "torrents": engine.status(),
                    "session": engine.stats(),
                })
            if path == "/api/version":
                return self._json(200, {"name": "StealthIt", "version": "1.0.0"})
            return self._json(404, {"error": "not found"})

        def _api_post(self, path):
            body = self._body()
            try:
                payload = json.loads(body.decode("utf-8")) if body else {}
            except (ValueError, UnicodeDecodeError):
                return self._json(400, {"error": "invalid JSON"})

            if path == "/api/add":
                uri = (payload.get("uri") or "").strip()
                b64 = payload.get("torrent_b64")
                save_path = payload.get("save_path")
                try:
                    if b64:
                        import base64
                        res = engine.add_torrent_bytes(
                            base64.b64decode(b64), save_path
                        )
                    elif uri:
                        res = engine.add_torrent(uri, save_path)
                    else:
                        return self._json(400, {"error": "uri or torrent_b64 required"})
                except Exception as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, res)

            if path == "/api/pause":
                key = payload.get("key") or ""
                engine.pause(key)
                return self._json(200, {"ok": True})

            if path == "/api/resume":
                key = payload.get("key") or ""
                engine.resume(key)
                return self._json(200, {"ok": True})

            if path == "/api/remove":
                key = payload.get("key") or ""
                engine.remove(key, bool(payload.get("delete_files")))
                return self._json(200, {"ok": True})

            return self._json(404, {"error": "not found"})

        # ---------------------------------------------------------- static

        def _static(self, path):
            if path == "/":
                path = "/index.html"
            # Path traversal guard.
            safe = re.sub(r"[^A-Za-z0-9_\-./]", "", path)
            full = os.path.normpath(os.path.join(WEB_DIR, safe.lstrip("/")))
            if not full.startswith(WEB_DIR) or not os.path.isfile(full):
                return self._send(404, b"not found", "text/plain; charset=utf-8")
            with open(full, "rb") as f:
                data = f.read()
            ctype = "text/html; charset=utf-8"
            if full.endswith(".js"):
                ctype = "text/javascript; charset=utf-8"
            elif full.endswith(".css"):
                ctype = "text/css; charset=utf-8"
            elif full.endswith(".png"):
                ctype = "image/png"
            elif full.endswith(".svg"):
                ctype = "image/svg+xml"
            return self._send(200, data, ctype)

    return Handler


def serve(engine, host: str, port: int, token: str | None = None) -> ThreadingHTTPServer:
    """Create (not start) the HTTP server; call serve_forever() yourself."""
    httpd = ThreadingHTTPServer((host, port), make_handler(engine, token))
    return httpd


def serve_forever(engine, host: str, port: int, token: str | None = None) -> None:
    httpd = serve(engine, host, port, token)
    threading.current_thread().name = "stealthit-http"
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
