import re
import unicodedata
from collections.abc import Set as AbstractSet

from ctut_rag.ingest.models import is_superseded

AcademicYear = tuple[int, int]

_YEAR_RANGE_RE = re.compile(r"(?<!\d)(20\d{2})\s*[-–—−\u2010\u2011\u2012/]\s*((?:20)?\d{2})(?!\d)")
_DATE_PREFIX_RE = re.compile(r"\d{1,2}\s*[/-]\s*\d{1,2}\s*[/-]\s*$")
_SHORT_DATE_SUFFIX_RE = re.compile(r"^\s*[-/]\s*\d")
_ACADEMIC_TERM_EXEMPT_RE = re.compile(r"(?:^|[\s(\[,:;])nien\s+khoa\s*[\(\[]?\s*$")
_COHORT_PREFIX_RE = re.compile(
    r"(?:^|[\s(\[,:;])(?:khoa(?:\s+tuyen\s+sinh)?(?:\s+[\d,\s]+)?|k)\s*[\(\[]?\s*$"
)
_PREFIX_WINDOW_CHARS = 32
_SUFFIX_WINDOW_CHARS = 8


def _strip_accents_lower(text: str) -> str:
    """Normalize text to NFC, fold Vietnamese diacritics (đ/Đ → d), and lowercase."""
    nfc = unicodedata.normalize("NFC", text).replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", nfc)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn").lower()


def extract_academic_years(text: str) -> frozenset[AcademicYear]:
    """Extract consecutive academic year ranges (e.g. ``2025–2026``) excluding cohorts & dates."""
    if not text:
        return frozenset()
    folded = _strip_accents_lower(text)
    years: set[AcademicYear] = set()
    for match in _YEAR_RANGE_RE.finditer(folded):
        y1 = int(match.group(1))
        raw_end = match.group(2)
        y2 = (y1 // 100) * 100 + int(raw_end) if len(raw_end) == 2 else int(raw_end)
        if not (2000 <= y1 <= 2099 and y2 == y1 + 1):
            continue

        prefix = folded[max(0, match.start() - _PREFIX_WINDOW_CHARS) : match.start()]
        suffix = folded[match.end() : match.end() + _SUFFIX_WINDOW_CHARS]

        if _DATE_PREFIX_RE.search(prefix):
            continue
        if len(raw_end) == 2 and _SHORT_DATE_SUFFIX_RE.search(suffix):
            continue
        if not _ACADEMIC_TERM_EXEMPT_RE.search(prefix) and _COHORT_PREFIX_RE.search(prefix):
            continue

        years.add((y1, y2))
    return frozenset(years)


def resolve_year_multipliers(
    chunk_title: str,
    superseded_by: str | None,
    query_years: AbstractSet[AcademicYear],
    *,
    base_superseded_weight: float,
    year_mismatch_weight: float,
) -> tuple[float, float]:
    """Return ``(effective_superseded_weight, year_weight)`` conditional on explicit query years."""
    sup_default = base_superseded_weight if is_superseded(superseded_by) else 1.0
    if not query_years:
        return (sup_default, 1.0)
    doc_years = extract_academic_years(chunk_title)
    if not doc_years:
        return (sup_default, 1.0)
    if doc_years & query_years:
        return (1.0, 1.0)
    return (sup_default, year_mismatch_weight)
