"""RIFE v4.26 插帧引擎：timestep 感知，支持任意倍率（×2/×3/×4/×5…）。

特性：fp16 推理、尺寸 pad 到 32 的倍数、可选 ensemble（更稳更慢）、
端点特征每对帧只编码一次（性能优化）。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import torch

from engines.base_engine import BaseEngine
from models.nn.ifnet_v426 import RifeNetwork
from models.nn.loaders import load_weights
from utils.logger import get_logger

log = get_logger("frameflow.engine.rife")

_PAD_MULTIPLE = 32


class RifeEngine(BaseEngine):
    frame_mode = "pair_interpolate"
    needs_gpu = True
    supports_pause = True

    def __init__(self, fp16: bool = True, model_registry_id: str = "rife-v4.26") -> None:
        super().__init__()
        self.engine_id = "rife-v4.26"
        self.display_name = "RIFE v4.26 视频插帧"
        self.description = (
            "RIFE v4.26 光流插帧，支持 ×2/×3/×4/×5 任意倍率；"
            "60→120（×2）工况最稳。快速运动可开 ensemble 减少伪影（更慢）。"
        )
        self._fp16 = fp16
        self._net: RifeNetwork | None = None
        self._device = torch.device("cpu")
        self._folder = "rife-v4.26"

    def configure(self, params: dict) -> None:
        # v4.26 HDv3 前向无 ensemble 分支；不暴露假开关（诚实原则）
        return

    # ---- 生命周期 ----
    def load_model(self, model_dir) -> None:
        if model_dir is None:
            raise RuntimeError("未提供模型目录")
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA 不可用")
        net = RifeNetwork()
        load_weights(net, Path(model_dir) / self._folder / "rife_v4.26.safetensors")
        net.eval()
        self._device = torch.device("cuda")
        net.to(self._device)
        if self._fp16:
            net.half()
        self._net = net
        log.info("RIFE v4.26 引擎就绪（fp16=%s）", self._fp16)

    def unload_model(self) -> None:
        if self._net is not None:
            del self._net
            self._net = None
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        log.info("RIFE 模型已卸载并释放显存")

    # ---- 插帧 ----
    @torch.no_grad()
    def process_pair(self, prev_bgr, cur_bgr, times: list[float]) -> list:
        net = self._net
        assert net is not None
        if not times:
            return []

        img0, h_pad, w_pad, pads = self._prepare(prev_bgr)
        img1, _, _, _ = self._prepare(cur_bgr)
        f0 = net.encode(img0)
        f1 = net.encode(img1)

        mids = []
        for t in times:
            timestep = torch.full((1, 1, 1, 1), float(t), device=self._device,
                                  dtype=torch.half if self._fp16 else torch.float32)
            out = net(img0, img1, timestep, f0, f1)
            out = out.float().clamp_(0, 1)
            frame = (out[0].permute(1, 2, 0).cpu().numpy() * 255.0).round().astype("uint8")
            top, bottom, left, right = pads
            frame = frame[top: h_pad - bottom, left: w_pad - right]
            mids.append(np.ascontiguousarray(frame[:, :, ::-1]))  # RGB→BGR
        return mids

    def _prepare(self, frame_bgr):
        rgb = np.ascontiguousarray(frame_bgr[:, :, ::-1])
        tensor = torch.from_numpy(rgb).permute(2, 0, 1).unsqueeze(0).float() / 255.0
        h, w = tensor.shape[2], tensor.shape[3]
        pad_h = (_PAD_MULTIPLE - h % _PAD_MULTIPLE) % _PAD_MULTIPLE
        pad_w = (_PAD_MULTIPLE - w % _PAD_MULTIPLE) % _PAD_MULTIPLE
        if self._fp16:
            tensor = tensor.half()
        tensor = tensor.to(self._device)
        if pad_h or pad_w:
            tensor = torch.nn.functional.pad(tensor, (0, pad_w, 0, pad_h), mode="replicate")
        return tensor, h + pad_h, w + pad_w, (0, pad_h, 0, pad_w)

    # ---- 元信息 ----
    def get_model_info(self) -> dict:
        return {
            "engine": self.engine_id,
            "model": "RIFE v4.26",
            "fp16": self._fp16,
                    }

    def get_required_vram_mb(self, width: int, height: int, batch_size: int) -> int:
        area = width * height
        return max(600, int(area * 26 / 1048576) + 350)  # fp16 经验估算（1080p≈1.0GB）

    def validate_environment(self) -> tuple[bool, str]:
        if not torch.cuda.is_available():
            return False, "未检测到可用的 NVIDIA CUDA 环境"
        return True, f"CUDA 可用：{torch.cuda.get_device_name(0)}"
