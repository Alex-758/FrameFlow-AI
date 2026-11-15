"""CPU 监控：psutil 封装。"""
from __future__ import annotations

import psutil

from utils.logger import get_logger

log = get_logger("frameflow.monitor.cpu")


class CpuMonitor:
    def __init__(self) -> None:
        self._last_percent: float = 0.0

    def prime(self) -> None:
        """非阻塞首次调用（psutil 的 cpu_percent 需要先打样基线）。"""
        try:
            self._last_percent = psutil.cpu_percent(interval=None)
        except Exception as exc:
            log.warning("CPU 基线采样失败：%s", exc)

    def sample(self) -> dict:
        try:
            self._last_percent = psutil.cpu_percent(interval=None)
            return {
                "cpu_percent": self._last_percent,
                "core_count": psutil.cpu_count(logical=True) or 0,
            }
        except Exception as exc:
            log.warning("CPU 采样失败：%s", exc)
            return {"cpu_percent": None, "core_count": 0}
