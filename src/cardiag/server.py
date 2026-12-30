"""Local web server: the interface and a small JSON API, bound to 127.0.0.1 only."""

from __future__ import annotations

import json
import mimetypes
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from cardiag.connection import VehicleError
from cardiag.service import Service

STATIC_DIR = Path(__file__).resolve().parent / "static"
REQUEST_HEADER = "X-Cardiag-Request"
MAX_BODY_BYTES = 4096
CONTENT_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"
)


def create_server(service: Service, port: int = 8765) -> ThreadingHTTPServer:
    """Bind to 127.0.0.1. Raises OSError when the port is already taken. Port 0 picks a free one."""
    return ThreadingHTTPServer(("127.0.0.1", port), _handler_for(service))


def _handler_for(service: Service) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "CarDiagnostics"
        sys_version = ""

        def log_message(self, format: str, *args: Any) -> None:  # keep the terminal quiet
            return

        # checks and responses -------------------------------------------------
        def _port(self) -> int:
            return self.server.server_address[1]

        def _host_ok(self) -> bool:
            return self.headers.get("Host") in (f"127.0.0.1:{self._port()}", f"localhost:{self._port()}")

        def _origin_ok(self) -> bool:
            origin = self.headers.get("Origin")
            if origin is None:
                return True
            return origin in (f"http://127.0.0.1:{self._port()}", f"http://localhost:{self._port()}")

        def _send(self, status: int, body: bytes, content_type: str, cache: str = "no-store") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("Content-Security-Policy", CONTENT_POLICY)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload: Any) -> None:
            self._send(status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

        def _asset(self, name: str) -> None:
            if not name or "/" in name or name.startswith("."):
                self._json(404, {"error": "Not found"})
                return
            try:
                data = (STATIC_DIR / name).read_bytes()
            except OSError:
                self._json(404, {"error": "Not found"})
                return
            content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
            if content_type.startswith("text/") or content_type in ("application/javascript", "image/svg+xml"):
                content_type += "; charset=utf-8"
            self._send(200, data, content_type, cache="no-cache")

        def _guarded(self, route: Callable[[], None]) -> None:
            try:
                route()
            except Exception:  # a bug in one request must not take the server down silently
                traceback.print_exc()
                try:
                    self._json(500, {"error": "Internal error. See the terminal for details."})
                except OSError:
                    pass  # the client has gone

        # verbs ------------------------------------------------------------------
        def do_GET(self) -> None:
            self._guarded(self._route_get)

        def do_POST(self) -> None:
            self._guarded(self._route_post)

        def _route_get(self) -> None:
            if not self._host_ok():
                self._json(403, {"error": "Host not allowed"})
                return
            path = self.path.split("?", 1)[0]
            if path == "/":
                self._asset("index.html")
            elif path.startswith("/static/"):
                self._asset(path[len("/static/"):])
            elif path == "/api/state":
                self._json(200, service.state())
            elif path == "/api/ports":
                self._json(200, {"ports": service.ports()})
            else:
                self._json(404, {"error": "Not found"})

        def _route_post(self) -> None:
            if not (self._host_ok() and self._origin_ok()):
                self._json(403, {"error": "Request not allowed"})
                return
            media_type = self.headers.get("Content-Type", "").split(";")[0].strip()
            if self.headers.get(REQUEST_HEADER) != "1" or media_type != "application/json":
                self._json(403, {"error": "Request not allowed"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            if length < 0 or length > MAX_BODY_BYTES:
                self._json(413, {"error": "Body too large"})
                return
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:  # covers bad JSON and bad UTF-8
                self._json(400, {"error": "Body is not valid JSON"})
                return
            if not isinstance(body, dict):
                self._json(400, {"error": "Body must be a JSON object"})
                return
            if self.path == "/api/connect":
                self._json(200, service.connect(str(body.get("port", ""))))
            elif self.path == "/api/disconnect":
                self._json(200, service.disconnect())
            elif self.path == "/api/clear-codes":
                if body.get("confirm") != "CLEAR":
                    self._json(400, {"error": "Confirmation missing"})
                    return
                try:
                    self._json(200, service.clear_codes())
                except VehicleError as exc:
                    self._json(409, {"error": str(exc)})
            else:
                self._json(404, {"error": "Not found"})

    return Handler
