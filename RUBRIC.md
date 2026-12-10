# Rubric Day 25

Điểm D (đo lường) lấy từ tệp do `lab.py` sinh và từ lượt giảng viên chạy lại `submission/policy.py` và `submission/alerts.json` bằng harness gốc. Điểm J (lập luận) lấy từ `submission/REPORT.md`.

<!-- rubric:start -->
| ID | Hạng mục | Điểm | Loại | Bằng chứng |
|---|---|---:|---|---|
| R1 | Phần A. A1 SLI chọn và vì sao tách TTFT với TPOT (4). A2 số baseline tự tính lại từ `baseline.requests.jsonl` khớp `baseline.json` (3). A3 error budget 30 ngày ra phút và ra số request lỗi ở 300 req/phút (3). | 10 | D + J | `results/baseline.json`, `results/baseline.*.jsonl`, REPORT mục A |
| R2 | Phần B. Lượt chạy lại: `errors.success_rate` ≥ 0,97 (5), `outage.success_rate` ≥ 0,95 (5), `amplification` của cả hai ≤ 1,6 (3). B1 bảng trước/sau theo từng hook (4). B2 chọn status đáng retry và vì sao không retry 4xx khác (3). B3 kịch bản `ratelimit`: retry theo `retry-after` cứu success nhưng làm gì với TTFT, và bạn chọn gì (5). | 25 | D + J | `results/chaos.json`, `results/before/`, REPORT mục B |
| R3 | Phần C. Lượt chạy lại: `shop.good_rate` ≥ 0,90 (8). C1 cách chọn `tenant_rate_per_s` và `tenant_burst` từ capacity (4). C2 vì sao trả 503 ngay tốt hơn để request xếp hàng, dẫn số (4). C3 bản production cần gì thêm: Redis Lua nguyên tử, giới hạn theo token chứ không theo request (4). | 20 | D + J | `results/fairness.json`, REPORT mục C |
| R4 | Phần D. Lượt chạy lại: goodput ở bậc 28 req/s ≥ 80% `max_goodput_rps` (5). D1 đầu gối trước và sau khi sửa (3). D2 kiểm Little `L = λ·W` với số slot của provider (4). D3 số replica gateway/provider cho 60 req/s, kèm cách tính và giả định (3). | 15 | D + J | `results/ramp.csv`, `results/ramp_meta.json`, REPORT mục D |
| R5 | Phần E. Lượt chạy lại `alerts.json`: page `fast_burn` (3), page `slow_burn` (3), ticket `chronic` mà không page (2), không page `blip` (2), `noise_pages` = 0 (2). E1 giải thích ngưỡng 14,4 / 6 / 1 ra phần trăm budget (4). E2 runbook cho cảnh báo page-fast (8). E3 postmortem 1 trang không đổ lỗi cho sự cố `fast_burn` (6). | 30 | D + J | `results/alerts.json`, REPORT mục E |
<!-- rubric:end -->

`final = min(100, R1 + R2 + R3 + R4 + R5)`, sàn 0. Các [điều kiện áp trần](RULES.md#điều-kiện-áp-trần) được xét sau khi tính điểm.

## Chấm phần D (đo lường)

- Giảng viên chép `submission/policy.py`, `slo.json`, `alerts.json` của học viên vào một bản sạch của repo đề, chạy `lab.py all` trên cùng một máy, cùng seed 25.
- Mỗi ngưỡng đạt thì được trọn điểm của ngưỡng đó, trượt thì 0. Lượt chạy lại trượt một ngưỡng mà `results/` của học viên đạt ngưỡng đó thì chạy thêm một lần; lần đó đạt thì được nửa điểm ngưỡng.
- `policy.py` import ngoài thư viện chuẩn, đổi chữ ký hook hoặc làm `lab.py` lỗi: toàn bộ điểm D của R2–R4 là 0.
- `slo.json` phải giữ `ttft_p95_ms` ≤ 800 và `availability` ≥ 0,99. Nới SLO để đạt ngưỡng là vi phạm [áp trần](RULES.md#điều-kiện-áp-trần).

## Điểm J

| Mức | Tỉ lệ điểm của câu | Điều kiện |
|---|---:|---|
| Tốt | 100% | Kết luận đúng, dẫn số đo của chính bạn kèm đường dẫn tệp, giải thích bằng cơ chế. |
| Đạt | ~70% | Kết luận đúng và có số đo, còn thiếu giải thích cơ chế. |
| Một phần | ~30% | Kết luận đúng nhưng chung chung, không có số. |
| Chưa đạt | 0 | Sai, bỏ trống, hoặc số không có trong `results/`. |

Ví dụ: câu E2 (8 điểm) ở mức Đạt được 5,5 điểm, làm tròn 0,5. Toàn báo cáo 3–5 trang, postmortem tối đa 1 trang.
