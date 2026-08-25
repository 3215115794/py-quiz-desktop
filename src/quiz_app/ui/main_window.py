from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import QEvent, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QIntValidator, QKeySequence, QPixmap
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
    QLayout,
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
from ..services import QuizService
from ..shortcuts import SHORTCUT_ACTIONS
from ..styles import build_stylesheet
from .common import PageZoomControl, normalize_shortcut_text
from .pages.home import HomePage
from .pages.directory import DirectoryPage
from .pages.practice import PracticePage
from .pages.review import WrongBookPage, StarredPage
from .pages.exam import ExamPage
from .pages.settings import SettingsPage
from .navigation import TopNavigation

MODIFIER_KEYS = {
    Qt.Key.Key_Shift.value,
    Qt.Key.Key_Control.value,
    Qt.Key.Key_Alt.value,
    Qt.Key.Key_Meta.value,
}
SHORTCUT_MODIFIER_MASK = (
    Qt.KeyboardModifier.ShiftModifier.value
    | Qt.KeyboardModifier.ControlModifier.value
    | Qt.KeyboardModifier.AltModifier.value
    | Qt.KeyboardModifier.MetaModifier.value
)
def shortcut_text_from_key_event(event) -> str:
    key = event.key()
    key_value = key.value if hasattr(key, "value") else int(key)
    if key_value in MODIFIER_KEYS:
        return ""
    modifiers = event.modifiers()
    modifier_value = modifiers.value if hasattr(modifiers, "value") else int(modifiers)
    sequence = QKeySequence((modifier_value & SHORTCUT_MODIFIER_MASK) | key_value)
    return sequence.toString(QKeySequence.SequenceFormat.PortableText)


