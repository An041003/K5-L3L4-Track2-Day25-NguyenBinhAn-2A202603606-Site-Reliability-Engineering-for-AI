# Các mốc Day 25

Buổi học 150 phút: 20 phút mở đầu (đề bài của SRE lead, đọc [GUIDE](docs/GUIDE.md) mục 1–2), sau đó các mốc dưới đây. CP0 làm ở nhà trước buổi.

| Mốc và thời lượng | Cần làm | Sản phẩm | Cần hiểu | Tự kiểm tra | Commit gợi ý |
|---|---|---|---|---|---|
| CP0, trước buổi (~5′) | `python3 check_setup.py`, `make baseline` | `results/baseline.json` | Gateway, provider, hook policy nằm ở đâu | `check_setup.py` in `Sẵn sàng.` | `chore: chuẩn bị môi trường lab 25` |
| CP1, 20′ | Phần A: đọc `baseline.json`, mở `baseline.requests.jsonl` và `.spans.jsonl`, chỉnh `slo.json` nếu cần | `results/baseline.json`, REPORT mục A | SLI vs SLO vs SLA; TTFT vs TPOT; error budget 99% / 30 ngày = 432 phút | Tự tính lại p95 TTFT từ `.requests.jsonl` và khớp `baseline.json` | `feat: phần A SLI và SLO` |
| CP2, 35′ | Phần B: `make chaos` với bản khởi đầu, sửa `backoff_delay`, `is_retryable`, `CircuitBreaker`, `fallback_model`, chạy lại | `results/chaos.json` | Lỗi nào đáng retry; full jitter; `retry-after`; breaker ba trạng thái; khuếch đại tải | `errors` và `outage` có `success_rate` ≥ 0,97; `amplification` ≤ 1,6 | `feat: phần B retry breaker fallback` |
| CP3, 25′ | Phần C: `make fairness`, sửa `TokenBucket`, `should_shed`, các tham số `tenant_*`, `max_inflight` | `results/fairness.json` | Noisy neighbour; token bucket; fail fast tốt hơn xếp hàng | `shop.good_rate` ≥ 0,9 khi `noisy` spam 30 req/s | `feat: phần C token bucket và shedding` |
| CP4, 20′ | Phần D: `make ramp` trước và sau khi sửa (lưu bản trước bằng `--out`) | `results/ramp.csv`, `results/ramp_meta.json` | Tải open-loop; đầu gối; goodput sụp sau đầu gối; định luật Little | Goodput ở 28 req/s ≥ 80% `max_goodput_rps` | `feat: phần D đầu gối và capacity` |
| CP5, 20′ + ở nhà | Phần E: viết `alerts.json`, `make burn`, viết runbook và postmortem | `results/alerts.json`, REPORT mục E | Burn rate; cửa sổ dài + ngắn; page vs ticket | `summary` bắt đủ 3 sự cố, không page `blip`, `noise_pages` = 0; `python3 -m labkit` in `Sẵn sàng nộp.` | `docs: báo cáo lab 25` |

`make all` chạy lại mọi kịch bản (~2 phút). `labkit` báo lỗi nếu `results/` sinh từ một bản `policy.py` hoặc `alerts.json` khác bản đang commit, nên chạy `make all` một lần cuối trước khi nộp.

Để so trước/sau: `python3 lab.py chaos --out results/before` với bản khởi đầu, rồi sửa policy và chạy `make chaos`. Thư mục `results/before/` được giữ lại để dẫn số trong báo cáo.
