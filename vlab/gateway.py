"""AI gateway (frozen). Sits between tenants and the mock provider.

Per request:  auth -> tenant token bucket -> load shedding -> concurrency count
-> circuit breaker -> provider call with retry/backoff -> fallback model.
Every decision is delegated to hooks in submission/policy.py, so the same
gateway can be graded with the starter policy and with yours.

Each request emits one JSON log record (correlation id, tenant, status, model,
attempts, TTFT/TPOT) and one span whose attribute names follow the
OpenTelemetry GenAI semantic conventions. Those conventions are still in
Development status, so the version used here is pinned in GENAI_SEMCONV.

TTFT is measured as the client would see it: from the moment the gateway
receives the request to the first token, so queueing, retries and backoff all
count against it.
"""
from __future__ import annotations

import http.client
import importlib.util
import json
import random
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler

from vlab.provider import Server

GENAI_SEMCONV = "open-telemetry/semantic-conventions-genai v0.1.0"
API_KEYS = {"key-shop": "shop", "key-bank": "bank", "key-batch": "batch", "key-noisy": "noisy"}


def load_policy(path: str):
    spec = importlib.util.spec_from_file_location("student_policy", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def pct(xs, q):
    if not xs:
        return None
    s = sorted(xs)
    return s[min(len(s) - 1, int(q * len(s)))]


class Gateway:
    def __init__(self, provider_port: int, policy, seed: int = 25):
        self.pp = provider_port
        self.pol = policy
        self.cfg = policy.CONFIG
        self.rng = random.Random(seed)
        self.rlock = threading.Lock()
        self.lock = threading.Lock()
        self.inflight = 0
        self.recent_ttft = deque(maxlen=50)
        self.buckets: dict = {}
        self.breakers: dict = {}
        self.logs: list = []
        self.spans: list = []
        self.seq = 0

    def bucket(self, tenant):
        with self.lock:
            if tenant not in self.buckets:
                self.buckets[tenant] = self.pol.TokenBucket(
                    self.cfg["tenant_rate_per_s"], self.cfg["tenant_burst"])
            return self.buckets[tenant]

    def breaker(self, model):
        with self.lock:
            if model not in self.breakers:
                self.breakers[model] = self.pol.CircuitBreaker(
                    self.cfg["breaker_failure_threshold"], self.cfg["breaker_reset_s"])
            return self.breakers[model]

    def call_provider(self, model, body, api_key):
        """One provider call -> dict(status, first, last, n_out, n_in, retry_after)."""
        out = {"status": 504, "first": None, "last": None, "n_out": 0, "n_in": 0, "retry_after": None}
        conn = http.client.HTTPConnection("127.0.0.1", self.pp, timeout=float(self.cfg["request_timeout_s"]))
        try:
            conn.request("POST", "/v1/chat/completions", json.dumps({**body, "model": model}).encode(),
                         {"content-type": "application/json", "x-api-key": api_key})
            r = conn.getresponse()
            out["status"] = r.status
            if r.status != 200:
                ra = r.getheader("retry-after")
                out["retry_after"] = float(ra) if ra else None
                r.read()
                return out
            out["n_in"] = int(r.getheader("x-input-tokens") or 0)
            for raw in r:
                line = raw.strip()
                if not line.startswith(b"data:"):
                    continue
                if line.endswith(b"[DONE]"):
                    break
                t = time.monotonic()
                if out["first"] is None:
                    out["first"] = t
                out["last"] = t
                out["n_out"] += 1
            if out["first"] is None:
                out["status"] = 502
            return out
        except (OSError, http.client.HTTPException):
            out["status"] = 504
            return out
        finally:
            conn.close()

    def handle(self, api_key: str, body: dict) -> dict:
        t0 = time.monotonic()
        with self.lock:
            self.seq += 1
            cid = f"{self.seq:06d}-{self.rng.getrandbits(32):08x}"
        tenant = API_KEYS.get(api_key)
        rec = {"correlation_id": cid, "tenant": tenant, "status": None, "reason": None,
               "model": None, "fallback": False, "attempts": 0, "ttft_ms": None,
               "tpot_ms": None, "total_ms": None, "input_tokens": 0, "output_tokens": 0}
        if tenant is None:
            rec.update(status=401, reason="bad_api_key")
            return self._finish(rec, t0)
        if not self.bucket(tenant).allow():
            rec.update(status=429, reason="tenant_rate_limit")
            return self._finish(rec, t0)
        with self.lock:
            inflight = self.inflight
            recent = list(self.recent_ttft)
        if self.pol.should_shed(inflight, pct(recent, 0.95) if len(recent) >= 20 else None):
            rec.update(status=503, reason="shed")
            return self._finish(rec, t0)
        with self.lock:
            self.inflight += 1
        try:
            models = [self.cfg["primary_model"]]
            if self.cfg.get("fallback_model"):
                models.append(self.cfg["fallback_model"])
            last_status = 503
            for mi, model in enumerate(models):
                br = self.breaker(model)
                if not br.allow():
                    rec["reason"] = "breaker_open"
                    continue
                ra = None
                for attempt in range(max(1, int(self.cfg["max_attempts"]))):
                    if attempt:
                        with self.rlock:
                            d = float(self.pol.backoff_delay(attempt, ra, self.rng))
                        time.sleep(min(max(d, 0.0), 30.0))
                    rec["attempts"] += 1
                    res = self.call_provider(model, body, api_key)
                    last_status, ra = res["status"], res["retry_after"]
                    br.record(last_status == 200)
                    if last_status == 200:
                        rec.update(status=200, reason=None, model=model, fallback=mi > 0,
                                   input_tokens=res["n_in"], output_tokens=res["n_out"])
                        rec["ttft_ms"] = round((res["first"] - t0) * 1000, 1)
                        if res["n_out"] > 1:
                            rec["tpot_ms"] = round((res["last"] - res["first"]) * 1000 / (res["n_out"] - 1), 2)
                        with self.lock:
                            self.recent_ttft.append(rec["ttft_ms"])
                        return self._finish(rec, t0)
                    if not self.pol.is_retryable(last_status):
                        break
            rec.update(status=last_status if last_status in (429, 503, 504) else 502,
                       reason=rec["reason"] or f"provider_{last_status}")
            return self._finish(rec, t0)
        finally:
            with self.lock:
                self.inflight -= 1

    def _finish(self, rec, t0):
        rec["total_ms"] = round((time.monotonic() - t0) * 1000, 1)
        span = {
            "name": f"chat {rec['model'] or self.cfg['primary_model']}",
            "trace_id": rec["correlation_id"],
            "duration_ms": rec["total_ms"],
            "status": "OK" if rec["status"] == 200 else "ERROR",
            "attributes": {
                "gen_ai.operation.name": "chat",
                "gen_ai.provider.name": "mock",
                "gen_ai.request.model": self.cfg["primary_model"],
                "gen_ai.response.model": rec["model"],
                "gen_ai.usage.input_tokens": rec["input_tokens"],
                "gen_ai.usage.output_tokens": rec["output_tokens"],
                "http.response.status_code": rec["status"],
                "app.tenant": rec["tenant"],
                "app.attempts": rec["attempts"],
            },
        }
        with self.lock:
            self.logs.append(rec)
            self.spans.append(span)
        return rec


def serve(provider_port: int, policy, port: int = 0, seed: int = 25):
    gw = Gateway(provider_port, policy, seed)
    draining = threading.Event()

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _json(self, code, obj):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            if self.path == "/healthz":   # liveness: process is up
                return self._json(200, {"ok": True})
            if self.path == "/readyz":    # readiness: stop routing here while draining
                return self._json(503 if draining.is_set() else 200, {"ready": not draining.is_set()})
            self._json(404, {"error": "not found"})

        def do_POST(self):
            if self.path != "/chat":
                return self._json(404, {"error": "not found"})
            n = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            rec = gw.handle(self.headers.get("x-api-key", ""), body)
            self._json(rec["status"], rec)

    srv = Server(("127.0.0.1", port), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, gw, draining
