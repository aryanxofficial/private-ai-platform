"""Minimal stand-in for Ollama's /api/chat, used when no real Ollama is listening on
:11434 (CI, cloud sandbox). The gateway proxies to it exactly as it would to Ollama."""

from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar

SUV_PLAN = {
    "outcome": "tools",
    "steps": [
        {
            "tool": "inventory.search_vehicles",
            "args": {"body_type": "SUV", "max_price_inr": 1500000},
        }
    ],
}


class _Handler(BaseHTTPRequestHandler):
    requests: ClassVar[list[dict[str, Any]]] = []

    def log_message(self, *args: Any) -> None:
        pass

    def _send(self, body: bytes, content_type: str = "application/json") -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        self._send(json.dumps({"version": "fake"}).encode())

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append(
            {"path": self.path, "host": self.headers.get("Host"), "body": body}
        )
        if body.get("format"):
            reply = {"message": {"content": json.dumps(SUV_PLAN)}, "done": True}
            self._send(json.dumps(reply).encode())
            return
        lines = [
            {"message": {"content": w + " "}, "done": False}
            for w in ["Several", "SUVs", "are", "in", "stock."]
        ]
        lines.append({"message": {"content": ""}, "done": True})
        self._send("".join(json.dumps(x) + "\n" for x in lines).encode(), "application/x-ndjson")


def port_in_use(port: int = 11434) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


class FakeOllama:
    def __enter__(self) -> type[_Handler]:
        _Handler.requests = []
        self.server = ThreadingHTTPServer(("0.0.0.0", 11434), _Handler)  # noqa: S104 - reached via host-gateway
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return _Handler

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()
