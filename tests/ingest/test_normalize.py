import unicodedata

from ctut_rag.ingest.models import ParsedPage
from ctut_rag.ingest.normalize import normalize_text, strip_headers_footers


def test_nfc_normalization() -> None:
    nfd = unicodedata.normalize("NFD", "Điều 1. Quy định về đào tạo tín chỉ tại CTUT")
    assert nfd != unicodedata.normalize("NFC", nfd)

    result = normalize_text(nfd)

    assert result == unicodedata.normalize("NFC", nfd)


def test_hyphen_linebreak_joined() -> None:
    raw = "Sinh viên phải hoàn thành chương-\ntrình đào tạo.\n- Mục 1\n- Mục 2"
    result = normalize_text(raw)

    assert "chươngtrình" in result
    assert "- Mục 1\n- Mục 2" in result


def test_repeated_header_removed() -> None:
    header = "TRƯỜNG ĐẠI HỌC KỸ THUẬT – CÔNG NGHỆ CẦN THƠ"
    pages = [
        ParsedPage(page=1, text=f"{header}\nNội dung trang một"),
        ParsedPage(page=2, text=f"{header}\nNội dung trang hai"),
        ParsedPage(page=3, text=f"{header}\nNội dung trang ba"),
        ParsedPage(page=4, text="Trang bốn không lặp header"),
    ]

    cleaned = strip_headers_footers(pages)

    assert len(cleaned) == 4
    for p in cleaned[:3]:
        assert header not in p.text
    assert "Nội dung trang một" in cleaned[0].text
    assert "Nội dung trang hai" in cleaned[1].text
    assert "Trang bốn không lặp header" in cleaned[3].text


def test_standalone_page_number_removed() -> None:
    pages = [
        ParsedPage(page=1, text="Điều 1. Quy chế áp dụng cho K2025.\n1"),
        ParsedPage(page=2, text="Điều 2. Học kỳ gồm 15 tuần.\nTrang 2 / 3"),
        ParsedPage(page=3, text="Điều 3. Kết thúc.\n- 3 -"),
    ]

    cleaned = strip_headers_footers(pages)

    assert cleaned[0].text == "Điều 1. Quy chế áp dụng cho K2025."
    assert cleaned[1].text == "Điều 2. Học kỳ gồm 15 tuần."
    assert cleaned[2].text == "Điều 3. Kết thúc."


def test_strips_unpaired_utf16_surrogates() -> None:
    raw = "Báo cáo thường niên\ud83e năm 2024"
    cleaned = normalize_text(raw)

    assert cleaned == "Báo cáo thường niên năm 2024"
    cleaned.encode("utf-8")


def test_acronym_hyphen_linebreak_preserves_hyphen_and_strips_soft_hyphen() -> None:
    raw = (
        "Quyết định 29/QĐ-\nĐHKTCN của Phòng CTCT-\nQLSV và CB-\nGV, "
        "Kỹ thuật-\nCông nghệ, học\u00adphí, chương\u00ad\ntrình"
    )
    cleaned = normalize_text(raw)

    assert "29/QĐ-ĐHKTCN" in cleaned
    assert "CTCT-QLSV" in cleaned
    assert "CB-GV" in cleaned
    assert "Kỹ thuật-Công nghệ" in cleaned
    assert "họcphí" in cleaned
    assert "chươngtrình" in cleaned


def test_midpage_standalone_number_is_preserved() -> None:
    pages = [
        ParsedPage(page=1, text="1\nChương trình đào tạo gồm\n120\ntín chỉ\nTrang 1 / 2"),
    ]

    cleaned = strip_headers_footers(pages)

    assert cleaned[0].text == "Chương trình đào tạo gồm\n120\ntín chỉ"
