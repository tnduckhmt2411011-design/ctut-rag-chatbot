import hashlib
import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any

from ctut_rag.ingest.models import Chunk
from ctut_rag.retrieval._serde import chunk_to_record, record_to_chunk
from ctut_rag.retrieval.embedder import Embedder
from ctut_rag.retrieval.store import VectorStore

PAYLOAD_SCHEMA_VERSION = 2
QDRANT_SYNC_FILENAME = ".qdrant_sync.json"
REQUIRED_V1_1_PAYLOAD_KEYS: tuple[str, ...] = ("doc_type", "doc_tier", "superseded_by")


def compute_file_sha256(path: Path) -> str:
    """Return lowercase hex SHA-256 digest of ``path`` streamed in 64 KiB chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def write_qdrant_sync(index_dir: Path, chunks_sha256: str) -> None:
    """Atomically write Qdrant payload sync marker for ``index_dir``."""
    payload = {
        "payload_schema_version": PAYLOAD_SCHEMA_VERSION,
        "chunks_sha256": chunks_sha256,
    }
    atomic_write_text(
        index_dir / QDRANT_SYNC_FILENAME,
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
    )


def _load_qdrant_sync(index_dir: Path) -> dict[str, Any] | None:
    sync_path = index_dir / QDRANT_SYNC_FILENAME
    if not sync_path.is_file():
        return None
    try:
        data = json.loads(sync_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    return data if isinstance(data, dict) else None


def _unique_tmp_path(out_path: Path) -> Path:
    token = f"{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}"
    return out_path.parent / f"{out_path.name}.{token}.tmp"


def atomic_write_text(out_path: Path, text: str) -> None:
    """Atomically write UTF-8 text to ``out_path`` using a thread-safe temporary file."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = _unique_tmp_path(out_path)
    try:
        with tmp_path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        tmp_path.replace(out_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def write_chunks(chunks: list[Chunk], index_dir: Path) -> None:
    """Persist chunks atomically to `index_dir/chunks.jsonl`."""
    index_dir.mkdir(parents=True, exist_ok=True)
    out_path = index_dir / "chunks.jsonl"
    tmp_path = _unique_tmp_path(out_path)
    try:
        with tmp_path.open("w", encoding="utf-8", newline="\n") as handle:
            for chunk in chunks:
                handle.write(json.dumps(chunk_to_record(chunk), ensure_ascii=False) + "\n")
        tmp_path.replace(out_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def load_chunks(index_dir: Path) -> list[Chunk]:
    """Load persisted Chunk objects from `index_dir/chunks.jsonl` with strict validation."""
    chunks_path = index_dir / "chunks.jsonl"
    if not chunks_path.is_file():
        raise FileNotFoundError(f"Chunks file not found: {chunks_path}")

    chunks: list[Chunk] = []
    with chunks_path.open("r", encoding="utf-8") as handle:
        for line_num, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                record = json.loads(stripped)
                if not isinstance(record, dict):
                    raise ValueError("Expected JSON object")
                chunks.append(record_to_chunk(record))
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                msg = f"Invalid chunk record in {chunks_path}:{line_num}: {exc}"
                raise ValueError(msg) from exc
    return chunks


def write_index_meta(meta: dict[str, Any], index_dir: Path) -> None:
    """Persist index build metadata atomically to `index_dir/index_meta.json`."""
    atomic_write_text(
        index_dir / "index_meta.json",
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
    )


def load_index_meta(index_dir: Path) -> dict[str, Any] | None:
    """Load `index_dir/index_meta.json` if present, returning None when absent."""
    meta_path = index_dir / "index_meta.json"
    if not meta_path.is_file():
        return None
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid index metadata JSON in {meta_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {meta_path}")
    return data


def restore_index(store: VectorStore, index_dir: Path, embedder: Embedder) -> int:
    """Restore VectorStore from `chunks.jsonl` + disk cache, healing partial or stale state."""
    chunks = load_chunks(index_dir)
    meta = load_index_meta(index_dir)

    if meta is not None:
        meta_model = meta.get("embed_model")
        if isinstance(meta_model, str) and meta_model and meta_model != embedder.model_name:
            raise ValueError(
                f"Index model mismatch: built with {meta_model!r}, embedder uses "
                f"{embedder.model_name!r}"
            )
        meta_dim = meta.get("dim")
        expected_dim = (
            meta_dim if isinstance(meta_dim, int) and not isinstance(meta_dim, bool) else None
        )
    else:
        expected_dim = None

    existing = store.count()
    existing_dim = store.vector_dim()

    if not chunks:
        if existing > 0:
            store.reset()
        return 0

    dim_matches = expected_dim is None or existing_dim == expected_dim
    is_persistent = store.url_or_path != ":memory:"
    chunks_sha256 = compute_file_sha256(index_dir / "chunks.jsonl") if is_persistent else ""
    if existing == len(chunks) and dim_matches:
        sample = store.sample_payload()
        payload_ok = sample is not None and all(k in sample for k in REQUIRED_V1_1_PAYLOAD_KEYS)
        sync_ok = True
        if is_persistent:
            sync_data = _load_qdrant_sync(index_dir)
            sync_ok = (
                sync_data is not None
                and sync_data.get("payload_schema_version") == PAYLOAD_SCHEMA_VERSION
                and sync_data.get("chunks_sha256") == chunks_sha256
            )
        if payload_ok and sync_ok:
            return existing

    if existing > 0:
        store.reset()

    vectors = embedder.embed([c.text for c in chunks])
    store.upsert(chunks, vectors)
    if is_persistent:
        write_qdrant_sync(index_dir, chunks_sha256)
    return store.count()