class MainWindow(QMainWindow):
    def __init__(self, database: QuizDatabase) -> None:
        super().__init__()
        self.database = database
        self.service = QuizService(database)
        self.setWindowTitle("Python 桌面刷题软件")

        self.stack = QStackedWidget()
        self.stack.setObjectName("PageStack")
        self.stack.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        page_defs: list[tuple[str, str, QWidget]] = [
            ("home", "首页", HomePage(self)),
            ("directory", "题库目录", DirectoryPage(self)),
            ("practice", "刷题练习", PracticePage(self)),
            ("wrong", "错题本", WrongBookPage(self)),
            ("starred", "重点题", StarredPage(self)),
            ("exam", "考试模式", ExamPage(self)),
            ("settings", "设置", SettingsPage(self)),
        ]
        self.page_keys: list[str] = []
        self.pages: dict[str, QWidget] = {}
        for key, label, page in page_defs:
            self.page_keys.append(key)
            self.pages[key] = page
            self.stack.addWidget(page)
        self._dirty_pages: set[str] = set(self.page_keys)

        self.stack.setCurrentIndex(0)
        self.header = TopNavigation(self)
        self.header.set_active("home")
        shell = QWidget()
        shell.setObjectName("AppShell")
        shell.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        shell_layout = QVBoxLayout(shell)
        shell_layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        shell_layout.addWidget(self.header)
        shell_layout.addWidget(self.stack, 1)
        self.setCentralWidget(shell)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.layout().setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.shortcut_actions_by_sequence: dict[str, str] = {}
        self.reload_shortcuts()
        self._event_filter_app = QApplication.instance()
        if self._event_filter_app is not None:
            self._event_filter_app.installEventFilter(self)
        self.refresh_all()

    def refresh_all(self) -> None:
        for key in self.page_keys:
            self._refresh_page(key)

    def invalidate_pages(self, *keys: str, refresh_current: bool = True) -> None:
        valid_keys = {key for key in keys if key in self.pages}
        self._dirty_pages.update(valid_keys)
        current_index = self.stack.currentIndex()
        current_key = self.page_keys[current_index] if current_index >= 0 else None
        if refresh_current and current_key in valid_keys:
            self._refresh_page(current_key)

    def invalidate_data_pages(self, *, refresh_current: bool = True) -> None:
        keys = ["home", "directory", "practice", "wrong", "starred", "exam"]
        if not refresh_current and self.stack.currentIndex() >= 0:
            current_key = self.page_keys[self.stack.currentIndex()]
            keys = [key for key in keys if key != current_key]
        self.invalidate_pages(*keys, refresh_current=refresh_current)

    def _refresh_page(self, key: str) -> None:
        page = self.pages[key]
        if hasattr(page, "refresh"):
            page.refresh()
        self._dirty_pages.discard(key)

    def navigate(self, key: str) -> None:
        if key in self.page_keys:
            target_index = self.page_keys.index(key)
            if self.stack.currentIndex() == target_index:
                self.header.set_active(key)
                if key in self._dirty_pages:
                    self._refresh_page(key)
                return
            self.stack.setCurrentIndex(target_index)
            self.header.set_active(key)
            page = self.pages[key]
            self._refresh_page(key)
            if hasattr(page, "on_enter"):
                page.on_enter()

    def show_practice(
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
        select_round_only: bool = False,
    ) -> None:
        page = self.pages["practice"]
        assert isinstance(page, PracticePage)
        if select_round_only:
            page.prepare_round_selection(category_id)
        else:
            page.start_session(
                category_id=category_id,
                question_ids=question_ids,
                only_wrong=only_wrong,
                only_starred=only_starred,
                title=title,
                source=source,
                source_wrong_round_id=source_wrong_round_id,
                source_round_id=source_round_id,
                practice_round_id=practice_round_id,
                restore_existing=restore_existing,
            )
        self.navigate("practice")

    def show_exam(self, category_id: int | None = None) -> None:
        page = self.pages["exam"]
        assert isinstance(page, ExamPage)
        page.select_category(category_id)
        self.navigate("exam")

    def apply_settings_style(self) -> None:
        font_size = int(self.database.get_setting("font_size", "14"))
        question_font_size = int(self.database.get_setting("question_font_size", "18"))
        ui_scale = int(self.database.get_setting("ui_scale", "100"))
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(font_size, question_font_size, ui_scale))
        self.update_zoom_controls()

    def set_ui_scale(self, scale: int) -> None:
        scale = max(80, min(120, int(scale)))
        self.database.set_setting("ui_scale", str(scale))
        self.apply_settings_style()

    def update_zoom_controls(self) -> None:
        for control in self.findChildren(PageZoomControl):
            control.refresh()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.header.set_compact(self.width() < 980)

    def reload_shortcuts(self) -> None:
        shortcuts: dict[str, str] = {}
        for action in SHORTCUT_ACTIONS:
            raw = self.database.get_setting(action.setting_key, action.default)
            sequence = normalize_shortcut_text(raw)
            if sequence and sequence not in shortcuts:
                shortcuts[sequence] = action.action_id
        self.shortcut_actions_by_sequence = shortcuts

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.KeyPress and self._handle_shortcut_event(watched, event):
            return True
        return super().eventFilter(watched, event)

    def closeEvent(self, event) -> None:
        for page in self.pages.values():
            if hasattr(page, "save_before_close"):
                page.save_before_close()
        if self._event_filter_app is not None:
            self._event_filter_app.removeEventFilter(self)
            self._event_filter_app = None
        super().closeEvent(event)

    def _handle_shortcut_event(self, watched, event) -> bool:
        if QApplication.activeModalWidget() is not None:
            return False
        if not isinstance(watched, QWidget) or watched.window() is not self:
            return False
        if self._shortcut_focus_accepts_text():
            return False
        sequence = shortcut_text_from_key_event(event)
        action_id = self.shortcut_actions_by_sequence.get(sequence)
        if not action_id:
            return False
        page = self.stack.currentWidget()
        if hasattr(page, "handle_shortcut"):
            return bool(page.handle_shortcut(action_id))
        return False

    def _shortcut_focus_accepts_text(self) -> bool:
        focus = QApplication.focusWidget()
        while focus is not None:
            if isinstance(focus, (QLineEdit, QTextEdit, QComboBox, QKeySequenceEdit)):
                return True
            focus = focus.parentWidget()
        return False
