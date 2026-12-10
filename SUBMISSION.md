# Nộp bài Day 25

1. Chạy `make all` (hoặc `python3 lab.py all`) với bản `policy.py` và `alerts.json` cuối cùng. Lệnh này sinh lại mọi tệp trong `results/` và ghi SHA-256 của hai tệp đó vào `meta`.
2. Điền `submission/REPORT.md`. Mọi con số trong báo cáo phải có trong `results/`. Xoá hết các ô `_(điền)_`.
3. Chạy `python3 -m labkit` (Windows: `py -m labkit`). Lệnh kiểm hình thức: tệp frozen còn nguyên, `policy.py` chỉ dùng thư viện chuẩn và đủ hook, `slo.json` và `alerts.json` hợp lệ, đủ tệp trong `results/` và chúng sinh từ đúng `policy.py`/`alerts.json` hiện tại, báo cáo đã điền, không có key hay `.env`. Dòng `✗` là lỗi cần sửa, dòng `!` là cảnh báo. `Sẵn sàng nộp.` không phải điểm.
4. Tạo repo **private** tên `K5-CS-Track2-DAY25-HoVaTen-MSSV-SRE`, đẩy lên nhánh `main`, mời giảng viên với quyền đọc. Chạy `git rev-parse HEAD`. Nộp URL repo cùng SHA 40 ký tự của commit cuối trên LMS, kèm họ tên và MSSV.

| Phần | Đường dẫn |
|---|---|
| Phần A | `results/baseline.json`, `results/baseline.requests.jsonl`, `results/baseline.spans.jsonl` |
| Phần B | `results/chaos.json`, `results/before/chaos.json`, `submission/policy.py` |
| Phần C | `results/fairness.json` |
| Phần D | `results/ramp.csv`, `results/ramp_meta.json` |
| Phần E | `submission/alerts.json`, `results/alerts.json` |
| Phần viết | `submission/REPORT.md` (A–E, ghi chú dùng AI) |

Hạn nộp là 48 giờ sau giờ kết thúc buổi học theo ICT (`Asia/Ho_Chi_Minh`, UTC+7). Ngày và giờ tuyệt đối lấy từ thông báo LMS của lớp. Trễ trừ 10 điểm với mỗi khoảng 24 giờ đã bắt đầu. Bài trễ được nhận tối đa 48 giờ. Giảng viên chạy lại theo SHA đã nộp, nên commit sau SHA đó không được xét.
