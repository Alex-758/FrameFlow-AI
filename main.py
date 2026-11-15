"""FrameFlow AI 入口：日志 → 异常钩子 → QApplication → 装配 → 主窗口。"""
from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    # 1) 日志先行：任何后续错误都要有迹可循
    from utils.logger import setup_logging

    setup_logging()

    # 2) Qt 应用
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    app.setApplicationName("FrameFlow AI")
    app.setApplicationDisplayName("FrameFlow AI")
    app.setOrganizationName("FrameFlowAI")
    app.setFont(QFont("Microsoft YaHei UI", 9))

    # 应用图标（assets/icon.png；打包后随包分发）
    from PySide6.QtGui import QIcon

    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        icon_path = base / "assets" / "icon.png"
    else:
        icon_path = Path(__file__).resolve().parent / "assets" / "icon.png"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    # 3) 装配：设置（会按持久化的日志等级重配日志）与主题
    from gui.app_context import AppContext
    from gui.dialogs.error_dialog import show_exception
    from gui.main_window import MainWindow
    from utils.error_handler import install_global_handlers

    ctx = AppContext()
    setup_logging(level=ctx.settings.get_str("log.level", "INFO"), force=True)
    ctx.apply_theme(ctx.theme)
    install_global_handlers(
        lambda exc, message: show_exception(exc, message)
    )

    # 4) 主窗口
    window = MainWindow(ctx)
    window.show()

    # 打包冒烟模式：--smoke 自动退出（阶段 6 EXE 启动验证用）
    if "--smoke" in sys.argv:
        from PySide6.QtCore import QTimer

        QTimer.singleShot(2500, app.quit)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
