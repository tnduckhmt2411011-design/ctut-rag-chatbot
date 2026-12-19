import argparse
import asyncio
import csv
import hashlib
import html as html_lib
import ipaddress
import re
import time
import unicodedata
import urllib.error
import urllib.request
import urllib.robotparser
from collections import defaultdict
from datetime import date
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

from ctut_rag.ingest.models import Document

USER_AGENT = "CTUT-RAG-Academic-Bot/0.1"
POLITE_DELAY_S = 0.4
MAX_ATTACHMENT_BYTES = 50 * 1024 * 1024
MAX_SITEMAP_BYTES = 5 * 1024 * 1024
MAX_ROBOTS_BYTES = 256 * 1024

SEED_HUBS: tuple[tuple[str, str], ...] = (
    # Phòng CTCT - QLSV - Khởi nghiệp (WordPress)
    ("https://phongctct.ctuet.edu.vn/category/so-tay-cvht/quy-dinh-ctut/", "quy_che_dao_tao"),
    (
        "https://phongctct.ctuet.edu.vn/category/quy-trinh-bieu-mau/so-tay-sinh-vien/quy-che-sinh-vien/",
        "quy_che_dao_tao",
    ),
    ("https://phongctct.ctuet.edu.vn/danh-gia-ren-luyen/", "quy_che_dao_tao"),
    ("https://phongctct.ctuet.edu.vn/so-tay-sinh-vien-2026/", "quy_che_dao_tao"),
    ("https://phongctct.ctuet.edu.vn/category/khen-thuong-ky-luat/hoc-bong/", "hoc_bong"),
    ("https://phongctct.ctuet.edu.vn/category/quy-dinh-quy-che/mien-giam-hoc-phi/", "hoc_phi"),
    ("https://phongctct.ctuet.edu.vn/category/quy-dinh-quy-che/tro-cap-xa-hoi/", "hoc_phi"),
    (
        "https://phongctct.ctuet.edu.vn/category/quy-trinh-bieu-mau/quy-trinh-bieu-mau-quy-trinh-bieu-mau/",
        "thu_tuc_hoc_vu",
    ),
    ("https://phongctct.ctuet.edu.vn/bieu-mau/", "thu_tuc_hoc_vu"),
    (
        "https://phongctct.ctuet.edu.vn/category/quy-trinh-bieu-mau/so-tay-sinh-vien/tan-sinh-vien/",
        "thu_tuc_hoc_vu",
    ),
    (
        "https://phongctct.ctuet.edu.vn/category/quy-trinh-bieu-mau/y-te/bao-hiem-y-te/",
        "hoc_phi",
    ),
    # Phòng Quản lý Đào tạo
    ("https://pdaotao.ctuet.edu.vn/News.aspx?MenuID=432", "quy_che_dao_tao"),
    ("https://pdaotao.ctuet.edu.vn/News.aspx?MenuID=501", "quy_che_dao_tao"),
    ("https://pdaotao.ctuet.edu.vn/News.aspx?MenuID=416", "ctdt"),
    ("https://pdaotao.ctuet.edu.vn/News.aspx?MenuID=503", "ctdt"),
    ("https://pdaotao.ctuet.edu.vn/News.aspx?MenuID=394", "thu_tuc_hoc_vu"),
    ("https://pdaotao.ctuet.edu.vn/News.aspx?MenuID=504", "thu_tuc_hoc_vu"),
    ("https://pdaotao.ctuet.edu.vn/News.aspx?MenuID=458", "thu_tuc_hoc_vu"),
    ("https://pdaotao.ctuet.edu.vn/News.aspx?MenuID=507", "thu_tuc_hoc_vu"),
    # Phòng Kế hoạch - Tài chính (Google Sites)
    ("https://phongtckt.ctuet.edu.vn/trang-ch%E1%BB%A7/sinh-vi%C3%AAn", "hoc_phi"),
    # Khoa chuyên môn & Trung tâm
    ("https://khoaktck.ctuet.edu.vn/chuong-trinh-day-hoc/", "ctdt"),
    ("https://khoaktck.ctuet.edu.vn/quy-dinh-bieu-mau/", "thu_tuc_hoc_vu"),
    ("https://khoaddt.ctuet.edu.vn/index.php/muc-tieu-chuan-dau-ra/", "ctdt"),
    ("https://trungtamnnth.ctuet.edu.vn/chung-chi-udcntt-co-ban/", "thu_tuc_hoc_vu"),
)

_SITEMAP_SEEDS: tuple[tuple[str, str], ...] = (
    ("https://khoacntt.ctuet.edu.vn/wp-sitemap-posts-post-1.xml", "ctdt"),
    ("https://khoacntp.ctuet.edu.vn/wp-sitemap-posts-post-1.xml", "ctdt"),
)

