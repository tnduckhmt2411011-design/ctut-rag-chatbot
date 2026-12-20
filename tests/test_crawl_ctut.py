import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

import pytest

from ctut_rag.ingest.manifest import load_manifest
from ctut_rag.ingest.models import Document
from scripts.crawl_ctut import (
    _SafeRedirectHandler,
    detect_attachment_ext,
    drive_download_url,
    extract_issued_date,
    extract_main_body,
    format_attachment_title,
    infer_doc_type,
    is_allowed_ctut_url,
    is_safe_download_url,
    is_student_list_noise,
    make_doc_id,
    parse_http_last_modified,
    parse_sitemap_xml,
    write_manifest_csv,
)


def test_is_allowed_ctut_url() -> None:
    assert is_allowed_ctut_url("https://phongctct.ctuet.edu.vn/bieu-mau/")
    assert is_allowed_ctut_url("http://pdaotao.ctuet.edu.vn/News.aspx?MenuID=432")
    assert is_allowed_ctut_url("https://phongtckt.ctuet.edu.vn/trang-ch%E1%BB%A7/sinh-vi%C3%AAn")

    assert not is_allowed_ctut_url("https://sinhvien.ctuet.edu.vn/")
    assert not is_allowed_ctut_url("https://elearning.ctuet.edu.vn/login")
    assert not is_allowed_ctut_url("https://www.facebook.com/CTUT.CT")
    assert not is_allowed_ctut_url("https://youtube.com/@ctut")
    assert not is_allowed_ctut_url("https://phongctct.ctuet.edu.vn/wp-admin/index.php")
    assert not is_allowed_ctut_url("mailto:info@ctuet.edu.vn")
    assert not is_allowed_ctut_url("javascript:void(0)")


def test_is_student_list_noise_filters_pii_lists() -> None:
    assert is_student_list_noise(
        "https://phongctct.ctuet.edu.vn/1168-qd-vinh-danh-sinh-vien/",
        "Quyết định vinh danh sinh viên",
    )
    assert is_student_list_noise(
        "https://phongctct.ctuet.edu.vn/quyet-dinh-canh-bao-hoc-vu-doi-voi-sinh-vien/",
        "Cảnh báo học vụ",
    )
    assert is_student_list_noise(
        "https://phongctct.ctuet.edu.vn/thong-bao-moi/",
        "Danh sách sinh viên nhận học bổng HK1",
    )

    assert not is_student_list_noise(
        "https://pdaotao.ctuet.edu.vn/NewsDetail.aspx?NewsID=100",
        "Quy chế đào tạo trình độ đại học",
    )
    assert not is_student_list_noise(
        "https://phongctct.ctuet.edu.vn/thong-bao-so-tin-chi-toi-thieu-xet-hoc-bong-kkht/",
        "Thông báo số tín chỉ tối thiểu xét học bổng KKHT",
    )
    assert not is_student_list_noise(
        "https://phongctct.ctuet.edu.vn/huong-dan/",
        "Hướng dẫn nộp hồ sơ miễn giảm học phí",
    )


def test_extract_issued_date_from_meta_and_vietnamese_text() -> None:
    meta_html = (
        '<html><head><meta property="article:published_time" '
        'content="2025-08-15T10:00:00+07:00"></head></html>'
    )
    assert extract_issued_date(meta_html) == date(2025, 8, 15)

    time_html = '<html><body><time datetime="2024-09-01">01/09/2024</time></body></html>'
    assert extract_issued_date(time_html) == date(2024, 9, 1)

    jsonld_html = (
        '<html><head><script type="application/ld+json">'
        '{"datePublished": "2023-11-20T08:00:00+07:00"}</script></head></html>'
    )
    assert extract_issued_date(jsonld_html) == date(2023, 11, 20)

    vi_html = "<html><body><p>Ban hành ngày 29 tháng 8 năm 2022 tại Cần Thơ</p></body></html>"
    assert extract_issued_date(vi_html) == date(2022, 8, 29)

    slash_html = "<html><body><p>Cập nhật: 15/09/2025</p></body></html>"
    assert extract_issued_date(slash_html) == date(2025, 9, 15)

    no_date_html = "<html><body><p>Không có ngày ban hành trong tài liệu này</p></body></html>"
    assert extract_issued_date(no_date_html) is None


