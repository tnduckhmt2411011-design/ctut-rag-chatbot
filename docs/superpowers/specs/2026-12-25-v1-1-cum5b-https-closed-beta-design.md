# Thiết kế Cụm 5B — `GEMINI_TEMPERATURE=0.0`, HTTPS Deploy (HF Spaces + Vercel) & Closed Beta

- **Ngày:** `2026-12-25`
- **Nhánh:** `feat/v1-1-cum5b-https-closed-beta` (từ `main` @ `edbee9e`, sau PR #23 Cụm 5A)
- **Trạng thái:** Đã được chủ dự án phê duyệt sau kiểm toán lỗ hổng thiết kế độc lập (`6 Critical / 6 Important / 6 Minor`)

## 1. Mục tiêu & Quyết định đã khóa của chủ dự án
1. **Gộp `GEMINI_TEMPERATURE=0.0`** (cấu hình qua `Settings`, mặc định `0.0`) để giảm phương sai sampling trong tra cứu quy chế và tool calling.
2. **Triển khai HTTPS công khai — Phương án 1:**
   - Backend Docker trên **Hugging Face Spaces Free** (`2 vCPU / 16 GB RAM`, Public Space, Docker SDK).
   - Frontend Next.js (`web/`) trên **Vercel Free**.
3. **Thu thập dữ liệu Closed Beta — Cách A (riêng tư tối đa):**
   - Chat giữ nguyên `consent: false` (server **không** lưu câu hỏi chat).
   - `/feedback` (👍/👎 + góp ý đã lọc PII, chỉ khi `consent=true`) lưu bền vững vào **Private HF Dataset** dùng chung `HF_TOKEN`.
   - Liên kết khảo sát Google/Microsoft Form (`NEXT_PUBLIC_BETA_SURVEY_URL`) để thu điểm hài lòng `1–5` của `>= 20` sinh viên và câu hỏi thực tế cho `split="beta"` (tệp riêng, giữ `eval/goldset.jsonl` đóng băng `0` diff).
4. **Kiểm soát truy cập link nhóm Zalo/Facebook — Hướng 1:**
   - Mở link trực tiếp (không cần mã mời) kết hợp 2 tầng bảo vệ: `RateLimiter` theo IP (`RATE_LIMIT_RPM`, mặc định `20 req/phút/IP`) **+** trần lượt hỏi đáp tổng theo ngày `DAILY_CHAT_LIMIT` (mặc định `400`/ngày theo `UTC+7`, đặt `0` để tắt).

## 2. Ràng buộc & Ranh giới
- `0` gói GPU trong `uv.lock`; giữ nguyên `pyproject.toml` và `uv.lock` (`huggingface-hub==2.5.0` có sẵn bắc cầu qua `sentence-transformers`).
- Giữ `0` diff cho các tệp đóng băng: `eval/goldset.jsonl`, `data/manifest.csv`, `rules/grading.yaml`. Không chạm `split="test"`.
- Không đọc, in, hay commit `.env`, API keys, `HANDOFF.md`, `data/{raw,processed,index,logs}`, `eval/{contexts,answers_,cache,scored_,summary_,audit_,score_raw_}*`.
- Giữ nguyên 7 khóa của `GET /stats`, giữ `save_feedback(payload, feedback_path=...)` thuần cục bộ/stateless, giữ `getByRole("note")` đúng nguyên văn cho `web/tests/shell.spec.ts`, giữ `AbortError` passthrough trong `web/src/lib/api.ts`.
- Giữ xanh cả 3 job CI: `backend-ci`, `frontend-ci`, `docker-validate`.

## 3. Phương án kiến trúc đã chọn
- **Phương án 1 (đã chọn):** Space nhẹ (không nhúng `data/index` vào git LFS/repo công khai) + **Private HF Dataset** chứa 4 tệp chỉ mục gọn (`~71 MB`) và các batch feedback gom lô. Tránh lộ chỉ mục công khai, tránh race condition và trần commit/giờ của HF Hub.
- **Phương án 2 (bỏ):** Nhúng `data/index` vào Git LFS Space công khai và gọi `upload_file` đồng bộ từng feedback → làm lộ `chunks.jsonl`, chậm UI `1–3s`, dễ lỗi `503` và chạm trần commit/giờ.

## 4. Kiến trúc chi tiết & Các vá lỗi kiểm toán

### 4.1. `GEMINI_TEMPERATURE=0.0` + `cache_params` + đồng nhất judge
- `src/ctut_rag/config.py`: `gemini_temperature: float | None = Field(default=0.0, ge=0.0, le=2.0, allow_inf_nan=False)`; từ chối `bool`; chuẩn hóa `"none"`/`"NONE"` → `None`; không đổi `"   "` thành `None` (khớp chặt `openai_compat_temperature`).
- `src/ctut_rag/llm/gemini.py`: thêm keyword arg `temperature: float | None = 0.0` (validate hữu hạn, `[0.0, 2.0]`, ép `float`), thuộc tính `cache_params`, gửi `payload["generationConfig"] = {"temperature": self._temperature}` cho cả `generate()` và `stream()`.
- `src/ctut_rag/llm/base.py`: `make_client()` truyền `temperature=settings.gemini_temperature`.
- `eval/run_eval.py`: `_LazyJudgeClient("gemini")` khóa `temperature=0.0` và trả `cache_params == {"temperature": 0.0}` (đồng nhất với `openai_compat`).
- `.env.example`, `docker-compose.yml`: bổ sung `GEMINI_TEMPERATURE`.

### 4.2. Proxy hardening, `DailyChatLimiter`, `GET /`, SSE & Admin endpoints
- `GET /` trả `200 {"status": "ok", "service": "ctut-rag-api"}` (miễn rate limit) phục vụ readiness probe của HF Spaces Docker SDK.
- `_resolve_client_ip()` nối toàn bộ header `request.headers.getlist("x-forwarded-for")` (RFC 9110 §5.3) chống giả mạo lặp header; hỗ trợ `trusted_proxy_hops == 0` (tương thích ngược) và `>= 1` (lấy `valid_ips[-trusted_proxy_hops]`).
- `DailyChatLimiter`: khóa `UTC+7`, đếm tổng `/chat` và `/chat/stream` **sau** `enforce_rate_limit`; chạm trần trả HTTP `429` kèm thông báo tiếng Việt mời dùng Tính GPA & Học bổng và header `Retry-After` (tối thiểu `1` giây; thêm `expose_headers=["Retry-After"]` vào CORS).
- `lifespan` làm mới `rate_limiter`, `daily_chat_limiter`, `trusted_proxy_hops`, `feedback_syncer` từ `Settings` khi không inject qua DI; fallback `active_settings` trong `create_app()` ép `hf_token=None, hf_dataset_repo=None` chống rò env máy dev vào test.
- `/chat/stream`: `Cache-Control: no-cache, no-transform` chống proxy đệm SSE.
- `GET /admin/status` & `POST /admin/flush-feedback`: dùng chung `_verify_admin_token()` (`hmac.compare_digest`, fail-closed `401`, `Cache-Control: no-store`). `GET /stats` giữ nguyên 7 khóa.

### 4.3. Private HF Dataset Storage (`hf_storage.py`), CLI (`hf_beta_sync.py`) & Warm-up
- `ensure_private_dataset()` kiểm **fail-closed** `dataset_info(repo_id).private is True` ở cả runtime `lifespan` lẫn `push-index`.
- `sanitize_hf_error()` dùng `sanitize_error_detail` + regex `hf_[A-Za-z0-9]+`, mọi wrapper dùng `raise ... from None`. Thêm `settings.hf_token` vào danh sách secret của `_log_llm_error()`.
- `snapshot_sqlite_db()` dùng `sqlite3.Connection.backup()` + `PRAGMA integrity_check == "ok"` + `COUNT(*) > 0` để chụp sạch `embed_cache/embeddings.sqlite3` đang chạy WAL mode.
- `bootstrap_index_from_hf()`: kích hoạt nếu thiếu **bất kỳ** file nào trong 4 file allowlist (`index_meta.json`, `bm25_tokens.json`, `embed_cache/embeddings.sqlite3`, `chunks.jsonl`), tải vào thư mục tạm, kiểm `chunks_sha256` nếu có, xóa `-wal`/`-shm` cũ, replace `chunks.jsonl` **sau cùng**.
- `FeedbackBatchSyncer`: 2 khóa tách biệt (`_queue_lock` cho `deque`, `_flush_lock` cho pop → upload → requeue), dùng `threading.Event`, `max_pending=5000`, `min_interval_s=10.0`, kiểm allowlist 4 khóa JSON, upload `feedback/YYYY-MM-DD/batch_<utc>_<id>_<seq>.jsonl`, `close()` chờ upload đang chạy rồi flush cuối an toàn, `POST /admin/flush-feedback` trả `200` khi no-op/thành công và `503` khi lỗi.
- `Embedder.warmup()` (bỏ qua khi `_encode_fn is not None`) & `CrossEncoderReranker.warmup()`, bật qua `WARMUP_MODELS_ON_STARTUP=true`.
- `scripts/hf_beta_sync.py`: `push-index` (1 commit nguyên tử `HfApi.create_commit`), `pull-feedback` (khử trùng lặp), `prepare-space` (allowlist sạch, bỏ `__pycache__`/`*.pyc`/symlink, chặn ghi đè không `--force`, quét secret/path cấm).

### 4.4. Single Root `Dockerfile` & HF Space Metadata
- `ENV HF_HOME="/home/appuser/.cache/huggingface" PORT="8000"`, `ARG PRELOAD_HF_MODELS=0` (chạy dưới `appuser` khi `=1`), `HEALTHCHECK --start-period=120s` đọc `PORT` động, `CMD` dùng `${PORT:-8000}` và giữ `--workers 1`.
- `deploy/hf_space/README.md`: frontmatter `sdk: docker`, `app_port: 8000`.

### 4.5. Frontend (`web/`) & Vercel Free
- `web/next.config.ts`: `output: process.env.VERCEL ? undefined : "standalone"`.
- `web/vercel.json`: headers bảo mật cơ bản (`nosniff`, `strict-origin-when-cross-origin`, `DENY`).
- `web/src/lib/api.ts`: không import `@/`/React; thêm `getBetaSurveyUrl()` (qua `isSafeHttpUrl`) và `safeFetch()` (rethrow ngay `AbortError`, đổi lỗi mạng thành thông báo tiếng Việt thân thiện khi Space đang thức dậy).
- `web/src/components/AppSidebar.tsx`, `web/src/app/page.tsx`, `web/src/styles/shell.css`: sửa `"76"` → `"84 văn bản công khai hiệu lực"`, thêm link `"Khảo sát Beta"` (ẩn khi chưa đặt `NEXT_PUBLIC_BETA_SURVEY_URL`), CSS đầy đủ cho desktop collapsed + mobile `>= 45px`, tách `<span role="note">` khỏi link trong `<footer className="app-footnote">`.

## 5. Năm quyết định kỹ thuật tự chốt
1. `PRELOAD_HF_MODELS=0` mặc định trong `Dockerfile` + `WARMUP_MODELS_ON_STARTUP=true` trên HF Spaces.
2. Khuyến nghị `QDRANT_URL=:memory:` + `TORCH_THREADS=2` trên HF Spaces Free (`16 GB RAM`, `2 vCPU`).
3. `_LazyJudgeClient("gemini")` khóa `temperature=0.0` và lộ `cache_params={"temperature": 0.0}`.
4. `POST /admin/flush-feedback` trả HTTP `503` khi upload HF thất bại (`200` khi thành công/hàng đợi rỗng).
5. Khuyến nghị `TRUSTED_PROXY_HOPS=1` trên HF Spaces kèm bước kiểm chứng giả mạo header sau deploy trong `docs/deploy-beta.md`.
