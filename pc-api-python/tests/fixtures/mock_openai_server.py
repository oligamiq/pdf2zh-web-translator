#!/usr/bin/env python3
"""Loopback-only fixture for PDFTR's actual pdf2zh-next OpenAI-compatible engine.

No external model or network: use with Docker --network none.
Every request is logged with source text truncated and without any credentials.
"""
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OUT = "/work/mock-openai-requests.jsonl"
REPLIES = "/work/mock-openai-replies.jsonl"


def content_text(msg):
    value = msg.get("content", "") if isinstance(msg, dict) else ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(
            str(p.get("text", "")) if isinstance(p, dict) else str(p)
            for p in value
        )
    return str(value)


def mock_translation(payload):
    messages = payload.get("messages") or []
    user_messages = [content_text(m) for m in messages if m.get("role") == "user"]
    full_prompt = user_messages[-1] if user_messages else ""

    def transform(text):
        # Preserve all inline formula placeholders exactly and insert Japanese
        # prose to force a different typeset width.
        return "日本語の数式配置検証。" + text.replace("where ", "ここで、", 1)

    if "## Here is the input:\n\n" in full_prompt:
        # LLM-only mode sends a *JSON array* of independent paragraphs. The
        # template itself contains many example placeholders, which must NOT
        # be echoed or returned as math glyphs.
        submitted = full_prompt.rsplit("## Here is the input:\n\n", 1)[1].strip()
        source_batch = json.loads(submitted)
        assert isinstance(source_batch, list)
        source = "\n".join(str(item.get("input", "")) for item in source_batch)
        reply = json.dumps([
            {"id": item["id"], "output": transform(str(item.get("input", "")))}
            for item in source_batch
        ], ensure_ascii=False)
    elif "Input:\n\n" in full_prompt:
        # Ordinary mode expects plain translated text, not JSON.
        source = full_prompt.rsplit("Input:\n\n", 1)[1]
        reply = transform(source)
    else:
        source = full_prompt
        reply = transform(source)

    symbols = re.findall(r"<[a-zA-Z][a-zA-Z0-9_-]{0,16}\d+>", source)
    symbols += re.findall(r"\{[a-zA-Z]\d+\}", source)
    return source, symbols, reply


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def send_json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.send_json({"status": "ok", "mock": True})

    def do_POST(self):
        if not self.path.endswith("/chat/completions") and not self.path.endswith("/responses"):
            self.send_json({"error": "unknown mock endpoint"}, 404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length))
            source, symbols, out = mock_translation(payload)
            event = {
                "path": self.path,
                "model": payload.get("model"),
                "source_preview": source[:250],
                "source_length": len(source),
                "placeholders": symbols[:50],
                "reply": out[:400],
                "stream": bool(payload.get("stream")),
            }
            with open(OUT, "a", encoding="utf-8") as log:
                log.write(json.dumps(event, ensure_ascii=False) + "\n")
            response_id = "chatcmpl-pdftr-inline-math-local"
            if payload.get("stream"):
                msg = {
                    "id": response_id,
                    "object": "chat.completion.chunk",
                    "created": 0,
                    "model": payload.get("model") or "local-only",
                    "choices": [{"index": 0, "delta": {"role": "assistant", "content": out}, "finish_reason": None}],
                }
                end = {
                    "id": response_id,
                    "object": "chat.completion.chunk",
                    "created": 0,
                    "model": payload.get("model") or "local-only",
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                }
                chunks = [f"data: {json.dumps(msg, ensure_ascii=False)}\n\n".encode(),
                          f"data: {json.dumps(end)}\n\n".encode(),
                          b"data: [DONE]\n\n"]
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                for c in chunks:
                    self.wfile.write(c)
                    self.wfile.flush()
                self.close_connection = True
            else:
                self.send_json({
                    "id": response_id,
                    "object": "chat.completion",
                    "created": 0,
                    "model": payload.get("model") or "local-only",
                    "choices": [{
                        "index": 0,
                        "message": {"role": "assistant", "content": out},
                        "finish_reason": "stop",
                    }],
                    "usage": {
                        "prompt_tokens": max(1, len(source) // 4),
                        "completion_tokens": max(1, len(out) // 4),
                        "total_tokens": max(2, len(source) // 4 + len(out) // 4),
                    },
                })
        except Exception as exc:
            self.send_json({"error": {"message": str(exc), "type": type(exc).__name__}}, 500)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 18111), Handler)
    print("LOCAL_MOCK_BOUND", server.server_address, flush=True)
    server.serve_forever()
