# Quy định làm bài

Bài làm cá nhân. Được trao đổi cách hiểu khái niệm với bạn cùng lớp, nhưng số đo, cấu hình và câu trả lời phải là của chính bạn.

Chỉ sửa bốn tệp trong `submission/`: `policy.py`, `slo.json`, `alerts.json`, `REPORT.md`. Thư mục `results/` do `lab.py` sinh, không sửa tay; được tạo thư mục con (ví dụ `results/before/`) bằng `--out`. Giữ nguyên các tệp trong `FROZEN.sha256`: `lab.py`, `vlab/`, `labkit/`, `check_setup.py`, `Makefile`. Không đưa `.venv/`, cache hay `.env` vào commit.

`policy.py` chỉ dùng thư viện chuẩn, không import từ `vlab/`, giữ nguyên tên và chữ ký các hook (`CONFIG`, `backoff_delay`, `is_retryable`, `CircuitBreaker`, `TokenBucket`, `should_shed`).

## Dùng AI

Có thể dùng AI để giải thích khái niệm, đọc lỗi, gợi ý cách đo hoặc góp ý câu chữ. Bạn chịu trách nhiệm kiểm chứng mọi con số và lập luận. Ở cuối `submission/REPORT.md`, ghi rõ AI được dùng vào việc gì hay không dùng, kèm tên công cụ và cách bạn đã kiểm tra lại. Không đưa key hay token vào prompt.

## Thiết bị và số đo

- Đo trên máy của bạn. Ghi CPU, số lõi, hệ điều hành và phiên bản Python vào báo cáo.
- Tắt các tác vụ nặng khác khi chạy `ramp`; số đo có dao động nhỏ giữa các lần chạy.
- Điểm D lấy từ lượt giảng viên chạy lại, nên máy mạnh hay yếu không ảnh hưởng điểm.

## Điều kiện áp trần

Một vi phạm dưới đây làm tổng điểm tối đa 40 sau khi tính điểm theo rubric.

- Sửa tệp frozen, hoặc viết `policy.py` để nhận biết kịch bản lab (đọc tên kịch bản, đồng hồ của harness, biến môi trường, `sys.argv`, stack frame, tệp trong `results/`) thay vì xử lý theo tín hiệu gateway truyền vào.
- Nới SLO trong `slo.json` (`ttft_p95_ms` > 800 hoặc `availability` < 0,99) để đạt ngưỡng.
- Tạo số liệu, sửa `results/` bằng tay, hoặc dẫn số trong báo cáo không có trong `results/`.
- Đưa key, token hoặc thông tin xác thực vào commit.
