import re
from collections.abc import Callable
from dataclasses import dataclass

from ctut_rag.ingest.models import Chunk, Document, ParsedPage

_CHUONG_RE = re.compile(
    r"^\s*chương\s+([IVXLCDM]+|\d+)\b(?:\s*[:.\-–—]\s*(.*))?$",
    flags=re.IGNORECASE,
)
_DIEU_RE = re.compile(
    r"^\s*điều\s+(\d+)\b(?:\s*[:.\-–—]|\s|$)",
    flags=re.IGNORECASE,
)
_KHOAN_RE = re.compile(r"^\s*\d+\.\s+\S")
_TABLE_SEP_RE = re.compile(r"^\s*\|(?:\s*:?-{2,}:?\s*\|)+\s*$")


def whitespace_tokens(text: str) -> int:
    """Count whitespace-separated tokens for fast offline chunk budgeting."""
    return len(text.split())


@dataclass(slots=True)
class _ProseBlock:
    page: int | None
    text: str


@dataclass(slots=True)
class _TableBlock:
    page: int | None
    header: str
    separator: str
    rows: list[str]


_Block = _ProseBlock | _TableBlock


@dataclass(slots=True)
class _Section:
    chapter: str | None
    article: str | None
    blocks: list[_Block]


def _build_prefix(title: str, chapter: str | None, article: str | None) -> str:
    parts = [title.strip()]
    if chapter:
        parts.append(chapter.strip())
    if article:
        parts.append(article.strip())
    return " > ".join(p for p in parts if p)


def _format_chunk_text(prefix: str, body: str) -> str:
    stripped_body = body.strip()
    return f"{prefix}\n{stripped_body}" if stripped_body else prefix


def _is_standalone_chapter_subtitle(line: str) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 120:
        return False
    if stripped.startswith("|") or _DIEU_RE.match(stripped) or _KHOAN_RE.match(stripped):
        return False
    if _CHUONG_RE.match(stripped):
        return False
    if stripped.endswith("."):
        return False
    return True


def _parse_sections(pages: list[ParsedPage]) -> list[_Section]:
    raw_lines: list[tuple[int | None, str]] = []
    for page_obj in pages:
        if not page_obj.text:
            continue
        for line in page_obj.text.split("\n"):
            raw_lines.append((page_obj.page, line))

    sections: list[_Section] = []
    current_chapter: str | None = None
    current_article: str | None = None
    current_lines: list[tuple[int | None, str]] = []

    def _flush_current_lines() -> None:
        if not current_lines:
            return
        blocks = _lines_to_blocks(current_lines, inside_article=current_article is not None)
        if blocks:
            sections.append(
                _Section(
                    chapter=current_chapter,
                    article=current_article,
                    blocks=blocks,
                )
            )
        current_lines.clear()

    idx = 0
    total = len(raw_lines)
    while idx < total:
        page_num, line = raw_lines[idx]
        stripped = line.strip()
        is_table_line = stripped.startswith("|")

        if not is_table_line:
            chuong_match = _CHUONG_RE.match(stripped)
            if chuong_match:
                _flush_current_lines()
                roman_or_num = chuong_match.group(1).upper()
                subtitle = (chuong_match.group(2) or "").strip()
                if not subtitle:
                    look = idx + 1
                    while look < total and not raw_lines[look][1].strip():
                        look += 1
                    if look < total and _is_standalone_chapter_subtitle(raw_lines[look][1]):
                        subtitle = raw_lines[look][1].strip()
                        idx = look
                current_chapter = (
                    f"Chương {roman_or_num}: {subtitle}"
                    if subtitle
                    else f"Chương {roman_or_num}"
                )
                current_article = None
                idx += 1
                continue

            dieu_match = _DIEU_RE.match(stripped)
            if dieu_match:
                _flush_current_lines()
                current_article = f"Điều {int(dieu_match.group(1))}"
                current_lines.append((page_num, line))
                idx += 1
                continue

        current_lines.append((page_num, line))
        idx += 1

    _flush_current_lines()
    return sections


def _lines_to_blocks(
    lines: list[tuple[int | None, str]],
    inside_article: bool,
) -> list[_Block]:
    blocks: list[_Block] = []
    para_lines: list[str] = []
    para_page: int | None = None

    def _flush_para() -> None:
        nonlocal para_page
        if para_lines:
            text = "\n".join(para_lines).strip()
            if text:
                blocks.append(_ProseBlock(page=para_page, text=text))
            para_lines.clear()
            para_page = None

    idx = 0
    total = len(lines)
    while idx < total:
        page_num, line = lines[idx]
        stripped = line.strip()

        if (
            stripped.startswith("|")
            and idx + 1 < total
            and _TABLE_SEP_RE.match(lines[idx + 1][1].strip())
        ):
            _flush_para()
            header = stripped
            separator = lines[idx + 1][1].strip()
            table_page = page_num
            rows: list[str] = []
            idx += 2
            while idx < total and lines[idx][1].strip().startswith("|"):
                rows.append(lines[idx][1].strip())
                idx += 1
            blocks.append(
                _TableBlock(page=table_page, header=header, separator=separator, rows=rows)
            )
            continue

        if not stripped:
            _flush_para()
            idx += 1
            continue

        if inside_article and para_lines and _KHOAN_RE.match(stripped):
            _flush_para()

        if not para_lines:
            para_page = page_num
        para_lines.append(stripped)
        idx += 1

    _flush_para()
    return blocks


