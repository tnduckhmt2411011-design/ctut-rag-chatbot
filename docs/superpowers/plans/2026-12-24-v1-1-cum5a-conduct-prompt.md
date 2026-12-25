# `v1.1` Cụm 5A Implementation Plan

> **For agentic workers:** Follow strict TDD (`RED -> GREEN -> REFACTOR`) and `verification-before-completion`. Every shell command uses Windows PowerShell 5.1 syntax (`;`, `$env:PYTHONUTF8="1"`).

**Goal:** Eliminate the Cụm 4 blind-audit errors (`dev-calc-09/10`, `dev-v2-14`, `dev-calc-08`, `dev-seed-02`) by attaching deterministic config-driven `conduct_classification` and `gpa_classification` at `run_tool("check_scholarship")` and tightening `SYSTEM_PROMPT` Rules 2/3/4/6, verified end-to-end on `eval/goldset_v2_dev.jsonl` (`133` `dev` items) with Colab Pro `L4` `Qwen4-35B-A3B` scoring, blind audit, and `APPROVED 0/0/0` whole-branch review.

**Architecture:** Store the verified 6-level ĐRL scale (QĐ 342/2025 Điều 9 khoản 2) under `scholarship.conduct_classification` in `rules/grading.yaml` with optional backward-compatible validation in `rules.py`. Keep `ScholarshipResult` and `POST /tools/scholarship` untouched; attach `gpa_classification` and `conduct_classification` via all-or-nothing pure helpers at the `run_tool("check_scholarship")` boundary in `registry.py`, and remove external regulation citations from `TOOL_SPECS[1].description`. Tighten `SYSTEM_PROMPT` Rules 2, 3, 4, and 6 generically without overfitting to `dev`.

**Tech Stack:** Python 3.12, `uv`, PyYAML, `Decimal` (`ROUND_HALF_UP`), FastAPI, pytest, Ruff, Gemini (`gemini-3.5-flash-lite`), Colab Pro `NVIDIA L4` (`qwen4-35b-a3b-ud-iq4_xs` via `colab-mcp`).

**Spec:** [2026-12-24-v1-1-cum5a-conduct-prompt-design.md](../specs/2026-12-24-v1-1-cum5a-conduct-prompt-design.md)

## Global Constraints
- Frozen files (`0` diff vs `3a255a8`): `eval/goldset.jsonl`, `eval/goldset_v2_dev.jsonl`, `pyproject.toml`, `uv.lock`, `web/`, `data/manifest.csv`, `src/ctut_rag/tools/gpa.py`, `src/ctut_rag/tools/scholarship.py`, `src/ctut_rag/tools/__init__.py`, `src/ctut_rag/api/tools_router.py`, `eval/judge.py`, `eval/judge_audit.py`.
- `0` GPU packages in `uv.lock`; `0` reads/prints/commits of `.env`, API keys, `HANDOFF.md`, `split="test"`, `data/{raw,processed,index,logs}`, `eval/{contexts,answers_,cache,scored_,summary_,audit_,score_raw_}*`, `.superpowers/`, `web/.next`.
- Preserve `tier_l1_l2_year`, `min_score=0.05`, `112` docs / `7,243` chunks, `payload_schema_version=2`.
- Never convert Colab CU to USD/`$/CU`; never copy staff PII into reports; never mix ID prefixes in shorthand.

## Review Focus
1. `classify_conduct_score()` called with a single malformed row inside a multi-row table (e.g. `(80.5, "Tốt")`) must return `None` instead of skipping and misclassifying `85` as `"Khá"`.
2. `classify_conduct_score()` called with `verified=True` and valid `conduct_source_doc_id` but sentinel `"chưa có trong tài liệu"` in `source_doc_id`, `article`, or `cohort_applicable` must return `None`.
3. `ensure_scholarship_verified()` on `ScholarshipRules(verified=True, conduct_source_doc_id=None, min_semester_credits=0, conduct_classification=[...])` must raise `RuleNotVerifiedError` before structural `ValueError`.
4. `run_tool("check_scholarship")` with `conduct_score=85.0` (whole-number JSON float) must emit `"conduct_classification": "Tốt"`, whereas direct `classify_conduct_score(85.0, rules)` must return `None`.
5. `SYSTEM_PROMPT` Rule 6 must keep the general grounding guard active for **all tools** (`compute_gpa` as well as `check_scholarship`), not narrow it solely to `check_scholarship`.

---