PRIORITY_CANDIDATES: tuple[tuple[str, str, str], ...] = (
    # Core regulations & student handbooks
    (
        "https://phongctct.ctuet.edu.vn/wp-content/uploads/2023/04/So-tay-sinh-vien.pdf",
        "Sổ tay sinh viên CTUT 2023",
        "quy_che_dao_tao",
    ),
    (
        "https://phongctct.ctuet.edu.vn/"
        "quyet-dinh-ve-viec-ban-hanh-quy-che-dao-tao-trinh-do-dai-hoc-03-04-2025/",
        "Quyết định ban hành Quy chế đào tạo trình độ đại học CTUT (từ 03/04/2025)",
        "quy_che_dao_tao",
    ),
    (
        "https://phongctct.ctuet.edu.vn/"
        "quyet-dinh-ve-viec-ban-hanh-quy-che-dao-tao-trinh-do-dai-hoc-1-9-2021/",
        "Quyết định 400/QĐ-ĐHKTCN ban hành Quy chế đào tạo trình độ đại học CTUT (2021–2025)",
        "quy_che_dao_tao",
    ),
    (
        "https://phongctct.ctuet.edu.vn/"
        "quy-che-cong-tac-sinh-vien-doi-voi-chuong-trinh-dao-tao-dai-hoc-chinh-quy-"
        "truong-dai-hoc-ky-thuat-cong-nghe-can-tho-2/",
        "Quy chế công tác sinh viên đối với chương trình đào tạo đại học chính quy CTUT "
        "(mới nhất)",
        "quy_che_dao_tao",
    ),
    (
        "https://phongctct.ctuet.edu.vn/"
        "bo-sung-quy-che-cong-tac-sinh-vien-doi-voi-chuong-trinh-dao-tao-dai-hoc-chinh-quy-"
        "truong-dai-hoc-ky-thuat-cong-nghe-can-tho/",
        "Bổ sung Quy chế công tác sinh viên đối với chương trình đào tạo đại học chính quy CTUT",
        "quy_che_dao_tao",
    ),
    # Scholarships, conduct evaluation & exam regulations
    (
        "https://phongctct.ctuet.edu.vn/"
        "quy-dinh-cap-hoc-bong-khuyen-khich-hoc-tap-khen-thuong-doi-voi-sinh-vien-chinh-quy-"
        "truong-dai-hoc-ky-thuat-cong-nghe-can-tho-2/",
        "Quy định cấp học bổng khuyến khích học tập, khen thưởng sinh viên chính quy CTUT (2025)",
        "hoc_bong",
    ),
    (
        "https://phongctct.ctuet.edu.vn/"
        "quy-dinh-cap-hoc-bong-khuyen-khich-hoc-tap-khen-thuong-doi-voi-sinh-vien-chinh-quy-"
        "truong-dai-hoc-ky-thuat-cong-nghe-can-tho/",
        "Quy định cấp học bổng khuyến khích học tập, khen thưởng sinh viên chính quy CTUT (2024)",
        "hoc_bong",
    ),
    (
        "https://phongctct.ctuet.edu.vn/"
        "qd-ban-hanh-quy-dinh-cap-hoc-bong-kkht-va-khen-thuong-doi-voi-sinh-vien-chinh-quy/",
        "Quyết định ban hành Quy định cấp học bổng KKHT và khen thưởng đối với sinh viên "
        "chính quy CTUT",
        "hoc_bong",
    ),
    (
        "https://phongctct.ctuet.edu.vn/"
        "huong-dan-thuc-hien-quy-trinh-danh-gia-ket-qua-ren-luyen-cua-sinh-vien-chinh-quy-"
        "tai-truong-dai-hoc-ky-thuat-cong-nghe-can-tho-2/",
        "Hướng dẫn thực hiện Quy trình đánh giá kết quả rèn luyện sinh viên chính quy CTUT (2025)",
        "quy_che_dao_tao",
    ),
    (
        "https://phongctct.ctuet.edu.vn/"
        "huong-dan-thuc-hien-quy-trinh-danh-gia-ket-qua-ren-luyen-cua-sinh-vien-chinh-quy-"
        "tai-truong-dai-hoc-ky-thuat-cong-nghe-can-tho/",
        "Hướng dẫn thực hiện Quy trình đánh giá kết quả rèn luyện sinh viên chính quy CTUT (2024)",
        "quy_che_dao_tao",
    ),
    (
        "https://phongdbcl.ctuet.edu.vn/wp-content/uploads/2025/07/"
        "422-qd-dhktcn-quyetdinh-banhanhquydinh-tochucthi-kiemtra-danhgiahocphan-"
        "20250731032059-e.pdf",
        "Quyết định 422/QĐ-ĐHKTCN ban hành Quy định tổ chức thi, kiểm tra, "
        "đánh giá học phần CTUT",
        "quy_che_dao_tao",
    ),
    # Quality assurance & program self-evaluation reports (phongdbcl)
    (
        "https://phongdbcl.ctuet.edu.vn/wp-content/uploads/2025/05/"
        "BAO-CAO-THUONG-NIEN-2024-FN-1.pdf",
        "Báo cáo thường niên năm 2024 Trường Đại học Kỹ thuật – Công nghệ Cần Thơ",
        "quy_che_dao_tao",
    ),
    (
        "https://phongdbcl.ctuet.edu.vn/wp-content/uploads/2025/07/"
        "dhKTCNCANTHO_bctdgctCNTT_2025_1.pdf",
        "Báo cáo tự đánh giá chương trình đào tạo ngành Công nghệ thông tin (2025)",
        "ctdt",
    ),
    (
        "https://phongdbcl.ctuet.edu.vn/wp-content/uploads/2025/07/"
        "dhKTCNCANTHO_bctdgctKT_2025_1.pdf",
        "Báo cáo tự đánh giá chương trình đào tạo ngành Kế toán (2025)",
        "ctdt",
    ),
    (
        "https://phongdbcl.ctuet.edu.vn/wp-content/uploads/2025/07/"
        "dhKTCNCANTHO_bctdgctKHMT_1.pdf",
        "Báo cáo tự đánh giá chương trình đào tạo ngành Khoa học máy tính",
        "ctdt",
    ),
    (
        "https://phongdbcl.ctuet.edu.vn/wp-content/uploads/2025/07/"
        "dhKTCNCANTHO_bctdgctKTPM_1.pdf",
        "Báo cáo tự đánh giá chương trình đào tạo ngành Kỹ thuật phần mềm",
        "ctdt",
    ),
    (
        "https://phongdbcl.ctuet.edu.vn/wp-content/uploads/2025/07/"
        "dhKTCNCANTHO_bctdgctKHDL_2025_1.pdf",
        "Báo cáo tự đánh giá chương trình đào tạo ngành Khoa học dữ liệu (2025)",
        "ctdt",
    ),
    (
        "https://phongdbcl.ctuet.edu.vn/wp-content/uploads/2025/07/"
        "dhKTCNCANTHO_bctdgctLogistics_2025_1.pdf",
        "Báo cáo tự đánh giá chương trình đào tạo ngành Logistics và "
        "quản lý chuỗi cung ứng (2025)",
        "ctdt",
    ),
    (
        "https://phongdbcl.ctuet.edu.vn/wp-content/uploads/2025/07/"
        "dhKTCNCANTHO_bctdgctNNA_2025_1.pdf",
        "Báo cáo tự đánh giá chương trình đào tạo ngành Ngôn ngữ Anh (2025)",
        "ctdt",
    ),
    (
        "https://phongdbcl.ctuet.edu.vn/wp-content/uploads/2025/07/"
        "dhKTCNCANTHO_bctdgctQTKD_2025_1.pdf",
        "Báo cáo tự đánh giá chương trình đào tạo ngành Quản trị kinh doanh (2025)",
        "ctdt",
    ),
    (
        "https://phongdbcl.ctuet.edu.vn/wp-content/uploads/2025/07/"
        "dhKTCNCANTHO_bctdgctTCNH_2025_1.pdf",
        "Báo cáo tự đánh giá chương trình đào tạo ngành Tài chính – Ngân hàng (2025)",
        "ctdt",
    ),
    (
        "https://phongdbcl.ctuet.edu.vn/wp-content/uploads/2025/07/"
        "dhKTCNCANTHO_bctdgctLUAT_2025_1.pdf",
        "Báo cáo tự đánh giá chương trình đào tạo ngành Luật (2025)",
        "ctdt",
    ),
    # Student academic forms from phongctct.ctuet.edu.vn/sinh-vien/
    (
        "https://drive.google.com/file/d/1Tif0G9JJp4jj1QbuxX3DqlnCAMEu73JP/view?usp=drive_link",
        "Mẫu đơn xin bảo lưu kết quả học tập CTUT",
        "thu_tuc_hoc_vu",
    ),
    (
        "https://drive.google.com/file/d/17y9IGuhpwFfDXLkQfsNNWaSLldPSqdMP/view?usp=drive_link",
        "Mẫu đơn xin tiếp tục học (học lại sau tạm nghỉ) CTUT",
        "thu_tuc_hoc_vu",
    ),
    (
        "https://drive.google.com/file/d/19f4rOxnT0l93l-_G8SF6n2rNryV1MG8w/view?usp=drive_link",
        "Mẫu đơn xin thôi học CTUT (Mẫu 2025)",
        "thu_tuc_hoc_vu",
    ),
    (
        "https://drive.google.com/file/d/19CH1UAMjAA4icUnWzZO8BgTkTSiUnJf6/view?usp=drive_link",
        "Mẫu đơn làm lại thẻ sinh viên CTUT",
        "thu_tuc_hoc_vu",
    ),
    (
        "https://drive.google.com/file/d/1vBzeULCmwnBWqgDc7xQTqBVmHkStTYdX/view?usp=drive_link",
        "Mẫu giấy xác nhận hoàn cảnh khó khăn CTUT",
        "thu_tuc_hoc_vu",
    ),
    # pdaotao.ctuet.edu.vn academic regulations & curriculum descriptions
    (
        "https://pdaotao.ctuet.edu.vn/NewsDetail.aspx?NewsID=1472",
        "Quy định thực hiện Đồ án/Khóa luận tốt nghiệp, Thực tập tốt nghiệp CTUT",
        "quy_che_dao_tao",
    ),
    (
        "https://pdaotao.ctuet.edu.vn/NewsDetail.aspx?NewsID=1266",
        "Quy định Chuẩn đầu ra Ngoại ngữ và Chuẩn kỹ năng sử dụng Công nghệ thông tin CTUT",
        "quy_che_dao_tao",
    ),
    (
        "https://pdaotao.ctuet.edu.vn/NewsDetail.aspx?NewsID=1366",
        "Quyết định kiểm tra trình độ tiếng Anh đầu vào; chuyển điểm, cải thiện điểm "
        "Anh văn căn bản",
        "quy_che_dao_tao",
    ),
    (
        "https://pdaotao.ctuet.edu.vn/NewsDetail.aspx?NewsID=1442",
        "Quy định xét và công nhận giá trị chuyển đổi kết quả học tập trình độ đại học CTUT",
        "quy_che_dao_tao",
    ),
    (
        "https://pdaotao.ctuet.edu.vn/NewsDetail.aspx?NewsID=1402",
        "Quy chế Quản lý văn bằng, chứng chỉ Trường Đại học Kỹ thuật – Công nghệ Cần Thơ",
        "quy_che_dao_tao",
    ),
    (
        "https://pdaotao.ctuet.edu.vn/NewsDetail.aspx?NewsID=1677",
        "Quy định triển khai Khung năng lực số cho người học tại CTUT",
        "quy_che_dao_tao",
    ),
    (
        "https://pdaotao.ctuet.edu.vn/NewsDetail.aspx?NewsID=1414",
        "Bản mô tả chương trình đào tạo các ngành CTUT",
        "ctdt",
    ),
    (
        "https://pdaotao.ctuet.edu.vn/NewsDetail.aspx?NewsID=1411",
        "Chuẩn đầu ra các ngành đào tạo trình độ đại học CTUT",
        "ctdt",
    ),
    # Tuition fee rates & student payment notices (phongtckt.ctuet.edu.vn)
    (
        "https://drive.google.com/file/d/1azi86Cj97HFcFHrTSk_6TNygUuJfOym3/view?usp=sharing",
        "Quyết định 425/QĐ-ĐHKTCN về mức thu học phí năm học 2026–2027 CTUT",
        "hoc_phi",
    ),
    (
        "https://drive.google.com/file/d/1d75PbR_4ATf681IjnaiC6GI17W_HVvB2/view?usp=sharing",
        "Thông báo 358/TB-ĐHKTCN về mức học phí làm cơ sở tính miễn, giảm học phí "
        "năm học 2026–2027",
        "hoc_phi",
    ),
    (
        "https://drive.google.com/file/d/1GwLyy18V6wrw9e6LhCUBKbd43IiSqvI9/view?usp=sharing",
        "Thông báo 614/TB-ĐHKTCN về việc nộp học phí năm học 2026–2027 CTUT",
        "hoc_phi",
    ),
    (
        "https://drive.google.com/file/d/11VWdQuqIYWwLQ7UjYvVhAwa7mspJNFH8/view?usp=sharing",
        "Thông báo 776/TB-ĐHKTCN về việc nộp học phí đối với sinh viên được miễn, "
        "giảm học phí từ năm học 2026–2027",
        "hoc_phi",
    ),
    (
        "https://drive.google.com/file/d/13awVtVwpgIrrlcEkZUGol84jgfhcTI57/view?usp=sharing",
        "Quyết định 731/QĐ-ĐHKTCN về mức thu học phí năm học 2025–2026 CTUT",
        "hoc_phi",
    ),
    (
        "https://drive.google.com/file/d/1_1IgFF_qcWslxP1PQczWPX0ytpps1tE3/view?usp=sharing",
        "Quyết định 46/QĐ-ĐHKTCN về mức thu học phí năm học 2025–2026 "
        "ngành Khoa học dữ liệu Khóa 2025",
        "hoc_phi",
    ),
    (
        "https://drive.google.com/file/d/1ZvTwj1n6r7TEemZVtaWjaj5O5ELFD5-x/view?usp=sharing",
        "Thông báo 633/TB-ĐHKTCN về việc nộp học phí năm học 2025–2026 CTUT",
        "hoc_phi",
    ),
)

