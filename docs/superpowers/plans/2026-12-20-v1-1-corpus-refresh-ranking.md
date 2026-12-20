# `v1.1` (Cụm 2): Corpus Refresh, 2-Layer `doc_tier` Ranking & UI Freshness Badges Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver `v1.1` Cụm 2 end-to-end: backward-compatible `doc_tier`/`superseded_by` metadata + Qdrant sync validation, 2-layer ranking de-noising (`HybridRetriever` weighted RRF + diversity caps + opt-in `CrossEncoderReranker` raw-sigmoid-preserving tie-break), UI freshness badges in `SourceList`/`CitationDrawer`, an unconfounded 4-milestone `dev-112` A/B benchmark, and a controlled 0-PII 2026 corpus refresh.

**Architecture:** Extend `Document` and `Chunk` with backward-compatible `doc_tier`/`superseded_by` (plus manifest-only `source_note` on `Document`), guard Qdrant payloads against silent staleness via `chunks_sha256` + `payload_schema_version=2` + `.qdrant_sync.json`, add authority-weighted RRF with overflow backfill before `CrossEncoderReranker` (preserving raw sigmoid scores for `min_score=0.05`), and propagate freshness metadata cleanly through `Source` → `SourceResponse` → `SourceItem`. Evaluate ranking changes first on the untouched 102-doc index (`Mốc B0`/`C0` vs `Mốc A`), then ingest 10 clean 2026 docs, rebuild the index, and verify `Mốc B1` with a transparent corpus-transition breakdown.

