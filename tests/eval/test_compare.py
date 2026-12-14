import json
import math
from collections import Counter
from pathlib import Path

import pytest

from eval.compare import compare_reports, main, select_stratified_subset


def _extract_table_row(markdown: str, metric_label: str) -> list[str]:
    prefix = f"| {metric_label} |"
    for line in markdown.splitlines():
        if line.startswith(prefix):
            return [cell.strip() for cell in line.strip().strip("|").split("|")]
    raise AssertionError(f"Không tìm thấy dòng {metric_label!r} trong báo cáo:\n{markdown}")


def test_compare_contains_all_metric_rows() -> None:
    report_a = {
        "model_id": "gemini/gemini-3.5-flash-lite",
        "recall_at_5": 0.7292,
        "mrr": 0.5612,
        "faithfulness": 0.85,
        "faithful_count": 34,
        "judged_count": 40,
        "refusal_accuracy": 0.90,
        "tool_call_correct": 0.9167,
        "latency_p50_s": 1.42,
        "latency_p95_s": 3.85,
        "estimated_cost_usd": 0.0,
        "cost_note": "Free tier API",
        "hardware": "Cloud API",
    }
    report_b = {
        "model_id": "ollama/qwen2.5:7b-instruct",
        "recall_at_5": 0.7292,
        "mrr": 0.5612,
        "faithfulness": 0.775,
        "faithful_count": 31,
        "judged_count": 40,
        "refusal_accuracy": 0.85,
        "tool_call_correct": 0.5833,
        "latency_p50_s": 108.5,
        "latency_p95_s": 149.2,
        "estimated_cost_usd": 0.0,
        "cost_note": "Local CPU",
        "hardware": "Intel i5-13420H CPU-only, 16 GB RAM",
    }

    md = compare_reports(report_a, report_b)

    assert "| Chỉ số | gemini/gemini-3.5-flash-lite | ollama/qwen2.5:7b-instruct | Ghi chú |" in md

    expected_rows = {
        "Recall@5": ("72.92%", "72.92%"),
        "MRR": ("0.5612", "0.5612"),
        "Faithfulness": ("85.00% (34/40)", "77.50% (31/40)"),
        "Refusal Accuracy": ("90.00%", "85.00%"),
        "Tool Call Correct": ("91.67%", "58.33%"),
        "Latency p50": ("1.420s", "108.500s"),
        "Latency p95": ("3.850s", "149.200s"),
        "Chi phí ước tính": ("$0.00 (Free tier API)", "$0.00 (Local CPU)"),
    }
    for label, (val_a, val_b) in expected_rows.items():
        cells = _extract_table_row(md, label)
        assert len(cells) == 4
        assert cells[1] == val_a
        assert cells[2] == val_b
        assert cells[3] != ""


def test_compare_handles_missing_metric_with_dash() -> None:
    report_a = {
        "model_id": "gemini/gemini-3.5-flash-lite",
        "recall_at_5": 0.70,
        "mrr": 0.50,
        "faithfulness": None,
        "refusal_accuracy": 0.88,
        "latency_p50_s": 1.5,
        "latency_p95_s": math.nan,
    }
    report_b = {
        "model_id": "ollama/qwen2.5:7b-instruct",
        "recall_at_5": 0.70,
        "mrr": None,
        "faithfulness": 0.80,
        "tool_call_correct": True,  # bool phải bị coi là không hợp lệ -> "–"
        "latency_p50_s": math.inf,
        "estimated_cost_usd": -1.0,
    }

    md = compare_reports(report_a, report_b)

    assert _extract_table_row(md, "Recall@5")[1:3] == ["70.00%", "70.00%"]
    assert _extract_table_row(md, "MRR")[1:3] == ["0.5000", "–"]
    assert _extract_table_row(md, "Faithfulness")[1:3] == ["–", "80.00%"]
    assert _extract_table_row(md, "Refusal Accuracy")[1:3] == ["88.00%", "–"]
    assert _extract_table_row(md, "Tool Call Correct")[1:3] == ["–", "–"]
    assert _extract_table_row(md, "Latency p50")[1:3] == ["1.500s", "–"]
    assert _extract_table_row(md, "Latency p95")[1:3] == ["–", "–"]
    assert _extract_table_row(md, "Chi phí ước tính")[1:3] == ["–", "–"]


