import gc
import hashlib
import math
import re
import sqlite3
import struct
import threading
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
        raise ValueError("Embedding vector must have non-zero norm")
    return [x / norm for x in floats]


def _pack_f32(vector: Sequence[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def _unpack_f32(blob: Any, dim: Any) -> list[float] | None:
    if (
        not isinstance(blob, (bytes, bytearray, memoryview))
        or not isinstance(dim, int)
        or isinstance(dim, bool)
        or dim <= 0
    ):
        return None
    if len(blob) != dim * 4:
        return None
    vec = list(struct.unpack(f"<{dim}f", blob))
    if not all(math.isfinite(x) for x in vec):
        return None
    return vec


class Embedder:
    """Thread-safe CPU sentence-transformer wrapper with L2 norm and SHA-256 SQLite cache."""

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
        self._lock = threading.Lock()
        self._model_lock = threading.Lock()
        self._closed = False
        self._model: Any | None = None
        self._tokenizer: Any | None = None
        self._conn: sqlite3.Connection | None = None
        self._mem_cache: dict[str, list[float]] = {}
        self.cache_hits = 0
        self.cache_misses = 0

        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            db_path = self.cache_dir / "embeddings.sqlite3"
            conn: sqlite3.Connection | None = None
            try:
                conn = sqlite3.connect(db_path, timeout=30.0, check_same_thread=False)
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS embeddings ("
                    "key TEXT PRIMARY KEY, dim INTEGER NOT NULL, vec BLOB NOT NULL)"
                )
                conn.commit()
                self._conn = conn
            except Exception:
                if conn is not None:
                    conn.close()
                raise

    def __enter__(self) -> "Embedder":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("Embedder is closed")

    def _get_model(self) -> Any:
        self._ensure_open()
        with self._lock:
            self._ensure_open()
            if self._model is None:
                if self._torch_threads is not None:
                    import torch

                    torch.set_num_threads(self._torch_threads)
                from sentence_transformers import SentenceTransformer

                model = SentenceTransformer(self.model_name, device=self._device)
                if self._max_seq_length is not None:
                    model.max_seq_length = self._max_seq_length
                self._tokenizer = getattr(model, "tokenizer", None)
                self._model = model
            return self._model

    def _get_tokenizer(self) -> Any:
        self._ensure_open()
        with self._lock:
            self._ensure_open()
            if self._tokenizer is not None:
                return self._tokenizer
            if self._model is not None and getattr(self._model, "tokenizer", None) is not None:
                self._tokenizer = self._model.tokenizer
                return self._tokenizer
            from transformers import AutoTokenizer

            self._tokenizer = AutoTokenizer.from_pretrained(self.model_name)
            return self._tokenizer

    def _format_text(self, text: str, *, is_query: bool) -> str:
        if _E5_MODEL_RE.search(self.model_name.lower()) is not None:
            prefix = "query: " if is_query else "passage: "
            return f"{prefix}{text}"
        return text

    def _cache_key(self, formatted_text: str) -> str:
        if self._max_seq_length is not None:
            payload = f"{self.model_name}\0seq={self._max_seq_length}\0{formatted_text}".encode()
        else:
            payload = f"{self.model_name}\0{formatted_text}".encode()
        return hashlib.sha256(payload).hexdigest()

    def _lookup_cached(self, keys: list[str]) -> dict[str, list[float]]:
        found: dict[str, list[float]] = {}
        with self._lock:
            self._ensure_open()
            if self._conn is None:
                for key in keys:
                    if key in self._mem_cache:
                        found[key] = self._mem_cache[key]
                return found

            # Disk cache enabled: query SQLite directly so corpus vectors stay out of RAM.
            for start in range(0, len(keys), 500):
                chunk_keys = keys[start : start + 500]
                placeholders = ",".join("?" for _ in chunk_keys)
                rows = self._conn.execute(
                    f"SELECT key, dim, vec FROM embeddings WHERE key IN ({placeholders})",
                    chunk_keys,
                ).fetchall()
                for key, dim, blob in rows:
                    vec = _unpack_f32(blob, dim)
                    if vec is not None:
                        found[key] = vec
            return found

    def _store_cached(self, items: list[tuple[str, list[float]]]) -> None:
        if not items:
            return
        packed_rows = [(key, len(vec), _pack_f32(vec)) for key, vec in items]
        with self._lock:
            self._ensure_open()
            if self._conn is None:
                for key, dim, blob in packed_rows:
                    unpacked = _unpack_f32(blob, dim)
                    if unpacked is not None:
                        self._mem_cache[key] = unpacked
                return
            self._conn.executemany(
                "INSERT OR REPLACE INTO embeddings (key, dim, vec) VALUES (?, ?, ?)",
                packed_rows,
            )
            self._conn.commit()

    def _encode_raw(self, batch_texts: list[str]) -> Sequence[Sequence[float]]:
        if self._encode_fn is not None:
            return self._encode_fn(batch_texts)
        with self._model_lock:
            model = self._get_model()
            raw = model.encode(
                batch_texts,
                batch_size=len(batch_texts),
                convert_to_numpy=True,
                normalize_embeddings=False,
                show_progress_bar=False,
            )
            return raw.tolist() if hasattr(raw, "tolist") else raw

    def _encode_batches(
        self,
        items: list[tuple[str, str]],
        *,
        persist: bool,
        on_progress: Callable[[int, int], None] | None,
    ) -> dict[str, list[float]]:
        encoded: dict[str, list[float]] = {}
        ordered = sorted(items, key=lambda pair: len(pair[1]))
        done = 0
        total = len(ordered)
        for start in range(0, total, self.batch_size):
            batch = ordered[start : start + self.batch_size]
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
                encoded[key] = vec
            if persist:
                self._store_cached(normalized)
                with self._lock:
                    self.cache_misses += len(batch)
            done += len(batch)
            if on_progress is not None:
                on_progress(done, total)
        return encoded

    def embed(
        self,
        texts: list[str],
        *,
        is_query: bool = False,
        use_cache: bool = True,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> list[list[float]]:
        """Encode texts into L2-normalized vectors, optionally bypassing disk/memory cache.

        Note: `cache_hits` and `cache_misses` track unique `(model, [seq], formatted_text)`
        keys evaluated per call rather than raw duplicate elements in `texts`.
        """
        self._ensure_open()
        if not texts:
            return []

        formatted_list = [self._format_text(t, is_query=is_query) for t in texts]
        item_keys = [self._cache_key(ft) for ft in formatted_list]

        unique_key_to_text: dict[str, str] = {}
        for key, ft in zip(item_keys, formatted_list, strict=True):
            unique_key_to_text.setdefault(key, ft)

        if not use_cache:
            encoded = self._encode_batches(
                list(unique_key_to_text.items()),
                persist=False,
                on_progress=on_progress,
            )
            return [list(encoded[key]) for key in item_keys]

        cached = self._lookup_cached(list(unique_key_to_text.keys()))
        with self._lock:
            self.cache_hits += len(cached)

        missing_items = [
            (key, ft) for key, ft in unique_key_to_text.items() if key not in cached
        ]
        if missing_items:
            encoded = self._encode_batches(
                missing_items,
                persist=True,
                on_progress=on_progress,
            )
            cached.update(encoded)

        return [list(cached[key]) for key in item_keys]

    def embed_query(self, text: str) -> list[float]:
        """Encode a single retrieval query without persisting it to disk or memory cache."""
        return self.embed([text], is_query=True, use_cache=False)[0]

    def count_tokens(self, text: str) -> int:
        """Count model subword tokens (including E5 passage prefix + special tokens)."""
        self._ensure_open()
        if self._encode_fn is not None and self._model is None and self._tokenizer is None:
            return whitespace_tokens(text)
        tokenizer = self._get_tokenizer()
        if tokenizer is None:
            return whitespace_tokens(text)

        formatted = self._format_text(text, is_query=False)
        try:
            from transformers.utils import logging as hf_logging
        except ImportError:
            hf_logging = None

        with self._model_lock:
            self._ensure_open()
            prev_verbosity = hf_logging.get_verbosity() if hf_logging is not None else None
            if hf_logging is not None:
                hf_logging.set_verbosity_error()
            try:
                return len(tokenizer.encode(formatted, add_special_tokens=True, truncation=False))
            finally:
                if hf_logging is not None and prev_verbosity is not None:
                    hf_logging.set_verbosity(prev_verbosity)

    def warmup(self) -> None:
        """Eagerly load the sentence-transformer model unless an offline encode_fn is injected."""
        self._ensure_open()
        if self._encode_fn is not None:
            return
        with self._model_lock:
            self._get_model()

    def close(self) -> None:
        """Close SQLite cache connection and drop cached references to free RAM."""
        with self._lock:
            self._closed = True
            if self._conn is not None:
                self._conn.close()
                self._conn = None
            self._mem_cache.clear()
            should_gc = self._model is not None or self._tokenizer is not None
            self._model = None
            self._tokenizer = None
        if should_gc:
            gc.collect()
