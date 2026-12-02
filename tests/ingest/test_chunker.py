from datetime import date

import pytest

from ctut_rag.ingest.chunker import chunk_document, whitespace_tokens
from ctut_rag.ingest.models import Document, ParsedPage


def _make_doc(
    doc_id: str = "qc-dt-2025",
    title: str = "Quy chế đào tạo trình độ đại học 2025",
    cohort_from: int | None = 2025,
    cohort_to: int | None = None,
) -> Document:
    return Document(
        doc_id=doc_id,
        title=title,
        doc_type="quy_che_dao_tao",
        source_url="https://ctuet.edu.vn/quy-che-dao-tao-2025.pdf",
        issued_date=date(2025, 4, 3),
        effective=True,
        path="data/raw/quy_che_dao_tao/qc.pdf",
        cohort_from=cohort_from,
        cohort_to=cohort_to,
    )


def test_splits_on_dieu_boundaries() -> None:
    doc = _make_doc()
    pages = [
        ParsedPage(
            page=1,
            text=(
                "Chương I\nQUY ĐỊNH CHUNG\n"
                "Điều 1. Phạm vi áp dụng\nQuy chế này áp dụng cho sinh viên chính quy CTUT.\n"
                "Điều 2. Hình thức đào tạo\nĐào tạo theo hệ thống tín chỉ.\n"
                "Điều 3. Ngôn ngữ giảng dạy\nNgôn ngữ chính thức là tiếng Việt."
            ),
        )
    ]

    chunks = chunk_document(doc, pages, max_tokens=200, overlap_tokens=20)

    assert len(chunks) >= 3
    articles = [c.article for c in chunks]
    assert articles == ["Điều 1", "Điều 2", "Điều 3"]
    assert "Phạm vi áp dụng" in chunks[0].text
    assert "Hình thức đào tạo" not in chunks[0].text
    assert "Hình thức đào tạo" in chunks[1].text
    assert "Ngôn ngữ giảng dạy" not in chunks[1].text
    assert "Ngôn ngữ giảng dạy" in chunks[2].text


def test_long_dieu_split_by_khoan_within_limit() -> None:
    doc = _make_doc(title="Quy chế đào tạo")
    k1 = "1. " + " ".join(["Khoan mot quy dinh ve tin chi."] * 8)
    k2 = "2. " + " ".join(["Khoan hai quy dinh ve hoc ky."] * 8)
    k3 = "3. " + " ".join(["Khoan ba quy dinh ve danh gia."] * 8)
    k4 = "4. " + " ".join(["Khoan bon quy dinh ve thi cu."] * 8)
    pages = [
        ParsedPage(
            page=5,
            text=f"Chương II\nTỔ CHỨC ĐÀO TẠO\nĐiều 10. Khối lượng học tập\n{k1}\n{k2}\n{k3}\n{k4}",
        )
    ]

    max_tokens = 80
    chunks = chunk_document(doc, pages, max_tokens=max_tokens, overlap_tokens=10)

    assert len(chunks) >= 3
    assert all(c.article == "Điều 10" for c in chunks)
    assert all(whitespace_tokens(c.text) <= max_tokens for c in chunks)
    joined = "\n".join(c.text for c in chunks)
    assert "Khoan mot" in joined
    assert "Khoan bon" in joined


def test_context_prefix_present() -> None:
    doc = _make_doc(title="Quy chế CTUT")
    pages = [
        ParsedPage(
            page=1,
            text=(
                "Phần giới thiệu văn bản chung.\n"
                "Chương I\nQUY ĐỊNH CHUNG\n"
                "Lời nói đầu chương một.\n"
                "Điều 1. Phạm vi\nNội dung điều một."
            ),
        )
    ]

    chunks = chunk_document(doc, pages, max_tokens=150, overlap_tokens=20)

    first_lines = [c.text.splitlines()[0] for c in chunks]
    assert first_lines[0] == "Quy chế CTUT"
    assert first_lines[1].startswith("Quy chế CTUT > Chương I")
    assert first_lines[2].startswith("Quy chế CTUT > Chương I")
    assert first_lines[2].endswith("> Điều 1")


def test_same_config_gives_same_ids() -> None:
    doc = _make_doc(doc_id="hb-2025")
    pages = [
        ParsedPage(page=1, text="Điều 1. Mục A\nNội dung một.\nĐiều 2. Mục B\nNội dung hai.")
    ]

    first = chunk_document(doc, pages, max_tokens=100, overlap_tokens=10)
    second = chunk_document(doc, pages, max_tokens=100, overlap_tokens=10)

    assert [c.id for c in first] == [c.id for c in second]
    assert [c.id for c in first] == ["hb-2025:0", "hb-2025:1"]


def test_metadata_copied_from_document() -> None:
    doc = _make_doc(doc_id="qd-400", cohort_from=2021, cohort_to=2024)
    pages = [ParsedPage(page=3, text="Điều 4. Xếp loại học lực\nĐiểm hệ 4 từ 3.20 là Giỏi.")]

    chunks = chunk_document(doc, pages, max_tokens=200, overlap_tokens=20)

    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk.doc_id == "qd-400"
    assert chunk.title == doc.title
    assert chunk.article == "Điều 4"
    assert chunk.page == 3
    assert chunk.effective is True
    assert chunk.issued_date == date(2025, 4, 3)
    assert chunk.source_url == doc.source_url
    assert chunk.cohort_from == 2021
    assert chunk.cohort_to == 2024


