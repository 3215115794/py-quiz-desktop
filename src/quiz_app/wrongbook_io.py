from __future__ import annotations

import base64
import binascii
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Sequence

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Inches

from .database import QuizDatabase
from .models import ImportedQuestionImage, QUESTION_TYPE_LABELS, QUESTION_TYPE_ORDER


WRONG_BOOK_FORMAT = "pyquiz_wrong_book"
WRONG_BOOK_VERSION = 1


class WrongBookIOError(ValueError):
    pass


@dataclass(frozen=True)
class WrongBookIOResult:
    round_count: int
    item_count: int
    created_question_count: int = 0
    reused_question_count: int = 0


@dataclass(frozen=True)
class _WrongBookOption:
    label: str
    content: str
    sort_order: int


@dataclass(frozen=True)
class _WrongBookImage:
    name: str
    data: bytes
    sort_order: int


@dataclass(frozen=True)
class _WrongBookQuestion:
    category_path: tuple[str, ...]
    question_type: str
    stem: str
    answer_text: str
    options: tuple[_WrongBookOption, ...]
    images: tuple[_WrongBookImage, ...]


@dataclass(frozen=True)
class _WrongBookItem:
    selected_answer: str
    correct_answer: str
    question: _WrongBookQuestion


@dataclass(frozen=True)
class _WrongBookRound:
    source: str
    category_path: tuple[str, ...]
    total_count: int
    items: tuple[_WrongBookItem, ...]


def default_wrong_book_export_name(now: datetime | None = None) -> str:
    value = now or datetime.now()
    return f"错题本-{value:%Y%m%d-%H%M%S}.pyquiz-wrongbook.json"


def default_wrong_book_docx_export_name(now: datetime | None = None) -> str:
    value = now or datetime.now()
    return f"错题本-{value:%Y%m%d-%H%M%S}.docx"


def export_wrong_book(
    database: QuizDatabase,
    path: str | Path,
    *,
    round_ids: Sequence[int] | None = None,
) -> WrongBookIOResult:
    target = Path(path)
    rounds, item_count = _export_payload_rounds(database, round_ids=round_ids)
    payload = {
        "format": WRONG_BOOK_FORMAT,
        "version": WRONG_BOOK_VERSION,
        "exported_at": _now(),
        "rounds": rounds,
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return WrongBookIOResult(round_count=len(rounds), item_count=item_count)


def export_wrong_book_docx(
    database: QuizDatabase,
    path: str | Path,
    *,
    round_ids: Sequence[int] | None = None,
) -> WrongBookIOResult:
    target = Path(path)
    rounds, item_count = _export_payload_rounds(database, round_ids=round_ids)
    document = Document()
    _set_document_songti(document)
    _add_songti_heading(document, "错题本", level=0)
    _add_songti_paragraph(document, f"导出时间：{_now()}")
    _add_songti_paragraph(document, f"错题轮次：{len(rounds)} 个")
    _add_songti_paragraph(document, f"错题数量：{item_count} 道")

    for round_index, round_data in enumerate(rounds, start=1):
        category_path = _format_category_path(round_data.get("category_path", []))
        source = {
            "practice": "刷题",
            "exam": "考试",
            "wrong": "错题再练",
        }.get(str(round_data.get("source")), "练习")
        round_number = round_data.get("round_number", round_index)
        _add_songti_heading(document, f"{category_path} - {source}第 {round_number} 轮", level=1)
        _add_songti_paragraph(
            document,
            f"本轮题数：{round_data.get('total_count', 0)}；错题数：{len(round_data.get('items', []))}"
        )
        for item_index, item_data in enumerate(round_data.get("items", []), start=1):
            question = item_data.get("question", {})
            if not isinstance(question, dict):
                continue
            _append_question_to_docx(document, item_index, item_data, question)

    target.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(target))
    return WrongBookIOResult(round_count=len(rounds), item_count=item_count)


