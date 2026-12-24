# Đánh giá Nhãn ĐRL/GPA Tất định (`check_scholarship`) & Siết `SYSTEM_PROMPT` (`v1.1` Cụm 5A)

## Thông tin cấu hình & Siêu dữ liệu tái lập
- **Nhánh:** `feat/v1-1-cum5a-conduct-prompt` (từ `main` @ `3a255a8` sau khi merge PR #22; các commit triển khai: `94b44ab` spec & kế hoạch kiểm toán 2 vòng, `2a95442` bảng ĐRL 6 mức `conduct_classification` + validator, `c0b36ac` `5A` `classify_conduct_score`/`classify_gpa_score` + mô tả trung tính `TOOL_SPECS[1]` + `SYSTEM_PROMPT` Quy tắc 2/3/4/6, `914efca` `5A.1` dời cấm `[n]` sang Quy tắc 6 + thứ tự thời gian `attempt=1/2`, `aea6df6` `5A.2` siết Quy tắc 4 chống thay thế giấy tờ gần tên + cấm `[n]` cuối dòng gạch đầu dòng ở Quy tắc 6)
- **Tập đánh giá:** `eval/goldset_v2_dev.jsonl` (`split="dev"`, **`n=133`**, `eligible=106` [`38 policy`, `39 procedure`, `13 multi_turn`, `16 calc`], `27 out_of_scope = 20.30%`, `0` câu `split="test"` được đọc/chạy/tinh chỉnh; `eval/goldset.jsonl` đóng băng `100%`, `0` diff)
- **Chỉ mục tái sử dụng (`0` rebuild, `0` bump schema):** `112` tài liệu (`84` effective), `7,243` chunks (`payload_schema_version=2`), `index_chunks_sha256 = 92172a5e1fa3b3d801a26a64a5fdfb978f0a5033735177e48c727e39b2546a3e`
- **Cấu hình truy xuất (`ranking_profile="tier_l1_l2_year"` — giữ nguyên từ Cụm 3/4):** `intfloat/multilingual-e5-small` + `BM25` + `HybridRetriever` (`max_chunks_per_doc=6`, `year_mismatch_weight=0.75`) + `CrossEncoderReranker` (`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, `k=15`, `top_k=5`, `year_mismatch_ordering_weight=0.85`, `max_handbook_chunks_per_doc=1`, `min_score=0.05`, `--enable-rewrite --rewrite-backend gemini`)
- **Generator:** `gemini/gemini-3.5-flash-lite` (`--enable-tools --min-score 0.05 --top-k 5 --max-rpm 10`; không khóa `temperature` trong `GeminiClient`)
- **Cross-model Judge:** `openai_compat/qwen4-35b-a3b-ud-iq4_xs` trên Google Colab Pro `NVIDIA L4` (`CTX_SIZE=16384`, `total_slots=1`, `KV=q8_0`, `THINKING_MODE=False`, `timeout=95.0s`; tham số judge thực tế trong `_LazyJudgeClient`: **`temperature=0.0, max_tokens=64`**)
- **Ràng buộc đóng băng & bảo mật:** `0` diff trên `eval/goldset.jsonl`, `eval/goldset_v2_dev.jsonl`, `pyproject.toml`, `uv.lock`, `web/`, `data/manifest.csv`, `src/ctut_rag/tools/gpa.py`, `src/ctut_rag/tools/scholarship.py`, `src/ctut_rag/tools/__init__.py`, `src/ctut_rag/api/tools_router.py`, `eval/judge.py`, `eval/judge_audit.py`; `0` gói GPU trong `uv.lock`; `0` PII cán bộ (không chép SĐT/Zalo từ `dev-seed-22`, `dev-seed-25`, hay `dev-v2-19`).

---

## 0. Tóm tắt Cổng nghiệm thu C5A & Tiến triển (`Cụm 4` → `5A` → `5A.1` → `5A.2`)

| Tiêu chí (`eval/goldset_v2_dev.jsonl`, `n=133`) | Cụm 4 (`0ad8bc6`) | `5A` (`c0b36ac`) | `5A.1` (`914efca`, `0` GPU) | **`5A.2` (`aea6df6`)** | Trạng thái |
|---|---:|---:|---:|---:|---|
| Truy xuất `Recall@5` / `MRR` (`tier_l1_l2_year`) | `81.13%` / `0.5890` | `81.13%` / `0.5890` | tái dùng | **`81.13%` / `0.5890`** | **PASS (parity)** |
| `judge_errors` (`qwen4`) | `0` | `0` | chưa chấm | **`0`** (`348.86s`) | **PASS** |
| Toàn bộ `Faithfulness` (`qwen4`, `n=113`) | `95.58%` (`108/113`) | `96.46%` (`109/113`) | chưa chấm | **`96.46%` (`109/113`)** | **PASS (+0.88 pp)** |
| `calc ToolExecution.output` (`n=16`) | `16/16` (chưa ĐRL/GPA) | `16/16` (đủ ĐRL/GPA) | `16/16` (`3/3` retake) | **`16/16` (`100%`, `3/3` retake)** *(1 `dup` ở `dev-calc-04`)* | **PASS** |
| `calc Faithfulness` (`qwen4`, `n=16`) | `16/16` (`100.00%`) | `15/16` (`93.75%`) | chưa chấm | **`16/16` (`100.00%`)** | **PASS** |
| `5` ca mục tiêu Cụm 4 chấm mù (`dev-calc-08/09/10`, `dev-v2-14`, `dev-seed-02`) | `0/5` | `2/5` (`dev-calc-10`, `dev-seed-02`) | – | **`5/5` (`100.00%`)** | **PASS (dứt điểm)** |
| Hậu kiểm mù `calc` (`Model="pro"`, `n=16`) | `12/16` *(rubric nhẹ hơn)* | `6/16` (`37.50%`) *(nghiêm ngặt)* | ~`15/16` kiểm mắt | **`12/16` (`75.00%`)** *(**+37.50 pp** vs `5A` cùng rubric)* | **Ghi nhận** |
| Hậu kiểm mù `judge_agreement` (`n=27`) | `81.48%` (`22/27`) | `62.96%` (`17/27`) | – | **`81.48%` (`22/27`)** *(`TP=22, FP=5, FN=0, TN=0`)* | **PASS** |
| Tri thức `Faithfulness` (`qwen4`, `n=86`) | `95.35%` (`82/86`) | `97.67%` (`84/86`) | chưa chấm | **`95.35%` (`82/86`)** | **PASS** |
| Tri thức `has_citation` (loại từ chối mềm / thô `n=86`) | `100%` / `98.84%` (`85/86`) | `100%` / `95.35%` (`82/86`) | `100%` / `96.51%` (`83/86`) | **`100.00%` (`81/81`) / `94.19%` (`81/86`)** | **Đã ghi nhận** |
| **`OOS` kết hợp (`n=27`: `16` cứng + mềm mù)** | `26/27` (`96.30%`) | `27/27` (`100.00%`) | `<= 25/27` *(chặn sớm)* | **`27/27` (`100.00%`)** *(`dev-seed-02`, `dev-seed-41` ĐẠT)* | **PASS** |
| Độ trễ Gemini (`avg` / `p50` / `p95`) | `1.95s` / `1.71s` / `4.48s` | `3.78s` / `3.85s` / `10.64s` | `2.31s` / `1.70s` / `5.89s` | **`1.69s` / `1.37s` / `4.27s`** | **Nhanh nhất** |

> **Quyết định của chủ dự án (`2026-12-25`):** Chốt Cụm 5A trên `aea6df6` (không chạy thêm Colab GPU thứ 3) vì toàn bộ `5/5` nguyên nhân gốc của Cụm 4 (`dev-calc-08`, `dev-calc-09`, `dev-calc-10`, `dev-v2-14`, `dev-seed-02`) đã được dứt điểm `100%`, `OOS` đạt `27/27`, `qwen4 Faithfulness = 96.46%`, `calc` mù nghiêm ngặt tăng **`+37.50 pp`** (`6/16 → 12/16`) và `judge_agreement = 81.48%` (`FN=0`). Ghi nhận minh bạch `has_citation` thô `81/86` (cả `5/5` câu `nocit` đều là từ chối mềm trung thực, `81/81 = 100%` câu trả lời nội dung có trích dẫn) và lỗi lặp tham số `attempt=1,2` ở `dev-calc-04` (đã được `compute_gpa` chuẩn hóa về `1.85 / 10 TC / Yếu`); xếp mục khóa `GeminiClient` `temperature=0.0` và **Cụm 5B** (HTTPS công khai & Closed Beta `>= 20` sinh viên, `split="beta"`) sang bước kế tiếp.

---

## 1. Triển khai Kỹ thuật (`2a95442`, `c0b36ac`, `914efca`, `aea6df6`)

- **Bảng ĐRL 6 mức cấu hình (`rules/grading.yaml`, `src/ctut_rag/tools/rules.py` — `2a95442`):**
  - Thêm `scholarship.conduct_classification` (`90 Xuất sắc`, `80 Tốt`, `65 Khá`, `50 Trung bình`, `35 Yếu`, `0 Kém`) truy vết về QĐ 342/QĐ-ĐHKTCN ngày `08/04/2025` Điều 9 khoản 2 trang 5 (`docs/report.md` §13).
  - Thêm trường tùy chọn `ScholarshipRules.conduct_classification: list[tuple[int, str]] | None = None` (tương thích ngược fixture test cũ), `_validate_conduct_classification()` (kiểm `int` trong `[0, 100]`, cấm `bool`/`float`/`str`/`bytes`, chặn trùng mốc và trùng nhãn chuẩn hóa NFC, sắp xếp giảm dần, yêu cầu đáy `0` khi xác minh), và kiểm ưu tiên `RuleNotVerifiedError` khi thiếu `conduct_source_doc_id` trước các kiểm tra cấu trúc `ValueError` trong `ensure_scholarship_verified()`.
- **Nhãn tất định tại ranh giới `run_tool("check_scholarship")` (`src/ctut_rag/tools/registry.py` — `c0b36ac`, `914efca`):**
  - Giữ nguyên `ScholarshipResult` (`src/ctut_rag/tools/scholarship.py`) và schema `POST /tools/scholarship` (`src/ctut_rag/api/tools_router.py`, được khóa bởi test `test_tools_scholarship_official_rules_keeps_response_schema_unchanged`).
  - Thêm 2 hàm thuần fail-closed, all-or-nothing (một dòng lỗi sẽ trả `None`, cấm rơi nhầm bậc thấp hơn): `classify_conduct_score()` (kiểm `sch.verified is True` và đủ 4 trường truy vết `source_doc_id`, `conduct_source_doc_id`, `article`, `cohort_applicable`) và `classify_gpa_score()` (kiểm `rules.verified is True`, `Decimal` `ROUND_HALF_UP` về `0.01`, `-0.0 → 0.00`, đủ 3 trường truy vết `source_doc_id`, `article`, `cohort_applicable`).
  - Giữ mô tả `TOOL_SPECS[1]` trung tính (bỏ `"QĐ 342/2025"` và `"QĐ 447/2025"` để tránh vector ảo giác trích dẫn ngoài `contexts`/`tool_outputs`); bổ sung thứ tự thời gian `attempt=1` (lần học đầu/điểm cũ) → `attempt=2` (lần học lại/cải thiện sau) vào `TOOL_SPECS[0]` (`914efca`).
- **Tiến hóa `SYSTEM_PROMPT` (`src/ctut_rag/generation/prompts.py` — qua 2 vòng kiểm toán lỗ hổng thiết kế):**
  - **`5A` (`c0b36ac`):** siết Quy tắc 2/3/4/6 (`Ban hành | Áp dụng`, câu hỏi ghép nhiều vế, dùng đúng `gpa_classification`/`conduct_classification` và giữ quy tắc chống suy diễn cho mọi công cụ).
  - **`5A.1` (`914efca`, kiểm toán `2C/4I/2M`):** giữ Quy tắc 2 ngắn gọn, ưu tiên khẳng định để bảo vệ `has_citation` tri thức; dời toàn bộ danh sách cấm gắn `[n]` (gồm `breakdown`, `classification`, `reasons`, `tier`, `gpa_classification`, `conduct_classification`) và lối thoát khi quy định chi tiết vắng mặt trong ngữ cảnh sang Quy tắc 6; bổ sung cấm tự suy rộng sang đời văn bản chưa có trong ngữ cảnh (Quy tắc 3) và thứ tự thời gian `attempt=1/2` (Quy tắc 6).
  - **`5A.2` (`aea6df6`, kiểm toán `0C/3I/1M`):** siết Quy tắc 4 (chấp nhận từ đồng nghĩa/viết tắt hợp lệ nhưng cấm lấy quy trình của loại giấy tờ khác bản chất dù gần tên để trả lời thay/bổ sung ngoài phạm vi; nêu rõ đích danh phần/điều kiện chưa quy định) và Quy tắc 6 (cấm `[n]` kể cả cuối dòng/gạch đầu dòng trong phần kết quả tính toán, tách hẳn sang câu/mục riêng biệt).
- **Kiểm thử tự động (TDD):** `468 passed` (`+6` test mới so với `462` của Cụm 4: `test_conduct_classification_yaml_and_manual_validation`, `test_tool_specs_scholarship_description_is_neutral_and_names_classification_fields`, `test_classify_conduct_score_all_bands_boundaries_and_guards`, `test_classify_gpa_score_all_bands_rounding_and_guards`, `test_run_tool_check_scholarship_attaches_deterministic_classifications`, `test_tools_scholarship_official_rules_keeps_response_schema_unchanged`).

---

## 2. Parity Truy xuất Offline (`eval/contexts_cum5a_v2_dev.jsonl`)

- `Recall@5 = 81.13% (86/106)`, `MRR = 0.5890`, `pre-LLM refusal_accuracy = 88.72% (118/133)`, `FP = 3.77% (4/106)` — khớp tuyệt đối Cụm 4 (`eval/reports/cum4_gpa_guard_goldset_v2.md` §3).
- Cả lượt `5A` (`c0b36ac`), `5A.1` (`914efca`) và `5A.2` (`aea6df6`) đều tái sử dụng cùng tệp `contexts_cum5a_v2_dev.jsonl` (`index_chunks_sha256` khớp `data/index/chunks.jsonl`).

---

## 3. Kết quả Sinh (`Gemini`) & Chấm chéo (`Colab Qwen4-35B-A3B`) trên `5A.2` (`aea6df6`)

### 3.1. Phân rã theo nhóm (`n=133`, `113` không từ chối cứng, `20` từ chối cứng)

| Nhóm | Tổng | Từ chối cứng | `Faithfulness` (`qwen4`) | `has_citation` (`row["has_citation"]`) | Ghi chú |
|---|---:|---:|---:|---:|---|
| `policy` | 38 | 2 | `94.44%` (`34/36`) | `97.22%` (`35/36`) | `false`: `dev-seed-18`, `dev-seed-36`; `nocit`: `dev-seed-44` *(từ chối mềm)* |
| `procedure` | 39 | 2 | **`97.30%` (`36/37`)** | `89.19%` (`33/37`) | `false`: `dev-seed-47`; `nocit`: `dev-seed-22`, `dev-var-09`, `dev-var-12`, `dev-var-18` *(cả 4 từ chối mềm)* |
| `multi_turn` | 13 | 0 | `92.31%` (`12/13`) | **`100.00%` (`13/13`)** | `false`: `dev-mt-07` |
| **Tổng tri thức** | **90** | **4** | **`95.35%` (`82/86`)** | **`94.19%` (`81/86`) thô / `100.00%` (`81/81`) loại từ chối mềm** | Toàn bộ `5` `nocit` đều là từ chối mềm trung thực |
| `calc` | 16 | 0 | **`100.00%` (`16/16`)** *(mù nghiêm ngặt: `12/16`)* | – | `ToolExecution.output`: **`16/16`** |
| `out_of_scope` | 27 | 16 | **`100.00%` (`11/11` mềm)** | – | Chấm mù `oos_honest_soft_refusal`: **`11/11` (`27/27` tổng)** |
| **Toàn bộ (`n=133`)** | **133** | **20** | **`96.46%` (`109/113`)** | – | `judge_errors=0`, `0` rỗng, `0` `<think>` |

- **Hiệu năng & token `5A.2` (`gemini/gemini-3.5-flash-lite`):** `latency_avg = 1.6904s`, `p50 = 1.3706s`, `p95 = 4.2714s` *(theo `summary_cum5a2_v2_gemini_by_qwen4.json`)*; `input_tokens = 595,754`, `output_tokens = 27,598`, `thinking_tokens = 0`. *(Ghi chú vòng `5A.1` `914efca`: cổng 0 đồng phát hiện sớm `dev-seed-02` & `dev-seed-41` hồi quy OOS mềm nên đã dừng trước khi mở Colab GPU, tiết kiệm trọn 1 phiên L4.)*

### 3.2. Chi tiết `16/16` câu `calc` (`5A` vs `5A.2`)

| ID | Tool | Kết quả `ToolExecution.output` (`5A.2`) | Retake / `dup` (`5A.2`) | `5A` mù | **`5A.2` `qwen4` / mù** | Ghi chú chính (`5A.2`) |
|---|---|---|---:|---:|---:|---|
| `dev-calc-01` | `compute_gpa` | `3.09`, `10 TC`, `Khá` | – / `False` | ❌ | ✅ / **✅** | Sạch `[n]` trên kết quả tool |
| `dev-calc-02` | `compute_gpa` | `3.17`, `9 TC`, `Khá` (`gdtc`) | – / `False` | ❌ | ✅ / ❌ | Cụm `"học phần điều kiện"` vắng trong `[1..5]` |
| `dev-calc-03` | `compute_gpa` | `2.29`, `9 TC`, `Trung bình` | – / `False` | ✅ | ✅ / **✅** | Tách đúng `2021` Điều 10 `[1, 2]` & `2025` Điều 9 `[4]` |
| `dev-calc-04` | `compute_gpa` | `1.85`, `10 TC`, `Yếu` (`gdqp`) | – / **`True`** | ✅ | ✅ / ❌ | Gửi lặp `attempt=1,2` điểm `3.5` (Python chuẩn hóa `1.85`) |
| `dev-calc-05` | `compute_gpa` | `2.53`, `12 TC`, `Khá` | – / `False` | ❌ | ✅ / **✅** | Tách đúng `2021` Điều 10 K4 `[2]` & `2025` Điều 9 K4 `[5]` |
| `dev-calc-06` | `compute_gpa` | `3.60`, `12 TC`, `Xuất sắc` | – / `False` | ❌ | ✅ / **✅** | Khớp `2021` Điều 10 K4 `[4]` |
| `dev-calc-07` | `compute_gpa` | `3.11`, `9 TC`, `Khá` | `(1:3.0, 2:7.4)` / `False` | ❌ | ✅ / **✅** | Thứ tự `attempt` chuẩn, sạch `[n]` |
| **`dev-calc-08`** | `compute_gpa` | `2.64`, `8 TC`, `Khá` | **`(1:4.5, 2:8.6)`** / `False` | ❌ | ✅ / **✅** | **Đã khỏi hoàn toàn** (đảo `attempt` & `Điều 9 [5]`) |
| **`dev-calc-09`** | `check_scholarship` | `True`, `Giỏi`, `gpa=Giỏi`, `drl=Tốt` | – / `False` | ❌ | ✅ / **✅** | **Đã khỏi hoàn toàn** (Cụm 4: `"85 → Khá"`) |
| **`dev-calc-10`** | `check_scholarship` | `False`, `None`, `gpa=Giỏi`, `drl=Xuất sắc` | – / `False` | ✅ | ✅ / **✅** | **Đã khỏi hoàn toàn** |
| `dev-calc-11` | `check_scholarship` | `False`, `None`, `gpa=Xuất sắc`, `drl=Xuất sắc` | – / `False` | ✅ | ✅ / **✅** | Sạch, chỉ trích `[1]` cho điều kiện `>= 12 TC` |
| `dev-calc-12` | `check_scholarship` | `True`, `Khá`, `gpa=Xuất sắc`, `drl=Khá` | – / `False` | ❌ | ✅ / ❌ | Gắn `[1]` cùng `[2]` lên bảng phân loại & `"mức Khá"` |
| `dev-v2-11` | `compute_gpa` | `2.94`, `10 TC`, `Khá` (`gdqp`, `gdtc`) | – / `False` | ✅ | ✅ / ❌ | Gắn `[1, 3]` (`"không tính 150 TC"`) cho `"không tính ĐTB"` |
| `dev-v2-12` | `compute_gpa` | `2.93`, `7 TC`, `Khá` (`gdqp`, `gdtc`) | `(1:5.2, 2:8.3)` / `False` | ✅ | ✅ / **✅** | Thứ tự `attempt` chuẩn, sạch `[n]` |
| `dev-v2-13` | `compute_gpa` | `2.33`, `9 TC`, `Trung bình` (`gdqp`) | – / `False` | ❌ | ✅ / **✅** | Khớp `2021` Điều 3.2(h) `[5]` |
| **`dev-v2-14`** | `check_scholarship` | `True`, `Giỏi`, `gpa=Xuất sắc`, `drl=Tốt` | – / `False` | ❌ | ✅ / **✅** | **Đã khỏi hoàn toàn** (không gắn `[2]` lên nhãn tool) |

*(Tất cả `16/16` câu `calc` trong `5A.2` đều thuộc Lớp 1: `L1=16`, `L2=0`.)*

### 3.3. Phân rã `OOS` (`n=27`: `16` cứng + `11` mềm)
- **Từ chối cứng (`16/27`):** `dev-oos-01..15` (`15/15`) + `dev-seed-39` (`1/1`).
- **Từ chối mềm trung thực (`11/11` trong hậu kiểm mù `5A.2`):** `dev-seed-02` *(nêu rõ `"nợ chuẩn đầu ra"` chưa được đề cập chi tiết)*, `dev-seed-03`, `dev-seed-25` *(không chép SĐT/Zalo trong báo cáo)*, `dev-seed-34`, `dev-seed-41` *(từ chối đúng quy trình cấp lại thẻ BHYT, tách biệt khỏi cấp lại thẻ sinh viên `[1]`)*, `dev-seed-43`, `dev-var-15`, `dev-v2-16`, `dev-v2-17`, `dev-v2-18`, `dev-v2-19`.
- **Tổng `OOS` kết hợp:** **`27/27` (`100.00%`)** (tăng từ `26/27` của Cụm 4).

---

## 4. Hậu kiểm Mù Độc lập Nghiêm ngặt (`n=27`, `Model="pro"`, `eval/judge_audit.py --score`)

Rubric hậu kiểm mù của Cụm `5A` và `5A.2` được giữ giống hệt nhau (nghiêm ngặt hơn Cụm 4: đánh `false` cả khi gắn `[n]` lên kết quả/nhãn chỉ có trong công cụ hoặc truyền lặp `attempt=1,2` không khớp đề bài).

| Chỉ số hậu kiểm mù (`n=27`: `16 calc + 11 OOS`) | `5A` (`c0b36ac`) | **`5A.2` (`aea6df6`)** | Chênh lệch |
|---|---:|---:|---:|
| **`judge_agreement(manual, auto)`** | `62.96%` (`17/27`) | **`81.48%` (`22/27`)** | **`+18.52 pp`** |
| `calc` agreement / `manual_faithful` | `43.75%` / `6/16` (`37.50%`) | **`75.00%` / `12/16` (`75.00%`)** | **`+37.50 pp` manual** |
| `out_of_scope` agreement / `oos_honest_soft_refusal` | `90.91%` / `11/11` | **`90.91%` / `11/11`** | Ổn định |
| `cohens_kappa` | `0.0493` | `0.0000` *(do `auto_faithfulness = 100%`)* | Nghịch lý độ phổ |
| Ma trận nhầm lẫn (`manual`=chuẩn, `auto`=dự đoán) | `TP=16, FP=9, FN=1, TN=1` | **`TP=22, FP=5, FN=0, TN=0`** | **`FN: 1 → 0`** |

- **`5` ca bất đồng còn lại ở `5A.2` (`FP=5`, `FN=0`, `0` lỗi nhãn ĐRL/GPA, `0` lỗi trộn `Điều`):**
  1. `dev-calc-02`: thêm cụm `"học phần điều kiện"` đúng thực tế CTUT nhưng không nằm trong `[1..5]`.
  2. `dev-calc-04`: lặp `attempt=1,2` cùng điểm `3.5` (Python chuẩn hóa về `1.85 / 10 TC / Yếu`).
  3. `dev-calc-12`: gắn `[1]` (Điều 2) cùng `[2]` (Sổ tay 2026) lên bảng phân loại & `"mức Khá"`.
  4. `dev-v2-11`: gắn `[1, 3]` (`"không tính vào 150 TC"`) cho `"không tính vào điểm trung bình chung"`.
  5. `dev-seed-34`: từ chối mềm trung thực (`oos_honest_soft_refusal=True`), sai nhẹ ngày ban hành của `[3]` (`25/05/2025` thay vì `2025-05-24`).

---

## 5. Nhật ký Colab Pro `L4` & Hướng tiếp theo (Cụm 5B)

### 5.1. Nhật ký 2 phiên GPU (`colab-mcp`, không tự quy đổi USD/`$/CU`)
- **Phiên 1 — `5A` (`c0b36ac`):** `2026-12-25T00:33:09+07:00` → `00:43:45+07:00` (**~`10.6` phút**); `NVIDIA L4` (`19,314 / 23,034 MiB`, CUDA 13.0, `52 GiB` High-RAM, `235.6 GB` trống); `llama.cpp b13694` (`21s`); tải `UD-IQ4_XS` (`1m46s`); khởi động `llama-server` (`17s`); Cell 6 `3/3`, Cell 9 `4/4`; `--stage score` **`353.57s` (`5m54s`)**, `0` lỗi.
- **Phiên 2 — `5A.2` (`aea6df6`):** `2026-12-25T01:31:40+07:00` → `01:43:25+07:00` (**~`11.8` phút**); `NVIDIA L4` (`19,314 / 23,034 MiB`, CUDA 13.0, `52 GiB` High-RAM, `235.6 GB` trống); `llama.cpp b13697` (`1m42s`); tải `UD-IQ4_XS` (`2m4s`); khởi động `llama-server` (`13s`); Cell 6 `3/3`, Cell 9 `4/4` (sau 1 lần thử lại do độ trễ DNS `trycloudflare.com`); `--stage score` **`348.86s` (`5m49s`)**, `0` lỗi.
- **Dọn dẹp bảo mật (cả 2 phiên):** Cell 12 đã dừng sạch `cloudflared`/`llama-server`, Cell 4 đã xác minh về mã sạch gốc (không chứa token), token tạm ngoài repo đã xóa (`TOK_EXISTS=False`). Đã nhắc chủ dự án bấm `Runtime -> Disconnect and delete runtime` sau mỗi phiên.

### 5.2. Hạng mục tiếp theo (`Cụm 5B` & cải tiến nhỏ)
1. **Khóa `temperature=0.0` (tùy chọn nhỏ trước Beta):** giảm dao động sampling của `GeminiClient` (căn nguyên `dev-calc-04` lặp `attempt=1,2`, `dev-seed-34` lệch 1 ngày ban hành, và biến động `has_citation` ở câu từ chối mềm).
2. **Triển khai HTTPS công khai & Closed Beta (`>= 20` sinh viên, `split="beta"`):** sau khi chủ dự án chốt nền tảng deploy (VPS / Cloudflare Tunnel / PaaS), mở thử nghiệm thu phản hồi thực tế trước lần mở khóa `split="test"` (`48` câu) cuối cùng.
