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
        if self.frames:
            expected = (self.source_height, self.source_width, 3)
            for i, frame in enumerate(self.frames):
                if frame.shape != expected:
                    raise ValueError(
                        f"第 {i} 帧尺寸 {frame.shape} 与批次声明 {expected} 不符"
                    )


class BaseEngine(ABC):
    """引擎接口：注册 → 加载 → 逐批处理 → 卸载（规范：模型可独立注册/加载/卸载/调用）。"""

    engine_id: str = "base"
    display_name: str = "未命名引擎"
    description: str = ""
    # 输出帧数 / 输入帧数：插帧类引擎 > 1；阶段 3 管线仅支持 1:1
    output_frames_per_input: int = 1
    needs_gpu: bool = True
    # 批次边界暂停：默认支持；引擎若不支持，任务面板将禁用暂停按钮并说明
    supports_pause: bool = True

    @abstractmethod
    def load_model(self, model_dir: Path | None = None) -> None:
        """加载模型权重（模型文件缺失时抛 ModelFileMissingError）。"""

    @abstractmethod
    def unload_model(self) -> None:
        """卸载模型并释放资源（显存/内存）。"""

    @abstractmethod
    def process_batch(self, batch: FrameBatch) -> FrameBatch:
        """处理一个批次；输出帧数必须符合 output_frames_per_input 约定。"""

    @abstractmethod
    def get_model_info(self) -> dict:
        """模型元信息（名称/版本/设备/参数量等，用于界面展示）。"""

    @abstractmethod
    def get_required_vram_mb(self, width: int, height: int, batch_size: int) -> int:
        """估算该引擎在给定参数下的显存需求（MB）。不占 GPU 的引擎返回 0。"""

    @abstractmethod
    def validate_environment(self) -> tuple[bool, str]:
        """环境校验（CUDA 可用性/依赖版本）。返回 (是否可用, 说明)。"""
