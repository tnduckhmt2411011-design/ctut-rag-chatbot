# `v1.1` (Cụm 3) Year-Aware Ranking, Handbook Diversity, Tool-Aware LLM-Judge & Blind Audit Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add conditional 2-layer academic-year ranking + L2 handbook per-doc diversity cap (0 index rebuild), propagate deterministic `ToolExecution` outputs and conversation context to the LLM-judge, build a blind human audit tool for `judge_agreement`, verify Gate B on `dev-112` + 3 tuition queries, and run `dev-112` Gemini generation up to Checkpoint 1 (Colab Pro `Qwen4-35B-A3B` scoring).

**Architecture:** Part B introduces a pure stdlib `year_boost.py` helper wired opt-in into `HybridRetriever` (L1 weighted RRF, preserving `max_rrf = 2.0 / (k + 1)`) and `CrossEncoderReranker` (L2 sort key only, preserving raw sigmoid scores for `min_score = 0.05`, plus `max_handbook_chunks_per_doc` overflow backfill), exposed via ranking profile `"tier_l1_l2_year"` and promoted to API/eval defaults only after Gate B passes. Part A captures `ToolExecution` on `Answer` across all return paths of `_generate_with_tools()`, upgrades `eval/judge.py` with a shared `judge_answer_row()` helper used by both `eval/run_eval.py` and `scripts/ci_eval_smoke.py`, and adds `eval/judge_audit.py` for blind `n=40` `judge_agreement` audits.

**Tech Stack:** Python 3.12, `uv --no-sync`, pytest, ruff, Qdrant local store (`payload_schema_version=2`, no rebuild), FastAPI, Gemini API (`gemini-3.5-flash-lite`), Colab Pro `Qwen4-35B-A3B` (`openai_compat`).

**Spec:** `docs/superpowers/specs/2026-12-20-v1-1-year-boost-judge-design.md`

## Global Constraints
- Windows PowerShell 5.1 (`;`, never `&&`/`||`, `$env:PYTHONUTF8="1"`, UTF-8 without BOM for `.md` files).
- Ensure `PORT_3000=0`, `PORT_6333=0`, `PORT_8000=0` and no Qdrant lock before `pytest`/eval.
- **ZERO** reading, running, or tuning on `split="test"` (`48` items).
- **NEVER** read, print, stage, or commit `.env`, API keys, `HANDOFF.md`, `data/{raw,processed,index,logs}`, `eval/{contexts,answers_,cache,scored_,summary_,audit_,score_raw_}*`, `.superpowers/`, `web/.next`.
- **ZERO** new dependencies (`0` `nvidia-`/`triton`/`cuda-` packages in `uv.lock`).
- **ZERO** Qdrant rebuild, **ZERO** schema change, **ZERO** public `/chat` or `/chat/stream` JSON/SSE changes, **ZERO** `web/` edits.
- Strict TDD (**Red → verify fail → Green minimal → verify pass → commit**) for every code task.
- Execution order: **Part B (Tasks 1–3) → Gate B & Default Switch (Task 4) → Part A (Tasks 5–7) → Full Verification & Gemini Generate (Task 8)**.

