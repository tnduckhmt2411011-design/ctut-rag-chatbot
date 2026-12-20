import argparse
import json
import random
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from eval._io import load_jsonl
from eval.metrics import judge_agreement

DEFAULT_WATCHLIST_IDS: tuple[str, ...] = (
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


def _require_non_negative_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} phải là số nguyên >= 0.")
    return value


def _require_positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} phải là số nguyên >= 1.")
    return value


def _ensure_no_test_split(
    rows: Sequence[Mapping[str, Any]],
    allow_test_split: bool,
    *,
    label: str,
) -> None:
    if allow_test_split:
        return
    for row in rows:
        raw_split = row.get("split")
        if raw_split is not None and str(raw_split).strip().lower() == "test":
            raise ValueError(
                f"Không được phép dùng split='test' trong {label} "
                "(trừ khi truyền --allow-test-split)."
            )


def _index_by_unique_id(
    rows: Sequence[Mapping[str, Any]],
    *,
    label: str,
) -> dict[str, Mapping[str, Any]]:
    indexed: dict[str, Mapping[str, Any]] = {}
    for idx, row in enumerate(rows, start=1):
        raw_id = row.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise ValueError(f"Dòng #{idx} trong {label} thiếu id hợp lệ.")
        item_id = raw_id.strip()
        if item_id in indexed:
            raise ValueError(f"Phát hiện id trùng lặp {item_id!r} trong {label}.")
        indexed[item_id] = row
    return indexed


def _is_eligible_judged(row: Mapping[str, Any]) -> bool:
    return (not bool(row.get("refused", False))) and isinstance(row.get("faithful"), bool)


def select_audit_sample(
    scored_rows: Sequence[Mapping[str, Any]],
    *,
    sample_size: int = 40,
    seed: int = 42,
    must_include_ids: Sequence[str] = DEFAULT_WATCHLIST_IDS,
    min_calc: int = 8,
    allow_test_split: bool = False,
) -> list[dict[str, Any]]:
    """Select a deterministic, stratified blind-audit subset of judged non-refused rows."""
    _require_positive_int(sample_size, "sample_size")
    _require_non_negative_int(min_calc, "min_calc")
    _ensure_no_test_split(scored_rows, allow_test_split, label="scored_rows")

    eligible_by_id: dict[str, dict[str, Any]] = {}
    for row in scored_rows:
        if not _is_eligible_judged(row):
            continue
        raw_id = row.get("id")
        if isinstance(raw_id, str) and raw_id.strip():
            item_id = raw_id.strip()
            if item_id in eligible_by_id:
                raise ValueError(f"Phát hiện id trùng lặp {item_id!r} trong scored_rows.")
            eligible_by_id[item_id] = dict(row)

    ordered_must_ids: list[str] = []
    seen_must: set[str] = set()
    for raw_id in must_include_ids:
        item_id = str(raw_id).strip()
        if item_id and item_id not in seen_must:
            seen_must.add(item_id)
            ordered_must_ids.append(item_id)

    mandatory = [eligible_by_id[iid] for iid in ordered_must_ids if iid in eligible_by_id]
    if len(mandatory) > sample_size:
        raise ValueError(
            f"Số câu bắt buộc must_include ({len(mandatory)}) vượt quá sample_size ({sample_size})."
        )

    rng = random.Random(seed)
    all_eligible = list(eligible_by_id.values())
    if len(all_eligible) <= sample_size:
        ordered = list(all_eligible)
        rng.shuffle(ordered)
        return ordered

    selected: list[dict[str, Any]] = list(mandatory)
    selected_ids = {str(r["id"]).strip() for r in selected}
    remaining_budget = sample_size - len(selected)

    mandatory_calc = sum(1 for r in mandatory if str(r.get("category", "")) == "calc")
    needed_calc = max(0, min(min_calc - mandatory_calc, remaining_budget))

    pool_by_cat: dict[str, list[dict[str, Any]]] = {}
    for row in sorted(all_eligible, key=lambda r: str(r["id"])):
        rid = str(row["id"]).strip()
        if rid in selected_ids:
            continue
        cat = str(row.get("category", "policy"))
        pool_by_cat.setdefault(cat, []).append(row)
    for bucket in pool_by_cat.values():
        rng.shuffle(bucket)

    if needed_calc > 0 and pool_by_cat.get("calc"):
        calc_take = pool_by_cat["calc"][:needed_calc]
        selected.extend(calc_take)
        pool_by_cat["calc"] = pool_by_cat["calc"][len(calc_take) :]
        remaining_budget -= len(calc_take)

    if remaining_budget > 0:
        non_empty = {cat: items for cat, items in pool_by_cat.items() if items}
        total_left = sum(len(items) for items in non_empty.values())
        if total_left > 0:
            raw_alloc: dict[str, int] = {}
            remainders: list[tuple[float, str]] = []
            allocated = 0
            for cat in sorted(non_empty.keys()):
                exact = (len(non_empty[cat]) / total_left) * remaining_budget
                base = min(len(non_empty[cat]), int(exact))
                raw_alloc[cat] = base
                allocated += base
                remainders.append((exact - base, cat))

            leftover = remaining_budget - allocated
            remainders.sort(key=lambda pair: (-pair[0], pair[1]))
            while leftover > 0:
                progressed = False
                for _, cat in remainders:
                    if leftover <= 0:
                        break
                    if raw_alloc[cat] < len(non_empty[cat]):
                        raw_alloc[cat] += 1
                        leftover -= 1
                        progressed = True
                if not progressed:
                    break

            for cat in sorted(raw_alloc.keys()):
                take = raw_alloc[cat]
                if take > 0:
                    selected.extend(non_empty[cat][:take])

    rng.shuffle(selected)
    return selected


