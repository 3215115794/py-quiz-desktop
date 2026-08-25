from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .importer import _normalize_answer, _validate_question
from .models import ImportFailure, ImportResult, ImportedOption, ImportedQuestion


QUESTION_HINT_RE = re.compile(r"(单选|单项|多选|多项|判断|是非|填空)", re.I)
QUESTION_PREFIX_RE = re.compile(
    r"^\s*(?:(?:第\s*)?\d+\s*题[、.．)）]?|[（(]\s*\d+\s*[）)]|\d+\s*[、.．)）:：]|[一二三四五六七八九十百千]+[、.．])\s*"
)
NUMERIC_STEM_RE = re.compile(r"^\s*(?:\d{1,4}\s*(?:年|世纪|年代|月|日)|\d{2,4}\s*[-—－]\s*\d{2,4})")
PAGE_MARKER_RE = re.compile(r"^【第\s*\d+\s*页】$")
OPTION_RE = re.compile(
    r"^\s*(?:[（(]\s*(?P<bracket_label>[A-Ha-h])\s*[）)]|(?P<label>[A-Ha-h])\s*[\.\．、:：)])\s*(?P<content>.*?)\s*$"
)
ANSWER_RE = re.compile(
    r"^\s*[【\[]?\s*(?:正确答案|参考答案|答案|正确选项)\s*[】\]]?\s*[:：]?\s*(?P<answer>.+?)\s*$"
)
TYPE_RE = re.compile(r"[（(【\[]?\s*(?P<type>单选题|单选|单项选择题|多选题|多选|多项选择题|判断题|判断|是非题|填空题|填空)\s*[）)】\]]?")
RESULT_QUESTION_RE = re.compile(
    r"^\s*(?:[✅✔❌✘]\s*)?第\s*(?P<number>\d+)\s*题(?:\s*[（(]得分\s*[:：]\s*(?P<score>[\d.]+)\s*[)）])?",
    re.I,
)
RESULT_STEM_RE = re.compile(r"^\s*题干\s*[:：]\s*(?P<stem>.*)$")
RESULT_OPTIONS_TITLE_RE = re.compile(r"^\s*选项\s*[:：]?\s*$")
RESULT_OPTION_RE = re.compile(
    r"^\s*(?:[（(]\s*(?P<bracket_label>[A-Ha-h])\s*[）)]|(?P<label>[A-Ha-h])\s*[\.\．、:：)])\s*(?P<content>.*)$"
)
SELECTED_ANSWER_RE = re.compile(r"^\s*(?:已选答案|所选答案|我的答案|作答答案)\s*[:：]\s*(?P<answer>.+?)\s*$")


@dataclass
class _QuestionBlock:
    line_number: int
    raw_type: str
    stem_parts: list[str]
    options: list[ImportedOption]
    answer: str | None = None

    @property
    def question_type(self) -> str:
        return self.raw_type

    @property
    def stem(self) -> str:
        return "\n".join(part.strip() for part in self.stem_parts if part.strip())


@dataclass(frozen=True)
class QuestionTextBlock:
    line_number: int
    text: str


@dataclass
class _ResultQuestionBlock:
    line_number: int
    number: str
    score: float | None
    stem_parts: list[str]
    option_parts: list[tuple[str, list[str]]]
    answer: str | None = None
    mode: str = "stem"

    @property
    def stem(self) -> str:
        return "\n".join(part.strip() for part in self.stem_parts if part.strip())

    @property
    def content(self) -> str:
        parts = [f"第{self.number}题"]
        if self.score is not None:
            parts.append(f"得分：{self.score:g}")
        if self.stem:
            parts.append(f"题干：{self.stem}")
        for label, lines in self.option_parts:
            parts.append(f"{label}. {' '.join(line for line in lines if line).strip()}")
        if self.answer:
            parts.append(f"已选答案：{self.answer}")
        return "\n".join(parts)


def parse_loose_text(text: str, source_path: str | Path) -> ImportResult:
    path = Path(source_path)
    result_style = _parse_result_style_text(text, path)
    if result_style.success_count or result_style.failure_count:
        return result_style

    root_category = path.stem or "导入题库"
    questions: list[ImportedQuestion] = []
    failures: list[ImportFailure] = []
    pending: _QuestionBlock | None = None
    inherited_type: str | None = None

    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = _clean_line(raw_line)
        if not line:
            continue
        if PAGE_MARKER_RE.match(line):
            continue

        section_type = _section_type(line)
        if section_type is not None and pending is None:
            inherited_type = section_type
            continue

        answer_match = ANSWER_RE.match(line)
        if answer_match and pending is not None:
            pending.answer = answer_match.group("answer").strip()
            _finish_block(pending, root_category, questions, failures)
            pending = None
            continue

        option_match = OPTION_RE.match(line)
        if option_match and pending is not None:
            label = option_match.group("label") or option_match.group("bracket_label")
            pending.options.append(
                ImportedOption(
                    label.upper(),
                    option_match.group("content").strip(),
                )
            )
            continue

        question_type, stem = _detect_question_start(line, inherited_type)
        if question_type is not None:
            if pending is not None:
                failures.append(ImportFailure(pending.line_number, "上一题缺少答案，已跳过", pending.stem))
            pending = _QuestionBlock(line_number, question_type, [stem], [])
            continue

        if inherited_type is not None and pending is None and NUMERIC_STEM_RE.match(line):
            pending = _QuestionBlock(line_number, inherited_type, [_strip_question_noise(line)], [])
            continue

        if pending is not None:
            if pending.options:
                previous = pending.options[-1]
                pending.options[-1] = ImportedOption(previous.label, f"{previous.content}\n{line}".strip())
                continue
            pending.stem_parts.append(line)
        elif QUESTION_HINT_RE.search(line):
            pending = _QuestionBlock(line_number, _infer_type_from_text(line, ""), [_strip_question_noise(line)], [])
        else:
            failures.append(ImportFailure(line_number, "无法识别的题库段落", line))

    if pending is not None:
        if pending.answer is not None:
            _finish_block(pending, root_category, questions, failures)
        else:
            failures.append(ImportFailure(pending.line_number, "题目缺少答案，已跳过", pending.stem))

    return ImportResult(path, tuple(questions), tuple(failures))


