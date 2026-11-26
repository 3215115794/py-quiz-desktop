from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Sequence

from PySide6.QtCore import QEvent, QModelIndex, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QIntValidator, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QButtonGroup,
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
from ...models import Category, ImportResult, Option, PracticeRound, QUESTION_TYPE_LABELS, QUESTION_TYPE_ORDER, Question, QuestionListRow, WrongQuestionListRow, WrongRound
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
    StyledComboBox,
    clear_grid_layout,
    clear_layout,
    load_categories,
    make_panel,
    page_layout,
    refresh_style,
    render_image_choice_options,
    set_combo_value,
)
from ..table import CheckableTableModel, ReadOnlyTableModel, SmoothTableView, TableColumnSpec


class QuestionListPage(QWidget):
    title = ""
    subtitle = ""
    empty_text = "暂无题目"

    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.window = window
        self.table_model = ReadOnlyTableModel(
            (
                TableColumnSpec(
                    "题号",
                    lambda row: row.id,
                    width=76,
                    alignment=Qt.AlignmentFlag.AlignCenter,
                ),
                TableColumnSpec(
                    "类型",
                    lambda row: row.type_label,
                    width=96,
                    alignment=Qt.AlignmentFlag.AlignCenter,
                ),
                TableColumnSpec(
                    "题干",
                    lambda row: row.stem.replace("\n", " "),
                    stretch=True,
                    tooltip=lambda row: row.stem,
                ),
                TableColumnSpec(
                    "错误轮次数",
                    lambda row: row.wrong_round_count,
                    width=118,
                    alignment=Qt.AlignmentFlag.AlignCenter,
                ),
                TableColumnSpec(
                    "状态",
                    lambda row: row.status_label,
                    width=92,
                    alignment=Qt.AlignmentFlag.AlignCenter,
                    foreground=lambda row: "#0f8a72" if row.last_correct else "#b54708",
                ),
            ),
            row_id=lambda row: row.id,
        )
        self.table = SmoothTableView(self.table_model)
        self.empty_label = QLabel(self.empty_text)
        self.empty_label.setObjectName("EmptyState")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table_stack = QStackedWidget()
        self.table_stack.addWidget(self.empty_label)
        self.table_stack.addWidget(self.table)
        self.result_count = QLabel("0 道题")
        self.result_count.setObjectName("Subtitle")
        self.selection_count = QLabel("已选 0 道")
        self.selection_count.setObjectName("Subtitle")

        practice = QPushButton("练习选中题目")
        practice.setObjectName("PrimaryButton")
        practice.clicked.connect(self._practice_selected)
        practice.setEnabled(False)
        self.practice_button = practice
        refresh = QPushButton("刷新")
        refresh.clicked.connect(self.refresh)

        toolbar = make_panel("ListToolbar")
        toolbar_layout = QHBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(18, 12, 18, 12)
        toolbar_layout.setSpacing(12)
        title_group = QVBoxLayout()
        title_group.setContentsMargins(0, 0, 0, 0)
        title_group.setSpacing(2)
        section_title = QLabel(f"{self.title}列表")
        section_title.setObjectName("SectionTitle")
        title_group.addWidget(section_title)
        title_group.addWidget(self.result_count)
        toolbar_layout.addLayout(title_group)
        toolbar_layout.addStretch(1)
        filters = QHBoxLayout()
        filters.setSpacing(12)
        self._setup_filters(filters)
        if filters.count():
            toolbar_layout.addLayout(filters)

        footer = make_panel("ActionStrip")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(14, 10, 14, 10)
        footer_layout.setSpacing(10)
        footer_layout.addWidget(self.selection_count)
        footer_layout.addStretch(1)
        footer_layout.addWidget(refresh)
        footer_layout.addWidget(practice)

        layout = page_layout(self.title, "", self.window, show_title=False)
        self.content_layout = layout
        layout.addWidget(toolbar)
        layout.addWidget(self.table_stack, 1)
        layout.addWidget(footer)
        self.setLayout(layout)
        self.table.selectionModel().selectionChanged.connect(
            lambda *_args: self._update_selection_summary()
        )

    def _setup_filters(self, layout: QHBoxLayout) -> None:
        return

    def refresh(self) -> None:
        questions = self._load_questions()
        self.table.set_rows(questions, preserve_selection=True)
        self.result_count.setText(f"{len(questions)} 道题")
        self.table_stack.setCurrentWidget(self.table if questions else self.empty_label)
        self._update_selection_summary()

    def _update_selection_summary(self) -> None:
        selected_count = len(self.table.selected_row_ids())
        self.selection_count.setText(f"已选 {selected_count} 道")
        self.practice_button.setEnabled(selected_count > 0)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        compact = self.width() < 900
        self.content_layout.setContentsMargins(28, 12 if compact else 16, 28, 20)

    def _load_questions(self) -> list[QuestionListRow]:
        raise NotImplementedError

    def _practice_selected(self) -> None:
        ids = [int(question_id) for question_id in self.table.selected_row_ids()]
        if not ids:
            QMessageBox.information(self, self.title, "请先选择题目。")
            return
        self.window.show_practice(question_ids=ids, title=f"{self.title}练习")


