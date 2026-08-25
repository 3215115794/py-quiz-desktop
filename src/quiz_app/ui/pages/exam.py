from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Sequence

from PySide6.QtCore import QEvent, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QIntValidator, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTextEdit,
    QKeySequenceEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...database import QuizDatabase
from ...importer import import_docx, import_image_option_docx, import_local_file
from ...wrongbook_io import (
    WrongBookIOError,
    default_wrong_book_docx_export_name,
    default_wrong_book_export_name,
    export_wrong_book,
    export_wrong_book_docx,
    import_wrong_book,
)
from ...answer_utils import split_fill_blank_values
from ...models import Category, ImportResult, Option, PracticeRound, QUESTION_TYPE_LABELS, QUESTION_TYPE_ORDER, Question, WrongRound
from ...services import (
    QuizService,
    answer_is_complete,
    display_options,
    fill_blank_count,
    format_answer,
    is_correct,
    normalize_answer,
)
from ...shortcuts import SELECT_ANSWER_ACTIONS, SHORTCUT_ACTIONS
from ..common import (
    AnswerOption,
    ImageAnswerButton,
    ImageOptionLabel,
    NumberInput,
    PageZoomControl,
    clear_grid_layout,
    clear_layout,
    load_categories,
    make_panel,
    page_layout,
    refresh_style,
    render_image_choice_options,
    set_combo_value,
)


