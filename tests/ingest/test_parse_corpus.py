import json
import sys
from pathlib import Path

import pytest

from ctut_rag.ingest.models import ParsedPage
from ctut_rag.ingest.ocr import NeedsOcrError

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import parse_corpus  # noqa: E402


def _write_manifest(path: Path, rows: list[dict[str, str]]) -> None:
    header = "doc_id,title,doc_type,source_url,issued_date,effective,path,cohort_from,cohort_to"
    lines = [header]
    for r in rows:
        lines.append(
            ",".join(
                [
                    r["doc_id"],
                    r["title"],
                    r["doc_type"],
                    r["source_url"],
                    r["issued_date"],
                    r["effective"],
                    r["path"],
                    r.get("cohort_from", ""),
                    r.get("cohort_to", ""),
                ]
            )
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_parse_corpus_no_ocr_only_effective_and_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "workspace"
    html_file = root / "data/raw/a.html"
    pdf_file = root / "data/raw/b.pdf"
    expired_file = root / "data/raw/old.html"
    for f, content in [
        (html_file, "<html><body><p>Quy định hiện hành.</p></body></html>"),
        (pdf_file, "dummy"),
        (expired_file, "<html><body><p>Văn bản hết hiệu lực.</p></body></html>"),
    ]:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content, encoding="utf-8")

    manifest = tmp_path / "manifest.csv"
    _write_manifest(
        manifest,
        [
            {
                "doc_id": "doc-html",
                "title": "HTML",
                "doc_type": "quy_che_dao_tao",
                "source_url": "https://ctuet.edu.vn/a",
                "issued_date": "2025-04-03",
                "effective": "true",
                "path": "data/raw/a.html",
            },
            {
                "doc_id": "doc-scan",
                "title": "Scan PDF",
                "doc_type": "hoc_phi",
                "source_url": "https://ctuet.edu.vn/b.pdf",
                "issued_date": "2025-04-03",
                "effective": "true",
                "path": "data/raw/b.pdf",
            },
            {
                "doc_id": "doc-old",
                "title": "Expired",
                "doc_type": "hoc_phi",
                "source_url": "https://ctuet.edu.vn/old",
                "issued_date": "2020-01-01",
                "effective": "false",
                "path": "data/raw/old.html",
            },
        ],
    )

    def _fake_parse(doc, ocr_engine=None, base_dir=None, **_kwargs):
        assert base_dir == root
        assert ocr_engine is None
        if doc.doc_id == "doc-scan":
            raise NeedsOcrError("needs ocr", scanned_pages=3)
        return [ParsedPage(page=None, text="Quy định hiện hành.", ocr_used=False)]

    monkeypatch.setattr(parse_corpus, "parse_document", _fake_parse)
    out_dir = tmp_path / "processed"
    rc = parse_corpus.main(
        [
            "--manifest",
            str(manifest),
            "--root",
            str(root),
            "--output-dir",
            str(out_dir),
            "--no-ocr",
            "--only-effective",
        ]
    )

    assert rc == 0
    captured = capsys.readouterr().out
    assert "3 pages pending" in captured
    assert "total=2" in captured
    assert (out_dir / "doc-html.jsonl").is_file()
    assert not (out_dir / "doc-old.jsonl").exists()


def test_parse_corpus_resume_skips_valid_and_reparses_corrupt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "ws"
    f1 = root / "a.html"
    f2 = root / "b.html"
    root.mkdir(parents=True)
    f1.write_text("<html><body><p>Ok</p></body></html>", encoding="utf-8")
    f2.write_text("<html><body><p>Reparsed</p></body></html>", encoding="utf-8")

    manifest = tmp_path / "manifest.csv"
    _write_manifest(
        manifest,
        [
            {
                "doc_id": "valid-doc",
                "title": "Valid",
                "doc_type": "quy_che_dao_tao",
                "source_url": "https://ctuet.edu.vn/1",
                "issued_date": "2025-04-03",
                "effective": "true",
                "path": "a.html",
            },
            {
                "doc_id": "corrupt-doc",
                "title": "Corrupt",
                "doc_type": "hoc_phi",
                "source_url": "https://ctuet.edu.vn/2",
                "issued_date": "2025-04-03",
                "effective": "true",
                "path": "b.html",
            },
        ],
    )

    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True)
    (out_dir / "valid-doc.jsonl").write_text(
        json.dumps({"doc_id": "valid-doc", "page": None, "text": "Cached", "ocr_used": False})
        + "\n",
        encoding="utf-8",
    )
    (out_dir / "corrupt-doc.jsonl").write_text("[1, 2]\n", encoding="utf-8")

    called: list[str] = []

    def _fake_parse(doc, **_kwargs):
        called.append(doc.doc_id)
        return [ParsedPage(page=None, text="Reparsed clean text", ocr_used=False)]

    monkeypatch.setattr(parse_corpus, "parse_document", _fake_parse)
    # Neither doc is PDF, so TesseractOcrEngine is not constructed even without --no-ocr.
    rc = parse_corpus.main(
        ["--manifest", str(manifest), "--root", str(root), "--output-dir", str(out_dir)]
    )

    assert rc == 0
    assert called == ["corrupt-doc"]
    repaired = json.loads((out_dir / "corrupt-doc.jsonl").read_text(encoding="utf-8").strip())
    assert repaired["text"] == "Reparsed clean text"


def test_parse_corpus_atomic_write_cleans_tmp_and_reports_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_path = tmp_path / "out/test.jsonl"

    class _BadPage:
        page = 1
        text = "\ud83e"
        ocr_used = False

    with pytest.raises(UnicodeEncodeError):
        parse_corpus._write_jsonl(out_path, "test", [_BadPage()])  # type: ignore[list-item]
    assert not list((tmp_path / "out").glob("*.tmp"))

    manifest = tmp_path / "manifest.csv"
    _write_manifest(
        manifest,
        [
            {
                "doc_id": "missing-doc",
                "title": "Missing",
                "doc_type": "hoc_phi",
                "source_url": "https://ctuet.edu.vn/missing",
                "issued_date": "2025-04-03",
                "effective": "true",
                "path": "does_not_exist.html",
            }
        ],
    )
    rc = parse_corpus.main(
        [
            "--manifest",
            str(manifest),
            "--root",
            str(tmp_path),
            "--output-dir",
            str(tmp_path / "out"),
            "--no-ocr",
        ]
    )
    assert rc == 1
