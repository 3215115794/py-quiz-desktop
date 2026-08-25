from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Sequence

from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QIntValidator, QKeySequence, QPainter, QPen, QPixmap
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
    QListView,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStyledItemDelegate,
    QTabWidget,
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


ANSWER_CARD_STATE_ROLE = Qt.ItemDataRole.UserRole + 1


@dataclass(frozen=True)
class AnswerCardEntry:
    global_index: int
    question: Question


class AnswerCardListModel(QAbstractListModel):
    def __init__(self, page: "PracticePage", entries: Sequence[AnswerCardEntry]) -> None:
        super().__init__()
        self.page = page
        self.entries = tuple(entries)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.entries)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.entries):
            return None
        entry = self.entries[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return str(entry.global_index + 1)
        if role == Qt.ItemDataRole.UserRole:
            return entry.global_index
        if role == ANSWER_CARD_STATE_ROLE:
            return self.page.answer_card_state(entry.global_index, entry.question)
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return f"跳转到第 {entry.global_index + 1} 题"
        return None

    def refresh_states(self) -> None:
        if self.entries:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self.entries) - 1, 0),
                [ANSWER_CARD_STATE_ROLE],
            )

    def local_index_for_global(self, global_index: int) -> QModelIndex:
        for row, entry in enumerate(self.entries):
            if entry.global_index == global_index:
                return self.index(row, 0)
        return QModelIndex()


class AnswerCardDelegate(QStyledItemDelegate):
    _COLORS = {
        "normal": ("#ffffff", "#d0d5dd", "#344054"),
        "answered": ("#f2f4f7", "#98a2b3", "#344054"),
        "correct": ("#ecfdf3", "#12b76a", "#067647"),
        "wrong": ("#fef3f2", "#f04438", "#b42318"),
        "starred": ("#fff7ed", "#f59e0b", "#b54708"),
    }

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        state = str(index.data(ANSWER_CARD_STATE_ROLE) or "normal")
        base_state = "normal"
        if "wrong" in state:
            base_state = "wrong"
        elif "correct" in state:
            base_state = "correct"
        elif "starred" in state:
            base_state = "starred"
        elif state == "answered":
            base_state = "answered"
        background, border, text_color = self._COLORS[base_state]
        is_current = state.startswith("current")

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = option.rect.adjusted(4, 4, -4, -4)
        painter.setBrush(QColor(background))
        painter.setPen(QPen(QColor("#2563eb" if is_current else border), 2 if is_current else 1))
        painter.drawRoundedRect(rect, 8, 8)
        font = option.font
        font.setBold(is_current)
        painter.setFont(font)
        painter.setPen(QColor(text_color))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(index.data() or ""))
        painter.restore()

    def sizeHint(self, option, index: QModelIndex) -> QSize:
        return QSize(48, 48)