def _format_blind_markdown(blind_rows: Sequence[Mapping[str, Any]]) -> str:
    lines = [
        "# Phiếu Kiểm toán Chấm tay Mù (`Faithfulness`)",
        "",
        "- Điền `manual_faithful` (`true` / `false`) trong tệp JSONL tương ứng.",
        "- Phiếu này **không chứa** nhãn tự động của LLM-judge.",
        "",
    ]
    for idx, row in enumerate(blind_rows, start=1):
        lines.extend(
            [
                f"## {idx}. `{row['id']}` (`{row['category']}`)",
                "",
            ]
        )
        history = row.get("history") or []
        if history:
            lines.append("**Lịch sử hội thoại:**")
            for msg in history:
                role = "Sinh viên" if msg.get("role") == "user" else "Trợ lý"
                lines.append(f"- *{role}:* {msg.get('content', '')}")
            lines.append("")
        lines.append(f"**Câu hỏi:** {row.get('question', '')}")
        lines.append("")
        contexts = row.get("contexts") or []
        if contexts:
            lines.append("**Ngữ cảnh được cung cấp:**")
            for c_idx, ctx in enumerate(contexts, start=1):
                lines.append(f"[{c_idx}] {ctx}")
                lines.append("")
        tool_outputs = row.get("tool_outputs") or []
        if tool_outputs:
            tool_json = json.dumps(tool_outputs, ensure_ascii=False, sort_keys=True, indent=2)
            lines.extend(
                [
                    "**Kết quả công cụ hệ thống:**",
                    "```json",
                    tool_json,
                    "```",
                    "",
                ]
            )
        lines.extend(
            [
                "**Câu trả lời cần chấm:**",
                str(row.get("answer", "")),
                "",
                "- `manual_faithful`: `____` (`true` / `false`)",
                "- `notes`: ",
                "",
                "---",
                "",
            ]
        )
    return "\n".join(lines)


