"""Mock LLM provider: streaming, finite capacity, token rate limits, chaos knobs.

Behaves like a hosted LLM API closely enough to practise SRE on it, with no key
and no network. Everything is stdlib so the lab runs on any laptop.

Endpoints
  POST /v1/chat/completions   SSE stream of tokens (body: model, messages, max_tokens)
  POST /admin/chaos           set fault injection state (JSON, see Chaos)
  GET  /admin/stats           counters used by lab.py
  GET  /healthz

Realism notes
  * Capacity is a fixed number of decode slots per model. Requests beyond it
    wait in a queue, so time-to-first-token (TTFT) grows with load: that queue
    is what produces the "knee" in Part D.
  * Each API key has an input-tokens-per-minute (ITPM) bucket, as hosted
    providers do. Over the limit the provider answers 429 with `retry-after`.
  * Chaos can raise error rate, stretch latency, add a slow tail, or take a
    model fully down.
"""
from __future__ import annotations

import json
import random
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODELS = {
    # name: (decode slots, base TTFT s, time per output token s, $ per 1K out tokens)
    "main-large": (6, 0.12, 0.008, 0.015),
    "fallback-small": (12, 0.05, 0.004, 0.002),
}
ITPM_PER_KEY = 60_000  # input tokens per minute per API key


@dataclass
class Chaos:
    error_rate: float = 0.0        # share of requests answered 503
    latency_mult: float = 1.0      # multiplies TTFT
    slow_tail_p: float = 0.0       # share of requests that take 8x longer to first token
    down_models: list = field(default_factory=list)  # models answering 503 always
    itpm_override: int | None = None


class Bucket:
    def __init__(self, per_minute: int):
        self.limit = per_minute
        self.capacity = per_minute / 6.0  # burst = 10 s worth of tokens
        self.tokens = self.capacity
        self.rate = per_minute / 60.0
        self.ts = time.monotonic()
        self.lock = threading.Lock()

    def take(self, n: int) -> float:
        """Take n tokens; return 0 if allowed, else seconds until enough refill."""
        with self.lock:
            now = time.monotonic()
            self.tokens = min(self.capacity, self.tokens + (now - self.ts) * self.rate)
            self.ts = now
            if self.tokens >= n:
                self.tokens -= n
                return 0.0
            return (n - self.tokens) / self.rate


class Provider:
    def __init__(self, seed: int = 25):
        self.rng = random.Random(seed)
        self.rng_lock = threading.Lock()
        self.chaos = Chaos()
        self.slots = {m: threading.BoundedSemaphore(v[0]) for m, v in MODELS.items()}
        self.buckets: dict[str, Bucket] = {}
        self.blk = threading.Lock()
        self.stats = {"requests": 0, "ok": 0, "e429": 0, "e503": 0, "by_model": {}}
        self.slk = threading.Lock()

    def rand(self) -> float:
        with self.rng_lock:
            return self.rng.random()

    def bump(self, key: str, model: str | None = None):
        with self.slk:
            self.stats[key] += 1
            if model:
                self.stats["by_model"][model] = self.stats["by_model"].get(model, 0) + 1

    def bucket(self, api_key: str) -> Bucket:
        with self.blk:
            limit = self.chaos.itpm_override or ITPM_PER_KEY
            b = self.buckets.get(api_key)
            if b is None or b.limit != limit:
                b = self.buckets[api_key] = Bucket(limit)
            return b


def _input_tokens(messages) -> int:
    text = " ".join(str(m.get("content", "")) for m in messages if isinstance(m, dict))
    return max(1, len(text) // 4)


def make_handler(p: Provider):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):  # keep lab output clean
            pass

        def _json(self, code: int, obj, headers=None):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            n = int(self.headers.get("content-length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def do_GET(self):
            if self.path == "/healthz":
                return self._json(200, {"ok": True})
            if self.path == "/admin/stats":
                with p.slk:
                    return self._json(200, json.loads(json.dumps(p.stats)))
            self._json(404, {"error": "not found"})

        def do_POST(self):
            if self.path == "/admin/chaos":
                d = self._body()
                p.chaos = Chaos(**{k: v for k, v in d.items() if k in Chaos.__dataclass_fields__})
                return self._json(200, {"chaos": p.chaos.__dict__})
            if self.path == "/admin/reset":
                with p.slk:
                    p.stats = {"requests": 0, "ok": 0, "e429": 0, "e503": 0, "by_model": {}}
                with p.blk:
                    p.buckets.clear()
                p.chaos = Chaos()
                return self._json(200, {"ok": True})
            if self.path != "/v1/chat/completions":
                return self._json(404, {"error": "not found"})

            req = self._body()
            model = req.get("model", "main-large")
            api_key = self.headers.get("x-api-key", "anon")
            p.bump("requests", model)
            if model not in MODELS:
                return self._json(400, {"error": f"unknown model {model}"})
            c = p.chaos
            if model in c.down_models or p.rand() < c.error_rate:
                p.bump("e503")
                return self._json(503, {"error": "overloaded"})
            n_in = _input_tokens(req.get("messages", []))
            wait = p.bucket(api_key).take(n_in)
            if wait > 0:
                p.bump("e429")
                return self._json(429, {"error": "rate_limited"},
                                  {"retry-after": f"{max(1, round(wait))}"})

            slots, ttft, tpot, _ = MODELS[model]
            n_out = int(req.get("max_tokens", 32))
            with p.slots[model]:  # queue here when all decode slots are busy
                first = ttft * c.latency_mult * (0.7 + 0.6 * p.rand())
                if p.rand() < c.slow_tail_p:
                    first *= 8
                time.sleep(first)
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("x-input-tokens", str(n_in))
                self.end_headers()
                try:
                    for i in range(n_out):
                        if i:
                            time.sleep(tpot)
                        self.wfile.write(f"data: {json.dumps({'t': i})}\n\n".encode())
                        self.wfile.flush()
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    return
            p.bump("ok")
            self.close_connection = True

    return H


class Server(ThreadingHTTPServer):
    request_queue_size = 512  # default backlog of 5 drops connections under bursty load
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass  # client hung up mid-stream; counted by the caller, not worth a traceback


def serve(port: int = 0, seed: int = 25):
    p = Provider(seed)
    srv = Server(("127.0.0.1", port), make_handler(p))
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, p


if __name__ == "__main__":
    s, _ = serve(9100)
    print("mock provider on http://127.0.0.1:9100  (Ctrl+C to stop)")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        s.shutdown()