**Tech Stack:** Python `>=3.12,<3.13`, `uv`, `pytest`, `ruff`, `pydantic`, `fastapi`, `qdrant-client`, `rank-bm25`, `pymupdf`, `tesserocr`, Next.js 15 / React 19 / TypeScript 5.7, Node 24 `node --test`, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-20-v1-1-corpus-refresh-ranking-design.md`

## Global Constraints
- Python `>=3.12,<3.13`; **`0` new Python/npm packages** and **`0` GPU packages (`nvidia-`/`triton`/`cuda-`)** in `uv.lock`.
- Windows PowerShell 5.1 syntax: use `;` (never `&&`/`||`), `$env:PYTHONUTF8="1"`, and here-strings `@' ... '@ | python -m uv run --no-sync python -` for inline Python.
- Hardware safety (`16 GB` RAM CPU-only): verify `PORT_3000/6333/8000 = 0` and no process locking `data/index/qdrant` before rebuilding the index or running `pytest`/eval.
- Sealed test & data hygiene: **`0` read/run/tuning on `split="test"` (`48` items)**; keep `eval/goldset.jsonl` frozen; `0` PII in corpus or git repo.
- Never read, print, stage, or commit `.env`, API keys, `HANDOFF.md`, `data/{raw,processed,index,logs}`, `eval/{contexts,answers_,cache}*.jsonl`, `.superpowers/`, or `web/.next`.
- Frontend & CSS: **`0` hardcoded colors outside `web/src/app/tokens.css`**; conversations live in **`sessionStorage`** (`ctut.conversations.v1`, never `localStorage`); preserve `.sr-only` scroll containment and `>= 45px` mobile tap targets; run **`npm run build` AFTER `npx playwright test`**, followed by **`npx tsc --noEmit`**.
- Keep `src/ctut_rag/ingest/parsers.py::parse_html()` untouched (flatten URLs into visible text inside the 3 new HTML files instead).
- Independent review must reach `0` Critical / `0` Important before opening a PR on branch `feat/v1-1-corpus-refresh-ranking`.

## Review Focus
1. **Stale Qdrant volume with unchanged chunk count after metadata-only update (`effective`/`doc_tier`/`superseded_by`):** `restore_index()` must detect `.qdrant_sync.json` / schema mismatch and re-upsert from `embed_cache` (`0` re-encode) instead of silently serving stale Qdrant payloads that override fresh `chunks.jsonl` in `rrf_fuse` (pinned in **Task 1**).
2. **All-report or single-doc query under diversity caps (`max_report_chunks=2`, `max_chunks_per_doc=4`):** `rrf_fuse` must backfill from `overflow` in weighted score order rather than returning truncated or empty results (pinned in **Task 2**).
3. **Layer 2 tie-break distorting `min_score=0.05` refusal threshold or breaking strict `_StubReranker` signatures:** `RetrievedChunk.score` stays exact raw sigmoid, and callers must NOT pass Layer 2 kwargs to `CrossEncoderReranker(...)` when Layer 2 is disabled (pinned in **Task 2 & Task 3**).
4. **Legacy `sessionStorage` conversations or corrupted/impossible ISO dates (`"2025-02-31"`, unknown `freshness`, whitespace `superseded_by`) on narrow `320px` mobile screens:** `sourceFreshness.ts` rejects invalid dates/tags cleanly, renders `null` badge for legacy items, and `.source-chip` wraps cleanly without crushing `.source-title` to `0px` (pinned in **Task 4**).
5. **OCR-corrupted student list (`"Mã SV"` header or alphanumeric MSSV `CT210099` without `"MSSV"` text) or Google Drive HTML interstitial returned on PDF download:** automated independent-OR PII detector + magic-byte `%PDF-` / image-header guard rejects bad files before touching `data/manifest.csv` (pinned in **Task 6**).

---

## File Map

- **Task 1 (Schema, Manifest, Index Sync, Validation):** `src/ctut_rag/ingest/{models.py,manifest.py,chunker.py}`, `src/ctut_rag/retrieval/{_serde.py,store.py,index_io.py}`, `scripts/{validate_manifest.py,build_index.py,crawl_ctut.py}` + corresponding `tests/`.
- **Task 2 (2-Layer Ranking & Prompt Metadata):** `src/ctut_rag/retrieval/{hybrid.py,reranker.py}`, `src/ctut_rag/generation/prompts.py` + `tests/retrieval/{test_hybrid.py,test_reranker.py}`, `tests/generation/test_pipeline.py`.
- **Task 3 (API Freshness Contract & Eval Harness):** `src/ctut_rag/generation/pipeline.py`, `src/ctut_rag/api/{schemas.py,main.py}`, `eval/run_eval.py` + `tests/generation/test_pipeline.py`, `tests/api/{test_chat_endpoint.py,test_stream.py}`, `tests/eval/test_run_eval_stages.py`.
- **Task 4 (Frontend Freshness Badges):** `web/src/lib/{types.ts,sourceFreshness.ts}`, `web/src/components/{SourceList.tsx,CitationDrawer.tsx}`, `web/src/styles/{chat.css,citations.css}`, `web/tests/{sourceFreshness.test.ts,chat.spec.ts,shell.spec.ts}`.
- **Task 5 (Pre-Refresh Ranking A/B):** Gitignored `eval/contexts_cum2_ab_{b0,c0}.jsonl`; optional Layer 2 wiring in `api/main.py`, `eval/run_eval.py`, and 3 `_StubReranker` stubs (`test_chat_endpoint.py:501`, `test_health.py:124`, `test_run_eval_stages.py:1460`) only if `Mốc C0` passes gate.
- **Task 6 (2026 Corpus Refresh & Index Rebuild):** Gitignored `data/raw/...`, `data/processed/...`, `data/index/...`; tracked `data/manifest.csv` (12 columns).
- **Task 7 (Post-Refresh `Mốc B1`, Smoke Checks, Reports & Final Gate):** `eval/reports/corpus_refresh_ab.md`, `docs/report.md` §20; gitignored `eval/contexts_cum2_ab_b1.jsonl`.

---

### Task 1: Schema, Manifest, Chunker, Serde, Index Sync & Manifest Validation

**Files:**
- Modify: `src/ctut_rag/ingest/models.py:1-43`
- Modify: `src/ctut_rag/ingest/manifest.py:8-113`
- Modify: `src/ctut_rag/ingest/chunker.py:671-686`
- Modify: `src/ctut_rag/retrieval/_serde.py:54-85`
- Modify: `src/ctut_rag/retrieval/store.py:187-200`
- Modify: `src/ctut_rag/retrieval/index_io.py:92-128`
- Modify: `scripts/validate_manifest.py:35-108`
- Modify: `scripts/build_index.py:170-191`
- Modify: `scripts/crawl_ctut.py:424-434, 833-853`
- Test: `tests/ingest/test_manifest.py`, `tests/ingest/test_chunker.py`, `tests/retrieval/test_index_io.py`, `tests/retrieval/test_store.py`, `tests/test_validate_manifest.py`, `tests/test_crawl_ctut.py`

**Interfaces:**
- Consumes: existing `Document`, `Chunk`, `VectorStore`, `Embedder`, `load_manifest`, `validate_manifest`.
- Produces:
  - `ctut_rag.ingest.models`: `DocTier = Literal["primary", "handbook", "report"]`, `VALID_DOC_TIERS`, `FreshnessTag = Literal["current", "handbook", "reference", "aging"]`, `is_superseded(superseded_by: str | None) -> bool`, `infer_doc_tier(doc_id: str, title: str = "", doc_type: str | None = None) -> DocTier`, `compute_freshness(doc_tier: DocTier, issued_date: date | None, superseded_by: str | None = None, *, current_min_year: int = 2025) -> FreshnessTag`.
  - `Document` trailing optional fields: `doc_tier: DocTier = "primary"`, `superseded_by: str | None = None`, `source_note: str | None = None`.
  - `Chunk` trailing optional fields: `doc_type: str | None = None`, `doc_tier: DocTier = "primary"`, `superseded_by: str | None = None`.
  - `VectorStore.sample_payload(self) -> dict[str, Any] | None`.
  - `ctut_rag.retrieval.index_io`: `PAYLOAD_SCHEMA_VERSION = 2`, `QDRANT_SYNC_FILENAME = ".qdrant_sync.json"`, `REQUIRED_V1_1_PAYLOAD_KEYS = ("doc_type", "doc_tier", "superseded_by")`, `compute_file_sha256(path: Path) -> str`, `write_qdrant_sync(index_dir: Path, chunks_sha256: str) -> None`.

- [ ] **Step 1: Create feature branch `feat/v1-1-corpus-refresh-ranking` from clean `main` (`03e9beb`)**

```powershell
git checkout -b feat/v1-1-corpus-refresh-ranking
```
Expected: Switched to a new branch `'feat/v1-1-corpus-refresh-ranking'`.

- [ ] **Step 2: Write failing tests across `tests/ingest/test_manifest.py`, `tests/ingest/test_chunker.py`, `tests/retrieval/test_store.py`, `tests/retrieval/test_index_io.py`, `tests/test_validate_manifest.py`, and `tests/test_crawl_ctut.py`**

Add tests pinning:
- `test_infer_doc_tier_and_is_superseded_and_compute_freshness`:
  - `infer_doc_tier("ctdt-bao-cao-tu-danh-gia-cntt")` == `"report"`, `infer_doc_tier("x", "Báo cáo thường niên 2024")` == `"report"`, `infer_doc_tier("qc-so-tay-sinh-vien-ctut-2023")` == `"handbook"`, `infer_doc_tier("x", "Sổ tay sinh viên 2026")` == `"handbook"`, `infer_doc_tier("qc-336")` == `"primary"`.
  - `is_superseded(None)` is `False`, `is_superseded("   ")` is `False`, `is_superseded("doc-new")` is `True`.
  - `compute_freshness("report", date(2026, 1, 1), "doc-new")` == `"reference"` (report beats superseded); `compute_freshness("handbook", date(2023, 4, 26), "doc-2026")` == `"aging"` (superseded beats handbook); `compute_freshness("handbook", date(2026, 6, 12), None)` == `"handbook"`; `compute_freshness("primary", date(2024, 12, 2), None)` == `"aging"`; `compute_freshness("primary", date(2025, 4, 3), "   ")` == `"current"`.
- `test_manifest_optional_v1_1_columns_fallback_and_validation`:
  - 7-column legacy CSV infers `doc_tier` via `infer_doc_tier`, leaves `superseded_by=None`, `source_note=None`.
  - 12-column CSV parses `doc_tier` (case-insensitive trimmed), `superseded_by`, and quoted `source_note` containing commas.
  - Invalid `doc_tier="blog"` raises `ManifestError` citing row number.
- `test_chunker_copies_doc_type_tier_and_superseded_by`: asserts all 3 fields copied from `Document` to every `Chunk`.
- `test_record_to_chunk_legacy_fallback_and_roundtrip`: missing `"doc_tier"` infers from `doc_id`/`title`; invalid `"doc_tier"` or non-string raises `ValueError`; full roundtrip preserves `"doc_type"`, `"doc_tier"`, `"superseded_by"`.
- `test_vector_store_sample_payload`: returns `None` on empty collection and dict containing `"doc_type"`, `"doc_tier"`, `"superseded_by"` after `upsert`.
- `test_restore_index_reupserts_on_metadata_only_change_without_reencoding` *(Review Focus #1)*:
  - Build warm `embed_cache`, upsert `chunks` with `superseded_by=None`, write `chunks.jsonl` + `.qdrant_sync.json`.
  - Mutate `chunks[0]` to `superseded_by="new-doc"` (same text, same count, same dim), rewrite `chunks.jsonl` ONLY (stale Qdrant + stale `.qdrant_sync.json`).
  - Call `restore_index(store, index_dir, forbid_encode_embedder)` → asserts `encode` called `0` times, Qdrant point payload now has `superseded_by="new-doc"`, and `.qdrant_sync.json` matches the new `chunks_sha256`.
  - Also test legacy Qdrant point missing `"doc_tier"` key triggers re-upsert cleanly with `0` encode calls.
- `test_validate_manifest_superseded_by_rules`:
  - Rejects whitespace-only `"   "` and untrimmed `" doc-1 "` on programmatic `Document`.
  - Rejects self-reference `A -> A`, missing target `A -> missing`, 2-node cycle `A -> B -> A`, effective doc pointing to `effective=False` target, and invalid `doc_tier`.
  - Accepts shared-sink DAG (`qd-731 -> qd-425` and `qd-46 -> qd-425`, no cycle false positive) and duplicate `doc_id` does not overwrite `docs_by_id`.
- `test_write_manifest_csv_preserves_12_columns_and_commas`: roundtrips `doc_tier`, `superseded_by`, and comma-containing `source_note` via `load_manifest`.

- [ ] **Step 3: Run targeted tests to verify they fail**

```powershell
$env:PYTHONUTF8="1"
python -m uv run --no-sync pytest tests/ingest/test_manifest.py tests/ingest/test_chunker.py tests/retrieval/test_store.py tests/retrieval/test_index_io.py tests/test_validate_manifest.py tests/test_crawl_ctut.py -q
```
Expected: FAIL (missing symbols/fields).

- [ ] **Step 4: Implement minimal changes across the 9 files**

- `src/ctut_rag/ingest/models.py`: add `DocTier`, `VALID_DOC_TIERS`, `FreshnessTag`, `is_superseded`, `infer_doc_tier` (using Unicode NFD accent-folding + `đ`→`d` matching `bm25.py`, checking `bao-cao-tu-danh-gia`/`bao-cao-thuong-nien` → `"report"`, `so-tay-sinh-vien` → `"handbook"`, else `"primary"`), `compute_freshness`, and trailing fields on `Document` (`doc_tier`, `superseded_by`, `source_note`) and `Chunk` (`doc_type`, `doc_tier`, `superseded_by`).
- `src/ctut_rag/ingest/manifest.py`: parse optional `doc_tier` (fallback `infer_doc_tier` when absent/blank; validate in `VALID_DOC_TIERS`), `superseded_by`, `source_note` (keep `REQUIRED_COLUMNS` unchanged at 7).
- `src/ctut_rag/ingest/chunker.py`: pass `doc_type=doc.doc_type`, `doc_tier=doc.doc_tier`, `superseded_by=doc.superseded_by` when constructing `Chunk`.
- `src/ctut_rag/retrieval/_serde.py`: write/read `"doc_type"`, `"doc_tier"` (fallback `infer_doc_tier` if omitted or `None`; raise `ValueError` on non-str or invalid tier), `"superseded_by"`.
- `src/ctut_rag/retrieval/store.py`: add `VectorStore.sample_payload() -> dict[str, Any] | None` using `scroll(limit=1, with_payload=True, with_vectors=False)`.
- `src/ctut_rag/retrieval/index_io.py`: add `PAYLOAD_SCHEMA_VERSION = 2`, `QDRANT_SYNC_FILENAME = ".qdrant_sync.json"`, `REQUIRED_V1_1_PAYLOAD_KEYS`, `compute_file_sha256(path)`, `write_qdrant_sync(index_dir, chunks_sha256)`. Update `restore_index()` so when `existing == len(chunks) and dim_matches`, it ALSO requires (a) `sample_payload()` containing all `REQUIRED_V1_1_PAYLOAD_KEYS`, and (b) for non-`:memory:` stores, matching `.qdrant_sync.json` (`chunks_sha256` & `payload_schema_version == 2`); otherwise reset, re-upsert from `embed_cache`, and rewrite `.qdrant_sync.json` (for non-`:memory:` stores).
- `scripts/build_index.py`: record `"payload_schema_version": PAYLOAD_SCHEMA_VERSION` and `"chunks_sha256": compute_file_sha256(args.index_dir / "chunks.jsonl")` in `index_meta.json`, and call `write_qdrant_sync(...)` after `write_chunks(...)` & successful upsert.
- `scripts/validate_manifest.py`: validate `doc.doc_tier in VALID_DOC_TIERS`, guard `docs_by_id` against duplicate IDs, reject blank/untrimmed `doc.superseded_by`, self-supersede, missing target, cycles (3-color DFS), and `doc.effective and not target.effective`.
- `scripts/crawl_ctut.py`: extend `_MANIFEST_FIELDS` and `write_manifest_csv` to all 12 columns.

- [ ] **Step 5: Run targeted tests and `ruff check .` to verify pass**

```powershell
$env:PYTHONUTF8="1"
python -m uv run --no-sync pytest tests/ingest/test_manifest.py tests/ingest/test_chunker.py tests/retrieval/test_store.py tests/retrieval/test_index_io.py tests/test_validate_manifest.py tests/test_crawl_ctut.py -q; python -m uv run --no-sync ruff check src/ctut_rag/ingest src/ctut_rag/retrieval/_serde.py src/ctut_rag/retrieval/store.py src/ctut_rag/retrieval/index_io.py scripts/validate_manifest.py scripts/build_index.py scripts/crawl_ctut.py
```
Expected: All PASS, `ruff` 0 errors.

- [ ] **Step 6: Commit Task 1**

```powershell
git add src/ctut_rag/ingest/models.py src/ctut_rag/ingest/manifest.py src/ctut_rag/ingest/chunker.py src/ctut_rag/retrieval/_serde.py src/ctut_rag/retrieval/store.py src/ctut_rag/retrieval/index_io.py scripts/validate_manifest.py scripts/build_index.py scripts/crawl_ctut.py tests/ingest/test_manifest.py tests/ingest/test_chunker.py tests/retrieval/test_store.py tests/retrieval/test_index_io.py tests/test_validate_manifest.py tests/test_crawl_ctut.py
git commit -m "feat(schema): add doc_tier/superseded_by metadata and Qdrant sync guard"
```

---

### Task 2: 2-Layer Ranking De-Noising & Prompt Metadata

**Files:**
- Modify: `src/ctut_rag/retrieval/hybrid.py:1-105`
- Modify: `src/ctut_rag/retrieval/reranker.py:56-165`
- Modify: `src/ctut_rag/generation/prompts.py:50-65`
- Test: `tests/retrieval/test_hybrid.py`, `tests/retrieval/test_reranker.py`, `tests/generation/test_pipeline.py`

**Interfaces:**
- Consumes: `Chunk.doc_tier`, `Chunk.superseded_by`, `is_superseded` from Task 1.
- Produces:
  - `ctut_rag.retrieval.hybrid`: `DEFAULT_TIER_WEIGHTS = {"primary": 1.0, "handbook": 0.85, "report": 0.35}`, `DEFAULT_SUPERSEDED_WEIGHT = 0.75`, `rrf_fuse(rankings, k=60, top_n=None, *, tier_weights=None, superseded_weight=1.0, max_report_chunks=None, max_chunks_per_doc=None) -> list[RetrievedChunk]`, `HybridRetriever(dense, bm25, *, rrf_k=60, only_effective=True, candidate_multiplier=6, min_pool_k=80, tier_weights=DEFAULT_TIER_WEIGHTS, superseded_weight=DEFAULT_SUPERSEDED_WEIGHT, max_report_chunks=2, max_chunks_per_doc=4)`.
  - `ctut_rag.retrieval.reranker`: `DEFAULT_RERANK_TIER_ORDERING = {"primary": 1.0, "handbook": 0.95, "report": 0.80}`, `DEFAULT_RERANK_SUPERSEDED_ORDERING = 0.90`, `CrossEncoderReranker(..., tier_ordering_weights=None, superseded_ordering_weight=1.0)`.
  - `ctut_rag.generation.prompts.format_chunk_block(item)` appending concise tags for `"report"`, `"handbook"`, and `is_superseded(chunk.superseded_by)` while leaving current `"primary"` output byte-identical.

- [ ] **Step 1: Write failing tests in `tests/retrieval/test_hybrid.py`, `tests/retrieval/test_reranker.py`, and `tests/generation/test_pipeline.py`**

Pin:
- `test_rrf_fuse_tier_and_superseded_weights_and_validation`: primary (`1.0`) outranks handbook (`0.85`) outranks report (`0.35`); `is_superseded("new-doc")` applies `superseded_weight`; whitespace `superseded_by="   "` is NOT penalized; rejects `bool`, `NaN`, `Inf`, `<= 0`, `> 1.0` weights and `< 1` caps; `tier_weights=None, superseded_weight=1.0` preserves raw RRF scores.
- `test_rrf_fuse_diversity_caps_and_overflow_backfill` *(Review Focus #2)*: with `max_report_chunks=2, max_chunks_per_doc=4`, 6 report chunks + 2 primary chunks return 2 primary + 2 report first, then backfill remaining 2 slots from `overflow` in weighted score order (0 dropped results).
- `test_hybrid_retriever_min_pool_k_and_exact_report_cap`: verifies `dense.retrieve` and `bm25.search` receive `k=max(k * 6, 80, k)` by default; `min_pool_k=0` disables floor; explicit `max_report_chunks=3` at `k=5` is NOT silently clamped down to `1`; rejects negative/bool `min_pool_k`.
- `test_reranker_tier_ordering_preserves_raw_sigmoid_scores` *(Review Focus #3)*: primary (logit `1.0`) vs report (logit `1.2`) under `DEFAULT_RERANK_TIER_ORDERING` reorders primary ahead of report while keeping exact `_sigmoid(1.0)` and `_sigmoid(1.2)` in `RetrievedChunk.score`; whitespace `superseded_by="   "` is NOT penalized; default `None` leaves raw sigmoid ordering untouched; rejects invalid weights outside `(0.0, 1.0]`.
- `test_format_chunk_block_metadata_tags`: current `primary` chunk output matches legacy format byte-identically; `report` appends `"Loại: Báo cáo tham khảo"`; `handbook` appends `"Loại: Sổ tay sinh viên"`; `is_superseded("new")` appends `"Lưu ý: Văn bản tham khảo cũ (đã có bản cập nhật mới hơn)"`; whitespace `superseded_by="  "` appends nothing.

- [ ] **Step 2: Run targeted tests to verify they fail**

```powershell
$env:PYTHONUTF8="1"
python -m uv run --no-sync pytest tests/retrieval/test_hybrid.py tests/retrieval/test_reranker.py tests/generation/test_pipeline.py -q
```
Expected: FAIL (`TypeError` for unexpected keyword args / missing constants / missing prompt tags).

- [ ] **Step 3: Implement minimal changes in `hybrid.py`, `reranker.py`, and `prompts.py`**

Share a small finite-weight validator helper (or local `_validate_unit_weight` in each module without over-abstracting) rejecting `bool`, non-number, non-finite, `<= 0.0`, `> 1.0`. Use `is_superseded(chunk.superseded_by)` from `ctut_rag.ingest.models` in all 3 files. Keep `CrossEncoderReranker` sort key `-(raw_sigmoid * ordering_w), idx` and stored `score = raw_sigmoid`. Keep `HybridRetriever.max_report_chunks` exact (no `k // 4` clamping).

