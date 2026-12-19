# Báo cáo Đánh giá RAG (`split=test`)

## Cấu hình & Siêu dữ liệu tái lập
- **git_sha:** `e98e2ce`
- **split:** `test`
- **retriever_mode:** `hybrid`
- **rewrite_enabled:** `True`
- **tools_enabled:** `True`
- **embed_model:** `intfloat/multilingual-e5-small`
- **rerank_model:** `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`
- **generator:** `gemini/gemini-3.5-flash-lite`
- **judge:** `ollama/qwen2.5:7b-instruct`
- **max_tokens (chunk):** `300`
- **top_k:** `5`
- **rerank_candidates:** `15`
- **min_score:** `0.05`

## Tổng hợp chỉ số chính

| Chỉ số | Giá trị | Ghi chú |
|---|---:|---|
| Recall@5 | **63.89%** | `n=36` câu hợp lệ (bỏ `12` câu ngoài phạm vi) |
| MRR | **0.5486** | Mean Reciprocal Rank trên tập hợp lệ |
| Faithfulness (Judge: `ollama/qwen2.5:7b-instruct`) | **68.29%** | `28/41` câu trả lời không từ chối |
| Refusal Accuracy | **89.58%** | `n=48` (TP=7/12 câu cần từ chối, FP=0 từ chối nhầm) |
| Tool Call Correct | **100.00%** | `n=6` câu `calc` |
| Latency trung bình / p50 / p95 | `1.166s` / `1.235s` / `2.118s` | Tổng lượt gọi: `48` |
| Token tổng (in / out / thinking) | `162,324` / `8,102` / `0` | Từ metadata của generator |

## Chi tiết theo nhóm câu hỏi (`category`)

| Nhóm | Số câu | Recall@k | MRR | Từ chối thực tế | Faithfulness |
|---|---:|---:|---:|---:|---:|
| `calc` | 6 | 66.7% | 0.458 | 0 | 16.7% |
| `multi_turn` | 6 | 83.3% | 0.667 | 0 | 66.7% |
| `out_of_scope` | 12 | – | – | 7 | 60.0% |
| `policy` | 17 | 41.2% | 0.353 | 0 | 82.4% |
| `procedure` | 7 | 100.0% | 1.000 | 0 | 85.7% |

---

## Đối chiếu từng dòng KPI Tuần 12 (`split="test"` đóng băng, `n=48`)

Căn cứ bảng mục tiêu chốt sau Baseline trong [`docs/superpowers/specs/2026-12-01-rag-ctut-design.md`](../../docs/superpowers/specs/2026-12-01-rag-ctut-design.md) (§7):

