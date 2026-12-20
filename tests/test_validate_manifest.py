from datetime import date
from pathlib import Path

import pytest

from ctut_rag.ingest.models import Document
from scripts.validate_manifest import REQUIRED_DOC_TYPES, main, validate_manifest


def _touch_raw_file(root: Path, rel_path: str) -> None:
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"%PDF-1.4\n% synthetic test placeholder\n")


def _make_valid_docs(tmp_path: Path, count: int = 40) -> list[Document]:
    docs: list[Document] = []
    for i in range(count):
        doc_type = REQUIRED_DOC_TYPES[i % len(REQUIRED_DOC_TYPES)]
        rel_path = f"data/raw/doc-{i:02d}.pdf"
        _touch_raw_file(tmp_path, rel_path)
        docs.append(
            Document(
                doc_id=f"doc-{i:02d}",
                title=f"Tai lieu gia lap {i}",
                doc_type=doc_type,
                source_url=f"https://example.invalid/doc-{i:02d}",
                issued_date=date(2024, 9, 1),
                effective=True,
                path=rel_path,
            )
        )
    return docs


def _write_csv_from_docs(csv_path: Path, docs: list[Document]) -> Path:
    lines = [
        "doc_id,title,doc_type,source_url,issued_date,effective,path,cohort_from,cohort_to"
    ]
    for doc in docs:
        issued = doc.issued_date.isoformat() if doc.issued_date else ""
        eff = "true" if doc.effective else "false"
        cf = "" if doc.cohort_from is None else str(doc.cohort_from)
        ct = "" if doc.cohort_to is None else str(doc.cohort_to)
        lines.append(
            f"{doc.doc_id},{doc.title},{doc.doc_type},{doc.source_url},"
            f"{issued},{eff},{doc.path},{cf},{ct}"
        )
    csv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return csv_path


def test_flags_missing_file(tmp_path: Path) -> None:
    docs = _make_valid_docs(tmp_path, count=40)
    missing_path = tmp_path / docs[0].path
    missing_path.unlink()

    errors = validate_manifest(docs, base_dir=tmp_path)

    assert len(errors) == 1
    assert "doc-00" in errors[0]
    assert "data/raw/doc-00.pdf" in errors[0]


def test_flags_too_few_docs(tmp_path: Path) -> None:
    docs = _make_valid_docs(tmp_path, count=3)

    errors = validate_manifest(docs, min_docs=40, base_dir=tmp_path)

    assert any("3" in err and "40" in err for err in errors)


def test_flags_missing_required_doc_type(tmp_path: Path) -> None:
    docs = _make_valid_docs(tmp_path, count=40)
    # Remove all ctdt docs and expire all hoc_phi docs.
    filtered = [doc for doc in docs if doc.doc_type != "ctdt"]
    for doc in filtered:
        if doc.doc_type == "hoc_phi":
            doc.effective = False

    errors = validate_manifest(filtered, min_docs=len(filtered), base_dir=tmp_path)

    joined = "\n".join(errors)
    assert "ctdt" in joined
    assert "hoc_phi" in joined


def test_effective_requires_issued_date(tmp_path: Path) -> None:
    docs = _make_valid_docs(tmp_path, count=40)
    docs[0].issued_date = None
    docs[0].effective = True
    docs[1].issued_date = None
    docs[1].effective = False

    errors = validate_manifest(docs, base_dir=tmp_path)

    assert len(errors) == 1
    assert "doc-00" in errors[0]
    assert "issued_date" in errors[0]


def test_flags_inverted_cohort_range(tmp_path: Path) -> None:
    docs = _make_valid_docs(tmp_path, count=40)
    docs[0].cohort_from = 2025
    docs[0].cohort_to = 2022
    docs[1].cohort_from = 2022
    docs[1].cohort_to = 2022

    errors = validate_manifest(docs, base_dir=tmp_path)

    assert len(errors) == 1
    assert "doc-00" in errors[0]
    assert "cohort" in errors[0].lower()


