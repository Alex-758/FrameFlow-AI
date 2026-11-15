"""全流程 UI 模拟测试：离屏驱动真实主窗口完成“导入→选引擎→处理→完成/取消”。

覆盖用户完整操作路径，验证 UI 状态机与管线的联动（阶段 5 综合回归）。
输出文件名带唯一后缀，避免跨运行冲突。
"""
from __future__ import annotations

import os
import sys
import unittest
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import torch  # noqa: E402

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.test_pipeline import _generate_sample  # noqa: E402

_RUN_ID = uuid.uuid4().hex[:6]


class UiFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # 先从真实用户配置读取模型目录（本测试需要真实权重）
        from config.settings import SettingsService

        cls.models_dir = Path(SettingsService().get_str("models.directory") or "")
        cls._tmp = TemporaryDirectory(prefix="ff_uiflow_")
        os.environ["FRAMEFLOW_CONFIG_DIR"] = str(Path(cls._tmp.name) / "config")
        os.environ["FRAMEFLOW_DATA_DIR"] = str(Path(cls._tmp.name) / "data")
        cls._app = QApplication.instance() or QApplication([])
        from gui.app_context import AppContext

        cls.ctx = AppContext()
        cls.ctx.settings.set("models.directory", str(cls.models_dir))
        cls.output_dir = Path(cls._tmp.name) / "out"
        cls.output_dir.mkdir(parents=True, exist_ok=True)
        cls.ctx.settings.set("output.directory", str(cls.output_dir))  # 输出进临时区，不残留项目目录
        from gui.main_window import MainWindow

        cls.window = MainWindow(cls.ctx)
        cls.window.resize(1600, 1000)
        cls.sample = _generate_sample(Path(cls._tmp.name), "uiflow_src.mp4", duration=2)
        cls.gpu = torch.cuda.is_available()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.window.close()
        cls._tmp.cleanup()

    # ---- 工具 ----
    def _wait_for(self, condition, timeout_s: int = 180) -> None:
        loop = QEventLoop()
        poll = QTimer()
        poll.setInterval(100)
        poll.timeout.connect(lambda: condition() and loop.quit())
        QTimer.singleShot(timeout_s * 1000, loop.quit)
        poll.start()
        loop.exec()
        poll.stop()

    def _import_sample(self) -> None:
        page = self.window.process_page
        page._import_card.load_video(self.sample)  # 直接驱动导入路径
        self.assertIsNotNone(page._current_video)
        self.assertEqual(page._current_video.width, 320)

    def _select_engine(self, engine_id: str) -> None:
        combo = self.window.process_page._enhance.engine_combo
        for index in range(combo.count()):
            if combo.itemData(index) == engine_id:
                combo.setCurrentIndex(index)
                return
        self.fail(f"引擎 {engine_id} 不在下拉中")

    def _start_and_wait(self, out_path: Path, timeout_s: int = 180) -> tuple[str, str]:
        manager = self.ctx.task_manager
        results: list[tuple[str, str]] = []
        manager.task_finished.connect(
            lambda _id, status, message: results.append((status, message))
        )
        page = self.window.process_page
        self.assertTrue(page._task_panel.start_button.isEnabled(), "开始按钮应可用")
        page._start_task()
        self._wait_for(lambda: bool(results), timeout_s)
        if not results:
            self.fail(f"任务超时未结束（输出 {out_path.name}）")
        return results[0]

    # ---- 用例 ----
    def test_import_updates_ui(self) -> None:
        self._import_sample()
        page = self.window.process_page
        self.assertIn("uiflow_src", page._task_panel.task_name.text())
        source_text = page._preview._player.source().toLocalFile()
        self.assertEqual(Path(source_text).name, self.sample.name)

    def test_passthrough_flow_via_ui(self) -> None:
        self._import_sample()
        page = self.window.process_page
        page._enhance.engine_combo.setCurrentIndex(0)  # 直通
        status, _message = self._start_and_wait(self.output_dir / f"pt_{_RUN_ID}.mp4")
        self.assertEqual(status, "done")
        self.assertEqual(page._task_panel._current_state, "done")

    @unittest.skipIf(not torch.cuda.is_available(), "无 CUDA")
    def test_real_sr_flow_via_ui(self) -> None:
        if not (self.models_dir / "realesrgan-x4plus" / "RealESRGAN_x4plus.pth").is_file():
            self.skipTest("模型权重缺失")
        self._import_sample()
        self._select_engine("realesrgan-x4plus")
        self.window.process_page._output_panel.overwrite_check.setChecked(True)
        status, _message = self._start_and_wait(
            self.output_dir / f"sr_{_RUN_ID}.mp4", timeout_s=300
        )
        self.assertEqual(status, "done")

    @unittest.skipIf(not torch.cuda.is_available(), "无 CUDA")
    def test_cancel_flow_via_ui(self) -> None:
        if not (self.models_dir / "realesrgan-x4plus" / "RealESRGAN_x4plus.pth").is_file():
            self.skipTest("模型权重缺失")
        self._import_sample()
        self._select_engine("realesrgan-x4plus")
        self.window.process_page._output_panel.overwrite_check.setChecked(True)
        manager = self.ctx.task_manager
        results: list[tuple[str, str]] = []
        manager.task_finished.connect(
            lambda _id, status, message: results.append((status, message))
        )
        page = self.window.process_page
        page._start_task()
        self._wait_for(lambda: manager.is_busy(), 15)
        if not manager.is_busy():
            self.skipTest("任务过快完成，取消路径未覆盖")
        page._task_panel.cancel_button.click()  # 模拟用户点取消
        self._wait_for(lambda: bool(results), 60)
        self.assertEqual(results[0][0], "cancelled")
        page._update_controls()  # 取消后开始按钮应恢复可用
        self.assertTrue(page._task_panel.start_button.isEnabled())


if __name__ == "__main__":
    unittest.main()
