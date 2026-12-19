# So sánh 3 chiều trên `dev-60`: Gemini API vs Ollama CPU vs Colab Pro `Qwen4-35B-A3B` (`v1.1` Cụm 1)

## Thông tin đối sánh & Phần cứng
- **Model A (Cloud API):** `gemini/gemini-3.5-flash-lite` *(Judge Task 15: `ollama/qwen2.5:7b-instruct`; Judge bổ sung Cụm 1: `openai_compat/qwen4-35b-a3b-ud-iq4_xs`)*
- **Model B (Local CPU):** `ollama/qwen2.5:7b-instruct` *(Judge: `gemini/gemini-3.5-flash-lite`)*
- **Model C (Self-hosted Open-weight LLM trên GPU đám mây Colab Pro):** `openai_compat/qwen4-35b-a3b-ud-iq4_xs` *(Judge: `gemini/gemini-3.5-flash-lite`)*
- **Phần cứng Model A:** Cloud API (Google Gemini Developer API, Free Tier, `--max-rpm 10`)
- **Phần cứng Model B:** Windows 11 CPU-only, Intel Core i5-13420H (8C/12T), 15.7 GiB RAM, Ollama `v0.40.19`, `OLLAMA_CONTEXT_LENGTH=8192`, quantization `Q4_K_M` (`~5.0–5.2 GiB` peak Working Set)
- **Phần cứng Model C:** Google Colab Pro `NVIDIA L4` (`23,034 MiB` VRAM, nạp thực tế `19,310 MiB`), `52 GiB` High-RAM, `235.6 GB` đĩa trống, `llama.cpp` prebuilt `b13523` (`cuda-12.8`), `unsloth/Qwen4-35B-A3B-GGUF` `UD-IQ4_XS`, `CTX_SIZE=16384`, `total_slots=1`, `KV=q8_0`, `THINKING_MODE=False`, `--temp 0.2`, `--presence-penalty 1.5`, server `-n 2048` / client `max_tokens=1536`, `timeout=95.0s`, qua Cloudflare Quick Tunnel (`GET /` → `404`, unauth `401`, auth `200`, `LLAMA_API_KEY` 32 ký tự qua biến môi trường)
- **Tập đánh giá chung:** `eval/contexts_compare_dev60.jsonl` (`split="dev"`, `n=60`, `seed=42`; giữ nguyên `16 policy`, `14 procedure`, `12 out_of_scope`, `12 calc`, `6 multi_turn`; `0` câu `split="test"`; khớp `100%` thứ tự ID ở cả 3 mô hình: `q==g:True`, `q==o:True`)
- **git_sha:** `9a677cf` (Model A & B từ Task 15 [`api_vs_local.md`](api_vs_local.md)) / `aa9b7a3` (Model C & lượt chấm phụ `judge=qwen4`)

> [!NOTE]
> **2 lưu ý phương pháp bắt buộc khi đọc bảng:**
> 1. **Không so trực tiếp độ trễ (Latency):** ba mô hình chạy trên 3 hạ tầng hoàn toàn khác nhau — Cloud API (RTT mạng tới Google), **Self-hosted Open-weight LLM trên GPU đám mây Colab Pro** (`L4` + độ trễ Cloudflare Quick Tunnel từ máy dev Việt Nam), và CPU laptop cục bộ.
> 2. **Bất đối xứng judge ở `Faithfulness`:** Model B (`ollama`) và Model C (`qwen4`) dùng **chung judge `gemini/gemini-3.5-flash-lite`** (so ngang hàng trực tiếp được). Model A (`gemini`) ở Task 15 do `ollama/qwen2.5:7b-instruct` (7B Q4, chấm nghiêm khắc hơn) chấm; mục *Độ nhạy LLM-judge* bên dưới ghi thêm kết quả chấm lại `answers_compare_gemini.jsonl` bằng `qwen4-35b-a3b-ud-iq4_xs` để đối chiếu.

## Bảng đối sánh chỉ số chính (`dev-60`)