def test_make_doc_id_is_ascii_slug_and_unique() -> None:
    used: set[str] = set()
    id1 = make_doc_id(
        "quy_che_dao_tao",
        "Quyết định ban hành Quy chế đào tạo (2024)!",
        used,
    )
    id2 = make_doc_id(
        "quy_che_dao_tao",
        "Quyết định ban hành Quy chế đào tạo (2024)!",
        used,
    )

    assert id1 != id2
    assert id1 in used and id2 in used
    assert all(ch.isascii() and (ch.isalnum() or ch in "-_") for ch in id1)
    assert all(ch.isascii() and (ch.isalnum() or ch in "-_") for ch in id2)


def test_detect_binary_attachment_magic_bytes() -> None:
    assert detect_attachment_ext(b"%PDF-1.7\n%binary", "https://ctuet.edu.vn/a.pdf") == ".pdf"
    assert detect_attachment_ext(b"PK\x03\x04...", "https://ctuet.edu.vn/form.docx") == ".docx"
    assert (
        detect_attachment_ext(
            b"<!doctype html><html><body>Login</body></html>",
            "https://ctuet.edu.vn/a.pdf",
        )
        is None
    )
    assert detect_attachment_ext(b"PK\x03\x04...", "https://ctuet.edu.vn/archive.zip") is None


def test_write_manifest_csv_roundtrips_with_load_manifest(tmp_path: Path) -> None:
    docs = [
        Document(
            doc_id="doc-01",
            title="Quyết định học phí, miễn giảm và trợ cấp năm 2025",
            doc_type="hoc_phi",
            source_url="https://phongctct.ctuet.edu.vn/hoc-phi-2025/",
            issued_date=date(2025, 9, 1),
            effective=True,
            path="data/raw/hoc_phi/doc-01.html",
            cohort_from=2022,
            cohort_to=2025,
        ),
        Document(
            doc_id="doc-02",
            title="Biểu mẫu xác nhận sinh viên",
            doc_type="thu_tuc_hoc_vu",
            source_url="https://phongctct.ctuet.edu.vn/bieu-mau/",
            issued_date=None,
            effective=False,
            path="data/raw/thu_tuc_hoc_vu/doc-02.html",
        ),
    ]
    manifest_path = tmp_path / "manifest.csv"

    write_manifest_csv(docs, manifest_path)
    loaded = load_manifest(manifest_path)

    assert loaded == docs


def test_extract_issued_date_handles_itemprop_meta_before_content() -> None:
    html = (
        '<html><head><meta content="2026-06-12T16:42:46+07:00" '
        'itemprop="datePublished"/></head></html>'
    )
    assert extract_issued_date(html) == date(2026, 6, 12)


def test_infer_doc_type_prioritizes_regulation_and_handbook_over_ctdt_phrase() -> None:
    assert (
        infer_doc_type(
            "https://phongctct.ctuet.edu.vn/537-qd-quy-che-ctsv/",
            "Quy chế công tác sinh viên đối với chương trình đào tạo đại học chính quy",
            "quy_che_dao_tao",
        )
        == "quy_che_dao_tao"
    )
    assert (
        infer_doc_type(
            "https://phongctct.ctuet.edu.vn/so-tay-sinh-vien-2026/",
            "Sổ tay sinh viên 2026",
            "thu_tuc_hoc_vu",
        )
        == "quy_che_dao_tao"
    )


