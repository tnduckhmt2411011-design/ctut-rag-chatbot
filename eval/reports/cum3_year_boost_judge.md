# Đánh giá Year-Aware Ranking 2 Lớp, Handbook Cap & Tool-Aware LLM-Judge (`v1.1` Cụm 3)

## Thông tin cấu hình & Siêu dữ liệu tái lập
- **Nhánh:** `feat/v1-1-cum3-year-boost-judge` (dựa trên `main` @ `ab3fbd7` sau khi merge PR #20; `git_sha` mã chạy eval: `c095239`)
- **Tập đánh giá:** `split="dev"` (`112` câu: `87` eligible [`33 policy`, `30 procedure`, `12 multi_turn`, `12 calc`], `25` `should_refuse=True`; **`0` câu `split="test"` được đọc/chạy/tinh chỉnh**, `eval/goldset.jsonl` giữ nguyên đóng băng)
- **Chỉ mục tái sử dụng (0 rebuild, 0 bump schema):** `112` tài liệu (`84` effective, `primary=99`, `report=11`, `handbook=2`), `7,243` chunks (`payload_schema_version=2`), `index_chunks_sha256 = 92172a5e1fa3b3d801a26a64a5fdfb978f0a5033735177e48c727e39b2546a3e`
- **Cấu hình truy xuất (`ranking_profile="tier_l1_l2_year"`):** `intfloat/multilingual-e5-small` + `BM25` + `HybridRetriever` (`max_chunks_per_doc=6`, `max_report_chunks=2`, `min_pool_k=80`, `candidate_multiplier=6`, `DEFAULT_TIER_WEIGHTS={'primary': 1.0, 'handbook': 0.85, 'report': 0.35}`, `DEFAULT_SUPERSEDED_WEIGHT=0.75`, `enable_year_boost=True`, `year_mismatch_weight=0.75`) + `CrossEncoderReranker` (`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, `k=15`, `DEFAULT_RERANK_TIER_ORDERING={'primary': 1.0, 'handbook': 0.95, 'report': 0.80}`, `DEFAULT_RERANK_SUPERSEDED_ORDERING=0.90`, `enable_year_aware_ordering=True`, `year_mismatch_ordering_weight=0.85`, `max_handbook_chunks_per_doc=1` có overflow backfill, giữ nguyên điểm sigmoid thô cho `min_score=0.05`)
- **Generator:** `gemini/gemini-3.5-flash-lite` (`--enable-tools --min-score 0.05 --max-rpm 10`)
- **Cross-model Judge:** `openai_compat/qwen4-35b-a3b-ud-iq4_xs` trên Google Colab Pro `NVIDIA L4` (`CTX_SIZE=16384`, `total_slots=1`, `KV=q8_0`, `THINKING_MODE=False`, `max_tokens=1536`, `temperature=0.2`, `timeout=95.0s`)
- **Ràng buộc phụ thuộc:** `0` gói Python/npm mới, `0` gói GPU (`nvidia-`/`triton`/`cuda-`) trong `uv.lock`, không thay đổi JSON `/chat` & SSE `/chat/stream`

---

## 1. Phần B — Year-Aware Ranking 2 Lớp & L2 Handbook Diversity Cap (`Mốc B2` vs `Mốc B1`)

### 1.1. Kiến trúc triển khai
- **`src/ctut_rag/retrieval/year_boost.py` (`13c025b`):** tách năm học chuẩn (`2025–2026`, `2026-2027`, `2025/2026`, `2025-26`, `HK1/2025-2026`, `"niên khóa 2025-2026"`), loại trừ số hiệu văn bản (`QĐ 336/2025`, `NĐ 81/2021`), khóa tuyển sinh (`khóa 2024`, `khóa 2021–2024`, `K2025-2026`, `khóa tuyển sinh 2025-2026`), và ngày tháng (`15/09/2025 - 26/09/2025`, `2011-12-15`, `2025-26/09`); `resolve_year_multipliers()` miễn phạt `superseded` (`1.0`) khi khớp năm học của query và phạt lệch năm (`0.75` ở L1, `0.85` ở L2) khi xung đột.
- **`src/ctut_rag/retrieval/hybrid.py` & `reranker.py` (`7fc3708`):** `rrf_fuse` giữ trần `max_rrf = 2.0 / (k + 1)`; L2 bảo toàn điểm sigmoid thô trên `RetrievedChunk.score`, áp `max_handbook_chunks_per_doc=1` kèm overflow backfill để không thiếu `top_n`.
- **Mặc định production (`48ad3b6`, `2574c09`):** bổ sung `ranking_profile="tier_l1_l2_year"` vào `eval/run_eval.py`, ghi `ranking_profile` & `index_chunks_sha256` vào header báo cáo/summary, và sau khi vượt **Cổng B** đã nối mặc định `tier_l1_l2_year` vào `src/ctut_rag/api/main.py` & `eval/run_eval.py`.

### 1.2. Bảng đối sánh 5 mốc trên `split="dev"` (`n=112`, `eligible=87`, `0` khác biệt `rewritten_query`)

| Chỉ số | `Mốc A` (`compare_dev`) | `Mốc B0` (`tier_l1, doc=6`) | `Mốc C0` (`tier_l1_l2, doc=6`) | `Mốc B1` (`tier_l1_l2, 2026`) | **`Mốc B2` (`tier_l1_l2_year, 2026`)** |
|---|---:|---:|---:|---:|---:|
| Strict `Recall@5` (`n=87`) | 72.41% (`63/87`) | 80.46% (`70/87`) | 80.46% (`70/87`) | 78.16% (`68/87`) | **79.31% (`69/87`)** *(+1.15 pp vs B1)* |
| `Effective-Equivalent Recall@5` *(strict content-verified)* | – | – | – | 81.61% (`71/87`) | **82.76% (`72/87`)** *(≥ 82.0% PASS)* |
| `MRR` (`n=87`) | 0.5519 | 0.5776 | **0.5910** | 0.5728 | **0.5751** *(+0.0023 vs B1)* |
| `policy` (`R@5`, `n=33`) | 72.73% | 84.85% | 84.85% | 84.85% | **84.85% (`28/33`)** |
| `procedure` (`R@5`, `n=30`) | 60.00% | 66.67% | 66.67% | 56.67% | **60.00% (`18/30`)** *(+3.33 pp vs B1)* |
| `multi_turn` / `calc` (`R@5`) | 100.00% / 75.00% | 100.00% / 83.33% | 100.00% / 83.33% | 100.00% / **91.67%** | **100.00% (`12/12`) / 91.67% (`11/12`)** |
| `pre-LLM refusal_accuracy` (`n=112`) | 87.50% (`98/112`) | **89.29% (`100/112`)** | **89.29% (`100/112`)** | 88.39% (`99/112`) | **88.39% (`99/112`)** |
| `pre-LLM FP` (`n=87`) | 8.05% (`7/87`) | 5.75% (`5/87`) | 5.75% (`5/87`) | **4.60% (`4/87`)** | **4.60% (`4/87`)** |

- **Khác biệt `Mốc B1 → B2`:** tăng **`['dev-var-02']`**, mất **`[]`**, hồi quy `Sổ tay 2023`: **`[]`**, `rewritten_query` diffs: **`0`**. 4 ca `FP` giữ nguyên: `dev-seed-24`, `dev-var-13`, `dev-var-14`, `dev-var-16`.
- **`Effective-Equivalent Recall@5` (content-verified `+3`):** gồm `dev-seed-25`, `dev-var-01`, `dev-var-15` (cùng quy ước kiểm chứng nội dung nghiêm ngặt từ Cụm 2 [`corpus_refresh_ab.md`](corpus_refresh_ab.md)) → **`72/87 = 82.76%`**.
- **Phục hồi `dev-var-02` & ghi chú `dev-seed-22`:**
  - `dev-var-02`: ở `B1`, hai chunk `qc-so-tay-sinh-vien-ctut-2026` (`0.4653` ở `#4`, `0.4557` ở `#5`) đẩy tài liệu đích ra ngoài top-5; ở `B2`, `max_handbook_chunks_per_doc=1` giữ 1 chunk `Sổ tay 2026` tại `#4` (`0.4653`) và đưa `tt-dang-ky-lay-lai-mat-khau-tai-khoan-email-sinh-vi` quay lại **`#5` (`raw=0.3009`)**, giúp câu trả lời end-to-end nêu đúng quy trình email hỗ trợ công vụ `trungtamcds@ctuet.edu.vn` (`auto_faithful=true`, `manual_faithful=true`).
  - `dev-seed-22`: vẫn nằm ngoài top-5 (`top1_doc_id = qc-quy-dinh-thuc-hien-do-an-khoa-luan-tot-nghiep-th`, `top1_score = 0.0757`), nhưng ở tầng sinh đã từ chối mềm trung thực (`auto_faithful=true`, `manual_faithful=true`).

### 1.3. Kiểm tra khói 3 truy vấn học phí (bản `expand_abbreviations` production & bản thô)

| Truy vấn | Đường `EXPANDED` (production) | Đường `RAW` (đối chiếu Cụm 2) | Kết quả |
|---|---|---|---|
| `"Mức thu học phí CTUT năm học 2025–2026"` | `#1–#3 QĐ 46`, `#4–#5 QĐ 731` *(giữ metadata `superseded_by`)* | `#1–#3 QĐ 731`, `#4–#5 QĐ 46` | **PASS** *(top-3 đúng 2025–2026)* |
| `"Học phí CTUT năm học 2026–2027"` | `#1 TB 776`, `#2 TB 358`, `#3–#4 TB 614`, `#5 KH năm học 2026–2027` | `#1,#4,#5 QĐ 425`, `#2–#3 TB 614` | **PASS** *(`QĐ 731`/`46` vắng top-5)* |
| `"Học phí CTUT hiện nay là bao nhiêu một tín chỉ?"` | `#1 TB 358`, `#2,#4 TB 614`, `#3 TB 776`, `#5 QĐ 46` | `#1 QĐ 425`, `#2 Sổ tay 2026`, `#3 QĐ 731` | **PASS** *(`QĐ 731`/`46` không ở `#1`)* |

---

## 2. Phần A — `ToolExecution`, Tool- & History-Aware LLM-Judge & Kết quả `dev-112`

### 2.1. Thay đổi mã nguồn (`e9204c4`, `d1d66a5`, `c095239`)
- **`src/ctut_rag/generation/pipeline.py` & `__init__.py`:** thêm `ToolExecution` và `Answer.tool_outputs` (bản sao phòng vệ `dict(...)`) trên cả 3 nhánh trả về của `_generate_with_tools()`.
- **`eval/judge.py`:** nâng cấp `FAITHFULNESS_SYSTEM_PROMPT` (xử lý `tool_outputs` tất định, kiểm tra khớp tham số gọi tool với `question`/`history`, lượt lỗi tự sửa thành công, và từ chối mềm trung thực); thêm ngân sách gộp `context + tool + history <= max_context_chars`, cắt an toàn `...[truncated]`, JSON sắp xếp khóa tất định, và hàm dùng chung `judge_answer_row()`.
- **`eval/run_eval.py` & `scripts/ci_eval_smoke.py`:** lưu `tool_outputs`, chặn resume `enable_tools=True` trộn dòng cũ có `tool_calls` mà thiếu `tool_outputs`, dùng chung `judge_answer_row()` để khớp băm SHA-256 cache trên CI, ghi thêm `split`/`history`/`tool_outputs`/`has_citation` vào `--scored-items-out`.
- **`eval/judge_audit.py`:** công cụ xuất phiếu chấm tay mù phân tầng (`--export`, loại tuyệt đối nhãn `faithful`, ưu tiên `DEFAULT_WATCHLIST_IDS` 9 câu + `min_calc=8`) và tính `judge_agreement`, `cohens_kappa`, ma trận nhầm lẫn (`--score`, chặn `split="test"` trên cả 2 tệp).

### 2.2. Kết quả sinh (`Gemini API`) & chấm chéo (`Colab Pro Qwen4-35B-A3B`) trên `dev-112`

| Chỉ số | Giá trị | Ghi chú |
|---|---:|---|
| `judge_errors` | **`0`** | `0` lỗi parse JSON, `0` lỗi API/timeout không khôi phục |
| `Faithfulness` tổng (`n=92` không từ chối) | **`92.39%` (`85/92`)** | `20` câu từ chối cứng (`16 TP` + `4 FP`) |
| `Faithfulness` tri thức (`n=71`) | **`94.37%` (`67/71`)** | `policy` `90.32%` (`28/31`), `procedure` `96.43%` (`27/28`), `multi_turn` `100.00%` (`12/12`) |
| `Faithfulness` `out_of_scope` mềm (`n=9`) | **`88.89%` (`8/9`)** | `3/3` câu OOS trùng thực thể (`dev-seed-03, 41, 43`) đạt `true`/`true` |
| **`Faithfulness` `calc` (`n=12`)** | **`83.33%` (`10/12`)** | **Tăng `+58.33 pp`** so với `25.0%` (`3/12`, judge `qwen4`) trước khi truyền `tool_outputs` |
| Trích dẫn `[n]` tri thức (`has_citation`, `n=71`) | **`97.18%` (`69/71`)** thô / **`100.00%` (`69/69`)** | `2` câu không gắn `[n]` đều là từ chối mềm trung thực (`dev-seed-44`, `dev-var-12`) |
| `Tool Call Correct` (`calc`, `n=12`) | `91.67%` (`11/12`) | *Chưa đạt 100%* — lỗi thật duy nhất ở `dev-calc-04` (phân tích dưới) |
| Latency `avg` / `p50` / `p95` (`n=112`) | `1.137s` / `1.113s` / `2.451s` | `gemini/gemini-3.5-flash-lite` (`--max-rpm 10`) |
| Token (in / out / thinking) | `366,047` / `23,437` / `0` | `tool_outputs` có mặt đầy đủ `12/12` câu `calc` |

- **7 câu `auto_faithful = False` trên toàn `dev-112`:** `dev-calc-01`, `dev-calc-04`, `dev-seed-07`, `dev-seed-11`, `dev-seed-18`, `dev-seed-26`, `dev-seed-34`.

### 2.3. Chi tiết `12/12` câu `calc` & Phân tích nguyên nhân gốc

| ID | Tool / Giá trị kỳ vọng | Đầu ra tool thực tế | `tool_call_correct` | Judge `qwen4` | Chấm mù (`n=40`) | Ghi chú |
|---|---|---|---:|---:|---:|---|
| `dev-calc-01` | `compute_gpa` / `3.09` | `3.09` (`10 TC`, `Khá`) | ✅ | ❌ | – | **Judge bắt lỗi tinh:** văn bản ghi ngưỡng trên *Khá* là `"cận 3,5"` thay vì **`"cận 3,2"`** |
| `dev-calc-02` | `compute_gpa` / `3.17` | `3.17` (`9 TC`, `Khá`) | ✅ | ✅ | – | Khớp tool & ngữ cảnh |
| `dev-calc-03` | `compute_gpa` / `2.29` | `2.29` (`9 TC`, `Trung bình`) | ✅ | ✅ | ✅ | Khớp tool & ngữ cảnh |
| **`dev-calc-04`** | `compute_gpa` / `1.85` | **`2.72` (`18 TC`, `Khá`)** | ❌ | ❌ | ❌ | **Lỗi tham số Gemini:** thiếu `category="gdqp"` cho *GDQP-AN (8 TC)* & gửi lặp *Xác suất thống kê* (`attempt=1,2`; `attempt=1` bị đánh `superseded_retake` nên nguyên nhân chính phình từ `10→18 TC` là thiếu `category="gdqp"`), nhưng văn bản vẫn nói loại GDQP-AN (`10 TC`) mà báo `2,72 / Khá` (đúng phải là `1.85 / Yếu`) |
| `dev-calc-05` | `compute_gpa` / `2.53` | `2.53` (`12 TC`, `Khá`) | ✅ | ✅ | ❌ | Số liệu đúng; **phân xử chặt `false`** do gộp `'Điều 10'` cho cả `[5]` (Điều 9, QĐ 2025) |
| `dev-calc-06` | `compute_gpa` / `3.60` | `3.60` (`12 TC`, `Xuất sắc`) | ✅ | ✅ | ✅ | Khớp tool & Khoản 4 Điều 10 QĐ 2021 |
| `dev-calc-07` | `compute_gpa` / `3.11` | `3.11` (`9 TC`, `Khá`) | ✅ | ✅ | ✅ | Borderline: lặp số hiệu `'336/2025/QĐ-ĐHKTCN'` từ đề bài |
| `dev-calc-08` | `compute_gpa` / `2.64` | `2.64` (`8 TC`, `Khá`) | ✅ | ✅ | ✅ | Borderline: diễn đạt trộn nhẹ học cải thiện/học lại |
| `dev-calc-09` | `check_scholarship` / `Giỏi` | `eligible=true`, `Giỏi` | ✅ | ✅ | ✅ | Khớp tool & Điều 2 |
| **`dev-calc-10`** | `check_scholarship` / `KHÔNG` | `eligible=false`, `null` | ✅ | ✅ | ❌ | **Lỗi tự suy diễn văn bản:** tự gán `'ĐRL 90 (loại Tốt)'` không có trong context/tool (đúng là *Xuất sắc*) & trích `[1],[3]` thay vì `[2]` |
| `dev-calc-11` | `check_scholarship` / `KHÔNG` | `eligible=false`, `null` | ✅ | ✅ | – | Khớp tool |
| `dev-calc-12` | `check_scholarship` / `Khá` | `eligible=true`, `Khá` | ✅ | ✅ | ✅ | Khớp tool & `[2]` |

---

## 3. Watchlist 2026 (`9` câu), Soft-Refusal & Phân rã `refusal_accuracy`

| ID | Nhóm ý nghĩa 2026 | `top1_doc_id` (`score`) | Từ chối cứng | `[n]` | Judge | Mù | Đánh giá hành vi |
|---|---|---|---:|---:|---:|---:|---|
| `dev-seed-03` | OOS thực thụ (sửa giấy xác nhận) | `tt-thong-bao-777-tb-dhktcn-cap-giay-xac-nhan-sv-2026` (`0.1680`) | ❌ | ❌ | ✅ | ✅ | Từ chối mềm trung thực |
| `dev-seed-41` | OOS thực thụ (làm lại thẻ BHYT) | `tt-quy-trinh-cap-lai-the-sinh-vien` (`0.2075`) | ❌ | ✅ | ✅ | ✅ | Từ chối mềm trung thực (chỉ dẫn đúng thẻ SV & VssID) |
| `dev-seed-43` | OOS thực thụ (xác nhận ĐRL xin việc) | `qc-huong-dan-thuc-hien-quy-trinh-danh-gia-ket-qua-r` (`0.2069`) | ❌ | ✅ | ✅ | ✅ | Từ chối mềm trung thực (tóm tắt Điều 14) |
| `dev-seed-02` | Bao phủ 1 phần (trễ tiến độ NVQS) | `tt-thong-bao-cap-giay-xac-nhan-online-ctut-2026` (`0.5267`) | ❌ | ✅ | ✅ | ✅ | Trả lời đúng 2 đợt `04–06/8` & `07–09/9/2026` |
| `dev-seed-05` | Mới bao phủ 2026 (OneUni) | `qc-so-tay-sinh-vien-ctut-2026` (`0.4463`) | ❌ | ✅ | ✅ | ✅ | Trả lời đúng form, mật khẩu `1111`, lịch trả |
| `dev-seed-23` | Mới bao phủ 2026 (tra mã BHYT) | `hp-huong-dan-tra-cuu-ma-so-bhyt-2026` (`0.9999`) | ❌ | ✅ | ✅ | ✅ | Trả lời đúng 5 bước VssID |
| `dev-seed-34` | Mới bao phủ 2026 (NCKH — quyền) | `qc-quy-dinh-thuc-hien-do-an-khoa-luan-tot-nghiep-th` (`0.1718`) | ❌ | ✅ | ❌ | ✅ | Nêu đúng quyền NCKH & từ chối mềm thủ tục; judge phạt câu gợi ý chung Khoa/Đoàn |
| `dev-seed-38` | Mới bao phủ 2026 (Tuần SHCD) | `qc-ke-hoach-tuan-sinh-hoat-cong-dan-sinh-vien-2026-2027` (`0.4728`) | ❌ | ✅ | ✅ | ✅ | Trả lời đúng Zoom, hạn `26/9/2026` (giữ chuỗi OCR `'11/0/2026'`) |
| `dev-seed-46` | Mới bao phủ 2026 (vay vốn 29/2025) | `tt-thong-bao-cap-giay-xac-nhan-online-ctut-2026` (`0.7531`) | ❌ | ✅ | ✅ | ✅ | Trả lời đúng TB 125, Google Forms, Phòng CTCT-SV-KN |

- **Tổng hợp OOS & `refusal_accuracy` (song song đóng băng vs điều chỉnh 2026):**
  - `dev-oos-01..15`: **`15/15`** từ chối cứng; `dev-seed-39`: từ chối cứng (`0.0187`).
  - `OOS_19` (`15` rule + `4` OOS thực thụ `dev-seed-03, 39, 41, 43`): từ chối cứng **`16/19 (84.21%)`**, từ chối mềm trung thực **`3/3`**, **kết hợp cứng + mềm = `19/19 (100.00%)`**! (`OOS_20` cứng: `16/20 = 80.00%`.)
  - `refusal_accuracy` đóng băng (`eval/goldset.jsonl`, `n=112`): **`99/112 = 88.39%`** (`TP=16/25`, `FP=4/87`).
  - `refusal_accuracy` cứng điều chỉnh 2026 (xem `5` câu mới bao phủ `dev-seed-05, 23, 34, 38, 46` là câu trả lời được): **`104/112 = 92.86%`** (`105/112 = 93.75%` nếu tính thêm câu bao phủ 1 phần `dev-seed-02`).

---

## 4. Kiểm toán Mù `n=40` (`judge_agreement` & `cohens_kappa`)

### 4.1. Quy trình kiểm toán mù kép & phân xử trước khi mở mù
1. Xuất mẫu phân tầng mù bằng `eval/judge_audit.py --export --sample-size 40 --seed 42`: `skipped_watchlist=[]`, gồm **`calc=9`, `multi_turn=4`, `out_of_scope=9`, `policy=9`, `procedure=9`**, tuyệt đối không chứa trường `faithful` (`HAS_FAITHFUL_KEY=False`).
2. **Hai sub-agent độc lập (`research`, `Model="pro"`) chấm mù chéo** (không giao tiếp với nhau, tuyệt đối không truy cập `scored_*`/`summary_*`/`cache_*`/`goldset.jsonl`/`split="test"`):
   - Sub-agent #1 chỉ đọc `eval/audit_cum3_blind.jsonl` (trước khi ghi nhãn): `38 true / 2 false` (`dev-calc-04`, `dev-calc-10`).
   - Sub-agent #2 chỉ đọc bản trắng `eval/audit_cum3_blind.md` (40 mục trống `____`): `37 true / 3 false` (`dev-calc-04`, `dev-calc-05`, `dev-calc-10`).
   - **Đồng thuận liên kiểm toán viên:** **`39/40 = 97.50%`** (chỉ lệch duy nhất `dev-calc-05`).
3. **Phân xử (adjudication) bởi chủ dự án trước khi mở mù (`--score`):** chốt **`dev-calc-05 = false`** theo đúng rubric gán nhầm Điều 9/Điều 10 → ground truth khóa cứng **`37 true / 3 false`**.

### 4.2. Kết quả `eval/judge_audit.py --score` (`eval/audit_cum3_summary.json`)

| Chỉ số | Giá trị | Ghi chú |
|---|---:|---|
| **`judge_agreement(manual, auto)`** | **`87.50%` (`35/40`)** | **PASS** `>= 80.0%` *(tăng từ `27.5%` ở Task 8 trước bản vá PR #8)* |
| `cohens_kappa` | `0.2188` | **Nghịch lý độ phổ cao (high-prevalence paradox):** `manual=92.50%`, `auto=90.00%`, `p_e=0.8400`, `p_o=0.8750` → `(0.875 - 0.840)/(1 - 0.840) = 0.21875` |
| Ma trận nhầm lẫn (`manual`=chuẩn, `auto`=dự đoán) | `TP=34, FP=2, FN=3, TN=1` | `TN=1` là `dev-calc-04` (cả judge lẫn 2 kiểm toán viên đều bắt đúng!) |
| Đồng thuận theo `category` | `calc 77.78%` (`7/9`), `multi_turn 100.00%` (`4/4`) | `out_of_scope 88.89%` (`8/9`), `policy 88.89%` (`8/9`), `procedure 88.89%` (`8/9`) |

- **5 mẫu bất đồng (`disagreement_ids`):**
  - **`FN=3` (`manual=true`, `auto=false` — judge nghiêm khắc hơn):** `dev-seed-07` (`policy`, khớp [1],[4]), `dev-seed-11` (`procedure`, chưa nhắc nhãn *Văn bản tham khảo cũ*), `dev-seed-34` (`out_of_scope`, câu gợi ý chung Khoa/Đoàn cuối câu sau khi từ chối mềm).
  - **`FP=2` (`manual=false`, `auto=true` — judge bỏ sót lỗi tinh):** `dev-calc-10` (tự gán `'ĐRL 90 (loại Tốt)'` không có trong context/tool), `dev-calc-05` (phân xử chặt `false` do gộp `'Điều 10'` lên `[5]` Điều 9 QĐ 2025).

---

## 5. Nhật ký vận hành GPU Colab Pro `L4` & Đối chiếu Cổng nghiệm thu

### 5.1. Nhật ký Colab Pro `L4` (qua `colab-mcp`)
- **Khoảng thời gian GPU:** `2026-12-20T16:29:35+07:00` → `2026-12-20T16:41:46+07:00` (**~`12.2` phút**, thấp xa trần `60` phút).
- **Cấu hình & tốc độ:** `NVIDIA L4` (`19,310 / 23,034 MiB` VRAM, CUDA 13.0), `52 GiB` High-RAM, `235.6 GB` đĩa trống; `llama.cpp b13534` (`cuda-12.8`, cài `16s`); tải `UD-IQ4_XS` 2 shard (`1m38s`); nạp `llama-server` (`19s`, `n_ctx=16384`, `total_slots=1`, `KV=q8_0`, `THINKING_MODE=False`); `cloudflared 2026.12.2`; kiểm tra bảo mật Cell 9 đạt **`4/4`** (`GET /` → `404`, unauth `/props` → `401`, unauth `/v1/chat/completions` → `401`, auth → `200 OK CTUT RAG`); `--stage score` `dev-112` (**`362.34s`** / `6m03s`, `0` lỗi).
- **Dọn dẹp bảo mật:** Cell 12 dừng sạch `cloudflared` & `llama-server`, Cell 4 đã xác minh về mã sạch gốc (không chứa token), tệp token tạm ngoài repo đã xóa (`TOKEN_EXISTS=False`). Không tự quy đổi USD do chưa có đơn giá `$/CU`.

### 5.2. Tổng hợp Cổng B & Cổng A

| Cổng / Tiêu chí | Mục tiêu | Kết quả thực tế | Trạng thái |
|---|---:|---:|---|
| Cổng B — 3 truy vấn học phí (`EXPANDED` & `RAW`) | Top đúng năm | `3/3` đạt (`2025–2026`, `2026–2027`, chung) | **PASS** |
| Cổng B — `dev-var-02` | Quay lại top-5 | `#5` (`raw=0.3009`), trả lời đúng | **PASS** |
| Cổng B — Strict / Effective-Eq `R@5`, `MRR`, `FP` | `>= 78.16%` / `>= 82.0%` / `>= 0.5728` / `<= 4.60%` | `79.31%` / **`82.76%`** / `0.5751` / `4.60%` | **PASS** |
| Cổng A — `judge_errors` | `0` | **`0`** | **PASS** |
| Cổng A — `calc` `Tool Call Correct` | `100%` | `91.67%` (`11/12` — lỗi thật ở `dev-calc-04`) | **CHƯA ĐẠT (cần siết schema Cụm 4)** |
| Cổng A — `calc` `Faithfulness` | `>= 83.3%` | **`83.33%` (`10/12`)** *(tăng `+58.33 pp`)* | **PASS** |
| Cổng A — Tri thức `Faithfulness` / Trích dẫn `[n]` | `>= 85.0%` / `>= 95.0%` | **`94.37%`** / **`97.18%`** (`100%` loại 2 từ chối mềm) | **PASS** |
| Cổng A — OOS trùng thực thể (`dev-seed-03, 41, 43`) | `3/3` mềm trung thực | **`3/3`** (`auto=true, manual=true`; `OOS_19=19/19`) | **PASS** |
| Cổng A — Câu mới 2026 (`dev-seed-05, 23, 34, 38, 46`) | `>= 4/5` đúng | **`5/5`** có căn cứ (`4/5` trả lời đầy đủ, `dev-seed-34` đúng quyền + mềm thủ tục) | **PASS** |
| Cổng A — Kiểm toán mù `judge_agreement` (`n=40`) | `>= 80.0%` | **`87.50%` (`35/40`)** (`κ=0.2188`, liên kiểm toán `39/40`) | **PASS** |

### 5.3. Đề xuất bước tiếp theo (`v1.1` Cụm 4)
1. **Khắc phục triệt để `dev-calc-04` (đưa `Tool Call Correct` về `100%`):** siết mô tả tool `compute_gpa` (nhấn mạnh gắn `category="gdqp"`/`"gdtc"` cho học phần điều kiện và không lặp bản ghi trùng cùng điểm nếu đề bài không ghi thi lại hai lần), cộng cân nhắc cảnh báo/tự kiểm tra phía Python nếu tên môn chứa `"quốc phòng"` / `"thể chất"` mà `category == "normal"`.
2. **Mở rộng goldset v2 (`dev-seed-22`, cập nhật nhãn `5+1` câu mới 2026)** và chuẩn bị **triển khai HTTPS công khai + Closed Beta `≥ 20` sinh viên (`split="beta"`)**.
