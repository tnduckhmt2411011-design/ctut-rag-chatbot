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


def test_subword_tokenizer_overlap_does_not_explode_chunks() -> None:
    doc = _make_doc(doc_id="tt-the-sv", title="Đơn xin làm lại thẻ sinh viên")
    dotted = "Họ và tên: ......................................... MSSV: .....................\n"
    pages = [ParsedPage(page=1, text=(dotted * 14).strip())]

    subword_tok = lambda s: sum(max(1, (len(w) + 2) // 3) for w in s.split())  # noqa: E731
    chunks = chunk_document(
        doc, pages, max_tokens=120, overlap_tokens=20, count_tokens=subword_tok
    )

    assert len(chunks) <= 8
    assert all(subword_tok(c.text) <= 120 for c in chunks)


def test_multipage_tables_do_not_embed_separators_and_track_row_pages() -> None:
    doc = _make_doc(doc_id="bc-tbl", title="Báo cáo thống kê")
    t1_p2 = "\n".join(
        [
            "| Ngành | Học phí |",
            "| --- | --- |",
            *[f"| Ngành A{i} | 583.000 |" for i in range(1, 10)],
        ]
    )
    t1_p3_cont = "\n".join(
        [
            "| Ngành | Học phí |",
            "| --- | --- |",
            *[f"| Ngành B{i} | 621.000 |" for i in range(1, 10)],
        ]
    )
    t2_p4_diff = "\n".join(
        [
            "| Tiêu chuẩn | Điểm |",
            "| --- | --- |",
            "| Tiêu chuẩn 1 | 4.5 |",
            "| Tiêu chuẩn 2 | 4.8 |",
        ]
    )
    pages = [
        ParsedPage(page=2, text=t1_p2),
        ParsedPage(page=3, text=t1_p3_cont),
        ParsedPage(page=4, text=t2_p4_diff),
    ]

    chunks = chunk_document(doc, pages, max_tokens=60, overlap_tokens=10)

    for c in chunks:
        sep_count = sum(1 for ln in c.text.splitlines() if ln.strip() == "| --- |")
        assert sep_count <= 1
    assert any(c.page == 3 and "| Ngành B" in c.text for c in chunks)
    assert any(c.page == 4 and "| Tiêu chuẩn 1 |" in c.text for c in chunks)


def test_multipage_blankless_prose_tracks_accurate_page_numbers() -> None:
    doc = _make_doc(doc_id="bc-no-blank", title="Báo cáo tự đánh giá")
    pages = [
        ParsedPage(page=1, text=" ".join(["Nội dung trang một."] * 14)),
        ParsedPage(page=2, text=" ".join(["Nội dung trang hai."] * 14)),
        ParsedPage(page=3, text=" ".join(["Nội dung trang ba."] * 14)),
        ParsedPage(page=4, text=" ".join(["Nội dung trang bốn."] * 14)),
    ]

    chunks = chunk_document(doc, pages, max_tokens=70, overlap_tokens=10)

    chunk_pages = [c.page for c in chunks]
    assert 3 in chunk_pages or 4 in chunk_pages
    assert chunks[-1].page in {3, 4}


def test_inline_dieu_citation_does_not_split_and_appendix_resets_article() -> None:
    doc = _make_doc(doc_id="qc-2025", title="Quy chế đào tạo 2025")
    pages = [
        ParsedPage(
            page=1,
            text=(
                "Điều 3. Chuyển ngành\n"
                "Sinh viên phải đáp ứng quy định tại\n"
                "Điều 2 của Quy chế này;\n"
                "Điều 5 Nghị định số 20/2021/NĐ-CP.\n"
                "Nơi nhận:\n- Các khoa;\n- Lưu VT."
            ),
        ),
        ParsedPage(
            page=2,
            text=(
                "PHỤ LỤC I: BIỂU MỨC THU HỌC PHÍ\n"
                "| Ngành | Mức thu |\n| --- | --- |\n| CNTT | 621.000 |"
            ),
        ),
    ]

    chunks = chunk_document(doc, pages, max_tokens=200, overlap_tokens=20)

    assert any(
        c.article == "Điều 3" and "Điều 2 của Quy chế này;" in c.text for c in chunks
    )
    assert all(c.article not in {"Điều 2", "Điều 5"} for c in chunks)
    phu_luc_chunk = next(c for c in chunks if "PHỤ LỤC I" in c.text)
    assert phu_luc_chunk.article is None
    assert phu_luc_chunk.page == 2


def test_ocr_comma_dieu_heading_detected_without_matching_citation_list() -> None:
    doc = _make_doc(doc_id="qc-ocr-comma", title="Quy chế 2025")
    pages = [
        ParsedPage(
            page=10,
            text=(
                "Điều 8. Tính điểm học phần\nNội dung điều tám.\n"
                "Điều 10, Điều 11 Nghị định này.\n"
                "Điều 9, Đánh giá kết quả học tập theo học kỳ, năm học\n"
                "1. Sinh viên được đánh giá cuối mỗi học kỳ."
            ),
        )
    ]

    chunks = chunk_document(doc, pages, max_tokens=200, overlap_tokens=20)

    articles = [c.article for c in chunks]
    assert articles == ["Điều 8", "Điều 9"]
    assert "Điều 10, Điều 11 Nghị định này." in chunks[0].text
    assert "Sinh viên được đánh giá cuối mỗi học kỳ." in chunks[1].text


def test_oversized_single_table_row_splits_within_max_tokens_keeping_header() -> None:
    doc = _make_doc(doc_id="big-row", title="Báo cáo ngành CNTT")
    header = "| Tiêu chí | Mô tả minh chứng |"
    sep = "| --- | --- |"
    long_row = "| 4.1 | " + " ".join(["Minh chứng đào tạo đại học ứng dụng."] * 25) + " |"
    pages = [ParsedPage(page=16, text=f"{header}\n{sep}\n{long_row}")]

    chunks = chunk_document(doc, pages, max_tokens=55, overlap_tokens=5)

    assert len(chunks) >= 3
    for c in chunks:
        assert whitespace_tokens(c.text) <= 55
        assert header in c.text
        assert sep in c.text


def test_small_table_does_not_leak_pipes_into_next_prose_overlap() -> None:
    doc = _make_doc(doc_id="tbl-ov", title="Thông báo học phí")
    small_table = "| Ngành | Mức |\n| --- | --- |\n| CNTT | 621.000 |\n| KT | 583.000 |"
    p1 = " ".join(["Đoạn văn bản thứ nhất về học phí CTUT."] * 2)
    p2 = " ".join(["Đoạn văn bản thứ hai tiếp tục hướng dẫn nộp học phí."] * 4)
    pages = [ParsedPage(page=1, text=f"{p1}\n\n{small_table}\n\n{p2}")]

    chunks = chunk_document(doc, pages, max_tokens=65, overlap_tokens=15)

    assert len(chunks) == 2
    assert "| --- |" in chunks[0].text
    assert "| --- |" not in chunks[1].text
    assert "|" not in chunks[1].text
    assert "583.000" not in chunks[1].text


def test_multiline_all_caps_chuong_subtitle_merged_and_prose_not_swallowed() -> None:
    doc = _make_doc(doc_id="ch-sub", title="Quy chế học bổng")
    pages = [
        ParsedPage(
            page=1,
            text=(
                "Chương II\nTIÊU CHUẨN, XẾP LOẠI\nVÀ MỨC HỌC BỔNG KHUYẾN KHÍCH HỌC TẬP\n"
                "Điều 2. Đối tượng xét\nSinh viên chính quy.\n"
                "Chương III\nVăn bản này hướng dẫn cách thực hiện\ntại các khoa chuyên môn."
            ),
        )
    ]

    chunks = chunk_document(doc, pages, max_tokens=200, overlap_tokens=20)

    assert len(chunks) == 2
    assert "VÀ MỨC HỌC BỔNG KHUYẾN KHÍCH HỌC TẬP" in chunks[0].text.splitlines()[0]
    assert chunks[1].text.splitlines()[0] == "Quy chế học bổng > Chương III"
    assert "Văn bản này hướng dẫn cách thực hiện" in chunks[1].text


def test_split_dieu_chunks_preserve_article_heading_and_prefix_budget_guard() -> None:
    doc = _make_doc(
        doc_id="long-title",
        title=" ".join(["Tiêu đề rất dài của văn bản quy chế CTUT"] * 7),
    )
    k1 = "1. " + " ".join(["Khoản một quy định chi tiết."] * 8)
    k2 = "2. " + " ".join(["Khoản hai quy định chi tiết."] * 8)
    pages = [
        ParsedPage(
            page=2,
            text=f"Chương I\nQUY ĐỊNH CHUNG\nĐiều 4. Xếp loại học lực\n{k1}\n{k2}",
        )
    ]

    chunks = chunk_document(doc, pages, max_tokens=45, overlap_tokens=5)

    assert len(chunks) >= 2
    assert all(whitespace_tokens(c.text) <= 45 for c in chunks)
    # Use a reasonable title to verify heading repetition on split Điều chunks 2..N.
    doc_short = _make_doc(doc_id="short-title", title="Quy chế 2025")
    split_chunks = chunk_document(doc_short, pages, max_tokens=45, overlap_tokens=5)
    assert len(split_chunks) >= 2
    assert all("Điều 4. Xếp loại học lực" in c.text for c in split_chunks)


def test_oversized_table_header_splits_within_max_tokens() -> None:
    doc = _make_doc(doc_id="big-head", title="Báo cáo")
    header = "| Sứ mạng | " + " ".join(["Đào tạo nguồn nhân lực chất lượng cao CTUT."] * 14) + " |"
    pages = [ParsedPage(page=23, text=f"{header}\n| --- | --- |")]

    chunks = chunk_document(doc, pages, max_tokens=50, overlap_tokens=5)

    assert len(chunks) >= 2
    assert all(whitespace_tokens(c.text) <= 50 for c in chunks)
    joined = " ".join(c.text for c in chunks)
    assert "Sứ mạng" in joined
    assert "CTUT." in joined


def test_chunker_copies_doc_type_tier_and_superseded_by() -> None:
    doc = Document(
        doc_id="qc-st-2023",
        title="Sổ tay sinh viên 2023",
        doc_type="quy_che_dao_tao",
        source_url="https://ctuet.edu.vn/st2023.pdf",
        issued_date=date(2023, 4, 26),
        effective=False,
        path="data/raw/st2023.pdf",
        cohort_from=2023,
        cohort_to=2025,
        doc_tier="handbook",
        superseded_by="qc-st-2026",
        source_note="Superseded in manifest only",
    )
    pages = [
        ParsedPage(
            page=1,
            text="Điều 1. Giới thiệu\nNội dung một.\nĐiều 2. Học vụ\nNội dung hai.",
        )
    ]

    chunks = chunk_document(doc, pages, max_tokens=200, overlap_tokens=20)

    assert len(chunks) >= 2
    for chunk in chunks:
        assert chunk.doc_type == "quy_che_dao_tao"
        assert chunk.doc_tier == "handbook"
        assert chunk.superseded_by == "qc-st-2026"
        assert not hasattr(chunk, "source_note")
