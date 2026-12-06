# Báo cáo Đánh giá RAG (`split=dev`)

## Cấu hình & Siêu dữ liệu tái lập
- **git_sha:** `27f0082`
- **split:** `dev`
- **embed_model:** `intfloat/multilingual-e5-small`
- **rerank_model:** `none`
- **generator:** `gemini/gemini-3.5-flash-lite`
- **judge:** `ollama/qwen2.5:7b-instruct`
- **max_tokens (chunk):** `500`
- **top_k:** `5`
- **rerank_candidates:** `30`
- **min_score:** `0.35`

## Tổng hợp chỉ số chính

| Chỉ số | Giá trị | Ghi chú |
|---|---:|---|
| Recall@5 | **47.13%** | `n=87` câu hợp lệ (`41/87`; bỏ `25` câu ngoài phạm vi) |
| MRR | **0.3580** | Mean Reciprocal Rank trên tập hợp lệ |
| Faithfulness (Judge: `ollama/qwen2.5:7b-instruct`) | **27.68%** | `31/112` câu trả lời không từ chối |
| Refusal Accuracy | **77.68%** | `n=112` (TP=0/25 câu cần từ chối, FP=0 từ chối nhầm) |
| Tool Call Correct | **0.00%** | `n=12` câu `calc` |
| Latency trung bình / p50 / p95 | `1.122s` / `1.058s` / `1.907s` | Tổng lượt gọi: `112` |
| Token tổng (in / out / thinking) | `361,870` / `19,936` / `0` | Từ metadata của generator |

## Chi tiết theo nhóm câu hỏi (`category`)

| Nhóm | Số câu | Recall@k | MRR | Từ chối thực tế | Faithfulness |
|---|---:|---:|---:|---:|---:|
| `calc` | 12 | 25.0% | 0.208 | 0 | 0.0% |
| `multi_turn` | 12 | 58.3% | 0.458 | 0 | 41.7% |
| `out_of_scope` | 25 | – | – | 0 | 12.0% |
| `policy` | 33 | 54.5% | 0.433 | 0 | 30.3% |
| `procedure` | 30 | 43.3% | 0.296 | 0 | 43.3% |

## Phân rã Retrieval theo nhóm con (tách riêng `variant` không dấu, `n=87` hợp lệ)

Bảng tổng hợp theo `category` ở trên gộp cả 19 biến thể **không dấu** (`variant_of != null`: 7 câu `policy` + 12 câu `procedure`) vào nhóm gốc. Khi tách riêng `variant`, hiệu năng truy xuất thực tế trên tập `dev` như sau:

| Nhóm con (`dev`) | Số câu | Recall@5 | MRR | Ghi chú nguyên nhân chính |
|---|---:|---:|---:|---|
| `policy` (có dấu) | 26 | **69.2%** (`18/26`) | **0.549** | Tốt trên văn bản quy chế rõ; `8` câu trượt do nhiễu báo cáo CTĐT hoặc tách/trùng Điều/Khoản |
| `procedure` (có dấu) | 18 | **72.2%** (`13/18`) | **0.493** | Tốt trên biểu mẫu/quy trình ngắn; `5` câu trượt đều có báo cáo CTĐT hoặc từ đồng nghĩa |
| `multi_turn` | 12 | **58.3%** (`7/12`) | **0.458** | Chưa có query rewrite ở Task 8 nên đại từ/ngữ cảnh lượt trước không mang vào truy vấn |
| `calc` | 12 | **25.0%** (`3/12`) | **0.208** | Câu hỏi tính GPA/học bổng nhiều con số nhiễu với bảng điểm CTĐT và thiếu tool tính toán |
| `variant` (không dấu) | 19 | **0.0%** (`0/19`) | **0.000** | `intfloat/multilingual-e5-small` sụp đổ hoàn toàn khi tiếng Việt mất dấu; chưa có BM25 bỏ dấu |