### Task 1: Add verified 6-level `conduct_classification` in `rules/grading.yaml` & `src/ctut_rag/tools/rules.py`

**Files:**
- Modify: `rules/grading.yaml:80-100`, `src/ctut_rag/tools/rules.py`
- Test: `tests/tools/test_scholarship.py`

**Interfaces:**
- Produces: `ScholarshipRules.conduct_classification: list[tuple[int, str]] | None = None`, `_validate_conduct_classification(raw_cls: object, *, context: str, require_floor: bool, expect_mapping: bool) -> list[tuple[int, str]]`.

- [x] **Step 1: Write failing tests** in `tests/tools/test_scholarship.py`: extend `test_official_ctut_scholarship_yaml_verified_against_manifest()` to assert the 6-level list `[(90, "Xuất sắc"), (80, "Tốt"), (65, "Khá"), (50, "Trung bình"), (35, "Yếu"), (0, "Kém")]`; add `test_conduct_classification_yaml_and_manual_validation(tmp_path)` covering omitted/`null`, `verified: false` with `[]`, malformed YAML (`ValueError`), manual `conduct_source_doc_id=None` with `min_semester_credits=0` (`RuleNotVerifiedError`), sentinel `conduct_source_doc_id` (`RuleNotVerifiedError`), and malformed manual sequences (`ValueError`).
- [x] **Step 2: Run targeted pytest to confirm RED:** `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/tools/test_scholarship.py -q`.
- [x] **Step 3: Implement** comment update & `scholarship.conduct_classification` in `rules/grading.yaml`, plus dataclass field, `_validate_conduct_classification()`, `_parse_scholarship_section()` parsing, and `ensure_scholarship_verified()` precedence checks in `src/ctut_rag/tools/rules.py`.
- [x] **Step 4: Verify GREEN & lint:** `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/tools/test_scholarship.py tests/tools/test_gpa.py -q; uv run --no-sync ruff check src/ctut_rag/tools/rules.py tests/tools/test_scholarship.py`.
- [x] **Step 5: Commit:** `git add rules/grading.yaml src/ctut_rag/tools/rules.py tests/tools/test_scholarship.py; git commit -m "feat(rules): add verified 6-level conduct_classification table per QD 342/2025"`.

---

### Task 2: Deterministic `conduct_classification` & `gpa_classification` in `registry.py` + `SYSTEM_PROMPT` Tightening in `prompts.py`

**Files:**
- Modify: `src/ctut_rag/tools/registry.py`, `src/ctut_rag/generation/prompts.py`
- Test: `tests/tools/test_registry.py`, `tests/api/test_tools_endpoints.py`, `tests/generation/test_tool_calling.py`

**Interfaces:**
- Consumes: `ScholarshipRules`, `_is_sentinel`, `_validate_classification`, `_validate_conduct_classification` from `ctut_rag.tools.rules`.
- Produces: `classify_conduct_score(conduct_score: int, rules: GradingRules) -> str | None`, `classify_gpa_score(gpa4: float, rules: GradingRules) -> str | None` in `ctut_rag.tools.registry`; neutral `TOOL_SPECS[1].description`; hardened `SYSTEM_PROMPT` Rules 2/3/4/6.

- [x] **Step 1: Write failing tests** in `tests/tools/test_registry.py` (update line 99 dict expectation, add `TOOL_SPECS[1]` neutral description check banning `"342"`/`"447"`, `classify_conduct_score` boundaries/guards/unsorted/all-or-nothing/4-provenance checks, `classify_gpa_score` boundaries/`ROUND_HALF_UP`/guards/all-or-nothing, `run_tool("check_scholarship")` on all 5 `v2-dev` scholarship inputs + `58` + `85.0` float + `rules.verified=False` + error path), `tests/api/test_tools_endpoints.py` (`POST /tools/scholarship` with `load_rules()` keeps exact keys `{"eligible", "tier", "reasons"}`), and `tests/generation/test_tool_calling.py` (extend `SYSTEM_PROMPT` assertions).
- [x] **Step 2: Run targeted pytest to confirm RED:** `$env:PYTHONUTF8="1"; uv run --no-sync pytest tests/tools/test_registry.py tests/api/test_tools_endpoints.py tests/generation/test_tool_calling.py -q`.
- [x] **Step 3: Implement** `TOOL_SPECS[1]`, `classify_conduct_score()`, `classify_gpa_score()`, `run_tool("check_scholarship")` attachment in `src/ctut_rag/tools/registry.py`, and exact Round-2-audited `SYSTEM_PROMPT` in `src/ctut_rag/generation/prompts.py`.
- [x] **Step 4: Run full offline verification:** `$env:PYTHONUTF8="1"; uv run --no-sync pytest -q; uv run --no-sync ruff check .; uv run --no-sync python scripts/validate_manifest.py` and verify frozen files `0` diff vs `3a255a8`.
- [x] **Step 5: Commit BEFORE eval** (so `header.git_sha` matches cleanly): `git add src/ctut_rag/tools/registry.py src/ctut_rag/generation/prompts.py tests/tools/test_registry.py tests/api/test_tools_endpoints.py tests/generation/test_tool_calling.py; git commit -m "feat(tools,prompts): attach deterministic conduct/gpa classifications in run_tool and harden SYSTEM_PROMPT"`.

