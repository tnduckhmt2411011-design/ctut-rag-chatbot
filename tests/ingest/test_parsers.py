from datetime import date
from pathlib import Path

import docx
import pymupdf
import pytest
from docx.oxml import parse_xml

from ctut_rag.ingest.models import Document, ParsedPage
from ctut_rag.ingest.parsers import (
    _clean_ms_doc_raw_text,
    _decode_ms_doc_streams,
    parse_doc,
    parse_document,
    parse_docx,
    parse_html,
    parse_pdf,
)

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


def test_parse_docx_keeps_paragraph_order() -> None:
    pages = parse_docx(FIXTURES_DIR / "sample.docx")

    assert len(pages) == 1
    assert pages[0].page is None
    text = pages[0].text
    idx_open = text.index("Đoạn mở đầu quy chế")
    idx_table = text.index("| Học lực | Điểm |")
    idx_close = text.index("Đoạn kết luận sau bảng")
    assert idx_open < idx_table < idx_close


def test_parse_docx_table_becomes_markdown_table() -> None:
    pages = parse_docx(FIXTURES_DIR / "sample.docx")
    text = pages[0].text

    assert "| Học lực | Điểm |" in text
    assert "| --- | --- |" in text
    assert "| Giỏi | 3.20 - 3.59 |" in text


def test_parse_pdf_returns_page_numbers() -> None:
    doc = Document(
        doc_id="sample-text",
        title="Mẫu quy chế văn bản",
        doc_type="quy_che_dao_tao",
        source_url="https://ctuet.edu.vn/sample.pdf",
        issued_date=date(2025, 4, 3),
        effective=True,
        path=str(FIXTURES_DIR / "sample_text.pdf"),
    )

    pages = parse_document(doc)

    assert [p.page for p in pages] == [1, 2, 3]
    assert "TRƯỜNG ĐẠI HỌC KỸ THUẬT – CÔNG NGHỆ CẦN THƠ" not in pages[0].text
    assert "Điều 1. Quy định chung" in pages[0].text
    assert "| Xếp loại | Điểm hệ 4 |" in pages[1].text
    assert "| Giỏi | 3.20" in pages[1].text
    assert "\n1" not in pages[0].text
    assert pages == parse_pdf(FIXTURES_DIR / "sample_text.pdf")


def test_parse_html_strips_nav_and_converts_table_to_markdown() -> None:
    pages = parse_html(FIXTURES_DIR / "sample.html")

    assert len(pages) == 1
    assert isinstance(pages[0], ParsedPage)
    text = pages[0].text
    assert "ignore script noise" not in text
    assert "Trang chủ" not in text
    assert "Quy định học vụ CTUT" in text
    assert "| Mục | Mức |" in text
    assert "| Giỏi | 3.20 |" in text


def test_parse_doc_extracts_vietnamese_ole2_text(tmp_path: Path) -> None:
    sample_text = "ĐƠN ĐỀ NGHỊ MIỄN, GIẢM HỌC PHÍ\rNghị định 238/2025/NĐ-CP"
    utf16_payload = sample_text.encode("utf-16-le")
    word_doc = bytearray(2048)
    offset = 1024
    word_doc[offset : offset + len(utf16_payload)] = utf16_payload

    # Build minimal FIB + Clx/PlcPcd with 1 Unicode piece pointing at offset=1024
    word_doc[0x000A:0x000C] = (0x0200).to_bytes(2, "little")  # fWhichTblStm=1 -> 1Table
    fc_clx_pos = 0x01A2
    word_doc[fc_clx_pos : fc_clx_pos + 4] = (0).to_bytes(4, "little")

    cp_count = len(sample_text)
    plc_pcd = bytearray()
    plc_pcd.extend((0).to_bytes(4, "little"))
    plc_pcd.extend(cp_count.to_bytes(4, "little"))
    # Piece descriptor (8 bytes): flags(2), fc(4), prm(2) -> bit 30 clear means Unicode UTF-16LE
    plc_pcd.extend((0).to_bytes(2, "little"))
    plc_pcd.extend(offset.to_bytes(4, "little"))
    plc_pcd.extend((0).to_bytes(2, "little"))

    clx = bytes([0x02]) + len(plc_pcd).to_bytes(4, "little") + bytes(plc_pcd)
    word_doc[fc_clx_pos + 4 : fc_clx_pos + 8] = len(clx).to_bytes(4, "little")

    extracted = _decode_ms_doc_streams(bytes(word_doc), clx)
    assert "ĐƠN ĐỀ NGHỊ MIỄN, GIẢM HỌC PHÍ" in extracted
    assert "Nghị định 238/2025/NĐ-CP" in extracted

    # Corrupt non-OLE2 .doc fails explicitly
    bad_doc = tmp_path / "invalid.doc"
    bad_doc.write_bytes(b"not an ole2 file")
    with pytest.raises(ValueError):
        parse_doc(bad_doc)


