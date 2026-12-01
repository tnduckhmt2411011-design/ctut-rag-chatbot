import csv
from datetime import date
from pathlib import Path

from ctut_rag.ingest.models import Document

REQUIRED_COLUMNS = (
    "doc_id",
    "title",
    "doc_type",
    "source_url",
    "issued_date",
    "effective",
    "path",
)
_TRUE_VALUES = frozenset({"true", "1", "yes"})
_FALSE_VALUES = frozenset({"false", "0", "no"})


class ManifestError(ValueError):
    """Raised when a manifest CSV violates required schema or value constraints."""


def _require_non_empty(row: dict[str, str | None], field: str, row_num: int) -> str:
    value = (row.get(field) or "").strip()
    if not value:
        raise ManifestError(f"Row {row_num}: missing required value for '{field}'")
    return value


def _parse_bool(raw: str | None, field: str, row_num: int) -> bool:
    normalized = (raw or "").strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise ManifestError(f"Row {row_num}: invalid boolean '{raw}' for '{field}'")


def _parse_optional_date(raw: str | None, field: str, row_num: int) -> date | None:
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ManifestError(
            f"Row {row_num}: invalid ISO date '{cleaned}' for '{field}' (expected YYYY-MM-DD)"
        ) from exc


def _parse_optional_int(raw: str | None, field: str, row_num: int) -> int | None:
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    try:
        return int(cleaned)
    except ValueError as exc:
        raise ManifestError(f"Row {row_num}: invalid integer '{cleaned}' for '{field}'") from exc


def _parse_row(row: dict[str, str | None], row_num: int, seen_ids: set[str]) -> Document:
    doc_id = _require_non_empty(row, "doc_id", row_num)
    if doc_id in seen_ids:
        raise ManifestError(f"Row {row_num}: duplicate doc_id '{doc_id}'")
    seen_ids.add(doc_id)

    return Document(
        doc_id=doc_id,
        title=_require_non_empty(row, "title", row_num),
        doc_type=_require_non_empty(row, "doc_type", row_num),
        source_url=_require_non_empty(row, "source_url", row_num),
        issued_date=_parse_optional_date(row.get("issued_date"), "issued_date", row_num),
        effective=_parse_bool(row.get("effective"), "effective", row_num),
        path=_require_non_empty(row, "path", row_num),
        cohort_from=_parse_optional_int(row.get("cohort_from"), "cohort_from", row_num),
        cohort_to=_parse_optional_int(row.get("cohort_to"), "cohort_to", row_num),
    )


def load_manifest(path: Path) -> list[Document]:
    """Load and validate corpus metadata rows from a UTF-8 CSV manifest file."""
    if not path.is_file():
        raise ManifestError(f"Manifest file not found: {path}")

    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ManifestError(f"Manifest file is empty: {path}")

        missing = [col for col in REQUIRED_COLUMNS if col not in reader.fieldnames]
        if missing:
            raise ManifestError(f"Missing required manifest column(s): {', '.join(missing)}")

        seen_ids: set[str] = set()
        return [_parse_row(row, row_num, seen_ids) for row_num, row in enumerate(reader, start=2)]
