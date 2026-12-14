# So sánh Mô hình API vs Local (gemini/gemini-3.5-flash-lite vs ollama/qwen2.5:7b-instruct)

## Thông tin đối sánh & Phần cứng
- **Model A (API / đối chiếu):** `gemini/gemini-3.5-flash-lite` *(Judge: `ollama/qwen2.5:7b-instruct`)*
- **Model B (Local / đối chứng):** `ollama/qwen2.5:7b-instruct` *(Judge: `gemini/gemini-3.5-flash-lite`)*
- **Phần cứng Model A:** Cloud API (Google Gemini Developer API, Free Tier)
- **Phần cứng Model B:** Windows 11 CPU-only, Intel Core i5-13420H (8C/12T), 15.7 GiB RAM, Ollama v0.40.19, OLLAMA_CONTEXT_LENGTH=8192 (~5.0-5.2 GiB peak RAM); quantization: Q4_K_M
- **Tập đánh giá (`split`):** `dev`
- **Số câu đánh giá:** `60`
- **git_sha:** `9a677cf`

> [!NOTE]
> **Lưu ý độ trễ:** Latency giữa API từ xa và model chạy cục bộ trên CPU **không so sánh trực tiếp** (khác hạ tầng suy luận đám mây vs CPU cục bộ và độ trễ mạng RTT).

## Bảng đối sánh chỉ số chính

| Chỉ số | gemini/gemini-3.5-flash-lite | ollama/qwen2.5:7b-instruct | Ghi chú |
|---|---:|---:|---|
| Recall@5 | 70.83% | 70.83% | Chung (cùng tập ngữ cảnh truy xuất) |
| MRR | 0.5587 | 0.5587 | Chung (cùng tập ngữ cảnh truy xuất) |
| Faithfulness | 56.25% (27/48) | 54.17% (26/48) | Chấm chéo bằng mô hình khác backend sinh |
| Refusal Accuracy | 86.67% | 86.67% | Tỷ lệ từ chối đúng trên toàn mẫu |
| Tool Call Correct | 100.00% | 75.00% | Độ chính xác gọi công cụ nhóm calc |
| Latency p50 | 1.772s | 114.727s | Không so trực tiếp (API từ xa vs CPU cục bộ) |
| Latency p95 | 11.267s | 171.009s | Không so trực tiếp (API từ xa vs CPU cục bộ) |
| Chi phí ước tính | $0.00 (Free tier API) | $0.00 (Local CPU, chỉ tốn điện năng) | Ước tính chi phí API / tự vận hành cục bộ |

## Thống kê bổ sung (độ trễ trung bình & token)

| Chỉ số | gemini/gemini-3.5-flash-lite | ollama/qwen2.5:7b-instruct |
|---|---:|---:|
| Latency trung bình | 3.802s | 101.291s |
| Input tokens | 209,067 | 207,420 |
| Output tokens | 12,284 | 9,676 |
| Thinking tokens | 0 | 0 |

## Chi tiết theo nhóm câu hỏi (`category`)

| Nhóm | Số câu | Recall@5 (chung) | Faithfulness (gemini/gemini-3.5-flash-lite) | Faithfulness (ollama/qwen2.5:7b-instruct) | Từ chối (gemini/gemini-3.5-flash-lite) | Từ chối (ollama/qwen2.5:7b-instruct) |
|---|---:|---:|---:|---:|---:|---:|
| `calc` | 12 | 75.0% | 16.7% | 16.7% | 0 | 0 |
| `multi_turn` | 6 | 100.0% | 100.0% | 66.7% | 0 | 0 |
| `out_of_scope` | 12 | – | 50.0% | 50.0% | 8 | 8 |
| `policy` | 16 | 62.5% | 64.3% | 64.3% | 2 | 2 |
| `procedure` | 14 | 64.3% | 66.7% | 75.0% | 2 | 2 |

## Cấu hình thực nghiệm & Tập con đối sánh

