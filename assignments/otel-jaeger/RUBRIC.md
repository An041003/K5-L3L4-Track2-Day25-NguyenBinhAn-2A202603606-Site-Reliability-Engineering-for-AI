# Rubric chấm điểm — Bài tập OpenTelemetry + Jaeger

Đề bài: [ASSIGNMENT.md](ASSIGNMENT.md) · Script chấm: [check_assignment.py](check_assignment.py)

Tổng **100 điểm**, chia theo cách chấm:

| Cách chấm | Ký hiệu trong bảng của script | Điểm | Ai quyết định |
|---|---|---|---|
| **Tự động** | `x/y` | 67 | Script. Người chấm chỉ xem lại khi nghi ngờ (mở trace ID script in ra). |
| **Gợi ý** | `GỢI Ý x/y` | 10 | Script đưa điểm gợi ý; người chấm xác nhận hoặc sửa theo mô tả bên dưới. |
| **Chấm tay** | `CHẤM TAY –/y` | 23 | Người chấm đọc code, README, ảnh chụp. |

| Phần | Nội dung | Điểm |
|---|---|---|
| 1 | Distributed tracing qua 2 service | 25 |
| 2 | Lỗi, timeout, retry hiện rõ trong trace | 25 |
| 3 | Chuẩn hoá cấu hình, semantic conventions, PII | 20 |
| 4 | Dashboard Monitor của Jaeger | 20 |
| Q | Chất lượng chung | 10 |

---

## Quy trình chấm một bài

1. Clone repo của sinh viên, `cd assignments/otel-jaeger/submission`.
2. Đảm bảo các cổng `8000`, `9090`, `16686` đang trống (tắt bài trước: `docker compose down -v`).
3. `docker compose up -d --build`, đợi khoảng 30 giây cho mọi container chạy.
4. Từ thư mục **`assignments/otel-jaeger/`**: `python3 check_assignment.py --json ket-qua.json` (mất khoảng 40–60 giây). Ghi điểm các mục tự động.
5. Xác nhận các mục **Gợi ý** và chấm các mục **Chấm tay** theo bảng bên dưới. Khi cần, mở trace ID script in ra tại `http://localhost:16686/trace/<trace_id>`.
6. `docker compose down -v`.

**Luật chung**

- **Vi phạm hợp đồng giao tiếp** (sai cổng, sai tên service, sai đường dẫn bài nộp, `docker compose up` không chạy được…) khiến script không đo được: các mục tự động bị ảnh hưởng được 0. Người chấm **được chấm tay bù tối đa 50%** số điểm của từng mục đó, dựa trên code và ảnh chụp trong README.
- Script không chạy được vì lỗi của chính script (không phải lỗi bài nộp): chấm tay toàn bộ theo mô tả bên dưới, rồi báo lại cho giảng viên.
- Điểm script đo được là căn cứ chính. Người chấm chỉ sửa điểm tự động khi có bằng chứng script đo sai (ghi rõ lý do vào phiếu điểm).
- Bài nộp sau khi chạy `docker compose up` phải **tự chạy được**, không cần sửa tay. Phải sửa tay mới chạy được thì Q.2 được 0.

---

## Phần 1 — Distributed tracing (25 điểm)

#### **P1.1** · Đủ 2 service trong Jaeger, đúng tên — 5 điểm

*Tự động.* Script đọc danh sách service của Jaeger (`/api/v3/services`).

| Mức | Điểm | Người chấm nhìn thấy |
|---|---|---|
| Đủ điểm | 5 | Có cả `ai-agent-service` và `weather-tool-service` |
| Một phần | 2 | Chỉ có 1 trong 2 tên (thường do đặt sai tên tool service) |
| 0 điểm | 0 | Không có tên nào đúng |

#### **P1.2** · Một request tạo một trace xuyên 2 service — 12 điểm

*Tự động.* Script gửi 20 request bình thường, mỗi request có `traceparent` riêng, rồi đọc từng trace.

| Mức | Điểm | Người chấm nhìn thấy |
|---|---|---|
| Đủ điểm | 12 | ≥ 80% số trace có span SERVER của `weather-tool-service` nằm dưới (là hậu duệ của) span CLIENT của `ai-agent-service` |
| Một phần | 4 | Tool service có gửi trace lên Jaeger, nhưng trace của tool tách riêng, không nối vào trace của agent (propagation hỏng) |
| 0 điểm | 0 | Không thấy span nào của tool |

#### **P1.3** · Span CLIENT/SERVER đúng `span.kind` và có attribute HTTP — 4 điểm

*Tự động.*

| Mức | Điểm | Người chấm nhìn thấy |
|---|---|---|
| Đủ điểm | 4 | Span CLIENT bên agent có method (`http.request.method` hoặc `http.method`) và URL (`url.full` hoặc `http.url`); span SERVER bên tool có status code (`http.response.status_code` hoặc `http.status_code`) |
| Một phần | 2 | Đúng `span.kind` CLIENT/SERVER nhưng thiếu các attribute trên |
| 0 điểm | 0 | Không có span CLIENT bên agent hoặc span SERVER bên tool |

