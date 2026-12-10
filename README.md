<p align="center">
  <img src="docs/assets/hero.svg" alt="Gateway LLM giữ SLO khi provider chập chờn · Track 2 · Ngày 25" width="100%">
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-3.11%E2%80%933.13-2e548a?style=flat-square">
  <img alt="Buổi" src="https://img.shields.io/badge/bu%E1%BB%95i-150%E2%80%B2-1a3355?style=flat-square">
  <img alt="Phụ thuộc" src="https://img.shields.io/badge/deps-stdlib%20only-2f8f5b?style=flat-square">
  <img alt="Track" src="https://img.shields.io/badge/AI20K-Track%202%20%C2%B7%20Day%2025-667085?style=flat-square">
</p>

<h3 align="center">Provider LLM trả 503, cắt rate limit, một tenant spam gấp 6 lần:<br><em>gateway của bạn có giữ được TTFT p95 ≤ 800 ms và 99% khả dụng không?</em></h3>

---

> **Mô phỏng.** Provider LLM trong lab là mock chạy trên máy bạn (`vlab/provider.py`): stream token qua SSE, số slot decode hữu hạn, giới hạn input-tokens-per-minute theo key, trả `429` kèm `retry-after`, và có núm chaos. Không cần key, không cần mạng, không cần Docker.

Một sàn thương mại điện tử chạy agent chăm sóc khách hàng (CSKH) cho ba tenant (`shop`, `bank`, `batch`) qua một **AI gateway** đứng trước provider LLM. SLO đã ký: **TTFT p95 ≤ 800 ms, khả dụng 99% trong 30 ngày**. Giảng viên đóng vai SRE lead và không nhận "thêm retry là xong". Bạn đo gateway bản khởi đầu (cố tình ngây thơ), bơm lỗi, rồi sửa đúng một tệp, `submission/policy.py`: retry có jitter tôn trọng `retry-after`, circuit breaker, fallback model, token bucket theo tenant, load shedding. Mỗi thay đổi phải có số đo trước và sau. Cuối buổi bạn viết luật cảnh báo burn-rate nhiều cửa sổ, chạy lại trên 30 ngày lịch sử mô phỏng, rồi viết runbook và postmortem. Đề bài đầy đủ ở [GUIDE](docs/GUIDE.md).

**Hình thức:** bài cá nhân, 150 phút trên lớp. CP0 làm trước buổi (~5 phút). Phần E hoàn thiện ở nhà. [Xem các mốc và lệnh tự kiểm](CHECKPOINTS.md).

**Dành cho ai:** đã quen Python (class, thread, `random`) và HTTP (status code, header). Đã học Day 21–24 của Track 2 thì tốt, nhưng không bắt buộc. Chỉ cần Python 3.11+; mọi thứ chạy bằng thư viện chuẩn.

**Sau buổi học bạn làm được:**
- **đặt SLI/SLO cho dịch vụ LLM** bằng TTFT và TPOT thay cho một con số "latency", và quy đổi SLO ra error budget theo phút;
- **làm gateway chịu lỗi**: retry có backoff + full jitter, tôn trọng `retry-after`, circuit breaker ba trạng thái, fallback model; và đo được khi nào retry gây hại (khuếch đại tải, kéo dài TTFT);
- **cô lập tenant và giữ goodput qua đầu gối** bằng token bucket và admission control;
- **tìm đầu gối** của hệ thống bằng tải open-loop và kiểm bằng định luật Little;
- **viết cảnh báo burn-rate nhiều cửa sổ** (Google SRE Workbook) bắt cả sự cố nhanh lẫn âm ỉ mà không page vì nhiễu, rồi viết runbook và postmortem không đổ lỗi.

## Trước buổi học

```bash
python3 -m venv .venv && . .venv/bin/activate   # tuỳ chọn; lab chỉ dùng stdlib
pip install -r requirements.txt                 # chỉ pytest, để chạy `make test`
python3 check_setup.py                          # phải in "Sẵn sàng."
python3 lab.py baseline                         # ~20 s, sinh results/baseline.json
```

Windows: dùng `py` thay `python3`, bật `$env:PYTHONUTF8 = "1"` để in tiếng Việt. Chi tiết ở [SETUP](docs/SETUP.md).

## Lịch buổi học (150 phút)

