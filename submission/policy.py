"""Gateway reliability policy — THIS is the file you edit (Parts B and C).

The frozen gateway (vlab/gateway.py) imports this module and calls the hooks
below on every request. The starter version runs, but it is naive on purpose:
no retry, no circuit breaker, no per-tenant limit, no load shedding. Measure
it first (`make baseline`, `make chaos`), then improve one hook at a time and
measure again. Keep every change you can justify with a number.

Rules: standard library only; do not import from vlab/; keep hook signatures.
"""
from __future__ import annotations

import random
import threading
import time

# --------------------------------------------------------------------------
# Tunables. The lab reads these; justify each value in REPORT.md.
# --------------------------------------------------------------------------
CONFIG = {'primary_model': 'main-large', 'fallback_model': 'fallback-small', 'max_attempts': 2, 'request_timeout_s': 2.0, 'max_inflight': 1000, 'tenant_rate_per_s': 1000.0, 'tenant_burst': 1000, 'breaker_failure_threshold': 3, 'breaker_reset_s': 2.0}


# --------------------------------------------------------------------------
# B1 · Retry with backoff
# --------------------------------------------------------------------------
def backoff_delay(attempt: int, retry_after_s: float | None, rng: random.Random) -> float:
    # The gateway cannot cancel a retry from this hook. Do not truncate a
    # provider-mandated delay; 429 is therefore not retried by is_retryable.
    delay = rng.uniform(0.0, min(0.2, 0.05 * 2 ** min(max(attempt - 1, 0), 8)))
    return max(delay, retry_after_s or 0.0)


def is_retryable(status: int) -> bool:
    return status in (500, 502, 503, 504)


# --------------------------------------------------------------------------
# B2 · Circuit breaker (one instance per model)
# --------------------------------------------------------------------------
class CircuitBreaker:
    def __init__(self, failure_threshold: int, reset_s: float):
        self.failure_threshold = max(1, failure_threshold)
        self.reset_s = max(0.0, reset_s)
        self.state = "closed"
        self.failures = 0
        self.opened_at = 0.0
        self.lock = threading.Lock()
        self._generation = 0
        self._permit = threading.local()

    def allow(self) -> bool:
        with self.lock:
            if self.state == "open":
                if time.monotonic() - self.opened_at < self.reset_s:
                    return False
                self.state = "half-open"
                self._generation += 1
            elif self.state == "half-open":
                return False
            self._permit.generation = self._generation
            return True

    def _open(self) -> None:
        self.state = "open"
        self.opened_at = time.monotonic()
        self._generation += 1

    def record(self, success: bool) -> None:
        with self.lock:
            # Ignore late completions from requests admitted before a trip.
            generation = getattr(self._permit, "generation", self._generation)
            if generation != self._generation or self.state == "open":
                return
            if self.state == "half-open":
                if success:
                    self.state = "closed"
                    self.failures = 0
                    self._generation += 1
                else:
                    self._open()
                return
            if success:
                self.failures = 0
            else:
                self.failures += 1
                if self.failures >= self.failure_threshold:
                    self._open()


# --------------------------------------------------------------------------
# C1 · Per-tenant token bucket
# --------------------------------------------------------------------------
class TokenBucket:
    """Requests-per-second limit for one tenant. The starter allows everything.
    TODO: refill `rate_per_s` tokens per second up to `burst`; take one per
    request; must be thread-safe (the gateway is multi-threaded)."""

    def __init__(self, rate_per_s: float, burst: int):
        self.rate_per_s = rate_per_s
        self.burst = burst
        self.lock = threading.Lock()

    def allow(self) -> bool:
        return True


# --------------------------------------------------------------------------
# C2 · Admission control / load shedding
# --------------------------------------------------------------------------
def should_shed(inflight: int, recent_p95_ttft_ms: float | None) -> bool:
    """Called before a request is admitted. Return True to answer 503 now
    (fast failure) instead of queueing a request that will miss the SLO anyway.
    `inflight` = requests currently inside the gateway; `recent_p95_ttft_ms` =
    p95 TTFT of the last ~50 completed requests (None until enough data).
    TODO: shed on CONFIG["max_inflight"] and/or on latency."""
    return False


def now() -> float:
    return time.monotonic()