#### **P1.4** · Truyền context bằng instrumentation/propagator W3C chuẩn — 4 điểm

*Chấm tay — đọc code agent và tool.*

| Mức | Điểm | Người chấm nhìn thấy |
|---|---|---|
| Đủ điểm | 4 | Dùng instrumentation chính thức (`opentelemetry-instrumentation-httpx`/`requests`/`fastapi`…) hoặc `opentelemetry.propagate.inject/extract`; header là `traceparent` |
| Một phần | 2 | Tự chèn/đọc `traceparent` bằng tay nhưng vẫn đúng chuẩn W3C |
| 0 điểm | 0 | Tự chế header riêng (vd `X-Trace-Id`), hoặc không truyền context |

---

## Phần 2 — Lỗi, timeout, retry (25 điểm)

Script gửi mỗi loại `fault` 2 lần và lấy lần tốt nhất.

#### **P2.1** · `tool_error`: 503, đúng 3 lần gọi tool, `resend_count`, status ERROR — 9 điểm

*Tự động.* Điểm cộng dồn từ 4 thành phần:

| Thành phần | Điểm | Điều kiện |
|---|---|---|
| Mã trả về | 2 | Agent trả **503** |
| Số lần gọi | 3 | Trace có **đúng 3** span SERVER của tool (1 lần đầu + 2 lần retry) |
| Đánh số retry | 2 | Span CLIENT của các lần retry có `http.request.resend_count` = `1` và `2` (lần đầu không có) |
| Status lỗi | 2 | Mọi span SERVER của tool trong trace có status ERROR |

Đủ điểm = 9. Ví dụ một phần: retry 4 lần thì được 6; trả 500 thay vì 503 thì được 7; không có trace thì chỉ còn điểm mã trả về.

#### **P2.2** · `tool_timeout`: 504, span ERROR kèm exception event — 6 điểm

*Tự động.*

| Thành phần | Điểm | Điều kiện |
|---|---|---|
| Mã trả về | 2 | Agent trả **504** |
| Ghi nhận lỗi | 4 | Có ít nhất một span status ERROR kèm exception event (`exception.type`), **không tính** span SERVER `POST /chat` của agent (app crash cũng tạo exception ở đó) |

#### **P2.3** · `llm_error`: 502, span LLM có status ERROR và exception event — 5 điểm

*Tự động.* "Span LLM" là span có `gen_ai.operation.name` ∈ {`chat`, `text_completion`, `generate_content`}; nếu span không có `gen_ai.operation.name` thì xét `gen_ai.request.model`. Span `invoke_agent`, `execute_tool`… không phải span LLM.

| Thành phần | Điểm | Điều kiện |
|---|---|---|
| Mã trả về | 1 | Agent trả **502** |
| Status lỗi | 2 | Span LLM có status ERROR |
| Exception | 2 | Span LLM đó có exception event |

#### **P2.4** · Request bình thường không có span ERROR; retry có backoff + jitter + trần — 5 điểm

*Gợi ý.* Script cho 5 khi mọi trace bình thường đều có span LLM và không có span ERROR. **Người chấm phải đọc code retry** để xác nhận:

| Mức | Điểm | Người chấm nhìn thấy |
|---|---|---|
| Đủ điểm | 5 | Script gợi ý 5 **và** code retry có exponential backoff, có jitter (ngẫu nhiên), có trần thời gian chờ, chỉ retry lỗi tạm thời (5xx) |
| Một phần | 3 | Script gợi ý 5 nhưng retry thiếu jitter hoặc thiếu trần (vd `sleep(2 ** attempt)`) |
| 0 điểm | 0 | Script gợi ý 0, **hoặc** không có code retry (vd chỉ gọi tool 3 lần liên tiếp không chờ, hoặc không retry) |

---

## Phần 3 — Chuẩn hoá cấu hình, semconv, PII (20 điểm)

#### **P3.1** · Cấu hình qua `OTEL_*`; không ghi cứng endpoint; gửi trace qua Collector — 6 điểm

*Chấm tay — đọc `docker-compose.yml` và code khởi tạo tracing.* Mỗi ý 2 điểm:

| Ý | Điểm | Điều kiện |
|---|---|---|
| Biến môi trường chuẩn | 2 | `OTEL_SERVICE_NAME` và `OTEL_EXPORTER_OTLP_ENDPOINT` đặt trong compose, code không ghi cứng tên service hay endpoint |
| Sampler | 2 | `OTEL_TRACES_SAMPLER` là loại parent-based (`parentbased_always_on` hoặc `parentbased_traceidratio`), có `OTEL_TRACES_SAMPLER_ARG` nếu dùng ratio |
| Qua Collector | 2 | App gửi tới `otel-collector`, không gửi thẳng tới Jaeger |

#### **P3.2** · Span LLM theo GenAI semantic conventions hiện hành — 7 điểm