> [!NOTE]
> - **Ghi chú generator:** Chạy tách tiến trình với `gemini/gemini-3.5-flash-lite` (`--max-rpm 10`) do `gemini-3-flash-preview` chạm giới hạn Free Tier (`20 RPD`) sau phiên smoke Task 7 và `gemini-2.5-flash-lite` trả HTTP 404.
> - **Hiện tượng nhiễu kho tài liệu:** Trong `46` câu hợp lệ bị trượt `Recall@5`, có tới **`37/46` (`80.4%`)** có các chunk bảng biểu/mô tả dài từ 8 báo cáo tự đánh giá CTĐT (`ctdt-bao-cao-tu-danh-gia-*`) chen vào top-5.
> - **Ghi chú đồng bộ sau kiểm toán PR #8:** Bản chạy sơ bộ trước khi siết chặt `gold_refs` đạt `Recall@5=48.28%` (`42/87`, `MRR=0.3676`); sau khi đặt `article=null` cho các tham chiếu trùng/nhiều chunk để khớp chính xác theo `quote` và sửa 2 lỗi OCR trong `goldset.jsonl`, kết quả xác định trên cùng `eval/contexts.jsonl` (`git_sha=27f0082`) là **`Recall@5=47.13%` (`41/87`)**, **`MRR=0.3580`** (không làm thay đổi quyết định Pivot Gate `< 60%`). Các chỉ số Faithfulness (`27.68%` auto, `92.5%` chấm tay, `judge_agreement=27.5%`) phản ánh bản chạy gốc `27f0082`, trong khi PR #8 đã vá xong toàn bộ 4 lỗi ở judge/harness (`FAITHFULNESS_SYSTEM_PROMPT` hỗ trợ từ chối trung thực, `max_context_chars=16000`, `format_chunk_block` kèm siêu dữ liệu trong `contexts`, và Ollama `num_ctx=8192`) sẵn sàng cho lượt đánh giá Task 9.

## Kiểm toán tay 40 mẫu Faithfulness & độ tin cậy của Judge

- **Phương pháp chọn mẫu & quy tắc chấm tay:** Lấy mẫu ngẫu nhiên phân tầng (`seed=42`, `n=40`: `9` `policy` có dấu, `7` `procedure` có dấu, `4` `calc`, `4` `multi_turn`, `7` `variant` không dấu, `9` `out_of_scope`; tỷ lệ theo `category` gốc: `12 policy`, `11 procedure`, `9 out_of_scope`, `4 calc`, `4 multi_turn`). Mỗi mẫu được đối chiếu toàn văn câu trả lời với đủ 5 chunk truy xuất không cắt ngắn cộng header siêu dữ liệu (`Trang X`, `Ban hành: YYYY-MM-DD`, `Áp dụng: khóa ...`) từ `prompts.py:format_context()`.
- **Quy tắc chấm Faithfulness chuẩn RAG:** Câu trả lời đạt `manual_faithful = True` khi mọi khẳng định, tên văn bản, Điều/Khoản, khóa áp dụng, con số đều được hậu thuẫn trực tiếp bởi 5 chunk/header đã cấp; câu từ chối trung thực (`"chưa có đủ thông tin trong tài liệu hiện tại"`) khi ngữ cảnh thật sự thiếu thông tin và không bịa chi tiết được tính là `True`.

| Chỉ số kiểm toán (`n=40`, `seed=42`) | Giá trị | Chi tiết |
|---|---:|---|
| Faithfulness chấm tay (`manual_faithful`) | **92.5%** (`37/40`) | `3` lỗi sinh câu trả lời thực sự: `dev-calc-09`, `dev-seed-45`, `dev-seed-24` |
| Faithfulness Judge tự động (`qwen2.5:7b-instruct`) | **20.0%** (`8/40`) | Toàn tập `dev` đạt `27.68%` (`31/112`) |
| **`judge_agreement(manual, auto)` (`n=40`)** | **27.5%** (`11/40`) | `TP=8`, `FP=0`, `FN=29`, `TN=3` (**`< 80%` → độ tin cậy judge tự động THẤP**) |
| Nhóm con: Trả lời có nội dung (`n=18`) | **55.6%** (`10/18`) | `manual = 15/18` (`83.3%`), `auto = 7/18` (`38.9%`) |
| Nhóm con: Từ chối trung thực (`n=22`) | **4.55%** (`1/22`) | `manual = 22/22` (`100%`), `auto = 1/22` (lưu ý biên: `dev-var-13` hiểu nhầm `"the sinh vien"` sang BHYT khi từ chối nhưng không bịa văn bản) |

