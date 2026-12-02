from datetime import date
from pathlib import Path

from ctut_rag.ingest.models import Document, ParsedPage
from ctut_rag.ingest.parsers import (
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
    try:
        parse_doc(bad_doc)
    except ValueError:
        pass
    else:
        raise AssertionError("Expected ValueError for non-OLE2 .doc file")