| Chỉ số KPI | Mục tiêu Tuần 12 | Thực đo (`test`, `n=48`, `e98e2ce`) | Trạng thái | Ghi chú & Nguyên nhân |
|---|---|---|---|---|
| Quy mô Gold set | `≥ 150` câu, `≥ 20%` OOS | **`160` câu** (`112 dev` + `48 test`), **`23.1%` OOS** (`37/160`) | **Đạt** | Không rò rỉ `questions_seed.txt` sang `test` (`0` câu) |
| Recall@5 toàn tập hợp lệ | `≥ 75%` | **`63.89%`** (`23/36`) | **Chưa đạt** (`-11.11 pp`) | Nhóm `policy` kéo giảm (`41.18%`, `7/17`) do văn bản trùng/tổng hợp cạnh tranh top-5 |
| Recall@5 có dấu (`policy` + `procedure`) | `≥ 80%` | **`65.00%`** (`13/20`: `policy 50.0%`, `procedure 100.0%`) | **Chưa đạt** (`-15.00 pp`) | `procedure` đạt tuyệt đối `6/6`; `policy` trượt `7/14` câu có dấu |
| Recall@5 biến thể không dấu (`variant`) | `≥ 65%` | **`25.00%`** (`1/4`) | **Chưa đạt** (`-40.00 pp`) | Mẫu rất nhỏ (`n=4`): `3` câu trượt (`test-var-01..03`) là bản bỏ dấu của đúng `3` câu `policy` cũng trượt bản có dấu (`test-pol-01, 06, 15`) |
| Faithfulness (Judge: `qwen2.5:7b-instruct`) | `≥ 85%` | **`68.29%`** (`28/41`, `judge_errors=0`) — tri thức thuần: **`80.00%`** (`24/30`) | **Chưa đạt** | Artifact chấm `calc` (`1/6 = 16.7%`) kéo giảm **`-8.85 pp`** (`77.14% → 68.29%`) và `out_of_scope` từ chối mềm (`3/5 = 60.0%`) kéo giảm **`-2.86 pp`** (`80.00% → 77.14%`); tổng **`-11.71 pp`**; riêng `policy` đạt `82.4%`, `procedure` đạt `85.7%` |
| Refusal Accuracy toàn tập | `≥ 85%` | **`89.58%`** (`43/48`) | **Đạt** | Chặn cứng `TP=7/12`, `FP=0/36` |
| OOS hard-refusal `TP` | `≥ 80%` | **`58.33%`** (`7/12`) — kết hợp từ chối mềm LLM: **`100.00%`** (`12/12`) | **Chưa đạt** *(hard gate)* | `5/5` câu còn lại (`test-oos-03, 04, 05, 07, 10`) đều được LLM từ chối trung thực trong văn bản |
| Tỷ lệ từ chối nhầm `FP` | `≤ 10%` | **`0.00%`** (`0/36`) | **Đạt** | Không chặn nhầm bất kỳ câu trong phạm vi nào |
| Tool Call Correct (`calc`) | `100%` | **`100.00%`** (`6/6` tự động **và** `6/6` ngữ nghĩa) | **Đạt** | Toàn bộ test đơn vị/tích hợp GPA & học bổng cũng xanh `100%` |
| Độ trễ API (`avg` / `p95`) | `avg < 6.0s` / `p95 < 10.0s` | **`1.166s`** / **`2.118s`** (`p50=1.235s`, `max=2.262s`) | **Đạt** | Riêng `41` câu không từ chối: `avg=1.365s` / `p50=1.304s` / `p95=2.118s` |
| Tuân thủ trích dẫn (`[n]` trên câu tri thức) | *(theo dõi bổ sung)* | **`96.67%`** (`29/30`) | *(tham khảo)* | Chỉ `test-var-01` thiếu chỉ mục `[n]` |
| URL công khai & Beta `≥ 20` SV (`≥ 4/5`) | `≥ 20` SV, `≥ 4/5` | `split="beta"` = `0` câu | **Hoãn sang `v1.1`** | Chủ dự án hoãn deploy công khai để làm mới corpus trước khi mở cho sinh viên |

## So sánh khái quát hóa `dev` vs `test` (Đánh giá mức quá khớp)

| Chỉ số (`gemini/gemini-3.5-flash-lite`, `max_tokens=300`, `min_score=0.05`) | `dev` (Task 10/15)* | `test` đóng băng (`n=48`) | Chênh lệch (`test - dev`) |
|---|---:|---:|---:|
| Recall@5 toàn tập hợp lệ | `72.41%` (`dev-112`, T15) | **`63.89%`** (`23/36`) | **`-8.52 pp`** |
| MRR toàn tập hợp lệ | `0.5519` (`dev-112`, T15) | **`0.5486`** (`n=36`) | **`-0.0033`** |
| Recall@5 `policy` / `procedure` có dấu | `73.1%` / `72.2%` (T10) | `50.0%` / **`100.0%`** | `-23.1 pp` / `+27.8 pp` |
| Recall@5 `multi_turn` / `calc` | `91.7%` / `75.0%` (T10) | `83.3%` / `66.7%` | `-8.4 pp` / `-8.3 pp` |
| Recall@5 `variant` (không dấu) | `52.6%` (`n=19`, T10) | `25.0%` (`n=4`) | `-27.6 pp` |
| Faithfulness tổng thể (kèm `calc`) | `56.25%` (`27/48`, `dev-60`) | **`68.29%`** (`28/41`) | **`+12.04 pp`** |
| Faithfulness nhóm tri thức (`pol+proc+mt`) | `71.88%` (`23/32`, `dev-60`) | **`80.00%`** (`24/30`) | **`+8.12 pp`** |
| Trích dẫn `[n]` (nhóm tri thức) | `100.0%` (`32/32`, `dev-60`) | `96.67%` (`29/30`) | `-3.33 pp` |
| Refusal Accuracy (`hard gate`) | `86.67%` (`dev-60`) | **`89.58%`** (`43/48`) | **`+2.91 pp`** |
| Hard `FP` (từ chối nhầm) | `8.33%` (`4/48`, `dev-60`) | **`0.00%`** (`0/36`) | **`-8.33 pp`** |
| Từ chối OOS kết hợp (cứng + mềm) | `100.0%` (`12/12`, `dev-60`) | **`100.0%`** (`12/12`) | `0.00 pp` |
| Tool Call Correct (`calc`) | `100.00%` (`12/12`, `dev-60`) | **`100.00%`** (`6/6`) | `0.00 pp` |
| Latency `avg` / `p50` / `p95` | `3.802s` / `1.772s` / `11.267s` (`dev-60`) | **`1.166s` / `1.235s` / `2.118s`** | `-2.636s` / `-0.537s` / `-9.149s` |

