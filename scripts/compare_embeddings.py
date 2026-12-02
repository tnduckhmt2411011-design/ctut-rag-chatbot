import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any

from ctut_rag.config import Settings
from ctut_rag.ingest.chunker import chunk_document, whitespace_tokens
from ctut_rag.ingest.manifest import load_manifest
from ctut_rag.ingest.models import Chunk, ParsedPage
from ctut_rag.retrieval.embedder import Embedder
from ctut_rag.retrieval.store import VectorStore


def _norm_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).lower().split())


def ref_matches_chunk(ref: dict[str, Any], chunk: Chunk) -> bool:
    """Return True if a chunk belongs to the referenced doc_id and matches article or quote."""
    if chunk.doc_id != ref.get("doc_id"):
        return False
    article = ref.get("article")
    if isinstance(article, str) and article.strip() and chunk.article:
        if _norm_text(article) == _norm_text(chunk.article):
            return True
    quote = ref.get("quote")
    if isinstance(quote, str) and quote.strip():
        if _norm_text(quote) in _norm_text(chunk.text):
            return True
    return False


def recall_at_k(retrieved: list[Chunk], gold_refs: list[dict[str, Any]], k: int) -> float:
    """Return 1.0 if any chunk in top-k matches at least one gold reference, else 0.0."""
    if k < 1 or not gold_refs:
        return 0.0
    for chunk in retrieved[:k]:
        if any(ref_matches_chunk(ref, chunk) for ref in gold_refs):
            return 1.0
    return 0.0


def reciprocal_rank(retrieved: list[Chunk], gold_refs: list[dict[str, Any]]) -> float:
    """Return 1/rank (1-based) of the highest-ranked matching chunk, or 0.0."""
    if not gold_refs:
        return 0.0
    for rank, chunk in enumerate(retrieved, start=1):
        if any(ref_matches_chunk(ref, chunk) for ref in gold_refs):
            return 1.0 / rank
    return 0.0


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Expected integer >= 1, got {value!r}") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError(f"Expected integer >= 1, got {value!r}")
    return parsed


def _load_processed_pages(processed_dir: Path, doc_id: str) -> list[ParsedPage]:
    jp = processed_dir / f"{doc_id}.jsonl"
    if not jp.is_file():
        raise FileNotFoundError(f"Processed JSONL missing for {doc_id}: {jp}")
    pages: list[ParsedPage] = []
    with jp.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            stripped = raw_line.strip()
            if not stripped:
                continue
            record = json.loads(stripped)
            pages.append(
                ParsedPage(
                    page=record.get("page"),
                    text=str(record.get("text", "")),
                    ocr_used=bool(record.get("ocr_used", False)),
                )
            )
    return pages


def _load_eval_items(eval_file: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    with eval_file.open("r", encoding="utf-8") as handle:
        for line_num, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            item = json.loads(stripped)
            if item.get("split") != "dev":
                raise ValueError(
                    f"Only split='dev' allowed in embedding comparison (line {line_num} has "
                    f"split={item.get('split')!r})"
                )
            gold_refs = item.get("gold_refs")
            if not isinstance(gold_refs, list) or not gold_refs:
                raise ValueError(
                    f"Item on line {line_num} must have non-empty gold_refs for retrieval scoring"
                )
            items.append(item)
    if not items:
        raise ValueError(f"No evaluation items found in {eval_file}")
    return items


def _git_short_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except Exception:
        return "unknown"


def _peak_rss_mb() -> float:
    if sys.platform == "win32":
        try:
            pid = os.getpid()
            out = subprocess.check_output(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    f"(Get-Process -Id {pid}).PeakWorkingSet64",
                ],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            return int(out) / (1024 * 1024)
        except Exception:
            return 0.0
    try:
        import resource  # type: ignore[import-not-found]

        return float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) / 1024.0
    except Exception:
        return 0.0


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[idx]