class ExamPage(QWidget):
    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.window = window
        self.questions: list[Question] = []
        self.current_index = 0
        self.answers: dict[int, str] = {}
        self.option_orders: dict[int, tuple[Option, ...]] = {}
        self.option_widgets: list[AnswerOption] = []
        self.blank_inputs: list[QLineEdit] = []
        self.exam_category_id: int | None = None
        self.exam_category_ids: list[int] | None = None
        self.round_id: int | None = None
        self._rendering_options = False
        self._updating_category_tree = False
        self._skip_restore_once = False
        self.all_category_item: QTreeWidgetItem | None = None

        self.category_tree = QTreeWidget()
        self.category_tree.setObjectName("CategoryCheckTree")
        self.category_tree.setHeaderLabels(["题库", "题数"])
        self.category_tree.setMinimumHeight(100)
        self.category_tree.setMaximumHeight(132)
        self.category_tree.setUniformRowHeights(True)
        self.category_tree.setVerticalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        self.category_tree.setHorizontalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        self.category_tree.setWordWrap(False)
        self.category_tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.category_tree.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        self.category_tree.itemChanged.connect(self._category_item_changed)
        self.single_count = NumberInput(0, 500, value=10)
        self.multiple_count = NumberInput(0, 500, value=5)
        self.true_false_count = NumberInput(0, 500, value=5)
        self.fill_blank_count = NumberInput(0, 500, value=5)
        self.shuffle_questions = QCheckBox("打乱题目")
        self.shuffle_options = QCheckBox("打乱选项")
        self.allow_unanswered = QCheckBox("允许未答直接交卷")
        self.show_exam_detail = QCheckBox("交卷后显示每题明细")
        self.exam_auto_next = QCheckBox("单选/判断选择后自动下一题")
        self.start_button = QPushButton("开始考试")
        self.start_button.setObjectName("PrimaryButton")
        self.start_button.clicked.connect(self._start_exam)

        self.config_panel = make_panel("ExamConfigPanel")
        self.config_panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        config_layout = QVBoxLayout(self.config_panel)
        config_layout.setContentsMargins(24, 22, 24, 22)
        config_layout.setSpacing(18)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(14)
        self.available_label = QLabel("0")
        self.selected_count_label = QLabel("0")
        self.type_available_label = QLabel("0 / 0 / 0 / 0")
        for title, value_label in [
            ("可用题目", self.available_label),
            ("本次题数", self.selected_count_label),
            ("单/多/判/填可用", self.type_available_label),
        ]:
            card = make_panel("MiniStatCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(16, 12, 16, 12)
            value_label.setObjectName("StatValueSmall")
            title_label = QLabel(title)
            title_label.setObjectName("StatTitle")
            card_layout.addWidget(value_label)
            card_layout.addWidget(title_label)
            stats_row.addWidget(card)
        config_layout.addLayout(stats_row)

        self.controls = QGridLayout()
        self.controls.setHorizontalSpacing(22)
        self.controls.setVerticalSpacing(12)
        self.category_label = QLabel("考试题库")
        self.count_label = QLabel("题数设置")
        self.behavior_label = QLabel("考试行为")
        for label in (self.category_label, self.count_label, self.behavior_label):
            label.setObjectName("ControlGroupTitle")
        self.controls.addWidget(self.category_label, 0, 0)
        self.controls.addWidget(
            self.category_tree,
            1,
            0,
            4,
            1,
            Qt.AlignmentFlag.AlignTop,
        )

        self.count_container = QWidget()
        self.count_container.setObjectName("ExamCountContainer")
        self.count_grid = QGridLayout(self.count_container)
        self.count_grid.setContentsMargins(0, 0, 0, 0)
        self.count_grid.setHorizontalSpacing(16)
        self.count_grid.setVerticalSpacing(12)
        self.count_fields: list[QFrame] = []
        for index, (label, control) in enumerate([
            ("单选题", self.single_count),
            ("多选题", self.multiple_count),
            ("判断题", self.true_false_count),
            ("填空题", self.fill_blank_count),
            ]):
            field = QFrame()
            field.setObjectName("CountField")
            field.setMinimumWidth(220)
            field.setMaximumWidth(240)
            field_layout = QVBoxLayout(field)
            field_layout.setContentsMargins(14, 10, 14, 12)
            field_layout.setSpacing(8)
            label_widget = QLabel(label)
            label_widget.setObjectName("StatTitle")
            field_layout.addWidget(label_widget)
            field_layout.addWidget(control, 0, Qt.AlignmentFlag.AlignLeft)
            self.count_fields.append(field)
            self.count_grid.addWidget(field, index // 2, index % 2)
        self.controls.addWidget(self.count_label, 0, 1)
        self.controls.addWidget(self.count_container, 1, 1)

        self.behavior_container = QWidget()
        self.behavior_container.setObjectName("ExamBehaviorContainer")
        self.behavior_row = QGridLayout(self.behavior_container)
        self.behavior_row.setContentsMargins(0, 0, 0, 0)
        self.behavior_row.setHorizontalSpacing(18)
        self.behavior_row.setVerticalSpacing(8)
        self.behavior_widgets = (
            self.shuffle_questions,
            self.shuffle_options,
            self.allow_unanswered,
            self.show_exam_detail,
            self.exam_auto_next,
        )
        self._position_behavior_widgets(compact=False)
        self.controls.addWidget(self.behavior_label, 2, 1)
        self.controls.addWidget(self.behavior_container, 3, 1)
        self.controls.setColumnStretch(0, 3)
        self.controls.setColumnStretch(1, 4)
        config_layout.addLayout(self.controls)
        self._layout_compact = False
        self.single_count.edit.textChanged.connect(self._update_exam_summary)
        self.multiple_count.edit.textChanged.connect(self._update_exam_summary)
        self.true_false_count.edit.textChanged.connect(self._update_exam_summary)
        self.fill_blank_count.edit.textChanged.connect(self._update_exam_summary)

        self.progress_label = QLabel("尚未开始考试")
        self.progress_label.setObjectName("Subtitle")
        self.question_label = QLabel("选择考试范围后开始。")
        self.question_label.setObjectName("QuestionStem")
        self.question_label.setWordWrap(True)
        self.options_area = QVBoxLayout()
        self.options_area.setSpacing(14)
        self.result_text = QTextEdit()
        self.result_text.setReadOnly(True)
        self.result_text.setMaximumHeight(130)

        previous = QPushButton("上一题")
        previous.clicked.connect(lambda: self._move(-1))
        next_button = QPushButton("下一题")
        next_button.clicked.connect(lambda: self._move(1))
        configure = QPushButton("重新配置")
        configure.clicked.connect(self._back_to_config)
        submit = QPushButton("交卷")
        submit.setObjectName("PrimaryButton")
        submit.clicked.connect(self._submit_exam)

        nav_panel = make_panel("ActionStrip")
        nav = QHBoxLayout(nav_panel)
        nav.setContentsMargins(14, 10, 14, 10)
        nav.setSpacing(10)
        nav.addWidget(previous)
        nav.addWidget(next_button)
        nav.addWidget(configure)
        nav.addWidget(submit)
        nav.addStretch(1)

        self.exam_panel = make_panel()
        self.exam_panel.setVisible(False)
        panel_layout = QVBoxLayout(self.exam_panel)
        panel_layout.setSpacing(14)
        panel_layout.addWidget(self.progress_label)
        panel_layout.addWidget(self.question_label)
        panel_layout.addLayout(self.options_area)
        panel_layout.addWidget(nav_panel)
        panel_layout.addWidget(self.result_text)

        content_layout = page_layout("考试模式", "", self.window, show_title=False)
        self.content_layout = content_layout
        content_layout.addWidget(
            self.config_panel,
            0,
            Qt.AlignmentFlag.AlignTop,
        )
        content_layout.addWidget(self.exam_panel, 1)
        content = QWidget()
        content.setObjectName("PageContent")
        content.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        content.setLayout(content_layout)
        scroll = QScrollArea()
        scroll.setObjectName("PageScrollArea")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)
        self.page_scroll = scroll

        self.config_action_bar = make_panel("ExamActionBar")
        config_action_layout = QHBoxLayout(self.config_action_bar)
        config_action_layout.setContentsMargins(18, 10, 18, 10)
        config_action_layout.setSpacing(12)
        config_action_hint = QLabel("确认题库、题数和考试行为后开始。")
        config_action_hint.setObjectName("Subtitle")
        config_action_layout.addWidget(config_action_hint)
        config_action_layout.addStretch(1)
        config_action_layout.addWidget(self.start_button)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(scroll, 1)
        outer.addWidget(self.config_action_bar)

    def _position_behavior_widgets(self, *, compact: bool) -> None:
        columns = 2 if compact else 3
        for index, widget in enumerate(self.behavior_widgets):
            self.behavior_row.addWidget(widget, index // columns, index % columns)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        compact = self.width() < 900
        self.content_layout.setContentsMargins(28, 12 if compact else 16, 28, 20)
        self.category_tree.setMinimumHeight(96 if compact else 100)
        self.category_tree.setMaximumHeight(124 if compact else 132)
        if compact == self._layout_compact:
            return
        if compact:
            self.controls.addWidget(self.category_label, 0, 0, 1, 2)
            self.controls.addWidget(
                self.category_tree,
                1,
                0,
                1,
                2,
                Qt.AlignmentFlag.AlignTop,
            )
            self.controls.addWidget(self.count_label, 2, 0, 1, 2)
            self.controls.addWidget(self.count_container, 3, 0, 1, 2)
            self.controls.addWidget(self.behavior_label, 4, 0, 1, 2)
            self.controls.addWidget(self.behavior_container, 5, 0, 1, 2)
        else:
            self.controls.addWidget(self.category_label, 0, 0)
            self.controls.addWidget(
                self.category_tree,
                1,
                0,
                4,
                1,
                Qt.AlignmentFlag.AlignTop,
            )
            self.controls.addWidget(self.count_label, 0, 1)
            self.controls.addWidget(self.count_container, 1, 1)
            self.controls.addWidget(self.behavior_label, 2, 1)
            self.controls.addWidget(self.behavior_container, 3, 1)
        self._position_behavior_widgets(compact=compact)
        self._layout_compact = compact

    def _category_item_changed(self, item: QTreeWidgetItem, _column: int) -> None:
        if self._updating_category_tree:
            return
        self._updating_category_tree = True
        try:
            if item is self.all_category_item and item.checkState(0) == Qt.CheckState.Checked:
                for category_item in self._iter_category_items():
                    category_item.setCheckState(0, Qt.CheckState.Unchecked)
            elif item is not self.all_category_item and item.checkState(0) == Qt.CheckState.Checked:
                if self.all_category_item is not None:
                    self.all_category_item.setCheckState(0, Qt.CheckState.Unchecked)
        finally:
            self._updating_category_tree = False
        self._update_exam_summary()

    def _load_exam_categories(
        self,
        checked_ids: Sequence[int] | None = None,
        *,
        all_checked: bool = True,
    ) -> None:
        self._updating_category_tree = True
        try:
            self.category_tree.clear()
            total_questions = self.window.database.stats()["total_questions"]
            self.all_category_item = QTreeWidgetItem(["全部题目", str(total_questions)])
            self.all_category_item.setData(0, Qt.ItemDataRole.UserRole, None)
            self.all_category_item.setFlags(
                self.all_category_item.flags() | Qt.ItemFlag.ItemIsUserCheckable
            )
            self.all_category_item.setCheckState(
                0,
                Qt.CheckState.Checked if all_checked else Qt.CheckState.Unchecked,
            )
            self.category_tree.addTopLevelItem(self.all_category_item)

            selected_ids = {int(item) for item in checked_ids or []}
            items: dict[int, QTreeWidgetItem] = {}
            for category in self.window.database.list_categories():
                item = QTreeWidgetItem([category.name, str(category.question_count)])
                item.setData(0, Qt.ItemDataRole.UserRole, category.id)
                item.setToolTip(0, category.path)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(
                    0,
                    Qt.CheckState.Checked
                    if category.id in selected_ids
                    else Qt.CheckState.Unchecked,
                )
                items[category.id] = item
                if category.parent_id and category.parent_id in items:
                    items[category.parent_id].addChild(item)
                else:
                    self.category_tree.addTopLevelItem(item)
            self.category_tree.expandAll()
            self.category_tree.resizeColumnToContents(0)
            self.category_tree.resizeColumnToContents(1)
        finally:
            self._updating_category_tree = False

    def _iter_category_items(self) -> list[QTreeWidgetItem]:
        items: list[QTreeWidgetItem] = []
        for top_index in range(self.category_tree.topLevelItemCount()):
            top_item = self.category_tree.topLevelItem(top_index)
            if top_item is self.all_category_item:
                continue
            stack = [top_item]
            while stack:
                item = stack.pop()
                items.append(item)
                for child_index in range(item.childCount() - 1, -1, -1):
                    stack.append(item.child(child_index))
        return items

    def _selected_category_ids_for_query(self) -> list[int] | None:
        if (
            self.all_category_item is None
            or self.all_category_item.checkState(0) == Qt.CheckState.Checked
        ):
            return None
        selected_ids: list[int] = []
        for item in self._iter_category_items():
            if item.checkState(0) == Qt.CheckState.Checked:
                category_id = item.data(0, Qt.ItemDataRole.UserRole)
                if category_id is not None:
                    selected_ids.append(int(category_id))
        return selected_ids

    def _set_checked_category_ids(self, category_ids: Sequence[int] | None) -> None:
        selected_ids = {int(item) for item in category_ids or []}
        all_checked = category_ids is None
        self._updating_category_tree = True
        try:
            if self.all_category_item is not None:
                self.all_category_item.setCheckState(
                    0,
                    Qt.CheckState.Checked if all_checked else Qt.CheckState.Unchecked,
                )
            for item in self._iter_category_items():
                category_id = item.data(0, Qt.ItemDataRole.UserRole)
                item.setCheckState(
                    0,
                    Qt.CheckState.Checked
                    if category_id in selected_ids
                    else Qt.CheckState.Unchecked,
                )
        finally:
            self._updating_category_tree = False
        self._update_exam_summary()

    def _round_category_id(self, category_ids: Sequence[int] | None) -> int | None:
        return int(category_ids[0]) if category_ids is not None and len(category_ids) == 1 else None

    def _update_exam_summary(self, *_args) -> None:
        category_ids = self._selected_category_ids_for_query()
        available_counts = self._available_counts_by_type(category_ids)
        requested_counts = self._exam_counts_by_type()
        selected = sum(
            min(requested_counts[question_type], available_counts[question_type])
            for question_type in QUESTION_TYPE_ORDER
        )
        self.available_label.setText(str(sum(available_counts.values())))
        self.selected_count_label.setText(str(selected))
        self.type_available_label.setText(
            f"{available_counts['single']} / {available_counts['multiple']} / "
            f"{available_counts['true_false']} / {available_counts['fill_blank']}"
        )

    def _available_counts_by_type(self, category_ids: Sequence[int] | None) -> dict[str, int]:
        return self.window.database.count_questions_by_type(category_ids=category_ids)

    def _exam_counts_by_type(self) -> dict[str, int]:
        return {
            "single": self.single_count.value(),
            "multiple": self.multiple_count.value(),
            "true_false": self.true_false_count.value(),
            "fill_blank": self.fill_blank_count.value(),
        }

    def refresh(self) -> None:
        current_category_ids = self._selected_category_ids_for_query()
        self._load_exam_categories(
            checked_ids=[] if current_category_ids is None else current_category_ids,
            all_checked=current_category_ids is None,
        )
        self.single_count.setValue(int(self.window.database.get_setting("default_exam_single_count", "10")))
        self.multiple_count.setValue(int(self.window.database.get_setting("default_exam_multiple_count", "5")))
        self.true_false_count.setValue(int(self.window.database.get_setting("default_exam_true_false_count", "5")))
        self.fill_blank_count.setValue(int(self.window.database.get_setting("default_exam_fill_blank_count", "5")))
        self.shuffle_questions.setChecked(
            self.window.database.get_setting("default_shuffle_questions", "1") == "1"
        )
        self.shuffle_options.setChecked(
            self.window.database.get_setting("default_shuffle_options", "0") == "1"
        )
        self.allow_unanswered.setChecked(
            self.window.database.get_setting("default_allow_unanswered_submit", "0") == "1"
        )
        self.show_exam_detail.setChecked(
            self.window.database.get_setting("default_show_exam_detail", "1") == "1"
        )
        self.exam_auto_next.setChecked(
            self.window.database.get_setting("default_exam_auto_next", "0") == "1"
        )
        self._update_exam_summary()

    def on_enter(self) -> None:
        if self._skip_restore_once:
            self._skip_restore_once = False
            return
        if not self.questions:
            self._restore_exam_state()

    def select_category(self, category_id: int | None) -> None:
        self.refresh()
        self._set_checked_category_ids(None if category_id is None else [category_id])
        self._skip_restore_once = True

    def handle_shortcut(self, action_id: str) -> bool:
        if not self.exam_panel.isVisible():
            return False
        if action_id == "previous_question":
            self._move(-1)
            return True
        if action_id == "next_question":
            self._move(1)
            return True
        if action_id == "submit_answer":
            self._submit_exam()
            return True
        if action_id in SELECT_ANSWER_ACTIONS:
            return self._select_option_by_index(SELECT_ANSWER_ACTIONS[action_id])
        return False

    def _select_option_by_index(self, index: int) -> bool:
        if not self.questions or index >= len(self.option_widgets):
            return False
        question = self.questions[self.current_index]
        if question.question_type == "fill_blank":
            return False
        widget = self.option_widgets[index]
        widget.setChecked(not widget.isChecked() if question.question_type == "multiple" else True)
        return True

    def _start_exam(self) -> None:
        category_ids = self._selected_category_ids_for_query()
        self.questions = self.window.service.build_exam(
            None,
            category_ids=category_ids,
            shuffle_questions=self.shuffle_questions.isChecked(),
            counts_by_type=self._exam_counts_by_type(),
        )
        if not self.questions:
            QMessageBox.information(self, "考试模式", "当前范围没有题目，请先勾选题库或导入题库。")
            return
        self.exam_category_ids = None if category_ids is None else list(category_ids)
        self.exam_category_id = self._round_category_id(category_ids)
        self.current_index = 0
        self.answers = {}
        self.round_id = (
            self.window.database.create_practice_round(
                self.exam_category_id,
                source="exam",
                title="考试模式",
                question_ids=[question.id for question in self.questions],
            )
            if self.questions
            else None
        )
        self.option_orders = {
            question.id: display_options(question, shuffle=self.shuffle_options.isChecked())
            for question in self.questions
        }
        self.result_text.clear()
        self.config_panel.setVisible(False)
        self.config_action_bar.setVisible(False)
        self.exam_panel.setVisible(True)
        self._render_current()
        self._save_exam_state()

    def _back_to_config(self) -> None:
        self.config_panel.setVisible(True)
        self.config_action_bar.setVisible(True)
        self.exam_panel.setVisible(False)

    def _render_current(self) -> None:
        clear_layout(self.options_area)
        self.option_widgets = []
        self.blank_inputs = []
        if not self.questions:
            self.progress_label.setText("暂无考试题目")
            self.question_label.setText("当前范围没有题目，请先导入题库或选择其他目录。")
            return
        question = self.questions[self.current_index]
        self.progress_label.setText(
            f"第 {self.current_index + 1} / {len(self.questions)} 题 · {question.type_label}"
        )
        self.question_label.setText(question.stem)
        selected_answer = self.answers.get(question.id, "")
        self._rendering_options = True
        try:
            if question.question_type == "fill_blank":
                self._render_exam_blank_inputs(question, selected_answer)
            elif question.has_option_images:
                self.option_widgets.extend(
                    render_image_choice_options(
                        self.options_area,
                        self.window.database,
                        question,
                        selected_answer,
                        self._exam_option_changed,
                    )
                )
            else:
                for option in self.option_orders[question.id]:
                    widget = AnswerOption(option, multiple=question.question_type == "multiple")
                    widget.setChecked(option.label in selected_answer)
                    widget.selectedChanged.connect(
                        lambda widget=widget, self=self: self._exam_option_changed(widget)
                    )
                    self.option_widgets.append(widget)
                    self.options_area.addWidget(widget)
        finally:
            self._rendering_options = False
        self.options_area.addStretch(1)

    def _render_exam_blank_inputs(self, question: Question, stored_answer: str) -> None:
        stored_values = split_fill_blank_values(stored_answer)
        answer_count = max(1, fill_blank_count(question.answer_text))
        for index in range(answer_count):
            edit = QLineEdit()
            edit.setPlaceholderText(f"第 {index + 1} 空")
            if index < len(stored_values):
                edit.setText(stored_values[index])
            edit.textChanged.connect(self._exam_blank_changed)
            self.blank_inputs.append(edit)
            self.options_area.addWidget(edit)

    def _exam_option_changed(self, changed_widget: AnswerOption) -> None:
        if not self.questions or self._rendering_options:
            return
        question = self.questions[self.current_index]
        if question.question_type != "multiple" and changed_widget.isChecked():
            for widget in self.option_widgets:
                if widget is not changed_widget:
                    widget.setChecked(False)
            if self.exam_auto_next.isChecked() and self.current_index < len(self.questions) - 1:
                self._save_current_answer()
                self.current_index += 1
                self._render_current()
                self._save_exam_state()
                return
        self._save_current_answer()
        self._save_exam_state()

    def _exam_blank_changed(self, *_args) -> None:
        if not self.questions or self._rendering_options:
            return
        self._save_current_answer()
        self._save_exam_state()

    def _save_current_answer(self) -> None:
        if not self.questions:
            return
        question = self.questions[self.current_index]
        if question.question_type == "fill_blank":
            selected = [edit.text() for edit in self.blank_inputs]
        else:
            selected = [
                widget.answer_label()
                for widget in self.option_widgets
                if widget.isChecked()
            ]
        self.answers[question.id] = normalize_answer(question.question_type, selected)

    def _move(self, delta: int) -> None:
        if not self.questions:
            return
        self._save_current_answer()
        self.current_index = max(0, min(len(self.questions) - 1, self.current_index + delta))
        self._render_current()
        self._save_exam_state()

    def _submit_exam(self) -> None:
        if not self.questions:
            return
        self._save_current_answer()
        unanswered = [
            q for q in self.questions
            if not answer_is_complete(q.question_type, self.answers.get(q.id, ""))
        ]
        if unanswered and not self.allow_unanswered.isChecked():
            result = QMessageBox.question(
                self,
                "确认交卷",
                f"还有 {len(unanswered)} 道题未作答，是否交卷？",
            )
            if result != QMessageBox.StandardButton.Yes:
                return
        exam_id = datetime.now().strftime("exam-%Y%m%d-%H%M%S")
        correct_count = 0
        detail_lines: list[str] = []
        for index, question in enumerate(self.questions, start=1):
            selected = self.answers.get(question.id, "")
            correct = is_correct(question, selected)
            if correct:
                correct_count += 1
            self.window.service.answer_question(
                question,
                selected,
                mode="exam",
                exam_id=exam_id,
                practice_round_id=self.round_id,
            )
            expected = normalize_answer(question.question_type, question.answer_text)
            image_note = (
                f"图片选项 {len(question.option_images)} 张；"
                if question.has_option_images
                else ""
            )
            detail_lines.append(
                f"{index}. {'正确' if correct else '错误'} "
                f"{image_note}你的答案：{format_answer(question.question_type, selected) or '未作答'}；"
                f"正确答案：{format_answer(question.question_type, expected)}"
            )
        score = round(correct_count / len(self.questions) * 100, 1)
        summary = f"得分：{score}，正确 {correct_count} / {len(self.questions)}"
        self.result_text.setPlainText(
            summary + ("\n" + "\n".join(detail_lines) if self.show_exam_detail.isChecked() else "")
        )
        self.window.invalidate_data_pages(refresh_current=False)
        self.window.database.set_setting("exam_session_state", "")
        QMessageBox.information(self, "考试结果", summary)

    def _save_exam_state(self) -> None:
        if self.window.database.get_setting("remember_exam_progress", "1") != "1":
            return
        if not self.questions:
            return
        state = {
            "version": 1,
            "category_id": self.exam_category_id,
            "category_ids": self.exam_category_ids,
            "question_ids": [question.id for question in self.questions],
            "current_index": self.current_index,
            "answers": {str(key): value for key, value in self.answers.items()},
            "option_orders": {
                str(question_id): [option.label for option in options]
                for question_id, options in self.option_orders.items()
            },
            "round_id": self.round_id,
            "counts_by_type": self._exam_counts_by_type(),
            "shuffle_questions": self.shuffle_questions.isChecked(),
            "shuffle_options": self.shuffle_options.isChecked(),
            "allow_unanswered": self.allow_unanswered.isChecked(),
            "show_detail": self.show_exam_detail.isChecked(),
            "auto_next": self.exam_auto_next.isChecked(),
        }
        self.window.database.set_setting(
            "exam_session_state",
            json.dumps(state, ensure_ascii=False),
        )

    def save_before_close(self) -> None:
        if self.questions and self.exam_panel.isVisible():
            self._save_current_answer()
            self._save_exam_state()

    def _restore_exam_state(self) -> bool:
        if self.window.database.get_setting("remember_exam_progress", "1") != "1":
            return False
        raw = self.window.database.get_setting("exam_session_state", "")
        if not raw:
            return False
        try:
            state = json.loads(raw)
        except json.JSONDecodeError:
            return False
        question_ids = [int(item) for item in state.get("question_ids", [])]
        if not question_ids:
            return False
        loaded = self.window.database.get_questions(question_ids=question_ids)
        by_id = {question.id: question for question in loaded}
        self.questions = [by_id[question_id] for question_id in question_ids if question_id in by_id]
        if not self.questions:
            return False
        saved_category_id = state.get("category_id")
        self.exam_category_id = None if saved_category_id is None else int(saved_category_id)
        if "category_ids" in state:
            raw_category_ids = state.get("category_ids")
            self.exam_category_ids = (
                None
                if raw_category_ids is None
                else [int(item) for item in raw_category_ids]
            )
        else:
            self.exam_category_ids = (
                None if self.exam_category_id is None else [self.exam_category_id]
            )
        self._set_checked_category_ids(self.exam_category_ids)
        self.current_index = max(0, min(len(self.questions) - 1, int(state.get("current_index", 0))))
        self.answers = {
            int(key): str(value)
            for key, value in dict(state.get("answers", {})).items()
        }
        self.round_id = state.get("round_id")
        if self.round_id is not None:
            saved_round_id = int(self.round_id)
            mapped_round = self.window.database.get_practice_round(saved_round_id)
            if mapped_round is None or mapped_round.source != "exam":
                mapped_round = next(
                    (
                        round_item
                        for round_item in self.window.database.list_practice_rounds(source="exam")
                        if round_item.wrong_round_id == saved_round_id
                    ),
                    None,
                )
            self.round_id = mapped_round.id if mapped_round is not None else None
        if self.round_id is None:
            self.round_id = self.window.database.create_practice_round(
                self.exam_category_id,
                source="exam",
                title="考试模式",
                question_ids=[question.id for question in self.questions],
                current_index=self.current_index,
            )
        counts_by_type = self._restored_counts_by_type(state)
        self.single_count.setValue(counts_by_type["single"])
        self.multiple_count.setValue(counts_by_type["multiple"])
        self.true_false_count.setValue(counts_by_type["true_false"])
        self.fill_blank_count.setValue(counts_by_type["fill_blank"])
        self.shuffle_questions.setChecked(bool(state.get("shuffle_questions", self.shuffle_questions.isChecked())))
        self.shuffle_options.setChecked(bool(state.get("shuffle_options", self.shuffle_options.isChecked())))
        self.allow_unanswered.setChecked(bool(state.get("allow_unanswered", self.allow_unanswered.isChecked())))
        self.show_exam_detail.setChecked(bool(state.get("show_detail", self.show_exam_detail.isChecked())))
        self.exam_auto_next.setChecked(bool(state.get("auto_next", self.exam_auto_next.isChecked())))
        saved_orders = dict(state.get("option_orders", {}))
        self.option_orders = {
            question.id: self._options_for_saved_order(
                question,
                [str(label) for label in saved_orders.get(str(question.id), [])],
            )
            for question in self.questions
        }
        self.result_text.clear()
        self.config_panel.setVisible(False)
        self.config_action_bar.setVisible(False)
        self.exam_panel.setVisible(True)
        self._update_exam_summary()
        self._render_current()
        return True

    def _options_for_saved_order(self, question: Question, labels: Sequence[str]) -> tuple[Option, ...]:
        default_options = display_options(question)
        by_label = {option.label: option for option in default_options}
        ordered = [by_label[label] for label in labels if label in by_label]
        ordered_labels = {option.label for option in ordered}
        ordered.extend(option for option in default_options if option.label not in ordered_labels)
        return tuple(ordered)

    def _restored_counts_by_type(self, state: dict) -> dict[str, int]:
        raw_counts = state.get("counts_by_type")
        if isinstance(raw_counts, dict):
            return {
                "single": int(raw_counts.get("single", 0)),
                "multiple": int(raw_counts.get("multiple", 0)),
                "true_false": int(raw_counts.get("true_false", 0)),
                "fill_blank": int(raw_counts.get("fill_blank", 0)),
            }
        counts = {question_type: 0 for question_type in QUESTION_TYPE_ORDER}
        for question in self.questions:
            if question.question_type in counts:
                counts[question.question_type] += 1
        return counts
