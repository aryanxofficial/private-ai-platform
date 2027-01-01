"""A tiny in-process HTTP server that imitates the parts of the Ollama API we use."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

PLAN = {
    "outcome": "tools",
    "steps": [
        {
            "tool": "inventory.search_vehicles",
            "args": {"body_type": "SUV", "max_price_inr": 1500000},
        }
    ],
}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:
        pass

    def _json(self, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path == "/api/version":
            self._json({"version": "0.0-fake"})
        elif self.path == "/api/ps":
            self._json({"models": [{"name": "fake:8b", "size": 5 * 2**30, "size_vram": 5 * 2**30}]})
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/show":
            self._json({"details": {"parameter_size": "8B", "quantization_level": "Q4_K_M"}})
        elif self.path == "/api/embed":
            self._json({"embeddings": [[0.1] * 8 for _ in body["input"]]})
        elif self.path == "/api/chat":
            if not body.get("messages"):
                self._json({"done": True})
                return
            text = (
                json.dumps(PLAN)
                if body.get("format")
                else "The return window is 7 days [SP-04 §2]."
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            pieces = [text[: len(text) // 2], text[len(text) // 2 :]]
            for p in pieces:
                self.wfile.write(
                    (json.dumps({"message": {"content": p}, "done": False}) + "\n").encode()
                )
            final = {
                "message": {"content": ""},
                "done": True,
                "prompt_eval_count": 1200,
                "prompt_eval_duration": 600_000_000,
                "eval_count": 40,
                "eval_duration": 2_000_000_000,
                "load_duration": 1_000_000,
            }
            self.wfile.write((json.dumps(final) + "\n").encode())
        else:
            self.send_error(404)


class FakeOllama:
    def __enter__(self) -> str:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()


import pytest  # noqa: E402


@pytest.fixture
def fake_ollama_url():  # type: ignore[no-untyped-def]
    with FakeOllama() as url:
        yield url