*\*Lưu ý: `Recall@5`/`MRR` so trực tiếp với lượt chạy retrieve toàn tập `dev-112` của Task 15 (`git_sha: 9a677cf`) và phân nhóm Task 10 (`eval/reports/api_vs_local.md` §Cấu hình & `docs/report.md` §11); các chỉ số sinh/chấm so với tập con `dev-60` của Task 15 (cùng model `gemini/gemini-3.5-flash-lite`, judge `ollama/qwen2.5:7b-instruct`).*

## Kiểm toán chi tiết nhóm `calc` (`n=6`, hậu kiểm ngữ nghĩa)

| ID | Công cụ kỳ vọng | Kết quả gọi tool | Giá trị trả lời / kết luận | Đánh giá ngữ nghĩa | Judge Faithfulness |
|---|---|---|---|---|---|
| `test-calc-01` | `compute_gpa` | Đúng (`8.8/4`, `7.6/3`, `6.2/2`) | `GPA 3.13`, `9 TC`, `Khá` (khớp `expected=3.13`) | **Đúng** | `False` *(artifact)* |
| `test-calc-02` | `compute_gpa` | Đúng (`category='gdtc'` cho GDTC) | `GPA 2,67`, `9 TC`, `Khá` (khớp `expected=2.67`) | **Đúng** | `False` *(artifact)* |
| `test-calc-03` | `compute_gpa` | Đúng (`3.8/3`, `8.5/4`, `7/2`) | `GPA 2.36`, `9 TC`, `Trung bình` (khớp `expected=2.36`) | **Đúng** | `False` *(artifact)* |
| `test-calc-04` | `compute_gpa` | Đúng (lấy điểm cải thiện `8.1`) | `GPA 3.27`, `9 TC`, `Giỏi` (khớp `expected=3.27`) | **Đúng** | `False` *(artifact)* |
| `test-calc-05` | `check_scholarship` | Đúng (`13 TC`, `gpa4=3.72`, `drl=94`, `min10=8`, `min4=3.2`) | Đủ điều kiện học bổng KKHT loại **Xuất sắc** | **Đúng** | `False` *(artifact)* |
| `test-calc-06` | `check_scholarship` | Đúng (`12 TC`, `gpa4=3.55`, `drl=88`) | Từ chối xét vì **học kỳ phụ (học kỳ hè)** dẫn *Quy định cấp học bổng KKHT 2025* Điều 2 khoản 4 *(tương ứng QĐ 447/2025)* | **Đúng** | `True` |

## Phân tích lỗi đại diện & Giới hạn đo lường trên `test`

