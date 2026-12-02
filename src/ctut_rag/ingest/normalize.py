import math
import re
import unicodedata
from collections import Counter

from ctut_rag.ingest.models import ParsedPage

_HYPHEN_BREAK_RE = re.compile(r"([^\W\d_])([-\xad])[ \t]*\n[ \t]*([^\W\d_])")
_STANDALONE_PAGE_RE = re.compile(
    r"^\s*(?:(?:trang|page)\s*\d+(?:\s*/\s*\d+)?|[-–—]\s*\d+\s*[-–—]|\d+(?:\s*/\s*\d+)?)\s*$",
    flags=re.IGNORECASE,
)


def _replace_hyphen_break(match: re.Match[str]) -> str:
    left, hyphen, right = match.groups()
    if hyphen == "\xad":
        return f"{left}{right}"
    # Preserve hyphens in wrapped Vietnamese administrative codes/acronyms (e.g., QĐ-\nĐHKTCN).
    if left.isupper() or right.isupper():
        return f"{left}-{right}"
    return f"{left}{right}"


def normalize_text(text: str) -> str:
    """Apply Unicode NFC normalization, join hyphenated line breaks, and clean spacing."""
    if not text:
        return ""
    # Strip unpaired UTF-16 surrogates from malformed PDF font CMaps before NFC/UTF-8 I/O.
    cleaned = text.encode("utf-8", errors="ignore").decode("utf-8")
    cleaned = unicodedata.normalize("NFC", cleaned)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = cleaned.replace("\u00a0", " ").replace("\u200b", "").replace("\ufeff", "")
    cleaned = _HYPHEN_BREAK_RE.sub(_replace_hyphen_break, cleaned)
    cleaned = cleaned.replace("\u00ad", "")

    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in cleaned.split("\n")]
    joined = "\n".join(lines)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


def _edge_indices(lines: list[str], edge_count: int = 2) -> list[int]:
    non_empty = [idx for idx, line in enumerate(lines) if line.strip()]
    if not non_empty:
        return []
    head = non_empty[:edge_count]
    tail = non_empty[-edge_count:]
    return sorted(set(head + tail))


def _strip_edge_page_numbers(lines: list[str]) -> list[str]:
    edges = set(_edge_indices(lines, edge_count=2))
    return [
        line
        for idx, line in enumerate(lines)
        if not (idx in edges and _STANDALONE_PAGE_RE.match(line.strip()))
    ]


def strip_headers_footers(
    pages: list[ParsedPage],
    min_repeat_ratio: float = 0.6,
) -> list[ParsedPage]:
    """Strip edge page numbers and repeated edge headers/footers across >=60% of pages."""
    if not pages:
        return []

    page_lines: list[list[str]] = [
        _strip_edge_page_numbers(item.text.split("\n")) for item in pages
    ]

    repeated: set[str] = set()
    if len(page_lines) >= 3:
        threshold = max(2, math.ceil(len(page_lines) * min_repeat_ratio))
        line_doc_counts: Counter[str] = Counter()
        for lines in page_lines:
            candidates = {
                " ".join(lines[idx].split())
                for idx in _edge_indices(lines, edge_count=2)
                if lines[idx].strip() and not lines[idx].lstrip().startswith("|")
            }
            for cand in candidates:
                line_doc_counts[cand] += 1
        repeated = {line for line, count in line_doc_counts.items() if count >= threshold}

    result: list[ParsedPage] = []
    for orig, lines in zip(pages, page_lines, strict=True):
        if repeated:
            edges = set(_edge_indices(lines, edge_count=2))
            kept = [
                line
                for idx, line in enumerate(lines)
                if not (idx in edges and " ".join(line.split()) in repeated)
            ]
        else:
            kept = lines
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
        result.append(ParsedPage(page=orig.page, text=text, ocr_used=orig.ocr_used))
    return result