## Review Focus
1. **Vietnamese date ranges & `"niên khóa"` vs `"khóa"` prefixes in `extract_academic_years`** — `"niên khóa 2025-2026"` must extract `(2025, 2026)`, while `"15/09/2025 - 26/09/2025"`, `"2011-12-15"`, `"2025-26/09"`, `"khóa (2025-2026)"`, and `"Khóa 1, 2, 3 (2014–2015)"` must return empty; pinned in Task 1 `tests/retrieval/test_year_boost.py`.
2. **Single-flag constructor activation & `max_rrf` / raw-sigmoid invariants** — enabling only `enable_year_boost=True` on `HybridRetriever` or `enable_year_aware_ordering=True` on `CrossEncoderReranker` must activate both superseded waiver and mismatch penalty (`0.75` / `0.85`), never exceed `2.0 / (k + 1)` in L1, and never mutate raw sigmoid `RetrievedChunk.score` in L2; pinned in Task 2 `test_hybrid.py` & `test_reranker.py`.
3. **Preserving `_StrictStubReranker` parity on legacy profiles while keeping L2 tier ordering on `"tier_l1_l2_year"`** — `"raw_rrf"` and `"tier_l1"` must pass zero extra L2 kwargs to `CrossEncoderReranker`, and `"tier_l1_l2_year"` must pass both existing L2 ordering kwargs and new year/handbook kwargs; pinned in Task 3 `test_run_eval_stages.py`.
4. **Judge prompt budget, cache-key determinism, and malformed `tool_outputs` inputs** — combined `context + tool + history <= max_context_chars`, safe `"...[truncated]"` never empty, `str`/`bytes` rejected for `tool_outputs`/`history`, nested `Mapping` sorted deterministically, and `run_generate_stage` rejecting mixed legacy resume; pinned in Task 6 `test_run_eval_stages.py` & `test_ci_smoke.py`.
5. **Blind audit strict guards & degenerate `cohens_kappa`** — `split="test"` rejected case-insensitively before filtering `refused=True` on both files, `"faithful"` stripped from JSONL and Markdown export, `min_calc=8` counting mandatory `calc` items, and `p_e == 1.0` returning finite `1.0`/`0.0` with `allow_nan=False`; pinned in Task 7 `test_judge_audit.py`.

---

### Task 1: Academic-Year Extraction & Multiplier Resolution (`year_boost.py`)

**Files:**
- Create: `src/ctut_rag/retrieval/year_boost.py`
- Modify: `src/ctut_rag/retrieval/__init__.py`
- Test: `tests/retrieval/test_year_boost.py`

**Interfaces:**
- Consumes: `ctut_rag.ingest.models.is_superseded`
- Produces:
  - `AcademicYear = tuple[int, int]`
  - `extract_academic_years(text: str) -> frozenset[AcademicYear]`
  - `resolve_year_multipliers(chunk_title: str, superseded_by: str | None, query_years: AbstractSet[AcademicYear], *, base_superseded_weight: float, year_mismatch_weight: float) -> tuple[float, float]`
  - Re-exported from `ctut_rag.retrieval`

- [ ] **Step 1: Write failing tests in `tests/retrieval/test_year_boost.py`** covering positive cases (`2025–2026`, `2026-2027`, `2025/2026`, `2025 – 2026`, `2025-26`, `HK1/2025-2026`, `niên khóa 2025-2026`, Unicode dashes `\u2010`/`\u2011`/`\u2012`/`−`, multi-year text), negative cases (`QĐ 336/2025`, `NĐ 81/2021`, `khóa 2024`, `khóa 2021–2024`, `khóa 2025-2026`, `khóa (2025-2026)`, `Khóa 1, 2, 3 (2014–2015)`, `K2025-2026`, `khóa tuyển sinh 2025-2026`, `15/09/2025 - 26/09/2025`, `01/08/2026–27/08/2026`, `2011-12-15`, `2008/09/20`, `2025-26/09`, `2025-2025`, `2099-00`), all 4 branches of `resolve_year_multipliers`, and `ctut_rag.retrieval` re-export.
- [ ] **Step 2: Run test to verify RED**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/retrieval/test_year_boost.py -q`
  Expected: FAIL (`ModuleNotFoundError: No module named 'ctut_rag.retrieval.year_boost'`).
- [ ] **Step 3: Implement `src/ctut_rag/retrieval/year_boost.py`** using only stdlib (`re`, `unicodedata`, `collections.abc.AbstractSet`) + `is_superseded`, and re-export `extract_academic_years`, `resolve_year_multipliers` in `src/ctut_rag/retrieval/__init__.py`.
- [ ] **Step 4: Run tests and ruff to verify GREEN**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/retrieval/test_year_boost.py tests/retrieval/test_hybrid.py::test_import_order_has_no_circular_import -q; uv run --no-sync ruff check src/ctut_rag/retrieval/year_boost.py src/ctut_rag/retrieval/__init__.py tests/retrieval/test_year_boost.py`
  Expected: PASS, 0 ruff errors.
- [ ] **Step 5: Commit**
  Run: `git add src/ctut_rag/retrieval/year_boost.py src/ctut_rag/retrieval/__init__.py tests/retrieval/test_year_boost.py; git commit -m "feat(retrieval): add academic-year extraction and multiplier resolution"`

