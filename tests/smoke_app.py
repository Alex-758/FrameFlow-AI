"""冒烟测试：离屏创建完整 GUI，验证页面/导航/主题/模型扫描/任务记录不崩溃。

运行：python -m unittest tests.smoke_app -v
（使用 FRAMEFLOW_CONFIG_DIR / FRAMEFLOW_DATA_DIR 指向临时目录，不污染真实用户数据）
"""
from __future__ import annotations

import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_tmp_config = tempfile.mkdtemp(prefix="ff_config_")
_tmp_data = tempfile.mkdtemp(prefix="ff_data_")
os.environ["FRAMEFLOW_CONFIG_DIR"] = _tmp_config
os.environ["FRAMEFLOW_DATA_DIR"] = _tmp_data

from PySide6.QtWidgets import QApplication  # noqa: E402

from core.context import APP_VERSION  # noqa: E402
from core.task_queue import TaskHistoryStore, TaskRecord  # noqa: E402
from gui.app_context import AppContext  # noqa: E402
from gui.main_window import MainWindow  # noqa: E402
from models.model_manager import ModelManager  # noqa: E402


class SmokeAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls.ctx = AppContext()
        cls.ctx.apply_theme("light")
        cls.window = MainWindow(cls.ctx)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.window.close()

    def test_pages_and_navigation(self) -> None:
        self.assertEqual(self.window.stack.count(), 4)
        self.assertEqual(self.window.stack.currentIndex(), 0)
        for index in range(4):
            self.window._switch_page(index)
            self.assertEqual(self.window.stack.currentIndex(), index)
        self.assertEqual(len(self.window.nav_buttons), 4)

    def test_theme_switch(self) -> None:
        for theme in ("dark", "light"):
            applied = self.ctx.apply_theme(theme)
            self.assertEqual(applied, theme)
            self.assertEqual(self.ctx.settings.get("appearance.theme"), theme)

    def test_model_scan_returns_registry_entries(self) -> None:
        manager = ModelManager()
        statuses = manager.scan(self.ctx.models_dir)
        self.assertEqual(len(statuses), len(manager.models))
        self.assertGreaterEqual(len(statuses), 6)  # 8 个注册模型
        ids = {status.id for status in statuses}
        self.assertIn("realesrgan-x4plus", ids)
        self.assertIn("rife-v4.26", ids)
        for status in statuses:
            self.assertFalse(status.engine_available)  # 阶段 5 前全部如实标注未实现

    def test_task_history_roundtrip(self) -> None:
        store = TaskHistoryStore()
        store.add(TaskRecord(task_id="smoke-1", name="冒烟任务"))
        records = store.list_all()
        self.assertTrue(any(record.task_id == "smoke-1" for record in records))

    def test_settings_writable_via_pages(self) -> None:
        self.ctx.settings.set("output.filename", "smoke_out")
        self.assertEqual(self.ctx.settings.get("output.filename"), "smoke_out")
        self.assertTrue(APP_VERSION)

    def test_env_check_runs(self) -> None:
        env = self.ctx.core.ffmpeg_environment(refresh=True)
        self.assertIn("ffmpeg", env)
        self.assertIn("ffprobe", env)


if __name__ == "__main__":
    unittest.main()
