import gc
import hashlib
import math
import re
import sqlite3
from array import array
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from ctut_rag.ingest.chunker import whitespace_tokens

_E5_MODEL_RE = re.compile(r"(?:^|[-_/])e5(?:$|[-_/])")


def _l2_normalize(vector: Sequence[float]) -> list[float]:
    if not vector:
        raise ValueError("Embedding vector must be non-empty")
    floats = [float(x) for x in vector]
    if not all(math.isfinite(x) for x in floats):
        raise ValueError("Embedding vector must contain only finite values")
    norm = math.sqrt(sum(x * x for x in floats))
    if norm == 0.0:
        return floats
    return [x / norm for x in floats]


class Embedder:
    """CPU sentence-transformer wrapper with L2 normalization and SHA-256 SQLite disk cache."""

    def __init__(
        self,
        model_name: str,
        cache_dir: Path | None = None,
        *,
        batch_size: int = 16,
        max_seq_length: int | None = None,
        torch_threads: int | None = None,
        encode_fn: Callable[[list[str]], Sequence[Sequence[float]]] | None = None,
        device: str = "cpu",
    ) -> None:
        if not model_name.strip():
            raise ValueError("model_name must be non-empty")
        if batch_size < 1:
            raise ValueError(f"batch_size must be >= 1, got {batch_size}")
        if max_seq_length is not None and max_seq_length < 1:
            raise ValueError(f"max_seq_length must be >= 1, got {max_seq_length}")
        if torch_threads is not None and torch_threads < 1:
            raise ValueError(f"torch_threads must be >= 1, got {torch_threads}")

        self.model_name = model_name
        self.cache_dir = cache_dir
        self.batch_size = batch_size
        self._max_seq_length = max_seq_length
        self._torch_threads = torch_threads
        self._encode_fn = encode_fn
        self._device = device
        self._model: Any | None = None
        self._conn: sqlite3.Connection | None = None
        self._mem_cache: dict[str, list[float]] = {}
        self.cache_hits = 0
        self.cache_misses = 0

        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            db_path = self.cache_dir / "embeddings.sqlite3"
            self._conn = sqlite3.connect(db_path, timeout=30.0)
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS embeddings ("
                "key TEXT PRIMARY KEY, dim INTEGER NOT NULL, vec BLOB NOT NULL)"
            )
            self._conn.commit()

    def __enter__(self) -> "Embedder":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def _get_model(self) -> Any:
        if self._model is None:
            if self._torch_threads is not None:
                import torch

                torch.set_num_threads(self._torch_threads)
            from sentence_transformers import SentenceTransformer

            model = SentenceTransformer(self.model_name, device=self._device)
            if self._max_seq_length is not None:
                model.max_seq_length = self._max_seq_length
            self._model = model
        return self._model

    def _format_text(self, text: str, *, is_query: bool) -> str:
        if _E5_MODEL_RE.search(self.model_name.lower()) is not None:
            prefix = "query: " if is_query else "passage: "
            return f"{prefix}{text}"
        return text

    def _cache_key(self, formatted_text: str) -> str:
        payload = f"{self.model_name}\0{formatted_text}".encode()
        return hashlib.sha256(payload).hexdigest()

    def _lookup_cached(self, keys: list[str]) -> dict[str, list[float]]:
        found: dict[str, list[float]] = {}
        for key in keys:
            if key in self._mem_cache:
                found[key] = self._mem_cache[key]

        if self._conn is None:
            return found

        missing = [k for k in keys if k not in found]
        # Query SQLite in safe chunks under SQLITE_MAX_VARIABLE_NUMBER (999).
        for start in range(0, len(missing), 500):
            chunk_keys = missing[start : start + 500]
            placeholders = ",".join("?" for _ in chunk_keys)
            rows = self._conn.execute(
                f"SELECT key, dim, vec FROM embeddings WHERE key IN ({placeholders})",
                chunk_keys,
            ).fetchall()
            for key, dim, blob in rows:
                arr = array("f")
                arr.frombytes(blob)
                if len(arr) != dim:
                    continue
                vec = list(arr)
                found[key] = vec
                self._mem_cache[key] = vec
        return found

    def _store_cached(self, items: list[tuple[str, list[float]]]) -> None:
        for key, vec in items:
            self._mem_cache[key] = vec
        if self._conn is None or not items:
            return
        rows = [(key, len(vec), array("f", vec).tobytes()) for key, vec in items]
        self._conn.executemany(
            "INSERT OR REPLACE INTO embeddings (key, dim, vec) VALUES (?, ?, ?)",
            rows,
        )
        self._conn.commit()

    def _encode_raw(self, batch_texts: list[str]) -> Sequence[Sequence[float]]:
        if self._encode_fn is not None:
            return self._encode_fn(batch_texts)
        model = self._get_model()
        raw = model.encode(
            batch_texts,
            batch_size=len(batch_texts),
            convert_to_numpy=True,
            normalize_embeddings=False,
            show_progress_bar=False,
        )
        return raw.tolist() if hasattr(raw, "tolist") else raw

    def embed(
        self,
        texts: list[str],
        *,
        is_query: bool = False,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> list[list[float]]:
        """Encode texts into L2-normalized dense vectors, reading/writing disk cache."""
        if not texts:
            return []

        formatted_list = [self._format_text(t, is_query=is_query) for t in texts]
        item_keys = [self._cache_key(ft) for ft in formatted_list]

        unique_key_to_text: dict[str, str] = {}
        for key, ft in zip(item_keys, formatted_list, strict=True):
            unique_key_to_text.setdefault(key, ft)

        cached = self._lookup_cached(list(unique_key_to_text.keys()))
        self.cache_hits += len(cached)

        missing_items = [
            (key, ft) for key, ft in unique_key_to_text.items() if key not in cached
        ]
        if missing_items:
            self.cache_misses += len(missing_items)
            # Sort by text length to minimize padding overhead on CPU batches.
            missing_items.sort(key=lambda pair: len(pair[1]))
            done = 0
            total = len(missing_items)
            for start in range(0, total, self.batch_size):
                batch = missing_items[start : start + self.batch_size]
                raw_vecs = self._encode_raw([ft for _, ft in batch])
                if len(raw_vecs) != len(batch):
                    raise ValueError(
                        f"Encoder returned {len(raw_vecs)} vectors for {len(batch)} texts"
                    )
                normalized = [
                    (key, _l2_normalize(vec))
                    for (key, _), vec in zip(batch, raw_vecs, strict=True)
                ]
                for key, vec in normalized:
                    cached[key] = vec
                self._store_cached(normalized)
                done += len(batch)
                if on_progress is not None:
                    on_progress(done, total)

        return [list(cached[key]) for key in item_keys]

    def embed_query(self, text: str) -> list[float]:
        """Encode a single retrieval query using query-specific model prefix if applicable."""
        return self.embed([text], is_query=True)[0]

    def count_tokens(self, text: str) -> int:
        """Count tokens via loaded HuggingFace tokenizer when available, else whitespace."""
        if self._encode_fn is not None and self._model is None:
            return whitespace_tokens(text)
        model = self._get_model()
        tokenizer = getattr(model, "tokenizer", None)
        if tokenizer is None:
            return whitespace_tokens(text)
        return len(tokenizer.encode(text, add_special_tokens=False))

    def close(self) -> None:
        """Close SQLite cache connection and drop model reference to free RAM."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None
        if self._model is not None:
            self._model = None
            gc.collect()