class WrongRoundExportDialog(QDialog):
    def __init__(
        self,
        rounds: Sequence[WrongRound | PracticeRound],
        *,
        checked_round_ids: Sequence[int],
        parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("选择导出轮次")
        self.resize(760, 520)
        self.rounds = list(rounds)
        checked_ids = {int(round_id) for round_id in checked_round_ids}
        self.table_model = CheckableTableModel(
            (
                TableColumnSpec("导出", lambda _row: "", width=64),
                TableColumnSpec("题库", lambda row: row.category_path, stretch=True),
                TableColumnSpec(
                    "类型",
                    lambda row: {"practice": "刷题", "exam": "考试", "wrong": "错题再练"}.get(
                        row.source,
                        row.source,
                    ),
                    width=96,
                    alignment=Qt.AlignmentFlag.AlignCenter,
                ),
                TableColumnSpec(
                    "轮次",
                    lambda row: f"第 {row.round_number} 轮",
                    width=104,
                    alignment=Qt.AlignmentFlag.AlignCenter,
                ),
                TableColumnSpec(
                    "错题数",
                    lambda row: (
                        row.wrong_question_count
                        if isinstance(row, PracticeRound)
                        else row.wrong_count
                    ),
                    width=88,
                    alignment=Qt.AlignmentFlag.AlignCenter,
                ),
            ),
            row_id=lambda row: row.id,
            checked_ids=checked_ids,
            rows=self.rounds,
        )
        self.table = SmoothTableView(
            self.table_model,
            selection_mode=QAbstractItemView.SelectionMode.SingleSelection,
        )

        select_all = QPushButton("全选")
        select_all.clicked.connect(lambda: self._set_all_checked(True))
        select_none = QPushButton("全不选")
        select_none.clicked.connect(lambda: self._set_all_checked(False))
        export_button = QPushButton("导出选中轮次")
        export_button.setObjectName("PrimaryButton")
        export_button.clicked.connect(self._accept_if_has_selection)
        cancel_button = QPushButton("取消")
        cancel_button.clicked.connect(self.reject)

        buttons = QHBoxLayout()
        buttons.addWidget(select_all)
        buttons.addWidget(select_none)
        buttons.addStretch(1)
        buttons.addWidget(export_button)
        buttons.addWidget(cancel_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        title = QLabel("选择要导出的错题轮次")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)
        layout.addWidget(self.table, 1)
        layout.addLayout(buttons)

    def selected_round_ids(self) -> list[int]:
        return [int(round_id) for round_id in self.table_model.checked_ids()]

    def _set_all_checked(self, checked: bool) -> None:
        self.table_model.set_all_checked(checked)

    def _accept_if_has_selection(self) -> None:
        if not self.selected_round_ids():
            QMessageBox.information(self, "选择导出轮次", "请至少选择一个错题轮次。")
            return
        self.accept()


class WrongQuestionPreviewDialog(QDialog):
    def __init__(
        self,
        database: QuizDatabase,
        question: Question,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("错题详情")
        self.setModal(False)
        self.resize(820, 680)
        self.setMinimumSize(620, 460)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(22, 22, 22, 22)
        content_layout.setSpacing(16)

        type_label = QLabel(f"{question.type_label} · 题号 {question.id}")
        type_label.setObjectName("Subtitle")
        content_layout.addWidget(type_label)

        stem = QLabel(question.stem)
        stem.setObjectName("QuestionStem")
        stem.setWordWrap(True)
        stem.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        content_layout.addWidget(stem)

        if question.has_option_images:
            image_count = len(question.option_images)
            for image_index, image in enumerate(question.option_images, start=1):
                caption = QLabel(f"图片选项 {image_index} / {image_count}")
                caption.setObjectName("Subtitle")
                content_layout.addWidget(caption)
                content_layout.addWidget(
                    ImageOptionLabel(database.resolve_media_path(image.image_path))
                )

            option_labels = [option.label for option in display_options(question)]
            if option_labels:
                labels = QLabel(f"选项标签：{' / '.join(option_labels)}")
                labels.setWordWrap(True)
                content_layout.addWidget(labels)
        else:
            options = display_options(question)
            if options:
                options_title = QLabel("选项")
                options_title.setObjectName("Subtitle")
                content_layout.addWidget(options_title)
                for option in options:
                    option_label = QLabel(f"{option.label}. {option.content}")
                    option_label.setWordWrap(True)
                    option_label.setTextInteractionFlags(
                        Qt.TextInteractionFlag.TextSelectableByMouse
                    )
                    content_layout.addWidget(option_label)

        answer = QLabel(
            f"正确答案：{format_answer(question.question_type, question.answer_text)}"
        )
        answer.setObjectName("AnswerResult")
        answer.setProperty("outcome", "correct")
        answer.setWordWrap(True)
        content_layout.addWidget(answer)
        content_layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)

        close_button = QPushButton("关闭")
        close_button.clicked.connect(self.close)
        button_row = QHBoxLayout()
        button_row.addStretch(1)
        button_row.addWidget(close_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        layout.addWidget(scroll, 1)
        layout.addLayout(button_row)


class WrongBookPage(QWidget):
    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.window = window
        self.all_rounds: list[PracticeRound] = []
        self.category_groups: list[tuple[int | None, str]] = []
        self.visible_rounds: list[PracticeRound] = []
        self.practice_rounds_for_wrong: list[PracticeRound] = []
        self.detail_rows: list[WrongQuestionListRow] = []
        self.detail_status = "all"
        self.question_detail_dialog: WrongQuestionPreviewDialog | None = None
        self.category_combo = StyledComboBox()
        self.category_combo.currentIndexChanged.connect(self._load_sources_for_category)
        self.source_combo = StyledComboBox()
        self.source_combo.currentIndexChanged.connect(self._load_rounds_for_filters)
        self.practice_round_combo = StyledComboBox()
        self.round_model = ReadOnlyTableModel(
            (
                TableColumnSpec("轮次", lambda row: f"第 {row.round_number} 轮", stretch=True),
                TableColumnSpec("来源", lambda row: self._source_label(row.source), stretch=True),
                TableColumnSpec("错题", lambda row: row.wrong_question_count, stretch=True),
                TableColumnSpec("待订正", lambda row: row.pending_correction_count, stretch=True),
            ),
            row_id=lambda row: row.id,
        )
        self.round_table = SmoothTableView(
            self.round_model,
            selection_mode=QAbstractItemView.SelectionMode.SingleSelection,
        )
        self.round_table.selectionModel().selectionChanged.connect(
            lambda *_args: self._load_selected_round()
        )

        self.detail_model = ReadOnlyTableModel(
            (
                TableColumnSpec(
                    "题号",
                    lambda row: row.question_id,
                    width=60,
                    alignment=Qt.AlignmentFlag.AlignCenter,
                ),
                TableColumnSpec(
                    "类型",
                    lambda row: row.type_label,
                    width=68,
                    alignment=Qt.AlignmentFlag.AlignCenter,
                ),
                TableColumnSpec(
                    "本轮错误次数",
                    lambda row: row.wrong_attempt_count,
                    stretch=True,
                    alignment=Qt.AlignmentFlag.AlignCenter,
                ),
                TableColumnSpec(
                    "状态",
                    lambda row: row.status_label,
                    width=68,
                    alignment=Qt.AlignmentFlag.AlignCenter,
                    foreground=lambda row: "#0f8a72" if row.is_corrected else "#b54708",
                ),
            ),
            row_id=lambda row: row.question_id,
        )
        self.detail_table = SmoothTableView(
            self.detail_model,
            selection_mode=QAbstractItemView.SelectionMode.SingleSelection,
        )
        self.detail_table.clicked.connect(self._show_question_detail)
        self.detail_filter_group = QButtonGroup(self)
        self.detail_filter_group.setExclusive(True)
        self.detail_filter_buttons: dict[str, QPushButton] = {}
        detail_filter_row = QHBoxLayout()
        detail_filter_row.setSpacing(0)
        for status, label in (("all", "全部"), ("pending", "待订正"), ("corrected", "已订正")):
            button = QPushButton(label)
            button.setObjectName("SegmentedButton")
            button.setCheckable(True)
            button.clicked.connect(
                lambda checked=False, selected=status: self._set_detail_status(selected)
            )
            self.detail_filter_group.addButton(button)
            self.detail_filter_buttons[status] = button
            detail_filter_row.addWidget(button)
        detail_filter_row.addStretch(1)
        self.detail_filter_buttons["all"].setChecked(True)

        refresh = QPushButton("刷新")
        refresh.clicked.connect(self.refresh)
        continue_practice_round = QPushButton("继续再练轮次")
        continue_practice_round.clicked.connect(self._continue_practice_round)
        practice_round = QPushButton("开始本轮错题再练")
        practice_round.setObjectName("PrimaryButton")
        practice_round.clicked.connect(self._practice_round)
        delete_round = QPushButton("从错题本隐藏")
        delete_round.setObjectName("DangerButton")
        delete_round.clicked.connect(self._delete_round)
        export_book = QPushButton("导出错题本")
        export_book.clicked.connect(self._export_wrong_book)
        import_book = QPushButton("导入错题本")
        import_book.clicked.connect(self._import_wrong_book)
        self.confirm_delete = QCheckBox("删除前确认")
        self.confirm_delete.setChecked(
            self.window.database.get_setting("confirm_delete_wrong_round", "1") == "1"
        )

        layout = page_layout("错题本", "", self.window, show_title=False)
        self.content_layout = layout
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("WrongBookWorkspace")
        left = make_panel("WrongRoundPanel")
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(14, 14, 14, 14)
        left_layout.setSpacing(10)
        round_title = QLabel("错题轮次")
        round_title.setObjectName("SectionTitle")
        left_layout.addWidget(round_title)
        round_filters = QGridLayout()
        round_filters.setHorizontalSpacing(10)
        round_filters.setVerticalSpacing(8)
        round_filters.addWidget(QLabel("题库"), 0, 0)
        round_filters.addWidget(self.category_combo, 0, 1)
        round_filters.addWidget(QLabel("来源"), 1, 0)
        round_filters.addWidget(self.source_combo, 1, 1)
        round_filters.setColumnStretch(1, 1)
        left_layout.addLayout(round_filters)
        left_layout.addWidget(self.round_table, 1)

        round_actions = QGridLayout()
        round_actions.setHorizontalSpacing(8)
        round_actions.setVerticalSpacing(8)
        round_actions.addWidget(delete_round, 0, 0)
        round_actions.addWidget(self.confirm_delete, 0, 1)
        round_actions.addWidget(export_book, 1, 0)
        round_actions.addWidget(import_book, 1, 1)
        round_actions.setColumnStretch(0, 1)
        round_actions.setColumnStretch(1, 1)
        left_layout.addLayout(round_actions)

        right = make_panel("WrongDetailPanel")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(14, 14, 14, 14)
        right_layout.setSpacing(10)
        detail_heading = QVBoxLayout()
        detail_heading.setSpacing(2)
        detail_title = QLabel("本轮错题")
        detail_title.setObjectName("SectionTitle")
        detail_hint = QLabel("点击题目查看详情")
        detail_hint.setObjectName("Subtitle")
        detail_heading.addWidget(detail_title)
        detail_heading.addWidget(detail_hint)
        right_layout.addLayout(detail_heading)
        right_layout.addLayout(detail_filter_row)
        right_layout.addWidget(self.detail_table, 1)

        practice_actions = QGridLayout()
        practice_actions.setHorizontalSpacing(8)
        practice_actions.setVerticalSpacing(8)
        practice_actions.addWidget(QLabel("再练轮次"), 0, 0)
        practice_actions.addWidget(self.practice_round_combo, 0, 1, 1, 3)
        practice_actions.addWidget(continue_practice_round, 1, 0)
        practice_actions.addWidget(practice_round, 1, 1, 1, 2)
        practice_actions.addWidget(refresh, 1, 3)
        practice_actions.setColumnStretch(1, 1)
        practice_actions.setColumnStretch(2, 1)
        right_layout.addLayout(practice_actions)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 4)
        splitter.setSizes([420, 620])
        layout.addWidget(splitter, 1)
        self.setLayout(layout)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        compact = self.width() < 900
        self.content_layout.setContentsMargins(28, 12 if compact else 16, 28, 20)

    def refresh(self) -> None:
        self.all_rounds = self.window.database.list_wrongbook_rounds()
        current_category = self.category_combo.currentData()
        groups: dict[int | None, str] = {}
        for round_item in self.all_rounds:
            groups[round_item.category_id] = round_item.category_path
        self.category_groups = sorted(groups.items(), key=lambda item: item[1])
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        for category_id, category_path in self.category_groups:
            self.category_combo.addItem(category_path, category_id)
        self.category_combo.blockSignals(False)
        if current_category is not None:
            set_combo_value(self.category_combo, current_category)
        self._load_sources_for_category()

    def _load_sources_for_category(self, *_args) -> None:
        current_source = self.source_combo.currentData()
        category_id = self.category_combo.currentData()
        available_sources = sorted(
            {
                round_item.source
                for round_item in self.all_rounds
                if round_item.category_id == category_id
            },
            key=lambda source: 0 if source == "practice" else 1,
        )
        self.source_combo.blockSignals(True)
        self.source_combo.clear()
        self.source_combo.addItem("全部来源", "all")
        for source in available_sources:
            self.source_combo.addItem(self._source_label(source), source)
        self.source_combo.blockSignals(False)
        if current_source is not None and current_source in {"all", *available_sources}:
            set_combo_value(self.source_combo, current_source)
        self._load_rounds_for_filters()

    def _load_rounds_for_filters(self, *_args) -> None:
        category_id = self.category_combo.currentData()
        source = self.source_combo.currentData()
        if source is None:
            self.visible_rounds = []
        else:
            self.visible_rounds = [
                round_item
                for round_item in self.all_rounds
                if (source == "all" or round_item.source == source)
                and round_item.category_id == category_id
            ]
            self.visible_rounds.sort(key=lambda round_item: round_item.round_number, reverse=True)
        self.round_table.set_rows(self.visible_rounds, preserve_scroll=False)
        self.round_table.clearSelection()
        self.round_table.setCurrentIndex(QModelIndex())
        self.detail_rows = []
        self._apply_detail_filter()
        self._load_practice_rounds_for_selected_wrong_round(None)

    @staticmethod
    def _source_label(source: str) -> str:
        return {"practice": "刷题", "exam": "考试", "wrong": "错题再练"}.get(source, source)

    def _selected_round_id(self) -> int | None:
        round_id = self.round_table.current_row_id()
        return int(round_id) if round_id is not None else None

    def _load_practice_rounds_for_selected_wrong_round(self, round_id: int | None) -> None:
        self.practice_round_combo.blockSignals(True)
        self.practice_round_combo.clear()
        self.practice_rounds_for_wrong = []
        if round_id is not None:
            self.practice_rounds_for_wrong = self.window.database.list_practice_rounds(
                source="wrong",
                parent_round_id=round_id,
            )
            for round_item in self.practice_rounds_for_wrong:
                self.practice_round_combo.addItem(self._practice_round_label(round_item), round_item.id)
        self.practice_round_combo.blockSignals(False)

    def _practice_round_label(self, round_item: PracticeRound) -> str:
        updated_at = round_item.updated_at.replace("T", " ")[:16]
        return (
            f"第 {round_item.round_number} 轮 · 错题再练 · "
            f"已答 {round_item.answered_count}/{round_item.total_count} · {updated_at}"
        )

    def _selected_practice_round_id(self) -> int | None:
        round_id = self.practice_round_combo.currentData()
        return int(round_id) if round_id is not None else None

    def _load_selected_round(self) -> None:
        round_id = self._selected_round_id()
        self._load_practice_rounds_for_selected_wrong_round(round_id)
        self.detail_rows = (
            self.window.database.list_round_wrong_rows(round_id)
            if round_id is not None
            else []
        )
        self._apply_detail_filter()

    def _set_detail_status(self, status: str) -> None:
        if status not in {"all", "pending", "corrected"}:
            return
        self.detail_status = status
        self._apply_detail_filter()

    def _apply_detail_filter(self) -> None:
        rows = [
            row
            for row in self.detail_rows
            if self.detail_status == "all" or row.correction_status == self.detail_status
        ]
        self.detail_table.set_rows(rows, preserve_scroll=False)
        counts = {
            "all": len(self.detail_rows),
            "pending": sum(row.correction_status == "pending" for row in self.detail_rows),
            "corrected": sum(row.correction_status == "corrected" for row in self.detail_rows),
        }
        labels = {"all": "全部", "pending": "待订正", "corrected": "已订正"}
        for status, button in self.detail_filter_buttons.items():
            button.setText(f"{labels[status]} {counts[status]}")

    def _show_question_detail(self, index: QModelIndex | None = None) -> None:
        question_id = (
            self.detail_model.row_id_at(index.row())
            if index is not None and index.isValid()
            else self.detail_table.current_row_id()
        )
        question = self.window.database.get_question(question_id) if question_id else None
        if question is None:
            return
        if self.question_detail_dialog is not None:
            self.question_detail_dialog.close()
        dialog = WrongQuestionPreviewDialog(self.window.database, question, self)
        self.question_detail_dialog = dialog
        dialog.finished.connect(
            lambda _result, current=dialog: self._clear_question_detail_dialog(current)
        )
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _clear_question_detail_dialog(self, dialog: WrongQuestionPreviewDialog) -> None:
        if self.question_detail_dialog is dialog:
            self.question_detail_dialog = None

    def _delete_round(self) -> None:
        round_id = self._selected_round_id()
        if round_id is None:
            QMessageBox.information(self, "错题本", "请先选择一个错题轮次。")
            return
        if self.confirm_delete.isChecked():
            result = QMessageBox.question(
                self,
                "隐藏错题轮次",
                "确认从错题本隐藏选中的轮次吗？答题历史和题目数据仍会保留。",
            )
            if result != QMessageBox.StandardButton.Yes:
                return
        self.window.database.hide_wrongbook_round(round_id)
        self.refresh()
        self.window.invalidate_data_pages(refresh_current=False)

    def _export_wrong_book(self) -> None:
        rounds = self.window.database.list_wrongbook_rounds()
        if not rounds:
            QMessageBox.information(self, "导出错题本", "当前没有可导出的错题轮次。")
            return
        default_checked_ids = [round_item.id for round_item in self.visible_rounds] or [
            round_item.id for round_item in rounds
        ]
        dialog = WrongRoundExportDialog(
            rounds,
            checked_round_ids=default_checked_ids,
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        round_ids = dialog.selected_round_ids()
        if not round_ids:
            QMessageBox.information(self, "导出错题本", "请至少选择一个错题轮次。")
            return
        default_path = self.window.database.exports_dir / default_wrong_book_docx_export_name()
        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "导出错题本",
            str(default_path),
            "Word 文档 (*.docx);;可导入错题本 (*.pyquiz-wrongbook.json *.json);;JSON 文件 (*.json)",
        )
        if not path:
            return
        target = Path(path)
        try:
            if "Word" in selected_filter or target.suffix.lower() in {".docx", ".doc"}:
                if target.suffix.lower() not in {".docx", ".doc"}:
                    target = target.with_suffix(".docx")
                if target.suffix.lower() == ".doc":
                    target = target.with_suffix(".docx")
                result = export_wrong_book_docx(self.window.database, target, round_ids=round_ids)
            else:
                if not target.name.lower().endswith(".json"):
                    target = target.with_name(f"{target.name}.pyquiz-wrongbook.json")
                result = export_wrong_book(self.window.database, target, round_ids=round_ids)
        except (OSError, WrongBookIOError) as exc:
            QMessageBox.warning(self, "导出错题本", str(exc))
            return
        QMessageBox.information(
            self,
            "导出错题本",
            f"已导出 {result.round_count} 个错题轮次、{result.item_count} 道错题。\n{target}",
        )

    def _import_wrong_book(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "导入错题本",
            str(self.window.database.exports_dir),
            "错题本文件 (*.pyquiz-wrongbook.json *.json);;JSON 文件 (*.json)",
        )
        if not path:
            return
        try:
            result = import_wrong_book(self.window.database, path)
        except (OSError, WrongBookIOError) as exc:
            QMessageBox.warning(self, "导入错题本", str(exc))
            return
        self.refresh()
        self.window.invalidate_data_pages(refresh_current=False)
        QMessageBox.information(
            self,
            "导入错题本",
            (
                f"已导入 {result.round_count} 个错题轮次、{result.item_count} 道错题。\n"
                f"新建题目 {result.created_question_count} 道，复用题目 {result.reused_question_count} 道。"
            ),
        )

    def _continue_practice_round(self) -> None:
        practice_round_id = self._selected_practice_round_id()
        if practice_round_id is None:
            QMessageBox.information(self, "错题本", "当前错题轮次没有可继续的错题练习轮次。")
            return
        self.window.show_practice(practice_round_id=practice_round_id)

    def _practice_round(self) -> None:
        round_id = self._selected_round_id()
        round_item = self.round_table.current_row()
        if round_item is None or round_id is None:
            QMessageBox.information(self, "错题本", "请先选择一个错题轮次。")
            return
        entries = self.window.database.get_round_wrong_questions(round_id)
        if not entries:
            QMessageBox.information(self, "错题本", "这一轮没有可练习的错题。")
            return
        self.window.show_practice(
            category_id=round_item.category_id,
            question_ids=[entry.question.id for entry in entries],
            title=f"{round_item.category_path} 第 {round_item.round_number} 轮错题",
            source="wrong",
            source_round_id=round_id,
            restore_existing=False,
        )
        self.window.invalidate_pages("wrong", refresh_current=False)


class StarredPage(QuestionListPage):
    title = "重点题"
    subtitle = "刷题时标记的重点题会集中显示在这里，可按题库筛选，也可生成该题库下的重点题子题库。"

    def _setup_filters(self, layout: QHBoxLayout) -> None:
        self.category_combo = StyledComboBox()
        self.category_combo.currentIndexChanged.connect(lambda *_: QuestionListPage.refresh(self))
        export_button = QPushButton("生成重点题子题库")
        export_button.setObjectName("PrimaryButton")
        export_button.clicked.connect(self._create_starred_child_category)
        layout.addWidget(QLabel("题库"))
        layout.addWidget(self.category_combo, 1)
        layout.addWidget(export_button)

    def refresh(self) -> None:
        current = self.category_combo.currentData()
        load_categories(self.category_combo, self.window.database, include_all=True)
        if current is not None:
            set_combo_value(self.category_combo, current)
        super().refresh()

    def _load_questions(self) -> list[QuestionListRow]:
        category_id = self.category_combo.currentData()
        return self.window.database.list_question_rows(category_id, only_starred=True)

    def _create_starred_child_category(self) -> None:
        category_id = self.category_combo.currentData()
        if category_id is None:
            QMessageBox.information(self, "重点题", "请先选择一个具体题库。")
            return
        rows = self.window.database.list_question_rows(category_id, only_starred=True)
        if not rows:
            QMessageBox.information(self, "重点题", "当前题库没有重点题。")
            return
        new_id = self.window.database.create_category_from_questions(
            category_id,
            name="重点题",
            question_ids=[row.id for row in rows],
            description="由重点题自动生成的子题库",
            notes="复制生成，不影响原题库中的题目。",
        )
        self.window.invalidate_data_pages()
        created = next(
            (category for category in self.window.database.list_categories() if category.id == new_id),
            None,
        )
        QMessageBox.information(
            self,
            "重点题",
            f"已生成子题库：{created.path if created else '重点题'}",
        )
