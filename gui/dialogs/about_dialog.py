"""关于对话框：版本与依赖信息（全部为运行时真实值）。"""
from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QVBoxLayout,
)

from core.context import APP_NAME, APP_VERSION


def show_about(parent=None) -> None:
    dialog = QDialog(parent)
    dialog.setWindowTitle(f"关于 {APP_NAME}")
    dialog.setModal(True)
    dialog.setMinimumWidth(420)

    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 24, 24, 16)
    layout.setSpacing(10)

    title = QLabel(APP_NAME)
    title.setObjectName("logoTitle")
    version = QLabel(f"版本 {APP_VERSION}（阶段 1：软件骨架）")
    version.setObjectName("muted")
    info = QLabel(
        "面向普通用户的 Windows AI 视频画质增强软件。\n\n"
        "当前阶段功能：界面框架、设置持久化、模型注册表扫描、FFmpeg 环境自检。\n"
        "视频导入/预览（阶段 2）、处理流水线（阶段 3）、资源监控（阶段 4）、"
        "AI 模型接入（阶段 5）尚未实现，界面已如实标注。\n\n"
        f"运行环境：Python {sys.version.split()[0]}"
    )
    info.setWordWrap(True)
    license_note = QLabel(
        "内置模型许可证：BSD-3-Clause / MIT / Apache-2.0（详见各模型 README）；"
        "FFmpeg 为独立项目，遵循其自身许可证。"
    )
    license_note.setWordWrap(True)
    license_note.setObjectName("muted")

    layout.addWidget(title)
    layout.addWidget(version)
    layout.addWidget(info)
    layout.addWidget(license_note)

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    buttons.clicked.connect(dialog.accept)
    layout.addWidget(buttons)

    dialog.exec()
