# Báo cáo Day 25: Site Reliability Engineering for AI

**Học viên:** Nguyễn Bình An · **MSSV:** 2A202603606. Đo local ngày 11/12/2026 (UTC+7), seed 25, Python 3.12.10, pytest 9.1.1; Windows 11 Pro 10.0.26300, Intel Core i7-11850H 2.50 GHz, 8 lõi vật lý / 16 logical processors. Mock provider của đề; không gọi LLM thật. Theo thông tin học viên cung cấp, giảng viên cho phép AI toàn phần và repo public; giữ nguyên tài liệu đề gốc.

CP0–CP5 đã đo theo thứ tự; tất cả ngưỡng đo R2–R5 đạt ở lượt `python lab.py all` cuối. Đây là đối chiếu rubric local, không phải điểm 100 chính thức; phần lập luận và lượt chạy lại do giảng viên đánh giá.

## Phần A. SLI, SLO và baseline — CP0–CP1 / R1

**A1.** Availability = HTTP 200 / tổng request. TTFT là thời gian từ gateway nhận request đến token đầu, gồm queue, retry/backoff; TPOT là khoảng thời gian trung bình giữa các token sau token đầu. Tách hai SLI vì TTFT phản ánh thời gian chờ ban đầu, TPOT phản ánh tốc độ streaming. p95 TTFT chỉ xét request thành công; `good_rate` = số request thành công có TTFT ≤800 ms / tổng request, nên không che các request bị loại. Giữ SLO TTFT p95 ≤800 ms, availability ≥99%, cửa sổ 30 ngày trong `submission/slo.json`. SLO là mục tiêu; SLA là cam kết có hậu quả khi vi phạm. Production còn cần quality SLI vì HTTP 200 không chứng minh câu trả lời đúng.

**A2.** CP0: `python check_setup.py` in “Sẵn sàng.”, `python -m pytest tests -q` trên starter đạt **5 passed**; sau đó chạy `python lab.py all --out results/before` trước khi tích hợp. Lưu toàn bộ 16 file baseline/chaos/fairness/ramp/burn và request/span gốc ở `results/before/`, không ghi đè.

Tính lại từ `results/baseline.requests.jsonl`: 137 request, 137 HTTP 200; availability = 1.0000, good rate = 1.0000. Sắp TTFT của n=137 request thành công, lấy chỉ số `min(n-1, int(0.95*n))` = 130 (đếm từ 0): **p95 = 188.0 ms**, khớp `results/baseline.json`; TPOT p95=8.58 ms. Starter cũng có 137 request, success=1.0, TTFT p95=187.0 ms (`results/before/baseline.json`). Đã đối chiếu thêm count/status/p95 của từng chaos và fairness với JSONL, không chỉ đọc summary.

**A3.** 30×24×60 = 43.200 phút; budget 1% = **432 phút = 7 giờ 12 phút** nếu tải đều. 300 req/phút ×43.200 =12.960.000 request, budget **129.600 request lỗi**. Đây là phép tính theo giả định tải đều; replay có lưu lượng ngày/đêm nên không quy đổi trực tiếp thời lượng thành budget thực đo.

## Phần B. Resilience dưới chaos — CP2 / R2

**B1.** Mỗi ô là **success rate / TTFT p95 (ms) / amplification**; `None` nghĩa là không có mẫu thành công. Mỗi dòng chạy riêng bằng harness gốc, các đường dẫn trong bảng chứa `chaos.json` cùng JSONL. Lịch sử policy tương ứng: retry `3a98a95`, breaker `0c8280c`, fallback `0065390`; đầu vào cuối được fingerprint trong `results/chaos.json`.

| Thay đổi tích lũy | errors | outage | ratelimit |
|---|---|---|---|
| Starter · `results/before` | 0.7681 / 171.0 / 1.000 | 0.0000 / None / 1.000 | 0.8519 / 188.0 / 1.000 |
| Retry · `results/stages/retry` | 0.9420 / 203.0 / 1.232 | 0.0000 / None / 2.000 | 0.8519 / 188.0 / 1.000 |
| Breaker · `results/stages/breaker` | 0.9420 / 203.0 / 1.232 | 0.0000 / None / 0.203 | 0.8272 / 219.0 / 0.975 |
| Fallback · `results/stages/fallback` | 1.0000 / 203.0 / 1.290 | 1.0000 / 109.0 / 1.174 | 0.8025 / 172.0 / 0.975 |
| Cuối · `results` | 1.0000 / 172.0 / 1.290 | 1.0000 / 109.0 / 1.174 | 0.8272 / 187.0 / 1.025 |