---

### Task 2: L1 (`hybrid.py`) & L2 (`reranker.py`) Year-Aware Ranking + `handbook` Cap

**Files:**
- Modify: `src/ctut_rag/retrieval/hybrid.py`
- Modify: `src/ctut_rag/retrieval/reranker.py`
- Test: `tests/retrieval/test_hybrid.py`, `tests/retrieval/test_reranker.py`

**Interfaces:**
- Consumes: `extract_academic_years`, `resolve_year_multipliers`, `AcademicYear` from `ctut_rag.retrieval.year_boost`
- Produces:
  - `hybrid.DEFAULT_YEAR_MISMATCH_WEIGHT = 0.75`
  - `rrf_fuse(..., query_years: AbstractSet[AcademicYear] | None = None, year_mismatch_weight: float = 1.0)`
  - `HybridRetriever(..., year_mismatch_weight: float = DEFAULT_YEAR_MISMATCH_WEIGHT, enable_year_boost: bool = False)`
  - `reranker.DEFAULT_RERANK_YEAR_MISMATCH_ORDERING = 0.85`
  - `reranker.DEFAULT_RERANK_MAX_HANDBOOK_CHUNKS_PER_DOC = 1`
  - `CrossEncoderReranker(..., year_mismatch_ordering_weight: float = DEFAULT_RERANK_YEAR_MISMATCH_ORDERING, enable_year_aware_ordering: bool = False, max_handbook_chunks_per_doc: int | None = None)`

- [ ] **Step 1: Write failing tests** in `tests/retrieval/test_hybrid.py` (`rrf_fuse` year multipliers + `max_rrf` cap, `HybridRetriever` default-off & single-flag `enable_year_boost=True`, validation of `year_mismatch_weight` & strict `bool`) and `tests/retrieval/test_reranker.py` (default-off, single-flag `enable_year_aware_ordering=True` preserving raw sigmoid, `max_handbook_chunks_per_doc=1` dev-var-02 scenario + overflow backfill + distinct handbook docs, validation).
- [ ] **Step 2: Run tests to verify RED**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/retrieval/test_hybrid.py tests/retrieval/test_reranker.py -q`
  Expected: FAIL (`ImportError` / `TypeError`).
- [ ] **Step 3: Implement minimal changes** in `src/ctut_rag/retrieval/hybrid.py` and `src/ctut_rag/retrieval/reranker.py`.
- [ ] **Step 4: Run tests and ruff to verify GREEN**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/retrieval/ -q; uv run --no-sync ruff check src/ctut_rag/retrieval/ tests/retrieval/`
  Expected: PASS, 0 ruff errors.
- [ ] **Step 5: Commit**
  Run: `git add src/ctut_rag/retrieval/hybrid.py src/ctut_rag/retrieval/reranker.py tests/retrieval/test_hybrid.py tests/retrieval/test_reranker.py; git commit -m "feat(retrieval): add 2-layer year-aware ranking and L2 handbook diversity cap"`

---

### Task 3: `eval/run_eval.py` Profile `"tier_l1_l2_year"` & Score Header Traceability

**Files:**
- Modify: `eval/run_eval.py`
- Test: `tests/eval/test_run_eval_stages.py`

**Interfaces:**
- Consumes: Task 2 constants & kwargs from `hybrid.py` and `reranker.py`
- Produces:
  - `RANKING_PROFILES = ("raw_rrf", "tier_l1", "tier_l1_l2", "tier_l1_l2_year")`
  - Legacy profiles `"raw_rrf"` / `"tier_l1"` keep exact existing kwargs (`_StrictStubReranker` untouched)
  - `"tier_l1_l2_year"` passes both L1 (`enable_year_boost=True`, `year_mismatch_weight=DEFAULT_YEAR_MISMATCH_WEIGHT`) and L2 (`tier_ordering_weights`, `superseded_ordering_weight`, `enable_year_aware_ordering=True`, `year_mismatch_ordering_weight=DEFAULT_RERANK_YEAR_MISMATCH_ORDERING`, `max_handbook_chunks_per_doc=DEFAULT_RERANK_MAX_HANDBOOK_CHUNKS_PER_DOC`)
  - `run_score_stage` writes `ranking_profile` and `index_chunks_sha256` to `header` and `format_eval_report` when present in input rows
  - CLI `--ranking-profile` default stays `"tier_l1_l2"` until Gate B passes in Task 4

