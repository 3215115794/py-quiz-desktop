from __future__ import annotations

from pathlib import Path
from typing import Sequence

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QIntValidator, QKeySequence, QPalette, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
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

from ..database import QuizDatabase
from ..models import Category, Option, Question
from ..services import display_options
from .icons import tabler_icon


def normalize_shortcut_text(value: str) -> str:
    sequence = QKeySequence(value.strip())
    if sequence.isEmpty():
        return ""
    return sequence.toString(QKeySequence.SequenceFormat.PortableText)


class NumberInput(QWidget):
    def __init__(
        self,
        minimum: int,
        maximum: int,
        *,
        step: int = 1,
        value: int | None = None,
    ) -> None:
        super().__init__()
        self.minimum = minimum
        self.maximum = maximum
        self.step = step
        self.setObjectName("NumberInput")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        self.minus_button = QPushButton("−", self)
        self.minus_button.setObjectName("NumberStepButton")
        self.plus_button = QPushButton("+", self)
        self.plus_button.setObjectName("NumberStepButton")
        self.edit = QLineEdit(self)
        self.edit.setObjectName("NumberInputEdit")
        self.edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.edit.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.edit.setValidator(QIntValidator(minimum, maximum, self))
        self.edit.editingFinished.connect(self._clamp_current_text)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(self.minus_button)
        layout.addWidget(self.edit)
        layout.addWidget(self.plus_button)

        self.minus_button.clicked.connect(lambda: self.setValue(self.value() - self.step))
        self.plus_button.clicked.connect(lambda: self.setValue(self.value() + self.step))
        self.setValue(value if value is not None else minimum)

    def value(self) -> int:
        try:
            return int(self.edit.text())
        except ValueError:
            return self.minimum

    def setValue(self, value: int) -> None:
        clamped = max(self.minimum, min(self.maximum, int(value)))
        self.edit.setText(str(clamped))

    def _clamp_current_text(self) -> None:
        self.setValue(self.value())