Retry cứu lỗi 503 ngẫu nhiên nhưng khi model chết chỉ nhân tải; breaker giảm số cuộc gọi vô ích, còn fallback mới khôi phục phục vụ. Bản cuối đạt errors ≥0,97, outage ≥0,95 và amplification cả hai ≤1,6. Fallback share khi outage=1.0000; đây là degradation chất lượng cần giám sát, không coi hai model tương đương.

**B2.** Retry 500/502/503/504 có thể tạm thời; không retry 400/401/403/404 vì phải sửa request/quyền, cũng không retry mọi 5xx như 501. Tổng 2 lần/model; full jitter `U(0,min(0,2;0,05×2^(attempt−1)))` giây tránh retry đồng loạt. Timeout 2 s giới hạn provider call, không tự bảo đảm TTFT 800 ms; admission mới giúp chặn queue. Với request có tác dụng phụ cần idempotency key để tránh lặp giao dịch. Breaker sau 3 lỗi liên tiếp, chờ 2 s rồi chỉ một probe half-open; lock và generation ngăn completion cũ đóng lại breaker vừa mở. Frozen gateway chỉ gọi `allow` trước vòng retry, nên breaker không thể ngắt ngay mọi retry đang chạy; `record` chỉ nhận boolean nên quota cũng có thể làm mở breaker.

**B3.** Quyết định cuối: không retry 429 cùng model; `backoff_delay` vẫn tôn trọng `Retry-After` bằng `max(jitter,retry_after)` nếu được gọi. Thí nghiệm chỉ thêm 429 vào `is_retryable` (`results/stages/retry429/chaos.json`, policy commit `87e95fe`) cho ratelimit success=0.8148, good=0.7778, p95=344.0 ms, amplification=0.975; có **3 request thành công nhưng TTFT >800 ms** (cao nhất 2094.0 ms). Bản cuối không retry 429: success=good=0.8272, p95=187.0 ms, amplification=1.025. Chờ header ≥1 s có thể cứu thêm success nhưng đánh đổi tail latency/good rate; p95 có thể vẫn dưới 800 khi ít hơn 5% mẫu bị trễ. Hai lượt là thí nghiệm end-to-end, có biến thiên lập lịch, không phải trace ghép cặp. Fallback không tăng quota vì bucket provider dùng chung theo key; production nên báo quota và trả Retry-After cho caller thay vì retry storm.

## Phần C. Tenant fairness và admission — CP3 / R3

**C1.** Provider chính có 6 slot, thời gian giữ slot lý thuyết khoảng 0,12+31×0,008=0,368 s, tương ứng 16,30 req/s trước overhead. Mean `total_ms` baseline starter = 0.400708 s/request, proxy capacity 6/W=14.97 req/s. Rate **9,5 req/s/tenant** cùng shop 5 req/s tạo khoảng 14,5 req/s dài hạn; không cam kết từng tenant đều đạt 9,5 khi đồng thời bão hòa. Cap inflight **12** cho phép xấp xỉ 6 request đợi sau 6 slot, giữ TTFT tốt hơn queue không giới hạn; giảm cap xuống 9 khi recent p95≥800 ms, mở lại khi inflight giảm, tránh latch vì latency cũ.

Burst được chọn bằng số đo: gói ứng viên burst 8 từ chối 4/137 request baseline, success=0,9708 (`results/candidate/baseline.json`); burst 12 còn 1/137, success=0,9927 (`results/stages/burst12/baseline.json`); burst 14 đạt 137/137, đồng thời shop good=0,9444 (`results/stages/burst14/`). Chọn **burst 14** để thêm headroom cho burst ngắn, vẫn giữ cap 12 độc lập. Đây là hiệu chỉnh trên seed lab, cần kiểm tải dài/nhiều seed trước production.

**C2.** So sánh `results/before/fairness.json` → `results/fairness.json`:

