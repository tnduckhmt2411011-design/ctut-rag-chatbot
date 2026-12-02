import json
import os
from datetime import date
from pathlib import Path
from typing import Any

from ctut_rag.ingest.models import Chunk
from ctut_rag.retrieval.embedder import Embedder
from ctut_rag.retrieval.store import VectorStore


def _chunk_to_record(chunk: Chunk) -> dict[str, Any]:
    return {
        "id": chunk.id,
        "doc_id": chunk.doc_id,
        "text": chunk.text,
        "title": chunk.title,
        "article": chunk.article,
        "page": chunk.page,
        "effective": chunk.effective,
        "issued_date": chunk.issued_date.isoformat() if chunk.issued_date is not None else None,
        "source_url": chunk.source_url,
        "cohort_from": chunk.cohort_from,
        "cohort_to": chunk.cohort_to,
    }


def _record_to_chunk(record: dict[str, Any]) -> Chunk:
    raw_date = record.get("issued_date")
    issued = date.fromisoformat(raw_date) if isinstance(raw_date, str) and raw_date else None
    return Chunk(
        id=str(record["id"]),
        doc_id=str(record["doc_id"]),
        text=str(record["text"]),
        title=str(record["title"]),
        article=record.get("article"),
        page=record.get("page"),
        effective=bool(record.get("effective", True)),
        issued_date=issued,
        source_url=record.get("source_url"),
        cohort_from=record.get("cohort_from"),
        cohort_to=record.get("cohort_to"),
    )


def write_chunks(chunks: list[Chunk], index_dir: Path) -> None:
    """Persist chunks atomically to `index_dir/chunks.jsonl`."""
    index_dir.mkdir(parents=True, exist_ok=True)
    out_path = index_dir / "chunks.jsonl"
    tmp_path = index_dir / f"chunks.jsonl.{os.getpid()}.tmp"
    try:
        with tmp_path.open("w", encoding="utf-8", newline="\n") as handle:
            for chunk in chunks:
                handle.write(json.dumps(_chunk_to_record(chunk), ensure_ascii=False) + "\n")
        tmp_path.replace(out_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def load_chunks(index_dir: Path) -> list[Chunk]:
    """Load persisted Chunk objects from `index_dir/chunks.jsonl`."""
    chunks_path = index_dir / "chunks.jsonl"
    if not chunks_path.is_file():
        raise FileNotFoundError(f"Chunks file not found: {chunks_path}")

    chunks: list[Chunk] = []
    with chunks_path.open("r", encoding="utf-8") as handle:
        for line_num, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            record = json.loads(stripped)
            if not isinstance(record, dict):
                raise ValueError(f"Expected JSON object on line {line_num} of {chunks_path}")
            chunks.append(_record_to_chunk(record))
    return chunks


def restore_index(store: VectorStore, index_dir: Path, embedder: Embedder) -> int:
    """Populate an empty VectorStore from `chunks.jsonl` + cached embeddings."""
    existing = store.count()
    if existing > 0:
        return existing
    chunks = load_chunks(index_dir)
    if not chunks:
        return 0
    vectors = embedder.embed([c.text for c in chunks])
    store.upsert(chunks, vectors)
    return len(chunks)
