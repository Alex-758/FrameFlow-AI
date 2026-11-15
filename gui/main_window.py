"""主窗口：顶部导航（Logo/页面切换/版本）+ 页面栈 + 状态栏。"""
from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.context import APP_NAME, APP_VERSION
from gui.app_context import AppContext
from gui.components.resource_statusbar import ResourceStatusBar
from gui.dialogs.about_dialog import show_about
from gui.pages.models_page import ModelsPage
from gui.pages.process_page import ProcessPage
from gui.pages.settings_page import SettingsPage
from gui.pages.tasks_page import TasksPage


class MainWindow(QMainWindow):
    def __init__(self, app_context: AppContext) -> None:
        super().__init__()
        self._ctx = app_context
        self.setWindowTitle(self.tr("FrameFlow AI — AI 视频画质增强"))
        self.setMinimumSize(1180, 760)
        self.resize(1440, 900)

        central = QWidget()
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        root_layout.addWidget(self._build_nav_bar())
        root_layout.addWidget(self._build_pages(), 1)

        self.setCentralWidget(central)
        self._build_status_bar()

    # ---- 构建区 ----
    def _build_nav_bar(self) -> QWidget:
        nav = QWidget()
        nav.setObjectName("navBar")
        nav.setFixedHeight(58)
        layout = QHBoxLayout(nav)
        layout.setContentsMargins(20, 8, 20, 8)
        layout.setSpacing(6)

        logo_box = QWidget()
        logo_layout = QVBoxLayout(logo_box)
        logo_layout.setContentsMargins(0, 0, 24, 0)
        logo_layout.setSpacing(0)
        title = QLabel(APP_NAME)
        title.setObjectName("logoTitle")
        subtitle = QLabel(self.tr("AI 视频画质增强"))
        subtitle.setObjectName("logoSub")
        logo_layout.addWidget(title)
        logo_layout.addWidget(subtitle)
        layout.addWidget(logo_box)

        self._page_titles = [
            self.tr("视频处理"),
            self.tr("模型管理"),
            self.tr("任务记录"),
            self.tr("设置"),
        ]
        self.nav_buttons: list[QPushButton] = []
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        for index, title_text in enumerate(self._page_titles):
            button = QPushButton(title_text)
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self._nav_group.addButton(button, index)
            self.nav_buttons.append(button)
            layout.addWidget(button)

        layout.addStretch(1)

        version_button = QPushButton(f"v{APP_VERSION}")
        version_button.setObjectName("navButton")
        version_button.setToolTip(self.tr("查看版本信息"))
        version_button.setCursor(Qt.CursorShape.PointingHandCursor)
        version_button.clicked.connect(lambda: show_about(self))
        layout.addWidget(version_button)

        self.nav_buttons[0].setChecked(True)
        return nav

    def _build_pages(self) -> QStackedWidget:
        self.stack = QStackedWidget()
        self.process_page = ProcessPage(self._ctx)
        self.models_page = ModelsPage(self._ctx)
        self.tasks_page = TasksPage(self._ctx)
        self.settings_page = SettingsPage(self._ctx)
        for page in (self.process_page, self.models_page, self.tasks_page, self.settings_page):
            self.stack.addWidget(page)
        self._nav_group.idClicked.connect(self._switch_page)
        return self.stack

    def _build_status_bar(self) -> None:
        status_bar = self.statusBar()
        status_bar.showMessage(self.tr("就绪"))
        # 阶段 4：真实 GPU/CPU/内存采样（MainWindow 控制启停）
        self._monitor = self._ctx.monitor_service
        status_bar.addPermanentWidget(ResourceStatusBar(self._monitor))
        python_version = sys.version.split()[0]
        version_label = QLabel(f"v{APP_VERSION} · Python {python_version}")
        status_bar.addPermanentWidget(version_label)

    # ---- 行为 ----
    def _switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        page = self.stack.widget(index)
        if hasattr(page, "refresh"):
            page.refresh()

    # ---- 生命周期 ----
    def showEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        super().showEvent(event)
        self._monitor.start()

    def closeEvent(self, event) -> None:  # noqa: N802
        # 停预览播放器（释放源文件句柄）；阶段 3 起此处将先确认运行中的任务
        try:
            self.process_page._preview.stop_and_release()
        except Exception:
            pass
        self._monitor.stop()
        from utils.logger import get_logger

        get_logger("frameflow").info("主窗口关闭")
        super().closeEvent(event)
        event.accept()