- [ ] **Step 4: Run targeted tests and `ruff check`**

```powershell
$env:PYTHONUTF8="1"
python -m uv run --no-sync pytest tests/retrieval/test_hybrid.py tests/retrieval/test_reranker.py tests/generation/test_pipeline.py -q; python -m uv run --no-sync ruff check src/ctut_rag/retrieval/hybrid.py src/ctut_rag/retrieval/reranker.py src/ctut_rag/generation/prompts.py
```
Expected: All PASS, `ruff` 0 errors.

- [ ] **Step 5: Commit Task 2**

```powershell
git add src/ctut_rag/retrieval/hybrid.py src/ctut_rag/retrieval/reranker.py src/ctut_rag/generation/prompts.py tests/retrieval/test_hybrid.py tests/retrieval/test_reranker.py tests/generation/test_pipeline.py
git commit -m "feat(retrieval): add 2-layer doc_tier ranking de-noising and prompt tags"
```

---

### Task 3: API Freshness Contract & Eval Ranking Profile / Pre-LLM Refusal Harness

**Files:**
- Modify: `src/ctut_rag/generation/pipeline.py:107-118, 223-233`
- Modify: `src/ctut_rag/api/schemas.py:51-61`
- Modify: `src/ctut_rag/api/main.py:205-218`
- Modify: `eval/run_eval.py:520-820, 1184-1215, 1342-1490, 1700-1863`
- Test: `tests/generation/test_pipeline.py`, `tests/api/test_chat_endpoint.py`, `tests/api/test_stream.py`, `tests/eval/test_run_eval_stages.py`