```mermaid
flowchart LR
    P["Trước buổi<br/>CP0"] --> O["0:00 Mở đầu<br/>đề bài · SLO"]
    O --> C1["0:20 CP1<br/>SLI · baseline"]
    C1 --> C2["0:40 CP2<br/>chaos · resilience"]
    C2 --> C3["1:15 CP3<br/>tenant · shedding"]
    C3 --> C4["1:40 CP4<br/>đầu gối · capacity"]
    C4 --> C5["2:00 CP5<br/>alert · runbook"]
```

| Giờ | Phần | Lệnh | Bạn làm ra |
|---|---|---|---|
| 0:20 | A · SLI/SLO | `make baseline` | `results/baseline.json`, error budget theo phút |
| 0:40 | B · Resilience | `make chaos` | `results/chaos.json`: lỗi 20%, sập model chính, rate limit |
| 1:15 | C · Tenant & shedding | `make fairness` | `results/fairness.json` |
| 1:40 | D · Capacity | `make ramp` | `results/ramp.csv`, `results/ramp_meta.json` |
| 2:00 | E · Incident | `make burn` | `results/alerts.json`, runbook, postmortem trong `REPORT.md` |

`make all` chạy cả năm (~2 phút). Chạy `make serve` để có gateway và provider sống trên `:8025` (gateway) và `:9100` (provider) mà thử bằng `curl`.

## Kiến trúc

```mermaid
flowchart LR
    T["tenant<br/>shop · bank · batch · noisy"] -->|x-api-key| G
    subgraph G["vlab/gateway.py (frozen)"]
      A[auth] --> B[TokenBucket] --> S[should_shed] --> CB[CircuitBreaker] --> R[retry + backoff_delay] --> F[fallback model]
    end
    G -->|SSE| P["vlab/provider.py<br/>main-large: 6 slot · fallback-small: 12 slot<br/>ITPM theo key · chaos"]
    POL["submission/policy.py<br/>(bạn sửa)"] -.hook.-> G
    G --> L["log JSON + span GenAI semconv<br/>results/*.requests.jsonl, *.spans.jsonl"]
```

Mọi quyết định của gateway gọi hook trong `submission/policy.py`, nên cùng một gateway chấm được cả bản khởi đầu lẫn bản của bạn. Span dùng tên thuộc tính của [OpenTelemetry GenAI semantic conventions](https://github.com/open-telemetry/semantic-conventions-genai) (`gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, ...). Đặc tả này còn ở trạng thái Development nên lab ghim phiên bản `v0.1.0`.

## Cấu trúc repo

| Đường dẫn | Vai trò | Sửa? |
|---|---|---|
| `submission/policy.py`, `slo.json`, `alerts.json`, `REPORT.md` | Bài làm | **Có** |
| `lab.py`, `vlab/`, `labkit/`, `check_setup.py`, `Makefile` | Harness, khoá bằng `FROZEN.sha256` | Không |
| `results/` | Do `lab.py` sinh | Không sửa tay |
| `demos/` | 8 demo tham khảo từ bài giảng (12-factor, Nginx + Redis, OTel + Jaeger v2, Langfuse, log JSON, che PII) | Đọc thêm |
| `assignments/otel-jaeger/` | Bài tập riêng OpenTelemetry + Jaeger (Docker): [ASSIGNMENT](assignments/otel-jaeger/ASSIGNMENT.md), [RUBRIC](assignments/otel-jaeger/RUBRIC.md), `check_assignment.py`. Bài làm ở `assignments/otel-jaeger/submission/` | Theo đề riêng |
| `compose.yaml` | Tuỳ chọn: Jaeger v2 + Redis cho ai muốn xem trace thật | Không bắt buộc |

## Tài liệu

[GUIDE](docs/GUIDE.md) (đề bài và nền kiến thức) · [CHECKPOINTS](CHECKPOINTS.md) · [RUBRIC](RUBRIC.md) · [RULES](RULES.md) · [SUBMISSION](SUBMISSION.md) · [SETUP](docs/SETUP.md) · [TROUBLESHOOTING](docs/TROUBLESHOOTING.md)

## Nguồn tham khảo

- Google SRE Workbook, *Alerting on SLOs*: https://sre.google/workbook/alerting-on-slos/
- Google SRE Workbook, *Implementing SLOs*: https://sre.google/workbook/implementing-slos/
- AWS Architecture Blog, *Exponential Backoff And Jitter*: https://aws.amazon.com/blogs/architecture/exponential-backoff-and-jitter/
- OpenTelemetry GenAI semantic conventions: https://github.com/open-telemetry/semantic-conventions-genai
- Jaeger v2: https://www.jaegertracing.io/download/
