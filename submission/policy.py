"""Reliability policy for the local AI gateway; stdlib only."""
from __future__ import annotations

import random
import threading
import time

CONFIG = {
    "primary_model": "main-large",
    "fallback_model": "fallback-small",
    "max_attempts": 2,
    "request_timeout_s": 2.0,
    "max_inflight": 12,  # Six decode slots plus a bounded waiting population.
    "tenant_rate_per_s": 9.5,  # About 14.5 rps with a normal 5-rps tenant.
    "tenant_burst": 14,  # Measured burst headroom; admission still caps concurrency.
    "breaker_failure_threshold": 3,
    "breaker_reset_s": 2.0,
}


def backoff_delay(attempt: int, retry_after_s: float | None, rng: random.Random) -> float:
    # The gateway cannot cancel a retry from this hook. Do not truncate a
    # provider-mandated delay; 429 is therefore not retried by is_retryable.
    delay = rng.uniform(0.0, min(0.2, 0.05 * 2 ** min(max(attempt - 1, 0), 8)))
    return max(delay, retry_after_s or 0.0)


def is_retryable(status: int) -> bool:
    return status in (500, 502, 503, 504)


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


class TokenBucket:
    def __init__(self, rate_per_s: float, burst: int):
        self.rate_per_s = max(0.0, rate_per_s)
        self.burst = max(0, burst)
        self.tokens = float(self.burst)
        self.updated_at = time.monotonic()
        self.lock = threading.Lock()

    def allow(self) -> bool:
        with self.lock:
            current = time.monotonic()
            self.tokens = min(float(self.burst), self.tokens +
                              (current - self.updated_at) * self.rate_per_s)
            self.updated_at = current
            if self.tokens < 1.0:
                return False
            self.tokens -= 1.0
            return True


def should_shed(inflight: int, recent_p95_ttft_ms: float | None) -> bool:
    cap = CONFIG["max_inflight"]
    # Only tighten admission when both saturation and a degraded recent tail
    # are present, so stale latency alone cannot block recovery.
    if recent_p95_ttft_ms is not None and recent_p95_ttft_ms >= 800:
        cap = max(1, int(cap * 0.75))
    return inflight >= cap


def now() -> float:
    return time.monotonic()
