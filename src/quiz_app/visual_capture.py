from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


# 必须在导入 Qt 前指定平台；该模块只服务自动化视觉验收。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QLabel, QWidget


@dataclass(frozen=True)
class ScreenshotResult:
    path: Path
    width: int
    height: int
    sha256: str
    layout_issues: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.layout_issues


class OffscreenScreenshotAPI:
    """无需桌面会话的 Qt 截图接口。

    传入已经创建的 QApplication 和窗口即可截取任意页面或对话框。若 Qt
    实际连接了非 offscreen 平台，构造函数会直接失败，避免占用用户桌面。
    """

    def __init__(
        self,
        app: QApplication,
        output_dir: str | Path,
    ) -> None:
        platform_name = app.platformName().lower()
        if platform_name != "offscreen":
            raise RuntimeError(
                f"视觉验收只允许使用 offscreen 平台，当前平台为：{platform_name}"
            )
        self.app = app
        self.output_dir = Path(output_dir).resolve()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._load_offscreen_fonts()

    def _load_offscreen_fonts(self) -> None:
        """offscreen 插件在 Windows 上不会自动枚举字体，显式注册系统字体。"""
        candidates: list[Path] = []
        custom_paths = os.environ.get("PYQUIZ_QA_FONT_PATHS", "").strip()
        if custom_paths:
            candidates.extend(Path(item) for item in custom_paths.split(os.pathsep) if item)
        windows_root = Path(os.environ.get("WINDIR", "C:/Windows"))
        candidates.extend(
            [
                windows_root / "Fonts" / "msyh.ttc",
                windows_root / "Fonts" / "msyhbd.ttc",
                windows_root / "Fonts" / "simsun.ttc",
            ]
        )
        for path in candidates:
            if path.exists():
                QFontDatabase.addApplicationFont(str(path))
        families = set(QFontDatabase.families())
        for family in ("Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC", "SimSun"):
            if family in families:
                self.app.setFont(QFont(family))
                break

    def capture_window(
        self,
        window: QWidget,
        name: str,
        size: tuple[int, int],
    ) -> ScreenshotResult:
        return self._capture(window, name, size, ensure_visible=False)

    def capture_widget(
        self,
        widget: QWidget,
        name: str,
        size: tuple[int, int],
    ) -> ScreenshotResult:
        return self._capture(widget, name, size, ensure_visible=True)

    def _capture(
        self,
        widget: QWidget,
        name: str,
        size: tuple[int, int],
        *,
        ensure_visible: bool,
    ) -> ScreenshotResult:
        width, height = (max(1, int(size[0])), max(1, int(size[1])))
        widget.resize(width, height)
        if ensure_visible or not widget.isVisible():
            widget.show()
        self.app.processEvents()
        # 离屏缓冲区在响应式重排后可能保留旧像素；截图前强制完整重绘，
        # 确保证据反映当前控件树，而不是上一个窗口尺寸的残影。
        widget.repaint()
        self.app.processEvents()
        pixmap = widget.grab()
        if pixmap.isNull():
            raise RuntimeError(f"无法离屏渲染控件：{name}")
        target = self.output_dir / f"{name}-{width}x{height}.png"
        if not pixmap.save(str(target)):
            raise RuntimeError(f"无法保存截图：{target}")
        data = target.read_bytes()
        return ScreenshotResult(
            path=target,
            width=pixmap.width(),
            height=pixmap.height(),
            sha256=hashlib.sha256(data).hexdigest(),
            layout_issues=tuple(self.inspect_layout(widget)),
        )

    def inspect_layout(self, root: QWidget) -> Iterable[str]:
        """检查常见的横向溢出和单行文字裁切。"""
        issues: list[str] = []
        for area in root.findChildren(QAbstractScrollArea):
            if not area.isVisible():
                continue
            bar = area.horizontalScrollBar()
            if bar is not None and bar.isVisible() and bar.maximum() > bar.minimum():
                name = area.objectName() or area.__class__.__name__
                issues.append(f"{name} 出现横向滚动溢出")
        for label in root.findChildren(QLabel):
            if not label.isVisible() or label.wordWrap() or not label.text().strip():
                continue
            text_width = label.fontMetrics().horizontalAdvance(label.text())
            available_width = max(0, label.contentsRect().width())
            if available_width > 0 and text_width > available_width + 2:
                name = label.objectName() or label.text()[:18]
                issues.append(f"{name} 可能存在单行文字裁切")
        return issues
