import io
import os
import threading
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any, Protocol

import pymupdf

from ctut_rag.ingest.models import ParsedPage
from ctut_rag.ingest.normalize import normalize_text, strip_headers_footers


class NeedsOcrError(Exception):
    """Raised when a scanned PDF has insufficient text layer and no OCR engine was supplied."""

    def __init__(self, message: str, scanned_pages: int | None = None) -> None:
        super().__init__(message)
        self.scanned_pages = scanned_pages


class OcrEngine(Protocol):
    """Minimal OCR adapter interface converting raw PNG bytes into extracted text."""

    def recognize(self, image_bytes: bytes) -> str: ...


def resolve_tessdata_dir(tessdata_dir: Path | str | None = None, lang: str = "vie") -> Path:
    """Locate a tessdata directory containing all `.traineddata` files required for `lang`."""
    codes = [part.lstrip("~").strip() for part in lang.split("+") if part.lstrip("~").strip()]
    if not codes:
        raise ValueError(f"Invalid Tesseract lang specification: {lang!r}")

    if tessdata_dir is not None:
        candidates = [Path(tessdata_dir)]
    else:
        local_data = (
            Path(os.environ["LOCALAPPDATA"])
            if os.environ.get("LOCALAPPDATA")
            else Path.home() / ".local" / "share"
        )
        tess_prefix = os.environ.get("TESSDATA_PREFIX")
        raw_candidates = [
            os.environ.get("CTUT_TESSDATA_DIR"),
            tess_prefix,
            str(Path(tess_prefix) / "tessdata") if tess_prefix else None,
            str(local_data / "ctut-rag" / "tessdata"),
            r"C:\Program Files\Tesseract-OCR\tessdata",
            "/usr/share/tesseract-ocr/5/tessdata",
            "/usr/share/tesseract-ocr/4.00/tessdata",
            "/usr/share/tessdata",
        ]
        seen: set[Path] = set()
        candidates = []
        for entry in raw_candidates:
            if not entry:
                continue
            cand = Path(entry)
            if cand not in seen:
                seen.add(cand)
                candidates.append(cand)

    required_files = [f"{code}.traineddata" for code in codes]
    for cand in candidates:
        if cand.is_dir() and all((cand / fname).is_file() for fname in required_files):
            return cand

    searched = ", ".join(str(c) for c in candidates)
    raise FileNotFoundError(
        f"Missing Tesseract language data ({', '.join(required_files)}). "
        f"Searched: [{searched}]. Set CTUT_TESSDATA_DIR or place the traineddata file(s) "
        r"in %LOCALAPPDATA%\ctut-rag\tessdata."
    )


class TesseractOcrEngine:
    """Lazy-loaded, thread-safe CPU OCR adapter with a pooled PyTessBaseAPI."""

    def __init__(self, lang: str = "vie", tessdata_dir: Path | str | None = None) -> None:
        self.lang = lang
        self.tessdata_dir = resolve_tessdata_dir(tessdata_dir=tessdata_dir, lang=lang)
        self._cond = threading.Condition()
        self._idle_apis: list[Any] = []
        self._in_use = 0
        self._closed = False
        os.environ.setdefault("OMP_THREAD_LIMIT", "1")

    def __enter__(self) -> "TesseractOcrEngine":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def _create_api(self) -> Any:
        os.environ.setdefault("OMP_THREAD_LIMIT", "1")
        try:
            import tesserocr
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "tesserocr is not installed. Run `uv sync --group ocr` to enable OCR."
            ) from exc

        tess_path = str(self.tessdata_dir).replace("\\", "/").rstrip("/") + "/"
        return tesserocr.PyTessBaseAPI(
            path=tess_path,
            lang=self.lang,
            oem=tesserocr.OEM.LSTM_ONLY,
            psm=tesserocr.PSM.AUTO,
        )

    @staticmethod
    def _decode_image(image_bytes: bytes) -> Any:
        try:
            from PIL import Image
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "pillow is not installed. Run `uv sync --group ocr` to enable OCR."
            ) from exc

        with Image.open(io.BytesIO(image_bytes)) as img:
            return img.convert("RGB")

    @staticmethod
    def _end_api(api: Any) -> None:
        end_fn = getattr(api, "End", None) or getattr(api, "close", None)
        if end_fn is not None:
            end_fn()

    def _acquire_api(self) -> Any:
        with self._cond:
            if self._closed:
                raise RuntimeError("TesseractOcrEngine is closed")
            if self._idle_apis:
                api = self._idle_apis.pop()
                self._in_use += 1
                return api
            self._in_use += 1

        try:
            return self._create_api()
        except BaseException:
            with self._cond:
                self._in_use -= 1
                self._cond.notify_all()
            raise

    def _release_api(self, api: Any) -> None:
        should_end = False
        with self._cond:
            self._in_use -= 1
            if self._closed:
                should_end = True
            else:
                self._idle_apis.append(api)
            self._cond.notify_all()
        if should_end:
            self._end_api(api)

    def recognize(self, image_bytes: bytes) -> str:
        """Run CPU OCR on encoded image bytes using a pooled PyTessBaseAPI instance."""
        image = self._decode_image(image_bytes)
        try:
            api = self._acquire_api()
            try:
                api.SetImage(image)
                return api.GetUTF8Text() or ""
            finally:
                self._release_api(api)
        finally:
            close_img = getattr(image, "close", None)
            if close_img is not None:
                close_img()

    def close(self) -> None:
        """Wait for active OCR calls to finish and release all pooled PyTessBaseAPI handles."""
        with self._cond:
            if self._closed:
                return
            self._closed = True
            apis = list(self._idle_apis)
            self._idle_apis.clear()
            while self._in_use > 0:
                self._cond.wait()

        first_err: Exception | None = None
        for api in apis:
            try:
                self._end_api(api)
            except Exception as exc:
                if first_err is None:
                    first_err = exc
        if first_err is not None:
            raise first_err


