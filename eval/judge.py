import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from ctut_rag.llm.base import LLMClient, Message

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)
_TRUNCATION_SUFFIX = "...[truncated]"

FAITHFULNESS_SYSTEM_PROMPT = (
    "Bạn là giám khảo đánh giá tính trung thực (faithfulness) của hệ thống hỏi đáp quy chế CTUT.\n"
    "Nhiệm vụ: Kiểm tra xem câu trả lời có được hậu thuẫn hoàn toàn bởi các đoạn ngữ cảnh "
    "(bao gồm phần tiêu đề siêu dữ liệu như tên văn bản, Điều/Khoản, Trang, ngày Ban hành, "
    "khóa Áp dụng, Loại, Lưu ý và nội dung từng đoạn [1], [2]...) và kết quả công cụ hệ thống "
    "(nếu có) hay không.\n"
    "Quy tắc:\n"
    "- Trả về faithful = true nếu mọi khẳng định, con số, điều khoản, khóa áp dụng và hướng dẫn "
    "trong câu trả lời đều có căn cứ trực tiếp trong các đoạn ngữ cảnh.\n"
    "- Với 'Kết quả công cụ hệ thống' (JSON từ công cụ Python tất định): các con số, xếp loại "
    "và kết quả đủ/không đủ điều kiện khớp với kết quả công cụ được xem là có căn cứ "
    "(faithful = true), với điều kiện tham số gọi công cụ khớp đúng dữ liệu trong "
    "'Câu hỏi của sinh viên' / 'Lịch sử hội thoại trước đó', câu trả lời không mâu thuẫn hoặc "
    "tự sửa kết quả công cụ, và không tự bịa số liệu khi công cụ trả {\"error\": ...} mà không "
    "có lượt gọi công cụ hợp lệ kế tiếp tự sửa thành công.\n"
    "- Trả về faithful = true nếu cả ngữ cảnh lẫn kết quả công cụ thực sự không chứa thông tin "
    "được hỏi (theo 'Câu hỏi của sinh viên' và 'Lịch sử hội thoại trước đó' nếu có) và câu trả "
    "lời từ chối trung thực (ví dụ: nêu rõ chưa có đủ thông tin trong tài liệu hiện tại) mà "
    "không bịa đặt thêm quy chế, đường dẫn hay mức điểm ngoài ngữ cảnh.\n"
    "- Trả về faithful = false nếu câu trả lời bịa đặt chi tiết không có trong ngữ cảnh/công cụ, "
    "gán nhầm điều khoản/khóa áp dụng giữa các văn bản, mâu thuẫn với ngữ cảnh hoặc kết quả công "
    "cụ, hoặc tự suy đoán quy chế/con số/xếp loại.\n"
    "- Chỉ trả về DUY NHẤT một JSON object đúng định dạng: "
    '{"faithful": true} hoặc {"faithful": false}.'
)


def _require_positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} phải là số nguyên >= 1.")
    return value