def test_compare_header_lists_both_model_ids_and_hardware_note() -> None:
    report_a = {
        "model_id": "gemini/gemini-3.5-flash-lite",
        "hardware": "Cloud API (Google Gemini Developer API)",
        "judge": "ollama/qwen2.5:7b-instruct",
        "split": "dev",
        "git_sha": "abc1234",
        "total_items": 60,
    }
    report_b = {
        "model_id": "ollama/qwen2.5:7b-instruct",
        "hardware": "Windows 11 CPU-only, Intel Core i5-13420H, 15.7 GiB RAM",
        "quantization": "Q4_K_M",
        "judge": "gemini/gemini-3.5-flash-lite",
        "split": "dev",
        "git_sha": "abc1234",
        "total_items": 60,
    }

    md = compare_reports(report_a, report_b)

    assert "gemini/gemini-3.5-flash-lite" in md
    assert "ollama/qwen2.5:7b-instruct" in md
    assert "Cloud API (Google Gemini Developer API)" in md
    assert "Intel Core i5-13420H" in md
    assert "Q4_K_M" in md
    assert "không so sánh trực tiếp" in md.lower()


def test_compare_preserves_zero_metrics_instead_of_dash() -> None:
    report_a = {
        "model_id": "gemini/m1",
        "recall_at_5": 0.0,
        "mrr": 0.0,
        "faithfulness": 0.0,
        "faithful_count": 0,
        "judged_count": 10,
        "refusal_accuracy": 0.0,
        "tool_call_correct": 0.0,
        "latency_p50_s": 0.0,
        "latency_p95_s": 0.0,
        "estimated_cost_usd": 0.0,
    }
    report_b = {
        "model_id": "ollama/m2",
        "recall_at_5": 0.5,
        "mrr": 0.5,
        "faithfulness": 0.5,
        "refusal_accuracy": 0.5,
        "tool_call_correct": 0.0,
        "latency_p50_s": 0.0,
        "latency_p95_s": 1.0,
        "estimated_cost_usd": 0.025,
    }

    md = compare_reports(report_a, report_b)

    assert _extract_table_row(md, "Recall@5")[1] == "0.00%"
    assert _extract_table_row(md, "MRR")[1] == "0.0000"
    assert _extract_table_row(md, "Faithfulness")[1] == "0.00% (0/10)"
    assert _extract_table_row(md, "Refusal Accuracy")[1] == "0.00%"
    assert _extract_table_row(md, "Tool Call Correct")[1:3] == ["0.00%", "0.00%"]
    assert _extract_table_row(md, "Latency p50")[1:3] == ["0.000s", "0.000s"]
    assert _extract_table_row(md, "Latency p95")[1] == "0.000s"
    assert _extract_table_row(md, "Chi phí ước tính")[1:3] == ["$0.00", "$0.0250"]