- [ ] **Step 1: Write failing tests** in `tests/eval/test_run_eval_stages.py` (update line `2311` assertion, add `"tier_l1_l2_year"` wiring check preserving `_StrictStubReranker` on `"raw_rrf"`/`"tier_l1"`, assert `header` & report include `ranking_profile` and `index_chunks_sha256`).
- [ ] **Step 2: Run targeted test to verify RED**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/eval/test_run_eval_stages.py -k "ranking_profile or score_header" -q`
  Expected: FAIL.
- [ ] **Step 3: Implement minimal changes** in `eval/run_eval.py`.
- [ ] **Step 4: Run tests and ruff to verify GREEN**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/eval/test_run_eval_stages.py -q; uv run --no-sync ruff check eval/run_eval.py tests/eval/test_run_eval_stages.py`
  Expected: PASS, 0 ruff errors.
- [ ] **Step 5: Commit**
  Run: `git add eval/run_eval.py tests/eval/test_run_eval_stages.py; git commit -m "feat(eval): add tier_l1_l2_year ranking profile and score header traceability"`

---

### Task 4: Gate B Live Retrieval A/B (`dev-112` + 3 Tuition Queries) & Default Switch

**Files:**
- Modify (only if Gate B passes): `src/ctut_rag/api/main.py`, `eval/run_eval.py`
- Test (only if Gate B passes): `tests/api/test_chat_endpoint.py`, `tests/api/test_health.py`, `tests/eval/test_run_eval_stages.py`

**Interfaces:**
- Consumes: Task 3 profile `"tier_l1_l2_year"`, existing `eval/cache_rewrite_compare_gemini.jsonl`
- Produces: verified `eval/contexts_cum3_dev112.jsonl` + default `tier_l1_l2_year` wired synchronously into `api/main.py` & `eval/run_eval.py`

- [ ] **Step 1: Verify ports `3000/6333/8000 = 0`, delete stale `eval/contexts_cum3_dev112.jsonl`, run `Mốc B2`**
  Run: `uv run --no-sync python -m eval.run_eval --stage retrieve --split dev --retriever-mode hybrid --rerank-model cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 --rerank-candidates 15 --enable-rewrite --rewrite-backend gemini --rewrite-cache eval/cache_rewrite_compare_gemini.jsonl --ranking-profile tier_l1_l2_year --out eval/contexts_cum3_dev112.jsonl`
- [ ] **Step 2: Measure all Gate B criteria** (strict `Recall@5 >= 78.16%`, content-verified `Effective-Equivalent Recall@5 >= 82.0%`, `MRR >= 0.5728`, `pre-LLM refusal_accuracy >= 88.39%`, `FP <= 4/87`, `dev-var-02` in top-5, `dev-seed-22` position logged, `0` `Sổ tay 2023` regressions, and 3 exact tuition queries via production `expand_abbreviations` + raw side-by-side). **If any criterion fails, STOP and hand back to planning mode.**
- [ ] **Step 3: Write failing tests for default switch** (`tests/api/test_chat_endpoint.py`, `tests/api/test_health.py`, `tests/eval/test_run_eval_stages.py:1459, 2726`).
- [ ] **Step 4: Run targeted tests to verify RED**, then wire L1 + L2 kwargs into `src/ctut_rag/api/main.py` and default `"tier_l1_l2_year"` into `eval/run_eval.py`.
- [ ] **Step 5: Run full `pytest -q` and `ruff check .` to verify GREEN**, then commit:
  `git add src/ctut_rag/api/main.py eval/run_eval.py tests/api/test_chat_endpoint.py tests/api/test_health.py tests/eval/test_run_eval_stages.py; git commit -m "feat(retrieval): enable tier_l1_l2_year defaults in API and eval after passing Gate B"`

---