_SUBSTANTIVE_HUB_URLS = frozenset(
    {
        "https://phongctct.ctuet.edu.vn/danh-gia-ren-luyen/",
        "https://phongctct.ctuet.edu.vn/so-tay-sinh-vien-2026/",
        "https://phongctct.ctuet.edu.vn/bieu-mau/",
        "https://phongtckt.ctuet.edu.vn/trang-ch%E1%BB%A7/sinh-vi%C3%AAn",
        "https://khoaddt.ctuet.edu.vn/index.php/muc-tieu-chuan-dau-ra/",
        "https://khoaktck.ctuet.edu.vn/chuong-trinh-day-hoc/",
        "https://khoaktck.ctuet.edu.vn/quy-dinh-bieu-mau/",
        "https://trungtamnnth.ctuet.edu.vn/chung-chi-udcntt-co-ban/",
    }
)

_BLOCKED_HOSTS = frozenset(
    {
        "sinhvien.ctuet.edu.vn",
        "elearning.ctuet.edu.vn",
        "quanlytuyensinh.ctuet.edu.vn",
        "thuvienso.ctuet.edu.vn",
    }
)
_BLOCKED_PATH_PARTS = (
    "/wp-admin",
    "/wp-login",
    "/wp-json",
    "/feed/",
    "/tag/",
    "/author/",
    "/page/",
    "?replytocom=",
)
_ASSET_EXTS = (
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".svg",
    ".webp",
    ".css",
    ".js",
    ".ico",
    ".woff",
    ".woff2",
    ".zip",
    ".rar",
    ".mp4",
    ".mp3",
)
_PII_AND_NOISE_KEYWORDS = (
    "danh-sach",
    "danh sach",
    "vinh-danh",
    "vinh danh",
    "canh-bao-hoc-vu-doi-voi-sinh-vien",
    "canh bao hoc vu doi voi sinh vien",
    "buoc-thoi-hoc",
    "buoc thoi hoc",
    "quyet-dinh-tot-nghiep",
    "quyet dinh tot nghiep",
    "quyet-dinh-hoc-bong-khuyen-khich",
    "quyet dinh hoc bong khuyen khich",
    "mien-giam-hoc-phi-cho-sinh-vien-chinh-quy",
    "mien-giam-hoc-phi-hoc-ky",
    "quyet-dinh-ve-viec-mien-giam-hoc-phi-cho-sinh-vien",
    "khen-thuong-sinh-vien",
    "trung-tuyen",
    "trung tuyen",
    "du-kien-mien-giam",
    "ket-qua-xet-hoc-bong",
    "ket-qua-hoc-bong",
    "quyet-dinh-cap-hoc-bong",
    "quyet dinh cap hoc bong",
    "quyet-dinh-tro-cap-xa-hoi-nam-2020",
    "lich-bao-cao",
    "lich bao cao",
    "thanh-lap-hoi-dong",
    "thanh lap hoi dong",
    "gioi-thieu",
    "su-mang",
    "nhan-su",
    "hinh-anh-hoat-dong",
    "le-trao-bang",
    "tuan-sinh-hoat-cong-dan",
    "so-do-to-chuc",
    "lien-he",
)
_DOC_TYPE_PREFIX = {
    "quy_che_dao_tao": "qc",
    "hoc_phi": "hp",
    "thu_tuc_hoc_vu": "tt",
    "ctdt": "ctdt",
    "hoc_bong": "hb",
}
_MANIFEST_FIELDS = (
    "doc_id",
    "title",
    "doc_type",
    "source_url",
    "issued_date",
    "effective",
    "path",
    "cohort_from",
    "cohort_to",
    "doc_tier",
    "superseded_by",
    "source_note",
)
_META_DATE_KEYS = frozenset(
    {
        "article:published_time",
        "datepublished",
        "article:modified_time",
        "og:updated_time",
        "datemodified",
        "dc.date.issued",
        "date",
    }
)


