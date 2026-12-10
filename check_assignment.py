#!/usr/bin/env python3
"""Script chấm bài tập OpenTelemetry + Jaeger (xem ASSIGNMENT.md, RUBRIC.md).

Chỉ dùng thư viện chuẩn của Python 3.10+. Cách chạy (khi hệ thống của bài nộp đang chạy):

    python check_assignment.py
    python check_assignment.py --compose opentelemetry/submission/docker-compose.yml --json ket-qua.json

Script tự gửi traffic tới agent (mỗi request mang header `traceparent` với trace ID riêng),
đọc trace từ Jaeger, đọc metrics từ Prometheus và API Monitor của Jaeger, rồi in điểm từng tiêu chí.
"""
from __future__ import annotations

import argparse
import http.client
import json
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

PII_EMAIL = "nguyen.van.a.test@example.com"
PII_PHONE = "0912345678"

AGENT_SERVICE = "ai-agent-service"
TOOL_SERVICE = "weather-tool-service"

# http_get(url) -> (HTTP status, JSON body hoặc None). Status 0 = lỗi kết nối.
HttpGet = Callable[[str], "tuple[int, dict | None]"]


# ============================================================ mô hình span

@dataclass
class Span:
    span_id: str
    parent_id: str | None
    service: str
    name: str
    kind: str                       # "server" | "client" | "internal" | "producer" | "consumer" | ""
    is_error: bool
    attributes: dict[str, str] = field(default_factory=dict)
    events: list[dict[str, str]] = field(default_factory=list)


@dataclass
class Trace:
    trace_id: str
    spans: list[Span]

    def services(self) -> set[str]:
        return {s.service for s in self.spans}

    def by_id(self) -> dict[str, Span]:
        return {s.span_id: s for s in self.spans}

    def children(self, span_id: str) -> list[Span]:
        return [s for s in self.spans if s.parent_id == span_id]

    def ancestors(self, span: Span) -> list[Span]:
        """Từ cha trực tiếp lên tới span gốc."""
        index, chain, seen = self.by_id(), [], {span.span_id}
        cur = span
        while cur.parent_id and cur.parent_id in index and cur.parent_id not in seen:
            cur = index[cur.parent_id]
            seen.add(cur.span_id)
            chain.append(cur)
        return chain

    def all_text(self) -> str:
        """Toàn bộ tên span, attribute và event — để dò PII."""
        parts = []
        for s in self.spans:
            parts.append(s.name)
            parts.extend(f"{k}={v}" for k, v in s.attributes.items())
            for e in s.events:
                parts.extend(f"{k}={v}" for k, v in e.items())
        return "\n".join(parts)


def _as_str(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def parse_jaeger_trace(payload: dict | None) -> Trace | None:
    """Đọc JSON của `GET /api/traces/{id}` (Jaeger v1/v2). Trả None nếu không có dữ liệu."""
    data = (payload or {}).get("data") or []
    if not data or not data[0].get("spans"):
        return None
    raw = data[0]
    services = {pid: p.get("serviceName", "") for pid, p in (raw.get("processes") or {}).items()}
    span_ids = {s["spanID"] for s in raw["spans"]}
    spans = []
    for s in raw["spans"]:
        tags = {t["key"]: _as_str(t.get("value")) for t in s.get("tags") or []}
        parent = next((r["spanID"] for r in s.get("references") or []
                       if r.get("refType") == "CHILD_OF" and r.get("spanID") in span_ids), None)
        events = [{f["key"]: _as_str(f.get("value")) for f in log.get("fields") or []}
                  for log in s.get("logs") or []]
        spans.append(Span(
            span_id=s["spanID"],
            parent_id=parent,
            service=services.get(s.get("processID"), ""),
            name=s.get("operationName", ""),
            kind=tags.get("span.kind", "").lower(),
            is_error=tags.get("error") == "true" or tags.get("otel.status_code", "").upper() == "ERROR",
            attributes=tags,
            events=events,
        ))
    return Trace(trace_id=raw.get("traceID", ""), spans=spans)


# ============================================================ HTTP

def http_get_json(url: str, timeout: float = 10.0) -> tuple[int, dict | None]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"null")
        except ValueError:
            return e.code, None
    except (OSError, ValueError, http.client.HTTPException):
        return 0, None