def _parse_result_style_text(text: str, path: Path) -> ImportResult:
    root_category = path.stem or "导入题库"
    questions: list[ImportedQuestion] = []
    failures: list[ImportFailure] = []
    pending: _ResultQuestionBlock | None = None
    saw_result_question = False
    saw_result_marker = False

    def finish_pending() -> None:
        nonlocal pending
        if pending is not None:
            _finish_result_block(pending, root_category, questions, failures)
            pending = None

    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = _clean_line(raw_line)
        if not line:
            continue

        question_match = RESULT_QUESTION_RE.match(line)
        if question_match:
            saw_result_question = True
            finish_pending()
            score_text = question_match.group("score")
            score = float(score_text) if score_text not in (None, "") else None
            if score_text not in (None, ""):
                saw_result_marker = True
            pending = _ResultQuestionBlock(
                line_number=line_number,
                number=question_match.group("number"),
                score=score,
                stem_parts=[],
                option_parts=[],
            )
            continue

        if pending is None:
            continue

        stem_match = RESULT_STEM_RE.match(line)
        if stem_match:
            saw_result_marker = True
            pending.mode = "stem"
            stem = stem_match.group("stem").strip()
            if stem:
                pending.stem_parts.append(stem)
            continue

        if RESULT_OPTIONS_TITLE_RE.match(line):
            saw_result_marker = True
            pending.mode = "options"
            continue

        answer_match = SELECTED_ANSWER_RE.match(line)
        if answer_match:
            saw_result_marker = True
            pending.answer = answer_match.group("answer").strip()
            finish_pending()
            continue

        option_match = RESULT_OPTION_RE.match(line)
        if option_match and pending.mode == "options":
            label = option_match.group("label") or option_match.group("bracket_label")
            pending.option_parts.append(
                (
                    label.upper(),
                    [option_match.group("content").strip()],
                )
            )
            continue

        if pending.mode == "options" and pending.option_parts:
            pending.option_parts[-1][1].append(line)
        else:
            pending.stem_parts.append(line)

    finish_pending()
    if not saw_result_question or not saw_result_marker:
        return ImportResult(path, (), ())
    return ImportResult(path, tuple(questions), tuple(failures))


def _finish_result_block(
    block: _ResultQuestionBlock,
    root_category: str,
    questions: list[ImportedQuestion],
    failures: list[ImportFailure],
) -> None:
    options = tuple(
        ImportedOption(label, "\n".join(part for part in parts if part).strip())
        for label, parts in block.option_parts
        if label and any(part.strip() for part in parts)
    )
    if block.score is not None and block.score <= 0:
        failures.append(
            ImportFailure(
                block.line_number,
                "该题得分为 0，已选答案不一定是正确答案，需人工确认",
                block.content,
            )
        )
        return
    question_type = _infer_type_from_text("", block.answer or "", has_options=bool(options))
    answer, error = _normalize_answer(block.answer or "", question_type, [option.label for option in options])
    if error is not None:
        failures.append(ImportFailure(block.line_number, error, block.content))
        return
    pending = _QuestionBlock(block.line_number, question_type, [block.stem], list(options), answer)
    question_error = _validate_question(pending, answer)  # type: ignore[arg-type]
    if question_error is not None:
        failures.append(ImportFailure(block.line_number, question_error, block.content))
        return
    questions.append(
        ImportedQuestion(
            line_number=block.line_number,
            category_path=(root_category,),
            question_type=question_type,
            stem=block.stem,
            answer_text=answer,
            options=options,
        )
    )