def _fold_ascii(text: str) -> str:
    replaced = text.replace("đ", "d").replace("Đ", "D")
    normalized = unicodedata.normalize("NFKD", replaced)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).lower()


def is_allowed_ctut_url(url: str) -> bool:
    """Return True if url belongs to a public, allowed CTUT domain and is not an asset/admin URL."""
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return False
    host = parsed.hostname.lower() if parsed.hostname else ""
    if not (host == "ctuet.edu.vn" or host.endswith(".ctuet.edu.vn")):
        return False
    if host in _BLOCKED_HOSTS:
        return False

    lowered = url.lower()
    if any(part in lowered for part in _BLOCKED_PATH_PARTS):
        return False
    if "#" in url:
        return False
    if parsed.path.lower().endswith(_ASSET_EXTS):
        return False
    return True


def is_safe_download_url(url: str) -> bool:
    """Allow only HTTPS/HTTP URLs targeting trusted CTUT or public Google Drive domains."""
    if not url or any(ch.isspace() for ch in url):
        return False
    parsed = urlparse(url)
    if parsed.scheme.lower() not in {"http", "https"}:
        return False
    if parsed.username is not None or parsed.password is not None or not parsed.hostname:
        return False
    host = parsed.hostname.lower().rstrip(".")
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    if host == "ctuet.edu.vn" or host.endswith(".ctuet.edu.vn"):
        return is_allowed_ctut_url(url)
    return host in {"drive.google.com", "drive.usercontent.google.com"} or host.endswith(
        ".googleusercontent.com"
    )


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject HTTP redirects pointing to untrusted hosts, IPs, or non-HTTP schemes."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        target = urljoin(req.full_url, newurl)
        if not is_safe_download_url(target):
            raise urllib.error.URLError(f"Blocked unsafe redirect: {target}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_SAFE_OPENER = urllib.request.build_opener(_SafeRedirectHandler)
_ROBOTS_CACHE: dict[str, urllib.robotparser.RobotFileParser | None] = {}


def _can_fetch_robots(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if not (host == "ctuet.edu.vn" or host.endswith(".ctuet.edu.vn")):
        return True
    origin = f"{parsed.scheme.lower()}://{parsed.netloc}"
    if origin not in _ROBOTS_CACHE:
        robots_url = f"{origin}/robots.txt"
        rp = urllib.robotparser.RobotFileParser()
        rp.set_url(robots_url)
        try:
            req = urllib.request.Request(robots_url, headers={"User-Agent": USER_AGENT})
            with _SAFE_OPENER.open(req, timeout=5) as resp:
                raw = resp.read(MAX_ROBOTS_BYTES)
            rp.parse(raw.decode("utf-8", errors="replace").splitlines())
            _ROBOTS_CACHE[origin] = rp
        except Exception:
            _ROBOTS_CACHE[origin] = None
    cached = _ROBOTS_CACHE[origin]
    if cached is None:
        return True
    return cached.can_fetch(USER_AGENT, url)


def is_student_list_noise(url: str, title: str) -> bool:
    """Return True for personal student-list decisions or non-academic navigation pages."""
    combined = f"{_fold_ascii(url)} {_fold_ascii(title)}"
    return any(keyword in combined for keyword in _PII_AND_NOISE_KEYWORDS)


def drive_download_url(url: str) -> str | None:
    """Convert a public Google Drive /file/d/<id> URL into its direct download URL."""
    match = re.match(
        r"^https?://drive\.google\.com/file/d/([A-Za-z0-9_-]+)",
        url.strip(),
        flags=re.I,
    )
    if not match:
        return None
    return f"https://drive.google.com/uc?export=download&id={match.group(1)}"


def infer_doc_type(url: str, title: str, default_type: str) -> str:
    """Refine document category from URL/title while prioritizing regulations & handbooks."""
    folded = f"{_fold_ascii(url)} {_fold_ascii(title)}"
    if "so tay sinh vien" in folded or "so-tay-sinh-vien" in folded:
        return "quy_che_dao_tao"
    if "hoc bong" in folded or "hoc-bong" in folded:
        return "hoc_bong"
    if any(k in folded for k in ("bctdgct", "bao cao tu danh gia", "bao cao tdg")):
        return "ctdt"
    if any(
        k in folded
        for k in (
            "hoc phi",
            "hoc-phi",
            "mien giam",
            "mien-giam",
            "tro cap",
            "bao hiem y te",
            "bhyt",
        )
    ):
        return "hoc_phi"
    if any(k in folded for k in ("quy che", "quy-che", "quy dinh", "quy-dinh", "ren luyen")):
        return "quy_che_dao_tao"
    if any(
        k in folded
        for k in (
            "chuong trinh dao tao",
            "chuong-trinh-dao-tao",
            "chuong trinh day hoc",
            "chuong-trinh-day-hoc",
            "chuan dau ra",
            "chuan-dau-ra",
            "nganh ",
        )
    ):
        return "ctdt"
    if any(k in folded for k in ("bieu mau", "bieu-mau", "thu tuc", "quy trinh", "xac nhan")):
        return "thu_tuc_hoc_vu"
    return default_type


def parse_http_last_modified(header_value: str | None) -> date | None:
    """Parse an HTTP Last-Modified RFC 2822 timestamp into a validated local date."""
    if not header_value or not header_value.strip():
        return None
    try:
        dt = parsedate_to_datetime(header_value.strip())
    except (TypeError, ValueError, OverflowError):
        return None
    return _safe_date(dt.year, dt.month, dt.day)


def _safe_date(year: int, month: int, day: int) -> date | None:
    if not (2010 <= year <= 2030):
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _strip_scripts_and_tags(raw_html: str) -> str:
    no_scripts = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.I | re.S)
    no_tags = re.sub(r"<[^>]+>", " ", no_scripts)
    return html_lib.unescape(re.sub(r"\s+", " ", no_tags)).strip()


class _MetaDateParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta_dates: list[tuple[str, date]] = []
        self.time_dates: list[date] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "").strip() for k, v in attrs}
        tag_lower = tag.lower()
        if tag_lower == "meta":
            key = (
                attr_map.get("property")
                or attr_map.get("name")
                or attr_map.get("itemprop")
                or ""
            ).lower()
            content = attr_map.get("content", "")
            if key in _META_DATE_KEYS:
                match = re.match(r"(\d{4})-(\d{2})-(\d{2})", content)
                if match:
                    year, month, day = (int(match.group(i)) for i in (1, 2, 3))
                    parsed = _safe_date(year, month, day)
                    if parsed is not None:
                        self.meta_dates.append((key, parsed))
        elif tag_lower == "time":
            dt = attr_map.get("datetime", "")
            match = re.match(r"(\d{4})-(\d{2})-(\d{2})", dt)
            if match:
                parsed = _safe_date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
                if parsed is not None:
                    self.time_dates.append(parsed)