def _export_payload_rounds(
    database: QuizDatabase,
    *,
    round_ids: Sequence[int] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    rounds: list[dict[str, Any]] = []
    item_count = 0
    selected_ids = tuple(dict.fromkeys(int(round_id) for round_id in round_ids or ()))
    if round_ids is not None and not selected_ids:
        return rounds, item_count
    with database.connect() as conn:
        pending_legacy = conn.execute(
            """
            SELECT 1
            FROM wrong_rounds legacy
            WHERE legacy.wrong_count > 0
              AND NOT EXISTS (
                  SELECT 1 FROM practice_rounds current
                  WHERE current.wrong_round_id = legacy.id
              )
            LIMIT 1
            """
        ).fetchone()
        if pending_legacy is not None:
            database._migrate_unified_round_history(conn)
    round_models = sorted(
        database.list_wrongbook_rounds(),
        key=lambda round_item: (round_item.created_at, round_item.id),
    )
    if round_ids is not None:
        round_models = [
            round_item
            for round_item in round_models
            if round_item.id in selected_ids
            or (
                round_item.wrong_round_id is not None
                and round_item.wrong_round_id in selected_ids
            )
        ]
    with database.connect() as conn:
        for round_item in round_models:
            exported_items: list[dict[str, Any]] = []
            for entry in database.get_round_wrong_questions(round_item.id):
                exported_items.append(
                    {
                        "selected_answer": entry.selected_answer,
                        "correct_answer": entry.correct_answer,
                        "wrong_attempt_count": entry.wrong_attempt_count,
                        "correction_status": entry.correction_status,
                        "question": _question_to_payload(database, conn, entry.question),
                    }
                )
            if not exported_items:
                continue
            round_path = (
                _split_category_path(round_item.category_path)
                if round_item.category_id is not None
                else []
            )
            rounds.append(
                {
                    "source": round_item.source,
                    "category_path": round_path,
                    "round_number": round_item.round_number,
                    "total_count": round_item.total_count,
                    "created_at": round_item.created_at,
                    "items": exported_items,
                }
            )
            item_count += len(exported_items)
    return rounds, item_count


def import_wrong_book(database: QuizDatabase, path: str | Path) -> WrongBookIOResult:
    source_path = Path(path)
    rounds = _load_rounds(source_path)
    imported_rounds = 0
    imported_items = 0
    created_questions = 0
    reused_questions = 0

    with database.connect() as conn:
        for round_data in rounds:
            if not round_data.items:
                continue
            round_category_id = None
            if round_data.category_path:
                round_category_id = database._get_or_create_category(
                    conn,
                    round_data.category_path,
                    source_file=source_path.name,
                )
            round_id = _create_wrong_round(
                conn,
                round_category_id,
                source=round_data.source,
                total_count=round_data.total_count,
            )
            seen_question_ids: set[int] = set()
            for item in round_data.items:
                category_id = database._get_or_create_category(
                    conn,
                    item.question.category_path,
                    source_file=source_path.name,
                )
                question_id = _find_matching_question(conn, database, category_id, item.question)
                if question_id is None:
                    question_id = _create_question(conn, database, category_id, item.question)
                    created_questions += 1
                else:
                    reused_questions += 1
                if question_id in seen_question_ids:
                    continue
                seen_question_ids.add(question_id)
                _insert_wrong_item(conn, round_id, question_id, item)
                imported_items += 1
            _refresh_imported_round(conn, round_id)
            if seen_question_ids:
                imported_rounds += 1
            else:
                conn.execute("DELETE FROM wrong_rounds WHERE id = ?", (round_id,))

        database._migrate_unified_round_history(conn)

    return WrongBookIOResult(
        round_count=imported_rounds,
        item_count=imported_items,
        created_question_count=created_questions,
        reused_question_count=reused_questions,
    )


def _question_to_payload(database: QuizDatabase, conn, question) -> dict[str, Any]:
    images: list[dict[str, Any]] = []
    for image in question.option_images:
        image_path = database.resolve_media_path(image.image_path)
        if not image_path.exists():
            raise WrongBookIOError(f"题目 {question.id} 的图片文件不存在：{image.image_path}")
        data = image_path.read_bytes()
        images.append(
            {
                "name": image_path.name,
                "sort_order": int(image.sort_order),
                "sha256": hashlib.sha256(data).hexdigest(),
                "data_base64": base64.b64encode(data).decode("ascii"),
            }
        )
    return {
        "category_path": _split_category_path(database._category_path(conn, int(question.category_id))),
        "type": question.question_type,
        "stem": question.stem,
        "answer_text": question.answer_text,
        "options": [
            {
                "label": option.label,
                "content": option.content,
                "sort_order": int(option.sort_order),
            }
            for option in question.options
        ],
        "images": images,
    }


def _append_question_to_docx(
    document: Document,
    item_index: int,
    item_data: dict[str, Any],
    question: dict[str, Any],
) -> None:
    question_type = str(question.get("type", ""))
    type_label = QUESTION_TYPE_LABELS.get(question_type, question_type or "未知题型")
    _add_songti_paragraph(document, f"{item_index}. （{type_label}）{question.get('stem', '')}")

    images = question.get("images", [])
    if isinstance(images, list) and images:
        for image_index, image in enumerate(images, start=1):
            if not isinstance(image, dict):
                continue
            encoded = image.get("data_base64")
            if not isinstance(encoded, str):
                continue
            try:
                data = base64.b64decode(encoded.encode("ascii"), validate=True)
            except (binascii.Error, UnicodeEncodeError):
                continue
            try:
                document.add_picture(BytesIO(data), width=Inches(5.6))
            except Exception as exc:
                _add_songti_paragraph(document, f"[图片无法写入：{exc}]")

    options = question.get("options", [])
    has_images = isinstance(images, list) and bool(images)
    if isinstance(options, list) and options and not has_images:
        for option in options:
            if not isinstance(option, dict):
                continue
            label = str(option.get("label", "")).strip()
            content = str(option.get("content", "")).strip()
            if label or content:
                _add_songti_paragraph(document, f"{label}. {content}")

    correct_answer = str(item_data.get("correct_answer", question.get("answer_text", ""))).strip()
    _add_songti_paragraph(
        document,
        f"正确答案：{correct_answer or question.get('answer_text', '')}",
        bold=True,
    )
    _add_songti_paragraph(document, "")


def _set_document_songti(document: Document) -> None:
    for style_name in ("Normal", "Title", "Heading 1"):
        style = document.styles[style_name]
        style.font.name = "宋体"
        r_pr = style.element.get_or_add_rPr()
        r_pr.rFonts.set(qn("w:eastAsia"), "宋体")


def _add_songti_heading(document: Document, text: str, *, level: int) -> None:
    paragraph = document.add_heading(text, level=level)
    _set_paragraph_songti(paragraph)


def _add_songti_paragraph(document: Document, text: str, *, bold: bool = False) -> None:
    paragraph = document.add_paragraph(text)
    _set_paragraph_songti(paragraph)
    for run in paragraph.runs:
        run.bold = bold


def _set_paragraph_songti(paragraph) -> None:
    for run in paragraph.runs:
        run.font.name = "宋体"
        r_pr = run._element.get_or_add_rPr()
        r_pr.rFonts.set(qn("w:eastAsia"), "宋体")


def _format_category_path(value: object) -> str:
    if isinstance(value, list):
        parts = [str(item).strip() for item in value if str(item).strip()]
        return " / ".join(parts) if parts else "全部题目"
    text = str(value).strip()
    return text or "全部题目"


def _load_rounds(path: Path) -> tuple[_WrongBookRound, ...]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise WrongBookIOError(f"无法读取错题本文件：{exc}") from exc
    except json.JSONDecodeError as exc:
        raise WrongBookIOError(f"错题本文件不是合法 JSON：{exc}") from exc
    if not isinstance(payload, dict):
        raise WrongBookIOError("错题本文件格式错误：顶层必须是对象。")
    if payload.get("format") != WRONG_BOOK_FORMAT:
        raise WrongBookIOError("错题本文件格式错误：format 不匹配。")
    if payload.get("version") != WRONG_BOOK_VERSION:
        raise WrongBookIOError(f"暂不支持的错题本版本：{payload.get('version')}")
    raw_rounds = payload.get("rounds")
    if not isinstance(raw_rounds, list):
        raise WrongBookIOError("错题本文件格式错误：rounds 必须是数组。")
    return tuple(_parse_round(raw_round, index + 1) for index, raw_round in enumerate(raw_rounds))


def _parse_round(raw: object, index: int) -> _WrongBookRound:
    if not isinstance(raw, dict):
        raise WrongBookIOError(f"第 {index} 个错题轮次格式错误。")
    items = raw.get("items")
    if not isinstance(items, list):
        raise WrongBookIOError(f"第 {index} 个错题轮次缺少 items 数组。")
    category_path = _coerce_path(raw.get("category_path"), allow_empty=True)
    parsed_items = tuple(_parse_item(item, index, item_index + 1, category_path) for item_index, item in enumerate(items))
    return _WrongBookRound(
        source=_require_str(raw, "source", f"第 {index} 个错题轮次") or "practice",
        category_path=category_path,
        total_count=max(0, _require_int(raw, "total_count", f"第 {index} 个错题轮次")),
        items=parsed_items,
    )


def _parse_item(
    raw: object,
    round_index: int,
    item_index: int,
    fallback_category_path: tuple[str, ...],
) -> _WrongBookItem:
    location = f"第 {round_index} 个轮次第 {item_index} 道错题"
    if not isinstance(raw, dict):
        raise WrongBookIOError(f"{location}格式错误。")
    question_raw = raw.get("question")
    if not isinstance(question_raw, dict):
        raise WrongBookIOError(f"{location}缺少 question 对象。")
    question = _parse_question(question_raw, location, fallback_category_path)
    return _WrongBookItem(
        selected_answer=str(raw.get("selected_answer", "")),
        correct_answer=str(raw.get("correct_answer", question.answer_text)),
        question=question,
    )


def _parse_question(
    raw: dict[str, Any],
    location: str,
    fallback_category_path: tuple[str, ...],
) -> _WrongBookQuestion:
    question_type = _require_str(raw, "type", location)
    if question_type not in QUESTION_TYPE_ORDER:
        raise WrongBookIOError(f"{location}题型不合法：{question_type}")
    category_path = _coerce_path(raw.get("category_path"), allow_empty=True) or fallback_category_path
    if not category_path:
        category_path = ("导入错题本",)
    options_raw = raw.get("options", [])
    if not isinstance(options_raw, list):
        raise WrongBookIOError(f"{location}的 options 必须是数组。")
    images_raw = raw.get("images", [])
    if not isinstance(images_raw, list):
        raise WrongBookIOError(f"{location}的 images 必须是数组。")
    options = tuple(
        _WrongBookOption(
            label=_require_str(option, "label", f"{location}选项 {index + 1}"),
            content=_require_str(option, "content", f"{location}选项 {index + 1}"),
            sort_order=_optional_int(option, "sort_order", index + 1, f"{location}选项 {index + 1}"),
        )
        for index, option in enumerate(options_raw)
        if isinstance(option, dict)
    )
    if len(options) != len(options_raw):
        raise WrongBookIOError(f"{location}存在格式错误的选项。")
    images = tuple(_parse_image(image, location, index + 1) for index, image in enumerate(images_raw))
    return _WrongBookQuestion(
        category_path=category_path,
        question_type=question_type,
        stem=_require_str(raw, "stem", location),
        answer_text=_require_str(raw, "answer_text", location),
        options=options,
        images=images,
    )


def _parse_image(raw: object, location: str, index: int) -> _WrongBookImage:
    if not isinstance(raw, dict):
        raise WrongBookIOError(f"{location}第 {index} 张图片格式错误。")
    encoded = _require_str(raw, "data_base64", f"{location}第 {index} 张图片")
    try:
        data = base64.b64decode(encoded.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError) as exc:
        raise WrongBookIOError(f"{location}第 {index} 张图片不是合法 base64。") from exc
    if not data:
        raise WrongBookIOError(f"{location}第 {index} 张图片数据为空。")
    expected_digest = raw.get("sha256")
    if isinstance(expected_digest, str) and expected_digest:
        actual_digest = hashlib.sha256(data).hexdigest()
        if actual_digest != expected_digest:
            raise WrongBookIOError(f"{location}第 {index} 张图片校验失败。")
    return _WrongBookImage(
        name=_require_str(raw, "name", f"{location}第 {index} 张图片") or f"image_{index}.png",
        data=data,
        sort_order=_optional_int(raw, "sort_order", index, f"{location}第 {index} 张图片"),
    )


def _find_matching_question(
    conn,
    database: QuizDatabase,
    category_id: int,
    question: _WrongBookQuestion,
) -> int | None:
    rows = conn.execute(
        """
        SELECT q.*,
               COALESCE(s.is_starred, 0) AS is_starred,
               COALESCE(s.wrong_count, 0) AS wrong_count,
               COALESCE(s.correct_count, 0) AS correct_count,
               s.last_correct AS last_correct
        FROM questions q
        LEFT JOIN question_state s ON s.question_id = q.id
        WHERE q.category_id = ?
          AND q.type = ?
          AND q.stem = ?
          AND q.answer_text = ?
        ORDER BY q.id
        """,
        (category_id, question.question_type, question.stem, question.answer_text),
    ).fetchall()
    expected_signature = _payload_signature(question)
    for row in rows:
        existing = database._row_to_question(conn, row)
        if _existing_signature(database, existing) == expected_signature:
            return int(existing.id)
    return None


def _create_question(
    conn,
    database: QuizDatabase,
    category_id: int,
    question: _WrongBookQuestion,
) -> int:
    now = _now()
    cursor = conn.execute(
        """
        INSERT INTO questions(category_id, type, stem, answer_text, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (category_id, question.question_type, question.stem, question.answer_text, now),
    )
    question_id = int(cursor.lastrowid)
    for option in sorted(question.options, key=lambda item: (item.sort_order, item.label)):
        conn.execute(
            """
            INSERT INTO options(question_id, label, content, sort_order)
            VALUES (?, ?, ?, ?)
            """,
            (question_id, option.label, option.content, option.sort_order),
        )
    for image in sorted(question.images, key=lambda item: item.sort_order):
        database._save_question_image(
            conn,
            question_id,
            ImportedQuestionImage(image.name, image.data),
            image.sort_order,
            now,
        )
    conn.execute(
        """
        INSERT INTO question_state(question_id, updated_at)
        VALUES (?, ?)
        """,
        (question_id, now),
    )
    return question_id


def _create_wrong_round(conn, category_id: int | None, *, source: str, total_count: int) -> int:
    if category_id is None:
        row = conn.execute(
            """
            SELECT COALESCE(MAX(round_number), 0) + 1 AS next_round
            FROM wrong_rounds
            WHERE category_id IS NULL AND source = ?
            """,
            (source,),
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT COALESCE(MAX(round_number), 0) + 1 AS next_round
            FROM wrong_rounds
            WHERE category_id = ? AND source = ?
            """,
            (category_id, source),
        ).fetchone()
    cursor = conn.execute(
        """
        INSERT INTO wrong_rounds(category_id, source, round_number, total_count, wrong_count, created_at)
        VALUES (?, ?, ?, ?, 0, ?)
        """,
        (category_id, source, int(row["next_round"]), total_count, _now()),
    )
    return int(cursor.lastrowid)


def _insert_wrong_item(conn, round_id: int, question_id: int, item: _WrongBookItem) -> None:
    now = _now()
    conn.execute(
        """
        INSERT OR IGNORE INTO question_state(question_id, updated_at)
        VALUES (?, ?)
        """,
        (question_id, now),
    )
    conn.execute(
        """
        UPDATE question_state
        SET wrong_count = wrong_count + 1,
            last_answer = ?,
            last_correct = 0,
            updated_at = ?
        WHERE question_id = ?
        """,
        (item.selected_answer, now, question_id),
    )
    conn.execute(
        """
        INSERT INTO wrong_round_items(round_id, question_id, selected_answer, correct_answer, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (round_id, question_id, item.selected_answer, item.correct_answer, now),
    )


def _refresh_imported_round(conn, round_id: int) -> None:
    conn.execute(
        """
        UPDATE wrong_rounds
        SET wrong_count = (
            SELECT COUNT(*) FROM wrong_round_items WHERE round_id = ?
        )
        WHERE id = ?
        """,
        (round_id, round_id),
    )


def _payload_signature(question: _WrongBookQuestion) -> tuple[object, ...]:
    return (
        question.question_type,
        question.stem,
        question.answer_text,
        tuple((option.label, option.content, option.sort_order) for option in sorted(question.options, key=lambda item: (item.sort_order, item.label))),
        tuple(hashlib.sha256(image.data).hexdigest() for image in sorted(question.images, key=lambda item: item.sort_order)),
    )


def _existing_signature(database: QuizDatabase, question) -> tuple[object, ...]:
    image_digests: list[str] = []
    for image in question.option_images:
        image_path = database.resolve_media_path(image.image_path)
        if not image_path.exists():
            image_digests.append("")
            continue
        image_digests.append(hashlib.sha256(image_path.read_bytes()).hexdigest())
    return (
        question.question_type,
        question.stem,
        question.answer_text,
        tuple((option.label, option.content, int(option.sort_order)) for option in sorted(question.options, key=lambda item: (item.sort_order, item.label))),
        tuple(image_digests),
    )


def _coerce_path(value: object, *, allow_empty: bool) -> tuple[str, ...]:
    if value is None:
        return () if allow_empty else ("导入错题本",)
    if isinstance(value, str):
        parts = _split_category_path(value)
    elif isinstance(value, list):
        parts = [str(item).strip() for item in value if str(item).strip()]
    else:
        raise WrongBookIOError("category_path 必须是字符串或数组。")
    if not parts and not allow_empty:
        return ("导入错题本",)
    return tuple(parts)


def _split_category_path(path: str) -> list[str]:
    return [part.strip() for part in path.split(" / ") if part.strip()]


def _require_str(raw: object, key: str, location: str) -> str:
    if not isinstance(raw, dict):
        raise WrongBookIOError(f"{location}格式错误。")
    value = raw.get(key)
    if not isinstance(value, str):
        raise WrongBookIOError(f"{location}缺少字段：{key}")
    return value.strip()


def _require_int(raw: object, key: str, location: str) -> int:
    if not isinstance(raw, dict):
        raise WrongBookIOError(f"{location}格式错误。")
    value = raw.get(key)
    if not isinstance(value, int):
        raise WrongBookIOError(f"{location}缺少整数字段：{key}")
    return value


def _optional_int(raw: dict[str, Any], key: str, default: int, location: str) -> int:
    value = raw.get(key, default)
    if not isinstance(value, int):
        raise WrongBookIOError(f"{location}的 {key} 必须是整数。")
    return value


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")
