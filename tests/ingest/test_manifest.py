from datetime import date
from pathlib import Path

import pytest

from ctut_rag.ingest.manifest import ManifestError, load_manifest
from ctut_rag.ingest.models import Chunk, Document


def _write_csv(path: Path, content: str, encoding: str = "utf-8") -> Path:
    path.write_text(content, encoding=encoding)
    return path


def test_load_manifest_ok(tmp_path: Path) -> None:
    manifest_path = _write_csv(
        tmp_path / "manifest.csv",
        (
            "doc_id,title,doc_type,source_url,issued_date,effective,path\n"
            "doc-01,Tai lieu mau 1,quy_che_dao_tao,https://example.invalid/1,2024-09-01,true,data/raw/1.pdf\n"
            "doc-02,Tai lieu mau 2,hoc_phi,https://example.invalid/2,,false,data/raw/2.pdf\n"
        ),
    )

    docs = load_manifest(manifest_path)

    assert len(docs) == 2
    assert isinstance(docs[0], Document)
    assert docs[0].doc_id == "doc-01"
    assert docs[0].issued_date == date(2024, 9, 1)
    assert docs[0].effective is True
    assert docs[0].cohort_from is None
    assert docs[0].cohort_to is None

    assert docs[1].doc_id == "doc-02"
    assert docs[1].issued_date is None
    assert docs[1].effective is False


def test_missing_column_raises(tmp_path: Path) -> None:
    manifest_path = _write_csv(
        tmp_path / "manifest.csv",
        (
            "doc_id,title,doc_type,issued_date,effective,path\n"
            "doc-01,Tai lieu mau 1,quy_che_dao_tao,2024-09-01,true,data/raw/1.pdf\n"
        ),
    )

    with pytest.raises(ManifestError, match="source_url"):
        load_manifest(manifest_path)


def test_duplicate_doc_id_raises(tmp_path: Path) -> None:
    manifest_path = _write_csv(
        tmp_path / "manifest.csv",
        (
            "doc_id,title,doc_type,source_url,issued_date,effective,path\n"
            "qd-01,Tai lieu A,quy_che_dao_tao,https://example.invalid/a,2024-01-01,true,a.pdf\n"
            "qd-01,Tai lieu B,hoc_phi,https://example.invalid/b,2024-02-01,true,b.pdf\n"
        ),
    )

    with pytest.raises(ManifestError, match="qd-01"):
        load_manifest(manifest_path)


def test_cohort_columns_optional_and_parsed_as_int(tmp_path: Path) -> None:
    manifest_path = _write_csv(
        tmp_path / "manifest.csv",
        (
            "doc_id,title,doc_type,source_url,issued_date,effective,path,cohort_from,cohort_to\n"
            "doc-01,Tai lieu 1,ctdt,https://example.invalid/1,2022-08-01,true,1.pdf,2022,2025\n"
            "doc-02,Tai lieu 2,ctdt,https://example.invalid/2,2023-08-01,true,2.pdf,,\n"
        ),
    )

    docs = load_manifest(manifest_path)

    assert (docs[0].cohort_from, docs[0].cohort_to) == (2022, 2025)
    assert (docs[1].cohort_from, docs[1].cohort_to) == (None, None)


def test_invalid_effective_value_raises(tmp_path: Path) -> None:
    manifest_path = _write_csv(
        tmp_path / "manifest.csv",
        (
            "doc_id,title,doc_type,source_url,issued_date,effective,path\n"
            "doc-01,Tai lieu 1,ctdt,https://example.invalid/1,2024-01-01,maybe,1.pdf\n"
        ),
    )

    with pytest.raises(ManifestError, match="effective"):
        load_manifest(manifest_path)


def test_invalid_issued_date_raises(tmp_path: Path) -> None:
    manifest_path = _write_csv(
        tmp_path / "manifest.csv",
        (
            "doc_id,title,doc_type,source_url,issued_date,effective,path\n"
            "doc-01,Tai lieu 1,ctdt,https://example.invalid/1,31-12-2024,true,1.pdf\n"
        ),
    )

    with pytest.raises(ManifestError, match="issued_date"):
        load_manifest(manifest_path)


def test_utf8_bom_manifest_loads(tmp_path: Path) -> None:
    manifest_path = _write_csv(
        tmp_path / "manifest.csv",
        (
            "doc_id,title,doc_type,source_url,issued_date,effective,path\n"
            "doc-01,Tai lieu BOM,ctdt,https://example.invalid/1,2024-05-01,true,1.pdf\n"
        ),
        encoding="utf-8-sig",
    )

    docs = load_manifest(manifest_path)

    assert len(docs) == 1
    assert docs[0].doc_id == "doc-01"