def test_parse_pdf_preserves_heading_and_footnote_around_table(tmp_path: Path) -> None:
    pdf_path = tmp_path / "straddle_table.pdf"
    doc = pymupdf.open()
    page = doc.new_page()

    # Draw a bordered 2x2 table grid so PyMuPDF find_tables() detects it.
    for rect in [
        pymupdf.Rect(50, 100, 220, 122),
        pymupdf.Rect(220, 100, 420, 122),
        pymupdf.Rect(50, 122, 220, 144),
        pymupdf.Rect(220, 122, 420, 144),
    ]:
        page.draw_rect(rect, width=1)

    page.insert_text((50, 96), "VIII. KET QUA THUC HIEN")
    page.insert_text((58, 115), "Muc")
    page.insert_text((228, 115), "Gia tri")
    page.insert_text((58, 137), "Tin chi")
    page.insert_text((228, 137), "120")
    page.insert_text((50, 156), "Ghi chu: Ap dung tu Khoa 2025")
    doc.save(pdf_path)
    doc.close()

    pages = parse_pdf(pdf_path)
    assert len(pages) == 1
    text = pages[0].text
    assert "VIII. KET QUA THUC HIEN" in text
    assert "| Muc | Gia tri |" in text
    assert "| Tin chi | 120 |" in text
    assert "Ghi chu: Ap dung tu Khoa 2025" in text


def test_parse_docx_extracts_textbox_deduplicates_fallback_and_merged_cells(
    tmp_path: Path,
) -> None:
    document = docx.Document()
    tbl = document.add_table(rows=2, cols=2)
    tbl.cell(0, 0).merge(tbl.cell(0, 1))
    tbl.cell(0, 0).text = "Tiêu đề gộp"
    tbl.cell(1, 0).text = "Khoa"
    tbl.cell(1, 1).text = "CNTT"

    p = document.add_paragraph()
    alt_xml = (
        '<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
        "  <mc:AlternateContent>"
        '    <mc:Choice Requires="wps">'
        "      <w:txbxContent><w:p><w:r>"
        "        <w:t>Quyết định 09/QĐ.QTSTN</w:t>"
        "      </w:r></w:p></w:txbxContent>"
        "    </mc:Choice>"
        "    <mc:Fallback>"
        "      <w:txbxContent><w:p><w:r>"
        "        <w:t>Quyết định 09/QĐ.QTSTN</w:t>"
        "      </w:r></w:p></w:txbxContent>"
        "    </mc:Fallback>"
        "  </mc:AlternateContent>"
        "</w:r>"
    )
    p._p.append(parse_xml(alt_xml))

    docx_path = tmp_path / "textbox_merged.docx"
    document.save(docx_path)

    text = parse_docx(docx_path)[0].text
    assert "| Tiêu đề gộp |" in text
    assert text.count("Tiêu đề gộp") == 1
    assert text.count("Quyết định 09/QĐ.QTSTN") == 1


def test_parse_html_strips_header_deduplicates_nested_blocks_and_keeps_div_text(
    tmp_path: Path,
) -> None:
    html_path = tmp_path / "nested.html"
    html_path.write_text(
        """
        <html><body>
          <header>Banner header bị loại</header>
          <main>
            <div>Thông báo độc lập trong thẻ div</div>
            <ul><li>Mục cha<ul><li>Mục con duy nhất</li></ul></li></ul>
            <table>
              <tr>
                <td>Ô ngoài</td>
                <td><table><tr><td>Ô lồng</td></tr></table></td>
              </tr>
            </table>
            <blockquote><p>Trích dẫn quy chế</p></blockquote>
          </main>
        </body></html>
        """,
        encoding="utf-8",
    )

    text = parse_html(html_path)[0].text
    assert "Banner header bị loại" not in text
    assert "Thông báo độc lập trong thẻ div" in text
    assert text.count("Mục con duy nhất") == 1
    assert text.count("Ô lồng") == 1
    assert text.count("Trích dẫn quy chế") == 1


def test_parse_doc_validates_bounds_and_nested_fields() -> None:
    nested = _clean_ms_doc_raw_text(
        "Học phí \x13 outer \x13 inner \x14VAL\x15 \x14238/2025\x15 áp dụng"
    )
    assert nested == "Học phí 238/2025 áp dụng"

    # Out-of-bounds UTF-16LE piece slice should raise explicit ValueError.
    word_doc = bytes(32)
    plc_pcd = bytearray()
    plc_pcd.extend((0).to_bytes(4, "little"))
    plc_pcd.extend((50).to_bytes(4, "little"))
    plc_pcd.extend((0).to_bytes(2, "little"))
    plc_pcd.extend((16).to_bytes(4, "little"))
    plc_pcd.extend((0).to_bytes(2, "little"))
    clx = bytes([0x02]) + len(plc_pcd).to_bytes(4, "little") + bytes(plc_pcd)
    with pytest.raises(ValueError, match="Out-of-bounds"):
        _decode_ms_doc_streams(word_doc, clx)