def _run_worker(args: argparse.Namespace) -> dict[str, Any]:
    docs = load_manifest(args.manifest)
    eval_items = _load_eval_items(args.eval_file)
    cache_dir = (
        args.cache_dir if args.cache_dir is not None else args.index_dir / "embed_cache_eval"
    )

    with (
        Embedder(
            model_name=args.model,
            cache_dir=cache_dir,
            batch_size=args.batch_size,
            torch_threads=args.threads,
        ) as embedder,
        VectorStore(":memory:") as store,
    ):
        token_counter = embedder.count_tokens if args.use_model_tokenizer else whitespace_tokens
        all_chunks: list[Chunk] = []
        for doc in docs:
            pages = _load_processed_pages(args.processed_dir, doc.doc_id)
            all_chunks.extend(
                chunk_document(
                    doc,
                    pages,
                    max_tokens=args.max_tokens,
                    overlap_tokens=args.overlap_tokens,
                    count_tokens=token_counter,
                )
            )

        print(
            f"[worker] model={args.model} chunks={len(all_chunks)} "
            f"(effective={sum(1 for c in all_chunks if c.effective)}) "
            f"eval={len(eval_items)} threads={args.threads} batch_size={args.batch_size}",
            flush=True,
        )

        # Warm model weights outside embed timing so encode speed reflects inference only.
        if embedder._encode_fn is None:
            _ = embedder._get_model()

        t_embed = time.monotonic()
        last_reported = 0

        def _log_progress(done: int, total: int) -> None:
            nonlocal last_reported
            if done < total and done - last_reported < 256:
                return
            last_reported = done
            elapsed = max(time.monotonic() - t_embed, 1e-6)
            cps = done / elapsed
            eta_s = (total - done) / cps if cps > 0 else 0.0
            print(
                f"  [{args.model}] {done}/{total} uncached chunks "
                f"({elapsed:.1f}s, {cps:.2f} c/s, ETA {eta_s:.0f}s)",
                flush=True,
            )

        vectors = embedder.embed([c.text for c in all_chunks], on_progress=_log_progress)
        embed_s = time.monotonic() - t_embed
        corpus_hits = embedder.cache_hits
        corpus_misses = embedder.cache_misses
        dim = len(vectors[0]) if vectors else 0
        if corpus_hits > 0 and corpus_misses > 0:
            print(
                f"  Warning: partial cache hit ({corpus_hits} hits, {corpus_misses} misses); "
                "chunks_per_s only reflects uncached batches + cache reads.",
                file=sys.stderr,
                flush=True,
            )

        store.upsert(all_chunks, vectors)

        # Run 1 untimed warmup query before measuring cold query inference latency.
        _ = embedder.embed_query("học phí")

        recall5_scores: list[float] = []
        recall10_scores: list[float] = []
        rr_scores: list[float] = []
        query_ms_list: list[float] = []
        misses: list[dict[str, Any]] = []

        for item in eval_items:
            t_q = time.monotonic()
            qvec = embedder.embed_query(item["question"])
            hits = store.search(qvec, k=10, only_effective=True)
            q_ms = (time.monotonic() - t_q) * 1000.0
            query_ms_list.append(q_ms)

            retrieved_chunks = [h.chunk for h in hits]
            gold_refs = item["gold_refs"]
            r5 = recall_at_k(retrieved_chunks, gold_refs, 5)
            r10 = recall_at_k(retrieved_chunks, gold_refs, 10)
            rr = reciprocal_rank(retrieved_chunks, gold_refs)
            recall5_scores.append(r5)
            recall10_scores.append(r10)
            rr_scores.append(rr)
            if r5 == 0.0:
                misses.append(
                    {
                        "id": item["id"],
                        "question": item["question"],
                        "gold_docs": [r["doc_id"] for r in gold_refs],
                        "top_5_docs": [c.doc_id for c in retrieved_chunks[:5]],
                        "r10": r10,
                    }
                )

        peak_mb = _peak_rss_mb()

    chunks_per_s = round(corpus_misses / max(embed_s, 1e-6), 2) if corpus_misses > 0 else None
    result: dict[str, Any] = {
        "model": args.model,
        "dim": dim,
        "total_chunks": len(all_chunks),
        "effective_chunks": sum(1 for c in all_chunks if c.effective),
        "cache_hits": corpus_hits,
        "cache_misses": corpus_misses,
        "embed_s": round(embed_s, 2),
        "chunks_per_s": chunks_per_s,
        "avg_query_ms": round(sum(query_ms_list) / len(query_ms_list), 2),
        "p95_query_ms": round(_p95(query_ms_list), 2),
        "peak_rss_mb": round(peak_mb, 1),
        "recall_at_5": round(sum(recall5_scores) / len(recall5_scores), 4),
        "recall_at_10": round(sum(recall10_scores) / len(recall10_scores), 4),
        "mrr": round(sum(rr_scores) / len(rr_scores), 4),
        "eval_count": len(eval_items),
        "split": "dev",
        "max_tokens": args.max_tokens,
        "overlap_tokens": args.overlap_tokens,
        "top_k": 10,
        "use_model_tokenizer": bool(args.use_model_tokenizer),
        "git_sha": _git_short_sha(),
        "misses": misses,
    }
    if args.out_json is not None:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    cps_str = f"{chunks_per_s:.2f} c/s" if chunks_per_s is not None else "cached"
    print(
        f"[worker done] {args.model}: R@5={result['recall_at_5']:.4f} "
        f"R@10={result['recall_at_10']:.4f} MRR={result['mrr']:.4f} "
        f"embed={result['embed_s']}s ({cps_str}) "
        f"q={result['avg_query_ms']}/{result['p95_query_ms']}ms RSS={result['peak_rss_mb']}MB",
        flush=True,
    )
    return result


