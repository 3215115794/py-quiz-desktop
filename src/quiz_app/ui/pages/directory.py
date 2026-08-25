from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Sequence

from PySide6.QtCore import QEvent, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QIntValidator, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTextEdit,
    QToolButton,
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
from ..icons import tabler_icon
from ..table import ReadOnlyTableModel, SmoothTableView, TableColumnSpec


class CategoryEditDialog(QDialog):
    def __init__(
        self,
        *,
        parent: QWidget,
        categories: Sequence[Category],
        category: Category | None = None,
        default_parent_id: int | None = None,
    ) -> None:
        super().__init__(parent)
        self.category = category
        self.setWindowTitle("编辑目录" if category else "新建目录")
        self.setMinimumWidth(520)

        self.parent_combo = StyledComboBox()
        self.parent_combo.addItem("顶级分类", None)
        for item in categories:
            if category is not None and item.id == category.id:
                continue
            self.parent_combo.addItem(item.path, item.id)
        self.name_edit = QLineEdit()
        self.description_edit = QTextEdit()
        self.description_edit.setMaximumHeight(90)
        self.notes_edit = QTextEdit()
        self.notes_edit.setMaximumHeight(120)

        if category is not None:
            self.name_edit.setText(category.name)
            self.description_edit.setPlainText(category.description)
            self.notes_edit.setPlainText(category.notes)
            set_combo_value(self.parent_combo, category.parent_id)
            self.parent_combo.setEnabled(False)
        else:
            set_combo_value(self.parent_combo, default_parent_id)

        form = QGridLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(12)
        form.addWidget(QLabel("上级分类"), 0, 0)
        form.addWidget(self.parent_combo, 0, 1)
        form.addWidget(QLabel("名称"), 1, 0)
        form.addWidget(self.name_edit, 1, 1)
        form.addWidget(QLabel("描述"), 2, 0, Qt.AlignmentFlag.AlignTop)
        form.addWidget(self.description_edit, 2, 1)
        form.addWidget(QLabel("备注"), 3, 0, Qt.AlignmentFlag.AlignTop)
        form.addWidget(self.notes_edit, 3, 1)

        save = QPushButton("保存")
        save.setObjectName("PrimaryButton")
        save.clicked.connect(self.accept)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(save)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.setSpacing(16)
        layout.addLayout(form)
        layout.addLayout(buttons)

    def values(self) -> tuple[str, int | None, str, str]:
        return (
            self.name_edit.text().strip(),
            self.parent_combo.currentData(),
            self.description_edit.toPlainText().strip(),
            self.notes_edit.toPlainText().strip(),
        )

    def accept(self) -> None:
        if not self.name_edit.text().strip():
            QMessageBox.information(self, "目录名称", "请填写目录名称。")
            return
        super().accept()


