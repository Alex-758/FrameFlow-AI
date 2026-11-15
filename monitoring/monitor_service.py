"""统一监控服务：单一采样循环 → 一个信号广播（GUI 只订阅一路）。"""
from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Signal

from monitoring.cpu_monitor import CpuMonitor
from monitoring.gpu_monitor import GpuMonitor
from monitoring.memory_monitor import MemoryMonitor
from utils.logger import get_logger

log = get_logger("frameflow.monitor")


class MonitorService(QObject):
    resource_updated = Signal(dict)  # {gpu: dict|None, cpu: dict, memory: dict}

    def __init__(self, interval_ms: int = 1000, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._gpu = GpuMonitor()
        self._cpu = CpuMonitor()
        self._memory = MemoryMonitor()
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._tick)
        self._last: dict = {}

    @property
    def gpu_monitor(self) -> GpuMonitor:
        return self._gpu

    def start(self) -> None:
        if self._timer.isActive():
            return
        self._gpu.start()
        self._cpu.prime()
        self._tick()  # 立即出第一帧真实数据，不等 1 秒
        self._timer.start()
        log.info("监控服务已启动（间隔 %sms）", self._timer.interval())

    def stop(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
        self._gpu.shutdown()
        log.info("监控服务已停止")

    def last_sample(self) -> dict:
        return self._last

    def _tick(self) -> None:
        self._last = {
            "gpu": self._gpu.sample(),
            "cpu": self._cpu.sample(),
            "memory": self._memory.sample(),
        }
        self.resource_updated.emit(self._last)
