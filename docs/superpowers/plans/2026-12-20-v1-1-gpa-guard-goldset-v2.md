# `v1.1` Cụm 4 (Ưu tiên A) Implementation Plan

> **For agentic workers:** Follow strict TDD (`RED -> GREEN -> REFACTOR`) and `verification-before-completion`. Every command uses Windows PowerShell 5.1 syntax (`;`, `$env:PYTHONUTF8="1"`).

**Goal:** Eliminate `dev-calc-04` GPA argument errors via a 2-layer `compute_gpa` guard (`TOOL_SPECS` + `SYSTEM_PROMPT` + transparent `infer_excluded_category` at `run_tool()`), and ship versioned `eval/goldset_v2_dev.jsonl` (`133` `split="dev"` items, `0` PII, `0` overlap with `split="test"`) verified end-to-end with offline retrieval, Gemini generate, Colab Pro `Qwen4-35B-A3B` score, blind spot-audit, and `0/0/0` whole-branch review.

**Spec:** [2026-12-20-v1-1-gpa-guard-goldset-v2-design.md](../specs/2026-12-20-v1-1-gpa-guard-goldset-v2-design.md)

---

### Task 1: 2-Layer GDQP/GDTC Guard in `registry.py` & Prompt Hardening in `prompts.py`

**Files:**
- Modify: `src/ctut_rag/tools/registry.py`, `src/ctut_rag/generation/prompts.py`
- Test: `tests/tools/test_registry.py`, `tests/generation/test_tool_calling.py`

- [ ] **Step 1: Write failing tests** in `tests/tools/test_registry.py` and `tests/generation/test_tool_calling.py`:
  - `TOOL_SPECS[0]` `category` `enum` matches `["normal", "condition", "gdtc", "gdqp", "gdqp_an", "pass_only", "exempt"]`; `required` remains `["name", "credits", "score10"]`.
  - `infer_excluded_category` positive variants (full, abbreviated, trailing digits, NFD, no-accent, punctuation), negative academic-major guards, custom casing preservation, empty `excluded_categories`, invalid `rules` safety (`None` / string).
  - `run_tool()` using `load_rules()`: `dev-calc-04` omitted & `"normal"` both yield `1.85 / 10 TC / Yếu` + `"inferred_categories"`, explicit `"gdqp"` omits `"inferred_categories"`, `""`/`"   "` still return `{"error": ...}`, multi-attempt omitted + `"gdqp"` stay consistent, duplicate-score normal retake succeeds.
  - `SYSTEM_PROMPT` mentions `gdqp`/`gdtc`/`condition`/`pass_only`/`exempt` and separating `Điều` across documents.
- [ ] **Step 2: Run targeted pytest to confirm RED**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/tools/test_registry.py tests/generation/test_tool_calling.py -q`
- [ ] **Step 3: Implement** `TOOL_SPECS`, `infer_excluded_category`, `_parse_courses(raw_courses, rules) -> tuple[list[Course], dict[str, str]]`, and `inferred_categories` attachment in `src/ctut_rag/tools/registry.py`, plus Rules 3 & 6 in `src/ctut_rag/generation/prompts.py`. Leave `src/ctut_rag/tools/gpa.py` and `src/ctut_rag/api/tools_router.py` untouched.
- [ ] **Step 4: Run tests & ruff to confirm GREEN**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/tools/ tests/generation/ tests/api/ -q; uv run --no-sync ruff check src/ctut_rag/tools/ src/ctut_rag/generation/ tests/tools/ tests/generation/`
- [ ] **Step 5: Commit**
  Run: `git add src/ctut_rag/tools/registry.py src/ctut_rag/generation/prompts.py tests/tools/test_registry.py tests/generation/test_tool_calling.py; git commit -m "feat(tools): add 2-layer GDQP/GDTC guard in run_tool and harden TOOL_SPECS/SYSTEM_PROMPT"`

---

### Task 2: Build Versioned `eval/goldset_v2_dev.jsonl` (`133` `dev` items) & Schema/PII Tests

**Files:**
- Create: `eval/goldset_v2_dev.jsonl`, `tests/eval/test_goldset_v2.py`

- [ ] **Step 1: Write failing test suite** `tests/eval/test_goldset_v2.py` validating:
  - `len == 133`, `100%` `split == "dev"`, `validate_goldset(items, chunks_by_doc=chunks_by_doc) == []`.
  - Exact `112` original `dev` IDs + `21` `dev-v2-01..21`; distribution `38 policy / 39 procedure / 13 multi_turn / 16 calc / 27 out_of_scope` (`OOS >= 20%`).
  - `0` normalized-question overlap with `split="test"` of `eval/goldset.jsonl` (print ONLY count on error, never test question text!).
  - All `gold_refs[].doc_id` have `effective=True` in `data/manifest.csv`.
  - Recursive PII check (phone regex catching `+84`/`(0292)`/`02923 XXX XXX`/`09XX.XXX.XXX` minus allowlist `02923 898 167`/`02923 891 457`, email allowlist `@ctuet.edu.vn`/`@student.ctuet.edu.vn`, ban `ømail`).
  - Exact Python `compute_gpa` check for all `11` `compute_gpa` items (`dev-calc-01..08`, `dev-v2-11..13`).
  - `eval/goldset.jsonl` intact (`160` rows: `112 dev + 48 test`).
