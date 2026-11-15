"""引擎注册表：引擎按 engine_id 注册与发现。

阶段 3 装配：直通引擎（管线自检）。
阶段 5 起：Real-ESRGAN / RIFE 等 AI 引擎在此注册，模型管理页据此
把“引擎未实现”翻转为真实可用状态（ModelManager 引擎可用性即查此表）。
"""
from __future__ import annotations

from engines.base_engine import BaseEngine
from engines.passthrough_engine import PassthroughEngine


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


def build_default_registry() -> EngineRegistry:
    """应用装配点：注册当前已实现的全部引擎。"""
    registry = EngineRegistry()
    registry.register(PassthroughEngine())
    return registry
