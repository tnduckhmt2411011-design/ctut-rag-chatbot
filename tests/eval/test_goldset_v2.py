import csv
import json
import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest

from ctut_rag.ingest.models import Chunk
from ctut_rag.retrieval._serde import record_to_chunk
from ctut_rag.tools.gpa import Course, compute_gpa
from ctut_rag.tools.rules import load_rules
from eval.metrics import normalize_text
from eval.run_eval import validate_goldset

_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+84(?:[\s.\-]?\d){8,10}|\(\s*0\d{2,4}\s*\)(?:[\s.\-]?\d){6,8}|0(?:[\s.\-]?\d){8,10})(?!\d)"
)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w\-ø]+(?:\.[\w-]+)+", re.IGNORECASE)
_OCR_EMAIL_RE = re.compile(r"@ømail\b", re.IGNORECASE)
_ALLOWED_SWITCHBOARDS = frozenset({"02923898167", "02923891457"})
_ALLOWED_EMAIL_DOMAINS = ("@ctuet.edu.vn", "@student.ctuet.edu.vn")


def _iter_strings(obj: object) -> Iterator[str]:
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, list):
        for item in obj:
            yield from _iter_strings(item)
    elif isinstance(obj, dict):
        for val in obj.values():
            yield from _iter_strings(val)


def _load_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_goldset_v2_dev_schema_coverage_pii_and_test_isolation() -> None:
    v1_path = Path("eval/goldset.jsonl")
    v2_path = Path("eval/goldset_v2_dev.jsonl")
    assert v1_path.is_file()
    assert v2_path.is_file(), "eval/goldset_v2_dev.jsonl must exist"

    v1_items = _load_jsonl(v1_path)
    assert len(v1_items) == 160
    v1_dev_ids = {r["id"] for r in v1_items if r["split"] == "dev"}
    v1_test_norm = {normalize_text(r["question"]) for r in v1_items if r["split"] == "test"}
    assert len(v1_dev_ids) == 112
    assert len(v1_test_norm) == 48

    v2_items = _load_jsonl(v2_path)
    assert len(v2_items) == 133
    assert all(r["split"] == "dev" for r in v2_items)

    expected_new_ids = {f"dev-v2-{i:02d}" for i in range(1, 22)}
    v2_ids = {r["id"] for r in v2_items}
    assert v2_ids == (v1_dev_ids | expected_new_ids)

    by_cat = Counter(r["category"] for r in v2_items)
    assert dict(by_cat) == {
        "policy": 38,
        "procedure": 39,
        "multi_turn": 13,
        "calc": 16,
        "out_of_scope": 27,
    }
    assert by_cat["out_of_scope"] / len(v2_items) >= 0.20

    # Zero normalized overlap with sealed split="test" (count-only failure message)
    overlap_count = sum(1 for r in v2_items if normalize_text(r["question"]) in v1_test_norm)
    assert overlap_count == 0, f"Detected {overlap_count} overlapping questions with test split."

    # Validate schema and verbatim quotes against data/index/chunks.jsonl
    chunks_path = Path("data/index/chunks.jsonl")
    chunks_by_doc: dict[str, list[Chunk]] | None = None
    if chunks_path.is_file():
        chunks_by_doc = {}
        with chunks_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    ch = record_to_chunk(json.loads(line))
                    chunks_by_doc.setdefault(ch.doc_id, []).append(ch)
    assert validate_goldset(v2_items, chunks_by_doc=chunks_by_doc) == []

    # All referenced doc_ids must exist and be effective=true in data/manifest.csv
    manifest_path = Path("data/manifest.csv")
    with manifest_path.open("r", encoding="utf-8", newline="") as handle:
        manifest = {row["doc_id"]: row for row in csv.DictReader(handle)}
    for item in v2_items:
        for ref in item["gold_refs"]:
            doc_id = ref["doc_id"]
            assert doc_id in manifest, f"{item['id']} missing doc_id {doc_id}"
            assert manifest[doc_id]["effective"].strip().lower() == "true", (
                f"{item['id']} references ineffective doc_id {doc_id}"
            )

    # Recursive PII check across question, answer, history, gold_refs
    bad_pii: list[tuple[str, str]] = []
    for item in v2_items:
        fields = [item["question"], item["answer"], item["history"], item["gold_refs"]]
        for text in _iter_strings(fields):
            for match in _PHONE_RE.findall(text):
                digits = re.sub(r"\D", "", match)
                if digits not in _ALLOWED_SWITCHBOARDS:
                    bad_pii.append((item["id"], "phone"))
            for match in _EMAIL_RE.findall(text):
                if not match.lower().endswith(_ALLOWED_EMAIL_DOMAINS):
                    bad_pii.append((item["id"], "email"))
            if _OCR_EMAIL_RE.search(text):
                bad_pii.append((item["id"], "ocr_email"))
    assert bad_pii == [], f"Unexpected PII markers found: {bad_pii}"

    # Verify reclassified statuses
    by_id = {r["id"]: r for r in v2_items}
    for iid in ("dev-seed-05", "dev-seed-23", "dev-seed-38", "dev-seed-46"):
        assert by_id[iid]["category"] == "procedure"
        assert by_id[iid]["should_refuse"] is False
        assert len(by_id[iid]["gold_refs"]) >= 1
    for iid in ("dev-seed-25", "dev-var-15", "dev-seed-02", "dev-seed-34"):
        assert by_id[iid]["category"] == "out_of_scope"
        assert by_id[iid]["should_refuse"] is True
        assert by_id[iid]["gold_refs"] == []
    assert by_id["dev-v2-20"]["variant_of"] == "dev-v2-01"
    assert by_id["dev-v2-21"]["variant_of"] == "dev-seed-23"
    assert len(by_id["dev-v2-15"]["history"]) == 2