def test_chunk_dataclass_fields() -> None:
    chunk = Chunk(
        id="doc-01:0",
        doc_id="doc-01",
        text="Noi dung gia lap de kiem thu cau truc chunk.",
        title="Tai lieu mau",
        article="Dieu 1",
        page=1,
        effective=True,
        issued_date=date(2024, 9, 1),
        source_url="https://example.invalid/1",
        cohort_from=2022,
        cohort_to=2025,
    )

    assert chunk.id == "doc-01:0"
    assert chunk.doc_id == "doc-01"
    assert chunk.text.startswith("Noi dung")
    assert chunk.title == "Tai lieu mau"
    assert chunk.article == "Dieu 1"
    assert chunk.page == 1
    assert chunk.effective is True
    assert chunk.issued_date == date(2024, 9, 1)
    assert chunk.source_url == "https://example.invalid/1"
    assert chunk.cohort_from == 2022
    assert chunk.cohort_to == 2025


def test_unquoted_comma_overflow_row_raises(tmp_path: Path) -> None:
    manifest_path = _write_csv(
        tmp_path / "manifest.csv",
        (
            "doc_id,title,doc_type,source_url,issued_date,effective,path\n"
            "doc-01,Tieu de, bi tach,ctdt,https://example.invalid/1,2024-01-01,true,1.pdf\n"
        ),
    )

    with pytest.raises(ManifestError, match="more fields"):
        load_manifest(manifest_path)


def test_headers_with_whitespace_stripped_and_duplicates_rejected(tmp_path: Path) -> None:
    padded_path = _write_csv(
        tmp_path / "padded.csv",
        (
            " doc_id , title , doc_type , source_url , issued_date , "
            "effective , path , cohort_from \n"
            "doc-01,Tai lieu,ctdt,https://example.invalid/1,2023-08-01,true,1.pdf,2023\n"
        ),
    )
    docs = load_manifest(padded_path)
    assert len(docs) == 1
    assert docs[0].cohort_from == 2023

    dup_header_path = _write_csv(
        tmp_path / "dup.csv",
        (
            "doc_id,doc_id,title,doc_type,source_url,issued_date,effective,path\n"
            "doc-01,doc-02,Tai lieu,ctdt,https://example.invalid/1,2023-08-01,true,1.pdf\n"
        ),
    )
    with pytest.raises(ManifestError, match="Duplicate"):
        load_manifest(dup_header_path)


def test_skips_blank_and_excel_empty_rows_and_reports_exact_line_number(tmp_path: Path) -> None:
    header = "doc_id,title,doc_type,source_url,issued_date,effective,path\n"
    clean_csv = _write_csv(
        tmp_path / "clean.csv",
        (
            header
            + "\n"
            + "   \n"
            + ",,,,,,\n"
            + "doc-01,Tai lieu,ctdt,https://example.invalid/1,2024-01-01,true,1.pdf\n"
        ),
    )
    docs = load_manifest(clean_csv)
    assert len(docs) == 1
    assert docs[0].doc_id == "doc-01"

    bad_csv = _write_csv(
        tmp_path / "bad.csv",
        (
            header
            + "\n"
            + "   \n"
            + ",,,,,,\n"
            + "doc-01,Tai lieu,ctdt,https://example.invalid/1,2024-01-01,true,1.pdf\n"
            + "doc-02,Tai lieu 2,ctdt,https://example.invalid/2,2024-01-01,maybe,2.pdf\n"
        ),
    )
    with pytest.raises(ManifestError, match="Row 6"):
        load_manifest(bad_csv)


def test_windows_backslash_path_normalized_to_posix(tmp_path: Path) -> None:
    manifest_path = _write_csv(
        tmp_path / "manifest.csv",
        (
            "doc_id,title,doc_type,source_url,issued_date,effective,path\n"
            "doc-01,Tai lieu,ctdt,https://example.invalid/1,2024-01-01,true,data\\raw\\qd-01.pdf\n"
        ),
    )

    docs = load_manifest(manifest_path)

    assert docs[0].path == "data/raw/qd-01.pdf"


def test_missing_empty_and_non_utf8_files_raise_manifest_error(tmp_path: Path) -> None:
    with pytest.raises(ManifestError):
        load_manifest(tmp_path / "missing.csv")

    empty_file = _write_csv(tmp_path / "empty.csv", "")
    with pytest.raises(ManifestError):
        load_manifest(empty_file)

    newlines_file = _write_csv(tmp_path / "newlines.csv", "\n\n")
    with pytest.raises(ManifestError):
        load_manifest(newlines_file)

    non_utf8 = tmp_path / "non_utf8.csv"
    non_utf8.write_bytes(
        b"doc_id,title,doc_type,source_url,issued_date,effective,path\n"
        b"1,\x80\xff,ctdt,https://example.invalid,2024-01-01,true,1.pdf\n"
    )
    with pytest.raises(ManifestError):
        load_manifest(non_utf8)


