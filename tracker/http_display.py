"""Optional read-only local HTTP endpoint for a Wi-Fi ESP32-C3 OLED desk display.

Exposes ONLY aggregate display numbers (`today`, `pending`, `goal`, `paused`) on
GET /stats — never exposes API keys, project titles, file names, or write actions.
"""

from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional


def get_local_ip() -> str:
    """Return this PC's primary LAN IPv4 address for easy display in Settings."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.2)
        sock.connect(("192.0.2.1", 80))
        ip = sock.getsockname()[0]
        sock.close()
        return ip
    except OSError:
        return "127.0.0.1"


class HttpDisplayServer:
    """Lightweight daemon-thread HTTP server serving GET /stats as JSON."""

    def __init__(self, stats_provider: Callable[[], dict]) -> None:
        self._stats_provider = stats_provider
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._port: int = 0

    @property
    def is_running(self) -> bool:
        return self._server is not None

    @property
    def port(self) -> int:
        return self._port

    def start(self, port: int) -> tuple[bool, str]:
        if self._server is not None and self._port == port:
            return True, f"Already listening on port {port}"
        self.stop()

        provider = self._stats_provider

        class _Handler(BaseHTTPRequestHandler):
            # Drop silent/idle connections after 5s so threads cannot pile up
            timeout = 5

            def do_GET(self) -> None:
                if self.path.split("?", 1)[0] not in ("/stats", "/"):
                    self.send_response(404)
                    self.end_headers()
                    return
                try:
                    data = provider()
                    body = json.dumps(data, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self.send_response(500)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args) -> None:  # noqa: A002
                # Silence per-request stdout noise
                return

        try:
            server = ThreadingHTTPServer(("0.0.0.0", int(port)), _Handler)
            server.daemon_threads = True
        except OSError as exc:
            return False, f"Could not start Wi-Fi display server on port {port}: {exc}"

        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self._server = server
        self._thread = thread
        self._port = int(server.server_address[1])
        return True, f"Wi-Fi display endpoint ready at http://{get_local_ip()}:{self._port}/stats"

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
        self._thread = None
        self._port = 0
