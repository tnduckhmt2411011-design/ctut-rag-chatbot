import re
from pathlib import Path
from typing import Any

import docx
import olefile
import pymupdf
from bs4 import BeautifulSoup, Tag
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph

from ctut_rag.ingest.models import Document, ParsedPage
from ctut_rag.ingest.normalize import normalize_text, strip_headers_footers
from ctut_rag.ingest.ocr import NeedsOcrError, OcrEngine, ocr_pdf, recognize_pdf_pages

__all__ = [
    "NeedsOcrError",
    "OcrEngine",
    "ParsedPage",
    "ocr_pdf",
    "parse_doc",
    "parse_document",
    "parse_docx",
    "parse_html",
    "parse_pdf",
]

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_W_P_TAG = f"{{{_W_NS}}}p"
_W_TBL_TAG = f"{{{_W_NS}}}tbl"
_W_SDT_TAG = f"{{{_W_NS}}}sdt"
_W_SDT_CONTENT_TAG = f"{{{_W_NS}}}sdtContent"
_W_TXBX_CONTENT_TAG = f"{{{_W_NS}}}txbxContent"
_MC_ALTERNATE_TAG = f"{{{_MC_NS}}}AlternateContent"
_MC_CHOICE_TAG = f"{{{_MC_NS}}}Choice"
_MC_FALLBACK_TAG = f"{{{_MC_NS}}}Fallback"

_VIETNAMESE_DIACRITIC_RE = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩ"
    r"òóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ"
    r"ÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴÈÉẸẺẼÊỀẾỆỂỄÌÍỊỈĨ"
    r"ÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠÙÚỤỦŨƯỪỨỰỬỮỲÝỴỶỸĐ]"
)
_MIDWORD_GARBLE_RE = re.compile(
    r"[A-Za-z][~¢£¥§©®¶·¸¹º»¼½¾¿][A-Za-z]|[A-Za-z0-9][~¢][A-Za-z0-9]"
)


def _looks_like_garbled_ocr_layer(text: str) -> bool:
    """Detect broken non-Vietnamese pre-embedded OCR layers (ASCII mojibake symbols)."""
    letters = sum(ch.isalpha() for ch in text)
    if letters < 80:
        return False
    if len(_VIETNAMESE_DIACRITIC_RE.findall(text)) / letters >= 0.03:
        return False
    return len(_MIDWORD_GARBLE_RE.findall(text)) >= 4


def _rows_to_markdown_table(rows: list[list[str]]) -> str:
    cleaned_rows: list[list[str]] = []
    for row in rows:
        cells = [" ".join((cell or "").split()).replace("|", "\\|") for cell in row]
        if any(cells):
            cleaned_rows.append(cells)

    if not cleaned_rows:
        return ""

    num_cols = max(len(r) for r in cleaned_rows)
    padded = [r + [""] * (num_cols - len(r)) for r in cleaned_rows]
    non_empty_cols = [c for c in range(num_cols) if any(r[c] for r in padded)]
    if not non_empty_cols:
        return ""

    compact = [[r[c] for c in non_empty_cols] for r in padded]
    header = "| " + " | ".join(compact[0]) + " |"
    separator = "| " + " | ".join("---" for _ in compact[0]) + " |"
    body = ["| " + " | ".join(row) + " |" for row in compact[1:]]
    return "\n".join([header, separator, *body])