- **Toàn tập `split="dev"` (`112` câu, `87` câu hợp lệ / `25` câu `out_of_scope`):** Chạy 1 lượt `--stage retrieve` dùng chung (`max_tokens=300`, `intfloat/multilingual-e5-small` + BM25 RRF + `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` `k=15` + mở rộng viết tắt + `--enable-rewrite` qua Gemini) đạt **`Recall@5 = 72.41%`**, **`MRR = 0.5519`**.
- **Tập con so sánh (`n=60`, `seed=42`):** Lấy mẫu phân tầng theo `category` và giữ đủ **`12/12`** câu `calc` (`16 policy`, `14 procedure`, `12 out_of_scope`, `12 calc`, `6 multi_turn`; gồm `8` biến thể không dấu). Trên tập con này, cả hai mô hình dùng chung hoàn toàn `eval/contexts_compare_dev60.jsonl` (`0` sai khác ngữ cảnh trên `60/60` câu), với chỉ số retrieval chung **`Recall@5 = 70.83%`** (`34/48` câu hợp lệ) và **`MRR = 0.5587`**.
- **Pipeline sinh & chấm chéo (`min_score=0.05`, `--enable-tools`, `git_sha=9a677cf`):**
  - **API (`gemini/gemini-3.5-flash-lite`):** Cloud API (Google Gemini Developer API, Free Tier, `--max-rpm 10`), được chấm chéo bởi `ollama/qwen2.5:7b-instruct`.
  - **Local (`ollama/qwen2.5:7b-instruct`):** Máy dev Windows 11 **CPU-only**, CPU `13th Gen Intel(R) Core(TM) i5-13420H` (`8` nhân / `12` luồng), RAM hệ thống `15.7 GiB`, Ollama `v0.40.19`, tham số `7.6B`, lượng tử hóa **`Q4_K_M`** (`4.7 GB` đĩa), cấu hình `OLLAMA_CONTEXT_LENGTH=8192` (với `median=3,542.5` / `max=4,467` input token mỗi lượt gọi để tránh cắt ngắn ngữ cảnh ở `num_ctx=4096`), tiêu thụ `~5.0–5.2 GiB` Working Set trên tiến trình `llama-server`; được chấm chéo bởi `gemini/gemini-3.5-flash-lite` (`--max-rpm 10`). Hai giai đoạn `retrieve`/`generate`/`score` nặng RAM chạy tách tiến trình tuyệt đối.

## Phân rã bổ sung theo nhóm câu hỏi (`dev-60`)

| Chỉ số bổ sung | `gemini/gemini-3.5-flash-lite` | `ollama/qwen2.5:7b-instruct` | Ghi chú |
|---|---:|---:|---|
| Faithfulness nhóm tri thức (`policy`, `procedure`, `multi_turn`, `n=32`) | **71.88%** (`23/32`) | 68.75% (`22/32`) | Tách khỏi `calc` và `out_of_scope` |
| Faithfulness nhóm `calc` (`n=12`) | 16.67% (`2/12`) | 16.67% (`2/12`) | Judge chỉ đối chiếu chunk, không có output tool |
| Tỷ lệ câu tri thức có trích dẫn `[n]` (`cited >= 1`, `n=32`) | **100.0%** (`32/32`) | 53.1% (`17/32`) | Ollama bỏ sót `[n]` ở `15/32` câu |
| Từ chối OOS tổng hợp (cứng + LLM mềm, `n=12`) | **100.0%** (`12/12`) | 91.7% (`11/12`) | Ollama trả lời bịa bước ở `dev-seed-43` |
| Đúng ngữ nghĩa nhóm `calc` (`n=12`, hậu kiểm thủ công) | **100.0%** (`12/12`) | 50.0% (`6/12`) | Xem chi tiết lỗi công cụ bên dưới |
| Latency TB trên câu không từ chối (`n=48`) | `4.752s` | `126.613s` | `12` câu chặn cứng có latency `0.0s` |

## Nhận định về Chất lượng, Chi phí & Khả năng tự triển khai

1. **Chất lượng trả lời & Faithfulness:**
   - Khi tính cả `60` câu (`48` câu không từ chối cứng), tỷ lệ `Faithfulness` tổng thể đạt **`56.25%` (`27/48`)** ở Gemini và **`54.17%` (`26/48`)** ở Ollama (`judge_errors=0` ở cả hai bên). Con số tổng thể bị kéo xuống mạnh do **nhóm `calc` (`12` câu) chỉ đạt `16.67%` (`2/12`) ở cả hai mô hình**: câu trả lời tính toán chứa giá trị GPA/xếp loại sinh ra từ hàm Python `compute_gpa`/`check_scholarship`, trong khi `judge_faithfulness()` chỉ đối chiếu với 5 đoạn ngữ cảnh văn bản quy chế nên đánh giá các con số tính mới là không nằm trong ngữ cảnh.
   - Khi tách riêng **32 câu hỏi đáp tri thức thuần (`policy`, `procedure`, `multi_turn`)**, Gemini đạt **`71.88%` (`23/32`)** (đặc biệt `multi_turn` đạt **`100.0%`** `6/6`) dù bị model local nhỏ hơn chấm nghiêm khắc, nhỉnh hơn Ollama **`68.75%` (`22/32`)**.
   - Về **tuân thủ trích dẫn**, Gemini gắn ít nhất 1 nguồn `[n]` hợp lệ trên **`100%` (`32/32`)** câu trả lời tri thức không từ chối, trong khi Ollama chỉ gắn trên **`53.1%` (`17/32`)** (`15` câu trả lời đúng ý nhưng thiếu chỉ mục `[n]`).
