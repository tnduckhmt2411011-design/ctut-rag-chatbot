import re
from collections.abc import Callable
from dataclasses import dataclass

from ctut_rag.ingest.models import Chunk, Document, ParsedPage

__all__ = ["chunk_document", "whitespace_tokens"]

_CHUONG_RE = re.compile(
    r"^\s*chương\s+([IVXLCDM]+|\d+)\b(?:\s*[:.\-–—]\s*(.*))?$",
    flags=re.IGNORECASE,
)
_DIEU_PUNCT_RE = re.compile(
    r"^\s*điều\s+(\d+)\s*(?:[:.\-–—]\s*(.*)|$)",
    flags=re.IGNORECASE,
)
_DIEU_COMMA_RE = re.compile(
    r"^\s*điều\s+(\d+),\s+([^\W\d_].*)$",
    flags=re.IGNORECASE,
)
_CITATION_START_RE = re.compile(
    r"^(?:điều|khoản|điểm|mục|nghị\s+định|thông\s+tư|quy\s+chế|quy\s+định|"
    r"luật|văn\s+bản|này|của|và)\b",
    flags=re.IGNORECASE,
)
_PHU_LUC_RE = re.compile(
    r"^\s*(?:[A-Z]\.\s*)?phụ\s+lục"
    r"(?:\s+(?:[IVXLCDM]+|\d+)(?:\s*[:.\-–—]\s*.*)?|\s*[:.\-–—]\s*.*|\s*)$",
    flags=re.IGNORECASE,
)
_NOI_NHAN_RE = re.compile(r"^\s*nơi\s+nhận\s*:?(?:\s|$)", flags=re.IGNORECASE)
_BANNER_RE = re.compile(
    r"cộng\s+hòa\s+xã\s+hội\s+chủ\s+nghĩa\s+việt\s+nam",
    flags=re.IGNORECASE,
)
_KHOAN_RE = re.compile(r"^\s*\d+\.\s+\S")
_TABLE_SEP_RE = re.compile(r"^\s*\|(?:\s*:?-{2,}:?\s*\|)+\s*$")


def whitespace_tokens(text: str) -> int:
    """Count whitespace-separated tokens for fast offline chunk budgeting."""
    return len(text.split())


@dataclass(slots=True)
class _ProseBlock:
    lines: list[tuple[int | None, str]]

    @property
    def page(self) -> int | None:
        return self.lines[0][0] if self.lines else None

    @property
    def text(self) -> str:
        return "\n".join(text for _, text in self.lines)


@dataclass(slots=True)
class _TableBlock:
    page: int | None
    header: str
    separator: str
    rows: list[tuple[int | None, str]]


_Block = _ProseBlock | _TableBlock


@dataclass(slots=True)
class _Section:
    chapter: str | None
    article: str | None
    article_heading: str | None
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