def test_drive_download_url_converts_file_links_only() -> None:
    assert (
        drive_download_url("https://drive.google.com/file/d/1pp0mGI6gE2-nNBON/view?usp=sharing")
        == "https://drive.google.com/uc?export=download&id=1pp0mGI6gE2-nNBON"
    )
    assert drive_download_url("https://drive.google.com/drive/folders/12345") is None
    assert drive_download_url("https://example.invalid/file.pdf") is None


def test_extract_main_body_strips_pdaotao_sidebar_and_login_panel() -> None:
    html = (
        "<html><body>"
        '<div id="ctl00_ucRight1_Panel1">Đăng nhập Mã sinh viên</div>'
        '<div id="ctl00_ContentPlaceHolder_divDaDangNhap">'
        '<div class="mod news-list"><div class="head"><h3>Quy định chuẩn đầu ra</h3></div>'
        '<div id="ctl00_ContentPlaceHolder_ContentID"><p>Nội dung quy định chính thức.</p></div>'
        "</div>"
        '<div class="other-title">Các tin tức khác:</div>'
        '<ul class="newsList"><li><a href="NewsDetail.aspx?NewsID=1700">Tin sidebar</a>'
        '<span class="newsDate">(12/11/2026)</span></li></ul>'
        "</div></body></html>"
    )
    title, body = extract_main_body(
        "https://pdaotao.ctuet.edu.vn/NewsDetail.aspx?NewsID=1629", html
    )

    assert title == "Quy định chuẩn đầu ra"
    assert "Nội dung quy định chính thức." in body
    assert "Đăng nhập Mã sinh viên" not in body
    assert "Tin sidebar" not in body