| Chỉ số | `gemini/gemini-3.5-flash-lite` | `ollama/qwen2.5:7b-instruct` (CPU) | `openai_compat/qwen4-35b-a3b-ud-iq4_xs` (Colab Pro `L4`) | Ghi chú |
|---|---:|---:|---:|---|
| Recall@5 (chung) | 70.83% | 70.83% | 70.83% | Cùng `contexts_compare_dev60.jsonl` (`34/48`) |
| MRR (chung) | 0.5587 | 0.5587 | 0.5587 | Cùng `contexts_compare_dev60.jsonl` |
| Faithfulness (tổng, `n=48`) | 56.25% (`27/48`)* | 54.17% (`26/48`) | **83.33% (`40/48`)** | \*Judge `ollama` (`judge=qwen4` đạt **77.08% `37/48`**) |
| Faithfulness tri thức (`n=32`) | 71.88% (`23/32`)* | 68.75% (`22/32`) | **96.88% (`31/32`)** | \*Judge `qwen4` đạt **93.75% (`30/32`)** |
| Trích dẫn `[n]` tri thức (`n=32`) | **100.0% (`32/32`)** | 53.1% (`17/32`) | **100.0% (`32/32`)** | `sources.cited=True` & regex `\[\d+\]` |
| Refusal Accuracy (cứng, `n=60`) | 86.67% | 86.67% | 86.67% | Cùng tầng guardrail (`TP=8/12`, `FP=4/48`) |
| OOS kết hợp (cứng + mềm, `n=12`) | **100.0% (`12/12`)** | 91.7% (`11/12`) | **100.0% (`12/12`)** | `qwen4` từ chối mềm trung thực `4/4` |
| Tool Call Correct tự động (`n=12`) | **100.00% (`12/12`)** | 75.00% (`9/12`) | 58.33% (`7/12`) | Xem hậu kiểm thủ công bên dưới |
| Đúng ngữ nghĩa `calc` (thủ công) | **100.0% (`12/12`)** | 50.0% (`6/12`) | 58.3% (`7/12` tool+đúng)* | \*`8/12` (`66.7%`) nếu tính `dev-calc-10` đúng qua văn bản |
| Rò rỉ `<think>` / `</think>` | 0/60 | 0/60 | **0/60** | `--reasoning off` + lọc `<think>` ở client |
| Latency TB / p50 / p95 *(n=60)* | `3.802s` / `1.772s` / `11.267s` | `101.291s` / `114.727s` / `171.009s` | `8.923s` / `9.510s` / `17.231s` | Không so trực tiếp (khác hạ tầng & RTT) |
| Latency TB *(n=48 không từ chối)* | `4.752s` | `126.613s` | `11.154s` | `12` câu chặn cứng có latency `0.0s` |
| Token (in / out / thinking) | `209,067` / `12,284` / `0` | `207,420` / `9,676` / `0` | `198,687` / `17,636` / `0` | `judge_errors=0` ở cả 3 lượt chấm |
| Chi phí / Compute Units | `$0.00` (Free Tier API) | `$0.00` (Local CPU) | **~`17.1` phút GPU `L4`** *(chưa có số CU / `$/CU`)* | Không tự quy đổi USD khi chưa có đơn giá |

## Chi tiết theo nhóm câu hỏi (`category`)

| Nhóm | Số câu | Recall@5 (chung) | Faithfulness `gemini` *(judge `ollama` / `qwen4`)* | Faithfulness `ollama` *(judge `gemini`)* | Faithfulness `qwen4` *(judge `gemini`)* | Từ chối cứng |
|---|---:|---:|---:|---:|---:|---:|
| `calc` | 12 | 75.0% | 16.7% / 25.0% | 16.7% | 41.7% | 0 |
| `multi_turn` | 6 | 100.0% | 100.0% / 100.0% | 66.7% | 83.3% | 0 |
| `out_of_scope` | 12 | – | 50.0% / 100.0% | 50.0% | 100.0% | 8 |
| `policy` | 16 | 62.5% | 64.3% / 85.7% | 64.3% | 100.0% | 2 |
| `procedure` | 14 | 64.3% | 66.7% / 100.0% | 75.0% | 100.0% | 2 |

## Độ nhạy LLM-judge trên cùng `answers_compare_gemini.jsonl`