class DirectoryPage(QWidget):
    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.window = window
        self.setObjectName("DirectoryPage")
        self.categories: dict[int, Category] = {}
        self.tree = QTreeWidget()
        self.tree.setObjectName("CategoryTree")
        self.tree.setHeaderLabels(["目录", "题数", "描述"])
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setUniformRowHeights(True)
        self.tree.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tree.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tree.setWordWrap(False)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.tree.header().resizeSection(0, 280)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.tree.header().resizeSection(1, 90)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tree.itemDoubleClicked.connect(lambda *_: self._start_practice())
        self.tree.currentItemChanged.connect(self._selection_changed)
        self.tree_empty_label = QLabel("还没有题库，先导入一个 Word、文本或 PDF 题库。")
        self.tree_empty_label.setObjectName("EmptyState")
        self.tree_empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tree_stack = QStackedWidget()
        self.tree_stack.addWidget(self.tree_empty_label)
        self.tree_stack.addWidget(self.tree)
        self.stats_label = QLabel()
        self.stats_label.setObjectName("SummaryText")
        self.stats_label.setWordWrap(True)
        self.stats_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.current_category_label = QLabel("请选择题库目录")
        self.current_category_label.setObjectName("SummaryTitle")

        self.start_practice_button = QPushButton("开始刷题")
        self.start_practice_button.setObjectName("PrimaryButton")
        self.start_practice_button.setIcon(tabler_icon("player-play", "#ffffff"))
        self.start_practice_button.clicked.connect(self._start_practice)
        self.start_exam_button = QPushButton("进入考试")
        self.start_exam_button.setObjectName("SecondaryButton")
        self.start_exam_button.setIcon(tabler_icon("clipboard-check"))
        self.start_exam_button.clicked.connect(self._start_exam)
        self.import_button = QPushButton("导入文字题库")
        self.import_button.setObjectName("SecondaryAccentButton")
        self.import_button.setIcon(tabler_icon("file-upload", "#0f8a72"))
        self.import_button.clicked.connect(self._import_docx)
        self.image_import_button = QPushButton("导入图片选项题库")
        self.image_import_button.setObjectName("HighlightedImportButton")
        self.image_import_button.setIcon(tabler_icon("photo-up", "#2563eb"))
        self.image_import_button.clicked.connect(self._import_image_option_docx)

        self.more_button = QToolButton()
        self.more_button.setObjectName("MoreButton")
        self.more_button.setText("更多")
        self.more_button.setIcon(tabler_icon("dots"))
        self.more_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.more_button)
        self.more_button.setMenu(menu)
        self.maintenance_actions: dict[str, QAction] = {}

        def add_action(key: str, text: str, icon_name: str, handler) -> QAction:
            action = QAction(tabler_icon(icon_name), text, self)
            action.triggered.connect(handler)
            menu.addAction(action)
            self.maintenance_actions[key] = action
            return action

        add_action("new", "新建分类", "plus", self._create_category)
        add_action("edit", "编辑分类", "edit", self._edit_category)
        add_action("duplicate", "复制题库", "copy", self._duplicate_category)
        add_action("delete", "删除题库", "trash", self._delete_category)
        menu.addSeparator()
        add_action("repair", "一键修复题干数字", "refresh", self._repair_numeric_stems)
        add_action("refresh", "刷新", "refresh", self.refresh)

        self.import_report = QLabel()
        self.import_report.setObjectName("Subtitle")
        self.import_report.setWordWrap(True)

        layout = QVBoxLayout(self)
        self.content_layout = layout
        layout.setContentsMargins(28, 16, 28, 20)
        layout.setSpacing(14)
        summary = make_panel("DirectoryStatusBar")
        summary_layout = QHBoxLayout(summary)
        summary_layout.setContentsMargins(18, 10, 18, 10)
        summary_layout.setSpacing(12)
        summary_layout.addWidget(self.current_category_label)
        summary_layout.addWidget(self.stats_label, 1)
        summary_layout.addWidget(self.start_exam_button)
        summary_layout.addWidget(self.start_practice_button)
        layout.addWidget(summary)

        panel = make_panel("DirectoryPanel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(20, 18, 20, 18)
        panel_layout.setSpacing(14)
        tools = QHBoxLayout()
        title_group = QWidget()
        title_group.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        title_layout = QVBoxLayout(title_group)
        title_layout.setContentsMargins(0, 0, 0, 0)
        title_layout.setSpacing(4)
        section_title = QLabel("题库目录")
        section_title.setObjectName("SectionTitle")
        section_subtitle = QLabel("按目录管理题目，并从当前选中题库开始练习或考试。")
        section_subtitle.setObjectName("Subtitle")
        section_subtitle.setWordWrap(True)
        title_layout.addWidget(section_title)
        title_layout.addWidget(section_subtitle)
        tools.addWidget(title_group, 1)
        tools.addWidget(self.import_button)
        tools.addWidget(self.image_import_button)
        tools.addWidget(self.more_button)
        panel_layout.addLayout(tools)
        panel_layout.addWidget(self.import_report)
        panel_layout.addWidget(self.tree_stack, 1)
        layout.addWidget(panel, 1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        compact = self.width() < 900
        self.content_layout.setContentsMargins(28, 12 if compact else 16, 28, 20)

    def refresh(self) -> None:
        selected_id = self._selected_category_id()
        self.tree.clear()
        categories = self.window.database.list_categories()
        self.categories = {category.id: category for category in categories}
        stats = self.window.database.stats()
        self.stats_label.setText(
            f"题目总数 {stats['total_questions']} 道 · 题库目录 {stats['total_categories']} 个 · "
            f"累计错题 {stats['wrong_questions']} 道 · 重点题 {stats['starred_questions']} 道"
        )
        items: dict[int, QTreeWidgetItem] = {}
        for category in categories:
            item = QTreeWidgetItem([category.name, str(category.question_count), category.description])
            item.setData(0, Qt.ItemDataRole.UserRole, category.id)
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignCenter)
            if category.notes:
                item.setToolTip(0, category.notes)
                item.setToolTip(2, category.notes)
            items[category.id] = item
            if category.parent_id and category.parent_id in items:
                items[category.parent_id].addChild(item)
            else:
                self.tree.addTopLevelItem(item)
        self.tree.expandAll()
        self.tree_stack.setCurrentWidget(self.tree if categories else self.tree_empty_label)
        if selected_id in items:
            self.tree.setCurrentItem(items[selected_id])
        elif self.tree.topLevelItemCount() > 0:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self._selection_changed(self.tree.currentItem(), None)

    def _selection_changed(self, current: QTreeWidgetItem | None, _previous) -> None:
        category = self._selected_category() if current is not None else None
        if category is None:
            self.current_category_label.setText("请选择题库目录")
        else:
            self.current_category_label.setText(category.path)
        has_category = category is not None
        self.start_practice_button.setEnabled(has_category)
        for key in ("edit", "duplicate", "delete"):
            self.maintenance_actions[key].setEnabled(has_category)

    def _selected_category_id(self) -> int | None:
        item = self.tree.currentItem()
        if item is None:
            return None
        return item.data(0, Qt.ItemDataRole.UserRole)

    def _selected_category(self) -> Category | None:
        category_id = self._selected_category_id()
        return self.categories.get(category_id) if category_id is not None else None

    def _create_category(self) -> None:
        dialog = CategoryEditDialog(
            parent=self,
            categories=list(self.categories.values()),
            default_parent_id=self._selected_category_id(),
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name, parent_id, description, notes = dialog.values()
        try:
            self.window.database.create_category(
                name,
                parent_id=parent_id,
                description=description,
                notes=notes,
            )
        except ValueError as exc:
            QMessageBox.warning(self, "新建分类", str(exc))
            return
        self.refresh()
        self.window.invalidate_data_pages(refresh_current=False)

    def _edit_category(self) -> None:
        category = self._selected_category()
        if category is None:
            QMessageBox.information(self, "编辑分类", "请先选择一个题库目录。")
            return
        dialog = CategoryEditDialog(
            parent=self,
            categories=list(self.categories.values()),
            category=category,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name, _parent_id, description, notes = dialog.values()
        try:
            self.window.database.update_category(
                category.id,
                name=name,
                description=description,
                notes=notes,
            )
        except ValueError as exc:
            QMessageBox.warning(self, "编辑分类", str(exc))
            return
        self.refresh()
        self.window.invalidate_data_pages(refresh_current=False)

    def _duplicate_category(self) -> None:
        category = self._selected_category()
        if category is None:
            QMessageBox.information(self, "复制题库", "请先选择一个题库目录。")
            return
        new_id = self.window.database.duplicate_category(category.id)
        self.refresh()
        self.window.invalidate_data_pages(refresh_current=False)
        QMessageBox.information(self, "复制题库", f"已复制为：{self.categories[new_id].path}")

    def _delete_category(self) -> None:
        category = self._selected_category()
        if category is None:
            QMessageBox.information(self, "删除题库", "请先选择一个题库目录。")
            return
        question_count = len(self.window.database.get_questions(category.id))
        result = QMessageBox.question(
            self,
            "删除题库",
            (
                f"确认删除“{category.path}”吗？\n\n"
                f"将删除该题库及其子目录、{question_count} 道题、选项、作答记录和相关错题轮次。"
                "此操作不可撤销。"
            ),
        )
        if result != QMessageBox.StandardButton.Yes:
            return
        try:
            self.window.database.delete_category(category.id)
        except ValueError as exc:
            QMessageBox.warning(self, "删除题库", str(exc))
            return
        self.window.database.set_setting("practice_session_state", "")
        self.window.database.set_setting("exam_session_state", "")
        self.window.invalidate_data_pages()
        self.import_report.setText(f"已删除题库：{category.path}")

    def _start_practice(self) -> None:
        category_id = self._selected_category_id()
        if category_id is None:
            QMessageBox.information(self, "开始刷题", "请先选择一个具体题库。")
            return
        self.window.show_practice(category_id, select_round_only=True)

    def _start_exam(self) -> None:
        self.window.show_exam(self._selected_category_id())

    def _import_docx(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择文字题库文件",
            str(Path.cwd()),
            "题库文件 (*.docx *.txt *.md *.pdf);;Word 文档 (*.docx);;文本文件 (*.txt *.md);;PDF 文件 (*.pdf)",
        )
        if not path:
            return
        result = import_local_file(path)
        inserted = self.window.database.import_questions(result.questions)
        message = (
            f"已导入 {inserted} 道题；解析成功 {result.success_count} 道，"
            f"失败 {result.failure_count} 条。"
        )
        if result.failures:
            first = result.failures[0]
            location = f"第 {first.line_number} 段" if first.line_number else "文档结构"
            message += f" 首个问题：{location}，{first.message}。"
        self.import_report.setText(message)
        self.refresh()
        self.window.invalidate_data_pages(refresh_current=False)

    def _import_image_option_docx(self) -> None:
        dialog = ImageOptionImportDialog(self.window, self)
        self.image_option_import_dialog = dialog
        dialog.imported.connect(self._image_option_imported)
        dialog.finished.connect(self.refresh)
        dialog.show()

    @Slot(int, object)
    def _image_option_imported(self, inserted: int, result: ImportResult) -> None:
        message = (
            f"已导入 {inserted} 道题；解析成功 {result.success_count} 道，"
            f"失败 {result.failure_count} 条。"
        )
        if result.failures:
            first = result.failures[0]
            location = f"第 {first.line_number} 段" if first.line_number else "文档结构"
            message += f" 首个问题：{location}，{first.message}。"
        self.import_report.setText(message)

    def _repair_numeric_stems(self) -> None:
        matches = self.window.database.preview_numeric_stem_repairs(limit=3)
        if not matches:
            self.import_report.setText("未发现需要修复题干开头数字或年份的题目。")
            return
        repaired = self.window.database.repair_numeric_stems()
        sample_lines = [
            f"{match.old_stem[:36]} → {match.new_stem[:36]}"
            for match in matches[:2]
        ]
        message = f"已修复 {repaired} 道题干开头数字或年份。"
        if sample_lines:
            message += " 示例：" + "；".join(sample_lines)
        self.import_report.setText(message)
        self.refresh()
        self.window.invalidate_data_pages(refresh_current=False)


@dataclass(frozen=True)
class ImportPreviewRow:
    row_id: int
    question_type: str
    answer: str
    image_text: str
    stem: str
    status: str
    failure_reason: str


class ImageOptionImportDialog(QDialog):
    imported = Signal(int, object)

    def __init__(self, window: MainWindow, parent: QWidget) -> None:
        super().__init__(parent)
        self.window = window
        self.result: ImportResult | None = None
        self.setWindowTitle("导入图片选项题库")
        self.resize(900, 620)

        self.path_edit = QLineEdit()
        browse = QPushButton("选择 Word 文件")
        browse.clicked.connect(self._browse)

        self.preview_button = QPushButton("解析预览")
        self.preview_button.setObjectName("PrimaryButton")
        self.preview_button.clicked.connect(self._preview)
        self.import_button = QPushButton("导入可导入题")
        self.import_button.setEnabled(False)
        self.import_button.clicked.connect(self._import_valid)
        close_button = QPushButton("关闭")
        close_button.clicked.connect(self.reject)

        self.summary = QLabel(
            "先解析 Word 结构并展示可导入题和失败项；确认后才写入题库。"
            "图片选项题要求图片在题干和答案之间，判断题和填空题可按普通题格式混排。"
        )
        self.summary.setObjectName("Subtitle")
        self.summary.setWordWrap(True)

        self.preview_model = ReadOnlyTableModel(
            (
                TableColumnSpec("题型", lambda row: row.question_type, width=96),
                TableColumnSpec("答案", lambda row: row.answer, width=84),
                TableColumnSpec("图片", lambda row: row.image_text, width=80),
                TableColumnSpec(
                    "题干",
                    lambda row: row.stem,
                    stretch=True,
                    tooltip=lambda row: row.stem,
                ),
                TableColumnSpec(
                    "状态",
                    lambda row: row.status,
                    width=90,
                    foreground=lambda row: "#0f8a72" if row.status == "可导入" else "#b42318",
                ),
                TableColumnSpec(
                    "失败原因",
                    lambda row: row.failure_reason,
                    width=200,
                    tooltip=lambda row: row.failure_reason,
                ),
            ),
            row_id=lambda row: row.row_id,
        )
        self.table = SmoothTableView(
            self.preview_model,
            selection_mode=QAbstractItemView.SelectionMode.SingleSelection,
        )
        self.report = QTextEdit()
        self.report.setReadOnly(True)
        self.report.setMaximumHeight(120)

        file_row = QHBoxLayout()
        file_row.addWidget(self.path_edit, 1)
        file_row.addWidget(browse)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        button_row.addWidget(self.preview_button)
        button_row.addWidget(self.import_button)
        button_row.addWidget(close_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        title = QLabel("图片选项题库导入预览")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)
        layout.addWidget(self.summary)
        layout.addLayout(file_row)
        layout.addLayout(button_row)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.report)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择图片选项 Word 题库",
            str(Path.cwd()),
            "Word 文档 (*.docx)",
        )
        if path:
            self.path_edit.setText(path)
            self.result = None
            self.import_button.setEnabled(False)
            self.table.set_rows(())
            self.report.clear()

    def _preview(self) -> None:
        path = Path(self.path_edit.text().strip())
        if not path.exists():
            QMessageBox.warning(self, "导入图片选项题库", "请选择有效的 .docx 文件。")
            return
        result = import_image_option_docx(path)
        self.result = result
        self._render_result(result)

    def _render_result(self, result: ImportResult) -> None:
        questions = result.questions
        failures = result.failures
        rows: list[ImportPreviewRow] = []
        for row_id, question in enumerate(questions):
            image_text = (
                f"{len(question.option_images)} 张"
                if question.option_images
                else "无"
            )
            rows.append(
                ImportPreviewRow(
                    row_id=row_id,
                    question_type=QUESTION_TYPE_LABELS.get(
                        question.question_type,
                        question.question_type,
                    ),
                    answer=format_answer(question.question_type, question.answer_text),
                    image_text=image_text,
                    stem=question.stem[:120],
                    status="可导入",
                    failure_reason="",
                )
            )
        for offset, failure in enumerate(failures, start=len(rows)):
            rows.append(
                ImportPreviewRow(
                    row_id=offset,
                    question_type="",
                    answer="",
                    image_text="",
                    stem=failure.content[:120],
                    status="不可导入",
                    failure_reason=failure.message,
                )
            )
        self.table.set_rows(rows, preserve_scroll=False)

        image_question_count = sum(1 for question in questions if question.option_images)
        image_count = sum(len(question.option_images) for question in questions)
        lines = [
            f"文件：{result.source_path}",
            f"可导入：{len(questions)} 道",
            f"图片选项题：{image_question_count} 道，图片 {image_count} 张",
            f"失败：{len(failures)} 条",
        ]
        if failures:
            lines.append("")
            lines.append("失败明细：")
            for failure in failures[:20]:
                location = f"第 {failure.line_number} 段" if failure.line_number else "文档结构"
                lines.append(f"- {location}：{failure.message} {failure.content}")
            if len(failures) > 20:
                lines.append(f"- 其余 {len(failures) - 20} 条未展开")
        self.report.setPlainText("\n".join(lines))
        self.import_button.setEnabled(bool(questions))

    def _import_valid(self) -> None:
        if self.result is None:
            QMessageBox.information(self, "导入图片选项题库", "请先解析预览。")
            return
        questions = self.result.questions
        if not questions:
            QMessageBox.information(self, "导入图片选项题库", "没有可导入的题目。")
            return
        inserted = self.window.database.import_questions(questions)
        self.window.invalidate_data_pages(refresh_current=False)
        self.imported.emit(inserted, self.result)
        self.import_button.setEnabled(False)
        QMessageBox.information(self, "导入图片选项题库", f"已导入 {inserted} 道题。")


class ImportPage(QWidget):
    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.window = window
        self.path_edit = QLineEdit()
        sample = Path(__file__).resolve().parents[2] / "题库示例.docx"
        if sample.exists():
            self.path_edit.setText(str(sample))
        browse = QPushButton("选择 Word 文件")
        browse.clicked.connect(self._browse)
        import_button = QPushButton("导入题库")
        import_button.setObjectName("PrimaryButton")
        import_button.clicked.connect(self._import)
        self.report = QTextEdit()
        self.report.setReadOnly(True)

        row = QHBoxLayout()
        row.addWidget(self.path_edit, 1)
        row.addWidget(browse)
        row.addWidget(import_button)

        layout = page_layout("导入题库", "支持当前样例 Word 段落格式，导入后自动生成目录。", self.window)
        layout.addLayout(row)
        layout.addWidget(self.report, 1)
        self.setLayout(layout)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择题库 Word 文件",
            str(Path.cwd()),
            "Word 文档 (*.docx)",
        )
        if path:
            self.path_edit.setText(path)

    def _import(self) -> None:
        path = Path(self.path_edit.text().strip())
        if not path.exists():
            QMessageBox.warning(self, "文件不存在", "请选择有效的 .docx 文件。")
            return
        result = import_docx(path)
        inserted = self.window.database.import_questions(result.questions)
        lines = [
            f"文件：{path}",
            f"成功解析：{result.success_count} 道",
            f"写入数据库：{inserted} 道",
            f"失败：{result.failure_count} 条",
        ]
        if result.failures:
            lines.append("")
            lines.append("失败明细：")
            for failure in result.failures:
                location = f"第 {failure.line_number} 段" if failure.line_number else "文档结构"
                lines.append(f"- {location}：{failure.message} {failure.content}")
        self.report.setPlainText("\n".join(lines))
        self.window.invalidate_data_pages()
