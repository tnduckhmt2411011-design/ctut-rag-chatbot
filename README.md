# CTUT RAG Chatbot

Chatbot RAG tiếng Việt hỏi đáp tài liệu công khai cho sinh viên Trường Đại học Kỹ thuật – Công nghệ Cần Thơ (CTUT), kèm công cụ tính GPA/học bổng tất định trong phiên chat và nghiên cứu đối sánh giữa Gemini API với Ollama local.

> [!NOTE]
> Dự án đang được triển khai theo mô hình Solo Scrum / Agile (6 Sprints × 2 tuần). Đã hoàn thành **Tasks 1–15** và phần đóng gói Docker, CI GitHub Actions, `/health` (`index_chunks`), `/stats` (`X-Admin-Token`), khôi phục chỉ mục khởi động của **Task 16 (`PBI-16`)**; triển khai host HTTPS & thử nghiệm Beta `≥ 20` sinh viên đang chờ chọn host thực tế.

## Tài liệu quy hoạch & thiết kế
- Yêu cầu sản phẩm: [docs/prd.md](docs/prd.md)
- Thiết kế kỹ thuật: [docs/superpowers/specs/2026-12-01-rag-ctut-design.md](docs/superpowers/specs/2026-12-01-rag-ctut-design.md)
- Kế hoạch triển khai 17 Task (TDD): [docs/superpowers/plans/2026-12-01-rag-ctut-implementation.md](docs/superpowers/plans/2026-12-01-rag-ctut-implementation.md)
- Roadmap Scrum 12 tuần: [docs/roadmap-scrum-12-weeks.md](docs/roadmap-scrum-12-weeks.md)
- Báo cáo thí nghiệm tổng hợp: [docs/report.md](docs/report.md) và đối sánh API vs Local [eval/reports/api_vs_local.md](eval/reports/api_vs_local.md)

## Kiến trúc hệ thống
```text
web/ (Next.js 15 standalone, port 3000)
  ├── /chat, /chat/stream (SSE) ─► api/ (FastAPI, --workers 1, port 8000)
  │                                  ├── Guardrails + Rewrite + Hybrid (e5-small + BM25 RRF + mmarco-mMiniLMv2 k=15)
  │                                  ├── Qdrant (local path hoặc http://qdrant:6333)
  │                                  ├── Gemini API (gemini-3.5-flash-lite) / Ollama (đối sánh local)
  │                                  └── /health, /stats (X-Admin-Token), /feedback
  └── /tools/gpa, /tools/scholarship ─► Tính toán tất định Decimal theo rules/grading.yaml (0 LLM)
```

## Cấu trúc thư mục chính
```text
.
├─ pyproject.toml         # Python >=3.12,<3.13, torch CPU-only, ruff, pytest
├─ uv.lock                # Lockfile CPU-only (0 gói nvidia-/triton/cuda-)
├─ .env.example           # Mẫu biến môi trường (không commit .env)
├─ Dockerfile             # Backend FastAPI (python:3.12-slim, --workers 1)
├─ docker-compose.yml     # 3 services: qdrant, api, web
├─ .github/workflows/ci.yml
├─ data/                  # manifest.csv (102 tài liệu, 76 hiệu lực) & hướng dẫn tái tạo corpus
├─ rules/                 # abbreviations.yaml, grading.yaml (truy nguồn data/raw/)
├─ src/ctut_rag/          # ingest, retrieval, generation, tools, llm, api
├─ eval/                  # goldset.jsonl, runner 3 giai đoạn, compare.py, reports/
├─ scripts/               # validate_manifest.py, build_index.py, ci_eval_smoke.py, ...
├─ tests/                 # Toàn bộ unit/integration test offline
└─ web/                   # Frontend Next.js 15 (TypeScript) + Playwright E2E + Dockerfile
```

## Yêu cầu môi trường & Cài đặt cục bộ
- **Python 3.12** (`3.12.7`, Windows/Linux, `16 GB` RAM CPU-only; không cần GPU rời) + **`uv`**
- **Node.js 24** (`v24.19`) cho `web/`

Cài đặt phụ thuộc phát triển:
```powershell
python -m pip install uv
python -m uv sync
```

## Chạy kiểm thử và kiểm tra mã nguồn (Offline)
Toàn bộ unit/integration test chạy **100% offline**, không gọi mạng và không tải model lớn:
```powershell
$env:PYTHONUTF8="1"
python -m uv run --no-sync ruff check .
python -m uv run --no-sync pytest -q
# Kiểm tra kho tài liệu gốc (cần có thư mục data/raw/ cục bộ; bỏ qua trên clone mới chưa tải dữ liệu):
python -m uv run --no-sync python scripts/validate_manifest.py
```
Kiểm thử frontend trong `web/`:
```powershell
cd web
npm ci
npm run typecheck
node --test tests/*.test.ts
npm run build
```

