"""Tiny HTTP service used to demonstrate canary analysis and automatic rollback.

Serves /, /healthz and Prometheus metrics on /metrics. ERROR_RATE (0..1) makes
that fraction of requests return 500, simulating a bad release.
"""
import os
import random
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ERROR_RATE = float(os.environ.get("ERROR_RATE", "0"))
VERSION = os.environ.get("VERSION", "1.0.0")
_counts: dict[str, int] = {}
_lock = threading.Lock()


def _count(code: int) -> None:
    with _lock:
        _counts[str(code)] = _counts.get(str(code), 0) + 1


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: str, ctype: str = "text/plain") -> None:
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802 (http.server naming)
        if self.path == "/healthz":
            self._send(200, "ok")
        elif self.path == "/metrics":
            with _lock:
                lines = ["# TYPE http_requests_total counter"]
                lines += [f'http_requests_total{{code="{c}"}} {n}' for c, n in sorted(_counts.items())]
            self._send(200, "\n".join(lines) + "\n", "text/plain; version=0.0.4")
        else:
            code = 500 if random.random() < ERROR_RATE else 200
            _count(code)
            self._send(code, f'{{"service": "demo-api", "version": "{VERSION}"}}\n', "application/json")

    def log_message(self, fmt: str, *args) -> None:  # keep logs quiet except errors
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
