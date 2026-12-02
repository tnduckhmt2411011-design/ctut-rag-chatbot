import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient, models

from ctut_rag.ingest.models import Chunk


@dataclass(slots=True)
class RetrievedChunk:
    """Single vector search result pairing the retrieved Chunk with its similarity score."""

    chunk: Chunk
    score: float


def _point_id(chunk_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"ctut-rag:chunk:{chunk_id}"))


def _chunk_to_payload(chunk: Chunk) -> dict[str, Any]:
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


def _payload_to_chunk(payload: dict[str, Any]) -> Chunk:
    raw_date = payload.get("issued_date")
    issued = date.fromisoformat(raw_date) if isinstance(raw_date, str) and raw_date else None
    return Chunk(
        id=str(payload["id"]),
        doc_id=str(payload["doc_id"]),
        text=str(payload["text"]),
        title=str(payload["title"]),
        article=payload.get("article"),
        page=payload.get("page"),
        effective=bool(payload.get("effective", True)),
        issued_date=issued,
        source_url=payload.get("source_url"),
        cohort_from=payload.get("cohort_from"),
        cohort_to=payload.get("cohort_to"),
    )


class VectorStore:
    """Qdrant vector store supporting :memory:, local disk path, or HTTP URL."""

    def __init__(self, url_or_path: str, collection_name: str = "ctut_chunks") -> None:
        self.url_or_path = url_or_path
        self.collection_name = collection_name
        if url_or_path == ":memory:":
            self._client = QdrantClient(":memory:")
        elif url_or_path.startswith(("http://", "https://")):
            self._client = QdrantClient(url=url_or_path)
        else:
            local_dir = Path(url_or_path)
            local_dir.mkdir(parents=True, exist_ok=True)
            self._client = QdrantClient(path=str(local_dir))

    def __enter__(self) -> "VectorStore":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def _ensure_collection(self, dim: int) -> None:
        if self._client.collection_exists(self.collection_name):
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
        self._ensure_collection(dim)

        points: list[models.PointStruct] = []
        for chunk, vec in zip(chunks, vectors, strict=True):
            if len(vec) != dim:
                raise ValueError(f"Inconsistent vector dimension: expected {dim}, got {len(vec)}")
            points.append(
                models.PointStruct(
                    id=_point_id(chunk.id),
                    vector=[float(x) for x in vec],
                    payload=_chunk_to_payload(chunk),
                )
            )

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
        if k < 1 or not self._client.collection_exists(self.collection_name):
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
            query=[float(x) for x in vector],
            query_filter=query_filter,
            limit=k,
            with_payload=True,
        )
        return [
            RetrievedChunk(chunk=_payload_to_chunk(pt.payload or {}), score=float(pt.score))
            for pt in response.points
        ]

    def count(self) -> int:
        """Return total stored chunks in the collection (0 if collection does not exist)."""
        if not self._client.collection_exists(self.collection_name):
            return 0
        return int(self._client.count(collection_name=self.collection_name, exact=True).count)

    def reset(self) -> None:
        """Delete the collection so stale chunks from older configs cannot persist."""
        if self._client.collection_exists(self.collection_name):
            self._client.delete_collection(collection_name=self.collection_name)

    def close(self) -> None:
        """Release underlying Qdrant client resources and local file lock."""
        self._client.close()