def _extract_pdf_page_content(page: pymupdf.Page) -> str:
    raw_text = page.get_text("text")
    if len(raw_text.strip()) < 15:
        return normalize_text(raw_text)

    table_regions: list[tuple[tuple[float, float, float, float], str]] = []
    # Only run costly find_tables() layout detection on pages with visible table ruling/lines.
    if len(page.get_drawings()) >= 4:
        try:
            finder = page.find_tables()
            for tbl in finder.tables:
                md = _rows_to_markdown_table(tbl.extract())
                if md:
                    table_regions.append((tuple(tbl.bbox), md))
        except Exception:
            table_regions = []

    if not table_regions:
        return normalize_text(raw_text)

    page_dict = page.get_text("dict")
    ordered_parts: list[tuple[float, float, str]] = []
    for block in page_dict.get("blocks", []):
        if block.get("type") != 0:
            continue

        seg_lines: list[str] = []
        seg_x0 = 0.0
        seg_y0 = 0.0

        for line in block.get("lines", []):
            lx0, ly0, lx1, ly1 = line.get("bbox", (0.0, 0.0, 0.0, 0.0))
            lcx, lcy = (lx0 + lx1) / 2.0, (ly0 + ly1) / 2.0
            inside_table = any(
                tx0 - 2 <= lcx <= tx1 + 2 and ty0 - 2 <= lcy <= ty1 + 2
                for (tx0, ty0, tx1, ty1), _ in table_regions
            )
            if inside_table:
                if seg_lines:
                    cleaned = normalize_text("\n".join(seg_lines))
                    if cleaned:
                        ordered_parts.append((seg_y0, seg_x0, cleaned))
                    seg_lines = []
                continue
            line_text = "".join(span.get("text", "") for span in line.get("spans", []))
            if not line_text.strip():
                continue
            if not seg_lines:
                seg_x0, seg_y0 = lx0, ly0
            seg_lines.append(line_text)
        if seg_lines:
            cleaned = normalize_text("\n".join(seg_lines))
            if cleaned:
                ordered_parts.append((seg_y0, seg_x0, cleaned))

    for (tx0, ty0, _, _), md in table_regions:
        ordered_parts.append((ty0, tx0, md))

    ordered_parts.sort(key=lambda item: (round(item[0], 1), item[1]))
    return normalize_text("\n\n".join(part for _, _, part in ordered_parts))


def parse_pdf(
    path: Path,
    ocr_engine: OcrEngine | None = None,
    min_text_chars_per_page: int = 30,
    ocr_dpi: int = 200,
    ocr_workers: int = 1,
) -> list[ParsedPage]:
    """Parse digital PDF text + tables with PyMuPDF, falling back to OCR for scanned pages."""
    raw_pages: list[tuple[int, str, bool]] = []
    total_chars = 0
    with pymupdf.open(path) as pdf:
        for idx, page in enumerate(pdf, start=1):
            text = _extract_pdf_page_content(page)
            total_chars += len(text)
            has_images = len(page.get_images()) > 0
            raw_pages.append((idx, text, has_images))

        scanned_indices = {
            idx
            for idx, text, has_images in raw_pages
            if (
                len(text) < min_text_chars_per_page
                and (has_images or total_chars < min_text_chars_per_page)
            )
            or (has_images and _looks_like_garbled_ocr_layer(text))
        }

        if scanned_indices:
            if ocr_engine is None:
                raise NeedsOcrError(
                    f"PDF requires OCR ({len(scanned_indices)}/{len(raw_pages)} scanned pages): "
                    f"{path}",
                    scanned_pages=len(scanned_indices),
                )
            ocr_texts = recognize_pdf_pages(
                pdf,
                sorted(scanned_indices),
                engine=ocr_engine,
                dpi=ocr_dpi,
                max_workers=ocr_workers,
            )
            parsed = [
                ParsedPage(
                    page=idx,
                    text=ocr_texts[idx] if idx in ocr_texts else text,
                    ocr_used=idx in ocr_texts,
                )
                for idx, text, _ in raw_pages
            ]
            return strip_headers_footers(parsed)

    parsed = [ParsedPage(page=idx, text=text, ocr_used=False) for idx, text, _ in raw_pages]
    return strip_headers_footers(parsed)


def _collect_txbx_contents(root: Any) -> list[Any]:
    found: list[Any] = []
    for child in root:
        if child.tag == _W_TXBX_CONTENT_TAG:
            found.append(child)
        elif child.tag == _MC_ALTERNATE_TAG:
            has_choice = child.find(_MC_CHOICE_TAG) is not None
            for branch in child:
                if has_choice and branch.tag == _MC_FALLBACK_TAG:
                    continue
                found.extend(_collect_txbx_contents(branch))
        else:
            found.extend(_collect_txbx_contents(child))
    return found


def _extract_docx_table_markdown(tbl_elem: CT_Tbl, document: Any) -> str:
    tbl = Table(tbl_elem, document)
    rows: list[list[str]] = []
    for row in tbl.rows:
        row_cells: list[str] = []
        seen_tcs: set[Any] = set()
        for cell in row.cells:
            if cell._tc in seen_tcs:
                continue
            seen_tcs.add(cell._tc)
            cell_parts: list[str] = []
            _extract_docx_container(cell._tc, document, cell_parts)
            row_cells.append(" ".join(p.replace("\n", " ") for p in cell_parts if p))
        rows.append(row_cells)
    return _rows_to_markdown_table(rows)


