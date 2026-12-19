# CTUT RAG Chatbot (`v1.0.0`)

Chatbot RAG tiếng Việt hỏi đáp quy chế công khai **và hỗ trợ tính điểm** (GPA / học bổng tất định) cho sinh viên Trường Đại học Kỹ thuật – Công nghệ Cần Thơ (CTUT), kèm đối sánh thực nghiệm giữa Gemini API và Ollama CPU local.

> [!NOTE]
> **Trạng thái phát hành `v1.0.0`:** Đã hoàn tất toàn bộ pipeline RAG, công cụ tính toán tất định (Tasks 11–12), guardrails/quyền riêng tư (Task 13), web Next.js + SSE (Task 14), đối sánh Gemini vs Ollama (Task 15), Docker Compose cục bộ + GitHub Actions CI + `/health` `/stats` (Task 16), và đánh giá một lần trên tập niêm phong **`split="test"` (`n=48`)** (Task 17).
> **URL công khai & Closed Beta `≥ 20` sinh viên:** Hoãn sang **`v1.1`** theo quyết định chủ dự án để làm mới corpus (`thu_tuc_hoc_vu` 2020, `ctdt` 2020–2024) và bổ sung cảnh báo độ tươi văn bản trước khi mở công khai.

## Ảnh chụp giao diện sản phẩm

| Giao diện Chat (Desktop) | Công cụ tính GPA / Học bổng |
|---|---|
| ![Giao diện chat desktop](docs/screenshots/chat-desktop.png) | ![Biểu mẫu tính điểm desktop](docs/screenshots/calc-desktop.png) |

| Chế độ tối (Dark mode) | Giao diện Mobile (`390×844`) |
|---|---|
| ![Giao diện chat dark mode](docs/screenshots/chat-dark.png) | ![Giao diện chat mobile](docs/screenshots/chat-mobile.png) |

## Tài liệu dự án & Báo cáo
- Yêu cầu sản phẩm: [docs/prd.md](docs/prd.md)
- Thiết kế kỹ thuật & KPI Tuần 12: [docs/superpowers/specs/2026-12-01-rag-ctut-design.md](docs/superpowers/specs/2026-12-01-rag-ctut-design.md)
- Kế hoạch triển khai 17 Task (TDD): [docs/superpowers/plans/2026-12-01-rag-ctut-implementation.md](docs/superpowers/plans/2026-12-01-rag-ctut-implementation.md)
- Roadmap Scrum 12 tuần: [docs/roadmap-scrum-12-weeks.md](docs/roadmap-scrum-12-weeks.md)
- Báo cáo thí nghiệm tổng hợp (Task 3 → Task 17): [docs/report.md](docs/report.md)
- Báo cáo đánh giá cuối trên `split="test"` (`n=48`): [eval/reports/final.md](eval/reports/final.md)
- Báo cáo đối sánh API vs Local (`dev-60`): [eval/reports/api_vs_local.md](eval/reports/api_vs_local.md)
- Kịch bản video demo 3–5 phút: [docs/demo-script.md](docs/demo-script.md)

## Kiến trúc hệ thống
```mermaid
flowchart LR
    U["Sinh viên (Browser / Mobile)"] --> W["web/ — Next.js 15 Standalone (:3000)"]
    W -->|"POST /chat, /chat/stream (SSE)"| A["api/ — FastAPI --workers 1 (:8000)"]
    W -->|"POST /tools/gpa, /tools/scholarship (0 LLM)"| T["tools/ — Python Decimal (rules/grading.yaml)"]
    W -->|"POST /feedback (opt-in consent)"| A
    A --> G["Guardrails + Rewrite + Mở rộng viết tắt"]
    G --> R["Hybrid Retrieval (e5-small + BM25 RRF + mmarco-mMiniLMv2 k=15)"]
    R <--> Q["Qdrant (:6333 hoặc local path)"]
    G --> L["LLMClient: Gemini (gemini-3.5-flash-lite) / Ollama (đối sánh)"]
    L -.->|"Function calling"| T
    A --> O["/health (index_chunks) & /stats (X-Admin-Token)"]
```

