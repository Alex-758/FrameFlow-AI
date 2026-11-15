"""阶段 3 端到端测试：真实样例视频 → 直通引擎 → 编码输出 → 完整性校验。

覆盖：完成链路（含音频保留与输出核对）、取消链路（.part 清理）。
FFmpeg 环境缺失时整组跳过。
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from utils.ffmpeg_utils import check_environment  # noqa: E402

_ENV = check_environment()
_FFMPEG = _ENV.get("ffmpeg")
_FFPROBE = _ENV.get("ffprobe")
_SKIP_REASON = "FFmpeg/FFprobe 未就绪（bin/ffmpeg 或 PATH）"

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.exceptions import TaskCancelledError  # noqa: E402
from core.task_manager import TaskSpec, make_task_id  # noqa: E402
from core.video_info import probe_video  # noqa: E402
from gui.app_context import AppContext  # noqa: E402

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def _generate_sample(
    directory: Path, name: str, duration: int,
    with_audio: bool = True, size: str = "320x240",
) -> Path:
    target = directory / name
    cmd = [
        _FFMPEG, "-y", "-nostdin", "-v", "error",
        "-f", "lavfi", "-i", f"testsrc2=duration={duration}:size={size}:rate=30",
    ]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}"]
    cmd += [
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
    ]
    if with_audio:
        cmd += ["-c:a", "aac"]
    cmd += ["-shortest", str(target)]
    subprocess.run(cmd, check=True, capture_output=True, creationflags=_CREATE_NO_WINDOW)
    return target


@unittest.skipUnless(_FFMPEG and _FFPROBE, _SKIP_REASON)
class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = TemporaryDirectory(prefix="ff_pipeline_")
        os.environ["FRAMEFLOW_CONFIG_DIR"] = str(Path(cls._tmp.name) / "config")
        os.environ["FRAMEFLOW_DATA_DIR"] = str(Path(cls._tmp.name) / "data")
        cls._app = QApplication.instance() or QApplication([])
        cls.ctx = AppContext()
        cls.output_dir = Path(cls._tmp.name) / "out"
        cls.output_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _run_until_finished(self, manager, timeout_s: int = 120) -> tuple[str, str]:
        """阻塞等待任务结束（事件循环处理跨线程信号），返回 (status, message)。"""
        result: list[tuple[str, str]] = []
        loop = QEventLoop()
        manager.task_finished.connect(
            lambda _id, status, message: (result.append((status, message)), loop.quit())
        )
        QTimer.singleShot(timeout_s * 1000, loop.quit)
        loop.exec()
        if not result:
            self.fail("任务在超时时间内未结束")
        return result[0]

    def _make_spec(self, sample: Path, name: str) -> TaskSpec:
        info = probe_video(sample, _FFPROBE)
        return TaskSpec(
            task_id=make_task_id(),
            name=name,
            source=info.path,
            output_path=self.output_dir / f"{sample.stem}_out.mp4",
            width=info.width,
            height=info.height,
            fps_str=info.fps_str or "30",
            total_frames=info.estimated_frames,
            duration_s=info.duration_s,
            source_size_bytes=info.size_bytes,
            source_audio_codec=info.audio_streams[0].codec if info.has_audio else "",
            engine_id="passthrough",
            vcodec="libx264",
            crf=23,
            audio_keep=True,
            overwrite=False,
        )

    def test_end_to_end_passthrough(self) -> None:
        sample = _generate_sample(Path(self._tmp.name), "e2e_src.mp4", duration=2)
        manager = self.ctx.task_manager
        spec = self._make_spec(sample, "e2e_src.mp4")
        engine = self.ctx.engine_registry.get("passthrough")
        manager.submit(spec, engine)
        status, message = self._run_until_finished(manager)
        self.assertEqual(status, "done", f"任务未成功：{message}")

        output = spec.output_path
        self.assertTrue(output.is_file())
        self.assertFalse(output.with_suffix(output.suffix + ".part").exists())

        out_info = probe_video(output, _FFPROBE)
        self.assertAlmostEqual(out_info.duration_s, 2.0, delta=0.3)
        self.assertEqual((out_info.width, out_info.height), (320, 240))
        self.assertTrue(out_info.has_audio, "音频未被保留")

    def test_cancel_cleans_up(self) -> None:
        # 640x480@30 的 60 秒样例（1800 帧）确保取消时流水线必然仍在运行
        sample = _generate_sample(
            Path(self._tmp.name), "cancel_src.mp4", duration=60, size="640x480"
        )
        manager = self.ctx.task_manager
        spec = self._make_spec(sample, "cancel_src.mp4")

        # 先连接结束信号再提交，避免“结束信号在连接前发出”的竞态
        results: list[tuple[str, str]] = []
        manager.task_finished.connect(
            lambda _id, status, message: results.append((status, message))
        )
        manager.submit(spec, self.ctx.engine_registry.get("passthrough"))

        # 等待任务进入运行态，然后取消
        wait_loop = QEventLoop()
        QTimer.singleShot(1500, wait_loop.quit)  # 1.5 秒：任务必然仍在处理
        wait_loop.exec()
        manager.cancel()

        self._wait_for(lambda: bool(results), timeout_s=60)
        status = results[0][0]
        self.assertEqual(status, "cancelled", f"应为已取消，实际 {results[0]}")

        self.assertFalse(spec.output_path.exists(), "取消后不应留下正式输出")
        part = spec.output_path.with_suffix(spec.output_path.suffix + ".part")
        self.assertFalse(part.exists(), "取消后 .part 半成品应被清理")

    def _wait_for(self, condition, timeout_s: int) -> None:
        loop = QEventLoop()
        poll = QTimer()
        poll.setInterval(100)
        poll.timeout.connect(lambda: condition() and loop.quit())
        QTimer.singleShot(timeout_s * 1000, loop.quit)
        poll.start()
        loop.exec()
        poll.stop()


if __name__ == "__main__":
    unittest.main()
