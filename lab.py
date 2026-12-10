#!/usr/bin/env python3
"""Day 25 lab runner — SRE for an AI gateway. Standard library only.

    python3 lab.py baseline     # Part A: SLIs under normal load -> results/baseline.json
    python3 lab.py chaos        # Part B: provider errors, outage, 429 -> results/chaos.json
    python3 lab.py fairness     # Part C: noisy tenant vs normal tenant -> results/fairness.json
    python3 lab.py ramp         # Part D: step load (3 tenants) to find the knee -> results/ramp.csv
    python3 lab.py burn         # Part E: replay 30 days against your alerts -> results/alerts.json
    python3 lab.py all          # everything above, in order (~2 minutes)
    python3 lab.py serve        # provider :9100 + gateway :8025 for manual curl

Each run starts its own mock provider and gateway on free localhost ports, so
nothing leaks between runs. Results are written by this script only; do not
edit files in results/ by hand (labkit checks their fingerprint).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import http.client
import json
import platform
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from vlab import gateway as gwmod  # noqa: E402
from vlab import provider as prov  # noqa: E402

RES = ROOT / "results"
SEED = 25
PROMPT = ("Khách hỏi: đơn hàng #A1024 giao chậm 3 ngày, tôi muốn đổi địa chỉ nhận và "
          "được hoàn phí ship. Hãy trả lời ngắn gọn, lịch sự, nêu bước tiếp theo. ") * 2


# ---------------------------------------------------------------- utilities
def pct(xs, q):
    return gwmod.pct([x for x in xs if x is not None], q)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def slo_cfg(args):
    s = load_json(Path(args.slo), {})
    return {"ttft_p95_ms": float(s.get("ttft_p95_ms") or 800),
            "availability": float(s.get("availability") or 0.99)}


class Stack:
    """Mock provider + gateway on ephemeral ports for one scenario."""

    def __init__(self, policy_path: str):
        self.psrv, self.prov = prov.serve(0, SEED)
        self.policy = gwmod.load_policy(policy_path)
        self.gsrv, self.gw, self.draining = gwmod.serve(self.psrv.server_address[1], self.policy, 0, SEED)
        self.port = self.gsrv.server_address[1]

    def chaos(self, **kw):
        self.prov.chaos = prov.Chaos(**kw)

    def close(self):
        self.gsrv.shutdown()
        self.psrv.shutdown()


def post(port, api_key, max_tokens=32):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        body = json.dumps({"messages": [{"role": "user", "content": PROMPT}], "max_tokens": max_tokens})
        conn.request("POST", "/chat", body, {"content-type": "application/json", "x-api-key": api_key})
        r = conn.getresponse()
        return json.loads(r.read() or b"{}")
    except (OSError, http.client.HTTPException, ValueError):
        return {"status": 599, "reason": "client_error"}
    finally:
        conn.close()


def run_load(port, plan, seed=SEED):
    """Open-loop load. plan = [(api_key, rps, seconds)], all streams start together.
    Arrivals are Poisson so bursts happen, as with real users."""
    rng = random.Random(seed)
    events = []
    for key, rps, secs in plan:
        t = 0.0
        while True:
            t += rng.expovariate(rps)
            if t >= secs:
                break
            events.append((t, key))
    events.sort()
    out = []
    lock = threading.Lock()
    start = time.monotonic()

    def fire(ev):
        t, key = ev
        delay = start + t - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        rec = post(port, key)
        rec["_t"] = round(t, 3)
        rec["_key"] = key
        with lock:
            out.append(rec)

    with ThreadPoolExecutor(max_workers=256) as ex:
        list(ex.map(fire, events))
    return sorted(out, key=lambda r: r["_t"])


def summarize(recs, slo, tenant=None):
    rs = [r for r in recs if tenant is None or r.get("tenant") == tenant]
    n = len(rs)
    ok = [r for r in rs if r.get("status") == 200]
    ttft = [r["ttft_ms"] for r in ok]
    tpot = [r["tpot_ms"] for r in ok if r.get("tpot_ms") is not None]
    good = [r for r in ok if r["ttft_ms"] <= slo["ttft_p95_ms"]]
    codes = {}
    for r in rs:
        codes[str(r.get("status"))] = codes.get(str(r.get("status")), 0) + 1
    return {
        "requests": n,
        "success_rate": round(len(ok) / n, 4) if n else None,
        "good_rate": round(len(good) / n, 4) if n else None,  # success AND within TTFT target
        "ttft_ms": {"p50": pct(ttft, .50), "p95": pct(ttft, .95), "p99": pct(ttft, .99)},
        "tpot_ms": {"p50": pct(tpot, .50), "p95": pct(tpot, .95)},
        "status_codes": codes,
        "fallback_share": round(sum(r.get("fallback", False) for r in ok) / len(ok), 4) if ok else 0.0,
        "mean_attempts": round(sum(r.get("attempts", 0) for r in rs) / n, 3) if n else None,
    }


def write(name, obj):
    RES.mkdir(parents=True, exist_ok=True)
    (RES / name).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"  -> results/{name}")


def meta(args, scenario):
    return {"scenario": scenario, "seed": SEED, "policy_sha256": sha256(Path(args.policy)),
            "python": platform.python_version(), "machine": platform.machine(),
            "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}


def dump_logs(st, name):
    RES.mkdir(parents=True, exist_ok=True)
    with (RES / f"{name}.requests.jsonl").open("w", encoding="utf-8") as f:
        for r in st.gw.logs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with (RES / f"{name}.spans.jsonl").open("w", encoding="utf-8") as f:
        for s in st.gw.spans[:200]:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- scenarios
def cmd_baseline(args):
    print("[A] baseline: tenant shop, 8 req/s, 15 s, no faults")
    slo = slo_cfg(args)
    st = Stack(args.policy)
    try:
        recs = run_load(st.port, [("key-shop", 8, 15)])
        dump_logs(st, "baseline")
    finally:
        st.close()
    s = summarize(recs, slo)
    s["slo"] = slo
    s["meets_slo"] = bool(s["ttft_ms"]["p95"] is not None and s["ttft_ms"]["p95"] <= slo["ttft_p95_ms"]
                          and s["success_rate"] >= slo["availability"])
    s["semconv"] = gwmod.GENAI_SEMCONV
    s["meta"] = meta(args, "baseline")
    write("baseline.json", s)
    print(f"     p95 TTFT {s['ttft_ms']['p95']} ms · success {s['success_rate']} · meets SLO {s['meets_slo']}")


CHAOS = [
    ("errors", "provider answers 503 to 20% of calls", {"error_rate": 0.2}),
    ("outage", "main-large fully down", {"down_models": ["main-large"]}),
    ("ratelimit", "provider ITPM cut to 15k per key (429 + retry-after)", {"itpm_override": 15_000}),
]


def cmd_chaos(args):
    slo = slo_cfg(args)
    out = {"slo": slo, "scenarios": {}}
    for name, desc, kw in CHAOS:
        print(f"[B] chaos/{name}: {desc} · shop 8 req/s, 10 s")
        st = Stack(args.policy)
        try:
            st.chaos(**kw)
            recs = run_load(st.port, [("key-shop", 8, 10)], seed=SEED + len(name))
            calls = st.prov.stats["requests"]
            dump_logs(st, f"chaos-{name}")
        finally:
            st.close()
        s = summarize(recs, slo)
        s["provider_calls"] = calls
        s["amplification"] = round(calls / max(1, len(recs)), 3)  # provider calls per client request
        s["description"] = desc
        out["scenarios"][name] = s
        print(f"     success {s['success_rate']} · good {s['good_rate']} · p95 TTFT {s['ttft_ms']['p95']} · x{s['amplification']} calls")
    out["meta"] = meta(args, "chaos")
    write("chaos.json", out)


def cmd_fairness(args):
    print("[C] fairness: noisy tenant 30 req/s + shop 5 req/s, 10 s (capacity is ~15 req/s)")
    slo = slo_cfg(args)
    st = Stack(args.policy)
    try:
        recs = run_load(st.port, [("key-noisy", 30, 10), ("key-shop", 5, 10)])
        dump_logs(st, "fairness")
    finally:
        st.close()
    out = {"slo": slo, "shop": summarize(recs, slo, "shop"), "noisy": summarize(recs, slo, "noisy"),
           "all": summarize(recs, slo), "meta": meta(args, "fairness")}
    write("fairness.json", out)
    print(f"     shop good {out['shop']['good_rate']} p95 {out['shop']['ttft_ms']['p95']} · noisy good {out['noisy']['good_rate']}")


RAMP = [4, 8, 12, 16, 20, 24, 28]


def cmd_ramp(args):
    slo = slo_cfg(args)
    rows = []
    for i, rps in enumerate(RAMP):
        st = Stack(args.policy)
        try:
            recs = run_load(st.port, [(k, rps / 3, 6) for k in ("key-shop", "key-bank", "key-batch")], seed=SEED + i)
        finally:
            st.close()
        s = summarize(recs, slo)
        ok = s["status_codes"].get("200", 0)
        goodput = round(s["good_rate"] * s["requests"] / 6, 2) if s["requests"] else 0
        rows.append({"offered_rps": rps, "requests": s["requests"], "success_rate": s["success_rate"],
                     "good_rate": s["good_rate"], "goodput_rps": goodput, "ttft_p50_ms": s["ttft_ms"]["p50"],
                     "ttft_p95_ms": s["ttft_ms"]["p95"], "ttft_p99_ms": s["ttft_ms"]["p99"], "ok": ok})
        print(f"[D] ramp {rps:>2} req/s · goodput {goodput:>5} · p95 TTFT {s['ttft_ms']['p95']} · good {s['good_rate']}")
    RES.mkdir(parents=True, exist_ok=True)
    with (RES / "ramp.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    knee = next((r["offered_rps"] for r in rows if (r["good_rate"] or 0) < slo["availability"]), None)
    write("ramp_meta.json", {"slo": slo, "first_step_below_slo_rps": knee,
                             "max_goodput_rps": max(r["goodput_rps"] for r in rows), "meta": meta(args, "ramp")})
    print("  -> results/ramp.csv")


# ---------------------------------------------------------------- Part E
INCIDENTS = [
    # name, start minute, duration minutes, error ratio, expected response
    # Calibrated for a 99% availability SLO over 30 days (budget = 1% errors).
    ("fast_burn", 5 * 1440 + 600, 60, 0.25, "page"),      # ~3.5% of budget in 1 h
    ("slow_burn", 12 * 1440 + 120, 360, 0.08, "page"),    # ~6.7% of budget in 6 h
    ("blip", 20 * 1440 + 900, 3, 0.30, "none"),           # ~0.2% of budget: do not wake anyone
    ("chronic", 25 * 1440, 3 * 1440, 0.02, "ticket"),     # ~20% of budget over 3 days
]
SPIKES = 6          # isolated 1-minute 5% spikes outside incidents (alert noise bait)
BACKGROUND = 0.001  # normal error ratio


def synth_timeline(seed=SEED):
    rng = random.Random(seed)
    minutes = 30 * 1440
    ratio = [BACKGROUND] * minutes
    for _, s, d, r, _ in INCIDENTS:
        for m in range(s, s + d):
            ratio[m] = r
    busy = {m for _, s, d, *_ in INCIDENTS for m in range(s - 120, s + d + 120)}
    placed = 0
    while placed < SPIKES:
        m = rng.randrange(minutes)
        if m not in busy:
            ratio[m] = 0.05
            busy.update(range(m - 120, m + 120))
            placed += 1
    req, err = [0] * minutes, [0] * minutes
    for m in range(minutes):
        hour = (m // 60) % 24
        base = 300 if 8 <= hour <= 22 else 80          # day/night traffic
        n = max(1, int(rng.gauss(base, base * 0.08)))
        mu = n * ratio[m]
        e = int(round(rng.gauss(mu, (mu * (1 - ratio[m])) ** 0.5)))
        req[m], err[m] = n, min(n, max(0, e))
    return req, err


def cmd_burn(args):
    slo = slo_cfg(args)
    rules = load_json(Path(args.alerts), {}).get("rules", [])
    budget = 1 - slo["availability"]
    print(f"[E] burn: replay 30 days, SLO availability {slo['availability']} (budget {budget:.4f}), {len(rules)} rule(s)")
    req, err = synth_timeline()
    pr, pe = [0], [0]
    for a, b in zip(req, err):
        pr.append(pr[-1] + a)
        pe.append(pe[-1] + b)

    def burn(m, w):
        lo = max(0, m + 1 - w)
        n = pr[m + 1] - pr[lo]
        return ((pe[m + 1] - pe[lo]) / n) / budget if n else 0.0

    T = len(req)
    fired = {}  # rule name -> list of minutes firing
    for r in rules:
        lw, sw, br = int(r["long_window_min"]), int(r["short_window_min"]), float(r["burn_rate"])
        fired[r["name"]] = [m for m in range(T) if burn(m, lw) > br and burn(m, sw) > br]

    def episodes(ms):
        eps, start, prev = [], None, None
        for m in ms:
            if start is None:
                start = prev = m
            elif m == prev + 1:
                prev = m
            else:
                eps.append((start, prev))
                start = prev = m
        if start is not None:
            eps.append((start, prev))
        return eps

    report = {"slo": slo, "rules": rules, "incidents": {}, "noise": {}}
    sev = {r["name"]: r.get("severity", "page") for r in rules}
    windows = [(s, s + d + 60) for _, s, d, *_ in INCIDENTS]
    for name, s, d, ratio, expected in INCIDENTS:
        hit = {"page": None, "ticket": None}
        for rn, ms in fired.items():
            first = next((m for m in ms if s <= m < s + d + 60), None)
            if first is not None:
                k = sev[rn]
                hit[k] = first - s if hit[k] is None else min(hit[k], first - s)
        budget_used = (sum(err[s:s + d]) - BACKGROUND * sum(req[s:s + d])) / max(1, sum(req)) / budget
        report["incidents"][name] = {
            "start_min": s, "duration_min": d, "error_ratio": ratio,
            "budget_consumed": round(budget_used, 4), "expected": expected,
            "page_delay_min": hit["page"], "ticket_delay_min": hit["ticket"],
        }
    noise_pages = 0
    for rn, ms in fired.items():
        outside = [e for e in episodes(ms) if not any(a <= e[0] < b for a, b in windows)]
        report["noise"][rn] = len(outside)
        if sev[rn] == "page":
            noise_pages += len(outside)
    blip = report["incidents"]["blip"]
    report["summary"] = {
        "fast_burn_paged": report["incidents"]["fast_burn"]["page_delay_min"] is not None,
        "slow_burn_paged": report["incidents"]["slow_burn"]["page_delay_min"] is not None,
        "chronic_ticketed": report["incidents"]["chronic"]["ticket_delay_min"] is not None,
        "chronic_paged": report["incidents"]["chronic"]["page_delay_min"] is not None,
        "blip_paged": blip["page_delay_min"] is not None,
        "noise_pages": noise_pages,
    }
    report["meta"] = meta(args, "burn")
    report["meta"]["alerts_sha256"] = sha256(Path(args.alerts)) if Path(args.alerts).exists() else None
    write("alerts.json", report)
    for k, v in report["summary"].items():
        print(f"     {k}: {v}")


def cmd_serve(args):
    psrv, p = prov.serve(9100, SEED)
    gsrv, gw, _ = gwmod.serve(9100, gwmod.load_policy(args.policy), 8025, SEED)
    print("provider http://127.0.0.1:9100 · gateway http://127.0.0.1:8025 (Ctrl+C to stop)")
    print('try: curl -s -XPOST localhost:8025/chat -H "x-api-key: key-shop" -d \'{"max_tokens":16}\'')
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        gsrv.shutdown()
        psrv.shutdown()


def cmd_all(args):
    for f in (cmd_baseline, cmd_chaos, cmd_fairness, cmd_ramp, cmd_burn):
        f(args)
    print("Xong. Chạy `python3 -m labkit` để tự kiểm trước khi nộp.")


def main(argv=None):
    global RES
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["baseline", "chaos", "fairness", "ramp", "burn", "all", "serve"])
    ap.add_argument("--policy", default=str(ROOT / "submission" / "policy.py"))
    ap.add_argument("--slo", default=str(ROOT / "submission" / "slo.json"))
    ap.add_argument("--alerts", default=str(ROOT / "submission" / "alerts.json"))
    ap.add_argument("--out", default=str(RES), help="results directory")
    args = ap.parse_args(argv)
    RES = Path(args.out)
    globals()[f"cmd_{args.cmd}"](args)


if __name__ == "__main__":
    main()