- [ ] **Step 2: Run test to verify RED**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/eval/test_goldset_v2.py -q`
- [ ] **Step 3: Build `eval/goldset_v2_dev.jsonl`** (UTF-8 without BOM, `\n`, `ensure_ascii=False`) reading ONLY `split == "dev"` from `eval/goldset.jsonl`, applying the 16 reviewed rows (10 updated: `dev-seed-05/23/38/46`, `dev-seed-01/22`, `dev-var-01`, `dev-seed-25`, `dev-var-15`, `dev-mt-05` PII scrub; 6 kept: `dev-seed-02/10/24/32/34`, `dev-var-07`) and adding `dev-v2-01..21` with `>= 8`-word verbatim quotes / `article` and verified math.
- [ ] **Step 4: Run tests & ruff to confirm GREEN**
  Run: `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/eval/ -q; uv run --no-sync ruff check tests/eval/`
- [ ] **Step 5: Commit**
  Run: `git add eval/goldset_v2_dev.jsonl tests/eval/test_goldset_v2.py; git commit -m "feat(eval): add versioned eval/goldset_v2_dev.jsonl (133 dev items) with schema and PII tests"`

---

### Task 3: Full Offline Verification + Live Retrieval (`v1` & `v2-dev`) + Live Gemini Generate

- [ ] **Step 1:** Verify `PORT_3000/6333/8000 = 0`, `GPU_PKGS = 0`, `git diff --exit-code 8b5e4db -- eval/goldset.jsonl pyproject.toml uv.lock web/`, `ruff check .`, `pytest -q`, `validate_manifest.py`, offline `ci_eval_smoke.py`.
- [ ] **Step 2:** Run retrieval `v1` parity check (`eval/contexts_cum4_v1_check.jsonl`) → confirm `Recall@5 = 0.7931`, `MRR = 0.5751`.
- [ ] **Step 3:** Copy `eval/cache_rewrite_compare_gemini.jsonl` → `eval/cache_rewrite_cum4_v2_gemini.jsonl`, run retrieval `v2-dev` (`eval/contexts_cum4_v2_dev.jsonl`).
- [ ] **Step 4:** Confirm `Settings().gemini_model == "gemini-3.5-flash-lite"` and run live Gemini `--stage generate` (`eval/answers_cum4_v2_gemini.jsonl`, `133` items).
- [ ] **Step 5:** Verify exact `ToolExecution.output` on all `16/16` `calc` items (Layer-1 vs Layer-2 breakdown, zero hallucinated duplicate `attempt=2`), OOS & citation preview, `git status --short` clean (`?? HANDOFF.md` only), then pause for Colab Pro `Qwen4-35B-A3B` scoring.

---

### Task 4: Colab Pro `Qwen4-35B-A3B` Scoring + Blind Spot-Audit (`calc` + non-refused `OOS`)

- [ ] **Step 1:** Connect `colab-mcp`, verify `NVIDIA L4`, run Cells 2–9 (`CTX_SIZE=16384`, Cell 4 clean restore, Cell 9 `4/4`).
- [ ] **Step 2:** Run `--stage score` → `eval/scored_cum4_v2_gemini_by_qwen4.jsonl`, `eval/summary_cum4_v2_gemini_by_qwen4.json`, `eval/score_raw_cum4_v2_qwen4.md`.
- [ ] **Step 3:** Immediately run Cell 12, confirm Cell 4 clean, delete local scratch token, remind user to disconnect Colab runtime.
- [ ] **Step 4:** Run strictly blind spot-audit (`Model="pro"`) covering all `16` `calc` + all non-hard-refused `OOS` items (plus sample knowledge if desired) and verify Gate C4.

---

### Task 5: Reports, Final Verification, Whole-Branch Review (`0/0/0`), `HANDOFF.md` & PR (`CI 3/3`)

- [ ] **Step 1:** Write `eval/reports/cum4_gpa_guard_goldset_v2.md` & append `docs/report.md` §22, commit.
- [ ] **Step 2:** Fresh `ruff check .`, `pytest -q`, `validate_manifest.py`, offline `ci_eval_smoke.py`, `git diff --exit-code`.
- [ ] **Step 3:** Independent whole-branch review (`8b5e4db..HEAD`) → resolve findings until `APPROVED 0/0/0`.
- [ ] **Step 4:** Update untracked `HANDOFF.md`, push branch, open PR, confirm CI `3/3`.