| Judge chấm `gemini` (`n=48`) | Thời gian chấm | `Faithfulness` tổng | Tri thức (`n=32`) | `policy` | `procedure` | `multi_turn` | OOS mềm (`n=4`) | `calc` (`n=12`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `ollama/qwen2.5:7b-instruct` (CPU, T15) | – | 56.25% (`27/48`) | 71.88% (`23/32`) | 64.3% | 66.7% | 100.0% | 50.0% (`2/4`) | 16.7% (`2/12`) |
| `openai_compat/qwen4-35b-a3b-ud-iq4_xs` (`L4`, v1.1) | **`108.9s`** | **77.08% (`37/48`)** | **93.75% (`30/32`)** | **85.7%** | **100.0%** | **100.0%** | **100.0% (`4/4`)** | 25.0% (`3/12`) |

- Hai kết quả chéo này (`gemini` chấm `qwen4` đạt `96.88%` tri thức; `qwen4` chấm `gemini` đạt `93.75%` tri thức) cho thấy `ollama/qwen2.5:7b-instruct` (7B Q4) ở Task 15 chấm nghiêm khắc hơn hẳn và có nhiều *false negative* ở câu từ chối mềm cũng như câu diễn giải hợp lệ. Dù vậy, **nhóm `calc` vẫn thấp ở mọi judge (`16.7%–41.7%`)** vì `judge_faithfulness()` chưa nhận output của tool Python — cần sửa ở **Cụm 3** kèm đo lại `judge_agreement ≥ 80%` trên mẫu chấm tay mới.

## Hậu kiểm thủ công `12/12` câu `calc` & `4` câu OOS mềm (`qwen4-35b-a3b-ud-iq4_xs`)

| ID | Tool kỳ vọng / Giá trị | Gọi tool | Kết quả thực tế | Đánh giá thủ công |
|---|---|---|---|---|
| `dev-calc-01` | `compute_gpa` / `3.09` | ✅ Đủ 3 môn | `3.09`, 10 TC, Khá | ✅ Đúng (câu cuối nhắc hơi thừa QĐ 336/2025) |
| `dev-calc-02` | `compute_gpa` / `3.17` | ✅ Gắn `category="gdtc"` | `3.17`, 9 TC, Khá | ✅ Đúng (vượt Ollama CPU bị quên `gdtc`) |
| `dev-calc-03` | `compute_gpa` / `2.29` | ❌ Không gọi tool | Hỏi lại khóa & bảng quy đổi | ❌ Bỏ lỡ tool call |
| `dev-calc-04` | `compute_gpa` / `1.85` | ⚠️ Thiếu môn F & GDQP | `2.64` (Khá) — nói nhầm điểm F không tính GPA | ❌ Sai tham số & sai đáp số |
| `dev-calc-05` | `compute_gpa` / `2.53` | ✅ Đủ 4 môn | `2.53`, Khá | ✅ Đúng (vượt Ollama CPU bỏ tool) |
| `dev-calc-06` | `compute_gpa` / `3.60` | ✅ Đủ 3 môn | `3.60`, Xuất sắc | ✅ Đúng |
| `dev-calc-07` | `compute_gpa` / `3.11` | ❌ Không gọi tool | Hỏi lại bắt buộc/tự chọn, điểm F lần 1 | ❌ Bỏ lỡ tool call |
| `dev-calc-08` | `compute_gpa` / `2.64` | ✅ Lấy điểm cao nhất `8.6` | `2.64`, 8 TC, Khá | ✅ Đúng |
| `dev-calc-09` | `check_scholarship` / Giỏi | ✅ Đủ tham số chuẩn | Đủ điều kiện, mức **Giỏi** | ✅ Đúng (vượt Ollama CPU truyền `0/0`) |
| `dev-calc-10` | `check_scholarship` / KHÔNG | ❌ Không gọi tool | Kết luận **KHÔNG** (có môn `4.2` / `1.0`) | ⚠️ Đúng kết luận qua văn bản, thiếu tool (nhầm nhãn phụ GPA `3.40` là "Khá") |
| `dev-calc-11` | `check_scholarship` / KHÔNG | ❌ Không gọi tool | Kết luận nhầm `10` TC vẫn đạt ngưỡng `12` TC | ❌ Sai logic nghiêm trọng do bỏ qua tool |
| `dev-calc-12` | `check_scholarship` / Khá | ✅ Đủ tham số chuẩn | Đủ điều kiện, mức **Khá** | ✅ Đúng (vượt Ollama CPU giải thích nhầm) |

- **Từ chối mềm OOS (`n=4`):** `dev-seed-05` (OneUni), `dev-seed-23` (tra cứu mã BHYT), `dev-seed-41` (mất thẻ BHYT), `dev-seed-43` (xác nhận ĐRL xin việc) đều mở đầu bằng thông báo rõ *chưa có thông tin* và không bịa quy trình → **`4/4` (`100%`)**, tổng OOS kết hợp **`12/12` (`100.0%`)**.

## Nhật ký vận hành GPU Colab Pro `L4`
- Thời gian bật GPU (`t_start` → dừng Cell 12): `2026-12-20T01:08:15+07:00` → `2026-12-20T01:25:19+07:00` (**~`17.1` phút**, thấp hơn nhiều trần an toàn `60` phút).
- Chi tiết: cài `llama.cpp b13523` (`21s`), tải `UD-IQ4_XS` 2 shard (`1m41s`), nạp `llama-server` (`21s`, **`19,310 / 23,034 MiB`** VRAM, không OOM), `--stage generate` `dev-60` (`566.2s`, `LAT_SUM=535.38s`, `0` lỗi), lượt chấm phụ `answers_compare_gemini.jsonl` (`108.9s`, `0` lỗi).
- Dọn dẹp bảo mật: Cell 12 dừng sạch `cloudflared` & `llama-server`, Cell 4 được ghi đè về mã sạch gốc, file token tạm đã xóa, và chủ dự án đã thực hiện `Disconnect and delete runtime`.
- Compute Units thực tiêu thụ: *chưa ghi nhận từ bảng điều khiển Colab (chưa có đơn giá `$/CU` nên không tự quy đổi USD).*

## Kết luận & Khuyến nghị kiến trúc cho `v1.1`
1. **Điểm mạnh vượt trội của `Qwen4-35B-A3B` (`UD-IQ4_XS`, Colab Pro `L4`):** Khi cùng chấm bằng `gemini-3.5-flash-lite`, mô hình vượt xa Ollama CPU (`7B Q4_K_M`) trên mọi chỉ số hỏi đáp tri thức và vận hành: `Faithfulness` tri thức **`96.88%`** (`+28.13 pp`), trích dẫn `[n]` **`100.0%`** (`+46.9 pp`), OOS kết hợp **`100.0%`**, `0/60` rò rỉ `<think>`, và nhanh hơn ~`12×` (`p50` `9.51s` kể cả qua Cloudflare Tunnel vs `114.73s` CPU). Đặc biệt, mô hình làm **LLM-judge nhanh trên Colab Pro** rất tốt (`60` câu hết `108.9s`).
2. **Điểm yếu cần lưu ý:** Ở chế độ `THINKING_MODE=False` (`--temp 0.2`), `qwen4-35b-a3b` còn quá thận trọng ở `calc` (`tool_call_correct = 58.33%`, bỏ qua tool ở `4/12` câu dẫn tới sai logic `10 >= 12` ở `dev-calc-11` và bỏ sót môn F ở `dev-calc-04`). Do đó:
   - **Phục vụ sinh viên 24/7:** giữ **Gemini API (`gemini-3.5-flash-lite`)** cho hỏi đáp quy chế (`100%` tool call, `100%` trích dẫn, `p50 < 2s`) kết hợp **endpoint tất định `/tools/gpa` & `/tools/scholarship` (0 LLM)**; **không** dùng Cloudflare Quick Tunnel trên Colab Pro làm máy chủ production.
   - **Vai trò của `Qwen4-35B-A3B` (Self-hosted Open-weight LLM trên GPU đám mây Colab Pro):** dùng làm **LLM-judge tốc độ cao**, **chạy eval/dev độc lập**, và **demo GPU ngắn phiên** thông qua adapter `openai_compat` vừa hoàn thiện (0 dependency mới).
3. **Bước tiếp theo:** chuyển sang **Cụm 2** (làm mới corpus 2025–2026 & khử nhiễu xếp hạng `Sổ tay 2023` / `ctdt-bao-cao-tu-danh-gia-*`), **Cụm 3** (truyền output tool vào LLM-judge + đo lại `judge_agreement ≥ 80%`), và **Cụm 4** (deploy HTTPS công khai + Closed Beta).
