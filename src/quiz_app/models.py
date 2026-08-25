from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


QUESTION_TYPE_LABELS = {
    "single": "单选题",
    "multiple": "多选题",
    "true_false": "判断题",
    "fill_blank": "填空题",
}

QUESTION_TYPE_FROM_WORD = {
    "单选题": "single",
    "多选题": "multiple",
    "判断题": "true_false",
    "填空题": "fill_blank",
}

QUESTION_TYPE_ORDER = ("single", "multiple", "true_false", "fill_blank")


@dataclass(frozen=True)
class ImportedOption:
    label: str
    content: str


@dataclass(frozen=True)
class ImportedQuestionImage:
    name: str
    data: bytes


@dataclass(frozen=True)
class ImportedQuestion:
    line_number: int
    category_path: tuple[str, ...]
    question_type: str
    stem: str
    answer_text: str
    options: tuple[ImportedOption, ...] = field(default_factory=tuple)
    option_images: tuple[ImportedQuestionImage, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ImportFailure:
    line_number: int
    message: str
    content: str = ""


@dataclass(frozen=True)
class ImportResult:
    source_path: Path
    questions: tuple[ImportedQuestion, ...]
    failures: tuple[ImportFailure, ...]

    @property
    def success_count(self) -> int:
        return len(self.questions)

    @property
    def failure_count(self) -> int:
        return len(self.failures)


@dataclass(frozen=True)
class Category:
    id: int
    name: str
    parent_id: int | None
    path: str
    question_count: int = 0
    description: str = ""
    notes: str = ""
    source_file: str = ""


@dataclass(frozen=True)
class Option:
    id: int
    question_id: int
    label: str
    content: str
    sort_order: int


@dataclass(frozen=True)
class QuestionImage:
    id: int
    question_id: int
    image_path: str
    sort_order: int


@dataclass(frozen=True)
class Question:
    id: int
    category_id: int
    question_type: str
    stem: str
    answer_text: str
    options: tuple[Option, ...] = field(default_factory=tuple)
    option_images: tuple[QuestionImage, ...] = field(default_factory=tuple)
    is_starred: bool = False
    wrong_count: int = 0
    wrong_round_count: int = 0
    correct_count: int = 0
    last_correct: bool | None = None

    @property
    def type_label(self) -> str:
        return QUESTION_TYPE_LABELS.get(self.question_type, self.question_type)

    @property
    def has_option_images(self) -> bool:
        return bool(self.option_images)


@dataclass(frozen=True)
class QuestionListRow:
    """列表页使用的轻量题目行，不加载选项或图片。"""

    id: int
    category_id: int
    question_type: str
    stem: str
    is_starred: bool = False
    wrong_round_count: int = 0
    last_correct: bool | None = None

    @property
    def type_label(self) -> str:
        return QUESTION_TYPE_LABELS.get(self.question_type, self.question_type)

    @property
    def status_label(self) -> str:
        return "已订正" if self.last_correct else "待巩固"


@dataclass(frozen=True)
class WrongQuestionListRow:
    """错题本表格使用的轻量行，完整题目只在查看或练习时加载。"""

    question_id: int
    question_type: str
    wrong_attempt_count: int
    correction_status: str

    @property
    def type_label(self) -> str:
        return QUESTION_TYPE_LABELS.get(self.question_type, self.question_type)

    @property
    def is_corrected(self) -> bool:
        return self.correction_status == "corrected"

    @property
    def status_label(self) -> str:
        return "已订正" if self.is_corrected else "待订正"


@dataclass(frozen=True)
class WrongRound:
    id: int
    category_id: int | None
    category_path: str
    round_number: int
    source: str
    total_count: int
    wrong_count: int
    created_at: str


@dataclass(frozen=True)
class PracticeRound:
    id: int
    category_id: int | None
    category_path: str
    source: str
    wrong_round_id: int | None
    source_wrong_round_id: int | None
    parent_round_id: int | None
    round_number: int
    title: str
    total_count: int
    answered_count: int
    wrong_question_count: int
    pending_correction_count: int
    corrected_count: int
    current_index: int
    status: str
    visible_in_wrongbook: bool
    created_at: str
    updated_at: str
    completed_at: str | None


@dataclass(frozen=True)
class RoundWrongQuestion:
    question: Question
    wrong_attempt_count: int
    correction_status: str
    selected_answer: str
    correct_answer: str

    @property
    def is_corrected(self) -> bool:
        return self.correction_status == "corrected"
