from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from docx import Document
from docx.oxml.ns import qn

from .answer_utils import (
    count_fill_blank_markers,
    encode_fill_blank_values,
    split_fill_blank_values,
)
from .models import (
    ImportFailure,
    ImportResult,
    ImportedOption,
    ImportedQuestion,
    ImportedQuestionImage,
    QUESTION_TYPE_FROM_WORD,
)


QUESTION_RE = re.compile(r"^（(?P<type>单选题|多选题|判断题|填空题)）\s*(?P<stem>.+)$")
OPTION_RE = re.compile(r"^(?P<label>[A-Z])[\.\．、]\s*(?P<content>.+)$")
ANSWER_RE = re.compile(r"^正确答案\s*[:：]\s*(?P<answer>.+)$")
INLINE_ANSWER_RE = re.compile(r"正确答案\s*[:：]\s*(?P<answer>.+)$")
IMAGE_QUESTION_RE = re.compile(
    r"^[（(](?P<type>单选题|多选题|判断题|填空题)[）)]\s*(?P<stem>.*)$"
)
QUESTION_NUMBER_RE = re.compile(
    r"^\s*(?:"
    r"(?:第\s*\d+\s*题|\d+\s*题(?=[\s、.．)）:：]|$))[、.．)）:：]?|"
    r"[（(]\s*\d+\s*[）)]|"
    r"\d+\s*(?:[、)）]|[.．:：](?!\d))|"  # Keep the separators in 3.14 and 8:30.
    r"[一二三四五六七八九十百千]+[、.．]"
    r")\s*"
)
IMAGE_OPTION_LABELS = ("A", "B", "C", "D")


@dataclass
class _PendingQuestion:
    line_number: int
    category_path: tuple[str, ...]
    question_type: str
    stem_parts: list[str]
    options: list[ImportedOption]

    @property
    def stem(self) -> str:
        return "\n".join(part.strip() for part in self.stem_parts if part.strip())


@dataclass
class _PendingImageQuestion:
    line_number: int
    category_path: tuple[str, ...]
    question_type: str
    stem_parts: list[str]
    options: list[ImportedOption]
    option_images: list[ImportedQuestionImage]
    answer: str | None = None

    @property
    def stem(self) -> str:
        return "\n".join(part.strip() for part in self.stem_parts if part.strip())


def import_docx(path: str | Path) -> ImportResult:
    """Parse a Word quiz bank that follows the supported paragraph template."""

    source_path = Path(path)
    document = Document(str(source_path))
    root_category = source_path.stem
    heading_stack: list[str] = []
    questions: list[ImportedQuestion] = []
    failures: list[ImportFailure] = []
    pending: _PendingQuestion | None = None

    for line_number, paragraph in enumerate(document.paragraphs, start=1):
        text = _clean_text(paragraph.text)
        if not text:
            continue

        heading_level = _heading_level(paragraph.style.name if paragraph.style else "")
        if heading_level is not None:
            if pending is not None:
                failures.append(
                    ImportFailure(
                        pending.line_number,
                        "题目缺少正确答案，已跳过",
                        pending.stem,
                    )
                )
                pending = None
            heading_stack = _replace_heading(heading_stack, heading_level, text)
            continue

        question_match = QUESTION_RE.match(text)
        if question_match:
            if pending is not None:
                failures.append(
                    ImportFailure(
                        pending.line_number,
                        "上一题缺少正确答案，已跳过",
                        pending.stem,
                    )
                )
            pending = _PendingQuestion(
                line_number=line_number,
                category_path=tuple([root_category, *heading_stack]),
                question_type=QUESTION_TYPE_FROM_WORD[question_match.group("type")],
                stem_parts=[question_match.group("stem").strip()],
                options=[],
            )
            continue

        option_match = OPTION_RE.match(text)
        if option_match:
            if pending is None:
                failures.append(ImportFailure(line_number, "选项前没有题目", text))
                continue
            pending.options.append(
                ImportedOption(
                    label=option_match.group("label").upper(),
                    content=option_match.group("content").strip(),
                )
            )
            continue

        answer_match = ANSWER_RE.match(text)
        if answer_match:
            if pending is None:
                failures.append(ImportFailure(line_number, "答案前没有题目", text))
                continue
            answer, error = _normalize_answer(
                answer_match.group("answer"),
                pending.question_type,
                [option.label for option in pending.options],
            )
            if error is not None:
                failures.append(ImportFailure(line_number, error, text))
            else:
                question_error = _validate_question(pending, answer)
                if question_error is not None:
                    failures.append(
                        ImportFailure(pending.line_number, question_error, pending.stem)
                    )
                else:
                    questions.append(
                        ImportedQuestion(
                            line_number=pending.line_number,
                            category_path=pending.category_path or (root_category,),
                            question_type=pending.question_type,
                            stem=pending.stem,
                            answer_text=answer,
                            options=tuple(pending.options),
                        )
                    )
            pending = None
            continue

        if pending is not None:
            pending.stem_parts.append(text)
        else:
            failures.append(ImportFailure(line_number, "无法识别的段落", text))

    if pending is not None:
        failures.append(
            ImportFailure(pending.line_number, "题目缺少正确答案，已跳过", pending.stem)
        )

    for table_index, table in enumerate(document.tables, start=1):
        if any(cell.text.strip() for row in table.rows for cell in row.cells):
            failures.append(
                ImportFailure(
                    0,
                    f"第 {table_index} 个表格未导入：第一版暂不支持表格题",
                    "",
                )
            )

    return ImportResult(
        source_path=source_path,
        questions=tuple(questions),
        failures=tuple(failures),
    )