---

### Task 3: Retrieval Parity (`v2-dev`) & Live Gemini Generate (`133` items)

- [x] **Step 1:** Check `PORT_3000/6333/8000 = 0` and `Settings().gemini_model == "gemini-3.5-flash-lite"` (without printing `.env` or secrets).
- [x] **Step 2:** Copy `eval/cache_rewrite_cum4_v2_gemini.jsonl` → `eval/cache_rewrite_cum5a_v2_gemini.jsonl`, run `--stage retrieve` (`tier_l1_l2_year`, `GEMINI_MODEL=gemini-3.5-flash-lite`) → `eval/contexts_cum5a_v2_dev.jsonl`, verify `Recall@5 == 0.8113 (86/106)` & `MRR == 0.5890`.
- [x] **Step 3:** Run `--stage generate` (`--backend gemini --enable-tools --min-score 0.05 --max-rpm 10`) → `eval/answers_cum5a_v2_gemini.jsonl`. *(Followed by `5A.1` `914efca` pre-Colab catch & `5A.2` `aea6df6`.)*
- [x] **Step 4:** Programmatically verify `133` rows, `0` empty answers, `0` `<think>`, `16/16` `calc` `ToolExecution.output` (`11/11` `compute_gpa` + `5/5` `check_scholarship` with exact `(eligible, tier, gpa_classification, conduct_classification)`), and inspect `dev-calc-08`, `dev-calc-09..12`, `dev-v2-14`, `dev-seed-02`.

---

### Task 4: Colab Pro `L4` `Qwen4-35B-A3B` Scoring & Blind Audit (`Model="pro"`)

- [x] **Step 1:** Connect `colab-mcp`, verify `NVIDIA L4` + `High-RAM` (pause for user switch if CPU), inject temp token outside repo into Cell 4, restore Cell 4 clean immediately, verify Cell 6 `3/3` & Cell 9 `4/4`.
- [x] **Step 2:** Run `--stage score` (`--judge openai_compat`) → `eval/scored_cum5a_v2_gemini_by_qwen4.jsonl` / `eval/scored_cum5a2_v2_gemini_by_qwen4.jsonl` & summaries.
- [x] **Step 3:** Immediately run Cell 12, verify Cell 4 clean, delete temp token (`TOK_EXISTS=False`), remind user to disconnect runtime.
- [x] **Step 4:** Before reading `faithful` labels, export blind audit JSONL & `.md` (10 blind keys + `oos_honest_soft_refusal: null`), run independent `research` subagent (`Model="pro"`) blind grading, score via `eval/judge_audit.py --score`, and record Gate C5A results (`5A` → `5A.2`).

---

### Task 5: Reports, Final Verification, Whole-Branch Review (`APPROVED 0/0/0`), `HANDOFF.md` & PR (`CI 3/3`)

- [x] **Step 1:** Write `eval/reports/cum5a_conduct_prompt.md` and append `docs/report.md` §23; commit.
- [x] **Step 2:** Fresh `PORT_3000/6333/8000 = 0`, `0` GPU pkgs, frozen-file `git diff --exit-code 3a255a8`, `ruff check .`, `pytest -q`, `validate_manifest.py`, offline `scripts/ci_eval_smoke.py`.
- [x] **Step 3:** Spawn independent `research` subagent (`Model="pro"`) to review `git diff 3a255a8..HEAD`; fix any findings via TDD until **`APPROVED 0/0/0`**.
- [ ] **Step 4:** Update untracked `HANDOFF.md`, confirm `git status --short` is only `?? HANDOFF.md`, push branch, open PR via `& "C:\Program Files\GitHub CLI\gh.exe" pr create --body-file`, confirm CI `3/3` green.
