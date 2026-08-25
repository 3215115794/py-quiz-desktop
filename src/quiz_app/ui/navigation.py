from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QWidget,
)

from .common import PageZoomControl, refresh_style
from .icons import tabler_icon


NAV_ITEMS = (
    ("directory", "题库列表", "books"),
    ("practice", "刷题练习", "pencil"),
    ("exam", "考试模式", "clipboard-check"),
    ("wrong", "错题本", "file-x"),
    ("starred", "重点题", "star"),
    ("settings", "设置", "settings"),
)
COMPACT_ITEMS = {"wrong", "starred", "settings"}


class TopNavigation(QFrame):
    def __init__(self, window) -> None:
        super().__init__()
        self.window = window
        self.setObjectName("TopNavigation")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self.brand_button = QPushButton("刷题工作台")
        self.brand_button.setObjectName("BrandButton")
        app_icon = Path(__file__).resolve().parents[1] / "assets" / "app-icon.png"
        if app_icon.exists():
            self.brand_button.setIcon(QIcon(str(app_icon)))
            self.brand_button.setIconSize(QSize(26, 26))
        self.brand_button.clicked.connect(lambda: self.window.navigate("home"))

        self.nav_buttons: dict[str, QPushButton] = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(22, 10, 18, 10)
        layout.setSpacing(4)
        layout.addWidget(self.brand_button)
        layout.addSpacing(12)

        for key, label, icon_name in NAV_ITEMS:
            button = QPushButton(label)
            button.setObjectName("NavigationButton")
            button.setCheckable(True)
            button.setIcon(tabler_icon(icon_name))
            button.clicked.connect(lambda _checked=False, page_key=key: self.window.navigate(page_key))
            self.nav_buttons[key] = button
            layout.addWidget(button)

        self.more_button = QToolButton()
        self.more_button.setObjectName("NavigationMoreButton")
        self.more_button.setText("更多")
        self.more_button.setIcon(tabler_icon("dots"))
        self.more_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_button.setVisible(False)
        self.more_actions: dict[str, QAction] = {}
        menu = self.more_button.menu()
        if menu is None:
            from PySide6.QtWidgets import QMenu

            menu = QMenu(self.more_button)
            self.more_button.setMenu(menu)
        for key, label, icon_name in NAV_ITEMS:
            if key not in COMPACT_ITEMS:
                continue
            action = QAction(tabler_icon(icon_name), label, self)
            action.triggered.connect(lambda _checked=False, page_key=key: self.window.navigate(page_key))
            menu.addAction(action)
            self.more_actions[key] = action
        layout.addWidget(self.more_button)
        layout.addStretch(1)
        self.zoom_control = PageZoomControl(window)
        self.zoom_control.setObjectName("HeaderZoomControl")
        layout.addWidget(self.zoom_control)

    def set_active(self, key: str) -> None:
        for page_key, button in self.nav_buttons.items():
            button.setChecked(page_key == key)
        self.brand_button.setProperty("active", key == "home")
        self.more_button.setProperty("active", key in COMPACT_ITEMS)
        refresh_style(self.brand_button)
        refresh_style(self.more_button)

    def set_compact(self, compact: bool) -> None:
        for key in COMPACT_ITEMS:
            self.nav_buttons[key].setVisible(not compact)
        self.more_button.setVisible(compact)
        self.zoom_control.label.setVisible(not compact)
        self.setProperty("compact", compact)
        refresh_style(self)
