import json
from pathlib import Path
from typing import Any


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read a UTF-8 JSONL file into dicts, raising contextual errors on bad lines."""
    if not path.is_file():
        raise FileNotFoundError(f"Không tìm thấy file JSONL: {path}")
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_num, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"JSON không hợp lệ tại {path}:{line_num}: {exc}") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"Mỗi dòng tại {path}:{line_num} phải là JSON object.")
            rows.append(obj)
    return rows