def extract_meta_date(html: str) -> date | None:
    """Extract explicit publication/issued date strictly from <meta>, <time>, or JSON-LD."""
    parser = _MetaDateParser()
    try:
        parser.feed(html)
    except Exception:
        pass

    priority = (
        "article:published_time",
        "datepublished",
        "dc.date.issued",
        "date",
        "article:modified_time",
        "og:updated_time",
        "datemodified",
    )
    for key in priority:
        for found_key, found_date in parser.meta_dates:
            if found_key == key:
                return found_date

    if parser.time_dates:
        return parser.time_dates[0]

    for pattern in (
        r'"datePublished"\s*:\s*"(\d{4})-(\d{2})-(\d{2})',
        r'"dateModified"\s*:\s*"(\d{4})-(\d{2})-(\d{2})',
    ):
        match = re.search(pattern, html, flags=re.I)
        if match:
            parsed = _safe_date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            if parsed is not None:
                return parsed
    return None


def extract_issued_date(html: str, url: str = "") -> date | None:
    """Extract an explicit publication/issued date from HTML metadata or visible text."""
    meta_date = extract_meta_date(html)
    if meta_date is not None:
        return meta_date

    visible_text = _strip_scripts_and_tags(html)
    vi_match = re.search(
        r"ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+(\d{4})",
        visible_text,
        flags=re.I,
    )
    if vi_match:
        parsed = _safe_date(int(vi_match.group(3)), int(vi_match.group(2)), int(vi_match.group(1)))
        if parsed is not None:
            return parsed

    for match in re.finditer(r"\b(\d{1,2})[/-](\d{1,2})[/-](20\d{2})\b", visible_text):
        parsed = _safe_date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
        if parsed is not None:
            return parsed

    return None


def _extract_balanced_element(
    raw_html: str, attr_regex: str, tags: str = "div|article|main"
) -> str | None:
    open_pattern = re.compile(
        rf"<({tags})\b[^>]*{attr_regex}[^>]*>",
        flags=re.I | re.S,
    )
    match = open_pattern.search(raw_html)
    if not match:
        return None
    tag = match.group(1).lower()
    start = match.start()
    token_re = re.compile(rf"<(/?){tag}\b[^>]*>", flags=re.I)
    depth = 0
    for tok in token_re.finditer(raw_html, pos=start):
        if tok.group(1) == "/":
            depth -= 1
            if depth <= 0:
                return raw_html[start : tok.end()]
        else:
            depth += 1
    return raw_html[start:]


def _clean_container_html(fragment: str) -> str:
    cleaned = re.sub(
        r"<(script|style|form|nav|aside|footer|noscript)[^>]*>.*?</\1>",
        "",
        fragment,
        flags=re.I | re.S,
    )
    return cleaned.strip()


def _truncate_title(text: str, max_len: int = 200) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_len:
        return cleaned
    cut = cleaned[:max_len]
    if " " in cut:
        word_safe = cut.rsplit(" ", 1)[0].rstrip(" ,;:-–—")
        if len(word_safe) >= max_len // 2:
            return word_safe
    return cut


def _extract_title(html: str, fallback: str) -> str:
    for pattern in (
        r'<div[^>]+class=["\'][^"\']*head[^"\']*["\'][^>]*>\s*<h\d[^>]*>(.*?)</h\d>',
        r"<h1[^>]*>(.*?)</h1>",
        r"<title[^>]*>(.*?)</title>",
    ):
        match = re.search(pattern, html, flags=re.I | re.S)
        if match:
            cleaned = _strip_scripts_and_tags(match.group(1))
            if cleaned and "phòng đào tạo" not in cleaned.lower():
                return _truncate_title(cleaned)
    return _truncate_title(fallback)