class StyledComboBox(QComboBox):
    """统一下拉弹层，避免 Windows 原生弹出容器透出黑色背景。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._configure_popup()

    def _configure_popup(self) -> None:
        view = self.view()
        view.setObjectName("ComboPopupView")
        view.setFrameShape(QFrame.Shape.NoFrame)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setTextElideMode(Qt.TextElideMode.ElideRight)

        popup = view.window()
        popup.setObjectName("ComboPopup")
        popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        popup.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        popup.setAutoFillBackground(True)
        palette = popup.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor("#ffffff"))
        palette.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
        popup.setPalette(palette)
        if isinstance(popup, QFrame):
            popup.setFrameShape(QFrame.Shape.NoFrame)
            popup.setLineWidth(0)

    def showPopup(self) -> None:
        self._configure_popup()
        popup = self.view().window()
        popup.setMinimumWidth(self.width())
        super().showPopup()


class PageZoomControl(QWidget):
    OPTIONS = (80, 90, 100, 110, 120)

    def __init__(self, window) -> None:
        super().__init__()
        self.window = window
        self.setObjectName("PageZoomControl")

        self.label = QLabel("缩放")
        self.label.setObjectName("InlineLabel")
        self.combo = StyledComboBox()
        self.combo.setObjectName("PageZoomCombo")
        for value in self.OPTIONS:
            self.combo.addItem(f"{value}%", value)
        self.combo.currentIndexChanged.connect(self._changed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.label)
        layout.addWidget(self.combo)
        self.refresh()

    def refresh(self) -> None:
        scale = int(self.window.database.get_setting("ui_scale", "100"))
        index = self.combo.findData(scale)
        if index < 0:
            index = self.combo.findData(100)
        self.combo.blockSignals(True)
        self.combo.setCurrentIndex(index)
        self.combo.blockSignals(False)

    def _changed(self, _index: int = -1) -> None:
        scale = self.combo.currentData()
        if scale is not None:
            self.window.set_ui_scale(int(scale))


class AnswerOption(QFrame):
    selectedChanged = Signal()

    def __init__(self, option: Option, *, multiple: bool) -> None:
        super().__init__()
        self.option = option
        self.multiple = multiple
        self._checked = False
        self._state = "neutral"
        self.setObjectName("AnswerOption")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        badge_text = option.label
        text = option.content
        if option.label == option.content and option.label in {"对", "错"}:
            badge_text = "✓" if option.label == "对" else "×"
            text = option.label
        self.badge = QLabel(badge_text)
        self.badge.setObjectName("AnswerBadge")
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setFixedSize(48, 48)
        self.badge.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.label = QLabel(text)
        self.label.setObjectName("AnswerText")
        self.label.setWordWrap(True)
        self.label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.label.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(18)
        layout.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.label, 1)
        self._apply_visual_state()

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, checked: bool) -> None:
        if self._checked == checked:
            return
        self._checked = checked
        if self._state not in {"correct", "wrong"}:
            self._state = "selected" if checked else "neutral"
        self._apply_visual_state()
        self.selectedChanged.emit()

    def set_result_state(self, state: str) -> None:
        self._state = state
        self._apply_visual_state()

    def reset_result_state(self) -> None:
        self._state = "selected" if self._checked else "neutral"
        self._apply_visual_state()

    def answer_label(self) -> str:
        return self.option.label

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.setChecked(not self._checked if self.multiple else True)
        super().mousePressEvent(event)

    def _apply_visual_state(self) -> None:
        self.setProperty("state", self._state)
        self.badge.setProperty("state", self._state)
        self.label.setProperty("state", self._state)
        for widget in (self, self.badge, self.label):
            refresh_style(widget)


class ImagePreviewDialog(QDialog):
    def __init__(
        self,
        path: Path,
        parent: QWidget | None = None,
        *,
        title: str = "题目图片",
    ) -> None:
        super().__init__(parent)
        self.path = path
        self._source = QPixmap(str(path))
        self._fit_to_window = True
        self.setObjectName("ImagePreviewDialog")
        self.setWindowTitle(f"查看原图 · {title}")
        self.setModal(True)
        self.resize(900, 640)

        self.image_label = QLabel()
        self.image_label.setObjectName("ImagePreviewDisplay")
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName("ImagePreviewScroll")
        self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll_area.setWidgetResizable(False)
        self.scroll_area.setWidget(self.image_label)

        self.scale_button = QPushButton("查看 100%")
        self.scale_button.setObjectName("SecondaryButton")
        self.scale_button.clicked.connect(self._toggle_scale)
        close_button = QPushButton("关闭")
        close_button.clicked.connect(self.close)

        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.addWidget(QLabel(title))
        toolbar.addStretch(1)
        toolbar.addWidget(self.scale_button)
        toolbar.addWidget(close_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 18)
        layout.setSpacing(12)
        layout.addLayout(toolbar)
        layout.addWidget(self.scroll_area, 1)

        if self._source.isNull():
            self.image_label.setText(f"图片无法加载：{path.name}")
            self.scale_button.setEnabled(False)
        else:
            QTimer.singleShot(0, self._sync_image)

    @property
    def fit_to_window(self) -> bool:
        return self._fit_to_window

    def _toggle_scale(self) -> None:
        self._fit_to_window = not self._fit_to_window
        self.scale_button.setText("查看 100%" if self._fit_to_window else "适合窗口")
        self._sync_image()

    def _sync_image(self) -> None:
        if self._source.isNull():
            return
        if self._fit_to_window:
            viewport = self.scroll_area.viewport().size()
            bounds = QSize(max(80, viewport.width() - 24), max(80, viewport.height() - 24))
            pixmap = self._source.scaled(
                bounds,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        else:
            pixmap = self._source
        self.image_label.setPixmap(pixmap)
        self.image_label.resize(pixmap.size())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._fit_to_window:
            self._sync_image()


class ImageOptionLabel(QLabel):
    activated = Signal(object)

    def __init__(
        self,
        path: Path,
        *,
        allow_preview: bool = False,
        preserve_native_size: bool = False,
        preview_title: str = "题目图片",
    ) -> None:
        super().__init__()
        self.path = path
        self._source = QPixmap(str(path))
        self._allow_preview = allow_preview
        self._preserve_native_size = preserve_native_size
        self._preview_title = preview_title
        self.preview_dialog: ImagePreviewDialog | None = None
        self.setObjectName("ImageOptionDisplay")
        self.setProperty("presentation", "practice" if preserve_native_size else "default")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(160)
        if self._source.isNull():
            self.setText(f"图片无法加载：{path.name}")
        else:
            if allow_preview:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self._sync_pixmap()

    @property
    def has_image(self) -> bool:
        return not self._source.isNull()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_pixmap()

    def _sync_pixmap(self) -> None:
        if self._source.isNull():
            return
        available_width = max(80, self.contentsRect().width() - 20)
        if self._preserve_native_size and self._source.width() <= available_width:
            scaled = self._source
        else:
            target_width = (
                min(self._source.width(), available_width)
                if self._preserve_native_size
                else available_width
            )
            scaled = self._source.scaledToWidth(
                target_width,
                Qt.TransformationMode.SmoothTransformation,
            )
            if not self._preserve_native_size and scaled.height() > 380:
                scaled = self._source.scaled(
                    target_width,
                    380,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
        self.setPixmap(scaled)
        height = max(96 if self._preserve_native_size else 160, scaled.height() + 20)
        self.setMinimumHeight(height)
        self.setMaximumHeight(height)

    def show_preview(self) -> None:
        if not self._allow_preview or self._source.isNull():
            return
        self.activated.emit(self.path)
        self.preview_dialog = ImagePreviewDialog(
            self.path,
            self.window(),
            title=self._preview_title,
        )
        self.preview_dialog.open()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._allow_preview:
            self.show_preview()
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if self._allow_preview and event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space}:
            self.show_preview()
            event.accept()
            return
        super().keyPressEvent(event)


class ImageAnswerButton(QFrame):
    selectedChanged = Signal()

    def __init__(self, option: Option, *, multiple: bool, appearance: str = "default") -> None:
        super().__init__()
        self.option = option
        self.multiple = multiple
        self._checked = False
        self._state = "neutral"
        self.setObjectName("ImageAnswerButton")
        self.setProperty("appearance", appearance)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(62)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self.label = QLabel(option.label)
        self.label.setObjectName("ImageAnswerText")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.label.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.addWidget(self.label)
        self._apply_visual_state()

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, checked: bool) -> None:
        if self._checked == checked:
            return
        self._checked = checked
        if self._state not in {"correct", "wrong"}:
            self._state = "selected" if checked else "neutral"
        self._apply_visual_state()
        self.selectedChanged.emit()

    def set_result_state(self, state: str) -> None:
        self._state = state
        self._apply_visual_state()

    def reset_result_state(self) -> None:
        self._state = "selected" if self._checked else "neutral"
        self._apply_visual_state()

    def answer_label(self) -> str:
        return self.option.label

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.setChecked(not self._checked if self.multiple else True)
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space}:
            self.setChecked(not self._checked if self.multiple else True)
            event.accept()
            return
        super().keyPressEvent(event)

    def _apply_visual_state(self) -> None:
        self.setProperty("state", self._state)
        self.label.setProperty("state", self._state)
        refresh_style(self)
        refresh_style(self.label)


class ImageAnswerGrid(QWidget):
    def __init__(self, buttons: Sequence[ImageAnswerButton]) -> None:
        super().__init__()
        self.buttons = list(buttons)
        self.column_count = 0
        self.setObjectName("ImageAnswerButtonGrid")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 12, 0, 0)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(12)
        self._reflow(force=True, columns=max(1, min(4, len(self.buttons))))

    def _desired_columns(self) -> int:
        count = len(self.buttons)
        if count <= 2:
            return max(1, count)
        max_columns = min(4, count)
        width = self.width()
        if width > 0 and width / max_columns < 128:
            return 2
        return max_columns

    def _reflow(self, *, force: bool = False, columns: int | None = None) -> None:
        columns = columns or self._desired_columns()
        if not force and columns == self.column_count:
            return
        while self.grid.count():
            self.grid.takeAt(0)
        for index, button in enumerate(self.buttons):
            self.grid.addWidget(button, index // columns, index % columns)
        for column in range(max(columns, self.column_count)):
            self.grid.setColumnStretch(column, 1 if column < columns else 0)
        self.column_count = columns

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._reflow()


def render_image_choice_options(
    layout: QVBoxLayout,
    database: QuizDatabase,
    question: Question,
    selected_answer: str,
    on_changed,
    *,
    practice_mode: bool = False,
) -> list[ImageAnswerButton]:
    image_count = len(question.option_images)
    for image_index, image in enumerate(question.option_images, start=1):
        image_label = ImageOptionLabel(
            database.resolve_media_path(image.image_path),
            allow_preview=practice_mode,
            preserve_native_size=practice_mode,
            preview_title=(
                f"题目图片 {image_index}"
                if image_count > 1
                else "题目图片"
            ),
        )
        if practice_mode:
            stage = QWidget()
            stage.setObjectName("ImageOptionStage")
            stage.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            stage.setAutoFillBackground(True)
            stage_layout = QVBoxLayout(stage)
            stage_layout.setContentsMargins(0, 0, 0, 0)
            stage_layout.setSpacing(8)
            stage_layout.addWidget(image_label)
            preview = QPushButton("查看原图")
            preview.setObjectName("ImagePreviewButton")
            preview.setIcon(tabler_icon("zoom-in"))
            preview.clicked.connect(image_label.show_preview)
            preview.setEnabled(image_label.has_image)
            stage_layout.addWidget(preview, 0, Qt.AlignmentFlag.AlignHCenter)
            layout.addWidget(stage)
        else:
            layout.addWidget(image_label)

    widgets: list[ImageAnswerButton] = []
    for option in display_options(question):
        button = ImageAnswerButton(
            option,
            multiple=question.question_type == "multiple",
            appearance="practice" if practice_mode else "default",
        )
        button.setChecked(option.label in selected_answer)
        button.selectedChanged.connect(lambda button=button: on_changed(button))
        widgets.append(button)
    if practice_mode:
        layout.addWidget(ImageAnswerGrid(widgets))
    else:
        row_widget = QWidget()
        row_widget.setObjectName("ImageAnswerButtonRow")
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(0, 12, 0, 0)
        row.setSpacing(18)
        for button in widgets:
            row.addWidget(button, 1)
        layout.addWidget(row_widget)
    return widgets


def page_layout(
    title: str,
    subtitle: str,
    window=None,
    *,
    show_title: bool = True,
) -> QVBoxLayout:
    layout = QVBoxLayout()
    layout.setContentsMargins(28, 24 if show_title else 16, 28, 24)
    layout.setSpacing(14)
    if show_title:
        title_label = QLabel(title)
        title_label.setObjectName("PageTitle")
        layout.addWidget(title_label)
    if show_title and subtitle.strip():
        subtitle_label = QLabel(subtitle)
        subtitle_label.setObjectName("Subtitle")
        subtitle_label.setWordWrap(True)
        layout.addWidget(subtitle_label)
    return layout


def make_panel(object_name: str = "Panel") -> QFrame:
    panel = QFrame()
    panel.setObjectName(object_name)
    panel.setFrameShape(QFrame.Shape.StyledPanel)
    return panel


def refresh_style(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def clear_layout(layout: QVBoxLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        child_layout = item.layout()
        if widget is not None:
            widget.hide()
            widget.deleteLater()
        elif child_layout is not None:
            clear_layout(child_layout)


def clear_grid_layout(layout: QGridLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        child_layout = item.layout()
        if widget is not None:
            widget.hide()
            widget.deleteLater()
        elif child_layout is not None:
            clear_layout(child_layout)


def load_categories(combo: QComboBox, database: QuizDatabase, *, include_all: bool) -> None:
    combo.blockSignals(True)
    combo.clear()
    if include_all:
        combo.addItem("全部题目", None)
    for category in database.list_categories():
        combo.addItem(category.path, category.id)
    combo.blockSignals(False)


def set_combo_value(combo: QComboBox, value: int | None) -> None:
    for index in range(combo.count()):
        if combo.itemData(index) == value:
            combo.setCurrentIndex(index)
            return
