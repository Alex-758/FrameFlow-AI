"""Real-ESRGAN 引擎：覆盖 x4plus / animevideov3 / general-x4v3(含降噪) / 4x-UltraSharp。

特性：fp16 推理、大图自动分块（tile + overlap pad，显存可控）、SRVGG 系支持
x2/x3/x4、general-x4v3 的降噪强度按主模型与 wdn 模型权重插值实现。
逐帧推理在快速运动画面可能有轻微闪烁（该架构已知局限，界面如实标注）。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import torch

from engines.base_engine import BaseEngine, FrameBatch
from models.nn.loaders import load_weights, remap_legacy_esrgan_keys, unwrap_state_dict
from models.nn.rrdbnet import RRDBNet
from models.nn.srvggnet import SRVGGNetCompact
from utils.logger import get_logger

log = get_logger("frameflow.engine.realesrgan")


class RealEsrganEngine(BaseEngine):
    """构造即声明模型变体；权重在 load_model 时按模型目录加载。"""

    def __init__(
        self,
        model_id: str,
        display_name: str,
        arch: str,                     # "rrdbnet" | "srvggnet"
        weight_file: str,              # 模型目录内权重文件名
        scale: int = 4,
        num_block: int = 23,
        num_conv: int = 32,
        supported_scales: tuple[int, ...] = (4,),
        denoise_weights: tuple[str, str] | None = None,  # (主, wdn)，仅 general-x4v3
        tile_size: int = 256,
        fp16: bool = True,
    ) -> None:
        super().__init__()
        self.engine_id = f"realesrgan-{model_id}"
        self.default_scale = scale
        self.display_name = display_name
        self.description = (
            f"Real-ESRGAN 系超分（{display_name}），逐帧处理，最高 {scale}x。"
            "快速运动画面可能有轻微闪烁（逐帧架构的已知局限）。"
        )
        self._model_id = model_id
        self._arch = arch
        self._weight_file = weight_file
        self._scale = scale
        self._num_block = num_block
        self._num_conv = num_conv
        self._supported_scales = supported_scales
        self._denoise_weights = denoise_weights
        self._tile_size = tile_size
        self._fp16 = fp16
        self._denoise_strength = 0.5
        self._scale_now = scale
        self._net: torch.nn.Module | None = None
        self._device = torch.device("cpu")

    # ---- 参数（任务启动前由管线调用）----
    def configure(self, params: dict) -> None:
        if "denoise_strength" in params and self._denoise_weights is not None:
            self._denoise_strength = max(0.0, min(1.0, float(params["denoise_strength"])))
        scale = int(params.get("scale", self._scale))
        if scale in self._supported_scales:
            self._scale_now = scale
        else:
            log.warning("倍率 %s 不受支持（%s），回退 %sx", scale, self._supported_scales, self._scale)
            self._scale_now = self._scale

    # ---- 生命周期 ----
    def load_model(self, model_dir) -> None:
        if model_dir is None:
            raise RuntimeError("未提供模型目录")
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA 不可用")  # validate_environment 已前置检查，此处兜底
        model_dir = Path(model_dir)
        weight_path = model_dir / self.engine_id / self._weight_file

        if self._arch == "rrdbnet":
            net: torch.nn.Module = RRDBNet(num_block=self._num_block)
        else:
            net = SRVGGNetCompact(num_conv=self._num_conv, upscale=self._scale)

        if self._denoise_weights is not None:
            alpha = float(self._denoise_strength)  # 0=主模型（保留纹理/噪点），1=wdn（最干净）
            main_path = model_dir / self.engine_id / self._denoise_weights[0]
            wdn_path = model_dir / self.engine_id / self._denoise_weights[1]
            main_sd = remap_legacy_esrgan_keys(
                unwrap_state_dict(torch.load(str(main_path), map_location="cpu", weights_only=False))
            )
            wdn_sd = remap_legacy_esrgan_keys(
                unwrap_state_dict(torch.load(str(wdn_path), map_location="cpu", weights_only=False))
            )
            blended = {
                k: ((1 - alpha) * main_sd[k].float() + alpha * wdn_sd[k].float()).to(main_sd[k].dtype)
                for k in main_sd
            }
            net.load_state_dict(blended, strict=True)
            log.info("降噪插值完成：alpha=%.2f（主模型 %.0f%% + wdn %.0f%%）",
                     alpha, (1 - alpha) * 100, alpha * 100)
        else:
            load_weights(net, weight_path)

        net.eval()
        self._device = torch.device("cuda")
        net.to(self._device)
        if self._fp16:
            net.half()
        self._net = net
        log.info("Real-ESRGAN 引擎就绪：%s（fp16=%s，scale=%dx）", self._model_id, self._fp16, self._scale_now)

    def unload_model(self) -> None:
        if self._net is not None:
            del self._net
            self._net = None
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        log.info("Real-ESRGAN 模型已卸载并释放显存")

    # ---- 推理 ----
    @torch.no_grad()
    def process_batch(self, batch: FrameBatch) -> FrameBatch:
        if self._net is None:
            raise RuntimeError("模型未加载")
        out_frames = [self._upscale_single(f) for f in batch.frames]
        return FrameBatch(
            frames=out_frames,
            source_fps_str=batch.source_fps_str,
            source_width=batch.source_width,
            source_height=batch.source_height,
        )

    @torch.no_grad()
    def _upscale_single(self, frame_bgr: np.ndarray) -> np.ndarray:
        net = self._net
        assert net is not None
        rgb = np.ascontiguousarray(frame_bgr[:, :, ::-1])
        tensor = torch.from_numpy(rgb).permute(2, 0, 1).unsqueeze(0).float() / 255.0
        tensor = tensor.to(self._device)
        if self._fp16:
            tensor = tensor.half()
        if self._arch == "srvggnet":
            net.upscale = self._scale_now  # SRVGG 权重兼容 x1~x4（pixel-shuffle 重排）

        if tensor.shape[-1] > self._tile_size or tensor.shape[-2] > self._tile_size:
            output = self._tiled_forward(tensor)
        else:
            output = net(tensor)
        output = output.float().clamp_(0, 1)
        out_rgb = (output[0].permute(1, 2, 0).cpu().numpy() * 255.0).round().astype(np.uint8)
        return np.ascontiguousarray(out_rgb[:, :, ::-1])  # 回到 BGR

    @torch.no_grad()
    def _tiled_forward(self, tensor: torch.Tensor) -> torch.Tensor:
        """Real-ESRGAN 分块推理：tile + overlap pad，拼接无接缝。"""
        net = self._net
        assert net is not None
        _, _, h, w = tensor.shape
        tile = self._tile_size
        pad = 10
        stride = tile - 2 * pad
        scale = self._scale_now if self._arch == "srvggnet" else min(self._scale_now, self._scale)

        def starts(total: int) -> list[int]:
            if total <= tile:
                return [0]
            positions = list(range(0, total, stride))
            if positions[-1] + tile < total:
                positions.append(total - tile)  # 保证覆盖到末尾
            return positions

        dtype = torch.half if self._fp16 else torch.float32
        output = torch.zeros(
            (tensor.shape[0], tensor.shape[1], h * scale, w * scale),
            dtype=dtype, device=self._device,
        )
        for h_idx in starts(h):
            for w_idx in starts(w):
                in_start = max(h_idx - pad, 0)
                in_end = min(h_idx + tile, h)
                in_w_start = max(w_idx - pad, 0)
                in_w_end = min(w_idx + tile, w)
                input_tile = tensor[:, :, in_start:in_end, in_w_start:in_w_end]
                pad_h = tile - input_tile.shape[2]
                pad_w = tile - input_tile.shape[3]
                if pad_h or pad_w:
                    # replicate 无 reflect 的尺寸上限限制，小尾窗也能安全填充
                    input_tile = torch.nn.functional.pad(
                        input_tile, (0, pad_w, 0, pad_h), mode="replicate"
                    )
                out_tile = net(input_tile).float()
                out_h = (in_end - in_start) * scale
                out_w = (in_w_end - in_w_start) * scale
                out_tile = out_tile[:, :, :out_h, :out_w]  # 裁掉 pad 区域
                output[:, :, in_start * scale:in_start * scale + out_h,
                       in_w_start * scale:in_w_start * scale + out_w] = out_tile
        return output

    # ---- 元信息 ----
    def get_model_info(self) -> dict:
        return {
            "engine": self.engine_id,
            "model": self._model_id,
            "arch": self._arch,
            "scale": self._scale_now,
            "fp16": self._fp16,
            "tile": self._tile_size,
            "denoise_strength": self._denoise_strength,
        }

    def get_required_vram_mb(self, width: int, height: int, batch_size: int) -> int:
        # fp16 权重很小（<70MB），峰值来自特征激活：分块推理下与 tile 尺寸相关
        base = 1100 if self._arch == "rrdbnet" else 650
        if width > self._tile_size or height > self._tile_size:
            return base
        # 全图推理：激活量 ∝ 像素数 × scale² × 通道 × 字节
        pixels = width * height
        scale_sq = self._scale_now ** 2
        activation_mb = int(pixels * scale_sq * 16 * 2 / 1048576)  # 经验系数（fp16）
        return base if activation_mb < base else activation_mb + 300

    def validate_environment(self) -> tuple[bool, str]:
        if not torch.cuda.is_available():
            return False, "未检测到可用的 NVIDIA CUDA 环境"
        return True, f"CUDA 可用：{torch.cuda.get_device_name(0)}"