def extract_main_body(url: str, raw_html: str, fallback_title: str = "") -> tuple[str, str]:
    """Extract clean article title and main content HTML without site navigation/sidebars."""
    host = (urlparse(url).hostname or "").lower()
    if host == "pdaotao.ctuet.edu.vn":
        title = _extract_title(raw_html, fallback_title or url)
        body = _extract_balanced_element(
            raw_html, r'id=["\']ctl00_ContentPlaceHolder_ContentID["\']'
        )
        if body:
            return title, _clean_container_html(body)

    for marker in (
        r'class=["\'][^"\']*tdb_single_content[^"\']*["\']',
        r'class=["\'][^"\']*td-post-content[^"\']*["\']',
        r'class=["\'][^"\']*entry-content[^"\']*["\']',
        r'role=["\']main["\']',
        r'class=["\'][^"\']*td-main-content[^"\']*["\']',
    ):
        section = _extract_balanced_element(raw_html, marker)
        if section:
            cleaned = _clean_container_html(section)
            if len(_strip_scripts_and_tags(cleaned)) >= 40:
                return _extract_title(raw_html, fallback_title or url), cleaned

    main_tag = _extract_balanced_element(raw_html, r"", tags="article|main")
    fallback_body = _clean_container_html(main_tag or raw_html)
    return _extract_title(raw_html, fallback_title or url), fallback_body


def make_doc_id(doc_type: str, title_or_slug: str, used_ids: set[str]) -> str:
    """Create a unique ASCII doc_id slug prefixed by category code."""
    prefix = _DOC_TYPE_PREFIX.get(doc_type, "doc")
    folded = _fold_ascii(title_or_slug)
    slug = re.sub(r"[^a-z0-9]+", "-", folded).strip("-")[:48].rstrip("-")
    base = f"{prefix}-{slug or 'item'}"

    candidate = base
    suffix = 2
    while candidate in used_ids:
        candidate = f"{base}-{suffix}"
        suffix += 1
    used_ids.add(candidate)
    return candidate


def detect_attachment_ext(content: bytes, url: str) -> str | None:
    """Validate binary attachment magic bytes against expected PDF/DOCX extensions."""
    path_lower = urlparse(url).path.lower()
    stripped = content.lstrip()
    if stripped.startswith(b"%PDF-"):
        return ".pdf"
    if content.startswith(b"PK\x03\x04"):
        if path_lower.endswith(".docx") or b"word/" in content[:4096]:
            return ".docx"
    return None


