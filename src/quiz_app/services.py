from __future__ import annotations

import random
import re
from dataclasses import replace
from typing import Iterable, Sequence

from .answer_utils import (
    encode_fill_blank_values,
    fill_blank_answer_is_complete,
    format_fill_blank_answer,
    split_fill_blank_values,
)
from .database import QuizDatabase
from .models import Option, QUESTION_TYPE_ORDER as QUESTION_TYPES, Question


TRUE_FALSE_OPTIONS = (
    Option(id=-1, question_id=-1, label="对", content="对", sort_order=1),
    Option(id=-2, question_id=-1, label="错", content="错", sort_order=2),
)

QUESTION_TYPE_SORT = {
    question_type: index for index, question_type in enumerate(QUESTION_TYPES)
}


def normalize_answer(question_type: str, selected: Iterable[str] | str) -> str:
    if isinstance(selected, str):
        values = [selected]
    else:
        values = [str(item) for item in selected]
    cleaned = [item.strip().upper() for item in values if str(item).strip()]
    if question_type == "true_false":
        if not cleaned:
            return ""
        value = cleaned[0]
        return "对" if value in {"对", "正确", "是", "T", "TRUE"} else "错"
    if question_type == "fill_blank":
        return encode_fill_blank_values(selected)
    letters: list[str] = []
    for value in cleaned:
        letters.extend(re.findall(r"[A-Z]", value))
    return "".join(sorted(set(letters)))


def is_correct(question: Question, selected: Iterable[str] | str) -> bool:
    return normalize_answer(question.question_type, selected) == normalize_answer(
        question.question_type, question.answer_text
    )


def display_options(question: Question, *, shuffle: bool = False) -> tuple[Option, ...]:
    if question.question_type == "fill_blank":
        return ()
    options = TRUE_FALSE_OPTIONS if question.question_type == "true_false" else question.options
    if question.has_option_images or not shuffle:
        return options
    shuffled = list(options)
    random.shuffle(shuffled)
    return tuple(shuffled)


class QuizService:
    def __init__(self, database: QuizDatabase) -> None:
        self.database = database

    def load_practice_questions(
        self,
        category_id: int | None = None,
        *,
        only_wrong: bool = False,
        only_starred: bool = False,
        question_ids: Sequence[int] | None = None,
    ) -> list[Question]:
        questions = self.database.get_questions(
            category_id,
            only_wrong=only_wrong,
            only_starred=only_starred,
            question_ids=question_ids,
        )
        return order_questions_by_type(questions)

    def build_exam(
        self,
        category_id: int | None,
        *,
        category_ids: Sequence[int] | None = None,
        shuffle_questions: bool,
        count: int | None = None,
        counts_by_type: dict[str, int] | None = None,
    ) -> list[Question]:
        questions = self.database.get_questions(category_id, category_ids=category_ids)
        if counts_by_type is not None:
            return select_questions_by_type(
                questions,
                counts_by_type,
                shuffle_within_type=shuffle_questions,
            )
        if not shuffle_questions:
            return order_questions_by_type(questions)[: max(1, count or 1)]
        selected = list(questions)
        random.shuffle(selected)
        return order_questions_by_type(selected[: max(1, count or 1)], shuffle_within_type=True)

    def answer_question(
        self,
        question: Question,
        selected: Iterable[str] | str,
        *,
        mode: str,
        exam_id: str | None = None,
        round_id: int | None = None,
        practice_round_id: int | None = None,
    ) -> tuple[str, bool]:
        selected_answer = normalize_answer(question.question_type, selected)
        expected_answer = normalize_answer(question.question_type, question.answer_text)
        correct = selected_answer == expected_answer
        self.database.record_attempt(
            question.id,
            mode=mode,
            selected_answer=selected_answer,
            is_correct=correct,
            exam_id=exam_id,
            round_id=round_id,
            practice_round_id=practice_round_id,
            correct_answer=expected_answer,
        )
        return selected_answer, correct

    def with_options(self, question: Question, options: Sequence[Option]) -> Question:
        return replace(question, options=tuple(options))


def order_questions_by_type(
    questions: Sequence[Question],
    *,
    shuffle_within_type: bool = False,
) -> list[Question]:
    buckets: dict[str, list[Question]] = {question_type: [] for question_type in QUESTION_TYPES}
    other: list[Question] = []
    for question in questions:
        bucket = buckets.get(question.question_type)
        if bucket is None:
            other.append(question)
        else:
            bucket.append(question)

    ordered: list[Question] = []
    for question_type in QUESTION_TYPES:
        group = buckets[question_type]
        if shuffle_within_type:
            random.shuffle(group)
        else:
            group.sort(key=lambda item: item.id)
        ordered.extend(group)
    other.sort(key=lambda item: (QUESTION_TYPE_SORT.get(item.question_type, 99), item.id))
    ordered.extend(other)
    return ordered


def select_questions_by_type(
    questions: Sequence[Question],
    counts_by_type: dict[str, int],
    *,
    shuffle_within_type: bool = False,
) -> list[Question]:
    ordered: list[Question] = []
    for question_type in QUESTION_TYPES:
        group = [question for question in questions if question.question_type == question_type]
        if shuffle_within_type:
            random.shuffle(group)
        else:
            group.sort(key=lambda item: item.id)
        requested = max(0, int(counts_by_type.get(question_type, 0)))
        ordered.extend(group[:requested])
    return ordered


def fill_blank_count(answer_text: str) -> int:
    return len(split_fill_blank_values(answer_text))


def answer_is_complete(question_type: str, answer_text: str) -> bool:
    if question_type == "fill_blank":
        return fill_blank_answer_is_complete(answer_text)
    return bool(answer_text)


def format_answer(question_type: str, answer_text: str) -> str:
    if question_type == "fill_blank":
        return format_fill_blank_answer(answer_text)
    return answer_text
