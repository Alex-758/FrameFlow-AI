"""错误提示对话框：给用户看可读文案 + 指引查看日志，不抛堆栈。"""
from __future__ import annotations

from PySide6.QtWidgets import QApplication, QMessageBox

from utils.logger import get_logger

log = get_logger("frameflow.ui")


def show_exception(exc: BaseException, user_message: str, parent=None) -> None:
    """弹出错误框；无 QApplication（如在纯后台线程崩溃）时只写日志。"""
    log.error("向用户展示错误：%s（%s）", user_message, type(exc).__name__)
    app = QApplication.instance()
    if app is None:
        return
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Critical)
    box.setWindowTitle("发生错误")
    box.setText(user_message)
    box.setInformativeText("详细信息已写入 logs/frameflow.log，可在设置页打开日志文件夹。")
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    box.exec()
