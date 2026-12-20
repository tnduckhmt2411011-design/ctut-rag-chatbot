import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Literal

DocTier = Literal["primary", "handbook", "report"]
VALID_DOC_TIERS: frozenset[str] = frozenset({"primary", "handbook", "report"})
FreshnessTag = Literal["current", "handbook", "reference", "aging"]

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _fold_slug(text: str) -> str:
    replaced = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", replaced)
    ascii_only = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return _NON_ALNUM_RE.sub("-", ascii_only.lower()).strip("-")


def is_superseded(superseded_by: str | None) -> bool:
    """Return True when a document carries a non-blank superseding doc_id."""
    return bool(superseded_by and superseded_by.strip())


def infer_doc_tier(doc_id: str, title: str = "", doc_type: str | None = None) -> DocTier:
    """Infer authority tier from doc_id/title when manifest or chunk omits doc_tier."""
    del doc_type
    slug = _fold_slug(f"{doc_id} {title}")
    if "bao-cao-tu-danh-gia" in slug or "bao-cao-thuong-nien" in slug:
        return "report"
    if "so-tay-sinh-vien" in slug:
        return "handbook"
    return "primary"


def compute_freshness(
    doc_tier: DocTier,
    issued_date: date | None,
    superseded_by: str | None = None,
    *,
    current_min_year: int = 2025,
) -> FreshnessTag:
    """Classify document freshness from its authority tier, issued date, and supersession state."""
    if doc_tier == "report":
        return "reference"
    if is_superseded(superseded_by):
        return "aging"
    if doc_tier == "handbook":
        return "handbook"
    if issued_date is not None and issued_date.year >= current_min_year:
        return "current"
    return "aging"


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
    doc_tier: DocTier = "primary"
    superseded_by: str | None = None
    source_note: str | None = None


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
    doc_type: str | None = None
    doc_tier: DocTier = "primary"
    superseded_by: str | None = None


@dataclass(slots=True)
class ParsedPage:
    """Normalized extracted text for one document page (or whole flow document when page=None)."""

    page: int | None
    text: str
    ocr_used: bool = False
