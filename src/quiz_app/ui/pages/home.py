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
from ..icons import tabler_icon


class HomePage(QWidget):
    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.window = window
        self.setObjectName("HomePage")

        layout = page_layout("刷题工作台", "")
        summary = make_panel("SummaryStrip")
        summary_layout = QHBoxLayout(summary)
        summary_layout.setContentsMargins(20, 14, 20, 14)
        summary_layout.setSpacing(10)
        self.stat_labels: dict[str, QLabel] = {}
        for index, (key, title, icon_name) in enumerate([
            ("total_questions", "题目总数", "books"),
            ("total_categories", "题库目录", "folder"),
            ("wrong_questions", "累计错题", "file-x"),
            ("starred_questions", "重点题", "star"),
        ]):
            item = QFrame()
            item.setObjectName("InlineStat")
            item_layout = QHBoxLayout(item)
            item_layout.setContentsMargins(12, 6, 12, 6)
            item_layout.setSpacing(10)
            icon = QLabel()
            icon.setPixmap(tabler_icon(icon_name, "#0f8a72", 22).pixmap(22, 22))
            value_label = QLabel("0")
            value_label.setObjectName("StatValueSmall")
            title_label = QLabel(title)
            title_label.setObjectName("StatTitle")
            text_layout = QVBoxLayout()
            text_layout.setContentsMargins(0, 0, 0, 0)
            text_layout.setSpacing(1)
            text_layout.addWidget(title_label)
            text_layout.addWidget(value_label)
            item_layout.addWidget(icon)
            item_layout.addLayout(text_layout)
            summary_layout.addWidget(item, 1)
            if index < 3:
                divider = QFrame()
                divider.setObjectName("VerticalDivider")
                divider.setFrameShape(QFrame.Shape.VLine)
                summary_layout.addWidget(divider)
            self.stat_labels[key] = value_label
        layout.addWidget(summary)

        primary = make_panel("HomePrimaryPanel")
        primary_layout = QVBoxLayout(primary)
        primary_layout.setContentsMargins(24, 22, 24, 22)
        primary_layout.setSpacing(18)
        heading_row = QHBoxLayout()
        heading_text = QVBoxLayout()
        section_title = QLabel("题库概览")
        section_title.setObjectName("SectionTitle")
        self.library_summary = QLabel()
        self.library_summary.setObjectName("Subtitle")
        heading_text.addWidget(section_title)
        heading_text.addWidget(self.library_summary)
        heading_row.addLayout(heading_text, 1)
        directory_button = QPushButton("进入题库列表")
        directory_button.setObjectName("SecondaryAccentButton")
        directory_button.setIcon(tabler_icon("arrow-right", "#0f8a72"))
        directory_button.clicked.connect(lambda: self.window.navigate("directory"))
        practice_button = QPushButton("开始刷题")
        practice_button.setObjectName("PrimaryButton")
        practice_button.setIcon(tabler_icon("player-play", "#ffffff"))
        practice_button.clicked.connect(lambda: self.window.navigate("practice"))
        heading_row.addWidget(directory_button)
        heading_row.addWidget(practice_button)
        primary_layout.addLayout(heading_row)

        library_row = QFrame()
        library_row.setObjectName("HomeLibraryRow")
        library_layout = QHBoxLayout(library_row)
        library_layout.setContentsMargins(18, 16, 18, 16)
        library_layout.setSpacing(14)
        icon = QLabel()
        icon.setPixmap(tabler_icon("folder", "#0f8a72", 26).pixmap(26, 26))
        self.library_title = QLabel("本地题库")
        self.library_title.setObjectName("HomeCardTitle")
        self.library_detail = QLabel()
        self.library_detail.setObjectName("Subtitle")
        library_layout.addWidget(icon)
        library_layout.addWidget(self.library_title)
        library_layout.addWidget(self.library_detail, 1)
        primary_layout.addWidget(library_row)
        primary_layout.addStretch(1)
        layout.addWidget(primary, 1)

        hint = QLabel("提示：善用错题本与重点题进行针对性复盘，学习效率更高。")
        hint.setObjectName("FooterHint")
        layout.addWidget(hint)
        layout.addStretch(1)
        self.setLayout(layout)

    def refresh(self) -> None:
        stats = self.window.database.stats()
        for key, label in self.stat_labels.items():
            label.setText(str(stats[key]))
        self.library_summary.setText(
            f"共 {stats['total_categories']} 个目录，收录 {stats['total_questions']} 道题。"
        )
        self.library_detail.setText(
            f"累计错题 {stats['wrong_questions']} 道 · 重点题 {stats['starred_questions']} 道"
        )


class HomeCard(QFrame):
    def __init__(
        self,
        title: str,
        subtitle: str,
        accent: str,
        on_click,
    ) -> None:
        super().__init__()
        self.on_click = on_click
        self.setObjectName("HomeCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setProperty("accent", accent)

        accent_bar = QFrame()
        accent_bar.setObjectName("AccentBar")
        accent_bar.setStyleSheet(f"background: {accent}; border-radius: 3px;")
        accent_bar.setFixedHeight(6)

        title_label = QLabel(title)
        title_label.setObjectName("HomeCardTitle")
        subtitle_label = QLabel(subtitle)
        subtitle_label.setObjectName("HomeCardSubtitle")
        subtitle_label.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        layout.addWidget(accent_bar)
        layout.addWidget(title_label)
        layout.addWidget(subtitle_label)
        layout.addStretch(1)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.on_click()
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.on_click()
            event.accept()
            return
        super().keyPressEvent(event)
