import json
from pathlib import Path
from typing import Any

import pytest

from eval.judge_audit import (
    DEFAULT_WATCHLIST_IDS,
    export_blind_audit,
    main,
    score_blind_audit,
    select_audit_sample,
)


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _scored_row(
    item_id: str,
    *,
    split: str = "dev",
    category: str = "policy",
    refused: bool = False,
    faithful: bool | None = True,
    history: list[dict[str, str]] | None = None,
    tool_outputs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": item_id,
        "split": split,
        "category": category,
        "refused": refused,
        "faithful": faithful,
        "question": f"Câu hỏi {item_id}?",
        "history": history or [],
        "contexts": [f"Ngữ cảnh {item_id}"],
        "tool_outputs": tool_outputs or [],
        "answer": f"Trả lời {item_id} [1].",
    }


def test_default_watchlist_ids_exact() -> None:
    assert DEFAULT_WATCHLIST_IDS == (
        "dev-seed-03",
        "dev-seed-41",
        "dev-seed-43",
        "dev-seed-02",
        "dev-seed-05",
        "dev-seed-23",
        "dev-seed-34",
        "dev-seed-38",
        "dev-seed-46",
    )


def test_select_audit_sample_guards_watchlist_min_calc_and_determinism() -> None:
    # 1. split="test" rejected case-insensitively BEFORE filtering refused=True
    with pytest.raises(ValueError, match="test"):
        select_audit_sample([_scored_row("t1", split=" TEST ", refused=True, faithful=None)])

    rows: list[dict[str, Any]] = [
        _scored_row("dev-seed-03", category="out_of_scope", faithful=True),
        _scored_row("dev-seed-41", category="out_of_scope", refused=True, faithful=None),
        _scored_row("c-mand", category="calc", faithful=True),
    ]
    rows.extend(_scored_row(f"c-{i}", category="calc", faithful=True) for i in range(10))
    rows.extend(_scored_row(f"p-{i}", category="policy", faithful=True) for i in range(15))
    rows.extend(_scored_row(f"pr-{i}", category="procedure", faithful=False) for i in range(10))
    rows.append(_scored_row("mt-1", category="multi_turn", faithful=True))
    rows.append(_scored_row("skip-ref", category="policy", refused=True, faithful=False))
    rows.append(_scored_row("skip-err", category="policy", refused=False, faithful=None))

    sample_a = select_audit_sample(
        rows,
        sample_size=20,
        seed=42,
        must_include_ids=("dev-seed-03", "dev-seed-41", "c-mand"),
        min_calc=8,
    )
    sample_b = select_audit_sample(
        rows,
        sample_size=20,
        seed=42,
        must_include_ids=("dev-seed-03", "dev-seed-41", "c-mand"),
        min_calc=8,
    )
    ids_a = [r["id"] for r in sample_a]
    assert ids_a == [r["id"] for r in sample_b]
    assert len(sample_a) == 20
    assert "dev-seed-03" in ids_a
    assert "dev-seed-41" not in ids_a  # refused
    assert "c-mand" in ids_a
    assert "skip-ref" not in ids_a
    assert "skip-err" not in ids_a
    calc_count = sum(1 for r in sample_a if r["category"] == "calc")
    assert calc_count >= 8

    # Mandatory count exceeding sample_size raises ValueError
    with pytest.raises(ValueError, match="sample_size|must_include"):
        select_audit_sample(
            rows,
            sample_size=1,
            must_include_ids=("dev-seed-03", "c-mand"),
        )

    # Fewer eligible rows than sample_size returns all eligible rows
    small = select_audit_sample(
        [_scored_row("a"), _scored_row("b", refused=True, faithful=None)],
        sample_size=10,
        must_include_ids=(),
    )
    assert [r["id"] for r in small] == ["a"]