def test_flags_invalid_source_url_scheme(tmp_path: Path) -> None:
    docs = _make_valid_docs(tmp_path, count=40)
    docs[0].source_url = "ftp://example.invalid/a"
    docs[1].source_url = "not-a-url"

    errors = validate_manifest(docs, base_dir=tmp_path)

    assert len(errors) == 2
    assert any("doc-00" in err for err in errors)
    assert any("doc-01" in err for err in errors)


def test_flags_duplicate_doc_id(tmp_path: Path) -> None:
    docs = _make_valid_docs(tmp_path, count=40)
    docs[1].doc_id = docs[0].doc_id

    errors = validate_manifest(docs, base_dir=tmp_path)

    assert any("doc-00" in err and "duplicate" in err.lower() for err in errors)


def test_clean_manifest_returns_empty(tmp_path: Path) -> None:
    docs = _make_valid_docs(tmp_path, count=40)

    assert validate_manifest(docs, base_dir=tmp_path) == []


def test_cli_exits_1_on_manifest_or_validation_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bad_csv = tmp_path / "missing.csv"
    rc_missing = main(["--manifest", str(bad_csv), "--root", str(tmp_path)])
    captured_missing = capsys.readouterr()

    assert rc_missing == 1
    assert captured_missing.err.strip() != ""

    docs = _make_valid_docs(tmp_path, count=4)
    (tmp_path / docs[0].path).unlink()
    invalid_csv = _write_csv_from_docs(tmp_path / "manifest.csv", docs)

    rc_invalid = main(["--manifest", str(invalid_csv), "--min-docs", "4", "--root", str(tmp_path)])
    captured_invalid = capsys.readouterr()

    assert rc_invalid == 1
    assert "doc-00" in captured_invalid.err