class AnswerCardDialog(QDialog):
    def __init__(self, page: "PracticePage") -> None:
        super().__init__(page)
        self.page = page
        self.setWindowTitle("答题卡")
        self.setMinimumSize(680, 500)
        self.setModal(False)
        self.models: dict[str, AnswerCardListModel] = {}
        self.views: dict[str, QListView] = {}
        self.type_stats_labels: dict[str, QLabel] = {}
        self.tab_index_by_type: dict[str, int] = {}
        self._signature: tuple[tuple[int, str], ...] = ()

        self.tabs = QTabWidget()
        self.tabs.setObjectName("AnswerCardTabs")
        self.empty_label = QLabel("暂无题目")
        self.empty_label.setObjectName("Subtitle")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setVisible(False)

        legend = QLabel("蓝色为当前题，绿色为答对，红色为答错，橙色为重点题。")
        legend.setObjectName("Subtitle")
        legend.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        layout.addWidget(legend)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.empty_label, 1)
        self.refresh()

    def refresh(self) -> None:
        signature = tuple((question.id, question.question_type) for question in self.page.questions)
        if signature != self._signature:
            self._signature = signature
            self._rebuild_tabs()
        self._sync_button_states()
        self._sync_type_stats()

    def _rebuild_tabs(self) -> None:
        self.models = {}
        self.views = {}
        self.type_stats_labels = {}
        self.tab_index_by_type = {}
        while self.tabs.count():
            widget = self.tabs.widget(0)
            self.tabs.removeTab(0)
            widget.deleteLater()
        if not self.page.questions:
            self.tabs.setVisible(False)
            self.empty_label.setVisible(True)
            return
        self.tabs.setVisible(True)
        self.empty_label.setVisible(False)
        groups = [
            (question_type, QUESTION_TYPE_LABELS[question_type])
            for question_type in QUESTION_TYPE_ORDER
        ]
        for question_type, label in groups:
            indexed = [
                (index, question)
                for index, question in enumerate(self.page.questions)
                if question.question_type == question_type
            ]
            if not indexed:
                continue

            content = QWidget()
            content.setObjectName("AnswerCardTypePage")
            content_layout = QVBoxLayout(content)
            content_layout.setContentsMargins(16, 16, 16, 16)
            content_layout.setSpacing(14)
            stats = QLabel()
            stats.setObjectName("AnswerCardStats")
            stats.setWordWrap(True)
            self.type_stats_labels[question_type] = stats
            content_layout.addWidget(stats)

            entries = tuple(AnswerCardEntry(index, question) for index, question in indexed)
            model = AnswerCardListModel(self.page, entries)
            view = QListView()
            view.setObjectName("AnswerCardList")
            view.setModel(model)
            view.setItemDelegate(AnswerCardDelegate(view))
            view.setViewMode(QListView.ViewMode.IconMode)
            view.setFlow(QListView.Flow.LeftToRight)
            view.setWrapping(True)
            view.setResizeMode(QListView.ResizeMode.Adjust)
            view.setMovement(QListView.Movement.Static)
            view.setUniformItemSizes(True)
            view.setGridSize(QSize(54, 54))
            view.setSpacing(4)
            view.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
            view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            view.clicked.connect(self._jump_from_model)
            self.models[question_type] = model
            self.views[question_type] = view
            content_layout.addWidget(view, 1)

            tab_index = self.tabs.addTab(content, label)
            self.tab_index_by_type[question_type] = tab_index
        self._select_current_type()

    def _sync_button_states(self) -> None:
        for model in self.models.values():
            model.refresh_states()

    def _sync_type_stats(self) -> None:
        for question_type, stats_label in self.type_stats_labels.items():
            questions = [
                question
                for question in self.page.questions
                if question.question_type == question_type
            ]
            total = len(questions)
            correct = sum(
                self.page.question_results.get(question.id) is True
                for question in questions
            )
            accuracy = (correct / total * 100) if total else 0.0
            accuracy_text = f"{accuracy:.1f}".rstrip("0").rstrip(".")
            stats_label.setText(
                f"正确 {correct} / 全部 {total} · 正确率 {accuracy_text}%"
            )
            tab_index = self.tab_index_by_type[question_type]
            self.tabs.setTabText(
                tab_index,
                f"{QUESTION_TYPE_LABELS[question_type]} {correct}/{total}",
            )

    def _select_current_type(self) -> None:
        if not self.page.questions:
            return
        current_index = max(0, min(len(self.page.questions) - 1, self.page.current_index))
        question_type = self.page.questions[current_index].question_type
        tab_index = self.tab_index_by_type.get(question_type)
        if tab_index is not None:
            self.tabs.setCurrentIndex(tab_index)
            model = self.models.get(question_type)
            view = self.views.get(question_type)
            if model is not None and view is not None:
                index = model.local_index_for_global(current_index)
                if index.isValid():
                    view.setCurrentIndex(index)
                    view.scrollTo(index, QListView.ScrollHint.EnsureVisible)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._select_current_type()

    def _jump(self, index: int) -> None:
        self.page._jump_to_question(index)
        self._sync_button_states()

    def _jump_from_model(self, index: QModelIndex) -> None:
        global_index = index.data(Qt.ItemDataRole.UserRole)
        if global_index is not None:
            self._jump(int(global_index))


class PracticeFeedbackLabel(QLabel):
    def __init__(self) -> None:
        super().__init__()
        self._full_text = ""
        self.setObjectName("AnswerResult")
        self.setProperty("context", "practice")
        self.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    @property
    def full_text(self) -> str:
        return self._full_text

    def set_full_text(self, text: str) -> None:
        self._full_text = text
        self.setToolTip(text)
        self._sync_elided_text()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_elided_text()

    def _sync_elided_text(self) -> None:
        width = max(0, self.contentsRect().width() - 4)
        display = self.fontMetrics().elidedText(
            self._full_text,
            Qt.TextElideMode.ElideRight,
            width,
        )
        super().setText(display)