def _finish_block(
    block: _QuestionBlock,
    root_category: str,
    questions: list[ImportedQuestion],
    failures: list[ImportFailure],
) -> None:
    question_type = block.raw_type if block.raw_type in {"single", "multiple", "true_false", "fill_blank"} else _infer_type_from_text(
        block.stem,
        block.answer or "",
        has_options=bool(block.options),
    )
    block.options = [option for option in block.options if option.content.strip()]
    answer, error = _normalize_answer(block.answer or "", question_type, [option.label for option in block.options])
    if error is not None:
        failures.append(ImportFailure(block.line_number, error, block.stem))
        return
    block.raw_type = question_type
    question_error = _validate_question(block, answer)  # type: ignore[arg-type]
    if question_error is not None:
        failures.append(ImportFailure(block.line_number, question_error, block.stem))
        return
    questions.append(
        ImportedQuestion(
            line_number=block.line_number,
            category_path=(root_category,),
            question_type=question_type,
            stem=block.stem,
            answer_text=answer,
            options=tuple(block.options),
        )
    )


def _detect_question_start(line: str, inherited_type: str | None = None) -> tuple[str | None, str]:
    type_match = TYPE_RE.search(line)
    cleaned = _strip_question_noise(line)
    if type_match:
        question_type = _map_type(type_match.group("type"))
        cleaned = _strip_question_noise(TYPE_RE.sub("", line, count=1))
        return question_type, cleaned
    if QUESTION_PREFIX_RE.match(line):
        return inherited_type or "", _strip_question_noise(line)
    return None, line


def _infer_type_from_text(stem: str, answer_or_type: str, *, has_options: bool = True) -> str:
    value = f"{stem} {answer_or_type}"
    if answer_or_type in {"multiple", "多选题", "多选", "多项选择题"} or re.search(r"多选|多项", answer_or_type):
        return "multiple"
    if answer_or_type in {"single", "单选题", "单选", "单项选择题"} or re.search(r"单选|单项", answer_or_type):
        return "single"
    if answer_or_type in {"true_false", "判断题", "判断", "是非题"}:
        return "true_false"
    if answer_or_type in {"fill_blank", "填空题", "填空"} or re.search(r"填空", answer_or_type):
        return "fill_blank"
    letters = re.findall(r"[A-H]", answer_or_type.upper())
    if letters:
        return "multiple" if len(set(letters)) > 1 else "single"
    if re.search(r"判断|是非", value, re.I) or (
        not has_options and re.search(r"正确|错误|对|错|是|否|TRUE|FALSE|T/F|^[TF]$|[√✓✔×✗✘✕]", answer_or_type, re.I)
    ):
        return "true_false"
    return "single"


def _map_type(raw_type: str) -> str:
    if raw_type in {"多选题", "多选", "多项选择题"}:
        return "multiple"
    if raw_type in {"判断题", "判断", "是非题"}:
        return "true_false"
    if raw_type in {"填空题", "填空"}:
        return "fill_blank"
    return "single"


def _section_type(line: str) -> str | None:
    cleaned = QUESTION_PREFIX_RE.sub("", line).strip()
    cleaned = re.sub(r"^(?:章节|篇章|部分|模块|单元|练习|题型)\s*[:：-]*", "", cleaned).strip()
    cleaned = re.sub(r"[\s:：-]+$", "", cleaned)
    if not cleaned:
        return None
    if re.fullmatch(r"(?:单选题|单选|单项选择题|单项选择|单项)", cleaned):
        return "single"
    if re.fullmatch(r"(?:多选题|多选|多项选择题|多项选择|多项)", cleaned):
        return "multiple"
    if re.fullmatch(r"(?:判断题|判断|是非题|是非)", cleaned):
        return "true_false"
    if re.fullmatch(r"(?:填空题|填空)", cleaned):
        return "fill_blank"
    return None


def split_question_text_blocks(text: str) -> tuple[QuestionTextBlock, ...]:
    lines = text.splitlines()
    starts: list[int] = []
    inherited_type: str | None = None
    for index, raw_line in enumerate(lines):
        line = _clean_line(raw_line)
        if not line:
            continue
        if PAGE_MARKER_RE.match(line):
            continue
        section_type = _section_type(line)
        if section_type is not None:
            inherited_type = section_type
            continue
        if RESULT_QUESTION_RE.match(line):
            starts.append(index)
            continue
        question_type, _stem = _detect_question_start(line, inherited_type)
        if question_type is not None:
            starts.append(index)
            continue
        if inherited_type is not None and NUMERIC_STEM_RE.match(line):
            starts.append(index)
    if not starts:
        stripped = text.strip()
        return (QuestionTextBlock(1, stripped),) if stripped else ()

    blocks: list[QuestionTextBlock] = []
    prefix = "\n".join(line for line in lines[: starts[0]] if line.strip()).strip()
    if prefix:
        blocks.append(QuestionTextBlock(1, prefix))
    starts.append(len(lines))
    for index in range(len(starts) - 1):
        block_lines = lines[starts[index] : starts[index + 1]]
        block_text = "\n".join(block_lines).strip()
        if block_text:
            blocks.append(QuestionTextBlock(starts[index] + 1, block_text))
    return tuple(blocks)


def _strip_question_noise(line: str) -> str:
    return QUESTION_PREFIX_RE.sub("", line).strip()


def _clean_line(line: str) -> str:
    return re.sub(r"\s+", " ", line.replace("\u3000", " ")).strip()