## Cấu trúc thư mục chính
```text
.
├─ pyproject.toml         # Python >=3.12,<3.13, torch CPU-only, ruff, pytest
├─ uv.lock                # Lockfile CPU-only (0 gói nvidia-/triton/cuda-)
├─ .env.example           # Mẫu biến môi trường (không commit .env)
├─ Dockerfile             # Backend FastAPI (python:3.12-slim, appuser, --workers 1)
├─ docker-compose.yml     # 3 services: qdrant, api, web (bind 127.0.0.1)
├─ .github/workflows/ci.yml
├─ data/                  # manifest.csv (102 tài liệu, 76 hiệu lực) & data/README.md
├─ rules/                 # abbreviations.yaml, grading.yaml (truy nguồn data/raw/)
├─ src/ctut_rag/          # ingest, retrieval, generation, tools, llm, api
├─ eval/                  # goldset.jsonl (160 câu), runner 3 giai đoạn, compare.py, reports/
├─ scripts/               # crawl_ctut.py, parse_corpus.py, build_index.py, validate_manifest.py, ci_eval_smoke.py
├─ tests/                 # Toàn bộ unit/integration test offline
└─ web/                   # Frontend Next.js 15 (TypeScript) + Playwright E2E + Dockerfile
```

## Cài đặt cục bộ & Chạy kiểm thử (Offline)
- **Yêu cầu:** Python `3.12` (CPU-only, `16 GB` RAM, không cần GPU) + `uv`, Node.js `24` (cho `web/`), Docker Desktop (tùy chọn chạy container).
```powershell
python -m pip install uv
python -m uv sync
```
Chạy toàn bộ kiểm tra mã nguồn và test backend (100% offline, không gọi mạng):
```powershell
$env:PYTHONUTF8="1"
python -m uv run --no-sync ruff check .
python -m uv run --no-sync pytest -q
# Kiểm tra kho tài liệu gốc (cần có data/raw/ cục bộ):
python -m uv run --no-sync python scripts/validate_manifest.py
```
Kiểm thử frontend trong `web/`:
```powershell
cd web
npm ci
node --test tests/*.test.ts
npm run build
npm run typecheck
```

## Chạy bằng Docker Compose & Quan sát (`/health`, `/stats`)
1. Chuẩn bị chỉ mục `data/index/` (`chunks.jsonl`, `index_meta.json`, `embed_cache/`, `bm25_tokens.json`) và tạo `.env` từ `.env.example` (điền `GEMINI_API_KEY`, `ADMIN_TOKEN`; **đặt `GEMINI_MODEL=gemini-3.5-flash-lite`** để tránh ghi đè sang alias `-latest`; **không commit `.env`**).
2. Khởi chạy toàn bộ 3 container (`qdrant`, `api`, `web`):
   ```powershell
   docker compose up --build -d
   ```
   - `api` tự gọi `restore_index()` khi khởi động để nạp lại Qdrant rỗng từ `data/index/chunks.jsonl` + `embed_cache` (`index_chunks: 7191`).
   - Lưu ý cold start lần đầu: 2 model `e5-small` và `mmarco-mMiniLMv2` được lazy-load và tải vào volume `hf_cache` ở lượt `/chat` đầu tiên.
   - Kiểm tra trạng thái: `curl http://localhost:8000/health` → `{"status":"ok","index_chunks":7191}`.
   - Xem bộ đếm tổng hợp (không chứa câu hỏi hay PII, yêu cầu `X-Admin-Token`):
     ```bash
     curl -H "X-Admin-Token: <ADMIN_TOKEN>" http://localhost:8000/stats
     ```
   - Dừng stack sau khi dùng: `docker compose down` (giữ nguyên volume `hf_cache`).
3. **Triển khai VPS / Host công khai (`v1.1`):** Cần tối thiểu **`4–8 GB` RAM CPU** (thực đo API Task 9: `~2.74 GB` peak RSS + Qdrant + Next.js + OS), đứng sau reverse proxy HTTPS (`TRUST_PROXY=true` khi proxy ghi đè `X-Forwarded-For`, truyền `NEXT_PUBLIC_API_URL=https://api.example.com` lúc build `web`).

## Tái tạo corpus & Cách cập nhật tài liệu
Repo chỉ lưu `data/manifest.csv` (`102` tài liệu công khai, `76` đang hiệu lực) và [data/README.md](data/README.md) (không commit `data/raw/`, `data/processed/`, `data/index/`).

Để **tái tạo** hoặc **thêm/cập nhật tài liệu mới**:
1. Tải/thêm file PDF, DOCX, DOC hoặc HTML vào đúng đường dẫn trong `data/raw/...` (hoặc chạy `python -m uv run --group crawl python scripts/crawl_ctut.py` để thu thập tự động).
2. Cập nhật `data/manifest.csv` (`doc_id`, `title`, `doc_type`, `source_url`, `issued_date`, `effective`, `path`, `cohort_from`, `cohort_to`); đánh dấu `effective=false` cho văn bản đã hết hiệu lực.
3. Kiểm tra manifest, trích xuất (kèm OCR `tesserocr` CPU nếu PDF scan) và dựng lại chỉ mục **`max_tokens=300`**:
   ```powershell
   $env:PYTHONUTF8="1"
   python -m uv run --no-sync python scripts/validate_manifest.py
   python -m uv run --no-sync python scripts/parse_corpus.py --workers 6 --dpi 200
   python -m uv run --no-sync python scripts/build_index.py --max-tokens 300 --overlap-tokens 40
   ```