def _format_markdown_table(results: list[dict[str, Any]]) -> str:
    header = (
        "| Model | Dim | Recall@5 | Recall@10 | MRR "
        "| Embed time (s) | Speed (c/s) | Avg query (ms) | p95 query (ms) | Peak RSS (MB) |"
    )
    lines = [
        header,
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        cps_cell = f"{r['chunks_per_s']:.2f}" if r.get("chunks_per_s") is not None else "cached"
        lines.append(
            f"| `{r['model']}` | {r['dim']} | {r['recall_at_5'] * 100:.1f}% | "
            f"{r['recall_at_10'] * 100:.1f}% | {r['mrr']:.4f} | "
            f"{r['embed_s']:.1f} | {cps_cell} | "
            f"{r['avg_query_ms']:.1f} | {r['p95_query_ms']:.1f} | {r['peak_rss_mb']:.0f} |"
        )
    return "\n".join(lines)


def _build_parser(settings: Settings) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Compare embedding models on dev seed queries using isolated subprocesses."
    )
    parser.add_argument(
        "--models",
        nargs="+",
        default=["intfloat/multilingual-e5-small", "intfloat/multilingual-e5-base"],
    )
    parser.add_argument("--manifest", type=Path, default=Path("data/manifest.csv"))
    parser.add_argument("--processed-dir", type=Path, default=Path("data/processed"))
    parser.add_argument("--index-dir", type=Path, default=settings.index_dir)
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=None,
        help="Embedding cache directory for evaluation (defaults to <index-dir>/embed_cache_eval).",
    )
    parser.add_argument("--eval-file", type=Path, default=Path("eval/dev_embed_30.jsonl"))
    parser.add_argument("--max-tokens", type=_positive_int, default=500)
    parser.add_argument("--overlap-tokens", type=int, default=40)
    parser.add_argument("--batch-size", type=_positive_int, default=16)
    parser.add_argument("--threads", type=_positive_int, default=4)
    parser.add_argument("--use-model-tokenizer", action="store_true")
    parser.add_argument("--summary-out", type=Path, default=None)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--model", type=str, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--out-json", type=Path, default=None, help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    settings = Settings()
    args = _build_parser(settings).parse_args(argv)
    if args.overlap_tokens < 0 or args.overlap_tokens >= args.max_tokens:
        print(
            f"Invalid --overlap-tokens={args.overlap_tokens} for --max-tokens={args.max_tokens}",
            file=sys.stderr,
        )
        return 1

    if args.worker:
        if not args.model:
            print("--worker requires --model", file=sys.stderr)
            return 1
        _run_worker(args)
        return 0

    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="ctut_embed_cmp_") as tmp_dir:
        for idx, model_name in enumerate(args.models):
            out_json = Path(tmp_dir) / f"result_{idx}.json"
            cmd = [
                sys.executable,
                str(Path(__file__).resolve()),
                "--worker",
                "--model",
                model_name,
                "--out-json",
                str(out_json),
                "--manifest",
                str(args.manifest),
                "--processed-dir",
                str(args.processed_dir),
                "--index-dir",
                str(args.index_dir),
                "--eval-file",
                str(args.eval_file),
                "--max-tokens",
                str(args.max_tokens),
                "--overlap-tokens",
                str(args.overlap_tokens),
                "--batch-size",
                str(args.batch_size),
                "--threads",
                str(args.threads),
            ]
            if args.cache_dir is not None:
                cmd.extend(["--cache-dir", str(args.cache_dir)])
            if args.use_model_tokenizer:
                cmd.append("--use-model-tokenizer")
            subprocess.run(cmd, check=True)
            results.append(json.loads(out_json.read_text(encoding="utf-8")))

    first = results[0] if results else {}
    tokenizer_label = "model" if args.use_model_tokenizer else "whitespace"
    print(
        f"\n## Embedding Comparison (split={first.get('split', 'dev')!r}, "
        f"max_tokens={args.max_tokens}, overlap_tokens={args.overlap_tokens}, "
        f"top_k={first.get('top_k', 10)}, tokenizer={tokenizer_label}, "
        f"git_sha={first.get('git_sha', 'unknown')})\n"
    )
    print(_format_markdown_table(results))
    if args.summary_out is not None:
        args.summary_out.parent.mkdir(parents=True, exist_ok=True)
        args.summary_out.write_text(
            json.dumps(results, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
