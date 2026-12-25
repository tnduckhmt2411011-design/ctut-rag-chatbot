# Cụm 5B Implementation Plan — `GEMINI_TEMPERATURE=0.0`, Quota/Proxy Hardening, Private HF Dataset Storage & Vercel/HF Spaces HTTPS Closed Beta

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline execution in this session) with strict TDD (RED -> GREEN -> REFACTOR). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Lock `GEMINI_TEMPERATURE=0.0` with judge parity, harden proxy/daily quotas and HF Spaces readiness, persist consented redacted feedback to a Private HF Dataset via batch sync, prepare single `Dockerfile` + Vercel `web/` builds, and ship a complete Closed Beta deploy runbook (`docs/deploy-beta.md`).

**Architecture:** Root FastAPI container runs on HF Spaces Free (Docker SDK, `16 GB RAM`, `QDRANT_URL=:memory:`, `TORCH_THREADS=2`) backed by a Private HF Dataset holding 4 allowlisted index files and unique JSONL feedback batches. Next.js `web/` deploys to Vercel Free calling the Space over HTTPS SSE with an optional Google Form survey link (`NEXT_PUBLIC_BETA_SURVEY_URL`).

**Tech Stack:** Python `3.12`, FastAPI, Pydantic v2, SQLite backup API, `huggingface-hub==2.5.0` (transitive in `uv.lock`, `0` GPU packages), Next.js `15`, TypeScript, Node test runner, Docker.

**Spec:** `docs/superpowers/specs/2026-12-25-v1-1-cum5b-https-closed-beta-design.md`

## Global Constraints
- Branch `feat/v1-1-cum5b-https-closed-beta` from `main` @ `edbee9e`.
- Windows PowerShell 5.1: `;` (no `&&`/`||`), `$env:PYTHONUTF8="1"`, `& "C:\Program Files\GitHub CLI\gh.exe"` + `--body-file`; UTF-8 without BOM.
- Keep `pyproject.toml`, `uv.lock` (`GPU_PKG_COUNT=0`), `eval/goldset.jsonl`, `data/manifest.csv`, `rules/grading.yaml` untouched (`0` diff); never read/print/commit `.env`, API keys, `HANDOFF.md`, `data/{raw,processed,index,logs}`, `split="test"`.
- Preserve exact 7-key `GET /stats`, pure `save_feedback(payload, feedback_path=...)`, `ChatWindow` `consent: false`, exact `getByRole("note")` text, `AbortError` passthrough, and CI `3/3`.

## Review Focus
1. Duplicate `X-Forwarded-For` headers bypassing per-IP rate limiting when `TRUSTED_PROXY_HOPS >= 1`.
2. Uncheckpointed SQLite WAL rows missing on `push-index`, or partial bootstrap leaving stale `chunks.jsonl`.
3. `app = create_app()` ignoring env vars or leaking host `HF_TOKEN`/`HF_DATASET_REPO` into tests.
4. `FeedbackBatchSyncer` dropping in-flight rows on `SIGTERM` or uploading to a non-private dataset at runtime.
5. `safeFetch()` swallowing `AbortError`, breaking stop-streaming/new-chat cancellation in `ChatWindow`.

---

### Task 1: `GEMINI_TEMPERATURE=0.0` + `cache_params` + Judge Parity
**Files:** `src/ctut_rag/config.py`, `src/ctut_rag/llm/gemini.py`, `src/ctut_rag/llm/base.py`, `eval/run_eval.py`, `.env.example`, `docker-compose.yml`, `tests/test_config.py`, `tests/llm/test_clients.py`, `tests/eval/test_run_eval_stages.py`
- [ ] Write failing tests for `gemini_temperature`, `GeminiClient.cache_params`/`generationConfig`, `make_client`, and `_LazyJudgeClient("gemini")`
- [ ] Run pytest and confirm RED
- [ ] Implement minimal changes in config, Gemini client, `make_client`, `_LazyJudgeClient`, `.env.example`, `docker-compose.yml`
- [ ] Run pytest + ruff and confirm GREEN
- [ ] Commit

