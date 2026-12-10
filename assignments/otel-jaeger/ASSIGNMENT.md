# Bài tập cá nhân — Observability cho AI Agent với OpenTelemetry + Jaeger

Rubric chấm điểm: [RUBRIC.md](RUBRIC.md) · Script tự kiểm tra: [check_assignment.py](check_assignment.py)

## Bối cảnh

Lab [`demos/opentelemetry/`](../../demos/opentelemetry/) hiện chỉ là một bản demo: **một** service, endpoint OTLP ghi cứng trong code, chỉ có trường hợp chạy suôn sẻ, và tab **Monitor** của Jaeger trống trơn. Trên production, một AI agent gọi nhiều service khác, có lúc tool lỗi, có lúc LLM timeout. Khi đó on-call cần trả lời được ngay: *request này chậm hoặc lỗi ở đâu, lỗi bao nhiêu phần trăm, p95 latency là bao nhiêu?*

Nhiệm vụ của bạn: **tự xây dựng một hệ thống observability hoàn chỉnh xoay quanh Jaeger** cho agent này. Mở rộng từ lab gốc, làm **cá nhân**.

## Mục tiêu học

Sau bài này, bạn làm được:

1. Truyền trace context qua HTTP giữa 2 service (W3C Trace Context), đọc được trace xuyên service trên Jaeger.
2. Làm cho lỗi, timeout, retry **hiện rõ** trong trace: status, exception event, số lần thử.
3. Cấu hình OpenTelemetry theo chuẩn (biến `OTEL_*`, sampler), đặt tên attribute theo semantic conventions, không để lộ PII.
4. Dựng pipeline **OTel Collector → Prometheus → Jaeger Monitor** để có biểu đồ RED (Rate, Errors, Duration) cho từng service.

---

## Hợp đồng giao tiếp (bắt buộc)

Script chấm chỉ đo được khi bài của bạn tuân theo **đúng** những điều sau. Sai hợp đồng thì các mục tự động liên quan bị 0 điểm; người chấm chỉ bù tay tối đa 50% (xem [RUBRIC.md](RUBRIC.md)).

**Vị trí và cách chạy**

- Toàn bộ bài nằm trong thư mục **`assignments/otel-jaeger/submission/`** trong repo (fork) của bạn. Không sửa lab gốc trong `demos/opentelemetry/`.
- Chạy `docker compose up -d --build` trong thư mục đó phải dựng **toàn bộ** hệ thống, không cần thao tác tay nào khác.

**Cổng trên máy host**

| Thành phần | Cổng |
|---|---|
| Agent | `8000` |
| Jaeger UI/API | `16686` |
| Prometheus | `9090` |

**Tên service** (`service.name`): **`ai-agent-service`** và **`weather-tool-service`**.

**API của agent**

- `GET /health` → trả 200 khi sẵn sàng.
- `POST /chat` với body `{"query": "<câu hỏi>", "fault": <null | "tool_error" | "tool_timeout" | "llm_error">}`.
  Agent gọi `weather-tool-service` **qua HTTP**, sau đó gọi mock LLM.
- Mọi request `/chat` (kể cả khi có `fault`) phải nhận phản hồi trong vòng **10 giây**. Script chấm chỉ chờ tối đa 15 giây; quá hạn thì request đó bị tính là lỗi kết nối.

**Hành vi theo `fault`** (dùng để cố ý tạo lỗi khi kiểm tra):

| `fault` | Hành vi bắt buộc | Mã trả về của agent |
|---|---|---|
| `null` | Chạy bình thường | `200` |
| `tool_error` | Tool trả HTTP 500 ở **mọi** lần gọi. Agent gọi tool **đúng 3 lần** (1 lần đầu + 2 lần retry, có backoff + jitter) rồi bỏ cuộc | `503` |
| `tool_timeout` | Tool phản hồi chậm hơn timeout phía client của agent | `504` |
| `llm_error` | Mock LLM raise exception | `502` |

**Trace context và sampling**

- Agent phải **nhận** header W3C `traceparent` từ request đến: nếu client gửi `traceparent`, trace của request phải dùng đúng trace ID đó. (Script chấm tự sinh trace ID cho từng request để tìm lại trace.)
- Sampler phải là loại **parent-based** (`parentbased_always_on` hoặc `parentbased_traceidratio`).
- Mỗi lần gọi tool là một span CLIENT bên agent và một span SERVER bên tool. Ở 2 lần retry, span CLIENT phải có **`http.request.resend_count`** = `1`, `2` (lần đầu không có attribute này).

---

## Yêu cầu

### Phần 1 — Distributed tracing (25 điểm)

1. Tách weather tool trong `oltp.py` thành service HTTP riêng: `weather-tool-service`.
2. `ai-agent-service` gọi tool qua HTTP. **Một** request `/chat` phải tạo **một** trace chứa span của cả 2 service: span SERVER của tool là con của span CLIENT bên agent.
3. Span HTTP có `span.kind` đúng (CLIENT bên gọi, SERVER bên nhận) và có attribute HTTP theo semantic conventions (method, URL, status code).
4. Truyền context bằng instrumentation hoặc propagator chuẩn W3C, **không** tự chế header riêng.

### Phần 2 — Lỗi, timeout, retry (25 điểm)