| Tenant | good rate trước → sau | TTFT p95 ms trước → sau | Status sau |
|---|---|---|---|
| shop | 0.1111 → 0.9722 | 10016.0 → 422.0 | `{'200': 35, '503': 1}` |
| noisy | 0.0525 → 0.3279 | 9937.0 → 438.0 | `{'200': 100, '503': 8, '429': 197}` |

503 `shed` từ chối sớm khi hết admission, 429 `tenant_rate_limit` cô lập tenant quá mức; đổi lại noisy mất request nhưng shop giữ good≥0,90. Trong JSONL cuối, shed có 9 request với total p95=0.0 ms; bucket reject 197 request với total p95=0.0 ms. So với TTFT shop starter khoảng 10 giây, fail fast tránh giữ tài nguyên cho request chắc chắn trễ; client cần backoff và giới hạn retry để không khuếch đại tải.

**C3.** Ba gateway có bucket RAM riêng có thể cho tenant gần gấp ba quota. Production dùng Redis Lua nguyên tử cho refill/check/decrement và quota theo **input/output token**, reservation trước streaming rồi reconciliation khi kết thúc. Admission check và tăng inflight cần cùng một critical section; frozen gateway hiện tách hai thao tác nên vẫn có race nhỏ. Khi scale, phải phân bổ lại quota toàn cụm và xác minh quality của fallback; không chỉ nhân replica giữ nguyên quota cục bộ.

## Phần D. Capacity và Little's law — CP4 / R4

**D1.** Từ `results/before/ramp.csv` và `results/ramp.csv` (mỗi bậc 6 s, 3 tenant, tải Poisson open-loop):

| Offered req/s | Goodput starter | Goodput cuối | Good rate cuối | TTFT p95 cuối ms |
|---:|---:|---:|---:|---:|
| 4 | 3.5 | 3.5 | 1.0 | 172.0 |
| 8 | 6.33 | 6.33 | 1.0 | 188.0 |
| 12 | 11.83 | 11.83 | 1.0 | 390.0 |
| 16 | 17.17 | 16.67 | 0.9524 | 484.0 |
| 20 | 7.33 | 16.33 | 0.8448 | 469.0 |
| 24 | 7.83 | 16.33 | 0.6759 | 516.0 |
| 28 | 3.0 | 16.83 | 0.5706 | 516.0 |

`first_step_below_slo_rps` = 16 trước và 16 sau; định nghĩa harness là bậc đầu good rate<0,99, nghiêm hơn chỉ nhìn p95 các request thành công. Admission có thể giữ nguyên bậc đầu gối nhưng ngăn goodput sụp sau đó. Max goodput = 17.17 → 16.83 req/s; ở 28 req/s, goodput=16.83 = **100.00%** max, đạt ≥80%. Tải open-loop không chờ completion, nên không làm tải tự giảm theo latency như closed-loop/coordinated omission.

**D2.** Từ 137 request primary thành công, một attempt trong `results/baseline.requests.jsonl`, mean W=`total_ms`=0.401606 s, λ=137/15=9.13 req/s; Little cho L=λW≈3.67, dưới 6 slot ở tải này. Proxy 6/W=14.94 req/s so với max goodput đo 16.83. W gồm gateway/network/queue, không phải service time provider riêng; L là ước lượng hệ thống, không đo occupancy slot. Ramp đếm số request tốt của cửa sổ arrival 6 s kể cả drain sau cửa sổ, Poisson và rounding cũng tạo sai khác; không diễn giải max ngắn hạn thành công suất bền vững. Mô hình 0,368 s và đo W giúp kiểm tra bậc độ lớn, không chứng minh equality trên mẫu quá độ.

**D3.** Bậc đo đạt joint good rate≥0,99 và p95≤800 tốt nhất là offered 12 req/s, goodput 11.83 (`results/ramp.csv`). Cho 60 req/s với 25% headroom: mục tiêu 75; cần **ceil(75/11.83)=7 provider replicas** theo giả định mỗi replica giữ được capacity bảo thủ này. Đề xuất 7 gateway theo topology 1:1 là giả định thiết kế vì chưa benchmark gateway độc lập. Giả định cân tải đều, CPU/RAM và quota provider độc lập đủ, không chung nút nghẽn Redis/network; quota tenant phải tăng/phân bổ theo tải mục tiêu. Cần xác minh tải 60–75 req/s dài hạn; chưa triển khai hoặc đo cụm này.