def render_pdf_page_png(page: pymupdf.Page, dpi: int = 200) -> bytes:
    """Render a PyMuPDF page into PNG bytes at the specified DPI."""
    return page.get_pixmap(dpi=dpi).tobytes("png")


def recognize_pdf_pages(
    pdf: pymupdf.Document,
    page_numbers: list[int],
    engine: OcrEngine,
    dpi: int = 200,
    max_workers: int = 1,
) -> dict[int, str]:
    """Render selected 1-based PDF pages on the caller thread and OCR them in parallel."""
    if max_workers < 1:
        raise ValueError(f"max_workers must be >= 1, got {max_workers}")
    if not page_numbers:
        return {}

    page_count = len(pdf)
    for page_num in page_numbers:
        if page_num < 1 or page_num > page_count:
            raise ValueError(
                f"Page number {page_num} out of bounds for PDF with {page_count} page(s)"
            )

    worker_count = min(max_workers, len(page_numbers))
    if worker_count == 1:
        return {
            page_num: normalize_text(
                engine.recognize(render_pdf_page_png(pdf[page_num - 1], dpi=dpi))
            )
            for page_num in page_numbers
        }

    results: dict[int, str] = {}
    max_in_flight = worker_count * 2
    in_flight: dict[Future[str], int] = {}
    page_iter = iter(page_numbers)

    # Render with PyMuPDF sequentially on the caller thread, then bound in-flight OCR futures.
    executor = ThreadPoolExecutor(max_workers=worker_count)
    completed = False
    try:
        for _ in range(max_in_flight):
            page_num = next(page_iter, None)
            if page_num is None:
                break
            png_bytes = render_pdf_page_png(pdf[page_num - 1], dpi=dpi)
            in_flight[executor.submit(engine.recognize, png_bytes)] = page_num

        while in_flight:
            done, _ = wait(in_flight.keys(), return_when=FIRST_COMPLETED)
            for future in done:
                page_num = in_flight.pop(future)
                results[page_num] = normalize_text(future.result())
                next_page = next(page_iter, None)
                if next_page is not None:
                    png_bytes = render_pdf_page_png(pdf[next_page - 1], dpi=dpi)
                    in_flight[executor.submit(engine.recognize, png_bytes)] = next_page
        completed = True
    finally:
        if not completed:
            for future in in_flight:
                future.cancel()
            executor.shutdown(wait=True, cancel_futures=True)
        else:
            executor.shutdown(wait=True)
    return results


def ocr_pdf(
    path: Path,
    engine: OcrEngine,
    dpi: int = 200,
    max_workers: int = 1,
) -> list[ParsedPage]:
    """Render every page of a scanned PDF and recognize text through OcrEngine."""
    with pymupdf.open(path) as pdf:
        page_numbers = list(range(1, len(pdf) + 1))
        texts = recognize_pdf_pages(
            pdf, page_numbers, engine=engine, dpi=dpi, max_workers=max_workers
        )
    pages = [
        ParsedPage(page=page_num, text=texts[page_num], ocr_used=True)
        for page_num in page_numbers
    ]
    return strip_headers_footers(pages)