### Task 5: Capture `ToolExecution` Outputs on `Answer` (`pipeline.py`)

**Files:**
- Modify: `src/ctut_rag/generation/pipeline.py`, `src/ctut_rag/generation/__init__.py`
- Test: `tests/generation/test_tool_calling.py`

**Interfaces:**
- Produces:
  - `@dataclass(slots=True) class ToolExecution: name: str; arguments: dict[str, Any]; output: dict[str, Any]` (re-exported in `ctut_rag.generation`)
  - `Answer.tool_outputs: list[ToolExecution] = field(default_factory=list)`
  - `_generate_with_tools(messages) -> tuple[LLMResponse, list[ToolExecution]]` (all 3 return paths, defensive `dict(...)` copies)

- [ ] **Step 1: Write failing tests** in `tests/generation/test_tool_calling.py` (single-round, multi-round error-then-valid, `max_tool_rounds` exhausted fallback, `stream_answer()`, non-tool turn returns `[]`, defensive copy isolation, package re-export).
- [ ] **Step 2: Run test to verify RED**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/generation/test_tool_calling.py -q`
- [ ] **Step 3: Implement** in `src/ctut_rag/generation/pipeline.py` and `src/ctut_rag/generation/__init__.py`.
- [ ] **Step 4: Run tests and ruff to verify GREEN**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/generation/ tests/api/ -q; uv run --no-sync ruff check src/ctut_rag/generation/ tests/generation/`
- [ ] **Step 5: Commit**
  Run: `git add src/ctut_rag/generation/pipeline.py src/ctut_rag/generation/__init__.py tests/generation/test_tool_calling.py; git commit -m "feat(generation): capture deterministic ToolExecution outputs on Answer"`

---

### Task 6: Upgrade `eval/judge.py`, `eval/run_eval.py`, and `scripts/ci_eval_smoke.py`

**Files:**
- Modify: `eval/judge.py`, `eval/run_eval.py`, `scripts/ci_eval_smoke.py`
- Test: `tests/eval/test_run_eval_stages.py`, `tests/eval/test_ci_smoke.py`

**Interfaces:**
- Consumes: `Answer.tool_outputs` (`ToolExecution`) from Task 5
- Produces:
  - `judge_faithfulness(answer, context, judge, *, question=None, history=None, tool_outputs=None, max_context_chars=16000, max_tool_chars=4000, max_history_chars=2000) -> bool`
  - `judge_answer_row(row: Mapping[str, Any], judge: LLMClient, **kwargs: Any) -> bool`
  - `run_generate_stage`: writes `"tool_outputs"`, blocks resuming `enable_tools=True` on legacy rows with non-empty `tool_calls` lacking `"tool_outputs"`
  - `run_score_stage`: calls `judge_answer_row`, writes `"split"`, `"history"`, `"tool_outputs"`, `"has_citation"` into `scored_rows`
  - `scripts/ci_eval_smoke.py`: calls `judge_answer_row`

- [ ] **Step 1: Write failing tests** in `tests/eval/test_run_eval_stages.py` (prompt section omission/inclusion, updated `FAITHFULNESS_SYSTEM_PROMPT` covering self-corrected error round & soft-refusal, deterministic sorted-key JSON, validation rejecting `str`/`bytes`/non-Mapping/bool/<=0 limits, `"...[truncated]"` non-empty cap, combined budget `context+tool+history <= max_context_chars`, `judge_answer_row` legacy compatibility, `run_generate_stage` writing `tool_outputs` + resume guard, `run_score_stage` forwarding via `judge_answer_row` + `scored_items_out` fields, update cache-warmup calls at lines `814` & `2250`) and check `tests/eval/test_ci_smoke.py`.
- [ ] **Step 2: Run targeted tests to verify RED**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/eval/test_run_eval_stages.py tests/eval/test_ci_smoke.py -q`
- [ ] **Step 3: Implement** in `eval/judge.py`, `eval/run_eval.py`, `scripts/ci_eval_smoke.py`.
- [ ] **Step 4: Run tests and ruff to verify GREEN**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/eval/ -q; uv run --no-sync ruff check eval/ scripts/ci_eval_smoke.py tests/eval/`
- [ ] **Step 5: Commit**
  Run: `git add eval/judge.py eval/run_eval.py scripts/ci_eval_smoke.py tests/eval/test_run_eval_stages.py; git commit -m "feat(eval): pass tool_outputs, question, and history to LLM-judge with shared row helper"`

