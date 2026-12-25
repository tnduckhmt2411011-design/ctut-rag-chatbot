# Thiết kế `v1.1` Cụm 5A: Nhãn ĐRL/GPA Tất định cho `check_scholarship` & Siết `SYSTEM_PROMPT`

- **Ngày:** `2026-12-24`
- **Nhánh:** `feat/v1-1-cum5a-conduct-prompt` (từ `main` @ `3a255a8` sau khi merge PR #22)
- **Trạng thái:** đã duyệt sau kiểm toán lỗ hổng thiết kế độc lập 2 vòng (`2026-12-24` — vá trọn vẹn Vòng 1 `3C/6I/5M` & Vòng 2 `0C/2I/4M`)

---

## 1. Bối cảnh & Mục tiêu

Sau khi **Cụm 4** hoàn tất (`eval/reports/cum4_gpa_guard_goldset_v2.md`, `docs/report.md` §22), toàn bộ tiêu chí tự động của Cổng C4 đều đạt (`judge_errors=0`, `calc ToolExecution.output = 16/16`, tri thức `Faithfulness = 95.35%`, `has_citation = 98.84%`, `OOS = 26/27 = 96.30%`), song hậu kiểm mù độc lập (`n=27`, `Model="pro"`) phát hiện `4` lỗi `FP` cần dứt điểm trước khi mở Closed Beta:

1. **Nguyên nhân gốc hệ thống (`3/4` lỗi `FP` — `dev-calc-09`, `dev-calc-10`, `dev-v2-14`):** `check_scholarship()` nhận `conduct_score` dạng số nhưng chỉ trả `{eligible, tier, reasons}`, chưa trả nhãn xếp loại ĐRL tất định theo QĐ 342/QĐ-ĐHKTCN ngày 08/04/2025 Điều 9 khoản 2 trang 5. Khi diễn giải, LLM tự đoán và sai thực tế (`dev-calc-09`: `"ĐRL 85 đạt loại Khá"` thay vì *Tốt*), đồng thời `dev-calc-10` & `dev-v2-14` tự gán nhãn ngoài context/tool (và gắn trích dẫn `[2]` QĐ 447/2025 cho nhãn ĐRL).
2. **Nguy cơ bất đối xứng ở nhãn học lực GPA (phát hiện kiểm toán **C2**):** trên `dev-calc-10/11/12` và `dev-v2-14`, `tier` học bổng không phản ánh trực tiếp nhãn học lực GPA (ví dụ `GPA 3.65 → Xuất sắc`, `ĐRL 88 → Tốt` ⇒ `tier = Giỏi`). Nếu LLM viết song song nhãn GPA mà chunk QĐ 447/2025 không in ngưỡng số `3.60/3.20/2.50`, hậu kiểm mù có thể tiếp tục bắt lỗi tương tự ĐRL.
3. **Trộn điều khoản & bỏ sót vế chưa bao phủ (`dev-calc-08`, `dev-seed-02`):** `dev-calc-08` bê `"Điều 9"` của QĐ 400/2021 sang QĐ 336/2025 (hai văn bản gần trùng `Tên văn bản`, chỉ khác `Ban hành` & `Áp dụng`) và trích nhầm `[5]` Điều 13; `dev-seed-02` trả lời đúng phần trễ tiến độ NVQS nhưng bỏ sót vế chưa được quy định (*"nợ chuẩn đầu ra"*).

### Quyết định chủ dự án đã chốt
1. **Tách 2 PR:** **Cụm 5A** (PR này: vá `conduct_classification` + `gpa_classification` tại ranh giới `run_tool("check_scholarship")` + siết `SYSTEM_PROMPT` + eval đầy đủ `133` câu `v2-dev` + hậu kiểm mù); **Cụm 5B** làm sau (HTTPS công khai & Closed Beta `>= 20` sinh viên, `split="beta"`).
2. **Phạm vi eval:** chạy lại toàn bộ **`133` câu `eval/goldset_v2_dev.jsonl`** (parity truy xuất + live `Gemini` generate + live Colab Pro `L4` `Qwen4-35B-A3B` score) + hậu kiểm mù toàn bộ `calc` và `out_of_scope` không từ chối cứng.
3. **Dữ liệu niêm phong:** tiếp tục đóng băng tuyệt đối `eval/goldset.jsonl` (`split="test"`, `48` câu) tới sau Closed Beta.
4. **Quyết định D1 (từ kiểm toán C2):** gắn song song cả **`conduct_classification`** (QĐ 342/2025) lẫn **`gpa_classification`** (từ `rules.classification` đã xác minh, làm tròn `ROUND_HALF_UP` 2 chữ số) tại `run_tool("check_scholarship")` để phòng vệ đối xứng `100%`, giữ nguyên `ScholarshipResult` và `/tools/scholarship`.

---

## 2. Phương án cân nhắc (Approaches)

| Phương án | Mô tả | Đánh đổi | Quyết định |
|---|---|---|---|
| **A (Config-driven tại ranh giới `run_tool`)** | Thêm bảng 6 mức `scholarship.conduct_classification` trong `rules/grading.yaml`, validate trong `src/ctut_rag/tools/rules.py`, gắn `gpa_classification` & `conduct_classification` tại `run_tool("check_scholarship")` trong `src/ctut_rag/tools/registry.py`. | Không đổi `ScholarshipResult` hay `/tools/scholarship`; giữ nguyên truy vết `conduct_source_doc_id` / `source_doc_id`; tương thích ngược fixture test có `conduct_classification=None`. | **Đã chọn** |
| **B (Hardcode ngưỡng trong `registry.py`)** | Gắn trực tiếp hằng số `90/80/65/50/35/0` trong Python. | Nhanh nhưng phá chuẩn cấu hình truy vết nguồn quy chế của dự án. | Loại |
| **C (Mở rộng `ScholarshipResult` & `/tools/scholarship`)** | Thêm trường mới thẳng vào dataclass & `ScholarshipResponse`. | Phá hợp đồng schema API đã chốt và mở rộng diff sang `scholarship.py` / `tools_router.py`. | Loại |

---

## 3. Ràng buộc & Tệp đóng băng (`0` diff so với `3a255a8`)

- **Cấm sửa (`git diff --exit-code 3a255a8 -- ...`):**
  `eval/goldset.jsonl`, `eval/goldset_v2_dev.jsonl`, `pyproject.toml`, `uv.lock` (`0` gói GPU `nvidia-`/`cuda-`/`triton`), `web/`, `data/manifest.csv`, `src/ctut_rag/tools/gpa.py`, `src/ctut_rag/tools/scholarship.py`, `src/ctut_rag/tools/__init__.py`, `src/ctut_rag/api/tools_router.py`, `eval/judge.py`, `eval/judge_audit.py`.
- **Không đổi chỉ mục & truy xuất:** `ranking_profile="tier_l1_l2_year"`, `min_score=0.05`, `112` docs / `7,243` chunks, `payload_schema_version=2`, `0` rebuild.
- **Bảo mật & dữ liệu:** tuyệt đối `0` đọc/in/commit `.env`, API keys, `HANDOFF.md`, `split="test"`, `data/{raw,processed,index,logs}`, `eval/{contexts,answers_,cache,scored_,summary_,audit_,score_raw_}*`, `.superpowers/`, `web/.next`; không chép SĐT cán bộ; không tự quy đổi USD/`$/CU`; không dùng shorthand trộn prefix ID (`dev-seed-02/10/24/32/34`, `dev-var-07`).

---

## 4. Tổng hợp Xử lý Kiểm toán Lỗ hổng Thiết kế (2 vòng)

- **Vòng 1 (`3 Critical / 6 Important / 5 Minor`):**
  - `C1`: bỏ `"QĐ 342/2025 Điều 9 khoản 2"` và `"QĐ 447/2025"` khỏi `TOOL_SPECS[1].description` (do judge & phiếu mù không thấy `TOOL_SPECS`) để loại vector ảo giác trích dẫn ngoài `contexts`/`tool_outputs`.
  - `C2`: gắn thêm `gpa_classification` song song với `conduct_classification` (chủ dự án chốt D1).
  - `C3`: validate tất-cả-hoặc-không trong `classify_conduct_score()` & `classify_gpa_score()`, cấm bỏ qua dòng lỗi rồi rơi nhầm bậc thấp hơn; kiểm tra `verified is True` trước khi phát nhãn.
  - `I1–I6`, `M1–M5`: đối chiếu full header (`Ban hành | Áp dụng`); kiểm trùng nhãn normalized (`_normalize_text_key`) & kiểm 2-sequence không phải `str`/`bytes`; script xuất phiếu mù giữ đúng 10 khóa của `judge_audit.py` + `oos_honest_soft_refusal: null`; copy cache rewrite sang tệp mới `eval/cache_rewrite_cum5a_v2_gemini.jsonl`; dùng `row["has_citation"]`; kiểm xác minh PDF QĐ 342/2025 trang 5 (đã ghi ở `docs/report.md` §13); test float nguyên `85.0`; commit mã sạch trước khi eval; ghi đúng thông số judge `temperature=0.0, max_tokens=64`; khóa diff cả `data/manifest.csv` và `src/ctut_rag/tools/gpa.py`.
- **Vòng 2 (`0 Critical / 2 Important / 4 Minor`):**
  - `I1`: tách Quy tắc 6 thành 2 câu riêng để ràng buộc chống suy diễn nhãn phân loại/khoảng điểm áp dụng cho **mọi công cụ** (`compute_gpa` lẫn `check_scholarship`).
  - `I2`: `classify_conduct_score()` kiểm đối xứng cả 4 trường truy vết `source_doc_id`, `conduct_source_doc_id`, `article`, `cohort_applicable` (khác rỗng và khác sentinel `"chưa có trong tài liệu"`).
  - `M1`: trong `ensure_scholarship_verified()`, đặt kiểm tra `conduct_source_doc_id is None` (`RuleNotVerifiedError`) ngay sau dòng kiểm tra `conduct_source_doc_id is not None` (trước mọi kiểm tra cấu trúc `ValueError`), rồi mới gọi `_validate_conduct_classification(..., require_floor=True, expect_mapping=False)` sau `_validate_scholarship_tiers(...)`.
  - `M2`: Quy tắc 3 nêu đối chiếu cả **tiêu đề và nội dung** đoạn `[n]` để bao phủ các chunk có `article=None`.
  - `M3`: thêm assert không chứa `"342"` và `"447"` trong `TOOL_SPECS[1].description`.
  - `M4`: khóa `GEMINI_MODEL=gemini-3.5-flash-lite` trước khi chạy retrieval/generate; script xuất mù lọc thêm `isinstance(row.get("faithful"), bool)` và assert `0` dòng lỗi chấm; thêm test `rules.verified=False` + `rules.scholarship.verified=True`.

---

## 5. Thiết kế chi tiết

### 5.1. `rules/grading.yaml`
Cập nhật chú thích dòng `80–81` liệt kê đủ 6 mức ĐRL đã xác minh trên PDF QĐ 342/QĐ-ĐHKTCN ngày `08/04/2025` Điều 9 khoản 2 trang 5 (`docs/report.md` §13: `Xuất sắc >= 90, Tốt: 80–<90, Khá: 65–<80, Trung bình: 50–<65, Yếu: 35–<50, Kém < 35`) và thêm mục `scholarship.conduct_classification`:

```yaml
  conduct_classification:
    - min_score: 90
      label: "Xuất sắc"
    - min_score: 80
      label: "Tốt"
    - min_score: 65
      label: "Khá"
    - min_score: 50
      label: "Trung bình"
    - min_score: 35
      label: "Yếu"
    - min_score: 0
      label: "Kém"
```

### 5.2. `src/ctut_rag/tools/rules.py`
- Mở rộng `ScholarshipRules` với `conduct_classification: list[tuple[int, str]] | None = None`.
- Thêm `_validate_conduct_classification(raw_cls, *, context, require_floor, expect_mapping) -> list[tuple[int, str]]`:
  - Cấm `str`/`bytes`/non-`Sequence`.
  - `expect_mapping=True`: `Mapping` có `min_score`, `label`; `expect_mapping=False`: `Sequence` (không phải `str`/`bytes`) có độ dài `2`.
  - `min_score`: `_require_int_range(..., lo=0, hi=100)` (chặn `bool`, `float`, `< 0`, `> 100`).
  - `label`: chuỗi khác rỗng, chuẩn hóa `NFC` sau `strip()`; chặn trùng `min_score` và trùng nhãn chuẩn hóa (`_normalize_text_key`).
  - Sắp xếp giảm dần theo `min_score`; khi `require_floor=True` yêu cầu không rỗng và mốc thấp nhất là `0`.
- Trong `_parse_scholarship_section()`: nếu `raw_sch.get("conduct_classification") is not None`, parse bằng `_validate_conduct_classification(..., require_floor=require_complete, expect_mapping=True)`; ngược lại `None`.
- Trong `ensure_scholarship_verified(rules)`:
  - Sau kiểm tra `if sch.conduct_source_doc_id is not None:` (trước mọi kiểm tra cấu trúc `ValueError`): nếu `sch.conduct_classification is not None and sch.conduct_source_doc_id is None`, ném `RuleNotVerifiedError`.
  - Sau `_validate_scholarship_tiers(...)`: nếu `sch.conduct_classification is not None`, gọi `_validate_conduct_classification(..., context="ScholarshipRules", require_floor=True, expect_mapping=False)`.

### 5.3. `src/ctut_rag/tools/registry.py`
- Giữ nguyên import từ `ctut_rag.tools.registry` (không sửa `src/ctut_rag/tools/__init__.py`).
- Cập nhật mô tả `TOOL_SPECS[1]` (`check_scholarship`) trung tính, không nhúng `"QĐ 342/2025"` hay `"QĐ 447/2025"`.
- Thêm `classify_conduct_score(conduct_score: int, rules: GradingRules) -> str | None`: chặn `bool`/non-`int`/ngoài `[0, 100]`, kiểm `GradingRules`/`ScholarshipRules`/`sch.verified is True`, kiểm đủ 4 trường truy vết (`source_doc_id`, `conduct_source_doc_id`, `article`, `cohort_applicable`) khác rỗng & khác sentinel, gọi `_validate_conduct_classification(..., require_floor=False, expect_mapping=False)` kiểu tất-cả-hoặc-không (`except ValueError: return None`), trả nhãn đầu tiên có `conduct_score >= min_score`.
- Thêm `classify_gpa_score(gpa4: float, rules: GradingRules) -> str | None`: chặn `bool`/non-real/non-finite, kiểm `Decimal(str(gpa4))` trong `[0, 4]` trước khi làm tròn `ROUND_HALF_UP` về `0.01` (`-0.0 -> 0.00`), kiểm `GradingRules`/`rules.verified is True` + đủ 3 trường truy vết (`source_doc_id`, `article`, `cohort_applicable`), gọi `_validate_classification(..., require_floor=False, expect_mapping=False)` tất-cả-hoặc-không, trả nhãn chuẩn hóa `NFC` đầu tiên có `gpa_dec >= Decimal(str(min_gpa))`.
- Trong `run_tool(call, rules)` nhánh `check_scholarship`: giữ nguyên lời gọi `check_scholarship(...)` và đường lỗi `{"error": ...}`; chỉ khi thành công mới gắn `"gpa_classification"` (nếu khác `None`) và `"conduct_classification"` (nếu khác `None`) vào `payload`.

### 5.4. `src/ctut_rag/generation/prompts.py`
Cập nhật `SYSTEM_PROMPT` (giữ đủ 8 quy tắc và mọi từ khóa mà test hiện có kiểm tra; siết Quy tắc 2, 3, 4, 6 theo đúng bản vá Vòng 2: đối chiếu tiêu đề và nội dung đoạn `[n]`, không gắn `[n]` cho nhãn chỉ có trong kết quả công cụ, nêu rõ phần chưa quy định trong câu hỏi ghép nhiều vế, dùng đúng `gpa_classification`/`conduct_classification` cho `check_scholarship`, và giữ ràng buộc chống suy diễn nhãn phân loại/khoảng điểm cho **mọi công cụ**).

---

## 6. Cổng nghiệm thu C5A (`eval/goldset_v2_dev.jsonl`, `133` câu `dev`)

- Parity truy xuất (`tier_l1_l2_year`, copy `cache_rewrite_cum4_v2_gemini.jsonl` → `cache_rewrite_cum5a_v2_gemini.jsonl`, `GEMINI_MODEL=gemini-3.5-flash-lite`): khớp **`Recall@5 = 81.13% (86/106)`**, **`MRR = 0.5890`**.
- `judge_errors == 0`.
- `calc ToolExecution.output`: **`16/16` (`100%`)** (`11/11` `compute_gpa` + `5/5` `check_scholarship` khớp đủ `(eligible, tier, gpa_classification, conduct_classification)`: `dev-calc-09: (True, "Giỏi", "Giỏi", "Tốt")`, `dev-calc-10: (False, None, "Giỏi", "Xuất sắc")`, `dev-calc-11: (False, None, "Xuất sắc", "Xuất sắc")`, `dev-calc-12: (True, "Khá", "Xuất sắc", "Khá")`, `dev-v2-14: (True, "Giỏi", "Xuất sắc", "Tốt")`).
- `calc Faithfulness`: `qwen4 >= 15/16 (93.75%)`, **hậu kiểm mù `Model="pro"` `>= 15/16 (93.75%)`** với **`5/5` câu `check_scholarship` đạt `manual_faithful=True` (`0` lỗi nhãn ĐRL/GPA)**.
- Tri thức (`policy`, `procedure`, `multi_turn` không từ chối cứng): `Faithfulness >= 90.0%`; `has_citation` (từ `row["has_citation"]`, báo cáo thô và loại từ chối mềm) `>= 95.0%`.
- `OOS` kết hợp (`n=27`): `>= 26/27 (96.3%)`, mục tiêu **`27/27 (100%)`** (`dev-seed-02` đạt `oos_honest_soft_refusal=True`, nêu rõ phần chưa bao phủ *"nợ chuẩn đầu ra"*).
- `0` diff tệp đóng băng, `0` gói GPU, `ruff check .`, `pytest -q`, `scripts/validate_manifest.py`, offline `scripts/ci_eval_smoke.py`, review toàn nhánh độc lập đạt **`APPROVED 0/0/0`**.

---

## 7. Cập nhật Vòng 5A.1 (Sau hậu kiểm mù nghiêm ngặt lượt `c0b36ac`)

- **Kết quả lượt `c0b36ac` (`eval/answers_cum5a_v2_gemini.jsonl`, `eval/scored_cum5a_v2_gemini_by_qwen4.jsonl`, `eval/audit_cum5a_spot_summary.json`):** mọi chỉ số tự động đều PASS (`judge_errors=0`, `calc ToolExecution=16/16`, `0/5` lỗi nhãn ĐRL/GPA, tri thức `Faithfulness=84/86 = 97.67%`, `has_citation=82/86 = 95.35%`, `OOS` kết hợp **`27/27 = 100.00%`**, `calc qwen4=15/16 = 93.75%`), nhưng hậu kiểm mù nghiêm ngặt (`Model="pro"`, `n=27`) chấm `calc` `manual_faithful = 6/16 (37.50%)` (`calc agreement = 7/16 = 43.75%`, ma trận `calc`: `TP=6, FP=9, FN=0, TN=1`; thực chất nội dung/nhãn `14/16`) vì `8/10` ca lỗi (`dev-calc-01`, `dev-calc-05`, `dev-calc-06`, `dev-calc-07`, `dev-calc-09`, `dev-calc-12`, `dev-v2-13`, `dev-v2-14`) gắn `[n]` lên số/nhãn kết quả công cụ, `dev-calc-02` (`1` `FP`) trích `[1, 3, 4, 5]` cho quy định GDTC vắng mặt trong top-5, và `dev-calc-08` (`1` `TN`) đảo `attempt=1/2` + bê `Điều 9` sang `[5]` (`Điều 13`).
- **Quyết định chủ dự án (`2026-12-25`):** chạy vòng **5A.1** trước khi mở PR để dứt điểm lỗi gắn `[n]` lên kết quả công cụ, giữ `has_citation` tri thức `>= 95.0%` và kiểm lại thứ tự `attempt=1/2`.
- **Kiểm toán độc lập bản vá 5A.1 (`2 Critical / 4 Important / 2 Minor`):**
  - `C1`: giữ **Quy tắc 2** ngắn gọn, ưu tiên khẳng định (bắt buộc `[n]` cho `'Ngữ cảnh tài liệu'`) và dời toàn bộ danh sách cấm gắn `[n]` chi tiết sang **Quy tắc 6** để bảo vệ `has_citation` nhóm tri thức.
  - `C2` & `I1`: thêm lối thoát cho quy định chi tiết không có trong `'Ngữ cảnh tài liệu'` (không gắn `[n]`, không tự suy diễn tên văn bản/Điều/Khoản/nhãn/khoảng điểm) và phủ đủ trường JSON thật (`breakdown`, `classification`, `reasons`, `tier`, `gpa_classification`, `conduct_classification`).
  - `I2` & `M1`: cấm cả tự suy rộng sang đời văn bản chưa có trong ngữ cảnh ở Quy tắc 3; bổ sung ràng buộc thứ tự thời gian `attempt=1` (lần đầu/điểm cũ) → `attempt=2` (lần sau/cải thiện) ở cả `TOOL_SPECS[0]` lẫn Quy tắc 6 (không nhúng `"336"`/`"400"`).
  - `I3` & `I4`: tái sử dụng `eval/contexts_cum5a_v2_dev.jsonl` (`index_chunks_sha256` khớp), thêm cổng kiểm tra 0 đồng trước khi mở Colab Pro `L4` (kiểm `has_citation >= 82/86`, `attempt=1/2` trên cả `dev-calc-07`, `dev-calc-08`, `dev-v2-12`, và toàn bộ `16` câu `calc` + `11` OOS mềm), commit trước khi `--stage generate` và không commit giữa `--stage generate` và `--stage score`.
- **Cập nhật Vòng 5A.2 (sau cổng 0 đồng `914efca`):**
  - Cổng 0 đồng `914efca` (`0` tốn GPU Colab) đạt `calc ToolExecution = 16/16` (`3/3` retake đúng thứ tự thời gian), `Knowledge has_citation = 83/86 (96.51%)`, **`15/16` câu `calc` sạch lỗi gắn `[n]`** (còn `dev-calc-12` gắn `[1]–[4]` ở cuối dòng gạch đầu dòng), nhưng bắt sớm `2` lỗi hồi quy OOS mềm (`dev-seed-41` lấy quy trình *thẻ sinh viên* thay *thẻ BHYT*; `dev-seed-02` bỏ sót vế *"nợ môn / nợ chuẩn đầu ra"*).
  - Sau kiểm toán nhanh độc lập (`0C/3I/1M`), siết **Quy tắc 4** (chấp nhận từ đồng nghĩa/viết tắt hợp lệ nhưng cấm lấy quy trình khác bản chất dù gần tên trả lời thay/bổ sung ngoài phạm vi; bắt buộc nêu rõ đích danh từng phần/điều kiện/trường hợp chưa quy định) và **Quy tắc 6** (cấm `[n]` kể cả cuối dòng/gạch đầu dòng trong phần kết quả tính toán, tách hẳn sang câu/mục riêng biệt).
