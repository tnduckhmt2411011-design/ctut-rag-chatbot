import argparse
import json
import sys
import time
from pathlib import Path

from ctut_rag.config import Settings
from ctut_rag.ingest.chunker import chunk_document, whitespace_tokens
from ctut_rag.ingest.manifest import ManifestError, load_manifest
from ctut_rag.ingest.models import Chunk, ParsedPage
from ctut_rag.retrieval.embedder import Embedder
from ctut_rag.retrieval.index_io import (
    PAYLOAD_SCHEMA_VERSION,
    compute_file_sha256,
    write_chunks,
    write_index_meta,
    write_qdrant_sync,
)
from ctut_rag.retrieval.store import VectorStore


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Expected positive integer >= 1, got {value!r}") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError(f"Expected positive integer >= 1, got {value!r}")
    return parsed


def _make_embedder(
    model_name: str,
    cache_dir: Path,
    *,
    batch_size: int = 16,
    torch_threads: int | None = None,
) -> Embedder:
    return Embedder(
        model_name=model_name,
        cache_dir=cache_dir,
        batch_size=batch_size,
        torch_threads=torch_threads,
    )


def _load_processed_pages(processed_dir: Path, doc_id: str) -> list[ParsedPage]:
    jp = processed_dir / f"{doc_id}.jsonl"
    if not jp.is_file():
        raise FileNotFoundError(f"Processed JSONL missing for {doc_id}: {jp}")

    pages: list[ParsedPage] = []
    with jp.open("r", encoding="utf-8") as handle:
        for line_num, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                record = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON in {jp}:{line_num}: {exc}") from exc
            if not isinstance(record, dict):
                raise ValueError(f"Expected JSON object in {jp}:{line_num}")
            pages.append(
                ParsedPage(
                    page=record.get("page"),
                    text=str(record.get("text", "")),
                    ocr_used=bool(record.get("ocr_used", False)),
                )
            )
    return pages


def _resolve_qdrant_url(args: argparse.Namespace, settings: Settings) -> str:
    if args.qdrant_url is not None:
        return str(args.qdrant_url)
    if args.index_dir != settings.index_dir:
        return str(args.index_dir / "qdrant")
    return settings.qdrant_url


def _build_parser(settings: Settings) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Chunk processed CTUT corpus, embed with disk cache, and build Qdrant index."
    )
    parser.add_argument("--manifest", type=Path, default=Path("data/manifest.csv"))
    parser.add_argument("--processed-dir", type=Path, default=Path("data/processed"))
    parser.add_argument("--index-dir", type=Path, default=settings.index_dir)
    parser.add_argument(
        "--qdrant-url",
        type=str,
        default=None,
        help="Qdrant URL or path (defaults to settings.qdrant_url or <index-dir>/qdrant).",
    )
    parser.add_argument("--model", type=str, default=settings.embed_model)
    parser.add_argument("--max-tokens", type=_positive_int, default=300)
    parser.add_argument("--overlap-tokens", type=int, default=40)
    parser.add_argument("--batch-size", type=_positive_int, default=16)
    parser.add_argument("--threads", type=_positive_int, default=4)
    parser.add_argument(
        "--use-model-tokenizer",
        action="store_true",
        help="Use the embedding model tokenizer instead of whitespace token counting.",
    )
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

    try:
        docs = load_manifest(args.manifest)
    except ManifestError as exc:
        print(f"Manifest error: {exc}", file=sys.stderr)
        return 1

    t0 = time.monotonic()
    cache_dir = args.index_dir / "embed_cache"
    qdrant_url = _resolve_qdrant_url(args, settings)
    all_chunks: list[Chunk] = []

    try:
        with _make_embedder(
            args.model,
            cache_dir=cache_dir,
            batch_size=args.batch_size,
            torch_threads=args.threads,
        ) as embedder:
            token_counter = embedder.count_tokens if args.use_model_tokenizer else whitespace_tokens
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

            if not all_chunks:
                print(
                    "Error: corpus produced 0 chunks; refusing to overwrite existing index.",
                    file=sys.stderr,
                )
                return 1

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
                    f"  Embedding {done}/{total} uncached chunks "
                    f"({elapsed:.1f}s elapsed, {cps:.2f} chunks/s, ETA {eta_s:.0f}s)",
                    flush=True,
                )

            vectors = embedder.embed([c.text for c in all_chunks], on_progress=_log_progress)
            embed_s = time.monotonic() - t_embed

            with VectorStore(qdrant_url) as store:
                t_upsert = time.monotonic()
                store.reset()
                store.upsert(all_chunks, vectors)
                upsert_s = time.monotonic() - t_upsert
                store_count = store.count()

            write_chunks(all_chunks, args.index_dir)
            chunks_sha256 = compute_file_sha256(args.index_dir / "chunks.jsonl")
            write_qdrant_sync(args.index_dir, chunks_sha256)
            dim = len(vectors[0]) if vectors else 0
            write_index_meta(
                {
                    "embed_model": args.model,
                    "dim": dim,
                    "chunk_count": len(all_chunks),
                    "effective_chunks": sum(1 for c in all_chunks if c.effective),
                    "max_tokens": args.max_tokens,
                    "overlap_tokens": args.overlap_tokens,
                    "use_model_tokenizer": bool(args.use_model_tokenizer),
                    "payload_schema_version": PAYLOAD_SCHEMA_VERSION,
                    "chunks_sha256": chunks_sha256,
                },
                args.index_dir,
            )
            total_s = time.monotonic() - t0
            print(
                f"Index built: docs={len(docs)}, chunks={len(all_chunks)}, "
                f"store_count={store_count}, model={args.model}, dim={dim}, "
                f"cache_hits={embedder.cache_hits}, cache_misses={embedder.cache_misses}, "
                f"embed_s={embed_s:.2f}s, upsert_s={upsert_s:.2f}s, total_s={total_s:.2f}s"
            )
    except (FileNotFoundError, ValueError) as exc:
        print(f"Build error: {exc}", file=sys.stderr)
        return 1
    except (RuntimeError, OSError) as exc:
        print(
            f"Storage/lock error opening Qdrant ({qdrant_url}): {exc}. "
            "On Windows, stop any running uvicorn/process using this index first.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