## Phần E. Burn rate, runbook, postmortem — CP5 / R5

**E1.** Burn = error ratio/0,01; cả cửa sổ dài và ngắn phải cùng vượt ngưỡng (`>`). Theo tải đều: 14,4×60/43.200=**2% budget/1 giờ**; 6×360/43.200=**5%/6 giờ**; 1×4.320/43.200=**10%/3 ngày**. Chọn page-fast 60/5 phút, page-slow 360/30, ticket-chronic 4.320/360. Giữ ba rule từ gói sau khi replay đạt đủ tiêu chí; không tune theo tên sự cố hay thời điểm harness. Kết quả `results/alerts.json`:

| Sự cố | Page delay phút | Ticket delay phút | Budget consumed |
|---|---:|---:|---:|
| `fast_burn` | 34 | — | 4.66% |
| `slow_burn` | 273 | — | 2.40% |
| `blip` | — | — | 0.29% |
| `chronic` | — | 2200 | 19.13% |

Fast/slow được page, chronic chỉ ticket, blip không page, `noise_pages`=0. Starter page cả chronic/blip và có 5 noise pages (`results/before/alerts.json`). Các budget trên là phần budget 30 ngày, đã trừ background theo harness. Slow-burn 8% lỗi trong 6 giờ ban đêm chỉ tiêu 2,40% budget toàn kỳ; khác phép tính 5% tại ngưỡng 6× với tải đều. Delay là detection trong timeline mô phỏng, không phải thời gian ACK của người trực.

**E2. Runbook page-fast.**

1. **Xác nhận:** on-call mở incident, ghi thời điểm/tenant bị ảnh hưởng; kiểm burn cả 60 và 5 phút, availability/good rate, TTFT p95, TPOT, offered/goodput, inflight, 429/503/504, amplification, fallback share; so với release/config gần nhất. Không dùng riêng latency mẫu thành công để kết luận hệ thống khỏe.
2. **Khoanh vùng:** tra `correlation_id`, `tenant`, `status`, `reason`, `model`, `fallback`, `attempts`, `ttft_ms`, `total_ms`, input/output tokens trong request JSONL; đối chiếu span qua `trace_id` và `gen_ai.*`. 503 provider trên primary gợi outage; `tenant_rate_limit` gợi noisy/quota; `shed` cộng tail latency cao gợi saturation. Xác minh `/healthz` (process) và `/readyz` (routing/drain), không dùng liveness để thay readiness.
3. **Giảm thiểu theo thứ tự:** xác minh fallback lành mạnh và chất lượng chấp nhận được, cho breaker cách ly primary; giữ retry budget thấp. Nếu noisy/quota, siết bucket đúng tenant và admission, tôn trọng Retry-After; không tăng retry hoặc restart hàng loạt. Nếu trùng release, rollback cấu hình đã kiểm chứng; chỉ scale khi bottleneck/quota và tài nguyên đã được xác minh. Mỗi thay đổi ghi owner/thời gian và kiểm lại SLI, không sửa nhiều biến cùng lúc.
4. **Escalate/đóng:** nếu chưa cải thiện sau 10 phút giảm thiểu hoặc fallback sai chất lượng, gọi incident commander/provider owner; đây là ngưỡng vận hành đề xuất. Chỉ đóng sau khi hai cửa sổ page-fast ngừng firing và availability≥99%, p95≤800 cùng quality ổn định ít nhất 15 phút (mốc đề xuất), có người chịu trách nhiệm follow-up. Không suy ra các mốc này đã xảy ra trong replay.

**E3. Postmortem fast_burn (giả lập, tối đa một trang).**