def _truncate_safe(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    if limit <= len(_TRUNCATION_SUFFIX):
        return text[:limit]
    return text[: limit - len(_TRUNCATION_SUFFIX)] + _TRUNCATION_SUFFIX


def _canonicalize_json(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(k): _canonicalize_json(v)
            for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_canonicalize_json(v) for v in value]
    return value


def _format_tool_outputs(
    tool_outputs: Sequence[Mapping[str, Any]] | None,
    max_tool_chars: int,
) -> str:
    if tool_outputs is None:
        return ""
    if isinstance(tool_outputs, (str, bytes)) or not isinstance(tool_outputs, Sequence):
        raise ValueError("tool_outputs phải là chuỗi danh sách Mapping hoặc None.")
    if not tool_outputs:
        return ""
    normalized: list[dict[str, Any]] = []
    for item in tool_outputs:
        if not isinstance(item, Mapping):
            raise ValueError("Mỗi phần tử trong tool_outputs phải là Mapping.")
        normalized.append(_canonicalize_json(item))
    serialized = json.dumps(
        normalized,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return _truncate_safe(serialized, max_tool_chars)


def _format_history(
    history: Sequence[Mapping[str, Any]] | None,
    max_history_chars: int,
) -> str:
    if history is None:
        return ""
    if isinstance(history, (str, bytes)) or not isinstance(history, Sequence):
        raise ValueError("history phải là chuỗi danh sách Mapping hoặc None.")
    if not history:
        return ""
    lines: list[str] = []
    for item in history:
        if not isinstance(item, Mapping):
            raise ValueError("Mỗi phần tử trong history phải là Mapping.")
        role = item.get("role")
        content = item.get("content")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            speaker = "Sinh viên" if role == "user" else "Trợ lý"
            lines.append(f"{speaker}: {content.strip()}")
    if not lines:
        return ""
    return _truncate_safe("\n".join(lines), max_history_chars)


def parse_faithfulness_json(text: str) -> bool:
    """Parse ``{"faithful": bool}`` from raw or fenced judge model output."""
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("Phản hồi judge rỗng.")

    candidates = [cleaned]
    fence_match = _FENCE_RE.search(cleaned)
    if fence_match is not None:
        candidates.insert(0, fence_match.group(1).strip())

    decoder = json.JSONDecoder()
    for candidate in candidates:
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict) and isinstance(obj.get("faithful"), bool):
                return obj["faithful"]
        except json.JSONDecodeError:
            pass

        for idx, ch in enumerate(candidate):
            if ch != "{":
                continue
            try:
                obj, _ = decoder.raw_decode(candidate[idx:])
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and isinstance(obj.get("faithful"), bool):
                return obj["faithful"]

    raise ValueError(f"Phản hồi judge không đúng JSON {{'faithful': bool}}: {cleaned[:120]!r}")


def judge_faithfulness(
    answer: str,
    context: Sequence[str],
    judge: LLMClient,
    *,
    question: str | None = None,
    history: Sequence[Mapping[str, Any]] | None = None,
    tool_outputs: Sequence[Mapping[str, Any]] | None = None,
    max_context_chars: int = 16000,
    max_tool_chars: int = 4000,
    max_history_chars: int = 2000,
) -> bool:
    """Ask cross-model ``judge`` whether ``answer`` is supported by context and tool outputs."""
    _require_positive_int(max_context_chars, "max_context_chars")
    _require_positive_int(max_tool_chars, "max_tool_chars")
    _require_positive_int(max_history_chars, "max_history_chars")

    cleaned_answer = answer.strip()
    if not cleaned_answer:
        return False

    cleaned_question = question.strip() if isinstance(question, str) else ""
    history_block = _format_history(history, max_history_chars)
    tool_block = _format_tool_outputs(tool_outputs, max_tool_chars)

    if len(history_block) + len(tool_block) >= max_context_chars:
        remaining = max(0, max_context_chars - 1)
        if remaining == 0:
            history_block = ""
            tool_block = ""
        elif not tool_block:
            history_block = _truncate_safe(history_block, remaining)
        elif not history_block:
            tool_block = _truncate_safe(tool_block, remaining)
        else:
            tool_cap = min(len(tool_block), max(1, (remaining * 2) // 3))
            hist_cap = min(len(history_block), remaining - tool_cap)
            tool_cap = min(len(tool_block), remaining - hist_cap)
            history_block = _truncate_safe(history_block, hist_cap) if hist_cap > 0 else ""
            tool_block = _truncate_safe(tool_block, tool_cap) if tool_cap > 0 else ""

    effective_context_budget = (
        max(1, max_context_chars - len(tool_block) - len(history_block))
        if (tool_block or history_block)
        else max_context_chars
    )

    ctx_blocks: list[str] = []
    total_chars = 0
    for idx, text in enumerate(context, start=1):
        piece = f"[{idx}] {text.strip()}"
        sep_len = 2 if ctx_blocks else 0
        if total_chars + sep_len + len(piece) > effective_context_budget and ctx_blocks:
            break
        added = piece[:effective_context_budget] if not ctx_blocks else piece
        ctx_blocks.append(added)
        total_chars += sep_len + len(added)

    joined_ctx = "\n\n".join(ctx_blocks) if ctx_blocks else "(Không có ngữ cảnh)"
    sections: list[str] = []
    if history_block:
        sections.append(f"Lịch sử hội thoại trước đó:\n{history_block}")
    if cleaned_question:
        sections.append(f"Câu hỏi của sinh viên:\n{cleaned_question}")
    sections.append(f"Ngữ cảnh được cung cấp:\n{joined_ctx}")
    if tool_block:
        sections.append(f"Kết quả công cụ hệ thống:\n{tool_block}")
    sections.append(f"Câu trả lời cần chấm:\n{cleaned_answer}")
    sections.append(
        'Hãy trả lời bằng JSON duy nhất: {"faithful": true} hoặc {"faithful": false}.'
    )
    user_prompt = "\n\n".join(sections)

    response = judge.generate(
        [
            Message(role="system", content=FAITHFULNESS_SYSTEM_PROMPT),
            Message(role="user", content=user_prompt),
        ]
    )
    return parse_faithfulness_json(response.text)


def judge_answer_row(
    row: Mapping[str, Any],
    judge: LLMClient,
    **kwargs: Any,
) -> bool:
    """Shared helper judging one ``answers_*.jsonl`` row consistently across eval and CI smoke."""
    raw_question = row.get("question")
    question = raw_question if isinstance(raw_question, str) else None
    raw_history = row.get("history")
    history = raw_history if raw_history else None
    raw_tools = row.get("tool_outputs")
    tool_outputs = raw_tools if raw_tools else None
    return judge_faithfulness(
        str(row.get("answer", "")),
        [str(c) for c in (row.get("contexts") or [])],
        judge,
        question=question,
        history=history,
        tool_outputs=tool_outputs,
        **kwargs,
    )
