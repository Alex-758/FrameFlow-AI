"""阶段 5 真实引擎测试：Real-ESRGAN（GPU）与 RIFE（GPU）端到端。

需要 CUDA GPU + 模型目录（settings.models.directory 或默认路径）。
无 GPU 时整组跳过（如实跳过，不伪造通过）。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402
import torch  # noqa: E402

_SKIP = not torch.cuda.is_available()
_SKIP_REASON = "无可用 CUDA GPU，GPU 引擎测试跳过"

from engines.realesrgan_engine import RealEsrganEngine  # noqa: E402
from engines.rife_engine import RifeEngine  # noqa: E402


def _solid_frame(h: int, w: int, color=(60, 120, 200)) -> np.ndarray:
    frame = np.zeros((h, w, 3), dtype=np.uint8)
    frame[:, :] = color
    return frame


def _gradient_frame(h: int, w: int) -> np.ndarray:
    frame = np.zeros((h, w, 3), dtype=np.uint8)
    xx, yy = np.meshgrid(np.linspace(0, 255, w), np.linspace(0, 255, h))
    frame[:, :, 0] = yy.astype(np.uint8)   # B
    frame[:, :, 1] = xx.astype(np.uint8)   # G
    frame[:, :, 2] = 128                   # R
    return frame


@unittest.skipIf(_SKIP, _SKIP_REASON)
class RealEsrganEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from config.settings import SettingsService

        models_dir = SettingsService().get_str("models.directory")
        if not models_dir or not (
            Path(models_dir) / "realesrgan-x4plus" / "RealESRGAN_x4plus.pth"
        ).is_file():
            raise unittest.SkipTest("模型目录未配置或权重缺失")
        cls._tmp = TemporaryDirectory()
        cls.engine = RealEsrganEngine(
            model_id="x4plus", display_name="通用超分 x4",
            arch="rrdbnet", weight_file="RealESRGAN_x4plus.pth",
            scale=4, num_block=23,
        )
        cls.engine.load_model(Path(models_dir))

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.unload_model()
        cls._tmp.cleanup()

    def test_upscale_shape_and_dtype(self) -> None:
        frame = _gradient_frame(64, 64)
        out = self.engine._upscale_single(frame)
        self.assertEqual(out.shape, (256, 256, 3))
        self.assertEqual(out.dtype, np.uint8)

    def test_batch_processing(self) -> None:
        from engines.base_engine import FrameBatch

        frames = [_gradient_frame(48, 48) for _ in range(3)]
        batch = FrameBatch(frames=frames, source_fps_str="30/1",
                           source_width=48, source_height=48)
        result = self.engine.process_batch(batch)
        self.assertEqual(len(result.frames), 3)
        self.assertEqual(result.frames[0].shape, (192, 192, 3))


@unittest.skipIf(_SKIP, _SKIP_REASON)
class RifeEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from config.settings import SettingsService

        models_dir = SettingsService().get_str("models.directory")
        if not models_dir or not (
            Path(models_dir) / "rife-v4.26" / "rife_v4.26.safetensors"
        ).is_file():
            raise unittest.SkipTest("模型目录未配置或权重缺失")
        cls.engine = RifeEngine()
        cls.engine.load_model(Path(models_dir))

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.unload_model()

    def test_interpolate_x2(self) -> None:
        prev = _gradient_frame(64, 64)
        cur = prev[:, ::-1].copy()  # 水平翻转：内容不同（光流非零）但尺寸一致
        mids = self.engine.process_pair(prev, cur, [0.5])
        self.assertEqual(len(mids), 1)
        self.assertEqual(mids[0].shape, (64, 64, 3))
        self.assertEqual(mids[0].dtype, np.uint8)

    def test_interpolate_x3_timesteps(self) -> None:
        prev = _solid_frame(64, 64, (0, 0, 255))
        cur = _solid_frame(64, 64, (255, 0, 0))
        mids = self.engine.process_pair(prev, cur, [1 / 3, 2 / 3])
        self.assertEqual(len(mids), 2)
        # 纯色对插：中间帧应介于两者之间（B 通道递减）
        b_mid = float(np.mean(mids[0][:, :, 0].astype(np.float32)))
        self.assertGreater(b_mid, 10)
        self.assertLess(b_mid, 245)

    def test_non_multiple_of_32_size(self) -> None:
        prev = _gradient_frame(100, 100)
        cur = _gradient_frame(100, 100)
        mids = self.engine.process_pair(prev, cur, [0.5])
        self.assertEqual(mids[0].shape, (100, 100, 3))  # pad/crop 正确还原


if __name__ == "__main__":
    unittest.main()
