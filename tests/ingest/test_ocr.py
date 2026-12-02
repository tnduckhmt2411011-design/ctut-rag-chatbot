import threading
from datetime import date
from pathlib import Path

import pymupdf
import pytest

from ctut_rag.ingest import ocr as ocr_mod
from ctut_rag.ingest.models import Document, ParsedPage
from ctut_rag.ingest.ocr import NeedsOcrError, TesseractOcrEngine, ocr_pdf, resolve_tessdata_dir
from ctut_rag.ingest.parsers import parse_document, parse_pdf

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


class _FakeOcrEngine:
    def __init__(self, responses: list[str]) -> None:
        self._responses = responses
        self.calls: list[bytes] = []

    def recognize(self, image_bytes: bytes) -> str:
        idx = len(self.calls)
        self.calls.append(image_bytes)
        return self._responses[idx]


def test_scanned_pdf_without_engine_raises_needs_ocr() -> None:
    doc = Document(
        doc_id="scan-01",
        title="Thông báo scan",
        doc_type="hoc_phi",
        source_url="https://ctuet.edu.vn/scan.pdf",
        issued_date=date(2026, 11, 23),
        effective=True,
        path=str(FIXTURES_DIR / "sample_scan.pdf"),
    )

    with pytest.raises(NeedsOcrError):
        parse_document(doc, ocr_engine=None)


def test_scanned_pdf_uses_ocr_engine_and_keeps_page_numbers() -> None:
    doc = Document(
        doc_id="scan-01",
        title="Thông báo scan",
        doc_type="hoc_phi",
        source_url="https://ctuet.edu.vn/scan.pdf",
        issued_date=date(2026, 11, 23),
        effective=True,
        path=str(FIXTURES_DIR / "sample_scan.pdf"),
    )
    fake_engine = _FakeOcrEngine(
        [
            "Thông báo miễn giảm học phí học kỳ 2 năm học 2026-2027",
            "Sinh viên nộp hồ sơ tại Phòng CTCT-QLSV-KN trước 04/12/2026",
        ]
    )

    pages = parse_document(doc, ocr_engine=fake_engine)

    assert len(fake_engine.calls) == 2
    assert all(call.startswith(b"\x89PNG\r\n\x1a\n") for call in fake_engine.calls)
    assert pages == [
        ParsedPage(page=1, text="Thông báo miễn giảm học phí học kỳ 2 năm học 2026-2027"),
        ParsedPage(page=2, text="Sinh viên nộp hồ sơ tại Phòng CTCT-QLSV-KN trước 04/12/2026"),
    ]


def test_ocr_output_goes_through_normalize() -> None:
    nfd_text = "Đie\u0302\u0300u 1. Quy-\nđi\u0323nh chung"
    header = "TRƯỜNG ĐẠI HỌC CTUT"
    fake_engine = _FakeOcrEngine(
        [
            f"{header}\n{nfd_text}\n1",
            f"{header}\nĐie\u0302\u0300u 2. Nội dung thứ hai.\n2",
        ]
    )

    pages = ocr_pdf(FIXTURES_DIR / "sample_scan.pdf", engine=fake_engine)

    assert len(pages) == 2
    assert pages[0].page == 1
    assert "Điều 1. Quyđịnh chung" in pages[0].text
    assert "\n1" not in pages[0].text
    assert "Điều 2. Nội dung thứ hai." in pages[1].text


def test_tesseract_engine_resolves_tessdata_and_calls_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tess_dir = tmp_path / "tess"
    tess_dir.mkdir()
    (tess_dir / "vie.traineddata").write_bytes(b"fake-traineddata")
    monkeypatch.setenv("CTUT_TESSDATA_DIR", str(tess_dir))

    assert resolve_tessdata_dir(lang="vie") == tess_dir

    class _FakeImg:
        def __init__(self, payload: bytes) -> None:
            self.payload = payload
            self.closed = False

        def close(self) -> None:
            self.closed = True

    class _FakeTessApi:
        def __init__(self) -> None:
            self.images: list[bytes] = []
            self.ended = False

        def SetImage(self, image: _FakeImg) -> None:  # noqa: N802
            self.images.append(image.payload)

        def GetUTF8Text(self) -> str:  # noqa: N802
            return "Thông báo miễn giảm học phí"

        def End(self) -> None:  # noqa: N802
            self.ended = True

    fake_api = _FakeTessApi()
    decoded_imgs: list[_FakeImg] = []
    monkeypatch.setattr(TesseractOcrEngine, "_create_api", lambda self: fake_api)

    def _fake_decode(image_bytes: bytes) -> _FakeImg:
        img = _FakeImg(image_bytes)
        decoded_imgs.append(img)
        return img

    monkeypatch.setattr(TesseractOcrEngine, "_decode_image", staticmethod(_fake_decode))

    with TesseractOcrEngine(lang="vie") as engine:
        text = engine.recognize(b"png-payload")
        assert engine.tessdata_dir == tess_dir

    assert text == "Thông báo miễn giảm học phí"
    assert fake_api.images == [b"png-payload"]
    assert decoded_imgs[0].closed is True
    assert fake_api.ended is True


def test_ocr_pdf_parallel_preserves_page_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ocr_mod,
        "render_pdf_page_png",
        lambda page, dpi=200: f"page-{page.number + 1}".encode("ascii"),
    )

    page2_done = threading.Event()
    page1_waited_cleanly = False

    class _ConcurrentFakeEngine:
        def recognize(self, image_bytes: bytes) -> str:
            nonlocal page1_waited_cleanly
            if image_bytes == b"page-1":
                page1_waited_cleanly = page2_done.wait(timeout=2.0)
                return "Điều 1. Nội dung trang đầu."
            if image_bytes == b"page-2":
                page2_done.set()
                return "Điều 2. Nội dung trang hai."
            raise AssertionError(f"Unexpected payload: {image_bytes!r}")

    pages = ocr_pdf(
        FIXTURES_DIR / "sample_scan.pdf",
        engine=_ConcurrentFakeEngine(),
        max_workers=2,
    )

    assert page1_waited_cleanly is True
    assert pages == [
        ParsedPage(page=1, text="Điều 1. Nội dung trang đầu."),
        ParsedPage(page=2, text="Điều 2. Nội dung trang hai."),
    ]


def test_parse_pdf_reocrs_garbled_embedded_ocr_layer(tmp_path: Path) -> None:
    pdf_path = tmp_path / "garbled_embedded.pdf"
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20), False)
    pix.clear_with(255)
    png_bytes = pix.tobytes("png")

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(pymupdf.Rect(10, 10, 200, 200), stream=png_bytes)
    page.insert_text(
        (50, 50),
        (
            "UBND THANH PHO CAN TI-Id TRUONG B~I HQC KYTHU~T CONG NGHE\n"
            "Quyet dinh ban hanh Quy che dao t~o trinh do dai hoc ve vi¢c thanh lap l~G QD"
        ),
    )
    doc.save(pdf_path)
    doc.close()

    with pytest.raises(NeedsOcrError):
        parse_pdf(pdf_path, ocr_engine=None)

    fake_engine = _FakeOcrEngine(["QUYẾT ĐỊNH Ban hành Quy chế đào tạo trình độ đại học"])
    pages = parse_pdf(pdf_path, ocr_engine=fake_engine)

    assert len(fake_engine.calls) == 1
    assert pages == [
        ParsedPage(page=1, text="QUYẾT ĐỊNH Ban hành Quy chế đào tạo trình độ đại học")
    ]