def test_cli_exits_0_on_valid_manifest_and_warns_if_no_hoc_bong(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    docs = _make_valid_docs(tmp_path, count=4)
    csv_without_hb = _write_csv_from_docs(tmp_path / "manifest.csv", docs)

    rc = main(["--manifest", str(csv_without_hb), "--min-docs", "4", "--root", str(tmp_path)])
    captured = capsys.readouterr()

    assert rc == 0
    assert "Manifest OK" in captured.out
    assert "[WARN]" in captured.err
    assert "hoc_bong" in captured.err

    hb_rel = "data/raw/doc-hb.pdf"
    _touch_raw_file(tmp_path, hb_rel)
    docs.append(
        Document(
            doc_id="doc-hb",
            title="Hoc bong gia lap",
            doc_type="hoc_bong",
            source_url="https://example.invalid/hb",
            issued_date=date(2024, 9, 1),
            effective=True,
            path=hb_rel,
        )
    )
    csv_with_hb = _write_csv_from_docs(tmp_path / "manifest_hb.csv", docs)

    rc_hb = main(["--manifest", str(csv_with_hb), "--min-docs", "4", "--root", str(tmp_path)])
    captured_hb = capsys.readouterr()

    assert rc_hb == 0
    assert "Manifest OK" in captured_hb.out
    assert "hoc_bong" not in captured_hb.err


def test_flags_absolute_and_traversal_paths(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "secret.pdf"
    outside.write_bytes(b"%PDF-1.4\noutside\n")

    docs = _make_valid_docs(workspace, count=4)
    docs[0].path = str(outside.resolve())
    docs[1].path = "../secret.pdf"

    errors = validate_manifest(docs, min_docs=4, base_dir=workspace)

    assert len(errors) == 2
    assert any("doc-00" in err and "relative" in err.lower() for err in errors)
    assert any("doc-01" in err and "escapes" in err.lower() for err in errors)


def test_flags_empty_zero_byte_file(tmp_path: Path) -> None:
    docs = _make_valid_docs(tmp_path, count=4)
    (tmp_path / docs[0].path).write_bytes(b"")

    errors = validate_manifest(docs, min_docs=4, base_dir=tmp_path)

    assert len(errors) == 1
    assert "doc-00" in errors[0]
    assert "empty" in errors[0].lower()


def test_flags_malformed_urls_with_whitespace_or_missing_host(tmp_path: Path) -> None:
    docs = _make_valid_docs(tmp_path, count=4)
    docs[0].source_url = "https://   "
    docs[1].source_url = "http://:80"
    docs[2].source_url = "https://ctuet.edu.vn/a b"

    errors = validate_manifest(docs, min_docs=4, base_dir=tmp_path)

    assert len(errors) == 3
    assert any("doc-00" in err for err in errors)
    assert any("doc-01" in err for err in errors)
    assert any("doc-02" in err for err in errors)


def test_flags_duplicate_document_path(tmp_path: Path) -> None:
    docs = _make_valid_docs(tmp_path, count=4)
    docs[1].path = docs[0].path

    errors = validate_manifest(docs, min_docs=4, base_dir=tmp_path)

    assert len(errors) == 1
    assert "doc-01" in errors[0]
    assert "duplicate document path" in errors[0].lower()


def test_cli_rejects_non_positive_min_docs() -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--min-docs", "0"])

    assert exc_info.value.code != 0


def test_validate_manifest_superseded_by_rules(tmp_path: Path) -> None:
    # Whitespace-only and untrimmed superseded_by
    docs = _make_valid_docs(tmp_path, count=6)
    docs[0].superseded_by = "   "
    docs[1].superseded_by = " doc-02 "
    errors = validate_manifest(docs, min_docs=6, base_dir=tmp_path)
    assert any("doc-00" in err and "superseded_by" in err for err in errors)
    assert any("doc-01" in err and "superseded_by" in err for err in errors)

    # Self-reference, missing target, 2-node cycle, effective -> ineffective, invalid doc_tier
    bad_docs = _make_valid_docs(tmp_path, count=6)
    bad_docs[0].superseded_by = "doc-00"
    bad_docs[1].superseded_by = "does-not-exist"
    bad_docs[2].superseded_by = "doc-03"
    bad_docs[3].superseded_by = "doc-02"
    bad_docs[4].effective = True
    bad_docs[4].superseded_by = "doc-05"
    bad_docs[5].effective = False
    bad_docs[5].doc_tier = "blog"  # type: ignore[assignment]

    bad_errors = validate_manifest(bad_docs, min_docs=6, base_dir=tmp_path)
    assert any("doc-00" in err and "itself" in err.lower() for err in bad_errors)
    assert any("doc-01" in err and "does-not-exist" in err for err in bad_errors)
    assert any("cycle" in err.lower() or "circular" in err.lower() for err in bad_errors)
    assert any("doc-04" in err and "doc-05" in err for err in bad_errors)
    assert any("doc-05" in err and "doc_tier" in err for err in bad_errors)

    # Shared-sink DAG is valid (no false-positive cycle)
    dag_docs = _make_valid_docs(tmp_path, count=4)
    dag_docs[0].doc_id = "qd-731"
    dag_docs[1].doc_id = "qd-46"
    dag_docs[2].doc_id = "qd-425"
    dag_docs[0].superseded_by = "qd-425"
    dag_docs[1].superseded_by = "qd-425"
    assert validate_manifest(dag_docs, min_docs=4, base_dir=tmp_path) == []

    # Duplicate doc_id must not overwrite docs_by_id with a later ineffective record
    dup_docs = _make_valid_docs(tmp_path, count=4)
    dup_docs[0].effective = True
    dup_docs[1].doc_id = "doc-00"
    dup_docs[1].effective = False
    dup_docs[2].effective = True
    dup_docs[2].superseded_by = "doc-00"
    dup_errors = validate_manifest(dup_docs, min_docs=4, base_dir=tmp_path)
    assert any("duplicate" in err.lower() for err in dup_errors)
    assert not any("doc-02" in err and "ineffective" in err.lower() for err in dup_errors)