4. Đối chiếu lại `rules/grading.yaml` và `rules/abbreviations.yaml` nếu có quy chế mới thay thế (mọi quy tắc phải truy vết `source_doc_id` về `data/raw/`).

## Kết quả đánh giá `v1.0.0`

### 1. Tiến hóa từ Baseline (`dev`) → Tập niêm phong `split="test"` (`n=48`)
Toàn bộ đánh giá `split="test"` chỉ chạy **một lần duy nhất** trên cấu hình đóng băng (`git_sha: e98e2ce`, `max_tokens=300`, Hybrid + `mmarco-mMiniLMv2` `k=15` + viết tắt + rewrite, `min_score=0.05`, `--enable-tools`, `gemini/gemini-3.5-flash-lite`, judge `ollama/qwen2.5:7b-instruct`). Chi tiết: [eval/reports/final.md](eval/reports/final.md).

| Chỉ số | Baseline `dev` (T8, `n=112`) | Final `dev` (T10/T15)* | **Sealed `test` (T17, `n=48`)** | Mục tiêu KPI | Trạng thái |
|---|---:|---:|---:|---|---|
| Gold set | `160` (`23.1%` OOS) | `160` (`23.1%` OOS) | **`160`** (`112 dev` + `48 test`) | `≥ 150`, `≥ 20%` OOS | **Đạt** |
| **Recall@5** (`eligible`) | `47.13%` (`n=87`) | `72.41%` (`n=87`) | **`63.89%`** (`23/36`) | `≥ 75%` | Chưa đạt (`-11.11 pp`) |
| **MRR** (`eligible`) | `0.3580` | `0.5519` | **`0.5486`** (`n=36`) | *(theo dõi)* | Ổn định (`-0.0033`) |
| Recall@5 có dấu (`pol`+`proc`) | `70.5%` | `72.7%` (T10) | **`65.00%`** (`13/20`) | `≥ 80%` | Chưa đạt *(proc `100%`, pol `50%`)* |
| Recall@5 không dấu (`variant`) | `0.0%` (`n=19`) | `52.6%` (`n=19`) | **`25.00%`** (`1/4`) | `≥ 65%` | Chưa đạt *(`3/3` trượt theo `policy` gốc)* |
| **Faithfulness** *(kèm `calc` & `OOS`)* | `27.68%` *(cũ)* | `56.25%` (`27/48`) | **`68.29%`** (`28/41`, `0` err) | `≥ 85%` | Chưa đạt *(`calc` `1/6`, `OOS` `3/5`)* |
| Faithfulness *(tri thức thuần)* | – | `71.88%` (`23/32`) | **`80.00%`** (`24/30`) | *(bổ sung)* | `policy 82.4%`, `proc 85.7%` |
| **Refusal Accuracy** *(hard gate)* | `77.68%` (`TP=0/25`) | `86.67%` (`dev-60`) | **`89.58%`** (`43/48`) | `≥ 85%` | **Đạt** |
| Hard OOS `TP` / Hard `FP` | `0.0%` / `0.0%` | `66.7%` / `8.3%` | **`58.33%`** (`7/12`) / **`0.00%`** (`0/36`) | `TP ≥ 80%` / `FP ≤ 10%` | `TP` cứng chưa đạt *(kết hợp **`100%`**)* / **`FP` Đạt** |
| **Tool Call Correct** (`calc`) | `0.00%` | `100.00%` (`12/12`) | **`100.00%`** (`6/6` ngữ nghĩa) | `100%` | **Đạt** |
| **Latency `avg` / `p95`** | `1.122s` / `1.907s` | `3.802s` / `11.267s` | **`1.166s` / `2.118s`** (`p50=1.235s`) | `< 6.0s` / `< 10.0s` | **Đạt** |
| Tuân thủ trích dẫn `[n]` *(tri thức)* | – | `100.0%` (`32/32`) | **`96.67%`** (`29/30`) | *(tham khảo)* | Chỉ `test-var-01` thiếu `[n]` |
| URL công khai & Beta `≥ 20` SV | – | – | `0` câu `beta` | `≥ 20` SV, `≥ 4/5` | **Hoãn sang `v1.1`** |

