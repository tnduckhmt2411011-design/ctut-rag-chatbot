import argparse
import json
import sys
import threading
import time
from contextlib import ExitStack
from pathlib import Path

import pymupdf

from ctut_rag.ingest.manifest import ManifestError, load_manifest
from ctut_rag.ingest.models import Document, ParsedPage
from ctut_rag.ingest.ocr import NeedsOcrError, OcrEngine, TesseractOcrEngine
from ctut_rag.ingest.parsers import _looks_like_garbled_ocr_layer, parse_document


class _CountingOcrEngine:
    def __init__(self, inner: OcrEngine) -> None:
        self._inner = inner
        self._lock = threading.Lock()
        self.calls = 0

    def recognize(self, image_bytes: bytes) -> str:
        with self._lock:
            self.calls += 1
        return self._inner.recognize(image_bytes)


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError(f"Expected positive integer >= 1, got {value!r}")
    return parsed


def _write_jsonl(out_path: Path, doc_id: str, pages: list[ParsedPage], ocr_used: bool) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".jsonl.tmp")
    try:
        with tmp_path.open("w", encoding="utf-8", newline="\n") as handle:
            for page in pages:
                record = {
                    "doc_id": doc_id,
                    "page": page.page,
                    "text": page.text,
                    "ocr_used": ocr_used,
                }
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        tmp_path.replace(out_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _count_scanned_pages_in_pdf(path: Path, min_chars: int = 30) -> int:
    with pymupdf.open(path) as pdf:
        if len(pdf) == 0:
            return 0
        texts = [" ".join(page.get_text("text").split()) for page in pdf]
        total_chars = sum(len(t) for t in texts)
        return sum(
            1
            for page, text in zip(pdf, texts, strict=True)
            if (
                len(text) < min_chars
                and (len(page.get_images()) > 0 or total_chars < min_chars)
            )
            or (len(page.get_images()) > 0 and _looks_like_garbled_ocr_layer(text))
        )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Parse CTUT corpus documents from data/manifest.csv into data/processed/."
    )
    parser.add_argument("--manifest", type=Path, default=Path("data/manifest.csv"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/processed"))
    parser.add_argument(
        "--no-ocr",
        action="store_true",
        help="Parse digital docs only and report scanned PDF/page counts without running OCR.",
    )
    parser.add_argument(
        "--resume",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Skip documents whose non-empty output JSONL already exists (default: True).",
    )
    parser.add_argument("--only-effective", action="store_true")
    parser.add_argument("--dpi", type=_positive_int, default=200)
    parser.add_argument("--workers", type=_positive_int, default=6)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        docs: list[Document] = load_manifest(args.manifest)
    except ManifestError as exc:
        print(f"Manifest error: {exc}", file=sys.stderr)
        return 1

    if args.only_effective:
        docs = [doc for doc in docs if doc.effective]

    args.output_dir.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    parsed_count = 0
    skipped_existing = 0
    ocr_doc_count = 0
    ocr_page_count = 0
    needs_ocr_docs: list[tuple[str, int]] = []
    failures: list[tuple[str, str]] = []

    with ExitStack() as stack:
        engine: _CountingOcrEngine | None = None
        if not args.no_ocr:
            raw_engine = stack.enter_context(TesseractOcrEngine(lang="vie"))
            engine = _CountingOcrEngine(raw_engine)

        for idx, doc in enumerate(docs, start=1):
            out_path = args.output_dir / f"{doc.doc_id}.jsonl"
            if args.resume and out_path.is_file() and out_path.stat().st_size > 0:
                skipped_existing += 1
                first_line = out_path.read_text(encoding="utf-8", errors="replace").splitlines()[0]
                try:
                    meta = json.loads(first_line)
                    if meta.get("ocr_used"):
                        ocr_doc_count += 1
                except json.JSONDecodeError:
                    pass
                continue

            calls_before = engine.calls if engine is not None else 0
            doc_start = time.monotonic()
            try:
                pages = parse_document(
                    doc,
                    ocr_engine=engine,
                    ocr_dpi=args.dpi,
                    ocr_workers=args.workers,
                )
            except NeedsOcrError:
                scanned_pages = _count_scanned_pages_in_pdf(Path(doc.path))
                needs_ocr_docs.append((doc.doc_id, scanned_pages))
                continue
            except Exception as exc:
                failures.append((doc.doc_id, str(exc)))
                print(f"[ERR] {doc.doc_id}: {exc}", file=sys.stderr, flush=True)
                continue

            calls_after = engine.calls if engine is not None else 0
            used_ocr = calls_after > calls_before
            if used_ocr:
                ocr_doc_count += 1
                ocr_page_count += calls_after - calls_before

            _write_jsonl(out_path, doc.doc_id, pages, ocr_used=used_ocr)
            parsed_count += 1
            if used_ocr or idx % 15 == 0 or idx == len(docs):
                doc_elapsed = time.monotonic() - doc_start
                print(
                    f"[{idx}/{len(docs)}] {doc.doc_id} -> {len(pages)} page(s)"
                    + (
                        f" [OCR: {calls_after - calls_before}p in {doc_elapsed:.1f}s]"
                        if used_ocr
                        else ""
                    ),
                    flush=True,
                )

    elapsed = time.monotonic() - start
    total_scanned_pages_pending = sum(p for _, p in needs_ocr_docs)
    total_docs = len(docs)
    print(
        f"\nSummary: total={total_docs}, parsed_now={parsed_count}, "
        f"resumed_existing={skipped_existing}, ocr_docs={ocr_doc_count} "
        f"({(100.0 * ocr_doc_count / total_docs) if total_docs else 0:.1f}%), "
        f"ocr_pages_done={ocr_page_count}, needs_ocr_docs={len(needs_ocr_docs)} "
        f"({total_scanned_pages_pending} pages pending), failures={len(failures)}, "
        f"elapsed={elapsed:.1f}s"
    )
    if needs_ocr_docs:
        print("Scanned docs pending OCR:")
        for doc_id, pg in needs_ocr_docs:
            print(f"  - {doc_id}: {pg} page(s)")
    if failures:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
