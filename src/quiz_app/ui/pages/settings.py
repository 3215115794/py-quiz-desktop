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
from ...ai_prompts import IMAGE_OPTION_QUESTION_BANK_PROMPT, PLAIN_QUESTION_BANK_PROMPT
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
    normalize_shortcut_text,
    page_layout,
    refresh_style,
    render_image_choice_options,
    set_combo_value,
)


class SettingsPage(QWidget):
    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.window = window
        self.default_single_count = NumberInput(0, 500, value=10)
        self.default_multiple_count = NumberInput(0, 500, value=5)
        self.default_true_false_count = NumberInput(0, 500, value=5)
        self.default_fill_blank_count = NumberInput(0, 500, value=5)
        self.shuffle_questions = QCheckBox("默认打乱题目")
        self.shuffle_options = QCheckBox("默认打乱选项")
        self.allow_unanswered = QCheckBox("允许未答直接交卷")
        self.show_exam_detail = QCheckBox("交卷后显示每题明细")
        self.exam_auto_next = QCheckBox("考试中单选/判断自动下一题")
        self.auto_submit = QCheckBox("单选/判断题选择答案后自动提交")
        self.practice_auto_next = QCheckBox("刷题提交答案后自动下一题")
        self.remember_practice = QCheckBox("保存刷题进度，下次进入继续")
        self.remember_exam = QCheckBox("保存考试进度，下次进入继续")
        self.confirm_delete_wrong_round = QCheckBox("从错题本隐藏轮次前确认")
        self.font_size = NumberInput(12, 22, value=14)
        self.question_font_size = NumberInput(16, 30, value=18)
        self.ui_scale = NumberInput(80, 120, step=10, value=100)
        self.settings_stack = QStackedWidget()
        self.settings_stack.setMinimumWidth(0)
        self.settings_stack.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.settings_menu_buttons: list[QPushButton] = []
        self.section_grids: list[tuple[QGridLayout, tuple[QFrame, QFrame]]] = []
        self.shortcut_rows: list[tuple[QLabel, QLabel, QKeySequenceEdit, QWidget]] = []
        self.shortcut_edits: dict[str, QKeySequenceEdit] = {}
        save = QPushButton("保存设置")
        save.setObjectName("PrimaryButton")
        save.clicked.connect(self._save)
        self.save_button = save
        clear_rounds = QPushButton("清除所有轮次记录")
        clear_rounds.setObjectName("DangerButton")
        clear_rounds.clicked.connect(self._clear_all_rounds)

        layout = page_layout("设置", "", self.window, show_title=False)
        self.content_layout = layout
        settings_body = QHBoxLayout()
        settings_body.setSpacing(14)
        menu_panel = make_panel("SettingsMenu")
        menu_panel.setFixedWidth(148)
        menu_layout = QVBoxLayout(menu_panel)
        menu_layout.setContentsMargins(12, 12, 12, 12)
        menu_layout.setSpacing(8)

        exam_section = self._make_section("考试默认设置")
        exam_grid = QGridLayout()
        exam_grid.setHorizontalSpacing(14)
        exam_grid.setVerticalSpacing(12)
        exam_grid.addWidget(QLabel("默认单选题数"), 0, 0)
        exam_grid.addWidget(self.default_single_count, 0, 1)
        exam_grid.addWidget(QLabel("默认多选题数"), 1, 0)
        exam_grid.addWidget(self.default_multiple_count, 1, 1)
        exam_grid.addWidget(QLabel("默认判断题数"), 2, 0)
        exam_grid.addWidget(self.default_true_false_count, 2, 1)
        exam_grid.addWidget(QLabel("默认填空题数"), 3, 0)
        exam_grid.addWidget(self.default_fill_blank_count, 3, 1)
        exam_grid.addWidget(self.shuffle_questions, 4, 0, 1, 2)
        exam_grid.addWidget(self.shuffle_options, 5, 0, 1, 2)
        exam_grid.addWidget(self.allow_unanswered, 6, 0, 1, 2)
        exam_grid.addWidget(self.show_exam_detail, 7, 0, 1, 2)
        exam_section.layout().addLayout(exam_grid)

        behavior_section = self._make_section("答题行为")
        behavior_layout = QVBoxLayout()
        behavior_layout.setSpacing(12)
        behavior_layout.addWidget(self.auto_submit)
        behavior_layout.addWidget(self.practice_auto_next)
        behavior_layout.addWidget(self.exam_auto_next)
        behavior_layout.addStretch(1)
        behavior_section.layout().addLayout(behavior_layout)

        ui_section = self._make_section("界面显示")
        ui_grid = QGridLayout()
        ui_grid.setHorizontalSpacing(14)
        ui_grid.setVerticalSpacing(12)
        ui_grid.addWidget(QLabel("界面字号"), 0, 0)
        ui_grid.addWidget(self.font_size, 0, 1)
        ui_grid.addWidget(QLabel("题目字号"), 1, 0)
        ui_grid.addWidget(self.question_font_size, 1, 1)
        ui_grid.addWidget(QLabel("页面缩放"), 2, 0)
        ui_grid.addWidget(self.ui_scale, 2, 1)
        ui_section.layout().addLayout(ui_grid)

        data_section = self._make_section("数据安全")
        data_layout = QVBoxLayout()
        data_layout.setSpacing(12)
        data_path = QLabel(f"数据目录：{self.window.database.data_dir}")
        data_path.setTextFormat(Qt.TextFormat.PlainText)
        data_path.setWordWrap(True)
        data_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        data_layout.addWidget(data_path)
        data_layout.addWidget(self.remember_practice)
        data_layout.addWidget(self.remember_exam)
        data_layout.addWidget(self.confirm_delete_wrong_round)
        data_layout.addWidget(clear_rounds)
        data_layout.addStretch(1)
        data_section.layout().addLayout(data_layout)

        shortcut_section = self._make_section("自定义快捷键")
        shortcut_layout = QVBoxLayout()
        shortcut_layout.setSpacing(12)
        shortcut_hint = QLabel("点击输入框后按下新的快捷键；留空表示禁用该动作。")
        shortcut_hint.setObjectName("Subtitle")
        shortcut_hint.setWordWrap(True)
        shortcut_layout.addWidget(shortcut_hint)
        self.shortcut_grid = QGridLayout()
        self.shortcut_grid.setHorizontalSpacing(12)
        self.shortcut_grid.setVerticalSpacing(10)
        self.shortcut_headers = tuple(QLabel(text) for text in ("动作", "范围", "快捷键", "操作"))
        for column, header in enumerate(self.shortcut_headers):
            self.shortcut_grid.addWidget(header, 0, column)
        for row, action in enumerate(SHORTCUT_ACTIONS, start=1):
            edit = QKeySequenceEdit()
            edit.setObjectName(f"ShortcutEdit_{action.action_id}")
            edit.setMaximumWidth(220)
            clear = QPushButton("清空")
            clear.clicked.connect(edit.clear)
            reset = QPushButton("默认")
            reset.clicked.connect(
                lambda checked=False, editor=edit, default=action.default: editor.setKeySequence(
                    QKeySequence(default)
                )
            )
            buttons_widget = QWidget()
            buttons = QHBoxLayout(buttons_widget)
            buttons.setContentsMargins(0, 0, 0, 0)
            buttons.setSpacing(8)
            buttons.addWidget(clear)
            buttons.addWidget(reset)
            buttons.addStretch(1)
            action_label = QLabel(action.label)
            scope_label = QLabel(action.scope)
            scope_label.setObjectName("Subtitle")
            self.shortcut_grid.addWidget(action_label, row, 0)
            self.shortcut_grid.addWidget(scope_label, row, 1)
            self.shortcut_grid.addWidget(edit, row, 2)
            self.shortcut_grid.addWidget(buttons_widget, row, 3)
            self.shortcut_rows.append((action_label, scope_label, edit, buttons_widget))
            self.shortcut_edits[action.action_id] = edit
        reset_all = QPushButton("恢复默认快捷键")
        reset_all.clicked.connect(self._reset_shortcuts_to_defaults)
        shortcut_layout.addLayout(self.shortcut_grid)
        shortcut_layout.addWidget(reset_all, 0, Qt.AlignmentFlag.AlignLeft)
        shortcut_layout.addStretch(1)
        shortcut_section.layout().addLayout(shortcut_layout)

        plain_prompt_section = self._make_prompt_section(
            "普通题库提示词",
            PLAIN_QUESTION_BANK_PROMPT,
            "复制普通题库提示词",
        )
        image_prompt_section = self._make_prompt_section(
            "图片选项题库提示词",
            IMAGE_OPTION_QUESTION_BANK_PROMPT,
            "复制图片题库提示词",
        )

        self._add_settings_page(menu_layout, "考试与答题", exam_section, behavior_section)
        self._add_settings_page(menu_layout, "界面与数据", ui_section, data_section)
        self._add_settings_page(menu_layout, "快捷键", shortcut_section)
        self._add_settings_page(
            menu_layout,
            "AI 提示词",
            plain_prompt_section,
            image_prompt_section,
        )
        menu_layout.addStretch(1)
        self._select_settings_menu(0)

        settings_body.addWidget(menu_panel)
        settings_body.addWidget(self.settings_stack, 1)
        layout.addLayout(settings_body)
        layout.addStretch(1)

        content = QWidget()
        content.setObjectName("PageContent")
        content.setLayout(layout)
        scroll = QScrollArea()
        scroll.setObjectName("PageScrollArea")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)
        self.settings_scroll = scroll

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(scroll, 1)
        action_bar = make_panel("SettingsActionBar")
        self.action_bar = action_bar
        action_layout = QHBoxLayout(action_bar)
        action_layout.setContentsMargins(28, 12, 28, 12)
        action_hint = QLabel("设置保存在本机，可随时调整。")
        action_hint.setObjectName("Subtitle")
        action_layout.addWidget(action_hint)
        action_layout.addStretch(1)
        action_layout.addWidget(save)
        outer.addWidget(action_bar)

    def _add_settings_page(self, menu_layout: QVBoxLayout, title: str, *sections: QFrame) -> None:
        page = QWidget()
        page.setObjectName("SettingsSubPage")
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(16)
        if len(sections) == 2:
            grid = QGridLayout()
            grid.setHorizontalSpacing(16)
            grid.setVerticalSpacing(16)
            grid.addWidget(sections[0], 0, 0)
            grid.addWidget(sections[1], 0, 1)
            self.section_grids.append((grid, (sections[0], sections[1])))
            page_layout.addLayout(grid)
        else:
            for section in sections:
                page_layout.addWidget(section)
        page_layout.addStretch(1)

        index = self.settings_stack.addWidget(page)
        button = QPushButton(title)
        button.setObjectName("SettingsMenuButton")
        button.setCheckable(True)
        button.clicked.connect(lambda checked=False, page_index=index: self._select_settings_menu(page_index))
        self.settings_menu_buttons.append(button)
        menu_layout.addWidget(button)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        compact = self.width() < 900
        self.content_layout.setContentsMargins(28, 12 if compact else 16, 28, 20)
        for grid, sections in self.section_grids:
            grid.addWidget(sections[0], 0, 0)
            grid.addWidget(sections[1], 1 if compact else 0, 0 if compact else 1)
        self._position_shortcut_rows(compact=compact)

    def _position_shortcut_rows(self, *, compact: bool) -> None:
        for column, header in enumerate(self.shortcut_headers):
            header.setVisible(not compact)
            self.shortcut_grid.addWidget(header, 0, column)
        for index, (action_label, scope_label, edit, buttons) in enumerate(self.shortcut_rows, start=1):
            if compact:
                row = (index - 1) * 2
                self.shortcut_grid.addWidget(action_label, row, 0)
                self.shortcut_grid.addWidget(scope_label, row, 1)
                self.shortcut_grid.addWidget(edit, row + 1, 0)
                self.shortcut_grid.addWidget(buttons, row + 1, 1)
            else:
                self.shortcut_grid.addWidget(action_label, index, 0)
                self.shortcut_grid.addWidget(scope_label, index, 1)
                self.shortcut_grid.addWidget(edit, index, 2)
                self.shortcut_grid.addWidget(buttons, index, 3)

    def _select_settings_menu(self, index: int) -> None:
        self.settings_stack.setCurrentIndex(index)
        for button_index, button in enumerate(self.settings_menu_buttons):
            button.setChecked(button_index == index)

    def _make_section(self, title: str) -> QFrame:
        panel = make_panel("SettingsSection")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(20, 18, 20, 18)
        panel_layout.setSpacing(14)
        title_label = QLabel(title)
        title_label.setObjectName("SectionTitle")
        panel_layout.addWidget(title_label)
        return panel

    def _make_prompt_section(self, title: str, prompt: str, button_text: str) -> QFrame:
        panel = self._make_section(title)
        preview = QTextEdit()
        preview.setObjectName("PromptPreview")
        preview.setReadOnly(True)
        preview.setPlainText(prompt)
        preview.setMinimumHeight(300)
        copy_button = QPushButton(button_text)
        copy_button.setObjectName("SecondaryAccentButton")
        copy_button.clicked.connect(
            lambda checked=False, text=prompt, button=copy_button, label=button_text: self._copy_prompt(
                text,
                button,
                label,
            )
        )
        panel.layout().addWidget(preview, 1)
        panel.layout().addWidget(copy_button, 0, Qt.AlignmentFlag.AlignLeft)
        return panel

    def _copy_prompt(self, prompt: str, button: QPushButton, original_text: str) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(prompt)
        button.setText("已复制")
        QTimer.singleShot(1500, lambda: button.setText(original_text))

    def _refresh_shortcut_edits(self) -> None:
        db = self.window.database
        for action in SHORTCUT_ACTIONS:
            editor = self.shortcut_edits[action.action_id]
            value = db.get_setting(action.setting_key, action.default)
            editor.setKeySequence(QKeySequence(normalize_shortcut_text(value)))

    def _reset_shortcuts_to_defaults(self) -> None:
        for action in SHORTCUT_ACTIONS:
            self.shortcut_edits[action.action_id].setKeySequence(QKeySequence(action.default))

    def _shortcut_values_for_save(self) -> dict[str, str] | None:
        values: dict[str, str] = {}
        seen: dict[str, str] = {}
        for action in SHORTCUT_ACTIONS:
            sequence = self.shortcut_edits[action.action_id].keySequence()
            text = sequence.toString(QKeySequence.SequenceFormat.PortableText)
            if text:
                duplicate = seen.get(text)
                if duplicate is not None:
                    QMessageBox.warning(
                        self,
                        "快捷键冲突",
                        f"“{duplicate}”和“{action.label}”使用了相同快捷键：{text}",
                    )
                    return None
                seen[text] = action.label
            values[action.setting_key] = text
        return values

    def refresh(self) -> None:
        db = self.window.database
        self.default_single_count.setValue(int(db.get_setting("default_exam_single_count", "10")))
        self.default_multiple_count.setValue(int(db.get_setting("default_exam_multiple_count", "5")))
        self.default_true_false_count.setValue(int(db.get_setting("default_exam_true_false_count", "5")))
        self.default_fill_blank_count.setValue(int(db.get_setting("default_exam_fill_blank_count", "5")))
        self.shuffle_questions.setChecked(db.get_setting("default_shuffle_questions", "1") == "1")
        self.shuffle_options.setChecked(db.get_setting("default_shuffle_options", "0") == "1")
        self.allow_unanswered.setChecked(db.get_setting("default_allow_unanswered_submit", "0") == "1")
        self.show_exam_detail.setChecked(db.get_setting("default_show_exam_detail", "1") == "1")
        self.exam_auto_next.setChecked(db.get_setting("default_exam_auto_next", "0") == "1")
        self.auto_submit.setChecked(db.get_setting("auto_submit_after_choice", "0") == "1")
        self.practice_auto_next.setChecked(db.get_setting("practice_auto_next_after_answer", "0") == "1")
        self.remember_practice.setChecked(db.get_setting("remember_practice_progress", "1") == "1")
        self.remember_exam.setChecked(db.get_setting("remember_exam_progress", "1") == "1")
        self.confirm_delete_wrong_round.setChecked(db.get_setting("confirm_delete_wrong_round", "1") == "1")
        self.font_size.setValue(int(db.get_setting("font_size", "14")))
        self.question_font_size.setValue(int(db.get_setting("question_font_size", "18")))
        self.ui_scale.setValue(int(db.get_setting("ui_scale", "100")))
        self._refresh_shortcut_edits()

    def _save(self) -> None:
        shortcut_values = self._shortcut_values_for_save()
        if shortcut_values is None:
            return
        db = self.window.database
        db.set_setting("default_exam_single_count", str(self.default_single_count.value()))
        db.set_setting("default_exam_multiple_count", str(self.default_multiple_count.value()))
        db.set_setting("default_exam_true_false_count", str(self.default_true_false_count.value()))
        db.set_setting("default_exam_fill_blank_count", str(self.default_fill_blank_count.value()))
        db.set_setting("default_shuffle_questions", "1" if self.shuffle_questions.isChecked() else "0")
        db.set_setting("default_shuffle_options", "1" if self.shuffle_options.isChecked() else "0")
        db.set_setting("default_allow_unanswered_submit", "1" if self.allow_unanswered.isChecked() else "0")
        db.set_setting("default_show_exam_detail", "1" if self.show_exam_detail.isChecked() else "0")
        db.set_setting("default_exam_auto_next", "1" if self.exam_auto_next.isChecked() else "0")
        db.set_setting("auto_submit_after_choice", "1" if self.auto_submit.isChecked() else "0")
        db.set_setting("practice_auto_next_after_answer", "1" if self.practice_auto_next.isChecked() else "0")
        db.set_setting("remember_practice_progress", "1" if self.remember_practice.isChecked() else "0")
        db.set_setting("remember_exam_progress", "1" if self.remember_exam.isChecked() else "0")
        if not self.remember_practice.isChecked():
            db.set_setting("practice_session_state", "")
        if not self.remember_exam.isChecked():
            db.set_setting("exam_session_state", "")
        db.set_setting("confirm_delete_wrong_round", "1" if self.confirm_delete_wrong_round.isChecked() else "0")
        db.set_setting("font_size", str(self.font_size.value()))
        db.set_setting("question_font_size", str(self.question_font_size.value()))
        db.set_setting("ui_scale", str(self.ui_scale.value()))
        for key, value in shortcut_values.items():
            db.set_setting(key, value)
        self.window.reload_shortcuts()
        self.window.apply_settings_style()
        QMessageBox.information(self, "设置", "设置已保存。")

    def _clear_all_rounds(self) -> None:
        result = QMessageBox.question(
            self,
            "清除所有轮次记录",
            "确认清除所有刷题和考试轮次记录吗？题目、答题历史和累计错题次数不会删除。",
        )
        if result != QMessageBox.StandardButton.Yes:
            return
        db = self.window.database
        db.clear_practice_rounds()
        db.clear_wrong_rounds()
        db.set_setting("practice_session_state", "")
        db.set_setting("exam_session_state", "")
        self.window.invalidate_data_pages()
        QMessageBox.information(self, "设置", "所有轮次记录已清除。")