def write_manifest_csv(docs: list[Document], path: Path) -> None:
    """Write Document records as RFC-4180 UTF-8 CSV matching load_manifest schema."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=_MANIFEST_FIELDS)
        writer.writeheader()
        for doc in docs:
            writer.writerow(
                {
                    "doc_id": doc.doc_id,
                    "title": doc.title,
                    "doc_type": doc.doc_type,
                    "source_url": doc.source_url,
                    "issued_date": doc.issued_date.isoformat() if doc.issued_date else "",
                    "effective": "true" if doc.effective else "false",
                    "path": doc.path.replace("\\", "/"),
                    "cohort_from": "" if doc.cohort_from is None else str(doc.cohort_from),
                    "cohort_to": "" if doc.cohort_to is None else str(doc.cohort_to),
                    "doc_tier": doc.doc_tier,
                    "superseded_by": doc.superseded_by or "",
                    "source_note": doc.source_note or "",
                }
            )


def _looks_expired(title: str, visible_text: str) -> bool:
    folded = _fold_ascii(f"{title} {visible_text[:600]}")
    return any(marker in folded for marker in ("het hieu luc", "bai bo quyet dinh"))


def _is_article_candidate(url: str, hub_urls: set[str]) -> bool:
    if url in _SUBSTANTIVE_HUB_URLS:
        return True
    if url in hub_urls:
        return False
    lowered = url.lower()
    if any(skip in lowered for skip in ("/category/", "news.aspx?menuid=", "pagecontent.aspx")):
        return False
    if urlparse(url).path.lower() in {"", "/"}:
        return False
    return True


def _extract_hub_candidates(
    hub_url: str,
    raw_html: str,
    hub_urls: set[str],
    default_type: str,
) -> list[tuple[str, str, str, date | None]]:
    """Extract candidate article links strictly from hub main/listing sections."""
    candidates: list[tuple[str, str, str, date | None]] = []
    seen: set[str] = set()
    host = (urlparse(hub_url).hostname or "").lower()

    if host == "pdaotao.ctuet.edu.vn":
        listing = _extract_balanced_element(raw_html, r'class=["\'][^"\']*news-list[^"\']*["\']')
        if listing:
            item_re = re.compile(
                r'<div class="item">.*?<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>.*?'
                r'(?:Ngày đăng:\s*(\d{1,2})[/-](\d{1,2})[/-](20\d{2}))?.*?</div>',
                flags=re.I | re.S,
            )
            for match in item_re.finditer(listing):
                abs_url = urljoin(hub_url, match.group(1).strip()).split("#")[0]
                title = _strip_scripts_and_tags(match.group(2))
                if not is_allowed_ctut_url(abs_url) or is_student_list_noise(abs_url, title):
                    continue
                if abs_url in seen:
                    continue
                seen.add(abs_url)
                item_date = None
                if match.group(3):
                    item_date = _safe_date(
                        int(match.group(5)), int(match.group(4)), int(match.group(3))
                    )
                doc_type = infer_doc_type(abs_url, title, default_type)
                candidates.append((abs_url, title or abs_url, doc_type, item_date))
        return candidates

    listing_html = raw_html
    for marker in (
        r'class=["\'][^"\']*tdb-category-loop-posts[^"\']*["\']',
        r'class=["\'][^"\']*tdb_loop[^"\']*["\']',
        r'class=["\'][^"\']*td-ss-main-content[^"\']*["\']',
        r'role=["\']main["\']',
    ):
        found = _extract_balanced_element(raw_html, marker)
        if found:
            listing_html = found
            break
    listing_html = _clean_container_html(listing_html)

    link_re = re.compile(r'<a[^>]+href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', flags=re.I | re.S)
    for match in link_re.finditer(listing_html):
        href, inner = match.group(1), match.group(2)
        abs_url = urljoin(hub_url, href.strip()).split("#")[0]
        title = _strip_scripts_and_tags(inner)
        if abs_url in seen:
            continue
        is_drive_file = drive_download_url(abs_url) is not None
        if not is_drive_file and not is_allowed_ctut_url(abs_url):
            continue
        if not is_drive_file and not _is_article_candidate(abs_url, hub_urls):
            continue
        if is_student_list_noise(abs_url, title):
            continue
        seen.add(abs_url)
        doc_type = infer_doc_type(abs_url, title, default_type)
        candidates.append((abs_url, title or abs_url, doc_type, None))

    return candidates


def parse_sitemap_xml(
    xml: str,
    default_type: str,
    limit: int = 15,
) -> list[tuple[str, str, str, date | None]]:
    """Extract matching CTUT sitemap URLs and optional <lastmod> dates."""
    items: list[tuple[str, str, str, date | None]] = []
    keywords = (
        "chuong-trinh-dao-tao",
        "dao-tao-nhung-gi",
        "quy-dinh",
        "luan-van",
        "thuc-tap",
        "mo-ta-chuong-trinh",
    )
    for block in re.findall(r"<url>(.*?)</url>", xml, flags=re.I | re.S):
        loc_match = re.search(r"<loc>(.*?)</loc>", block, flags=re.I | re.S)
        if not loc_match:
            continue
        loc = loc_match.group(1).strip()
        if not is_allowed_ctut_url(loc) or is_student_list_noise(loc, loc):
            continue
        folded = _fold_ascii(loc)
        if not any(k in folded for k in keywords):
            continue
        lastmod: date | None = None
        lm_match = re.search(r"<lastmod>\s*(\d{4})-(\d{2})-(\d{2})", block, flags=re.I)
        if lm_match:
            lastmod = _safe_date(
                int(lm_match.group(1)), int(lm_match.group(2)), int(lm_match.group(3))
            )
        items.append((loc, Path(urlparse(loc).path.rstrip("/")).name, default_type, lastmod))
        if len(items) >= limit:
            break
    return items


def format_attachment_title(
    page_title: str,
    anchor_text: str,
    total_attachments: int = 1,
) -> str:
    """Prefer readable Vietnamese prose anchor text; fall back to the host page title."""
    cleaned_page = " ".join(page_title.split())
    cleaned_anchor = " ".join(anchor_text.split())
    anchor_lower = cleaned_anchor.lower()
    has_generic_cta = any(
        phrase in anchor_lower
        for phrase in ("xem chi tiết", "tải về", "tại đây", "bấm vào đây", "download")
    )
    is_readable_prose = (
        len(cleaned_anchor) >= 12
        and " " in cleaned_anchor
        and not has_generic_cta
        and not anchor_lower.endswith((".pdf", ".docx", ".doc"))
        and "_" not in cleaned_anchor
        and not re.match(r"^[A-Za-z0-9._-]+$", cleaned_anchor)
    )
    if is_readable_prose:
        if (
            total_attachments > 1
            and len(cleaned_anchor) < 40
            and cleaned_anchor.lower() not in cleaned_page.lower()
        ):
            return _truncate_title(f"{cleaned_page} — {cleaned_anchor}")
        return _truncate_title(cleaned_anchor)
    if total_attachments > 1 and cleaned_anchor and not has_generic_cta:
        return _truncate_title(f"{cleaned_page} ({cleaned_anchor})")
    return _truncate_title(cleaned_page)


def _fetch_sitemap_candidates(
    sitemap_url: str,
    default_type: str,
    limit: int = 15,
) -> list[tuple[str, str, str, date | None]]:
    if not is_safe_download_url(sitemap_url) or not _can_fetch_robots(sitemap_url):
        return []
    req = urllib.request.Request(sitemap_url, headers={"User-Agent": USER_AGENT})
    try:
        with _SAFE_OPENER.open(req, timeout=10) as resp:
            raw = resp.read(MAX_SITEMAP_BYTES + 1)
            if len(raw) > MAX_SITEMAP_BYTES:
                return []
            xml = raw.decode("utf-8", errors="replace")
    except Exception:
        return []

    return parse_sitemap_xml(xml, default_type, limit=limit)


def _download_binary(url: str) -> tuple[bytes, str, date | None] | None:
    target = drive_download_url(url) or url
    if not is_safe_download_url(target) or not _can_fetch_robots(target):
        return None
    req = urllib.request.Request(target, headers={"User-Agent": USER_AGENT})
    try:
        with _SAFE_OPENER.open(req, timeout=20) as resp:
            data = resp.read(MAX_ATTACHMENT_BYTES + 1)
            if len(data) > MAX_ATTACHMENT_BYTES:
                return None
            ext = detect_attachment_ext(data, resp.geturl() or url)
            if ext is None:
                return None
            lm_date = parse_http_last_modified(resp.headers.get("Last-Modified"))
            return data, ext, lm_date
    except Exception:
        return None


def _round_robin_candidates(
    grouped: dict[str, list[tuple[str, str, str, date | None]]],
    max_docs: int,
) -> list[tuple[str, str, str, date | None]]:
    ordered: list[tuple[str, str, str, date | None]] = []
    seen_urls: set[str] = set()
    categories = ["quy_che_dao_tao", "hoc_phi", "thu_tuc_hoc_vu", "ctdt", "hoc_bong"]
    queues = {cat: list(grouped.get(cat, [])) for cat in categories}

    while len(ordered) < max_docs * 2 and any(queues.values()):
        for cat in categories:
            while queues[cat]:
                item = queues[cat].pop(0)
                if item[0] not in seen_urls:
                    seen_urls.add(item[0])
                    ordered.append(item)
                    break
    return ordered


def _wrap_clean_html(title: str, source_url: str, body_html: str) -> bytes:
    escaped_title = html_lib.escape(title)
    escaped_url = html_lib.escape(source_url)
    doc = (
        '<!DOCTYPE html>\n<html lang="vi">\n<head>\n'
        '<meta charset="utf-8">\n'
        f"<title>{escaped_title}</title>\n"
        f'<meta name="source-url" content="{escaped_url}">\n'
        "</head>\n<body>\n"
        f"<h1>{escaped_title}</h1>\n"
        f"{body_html}\n"
        "</body>\n</html>\n"
    )
    return doc.encode("utf-8")


async def crawl_corpus(
    output_dir: Path,
    manifest_path: Path,
    max_docs: int = 95,
    per_hub_limit: int = 12,
) -> list[Document]:
    """Crawl public CTUT portals using Crawl4AI, save files to output_dir, write manifest.csv."""
    from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig

    browser_cfg = BrowserConfig(headless=True)
    run_cfg = CrawlerRunConfig(
        check_robots_txt=True,
        user_agent=USER_AGENT,
        page_timeout=30000,
    )

    hub_urls = {url for url, _ in SEED_HUBS}
    grouped_candidates: dict[str, list[tuple[str, str, str, date | None]]] = defaultdict(list)

    for sitemap_url, default_type in _SITEMAP_SEEDS:
        items = await asyncio.to_thread(_fetch_sitemap_candidates, sitemap_url, default_type)
        for item in items:
            grouped_candidates[item[2]].append(item)
        await asyncio.sleep(POLITE_DELAY_S)

    async with AsyncWebCrawler(config=browser_cfg) as crawler:
        for hub_url, default_type in SEED_HUBS:
            if hub_url in _SUBSTANTIVE_HUB_URLS:
                grouped_candidates[default_type].append((hub_url, hub_url, default_type, None))
            try:
                res = await crawler.arun(url=hub_url, config=run_cfg)
            except Exception:
                res = None
            if res and getattr(res, "success", False):
                raw_html = getattr(res, "html", "") or ""
                links = _extract_hub_candidates(hub_url, raw_html, hub_urls, default_type)
                for item in links[:per_hub_limit]:
                    grouped_candidates[item[2]].append(item)
            await asyncio.sleep(POLITE_DELAY_S)

        priority_items: list[tuple[str, str, str, date | None]] = [
            (u, t, dt, None) for u, t, dt in PRIORITY_CANDIDATES
        ]
        priority_url_set = {item[0] for item in priority_items}
        rr_queue = _round_robin_candidates(grouped_candidates, max_docs=max_docs)
        queue = priority_items + [item for item in rr_queue if item[0] not in priority_url_set]
        docs: list[Document] = []
        used_ids: set[str] = set()
        seen_hashes: set[str] = set()

        def _save_doc(
            *,
            title: str,
            doc_type: str,
            source_url: str,
            issued_date: date | None,
            effective: bool,
            payload: bytes,
            ext: str,
        ) -> None:
            digest = hashlib.sha256(payload).hexdigest()
            if digest in seen_hashes:
                return
            seen_hashes.add(digest)
            doc_id = make_doc_id(doc_type, title, used_ids)
            output_root = output_dir.resolve()
            target_file = (output_root / doc_type / f"{doc_id}{ext}").resolve()
            if not target_file.is_relative_to(output_root):
                raise ValueError(f"Output path escapes output_dir: {target_file}")
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_bytes(payload)
            cwd_root = Path.cwd().resolve()
            rel_path = (
                target_file.relative_to(cwd_root).as_posix()
                if target_file.is_relative_to(cwd_root)
                else (Path(output_dir.name) / doc_type / f"{doc_id}{ext}").as_posix()
            )
            docs.append(
                Document(
                    doc_id=doc_id,
                    title=title,
                    doc_type=doc_type,
                    source_url=source_url,
                    issued_date=issued_date,
                    effective=effective,
                    path=rel_path,
                )
            )

        for url, link_title, base_doc_type, hint_date in queue:
            if len(docs) >= max_docs:
                break

            is_direct_bin = drive_download_url(url) is not None or urlparse(
                url
            ).path.lower().endswith((".pdf", ".docx"))
            if is_direct_bin:
                dl = await asyncio.to_thread(_download_binary, url)
                await asyncio.sleep(POLITE_DELAY_S)
                if dl is None:
                    continue
                payload, ext, lm_date = dl
                doc_date = hint_date or lm_date
                doc_type = infer_doc_type(url, link_title, base_doc_type)
                effective = doc_date is not None and not _looks_expired(link_title, "")
                _save_doc(
                    title=link_title,
                    doc_type=doc_type,
                    source_url=url,
                    issued_date=doc_date,
                    effective=effective,
                    payload=payload,
                    ext=ext,
                )
                continue

            res = None
            for attempt in range(2):
                try:
                    res = await crawler.arun(url=url, config=run_cfg)
                except Exception:
                    res = None
                if res and getattr(res, "success", False):
                    break
                if attempt == 0:
                    await asyncio.sleep(3.0)
            await asyncio.sleep(POLITE_DELAY_S)
            if not res or not getattr(res, "success", False):
                continue

            raw_html = getattr(res, "html", "") or ""
            title, body_html = extract_main_body(url, raw_html, fallback_title=link_title)
            if is_student_list_noise(url, title):
                continue

            doc_type = infer_doc_type(url, title, base_doc_type)
            visible_text = _strip_scripts_and_tags(body_html)
            issued_date = (
                extract_meta_date(raw_html)
                or hint_date
                or extract_issued_date(body_html, url)
            )
            effective = issued_date is not None and not _looks_expired(title, visible_text)

            # Collect PDF/DOCX links inside the clean article body (CTUT or public Google Drive).
            attachments: list[tuple[str, str, bytes, str, date | None]] = []
            for href, anchor in re.findall(
                r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', body_html, flags=re.I | re.S
            ):
                clean_href = href.strip().split("#")[0]
                if not clean_href:
                    continue
                att_url = urljoin(url, clean_href)
                is_ctut_doc = is_allowed_ctut_url(att_url) and urlparse(
                    att_url
                ).path.lower().endswith((".pdf", ".docx"))
                is_drive = drive_download_url(att_url) is not None
                if not (is_ctut_doc or is_drive):
                    continue
                anchor_text = _strip_scripts_and_tags(anchor)
                if is_student_list_noise(att_url, anchor_text):
                    continue
                dl = await asyncio.to_thread(_download_binary, att_url)
                await asyncio.sleep(POLITE_DELAY_S)
                if dl is not None:
                    attachments.append((att_url, anchor_text, dl[0], dl[1], dl[2]))
                    if len(attachments) >= 4:
                        break

            if attachments:
                total_atts = len(attachments)
                for att_url, anchor_text, payload, ext, lm_date in attachments:
                    if len(docs) >= max_docs:
                        break
                    att_title = format_attachment_title(
                        title, anchor_text, total_attachments=total_atts
                    )
                    att_date = issued_date or lm_date
                    att_effective = att_date is not None and not _looks_expired(
                        att_title, visible_text
                    )
                    _save_doc(
                        title=att_title,
                        doc_type=infer_doc_type(att_url, att_title, doc_type),
                        source_url=att_url,
                        issued_date=att_date,
                        effective=att_effective,
                        payload=payload,
                        ext=ext,
                    )
            elif len(visible_text) >= 250:
                payload = _wrap_clean_html(title, url, body_html)
                _save_doc(
                    title=title,
                    doc_type=doc_type,
                    source_url=url,
                    issued_date=issued_date,
                    effective=effective,
                    payload=payload,
                    ext=".html",
                )

    write_manifest_csv(docs, manifest_path)
    return docs


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Crawl public CTUT portals using Crawl4AI.")
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--manifest", type=Path, default=Path("data/manifest.csv"))
    parser.add_argument("--max-docs", type=int, default=95)
    parser.add_argument("--per-hub-limit", type=int, default=12)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    start = time.monotonic()
    docs = asyncio.run(
        crawl_corpus(
            output_dir=args.output_dir,
            manifest_path=args.manifest,
            max_docs=args.max_docs,
            per_hub_limit=args.per_hub_limit,
        )
    )
    elapsed = time.monotonic() - start
    by_type: dict[str, int] = defaultdict(int)
    for doc in docs:
        by_type[doc.doc_type] += 1
    print(f"Crawled {len(docs)} public CTUT documents in {elapsed:.1f}s: {dict(by_type)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
