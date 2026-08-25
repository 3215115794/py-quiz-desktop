from __future__ import annotations

import sys
from os import environ
from pathlib import Path

from .database import QuizDatabase


def main() -> int:
    from PySide6.QtGui import QIcon
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from .styles import build_stylesheet
    from .ui import MainWindow

    database = QuizDatabase()
    database.initialize()

    app = QApplication(sys.argv)
    font_size = database.get_setting_int("font_size", 14)
    question_font_size = database.get_setting_int("question_font_size", 18)
    ui_scale = database.get_setting_int("ui_scale", 100)
    app.setStyleSheet(build_stylesheet(font_size, question_font_size, ui_scale))
    icon_path = Path(__file__).resolve().parent / "assets" / "app.ico"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow(database)
    if icon_path.exists():
        window.setWindowIcon(QIcon(str(icon_path)))
    available = app.primaryScreen().availableGeometry() if app.primaryScreen() else None
    if available is not None:
        window.resize(
            max(760, min(1180, available.width() - 80)),
            max(560, min(760, available.height() - 80)),
        )
    else:
        window.resize(1180, 720)
    window.show()
    smoke_exit_ms = environ.get("PYQUIZ_SMOKE_EXIT_MS", "").strip()
    if smoke_exit_ms:
        try:
            QTimer.singleShot(max(0, int(smoke_exit_ms)), app.quit)
        except ValueError:
            pass
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
