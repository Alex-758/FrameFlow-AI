"""系统内存监控：psutil 封装。"""
from __future__ import annotations

import psutil

from utils.logger import get_logger

log = get_logger("frameflow.monitor.memory")


class MemoryMonitor:
    def sample(self) -> dict:
        try:
            vm = psutil.virtual_memory()
            return {
                "ram_used_mb": int(vm.used / 1048576),
                "ram_total_mb": int(vm.total / 1048576),
                "ram_percent": int(vm.percent),
            }
        except Exception as exc:
            log.warning("内存采样失败：%s", exc)
            return {"ram_used_mb": None, "ram_total_mb": None, "ram_percent": None}