def test_goldset_v2_new_calc_expected_values_match_official_rules() -> None:
    v2_path = Path("eval/goldset_v2_dev.jsonl")
    assert v2_path.is_file()
    by_id = {r["id"]: r for r in _load_jsonl(v2_path)}
    rules = load_rules()

    r11 = compute_gpa(
        [
            Course("Lập trình Web", 3, 8.6),
            Course("Cơ sở dữ liệu", 4, 7.4),
            Course("Mạng máy tính", 3, 6.2),
            Course("Giáo dục Quốc phòng - An ninh", 8, 9.0, category="gdqp"),
            Course("Giáo dục thể chất 2", 1, 8.0, category="gdtc"),
        ],
        rules,
    )
    assert by_id["dev-v2-11"]["expected_value"] == pytest.approx(r11.gpa4)
    assert by_id["dev-v2-11"]["expected_tool"] == "compute_gpa"

    r12 = compute_gpa(
        [
            Course("Cấu trúc dữ liệu", 3, 5.2, attempt=1),
            Course("Cấu trúc dữ liệu", 3, 8.3, attempt=2),
            Course("Toán cao cấp", 4, 6.7),
            Course("GDQP-AN", 8, 7.5, category="gdqp"),
            Course("GDTC 1", 1, 9.0, category="gdtc"),
        ],
        rules,
    )
    assert by_id["dev-v2-12"]["expected_value"] == pytest.approx(r12.gpa4)

    r13 = compute_gpa(
        [
            Course("Vật lý đại cương", 3, 3.2),
            Course("Tiếng Anh 2", 3, 9.5),
            Course("Triết học Mác - Lênin", 3, 7.0),
            Course("Quốc phòng và An ninh", 8, 8.0, category="gdqp"),
        ],
        rules,
    )
    assert by_id["dev-v2-13"]["expected_value"] == pytest.approx(r13.gpa4)
    assert by_id["dev-v2-14"]["expected_tool"] == "check_scholarship"
    assert by_id["dev-v2-14"]["expected_value"] is None


