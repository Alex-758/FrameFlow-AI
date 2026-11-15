"""引擎注册表：引擎按 engine_id 注册与发现。

引擎 id 与 model_registry.json 的模型 id 一致（realesrgan-x4plus 等），
模型管理页的“引擎可用性”即查此表。torch 不可用时仅注册直通引擎。
"""
from __future__ import annotations

from engines.base_engine import BaseEngine
from engines.passthrough_engine import PassthroughEngine
from utils.logger import get_logger

log = get_logger("frameflow.registry")


class EngineRegistry:
    def __init__(self) -> None:
        self._engines: dict[str, BaseEngine] = {}

    def register(self, engine: BaseEngine) -> None:
        if engine.engine_id in self._engines:
            raise ValueError(f"引擎 {engine.engine_id} 重复注册")
        self._engines[engine.engine_id] = engine

    def get(self, engine_id: str) -> BaseEngine | None:
        return self._engines.get(engine_id)

    def ids(self) -> list[str]:
        return list(self._engines)

    def is_available(self, engine_id: str) -> bool:
        return engine_id in self._engines

    def all_engines(self) -> list[BaseEngine]:
        return list(self._engines.values())


_default_registry: EngineRegistry | None = None


def build_default_registry() -> EngineRegistry:
    """应用装配点：注册当前已实现的全部引擎（进程内单例，避免重复构建）。"""
    global _default_registry
    if _default_registry is not None:
        return _default_registry
    registry = EngineRegistry()
    registry.register(PassthroughEngine())

    try:
        import torch  # noqa: F401
    except ImportError:
        log.warning("torch 未安装，AI 引擎未注册（仅直通引擎可用）")
        return registry

    try:
        from engines.rife_engine import RifeEngine
        from engines.realesrgan_engine import RealEsrganEngine

        registry.register(RealEsrganEngine(
            model_id="x4plus", display_name="通用超分 x4（Real-ESRGAN x4plus）",
            arch="rrdbnet", weight_file="RealESRGAN_x4plus.pth",
            scale=4, num_block=23, supported_scales=(2, 4),
        ))
        registry.register(RealEsrganEngine(
            model_id="animevideov3", display_name="动漫视频超分（realesr-animevideov3）",
            arch="srvggnet", weight_file="realesr-animevideov3.pth",
            scale=4, num_conv=16, supported_scales=(2, 3, 4),
        ))
        registry.register(RealEsrganEngine(
            model_id="general-x4v3", display_name="通用快速档+降噪（general-x4v3）",
            arch="srvggnet", weight_file="realesr-general-x4v3.pth",
            scale=4, num_conv=32, supported_scales=(2, 3, 4),
            denoise_weights=("realesr-general-x4v3.pth", "realesr-general-wdn-x4v3.pth"),
        ))
        registry.register(RealEsrganEngine(
            model_id="4x-ultrasharp", display_name="社区超分 x4（4x-UltraSharp）",
            arch="rrdbnet", weight_file="4x-UltraSharp.pth",
            scale=4, num_block=23, supported_scales=(2, 4),
        ))
        registry.register(RifeEngine())
        log.info("AI 引擎注册完成：共 %d 个引擎", len(registry.ids()))
    except Exception as exc:  # 引擎模块加载失败不影响主程序
        log.exception("AI 引擎注册失败：%s", exc)
    _default_registry = registry
    return registry