def _extract_docx_container(container: Any, document: Any, parts: list[str]) -> None:
    for child in container:
        if isinstance(child, CT_P) or child.tag == _W_P_TAG:
            text = Paragraph(child, document).text.strip()
            if text:
                parts.append(text)
            for txbx in _collect_txbx_contents(child):
                _extract_docx_container(txbx, document, parts)
        elif isinstance(child, CT_Tbl) or child.tag == _W_TBL_TAG:
            md = _extract_docx_table_markdown(child, document)
            if md:
                parts.append(md)
        elif child.tag == _W_SDT_TAG:
            sdt_content = child.find(_W_SDT_CONTENT_TAG)
            if sdt_content is not None:
                _extract_docx_container(sdt_content, document, parts)


def parse_docx(path: Path) -> list[ParsedPage]:
    """Parse a DOCX file preserving paragraph, table, SDT, and textbox order as Markdown."""
    document = docx.Document(path)
    parts: list[str] = []
    _extract_docx_container(document.element.body, document, parts)
    return [ParsedPage(page=None, text=normalize_text("\n\n".join(parts)))]


def _clean_ms_doc_raw_text(raw: str) -> str:
    # Unwrap Word field codes (\x13 ... \x14 visible \x15), resolving nested fields inside-out.
    while True:
        updated = re.sub(r"\x13[^\x13\x14\x15]*\x14([^\x13\x15]*)\x15", r"\1", raw)
        updated = re.sub(r"\x13[^\x13\x14\x15]*\x15", "", updated)
        if updated == raw:
            break
        raw = updated
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    raw = raw.replace("\x07\x07", "\n").replace("\x07", " | ")
    raw = raw.replace("\x0b", "\n").replace("\x0c", "\n")
    raw = re.sub(r"[\x00-\x08\x0e-\x1f]", "", raw)
    return normalize_text(raw)


def _decode_ms_doc_streams(word_doc: bytes, clx: bytes) -> str:
    """Extract ordered text pieces from MS-DOC WordDocument + Clx binary structures."""
    pos = 0
    while pos < len(clx):
        clxt = clx[pos]
        if clxt == 0x01:
            if pos + 3 > len(clx):
                raise ValueError("Truncated Prc block in MS-DOC Clx")
            cb_grpprl = int.from_bytes(clx[pos + 1 : pos + 3], "little", signed=True)
            if cb_grpprl < 0:
                raise ValueError("Invalid negative Prc size in MS-DOC Clx")
            pos += 3 + cb_grpprl
        elif clxt == 0x02:
            if pos + 5 > len(clx):
                raise ValueError("Truncated Pcdt header in MS-DOC Clx")
            lcb = int.from_bytes(clx[pos + 1 : pos + 5], "little")
            if pos + 5 + lcb > len(clx):
                raise ValueError("Truncated Pcdt piece table in MS-DOC Clx")
            plc_pcd = clx[pos + 5 : pos + 5 + lcb]
            break
        else:
            raise ValueError(f"Unexpected Clxt marker 0x{clxt:02x} in MS-DOC Clx")
    else:
        raise ValueError("Missing Pcdt piece table in MS-DOC Clx")

    if len(plc_pcd) < 12 or (len(plc_pcd) - 4) % 12 != 0:
        raise ValueError("Malformed PlcPcd length in MS-DOC")

    piece_count = (len(plc_pcd) - 4) // 12
    cps = [
        int.from_bytes(plc_pcd[i * 4 : (i + 1) * 4], "little")
        for i in range(piece_count + 1)
    ]
    pcd_offset = (piece_count + 1) * 4

    chunks: list[str] = []
    for idx in range(piece_count):
        char_count = cps[idx + 1] - cps[idx]
        if char_count <= 0:
            continue
        fc = int.from_bytes(
            plc_pcd[pcd_offset + idx * 8 + 2 : pcd_offset + idx * 8 + 6], "little"
        )
        if fc & 0x40000000:
            byte_off = (fc & 0x3FFFFFFF) // 2
            seg_end = byte_off + char_count
            if seg_end > len(word_doc):
                raise ValueError("Out-of-bounds CP1252 piece in MS-DOC WordDocument")
            chunks.append(word_doc[byte_off:seg_end].decode("cp1252", errors="replace"))
        else:
            byte_off = fc & 0x3FFFFFFF
            seg_end = byte_off + 2 * char_count
            if seg_end > len(word_doc):
                raise ValueError("Out-of-bounds UTF-16LE piece in MS-DOC WordDocument")
            chunks.append(word_doc[byte_off:seg_end].decode("utf-16-le", errors="replace"))

    return _clean_ms_doc_raw_text("".join(chunks))