def test_parse_sitemap_xml_extracts_lastmod_date() -> None:
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <urlset>
      <url>
        <loc>https://khoacntt.ctuet.edu.vn/chuong-trinh-dao-tao-ktpm/</loc>
        <lastmod>2023-03-14T20:14:21+07:00</lastmod>
      </url>
      <url>
        <loc>https://khoacntt.ctuet.edu.vn/gioi-thieu-khoa/</loc>
        <lastmod>2024-01-10T09:00:00+07:00</lastmod>
      </url>
    </urlset>
    """
    items = parse_sitemap_xml(xml, default_type="ctdt")
    assert len(items) == 1
    assert items[0][0] == "https://khoacntt.ctuet.edu.vn/chuong-trinh-dao-tao-ktpm/"
    assert items[0][2] == "ctdt"
    assert items[0][3] == date(2023, 3, 14)


def test_format_attachment_title_replaces_filename_slugs_with_page_title() -> None:
    page_title = "Thông báo nộp hồ sơ trợ cấp xã hội HK1 năm học 2026-2027"
    assert (
        format_attachment_title(page_title, "1374-2026-TB_TCXH_HK1(2026-2027)", 1)
        == page_title
    )
    assert (
        format_attachment_title(page_title, "mau-01-ho-tro-hoc-sinh-sinh-vien", 2)
        == f"{page_title} (mau-01-ho-tro-hoc-sinh-sinh-vien)"
    )
    readable = "Quyết định ban hành Quy chế học vụ sinh viên"
    assert format_attachment_title(page_title, readable, 2) == readable


def test_parse_http_last_modified_parses_rfc2822_and_rejects_invalid() -> None:
    assert parse_http_last_modified("Wed, 26 Apr 2023 01:56:37 GMT") == date(2023, 4, 26)
    assert parse_http_last_modified(None) is None
    assert parse_http_last_modified("not-a-date") is None


def test_infer_doc_type_maps_scholarship_regulations_and_self_eval_reports() -> None:
    assert (
        infer_doc_type(
            "https://phongctct.ctuet.edu.vn/quy-dinh-cap-hoc-bong-kkht/",
            "Quy định cấp học bổng khuyến khích học tập, khen thưởng sinh viên chính quy",
            "quy_che_dao_tao",
        )
        == "hoc_bong"
    )
    assert (
        infer_doc_type(
            "https://phongdbcl.ctuet.edu.vn/wp-content/uploads/2025/07/dhKTCNCANTHO_bctdgctCNTT_2025_1.pdf",
            "Báo cáo tự đánh giá chương trình đào tạo ngành Công nghệ thông tin (2025)",
            "quy_che_dao_tao",
        )
        == "ctdt"
    )


def test_is_safe_download_url_blocks_ssrf_schemes_and_untrusted_hosts() -> None:
    assert is_safe_download_url("https://phongctct.ctuet.edu.vn/uploads/a.pdf")
    assert is_safe_download_url("https://drive.google.com/uc?export=download&id=123")
    assert is_safe_download_url("https://drive.usercontent.google.com/download?id=123")

    assert not is_safe_download_url("file:///etc/passwd")
    assert not is_safe_download_url("ftp://ctuet.edu.vn/a.pdf")
    assert not is_safe_download_url("http://127.0.0.1/secret")
    assert not is_safe_download_url("http://169.254.169.254/latest/meta-data/")
    assert not is_safe_download_url("https://evil.example/a.pdf")
    assert not is_safe_download_url("https://sinhvien.ctuet.edu.vn/a.pdf")


def test_safe_redirect_handler_blocks_untrusted_redirect_target() -> None:
    handler = _SafeRedirectHandler()
    req = urllib.request.Request("https://drive.google.com/uc?export=download&id=123")
    with pytest.raises(urllib.error.URLError, match="Blocked unsafe redirect"):
        handler.redirect_request(
            req,
            None,  # type: ignore[arg-type]
            302,
            "Found",
            {},  # type: ignore[arg-type]
            "http://127.0.0.1/secret",
        )


def test_infer_doc_type_maps_tuition_regulation_to_hoc_phi() -> None:
    assert (
        infer_doc_type(
            "https://phongtckt.ctuet.edu.vn/qd-425",
            "Quy định mức thu học phí năm học 2026-2027",
            "quy_che_dao_tao",
        )
        == "hoc_phi"
    )


def test_format_attachment_title_preserves_page_context_and_word_boundaries() -> None:
    assert (
        format_attachment_title("Bản mô tả CTĐT", "Hệ thống thông tin", total_attachments=4)
        == "Bản mô tả CTĐT — Hệ thống thông tin"
    )
    long_title = "Quyết định ban hành Quy chế công tác sinh viên " + ("abcde " * 35)
    truncated = format_attachment_title(long_title, "", total_attachments=1)
    assert len(truncated) <= 200
    assert truncated.endswith("abcde")


def test_write_manifest_csv_preserves_12_columns_and_commas(tmp_path: Path) -> None:
    docs = [
        Document(
            doc_id="qd-731",
            title="Quy định mức thu học phí 2024-2025",
            doc_type="hoc_phi",
            source_url="https://phongtckt.ctuet.edu.vn/qd-731/",
            issued_date=date(2024, 9, 1),
            effective=False,
            path="data/raw/hoc_phi/qd-731.pdf",
            cohort_from=2024,
            cohort_to=2025,
            doc_tier="primary",
            superseded_by="qd-425",
            source_note="Superseded by QD 425, Annex A, effective 2026-2027",
        ),
        Document(
            doc_id="st-2026",
            title="Sổ tay sinh viên 2026",
            doc_type="quy_che_dao_tao",
            source_url="https://phongctct.ctuet.edu.vn/st-2026/",
            issued_date=date(2026, 6, 12),
            effective=True,
            path="data/raw/quy_che_dao_tao/st-2026.pdf",
            doc_tier="handbook",
            superseded_by=None,
            source_note=None,
        ),
    ]
    manifest_path = tmp_path / "manifest_12.csv"

    write_manifest_csv(docs, manifest_path)
    header = manifest_path.read_text(encoding="utf-8").splitlines()[0]
    assert header == (
        "doc_id,title,doc_type,source_url,issued_date,effective,path,"
        "cohort_from,cohort_to,doc_tier,superseded_by,source_note"
    )
    loaded = load_manifest(manifest_path)
    assert loaded == docs
