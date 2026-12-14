import argparse
import json
import math
import random
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from eval._io import load_jsonl

_DASH = "–"


def _clean_str(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return None


def _collapse_ws(text: str) -> str:
    return " ".join(text.splitlines()).strip()


def _escape_cell(text: str) -> str:
    cleaned = _collapse_ws(text.replace("|", "\\|"))
    return cleaned or _DASH


def _as_finite_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    val = float(value)
    return val if math.isfinite(val) else None


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _pick_first(sources: Sequence[Mapping[str, Any]], *keys: str) -> Any:
    for key in keys:
        for src in sources:
            if key in src and src[key] is not None:
                return src[key]
    return None


def _pick_str(sources: Sequence[Mapping[str, Any]], *keys: str) -> str | None:
    for key in keys:
        for src in sources:
            cleaned = _clean_str(src.get(key))
            if cleaned is not None:
                return cleaned
    return None


def _normalize_report_payload(payload: Mapping[str, Any], default_name: str) -> dict[str, Any]:
    raw_header = payload.get("header")
    raw_summary = payload.get("summary")
    header = raw_header if isinstance(raw_header, Mapping) else {}
    summary = raw_summary if isinstance(raw_summary, Mapping) else {}
    # Cho phép payload phẳng hoặc payload lồng {"header", "summary"} từ --summary-out.
    sources: list[Mapping[str, Any]] = [payload, summary, header]

    top_k = _as_int(_pick_first(sources, "top_k"))
    recall_raw = _pick_first(sources, "recall_at_5")
    if recall_raw is None and top_k in (None, 5):
        recall_raw = _pick_first(sources, "recall_at_k")

    raw_by_cat = _pick_first(sources, "by_category")
    by_category = raw_by_cat if isinstance(raw_by_cat, Mapping) else None

    return {
        "model_id": _pick_str(sources, "model_id", "generator") or default_name,
        "judge": _pick_str(sources, "judge"),
        "split": _pick_str(sources, "split"),
        "git_sha": _pick_str(sources, "git_sha"),
        "hardware": _pick_str(sources, "hardware", "hardware_note"),
        "quantization": _pick_str(sources, "quantization"),
        "cost_note": _pick_str(sources, "cost_note"),
        "top_k": top_k,
        "total_items": _as_int(_pick_first(sources, "total_items")),
        "recall_at_5": _as_finite_float(recall_raw),
        "mrr": _as_finite_float(_pick_first(sources, "mrr")),
        "faithfulness": _as_finite_float(_pick_first(sources, "faithfulness")),
        "faithful_count": _as_int(_pick_first(sources, "faithful_count")),
        "judged_count": _as_int(_pick_first(sources, "judged_count")),
        "refusal_accuracy": _as_finite_float(_pick_first(sources, "refusal_accuracy")),
        "tool_call_correct": _as_finite_float(_pick_first(sources, "tool_call_correct")),
        "latency_avg_s": _as_finite_float(_pick_first(sources, "latency_avg_s")),
        "latency_p50_s": _as_finite_float(_pick_first(sources, "latency_p50_s")),
        "latency_p95_s": _as_finite_float(_pick_first(sources, "latency_p95_s")),
        "estimated_cost_usd": _as_finite_float(_pick_first(sources, "estimated_cost_usd")),
        "input_tokens": _as_int(_pick_first(sources, "input_tokens")),
        "output_tokens": _as_int(_pick_first(sources, "output_tokens")),
        "thinking_tokens": _as_int(_pick_first(sources, "thinking_tokens")),
        "by_category": by_category,
    }


def _fmt_pct(value: float | None, decimals: int = 2) -> str:
    if value is None:
        return _DASH
    return f"{value * 100:.{decimals}f}%"


def _fmt_float(value: float | None, decimals: int = 4, suffix: str = "") -> str:
    if value is None:
        return _DASH
    return f"{value:.{decimals}f}{suffix}"


def _fmt_int(value: int | None) -> str:
    if value is None:
        return _DASH
    return f"{value:,}"


def _fmt_faithfulness(norm: Mapping[str, Any]) -> str:
    pct = _fmt_pct(norm["faithfulness"], 2)
    if pct == _DASH:
        return _DASH
    fc = norm["faithful_count"]
    jc = norm["judged_count"]
    if isinstance(fc, int) and isinstance(jc, int) and jc > 0:
        return f"{pct} ({fc}/{jc})"
    return pct


def _fmt_cost(value: float | None, note: str | None) -> str:
    if value is None or value < 0:
        return _DASH
    amount = "$0.00" if value == 0.0 else f"${value:.4f}"
    if note:
        return f"{amount} ({_escape_cell(note)})"
    return amount


def _format_hardware_desc(norm: Mapping[str, Any]) -> str:
    hw = _collapse_ws(norm["hardware"]) if norm["hardware"] else ""
    quant = _collapse_ws(norm["quantization"]) if norm["quantization"] else ""
    parts: list[str] = []
    if hw:
        parts.append(hw)
    if quant and (not hw or quant.lower() not in hw.lower()):
        parts.append(f"quantization: {quant}")
    return "; ".join(parts) if parts else _DASH


def _format_pair_meta(val_a: Any, val_b: Any) -> str | None:
    if val_a is not None and val_b is not None:
        return str(val_a) if val_a == val_b else f"{val_a} vs {val_b}"
    if val_a is not None:
        return str(val_a)
    if val_b is not None:
        return str(val_b)
    return None


def _resolve_recall_label(top_k_a: int | None, top_k_b: int | None) -> str:
    if top_k_a is not None and top_k_b is not None:
        return f"Recall@{top_k_a}" if top_k_a == top_k_b else "Recall@k"
    resolved = top_k_a if top_k_a is not None else top_k_b
    return f"Recall@{resolved}" if resolved is not None else "Recall@5"


def compare_reports(a: Mapping[str, Any], b: Mapping[str, Any]) -> str:
    """Format a Markdown comparison report between two evaluated model runs."""
    if not isinstance(a, Mapping) or not isinstance(b, Mapping):
        raise ValueError("Tham số a và b phải là Mapping/dict.")

    norm_a = _normalize_report_payload(a, "Model A")
    norm_b = _normalize_report_payload(b, "Model B")
    label_a = _escape_cell(norm_a["model_id"])
    label_b = _escape_cell(norm_b["model_id"])

    split = _format_pair_meta(norm_a["split"], norm_b["split"])
    git_sha = _format_pair_meta(norm_a["git_sha"], norm_b["git_sha"])
    total_items = _format_pair_meta(norm_a["total_items"], norm_b["total_items"])

    lines = [
        f"# So sánh Mô hình API vs Local ({label_a} vs {label_b})",
        "",
        "## Thông tin đối sánh & Phần cứng",
        f"- **Model A (API / đối chiếu):** `{label_a}`"
        + (f" *(Judge: `{_escape_cell(norm_a['judge'])}`)*" if norm_a["judge"] else ""),
        f"- **Model B (Local / đối chứng):** `{label_b}`"
        + (f" *(Judge: `{_escape_cell(norm_b['judge'])}`)*" if norm_b["judge"] else ""),
        f"- **Phần cứng Model A:** {_format_hardware_desc(norm_a)}",
        f"- **Phần cứng Model B:** {_format_hardware_desc(norm_b)}",
    ]
    if split:
        lines.append(f"- **Tập đánh giá (`split`):** `{_escape_cell(split)}`")
    if total_items is not None:
        lines.append(f"- **Số câu đánh giá:** `{total_items}`")
    if git_sha:
        lines.append(f"- **git_sha:** `{_escape_cell(git_sha)}`")

    lines.extend(
        [
            "",
            "> [!NOTE]",
            "> **Lưu ý độ trễ:** Latency giữa API từ xa và model chạy cục bộ trên CPU "
            "**không so sánh trực tiếp** (khác hạ tầng suy luận đám mây vs CPU cục bộ và độ trễ "
            "mạng RTT).",
            "",
            "## Bảng đối sánh chỉ số chính",
            "",
            f"| Chỉ số | {label_a} | {label_b} | Ghi chú |",
            "|---|---:|---:|---|",
            (
                f"| Recall@5 | {_fmt_pct(norm_a['recall_at_5'])} | "
                f"{_fmt_pct(norm_b['recall_at_5'])} | Chung (cùng tập ngữ cảnh truy xuất) |"
            ),
            (
                f"| MRR | {_fmt_float(norm_a['mrr'], 4)} | "
                f"{_fmt_float(norm_b['mrr'], 4)} | Chung (cùng tập ngữ cảnh truy xuất) |"
            ),
            (
                f"| Faithfulness | {_fmt_faithfulness(norm_a)} | "
                f"{_fmt_faithfulness(norm_b)} | Chấm chéo bằng mô hình khác backend sinh |"
            ),
            (
                f"| Refusal Accuracy | {_fmt_pct(norm_a['refusal_accuracy'])} | "
                f"{_fmt_pct(norm_b['refusal_accuracy'])} | Tỷ lệ từ chối đúng trên toàn mẫu |"
            ),
            (
                f"| Tool Call Correct | {_fmt_pct(norm_a['tool_call_correct'])} | "
                f"{_fmt_pct(norm_b['tool_call_correct'])} | Độ chính xác gọi công cụ nhóm calc |"
            ),
            (
                f"| Latency p50 | {_fmt_float(norm_a['latency_p50_s'], 3, 's')} | "
                f"{_fmt_float(norm_b['latency_p50_s'], 3, 's')} | "
                "Không so trực tiếp (API từ xa vs CPU cục bộ) |"
            ),
            (
                f"| Latency p95 | {_fmt_float(norm_a['latency_p95_s'], 3, 's')} | "
                f"{_fmt_float(norm_b['latency_p95_s'], 3, 's')} | "
                "Không so trực tiếp (API từ xa vs CPU cục bộ) |"
            ),
            (
                f"| Chi phí ước tính | "
                f"{_fmt_cost(norm_a['estimated_cost_usd'], norm_a['cost_note'])} | "
                f"{_fmt_cost(norm_b['estimated_cost_usd'], norm_b['cost_note'])} | "
                "Ước tính chi phí API / tự vận hành cục bộ |"
            ),
        ]
    )

    has_extra_stats = any(
        norm[key] is not None
        for norm in (norm_a, norm_b)
        for key in ("latency_avg_s", "input_tokens", "output_tokens", "thinking_tokens")
    )
    if has_extra_stats:
        lines.extend(
            [
                "",
                "## Thống kê bổ sung (độ trễ trung bình & token)",
                "",
                f"| Chỉ số | {label_a} | {label_b} |",
                "|---|---:|---:|",
                (
                    f"| Latency trung bình | {_fmt_float(norm_a['latency_avg_s'], 3, 's')} | "
                    f"{_fmt_float(norm_b['latency_avg_s'], 3, 's')} |"
                ),
                (
                    f"| Input tokens | {_fmt_int(norm_a['input_tokens'])} | "
                    f"{_fmt_int(norm_b['input_tokens'])} |"
                ),
                (
                    f"| Output tokens | {_fmt_int(norm_a['output_tokens'])} | "
                    f"{_fmt_int(norm_b['output_tokens'])} |"
                ),
                (
                    f"| Thinking tokens | {_fmt_int(norm_a['thinking_tokens'])} | "
                    f"{_fmt_int(norm_b['thinking_tokens'])} |"
                ),
            ]
        )

    cat_a = norm_a["by_category"] or {}
    cat_b = norm_b["by_category"] or {}
    if cat_a or cat_b:
        recall_label = _resolve_recall_label(norm_a["top_k"], norm_b["top_k"])
        lines.extend(
            [
                "",
                "## Chi tiết theo nhóm câu hỏi (`category`)",
                "",
                (
                    f"| Nhóm | Số câu | {recall_label} (chung) | Faithfulness ({label_a}) | "
                    f"Faithfulness ({label_b}) | Từ chối ({label_a}) | Từ chối ({label_b}) |"
                ),
                "|---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for cat in sorted(set(cat_a.keys()) | set(cat_b.keys())):
            ba = cat_a.get(cat) if isinstance(cat_a.get(cat), Mapping) else {}
            bb = cat_b.get(cat) if isinstance(cat_b.get(cat), Mapping) else {}
            count = _as_int(ba.get("count"))
            if count is None:
                count = _as_int(bb.get("count"))
            recall = _as_finite_float(ba.get("recall"))
            if recall is None:
                recall = _as_finite_float(bb.get("recall"))
            faith_a = _as_finite_float(ba.get("faithfulness"))
            faith_b = _as_finite_float(bb.get("faithfulness"))
            ref_a = _as_int(ba.get("refused"))
            ref_b = _as_int(bb.get("refused"))
            lines.append(
                f"| `{_escape_cell(str(cat))}` | "
                f"{str(count) if count is not None else _DASH} | "
                f"{_fmt_pct(recall, 1)} | "
                f"{_fmt_pct(faith_a, 1)} | "
                f"{_fmt_pct(faith_b, 1)} | "
                f"{str(ref_a) if ref_a is not None else _DASH} | "
                f"{str(ref_b) if ref_b is not None else _DASH} |"
            )

    lines.append("")
    return "\n".join(lines)


def select_stratified_subset(
    rows: Sequence[Mapping[str, Any]],
    *,
    limit: int = 60,
    seed: int = 42,
    include_categories: Sequence[str] = ("calc",),
    allow_test_split: bool = False,
) -> list[dict[str, Any]]:
    """Deterministically sample a stratified subset keeping all ``include_categories``."""
    if not allow_test_split and any(row.get("split") == "test" for row in rows):
        raise ValueError("Không được phép chọn tập con từ split='test' trước Task 17.")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit phải là số nguyên >= 1.")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed phải là số nguyên.")

    if len(rows) <= limit:
        return [dict(row) for row in rows]

    include_set = {str(cat).strip() for cat in include_categories if str(cat).strip()}
    mandatory: list[tuple[int, dict[str, Any]]] = []
    optional_by_cat: dict[str, list[tuple[int, dict[str, Any]]]] = {}

    for idx, row in enumerate(rows):
        cat = str(row.get("category") or "")
        copied = dict(row)
        if cat in include_set:
            mandatory.append((idx, copied))
        else:
            optional_by_cat.setdefault(cat, []).append((idx, copied))

    if len(mandatory) > limit:
        included = ", ".join(sorted(include_set))
        raise ValueError(
            f"Số câu bắt buộc ({included}) = {len(mandatory)} vượt quá limit={limit}."
        )

    remaining_budget = limit - len(mandatory)
    total_optional = sum(len(items) for items in optional_by_cat.values())
    alloc: dict[str, int] = {}

    if remaining_budget > 0 and total_optional > 0:
        for cat, items in optional_by_cat.items():
            alloc[cat] = min(len(items), (remaining_budget * len(items)) // total_optional)

        # Phân bổ phần dư theo phương pháp số dư lớn nhất (số nguyên thuần, bất biến thứ tự).
        while sum(alloc.values()) < remaining_budget:
            eligible = [c for c, items in optional_by_cat.items() if alloc[c] < len(items)]
            if not eligible:
                break
            best_cat = min(
                eligible,
                key=lambda c: (
                    -((remaining_budget * len(optional_by_cat[c])) - alloc[c] * total_optional),
                    c,
                ),
            )
            alloc[best_cat] += 1

    rng = random.Random(seed)
    selected: list[tuple[int, dict[str, Any]]] = list(mandatory)
    for cat in sorted(optional_by_cat):
        take = alloc.get(cat, 0)
        if take <= 0:
            continue
        ordered = sorted(
            optional_by_cat[cat],
            key=lambda item: (str(item[1].get("id", "")), item[0]),
        )
        selected.extend(rng.sample(ordered, take))

    selected.sort(key=lambda item: item[0])
    return [row for _, row in selected]


def _load_json_mapping(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Không tìm thấy file JSON: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON không hợp lệ tại {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"File JSON {path} phải là JSON object.")
    return data


def _apply_cli_overrides(
    data: dict[str, Any],
    *,
    hardware: str | None,
    quantization: str | None,
    cost: float | None,
    cost_note: str | None,
) -> dict[str, Any]:
    merged = dict(data)
    if hardware is not None:
        merged["hardware"] = hardware
    if quantization is not None:
        merged["quantization"] = quantization
    if cost is not None:
        merged["estimated_cost_usd"] = cost
    if cost_note is not None:
        merged["cost_note"] = cost_note
    return merged


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Subset selector and cross-model comparison report generator",
    )
    parser.add_argument("--subset-in", type=Path)
    parser.add_argument("--subset-out", type=Path)
    parser.add_argument("--limit", type=int, default=60)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--include-category", action="append", dest="include_categories")
    parser.add_argument("--allow-test-split", action="store_true")

    parser.add_argument("--a", type=Path)
    parser.add_argument("--b", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--hardware-a")
    parser.add_argument("--hardware-b")
    parser.add_argument("--quantization-a")
    parser.add_argument("--quantization-b")
    parser.add_argument("--cost-a", type=float)
    parser.add_argument("--cost-b", type=float)
    parser.add_argument("--cost-note-a")
    parser.add_argument("--cost-note-b")
    parser.add_argument("--analysis-file", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    subset_mode = args.subset_in is not None or args.subset_out is not None
    report_mode = args.a is not None or args.b is not None or args.out is not None
    if subset_mode and report_mode:
        parser.error("Không được dùng đồng thời cờ lọc tập con (--subset-*) và so sánh (--a/--b).")

    if subset_mode:
        if args.subset_in is None or args.subset_out is None:
            parser.error("Chế độ lọc tập con yêu cầu cả --subset-in và --subset-out.")
        rows = load_jsonl(args.subset_in)
        include_cats = tuple(args.include_categories or ["calc"])
        subset = select_stratified_subset(
            rows,
            limit=args.limit,
            seed=args.seed,
            include_categories=include_cats,
            allow_test_split=args.allow_test_split,
        )
        args.subset_out.parent.mkdir(parents=True, exist_ok=True)
        with args.subset_out.open("w", encoding="utf-8", newline="\n") as handle:
            for row in subset:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        counts = dict(sorted(Counter(str(r.get("category") or "") for r in subset).items()))
        print(f"[compare] wrote {len(subset)} subset items to {args.subset_out} (cats={counts})")
        return 0

    if args.a is None or args.b is None or args.out is None:
        parser.error("Chế độ so sánh báo cáo yêu cầu --a, --b và --out.")

    for flag, cost_val in (("--cost-a", args.cost_a), ("--cost-b", args.cost_b)):
        if cost_val is not None and (not math.isfinite(cost_val) or cost_val < 0):
            parser.error(f"{flag} phải là số hữu hạn >= 0.")

    data_a = _apply_cli_overrides(
        _load_json_mapping(args.a),
        hardware=args.hardware_a,
        quantization=args.quantization_a,
        cost=args.cost_a,
        cost_note=args.cost_note_a,
    )
    data_b = _apply_cli_overrides(
        _load_json_mapping(args.b),
        hardware=args.hardware_b,
        quantization=args.quantization_b,
        cost=args.cost_b,
        cost_note=args.cost_note_b,
    )
    if not args.allow_test_split:
        norm_a = _normalize_report_payload(data_a, "Model A")
        norm_b = _normalize_report_payload(data_b, "Model B")
        if "test" in (norm_a["split"], norm_b["split"]):
            raise ValueError(
                "Không được phép xuất báo cáo trên split='test' trước Task 17 "
                "(trừ khi truyền --allow-test-split)."
            )

    markdown = compare_reports(data_a, data_b)
    if args.analysis_file is not None:
        if not args.analysis_file.is_file():
            raise FileNotFoundError(f"Không tìm thấy file phân tích: {args.analysis_file}")
        extra = args.analysis_file.read_text(encoding="utf-8").strip()
        if extra:
            markdown = f"{markdown.rstrip()}\n\n{extra}\n"

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(markdown)
    print(f"[compare] wrote comparison report to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
