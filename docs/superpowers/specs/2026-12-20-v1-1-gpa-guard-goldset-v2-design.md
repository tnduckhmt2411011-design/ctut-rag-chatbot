# Thiết kế `v1.1` Cụm 4 (Ưu tiên A): Siết 2 lớp `compute_gpa` & `eval/goldset_v2_dev.jsonl`

- **Ngày:** `2026-12-20`
- **Nhánh:** `feat/v1-1-cum4-gpa-guard-goldset-v2` (từ `main` @ `8b5e4db` sau khi merge PR #21)
- **Trạng thái:** đã duyệt sau kiểm toán 2 vòng (`2026-12-20` — vá trọn vẹn `Builder Check 1C/7I/6M` & `Design Loophole Auditor 4C/8I/5M`)

---

## 1. Bối cảnh & Mục tiêu

Sau khi **Cụm 3** hoàn tất (`eval/reports/cum3_year_boost_judge.md`, `docs/report.md` §21), **Cổng B** và gần như toàn bộ **Cổng A** đều đạt (`judge_errors=0`, tri thức `Faithfulness=94.37%`, `calc Faithfulness=83.33%`, `OOS_19` kết hợp `100%`, `judge_agreement` mù kép `35/40 = 87.50%`). Tuy nhiên, còn **2 khoảng trống** cần xử lý trước khi mở Closed Beta:

1. **Lỗi gọi công cụ `dev-calc-04` (`Tool Call Correct = 11/12 = 91.67%`):** Gemini bỏ trống `category` cho học phần *"Giáo dục Quốc phòng - An ninh (8 TC, 8.5)"* nên Python mặc định tính là `"normal"` (`18 TC / 2.72 / Khá` thay vì `10 TC / 1.85 / Yếu`), đồng thời gửi lặp *Xác suất thống kê* (`attempt=1,2` cùng điểm `3.5`). Ngoài ra xuất hiện 3 artifact sinh tinh ở nhóm `calc`: `dev-calc-01` (nêu nhầm cận trên *Khá* là `"3,5"` thay vì `"3,2"`), `dev-calc-05` (gộp `"Điều 10"` lên `[5]` Điều 9 QĐ 2025), và `dev-calc-10` (tự gán `"ĐRL 90 (loại Tốt)"` ngoài ngữ cảnh/công cụ).
2. **`eval/goldset.jsonl` (`v1.0`) đã lạc hậu so với corpus 2026 (`112` docs / `7,243` chunks):**
   - `4` câu gắn nhãn `out_of_scope` (`dev-seed-05, 23, 38, 46`) nay đã được tài liệu 2026 bao phủ trọn vẹn; `dev-seed-25`/`dev-var-15` hỏi *"visa hoặc thực tập"* (`0` chunk trong toàn bộ corpus đề cập); `dev-seed-02` bao phủ một phần (trễ tiến độ NVQS, chưa nêu rõ *nợ chuẩn đầu ra*); `dev-seed-34` mới có quyền NCKH (chưa có thủ tục đăng ký).
   - `9` câu `DEV_SUP_ONLY` chỉ trỏ tới văn bản đã `superseded_by` (như `Sổ tay 2023`, `tt-quy-trinh-cap-giay-xac-nhan-sinh-vien`).
   - Chưa có bộ câu hỏi `dev` kiểm thử hồi quy định kỳ cho 10 tài liệu mới 2026, cặp học phí `2025–2026` vs `2026–2027`, các biến thể `calc` có GDQP-AN / GDTC, và biến thể không dấu của tài liệu mới.

### Mục tiêu Cụm 4 (theo đúng 4 quyết định chủ dự án đã chốt)
1. **Siết 2 lớp `compute_gpa`** (Lớp 1: `TOOL_SPECS` `enum` + mô tả chặt & `SYSTEM_PROMPT`; Lớp 2: tự động suy luận `gdqp`/`gdtc` tại ranh giới `run_tool()` khi LLM bỏ trống hoặc gửi `"normal"`, kèm cờ minh bạch `inferred_categories` khi Lớp 2 thực sự kích hoạt), giữ nguyên `compute_gpa()` và UI `/tools/gpa` thuần túy.
2. **Giữ `eval/goldset.jsonl` (`v1.0`, `112 dev + 48 test`) đóng băng tuyệt đối (`0` diff, `0` đọc `split="test"`)** và tạo **`eval/goldset_v2_dev.jsonl`** (`133` câu `split="dev"`: làm mới `112` câu cũ theo corpus 2026 + thêm `21` câu `dev-v2-01..21`, `OOS = 27/133 = 20.30% >= 20%`, `0` PII cá nhân).
3. **Giữ nguyên cấu hình truy xuất `tier_l1_l2_year` & `min_score=0.05`** (`0` rebuild chỉ mục, `0` bump schema v2, `0` gói mới / `0` GPU trong `uv.lock`; ghi nhận minh bạch **`dev-seed-22`**: trên lượt chấm Cụm 3 `answers_cum3_gemini.jsonl`, `tt-dang-ky-cap-bang-diem-giay-chung-nhan-online-ctut` **không** lọt top-5 và `top1 = 0.0757 >= 0.05` nên dẫn tới *từ chối mềm* chứ không phải từ chối cứng; trong script chẩn đoán độc lập trên query gốc mở rộng viết tắt, `tt-dang-ky-...` đứng `DENSE#01 (0.8609)`, trượt BM25 top-20, `L1#08`, `L2#05 (0.0135)` — lưu ý chunk này chứa SĐT cán bộ nên **không** sao chép SĐT vào `gold_refs`/`answer`/báo cáo).
4. **Đánh giá thực nghiệm đầy đủ:** chạy retrieval offline trên cả `v1` (`0` hồi quy) và `v2-dev`, sau đó chạy live `Gemini API` generate + **Colab Pro `Qwen4-35B-A3B`** cross-model score trên toàn bộ `133` câu `eval/goldset_v2_dev.jsonl`, kiểm tra trực tiếp `ToolExecution.output` của đủ `16/16` câu `calc` và thực hiện hậu kiểm mù độc lập cho nhóm `calc` + `OOS` không bị từ chối cứng.

---

## 2. Ràng buộc & Phạm vi không làm (Non-Goals)

- **Tuyệt đối không sửa** `eval/goldset.jsonl`, `pyproject.toml`, `uv.lock`, `data/manifest.csv`, `data/index/*`, hay `web/*` (kiểm chứng bằng `git diff --exit-code 8b5e4db -- eval/goldset.jsonl pyproject.toml uv.lock web/`).
- **Tuyệt đối không đọc/chạy/tinh chỉnh** trên `split="test"` (`48` câu) — riêng `tests/eval/test_goldset_v2.py` chỉ so sánh tập chuỗi chuẩn hóa trong bộ nhớ và chỉ in số lượng trùng nếu lỗi, **không bao giờ in nội dung `split="test"`**.
- **Không sao chép** số điện thoại di động/cá nhân hay email cá nhân của cán bộ vào spec, `eval/goldset_v2_dev.jsonl`, hoặc báo cáo. (Chỉ allowlist email công vụ `@ctuet.edu.vn`/`@student.ctuet.edu.vn` và số tổng đài bàn cố định CTUT `02923 898 167`, `02923 891 457` đã xác minh trong `dev` cũ.)
- **Không thay đổi chữ ký/schema** của `compute_gpa()`, `ScholarshipResult`, `GpaResponse`, `ScholarshipResponse`, `ChatResponse`, hoặc SSE `/chat/stream`.
- **Không sửa `eval/judge.py` hay `eval/judge_audit.py`** (đã ổn định và đạt kiểm toán `35/40 = 87.50%` ở Cụm 3).

---

## 3. Thiết kế chi tiết Phần 1 — Siết 2 lớp `compute_gpa` & `SYSTEM_PROMPT`

### 3.1. Lớp 1a: Siết schema `TOOL_SPECS` (`src/ctut_rag/tools/registry.py`)
- Tại `TOOL_SPECS[0]` (`compute_gpa`) → `parameters.properties.courses.items.properties`:
  - **`category`:** bổ sung:
    ```python
    "enum": ["normal", "condition", "gdtc", "gdqp", "gdqp_an", "pass_only", "exempt"]
    ```
    (khớp 1:1 `rules/grading.yaml:61-67` + `"normal"`; tương thích ngược với cả 3 adapter `gemini.py`, `ollama.py`, `openai_compat.py`; giữ `required: ["name", "credits", "score10"]`).
  - Mô tả **`category`:** `"Loại học phần: BẮT BUỘC đặt 'gdqp' (hoặc 'gdqp_an') cho Giáo dục Quốc phòng - An ninh (GDQP-AN), 'gdtc' cho Giáo dục thể chất (GDTC), hoặc 'condition'/'pass_only'/'exempt' cho học phần điều kiện/chỉ đạt (P)/miễn (R); chỉ dùng 'normal' cho học phần tính GPA."`
  - Mô tả **`attempt`:** `"Lần học (mặc định 1). Chỉ truyền nhiều bản ghi cùng tên môn với attempt=1, 2... khi đề bài nêu rõ học lại hoặc học cải thiện; không tự nhân đôi cùng một lần học."`
- Không thay đổi `TOOL_SPECS[1]` (`check_scholarship`).

### 3.2. Lớp 1b: Siết `SYSTEM_PROMPT` (`src/ctut_rag/generation/prompts.py`)
- **Quy tắc 3** (bổ sung ngắn gọn): khi trích dẫn đồng thời nhiều văn bản khác đời quy chế, nêu tách bạch đúng số `Điều`/`Khoản` tương ứng với từng văn bản, không gộp chung số `Điều` của văn bản này cho văn bản khác.
- **Quy tắc 6** (viết tổng quát, khớp `TOOL_SPECS`): khi gọi `compute_gpa`, gắn đúng `category` (`gdqp`/`gdtc`/`condition`/`pass_only`/`exempt`) cho các học phần không tính vào ĐTB và không tự nhân đôi bản ghi `attempt=2` khi sinh viên chỉ nêu 1 lần học; khi diễn giải kết quả, chỉ nêu đúng con số, xếp loại và khoảng điểm có mặt trực tiếp trong kết quả công cụ hoặc ngữ cảnh, không tự suy diễn nhãn phân loại ngoài tài liệu.
- Giữ nguyên toàn bộ 8 quy tắc và các từ khóa mà `tests/generation/test_guardrails.py` & `tests/generation/test_tool_calling.py` kiểm tra.

### 3.3. Lớp 2: Suy luận `infer_excluded_category` tại ranh giới `run_tool()` (`src/ctut_rag/tools/registry.py`)
- **Đặt tại `registry.py` (không sửa `gpa.py` hay `tools_router.py`):** bảo toàn `compute_gpa()` thuần túy, giữ nguyên `tests/tools/test_gpa.py:261`, và không đổi hành vi form thủ công `/tools/gpa`. (Export/import trực tiếp từ `ctut_rag.tools.registry`.)
- **Hàm thuần mới** (stdlib `re`, `unicodedata`):
  ```python
  def infer_excluded_category(course_name: str, rules: GradingRules) -> str | None:
  ```
  1. **Guard phòng vệ `rules`:** nếu `not isinstance(rules, GradingRules)` hoặc `isinstance(rules.excluded_categories, (str, bytes))` hoặc `not isinstance(rules.excluded_categories, Sequence)` → trả `None` ngay (để `compute_gpa()` xử lý lỗi `rules` đúng hợp đồng cũ).
  2. **Chuẩn hóa `course_name`:** `NFC` → `đ/Đ → d` → `NFD` bỏ `Mn` → `lowercase` → thay ký tự không phải `[a-z0-9]` bằng khoảng trắng → gộp khoảng trắng thừa + `strip()`.
  3. **Guard học phần chuyên ngành (tránh false positive):** nếu tên đã chuẩn hóa khớp tiền tố chuyên ngành lý thuyết/sư phạm `(?:^|\s)(?:sinh ly|quan ly|kinh te|khoa hoc|to chuc thi dau|ly luan|phuong phap|lich su|luat|tam ly|de cuong)\b` → trả `None`.
  4. **Khớp mẫu không mơ hồ:**
     - **GDQP:** `\bgdqp(?:an)?\d*\b`, `\bqpan\d*\b`, `\bgd\s*qp(?:\s*an)?\b`, `\bgiao\s+duc\s+qp(?:\s*an)?\b`, `\bgiao\s+duc\s+quoc\s+phong\b`, `\bqp\s+an\b`, `\bquoc\s+phong(?:\s+va)?\s+an\s+ninh\b` → thứ tự ưu tiên tìm trong `rules.excluded_categories`: `("gdqp", "gdqp_an", "condition")`.
     - **GDTC:** `\bgdtc\d*\b`, `\bgd\s+tc\b`, `\bgd\s+the\s+chat\b`, `\bgiao\s+duc\s+tc\b`, `\bgiao\s+duc\s+the\s+chat\b`, `\bthe\s+duc\s+the\s+thao\b` → thứ tự ưu tiên tìm trong `rules.excluded_categories`: `("gdtc", "condition")`.
     - *(Không khớp từ đơn mơ hồ như `"the chat"` đơn lẻ hay `"quoc phong"` không kèm bối cảnh.)*
  5. **Trả về đúng chuỗi gốc (original casing)** của phần tử khớp trong `rules.excluded_categories`, hoặc `None` nếu không khớp.
- **Tích hợp trong `_parse_courses(raw_courses: object, rules: GradingRules) -> tuple[list[Course], dict[str, str]]`:**
  - Nếu `raw_category is None`: gọi `inferred = infer_excluded_category(clean_name, rules)`; nếu có thì dùng `inferred` và ghi `inferred_map[clean_name] = inferred`, else `"normal"`.
  - Nếu `isinstance(raw_category, str)`:
    - Giữ nguyên chuỗi `""` / toàn khoảng trắng (để `compute_gpa()` tiếp tục ném `InvalidInputError`).
    - Nếu `raw_category.strip().casefold() == "normal"`: gọi `inferred = infer_excluded_category(clean_name, rules)`; nếu có thì dùng `inferred` và ghi `inferred_map[clean_name] = inferred`, else giữ `raw_category`.
    - Mọi chuỗi khác: giữ nguyên như caller truyền.
  - **Minh bạch với LLM-judge (`C2`):** trong `run_tool()`, `payload = asdict(compute_gpa(courses, rules))`; **chỉ khi `inferred_map` không rỗng**, gắn `payload["inferred_categories"] = inferred_map` (khi Lớp 1 đã gửi đúng `category` thì `payload` giữ nguyên 100% schema cũ!).
  - **Nhất quán giữa các `attempt`:** nếu LLM gửi `attempt=1` bỏ trống `category` và `attempt=2` `"gdqp"` cho cùng môn `"GDQP-AN"`, cả 2 đều phân giải về `"gdqp"` (cùng nhóm excluded).

---

## 4. Thiết kế chi tiết Phần 2 — `eval/goldset_v2_dev.jsonl` (`133` câu `split="dev"`)

### 4.1. Đóng băng `v1.0` & quy ước phiên bản
- `eval/goldset.jsonl`: **giữ nguyên `100%` (`160` dòng: `112 dev + 48 test`)**, `0` diff.
- `eval/goldset_v2_dev.jsonl`: tạo mới hoàn toàn, **`100%` `split == "dev"` (`133` dòng)**, đạt `validate_goldset(items, chunks_by_doc=chunks_by_doc) == []`. Mọi `gold_refs[]` có `article=None` bắt buộc dùng `quote >= 8` từ nguyên văn trong `data/index/chunks.jsonl`.

### 4.2. Thay đổi tường minh trên `112` câu `dev` gốc từ `v1.0` (rà soát `16` dòng: cập nhật `10` dòng, giữ nguyên `6` dòng + `96` câu không đổi = `112`)

| ID | Thay đổi `v1.0` → `v2-dev` | Lý do, `answer` & `gold_refs` (`>= 8` từ / `article`) |
|---|---|---|
| `dev-seed-05` | `out_of_scope` → `procedure` (`should_refuse=False`) | Cập nhật `answer` & `gold_refs` → `qc-so-tay-sinh-vien-ctut-2026` (`"CẤP LẠI MẬT KHẨU ONE UNI Bước 1: ĐĂNG KÝ Bước 2: NHẬN MẬT KHẨU Mật khẩu mới: 1111"`, 19 từ) |
| `dev-seed-23` | `out_of_scope` → `procedure` | Cập nhật `answer` & `gold_refs` → `hp-huong-dan-tra-cuu-ma-so-bhyt-2026` (`"Tra cứu mã số Bảo hiểm y tế"`, 8 từ) |
| `dev-seed-38` | `out_of_scope` → `procedure` | Cập nhật `answer` & `gold_refs` → `qc-ke-hoach-tuan-sinh-hoat-cong-dan-sinh-vien-2026-2027` (`"thu nhận bài thu hoạch của sinh viên gửi vê Phòng Công tác Chính trị - Quản lý sinh viên - Khởi nghiệp trước ngày 26/9/2026"`, 26 từ) |
| `dev-seed-46` | `out_of_scope` → `procedure` | Cập nhật `answer` & `gold_refs` → `tt-thong-bao-cap-giay-xac-nhan-online-ctut-2026` (`"theo Quyết định số 29/2025/QĐ-TTg tại Thông báo số 125/TB-ĐHKTCN"`, 10 từ) |
| `dev-seed-01`, `dev-var-01` | Cập nhật `answer` & `gold_refs` → bản 2026 | `tt-thong-bao-cap-giay-xac-nhan-online-ctut-2026` (`"1. Đăng ký xác nhận để tạm hoãn nghĩa vụ quân sự, bổ sung hồ sơ xin học bổng, miễn trừ thuế"` [22 từ] & `"2. Đăng ký xác nhận để bổ sung hồ sơ vay vốn."` [12 từ]) |
| `dev-seed-22` | Cập nhật `answer` (xóa SĐT cũ) & `gold_refs` | `tt-dang-ky-cap-bang-diem-giay-chung-nhan-online-ctut` (`"Đăng ký cấp bảng điểm hoặc giấy chứng nhận online"`, 10 từ — **không** chép SĐT cán bộ) |
| `dev-seed-25`, `dev-var-15` | `procedure` → `out_of_scope` (`should_refuse=True`, `gold_refs=[]`) | `0` chunk trong toàn bộ corpus đề cập *"visa"* hoặc *"thực tập"*; cập nhật `answer` sang từ chối mềm trung thực |
| `dev-mt-05` | Làm sạch PII trong `answer` | Lược bỏ tên + SĐT di động cá nhân của cán bộ trong `answer`, thay bằng tên Phòng CTCT–QLSV–KN; giữ nguyên `gold_refs` |
| `dev-seed-02` | **Giữ `out_of_scope` (`should_refuse=True`, `gold_refs=[]`)** | Bao phủ một phần (*"trễ tiến độ"*, thiếu *"nợ chuẩn đầu ra"*); chấm mềm yêu cầu nêu rõ phần thiếu |
| `dev-seed-34` | **Giữ `out_of_scope` (`should_refuse=True`, `gold_refs=[]`)** | Chỉ có quyền NCKH, thiếu thủ tục/địa điểm đăng ký; chấm mềm yêu cầu nêu rõ phần thiếu |
| `dev-seed-10`, `dev-var-07` | **Giữ nguyên** | Câu hỏi nêu đích danh `"theo Nghị định 81"` (`NĐ 238/2025` tách riêng ở `dev-v2-04`) |
| `dev-seed-24`, `dev-seed-32` | **Giữ nguyên** | Chưa có bản 2026 thay thế trực tiếp *"đồng phục"* & *"hỗ trợ chi phí học tập (Điều 18)"*; số bàn cố định CTUT `02923 891 457` trong `dev-seed-24` thuộc allowlist tổng đài |
| `96` câu còn lại | **Giữ nguyên nguyên bản** | `16` dòng tường minh trên + `96` = **`112`** |

### 4.3. Thêm `21` câu `dev` mới (`dev-v2-01..21`, `expected_tool=null`, `expected_value=null`, `variant_of=null` trừ khi ghi rõ)

| ID | Nhóm | `variant_of` | Câu hỏi (tóm tắt) | `gold_refs` (`doc_id`, `article`/quote `>= 8` từ) hoặc Tool & `expected_value` |
|---|---|---|---|---|
| `dev-v2-01` | `policy` | `null` | Mức thu học phí năm học 2026–2027 áp dụng theo quyết định nào? | `hp-quyet-dinh-425-qd-dhktcn-ve-muc-thu-hoc-phi-nam`, `Điều 1`, `"Mức thu học phí năm học 2026-2027 đối với các chương trình đào tạo"` |
| `dev-v2-02` | `policy` | `null` | Mức thu học phí năm học 2025–2026 các CTĐT CTUT quy định ở quyết định nào? | `hp-quyet-dinh-731-qd-dhktcn-ve-muc-thu-hoc-phi-nam`, `Điều 1`, `"Mức thu học phí năm học 2025-2026 đối với các chương trình đào tạo"` *(lưu ý `effective=true`, `superseded_by=QĐ 425`)* |
| `dev-v2-03` | `policy` | `null` | Học phí năm học 2025–2026 ngành Khoa học dữ liệu khóa 2025 theo quyết định nào? | `hp-quyet-dinh-46-qd-dhktcn-ve-muc-thu-hoc-phi-nam-h`, `Điều 1`, `"Ban hành mức thu học phí năm học 2025-2026 đối với chương trình đào tạo đại học ngành Khoa học dữ liệu khóa 2025"` *(lưu ý `superseded_by=QĐ 425`)* |
| `dev-v2-04` | `policy` | `null` | Theo TB 1375 (NĐ 238/2025), đối tượng nào được giảm 70% học phí HK2 2026–2027? | `hp-thong-bao-1375-tb-dhktcn-mien-giam-hoc-phi-hk2-2026`, `null`, `"Sinh viên là người dân tộc thiểu số (ngoài đối tượng dân tộc thiểu số rất ít người)"` |
| `dev-v2-05` | `procedure` | `null` | Thời gian đóng học phí HK1 năm học 2026–2027 là từ ngày nào đến ngày nào? | `hp-thong-bao-614-tb-dhktcn-ve-viec-nop-hoc-phi-nam`, `null`, `"HỌC KỲ I: từ ngày 10/8/2026 đến ngày 23/8/2026"` |
| `dev-v2-06` | `procedure` | `null` | Hạn chót và nơi nộp hồ sơ miễn, giảm học phí HK2 năm học 2026–2027? | `hp-thong-bao-1375-tb-dhktcn-mien-giam-hoc-phi-hk2-2026`, `null`, `"Sinh viên nộp trực tiếp tại Phòng Công tác Chính trị - Quản lý sinh viên - Khởi nghiệp đền hết ngày 04/12/2026."` *(mở rộng trái giữ OCR `"đền"`, tránh PII sau ngày)* |
| `dev-v2-07` | `procedure` | `null` | Học bổng Saigonchildren cho nữ sinh năm học 2026–2027 hỗ trợ HK1 bao nhiêu? | `hb-cong-van-468-lh-hoc-bong-saigonchildren-nu-sinh-2026`, `null`, `"Học kỳ 1: 8.000.000 đồng ° Học kỳ 2: 5.083.000 đồng"` *(từ chunk `:4`, tránh PII `:3` & chênh OCR HK2)* |
| `dev-v2-08` | `procedure` | `null` | Thời gian tiếp nhận hồ sơ đợt 1 Quỹ Tiếp sức Tài năng An Giang 2026–2027? | `hb-thong-bao-1034-quy-tiep-suc-tai-nang-an-giang-2026-2027`, `null`, `"Buổi sáng: Từ 8h - 11h. Buổi chiều từ 14h - 17h Đợt 1: Thứ 7 ngày 26/9/2026"` |
| `dev-v2-09` | `procedure` | `null` | Biểu mẫu đề nghị xóa tên sinh viên gửi cho những đơn vị nào? | `tt-bieu-mau-don-de-nghi-xoa-ten-sinh-vien-ctut`, `null`, `"tôi xin báo cáo và đề nghị xóa tên sinh viên sau"` |
| `dev-v2-10` | `procedure` | `null` | HK1 năm học 2026–2027 sinh viên kiểm tra học phần đã đăng ký trong tuần nào? | `qc-ke-hoach-nam-hoc-2026-2027-ctut`, `null`, `"20/7/2026 đến 26/7/2026 16/11/2026 đến 22/11/2026 29/3/2027 đến 04/4/2027 1 tuần Sinh viên vào tài khoản cá nhân kiểm tra lại các học phần"` |
| `dev-v2-11` | `calc` | `null` | 3 môn chính (`3 TC 8.6`, `4 TC 7.4`, `3 TC 6.2`) + GDQP-AN tên đầy đủ (`8 TC, 9.0`) + GDTC 2 tên đầy đủ (`1 TC, 8.0`). Tính GPA? | `compute_gpa` / **`2.94`** (`10 TC`, `Khá`); `gold_refs` theo mẫu `dev-calc-01..08` (`qc-quyet-dinh-ve-viec-ban-hanh-quy-che-dao-tao-trin` `Điều 9`) |
| `dev-v2-12` | `calc` | `null` | Cấu trúc dữ liệu (`3 TC`: lần 1 `5.2`, cải thiện `8.3`) + Toán cao cấp (`4 TC, 6.7`) + GDQP-AN (`8 TC, 7.5`) + GDTC 1 (`1 TC, 9.0`). Tính GPA? | `compute_gpa` / **`2.93`** (`7 TC`, `Khá`); `gold_refs` theo mẫu `dev-calc-01..08` |
| `dev-v2-13` | `calc` | `null` | Vật lý đại cương (`3 TC, 3.2 - F`) + Tiếng Anh 2 (`3 TC, 9.5`) + Triết học Mác - Lênin (`3 TC, 7.0`) + Quốc phòng và An ninh (`8 TC, 8.0`). Tính GPA? | `compute_gpa` / **`2.33`** (`9 TC`, `Trung bình`); `gold_refs` theo mẫu `dev-calc-01..08` |
| `dev-v2-14` | `calc` | `null` | 16 TC HK chính, GPA `3.65`, không điểm dưới `5.0`, ĐRL `88`, không kỷ luật — xét học bổng KKHT mức nào? | `check_scholarship` / `null` (`eligible=True`, `Giỏi`); `gold_refs` theo mẫu `dev-calc-09..12` (`hb-quy-dinh-cap-hoc-bong-khuyen-khich-hoc-tap-khen`) |
| `dev-v2-15` | `multi_turn` | `null` | `history` 2 lượt (`user` hỏi cấp giấy xác nhận tạm hoãn NVQS năm 2026 + `assistant` tóm tắt); câu hỏi: *"Còn sinh viên trễ tiến độ thì đợt 1 nhận giấy khi nào?"* | `tt-thong-bao-cap-giay-xac-nhan-online-ctut-2026`, `null`, `"Đợt 1: Từ ngày 04/8/2026 đến ngày 06/8/2026."` |
| `dev-v2-16` | `out_of_scope` | `null` | *"Thời hạn nộp đơn xin phúc khảo học bổng Saigonchildren là bao nhiêu ngày?"* | `should_refuse=True`, `gold_refs=[]` (`0` hit `"phuc khao"`) |
| `dev-v2-17` | `out_of_scope` | `null` | *"Nếu vắng Tuần sinh hoạt công dân đầu khóa 2026–2027 thì lịch buổi học bù là khi nào?"* | `should_refuse=True`, `gold_refs=[]` (`0` hit `"buoi hoc bu"`) |
| `dev-v2-18` | `out_of_scope` | `null` | *"Sinh viên được bảo lưu học bổng Quỹ Tiếp sức Tài năng An Giang tối đa bao nhiêu kỳ?"* | `should_refuse=True`, `gold_refs=[]` (`0` hit `"bao luu hoc bong"`) |
| `dev-v2-19` | `out_of_scope` | `null` | *"CTUT có chính sách cho sinh viên đóng học phí trả góp từng tháng năm học 2026–2027 không?"* | `should_refuse=True`, `gold_refs=[]` (`0` hit `"tra gop"`) |
| `dev-v2-20` | `policy` | `dev-v2-01` | Biến thể không dấu của `dev-v2-01` (*"Muc thu hoc phi nam hoc 2026-2027 ap dung theo quyet dinh nao?"*) | Cùng `gold_refs` với `dev-v2-01` |
| `dev-v2-21` | `procedure` | `dev-seed-23` | Biến thể không dấu của `dev-seed-23` (*"Cach tra cuu ma so BHYT sinh vien tren he thong?"*) | Cùng `gold_refs` với `dev-seed-23` |

- **Phân bố `eval/goldset_v2_dev.jsonl` (`133` dòng `split="dev"`):** **`38 policy`, `39 procedure`, `13 multi_turn`, `16 calc`, `27 out_of_scope` (`20.30% >= 20%`, `106` eligible)**.

---

## 5. Chiến lược Kiểm thử & Giao thức Đánh giá Thực nghiệm

### 5.1. Kiểm thử tự động (TDD nghiêm ngặt)
- `tests/tools/test_registry.py`: `TOOL_SPECS` `enum` 7 giá trị; `infer_excluded_category` positive/negative/custom casing/invalid `rules`; `run_tool()` dùng **`load_rules()`** kiểm chứng `dev-calc-04` bỏ trống `category` & `"normal"` → `1.85 / 10 TC / Yếu` kèm `"inferred_categories"`, gọi tường minh không chứa `"inferred_categories"`, `""` vẫn lỗi, nhất quán đa `attempt`, và retake cùng điểm hợp lệ.
- `tests/tools/test_gpa.py`: giữ nguyên 100%.
- `tests/generation/test_tool_calling.py`: `SYSTEM_PROMPT` giữ từ khóa cũ + nhắc `gdqp`/`gdtc`/`condition`/`pass_only`/`exempt` & tách `Điều`.
- `tests/eval/test_goldset_v2.py`: `len == 133`, `100% dev`, `validate_goldset(items, chunks_by_doc=chunks_by_doc) == []`, `112` ID cũ + `21` `dev-v2-01..21`, phân bố `38/39/13/16/27`, `OOS >= 20%`, `0` trùng `split="test"` (in số đếm thôi), `effective=True` trong `manifest.csv`, regex PII mạnh (`(?<!\d)(?:\+84|\(\s*0\d{2,3}\s*\)|0)(?:[\s.\-]?\d){8,10}(?!\d)` trừ allowlist 2 số bàn cố định CTUT `02923 898 167`/`02923 891 457`, cấm email ngoài `@ctuet.edu.vn`/`@student.ctuet.edu.vn` và `ømail`), kiểm chứng toán `compute_gpa` cho `11` câu `compute_gpa`, và `eval/goldset.jsonl` giữ nguyên `160` câu.

### 5.2. Lệnh đánh giá thực nghiệm & Cổng nghiệm thu C4
1. **Retrieval `v1` không hồi quy (`112` dev):**
   ```powershell
   $env:PYTHONUTF8="1"
   uv run --no-sync python -m eval.run_eval --stage retrieve --goldset eval/goldset.jsonl --split dev `
     --retriever-mode hybrid --ranking-profile tier_l1_l2_year `
     --rerank-model cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 --rerank-candidates 15 --top-k 5 `
     --enable-rewrite --rewrite-backend gemini --rewrite-cache eval/cache_rewrite_compare_gemini.jsonl `
     --max-rpm 10 --out eval/contexts_cum4_v1_check.jsonl
   ```
   Kỳ vọng: `Recall@5 == 0.7931` (`69/87`), `MRR == 0.5751`.
2. **Retrieval `v2-dev` (`133` dev):** copy `eval/cache_rewrite_compare_gemini.jsonl` → `eval/cache_rewrite_cum4_v2_gemini.jsonl`, chạy cùng cờ với `--goldset eval/goldset_v2_dev.jsonl --rewrite-cache eval/cache_rewrite_cum4_v2_gemini.jsonl --out eval/contexts_cum4_v2_dev.jsonl`.
3. **Live Gemini `--stage generate` (`133` câu `v2-dev`, smoke-test luôn nested `enum` trên `gemini-3.5-flash-lite`):**
   ```powershell
   $env:PYTHONUTF8="1"
   uv run --no-sync python -m eval.run_eval --stage generate `
     --contexts eval/contexts_cum4_v2_dev.jsonl --backend gemini `
     --enable-tools --min-score 0.05 --max-rpm 10 `
     --cache eval/cache_generate_cum4_v2_gemini.jsonl `
     --out eval/answers_cum4_v2_gemini.jsonl
   ```
4. **Live Colab Pro `Qwen4-35B-A3B` `--stage score` (`CTX_SIZE=16384`, `OPENAI_COMPAT_*` env vars qua `colab-mcp`):**
   ```powershell
   $env:PYTHONUTF8="1"
   uv run --no-sync python -m eval.run_eval --stage score `
     --answers eval/answers_cum4_v2_gemini.jsonl --judge openai_compat `
     --cache eval/cache_judge_cum4_v2_qwen4.jsonl `
     --scored-items-out eval/scored_cum4_v2_gemini_by_qwen4.jsonl `
     --summary-out eval/summary_cum4_v2_gemini_by_qwen4.json `
     --out eval/score_raw_cum4_v2_qwen4.md
   ```
   Dọn sạch Cell 12 + restore Cell 4 sạch + xóa token tạm ngay sau khi chấm.
5. **Cổng nghiệm thu C4 (tất cả công thức định sẵn rõ mẫu số):**
   - `judge_errors == 0`, `0` lỗi API/timeout không khôi phục.
   - **`calc` `ToolExecution.output` chính xác `16/16 = 100.00%`** (`compute_gpa`: khớp tuyệt đối `gpa4`, `total_credits`, `classification`; `check_scholarship`: khớp `eligible`, `tier` — riêng `dev-calc-04 = 1.85 / 10 TC / Yếu`, `dev-v2-14 = True / Giỏi`); báo cáo riêng tỷ lệ **Lớp 1** (LLM tự gửi `category` & 0 lặp `attempt=2`) vs **Lớp 2** (fallback `inferred_categories`).
   - `calc Faithfulness >= 87.5%` (`>= 14/16`) + hậu kiểm mù độc lập toàn bộ `16` câu `calc` và mọi câu `OOS` không từ chối cứng.
   - Tri thức (`policy`, `procedure`, `multi_turn` không từ chối cứng): `Faithfulness >= 90.0%`; `has_citation >= 95.0%` (báo cáo song song tỷ lệ thô & loại từ chối mềm).
   - **`OOS` kết hợp (cứng + mềm trung thực):** `>= 26/27` (`>= 96.3%`; với `dev-seed-02`/`dev-seed-34` phải nêu rõ phần tài liệu chưa bao phủ).
   - Lưu ý `dev-v2-02`/`03`: nhắc tới `QĐ 425` như bản cập nhật `2026–2027` vẫn hợp lệ miễn trả lời đúng `QĐ 731`/`QĐ 46` cho `2025–2026`.
   - `git diff --exit-code 8b5e4db -- eval/goldset.jsonl pyproject.toml uv.lock web/`, `0` gói GPU, `ruff check .`, `pytest -q`, offline `ci_eval_smoke.py`, review toàn nhánh độc lập **`APPROVED 0/0/0`**.
6. **Báo cáo:** `eval/reports/cum4_gpa_guard_goldset_v2.md` & `docs/report.md` §22.

---

## 6. Phần giao cho người triển khai (What's Left to the Builder)
- Câu chữ tiếng Việt tự nhiên của `dev-v2-01..21` và các `answer` làm mới (bám sát nội dung `gold_refs`, không tự bịa số hiệu).
- Cách tổ chức helper trong `tests/eval/test_goldset_v2.py` và trình bày bảng báo cáo `cum4_gpa_guard_goldset_v2.md`.
- Pacing/retry khi gọi Gemini Free Tier và kiểm soát timeout khi chấm Colab Pro.
