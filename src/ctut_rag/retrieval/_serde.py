from datetime import date
from typing import Any, cast

from ctut_rag.ingest.models import VALID_DOC_TIERS, Chunk, DocTier, infer_doc_tier


def _require_str(record: dict[str, Any], key: str) -> str:
    if key not in record:
        raise KeyError(f"Missing required field {key!r}")
    value = record[key]
    if not isinstance(value, str):
        raise ValueError(f"Field {key!r} must be str, got {type(value).__name__}")
    return value


def _optional_str(record: dict[str, Any], key: str) -> str | None:
    value = record.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Field {key!r} must be str or null, got {type(value).__name__}")
    return value


def _optional_int(record: dict[str, Any], key: str) -> int | None:
    value = record.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Field {key!r} must be int or null, got {type(value).__name__}")
    return value


def _parse_bool(record: dict[str, Any], key: str, *, default: bool) -> bool:
    if key not in record:
        return default
    value = record[key]
    if not isinstance(value, bool):
        raise ValueError(f"Field {key!r} must be bool, got {type(value).__name__}")
    return value


def _parse_optional_date(record: dict[str, Any], key: str) -> date | None:
    value = record.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Field {key!r} must be ISO date string or null")
    if not value:
        return None
    return date.fromisoformat(value)


def _parse_doc_tier(
    record: dict[str, Any],
    doc_id: str,
    title: str,
    doc_type: str | None,
) -> DocTier:
    value = record.get("doc_tier")
    if value is None:
        return infer_doc_tier(doc_id, title, doc_type)
    if not isinstance(value, str):
        raise ValueError(f"Field 'doc_tier' must be str or null, got {type(value).__name__}")
    normalized = value.strip().lower()
    if normalized not in VALID_DOC_TIERS:
        allowed = ", ".join(sorted(VALID_DOC_TIERS))
        raise ValueError(f"Field 'doc_tier' must be one of [{allowed}], got {value!r}")
    return cast(DocTier, normalized)


def chunk_to_record(chunk: Chunk) -> dict[str, Any]:
    """Serialize a Chunk into a JSON/Qdrant-compatible mapping preserving all schema fields."""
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
        "doc_type": chunk.doc_type,
        "doc_tier": chunk.doc_tier,
        "superseded_by": chunk.superseded_by,
    }


def record_to_chunk(record: dict[str, Any]) -> Chunk:
    """Deserialize and validate a mapping back into a Chunk instance."""
    doc_id = _require_str(record, "doc_id")
    title = _require_str(record, "title")
    doc_type = _optional_str(record, "doc_type")
    return Chunk(
        id=_require_str(record, "id"),
        doc_id=doc_id,
        text=_require_str(record, "text"),
        title=title,
        article=_optional_str(record, "article"),
        page=_optional_int(record, "page"),
        effective=_parse_bool(record, "effective", default=True),
        issued_date=_parse_optional_date(record, "issued_date"),
        source_url=_optional_str(record, "source_url"),
        cohort_from=_optional_int(record, "cohort_from"),
        cohort_to=_optional_int(record, "cohort_to"),
        doc_type=doc_type,
        doc_tier=_parse_doc_tier(record, doc_id, title, doc_type),
        superseded_by=_optional_str(record, "superseded_by"),
    )
