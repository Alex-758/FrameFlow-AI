"""UI 截图自检工具：离屏渲染各页面 → docs/ui/*.png，供多轮视觉审查。

用法：
    .venv/Scripts/python tools/ui_screenshot.py            # 浅色主题全部页面
    .venv/Scripts/python tools/ui_screenshot.py --dark     # 深色主题
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

OUT_DIR = ROOT / "docs" / "ui"


def main() -> int:
    dark = "--dark" in sys.argv
    theme = "dark" if dark else "light"
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    app = QApplication.instance() or QApplication([])  # noqa: F841 实例须存活
    from gui.app_context import AppContext
    from gui.main_window import MainWindow

    ctx = AppContext()
    ctx.apply_theme(theme)
    window = MainWindow(ctx)
    window.resize(1600, 1000)
    window.show()

    # 让监控/布局完成首轮计算
    loop = QEventLoop()
    QTimer.singleShot(600, loop.quit)
    loop.exec()

    shots: dict[str, int] = {
        "process": 0, "models": 1, "tasks": 2, "settings": 3,
    }
    for name, index in shots.items():
        window._switch_page(index)
        loop2 = QEventLoop()
        QTimer.singleShot(200, loop2.quit)
        loop2.exec()
        target = OUT_DIR / f"{theme}_{name}.png"
        window.grab().save(str(target))
        print(f"[shot] {target}")

    # 深浅主题各一张处理页滚动到底部的设置态
    if not dark:
        window._switch_page(3)
        loop3 = QEventLoop()
        QTimer.singleShot(200, loop3.quit)
        loop3.exec()
    window.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