1. Cài đặt đủ 3 loại `fault` theo bảng hợp đồng.
2. Mỗi lần gọi tool hiện thành span riêng. Span thất bại có status **ERROR**.
3. Timeout và lỗi LLM được ghi thành **exception event** trên span (có `exception.type`).
4. Retry: exponential backoff **có jitter**, **có trần** thời gian chờ, chỉ retry lỗi tạm thời (5xx).
5. Request bình thường không được có span nào ở trạng thái ERROR.

### Phần 3 — Chuẩn hoá cấu hình, semantic conventions, PII (20 điểm)

1. Mọi cấu hình OTel lấy từ biến môi trường chuẩn: `OTEL_SERVICE_NAME`, `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_TRACES_SAMPLER`, `OTEL_TRACES_SAMPLER_ARG`. Không ghi cứng endpoint hay tên service trong code.
2. App gửi trace tới **OTel Collector**, không gửi thẳng tới Jaeger.
3. Span gọi LLM theo **GenAI semantic conventions** hiện hành: có `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`. **Không** dùng các tên đã bỏ `gen_ai.prompt`, `gen_ai.completion` như trong `oltp.py`.
4. **Không lộ PII**: câu hỏi của người dùng có thể chứa email, số điện thoại. Không được ghi nguyên văn chúng vào bất kỳ attribute, event hay tên span nào. (Gợi ý: hoặc không ghi nội dung, hoặc che trước khi ghi, xem [`pii-scrubbing.py`](pii-scrubbing.py).)

### Phần 4 — Dashboard Monitor của Jaeger (20 điểm)

1. `docker-compose.yml` gồm: agent, tool, **OTel Collector**, **Prometheus**, **Jaeger v2**. Mọi image phải **pin version** (không dùng `latest`).
2. Collector dùng **span metrics connector** để sinh RED metrics từ span và xuất cho Prometheus scrape.
3. Jaeger đọc metrics từ Prometheus. Tab **Monitor** hiện được latency, error rate, request rate của `ai-agent-service`.
4. Chạy các `fault` để error rate > 0, rồi chụp ảnh tab Monitor.

### Chất lượng chung (10 điểm)

- `submission/README.md` có:
  - lệnh chạy;
  - sơ đồ kiến trúc (ASCII là đủ) thể hiện luồng request và luồng telemetry;
  - **3 ảnh** trong `screenshots/`: một trace bình thường (thấy 2 service), một trace lỗi (thấy span ERROR), tab Monitor.
- Code gọn, pin version package Python, không commit secret hay `venv/`. Chạy được từ một bản clone sạch.

---

## Cấu trúc bài nộp

```
submission/
├── docker-compose.yml
├── README.md
├── screenshots/            # 3 ảnh: trace bình thường, trace lỗi, tab Monitor
├── ...                     # code agent, code tool, config Collector, Prometheus, Jaeger — tuỳ bạn tổ chức
```

**Cách nộp:** fork repo này, làm bài trên fork, rồi nộp **link repo fork** (đường dẫn tới commit cuối) theo hướng dẫn của giảng viên.

## Tự kiểm tra trước khi nộp

```bash
cd assignments/otel-jaeger/submission
docker compose up -d --build
cd ..
python3 check_assignment.py          # chỉ cần Python 3.10+, không cài thêm gì
```

Script gửi khoảng 27 request (bình thường, 3 loại fault, một câu hỏi chứa PII), đọc trace từ Jaeger và metrics từ Prometheus, rồi in điểm từng mục. Mục bị trừ điểm có ghi lý do và trace ID để bạn mở trong Jaeger: `http://localhost:16686/trace/<trace_id>`.

- Điểm **tự động** là điểm người chấm sẽ dùng (người chấm chạy lại trên máy của họ).
- Điểm **GỢI Ý** và mục **CHẤM TAY** do người chấm quyết định theo [RUBRIC.md](RUBRIC.md).
- Tuỳ chọn: `--json ket-qua.json` để lưu kết quả, `--help` để xem đủ tham số.

> Tắt các lab khác đang dùng cổng 8000, 9090, 16686 trước khi chạy. Chạy lại script nhiều lần không sao: mỗi lần dùng trace ID mới.

## Tài liệu tham khảo

- OTel SDK environment variables: https://opentelemetry.io/docs/specs/otel/configuration/sdk-environment-variables/
- W3C Trace Context: https://www.w3.org/TR/trace-context/
- Semantic conventions — HTTP spans: https://opentelemetry.io/docs/specs/semconv/http/http-spans/
- Semantic conventions — GenAI spans: https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-spans/
- Recording exceptions: https://opentelemetry.io/docs/specs/semconv/exceptions/exceptions-spans/
- Span metrics connector: https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/connector/spanmetricsconnector
- Jaeger v2 — Service Performance Monitoring (tab Monitor): https://www.jaegertracing.io/docs/latest/architecture/spm/
- Retry với backoff + jitter trong repo này: [`jitter.py`](jitter.py)

## Lưu ý

- Jaeger v2 cấu hình bằng file YAML (dựa trên OTel Collector), khác `jaegertracing/all-in-one` v1 trong README lab gốc.
- Bản OTel Collector contrib mới đã đổi tên một số component (vd `spanmetrics` → `span_metrics`, exporter `otlp` → `otlp_grpc`). Tên cũ vẫn chạy nhưng in cảnh báo; đọc log container `otel-collector` khi cấu hình không như ý.
- Span đi theo lô (batch) nên có độ trễ vài giây trước khi hiện trên Jaeger; metrics trên tab Monitor cần thêm khoảng 30–60 giây.