def _fit_prefix(
    title: str,
    chapter: str | None,
    article: str | None,
    max_tokens: int,
    count_tokens: Callable[[str], int],
) -> str:
    max_prefix = max(1, max_tokens // 2) if max_tokens >= 4 else max(1, max_tokens - 1)
    short_chapter = chapter.split(": ", 1)[0] if (chapter and ": " in chapter) else chapter
    candidates = [
        _build_prefix(title, chapter, article),
        _build_prefix(title, short_chapter, article),
        _build_prefix(title, None, article),
        _build_prefix(title, None, None),
    ]
    for cand in candidates:
        if cand and count_tokens(cand) <= max_prefix:
            return cand

    # Fallback when even bare title exceeds max_prefix (tiny synthetic max_tokens).
    words = (candidates[-1] or title).split()
    if not words:
        return ""
    lo, hi, best = 1, len(words), words[0]
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = " ".join(words[:mid])
        if count_tokens(cand) <= max_prefix:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _match_dieu_heading(stripped: str) -> tuple[str, str] | None:
    if not stripped or stripped.startswith("|") or stripped.endswith(";"):
        return None
    punct_match = _DIEU_PUNCT_RE.match(stripped)
    if punct_match:
        return f"Điều {int(punct_match.group(1))}", stripped
    comma_match = _DIEU_COMMA_RE.match(stripped)
    if comma_match:
        rest = comma_match.group(2).strip()
        if (
            rest
            and rest[0].isupper()
            and not _CITATION_START_RE.match(rest)
            and not stripped.endswith(".")
        ):
            return f"Điều {int(comma_match.group(1))}", stripped
    return None


def _is_phu_luc_heading(stripped: str) -> bool:
    return (
        bool(stripped)
        and len(stripped) <= 120
        and not stripped.startswith("|")
        and not stripped.endswith((".", ";"))
        and bool(_PHU_LUC_RE.match(stripped))
    )


def _is_all_caps_heading(line: str) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 120 or stripped.startswith("|"):
        return False
    if stripped.endswith((".", ";")):
        return False
    if (
        _CHUONG_RE.match(stripped)
        or _match_dieu_heading(stripped) is not None
        or _KHOAN_RE.match(stripped)
        or _is_phu_luc_heading(stripped)
        or _NOI_NHAN_RE.match(stripped)
        or _BANNER_RE.search(stripped)
    ):
        return False
    letters = [ch for ch in stripped if ch.isalpha()]
    if len(letters) < 2:
        return False
    return (sum(ch.isupper() for ch in letters) / len(letters)) >= 0.85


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
    current_article_heading: str | None = None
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
                    article_heading=current_article_heading,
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
                    if look < total and not raw_lines[look][1].strip():
                        look += 1
                    sub_parts: list[str] = []
                    last_consumed = idx
                    while len(sub_parts) < 3 and look < total:
                        cand = raw_lines[look][1].strip()
                        if not _is_all_caps_heading(cand):
                            break
                        combined = " ".join([*sub_parts, cand])
                        if len(combined) > 160:
                            break
                        sub_parts.append(cand)
                        last_consumed = look
                        look += 1
                    if sub_parts:
                        subtitle = " ".join(sub_parts)
                        idx = last_consumed
                current_chapter = (
                    f"Chương {roman_or_num}: {subtitle}"
                    if subtitle
                    else f"Chương {roman_or_num}"
                )
                current_article = None
                current_article_heading = None
                idx += 1
                continue

            if _is_phu_luc_heading(stripped):
                _flush_current_lines()
                current_article = None
                current_article_heading = None
                current_chapter = stripped
                current_lines.append((page_num, line))
                idx += 1
                continue

            if current_article is not None and (
                (_NOI_NHAN_RE.match(stripped) and len(stripped) <= 80)
                or _BANNER_RE.search(stripped)
            ):
                _flush_current_lines()
                current_article = None
                current_article_heading = None
                current_chapter = None
                current_lines.append((page_num, line))
                idx += 1
                continue

            dieu_match = _match_dieu_heading(stripped)
            if dieu_match is not None:
                _flush_current_lines()
                article_label, heading_line = dieu_match
                current_article = article_label
                current_article_heading = heading_line if len(heading_line) <= 160 else None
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
    para_lines: list[tuple[int | None, str]] = []

    def _flush_para() -> None:
        if para_lines:
            blocks.append(_ProseBlock(lines=list(para_lines)))
            para_lines.clear()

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
            rows: list[tuple[int | None, str]] = []
            idx += 2
            while idx < total:
                row_page, raw_row = lines[idx]
                cand = raw_row.strip()
                if not cand.startswith("|"):
                    break
                if idx + 1 < total and _TABLE_SEP_RE.match(lines[idx + 1][1].strip()):
                    if cand == header:
                        idx += 2
                        continue
                    break
                if _TABLE_SEP_RE.match(cand):
                    break
                rows.append((row_page, cand))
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

        para_lines.append((page_num, stripped))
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
    lines: list[tuple[int | None, str]],
    first_prefix: str,
    cont_prefix: str,
    max_tokens: int,
    overlap_tokens: int,
    count_tokens: Callable[[str], int],
) -> list[tuple[int | None, str, str]]:
    words: list[str] = []
    word_pages: list[int | None] = []
    for page_num, line in lines:
        for word in line.split():
            words.append(word)
            word_pages.append(page_num)
    if not words:
        return []

    segments: list[tuple[int | None, str, str]] = []
    start = 0
    prev_best: int | None = None
    total = len(words)

    while start < total:
        seg_prefix = first_prefix if not segments else cont_prefix
        best = start + 1
        lo = start + 1
        hi = total
        while lo <= hi:
            mid = (lo + hi) // 2
            candidate_body = " ".join(words[start:mid])
            if count_tokens(_format_chunk_text(seg_prefix, candidate_body)) <= max_tokens:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1

        content_idx = start if prev_best is None else min(prev_best, best - 1)
        seg_page = word_pages[content_idx]
        segments.append((seg_page, seg_prefix, " ".join(words[start:best])))
        if best >= total:
            break

        prev_best = best
        if overlap_tokens <= 0:
            start = best
        else:
            lo_ov = start + 1
            hi_ov = best
            ov_start = best
            while lo_ov <= hi_ov:
                mid_ov = (lo_ov + hi_ov) // 2
                if count_tokens(" ".join(words[mid_ov:best])) <= overlap_tokens:
                    ov_start = mid_ov
                    hi_ov = mid_ov - 1
                else:
                    lo_ov = mid_ov + 1
            start = ov_start
    return segments