2. **Gọi công cụ tính toán (`calc`, `n=12`) & Phòng vệ từ chối (`Refusal Accuracy`):**
   - Nhờ lớp guardrail nhận diện `intent == "calc"` từ Task 13 (cho phép đi qua ngưỡng `min_score=0.05` khi đã nạp `rules`), **Gemini đạt `100.00%` (`12/12`) `tool_call_correct`** và **`12/12` kết luận đúng hoàn toàn** (cả `8/8` câu GPA lẫn `4/4` câu học bổng KKHT).
   - **Ollama chỉ đạt `75.00%` (`9/12`) `tool_call_correct`** theo tiêu chí tên hàm tự động: trượt `dev-calc-02` (quên gắn `category="gdtc"` nên tính cả GDTC thành `3.15` thay vì `3.17`), không gọi tool ở `dev-calc-05` (nói nhầm thiếu số tín chỉ) và `dev-calc-11` (không gọi tool và viện nhầm ngưỡng cũ `15` tín chỉ thay vì `12`). Ngoài ra, hậu kiểm thủ công `4` câu học bổng cho thấy Ollama còn sai tham số ở `dev-calc-09` (tự truyền `min_course_score10=0, min_course_point4=0` dù đề bài nói không có điểm liệt → kết luận sai *không đủ điều kiện*), bỏ sót `min_course_score10=4.2` ở `dev-calc-10` (kết luận sai *đủ điều kiện Giỏi*), và giải thích nhầm ở `dev-calc-12` (nói nhầm GPA `3.68` thuộc nhóm *Khá*). Tổng cộng Ollama chỉ trả lời đúng hoàn toàn **`6/12` (`50.0%`)** câu `calc`.
   - Với **Refusal Accuracy (`86.67%` ở cả hai)**, tầng guardrail + `min_score=0.05` chặn cứng cùng lúc `8/12` câu `out_of_scope` và chặn nhầm `4/48` (`8.3% ≤ 10%`) câu trong phạm vi trước khi tới LLM. Trên `4` câu `out_of_scope` còn lại lọt qua LLM (`dev-seed-05, 23, 41, 43`), Gemini từ chối mềm trung thực đủ **`4/4`** (tổng **`12/12 = 100%`**), còn Ollama từ chối mềm **`3/4`** (tổng **`11/12 = 91.7%`**, bịa quy trình ở `dev-seed-43`).
3. **Chi phí & Ràng buộc độ trễ:**
   - **Chi phí trực tiếp:** Cả hai đạt **`$0.00` phí API trực tiếp** trong đợt đo (`gemini-3.5-flash-lite` trên Free Tier tiêu thụ `209,067` input / `12,284` output / `0` thinking tokens cho `60` câu; `qwen2.5:7b-instruct` tiêu thụ `207,420` input / `9,676` output tokens). Tuy nhiên, Gemini Free Tier bị giới hạn **RPM/RPD** (nhiều người dùng đồng thời cần chuyển gói trả phí theo token hoặc đặt rate-limit), còn bản local chỉ tốn điện năng máy cục bộ khi tự chạy nhưng cần máy chủ có GPU (`>= 8 GB VRAM`) nếu muốn phục vụ trực tuyến.
   - **Độ trễ (không so sánh trực tiếp):** Gemini API đạt `p50=1.772s / p95=11.267s` (`avg=3.802s` toàn mẫu, `4.752s` trên câu không từ chối, đã gồm độ trễ mạng RTT và 2 lượt gọi tool ở `calc`), còn Ollama CPU-only đạt `p50=114.727s / p95=171.009s` (`avg=101.291s` toàn mẫu, `126.613s` trên câu không từ chối). Không so sánh trực tiếp hai con số này do khác biệt hoàn toàn về hạ tầng suy luận (tăng tốc đám mây vs CPU máy tính xách tay).
4. **Khả năng tự triển khai & Quyết định kiến trúc cho CTUT:**
   - Chạy `qwen2.5:7b-instruct` (Q4_K_M) thuần CPU chiếm `~5.0–5.2 GiB` RAM riêng cho `llama-server` và mất `~2 phút/câu`, **không khả thi để tự triển khai phục vụ sinh viên tương tác theo thời gian thực trên VPS CPU giá rẻ**; để tự chủ hoàn toàn dữ liệu nội bộ với model 7B, cần hạ tầng GPU hoặc chấp nhận độ trễ cao/hàng đợi.
   - Do đó, kết quả Task 15 củng cố trực tiếp kiến trúc lai đã chọn cho sản phẩm v1.0: **(1)** dùng **Gemini API (`gemini-3.5-flash-lite`)** cho hỏi đáp quy chế công khai (chất lượng trích dẫn `100%`, gọi tool `100%`, độ trễ p50 `< 2s`, chi phí gần `0`), kết hợp **(2)** các endpoint tất định **`/tools/gpa` và `/tools/scholarship` (0 LLM, `< 10 ms`, `100%` chính xác, không gửi điểm sinh viên ra bên ngoài)**.
