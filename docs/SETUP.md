# Cài đặt

Lab chỉ cần **Python 3.11+**, không cần Docker, GPU, API key hay mạng.

```bash
git clone <repo của bạn>
cd K5-CS-Track2-Site-Reliability-Engineering-for-AI
make setup      # tạo .venv, cài pytest (chỉ để chạy test)
make check      # in "Sẵn sàng."
```

Không có `make` (Windows): dùng trực tiếp `py check_setup.py`, `py lab.py baseline`, `py -m labkit`.

| Lệnh | Thời gian | Sinh ra |
|---|---|---|
| `make baseline` | ~10 s | `results/baseline.*` |
| `make chaos` | ~40 s | `results/chaos*.{json,jsonl}` |
| `make fairness` | ~15 s | `results/fairness.*` |
| `make ramp` | ~50 s | `results/ramp.csv`, `ramp_meta.json` |
| `make burn` | ~2 s | `results/alerts.json` |
| `make all` | ~2 phút | tất cả ở trên |
| `make submit-check` | ~1 s | kiểm tra trước khi nộp |

Cổng dùng: provider `9100`, gateway `8025` (chỉ khi `make serve`). Các lệnh khác dùng cổng ngẫu nhiên.

Tuỳ chọn: `docker compose up -d` chạy Jaeger v2 (UI ở http://localhost:16686) và Redis cho phần mở rộng.