def _split_table_block(
    table: _TableBlock,
    first_prefix: str,
    cont_prefix: str,
    max_tokens: int,
    count_tokens: Callable[[str], int],
) -> list[tuple[int | None, str, str]]:
    head = f"{table.header}\n{table.separator}"
    if not table.rows:
        if count_tokens(_format_chunk_text(first_prefix, head)) <= max_tokens:
            return [(table.page, first_prefix, head)]
        return _split_oversized_prose(
            [(table.page, table.header)],
            first_prefix=first_prefix,
            cont_prefix=cont_prefix,
            max_tokens=max_tokens,
            overlap_tokens=0,
            count_tokens=count_tokens,
        )

    out: list[tuple[int | None, str, str]] = []
    batch: list[tuple[int | None, str]] = []

    def _active_prefix() -> str:
        return first_prefix if not out else cont_prefix

    def _safe_table_prefix(base_prefix: str) -> str:
        budget = max(1, (max_tokens * 3) // 4)
        cand_prefix = f"{base_prefix}\n{head}"
        if count_tokens(cand_prefix) <= budget or count_tokens(cand_prefix) < max_tokens - 10:
            return cand_prefix
        return base_prefix

    oversized_head = count_tokens(_format_chunk_text(first_prefix, head)) > max_tokens
    if oversized_head:
        out.extend(
            _split_oversized_prose(
                [(table.page, table.header)],
                first_prefix=first_prefix,
                cont_prefix=cont_prefix,
                max_tokens=max_tokens,
                overlap_tokens=0,
                count_tokens=count_tokens,
            )
        )

    for row_page, row_text in table.rows:
        cur_prefix = _active_prefix()
        batch_texts = [text for _, text in batch]
        candidate = (
            "\n".join([*batch_texts, row_text])
            if oversized_head
            else f"{head}\n" + "\n".join([*batch_texts, row_text])
        )
        if count_tokens(_format_chunk_text(cur_prefix, candidate)) <= max_tokens:
            batch.append((row_page, row_text))
            continue

        if batch:
            joined = "\n".join(batch_texts)
            body = joined if oversized_head else f"{head}\n{joined}"
            out.append((batch[0][0], cur_prefix, body))
            batch = []

        cur_prefix = _active_prefix()
        single_cand = row_text if oversized_head else f"{head}\n{row_text}"
        if count_tokens(_format_chunk_text(cur_prefix, single_cand)) <= max_tokens:
            batch = [(row_page, row_text)]
        else:
            row_prefix = cur_prefix if oversized_head else _safe_table_prefix(cur_prefix)
            row_segs = _split_oversized_prose(
                [(row_page, row_text)],
                first_prefix=row_prefix,
                cont_prefix=row_prefix,
                max_tokens=max_tokens,
                overlap_tokens=0,
                count_tokens=count_tokens,
            )
            for seg_page, used_prefix, seg_text in row_segs:
                out.append((seg_page, used_prefix, seg_text))

    if batch:
        batch_texts = [t for _, t in batch]
        body = "\n".join(batch_texts) if oversized_head else f"{head}\n" + "\n".join(batch_texts)
        out.append((batch[0][0], _active_prefix(), body))
    return out


def _chunk_section(
    doc_title: str,
    section: _Section,
    max_tokens: int,
    overlap_tokens: int,
    count_tokens: Callable[[str], int],
) -> list[tuple[str | None, int | None, str]]:
    base_prefix = _fit_prefix(
        doc_title,
        section.chapter,
        section.article,
        max_tokens=max_tokens,
        count_tokens=count_tokens,
    )
    heading = section.article_heading
    if (
        heading
        and count_tokens(heading) <= max(1, max_tokens // 4)
        and count_tokens(f"{base_prefix}\n{heading}") < max_tokens
    ):
        cont_prefix = f"{base_prefix}\n{heading}"
    else:
        cont_prefix = base_prefix

    emitted: list[tuple[str | None, int | None, str]] = []
    # Each buffered item tracks (is_table, page, text).
    buf_items: list[tuple[bool, int | None, str]] = []
    prev_overlap: str | None = None

    def _current_prefix() -> str:
        return base_prefix if not emitted else cont_prefix

    def _flush_buffer() -> None:
        nonlocal prev_overlap
        if not buf_items:
            return
        cur_prefix = _current_prefix()
        body = "\n\n".join(text for _, _, text in buf_items)
        emitted.append((section.article, buf_items[0][1], _format_chunk_text(cur_prefix, body)))
        if buf_items[-1][0]:
            prev_overlap = None
        else:
            trailing_prose: list[str] = []
            for is_tbl, _, text in reversed(buf_items):
                if is_tbl:
                    break
                trailing_prose.append(text)
            prose_tail = "\n\n".join(reversed(trailing_prose))
            prev_overlap = _tail_overlap_text(prose_tail, overlap_tokens, count_tokens)
        buf_items.clear()

    for block in section.blocks:
        if isinstance(block, _TableBlock):
            full_table = (
                f"{block.header}\n{block.separator}\n" + "\n".join(t for _, t in block.rows)
                if block.rows
                else f"{block.header}\n{block.separator}"
            )
            cur_prefix = _current_prefix()
            candidate = "\n\n".join([*(text for _, _, text in buf_items), full_table])
            if count_tokens(_format_chunk_text(cur_prefix, candidate)) <= max_tokens:
                buf_items.append((True, block.page, full_table))
            else:
                _flush_buffer()
                tbl_chunks = _split_table_block(
                    block,
                    first_prefix=_current_prefix(),
                    cont_prefix=cont_prefix,
                    max_tokens=max_tokens,
                    count_tokens=count_tokens,
                )
                for tbl_page, used_prefix, tbl_body in tbl_chunks:
                    emitted.append(
                        (section.article, tbl_page, _format_chunk_text(used_prefix, tbl_body))
                    )
                prev_overlap = None
            continue

        cur_prefix = _current_prefix()
        block_text = block.text
        candidate = "\n\n".join([*(text for _, _, text in buf_items), block_text])
        if count_tokens(_format_chunk_text(cur_prefix, candidate)) <= max_tokens:
            buf_items.append((False, block.page, block_text))
            continue

        _flush_buffer()
        cur_prefix = _current_prefix()
        if prev_overlap:
            with_overlap = f"{prev_overlap}\n\n{block_text}"
            if count_tokens(_format_chunk_text(cur_prefix, with_overlap)) <= max_tokens:
                buf_items.append((False, block.page, with_overlap))
                continue

        if count_tokens(_format_chunk_text(cur_prefix, block_text)) <= max_tokens:
            buf_items.append((False, block.page, block_text))
        else:
            segments = _split_oversized_prose(
                block.lines,
                first_prefix=cur_prefix,
                cont_prefix=cont_prefix,
                max_tokens=max_tokens,
                overlap_tokens=overlap_tokens,
                count_tokens=count_tokens,
            )
            for seg_page, used_prefix, seg_text in segments[:-1]:
                emitted.append(
                    (section.article, seg_page, _format_chunk_text(used_prefix, seg_text))
                )
            if segments:
                last_page, last_prefix, last_text = segments[-1]
                # Keep last segment ready for trailing small blocks only if prefix aligns cleanly.
                if last_prefix == _current_prefix():
                    buf_items.append((False, last_page, last_text))
                else:
                    emitted.append(
                        (section.article, last_page, _format_chunk_text(last_prefix, last_text))
                    )
            prev_overlap = None

    _flush_buffer()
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
            doc_type=doc.doc_type,
            doc_tier=doc.doc_tier,
            superseded_by=doc.superseded_by,
        )
        for idx, (article, page_num, chunk_text) in enumerate(raw_chunks)
    ]