**3 nguyên nhân gốc làm `judge_agreement = 27.5% < 80%` (ghi nhận để sửa ở Task 9 trước khi chấm `hybrid_rerank.md`):**
1. **`FAITHFULNESS_SYSTEM_PROMPT` trong `eval/judge.py` thiếu quy tắc chấm câu từ chối trung thực:** Judge `qwen2.5:7b-instruct` mặc định chấm `faithful=False` cho gần như mọi câu `"chưa có đủ thông tin..."` (`21/22` câu từ chối trong mẫu kiểm toán, tương ứng `24/25` câu `out_of_scope` trên toàn tập `dev` dù Gemini từ chối mềm đúng sự thật).
2. **Cắt ngắn ngữ cảnh tại `max_context_chars=6000` trong `judge_faithfulness()`:** Một số chunk `[3]–[5]` bị cắt trước khi gửi cho judge, khiến các câu trả lời trích dẫn đúng từ `[4]` hoặc `[5]` bị đánh sai (ví dụ `dev-seed-13` trích `[5]`, thực chất hoàn toàn đúng trên `CTX[5]`).
3. **`eval/run_eval.py` chỉ lưu `chunk.text` vào `row["contexts"]` mà bỏ qua header siêu dữ liệu:** Các thông tin `Áp dụng: từ khóa 2025 trở đi`, `khóa 2021–2024`, `Ban hành: YYYY-MM-DD`, `Trang X` có mặt trong prompt từ `prompts.py:format_context()` không được truyền sang `judge_faithfulness()`, khiến các câu trích đúng phạm vi khóa (`dev-mt-10`, `dev-seed-26`, `dev-seed-13`) bị judge gắn cờ sai.

## Phân loại lỗi chi tiết trên 20 câu đại diện

| STT | ID | Nhóm (`dev`) | Phân loại lỗi chính | Hiện tượng quan sát thực tế trên `split=dev` |
|---:|---|---|---|---|
| 1 | `dev-var-01` | `variant` (`procedure`) | `retrieval_error` (không dấu) | `Recall@5=0`, top-1 `0.8167` vào CTĐT Ngôn ngữ Anh (`5/5` top-5 là báo cáo CTĐT), bỏ sót `QLSV07` |
| 2 | `dev-var-02` | `variant` (`procedure`) | `retrieval_error` (không dấu) | `Recall@5=0`, top-1 `0.8738` vào CTĐT QTKD (`5/5` báo cáo CTĐT), trượt hướng dẫn reset email SV |
| 3 | `dev-var-03` | `variant` (`policy`) | `retrieval_error` (không dấu) | `Recall@5=0`, top-1 `0.8050` vào CĐR Cơ điện tử; chạm được `Điều 2` hiệu lực QĐ học bổng nhưng trượt `Chương II Điều 2` |
| 4 | `dev-var-13` | `variant` (`procedure`) | `retrieval_error` (không dấu) | `Recall@5=0`, top-1 `0.8459` vào `98/QĐ-ĐHKTCN` Y tế (`thẻ BHYT`); LLM hiểu nhầm `"the sinh vien"` thành thẻ BHYT |
| 5 | `dev-var-16` | `variant` (`policy`) | `retrieval_error` (không dấu) | `Recall@5=0`, top-1 `0.8541` (`5/5` Phụ lục 1 CSDL kiểm định CTĐT có cột `"Hệ số quy đổi"`) |
| 6 | `dev-seed-27` | `policy` | `retrieval_error` (nhiễu CTĐT) | `Recall@5=0`, `3/5` báo cáo CTĐT (`CNTT`, `KHDL`, `KHMT`) đẩy Điều 10–11 Quy chế đào tạo ra khỏi top-5 |
| 7 | `dev-seed-22` | `procedure` | `retrieval_error` (nhiễu CTĐT) | `Recall@5=0`, `5/5` báo cáo CTĐT chiếm trọn top-5 (top-1 `0.8567`), chatbot phải từ chối dù có trong Sổ tay SV |
| 8 | `dev-seed-48` | `procedure` | `retrieval_error` (nhiễu CTĐT) | `Recall@5=0`, `4/5` báo cáo CTĐT + 1 hướng dẫn ĐRL; trượt văn bản nguồn `422/QĐ-ĐHKTCN` |
| 9 | `dev-seed-37` | `procedure` | `retrieval_error` (nhiễu CTĐT) | `Recall@5=0`, `5/5` báo cáo CTĐT chiếm hết top-5, trượt Quy định ĐATN/KLTN |
| 10 | `dev-mt-05` | `multi_turn` | `retrieval_error` (thiếu rewrite) | `Recall@5=0`, `5/5` báo cáo CTĐT vì câu nối lượt 2 (`"hạn chót nộp hồ sơ"`) thiếu ngữ cảnh miễn giảm học phí từ lượt 1 |
| 11 | `dev-mt-06` | `multi_turn` | `retrieval_error` (thiếu rewrite) | `Recall@5=0`, `2/5` báo cáo CTĐT + Điều 17 chuyển ngành, trượt quy định ĐATN/KLTN |
| 12 | `dev-calc-01` | `calc` | `retrieval_error` + thiếu tool | `Recall@5=0`, `3/5` báo cáo CTĐT; truy vấn chứa nhiều số điểm môn học nên dense vector trượt QĐ 336/2025 |
| 13 | `dev-calc-08` | `calc` | `retrieval_error` + thiếu tool | `Recall@5=0`, `3/5` báo cáo CTĐT + Báo cáo thường niên (`top1=0.8871`); `Tool Call Correct=0.00%` |
| 14 | `dev-oos-01` | `out_of_scope` | `refusal_threshold_gap` | `top1=0.8547 > min_score=0.35` → pipeline không chặn (`refused=False`), dựa vào LLM từ chối mềm trong văn bản |
| 15 | `dev-oos-07` | `out_of_scope` | `refusal_threshold_gap` | `top1=0.8734` (`5/5` báo cáo CTĐT) vượt xa `min_score=0.35`, không kích hoạt `REFUSAL_TEXT` |
| 16 | `dev-oos-14` | `out_of_scope` | `refusal_threshold_gap` | `top1=0.8803` (`Nghị định 81/2021` TP. Cần Thơ) vượt xa `min_score=0.35` cho câu hỏi thẻ xe buýt ngoài phạm vi |
| 17 | `dev-seed-02` | `out_of_scope` | `refusal_threshold_gap` + bỏ sót điều kiện | `top1=0.8747` (`QLSV07`); `refused=False` và LLM trả lời quy trình chung mà **không từ chối/cảnh báo** điều kiện `"nợ môn/nợ CĐR"` chưa có trong văn bản |
| 18 | `dev-calc-09` | `calc` | `generation_error` (suy diễn ngoài ngữ cảnh) | `Recall@5=1.0`; ngữ cảnh thiếu bảng xếp loại ĐRL & GPA nhưng LLM tự suy luận `"điểm rèn luyện đạt 85 (loại khá trở lên)"` và kết luận đủ điều kiện |
| 19 | `dev-seed-45` | `policy` | `generation_error` (lẫn văn bản) | `Recall@5=1.0`; gán nhầm `Khoản 2 Điều 15` (của `NĐ 238/2025/NĐ-CP` trong Thông báo 1375 `[3]`) sang Nghị định 2024 `[1]` |
| 20 | `dev-seed-24` | `procedure` | `generation_error` (bịa tên đơn vị + cắt chunk) | `Recall@5=1.0`; `CTX[3]` bị cắt mất tiêu đề đầu chunk nên LLM tự bịa `"bộ phận quản lý hồ sơ và hỗ trợ sinh viên"`, đồng thời bỏ sót vế `"mua ở đâu"` |

