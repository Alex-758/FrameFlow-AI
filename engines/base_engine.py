"""AI 引擎抽象基类 —— 未来所有模型（超分/插帧）经此统一接入。

帧格式约定：BGR uint8（H, W, 3），与解码管道输出一致；引擎内部
如需 RGB 自行转换，输出仍必须是 BGR uint8（编码管道按此解释）。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass
class FrameBatch:
    frames: list[np.ndarray]      # BGR uint8 (H, W, 3)
    source_fps_str: str           # 原始帧率字符串（如 "30000/1001"），透传给编码器
    source_width: int
    source_height: int

    def __post_init__(self) -> None:
        pass  # 输入帧由读取器保证尺寸；输出帧尺寸由引擎声明（如超分 ×N），此处不做强校验


class BaseEngine(ABC):
    """引擎接口：注册 → 加载 → 逐批处理 → 卸载（规范：模型可独立注册/加载/卸载/调用）。"""

    engine_id: str = "base"
    display_name: str = "未命名引擎"
    description: str = ""
    # 帧模式："1:1"（逐帧，输入输出一一对应）或
    # "pair_interpolate"（时序插帧：process_pair 返回两帧间的中间帧序列）
    frame_mode: str = "1:1"
    default_scale: int = 1   # 引擎默认输出倍率（UI 的分辨率选项据此构建）
    needs_gpu: bool = True
    # 批次边界暂停：默认支持；引擎若不支持，任务面板将禁用暂停按钮并说明
    supports_pause: bool = True

    def configure(self, params: dict) -> None:
        """任务启动前由管线注入引擎参数（倍率/降噪强度/ensemble 等）。默认忽略。"""
        return None

    def process_pair(
        self, prev_bgr: "np.ndarray", cur_bgr: "np.ndarray", times: list[float]
    ) -> list["np.ndarray"]:
        """插帧模式：返回 prev/cur 之间按 times（0<t<1）生成的中间帧（BGR uint8）。

        仅 frame_mode == "pair_interpolate" 的引擎需要实现。
        """
        raise NotImplementedError(f"{self.engine_id} 不支持插帧模式")

    @abstractmethod
    def load_model(self, model_dir: Path | None = None) -> None:
        """加载模型权重（模型文件缺失时抛 ModelFileMissingError）。"""

    @abstractmethod
    def unload_model(self) -> None:
        """卸载模型并释放资源（显存/内存）。"""

    def process_batch(self, batch: FrameBatch) -> FrameBatch:
        """逐帧处理一个批次（frame_mode == "1:1" 的引擎必须实现）。"""
        raise NotImplementedError(f"{self.engine_id} 不支持逐帧批处理（frame_mode={self.frame_mode}）")

    @abstractmethod
    def get_model_info(self) -> dict:
        """模型元信息（名称/版本/设备/参数量等，用于界面展示）。"""

    @abstractmethod
    def get_required_vram_mb(self, width: int, height: int, batch_size: int) -> int:
        """估算该引擎在给定参数下的显存需求（MB）。不占 GPU 的引擎返回 0。"""

    @abstractmethod
    def validate_environment(self) -> tuple[bool, str]:
        """环境校验（CUDA 可用性/依赖版本）。返回 (是否可用, 说明)。"""