def test_goldset_v2_pii_regex_catches_common_vn_formats() -> None:
    bad_phones = [
        "(0292) 389 1234",
        "(0292) 3891 457",
        "(02923) 898 167",
        "(028) 3812 345",
        "+84 912 345 678",
        "0912.345.678",
    ]
    for sample in bad_phones:
        assert _PHONE_RE.findall(sample), f"Expected _PHONE_RE to catch {sample!r}"
    assert _EMAIL_RE.findall("user@gmail.com")
    assert _OCR_EMAIL_RE.search("user@ømail.com")
    for allowed in ("02923 898 167", "02923 891 457"):
        digits = [re.sub(r"\D", "", m) for m in _PHONE_RE.findall(allowed)]
        assert all(d in _ALLOWED_SWITCHBOARDS for d in digits)
    assert "hotro@ctuet.edu.vn".lower().endswith(_ALLOWED_EMAIL_DOMAINS)


@pytest.mark.parametrize(
    ("item_id", "courses"),
    [
        (
            "dev-calc-01",
            [
                Course("Giải tích 1", 3, 8.6),
                Course("Nhập môn lập trình", 4, 7.5),
                Course("Triết học", 3, 6.8),
            ],
        ),
        (
            "dev-calc-02",
            [
                Course("Cấu trúc dữ liệu", 3, 9.6),
                Course("Hệ điều hành", 3, 8.2),
                Course("Mạng máy tính", 3, 5.8),
                Course("Giáo dục thể chất 1", 1, 7.0, category="gdtc"),
            ],
        ),
        (
            "dev-calc-03",
            [
                Course("Môn A", 3, 4.5),
                Course("Môn B", 4, 6.5),
                Course("Môn C", 2, 8.5),
            ],
        ),
        (
            "dev-calc-04",
            [
                Course("Xác suất thống kê", 3, 3.5),
                Course("Cơ sở dữ liệu", 4, 8.0),
                Course("Tiếng Anh 1", 3, 5.2),
                Course("Giáo dục Quốc phòng - An ninh", 8, 8.5, category="gdqp"),
            ],
        ),
        (
            "dev-calc-05",
            [
                Course("Toán rời rạc", 3, 9.0),
                Course("Kiến trúc máy tính", 3, 7.2),
                Course("Công nghệ phần mềm", 4, 6.0),
                Course("Kinh tế chính trị", 2, 4.0),
            ],
        ),
        (
            "dev-calc-06",
            [
                Course("Môn 1", 4, 9.5),
                Course("Môn 2", 4, 8.5),
                Course("Môn 3", 4, 7.0),
            ],
        ),
        (
            "dev-calc-07",
            [
                Course("Giải tích 2", 3, 3.0, attempt=1),
                Course("Giải tích 2", 3, 7.4, attempt=2),
                Course("Lập trình OOP", 4, 8.4),
                Course("Kỹ năng mềm", 2, 6.6),
            ],
        ),
        (
            "dev-calc-08",
            [
                Course("Pháp luật đại cương", 2, 4.5, attempt=1),
                Course("Pháp luật đại cương", 2, 8.6, attempt=2),
                Course("Vật lý đại cương", 3, 5.5),
                Course("Hóa đại cương", 3, 6.9),
            ],
        ),
    ],
)
def test_goldset_v2_existing_calc_expected_values_match_official_rules(
    item_id: str,
    courses: list[Course],
) -> None:
    v2_path = Path("eval/goldset_v2_dev.jsonl")
    by_id = {r["id"]: r for r in _load_jsonl(v2_path)}
    result = compute_gpa(courses, load_rules())
    assert by_id[item_id]["expected_tool"] == "compute_gpa"
    assert by_id[item_id]["expected_value"] == pytest.approx(result.gpa4)