- **Tóm tắt/tác động:** replay có tỷ lệ lỗi cấu hình 25% trong 60 phút, tiêu 4.66% budget 30 ngày vượt background (`results/alerts.json`). Không có bằng chứng production thật hoặc số khách hàng bị ảnh hưởng.
- **Timeline:** bắt đầu phút 7800 (ngày thứ 6, 10:00 trong timeline, không gán ngày lịch); page phút 7834 (10:34), delay 34 phút; lỗi được mô phỏng tới trước phút 7860 (11:00), sau đó generator trở về background. Không có dữ liệu ACK, hành động giảm thiểu, recovery thực tế hay MTTR của đội trực.
- **Nguyên nhân giả định:** lỗi upstream kéo dài và thiếu cách ly làm availability giảm; replay chỉ cung cấp tỷ lệ lỗi, không xác nhận upstream là nguyên nhân thực. Giới hạn cửa sổ dài tạo detection delay; không quy lỗi cho cá nhân.
- **Điểm tốt/hạn chế:** hai cửa sổ bắt fast/slow mà không đánh thức on-call vì blip/noise; fast page sau 34 phút nên còn khoảng trống phát hiện, và fallback có rủi ro chất lượng chưa đo.
- **Action items đề xuất trước release kế tiếp:** SRE owner đưa replay fast/slow/chronic/blip/noise vào CI và đánh giá thêm detection latency; gateway owner kiểm thử outage, 429, breaker half-open/late completion và tải nhiều seed; product owner định nghĩa quality SLI và điều kiện fallback. Hoàn thành khi có test/evidence được review; chưa coi các hành động production này đã thực hiện.

## Kiểm chứng và đối chiếu 100 điểm

| Rubric | Điểm tối đa | Đối chiếu local |
|---|---:|---|
| R1 A1–A3 | 10 | Định nghĩa SLI, recount p95 khớp, 432 phút /129.600 lỗi; lập luận ở A |
| R2 B1–B3 | 25 | PASS 3 ngưỡng đo; bảng từng hook và thử 429; lập luận ở B |
| R3 C1–C3 | 20 | PASS shop≥0,90; capacity/burst, fail fast, Redis/token; lập luận ở C |
| R4 D1–D3 | 15 | PASS ratio 28≥80%; ramp/Little/replica có giả định; lập luận ở D |
| R5 E1–E3 | 30 | PASS 5 nhóm ngưỡng alert; budget/runbook/postmortem ở E |

`python lab.py all` cuối chạy thành công; các fingerprint policy trong baseline/chaos/fairness/ramp khớp SHA-256 **`5c988c415179eaa0d88903e7458140a782469bcb8144a52cfed0f022e3c178eb`**. Alerts SHA-256 **`05b9278a3e52dd58caa04a910acea07084b733e842469f089bbd88a09a9102de`** khớp replay. 8/8 frozen hashes khớp `FROZEN.sha256`; SLO không nới; không sửa tay `results/`. Checkout Windows ban đầu dùng CRLF; frozen được trả đúng byte blob nguồn LF, không có diff với upstream. Baseline starter có policy hash CRLF `1757254269a92043c5609aa8823e7aaf587b346d21094fdb56dce0026a4ff488`; nội dung tương đương starter ở commit `6615a81` sau chuyển LF→CRLF. Các commit stage giữ policy đúng fingerprint của lượt đo tương ứng.

**Giới hạn tests gốc:** starter `pytest tests -q`: **5 passed**. Sau tối ưu: **3 passed, 2 failed** vì `test_provider_outage_and_rate_limit` cố định `503`/“starter has no fallback”, trong khi policy đúng trả `200` bằng fallback; `test_burn_replay_flags_naive_rule` yêu cầu `blip_paged=True` và `noise_pages>0`, trái mục tiêu R5. Giữ nguyên test/CI, không xfail/skip hoặc nhận biết test để tạo PASS; workflow gốc sẽ báo fail ở hai assertion này. `pytest -q` toàn repo còn collect demo cần server Nginx riêng nên lỗi connection refused; bộ lab chính thức theo Makefile/CI là `pytest tests -q`. `python -m labkit` kiểm hình thức/fingerprint và in “Sẵn sàng nộp.”; không phải grader nội dung hay chứng nhận 100 điểm.

## Ghi chú dùng AI

ChatGPT hỗ trợ tạo gói ứng viên; Codex đọc đề/INTEGRATE, tích hợp từng hook, tối ưu burst bằng đo thật, thử tradeoff 429, viết báo cáo và rà soát/publish theo quyền AI toàn phần do học viên thông báo. Kiểm chứng bằng harness gốc trên máy học viên, recount JSONL, pytest gốc, frozen hashes, labkit và secret/diff scan. Không dùng số benchmark sinh bằng AI, không khẳng định giả định scale/postmortem là sự kiện production. Repository public chỉ thể hiện công bố GitHub; LMS chưa được nộp trong tác vụ này.
