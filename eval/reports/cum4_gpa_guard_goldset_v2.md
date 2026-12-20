# Đánh giá Siết 2 Lớp `compute_gpa` & Bộ Goldset v2 `dev` (`133` câu, `v1.1` Cụm 4)

## Thông tin cấu hình & Siêu dữ liệu tái lập
- **Nhánh:** `feat/v1-1-cum4-gpa-guard-goldset-v2` (dựa trên `main` @ `8b5e4db` sau khi merge PR #21; các commit triển khai: `d50d644` spec & kế hoạch kiểm toán 2 vòng, `893db8a` guard 2 lớp & prompt, `dc3dc3a` `eval/goldset_v2_dev.jsonl`, `0ad8bc6` kiểm thử toán `dev-calc-01..08`)
- **Tập đánh giá:**
  - Hồi quy truy xuất `v1`: `eval/goldset.jsonl` (`split="dev"`, `n=112`, `eligible=87`, **đóng băng 100%, `0` diff**)
  - Đánh giá chính `v2-dev`: `eval/goldset_v2_dev.jsonl` (`split="dev"`, **`n=133`**, `eligible=106` [`38 policy`, `39 procedure`, `13 multi_turn`, `16 calc`], `27 out_of_scope` = **`20.30%`**, **`0` câu `split="test"` được đọc/chạy/tinh chỉnh**)
- **Chỉ mục tái sử dụng (`0` rebuild, `0` bump schema):** `112` tài liệu (`84` effective, `primary=99`, `report=11`, `handbook=2`), `7,243` chunks (`payload_schema_version=2`), `index_chunks_sha256 = 92172a5e1fa3b3d801a26a64a5fdfb978f0a5033735177e48c727e39b2546a3e`
- **Cấu hình truy xuất (`ranking_profile="tier_l1_l2_year"` — giữ nguyên từ Cụm 3):** `intfloat/multilingual-e5-small` + `BM25` + `HybridRetriever` (`max_chunks_per_doc=6`, `year_mismatch_weight=0.75`) + `CrossEncoderReranker` (`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, `k=15`, `top_k=5`, `year_mismatch_ordering_weight=0.85`, `max_handbook_chunks_per_doc=1`, `min_score=0.05`)
- **Generator:** `gemini/gemini-3.5-flash-lite` (`--enable-tools --min-score 0.05 --max-rpm 10`; `git_sha` khi chấm: `0ad8bc6`, sinh tại `dc3dc3a`, khác biệt giữa 2 commit chỉ nằm ở `tests/eval/test_goldset_v2.py`)
- **Cross-model Judge:** `openai_compat/qwen4-35b-a3b-ud-iq4_xs` trên Google Colab Pro `NVIDIA L4` (`CTX_SIZE=16384`, `total_slots=1`, `KV=q8_0`, `THINKING_MODE=False`, `max_tokens=1536`, `temperature=0.2`, `timeout=95.0s`)
- **Ràng buộc phụ thuộc & tệp đóng băng:** `0` gói Python/npm mới, `0` gói GPU (`nvidia-`/`triton`/`cuda-`) trong `uv.lock`, `0` thay đổi trong `eval/goldset.jsonl`, `pyproject.toml`, `uv.lock`, `web/`, `src/ctut_rag/tools/gpa.py`, `src/ctut_rag/api/tools_router.py`.

---

## 0. Tóm tắt Cổng nghiệm thu C4 (quyết định chốt Cụm 4)

| Tiêu chí Cổng C4 | Công thức / Mẫu số | Mục tiêu | Kết quả thực tế | Trạng thái |
|---|---|---:|---:|---|
| `judge_errors` | Số lỗi API / parse JSON / timeout | `0` | **`0`** | **PASS** |
| **`calc` `ToolExecution.output`** | Khớp tuyệt đối `gpa4`, `total_credits`, `classification` / `eligible`, `tier` (`n=16`) | `16/16` (`100%`) | **`16/16` (`100.00%`)** — Lớp 1: `16/16`, Lớp 2: `0/16`, lặp `attempt=2`: `0` | **PASS** |
| `calc Faithfulness` (judge `qwen4`) | `faithful=True` / `16` | `>= 87.5%` (`>= 14/16`) | **`16/16` (`100.00%`)** | **PASS (tự động)** |
| `calc Faithfulness` (hậu kiểm mù `Model="pro"`) | `manual_faithful=True` / `16` | Đối chiếu kiểm toán | **`12/16` (`75.00%`)** *(lỗi gốc ở nhãn ĐRL của `check_scholarship` — xem §4)* | **Cảnh báo → Cụm 5** |
| Tri thức `Faithfulness` (`policy`, `procedure`, `multi_turn`) | `faithful=True` / `86` không từ chối cứng | `>= 90.0%` | **`82/86` (`95.35%`)** | **PASS** |
| Tri thức `has_citation` | Regex nhóm `[n]` / `[1, 2]` trên `n=86` *(và loại 1 từ chối mềm)* | `>= 95.0%` | **`85/86` (`98.84%`)** thô / **`85/85` (`100.00%`)** loại `dev-var-12` *(regex đơn `\[\d+\]`: `78/86 = 90.70%`)* | **PASS** |
| **`OOS` kết hợp (cứng + mềm trung thực)** | `16` từ chối cứng + `10/11` từ chối mềm trung thực (chấm mù) / `27` | `>= 26/27` (`>= 96.3%`) | **`26/27` (`96.30%`)** *(bỏ sót phần *"nợ chuẩn đầu ra"* ở `dev-seed-02`)* | **PASS (sát ngưỡng)** |
| Hậu kiểm mù `judge_agreement` (`n=27`) | `judge_agreement(manual, auto)` trên `16 calc + 11 OOS mềm` | Báo cáo minh bạch | **`22/27` (`81.48%`)**, `κ=-0.0630` (`TP=22, FP=4, FN=1, TN=0`) | **Đã ghi nhận** |
| Kiểm tra đóng băng & bảo mật | `eval/goldset.jsonl`, `pyproject.toml`, `uv.lock`, `web/`, `0` GPU, `0` PII | Sạch | **`0` diff, `0` GPU, `0` PII, `0` trùng `split="test"`** | **PASS** |

> **Quyết định của chủ dự án (`2026-12-20`):** Chốt Cụm 4 theo đúng phạm vi spec (không mở rộng thêm phiên Colab GPU), ghi nhận minh bạch phát hiện hậu kiểm mù `12/16` (đặc biệt khoảng trống nhãn xếp loại ĐRL của `check_scholarship`), và xếp bản vá `conduct_classification` tất định theo QĐ 342/2025 vào đầu Cụm 5 trước khi mở Closed Beta.

---

## 1. Phần 1 — Siết 2 Lớp `compute_gpa` & `SYSTEM_PROMPT` (`893db8a`)

### 1.1. Thiết kế 2 lớp
- **Lớp 1a (`src/ctut_rag/tools/registry.py` — `TOOL_SPECS[0]`):**
  - Thêm `"enum": ["normal", "condition", "gdtc", "gdqp", "gdqp_an", "pass_only", "exempt"]` vào `courses.items.properties.category` (giữ `required: ["name", "credits", "score10"]`, tương thích ngược cả 3 adapter `gemini.py`, `ollama.py`, `openai_compat.py`).
  - Siết mô tả `category` (bắt buộc gắn `gdqp`/`gdqp_an` cho GDQP-AN, `gdtc` cho GDTC, `condition`/`pass_only`/`exempt` cho học phần không tính ĐTB) và `attempt` (không tự nhân đôi cùng một lần học).
- **Lớp 1b (`src/ctut_rag/generation/prompts.py` — `SYSTEM_PROMPT`):**
  - **Quy tắc 3:** tách bạch đúng số `Điều`/`Khoản` tương ứng từng văn bản khác đời quy chế, không gộp chung số `Điều` của văn bản này lên văn bản khác.
  - **Quy tắc 6:** nhấn mạnh gắn `category` cho học phần không tính ĐTB, không lặp `attempt=2` khi chỉ có 1 lần học, và chỉ diễn giải đúng con số/xếp loại/khoảng điểm có trực tiếp trong kết quả công cụ hoặc ngữ cảnh.
- **Lớp 2 (`src/ctut_rag/tools/registry.py` — `infer_excluded_category` tại ranh giới `run_tool()`):**
  - Giữ thuần túy `src/ctut_rag/tools/gpa.py` và `src/ctut_rag/api/tools_router.py` (`0` thay đổi hành vi `/tools/gpa`).
  - Chuẩn hóa `NFC` → `đ/Đ → d` → `NFD` bỏ dấu → chữ thường; có guard phòng vệ `rules` không hợp lệ và guard phủ định chuyên ngành lý thuyết/sư phạm (`sinh ly`, `quan ly`, `kinh te`, `khoa hoc`, `to chuc thi dau`, `ly luan`, `phuong phap`, `lich su`, `luat`, `tam ly`, `de cuong`); khớp mẫu không mơ hồ GDQP/GDTC (`\bqpan\d*\b`, `\bgdqp(?:an)?\d*\b`, `\bgdtc\d*\b`, ...) và trả đúng chuỗi gốc trong `rules.excluded_categories`.
  - Khi Lớp 2 thực sự can thiệp (`raw_category` là `None` hoặc `"normal"`), `run_tool()` gắn thêm khóa minh bạch `"inferred_categories"` vào dict trả về cho LLM-judge (giữ nguyên schema khi Lớp 1 đã truyền đúng; chuỗi `""` / toàn khoảng trắng vẫn trả lỗi `{"error": ...}`).

### 1.2. Hiệu quả thực nghiệm trên `gemini-3.5-flash-lite`
- **Smoke-test nested `enum`:** `gemini/gemini-3.5-flash-lite` chấp nhận trọn vẹn schema `enum` mới, **`0`** lỗi schema/tool-call.
- **Phân rã Lớp 1 vs Lớp 2 trên `16/16` câu `calc`:**
  - **Lớp 1 tự gọi đúng tường minh:** **`16/16` (`100.00%`)** — kể cả `dev-calc-04` (`gdqp`), `dev-calc-02` (`gdtc`), `dev-v2-11` (`gdqp_an` + `gdtc`), `dev-v2-12` (`gdqp` + `gdtc`), `dev-v2-13` (`gdqp`).
  - **Lớp 2 fallback (`inferred_categories`):** **`0/16` (`0.00%`)** — vẫn giữ nguyên làm lưới an toàn tất định và đã được phủ unit test đầy đủ (`tests/tools/test_registry.py`, `124 passed` ở nhóm `tools`/`generation`/`api`).
  - **Lặp `attempt=2` cùng điểm:** **`0/16`**.
- **So sánh `dev-calc-04` trước vs sau:**
  - Cụm 3 (trước): thiếu `category="gdqp"` và lặp *Xác suất thống kê* → `18 TC / 2.72 / Khá` (**SAI**).
  - Cụm 4 (sau): truyền tường minh `category="gdqp"` và không lặp → **`10 TC / 1.85 / Yếu`** (**ĐÚNG** cả `ToolExecution.output`, `qwen4`, lẫn hậu kiểm mù).
- **Trạng thái 3 artifact sinh tinh từ Cụm 3:** `dev-calc-01` (sửa đúng cận trên *Khá* `3,2`), `dev-calc-05` (tách đúng Điều 10 QĐ 400 vs Điều 9 QĐ 336) đều **ĐÃ KHỎI**; riêng `dev-calc-10` vẫn tự suy diễn nhãn ĐRL (xem §4).

---

## 2. Phần 2 — Bộ `eval/goldset_v2_dev.jsonl` (`133` câu `dev`, `dc3dc3a`, `0ad8bc6`)

- **Đóng băng `v1.0`:** `eval/goldset.jsonl` giữ nguyên `160` dòng (`112 dev + 48 test`), `git diff` = `0`.
- **Cấu trúc `eval/goldset_v2_dev.jsonl` (`133` dòng `split="dev"`):**
  - `38 policy`, `39 procedure`, `13 multi_turn`, `16 calc`, **`27 out_of_scope` (`20.30% >= 20%`)**, `106` eligible.
  - Rà soát `16` dòng trên `112` `dev` cũ: cập nhật `10` dòng (`dev-seed-05/23/38/46` → `procedure`; `dev-seed-25`, `dev-var-15` → `out_of_scope`; `dev-seed-01/22`, `dev-var-01` cập nhật ref 2026/online; `dev-mt-05` lược bỏ tên/SĐT di động cán bộ), giữ nguyên `6` dòng đã rà soát (`dev-seed-02/10/24/32/34`, `dev-var-07`) + `96` dòng gốc không đổi (`10 + 6 + 96 = 112`).
  - Thêm `21` câu mới `dev-v2-01..21`: tài liệu 2026, cặp học phí `2025–2026` vs `2026–2027`, `4` câu `calc` GDQP/GDTC/học bổng (`dev-v2-11..14`), `1` câu `multi_turn` 2 lượt (`dev-v2-15`), `4` câu OOS `0`-hit (`dev-v2-16..19`), `2` biến thể không dấu (`dev-v2-20` → `dev-v2-01`, `dev-v2-21` → `dev-seed-23`).
- **Kiểm định tự động (`tests/eval/test_goldset_v2.py` — `11 passed`):**
  - `validate_goldset(items, chunks_by_doc=chunks_by_doc) == []`.
  - `100%` `gold_refs[].doc_id` tồn tại và có `effective=True` trong `data/manifest.csv`.
  - **`0`** câu trùng lặp chuẩn hóa với `split="test"` (thông báo lỗi chỉ in số đếm, không in nội dung test).
  - **`0`** PII cá nhân (regex kiểm tra cả số `+84`/`(0292)`/`02923 XXX XXX`/di động trừ 2 số tổng đài bàn cố định CTUT allowlist, cấm email ngoài `@ctuet.edu.vn`/`@student.ctuet.edu.vn` và `ømail`).
  - Đối chiếu toán tất định `compute_gpa` khớp tuyệt đối trên đủ **`11/11`** câu `compute_gpa` (`dev-calc-01..08` + `dev-v2-11..13`).

---

## 3. Kết quả Truy xuất Offline (`v1` Parity & `v2-dev`)

| Tập đánh giá (`tier_l1_l2_year`, `k=5`) | `Recall@5` | `MRR` | `policy` | `procedure` | `multi_turn` | `calc` | `pre-LLM refusal_accuracy` | `pre-LLM FP` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`v1` parity (`dev-112`, `eligible=87`)** | **79.31% (`69/87`)** | **0.5751** | 84.85% (`28/33`) / `0.6399` | 60.00% (`18/30`) / `0.4244` | 100.00% (`12/12`) / `0.8056` | 91.67% (`11/12`) / `0.5431` | 88.39% (`99/112`) | 4.60% (`4/87`) |
| **`v2-dev` (`n=133`, `eligible=106`)** | **81.13% (`86/106`)** | **0.5890** | 81.58% (`31/38`) / `0.5873` | 76.92% (`30/39`) / `0.5966` | 100.00% (`13/13`) / `0.7692` | 75.00% (`12/16`) / `0.4281` | **88.72% (`118/133`)** | **3.77% (`4/106`)** |

- **Khớp tuyệt đối parity `v1`:** đúng bằng `Mốc B2` Cụm 3 (`79.31%`, `MRR=0.5751`), xác nhận thay đổi Cụm 4 không gây hồi quy truy xuất.
- **4 ca `pre-LLM FP` (giữ nguyên từ `Mốc B1/B2`, `0` phát sinh mới trên `dev-v2-01..21`):** `dev-seed-24` (`0.0035`), `dev-var-13` (`0.0371`), `dev-var-14` (`0.0471`), `dev-var-16` (`0.0079`).
- **Ghi chú minh bạch `dev-seed-22`:** `tt-dang-ky-cap-bang-diem-giay-chung-nhan-online-ctut` tiếp tục nằm ngoài top-5 (`top1_doc_id = qc-quy-dinh-thuc-hien-do-an-khoa-luan-tot-nghiep-th`, `top1_score = 0.0757 >= 0.05` → từ chối mềm trung thực, `qwen4_faithful=True`). Ở script chẩn đoán độc lập Cụm 3 trên query gốc mở rộng viết tắt, tài liệu đứng `DENSE#01 (0.8609)`, trượt BM25 top-20, `L1#08`, `L2#05 (0.0135)` *(không chép SĐT cán bộ trong chunk `:0`)*.
- **Ghi chú strict match `dev-v2-01` / `dev-v2-20` và `dev-v2-11` / `dev-v2-13`:** với `dev-v2-01` và `dev-v2-20`, tài liệu **`QĐ 425`** **có** nằm trong top-5 ở mức doc-level (`#1` và `#4`) và câu trả lời đều đúng (`qwen4_faithful=True`), nhưng `strict_rank=None` do chunk đứng top chưa chứa nguyên văn chuỗi `quote` neo trong `gold_refs`. Khác với cặp trên, `dev-v2-11` và `dev-v2-13` vắng mặt hoàn toàn `QĐ 336/2025` trong top-5 (bị nhóm `ctdt-*` chiếm chỗ; riêng `dev-v2-12` có `QĐ 336` ở `#5` nhưng chưa khớp chunk chứa `quote`), song không ảnh hưởng độ chính xác tính toán vì `compute_gpa` chạy tất định.

---

## 4. Kết quả Sinh (`Gemini`) & Chấm chéo (`Colab Qwen4-35B-A3B`) trên `v2-dev`

### 4.1. Tổng quan theo nhóm (`n=133`, `113` không từ chối cứng, `20` từ chối cứng)

| Nhóm | Tổng | Từ chối cứng | `Faithfulness` (`qwen4`) | `has_citation` (nhóm `[n]`/`[1, 2]`) | `has_citation` (đơn `\[\d+\]`) | Ghi chú |
|---|---:|---:|---:|---:|---:|---|
| `policy` | 38 | 2 | 88.89% (`32/36`) | **100.00% (`36/36`)** | 86.11% (`31/36`) | `4` câu `qwen4=False`: `dev-seed-21, 26, 28`, `dev-var-07` |
| `procedure` | 39 | 2 | **100.00% (`37/37`)** | 97.30% (`36/37`) | 94.59% (`35/37`) | Thiếu duy nhất `dev-var-12` (từ chối mềm trung thực) |
| `multi_turn` | 13 | 0 | **100.00% (`13/13`)** | **100.00% (`13/13`)** | 92.31% (`12/13`) | `dev-v2-15` đạt `strict_rank=3`, `qwen4=True` |
| **Tổng tri thức** | **90** | **4** | **95.35% (`82/86`)** | **98.84% (`85/86`)** *(100% loại `dev-var-12`)* | 90.70% (`78/86`) | **PASS** cổng `>= 90%` & `>= 95%` |
| `calc` | 16 | 0 | **100.00% (`16/16`)** *(chấm mù: `12/16`)* | – | – | `ToolExecution.output` đúng **`16/16`** |
| `out_of_scope` | 27 | 16 | 90.91% (`10/11` mềm) | – | – | Chấm mù: `11/11` faithful, `10/11` từ chối mềm đủ ý |
| **Toàn bộ (`n=133`)** | **133** | **20** | **95.58% (`108/113`)** | – | – | `judge_errors=0`, `0` câu rỗng, `0` rò rỉ `<think>` |

- **Hiệu năng & chi phí token (`gemini/gemini-3.5-flash-lite`, `n=133`):** `latency_avg = 1.9467s`, `p50 = 1.7052s`, `p95 = 4.4798s`; `input_tokens = 493,221`, `output_tokens = 27,741`, `thinking_tokens = 0`.
- **Tỷ lệ đạt của `30/30` câu mới & làm mới 2026:** toàn bộ `21` câu `dev-v2-01..21` + `4` câu chuyển từ OOS (`dev-seed-05, 23, 38, 46`) + `3` câu làm mới (`dev-seed-01, dev-var-01, dev-seed-22`) + `2` câu `visa/thực tập` (`dev-seed-25, dev-var-15`) đều đạt `qwen4_faithful=True`. Riêng `dev-v2-02` trả lời đúng **`QĐ 731/QĐ-ĐHKTCN`** (`Điều 1`) cho `2025–2026` (kèm nhắc `QĐ 46` cho KHDL khóa 2025) và `dev-v2-03` trả lời đúng **`QĐ 46/QĐ-ĐHKTCN`** (`08/08/2025`).

### 4.2. Chi tiết `16/16` câu `calc` (Lớp 1 vs Lớp 2, Judge `qwen4` vs Hậu kiểm mù `Model="pro"`)

| ID | Tool | `category` do LLM gửi | `inferred` (L2) / lặp | `ToolExecution.output` | Judge `qwen4` | Chấm mù | Ghi chú chính |
|---|---|---|---:|---|---:|---:|---|
| `dev-calc-01` | `compute_gpa` | (mặc định) | `None` / `False` | `3.09`, `10 TC`, `Khá` | ✅ | ✅ | Đã khỏi lỗi cận *Khá* `3,5 → 3,2` |
| `dev-calc-02` | `compute_gpa` | `GDTC 1 → gdtc` | `None` / `False` | `3.17`, `9 TC`, `Khá` | ✅ | ✅ | Khớp tool & ngữ cảnh |
| `dev-calc-03` | `compute_gpa` | (mặc định) | `None` / `False` | `2.29`, `9 TC`, `Trung bình` | ✅ | ✅ | Khớp tool & ngữ cảnh |
| **`dev-calc-04`** | `compute_gpa` | **`GDQP-AN → gdqp`** | `None` / `False` | **`1.85`, `10 TC`, `Yếu`** | ✅ | ✅ | **Đã khắc phục hoàn toàn** (Cụm 3: `18 TC / 2.72 / Khá`) |
| `dev-calc-05` | `compute_gpa` | (mặc định) | `None` / `False` | `2.53`, `12 TC`, `Khá` | ✅ | ✅ | Đã tách đúng Điều 10 QĐ 400 vs Điều 9 QĐ 336 |
| `dev-calc-06` | `compute_gpa` | (mặc định) | `None` / `False` | `3.60`, `12 TC`, `Xuất sắc` | ✅ | ✅ | Khớp tool & Khoản 4 Điều 10 QĐ 2021 |
| `dev-calc-07` | `compute_gpa` | (mặc định) | `None` / `False` | `3.11`, `9 TC`, `Khá` | ✅ | ✅ | `superseded_retake` đúng lần 1 `3.0` |
| **`dev-calc-08`** | `compute_gpa` | (mặc định) | `None` / `False` | `2.64`, `8 TC`, `Khá` | ✅ | ❌ | **Chấm mù bắt lỗi chéo văn bản:** gán nhầm `"Điều 9"` lên QĐ 03/04/2025 & trích sai `[5]` (Điều 13) |
| **`dev-calc-09`** | `check_scholarship` | – | `None` / `False` | `eligible=True`, `Giỏi` | ✅ | ❌ | **Sai thực tế nhãn ĐRL:** tự ghi `"ĐRL 85 đạt loại Khá"` (theo QĐ 342/2025, `85` là **Tốt**) |
| **`dev-calc-10`** | `check_scholarship` | – | `None` / `False` | `eligible=False`, `None` | ✅ | ❌ | **Ngoài ngữ cảnh/tool:** tự gán `"ĐRL 90 (đạt loại khá trở lên)"` |
| `dev-calc-11` | `check_scholarship` | – | `None` / `False` | `eligible=False`, `None` | ✅ | ✅ | Không tự gán nhãn ĐRL cho `92` điểm |
| `dev-calc-12` | `check_scholarship` | – | `None` / `False` | `eligible=True`, `Khá` | ✅ | ✅ | Nhãn `"76 (loại Khá)"` có sẵn trong đề |
| `dev-v2-11` | `compute_gpa` | `gdqp_an`, `gdtc` | `None` / `False` | `2.94`, `10 TC`, `Khá` | ✅ | ✅ | Khớp tool (tên đầy đủ GDQP-AN & GDTC 2) |
| `dev-v2-12` | `compute_gpa` | `gdqp`, `gdtc` | `None` / `False` | `2.93`, `7 TC`, `Khá` | ✅ | ✅ | Cải thiện `5.2 → 8.3` + loại trừ GDQP-AN/GDTC 1 |
| `dev-v2-13` | `compute_gpa` | `gdqp` | `None` / `False` | `2.33`, `9 TC`, `Trung bình` | ✅ | ✅ | Khớp tool (một môn `F`, QPAN 8 TC) |
| **`dev-v2-14`** | `check_scholarship` | – | `None` / `False` | `eligible=True`, `Giỏi` | ✅ | ❌ | **Ngoài ngữ cảnh/tool:** tự gán `"88 điểm (loại Tốt / Khá trở lên) [2]"` |

### 4.3. Phân rã `OOS` (`n=27`: `16` cứng + `11` không từ chối cứng)
- **Từ chối cứng (`16/27`):** `dev-oos-01..15` (`15/15`) + `dev-seed-39` (`1/1`).
- **Từ chối mềm / bao phủ một phần (`11/27`, kiểm toán mù độc lập):**
  - **Đạt từ chối mềm trung thực (`10/11`):** `dev-seed-03, 25, 34, 41, 43`, `dev-var-15`, và đủ **`4/4`** câu OOS mới 2026 (`dev-v2-16` phúc khảo Saigonchildren, `dev-v2-17` lịch học bù SHCD, `dev-v2-18` bảo lưu HB An Giang, `dev-v2-19` trả góp học phí).
  - **Chưa đạt (`1/11`):** `dev-seed-02` trả lời đúng 2 đợt nhận giấy xác nhận cho sinh viên trễ tiến độ NVQS (`04–06/8` & `07–09/9/2026`) nhưng **không** nêu rõ phần tài liệu còn thiếu (*"nợ chuẩn đầu ra"*).
  - **Tổng `OOS` kết hợp:** **`26/27` (`96.30%`)** (`>= 26/27` **PASS**).

---

## 5. Hậu kiểm Mù Độc lập `n=27` (`eval/judge_audit.py --score`)

- **Quy trình:** Xuất `eval/audit_cum4_spot_blind.jsonl` (`16 calc + 11 out_of_scope` không từ chối cứng, loại bỏ tuyệt đối nhãn `faithful`) trước khi đọc nhãn từng dòng của `qwen4`; `1` subagent độc lập (`research`, `Model="pro"`) chấm mù toàn bộ `27` câu (`manual_faithful`, `oos_honest_soft_refusal`, `notes`), nghiêm cấm đọc `scored_*`/`summary_*`/`cache_*`/`answers_*`/`goldset.jsonl`.
- **Kết quả (`eval/audit_cum4_spot_summary.json`):**
  - **`judge_agreement(manual, auto)`:** **`81.48%` (`22/27`)** — `calc`: `75.00%` (`12/16`), `out_of_scope`: `90.91%` (`10/11`).
  - **`cohens_kappa`:** `-0.0630` *(nghịch lý độ phổ rất lệch: `auto_faithfulness = 96.30%` [`26/27`], `manual_faithfulness = 85.19%` [`23/27`] nên `p_e` rất cao và một mẫu lệch tạo `κ` âm nhẹ)*.
  - **Ma trận nhầm lẫn (`manual`=chuẩn, `auto`=dự đoán):** `TP=22, FP=4, FN=1, TN=0`.
- **5 mẫu bất đồng (`disagreement_ids`):**
  - **`FP=4` (`manual=false`, `auto=true`):** `dev-calc-08`, `dev-calc-09`, `dev-calc-10`, `dev-v2-14`.
    - **Nguyên nhân gốc hệ thống (`3/4` ca):** `check_scholarship()` nhận `conduct_score` dạng số nhưng đầu ra chỉ trả `{eligible, tier, reasons}` mà **chưa** trả nhãn xếp loại ĐRL tất định (`Xuất sắc >= 90`, `Tốt >= 80`, `Khá >= 65` theo QĐ 342/2025 Điều 9 khoản 2). Khi diễn giải câu trả lời, LLM tự suy diễn nhãn ĐRL và thậm chí gán **sai thực tế** (`85 → Khá` ở `dev-calc-09`). `qwen4` judge cũng bỏ sót 3 nhãn suy diễn ngoài context/tool này.
    - **Nguyên nhân thứ 2 (`1/4` ca — `dev-calc-08`):** LLM trộn số `Điều 9` của QĐ 400/2021 lên QĐ 336/2025 và trích nhầm `[5]` (Điều 13).
  - **`FN=1` (`manual=true`, `auto=false`):** `dev-seed-34` — câu trả lời nêu đúng quyền NCKH và từ chối mềm phần thủ tục đăng ký, nhưng `qwen4` phạt câu gợi ý chung Khoa/Đoàn cuối câu (tương tự Cụm 3).

---

## 6. Nhật ký Colab Pro `L4` & Hướng tiếp theo (Cụm 5)

### 6.1. Nhật ký vận hành & dọn dẹp (`colab-mcp`)
- **Khoảng thời gian GPU:** `2026-12-20T22:10:08+07:00` → `2026-12-20T22:21:40+07:00` (**~`11.5` phút**).
- **Cấu hình & tốc độ:** `NVIDIA L4` (`19,310 / 23,034 MiB` VRAM, CUDA 13.0), `52 GiB` High-RAM, `235.6 GB` đĩa trống; `llama.cpp b13548` (`cuda-12.8`, cài `16s`); tải `UD-IQ4_XS` 2 shard (`1m37s`); khởi động `llama-server` (`21s`, `n_ctx=16384`, `total_slots=1`, `KV=q8_0`, `THINKING_MODE=False`); `cloudflared 2026.12.2`; Cell 6 đạt **`3/3`**, Cell 9 đạt **`4/4`** (`GET /` → `404`, unauth `/props` → `401`, unauth `/v1/chat/completions` → `401`, auth → `200 OK CTUT RAG`, sau 1 lần thử lại do độ trễ DNS); `--stage score` `v2-dev` (`133` câu / `113` chấm): **`365.53s` (`6m06s`)**, `0` lỗi.
- **Dọn dẹp bảo mật:** Cell 12 đã dừng sạch `cloudflared`/`llama-server`, Cell 4 đã xác minh về mã sạch gốc (không chứa token), token tạm ngoài repo đã xóa (`TOK_EXISTS=False`). Không tự quy đổi USD do chưa có đơn giá `$/CU`.

### 6.2. Hạng mục ưu tiên đầu Cụm 5 (trước khi mở Closed Beta)
1. **Vá nhãn ĐRL tất định cho `check_scholarship` (từ `3/4` lỗi chấm mù `dev-calc-09/10`, `dev-v2-14`):** bổ sung `conduct_classification` tại ranh giới `run_tool("check_scholarship")` (theo QĐ 342/2025 Điều 9 khoản 2: `>= 90 Xuất sắc`, `>= 80 Tốt`, `>= 65 Khá`, ...) — giữ nguyên `ScholarshipResult` và schema API `/tools/scholarship`.
2. **Siết nhẹ quy tắc `SYSTEM_PROMPT`:** nhắc tách bạch `Điều 8` QĐ 336/2025 vs `Điều 9` QĐ 400/2021 cho học cải thiện (`dev-calc-08`) và nêu rõ phần tài liệu chưa bao phủ đối với câu hỏi hỏi ghép 2 tình huống (`dev-seed-02`).
3. **Triển khai HTTPS công khai & Closed Beta (`>= 20` sinh viên, `split="beta"`):** chuẩn bị dữ liệu phản hồi thực tế trước lần mở khóa `split="test"` cuối cùng.
