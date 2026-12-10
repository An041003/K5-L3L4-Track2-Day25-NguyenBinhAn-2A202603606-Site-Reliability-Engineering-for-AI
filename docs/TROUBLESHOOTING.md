# Xử lý sự cố

| Triệu chứng | Nguyên nhân thường gặp | Cách xử lý |
|---|---|---|
| `check_setup.py` báo Python cũ | Python < 3.11 | Cài 3.11+, chạy `PYTHON=python3.12 make check`. |
| `Address already in use` khi `make serve` | Lần `serve` trước còn chạy | `lsof -i :8025 -i :9100`, dừng tiến trình đó (Ctrl+C ở terminal cũ). Đừng đổi cổng. |
| Số `ramp` dao động nhiều | Máy đang bận | Đóng trình duyệt/IDE nặng, chạy lại. Ghi cấu hình máy vào báo cáo. |
| `labkit`: policy_sha256 không khớp | Sửa `policy.py` sau lần chạy cuối | `make all` lại rồi commit. |
| `labkit`: tệp frozen bị sửa | Lỡ chỉnh `lab.py`/`vlab/` | `git checkout -- lab.py vlab labkit check_setup.py Makefile`. |
| Toàn request 599 `client_error` | Policy ném exception | Chạy `make serve` và gọi `curl` để xem traceback; kiểm tra hook trả đúng kiểu. |
| Gateway treo khi `outage` | Không có breaker/timeout, mỗi request chờ đủ retry | Đó chính là bài tập B: breaker + fallback. |
| `alerts.json` không bắn gì | Thiếu `long_window_min`/`short_window_min` hoặc `burn_rate` quá cao | Xem lại GUIDE Phần E; burn > ngưỡng phải đúng ở **cả hai** cửa sổ. |