def export_blind_audit(
    scored_items_path: Path,
    out_jsonl: Path,
    *,
    out_md: Path | None = None,
    sample_size: int = 40,
    seed: int = 42,
    must_include_ids: Sequence[str] = DEFAULT_WATCHLIST_IDS,
    allow_test_split: bool = False,
) -> dict[str, Any]:
    """Export stratified blind-audit JSONL (and optional Markdown sheet) without judge labels."""
    scored_rows = load_jsonl(scored_items_path)
    selected = select_audit_sample(
        scored_rows,
        sample_size=sample_size,
        seed=seed,
        must_include_ids=must_include_ids,
        allow_test_split=allow_test_split,
    )
    selected_ids = {str(r["id"]).strip() for r in selected}
    skipped_watchlist_ids = [
        str(wid).strip()
        for wid in must_include_ids
        if str(wid).strip() and str(wid).strip() not in selected_ids
    ]

    blind_rows: list[dict[str, Any]] = []
    by_category: dict[str, int] = {}
    for row in selected:
        cat = str(row.get("category", "policy"))
        by_category[cat] = by_category.get(cat, 0) + 1
        blind_rows.append(
            {
                "id": row["id"],
                "split": row.get("split"),
                "category": cat,
                "question": row.get("question", ""),
                "history": row.get("history") or [],
                "contexts": row.get("contexts") or [],
                "tool_outputs": row.get("tool_outputs") or [],
                "answer": row.get("answer", ""),
                "manual_faithful": None,
                "notes": "",
            }
        )

    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with out_jsonl.open("w", encoding="utf-8", newline="\n") as handle:
        for row in blind_rows:
            handle.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")

    if out_md is not None:
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(_format_blind_markdown(blind_rows), encoding="utf-8", newline="\n")

    return {
        "actual_sample_size": len(blind_rows),
        "by_category": dict(sorted(by_category.items())),
        "skipped_watchlist_ids": skipped_watchlist_ids,
    }


def _compute_cohens_kappa(tp: int, fp: int, fn: int, tn: int) -> float:
    total = tp + fp + fn + tn
    if total == 0:
        return 0.0
    p_o = (tp + tn) / total
    p_manual_true = (tp + fn) / total
    p_auto_true = (tp + fp) / total
    p_e = (p_manual_true * p_auto_true) + ((1.0 - p_manual_true) * (1.0 - p_auto_true))
    if abs(1.0 - p_e) <= 1e-12:
        return 1.0 if abs(1.0 - p_o) <= 1e-12 else 0.0
    return (p_o - p_e) / (1.0 - p_e)


def _format_audit_report(summary: Mapping[str, Any]) -> str:
    lines = [
        "# Báo cáo Kiểm toán `judge_agreement` (Chấm tay Mù)",
        "",
        f"- **Tổng mẫu:** `{summary['total']}`",
        f"- **`judge_agreement(manual, auto)`:** **{summary['judge_agreement'] * 100:.2f}%**",
        f"- **Cohen's kappa:** `{summary['cohens_kappa']:.4f}`",
        f"- **Faithfulness chấm tay:** `{summary['manual_faithfulness'] * 100:.2f}%`",
        f"- **Faithfulness judge tự động:** `{summary['auto_faithfulness'] * 100:.2f}%`",
        (
            f"- **Ma trận nhầm lẫn (`manual`=chuẩn, `auto`=dự đoán):** "
            f"`TP={summary['tp']}`, `FP={summary['fp']}`, "
            f"`FN={summary['fn']}`, `TN={summary['tn']}`"
        ),
        "",
        "## Theo nhóm câu hỏi (`category`)",
        "",
        "| Nhóm | Số câu | Đồng thuận |",
        "|---|---:|---:|",
    ]
    for cat, stats in sorted(summary["by_category"].items()):
        lines.append(f"| `{cat}` | {stats['count']} | {stats['agreement'] * 100:.2f}% |")
    if summary["disagreement_ids"]:
        lines.extend(
            [
                "",
                "## Các mẫu bất đồng",
                ", ".join(f"`{iid}`" for iid in summary["disagreement_ids"]),
            ]
        )
    lines.append("")
    return "\n".join(lines)


