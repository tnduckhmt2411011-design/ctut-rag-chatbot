import csv
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import cast

from ctut_rag.ingest.models import VALID_DOC_TIERS, DocTier, Document, infer_doc_tier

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


def _require_non_empty(
    row: dict[str | None, str | list[str] | None],
    field: str,
    row_num: int,
) -> str:
    raw = row.get(field)
    value = raw.strip() if isinstance(raw, str) else ""
    if not value:
        raise ManifestError(f"Row {row_num}: missing required value for '{field}'")
    return value


def _parse_bool(raw: object, field: str, row_num: int) -> bool:
    normalized = raw.strip().lower() if isinstance(raw, str) else ""
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise ManifestError(f"Row {row_num}: invalid boolean '{raw}' for '{field}'")


def _parse_optional_date(raw: object, field: str, row_num: int) -> date | None:
    cleaned = raw.strip() if isinstance(raw, str) else ""
    if not cleaned:
        return None
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ManifestError(
            f"Row {row_num}: invalid ISO date '{cleaned}' for '{field}' (expected YYYY-MM-DD)"
        ) from exc


def _parse_optional_int(raw: object, field: str, row_num: int) -> int | None:
    cleaned = raw.strip() if isinstance(raw, str) else ""
    if not cleaned:
        return None
    try:
        return int(cleaned)
    except ValueError as exc:
        raise ManifestError(f"Row {row_num}: invalid integer '{cleaned}' for '{field}'") from exc


def _clean_headers(raw_headers: Sequence[str]) -> list[str]:
    cleaned_headers: list[str] = []
    seen_headers: set[str] = set()
    for idx, col in enumerate(raw_headers, start=1):
        name = col.strip()
        if not name:
            raise ManifestError(f"Header column {idx} is empty")
        if name in seen_headers:
            raise ManifestError(f"Duplicate manifest column header: '{name}'")
        seen_headers.add(name)
        cleaned_headers.append(name)
    return cleaned_headers


def _is_blank_row(row: dict[str | None, str | list[str] | None]) -> bool:
    for value in row.values():
        if isinstance(value, list):
            if any(item.strip() for item in value):
                return False
        elif isinstance(value, str) and value.strip():
            return False
    return True


def _parse_optional_str(raw: object) -> str | None:
    cleaned = raw.strip() if isinstance(raw, str) else ""
    return cleaned or None


def _parse_doc_tier(
    raw: object,
    doc_id: str,
    title: str,
    doc_type: str,
    row_num: int,
) -> DocTier:
    cleaned = raw.strip().lower() if isinstance(raw, str) else ""
    if not cleaned:
        return infer_doc_tier(doc_id, title, doc_type)
    if cleaned not in VALID_DOC_TIERS:
        allowed = ", ".join(sorted(VALID_DOC_TIERS))
        raise ManifestError(
            f"Row {row_num}: invalid doc_tier '{raw}' (expected one of: {allowed})"
        )
    return cast(DocTier, cleaned)


def _parse_row(
    row: dict[str | None, str | list[str] | None],
    row_num: int,
    seen_ids: set[str],
) -> Document:
    doc_id = _require_non_empty(row, "doc_id", row_num)
    if doc_id in seen_ids:
        raise ManifestError(f"Row {row_num}: duplicate doc_id '{doc_id}'")
    seen_ids.add(doc_id)

    title = _require_non_empty(row, "title", row_num)
    doc_type = _require_non_empty(row, "doc_type", row_num)

    return Document(
        doc_id=doc_id,
        title=title,
        doc_type=doc_type,
        source_url=_require_non_empty(row, "source_url", row_num),
        issued_date=_parse_optional_date(row.get("issued_date"), "issued_date", row_num),
        effective=_parse_bool(row.get("effective"), "effective", row_num),
        path=_require_non_empty(row, "path", row_num).replace("\\", "/"),
        cohort_from=_parse_optional_int(row.get("cohort_from"), "cohort_from", row_num),
        cohort_to=_parse_optional_int(row.get("cohort_to"), "cohort_to", row_num),
        doc_tier=_parse_doc_tier(row.get("doc_tier"), doc_id, title, doc_type, row_num),
        superseded_by=_parse_optional_str(row.get("superseded_by")),
        source_note=_parse_optional_str(row.get("source_note")),
    )


def load_manifest(path: Path) -> list[Document]:
    """Load and validate corpus metadata rows from a UTF-8 CSV manifest file."""
    if not path.is_file():
        raise ManifestError(f"Manifest file not found: {path}")

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            raw_headers = reader.fieldnames
            if not raw_headers or all(not col.strip() for col in raw_headers):
                raise ManifestError(f"Manifest file is empty: {path}")

            cleaned_headers = _clean_headers(raw_headers)
            reader.fieldnames = cleaned_headers

            missing = [col for col in REQUIRED_COLUMNS if col not in cleaned_headers]
            if missing:
                raise ManifestError(f"Missing required manifest column(s): {', '.join(missing)}")

            seen_ids: set[str] = set()
            docs: list[Document] = []
            for row in reader:
                row_num = reader.line_num
                if _is_blank_row(row):
                    continue
                if None in row:
                    raise ManifestError(
                        f"Row {row_num}: row has more fields than header columns "
                        "(check for unquoted commas)"
                    )
                docs.append(_parse_row(row, row_num, seen_ids))
            return docs
    except ManifestError:
        raise
    except UnicodeDecodeError as exc:
        raise ManifestError(f"Manifest must be UTF-8 encoded: {path}") from exc
    except (csv.Error, OSError) as exc:
        raise ManifestError(f"Failed to read manifest CSV '{path}': {exc}") from exc
