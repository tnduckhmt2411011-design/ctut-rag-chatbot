import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient, models

from ctut_rag.ingest.models import Chunk
from ctut_rag.retrieval._serde import chunk_to_record, record_to_chunk


@dataclass(slots=True)
class RetrievedChunk:
    """Single vector search result pairing the retrieved Chunk with its similarity score."""

    chunk: Chunk
    score: float


def _point_id(chunk_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"ctut-rag:chunk:{chunk_id}"))


def _validate_vector(vector: Sequence[float], expected_dim: int | None = None) -> list[float]:
    if not vector:
        raise ValueError("Vector must be non-empty")
    floats = [float(x) for x in vector]
    if not all(math.isfinite(x) for x in floats):
        raise ValueError("Vector must contain only finite values")
    if expected_dim is not None and len(floats) != expected_dim:
        raise ValueError(f"Expected vector dimension {expected_dim}, got {len(floats)}")
    return floats


class VectorStore:
    """Qdrant vector store supporting :memory:, local disk path, or HTTP URL."""

    def __init__(self, url_or_path: str, collection_name: str = "ctut_chunks") -> None:
        cleaned = url_or_path.strip()
        cleaned_collection = collection_name.strip()
        if not cleaned:
            raise ValueError("url_or_path must be non-empty")
        if not cleaned_collection:
            raise ValueError("collection_name must be non-empty")

        self.url_or_path = cleaned
        self.collection_name = cleaned_collection
        if cleaned == ":memory:":
            self._client = QdrantClient(":memory:")
        elif cleaned.lower().startswith(("http://", "https://")):
            self._client = QdrantClient(url=cleaned)
        else:
            local_dir = Path(cleaned)
            local_dir.mkdir(parents=True, exist_ok=True)
            self._client = QdrantClient(path=str(local_dir))

    def __enter__(self) -> "VectorStore":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def vector_dim(self) -> int | None:
        """Return configured vector dimension for the collection, or None if missing."""
        if not self._client.collection_exists(self.collection_name):
            return None
        info = self._client.get_collection(self.collection_name)
        vectors = getattr(getattr(getattr(info, "config", None), "params", None), "vectors", None)
        if vectors is None:
            return None
        size = getattr(vectors, "size", None)
        if isinstance(size, int):
            return size
        if isinstance(vectors, dict) and vectors:
            first = next(iter(vectors.values()))
            dict_size = getattr(first, "size", None)
            if isinstance(dict_size, int):
                return dict_size
        return None

    def _ensure_collection(self, dim: int) -> None:
        if self._client.collection_exists(self.collection_name):
            existing_dim = self.vector_dim()
            if existing_dim is not None and existing_dim != dim:
                raise ValueError(
                    f"Collection {self.collection_name!r} expects vector dimension "
                    f"{existing_dim}, got {dim}"
                )
            return
        self._client.create_collection(
            collection_name=self.collection_name,
            vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE),
        )

    def upsert(self, chunks: list[Chunk], vectors: Sequence[Sequence[float]]) -> None:
        """Insert or update chunk points and vectors in Qdrant idempotently."""
        if len(chunks) != len(vectors):
            raise ValueError(
                f"Chunk count ({len(chunks)}) does not match vector count ({len(vectors)})"
            )
        if not chunks:
            return

        dim = len(vectors[0])
        if dim == 0:
            raise ValueError("Vectors must be non-empty")

        existing_dim = self.vector_dim()
        if existing_dim is not None and existing_dim != dim:
            raise ValueError(
                f"Collection {self.collection_name!r} expects vector dimension "
                f"{existing_dim}, got {dim}"
            )

        points: list[models.PointStruct] = []
        for chunk, vec in zip(chunks, vectors, strict=True):
            validated = _validate_vector(vec, expected_dim=dim)
            points.append(
                models.PointStruct(
                    id=_point_id(chunk.id),
                    vector=validated,
                    payload=chunk_to_record(chunk),
                )
            )

        self._ensure_collection(dim)

        for start in range(0, len(points), 256):
            self._client.upsert(
                collection_name=self.collection_name,
                points=points[start : start + 256],
            )

    def search(
        self,
        vector: Sequence[float],
        k: int = 5,
        only_effective: bool = True,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        """Query top-k nearest chunks, optionally filtering by effective status and cohort."""
        expected_dim = self.vector_dim()
        validated_query = _validate_vector(vector, expected_dim=expected_dim)
        if k < 1 or expected_dim is None:
            return []

        must: list[models.Condition] = []
        if only_effective:
            must.append(
                models.FieldCondition(key="effective", match=models.MatchValue(value=True))
            )
        if cohort is not None:
            must.append(
                models.Filter(
                    should=[
                        models.IsEmptyCondition(is_empty=models.PayloadField(key="cohort_from")),
                        models.FieldCondition(
                            key="cohort_from", range=models.Range(lte=cohort)
                        ),
                    ]
                )
            )
            must.append(
                models.Filter(
                    should=[
                        models.IsEmptyCondition(is_empty=models.PayloadField(key="cohort_to")),
                        models.FieldCondition(key="cohort_to", range=models.Range(gte=cohort)),
                    ]
                )
            )

        query_filter = models.Filter(must=must) if must else None
        response = self._client.query_points(
            collection_name=self.collection_name,
            query=validated_query,
            query_filter=query_filter,
            limit=k,
            with_payload=True,
        )
        return [
            RetrievedChunk(chunk=record_to_chunk(pt.payload or {}), score=float(pt.score))
            for pt in response.points
        ]

    def count(self) -> int:
        """Return total stored chunks in the collection (0 if collection does not exist)."""
        if not self._client.collection_exists(self.collection_name):
            return 0
        return int(self._client.count(collection_name=self.collection_name, exact=True).count)

    def sample_payload(self) -> dict[str, Any] | None:
        """Return payload dict of one stored point, or None if collection is missing or empty."""
        if not self._client.collection_exists(self.collection_name):
            return None
        points, _ = self._client.scroll(
            collection_name=self.collection_name,
            limit=1,
            with_payload=True,
            with_vectors=False,
        )
        if not points:
            return None
        payload = points[0].payload
        return dict(payload) if isinstance(payload, dict) else {}

    def reset(self) -> None:
        """Delete the collection so stale chunks from older configs cannot persist."""
        if self._client.collection_exists(self.collection_name):
            # qdrant-client 1.20 QdrantLocal.delete_collection omits collection.close(), leaving
            # storage.sqlite locked on Windows so rmtree(ignore_errors=True) fails silently.
            inner = getattr(self._client, "_client", None)
            collections = getattr(inner, "collections", None)
            if isinstance(collections, dict):
                local_col = collections.get(self.collection_name)
                close_fn = getattr(local_col, "close", None)
                if callable(close_fn):
                    close_fn()
            self._client.delete_collection(self.collection_name)

    def close(self) -> None:
        """Release underlying Qdrant client resources and local file lock."""
        self._client.close()