def score_blind_audit(
    manual_jsonl: Path,
    scored_items_path: Path,
    *,
    out_report: Path | None = None,
    out_json: Path | None = None,
    allow_test_split: bool = False,
) -> dict[str, Any]:
    """Compare completed blind human labels against automated judge labels."""
    manual_rows = load_jsonl(manual_jsonl)
    auto_rows = load_jsonl(scored_items_path)
    _ensure_no_test_split(manual_rows, allow_test_split, label=str(manual_jsonl))
    _ensure_no_test_split(auto_rows, allow_test_split, label=str(scored_items_path))

    if not manual_rows:
        raise ValueError(f"Tệp chấm tay {manual_jsonl} rỗng.")

    manual_by_id = _index_by_unique_id(manual_rows, label=str(manual_jsonl))
    auto_by_id = _index_by_unique_id(auto_rows, label=str(scored_items_path))

    manual_labels: list[bool] = []
    auto_labels: list[bool] = []
    tp = fp = fn = tn = 0
    disagreement_ids: list[str] = []
    cat_pairs: dict[str, list[tuple[bool, bool]]] = {}

    for item_id, m_row in manual_by_id.items():
        if item_id not in auto_by_id:
            raise ValueError(f"id {item_id!r} không tồn tại trong {scored_items_path}.")
        m_val = m_row.get("manual_faithful")
        if not isinstance(m_val, bool):
            raise ValueError(
                f"manual_faithful không hợp lệ tại id={item_id!r}: {m_val!r} (phải là bool)."
            )
        a_row = auto_by_id[item_id]
        if bool(a_row.get("refused", False)) or not isinstance(a_row.get("faithful"), bool):
            raise ValueError(
                f"Dòng đối ứng id={item_id!r} bị từ chối hoặc chưa được judge chấm."
            )
        a_val = bool(a_row["faithful"])
        manual_labels.append(m_val)
        auto_labels.append(a_val)
        if m_val and a_val:
            tp += 1
        elif (not m_val) and a_val:
            fp += 1
        elif m_val and (not a_val):
            fn += 1
        else:
            tn += 1
        if m_val != a_val:
            disagreement_ids.append(item_id)
        cat = str(a_row.get("category", m_row.get("category", "policy")))
        cat_pairs.setdefault(cat, []).append((m_val, a_val))

    total = len(manual_labels)
    by_category = {
        cat: {
            "count": len(pairs),
            "agreement": judge_agreement([p[0] for p in pairs], [p[1] for p in pairs]),
        }
        for cat, pairs in sorted(cat_pairs.items())
    }
    summary: dict[str, Any] = {
        "total": total,
        "judge_agreement": judge_agreement(manual_labels, auto_labels),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "cohens_kappa": _compute_cohens_kappa(tp, fp, fn, tn),
        "manual_faithfulness": sum(1 for x in manual_labels if x) / total,
        "auto_faithfulness": sum(1 for x in auto_labels if x) / total,
        "by_category": by_category,
        "disagreement_ids": disagreement_ids,
    }

    if out_json is not None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        with out_json.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(summary, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")

    if out_report is not None:
        out_report.parent.mkdir(parents=True, exist_ok=True)
        out_report.write_text(_format_audit_report(summary), encoding="utf-8", newline="\n")

    return summary


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Blind human audit tool for judge_agreement")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--export", action="store_true")
    mode.add_argument("--score", action="store_true")
    parser.add_argument("--scored-items", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--out-md", type=Path)
    parser.add_argument("--manual", type=Path)
    parser.add_argument("--out-report", type=Path)
    parser.add_argument("--out-json", type=Path)
    parser.add_argument("--sample-size", type=int, default=40)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--allow-test-split", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    if args.export:
        if args.out is None:
            parser.error("--export yêu cầu --out.")
        meta = export_blind_audit(
            args.scored_items,
            args.out,
            out_md=args.out_md,
            sample_size=args.sample_size,
            seed=args.seed,
            allow_test_split=args.allow_test_split,
        )
        print(
            f"[judge_audit] exported={meta['actual_sample_size']} "
            f"skipped_watchlist={meta['skipped_watchlist_ids']}"
        )
        return 0

    if args.manual is None:
        parser.error("--score yêu cầu --manual.")
    summary = score_blind_audit(
        args.manual,
        args.scored_items,
        out_report=args.out_report,
        out_json=args.out_json,
        allow_test_split=args.allow_test_split,
    )
    print(
        f"[judge_audit] total={summary['total']} "
        f"agreement={summary['judge_agreement']:.4f} "
        f"kappa={summary['cohens_kappa']:.4f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