def import_image_option_docx(path: str | Path) -> ImportResult:
    """Parse a mixed Word quiz bank where choice options may be a single image."""

    source_path = Path(path)
    document = Document(str(source_path))
    root_category = source_path.stem
    heading_stack: list[str] = []
    questions: list[ImportedQuestion] = []
    failures: list[ImportFailure] = []
    pending: _PendingImageQuestion | None = None

    for line_number, paragraph in enumerate(document.paragraphs, start=1):
        text = _clean_text(paragraph.text)
        images = _paragraph_images(paragraph)
        if not text and not images:
            continue

        heading_level = _heading_level(paragraph.style.name if paragraph.style else "")
        if heading_level is not None and not images:
            if pending is not None:
                failures.append(
                    ImportFailure(
                        pending.line_number,
                        "题目缺少正确答案，已跳过",
                        pending.stem,
                    )
                )
                pending = None
            heading_stack = _replace_heading(heading_stack, heading_level, text)
            continue

        answer_match = INLINE_ANSWER_RE.search(text)
        answer = answer_match.group("answer").strip() if answer_match else None
        content_text = text[: answer_match.start()].strip() if answer_match else text

        if content_text:
            handled, pending = _handle_image_text_content(
                content_text,
                line_number,
                tuple([root_category, *heading_stack]),
                pending,
                questions,
                failures,
            )
            if not handled:
                failures.append(ImportFailure(line_number, "无法识别的段落", content_text))

        if images:
            if pending is None:
                failures.append(ImportFailure(line_number, "图片选项前没有题目", text))
            else:
                pending.option_images.extend(images)

        if answer is not None:
            if pending is None:
                failures.append(ImportFailure(line_number, "答案前没有题目", text))
            else:
                pending.answer = answer
                _finish_image_import_block(pending, root_category, questions, failures)
                pending = None

    if pending is not None:
        failures.append(
            ImportFailure(pending.line_number, "题目缺少正确答案，已跳过", pending.stem)
        )

    for table_index, table in enumerate(document.tables, start=1):
        if any(cell.text.strip() for row in table.rows for cell in row.cells):
            failures.append(
                ImportFailure(
                    0,
                    f"第 {table_index} 个表格未导入：暂不支持表格题",
                    "",
                )
            )

    return ImportResult(source_path, tuple(questions), tuple(failures))


def import_local_file(path: str | Path) -> ImportResult:
    """Parse a quiz bank locally without network or external services."""

    from .file_extractors import extract_file
    from .local_normalizer import parse_loose_text

    source_path = Path(path)
    extracted = extract_file(source_path)
    standard = _try_standard_docx(source_path)
    local = parse_loose_text(extracted.text, source_path) if extracted.text.strip() else ImportResult(source_path, (), ())
    if standard is not None and standard.success_count >= local.success_count and standard.success_count:
        result = standard
    elif standard is not None and not local.success_count and standard.failures:
        result = standard
    else:
        result = local
    if extracted.warnings:
        warning_failures = tuple(ImportFailure(0, warning, source_path.name) for warning in extracted.warnings)
        return ImportResult(source_path, result.questions, (*result.failures, *warning_failures))
    return result


def _try_standard_docx(path: Path) -> ImportResult | None:
    if path.suffix.lower() != ".docx":
        return None
    try:
        return import_docx(path)
    except Exception as exc:
        return ImportResult(path, (), (ImportFailure(0, f"标准 Word 解析失败：{exc}", ""),))


