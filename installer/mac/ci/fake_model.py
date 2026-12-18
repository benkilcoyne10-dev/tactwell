"""A pretend local model for the Mac install test: an OpenAI-style server that always answers FAKE-MODEL-OK.

    python fake_model.py PORT

Tactwell reaches it as BASIL_LOCAL_LLM_URL=http://127.0.0.1:PORT/v1 with BASIL_LOCAL_LLM_MODEL=tactwell-fake.
It answers 404 to Ollama's own /api/* paths, so Tactwell talks to it the OpenAI way. Standard library only.
"""
from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL, ANSWER = "tactwell-fake", "FAKE-MODEL-OK"


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/") == "/v1/models":
            return self._send(200, json.dumps({"object": "list", "data": [{"id": MODEL, "object": "model"}]}).encode())
        self._send(404, b'{"error":"not found"}')

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        req = json.loads(self.rfile.read(length) or b"{}")
        if self.path != "/v1/chat/completions":
            return self._send(404, b'{"error":"not found"}')
        if not req.get("stream"):
            msg = {"role": "assistant", "content": ANSWER}
            return self._send(200, json.dumps({"model": MODEL, "choices": [{"index": 0, "message": msg,
                                                                            "finish_reason": "stop"}]}).encode())
        chunks = [{"choices": [{"index": 0, "delta": {"role": "assistant", "content": ANSWER}}]},
                  {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}]
        body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
        self._send(200, body.encode(), "text/event-stream")

    def log_message(self, *args: object) -> None:
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