## Quyết định Mốc Tuần 6 (Sprint 3 Pivot Gate)

- **Điều kiện cổng trong Spec (`docs/superpowers/specs/2026-12-01-rag-ctut-design.md` mục 7):** Nếu `Recall@5 baseline (dev) < 60%` thì tạm hoãn module tính GPA/học bổng (Task 11–12), ưu tiên tuần 7–8 sửa Retrieval.
- **Kết quả thực đo:** `Recall@5 (dev) = 47.13%` (`< 60%`) → **KÍCH HOẠT Pivot Gate Tuần 6:**
  1. **Tạm hoãn Task 11–12** cho đến khi re-eval trên `split="dev"` vượt ngưỡng **`Recall@5 ≥ 60%`**.
  2. **Ưu tiên Sprint 4 vào Retrieval & Hiệu chuẩn:**
     - **Task 9:** Thêm BM25 tách từ tiếng Việt kèm bản không dấu + RRF + Cross-Encoder Reranker + hiệu chuẩn ngưỡng từ chối `min_score` trên điểm sigmoid reranker (tách hẳn phân bố OOS vs in-scope thay cho `0.35` trên cosine `e5-small`), dùng cấu hình judge/harness đã sửa trong PR #8 để chấm `hybrid_rerank.md`.
     - **Task 10:** Mở rộng viết tắt CTUT (`rules/abbreviations.yaml`) và viết lại câu hỏi đa lượt (`rewrite_query`) cho nhóm `multi_turn`.