---

### Task 7: Blind Human Audit Module (`eval/judge_audit.py`)

**Files:**
- Create: `eval/judge_audit.py`
- Test: `tests/eval/test_judge_audit.py`

**Interfaces:**
- Consumes: `eval.metrics.judge_agreement`, `eval._io.load_jsonl`, `scored_items_out` JSONL from Task 6
- Produces:
  - `DEFAULT_WATCHLIST_IDS` (9 IDs: `dev-seed-03, 41, 43, 02, 05, 23, 34, 38, 46`)
  - `select_audit_sample(scored_rows, *, sample_size=40, seed=42, must_include_ids=DEFAULT_WATCHLIST_IDS, min_calc=8, allow_test_split=False) -> list[dict[str, Any]]`
  - `export_blind_audit(scored_items_path, out_jsonl, *, out_md=None, sample_size=40, seed=42, must_include_ids=DEFAULT_WATCHLIST_IDS, allow_test_split=False) -> dict[str, Any]`
  - `score_blind_audit(manual_jsonl, scored_items_path, *, out_report=None, out_json=None, allow_test_split=False) -> dict[str, Any]`
  - CLI `--export` / `--score`

- [ ] **Step 1: Write failing tests in `tests/eval/test_judge_audit.py`** verifying all 6 contracts from Spec §5.4 (case-insensitive `split="test"` guard before filtering `refused` on both files, `"faithful"` stripped from JSONL & Markdown, `history` included, `skipped_watchlist_ids`, `min_calc=8` subtracting `mandatory_calc`, `ValueError` when `len(mandatory) > sample_size`, `len(eligible) < sample_size`, blank/duplicate/unknown IDs, non-bool `manual_faithful`, unjudged auto row, `tp/fp/tn/fn` with manual ground truth, degenerate `cohens_kappa` `1.0`/`0.0` with `allow_nan=False`, CLI `--export` & `--score`).
- [ ] **Step 2: Run test to verify RED**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/eval/test_judge_audit.py -q`
- [ ] **Step 3: Implement `eval/judge_audit.py`**.
- [ ] **Step 4: Run tests and ruff to verify GREEN**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/eval/test_judge_audit.py -q; uv run --no-sync ruff check eval/judge_audit.py tests/eval/test_judge_audit.py`
- [ ] **Step 5: Commit**
  Run: `git add eval/judge_audit.py tests/eval/test_judge_audit.py; git commit -m "feat(eval): add blind human audit sampler and judge_agreement scorer"`

---

### Task 8: Full Offline Verification + Live Gemini `--stage generate` (`dev-112`) → Checkpoint 1

- [ ] **Step 1: Verify ports `3000/6333/8000 = 0`, `ruff check .`, full `pytest -q`, and `0` GPU packages in `uv.lock`.**
- [ ] **Step 2: Verify offline CI smoke (`ci_eval_smoke.py --prepare` → `eval.run_eval --stage score` → `ci_eval_smoke.py --verify`) in a temp dir and clean up.**
- [ ] **Step 3: Confirm `Settings().gemini_model` (without reading `.env` or printing secrets) is `gemini-3.5-flash-lite`.**
- [ ] **Step 4: Run live Gemini `--stage generate` on `eval/contexts_cum3_dev112.jsonl` → `eval/answers_cum3_gemini.jsonl` (`--backend gemini --enable-tools --min-score 0.05 --max-rpm 10 --cache eval/cache_generate_cum3_gemini.jsonl`).**
- [ ] **Step 5: Collect aggregate stats (`112` rows, refused/non-refused, `calc` Tool Call Correct & `tool_outputs`, citation rate, `dev-seed-03/41/43` & `dev-seed-05/23/34/38/46` status), verify `git status` clean of untracked eval dumps, and STOP at Checkpoint 1 for Colab Pro `Qwen4-35B-A3B` scoring.**