*Tự động.* Thuộc tính bắt buộc trên span LLM: `gen_ai.operation.name`, `gen_ai.provider.name` (chấp nhận cả tên cũ `gen_ai.system`), `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`. Tên đã bỏ: `gen_ai.prompt*`, `gen_ai.completion*`.

| Mức | Điểm | Người chấm nhìn thấy |
|---|---|---|
| Đủ điểm | 7 | Đủ thuộc tính bắt buộc, không có tên đã bỏ |
| Một phần | 3 | Đủ thuộc tính bắt buộc nhưng vẫn ghi `gen_ai.prompt`/`gen_ai.completion` |
| 0 điểm | 0 | Thiếu ít nhất một thuộc tính bắt buộc, hoặc không có span LLM |

#### **P3.3** · Không lộ PII (email, số điện thoại) trong trace — 7 điểm

*Tự động.* Script gửi một câu hỏi chứa email `nguyen.van.a.test@example.com` và số `0912345678`, rồi dò toàn bộ tên span, attribute và event của trace đó.

| Mức | Điểm | Người chấm nhìn thấy |
|---|---|---|
| Đủ điểm | 7 | Tìm được trace và không chứa nguyên văn email hay số điện thoại |
| 0 điểm | 0 | Trace chứa PII, **hoặc** không tìm được trace (không cho điểm khi không có gì để kiểm tra) |

---

## Phần 4 — Dashboard Monitor của Jaeger (20 điểm)

#### **P4.1** · Compose đủ app, tool, Collector, Prometheus, Jaeger; image pin version — 5 điểm

*Gợi ý.* Script đọc các dòng `image:` của `submission/docker-compose.yml`.

| Mức | Điểm | Người chấm nhìn thấy |
|---|---|---|
| Đủ điểm | 5 | Có image OTel Collector, Prometheus, Jaeger; mọi image có tag cụ thể (không phải `latest`, không bỏ trống tag); agent và tool được build từ code trong bài |
| Một phần | 2 | Thiếu một thành phần, hoặc có image chưa pin version |
| 0 điểm | 0 | Không có `docker-compose.yml` ở đúng chỗ |

#### **P4.2** · Collector sinh RED metrics (spanmetrics), Prometheus scrape được — 6 điểm

*Tự động.* Script hỏi Prometheus ở cổng `9090`.

| Thành phần | Điểm | Điều kiện |
|---|---|---|
| Calls | 3 | Có metric dạng `…calls_total` với series `service_name="ai-agent-service"` |
| Duration | 3 | Có histogram dạng `…duration…_bucket` với series của `ai-agent-service` |

#### **P4.3** · API Monitor của Jaeger có dữ liệu calls, errors, latencies — 6 điểm

*Tự động.* Script gọi `/api/metrics/calls`, `/api/metrics/errors`, `/api/metrics/latencies` của Jaeger cho `ai-agent-service`, chờ tối đa 90 giây. Mỗi API trả dữ liệu khác rỗng được **2 điểm**.

#### **P4.4** · Ảnh tab Monitor có số liệu, error rate > 0 — 3 điểm

*Chấm tay — xem `screenshots/` trong README.*

| Mức | Điểm | Người chấm nhìn thấy |
|---|---|---|
| Đủ điểm | 3 | Ảnh tab Monitor của `ai-agent-service` có đủ 3 biểu đồ latency, error rate, request rate; error rate > 0 (đã chạy các fault) |
| Một phần | 1 | Có ảnh tab Monitor nhưng biểu đồ trống, hoặc error rate = 0 |
| 0 điểm | 0 | Không có ảnh |

---

## Chất lượng chung (10 điểm)

#### **Q.1** · README: cách chạy, sơ đồ kiến trúc, 3 ảnh chụp — 5 điểm

*Chấm tay — đọc `submission/README.md`.*

| Mức | Điểm | Người chấm nhìn thấy |
|---|---|---|
| Đủ điểm | 5 | Có lệnh chạy; sơ đồ kiến trúc (ASCII là đủ) thể hiện luồng request và luồng telemetry; đủ 3 ảnh: trace bình thường, trace lỗi, tab Monitor |
| Một phần | 2–4 | Thiếu một trong các phần trên (trừ 1 điểm cho mỗi phần thiếu) |
| 0 điểm | 0 | Không có README |

#### **Q.2** · Code gọn, không secret, chạy được từ clone sạch — 5 điểm

*Chấm tay.*

| Mức | Điểm | Người chấm nhìn thấy |
|---|---|---|
| Đủ điểm | 5 | `docker compose up -d --build` từ clone sạch chạy được ngay; không commit secret, `.env` thật hay `venv/`; code chia hàm rõ ràng, không còn code chết hay debug in thừa |
| Một phần | 2–4 | Chạy được nhưng có code rối, file thừa, hoặc version Python package không pin |
| 0 điểm | 0 | Phải sửa tay mới chạy được, hoặc có secret trong repo |