def parse_doc(path: Path) -> list[ParsedPage]:
    """Parse a legacy binary OLE2 Microsoft Word (.doc) file into normalized UTF-8 text."""
    if not olefile.isOleFile(path):
        raise ValueError(f"Not a valid OLE2 .doc file: {path}")

    with olefile.OleFileIO(path) as ole:
        if not ole.exists("WordDocument"):
            raise ValueError(f"Missing WordDocument stream in .doc file: {path}")
        word_doc = ole.openstream("WordDocument").read()
        if len(word_doc) < 0x01AA:
            raise ValueError(f"WordDocument FIB header too short: {path}")

        w_ident = int.from_bytes(word_doc[0x0000:0x0002], "little")
        if w_ident != 0xA5EC:
            raise ValueError(f"Invalid MS-DOC wIdent 0x{w_ident:04x}: {path}")

        flags = int.from_bytes(word_doc[0x000A:0x000C], "little")
        if flags & 0x0100:
            raise ValueError(f"Encrypted MS-DOC file is not supported: {path}")

        table_name = "1Table" if (flags & 0x0200) else "0Table"
        if not ole.exists(table_name):
            raise ValueError(f"Missing {table_name} stream in .doc file: {path}")
        table_stream = ole.openstream(table_name).read()

        fc_clx = int.from_bytes(word_doc[0x01A2:0x01A6], "little")
        lcb_clx = int.from_bytes(word_doc[0x01A6:0x01AA], "little")
        if fc_clx + lcb_clx > len(table_stream):
            raise ValueError(f"Out-of-bounds Clx range in .doc file: {path}")
        clx = table_stream[fc_clx : fc_clx + lcb_clx]

    text = _decode_ms_doc_streams(word_doc, clx)
    return [ParsedPage(page=None, text=text)]


def _extract_html_table(table_tag: Tag) -> str:
    rows: list[list[str]] = []
    for tr in table_tag.find_all("tr"):
        if tr.find_parent("table") is not table_tag:
            continue
        cells = [
            cell.get_text(" ", strip=True)
            for cell in tr.find_all(["th", "td"])
            if cell.find_parent("table") is table_tag
        ]
        if cells:
            rows.append(cells)
    return _rows_to_markdown_table(rows)


def parse_html(path: Path) -> list[ParsedPage]:
    """Parse saved CTUT HTML, stripping nav/header noise and converting tables to Markdown."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    soup = BeautifulSoup(raw, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "aside", "footer", "noscript"]):
        tag.decompose()

    container = soup.find("main") or soup.find("body") or soup
    parts: list[str] = []
    block_names = (
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "p",
        "li",
        "table",
        "pre",
        "blockquote",
        "div",
    )
    for elem in container.find_all(block_names):
        if elem.find_parent(("table", "li", "blockquote", "pre")) is not None:
            continue
        if elem.name == "div" and elem.find(block_names) is not None:
            continue
        if elem.name == "table":
            md = _extract_html_table(elem)
            if md:
                parts.append(md)
        else:
            text = " ".join(elem.get_text(" ", strip=True).split())
            if text:
                parts.append(text)

    if not parts:
        fallback = " ".join(container.get_text(" ", strip=True).split())
        if fallback:
            parts.append(fallback)

    return [ParsedPage(page=None, text=normalize_text("\n\n".join(parts)))]


def parse_document(
    doc: Document,
    ocr_engine: OcrEngine | None = None,
    base_dir: Path | None = None,
    ocr_dpi: int = 200,
    ocr_workers: int = 1,
) -> list[ParsedPage]:
    """Dispatch parsing for PDF, DOCX, DOC, or HTML Document according to file extension."""
    raw_path = Path(doc.path)
    resolved = raw_path if (raw_path.is_absolute() or base_dir is None) else base_dir / raw_path
    if not resolved.is_file():
        raise FileNotFoundError(f"Document file not found: {resolved}")

    ext = resolved.suffix.lower()
    if ext == ".pdf":
        return parse_pdf(
            resolved, ocr_engine=ocr_engine, ocr_dpi=ocr_dpi, ocr_workers=ocr_workers
        )
    if ext == ".docx":
        return parse_docx(resolved)
    if ext == ".doc":
        return parse_doc(resolved)
    if ext in {".html", ".htm"}:
        return parse_html(resolved)
    raise ValueError(f"Unsupported document extension '{ext}' for {resolved}")
