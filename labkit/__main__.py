"""``python3 -m labkit [ĐƯỜNG_DẪN]``: kiểm hình thức bài Lab 25 trước khi đẩy lên repo nộp bài.

Chỉ soát hình thức: tệp frozen còn nguyên, đủ kết quả trong ``results/`` và kết quả được sinh từ đúng
``submission/policy.py`` + ``alerts.json`` hiện tại, ``policy.py`` chỉ dùng thư viện chuẩn, ``slo.json`` hợp lệ,
báo cáo không còn ô ``_(điền)_``, không lộ key. Đúng/sai về nội dung do giảng viên chấm.
Chỉ dùng thư viện chuẩn, chạy được bằng Python 3.11+."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

REQ_FILES = ["baseline.json", "chaos.json", "fairness.json", "ramp.csv", "ramp_meta.json", "alerts.json"]
POLICY_BOUND = ["baseline.json", "chaos.json", "fairness.json", "ramp_meta.json"]
REPORT_SECTIONS = ["## Phần A", "## Phần B", "## Phần C", "## Phần D", "## Phần E", "## Ghi chú dùng AI"]
HOOKS = ["CONFIG", "backoff_delay", "is_retryable", "CircuitBreaker", "TokenBucket", "should_shed"]
SECRET_RE = re.compile(r"(sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|hf_[A-Za-z0-9]{30,}"
                       r"|-----BEGIN [A-Z ]*PRIVATE KEY-----)")
SKIP_DIRS = {".git", ".venv", "venv", "results", "__pycache__", ".cache", "node_modules"}


class KQ:
    def __init__(self):
        self.loi, self.canh_bao, self.dat = [], [], []

    def ok(self, s): self.dat.append(s)
    def err(self, s): self.loi.append(s)
    def warn(self, s): self.canh_bao.append(s)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def kiem_frozen(g: Path, kq: KQ) -> None:
    f = g / "FROZEN.sha256"
    if not f.is_file():
        return kq.err("thiếu FROZEN.sha256")
    sai = []
    frozen = set()
    for dong in f.read_text(encoding="utf-8").splitlines():
        if not dong.strip():
            continue
        h, ten = dong.split(maxsplit=1)
        frozen.add(ten)
        p = g / ten
        if not p.is_file() or sha(p) != h:
            sai.append(ten)
    if sai:
        kq.err("tệp frozen bị sửa hoặc thiếu: " + ", ".join(sai) + " (khôi phục bằng `git checkout -- <tệp>`)")
    else:
        kq.ok(f"{len(frozen)} tệp frozen còn nguyên")
    la = [p.relative_to(g).as_posix() for d in ("vlab", "labkit") for p in sorted((g / d).glob("*.py"))
          if p.relative_to(g).as_posix() not in frozen]
    la += [n for n in ("provider.py", "gateway.py", "policy.py") if (g / n).exists()]
    if la:
        kq.err("tệp lạ chen vào code frozen: " + ", ".join(la))


def kiem_policy(g: Path, kq: KQ) -> None:
    p = g / "submission/policy.py"
    if not p.is_file():
        return kq.err("thiếu submission/policy.py")
    try:
        cay = ast.parse(p.read_text(encoding="utf-8"))
    except SyntaxError as e:
        return kq.err(f"submission/policy.py lỗi cú pháp: {e}")
    std = set(sys.stdlib_module_names) | {"__future__"}
    ngoai = set()
    for nut in ast.walk(cay):
        if isinstance(nut, ast.Import):
            ngoai |= {a.name.split(".")[0] for a in nut.names} - std
        elif isinstance(nut, ast.ImportFrom):
            if nut.level or (nut.module and nut.module.split(".")[0] not in std):
                ngoai.add(nut.module or ".")
    if ngoai:
        kq.err("policy.py chỉ được dùng thư viện chuẩn, đang import: " + ", ".join(sorted(ngoai)))
    ten = {n.name for n in cay.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    ten |= {t.id for n in cay.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
    thieu = [h for h in HOOKS if h not in ten]
    if thieu:
        kq.err("policy.py thiếu hook: " + ", ".join(thieu))
    elif not ngoai:
        kq.ok("policy.py đủ hook, chỉ dùng thư viện chuẩn")


def kiem_slo(g: Path, kq: KQ) -> None:
    for ten, khoa in (("slo.json", ["ttft_p95_ms", "availability"]), ("alerts.json", ["rules"])):
        p = g / "submission" / ten
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            kq.err(f"submission/{ten} không đọc được: {e}")
            continue
        thieu = [k for k in khoa if d.get(k) in (None, "", [])]
        if thieu:
            kq.err(f"submission/{ten} thiếu: {', '.join(thieu)}")
            continue
        if ten == "slo.json" and not (0.9 <= float(d["availability"]) < 1):
            kq.err("availability trong slo.json phải nằm trong [0.9, 1)")
        elif ten == "alerts.json":
            loi = [r.get("name", "?") for r in d["rules"]
                   if not all(k in r for k in ("name", "severity", "long_window_min", "short_window_min", "burn_rate"))
                   or r.get("severity") not in ("page", "ticket")]
            if loi:
                kq.err("luật alert thiếu trường hoặc severity sai: " + ", ".join(loi))
            else:
                kq.ok(f"alerts.json có {len(d['rules'])} luật hợp lệ")
        else:
            kq.ok("slo.json hợp lệ")


def kiem_results(g: Path, kq: KQ) -> None:
    r = g / "results"
    thieu = [f for f in REQ_FILES if not (r / f).is_file()]
    if thieu:
        return kq.err("thiếu kết quả: " + ", ".join(thieu) + " (chạy `make all`)")
    kq.ok("đủ tệp kết quả trong results/")
    h_pol = sha(g / "submission/policy.py") if (g / "submission/policy.py").is_file() else None
    cu = []
    for f in POLICY_BOUND:
        try:
            m = json.loads((r / f).read_text(encoding="utf-8")).get("meta", {})
        except ValueError:
            cu.append(f)
            continue
        if m.get("policy_sha256") != h_pol:
            cu.append(f)
    if cu:
        kq.err("kết quả không sinh từ policy.py hiện tại (chạy lại `make all`): " + ", ".join(cu))
    else:
        kq.ok("kết quả khớp policy.py hiện tại")
    try:
        m = json.loads((r / "alerts.json").read_text(encoding="utf-8")).get("meta", {})
        if m.get("alerts_sha256") != sha(g / "submission/alerts.json"):
            kq.err("results/alerts.json không sinh từ alerts.json hiện tại (chạy `make burn`)")
    except (ValueError, OSError):
        kq.err("results/alerts.json hỏng")


def kiem_report(g: Path, kq: KQ) -> None:
    p = g / "submission/REPORT.md"
    if not p.is_file():
        return kq.err("thiếu submission/REPORT.md")
    s = p.read_text(encoding="utf-8")
    thieu = [h for h in REPORT_SECTIONS if h not in s]
    if thieu:
        kq.err("REPORT.md thiếu mục: " + ", ".join(thieu))
    n = s.count("_(điền)_")
    if n:
        kq.err(f"REPORT.md còn {n} ô `_(điền)_`")
    if not thieu and not n:
        kq.ok("REPORT.md đủ mục, không còn ô trống")


def kiem_bao_mat(g: Path, kq: KQ) -> None:
    lo = []
    for p in g.rglob("*"):
        parts = p.relative_to(g).parts
        # demos/ holds the lecture's deliberate anti-pattern examples (fake hardcoded keys)
        if parts[0] == "demos" or any(x in SKIP_DIRS for x in parts) or not p.is_file() or p.stat().st_size > 2_000_000:
            continue
        if p.name == ".env" or (p.name.startswith(".env.") and p.name != ".env.example"):
            lo.append(f"{p.relative_to(g)} (tệp .env)")
            continue
        try:
            if SECRET_RE.search(p.read_text(encoding="utf-8", errors="ignore")):
                lo.append(str(p.relative_to(g)))
        except OSError:
            pass
    if lo:
        kq.err("có thể lộ key/secret: " + ", ".join(lo))
    else:
        kq.ok("không thấy key/secret")


def kiem_git(g: Path, kq: KQ) -> None:
    try:
        out = subprocess.run(["git", "-C", str(g), "status", "--porcelain"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return kq.warn("không chạy được git")
    if out.returncode:
        return kq.warn("thư mục chưa phải repo git")
    if out.stdout.strip():
        kq.warn("còn thay đổi chưa commit (`git status`)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Soát hình thức bài Lab 25")
    ap.add_argument("path", nargs="?", default=".")
    g = Path(ap.parse_args(argv).path).resolve()
    kq = KQ()
    for f in (kiem_frozen, kiem_policy, kiem_slo, kiem_results, kiem_report, kiem_bao_mat, kiem_git):
        f(g, kq)
    for s in kq.dat:
        print(f"  ✓ {s}")
    for s in kq.canh_bao:
        print(f"  ! {s}")
    for s in kq.loi:
        print(f"  ✗ {s}")
    if kq.loi:
        print(f"\nChưa nộp được: {len(kq.loi)} lỗi.")
        return 1
    print("\nSẵn sàng nộp.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