def _handle_image_text_content(
    text: str,
    line_number: int,
    category_path: tuple[str, ...],
    pending: _PendingImageQuestion | None,
    questions: list[ImportedQuestion],
    failures: list[ImportFailure],
) -> tuple[bool, _PendingImageQuestion | None]:
    option_match = OPTION_RE.match(text)
    if option_match and pending is not None and not pending.option_images:
        pending.options.append(
            ImportedOption(
                option_match.group("label").upper(),
                option_match.group("content").strip(),
            )
        )
        return True, pending

    question_type, stem = _detect_image_question_start(text)
    if question_type is not None:
        if pending is not None:
            failures.append(
                ImportFailure(pending.line_number, "上一题缺少正确答案，已跳过", pending.stem)
            )
        return True, _PendingImageQuestion(
            line_number=line_number,
            category_path=category_path,
            question_type=question_type,
            stem_parts=[stem],
            options=[],
            option_images=[],
        )

    if pending is not None:
        if pending.options:
            previous = pending.options[-1]
            pending.options[-1] = ImportedOption(
                previous.label,
                f"{previous.content}\n{text}".strip(),
            )
        else:
            pending.stem_parts.append(text)
        return True, pending
    return False, pending


def _detect_image_question_start(text: str) -> tuple[str | None, str]:
    cleaned = _clean_text(text)
    if not cleaned or OPTION_RE.match(cleaned) or ANSWER_RE.match(cleaned):
        return None, cleaned
    unnumbered = _strip_question_number(cleaned)
    type_match = IMAGE_QUESTION_RE.match(unnumbered)
    if type_match:
        stem = type_match.group("stem").strip()
        if unnumbered == cleaned:
            stem = _strip_question_number(stem)
        return QUESTION_TYPE_FROM_WORD[type_match.group("type")], stem
    return "", unnumbered


def _finish_image_import_block(
    block: _PendingImageQuestion,
    root_category: str,
    questions: list[ImportedQuestion],
    failures: list[ImportFailure],
) -> None:
    if block.option_images:
        _finish_picture_choice_block(block, root_category, questions, failures)
        return
    _finish_plain_mixed_block(block, root_category, questions, failures)


def _finish_picture_choice_block(
    block: _PendingImageQuestion,
    root_category: str,
    questions: list[ImportedQuestion],
    failures: list[ImportFailure],
) -> None:
    if block.question_type not in {"", "single", "multiple"}:
        failures.append(
            ImportFailure(block.line_number, "判断题或填空题不支持图片选项", block.stem)
        )
        return
    raw_answer = block.answer or ""
    letters = re.findall(r"[A-Z]", raw_answer.upper())
    if not letters:
        failures.append(ImportFailure(block.line_number, "选择题答案必须包含选项字母", block.stem))
        return
    if any(letter not in IMAGE_OPTION_LABELS for letter in letters):
        failures.append(ImportFailure(block.line_number, "图片选项题答案只能包含 A-D", block.stem))
        return
    inferred_type = "multiple" if len(set(letters)) > 1 else "single"
    question_type = block.question_type or inferred_type
    if block.question_type and block.question_type != inferred_type:
        failures.append(ImportFailure(block.line_number, "题型与答案数量冲突", block.stem))
        return
    options = tuple(ImportedOption(label, label) for label in IMAGE_OPTION_LABELS)
    answer, error = _normalize_answer(raw_answer, question_type, IMAGE_OPTION_LABELS)
    if error is not None:
        failures.append(ImportFailure(block.line_number, error, block.stem))
        return
    block.question_type = question_type
    block.options = list(options)
    question_error = _validate_question(block, answer)  # type: ignore[arg-type]
    if question_error is not None:
        failures.append(ImportFailure(block.line_number, question_error, block.stem))
        return
    questions.append(
        ImportedQuestion(
            line_number=block.line_number,
            category_path=block.category_path or (root_category,),
            question_type=question_type,
            stem=block.stem,
            answer_text=answer,
            options=options,
            option_images=tuple(block.option_images),
        )
    )


def _finish_plain_mixed_block(
    block: _PendingImageQuestion,
    root_category: str,
    questions: list[ImportedQuestion],
    failures: list[ImportFailure],
) -> None:
    question_type = block.question_type or _infer_plain_question_type(
        block.stem,
        block.answer or "",
        has_options=bool(block.options),
    )
    block.question_type = question_type
    if question_type in {"single", "multiple"} and len(block.options) < 2:
        failures.append(ImportFailure(block.line_number, "选择题至少需要两个选项", block.stem))
        return
    answer, error = _normalize_answer(
        block.answer or "",
        question_type,
        [option.label for option in block.options],
    )
    if error is not None:
        failures.append(ImportFailure(block.line_number, error, block.stem))
        return
    question_error = _validate_question(block, answer)  # type: ignore[arg-type]
    if question_error is not None:
        failures.append(ImportFailure(block.line_number, question_error, block.stem))
        return
    questions.append(
        ImportedQuestion(
            line_number=block.line_number,
            category_path=block.category_path or (root_category,),
            question_type=question_type,
            stem=block.stem,
            answer_text=answer,
            options=tuple(block.options),
        )
    )