def test_compare_accepts_nested_run_eval_summary_payload() -> None:
    nested_a = {
        "header": {
            "git_sha": "deadbee",
            "split": "dev",
            "generator": "gemini/gemini-3.5-flash-lite",
            "judge": "ollama/qwen2.5:7b-instruct",
            "top_k": 5,
        },
        "summary": {
            "total_items": 60,
            "top_k": 5,
            "recall_at_k": 0.75,
            "mrr": 0.60,
            "faithfulness": 0.80,
            "faithful_count": 32,
            "judged_count": 40,
            "refusal_accuracy": 0.90,
            "tool_call_correct": 0.9167,
            "latency_avg_s": 1.8,
            "latency_p50_s": 1.4,
            "latency_p95_s": 3.5,
            "input_tokens": 12000,
            "output_tokens": 2500,
            "thinking_tokens": 0,
            "by_category": {
                "calc": {
                    "count": 12,
                    "refused": 0,
                    "recall": 0.75,
                    "mrr": 0.5,
                    "faithfulness": 0.5,
                },
                "policy": {
                    "count": 16,
                    "refused": 1,
                    "recall": 0.8125,
                    "mrr": 0.65,
                    "faithfulness": 0.9,
                },
            },
        },
        "hardware": "Cloud API",
        "estimated_cost_usd": 0.0,
    }
    nested_b = {
        "header": {
            "git_sha": "deadbee",
            "split": "dev",
            "generator": "ollama/qwen2.5:7b-instruct",
            "judge": "gemini/gemini-3.5-flash-lite",
            "top_k": 5,
        },
        "summary": {
            "total_items": 60,
            "top_k": 5,
            "recall_at_k": 0.75,
            "mrr": 0.60,
            "faithfulness": 0.70,
            "faithful_count": 28,
            "judged_count": 40,
            "refusal_accuracy": 0.85,
            "tool_call_correct": 0.5833,
            "latency_avg_s": 115.0,
            "latency_p50_s": 110.0,
            "latency_p95_s": 150.0,
            "input_tokens": 11500,
            "output_tokens": 3100,
            "thinking_tokens": 0,
            "by_category": {
                "calc": {
                    "count": 12,
                    "refused": 1,
                    "recall": 0.75,
                    "mrr": 0.5,
                    "faithfulness": 0.4,
                },
                "policy": {
                    "count": 16,
                    "refused": 2,
                    "recall": 0.8125,
                    "mrr": 0.65,
                    "faithfulness": 0.8,
                },
            },
        },
        "hardware": "CPU-only Q4_K_M",
        "estimated_cost_usd": 0.0,
    }

    md = compare_reports(nested_a, nested_b)

    assert _extract_table_row(md, "Recall@5")[1:3] == ["75.00%", "75.00%"]
    assert _extract_table_row(md, "Faithfulness")[1:3] == ["80.00% (32/40)", "70.00% (28/40)"]
    assert "12,000" in md
    assert "11,500" in md
    assert "| `calc` |" in md
    assert "| `policy` |" in md


def test_compare_rejects_non_mapping_and_sanitizes_markdown_cells() -> None:
    with pytest.raises(ValueError):
        compare_reports(["bad"], {})  # type: ignore[arg-type]

    md = compare_reports(
        {"model_id": "gemini/a|b\nc"},
        {"model_id": "ollama/d|e"},
    )
    assert "gemini/a\\|b c" in md
    assert "ollama/d\\|e" in md


def _make_dev_112_rows() -> list[dict]:
    counts = {
        "policy": 33,
        "procedure": 30,
        "out_of_scope": 25,
        "calc": 12,
        "multi_turn": 12,
    }
    rows: list[dict] = []
    for cat, count in counts.items():
        for idx in range(count):
            rows.append(
                {
                    "id": f"dev-{cat}-{idx:02d}",
                    "split": "dev",
                    "category": cat,
                    "question": f"Câu hỏi {cat} {idx}",
                }
            )
    return rows


def test_select_stratified_subset_includes_all_calc_and_exact_limit() -> None:
    rows = _make_dev_112_rows()
    subset = select_stratified_subset(rows, limit=60, seed=42, include_categories=("calc",))

    assert len(subset) == 60
    cats = Counter(r["category"] for r in subset)
    assert cats["calc"] == 12
    assert cats["policy"] == 16
    assert cats["procedure"] == 14
    assert cats["out_of_scope"] == 12
    assert cats["multi_turn"] == 6
    assert len({r["id"] for r in subset}) == 60


def test_select_stratified_subset_is_deterministic_for_fixed_seed() -> None:
    rows = _make_dev_112_rows()
    first = select_stratified_subset(rows, limit=60, seed=42)
    second = select_stratified_subset(list(reversed(rows)), limit=60, seed=42)
    different_seed = select_stratified_subset(rows, limit=60, seed=99)

    assert [r["id"] for r in first] == sorted(
        [r["id"] for r in second],
        key=lambda rid: next(i for i, row in enumerate(rows) if row["id"] == rid),
    )
    assert {r["id"] for r in first} == {r["id"] for r in second}
    assert {r["id"] for r in first} != {r["id"] for r in different_seed}


