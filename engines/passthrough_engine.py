"""直通引擎：逐帧原样返回，不做任何画质处理。

诚实标注（规范 11/12）：这是管线自检引擎，用于在 AI 模型接入前完整验证
「解码 → 逐帧处理 → 编码 → 音频保留 → 完整性校验」全链路。
它不是画质增强，界面与输出元数据都会如实标注“直通模式”。
"""
from __future__ import annotations

from pathlib import Path

from engines.base_engine import BaseEngine, FrameBatch
from utils.logger import get_logger

log = get_logger("frameflow.engine.passthrough")


class PassthroughEngine(BaseEngine):
    engine_id = "passthrough"
    display_name = "直通验证（无 AI 处理）"
    description = "逐帧原样返回，不做任何画质处理；用于验证处理流水线与导出完整性。"
    needs_gpu = False
    supports_pause = True

    def __init__(self) -> None:
        self._loaded = False

    def load_model(self, model_dir: Path | None = None) -> None:
        self._loaded = True
        log.info("直通引擎就绪（无模型需要加载）")

    def unload_model(self) -> None:
        self._loaded = False

    def process_batch(self, batch: FrameBatch) -> FrameBatch:
        return batch

    def get_model_info(self) -> dict:
        return {
            "engine": self.engine_id,
            "display_name": self.display_name,
            "mode": "passthrough（无 AI 处理）",
            "loaded": self._loaded,
        }

    def get_required_vram_mb(self, width: int, height: int, batch_size: int) -> int:
        return 0

    def validate_environment(self) -> tuple[bool, str]:
        return True, "直通模式无硬件要求"