### Task 2: Proxy Hardening, `DailyChatLimiter`, `GET /`, SSE `no-transform`, Admin Endpoints
**Files:** `src/ctut_rag/config.py`, `src/ctut_rag/api/main.py`, `src/ctut_rag/api/feedback.py`, `.env.example`, `docker-compose.yml`, `tests/api/test_beta_limits.py`, `tests/test_config.py`
- [ ] Write failing tests covering `GET /`, duplicate `X-Forwarded-For` + `trusted_proxy_hops`, `DailyChatLimiter`, `Retry-After`, `lifespan` limiter refresh, `_verify_admin_token`, `GET /admin/status`, `POST /admin/flush-feedback`, `Cache-Control: no-cache, no-transform`, and exact 7-key `/stats`
- [ ] Run pytest and confirm RED
- [ ] Implement changes cleanly in `config.py`, `feedback.py`, `main.py`, `.env.example`, `docker-compose.yml`
- [ ] Run pytest + ruff and confirm GREEN
- [ ] Commit

### Task 3: Private HF Dataset Storage (`hf_storage.py`), CLI (`hf_beta_sync.py`), Warm-up & Lifespan Wiring
**Files:** `src/ctut_rag/deploy/__init__.py`, `src/ctut_rag/deploy/hf_storage.py`, `scripts/hf_beta_sync.py`, `src/ctut_rag/config.py`, `src/ctut_rag/retrieval/embedder.py`, `src/ctut_rag/retrieval/reranker.py`, `src/ctut_rag/api/main.py`, `tests/deploy/test_hf_storage.py`, `tests/deploy/test_hf_beta_sync_cli.py`, `tests/api/test_feedback.py`, `tests/api/test_chat_endpoint.py`, `tests/test_config.py`
- [ ] Write failing tests for WAL snapshot, `ensure_private_dataset`, `bootstrap_index_from_hf` (SHA-256 + `chunks.jsonl` last + stale `-wal`/`-shm` cleanup), `FeedbackBatchSyncer` (2 locks, `close()`, token redaction, `min_interval_s`, FIFO requeue), `warmup()`, and `hf_beta_sync.py` CLI
- [ ] Run pytest and confirm RED
- [ ] Implement `hf_storage.py`, `hf_beta_sync.py`, `warmup()`, config fields, and `lifespan`/`/feedback`/`/admin/flush-feedback` wiring
- [ ] Run pytest + ruff and confirm GREEN
- [ ] Commit

### Task 4: Single Root `Dockerfile` & HF Space Metadata
**Files:** `Dockerfile`, `deploy/hf_space/README.md`, `tests/test_deploy_config.py`
- [ ] Update `tests/test_deploy_config.py` (regex `--workers 1`, `HF_HOME`, `PORT`, `PRELOAD_HF_MODELS=0`, `deploy/hf_space/README.md`, `GEMINI_TEMPERATURE` in compose) and confirm RED
- [ ] Update `Dockerfile` and create `deploy/hf_space/README.md`
- [ ] Run `pytest tests/test_deploy_config.py` + ruff and confirm GREEN
- [ ] Commit

### Task 5: Frontend Closed Beta Readiness (`web/`) & Vercel Free
**Files:** `web/next.config.ts`, `web/vercel.json`, `web/src/lib/api.ts`, `web/src/components/AppSidebar.tsx`, `web/src/app/page.tsx`, `web/src/styles/shell.css`, `web/tests/api.test.ts`
- [ ] Write `web/tests/api.test.ts` covering `isSafeHttpUrl`, `getBetaSurveyUrl`, and `safeFetch` (`AbortError` passthrough vs network error) and confirm RED
- [ ] Implement `next.config.ts`, `vercel.json`, `api.ts`, `AppSidebar.tsx` (`84` docs + optional survey link), `page.tsx` (`<footer>` separating `role="note"`), `shell.css` (collapsed + mobile `>= 45px`)
- [ ] Run `node --test tests/*.test.ts`, `npm run build`, `npm run typecheck` inside `web/` and confirm GREEN
- [ ] Commit

### Task 6: Deploy Runbook (`docs/deploy-beta.md`), Report §24, Full Verification, Whole-Branch Review & PR
**Files:** `docs/deploy-beta.md`, `docs/report.md`
- [ ] Write `docs/deploy-beta.md` and append `## 24.` to `docs/report.md`; check off completed plan tasks; commit
- [ ] Run full offline verification: `ruff check .`, `pytest -q`, `validate_manifest.py`, `ci_eval_smoke.py`, `web/` tests/build/typecheck, frozen diff check, `GPU_PKG_COUNT=0`, `PORT_3000/6333/8000=0`, diff-only PII scan
- [ ] Spawn independent Whole-Branch Code Reviewer until `APPROVED (0/0/0)`
- [ ] Push branch, open PR (do not merge), verify CI `3/3`, update untracked `HANDOFF.md`