## Triển khai Docker Compose & Quan sát (`/health`, `/stats`)
1. Chuẩn bị chỉ mục cục bộ trong `data/index/` (`chunks.jsonl`, `index_meta.json`, `embed_cache/`, `bm25_tokens.json`) và tạo `.env` từ `.env.example` (điền `GEMINI_API_KEY`, `ADMIN_TOKEN` đủ mạnh; **không commit `.env`**).
2. Khởi chạy toàn bộ ngăn xếp (`qdrant`, `api`, `web`):
   ```bash
   NEXT_PUBLIC_API_URL=https://api.example.com docker compose up --build -d
   ```
   - Khi khởi động, `api` tự gọi `restore_index()` để khôi phục các vector từ `data/index/chunks.jsonl` + `embed_cache` vào Qdrant nếu collection còn trống.
   - Kiểm tra trạng thái sẵn sàng: `curl http://localhost:8000/health` → `{"status":"ok","index_chunks":7191}`.
   - Xem thống kê tổng hợp (chỉ bộ đếm và độ trễ p50/p95, **không chứa nội dung câu hỏi hay PII**):
     ```bash
     curl -H "X-Admin-Token: <ADMIN_TOKEN>" http://localhost:8000/stats
     ```
3. **Các biến môi trường quan trọng khi deploy:** `GEMINI_API_KEY`, `ADMIN_TOKEN`, `CORS_ORIGINS`, `TRUST_PROXY` (chỉ bật `true` khi chạy sau reverse proxy HTTPS đã lọc/ghi đè `X-Forwarded-For`), `NEXT_PUBLIC_API_URL` (truyền lúc build `web`).

## Định cỡ Host & Dự toán Quota Gemini cho Beta
- **Nhu cầu RAM thực đo (Task 9):** Thay vì `BAAI/bge-m3` + `bge-reranker-v2-m3` (`~4.64 GB` RSS riêng Python, `22.3s/câu` CPU), cấu hình chốt dùng `intfloat/multilingual-e5-small` + `BM25` + `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (`k=15`) tiêu thụ **`~2.74 GB` peak RSS** trên tiến trình API (`~1.83s/câu` CPU). Cộng thêm container Qdrant (`qdrant:v1.20.2`), Next.js standalone và hệ điều hành, khuyến nghị **VPS/cloud host `4–8 GB` RAM CPU** (tối thiểu `4 GB` RAM + swap, tối ưu `8 GB` RAM) đứng sau reverse proxy bật HTTPS.
- **Dự toán Gemini Free Tier cho Beta (`≥ 20` sinh viên trong `3–5` ngày):** Với `20–30` sinh viên hỏi trung bình `5–10` câu/ngày (`~100–300` câu/ngày, cộng `1–2` lượt gọi phụ cho query rewrite đa lượt hoặc function calling `calc`, tổng ước `~150–450` RPD), kết hợp `RateLimiter` `20 req/phút/IP`, cần theo dõi tỷ lệ lỗi `llm_errors_total` trên `/stats` và sẵn sàng chuyển sang gói trả phí theo token nếu vượt trần RPD/RPM của Free Tier.

## Nguyên tắc Quyền riêng tư & Giới hạn đã biết (v1)
- **Tài liệu công khai:** Chỉ dùng tài liệu công khai chính thức của CTUT (`data/manifest.csv`, [data/README.md](data/README.md)).
- **Quyền riêng tư:** Dữ liệu điểm hoặc tín chỉ nhập ở biểu mẫu tính toán (`/tools/gpa`, `/tools/scholarship`) chạy **100% tất định bằng Python** trên máy chủ dự án (`0` LLM, không lưu DB/log, lỗi `422` tước sạch payload `input`). Số liệu gõ trong khung chat đi qua Gemini API (function calling) — UI ghi rõ thông báo tách biệt giữa 2 luồng và mặc định tắt lưu log/phản hồi (`consent: false`).
- **Giới hạn đã biết của v1:**
  - `SessionStore`, `RateLimiter` và `StatsCollector` lưu **trong bộ nhớ RAM** (mất lịch sử phiên/bộ đếm khi khởi động lại container).
  - Backend chạy **một worker duy nhất (`uvicorn --workers 1`)** để đồng bộ trạng thái phiên và bộ đếm in-memory.
  - Công cụ tính GPA/học bổng chỉ áp dụng cho các khóa/hệ đã đối chiếu trong `rules/grading.yaml` (học phần ĐH chính quy theo QĐ 400/2021, QĐ 336/2025, QĐ 447/2025 và QĐ 342/2025).