class PracticePage(QWidget):
    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.setObjectName("PracticePage")
        self.window = window
        self.questions: list[Question] = []
        self.current_index = 0
        self.option_widgets: list[AnswerOption | ImageAnswerButton] = []
        self.blank_inputs: list[QLineEdit] = []
        self.session_title = "刷题练习"
        self.session_category_id: int | None = None
        self.session_question_ids: tuple[int, ...] | None = None
        self.session_only_wrong = False
        self.session_only_starred = False
        self.practice_source = "practice"
        self.round_id: int | None = None
        self.wrong_round_id: int | None = None
        self.source_wrong_round_id: int | None = None
        self.parent_round_id: int | None = None
        self.round_number: int | None = None
        self.auto_submitted_questions: set[int] = set()
        self.answered_question_ids: set[int] = set()
        self.question_results: dict[int, bool] = {}
        self.practice_answers: dict[int, str] = {}
        self.answer_card_dialog: AnswerCardDialog | None = None

        self.category_combo = StyledComboBox()
        self.category_combo.currentIndexChanged.connect(self._load_practice_round_choices)
        self.round_combo = StyledComboBox()
        self.start_panel = make_panel("PracticeSetupBar")
        self.start_layout = QGridLayout(self.start_panel)
        self.start_layout.setContentsMargins(18, 16, 18, 16)
        self.start_layout.setHorizontalSpacing(12)
        self.start_layout.setVerticalSpacing(10)
        self.category_start_label = QLabel("选择题库")
        self.round_start_label = QLabel("轮次")
        self.continue_selected = QPushButton("继续轮次")
        self.continue_selected.clicked.connect(self._continue_from_combo)
        self.start_selected = QPushButton("开始新轮")
        self.start_selected.setObjectName("PrimaryButton")
        self.start_selected.clicked.connect(self._start_from_combo)
        self._position_start_controls(compact=False)

        self.title_label = QLabel("刷题练习")
        self.title_label.setObjectName("QuestionSessionTitle")
        self.progress_label = QLabel()
        self.progress_label.setObjectName("Subtitle")
        self.question_label = QLabel("请先选择目录并开始练习。")
        self.question_label.setObjectName("QuestionStem")
        self.question_label.setWordWrap(True)
        self.question_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.star_button = QPushButton("标记重点")
        self.star_button.clicked.connect(self._toggle_star)

        self.options_area = QVBoxLayout()
        self.options_area.setSpacing(14)
        self.result_label = PracticeFeedbackLabel()
        self.feedback_slot = make_panel("PracticeFeedbackSlot")
        self.feedback_slot.setProperty("outcome", "idle")
        feedback_layout = QHBoxLayout(self.feedback_slot)
        feedback_layout.setContentsMargins(18, 0, 18, 0)
        feedback_layout.addWidget(self.result_label, 1)

        self.submit_button = QPushButton("提交答案")
        self.submit_button.setObjectName("PrimaryButton")
        self.submit_button.clicked.connect(self._submit_answer)
        self.previous_button = QPushButton("上一题")
        self.previous_button.clicked.connect(lambda: self._move(-1))
        self.next_button = QPushButton("下一题")
        self.next_button.clicked.connect(lambda: self._move(1))
        self.restart_button = QPushButton("重新开始")
        self.restart_button.clicked.connect(self._restart_session)
        self.answer_card_button = QPushButton("答题卡")
        self.answer_card_button.clicked.connect(self._toggle_answer_card)

        nav_panel = make_panel("PracticeActionBar")
        self.action_bar = nav_panel
        self.nav_layout = QGridLayout(nav_panel)
        self.nav_layout.setContentsMargins(14, 12, 14, 12)
        self.nav_layout.setHorizontalSpacing(12)
        self.nav_layout.setVerticalSpacing(10)
        self.nav_buttons = (
            self.previous_button,
            self.next_button,
            self.restart_button,
            self.answer_card_button,
            self.star_button,
            self.submit_button,
        )
        self._position_nav_buttons(compact=False)

        self.question_header = QWidget()
        self.question_header.setObjectName("QuestionHeader")
        question_block = QVBoxLayout(self.question_header)
        question_block.setContentsMargins(0, 0, 0, 0)
        question_block.setSpacing(14)
        question_block.addWidget(self.title_label)
        question_block.addWidget(self.progress_label)
        question_block.addWidget(self.question_label)

        self._layout_compact = False

        option_panel = make_panel("QuestionContent")
        option_panel.setProperty("context", "practice")
        option_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        option_panel.setAutoFillBackground(True)
        option_layout = QVBoxLayout(option_panel)
        option_layout.setContentsMargins(0, 0, 0, 0)
        option_layout.setSpacing(0)
        option_layout.addLayout(self.options_area)

        panel = make_panel("PracticeQuestionPanel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(28, 24, 28, 24)
        panel_layout.setSpacing(20)
        panel_layout.addWidget(self.question_header)
        panel_layout.addWidget(option_panel, 1)

        content_layout = page_layout("刷题", "", self.window, show_title=False)
        self.content_layout = content_layout
        content_layout.addWidget(self.start_panel)
        content_layout.addWidget(panel, 1)
        content = QWidget()
        content.setObjectName("PracticePageContent")
        content.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        content.setLayout(content_layout)
        scroll = QScrollArea()
        scroll.setObjectName("PracticePageScrollArea")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)
        self.page_scroll = scroll
        scroll.verticalScrollBar().rangeChanged.connect(self._sync_vertical_scrollbar)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(scroll, 1)
        outer.addWidget(self.feedback_slot)
        outer.addWidget(nav_panel)
        self._clear_feedback()

    def _position_start_controls(self, *, compact: bool) -> None:
        if compact:
            self.start_layout.addWidget(self.category_start_label, 0, 0)
            self.start_layout.addWidget(self.category_combo, 0, 1, 1, 3)
            self.start_layout.addWidget(self.round_start_label, 1, 0)
            self.start_layout.addWidget(self.round_combo, 1, 1)
            self.start_layout.addWidget(self.continue_selected, 1, 2)
            self.start_layout.addWidget(self.start_selected, 1, 3)
        else:
            self.start_layout.addWidget(self.category_start_label, 0, 0)
            self.start_layout.addWidget(self.category_combo, 0, 1)
            self.start_layout.addWidget(self.round_start_label, 0, 2)
            self.start_layout.addWidget(self.round_combo, 0, 3)
            self.start_layout.addWidget(self.continue_selected, 0, 4)
            self.start_layout.addWidget(self.start_selected, 0, 5)
        self.start_layout.setColumnStretch(1, 1)
        self.start_layout.setColumnStretch(3, 1 if not compact else 0)

    def _position_nav_buttons(self, *, compact: bool) -> None:
        columns = 3 if compact else len(self.nav_buttons)
        for column in range(len(self.nav_buttons)):
            self.nav_layout.setColumnStretch(column, 0)
        for index, button in enumerate(self.nav_buttons):
            self.nav_layout.addWidget(button, index // columns, index % columns)
        for column in range(columns):
            self.nav_layout.setColumnStretch(column, 1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        compact = self.width() < 900
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        if compact != self._layout_compact:
            self._position_start_controls(compact=compact)
            self._position_nav_buttons(compact=compact)
            self._layout_compact = compact

    def _sync_vertical_scrollbar(self, minimum: int, maximum: int) -> None:
        self.page_scroll.verticalScrollBar().setVisible(maximum > minimum)

    def refresh(self) -> None:
        current = self.category_combo.currentData()
        load_categories(self.category_combo, self.window.database, include_all=False)
        preferred = self.session_category_id if self.session_category_id is not None else current
        if preferred is not None:
            set_combo_value(self.category_combo, preferred)
        self._load_practice_round_choices()
        if not self.questions:
            self.start_panel.setVisible(True)
        else:
            self._sync_start_panel_visibility()

    def prepare_round_selection(self, category_id: int | None = None) -> None:
        self.save_before_close()
        self.questions = []
        self.current_index = 0
        self.session_title = "刷题练习"
        self.session_category_id = category_id
        self.session_question_ids = None
        self.session_only_wrong = False
        self.session_only_starred = False
        self.practice_source = "practice"
        self.round_id = None
        self.wrong_round_id = None
        self.source_wrong_round_id = None
        self.parent_round_id = None
        self.round_number = None
        self.auto_submitted_questions = set()
        self.answered_question_ids = set()
        self.question_results = {}
        self.practice_answers = {}
        self.title_label.setText("刷题练习")
        self.progress_label.setText("请选择题库和轮次")
        self.question_label.setText("选择历史轮次继续，或开始新轮。")
        self.star_button.setEnabled(False)
        self._clear_feedback()
        clear_layout(self.options_area)
        self.option_widgets = []
        self.blank_inputs = []
        if category_id is not None:
            set_combo_value(self.category_combo, category_id)
        self._load_practice_round_choices()
        self.start_panel.setVisible(True)
        self._refresh_answer_card_dialog()

    def start_session(
        self,
        category_id: int | None = None,
        *,
        question_ids: Sequence[int] | None = None,
        only_wrong: bool = False,
        only_starred: bool = False,
        title: str = "刷题练习",
        source: str = "practice",
        source_wrong_round_id: int | None = None,
        source_round_id: int | None = None,
        practice_round_id: int | None = None,
        restore_existing: bool = True,
    ) -> None:
        if practice_round_id is not None:
            if self._load_practice_round(practice_round_id):
                return
            QMessageBox.information(self, "刷题练习", "选中的练习轮次不存在或题目已被删除。")
            return
        if category_id is None and question_ids is None:
            QMessageBox.information(self, "刷题练习", "请先选择一个具体题库。")
            return
        parent_round_id = source_round_id
        if parent_round_id is None and source_wrong_round_id is not None:
            legacy_parent = self.window.database.get_wrong_round(source_wrong_round_id)
            if legacy_parent is not None:
                mapped = [
                    item
                    for item in self.window.database.list_practice_rounds()
                    if item.wrong_round_id == source_wrong_round_id
                ]
                parent_round_id = mapped[0].id if mapped else None
            elif self.window.database.get_practice_round(source_wrong_round_id) is not None:
                parent_round_id = source_wrong_round_id
        if (
            restore_existing
            and self.window.database.get_setting("remember_practice_progress", "1") == "1"
        ):
            existing_round_id = self._latest_matching_practice_round_id(
                category_id=category_id,
                question_ids=question_ids,
                source=source,
                source_wrong_round_id=source_wrong_round_id,
                parent_round_id=parent_round_id,
            )
            if existing_round_id is not None and self._load_practice_round(existing_round_id):
                return
        self.session_title = title
        self.session_category_id = category_id
        self.session_question_ids = tuple(question_ids) if question_ids is not None else None
        self.session_only_wrong = only_wrong
        self.session_only_starred = only_starred
        self.practice_source = source if source in {"practice", "wrong"} else "practice"
        self.source_wrong_round_id = source_wrong_round_id
        self.parent_round_id = parent_round_id
        self.title_label.setText(title)
        self.questions = self.window.service.load_practice_questions(
            category_id,
            question_ids=question_ids,
            only_wrong=only_wrong,
            only_starred=only_starred,
        )
        self.current_index = 0
        self.wrong_round_id = None
        self.round_id = (
            self.window.database.create_practice_round(
                category_id,
                source=self.practice_source,
                title=title,
                question_ids=[question.id for question in self.questions],
                source_wrong_round_id=source_wrong_round_id,
                parent_round_id=parent_round_id,
            )
            if self.questions
            else None
        )
        self.round_number = self._round_number_from_id(self.round_id)
        self.auto_submitted_questions = set()
        self.answered_question_ids = set()
        self.question_results = {}
        self.practice_answers = {}
        if category_id is not None:
            set_combo_value(self.category_combo, category_id)
        self._load_practice_round_choices(select_round_id=self.round_id)
        self._sync_start_panel_visibility()
        self._refresh_answer_card_dialog()
        self._render_current()
        self._save_practice_state()

    def _start_from_combo(self) -> None:
        category_id = self.category_combo.currentData()
        if category_id is None:
            QMessageBox.information(self, "刷题练习", "请先选择一个具体题库。")
            return
        self.start_session(category_id=category_id, restore_existing=False)

    def _continue_from_combo(self) -> None:
        round_id = self.round_combo.currentData()
        if round_id is None:
            QMessageBox.information(self, "刷题练习", "当前题库没有可继续的练习轮次。")
            return
        self.start_session(practice_round_id=int(round_id))

    def handle_shortcut(self, action_id: str) -> bool:
        if action_id == "previous_question":
            self._move(-1)
            return True
        if action_id == "next_question":
            self._move(1)
            return True
        if action_id == "submit_answer":
            self._submit_answer()
            return True
        if action_id == "toggle_star":
            self._toggle_star()
            return True
        if action_id == "answer_card":
            self._toggle_answer_card()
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

    def _restart_session(self) -> None:
        self.start_session(
            self.session_category_id,
            question_ids=self.session_question_ids,
            only_wrong=self.session_only_wrong,
            only_starred=self.session_only_starred,
            title=self.session_title,
            source=self.practice_source,
            source_wrong_round_id=self.source_wrong_round_id,
            source_round_id=self.parent_round_id,
            restore_existing=False,
        )

    def _round_number_from_id(self, round_id: int | None) -> int | None:
        if round_id is None:
            return None
        round_item = self.window.database.get_practice_round(round_id)
        return round_item.round_number if round_item is not None else None

    def _load_practice_round_choices(self, *_args, select_round_id: int | None = None) -> None:
        if not hasattr(self, "round_combo"):
            return
        category_id = self.category_combo.currentData()
        rounds = self.window.database.list_practice_rounds(
            category_id=category_id,
            source="practice",
            source_wrong_round_id=None,
            parent_round_id=None,
        )
        if category_id is not None:
            rounds = self._full_category_rounds(rounds, category_id)
        self.round_combo.blockSignals(True)
        self.round_combo.clear()
        for round_item in rounds:
            self.round_combo.addItem(self._practice_round_label(round_item), round_item.id)
        self.round_combo.blockSignals(False)
        if select_round_id is not None:
            set_combo_value(self.round_combo, select_round_id)

    def _practice_round_label(self, round_item: PracticeRound) -> str:
        updated_at = round_item.updated_at.replace("T", " ")[:16]
        return (
            f"第 {round_item.round_number} 轮 · "
            f"已答 {round_item.answered_count}/{round_item.total_count} · {updated_at}"
        )

    def _latest_matching_practice_round_id(
        self,
        *,
        category_id: int | None,
        question_ids: Sequence[int] | None,
        source: str,
        source_wrong_round_id: int | None,
        parent_round_id: int | None = None,
    ) -> int | None:
        if source == "wrong" and parent_round_id is not None:
            rounds = self.window.database.list_practice_rounds(
                source="wrong",
                parent_round_id=parent_round_id,
            )
        else:
            rounds = self.window.database.list_practice_rounds(
                category_id=category_id,
                source="practice",
                source_wrong_round_id=None,
            )
        if question_ids is not None:
            expected = tuple(int(item) for item in question_ids)
            actual_by_round = self.window.database.get_practice_round_question_ids(
                [round_item.id for round_item in rounds]
            )
            rounds = [
                round_item
                for round_item in rounds
                if actual_by_round.get(round_item.id, ()) == expected
            ]
        elif category_id is not None:
            rounds = self._full_category_rounds(rounds, category_id)
        if not rounds:
            return None
        incomplete = [
            round_item
            for round_item in rounds
            if round_item.status == "in_progress"
            and round_item.answered_count < round_item.total_count
        ]
        return incomplete[0].id if incomplete else None

    def _full_category_rounds(
        self,
        rounds: Sequence[PracticeRound],
        category_id: int,
    ) -> list[PracticeRound]:
        expected = self.window.database.get_practice_question_ids(category_id)
        actual_by_round = self.window.database.get_practice_round_question_ids(
            [round_item.id for round_item in rounds]
        )
        return [
            round_item
            for round_item in rounds
            if actual_by_round.get(round_item.id, ()) == expected
        ]

    def _load_practice_round(self, round_id: int) -> bool:
        state = self.window.database.get_practice_round_state(round_id)
        if state is None:
            return False
        round_item, questions, answers, answered_question_ids, question_results = state
        if not questions:
            return False
        self.session_title = round_item.title
        self.session_category_id = round_item.category_id
        self.session_question_ids = tuple(question.id for question in questions)
        self.session_only_wrong = False
        self.session_only_starred = False
        self.practice_source = round_item.source
        self.round_id = round_item.id
        self.wrong_round_id = round_item.wrong_round_id
        self.source_wrong_round_id = round_item.source_wrong_round_id
        self.parent_round_id = round_item.parent_round_id
        self.round_number = round_item.round_number
        self.questions = questions
        self.current_index = max(0, min(len(self.questions) - 1, round_item.current_index))
        self.auto_submitted_questions = set()
        self.answered_question_ids = answered_question_ids
        self.question_results = question_results
        self.practice_answers = answers
        self.title_label.setText(self.session_title)
        if self.session_category_id is not None:
            set_combo_value(self.category_combo, self.session_category_id)
        self._load_practice_round_choices(select_round_id=round_item.id)
        self._sync_start_panel_visibility()
        self._refresh_answer_card_dialog()
        self._render_current()
        return True

    def _sync_start_panel_visibility(self) -> None:
        self.start_panel.setVisible(not self.questions)

    def _render_current(self) -> None:
        clear_layout(self.options_area)
        self.option_widgets = []
        self.blank_inputs = []
        self._clear_feedback()
        if not self.questions:
            self.progress_label.setText("暂无题目")
            self.question_label.setText("当前范围没有题目，请先导入题库或选择其他目录。")
            self.star_button.setEnabled(False)
            self.start_panel.setVisible(True)
            self._refresh_answer_card_dialog()
            return
        self._sync_start_panel_visibility()
        self.star_button.setEnabled(True)
        question = self.questions[self.current_index]
        round_text = f"第 {self.round_number} 轮 · " if self.round_number is not None else ""
        self.progress_label.setText(
            f"{round_text}第 {self.current_index + 1} / {len(self.questions)} 题 · {question.type_label}"
        )
        self.question_label.setText(question.stem)
        self.star_button.setText("取消重点" if question.is_starred else "标记重点")
        stored_answer = self.practice_answers.get(question.id, "")
        if question.question_type == "fill_blank":
            self._render_blank_inputs(question, stored_answer)
        elif question.has_option_images:
            self.option_widgets.extend(
                render_image_choice_options(
                    self.options_area,
                    self.window.database,
                    question,
                    stored_answer,
                    self._option_changed,
                    practice_mode=True,
                )
            )
        else:
            for option in display_options(question):
                widget = AnswerOption(option, multiple=question.question_type == "multiple")
                widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                widget.setChecked(option.label in stored_answer)
                widget.selectedChanged.connect(
                    lambda widget=widget, self=self: self._option_changed(widget)
                )
                self.option_widgets.append(widget)
                self.options_area.addWidget(widget)
        self.options_area.addStretch(1)
        if question.id in self.question_results:
            correct = self.question_results[question.id]
            expected = normalize_answer(question.question_type, question.answer_text)
            self._show_answer_feedback(expected, correct)
            selected_answer = self.practice_answers.get(question.id, "")
            self._set_feedback(question, selected_answer, expected, correct)
        self._refresh_answer_card_dialog()

    def _clear_feedback(self) -> None:
        self.result_label.set_full_text("")
        self.result_label.setProperty("outcome", "idle")
        self.feedback_slot.setProperty("outcome", "idle")
        refresh_style(self.result_label)
        refresh_style(self.feedback_slot)

    def _set_feedback(
        self,
        question: Question,
        selected_answer: str,
        expected: str,
        correct: bool,
    ) -> None:
        if correct:
            text = "回答正确"
            outcome = "correct"
        else:
            selected_text = format_answer(question.question_type, selected_answer) or "未作答"
            expected_text = format_answer(question.question_type, expected)
            text = f"回答错误 · 你的答案：{selected_text} · 正确答案：{expected_text}"
            outcome = "wrong"
        self.result_label.set_full_text(text)
        self.result_label.setProperty("outcome", outcome)
        self.feedback_slot.setProperty("outcome", outcome)
        refresh_style(self.result_label)
        refresh_style(self.feedback_slot)

    def _render_blank_inputs(self, question: Question, stored_answer: str) -> None:
        stored_values = split_fill_blank_values(stored_answer)
        answer_count = max(1, fill_blank_count(question.answer_text))
        for index in range(answer_count):
            edit = QLineEdit()
            edit.setPlaceholderText(f"第 {index + 1} 空")
            if index < len(stored_values):
                edit.setText(stored_values[index])
            edit.textChanged.connect(self._blank_text_changed)
            self.blank_inputs.append(edit)
            self.options_area.addWidget(edit)

    def answer_card_state(self, index: int, question: Question) -> str:
        result = self.question_results.get(question.id)
        starred = question.is_starred
        if index == self.current_index and result is True:
            return "current_correct"
        if index == self.current_index and result is False:
            return "current_wrong"
        if index == self.current_index and starred:
            return "current_starred"
        if index == self.current_index:
            return "current"
        if starred and result is True:
            return "starred_correct"
        if starred and result is False:
            return "starred_wrong"
        if starred:
            return "starred"
        if result is True:
            return "correct"
        if result is False:
            return "wrong"
        if question.id in self.answered_question_ids:
            return "answered"
        return "normal"

    def _refresh_answer_card_dialog(self) -> None:
        if self.answer_card_dialog is not None and self.answer_card_dialog.isVisible():
            self.answer_card_dialog.refresh()

    def _jump_to_question(self, index: int) -> None:
        if not self.questions:
            return
        self.current_index = max(0, min(len(self.questions) - 1, index))
        self._render_current()
        self._save_practice_state()

    def _toggle_answer_card(self) -> None:
        if self.answer_card_dialog is None:
            self.answer_card_dialog = AnswerCardDialog(self)
        self.answer_card_dialog.refresh()
        self.answer_card_dialog.show()
        self.answer_card_dialog.raise_()
        self.answer_card_dialog.activateWindow()

    def _option_changed(self, changed_widget: AnswerOption | ImageAnswerButton) -> None:
        if not self.questions:
            return
        question = self.questions[self.current_index]
        if question.question_type != "multiple" and changed_widget.isChecked():
            for widget in self.option_widgets:
                if widget is not changed_widget:
                    widget.setChecked(False)
        selected = self._selected_answer_parts(question)
        self.practice_answers[question.id] = normalize_answer(question.question_type, selected)
        self._save_practice_state()
        self._auto_submit_if_enabled()

    def _blank_text_changed(self, *_args) -> None:
        if not self.questions:
            return
        question = self.questions[self.current_index]
        self.practice_answers[question.id] = normalize_answer(
            question.question_type,
            self._selected_answer_parts(question),
        )
        self._save_practice_state()

    def _selected_answer_parts(self, question: Question) -> list[str]:
        if question.question_type == "fill_blank":
            return [edit.text() for edit in self.blank_inputs]
        return [
            widget.answer_label()
            for widget in self.option_widgets
            if widget.isChecked()
        ]

    def _submit_answer(self) -> None:
        if not self.questions:
            return
        question = self.questions[self.current_index]
        selected = self._selected_answer_parts(question)
        selected_normalized = normalize_answer(question.question_type, selected)
        if not answer_is_complete(question.question_type, selected_normalized):
            message = "请先填写所有空。" if question.question_type == "fill_blank" else "请先选择答案。"
            QMessageBox.information(self, "未作答", message)
            return
        selected_answer, correct = self.window.service.answer_question(
            question,
            selected,
            mode="practice",
            round_id=self.wrong_round_id,
            practice_round_id=self.round_id,
        )
        expected = normalize_answer(question.question_type, question.answer_text)
        self.answered_question_ids.add(question.id)
        self.question_results[question.id] = correct
        self.practice_answers[question.id] = selected_answer
        self._show_answer_feedback(expected, correct)
        self._set_feedback(question, selected_answer, expected, correct)
        updated = self.window.database.get_question(question.id)
        if updated is not None:
            self.questions[self.current_index] = updated
            self.star_button.setText("取消重点" if updated.is_starred else "标记重点")
        self._refresh_answer_card_dialog()
        self._save_practice_state()
        self.window.invalidate_data_pages(refresh_current=False)
        if correct:
            self._auto_next_after_answer(question.id)

    def _show_answer_feedback(self, expected: str, correct: bool) -> None:
        if not self.option_widgets:
            return
        expected_labels = set(expected)
        for widget in self.option_widgets:
            label = widget.answer_label()
            if label in expected_labels:
                widget.set_result_state("correct")
            elif widget.isChecked() and not correct:
                widget.set_result_state("wrong")
            elif widget.isChecked():
                widget.set_result_state("selected")
            else:
                widget.set_result_state("neutral")

    def _auto_submit_if_enabled(self) -> None:
        if not self.questions:
            return
        question = self.questions[self.current_index]
        if question.question_type not in {"single", "true_false"}:
            return
        if question.id in self.auto_submitted_questions:
            return
        if self.window.database.get_setting("auto_submit_after_choice", "0") != "1":
            return
        self.auto_submitted_questions.add(question.id)
        self._submit_answer()

    def _auto_next_after_answer(self, question_id: int) -> None:
        if self.window.database.get_setting("practice_auto_next_after_answer", "0") != "1":
            return
        if self.current_index >= len(self.questions) - 1:
            return
        QTimer.singleShot(450, lambda: self._move_to_next_if_still_current(question_id))

    def _move_to_next_if_still_current(self, question_id: int) -> None:
        if not self.questions:
            return
        if self.questions[self.current_index].id != question_id:
            return
        self._move(1)

    def _toggle_star(self) -> None:
        if not self.questions:
            return
        question = self.questions[self.current_index]
        self.window.database.set_starred(question.id, not question.is_starred)
        updated = self.window.database.get_question(question.id)
        if updated is not None:
            self.questions[self.current_index] = updated
        self._render_current()
        self._save_practice_state()
        self.window.invalidate_data_pages(refresh_current=False)

    def _move(self, delta: int) -> None:
        if not self.questions:
            return
        self.current_index = max(0, min(len(self.questions) - 1, self.current_index + delta))
        self._render_current()
        self._save_practice_state()

    def _save_practice_state(self) -> None:
        if not self.questions:
            return
        if self.round_id is None:
            return
        self.window.database.update_practice_round_progress(
            self.round_id,
            current_index=self.current_index,
            answers=self.practice_answers,
        )

    def _restore_practice_state(
        self,
        *,
        expected_category_id: int | None = None,
        expected_question_ids: Sequence[int] | None = None,
        expected_only_wrong: bool = False,
        expected_only_starred: bool = False,
        require_scope_match: bool = False,
    ) -> bool:
        if self.window.database.get_setting("remember_practice_progress", "1") != "1":
            return False
        raw = self.window.database.get_setting("practice_session_state", "")
        if not raw:
            return False
        try:
            state = json.loads(raw)
        except json.JSONDecodeError:
            return False
        question_ids = [int(item) for item in state.get("question_ids", [])]
        if not question_ids:
            return False
        session_question_ids = state.get("session_question_ids")
        saved_session_question_ids = (
            tuple(int(item) for item in session_question_ids)
            if session_question_ids
            else None
        )
        saved_category_id = state.get("category_id")
        saved_only_wrong = bool(state.get("only_wrong", False))
        saved_only_starred = bool(state.get("only_starred", False))
        if (
            saved_category_id is None
            and saved_session_question_ids is None
            and not saved_only_wrong
            and not saved_only_starred
        ):
            self.window.database.set_setting("practice_session_state", "")
            return False
        answered_question_ids = {int(item) for item in state.get("answered_question_ids", [])}
        if answered_question_ids and set(question_ids).issubset(answered_question_ids):
            self.window.database.set_setting("practice_session_state", "")
            return False
        if require_scope_match and not self._practice_state_matches_scope(
            saved_category_id,
            saved_session_question_ids,
            saved_only_wrong,
            saved_only_starred,
            expected_category_id=expected_category_id,
            expected_question_ids=expected_question_ids,
            expected_only_wrong=expected_only_wrong,
            expected_only_starred=expected_only_starred,
        ):
            return False
        questions = self._questions_in_saved_order(question_ids)
        if not questions:
            return False
        self.session_title = str(state.get("title") or "刷题练习")
        self.session_category_id = saved_category_id
        self.session_question_ids = saved_session_question_ids
        self.session_only_wrong = saved_only_wrong
        self.session_only_starred = saved_only_starred
        self.questions = questions
        self.current_index = max(0, min(len(self.questions) - 1, int(state.get("current_index", 0))))
        self.round_id = state.get("round_id")
        self.round_number = state.get("round_number") or self._round_number_from_id(self.round_id)
        self.answered_question_ids = answered_question_ids
        self.question_results = {
            int(key): bool(value)
            for key, value in dict(state.get("question_results", {})).items()
        }
        self.practice_answers = {
            int(key): str(value)
            for key, value in dict(state.get("answers", {})).items()
        }
        self.title_label.setText(self.session_title)
        if self.session_category_id is not None:
            set_combo_value(self.category_combo, self.session_category_id)
        self._sync_start_panel_visibility()
        self._render_current()
        return True

    def _practice_state_matches_scope(
        self,
        saved_category_id: int | None,
        saved_session_question_ids: tuple[int, ...] | None,
        saved_only_wrong: bool,
        saved_only_starred: bool,
        *,
        expected_category_id: int | None,
        expected_question_ids: Sequence[int] | None,
        expected_only_wrong: bool,
        expected_only_starred: bool,
    ) -> bool:
        if saved_only_wrong != expected_only_wrong or saved_only_starred != expected_only_starred:
            return False
        if expected_question_ids is not None:
            return saved_session_question_ids == tuple(int(item) for item in expected_question_ids)
        return (
            saved_session_question_ids is None
            and saved_category_id == expected_category_id
            and expected_category_id is not None
        )

    def _questions_in_saved_order(self, question_ids: Sequence[int]) -> list[Question]:
        loaded = self.window.database.get_questions(question_ids=question_ids)
        by_id = {question.id: question for question in loaded}
        return [by_id[question_id] for question_id in question_ids if question_id in by_id]

    def save_before_close(self) -> None:
        if self.questions:
            question = self.questions[self.current_index]
            self.practice_answers[question.id] = normalize_answer(
                question.question_type,
                self._selected_answer_parts(question),
            )
        self._save_practice_state()