**Interfaces:**
- Consumes: `DocTier`, `FreshnessTag`, `compute_freshness`, `is_superseded` (Task 1); `HybridRetriever`, `CrossEncoderReranker`, `DEFAULT_RERANK_TIER_ORDERING`, `DEFAULT_RERANK_SUPERSEDED_ORDERING` (Task 2); `restore_index`, `compute_file_sha256` (Task 1).
- Produces:
  - `Source` (`pipeline.py`) & `SourceResponse` (`schemas.py`) trailing optional fields: `issued_date: str | None = None`, `doc_type: str | None = None`, `doc_tier: DocTier = "primary"`, `freshness: FreshnessTag = "current"`, `superseded_by: str | None = None`.
  - `eval.run_eval.RANKING_PROFILES = ("raw_rrf", "tier_l1", "tier_l1_l2")`.
  - `eval.run_eval.evaluate_pre_llm_refusal(rows: Sequence[Mapping[str, Any]], *, min_score: float = 0.05, top_k: int = 5, rules_loaded: bool = True) -> dict[str, Any]` returning `{"total", "tp", "tn", "fp", "fn", "refusal_accuracy", "oos_recall", "fp_rate"}`.
  - CLI `--ranking-profile {raw_rrf,tier_l1,tier_l1_l2}` (default `"tier_l1"`, applied when `retriever_mode == "hybrid"` and ignored for `"dense"`; `"raw_rrf"` constructs `HybridRetriever(..., min_pool_k=0, candidate_multiplier=2, tier_weights=None, superseded_weight=1.0, max_report_chunks=None, max_chunks_per_doc=None)`).
  - Retrieve stage calls `restore_index(store, active_index_dir, embedder)` when `active_retriever is None` and `(active_index_dir / "chunks.jsonl").is_file()`.
  - Retrieve, generate, and score stages persist/validate `ranking_profile` and `index_chunks_sha256` on resume (skipping check only when a legacy row omits the key).

- [ ] **Step 1: Write failing tests in `tests/generation/test_pipeline.py`, `tests/api/test_chat_endpoint.py`, `tests/api/test_stream.py`, and `tests/eval/test_run_eval_stages.py`**

