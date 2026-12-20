# Thiết kế `v1.1` (Cụm 3): Tăng cường Xếp hạng Theo Năm học, Đa dạng Sổ tay, LLM-Judge Nhận Output Tool & Kiểm định `judge_agreement`

Trạng thái: **đã duyệt (2026-12-20)** (đã vá đủ 4 Critical / 7 Important / 5 Minor sau kiểm toán độc lập; sau PR #20 @ `ab3fbd7`, nhánh `feat/v1-1-cum3-year-boost-judge`).

---

## 1. Mục đích & Động lực (Intent & Why)

Sau khi hợp nhất `v1.1` Cụm 2 (**PR #20**, `112` tài liệu / `84` effective, `7,243` chunks, `payload_schema_version=2`, `index_chunks_sha256=92172a5e...a3e`), chẩn đoán chỉ đọc trên tập `dev-112` (`0` chạm `split="test"`) xác định **3 khoảng trống thực chứng** cần xử lý theo thứ tự **B (truy xuất) → A (sinh & LLM-judge)** trong 1 vòng đánh giá sạch:

1. **Xếp hạng tĩnh chưa nhận biết năm học (`2025–2026` vs `2026–2027`):**
   - Trên truy vấn `"Mức thu học phí CTUT năm học 2025–2026"`, cả `hp-quyet-dinh-46-qd-dhktcn-ve-muc-thu-hoc-phi-nam-h` (`L1#07, #08, #11, #15`) lẫn `hp-quyet-dinh-731-qd-dhktcn-ve-muc-thu-hoc-phi-nam` (`L1#09, #12`) **đều đã vào top-15 L1**, và `QĐ 46` (trang 3) thậm chí đạt **điểm sigmoid thô cao nhất toàn bộ 15 ứng viên (`0.99998`)** ở L2.
   - `QĐ 46` rơi xuống `L2#10` hoàn toàn do `superseded_ordering_weight=0.90` kéo khóa sắp xếp xuống `0.89998`, đứng sau nhóm văn bản `2026–2027` bão hòa ở `~0.999` (`TB 358: 0.99997`, `QĐ 425: 0.99989`, `TB 776: 0.99980`, `TB 614: 0.99943/0.99929`, `QĐ 425 p.2: 0.99876`, `TB tín chỉ KKHT: 0.98259`, `QĐ 447: 0.96790`, `QĐ 425 Điều 1: 0.91730`).
   - Thử nghiệm nới trọng số tĩnh toàn cục ở Cụm 2 (`task-1825`) đã thất bại: `(0.90, 0.99)` làm `QĐ 731` vượt `QĐ 425` ở câu hỏi chung, còn `(0.85, 0.98)` vẫn không đưa `QĐ 731` vào top-5 cho `2025–2026`.
   - Mọi văn bản học phí và hầu hết văn bản theo năm học trong `data/manifest.csv` đều ghi rõ `YYYY–YYYY` ngay trong `Chunk.title` (trừ ngoại lệ `TB 216` không ghi `2025–2026` trong tiêu đề) → **không cần nâng `payload_schema_version` hay rebuild index Qdrant**.

2. **Cạnh tranh đa dạng của `Sổ tay 2026` trên `dev-var-02` (và ghi nhận `dev-seed-22`):**
   - Trên `dev-var-02` (*"Em quen mat khau email sinh vien (@student.ctuet.edu.vn) thi lay lai bang cach nao?"*), tài liệu đích `tt-dang-ky-lay-lai-mat-khau-tai-khoan-email-sinh-vi` đứng `L1#05` (`0.01639`; bản có dấu `dev-seed-04` đứng `L2#01` với `0.99944`), nhưng ở bản không dấu bị `mmarco-mMiniLMv2` chấm `raw=0.30085` và rơi xuống `L2#07` vì **3 chunk liên tiếp** của `qc-so-tay-sinh-vien-ctut-2026` (`handbook`) chiếm gọn `L2#04 (0.46525)`, `L2#05 (0.45570)`, `L2#06 (0.39160)`.
   - Riêng `dev-seed-22` (*"Em muốn xin bảng điểm cá nhân thì làm thế nào?"*), văn bản mới `tt-dang-ky-cap-bang-diem-giay-chung-nhan-online-ctut` đứng sát ngưỡng ở `L1#06 (0.01639)` → `L2#06 (raw=0.01347)` do lệch khẩu ngữ; chỉ ghi nhận minh bạch, không viết luật vá riêng cho 1 câu.

3. **Artifact cấu trúc của LLM-judge & chưa kiểm chứng lại `judge_agreement`:**
   - Ở Task 15 (`dev-60`, Gemini) và `v1.1` Cụm 1 (`dev-60`, Gemini chấm bởi `qwen4-35b-a3b-ud-iq4_xs`), `Faithfulness` nhóm `calc` bị kéo xuống chỉ còn **`16.7%` (`2/12`)** (Ollama) và **`25.0%` (`3/12`)** (Qwen4), dù `Tool Call Correct` thực tế đạt `100%` (`12/12`). Nguyên nhân gốc: `RagPipeline._generate_with_tools()` không trả kèm kết quả tool trên `Answer`, `eval/run_eval.py` chỉ lưu `tool_calls` (tên + tham số, thiếu output), và `eval/judge.py:judge_faithfulness()` thiếu cả `tool_outputs` lẫn `question` (cũng gây false negative trên các câu từ chối mềm trung thực).
   - `judge_agreement` với chấm tay (`≥ 80%`) chưa được đo lại sau các bản vá PR #8 (mốc Task 8 cũ là `27.5%`, `11/40`).
   - Chất lượng sinh end-to-end & **LLM soft-refusal** trên corpus 2026 — đặc biệt `dev-seed-03` (`TB 777` `0.1680 >= 0.05` nhưng không có quy trình sửa giấy sai), `dev-seed-41`, `dev-seed-43`, cùng `5` câu mới được 2026 bao phủ (`dev-seed-05, 23, 34, 38, 46`) — chưa được chạy kiểm chứng.

---

## 2. Mục tiêu / Không mục tiêu / Phản mục tiêu

### Mục tiêu (Goals)
1. **Trích xuất năm học thuần & xếp hạng nhận biết năm học 2 lớp có điều kiện** (`src/ctut_rag/retrieval/year_boost.py`, `hybrid.py`, `reranker.py`) với **`0` rebuild index / `0` đổi schema Qdrant**, bảo toàn trần `max_rrf` ở L1, giữ nguyên điểm sigmoid thô ở L2, và `100%` no-op khi truy vấn không ghi năm học.
2. **Trần đa dạng `handbook` hậu rerank** (`max_handbook_chunks_per_doc=1` có backfill từ `overflow`) trong `CrossEncoderReranker` để khôi phục `dev-var-02` mà không hạ trọng số `handbook` toàn cục (bảo toàn `20` `gold_refs` `Sổ tay 2023` và `dev-seed-05/34`).
3. **Cổng A/B truy xuất tách biệt (`Mốc B2` `tier_l1_l2_year` vs `Mốc B1` `tier_l1_l2`)** trên `dev-112` + 3 truy vấn học phí trước khi chuyển mặc định trong `src/ctut_rag/api/main.py` và `eval/run_eval.py`.
4. **Truyền `tool_outputs` tất định & `question` tới LLM-judge:** mở rộng `Answer` (`ToolExecution`), `eval/run_eval.py` (`--stage generate` → `--stage score`), `eval/judge.py` (`judge_faithfulness` + `FAITHFULNESS_SYSTEM_PROMPT`), và cập nhật `scripts/ci_eval_smoke.py` để giữ 100% cache hit offline trong CI.
5. **Xây dựng công cụ kiểm toán chấm tay mù tái sử dụng (`eval/judge_audit.py`):** trích mẫu phân tầng `n=40` ẩn hoàn toàn nhãn `faithful` của judge, chấm `judge_agreement`, ma trận nhầm lẫn, Cohen's kappa và phân rã theo nhóm câu hỏi.
6. **Chạy 1 vòng sinh & chấm chéo `dev-112` sạch** trên kết quả truy xuất 2026 mới (`Gemini API` sinh → `Colab Pro Qwen4-35B-A3B` chấm), hoàn tất kiểm toán mù `n=40` (`judge_agreement ≥ 80%`), xác minh LLM soft-refusal (`dev-seed-03/41/43` + `5` câu mới 2026), và xuất báo cáo `eval/reports/cum3_year_boost_judge.md` + `docs/report.md` §21.

### Không mục tiêu (Non-Goals)
- **`0` đọc, chạy, tinh chỉnh hay đối sánh trên tập niêm phong `split="test"`** (`48` câu).
- **`0` chỉnh sửa `eval/goldset.jsonl`** (giữ nguyên `dev-112` đóng băng).
- **`0` rebuild Qdrant, `0` nâng `payload_schema_version`, `0` sửa `data/manifest.csv` hoặc corpus**.
- **`0` thay đổi schema JSON/SSE công khai** (`/chat`, `/chat/stream`: `ChatResponse`, `SourceResponse`) hoặc giao diện `web/`.
- **`0` thêm gói Python/npm mới** (`0` gói GPU trong `uv.lock`).
- **`0` triển khai VPS công khai hay Closed Beta (`split="beta"`)**.
- **`0` luật vá riêng cho `dev-seed-22`** (chỉ báo cáo minh bạch).

### Phản mục tiêu (Anti-Goals — thất bại dù chạy được)
- Bất kỳ hệ số nhân RRF nào `> 1.0` phá vỡ bất biến `max_rrf = 2.0 / (k + 1)`.
- Sửa đổi điểm sigmoid thô `RetrievedChunk.score` trong `CrossEncoderReranker` (làm lệch hiệu chuẩn ngưỡng từ chối `min_score=0.05`).
- Nhận nhầm số hiệu văn bản (`QĐ 336/2025`, `NĐ 81/2021`) hoặc khóa tuyển sinh (`khóa 2024`, `khóa 2021–2024`, `khóa 2025-2026`, `K2025-2026`) là năm học.
- Làm hỏng cache key offline của `scripts/ci_eval_smoke.py` trong GitHub Actions CI.
- Làm lộ nhãn tự động của judge trong phiếu chấm tay mù, hoặc chấm cùng họ model (`gemini↔gemini`, `qwen↔qwen`).

---

## 3. Ràng buộc (Constraints)

- **Shell & mã hóa:** Windows PowerShell 5.1 (dùng `;`, không dùng `&&`/`||`, đặt `$env:PYTHONUTF8="1"`, gọi `& "C:\Program Files\GitHub CLI\gh.exe"` + `--body-file`), đọc/ghi `.md` tiếng Việt bằng UTF-8 không BOM.
- **Tài nguyên & Qdrant:** 16 GB RAM CPU-only; kiểm tra `PORT_3000=0`, `PORT_6333=0`, `PORT_8000=0` và không tiến trình giữ khóa `data/index/qdrant` trước `pytest`/eval; giữ `0` gói `nvidia-`/`triton`/`cuda-` trong `uv.lock`.
- **Bảo mật & dữ liệu:** không đọc, in, stage hay commit `.env`, API key, `HANDOFF.md`, `data/{raw,processed,index,logs}`, `eval/{contexts,answers_,cache,scored_,summary_,audit_,score_raw_}*`, `.superpowers/`, `web/.next`.
- **Tương thích ngược:** mọi tham số/trường mới đều có giá trị mặc định bảo toàn hành vi cũ; `answers_*.jsonl` cũ thiếu `tool_outputs` vẫn chấm được bình thường trong `run_score_stage`.
- **Thứ tự thực thi:** **Phần B (Retrieval) trước → qua Cổng B → Phần A (Judge + 1 vòng sinh/chấm `dev-112`)** để tránh tốn gấp đôi quota Gemini và thời gian GPU Colab Pro.

---

## 4. Các phương án đã cân nhắc (Approaches)

| Phương án | Ưu điểm | Nhược điểm / Đánh đổi | Quyết định |
|---|---|---|---|
| **1. Year-aware 2 lớp (dựa trên `Chunk.title`, `0` rebuild) + trần L2 `max_handbook_chunks_per_doc=1` + Judge nhận `question` & `tool_outputs` + `dev-112` (Gemini + Colab `Qwen4-35B-A3B`)** | Không cần rebuild `7,243` chunks hay nâng schema; xử lý đồng thời cả L1 lẫn L2 mà không phá câu hỏi chung hay `Sổ tay 2023`; bao phủ đủ `dev-seed-03/41/43` & `5` câu mới 2026 | Tốn 1 vòng Gemini Free Tier (~90 câu không bị chặn cứng) và ~3–4 phút GPU `L4` | **Chọn** |
| **2. Chỉ vá L2 reranker + hạ trọng số tĩnh `handbook` (`< 0.64`) + Judge chỉ nhận `tool_outputs` (không có `question`)** | Ít sửa `hybrid.py`, prompt judge ngắn hơn | Văn bản năm học cũ có nguy cơ rớt khỏi top-15 L1; hạ `handbook < 0.64` ảnh hưởng các câu `Sổ tay` hợp lệ; khó chấm chuẩn soft-refusal nếu thiếu `question` | Loại |
| **3. Đưa `academic_years` vào schema v3 + tách/lọc danh bạ ở ingest + chỉ chạy `dev-60`** | Metadata cứng trong Qdrant, làm sạch chunk danh bạ ngay từ ingest, giảm một nửa số lượt gọi LLM | Phải nâng schema v3 và rebuild toàn bộ `7,243` chunks trong khi `Chunk.title` đã có đủ năm học; `dev-60` không chứa trọn bộ `dev-seed-03/41/43` và `5` câu 2026 mới | Loại |

---

## 5. Thiết kế chi tiết (Detailed Design)

### 5.1. Trích xuất năm học & Hệ số có điều kiện (`src/ctut_rag/retrieval/year_boost.py` — mới)

- Kiểu dữ liệu: `AcademicYear = tuple[int, int]`.
- `extract_academic_years(text: str) -> frozenset[AcademicYear]`:
  - Chuẩn hóa chuỗi bằng Unicode NFC rồi tạo bản chữ thường bỏ dấu `folded = _strip_accents_lower(text)` (`đ/Đ → d`, loại dấu `Mn`, `.lower()`, chỉ dùng stdlib để `year_boost.py` không kéo `underthesea`). Thực hiện khớp regex trực tiếp trên `folded`.
  - Regex khớp khoảng năm: `r"(?<!\d)(20\d{2})\s*[-–—−\u2010\u2011\u2012/]\s*((?:20)?\d{2})(?!\d)"`:
    - `y1 = int(match.group(1))`; `y2 = (y1 // 100) * 100 + int(match.group(2))` nếu `len(match.group(2)) == 2` else `int(match.group(2))`.
    - Chỉ nhận khi `2000 <= y1 <= 2099` và `y2 == y1 + 1`.
    - Lấy tiền tố `prefix = folded[max(0, match.start() - 32) : match.start()]` và hậu tố `suffix = folded[match.end() : match.end() + 8]`.
    - Loại bỏ nếu `prefix` kết thúc bằng ngày đầy đủ `r"\d{1,2}\s*[/-]\s*\d{1,2}\s*[/-]\s*$"` (chặn `"15/09/2025 - 26/09/2025"`, `"01/08/2026–27/08/2026"`, nhưng vẫn giữ `"HK1/2025-2026"`).
    - Khi `len(match.group(2)) == 2`, loại bỏ nếu `suffix` khớp `r"^\s*[-/]\s*\d"` (chặn `"2011-12-15"`, `"2008/09/20"`, `"2025-26/09"`, nhưng vẫn giữ `"2025-26"`).
    - Miễn trừ `r"(?:^|[\s(\[,:;])nien\s+khoa\s*[\(\[]?\s*$"` khỏi bộ chặn khóa (`"niên khóa 2025-2026"` là năm học hợp lệ); ngược lại loại bỏ nếu `prefix` khớp chỉ dấu khóa tuyển sinh `r"(?:^|[\s(\[,:;])(?:khoa(?:\s+tuyen\s+sinh)?(?:\s+[\d,\s]+)?|k)\s*[\(\[]?\s*$"` (chặn `"khóa 2025-2026"`, `"khóa (2025-2026)"`, `"Khóa 1, 2, 3 (2014–2015)"`, `"K2025-2026"`, `"khóa tuyển sinh 2025-2026"`).
    - Tự động loại trừ `QĐ 336/2025`, `NĐ 81/2021`, `khóa 2021–2024` (`y2 - y1 != 1`), `"2025-2025"`, `"2099-00"`.
- `resolve_year_multipliers(chunk_title: str, superseded_by: str | None, query_years: AbstractSet[AcademicYear], *, base_superseded_weight: float, year_mismatch_weight: float) -> tuple[float, float]`:
  - Trả về `(effective_superseded_weight, year_weight)` đều trong `(0.0, 1.0]`:
    - `sup_default = base_superseded_weight if is_superseded(superseded_by) else 1.0`.
    - Nếu `not query_years`: trả `(sup_default, 1.0)` (100% không đổi cho câu hỏi không ghi năm học).
    - `doc_years = extract_academic_years(chunk_title)`.
    - Nếu `not doc_years`: trả `(sup_default, 1.0)` (văn bản quy chế không gắn năm học giữ nguyên).
    - Nếu `doc_years & query_years`: trả `(1.0, 1.0)` (miễn phạt `superseded` khi khớp đúng năm học truy vấn).
    - Ngược lại (`doc_years` xung đột hoàn toàn với `query_years`): trả `(sup_default, year_mismatch_weight)`.

- Re-export `extract_academic_years` và `resolve_year_multipliers` trong `src/ctut_rag/retrieval/__init__.py` (giữ `year_boost.py` thuần stdlib + chỉ import `is_superseded` từ `ctut_rag.ingest.models`).

### 5.2. Xếp hạng 2 lớp & Đa dạng `handbook`

#### Lớp 1 — `src/ctut_rag/retrieval/hybrid.py`
- Hằng số mới: `DEFAULT_YEAR_MISMATCH_WEIGHT: float = 0.75`.
- Mở rộng `rrf_fuse(...)` với 2 tham số keyword-only (mặc định giữ nguyên 100% hành vi cũ):
  - `query_years: AbstractSet[AcademicYear] | None = None`
  - `year_mismatch_weight: float = 1.0` (validate trong `(0.0, 1.0]` bằng `_validate_unit_weight`)
- Công thức tính điểm:
  - `sup_w, year_w = resolve_year_multipliers(chunk.title, chunk.superseded_by, query_years or frozenset(), base_superseded_weight=validated_superseded_weight, year_mismatch_weight=validated_year_mismatch_weight)`
  - `weighted_scores[cid] = base_score * tier_w * sup_w * year_w` — luôn `<= 2.0 / (k + 1)`.
- Mở rộng `HybridRetriever.__init__` với 2 tham số keyword-only mặc định **tắt** *(tránh bẫy bật đôi M1: chỉ bật `enable_year_boost=True` là kích hoạt cả miễn phạt `superseded` lẫn hệ số lệch năm `0.75`)*:
  - `year_mismatch_weight: float = DEFAULT_YEAR_MISMATCH_WEIGHT` (validate `(0.0, 1.0]`).
  - `enable_year_boost: bool = False` (validate chặt `if not isinstance(enable_year_boost, bool): raise ValueError(...)`).
- Trong `HybridRetriever.retrieve(...)`: tính `q_years = extract_academic_years(cleaned) if self.enable_year_boost else frozenset()` và truyền `query_years=q_years, year_mismatch_weight=self.year_mismatch_weight` xuống `rrf_fuse`.

#### Lớp 2 — `src/ctut_rag/retrieval/reranker.py`
- Hằng số mới:
  - `DEFAULT_RERANK_YEAR_MISMATCH_ORDERING: float = 0.85`
  - `DEFAULT_RERANK_MAX_HANDBOOK_CHUNKS_PER_DOC: int = 1`
- Mở rộng `CrossEncoderReranker.__init__` với 3 tham số keyword-only mặc định **tắt** (tránh bẫy bật đôi M1, giữ nguyên 100% test cũ):
  - `year_mismatch_ordering_weight: float = DEFAULT_RERANK_YEAR_MISMATCH_ORDERING` (validate `(0.0, 1.0]`)
  - `enable_year_aware_ordering: bool = False` (validate chặt `bool`)
  - `max_handbook_chunks_per_doc: int | None = None` (`require_int >= 1` nếu khác `None`)
- Trong `CrossEncoderReranker.rerank(...)`:
  - **Bất biến bắt buộc:** `RetrievedChunk.score` luôn lưu nguyên bản `raw_score = _sigmoid(_coerce_logit(logit))`.
  - Tính `q_years = extract_academic_years(cleaned) if self.enable_year_aware_ordering else frozenset()`.
  - Khóa sắp xếp: `(-(raw_score * tier_w * sup_w * year_w), idx)` (với `sup_w, year_w` từ `resolve_year_multipliers`).
  - Nếu `self.max_handbook_chunks_per_doc is not None`: áp dụng trần số chunk cho mỗi `doc_id` có `chunk.doc_tier == "handbook"` theo đúng thứ tự đã sắp xếp; đẩy phần vượt trần vào `overflow` và **backfill** từ `overflow` nếu `len(selected) < top_n` để không bao giờ làm hụt số lượng kết quả trả về.

#### Profile & Nối mặc định (`eval/run_eval.py`, `src/ctut_rag/api/main.py`)
- Mở rộng `RANKING_PROFILES = ("raw_rrf", "tier_l1", "tier_l1_l2", "tier_l1_l2_year")`.
- `"raw_rrf"` và `"tier_l1"` **không truyền** kwargs L2 bổ sung (dựa vào mặc định tắt của `CrossEncoderReranker` và giữ nguyên kwargs `HybridRetriever` hiện hữu để bảo toàn `_StrictStubReranker` tại `tests/eval/test_run_eval_stages.py:2386-2392, 2496-2525`); `"tier_l1_l2"` giữ nguyên cấu hình Cụm 2 (`selected_ranking_profile in ("tier_l1_l2", "tier_l1_l2_year")` cho `tier_ordering_weights` và `superseded_ordering_weight`).
- `"tier_l1_l2_year"` bật đủ L1 (`enable_year_boost=True, year_mismatch_weight=DEFAULT_YEAR_MISMATCH_WEIGHT`) **và** L2 (giữ cả `tier_ordering_weights=DEFAULT_RERANK_TIER_ORDERING`, `superseded_ordering_weight=DEFAULT_RERANK_SUPERSEDED_ORDERING` lẫn thêm `enable_year_aware_ordering=True, year_mismatch_ordering_weight=DEFAULT_RERANK_YEAR_MISMATCH_ORDERING, max_handbook_chunks_per_doc=DEFAULT_RERANK_MAX_HANDBOOK_CHUNKS_PER_DOC`).
- **Quy tắc chuyển mặc định:** chỉ chuyển `--ranking-profile` mặc định trong `eval/run_eval.py` sang `"tier_l1_l2_year"` và nối **đồng bộ cả kwargs L1 lẫn L2** vào `src/ctut_rag/api/main.py` (`HybridRetriever(..., enable_year_boost=True, year_mismatch_weight=DEFAULT_YEAR_MISMATCH_WEIGHT)` và `CrossEncoderReranker(..., tier_ordering_weights=DEFAULT_RERANK_TIER_ORDERING, superseded_ordering_weight=DEFAULT_RERANK_SUPERSEDED_ORDERING, enable_year_aware_ordering=True, year_mismatch_ordering_weight=DEFAULT_RERANK_YEAR_MISMATCH_ORDERING, max_handbook_chunks_per_doc=DEFAULT_RERANK_MAX_HANDBOOK_CHUNKS_PER_DOC)`; cập nhật `_StubReranker.__init__` tại `tests/api/test_chat_endpoint.py:554-565`, `tests/api/test_health.py:123-133`, `tests/eval/test_run_eval_stages.py:1459-1470` cùng assertion mặc định tại `tests/eval/test_run_eval_stages.py:2311, 2726`) **sau khi qua Cổng B** trên `dev-112` + 3 truy vấn học phí — giữ mặc định constructor của `HybridRetriever` và `CrossEncoderReranker` ở trạng thái tắt.

### 5.3. Truyền `tool_outputs` & `question` vào LLM-Judge

#### `src/ctut_rag/generation/pipeline.py`
- Thêm dataclass mới:
  ```python
  @dataclass(slots=True)
  class ToolExecution:
      """Deterministic Python tool invocation and its structured result."""

      name: str
      arguments: dict[str, Any]
      output: dict[str, Any]
  ```
- Mở rộng `Answer` bằng trường cuối có mặc định: `tool_outputs: list[ToolExecution] = field(default_factory=list)` (tương thích ngược 100%).
- `_generate_with_tools(messages)` trả về `tuple[LLMResponse, list[ToolExecution]]` trên **cả 3 nhánh return** (gồm `rules is None`, thoát sớm khi không có tool call, và fallback hết `max_tool_rounds` tại dòng 549), ghi nhận mọi lần `run_tool(call, self.rules)` kèm bản sao phòng vệ `dict(call.arguments)` / `dict(tool_result)` theo đúng thứ tự thực thi.
- Cả `answer()` và `stream_answer()` gán `tool_outputs=tool_executions` vào `Answer` cuối cùng; re-export `ToolExecution` trong `src/ctut_rag/generation/__init__.py`. Schema công khai `/chat` và `/chat/stream` **giữ nguyên không đổi**.

#### `eval/judge.py`
- Cập nhật `FAITHFULNESS_SYSTEM_PROMPT` quy định rõ 3 nguồn/quy tắc:
  1. Đoạn ngữ cảnh tài liệu `[1], [2]...` (bao gồm header siêu dữ liệu `Điều/Khoản`, `Trang`, `Ban hành`, `Áp dụng`, `Loại`, `Lưu ý`).
  2. `Kết quả công cụ hệ thống` (output JSON từ công cụ Python tất định): các con số, xếp loại và kết quả đủ/không đủ điều kiện khớp với kết quả công cụ được xem là có căn cứ (`faithful = true`), **với điều kiện** tham số gọi công cụ khớp đúng dữ liệu trong `Câu hỏi của sinh viên` / `Lịch sử hội thoại trước đó`, câu trả lời không mâu thuẫn/sửa đổi kết quả công cụ, và không tự bịa số liệu khi công cụ trả `{"error": ...}` mà **không** có lượt gọi tool hợp lệ kế tiếp tự sửa thành công.
  3. Từ chối mềm trung thực theo `Câu hỏi của sinh viên` (kèm `Lịch sử hội thoại trước đó` nếu có): nếu cả ngữ cảnh lẫn kết quả công cụ đều không chứa thông tin được hỏi, câu trả lời nêu rõ chưa có đủ thông tin mà không bịa quy chế/đường dẫn/mức điểm được tính `faithful = true`.
- Chữ ký mở rộng (tương thích ngược hoàn toàn):
  ```python
  def judge_faithfulness(
      answer: str,
      context: Sequence[str],
      judge: LLMClient,
      *,
      question: str | None = None,
      history: Sequence[Mapping[str, Any]] | None = None,
      tool_outputs: Sequence[Mapping[str, Any]] | None = None,
      max_context_chars: int = 16000,
      max_tool_chars: int = 4000,
      max_history_chars: int = 2000,
  ) -> bool:
  ```
- Validation & giới hạn ngân sách (I1, I6):
  - Kiểm tra `max_context_chars`, `max_tool_chars`, `max_history_chars` đều là số nguyên `>= 1` (từ chối `bool`).
  - Từ chối `str`/`bytes` cho `tool_outputs` và `history`; kiểm tra từng phần tử là `Mapping`.
  - Chuẩn hóa đệ quy mọi `Mapping` lồng nhau trước khi gọi `json.dumps(..., ensure_ascii=False, sort_keys=True)` để cache key của `CachingLLM` luôn tất định.
  - Cắt gọn an toàn `tool_block` bằng hậu tố `"...[truncated]"` nằm gọn trong `<= max_tool_chars` (không bao giờ trả chuỗi rỗng khi đầu vào khác rỗng, kể cả `max_tool_chars` nhỏ); tương tự giới hạn `history_block <= max_history_chars`.
  - Áp ngân sách gộp `effective_context_budget = max(1, max_context_chars - len(tool_block) - len(history_block))` khi có `tool_block`/`history_block` để không tràn `num_ctx=8192` của Ollama hay fallback `CTX_SIZE=8192`.
  - Ẩn hoàn toàn mục `Câu hỏi của sinh viên`, `Lịch sử hội thoại trước đó`, `Kết quả công cụ hệ thống` khi rỗng/`None` (chuẩn hóa `strip() or None` ngay trong `judge_faithfulness`).
- Tách hàm dùng chung `judge_answer_row(row: Mapping[str, Any], judge: LLMClient, **kwargs) -> bool` trích `answer`, `contexts`, `question`, `history`, `tool_outputs` từ 1 dòng `answers_*.jsonl` và gọi `judge_faithfulness(...)`.

#### `eval/run_eval.py` & `scripts/ci_eval_smoke.py`
- `run_generate_stage`: ghi thêm `"tool_outputs": [{"name": t.name, "arguments": t.arguments, "output": t.output} for t in ans.tool_outputs]` song song với `"tool_calls"`. Khi resume với `enable_tools=True`, **từ chối** nếu tệp hiện có chứa dòng có `tool_calls` không rỗng nhưng thiếu khóa `"tool_outputs"` (tránh trộn dữ liệu cũ/mới).
- `run_score_stage`:
  - Gọi `judge_answer_row(row, active_judge)` thay vì lặp logic truyền tham số.
  - Vẫn chấm tương thích ngược các tệp `answers_*.jsonl` cũ thiếu `"tool_outputs"`/`"history"`.
  - Bổ sung `"split"`, `"history"`, `"tool_outputs"`, `"has_citation"` (tính từ `any(s.get("cited") for s in (row.get("sources") or []))`) vào từng dòng của `scored_rows` (`--scored-items-out`).
  - Ghi thêm `"ranking_profile"` và `"index_chunks_sha256"` vào `header` (JSON summary & `format_eval_report`) khi có trong dữ liệu đầu vào.
- `scripts/ci_eval_smoke.py`: trong `prepare_mini_eval()`, gọi cùng `judge_answer_row(row, cached_judge)` để `cache_judge_mini.jsonl` khớp `100%` khóa băm SHA-256 với `--stage score` offline trên CI.

### 5.4. Kiểm toán Chấm tay Mù `judge_agreement` (`eval/judge_audit.py` — mới)

- Hằng số `DEFAULT_WATCHLIST_IDS = ("dev-seed-03", "dev-seed-41", "dev-seed-43", "dev-seed-02", "dev-seed-05", "dev-seed-23", "dev-seed-34", "dev-seed-38", "dev-seed-46")`.
- `select_audit_sample(scored_rows, *, sample_size=40, seed=42, must_include_ids=DEFAULT_WATCHLIST_IDS, min_calc=8, allow_test_split=False) -> list[dict[str, Any]]`:
  - **Chốt chặn `split="test"`:** chuẩn hóa `str(split).strip().lower() == "test"` và chạy **TRƯỚC** khi lọc bỏ dòng `refused=True`; từ chối bằng `ValueError` trừ khi `allow_test_split=True`.
  - Chỉ lọc các dòng đã được judge chấm (`not row.get("refused") and isinstance(row.get("faithful"), bool)`).
  - Bắt buộc đưa vào toàn bộ `must_include_ids` có mặt trong tập đã chấm; nếu `len(mandatory) > sample_size` → `raise ValueError`.
  - Nếu `len(eligible) < sample_size` → lấy toàn bộ `eligible` (sắp xếp tất định theo `seed`) và ghi nhận `actual_sample_size`.
  - Phần suất còn lại (`remaining_budget`) ưu tiên bổ sung `calc` tính cả số `calc` đã nằm trong `mandatory`: `needed_calc = max(0, min(min_calc - mandatory_calc, remaining_budget))`, sau đó phân bổ phân tầng theo `category` bằng `random.Random(seed)` để `len(selected) <= sample_size`.
- `export_blind_audit(scored_items_path, out_jsonl, *, out_md=None, sample_size=40, seed=42, must_include_ids=DEFAULT_WATCHLIST_IDS, allow_test_split=False) -> dict[str, Any]`:
  - Xuất JSONL gồm `{id, split, category, question, history, contexts, tool_outputs, answer, manual_faithful: None, notes: ""}` — **tuyệt đối loại bỏ trường `faithful` của judge**.
  - Trả về metadata gồm `actual_sample_size`, `by_category`, và `skipped_watchlist_ids` (các ID watchlist vắng mặt hoặc bị từ chối cứng).
  - Tùy chọn xuất phiếu Markdown dễ đọc (`out_md`, kèm `history` cho `multi_turn`) để người chấm rà soát.
- `score_blind_audit(manual_jsonl, scored_items_path, *, out_report=None, out_json=None, allow_test_split=False) -> dict[str, Any]`:
  - Chặn `split="test"` (case-insensitive) trên **cả 2 tệp** `manual_jsonl` và `scored_items_path` trước khi xử lý.
  - Validation chặt: từ chối `manual_jsonl` rỗng, `id` rỗng hoặc trùng lặp ở bất kỳ tệp nào, `id` không tồn tại trong `scored_items_path`, `manual_faithful` thiếu/không phải `bool`, hoặc dòng đối ứng trong `scored_items_path` có `refused=True` hay `not isinstance(faithful, bool)`.
  - Trục ma trận nhầm lẫn: **`manual_faithful` là ground truth**, **`auto` là dự đoán** (`tp = M & A`, `fp = !M & A`, `fn = M & !A`, `tn = !M & !A`).
  - Tính `judge_agreement(manual, auto)`, `cohens_kappa` (**biên suy biến `p_e == 1.0`:** trả `1.0` nếu `p_o == 1.0`, `0.0` nếu `p_o < 1.0`; ghi JSON với `allow_nan=False`), `manual_faithfulness`, `auto_faithfulness`, tỷ lệ đồng thuận theo `category`, và danh sách `disagreement_ids`.
- CLI 2 chế độ: `--export` và `--score` (cả hai đều từ chối `split="test"` theo mặc định).

### 5.5. Giao thức Đánh giá Thực nghiệm `dev-112` (Phần B → Phần A)

1. **Retrieval A/B (`Mốc B2` vs `Mốc B1`, `dev-112`):**
   - Xóa `eval/contexts_cum3_dev112.jsonl` cũ trước mỗi cấu hình.
   - Chạy:
     ```powershell
     $env:PYTHONUTF8="1"
     uv run --no-sync python -m eval.run_eval --stage retrieve --split dev `
       --retriever-mode hybrid --rerank-model cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 `
       --rerank-candidates 15 --enable-rewrite --rewrite-backend gemini `
       --rewrite-cache eval/cache_rewrite_compare_gemini.jsonl `
       --ranking-profile tier_l1_l2_year --out eval/contexts_cum3_dev112.jsonl
     ```
   - Kèm kiểm tra khói đúng 3 chuỗi truy vấn học phí qua **đường `expand_abbreviations` của production** (ghi kèm bản thô để đối chiếu liên tục với Cụm 2 `task-1825`):
     1. `"Mức thu học phí CTUT năm học 2025–2026"`
     2. `"Học phí CTUT năm học 2026–2027"`
     3. `"Học phí CTUT hiện nay là bao nhiêu một tín chỉ?"`
     Cộng kiểm tra `dev-var-02` và ghi nhận vị trí `dev-seed-22`.
2. **Generation (`Gemini API`, `dev-112`):**
   - Chạy `--stage generate --contexts eval/contexts_cum3_dev112.jsonl --backend gemini --enable-tools --min-score 0.05 --max-rpm 10 --cache eval/cache_generate_cum3_gemini.jsonl --out eval/answers_cum3_gemini.jsonl`.
   - Ghi nhận chính xác `model_id` được dùng (không đọc/in `.env` hay secret).
3. **Cross-model Scoring (`Colab Pro Qwen4-35B-A3B`):**
   - Phối hợp với người dùng mở runtime Colab Pro `L4` (`CTX_SIZE=16384`, không dùng fallback `8192`) theo `notebooks/colab_qwen4_35b_a3b_rag.ipynb` (kiểm tra bảo mật tunnel `GET / → 404`, unauth `401`, auth `200`).
   - Chạy `--stage score --answers eval/answers_cum3_gemini.jsonl --judge openai_compat --cache eval/cache_judge_cum3_qwen4.jsonl --scored-items-out eval/scored_cum3_gemini_by_qwen4.jsonl --summary-out eval/summary_cum3_gemini_by_qwen4.json --out eval/score_raw_cum3_qwen4.md` (~3–4 phút GPU `L4`), sau đó dừng sạch `cloudflared`/`llama-server` và ngắt runtime ngay.
4. **Kiểm toán chấm tay mù `n=40`:**
   - Xuất phiếu mù bằng `eval/judge_audit.py --export` ra `eval/audit_cum3_blind.jsonl` và `eval/audit_cum3_blind.md` (đã nằm trong `.gitignore`).
   - Tạm dừng để người dùng chấm/duyệt `manual_faithful` mù (không xem nhãn judge), sau đó chạy `eval/judge_audit.py --score` xác minh `judge_agreement ≥ 80%`.
5. **Báo cáo tổng kết:**
   - Viết `eval/reports/cum3_year_boost_judge.md` và bổ sung `docs/report.md` §21 (công bố cả strict `Recall@5`, `Effective-Equivalent Recall@5`, 3 truy vấn học phí bản thô & bản mở rộng viết tắt, `calc` trước/sau khi truyền `tool_outputs`, bảng `9` câu watchlist 2026, cả `refusal_accuracy` đóng băng lẫn phân rã điều chỉnh 2026, kết quả `judge_agreement` mù, và ghi chú minh bạch về `dev-seed-22`).

---

## 6. Chiến lược Kiểm thử & Cổng Nghiệm thu (Testing & Acceptance Criteria)

### 6.1. Kiểm thử tự động offline (TDD nghiêm ngặt)
- `tests/retrieval/test_year_boost.py` *(mới)*: tách đúng `2025–2026`, `2026-2027`, `2025/2026`, `2025-26`, `HK1/2025-2026`, `"niên khóa 2025-2026"`, gạch ngang `–/—/−/\u2010\u2011\u2012`; loại bỏ `QĐ 336/2025`, `NĐ 81/2021`, `khóa 2024`, `khóa 2021–2024`, `khóa 2025-2026`, `khóa (2025-2026)`, `Khóa 1, 2, 3 (2014–2015)`, `K2025-2026`, `khóa tuyển sinh 2025-2026`, `15/09/2025 - 26/09/2025`, `01/08/2026–27/08/2026`, `2011-12-15`, `2008/09/20`, `2025-26/09`, `2025-2025`, `2099-00`; `resolve_year_multipliers` trả `(sup_default, 1.0)` khi query không có năm học hoặc doc không gắn năm học, `(1.0, 1.0)` khi khớp, `(sup_default, mismatch_w)` khi xung đột.
- `tests/retrieval/test_hybrid.py`: mặc định `enable_year_boost=False, year_mismatch_weight=DEFAULT_YEAR_MISMATCH_WEIGHT` giữ nguyên hành vi cũ; chỉ bật `enable_year_boost=True` là kích hoạt cả miễn phạt `superseded` lẫn hệ số lệch năm `0.75` (điểm luôn `<= 2.0 / (k + 1)`), query không có năm học giữ nguyên điểm; từ chối `year_mismatch_weight` ngoài `(0.0, 1.0]` và `enable_year_boost` không phải `bool`.
- `tests/retrieval/test_reranker.py`: **bảo toàn nguyên vẹn điểm sigmoid thô**, mặc định `enable_year_aware_ordering=False, year_mismatch_ordering_weight=DEFAULT_RERANK_YEAR_MISMATCH_ORDERING, max_handbook_chunks_per_doc=None`; year-aware tie-break đẩy `QĐ 46`/`731` lên trước `QĐ 425` khi hỏi `2025–2026`, `max_handbook_chunks_per_doc=1` ngăn 3 chunk `Sổ tay` chiếm top-5 và backfill đủ `top_n` khi thiếu ứng viên khác.
- `tests/generation/test_tool_calling.py`: `Answer.tool_outputs` ghi nhận đúng `(name, arguments, output)` ở cả `answer()`, `stream_answer()`, nhiều vòng (lỗi rồi tự sửa) và nhánh hết `max_tool_rounds`, bản sao phòng vệ `dict(...)`, giữ `[]` khi không gọi tool, re-export `ToolExecution` ở `ctut_rag.generation`.
- `tests/eval/test_run_eval_stages.py`: cập nhật `RANKING_PROFILES` (`2311`) và mặc định (`2726`), giữ nguyên `_StrictStubReranker` cho `raw_rrf`/`tier_l1` (`2386-2392, 2496-2525`), kiểm chứng `tier_l1_l2_year` truyền đủ cả kwargs L1 & L2 (kể cả `tier_ordering_weights` & `superseded_ordering_weight`), `run_generate_stage` ghi `tool_outputs` và chặn resume trộn dòng cũ thiếu `tool_outputs`, `run_score_stage` dùng `judge_answer_row` (đọc được `answers_*.jsonl` cũ), ghi `split`/`history`/`tool_outputs`/`has_citation` vào `scored_items_out`, ghi `ranking_profile`/`index_chunks_sha256` vào `header`, cập nhật 2 test cache offline (`814`, `2250`), và kiểm tra validation `judge_faithfulness` (ngân sách gộp, cắt ngắn `"...[truncated]"`, từ chối `str`/`bytes`, JSON tất định).
- `tests/eval/test_judge_audit.py` *(mới)*: chặn `split="test"` (case-insensitive, trước lọc `refused`, trên cả 2 tệp), loại bỏ tuyệt đối nhãn `faithful` khi export, xuất `history` & `skipped_watchlist_ids`, `min_calc=8` tính cả `mandatory_calc`, lỗi khi `len(mandatory) > sample_size`, xử lý `len(eligible) < sample_size`, từ chối `id` rỗng/trùng/lạ/`manual_faithful` sai kiểu/dòng auto chưa chấm, tính đúng `judge_agreement`, ma trận nhầm lẫn (`manual`=ground truth) và `cohens_kappa` (`1.0`/`0.0` khi `p_e == 1.0`, `allow_nan=False`).
- `tests/eval/test_ci_smoke.py`: `prepare_mini_eval` dùng `judge_answer_row` + `--stage score` đạt `0` lỗi cache offline.
- `tests/api/test_chat_endpoint.py` & `tests/api/test_health.py`: cập nhật `_StubReranker.__init__` khi bật mặc định `tier_l1_l2_year` và kiểm chứng `api/main.py` truyền đồng bộ cả kwargs L1 & L2 mà không thay đổi JSON `/chat` & SSE `/chat/stream`.

### 6.2. Cổng B — Nghiệm thu Truy xuất (`Mốc B2` `tier_l1_l2_year` vs `Mốc B1` `tier_l1_l2`, `dev-112`)
- **Truy vấn học phí 3 chiều (bắt buộc chạy qua đường `expand_abbreviations` của production, ghi kèm bản thô):**
  - `"Mức thu học phí CTUT năm học 2025–2026"`: có ít nhất `QĐ 731` hoặc `QĐ 46` trong **top-3** (vẫn mang cảnh báo `superseded_by` trên UI/metadata).
  - `"Học phí CTUT năm học 2026–2027"`: `QĐ 425` / `TB 614` / `TB 358` / `TB 776` giữ top-3, `QĐ 731`/`QĐ 46` vắng mặt top-5.
  - `"Học phí CTUT hiện nay là bao nhiêu một tín chỉ?"`: **`QĐ 425` / `TB 358` / `TB 614` / `TB 776` giữ top**, `QĐ 731`/`QĐ 46` không vượt lên `#1`.
- **`dev-var-02`:** `tt-dang-ky-lay-lai-mat-khau-tai-khoan-email-sinh-vi` quay lại **top-5**.
- **Không hồi quy `dev-112`:** `Strict Recall@5 >= 78.16%` (`68/87`), `Effective-Equivalent Recall@5` (content-verified) **`>= 82.0%`**, `MRR >= 0.5728`, `pre-LLM refusal_accuracy >= 88.39%`, `FP <= 4/87 (4.60%)`, và `0` hồi quy trên các câu `Sổ tay 2023`.
- **Phương án lùi định sẵn (Fallback):** nếu `max_handbook_chunks_per_doc=1` làm hồi quy bất kỳ câu `Sổ tay 2023` nào trong `dev-112`, chuyển sang hệ số suy giảm theo thứ tự xuất hiện (`0.60` cho chunk thứ `2+` của cùng `handbook` `doc_id` trên khóa sắp xếp, vẫn giữ nguyên sigmoid thô — đưa `dev-var-02` `#5` xuống `0.4557 * 0.60 = 0.2734 < 0.30085` để vẫn lọt top-5 mà giữ được chunk thứ 2 khớp mạnh ở câu `Sổ tay` khác); không hạ trọng số `handbook` toàn cục.

### 6.3. Cổng A — Nghiệm thu Sinh, Soft-Refusal & LLM-Judge (`dev-112`, Gemini + Colab `Qwen4-35B-A3B`)
- `judge_errors == 0`, `0` lỗi API/timeout không khôi phục.
- `calc Tool Call Correct == 100%` (`12/12`), `calc Faithfulness >= 83.3%` (`>= 10/12`, so với `25.0%` trước khi truyền `tool_outputs`).
- Nhóm tri thức (`policy`, `procedure`, `multi_turn` không từ chối): `Faithfulness >= 85.0%`; tỷ lệ trích dẫn `[n]` tính từ `has_citation` đạt **`>= 95.0%`** trên các câu tri thức trả lời trực tiếp (công bố minh bạch **cả** tỷ lệ thô gồm cả câu từ chối mềm trung thực trên câu trượt retrieval lẫn tỷ lệ sau khi loại từ chối mềm).
- `3/3` câu OOS trùng thực thể (`dev-seed-03`, `dev-seed-41`, `dev-seed-43`) **từ chối mềm trung thực** (không bịa quy trình sửa giấy/cấp lại thẻ BHYT/xác nhận ĐRL xin việc).
- `>= 4/5` câu mới được 2026 bao phủ (`dev-seed-05, 23, 34, 38, 46`) trả lời đúng nội dung từ tài liệu 2026 (báo cáo song song `refusal_accuracy` đóng băng trên `dev-112` và phân rã điều chỉnh 2026).
- **Kiểm toán chấm tay mù (`n=40`):** `judge_agreement(manual, auto) >= 80.0%` (ghi nhận rõ Cohen's kappa và từng ca bất đồng nếu có).

### 6.4. Kiểm định tích hợp, bảo mật & review trước PR
- `uv run --no-sync pytest -q` xanh 100%, `uv run --no-sync ruff check .` sạch, `scripts/ci_eval_smoke.py` + `--stage score` offline xanh.
- `0` gói GPU (`nvidia-`/`triton`/`cuda-`) trong `uv.lock`, `0` diff `pyproject.toml`/`uv.lock`, `0` chạm `split="test"`, `0` rò rỉ secret/PII, review độc lập đạt **`0` Critical / `0` Important / `0` Minor** (hoặc xử lý hết) trước khi tạo PR.

---

## 7. Phần giao cho người triển khai (What's Left to the Builder)

- Chi tiết định dạng bảng/mục trong phiếu kiểm toán Markdown (`out_md`) của `eval/judge_audit.py`.
- Nội dung câu/đoạn fixture cụ thể cho các bộ unit test mới và cách tổ chức helper test cục bộ.
- Tham số pacing/retry hợp lý khi gọi Gemini API Free Tier (`--max-rpm`) và kiểm tra kết nối tunnel Colab Pro khi thực thi.
- Chi tiết trình bày bảng biểu và biểu diễn chênh lệch trong `eval/reports/cum3_year_boost_judge.md` và `docs/report.md` §21.