def test_table_chunks_repeat_header_row() -> None:
    doc = _make_doc(doc_id="hp-425", title="Mức thu học phí")
    header = "| Stt | Mã ngành | Tên ngành | Học phí |"
    separator = "| --- | --- | --- | --- |"
    rows = [f"| {i} | 748020{i} | Ngành đào tạo số {i} | 621.000 |" for i in range(1, 13)]
    table_md = "\n".join([header, separator, *rows])
    pages = [ParsedPage(page=2, text=f"Điều 1. Biểu mức thu học phí\n{table_md}")]

    chunks = chunk_document(doc, pages, max_tokens=70, overlap_tokens=10)

    table_chunks = [c for c in chunks if "| Ngành đào tạo số" in c.text]
    assert len(table_chunks) >= 2
    for tc in table_chunks:
        assert header in tc.text
        assert separator in tc.text
        assert whitespace_tokens(tc.text) <= 70


def test_unstructured_text_split_by_paragraph() -> None:
    doc = _make_doc(doc_id="tt-email", title="Hướng dẫn Email SV")
    p1 = " ".join(["Bước một gửi yêu cầu hỗ trợ kỹ thuật."] * 7)
    p2 = " ".join(["Bước hai đính kèm ảnh thẻ sinh viên."] * 7)
    p3 = " ".join(["Bước ba nhận mật khẩu mới vào thứ ba và thứ sáu."] * 7)
    pages = [ParsedPage(page=None, text=f"{p1}\n\n{p2}\n\n{p3}")]

    chunks = chunk_document(doc, pages, max_tokens=75, overlap_tokens=15)

    assert len(chunks) >= 2
    assert all(c.article is None for c in chunks)
    assert all(c.page is None for c in chunks)
    assert all(whitespace_tokens(c.text) <= 75 for c in chunks)


def test_dieu_spanning_multiple_pages_stays_unified_with_start_page() -> None:
    doc = _make_doc(title="Quy chế đào tạo")
    pages = [
        ParsedPage(page=3, text="Điều 15. Nghỉ học tạm thời\nSinh viên được xét bảo lưu."),
        ParsedPage(page=4, text="Hồ sơ nộp tại Phòng Quản lý đào tạo trước 15 ngày."),
    ]

    chunks = chunk_document(doc, pages, max_tokens=200, overlap_tokens=20)

    assert len(chunks) == 1
    assert chunks[0].article == "Điều 15"
    assert chunks[0].page == 3
    assert "Phòng Quản lý đào tạo" in chunks[0].text


def test_chuong_two_line_heading_merged_and_resets_article() -> None:
    doc = _make_doc(title="Quy chế học bổng")
    pages = [
        ParsedPage(page=1, text="Điều 2. Đối tượng\nSinh viên chính quy."),
        ParsedPage(
            page=2,
            text="Chương II\nMỨC HỌC BỔNG VÀ NGUỒN CHI\nĐoạn mở đầu chương hai chưa có điều.",
        ),
    ]

    chunks = chunk_document(doc, pages, max_tokens=200, overlap_tokens=20)

    assert len(chunks) == 2
    assert chunks[0].article == "Điều 2"
    assert chunks[1].article is None
    assert "Chương II" in chunks[1].text.splitlines()[0]
    assert "MỨC HỌC BỔNG VÀ NGUỒN CHI" in chunks[1].text.splitlines()[0]


def test_empty_pages_and_invalid_token_limits() -> None:
    doc = _make_doc()
    assert chunk_document(doc, [], max_tokens=500, overlap_tokens=40) == []
    assert chunk_document(doc, [ParsedPage(page=1, text="   \n ")]) == []

    with pytest.raises(ValueError):
        chunk_document(doc, [ParsedPage(page=1, text="a")], max_tokens=0)
    with pytest.raises(ValueError):
        chunk_document(doc, [ParsedPage(page=1, text="a")], max_tokens=50, overlap_tokens=-1)
    with pytest.raises(ValueError):
        chunk_document(doc, [ParsedPage(page=1, text="a")], max_tokens=50, overlap_tokens=50)


def test_oversized_paragraph_splits_within_limit_with_bounded_token_calls() -> None:
    doc = _make_doc(title="Quy chế CTUT")
    words = [f"từ{i}" for i in range(300)]
    pages = [ParsedPage(page=1, text=" ".join(words))]

    calls = 0

    def _counting_tokens(text: str) -> int:
        nonlocal calls
        calls += 1
        return whitespace_tokens(text)

    chunks = chunk_document(
        doc,
        pages,
        max_tokens=60,
        overlap_tokens=10,
        count_tokens=_counting_tokens,
    )

    assert len(chunks) >= 6
    assert all(whitespace_tokens(c.text) <= 60 for c in chunks)
    joined = " ".join(c.text for c in chunks)
    for w in words:
        assert w in joined
    assert calls < 100
