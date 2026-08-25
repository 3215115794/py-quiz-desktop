from __future__ import annotations

import json
import re
from collections.abc import Iterable


FILL_BLANK_SEPARATOR = "||"
FILL_BLANK_MARKER_RE = re.compile(r"_{2,}|（\s*）|\(\s*\)")


def split_fill_blank_values(raw_answer: object) -> tuple[str, ...]:
    if isinstance(raw_answer, str):
        text = raw_answer.strip()
        if not text:
            return ()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, list):
            return tuple(str(item).strip() for item in data)
        return tuple(part.strip() for part in text.split(FILL_BLANK_SEPARATOR))
    if isinstance(raw_answer, Iterable):
        return tuple(str(item).strip() for item in raw_answer)
    value = str(raw_answer).strip()
    return (value,) if value else ()


def encode_fill_blank_values(raw_answer: object) -> str:
    return json.dumps(list(split_fill_blank_values(raw_answer)), ensure_ascii=False)


def count_fill_blank_markers(stem: str) -> int:
    return len(FILL_BLANK_MARKER_RE.findall(stem))


def fill_blank_answer_is_complete(raw_answer: object) -> bool:
    values = split_fill_blank_values(raw_answer)
    return bool(values) and all(value != "" for value in values)


def format_fill_blank_answer(raw_answer: object) -> str:
    values = split_fill_blank_values(raw_answer)
    if not values:
        return ""
    if len(values) == 1:
        return values[0]
    return "；".join(f"第{index}空：{value}" for index, value in enumerate(values, start=1))
