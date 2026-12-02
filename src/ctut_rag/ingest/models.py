from dataclasses import dataclass
from datetime import date


@dataclass(slots=True)
class Document:
    """Metadata of a single public CTUT document tracked in the corpus manifest."""

    doc_id: str
    title: str
    doc_type: str
    source_url: str
    issued_date: date | None
    effective: bool
    path: str
    cohort_from: int | None = None
    cohort_to: int | None = None


@dataclass(slots=True)
class Chunk:
    """Structure-aware text chunk derived from a parsed Document."""

    id: str
    doc_id: str
    text: str
    title: str
    article: str | None = None
    page: int | None = None
    effective: bool = True
    issued_date: date | None = None
    source_url: str | None = None
    cohort_from: int | None = None
    cohort_to: int | None = None


@dataclass(slots=True)
class ParsedPage:
    """Normalized extracted text for one document page (or whole flow document when page=None)."""

    page: int | None
    text: str
    ocr_used: bool = False