def _infer_plain_question_type(stem: str, answer: str, *, has_options: bool) -> str:
    if count_fill_blank_markers(stem):
        return "fill_blank"
    answer_text = str(answer).strip()
    true_false_values = {
        "对",
        "正确",
        "是",
        "T",
        "TRUE",
        "√",
        "✓",
        "✔",
        "错",
        "错误",
        "否",
        "F",
        "FALSE",
        "×",
        "✗",
        "✘",
        "✕",
    }
    if not has_options and answer_text.upper() in true_false_values:
        return "true_false"
    letters = re.findall(r"[A-H]", answer_text.upper())
    if letters:
        return "multiple" if len(set(letters)) > 1 else "single"
    return "single"


def _paragraph_images(paragraph) -> list[ImportedQuestionImage]:
    images: list[ImportedQuestionImage] = []
    for run_index, run in enumerate(paragraph.runs, start=1):
        for image_index, blip in enumerate(run._r.xpath(".//*[local-name()='blip']"), start=1):
            rel_id = blip.get(qn("r:embed")) or blip.get(qn("r:link"))
            if not rel_id:
                continue
            part = paragraph.part.related_parts.get(rel_id)
            if part is None:
                continue
            part_name = Path(str(part.partname)).name or f"image-{run_index}-{image_index}.png"
            images.append(ImportedQuestionImage(part_name, bytes(part.blob)))
    return images


def _strip_question_number(text: str) -> str:
    return QUESTION_NUMBER_RE.sub("", text).strip()


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u3000", " ")).strip()


def _heading_level(style_name: str) -> int | None:
    style_name = style_name.strip()
    match = re.match(r"^(Heading|标题)\s*(?P<level>[1-6])$", style_name, re.I)
    if not match:
        return None
    return int(match.group("level"))


def _replace_heading(stack: list[str], level: int, text: str) -> list[str]:
    next_stack = stack[: max(0, level - 1)]
    next_stack.append(text)
    return next_stack


def _normalize_answer(
    raw_answer: object, question_type: str, option_labels: Iterable[str]
) -> tuple[str, str | None]:
    if question_type == "fill_blank":
        values = split_fill_blank_values(raw_answer)
        if not values or any(value == "" for value in values):
            return "", "填空题答案不能为空"
        if any(value in {"待确认", "未知", "不确定"} for value in values):
            return "", "填空题答案需要人工确认"
        return encode_fill_blank_values(values), None

    answer = str(raw_answer).strip().replace(" ", "").replace("\u3000", "")
    labels = set(option_labels)
    if question_type == "true_false":
        mapping = {
            "对": "对",
            "正确": "对",
            "是": "对",
            "T": "对",
            "TRUE": "对",
            "√": "对",
            "✓": "对",
            "✔": "对",
            "错": "错",
            "错误": "错",
            "否": "错",
            "F": "错",
            "FALSE": "错",
            "×": "错",
            "✗": "错",
            "✘": "错",
            "✕": "错",
        }
        normalized = mapping.get(answer.upper(), mapping.get(answer))
        if normalized is None:
            return "", "判断题答案必须是“对”或“错”"
        return normalized, None

    selected = re.findall(r"[A-Z]", answer.upper())
    if not selected:
        return "", "选择题答案必须包含选项字母"
    if any(label not in labels for label in selected):
        return "", "答案包含不存在的选项"
    if question_type == "single" and len(selected) != 1:
        return "", "单选题只能有一个正确答案"
    if question_type == "multiple" and len(set(selected)) != len(selected):
        return "", "多选题答案存在重复选项"
    return "".join(sorted(selected)), None


def _validate_question(pending: _PendingQuestion, answer_text: str | None = None) -> str | None:
    if not pending.stem:
        return "题干为空"
    if pending.question_type == "fill_blank":
        if pending.options:
            return "填空题不支持选项，请只保留题干和正确答案"
        marker_count = count_fill_blank_markers(pending.stem)
        answer_count = len(split_fill_blank_values(answer_text or ""))
        if marker_count and marker_count != answer_count:
            return f"填空题空位数量为 {marker_count}，答案数量为 {answer_count}"
        return None
    if pending.question_type in {"single", "multiple"} and len(pending.options) < 2:
        return "选择题至少需要两个选项"
    option_labels = [option.label for option in pending.options]
    if len(option_labels) != len(set(option_labels)):
        return "题目存在重复选项"
    if pending.question_type == "true_false" and pending.options:
        return "判断题暂不支持额外选项，请只保留题干和正确答案"
    return None