def make_traceparent() -> tuple[str, str]:
    """(trace_id, header W3C traceparent) với cờ sampled = 01."""
    trace_id = secrets.token_hex(16)
    return trace_id, f"00-{trace_id}-{secrets.token_hex(8)}-01"


def send_chat(base_url: str, query: str, fault: str | None, traceparent: str, timeout: float = 15.0) -> int:
    """Gửi POST /chat. Trả HTTP status; 0 nếu không kết nối được hoặc kết nối bị ngắt."""
    body = json.dumps({"query": query, "fault": fault}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat", data=body, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "traceparent": traceparent},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except (OSError, ValueError, http.client.HTTPException):
        return 0


def wait_healthy(base_url: str, wait_s: float = 60.0) -> bool:
    """True khi agent trả về bất kỳ mã HTTP nào ở /health (kể cả 404)."""
    end = time.monotonic() + wait_s
    while True:
        status, _ = http_get_json(f"{base_url.rstrip('/')}/health", timeout=3)
        if status:
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(1)


def fetch_services(jaeger_url: str, http_get: HttpGet | None = None) -> set[str]:
    """Danh sách service Jaeger đã nhận trace. Jaeger v2: /api/v3/services; Jaeger v1: /api/services."""
    get = http_get or http_get_json
    base = jaeger_url.rstrip("/")
    for path, key in (("/api/v3/services", "services"), ("/api/services", "data")):
        status, body = get(base + path)
        if status == 200 and isinstance(body, dict) and isinstance(body.get(key), list):
            return set(body[key])
    return set()


def fetch_trace(jaeger_url: str, trace_id: str, wait_s: float = 30.0,
                http_get: HttpGet | None = None, interval_s: float = 2.0, settle: bool = False) -> Trace | None:
    """Đọc trace từ Jaeger, gọi lại tới khi có hoặc hết wait_s (span tới Jaeger theo lô, có độ trễ).

    settle=True: sau khi thấy trace, đọc lại tới khi số span không đổi giữa 2 lần đọc liên tiếp
    (span của mỗi service tới theo lô riêng, lần đầu có thể mới thấy một phần trace).
    Hết wait_s thì trả bản mới nhất đã đọc được.
    """
    get = http_get or http_get_json
    end = time.monotonic() + wait_s
    latest: Trace | None = None
    while True:
        status, body = get(f"{jaeger_url.rstrip('/')}/api/traces/{trace_id}")
        parsed = parse_jaeger_trace(body) if status == 200 else None
        if parsed is not None:
            if not settle or (latest is not None and len(parsed.spans) == len(latest.spans)):
                return parsed
            latest = parsed
        if time.monotonic() >= end:
            return latest
        time.sleep(interval_s)


# ============================================================ kết quả chấm

@dataclass
class Result:
    id: str
    title: str
    max_points: int
    points: int | None          # None = CHẤM TAY
    mode: str                   # "auto" | "suggest" | "manual"
    evidence: str = "ok"
    trace_ids: list[str] = field(default_factory=list)


@dataclass
class Run:
    scenario: str               # "normal" | "tool_error" | "tool_timeout" | "llm_error" | "pii"
    trace_id: str
    status: int
    trace: Trace | None


LLM_OPERATIONS = {"chat", "text_completion", "generate_content"}
GENAI_REQUIRED = ("gen_ai.operation.name", "gen_ai.request.model",
                  "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens")
GENAI_PROVIDER = ("gen_ai.provider.name", "gen_ai.system")
GENAI_DEPRECATED_PREFIXES = ("gen_ai.prompt", "gen_ai.completion")


def is_llm_span(span: Span) -> bool:
    """Span gọi model. Có gen_ai.operation.name thì dựa vào nó (invoke_agent, execute_tool… không phải LLM);
    không có thì dựa vào gen_ai.request.model."""
    operation = span.attributes.get("gen_ai.operation.name")
    if operation is not None:
        return operation in LLM_OPERATIONS
    return "gen_ai.request.model" in span.attributes


def has_exception_event(span: Span) -> bool:
    return any("exception.type" in e or e.get("event") == "exception" for e in span.events)


def _first(attrs: dict[str, str], *keys: str) -> str | None:
    return next((attrs[k] for k in keys if k in attrs), None)


def _traced(runs: list[Run], scenario: str) -> list[Run]:
    return [r for r in runs if r.scenario == scenario and r.trace is not None]


def _best(results: list[Result], fallback: Result) -> Result:
    return max(results, key=lambda r: r.points or 0) if results else fallback


# ---------------------------------------------------------------- Phần 1

def check_p1_services(services: set[str]) -> Result:
    found = {AGENT_SERVICE, TOOL_SERVICE} & services
    points = {2: 5, 1: 2}.get(len(found), 0)
    missing = {AGENT_SERVICE, TOOL_SERVICE} - services
    return Result("P1.1", "Đủ 2 service trong Jaeger, đúng tên", 5, points, "auto",
                  "ok" if not missing else f"thiếu service: {', '.join(sorted(missing))}")


def _tool_linked_to_agent(trace: Trace) -> bool:
    for span in trace.spans:
        if span.service == TOOL_SERVICE and span.kind == "server":
            if any(a.service == AGENT_SERVICE and a.kind == "client" for a in trace.ancestors(span)):
                return True
    return False


def check_p1_propagation(runs: list[Run], tool_has_traces: bool) -> Result:
    normal = [r for r in runs if r.scenario == "normal"]
    linked = [r for r in normal if r.trace and _tool_linked_to_agent(r.trace)]
    title = "Một request tạo một trace xuyên 2 service (SERVER của tool là con của CLIENT bên agent)"
    if normal and len(linked) / len(normal) >= 0.8:
        return Result("P1.2", title, 12, 12, "auto", f"{len(linked)}/{len(normal)} trace nối liền",
                      [r.trace_id for r in linked[:3]])
    if tool_has_traces:
        return Result("P1.2", title, 12, 4, "auto",
                      f"tool có trace riêng nhưng chỉ {len(linked)}/{len(normal)} trace của agent nối sang tool",
                      [r.trace_id for r in normal[:3]])
    return Result("P1.2", title, 12, 0, "auto", "không tìm thấy span của tool trong trace nào",
                  [r.trace_id for r in normal[:3]])


def check_p1_span_kinds(runs: list[Run]) -> Result:
    title = "Span CLIENT/SERVER đúng span.kind và có attribute HTTP"
    candidates = [(0, "không có trace của request bình thường", [])]
    for r in _traced(runs, "normal"):
        clients = [s for s in r.trace.spans if s.service == AGENT_SERVICE and s.kind == "client"]
        servers = [s for s in r.trace.spans if s.service == TOOL_SERVICE and s.kind == "server"]
        if not (clients and servers):
            cand = (0, "thiếu span CLIENT bên agent hoặc span SERVER bên tool", [r.trace_id])
        elif (any(_first(c.attributes, "http.request.method", "http.method")
                  and _first(c.attributes, "url.full", "http.url") for c in clients)
              and any(_first(s.attributes, "http.response.status_code", "http.status_code") for s in servers)):
            cand = (4, "ok", [r.trace_id])
        else:
            cand = (2, "đúng span.kind nhưng thiếu method/url (CLIENT) hoặc status code (SERVER)", [r.trace_id])
        candidates.append(cand)
    # Có trace thì bỏ ứng viên mặc định "không có trace"; lấy ứng viên điểm cao nhất.
    best = max(candidates[1:] or candidates, key=lambda c: c[0])
    return Result("P1.3", title, 4, best[0], "auto", best[1], best[2])


# ---------------------------------------------------------------- Phần 2

def _score_tool_error(run: Run) -> Result:
    points, notes = 0, []
    if run.status == 503:
        points += 2
    else:
        notes.append(f"status {run.status} (cần 503)")
    t = run.trace
    if t is None:
        notes.append("không tìm thấy trace")
    else:
        servers = [s for s in t.spans if s.service == TOOL_SERVICE and s.kind == "server"]
        if len(servers) == 3:
            points += 3
        else:
            notes.append(f"{len(servers)} span SERVER của tool (cần đúng 3)")
        resend = sorted(s.attributes["http.request.resend_count"] for s in t.spans
                        if s.service == AGENT_SERVICE and s.kind == "client"
                        and "http.request.resend_count" in s.attributes)
        if {"1", "2"} <= set(resend):
            points += 2
        else:
            notes.append(f"http.request.resend_count = {resend or 'không có'} (cần 1, 2)")
        if servers and all(s.is_error for s in servers):
            points += 2
        else:
            notes.append("span lỗi của tool không có status ERROR")
    return Result("P2.1", "tool_error: 503, đúng 3 lần gọi tool, resend_count, status ERROR", 9, points,
                  "auto", "; ".join(notes) or "ok", [run.trace_id])


def check_p2_tool_error(runs: list[Run]) -> Result:
    return _best([_score_tool_error(r) for r in runs if r.scenario == "tool_error"],
                 Result("P2.1", "tool_error", 9, 0, "auto", "không có request tool_error"))


def _score_timeout(run: Run) -> Result:
    points, notes = 0, []
    if run.status == 504:
        points += 2
    else:
        notes.append(f"status {run.status} (cần 504)")
    # Không tính span SERVER của agent: app crash (500) cũng tạo exception ở đó.
    if run.trace and any(s.is_error and has_exception_event(s)
                         and not (s.service == AGENT_SERVICE and s.kind == "server") for s in run.trace.spans):
        points += 4
    else:
        notes.append("không có span ERROR kèm exception event" if run.trace else "không tìm thấy trace")
    return Result("P2.2", "tool_timeout: 504, span ERROR kèm exception event", 6, points, "auto",
                  "; ".join(notes) or "ok", [run.trace_id])


def check_p2_timeout(runs: list[Run]) -> Result:
    return _best([_score_timeout(r) for r in runs if r.scenario == "tool_timeout"],
                 Result("P2.2", "tool_timeout", 6, 0, "auto", "không có request tool_timeout"))


def _score_llm_error(run: Run) -> Result:
    points, notes = 0, []
    if run.status == 502:
        points += 1
    else:
        notes.append(f"status {run.status} (cần 502)")
    llm = [s for s in run.trace.spans if is_llm_span(s)] if run.trace else []
    if any(s.is_error for s in llm):
        points += 2
    else:
        notes.append("span LLM không có status ERROR" if llm else "không có span LLM")
    if any(s.is_error and has_exception_event(s) for s in llm):
        points += 2
    else:
        notes.append("span LLM không có exception event")
    return Result("P2.3", "llm_error: 502, span LLM có status ERROR và exception event", 5, points, "auto",
                  "; ".join(notes) or "ok", [run.trace_id])


def check_p2_llm_error(runs: list[Run]) -> Result:
    return _best([_score_llm_error(r) for r in runs if r.scenario == "llm_error"],
                 Result("P2.3", "llm_error", 5, 0, "auto", "không có request llm_error"))


def check_p2_normal_clean(runs: list[Run]) -> Result:
    title = "Request bình thường không có span ERROR; retry có backoff + jitter + trần (đọc code)"
    normal = [r for r in runs if r.scenario == "normal"]
    bad = [r for r in normal if r.trace is None or not any(is_llm_span(s) for s in r.trace.spans)
           or any(s.is_error for s in r.trace.spans)]
    if normal and not bad:
        return Result("P2.4", title, 5, 5, "suggest", "trace sạch — người chấm kiểm tra code retry",
                      [normal[0].trace_id])
    return Result("P2.4", title, 5, 0, "suggest",
                  f"{len(bad)}/{len(normal)} request bình thường thiếu trace, thiếu span LLM hoặc có span ERROR",
                  [r.trace_id for r in bad[:3]])


# ---------------------------------------------------------------- Phần 3

def check_p3_semconv(runs: list[Run]) -> Result:
    title = "Span LLM theo GenAI semantic conventions hiện hành"
    traced = _traced(runs, "normal")
    llm = [s for r in traced for s in r.trace.spans if is_llm_span(s)]
    if not llm:
        return Result("P3.2", title, 7, 0, "auto", "không tìm thấy span LLM (cần gen_ai.request.model)",
                      [r.trace_id for r in traced[:1]])
    missing = sorted({k for s in llm for k in GENAI_REQUIRED if k not in s.attributes}
                     | ({"gen_ai.provider.name"} if any(not _first(s.attributes, *GENAI_PROVIDER) for s in llm)
                        else set()))
    deprecated = sorted({k for r in traced for s in r.trace.spans for k in s.attributes
                         if k.startswith(GENAI_DEPRECATED_PREFIXES)})
    ids = [traced[0].trace_id]
    if missing:
        return Result("P3.2", title, 7, 0, "auto", f"thiếu: {', '.join(missing)}", ids)
    if deprecated:
        return Result("P3.2", title, 7, 3, "auto", f"dùng tên đã bỏ: {', '.join(deprecated)}", ids)
    return Result("P3.2", title, 7, 7, "auto", "ok", ids)


def check_p3_pii(runs: list[Run]) -> Result:
    title = "Không lộ PII (email, số điện thoại) trong trace"
    traced = _traced(runs, "pii")
    if not traced:
        return Result("P3.3", title, 7, 0, "auto", "không tìm thấy trace của request có PII",
                      [r.trace_id for r in runs if r.scenario == "pii"][:1])
    leaked = [r for r in traced if PII_EMAIL in r.trace.all_text() or PII_PHONE in r.trace.all_text()]
    if leaked:
        return Result("P3.3", title, 7, 0, "auto", "trace chứa nguyên văn email/số điện thoại",
                      [r.trace_id for r in leaked])
    return Result("P3.3", title, 7, 7, "auto", "ok", [traced[0].trace_id])


# ---------------------------------------------------------------- Phần 4

def check_p4_compose(compose_text: str | None) -> Result:
    title = "Compose đủ app, tool, Collector, Prometheus, Jaeger; image pin version"
    if compose_text is None:
        return Result("P4.1", title, 5, 0, "suggest", "không đọc được docker-compose.yml")
    images = re.findall(r"^\s*image:\s*[\"']?([^\s\"'#]+)", compose_text, flags=re.MULTILINE)
    notes = []
    for label, needles in (("OTel Collector", ("opentelemetry-collector", "otelcol")),
                           ("Prometheus", ("prometheus",)), ("Jaeger", ("jaeger",))):
        if not any(n in img for img in images for n in needles):
            notes.append(f"thiếu image {label}")
    unpinned = [img for img in images
                if "@sha256:" not in img and (":" not in img.rsplit("/", 1)[-1] or img.endswith(":latest"))]
    if unpinned:
        notes.append(f"image chưa pin version: {', '.join(unpinned)}")
    return Result("P4.1", title, 5, 2 if notes else 5, "suggest", "; ".join(notes) or "ok")


def check_p4_prometheus(prom_url: str, http_get: HttpGet | None = None) -> Result:
    title = "Collector sinh RED metrics (spanmetrics), Prometheus scrape được"
    get = http_get or http_get_json
    base = prom_url.rstrip("/")
    status, body = get(f"{base}/api/v1/label/__name__/values")
    if status != 200 or not body:
        return Result("P4.2", title, 6, 0, "auto", f"không gọi được Prometheus ({status})")
    names = body.get("data") or []
    # Có thể có metric khác trùng mẫu (vd Prometheus tự scrape: prometheus_http_request_duration_seconds_bucket):
    # thử mọi ứng viên, ưu tiên tên của span metrics.
    def candidates(pred):
        found = [n for n in names if pred(n)]
        return sorted(found, key=lambda n: ("span_metrics" not in n, n))
    points, notes, used = 0, [], []
    for label, pred in (("calls", lambda n: n.endswith("calls_total") or n.endswith("_calls")),
                        ("duration", lambda n: "duration" in n and n.endswith("_bucket"))):
        names_for = candidates(pred)
        hit = None
        for name in names_for:
            query = urllib.parse.quote(f'{name}{{service_name="{AGENT_SERVICE}"}}')
            status, body = get(f"{base}/api/v1/query?query={query}")
            if status == 200 and body and (body.get("data") or {}).get("result"):
                hit = name
                break
        if hit:
            points += 3
            used.append(hit)
        elif names_for:
            notes.append(f"không metric {label} nào có series của {AGENT_SERVICE}")
        else:
            notes.append(f"không có metric {label}")
    return Result("P4.2", title, 6, points, "auto", "; ".join(notes) or f"ok ({', '.join(used)})")


def check_p4_jaeger_monitor(jaeger_url: str, http_get: HttpGet | None = None) -> Result:
    title = "API Monitor của Jaeger có dữ liệu calls, errors, latencies"
    get = http_get or http_get_json
    end_ms = int(time.time() * 1000)
    common = f"service={AGENT_SERVICE}&endTs={end_ms}&lookback=1800000&step=60000&ratePer=600000"
    points, notes = 0, []
    for name, path in (("calls", "calls?"), ("errors", "errors?"), ("latencies", "latencies?quantile=0.95&")):
        status, body = get(f"{jaeger_url.rstrip('/')}/api/metrics/{path}{common}")
        series = (body or {}).get("metrics") or [] if status == 200 else []
        if any(m.get("metricPoints") for m in series):
            points += 2
        else:
            notes.append(f"{name}: rỗng" if status == 200 else f"{name}: HTTP {status}")
    return Result("P4.3", title, 6, points, "auto", "; ".join(notes) or "ok")


# ---------------------------------------------------------------- chấm tay

def manual_results() -> list[Result]:
    return [
        Result("P1.4", "Truyền context bằng instrumentation/propagator W3C chuẩn", 4, None, "manual",
               "đọc code"),
        Result("P3.1", "Cấu hình qua OTEL_*; không ghi cứng endpoint; gửi trace qua Collector", 6, None,
               "manual", "đọc compose + code"),
        Result("P4.4", "Ảnh tab Monitor có số liệu, error rate > 0", 3, None, "manual", "xem ảnh"),
        Result("Q.1", "README: cách chạy, sơ đồ kiến trúc, 3 ảnh chụp", 5, None, "manual", "đọc README"),
        Result("Q.2", "Code gọn, không secret, chạy được từ clone sạch", 5, None, "manual", "đọc code"),
    ]


ORDER = ["P1.1", "P1.2", "P1.3", "P1.4", "P2.1", "P2.2", "P2.3", "P2.4",
         "P3.1", "P3.2", "P3.3", "P4.1", "P4.2", "P4.3", "P4.4", "Q.1", "Q.2"]


def grade(runs: list[Run], tool_has_traces: bool, compose_text: str | None, prom_url: str,
          jaeger_url: str, http_get: HttpGet | None = None, wait_metrics_s: float = 0,
          services: set[str] | None = None) -> list[Result]:
    # Hợp với service thấy trong trace của lần chạy này, phòng khi API services của Jaeger đổi/lỗi.
    services = (services or set()) | {s.service for r in runs if r.trace for s in r.trace.spans}
    results = [
        check_p1_services(services),
        check_p1_propagation(runs, tool_has_traces),
        check_p1_span_kinds(runs),
        check_p2_tool_error(runs),
        check_p2_timeout(runs),
        check_p2_llm_error(runs),
        check_p2_normal_clean(runs),
        check_p3_semconv(runs),
        check_p3_pii(runs),
        check_p4_compose(compose_text),
    ]
    # Metrics tới chậm (flush của spanmetrics + chu kỳ scrape): gọi lại tới khi đủ điểm hoặc hết giờ.
    end = time.monotonic() + wait_metrics_s
    while True:
        prom = check_p4_prometheus(prom_url, http_get)
        monitor = check_p4_jaeger_monitor(jaeger_url, http_get)
        if (prom.points == prom.max_points and monitor.points == monitor.max_points) or time.monotonic() >= end:
            break
        time.sleep(5)
    results += [prom, monitor] + manual_results()
    return sorted(results, key=lambda r: ORDER.index(r.id))


# ---------------------------------------------------------------- báo cáo

def totals(results: list[Result]) -> dict[str, int]:
    def s(mode, attr):
        return sum((getattr(r, attr) or 0) for r in results if r.mode == mode)
    return {"auto": s("auto", "points"), "auto_max": s("auto", "max_points"),
            "suggest": s("suggest", "points"), "suggest_max": s("suggest", "max_points"),
            "manual_max": s("manual", "max_points")}


def render_table(results: list[Result]) -> str:
    lines = [f"{'ID':<5} {'Điểm':<13} Tiêu chí", "-" * 100]
    for r in results:
        if r.mode == "manual":
            score = f"CHẤM TAY –/{r.max_points}"
        elif r.mode == "suggest":
            score = f"GỢI Ý {r.points}/{r.max_points}"
        else:
            score = f"{r.points}/{r.max_points}"
        lines.append(f"{r.id:<5} {score:<13} {r.title}")
        if r.mode != "auto" or r.points != r.max_points:
            lines.append(f"{'':<19}↳ {r.evidence}")
        if r.trace_ids:
            lines.append(f"{'':<19}↳ trace: {', '.join(r.trace_ids)}")
    t = totals(results)
    lines += ["-" * 100,
              f"Tự động: {t['auto']}/{t['auto_max']}   Gợi ý: {t['suggest']}/{t['suggest_max']}   "
              f"Chấm tay: còn {t['manual_max']} điểm   (tổng 100)"]
    return "\n".join(lines)


# ---------------------------------------------------------------- CLI

TRAFFIC = ([("normal", "Thời tiết Hà Nội hôm nay thế nào?", None)] * 20
           + [("tool_error", "Thời tiết Hà Nội?", "tool_error")] * 2
           + [("tool_timeout", "Thời tiết Hà Nội?", "tool_timeout")] * 2
           + [("llm_error", "Thời tiết Hà Nội?", "llm_error")] * 2
           + [("pii", f"Tôi là Nguyễn Văn A, email {PII_EMAIL}, số điện thoại {PII_PHONE}. Trời có mưa không?",
               None)])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Chấm bài tập OpenTelemetry + Jaeger (xem RUBRIC.md)")
    ap.add_argument("--base-url", default="http://localhost:8000", help="địa chỉ agent")
    ap.add_argument("--jaeger", default="http://localhost:16686", help="địa chỉ Jaeger UI/API")
    ap.add_argument("--prometheus", default="http://localhost:9090", help="địa chỉ Prometheus")
    ap.add_argument("--compose", default="opentelemetry/submission/docker-compose.yml",
                    help="file docker-compose.yml của bài nộp")
    ap.add_argument("--trace-wait", type=float, default=30, help="số giây tối đa chờ trace tới Jaeger")
    ap.add_argument("--wait-metrics", type=float, default=90, help="số giây tối đa chờ metrics")
    ap.add_argument("--json", metavar="PATH", help="ghi kết quả ra file JSON")
    args = ap.parse_args(argv)

    print(f"→ Chờ agent tại {args.base_url}/health ...")
    if not wait_healthy(args.base_url, wait_s=60):
        print(f"✗ Không kết nối được agent tại {args.base_url}. Hệ thống đã chạy chưa (docker compose up)?")
        return 2

    print(f"→ Gửi {len(TRAFFIC)} request (bình thường, tool_error, tool_timeout, llm_error, PII) ...")
    sent = []
    for scenario, query, fault in TRAFFIC:
        trace_id, header = make_traceparent()
        sent.append((scenario, trace_id, send_chat(args.base_url, query, fault, header)))

    print(f"→ Đọc trace từ Jaeger (chờ tối đa {args.trace_wait:.0f}s) ...")
    deadline = time.monotonic() + args.trace_wait
    runs = [Run(scenario, tid, status,
                fetch_trace(args.jaeger, tid, wait_s=max(2.0, deadline - time.monotonic()),
                            interval_s=1.0, settle=True))
            for scenario, tid, status in sent]

    services = fetch_services(args.jaeger)
    compose_path = Path(args.compose)
    compose_text = compose_path.read_text(encoding="utf-8") if compose_path.is_file() else None

    print(f"→ Kiểm tra metrics (chờ tối đa {args.wait_metrics:.0f}s) ...\n")
    results = grade(runs, tool_has_traces=TOOL_SERVICE in services, compose_text=compose_text,
                    prom_url=args.prometheus, jaeger_url=args.jaeger, wait_metrics_s=args.wait_metrics,
                    services=services)
    print(render_table(results))
    if args.json:
        Path(args.json).write_text(json.dumps(
            {"results": [asdict(r) for r in results], "totals": totals(results)},
            ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nĐã ghi {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