Pin:
- `test_chunk_to_source_populates_freshness_fields`: verifies ISO `issued_date`, `doc_type`, `doc_tier`, `freshness`, `superseded_by` on `Source` produced by `RagPipeline.answer()`.
- Update `tests/api/test_chat_endpoint.py::test_chat_endpoint_returns_schema` (line 128) to assert all 12 keys on each `source` dict; add assertion on `test_stream.py` that SSE `sources` event includes the 5 new fields; test `_to_source_responses` with a minimal legacy object lacking those attributes uses safe defaults.
- `test_run_retrieve_stage_ranking_profiles_and_resume_guard` *(Review Focus #3)*:
  - `--ranking-profile tier_l1` does **NOT** pass `tier_ordering_weights`/`superseded_ordering_weight` to `CrossEncoderReranker(...)` (keeps strict `_StubReranker` at line 1460 passing).
  - `--ranking-profile raw_rrf` disables weights, caps, and `min_pool_k=80` floor.
  - Resuming a `contexts.jsonl` with mismatched `ranking_profile` or mismatched `index_chunks_sha256` raises `ValueError`; resuming a legacy row lacking those keys succeeds.
- `test_evaluate_pre_llm_refusal_mirrors_pipeline_prepare_turn`: tests `is_prompt_injection`, `personal_lookup`, `out_of_scope` → refused; `chitchat` and `calc` (`rules_loaded=True`) → allowed; regular query with `max_finite_score < 0.05` on `retrieved_chunks[:5]` → refused; empty `retrieved_chunks` → refused (unless `calc` with `rules_loaded=True`).

- [ ] **Step 2: Run targeted tests to verify they fail**

```powershell
$env:PYTHONUTF8="1"
python -m uv run --no-sync pytest tests/generation/test_pipeline.py tests/api/test_chat_endpoint.py tests/api/test_stream.py tests/eval/test_run_eval_stages.py -q
```
Expected: FAIL on missing `Source`/`SourceResponse` fields and missing `ranking_profile` / `evaluate_pre_llm_refusal`.

- [ ] **Step 3: Implement minimal changes in `pipeline.py`, `api/schemas.py`, `api/main.py`, and `eval/run_eval.py`**

- Forward all 5 fields in `_chunk_to_source()` and `_to_source_responses()` (using `getattr(src, ..., default)` in `_to_source_responses()`).
- In `eval/run_eval.py`: add `ranking_profile: str = "tier_l1"` to `run_retrieve_stage`, construct `HybridRetriever` per profile, pass `tier_ordering_weights=DEFAULT_RERANK_TIER_ORDERING, superseded_ordering_weight=DEFAULT_RERANK_SUPERSEDED_ORDERING` to `CrossEncoderReranker` **only** when `ranking_profile == "tier_l1_l2"`, call `restore_index(store, active_index_dir, embedder)` before hybrid search when `active_retriever is None` and `chunks.jsonl` exists, persist `ranking_profile` & `index_chunks_sha256` in retrieved rows (and forward the 5 new `Source` fields into `answers_*.jsonl` at lines 1184–1195), validate both on resume in retrieve/generate/score stages when present, add `evaluate_pre_llm_refusal(...)`, and expose `--ranking-profile` in `main()`.

- [ ] **Step 4: Run targeted tests and `ruff check`**

```powershell
$env:PYTHONUTF8="1"
python -m uv run --no-sync pytest tests/generation/test_pipeline.py tests/api/test_chat_endpoint.py tests/api/test_stream.py tests/api/test_health.py tests/eval/test_run_eval_stages.py -q; python -m uv run --no-sync ruff check src/ctut_rag/generation/pipeline.py src/ctut_rag/api/schemas.py src/ctut_rag/api/main.py eval/run_eval.py
```
Expected: All PASS (including untouched `test_health.py`), `ruff` 0 errors.

- [ ] **Step 5: Commit Task 3**

```powershell
git add src/ctut_rag/generation/pipeline.py src/ctut_rag/api/schemas.py src/ctut_rag/api/main.py eval/run_eval.py tests/generation/test_pipeline.py tests/api/test_chat_endpoint.py tests/api/test_stream.py tests/eval/test_run_eval_stages.py
git commit -m "feat(api,eval): expose freshness metadata, ranking profiles, and pre-LLM refusal gate"
```

---

### Task 4: Frontend Freshness Badges, Responsive Layout & WCAG Contrast (`web/`)

**Files:**
- Create: `web/src/lib/sourceFreshness.ts`
- Create: `web/tests/sourceFreshness.test.ts`
- Modify: `web/src/lib/types.ts:3-11`
- Modify: `web/src/components/SourceList.tsx:21-51`
- Modify: `web/src/components/CitationDrawer.tsx:111-160`
- Modify: `web/src/styles/chat.css:244-318, 733-738`
- Modify: `web/src/styles/citations.css:116-147`
- Modify: `web/tests/chat.spec.ts`
- Modify: `web/tests/shell.spec.ts:59-70`

**Interfaces:**
- Consumes: `SourceResponse` JSON fields from Task 3 (`issued_date`, `doc_type`, `doc_tier`, `freshness`, `superseded_by`).
- Produces:
  - `SourceItem` optional fields (`issued_date?: string | null`, `doc_type?: string | null`, `doc_tier?: "primary" | "handbook" | "report" | null`, `freshness?: "current" | "handbook" | "reference" | "aging" | null`, `superseded_by?: string | null`).
  - `web/src/lib/sourceFreshness.ts` (relative `import type { SourceItem } from "./types"`, erasable TS syntax for Node 24):
    - `SourceFreshnessTone = "pass" | "info" | "neutral" | "warn"`
    - `SourceFreshnessMeta = { chipLabel: string; drawerLabel: string; tone: SourceFreshnessTone; formattedDate: string | null; supersededNotice: string | null }`
    - `extractYear(isoDate?: string | null): string | null`
    - `formatIssuedDateVi(isoDate?: string | null): string | null`
    - `getSourceFreshnessMeta(src: SourceItem): SourceFreshnessMeta | null`

- [ ] **Step 1: Write failing unit tests in `web/tests/sourceFreshness.test.ts` (using `createRequire` matching `web/tests/conversations.test.ts`)**

Pin *(Review Focus #4)*:
- All 4 freshness states with and without year: `current` → `Hiện hành 2026` / `Hiện hành (2026)` (`pass`); `handbook` → `Sổ tay 2026` / `Sổ tay sinh viên (2026)` (`info`); `reference` → `Báo cáo 2025` / `Báo cáo tham khảo (2025)` (`neutral`); `aging` without `superseded_by` → `Cũ 2021` / `Văn bản cũ (2021)` (`warn`); `aging` with `superseded_by: "qd-425"` → `Bản cũ 2025` / `Tham khảo cũ (2025)` (`warn`) + exact `supersededNotice`.
- Whitespace `superseded_by: "   "` treated as not superseded.
- Invalid dates rejected cleanly: `"2025-99-99"`, `"2025-02-31"`, `"2025-02-31foo"`, `""`, `null` → `extractYear` & `formatIssuedDateVi` return `null`.
- Valid date `"2026-07-09"` → `formatIssuedDateVi` returns `"09/07/2026"`.
- Legacy `SourceItem` missing `freshness` or carrying unknown `"expired"` → `getSourceFreshnessMeta` returns `null`.

- [ ] **Step 2: Run Node 24 test to verify failure**

```powershell
Set-Location web; node --test tests/*.test.ts; Set-Location ..
```
Expected: FAIL (cannot find `../src/lib/sourceFreshness.ts`).

- [ ] **Step 3: Implement `sourceFreshness.ts`, update `types.ts`, `SourceList.tsx`, `CitationDrawer.tsx`, `chat.css`, `citations.css`, `chat.spec.ts`, and `shell.spec.ts`**

- Strictly reuse existing CSS variables in `web/src/app/tokens.css` (**`0` hardcoded hex/rgb/hsl colors**).
  - `.source-freshness-pass`: `--color-pass`, `--color-pass-bg`, `--color-pass-border`.
  - `.source-freshness-info`: `--color-primary`, `--color-info-bg`, `--color-info-border`.
  - `.source-freshness-neutral`: `--color-muted`, `--color-surface-alt`, `--color-border-strong`.
  - `.source-freshness-warn`: `--color-accent-ink`, `--color-warn-bg`, `--color-warn-border`.
- `SourceList.tsx`: render `.source-freshness` after `.source-badge` and before `.source-title` only when `meta !== null`.
- `chat.css`: desktop `.source-chip` stays 1-line `height: 32px` with `.source-freshness { flex-shrink: 0 }`; inside `@media (max-width: 767px)`, allow `.source-chip { flex-wrap: wrap; border-radius: var(--radius-md); row-gap: 4px; min-height: 45px; }` and `.source-title { flex: 1 1 120px; }` so `320px` mobile never crushes the title to `0px`.
- `CitationDrawer.tsx` & `citations.css`: wrap `.source-badge` + optional freshness badge in `<div className="modal-badge-row">` (`display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2)`); append `<span className="meta-pill">Ban hành: {meta.formattedDate}</span>` when valid; render `<div className="modal-superseded-note" role="note">{meta.supersededNotice}</div>` when non-null.
- `web/tests/shell.spec.ts`: append `["primary", "info-bg"]`, `["muted", "surface-alt"]`, `["accent-ink", "warn-bg"]` to `contrast_ratios_meet_wcag_aa_in_both_themes`.
- `web/tests/chat.spec.ts`: add e2e test rendering all 4 badge tones + `dialog.getByRole("note")` superseded notice + legacy `sessionStorage` item without `freshness` + `320px` mobile check verifying `.source-title` width `> 0` and no horizontal overflow (`scrollWidth <= clientWidth`).

- [ ] **Step 4: Run web unit tests, Playwright e2e, CSS color audit, `npm run build` AFTER Playwright, and `npx tsc --noEmit`**

```powershell
Set-Location web
node --test tests/*.test.ts
npx playwright test
npm run build
npx tsc --noEmit
Set-Location ..
```
Also run color-literal audit across `web/src` (excluding `web/src/app/tokens.css`):
```powershell
$env:PYTHONUTF8="1"
@'
from pathlib import Path
import re
pat = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgb|rgba|hsl|hsla)\s*\(")
hits = []
for p in sorted(Path("web/src").rglob("*")):
    if not p.is_file() or p.as_posix() == "web/src/app/tokens.css" or p.suffix not in {".css", ".ts", ".tsx"}:
        continue
    for i, ln in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if pat.search(ln):
            hits.append(f"{p.as_posix()}:{i}: {ln.strip()}")
print(f"Hardcoded colors outside tokens.css: {len(hits)}")
assert not hits, "\n".join(hits)
'@ | python -m uv run --no-sync python -
```
Expected: All PASS, `0` hardcoded colors outside `tokens.css`, `npm run build` AFTER `npx playwright test`, `npx tsc --noEmit` 0 errors.

- [ ] **Step 5: Commit Task 4**

```powershell
git add web/src/lib/types.ts web/src/lib/sourceFreshness.ts web/src/components/SourceList.tsx web/src/components/CitationDrawer.tsx web/src/styles/chat.css web/src/styles/citations.css web/tests/sourceFreshness.test.ts web/tests/chat.spec.ts web/tests/shell.spec.ts
git commit -m "feat(web): add source freshness badges, superseded notice, and mobile wrap"
```

---

### Task 5: Unconfounded Pre-Refresh Ranking A/B (`Mốc B0` & `Mốc C0` vs `Mốc A` on `dev-112`)

**Files:**
- Conditional modify (ONLY if `Mốc C0` passes Layer 2 gate vs `Mốc B0`): `src/ctut_rag/api/main.py:343-352`, `eval/run_eval.py` default hybrid reranker kwargs, `tests/api/test_chat_endpoint.py:501`, `tests/api/test_health.py:124`, `tests/eval/test_run_eval_stages.py:1460`.
- Outputs (gitignored): `eval/contexts_cum2_ab_b0.jsonl`, `eval/contexts_cum2_ab_c0.jsonl`.

**Interfaces:**
- Consumes: `eval.run_eval --ranking-profile {tier_l1,tier_l1_l2}`, `evaluate_pre_llm_refusal` (Task 3), existing 102-doc `data/index/` (untouched!), `eval/cache_rewrite_compare_gemini.jsonl`, `eval/contexts_compare_dev.jsonl` (`Mốc A`).
- Produces: Winning ranking profile decision (`"tier_l1"` or `"tier_l1_l2"`) and exact verified metrics for Task 7's report.

- [ ] **Step 1: Verify ports `3000/6333/8000 = 0` and run `Mốc B0` (`tier_l1`) & `Mốc C0` (`tier_l1_l2`) sequentially on the untouched 102-doc index (`split="dev"` ONLY)**

```powershell
$env:PYTHONUTF8="1"
foreach ($port in 3000,6333,8000) {
  $n = (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Measure-Object).Count
  Write-Host "PORT_$port=$n"
}
python -m uv run --no-sync python -m eval.run_eval --stage retrieve --split dev `
  --retriever-mode hybrid --rerank-model cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 `
  --rerank-candidates 15 --enable-rewrite --rewrite-backend gemini `
  --rewrite-cache eval/cache_rewrite_compare_gemini.jsonl `
  --ranking-profile tier_l1 --output eval/contexts_cum2_ab_b0.jsonl
python -m uv run --no-sync python -m eval.run_eval --stage retrieve --split dev `
  --retriever-mode hybrid --rerank-model cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 `
  --rerank-candidates 15 --enable-rewrite --rewrite-backend gemini `
  --rewrite-cache eval/cache_rewrite_compare_gemini.jsonl `
  --ranking-profile tier_l1_l2 --output eval/contexts_cum2_ab_c0.jsonl
```
Expected: Both exit `0` with `112` rows each, zero `split="test"` reads, and `restore_index` auto-re-upserts v1.1 schema keys cleanly from `embed_cache` on the first run (`0` re-encoding).

- [ ] **Step 2: Compare `Mốc A`, `Mốc B0`, and `Mốc C0` metrics**

Run Python script computing `evaluate_retrieval` overall / `policy` / `procedure` / `multi_turn` (`Recall@5`, `MRR`) and `evaluate_pre_llm_refusal(..., min_score=0.05, top_k=5)` for `eval/contexts_compare_dev.jsonl`, `eval/contexts_cum2_ab_b0.jsonl`, and `eval/contexts_cum2_ab_c0.jsonl`. Verify the winning profile meets the §6.3 unconfounded ranking gate:
- `Recall@5 >= 82.0%` (baseline `72.4%`)
- `policy Recall@5 >= 80.0%` (baseline `69.7%`)
- `MRR > 0.549`
- `pre-LLM refusal_accuracy >= 87.5%` (baseline `87.50%`) and `FP <= 9.2%` (`<= 8/87`).

- [ ] **Step 3: Apply Layer 2 decision gate**

- If `Mốc C0 >= Mốc B0` on `Recall@5`, `MRR`, `oos_recall`, AND `fp_rate <= Mốc B0`:
  - Wire `tier_ordering_weights=DEFAULT_RERANK_TIER_ORDERING, superseded_ordering_weight=DEFAULT_RERANK_SUPERSEDED_ORDERING` into `src/ctut_rag/api/main.py` and default `tier_l1_l2` in `eval/run_eval.py`.
  - Update `_StubReranker.__init__` in `tests/api/test_chat_endpoint.py:501`, `tests/api/test_health.py:124`, and `tests/eval/test_run_eval_stages.py:1460` to accept the 2 optional keyword-only args.
  - Run `python -m uv run --no-sync pytest -q; python -m uv run --no-sync ruff check .` and commit `"feat(retrieval): enable layer-2 reranker tie-break after B0/C0 gate"`.
- Otherwise: keep `tier_ordering_weights=None` default (`tier_l1` wins), leave the 3 stubs untouched, and note the decision for Task 7's report.

---

### Task 6: Controlled 2026 Corpus Acquisition, PII Gate, Manifest Audit & Index Rebuild

**Files:**
- Modify: `data/manifest.csv` (12 columns, RFC-4180 quoting)
- Local gitignored artifacts: `data/raw/...`, `data/processed/...`, `data/index/...`

**Interfaces:**
- Consumes: `scripts/crawl_ctut.py::_SafeRedirectHandler`, `_PII_AND_NOISE_KEYWORDS`, `MAX_ATTACHMENT_BYTES`, `src/ctut_rag/_redaction.py::_PHONE_RE`, `scripts/parse_corpus.py`, `scripts/validate_manifest.py`, `scripts/build_index.py`.
- Produces: Validated 12-column `data/manifest.csv` (`<= 112` rows) + clean rebuilt `data/index/` with `.qdrant_sync.json` (`payload_schema_version=2`).

- [ ] **Step 1: Copy the 3 verified clean local files from `C:\Users\LENOVO\Downloads\RAG CTUT`**

Copy into `data/raw/...` with exact target paths from Spec §5.2.B (#2 `tt-thong-bao-777-tb-dhktcn-cap-giay-xac-nhan-sv-2026.pdf`, #4 `hb-cong-van-468-lh-hoc-bong-saigonchildren-nu-sinh-2026.pdf`, #5 `tt-bieu-mau-don-de-nghi-xoa-ten-sinh-vien-ctut.docx`). Do **NOT** touch the 5 SHA-256 duplicates, `CV 8284`, `Danh Sach Vinh danh - In bảng.pdf`, `332-cv-btgtu-...`, or `thungo-...`.

- [ ] **Step 2: Extract `Sổ tay sinh viên 2026` (doc #1, 25 pages) via `browser` subagent (`Model: "flash"`)**

Inspect `https://www.canva.com/design/DAHK6rUqPUc/jQ6MmrvG3HKa6khUg2KVzg/view?utm_content=DAHK6rUqPUc&utm_campaign=designshare&utm_medium=link2&utm_source=uniquelinks&utlId=ha1a5937d65#1` page-by-page extracting ONLY the active slide DOM text + link `href`s (no off-screen adjacent slide text, no Canva chrome `"Trang X/25"`). Save via Python using `html.escape()`, semantic `<h1>/<h2>/<p>/<li>`, no `<script>`/`<iframe>`, and flattened visible URLs (`<a href="URL">Label</a> (URL)` when label lacks URL).
- **Fallback/skip:** if login/CAPTCHA blocks viewing or `< 20/25` pages extract cleanly, **skip doc #1**, leave `qc-so-tay-sinh-vien-ctut-2023.superseded_by` blank, and record the exact reason for Task 7's report.

- [ ] **Step 3: Safe-fetch the 6 public CTUT web/Drive docs (#3, #6, #7, #8, #9, #10)**

Use a one-off scratch script in `<Artifact Directory Path>/scratch/` reusing `crawl_ctut._SafeRedirectHandler`, strict host allowlist (`*.ctuet.edu.vn`, `drive.google.com`, `drive.usercontent.google.com`, `lh3.googleusercontent.com`), `MAX_ATTACHMENT_BYTES`, and magic-byte validation (`%PDF-` for PDFs; JPEG `\xff\xd8\xff` / PNG `\x89PNG\r\n\x1a\n` / WebP `RIFF....WEBP` before assembling PDF via `pymupdf`):
- #3 (`dang-ky-xac-nhan-online`): WP REST API content saved as clean HTML with flattened visible URLs.
- #6 (`2026-1034-tb-tiepnhan-hoso-quytainang-an.pdf`): direct download from `phongctct.ctuet.edu.vn`.
- #7 (Tuần SHCD 2026–2027): Drive PDF `1u0QdXKB7vVWQr6eXZ-x6bhkDf8n62WFN`; fallback assemble the 9 `lh3.googleusercontent.com` post images into a 9-page PDF.
- #8 (Tra cứu BHYT): assemble the 2 `lh3.googleusercontent.com` post images into a 2-page PDF.
- #9 (Kế hoạch năm học 2026–2027): Drive PDF `1gZCJSCl6xq7t37ucpHKv_BPhuFz07Vnd`; skip if non-PDF/blocked and record reason.
- #10 (`NewsID=1526`): extract main article body + flattened Google Form URL (strip `pdaotao` nav/sidebar/survey table).

- [ ] **Step 4: Parse/OCR ONLY new docs via a scratch subset manifest (deleting any stale `data/processed/<doc_id>.jsonl` first)**

Write a temporary manifest containing only the new 2026 docs to `<Artifact Directory Path>/scratch/manifest_new_2026.csv`, delete any stale `data/processed/<new_doc_id>.jsonl`, and run:
```powershell
$env:PYTHONUTF8="1"
python -m uv run --no-sync python scripts/parse_corpus.py --manifest "<Artifact Directory Path>\scratch\manifest_new_2026.csv" --no-resume
```
Verify OCR quality on #8 (`>= 80` meaningful chars; else drop doc #8 and record reason).

- [ ] **Step 5: Run automated independent-OR PII gate + 100% manual text preview** *(Review Focus #5)*

Run scratch script scanning every newly parsed `data/processed/<doc_id>.jsonl` after Unicode NFC + accent-folding:
1. Title/content match against `crawl_ctut._PII_AND_NOISE_KEYWORDS` or table headers (`ma sv`, `ma so sv`, `mssv`, `ma sinh vien`, `ma so sinh vien`, `cccd`, `cmnd`, `danh sach sinh vien`, `danh sach vinh danh`, `danh sach tot nghiep`).
2. Standalone student-ID density: `>= 5` distinct `\b(?:[A-Z]{1,4})?(?:1[6-9]|2[0-9])\d{5,8}\b` (without requiring header); OR `>= 1` match alongside any ID/DOB header.
3. `@student.ctuet.edu.vn`, personal emails (`@gmail.com`, `@yahoo.com`, ...), 12-digit CCCD (`\b0\d{11}\b`), `_PHONE_RE`, or `>= 5` DOB matches (`\b\d{2}/\d{2}/(?:199\d|200\d)\b`).
- Verify the detector itself first against a synthetic `"Mã SV | CT210099"` fixture to confirm it catches alphanumeric/abbreviated headers!
- Manually inspect text previews of **100%** of newly ingested docs (allowlist ONLY publicly published CTUT staff contacts on pages 3–4 of `Sổ tay 2026` & official office lines). Reject any doc with student PII.

- [ ] **Step 6: Update `data/manifest.csv` (12 columns) and validate**

Write `data/manifest.csv` using `csv.DictWriter` with all 12 columns (`doc_id,title,doc_type,source_url,issued_date,effective,path,cohort_from,cohort_to,doc_tier,superseded_by,source_note`):
- 11 `report`, 2 `handbook` (or 1 if #1 skipped), remainder `primary`.
- Set `effective=false` ONLY on `ctdt-chuong-trinh-dao-tao-httt-cac-nam-4` and `hp-huong-dan-thuc-hien-mien-giam-hoc-phi-theo-nghi`.
- Set `issued_date="2026-05-20"` for doc #5 (never `.docx` `core_properties`).
- Set the 6 `superseded_by` links per Spec §5.2.C (`hp-quyet-dinh-731...` & `46...` → `425...`; `qc-so-tay-sinh-vien-ctut-2023` → `2026` **only if #1 succeeded**; `hp-nghi-dinh...` → `1375...`; `tt-quy-trinh-cap-giay-xac-nhan-sinh-vien` → `tt-thong-bao-cap-giay-xac-nhan-online-ctut-2026`; `hb-ho-tro-tiep-suc...` → `hb-thong-bao-1034...` **only if #6 succeeded**). Keep `QĐ 400 (2021)` `superseded_by=""`.
- Run:
```powershell
$env:PYTHONUTF8="1"
python -m uv run --no-sync python scripts/validate_manifest.py
```
Expected: `Manifest OK: <N> documents validated (<M> effective).`, exit `0`.

- [ ] **Step 7: Clean stale `bm25_tokens.json`, rebuild index reusing `embed_cache`, and commit `data/manifest.csv`**

```powershell
$env:PYTHONUTF8="1"
Remove-Item -Path "data/index/bm25_tokens.json" -ErrorAction SilentlyContinue
python -m uv run --no-sync python scripts/build_index.py
git add data/manifest.csv
git commit -m "chore(corpus): refresh 2026 CTUT docs, set doc_tier and superseded_by"
```
Expected: `Index built:` with high `cache_hits`, `0` errors, `.qdrant_sync.json` created.

---

### Task 7: Post-Refresh `Mốc B1` Evaluation, 2026 Smoke Checks, Reports & Final Verification

**Files:**
- Create: `eval/reports/corpus_refresh_ab.md`
- Modify: `docs/report.md` (append §20)
- Output (gitignored): `eval/contexts_cum2_ab_b1.jsonl`

**Interfaces:**
- Consumes: rebuilt 2026 `data/index/` (Task 6), winning ranking profile from Task 5, `eval/contexts_compare_dev.jsonl`, `eval/contexts_cum2_ab_{b0,c0}.jsonl`, `evaluate_pre_llm_refusal`.
- Produces: Complete 4-milestone A/B report + corpus-transition breakdown + smoke check results + §20 update in `docs/report.md`.

- [ ] **Step 1: Run `Mốc B1` on rebuilt 2026 index (`split="dev"` ONLY)**

```powershell
$env:PYTHONUTF8="1"
python -m uv run --no-sync python -m eval.run_eval --stage retrieve --split dev `
  --retriever-mode hybrid --rerank-model cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 `
  --rerank-candidates 15 --enable-rewrite --rewrite-backend gemini `
  --rewrite-cache eval/cache_rewrite_compare_gemini.jsonl `
  --ranking-profile <WINNING_PROFILE> --output eval/contexts_cum2_ab_b1.jsonl
```
Expected: Exit `0`, `112` rows, `0` touch on `split="test"`.

- [ ] **Step 2: Compute full 4-milestone metrics, corpus-transition breakdown, and 2026 smoke checks**

Run scratch analysis script (`split="dev"` ONLY):
- Table comparing `Mốc A`, `Mốc B0`, `Mốc C0`, `Mốc B1` (`Recall@5`, `policy Recall@5`, `procedure Recall@5`, `MRR`, `pre-LLM refusal_accuracy`, `OOS true-refusal recall`, `FP`).
- Separate breakdown on `Mốc B1`: (a) the `20` genuinely-OOS items vs the `3–5` newly covered 2026 items (`dev-seed-23`, `dev-seed-38`, `dev-seed-46`, `dev-seed-02`/`03`), and (b) audit of the `9` superseded-only `dev` items reporting `Effective-Equivalent Recall@5` alongside strict frozen `Recall@5`.
- Verify all §6.3 acceptance thresholds (`Effective-Equivalent Recall@5 >= 82.0%`, genuinely-OOS recall non-regression vs `Mốc A`, `FP <= 10.0%`).
- Run 6 targeted retrieval smoke queries (NVQS/vay vốn `QĐ 29/2025`, học bổng Saigonchildren, đơn đề nghị xóa tên, Quỹ An Giang 2026–2027, kế hoạch năm học / Tuần SHCD 2026–2027, bảng điểm online) + 2 tuition comparison queries (`2025–2026` vs `2026–2027`, confirming `QĐ 425` ranks ahead for general 2026–2027 tuition and `QĐ 731`/`QĐ 46` surface with `freshness="aging"` when specifically asked for 2025–2026).

- [ ] **Step 3: Write `eval/reports/corpus_refresh_ab.md` and append `docs/report.md` §20**

Document: triage summary of all 12 `Downloads\RAG CTUT` files, new 2026 docs ingested (plus any skipped docs and reasons), `manifest.csv` audit (`effective=false` + `superseded_by` + `doc_tier` counts), PII gate confirmation, full 4-milestone A/B table, Layer 2 gate decision, corpus-transition breakdown, smoke check results, and UI freshness badges.

- [ ] **Step 4: Run complete final verification suite**

```powershell
$env:PYTHONUTF8="1"
python -m uv run --no-sync pytest -q
python -m uv run --no-sync ruff check .
python -m uv run --no-sync python scripts/validate_manifest.py
Set-Location web
node --test tests/*.test.ts
npx playwright test
npm run build
npx tsc --noEmit
Set-Location ..
```
Verify:
- `uv.lock` has `0` `nvidia-`/`triton`/`cuda-` packages and zero new packages vs `03e9beb`.
- `0` hardcoded colors outside `web/src/app/tokens.css`.
- `PORT_3000/6333/8000 = 0`.
- `git status --short` contains zero forbidden/gitignored files (`.env`, `HANDOFF.md`, `data/{raw,processed,index,logs}`, `eval/{contexts,answers_,cache}*.jsonl`, `.superpowers/`, `web/.next`).

- [ ] **Step 5: Commit Task 7 reports**

```powershell
git add eval/reports/corpus_refresh_ab.md docs/report.md
git commit -m "docs(eval): add v1.1 Cum 2 4-milestone A/B report and section 20"
```
Then dispatch independent whole-branch review (`0` Critical / `0` Important) before opening PR.