def test_select_stratified_subset_rejects_test_split_by_default() -> None:
    rows = [
        {"id": "t1", "split": "test", "category": "policy"},
        {"id": "d1", "split": "dev", "category": "policy"},
    ]
    with pytest.raises(ValueError, match="split='test'"):
        select_stratified_subset(rows, limit=1, seed=42)

    allowed = select_stratified_subset(rows, limit=2, seed=42, allow_test_split=True)
    assert len(allowed) == 2


def test_select_stratified_subset_raises_when_mandatory_exceeds_limit() -> None:
    rows = _make_dev_112_rows()
    with pytest.raises(ValueError, match="calc"):
        select_stratified_subset(rows, limit=10, seed=42, include_categories=("calc",))


def test_compare_cli_subset_and_report_modes(tmp_path: Path) -> None:
    rows = _make_dev_112_rows()
    ctx_in = tmp_path / "contexts.jsonl"
    ctx_out = tmp_path / "contexts_60.jsonl"
    with ctx_in.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    rc_sub = main(
        [
            "--subset-in",
            str(ctx_in),
            "--subset-out",
            str(ctx_out),
            "--limit",
            "60",
            "--seed",
            "42",
        ]
    )
    assert rc_sub == 0
    sub_rows = [json.loads(line) for line in ctx_out.read_text(encoding="utf-8").splitlines()]
    assert len(sub_rows) == 60
    assert sum(1 for r in sub_rows if r["category"] == "calc") == 12

    sum_a = tmp_path / "sum_a.json"
    sum_b = tmp_path / "sum_b.json"
    analysis = tmp_path / "analysis.md"
    out_md = tmp_path / "api_vs_local.md"

    sum_a.write_text(
        json.dumps(
            {
                "header": {
                    "git_sha": "abc1234",
                    "split": "dev",
                    "generator": "gemini/gemini-3.5-flash-lite",
                    "judge": "ollama/qwen2.5:7b-instruct",
                },
                "summary": {
                    "total_items": 60,
                    "recall_at_5": 0.7292,
                    "mrr": 0.5612,
                    "faithfulness": 0.85,
                    "refusal_accuracy": 0.90,
                    "tool_call_correct": 0.9167,
                    "latency_p50_s": 1.4,
                    "latency_p95_s": 3.8,
                },
            }
        ),
        encoding="utf-8",
    )
    sum_b.write_text(
        json.dumps(
            {
                "header": {
                    "git_sha": "abc1234",
                    "split": "dev",
                    "generator": "ollama/qwen2.5:7b-instruct",
                    "judge": "gemini/gemini-3.5-flash-lite",
                },
                "summary": {
                    "total_items": 60,
                    "recall_at_5": 0.7292,
                    "mrr": 0.5612,
                    "faithfulness": 0.75,
                    "refusal_accuracy": 0.85,
                    "tool_call_correct": 0.5833,
                    "latency_p50_s": 105.0,
                    "latency_p95_s": 145.0,
                },
            }
        ),
        encoding="utf-8",
    )
    analysis.write_text("## Nhận định\n- Điểm mẫu.\n", encoding="utf-8")

    rc_rep = main(
        [
            "--a",
            str(sum_a),
            "--b",
            str(sum_b),
            "--hardware-a",
            "Cloud API",
            "--hardware-b",
            "CPU-only 16 GB RAM",
            "--quantization-b",
            "Q4_K_M",
            "--cost-a",
            "0.0",
            "--cost-note-a",
            "Free tier",
            "--cost-b",
            "0.0",
            "--cost-note-b",
            "Local CPU",
            "--analysis-file",
            str(analysis),
            "--out",
            str(out_md),
        ]
    )
    assert rc_rep == 0
    written = out_md.read_text(encoding="utf-8")
    assert "gemini/gemini-3.5-flash-lite" in written
    assert "ollama/qwen2.5:7b-instruct" in written
    assert "CPU-only 16 GB RAM" in written
    assert "Q4_K_M" in written
    assert "## Nhận định" in written