def test_blank_required_cell_and_invalid_cohort_int_raise(tmp_path: Path) -> None:
    blank_title = _write_csv(
        tmp_path / "blank_title.csv",
        (
            "doc_id,title,doc_type,source_url,issued_date,effective,path\n"
            "doc-01,   ,ctdt,https://example.invalid/1,2024-01-01,true,1.pdf\n"
        ),
    )
    with pytest.raises(ManifestError, match="title"):
        load_manifest(blank_title)

    bad_cohort = _write_csv(
        tmp_path / "bad_cohort.csv",
        (
            "doc_id,title,doc_type,source_url,issued_date,effective,path,cohort_from\n"
            "doc-01,Tai lieu,ctdt,https://example.invalid/1,2024-01-01,true,1.pdf,K48\n"
        ),
    )
    with pytest.raises(ManifestError, match="cohort_from"):
        load_manifest(bad_cohort)


def test_infer_doc_tier_and_is_superseded_and_compute_freshness() -> None:
    from ctut_rag.ingest.models import compute_freshness, infer_doc_tier, is_superseded

    assert infer_doc_tier("ctdt-bao-cao-tu-danh-gia-cntt") == "report"
    assert infer_doc_tier("x", "Báo cáo thường niên 2024") == "report"
    assert infer_doc_tier("qc-so-tay-sinh-vien-ctut-2023") == "handbook"
    assert infer_doc_tier("x", "Sổ tay sinh viên 2026") == "handbook"
    assert infer_doc_tier("qc-336") == "primary"

    assert is_superseded(None) is False
    assert is_superseded("   ") is False
    assert is_superseded("doc-new") is True

    assert compute_freshness("report", date(2026, 1, 1), "doc-new") == "reference"
    assert compute_freshness("handbook", date(2023, 4, 26), "doc-2026") == "aging"
    assert compute_freshness("handbook", date(2026, 6, 12), None) == "handbook"
    assert compute_freshness("primary", date(2024, 12, 2), None) == "aging"
    assert compute_freshness("primary", date(2025, 4, 3), "   ") == "current"


def test_manifest_optional_v1_1_columns_fallback_and_validation(tmp_path: Path) -> None:
    legacy_csv = _write_csv(
        tmp_path / "legacy.csv",
        (
            "doc_id,title,doc_type,source_url,issued_date,effective,path\n"
            "qc-so-tay-sinh-vien-ctut-2023,Sổ tay sinh viên 2023,quy_che_dao_tao,"
            "https://example.invalid/st,2023-04-26,true,st.pdf\n"
            "ctdt-bao-cao-tu-danh-gia-cntt,Báo cáo tự đánh giá,ctdt,"
            "https://example.invalid/bc,2025-07-01,true,bc.pdf\n"
        ),
    )
    legacy_docs = load_manifest(legacy_csv)
    assert legacy_docs[0].doc_tier == "handbook"
    assert legacy_docs[0].superseded_by is None
    assert legacy_docs[0].source_note is None
    assert legacy_docs[1].doc_tier == "report"
    assert legacy_docs[1].superseded_by is None
    assert legacy_docs[1].source_note is None

    v11_csv = _write_csv(
        tmp_path / "v11.csv",
        (
            "doc_id,title,doc_type,source_url,issued_date,effective,path,"
            "cohort_from,cohort_to,doc_tier,superseded_by,source_note\n"
            "qd-old,Quyết định cũ,hoc_phi,https://example.invalid/old,2024-01-01,false,old.pdf,"
            "2024,2025, Handbook , qd-new ,\"Replaced by 2026 notice, page 2\"\n"
        ),
    )
    v11_docs = load_manifest(v11_csv)
    assert v11_docs[0].doc_tier == "handbook"
    assert v11_docs[0].superseded_by == "qd-new"
    assert v11_docs[0].source_note == "Replaced by 2026 notice, page 2"

    bad_tier_csv = _write_csv(
        tmp_path / "bad_tier.csv",
        (
            "doc_id,title,doc_type,source_url,issued_date,effective,path,"
            "cohort_from,cohort_to,doc_tier,superseded_by,source_note\n"
            "doc-bad,Blog post,ctdt,https://example.invalid/b,2025-01-01,true,b.pdf,"
            ",,blog,,\n"
        ),
    )
    with pytest.raises(ManifestError, match=r"Row 2.*doc_tier.*blog"):
        load_manifest(bad_tier_csv)