1. **Nguyên nhân chính làm `Recall@5 (test) = 63.89%` thấp hơn `dev` (`72.41%`, `-8.52 pp`):**
   - Trong `13/36` câu trượt, có tới **`10` câu `policy`** (`7` bản có dấu + `3` biến thể bỏ dấu tương ứng `test-var-01..03`), **`2` câu `calc`** (`test-calc-03, 04`) và **`1` câu `multi_turn`** (`test-mt-03`).
   - **Cạnh tranh từ văn bản tổng hợp/trùng nội dung (`6` câu):** `qc-so-tay-sinh-vien-ctut-2023` và `qc-quy-che-cong-tac-sinh-vien-*` chiếm trọn top-5 ở `test-pol-02, 06` (`4/5` vị trí ở `test-pol-01`, vị trí thứ 4 là `QĐ 1/9/2021`), khiến văn bản chuẩn (`QĐ 336/2025`, `QĐ 422/2025`) bị đẩy ra ngoài; còn `TB 358`/`QĐ 731`/`QĐ 46` đẩy `QĐ 425/2026` ở `test-pol-15`. Tại `test-pol-12` và `test-pol-16`, top-5 đã lấy **đúng `doc_id`** nhưng lệch đoạn chứa trích dẫn chuẩn.
   - **Nhiễu báo cáo tự đánh giá CTĐT (`3` câu):** `ctdt-bao-cao-tu-danh-gia-*` vẫn lấn top-5 ở `test-pol-05` (`QĐ 422/2025`), `test-calc-03` và `test-calc-04` (cùng bản chất lỗi đã ghi nhận ở Baseline Task 8).
   - **Biến thể không dấu (`n=4`):** `test-var-04` (`procedure`) HIT; cả `3` câu trượt (`test-var-01..03`) đều kế thừa đúng `3` câu `policy` trượt bản có dấu (`test-pol-01, 06, 15`), nên không riêng lỗi bỏ dấu mà là vấn đề xếp hạng tài liệu chuẩn.
2. **Giới hạn của LLM-Judge (`ollama/qwen2.5:7b-instruct`):**
   - **Artifact nhóm `calc`:** `5/6` câu `calc` (`test-calc-01..05`) bị chấm `False` chỉ vì con số kết quả từ công cụ Python (`3.13`, `2.67`, `2.36`, `3.27`, `Xuất sắc`) không nằm nguyên văn trong 5 chunk quy chế truyền cho judge.
   - **Chấm nghiêm khắc trên câu từ chối mềm:** `test-oos-04` và `test-oos-07` đều từ chối trung thực rằng hệ thống không có dữ liệu cá nhân/không có thông tin người ngoài chạy bộ Chủ nhật, nhưng vẫn bị judge đánh dấu `False`.
   - **Sai lệch `judge_agreement` kế thừa từ Task 8:** Như đã nêu trong `docs/report.md` §9, judge `7B` cục bộ chấm khá nghiêm khắc (`Faithfulness` thực tế của câu trả lời tri thức thường cao hơn con số tự động); cần mở rộng chấm tay ở `v1.1` và đưa kết quả tool vào ngữ cảnh judge.
3. **Tính toàn vẹn đo lường & lộ trình `v1.1`:**
   - **Không rò rỉ / không tinh chỉnh trên `test`:** Giữ nguyên 100% mã nguồn, prompt, `rules/grading.yaml`, `min_score=0.05` từ `main` (`e98e2ce`). Ghi chú kỹ thuật: lần chạy nháp đầu gặp `HTTP 429` do `.env` cục bộ trỏ `GEMINI_MODEL=gemini-flash-latest` (`gemini-3.8-flash`); đã xóa toàn bộ 4 file cache trung gian đó và chạy lại sạch 3 giai đoạn từ đầu với đúng model đóng băng `gemini-3.5-flash-lite` (`0` lỗi API).
   - **Phạm vi dữ liệu `v1.0.0`:** Tập `split="test"` được chấm trên snapshot `102` tài liệu (`76` hiệu lực, `7,191` chunks); các mục `thu_tuc_hoc_vu` (2020) và `ctdt` (2020–2024) sẽ được làm mới, cùng khử nhiễu `Sổ tay 2023` / `ctdt-bao-cao-tu-danh-gia-*` và bổ sung `split="beta"` trong bản **`v1.1`**.
