import pytest

from ctut_rag.retrieval.year_boost import (
    AcademicYear,
    extract_academic_years,
    resolve_year_multipliers,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Mức thu học phí CTUT năm học 2025–2026", frozenset({(2025, 2026)})),
        ("Học phí 2026-2027 CTUT", frozenset({(2026, 2027)})),
        ("Kế hoạch năm học 2025/2026", frozenset({(2025, 2026)})),
        ("Thông báo học phí 2025 – 2026", frozenset({(2025, 2026)})),
        ("học phí 2025-26 CTUT", frozenset({(2025, 2026)})),
        ("HK1/2025-2026 miễn giảm học phí", frozenset({(2025, 2026)})),
        ("Học bổng niên khóa 2025-2026", frozenset({(2025, 2026)})),
        ("Năm học 2025\u20102026", frozenset({(2025, 2026)})),
        ("Năm học 2025\u20112026", frozenset({(2025, 2026)})),
        ("Năm học 2025\u20122026", frozenset({(2025, 2026)})),
        ("Năm học 2025−2026", frozenset({(2025, 2026)})),
        ("So sánh học phí 2025–2026 và 2026–2027", frozenset({(2025, 2026), (2026, 2027)})),
    ],
)
def test_extract_academic_years_positive_cases(
    text: str,
    expected: frozenset[AcademicYear],
) -> None:
    assert extract_academic_years(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "QĐ 336/2025 quy chế đào tạo",
        "NĐ 81/2021 miễn giảm học phí",
        "Áp dụng cho khóa 2024 trở về trước",
        "Quy chế áp dụng khóa 2021–2024",
        "Sinh viên khóa 2025-2026",
        "Sinh viên khóa (2025-2026)",
        "Chương trình đào tạo Kỹ thuật phần mềm Khóa 1, 2, 3 (2014–2015)",
        "K2025-2026 nhập học",
        "khóa tuyển sinh 2025-2026",
        "Thời hạn từ 15/09/2025 - 26/09/2025",
        "Thời gian 01/08/2026–27/08/2026",
        "Ngày ban hành 2011-12-15",
        "Ngày cập nhật 2008/09/20",
        "Hạn nộp 2025-26/09",
        "Không hợp lệ 2025-2025",
        "Không hợp lệ 2099-00",
    ],
)
def test_extract_academic_years_rejects_non_academic_years(text: str) -> None:
    assert extract_academic_years(text) == frozenset()


def test_resolve_year_multipliers_all_branches() -> None:
    # 1. Empty query_years -> 100% no-op
    assert resolve_year_multipliers(
        "Quyết định 731 năm học 2025–2026",
        "hp-qd-425",
        frozenset(),
        base_superseded_weight=0.75,
        year_mismatch_weight=0.75,
    ) == (0.75, 1.0)
    assert resolve_year_multipliers(
        "Quyết định 425 năm học 2026–2027",
        None,
        frozenset(),
        base_superseded_weight=0.75,
        year_mismatch_weight=0.75,
    ) == (1.0, 1.0)

    # 2. Timeless document title -> unaffected
    assert resolve_year_multipliers(
        "Quy chế đào tạo trình độ đại học 03/04/2025",
        None,
        frozenset({(2025, 2026)}),
        base_superseded_weight=0.75,
        year_mismatch_weight=0.75,
    ) == (1.0, 1.0)
    assert resolve_year_multipliers(
        "Quy trình cấp giấy xác nhận sinh viên",
        "tt-new",
        frozenset({(2025, 2026)}),
        base_superseded_weight=0.75,
        year_mismatch_weight=0.75,
    ) == (0.75, 1.0)

    # 3. Matching academic year -> waive superseded penalty
    assert resolve_year_multipliers(
        "Quyết định 731/QĐ-ĐHKTCN về mức thu học phí năm học 2025–2026 CTUT",
        "hp-quyet-dinh-425-qd-dhktcn-ve-muc-thu-hoc-phi-nam",
        frozenset({(2025, 2026)}),
        base_superseded_weight=0.75,
        year_mismatch_weight=0.75,
    ) == (1.0, 1.0)

    # 4. Conflicting academic year -> retain default superseded penalty and apply mismatch weight
    assert resolve_year_multipliers(
        "Quyết định 425/QĐ-ĐHKTCN về mức thu học phí năm học 2026–2027 CTUT",
        None,
        frozenset({(2025, 2026)}),
        base_superseded_weight=0.75,
        year_mismatch_weight=0.75,
    ) == (1.0, 0.75)
    assert resolve_year_multipliers(
        "Quyết định 731/QĐ-ĐHKTCN về mức thu học phí năm học 2025–2026 CTUT",
        "hp-qd-425",
        frozenset({(2026, 2027)}),
        base_superseded_weight=0.75,
        year_mismatch_weight=0.85,
    ) == (0.75, 0.85)


def test_year_boost_exported_from_retrieval_package() -> None:
    import ctut_rag.retrieval as retrieval

    assert retrieval.extract_academic_years is extract_academic_years
    assert retrieval.resolve_year_multipliers is resolve_year_multipliers