def test_export_blind_audit_strips_faithful_includes_history_and_skipped_watchlist(
    tmp_path: Path,
) -> None:
    scored_path = tmp_path / "scored.jsonl"
    _write_jsonl(
        scored_path,
        [
            _scored_row(
                "dev-seed-03",
                category="out_of_scope",
                faithful=False,
                history=[{"role": "user", "content": "Lượt trước"}],
                tool_outputs=[{"name": "compute_gpa", "arguments": {}, "output": {"gpa4": 3.5}}],
            ),
            _scored_row("dev-seed-41", category="out_of_scope", refused=True, faithful=None),
            _scored_row("p-1", category="policy", faithful=True),
        ],
    )
    out_jsonl = tmp_path / "audit_blind.jsonl"
    out_md = tmp_path / "audit_blind.md"
    meta = export_blind_audit(
        scored_path,
        out_jsonl,
        out_md=out_md,
        sample_size=10,
        seed=7,
        must_include_ids=("dev-seed-03", "dev-seed-41", "dev-seed-43"),
    )
    assert meta["actual_sample_size"] == 2
    assert meta["skipped_watchlist_ids"] == ["dev-seed-41", "dev-seed-43"]
    assert meta["by_category"] == {"out_of_scope": 1, "policy": 1}

    exported_rows = [
        json.loads(line) for line in out_jsonl.read_text(encoding="utf-8").splitlines() if line
    ]
    assert len(exported_rows) == 2
    for row in exported_rows:
        assert "faithful" not in row
        assert set(row.keys()) == {
            "id",
            "split",
            "category",
            "question",
            "history",
            "contexts",
            "tool_outputs",
            "answer",
            "manual_faithful",
            "notes",
        }
        assert row["manual_faithful"] is None
        assert row["notes"] == ""

    md_text = out_md.read_text(encoding="utf-8")
    assert "Lượt trước" in md_text
    assert "compute_gpa" in md_text
    assert '"faithful"' not in md_text.lower()
    assert "auto_faithful" not in md_text.lower()


def test_score_blind_audit_metrics_kappa_and_strict_validation(tmp_path: Path) -> None:
    scored_path = tmp_path / "scored.jsonl"
    _write_jsonl(
        scored_path,
        [
            _scored_row("a", category="policy", faithful=True),
            _scored_row("b", category="policy", faithful=True),
            _scored_row("c", category="calc", faithful=False),
            _scored_row("d", category="calc", faithful=False),
        ],
    )
    manual_path = tmp_path / "manual.jsonl"
    # manual=[T, F, T, F], auto=[T, T, F, F] -> tp=1, fp=1, fn=1, tn=1, agree=0.5, kappa=0.0
    _write_jsonl(
        manual_path,
        [
            {"id": "a", "split": "dev", "manual_faithful": True, "notes": ""},
            {"id": "b", "split": "dev", "manual_faithful": False, "notes": "fp"},
            {"id": "c", "split": "dev", "manual_faithful": True, "notes": "fn"},
            {"id": "d", "split": "dev", "manual_faithful": False, "notes": ""},
        ],
    )
    out_report = tmp_path / "audit_report.md"
    out_json = tmp_path / "audit_summary.json"
    res = score_blind_audit(
        manual_path,
        scored_path,
        out_report=out_report,
        out_json=out_json,
    )
    assert res["total"] == 4
    assert res["judge_agreement"] == pytest.approx(0.5)
    assert res["tp"] == 1
    assert res["fp"] == 1
    assert res["fn"] == 1
    assert res["tn"] == 1
    assert res["cohens_kappa"] == pytest.approx(0.0)
    assert res["manual_faithfulness"] == pytest.approx(0.5)
    assert res["auto_faithfulness"] == pytest.approx(0.5)
    assert res["disagreement_ids"] == ["b", "c"]
    assert res["by_category"]["policy"]["agreement"] == pytest.approx(0.5)
    assert res["by_category"]["calc"]["agreement"] == pytest.approx(0.5)
    assert out_report.is_file()
    assert json.loads(out_json.read_text(encoding="utf-8"))["judge_agreement"] == pytest.approx(0.5)

    # Degenerate p_e == 1.0 & p_o == 1.0 -> kappa == 1.0 (finite JSON, no NaN)
    all_t_scored = tmp_path / "all_t_scored.jsonl"
    all_t_manual = tmp_path / "all_t_manual.jsonl"
    _write_jsonl(all_t_scored, [_scored_row("x", faithful=True), _scored_row("y", faithful=True)])
    _write_jsonl(
        all_t_manual,
        [
            {"id": "x", "split": "dev", "manual_faithful": True},
            {"id": "y", "split": "dev", "manual_faithful": True},
        ],
    )
    deg_res = score_blind_audit(all_t_manual, all_t_scored, out_json=tmp_path / "deg.json")
    assert deg_res["cohens_kappa"] == pytest.approx(1.0)

    # split="test" guard enforced on BOTH manual_jsonl and scored_items_path
    test_manual = tmp_path / "test_manual.jsonl"
    _write_jsonl(test_manual, [{"id": "a", "split": "test", "manual_faithful": True}])
    with pytest.raises(ValueError, match="test"):
        score_blind_audit(test_manual, scored_path)

    test_scored = tmp_path / "test_scored.jsonl"
    _write_jsonl(test_scored, [_scored_row("a", split="test", faithful=True)])
    valid_m = tmp_path / "valid_m.jsonl"
    _write_jsonl(valid_m, [{"id": "a", "split": "dev", "manual_faithful": True}])
    with pytest.raises(ValueError, match="test"):
        score_blind_audit(valid_m, test_scored)

    # Reject empty, blank/dup/unknown ID, non-bool manual_faithful, unjudged auto row
    empty_m = tmp_path / "empty_m.jsonl"
    empty_m.write_text("", encoding="utf-8")
    with pytest.raises(ValueError):
        score_blind_audit(empty_m, scored_path)

    dup_m = tmp_path / "dup_m.jsonl"
    _write_jsonl(
        dup_m,
        [
            {"id": "a", "split": "dev", "manual_faithful": True},
            {"id": "a", "split": "dev", "manual_faithful": False},
        ],
    )
    with pytest.raises(ValueError, match="trùng"):
        score_blind_audit(dup_m, scored_path)

    bad_bool_m = tmp_path / "bad_bool.jsonl"
    _write_jsonl(bad_bool_m, [{"id": "a", "split": "dev", "manual_faithful": None}])
    with pytest.raises(ValueError, match="manual_faithful"):
        score_blind_audit(bad_bool_m, scored_path)

    unk_m = tmp_path / "unk.jsonl"
    _write_jsonl(unk_m, [{"id": "missing", "split": "dev", "manual_faithful": True}])
    with pytest.raises(ValueError, match="missing"):
        score_blind_audit(unk_m, scored_path)

    unjudged_scored = tmp_path / "unjudged.jsonl"
    _write_jsonl(unjudged_scored, [_scored_row("a", refused=True, faithful=None)])
    with pytest.raises(ValueError, match="chưa được judge chấm|từ chối"):
        score_blind_audit(valid_m, unjudged_scored)


