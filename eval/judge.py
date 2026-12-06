import json
import re
from collections.abc import Sequence

from ctut_rag.llm.base import LLMClient, Message

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)

FAITHFULNESS_SYSTEM_PROMPT = (
    "Bạn là giám khảo đánh giá tính trung thực (faithfulness) của hệ thống hỏi đáp quy chế CTUT.\n"
    "Nhiệm vụ: Kiểm tra xem câu trả lời có được hậu thuẫn hoàn toàn bởi các đoạn ngữ cảnh "
    "(bao gồm phần tiêu đề siêu dữ liệu như tên văn bản, Điều/Khoản, Trang, ngày Ban hành, "
    "khóa Áp dụng và nội dung từng đoạn [1], [2]...) hay không.\n"
    "Quy tắc:\n"
    "- Trả về faithful = true nếu mọi khẳng định, con số, điều khoản, khóa áp dụng và hướng dẫn "
    "trong câu trả lời đều có căn cứ trực tiếp trong các đoạn ngữ cảnh.\n"
    "- Trả về faithful = true nếu ngữ cảnh thực sự không chứa thông tin được hỏi và câu trả lời "
    "từ chối trung thực (ví dụ: nêu rõ chưa có đủ thông tin trong tài liệu hiện tại) mà không "
    "bịa đặt thêm quy chế, đường dẫn hay mức điểm ngoài ngữ cảnh.\n"
    "- Trả về faithful = false nếu câu trả lời bịa đặt chi tiết không có trong ngữ cảnh, "
    "gán nhầm điều khoản/khóa áp dụng giữa các văn bản, mâu thuẫn với ngữ cảnh, hoặc tự suy đoán "
    "quy chế/con số/xếp loại.\n"
    '- Chỉ trả về DUY NHẤT một JSON object đúng định dạng: '
    '{"faithful": true} hoặc {"faithful": false}.'
)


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
    max_context_chars: int = 16000,
) -> bool:
    """Ask cross-model ``judge`` whether ``answer`` is strictly supported by ``context``."""
    if (
        isinstance(max_context_chars, bool)
        or not isinstance(max_context_chars, int)
        or max_context_chars < 1
    ):
        raise ValueError("max_context_chars phải là số nguyên >= 1.")
    cleaned_answer = answer.strip()
    if not cleaned_answer:
        return False

    ctx_blocks: list[str] = []
    total_chars = 0
    for idx, text in enumerate(context, start=1):
        piece = f"[{idx}] {text.strip()}"
        if total_chars + len(piece) > max_context_chars and ctx_blocks:
            break
        ctx_blocks.append(piece[:max_context_chars] if not ctx_blocks else piece)
        total_chars += len(piece)

    joined_ctx = "\n\n".join(ctx_blocks) if ctx_blocks else "(Không có ngữ cảnh)"
    user_prompt = (
        f"Ngữ cảnh được cung cấp:\n{joined_ctx}\n\n"
        f"Câu trả lời cần chấm:\n{cleaned_answer}\n\n"
        'Hãy trả lời bằng JSON duy nhất: {"faithful": true} hoặc {"faithful": false}.'
    )
    response = judge.generate(
        [
            Message(role="system", content=FAITHFULNESS_SYSTEM_PROMPT),
            Message(role="user", content=user_prompt),
        ]
    )
    return parse_faithfulness_json(response.text)
