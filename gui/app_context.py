"""GUI 侧依赖注入容器。

页面向这里取服务与配置，不直接 import core 内部实现。
负责主题的即时应用与持久化；任务管理器 / 引擎注册表 / 监控服务按需装配。
"""
from __future__ import annotations

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication

from config.settings import SettingsService
from core.context import CoreContext
from gui.styles.theme import load_qss, normalize_theme


class AppContext(QObject):
    def __init__(self, settings: SettingsService | None = None) -> None:
        super().__init__()
        self.core = CoreContext(settings=settings)
        self.theme = normalize_theme(self.core.settings.get_str("appearance.theme"))
        self._engine_registry = None
        self._task_manager = None
        self._monitor_service = None

    @property
    def settings(self) -> SettingsService:
        return self.core.settings

    # ---- 常用路径（页面直取的便捷透传，实际解析在 core）----
    @property
    def models_dir(self):
        return self.core.models_dir

    @property
    def output_dir(self):
        return self.core.output_dir

    # ---- 服务 ----
    @property
    def engine_registry(self):
        """引擎注册表（阶段 3：直通引擎；阶段 5 起 AI 引擎在此注册）。"""
        if self._engine_registry is None:
            from engines.registry import build_default_registry

            self._engine_registry = build_default_registry()
        return self._engine_registry

    @property
    def task_manager(self):
        """任务管理器（QObject，懒创建以避免在无 GUI 的单元测试中强依赖 Qt 事件循环）。"""
        if self._task_manager is None:
            from core.task_manager import TaskManager

            self._task_manager = TaskManager(self)
        return self._task_manager

    @property
    def monitor_service(self):
        """监控服务（阶段 4：GPU/CPU/内存真实采样，MainWindow 控制启停）。"""
        if self._monitor_service is None:
            from monitoring.monitor_service import MonitorService

            self._monitor_service = MonitorService()
        return self._monitor_service

    # ---- 主题 ----
    def apply_theme(self, theme: str) -> str:
        """应用主题（QSS 挂到 QApplication）并持久化；返回归一化后的主题名。"""
        self.theme = normalize_theme(theme)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(load_qss(self.theme))
        self.settings.set("appearance.theme", self.theme)
        return self.theme