def test_judge_audit_cli_export_and_score(tmp_path: Path) -> None:
    scored = tmp_path / "scored.jsonl"
    _write_jsonl(scored, [_scored_row("a", faithful=True), _scored_row("b", faithful=False)])
    blind = tmp_path / "blind.jsonl"
    blind_md = tmp_path / "blind.md"
    assert (
        main(
            [
                "--export",
                "--scored-items",
                str(scored),
                "--out",
                str(blind),
                "--out-md",
                str(blind_md),
                "--sample-size",
                "2",
                "--seed",
                "42",
            ]
        )
        == 0
    )
    rows = [json.loads(line) for line in blind.read_text(encoding="utf-8").splitlines() if line]
    for r in rows:
        r["manual_faithful"] = r["id"] == "a"
    _write_jsonl(blind, rows)

    rep_md = tmp_path / "rep.md"
    rep_json = tmp_path / "rep.json"
    assert (
        main(
            [
                "--score",
                "--manual",
                str(blind),
                "--scored-items",
                str(scored),
                "--out-report",
                str(rep_md),
                "--out-json",
                str(rep_json),
            ]
        )
        == 0
    )
    assert json.loads(rep_json.read_text(encoding="utf-8"))["judge_agreement"] == pytest.approx(1.0)


def test_select_audit_sample_validates_all_ids_and_sorts_small_pool() -> None:
    with pytest.raises(ValueError, match="id"):
        select_audit_sample([_scored_row("a", faithful=True), {"id": " ", "split": "dev"}])

    with pytest.raises(ValueError, match="trùng"):
        select_audit_sample(
            [
                _scored_row("dup", faithful=True),
                _scored_row("dup", refused=True, faithful=None),
            ]
        )

    rows_fwd = [
        _scored_row("c", category=None, faithful=True),
        _scored_row("a", faithful=True),
        _scored_row("b", faithful=True),
    ]
    rows_rev = list(reversed(rows_fwd))
    ids_fwd = [r["id"] for r in select_audit_sample(rows_fwd, sample_size=10, seed=7)]
    ids_rev = [r["id"] for r in select_audit_sample(rows_rev, sample_size=10, seed=7)]
    assert ids_fwd == ids_rev
