"""真实 AI 引擎端到端测试：经 TaskManager 全管线跑通超分 / 插帧 / 链式，并记录速度。

需要 CUDA GPU + 模型目录；无 GPU 或模型缺失时跳过（如实跳过）。
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import torch  # noqa: E402

_SKIP = not torch.cuda.is_available()

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.task_manager import TaskSpec, make_task_id  # noqa: E402
from core.video_info import probe_video  # noqa: E402
from gui.app_context import AppContext  # noqa: E402
from tests.test_pipeline import _generate_sample  # noqa: E402


@unittest.skipIf(_SKIP, "无可用 CUDA GPU")
class RealEngineE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # 先读取真实用户配置中的模型目录（本测试需要真实权重）
        from config.settings import SettingsService

        cls.models_dir = Path(SettingsService().get_str("models.directory") or "")
        cls._tmp = TemporaryDirectory(prefix="ff_real_")
        os.environ["FRAMEFLOW_CONFIG_DIR"] = str(Path(cls._tmp.name) / "config")
        os.environ["FRAMEFLOW_DATA_DIR"] = str(Path(cls._tmp.name) / "data")
        cls._app = QApplication.instance() or QApplication([])
        cls.ctx = AppContext()
        cls.ctx.settings.set("models.directory", str(cls.models_dir))
        if not (cls.models_dir / "realesrgan-x4plus").exists():
            raise unittest.SkipTest("模型目录未配置")
        registry = cls.ctx.engine_registry
        cls.sr = registry.get("realesrgan-x4plus")
        cls.rife = registry.get("rife-v4.26")
        if cls.sr is None or cls.rife is None:
            raise unittest.SkipTest("AI 引擎未注册")
        cls.output_dir = Path(cls._tmp.name) / "out"
        cls.output_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _run_task(self, manager, spec, engine, rife_engine=None) -> tuple[str, str]:
        results: list[tuple[str, str]] = []
        manager.task_finished.connect(
            lambda _id, status, message: results.append((status, message))
        )
        if rife_engine is not None:
            manager.submit_chain(spec, engine, rife_engine)
        else:
            manager.submit(spec, engine)
        loop = QEventLoop()
        QTimer.singleShot(300_000, loop.quit)
        manager.task_finished.connect(lambda *_: loop.quit())
        loop.exec()
        if not results:
            self.fail("任务在超时时间内未结束")
        return results[0]

    def _make_spec(self, sample: Path, out_name: str, params: dict) -> TaskSpec:
        info = probe_video(sample, self.ctx.core.ffmpeg_environment()["ffprobe"])
        return TaskSpec(
            task_id=make_task_id(),
            name=sample.name,
            source=info.path,
            output_path=self.output_dir / out_name,
            width=info.width,
            height=info.height,
            fps_str=info.fps_str or "30",
            total_frames=info.estimated_frames,
            duration_s=info.duration_s,
            source_size_bytes=info.size_bytes,
            source_audio_codec=info.audio_streams[0].codec if info.has_audio else "",
            engine_id=params.get("engine_id", ""),
            vcodec="libx264",
            crf=20,
            audio_keep=True,
            overwrite=False,
            engine_params=params,
            model_dir=self.models_dir,
        )

    def test_real_super_resolution_x4(self) -> None:
        import time

        sample = _generate_sample(Path(self._tmp.name), "sr_src.mp4", duration=2)
        manager = self.ctx.task_manager
        spec = self._make_spec(
            sample, "sr_out.mp4",
            {"engine_id": "realesrgan-x4plus", "scale": 4},
        )
        start = time.monotonic()
        status, message = self._run_task(manager, spec, self.sr)
        elapsed = time.monotonic() - start
        self.assertEqual(status, "done", f"超分任务失败：{message}")

        out = probe_video(spec.output_path, self.ctx.core.ffmpeg_environment()["ffprobe"])
        self.assertEqual((out.width, out.height), (320 * 4, 240 * 4))  # x4plus 固定 x4
        self.assertTrue(out.has_audio)
        speed = out.estimated_frames / elapsed
        print(f"[性能] x4plus 160x120→640x480：全程 {elapsed:.1f}s（{speed:.1f} 帧/秒 输出口径）")

    def test_real_rife_x2(self) -> None:
        import time

        sample = _generate_sample(Path(self._tmp.name), "rife_src.mp4", duration=2)
        manager = self.ctx.task_manager
        spec = self._make_spec(
            sample, "rife_out.mp4",
            {"engine_id": "rife-v4.26", "multiplier": 2},
        )
        start = time.monotonic()
        status, message = self._run_task(manager, spec, self.rife)
        elapsed = time.monotonic() - start
        self.assertEqual(status, "done", f"插帧任务失败：{message}")

        out = probe_video(spec.output_path, self.ctx.core.ffmpeg_environment()["ffprobe"])
        self.assertAlmostEqual(out.fps, 60.0, delta=0.5)  # 30fps → 60fps
        frames = out.estimated_frames
        self.assertGreater(frames, 90)  # 2s×60fps ≈ 120 帧
        speed = frames / elapsed
        print(f"[性能] RIFE ×2 160x120：全程 {elapsed:.1f}s（{speed:.1f} 帧/秒 输出口径）")

    def test_real_chain_sr_then_rife(self) -> None:
        sample = _generate_sample(Path(self._tmp.name), "chain_src.mp4", duration=2)
        manager = self.ctx.task_manager
        spec = self._make_spec(
            sample, "chain_out.mp4",
            {"engine_id": "realesrgan-x4plus", "scale": 4, "multiplier": 2},
        )
        status, message = self._run_task(manager, spec, self.sr, self.rife)
        self.assertEqual(status, "done", f"链式任务失败：{message}")

        out = probe_video(spec.output_path, self.ctx.core.ffmpeg_environment()["ffprobe"])
        self.assertEqual((out.width, out.height), (320 * 4, 240 * 4))
        self.assertAlmostEqual(out.fps, 60.0, delta=0.5)


if __name__ == "__main__":
    unittest.main()