def _tail_overlap_text(
    text: str,
    overlap_tokens: int,
    count_tokens: Callable[[str], int],
) -> str:
    if overlap_tokens <= 0 or not text.strip():
        return ""
    words = text.split()
    tail = words[-overlap_tokens:]
    candidate = " ".join(tail)
    if count_tokens(candidate) <= overlap_tokens:
        return candidate

    lo = 1
    hi = len(tail) - 1
    best = ""
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = " ".join(tail[-mid:])
        if count_tokens(cand) <= overlap_tokens:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _split_oversized_prose(
    text: str,
    prefix: str,
    max_tokens: int,
    overlap_tokens: int,
    count_tokens: Callable[[str], int],
) -> list[str]:
    words = text.split()
    if not words:
        return []

    segments: list[str] = []
    start = 0
    total = len(words)
    while start < total:
        best = start + 1
        lo = start + 1
        hi = total
        while lo <= hi:
            mid = (lo + hi) // 2
            candidate_body = " ".join(words[start:mid])
            if count_tokens(_format_chunk_text(prefix, candidate_body)) <= max_tokens:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        segments.append(" ".join(words[start:best]))
        if best >= total:
            break
        start = max(start + 1, best - overlap_tokens)
    return segments


def _split_table_block(
    table: _TableBlock,
    prefix: str,
    max_tokens: int,
    count_tokens: Callable[[str], int],
) -> list[str]:
    head = f"{table.header}\n{table.separator}"
    if not table.rows:
        return [head]

    bodies: list[str] = []
    batch: list[str] = []
    for row in table.rows:
        candidate = f"{head}\n" + "\n".join([*batch, row])
        if batch and count_tokens(_format_chunk_text(prefix, candidate)) > max_tokens:
            bodies.append(f"{head}\n" + "\n".join(batch))
            batch = [row]
        else:
            batch.append(row)
    if batch:
        bodies.append(f"{head}\n" + "\n".join(batch))
    return bodies


def _chunk_section(
    doc_title: str,
    section: _Section,
    max_tokens: int,
    overlap_tokens: int,
    count_tokens: Callable[[str], int],
) -> list[tuple[str | None, int | None, str]]:
    prefix = _build_prefix(doc_title, section.chapter, section.article)
    emitted: list[tuple[str | None, int | None, str]] = []
    buf_parts: list[str] = []
    buf_page: int | None = None
    prev_overlap: str | None = None

    def _flush_prose() -> None:
        nonlocal buf_page, prev_overlap
        if not buf_parts:
            return
        body = "\n\n".join(buf_parts)
        emitted.append((section.article, buf_page, _format_chunk_text(prefix, body)))
        prev_overlap = _tail_overlap_text(body, overlap_tokens, count_tokens)
        buf_parts.clear()
        buf_page = None

    for block in section.blocks:
        if isinstance(block, _TableBlock):
            full_table = (
                f"{block.header}\n{block.separator}\n" + "\n".join(block.rows)
                if block.rows
                else f"{block.header}\n{block.separator}"
            )
            candidate = "\n\n".join([*buf_parts, full_table])
            if count_tokens(_format_chunk_text(prefix, candidate)) <= max_tokens:
                if not buf_parts:
                    buf_page = block.page
                buf_parts.append(full_table)
            else:
                _flush_prose()
                for tbl_body in _split_table_block(block, prefix, max_tokens, count_tokens):
                    emitted.append(
                        (section.article, block.page, _format_chunk_text(prefix, tbl_body))
                    )
                prev_overlap = None
            continue

        candidate = "\n\n".join([*buf_parts, block.text])
        if count_tokens(_format_chunk_text(prefix, candidate)) <= max_tokens:
            if not buf_parts:
                buf_page = block.page
            buf_parts.append(block.text)
            continue

        _flush_prose()
        if prev_overlap:
            with_overlap = f"{prev_overlap}\n\n{block.text}"
            if count_tokens(_format_chunk_text(prefix, with_overlap)) <= max_tokens:
                buf_parts.append(with_overlap)
                buf_page = block.page
                continue

        if count_tokens(_format_chunk_text(prefix, block.text)) <= max_tokens:
            buf_parts.append(block.text)
            buf_page = block.page
        else:
            segments = _split_oversized_prose(
                block.text,
                prefix=prefix,
                max_tokens=max_tokens,
                overlap_tokens=overlap_tokens,
                count_tokens=count_tokens,
            )
            for seg in segments[:-1]:
                emitted.append((section.article, block.page, _format_chunk_text(prefix, seg)))
            if segments:
                buf_parts.append(segments[-1])
                buf_page = block.page
            prev_overlap = None

    _flush_prose()
    return emitted


def chunk_document(
    doc: Document,
    pages: list[ParsedPage],
    max_tokens: int = 500,
    overlap_tokens: int = 40,
    count_tokens: Callable[[str], int] = whitespace_tokens,
) -> list[Chunk]:
    """Split a parsed document into structure-aware chunks along Chương/Điều/Khoản & tables."""
    if max_tokens < 1:
        raise ValueError(f"max_tokens must be >= 1, got {max_tokens}")
    if overlap_tokens < 0 or overlap_tokens >= max_tokens:
        raise ValueError(
            f"overlap_tokens must be in [0, max_tokens), got {overlap_tokens} (max={max_tokens})"
        )

    sections = _parse_sections(pages)
    if not sections:
        return []

    raw_chunks: list[tuple[str | None, int | None, str]] = []
    for section in sections:
        raw_chunks.extend(
            _chunk_section(doc.title, section, max_tokens, overlap_tokens, count_tokens)
        )

    return [
        Chunk(
            id=f"{doc.doc_id}:{idx}",
            doc_id=doc.doc_id,
            text=chunk_text,
            title=doc.title,
            article=article,
            page=page_num,
            effective=doc.effective,
            issued_date=doc.issued_date,
            source_url=doc.source_url,
            cohort_from=doc.cohort_from,
            cohort_to=doc.cohort_to,
        )
        for idx, (article, page_num, chunk_text) in enumerate(raw_chunks)
    ]