*\*Số `dev` cột `Final dev` lấy từ lượt retrieve toàn tập `dev-112` (Task 15) / phân nhóm (Task 10) và lượt sinh/chấm `dev-60` (Task 15).*

### 2. Đối sánh Gemini API vs Ollama CPU (`split="dev"`, `n=60`, `seed=42`)
Chi tiết tại [eval/reports/api_vs_local.md](eval/reports/api_vs_local.md) (chấm chéo hai chiều trên cùng `contexts`, `Recall@5 = 70.83%` / `MRR = 0.5587`):

| Chỉ số | `gemini/gemini-3.5-flash-lite` | `ollama/qwen2.5:7b-instruct` (CPU `Q4_K_M`) |
|---|---:|---:|
| Faithfulness *(tri thức thuần, `n=32`)* | **`71.88%`** (`23/32`) | `68.75%` (`22/32`) |
| Trích dẫn `[n]` *(tri thức thuần, `n=32`)* | **`100.0%`** (`32/32`) | `53.1%` (`17/32`) |
| Từ chối OOS tổng hợp *(cứng + mềm, `n=12`)* | **`100.0%`** (`12/12`) | `91.7%` (`11/12`) |
| `tool_call_correct` *(tự động / ngữ nghĩa, `n=12`)* | **`100.0%` / `100.0%`** | `75.0%` / `50.0%` (`6/12`) |
| Latency `p50` / `p95` *(không so trực tiếp)* | `1.772s` / `11.267s` | `114.727s` / `171.009s` (`~5.0–5.2 GiB` RAM) |

## Quyết định thiết kế & Đánh đổi chính
1. **Pipeline mỏng tự viết thay vì LlamaIndex/LangChain:** dễ đo lường từng khâu, kiểm soát chặt trích dẫn 1–1 (`[n]` ↔ `sources[n-1]`), dễ thay đổi LLM backend và bảo vệ quyền riêng tư.
2. **CPU-first thay vì model nặng:** chọn `e5-small` + `BM25` + `mmarco-mMiniLMv2` (`k=15`, `~2.74 GB` peak RSS, `1.83s/câu`) thay cho `bge-m3` (`~92 phút`/index) và `bge-reranker-v2-m3` (`4.64 GB` RSS, `22.3s/câu`).
3. **Hai luồng tính điểm tách biệt:** hỏi đáp quy chế công khai đi qua Gemini API; biểu mẫu tính điểm `/tools/gpa` và `/tools/scholarship` chạy hoàn toàn bằng Python `Decimal` (`0` LLM, `< 10 ms`, không lưu dữ liệu).
4. **Dừng trên `split="test"` trung thực (không chỉnh sửa hậu kiểm):** chênh lệch `Recall@5` `-8.52 pp` (`dev 72.41%` → `test 63.89%`) và artifact judge trên `calc` được ghi nhận minh bạch làm đầu vào ưu tiên cho `v1.1`.

## Quyền riêng tư & Giới hạn đã biết (`v1.0.0`)
- **Chỉ tài liệu công khai:** Không tích hợp cổng thông tin sinh viên hay tra cứu điểm cá nhân.
- **Hai luồng dữ liệu minh bạch:** Số liệu nhập trên biểu mẫu `/tools/*` không rời máy chủ dự án và không lưu DB/log (lỗi `422` tước sạch `input`/`ctx`). Số liệu gõ trong khung chat đi qua function calling tới Gemini API — giao diện hiển thị rõ thông báo tách biệt và mặc định tắt lưu log/phản hồi (`consent: false`).
- **Giới hạn kỹ thuật:**
  - `SessionStore`, `RateLimiter` và `StatsCollector` lưu **trong bộ nhớ RAM** (mất khi khởi động lại container).
  - Backend chạy **một worker duy nhất (`uvicorn --workers 1`)**.
  - Công cụ tính điểm chỉ áp dụng cho các khóa/hệ đã đối chiếu trong `rules/grading.yaml` (đại học chính quy theo QĐ 400/2021, QĐ 336/2025, QĐ 447/2025, QĐ 342/2025).
  - **Độ tươi & nhiễu xếp hạng dữ liệu:** trong `76` tài liệu **đang hiệu lực (`effective=true`)** của snapshot `v1.0.0`, có `7/14` tài liệu `thu_tuc_hoc_vu` từ 2020 và `13/23` `ctdt` từ 2020–2024; văn bản tổng hợp (`qc-so-tay-sinh-vien-ctut-2023`) và báo cáo tự đánh giá `ctdt-bao-cao-tu-danh-gia-*` còn cạnh tranh top-5 với quy chế chuẩn (sẽ giải quyết ở **`v1.1`**).
