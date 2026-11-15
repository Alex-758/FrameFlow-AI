"""资源监控状态条（阶段 4 真实实现：NVML + psutil 采样，绝不伪造）。

GPU 不可用（无 N 卡/驱动异常）时如实显示原因；字段不支持（如功耗）时省略。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget


class ResourceStatusBar(QWidget):
    def __init__(self, monitor_service=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._monitor = monitor_service

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(16)

        self._gpu_label = QLabel(self.tr("GPU：—"))
        self._cpu_label = QLabel(self.tr("CPU：—"))
        self._ram_label = QLabel(self.tr("内存：—"))
        for label in (self._gpu_label, self._cpu_label, self._ram_label):
            label.setObjectName("muted")
            label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
            layout.addWidget(label)

        if self._monitor is not None:
            self._monitor.resource_updated.connect(self._update)
            self._update(self._monitor.last_sample())

    def _update(self, data: dict) -> None:
        gpu = data.get("gpu")
        if gpu is None:
            gpu_monitor = getattr(self._monitor, "gpu_monitor", None)
            error = getattr(gpu_monitor, "error", "") if gpu_monitor else ""
            self._gpu_label.setText(self.tr("GPU：不可用") + (f"（{error}）" if error else ""))
        else:
            text = (
                f"GPU {gpu.get('gpu_util')}% · 显存 {gpu.get('vram_used_mb')}/{gpu.get('vram_total_mb')} MB"
            )
            if gpu.get("temp_c") is not None:
                text += f" · {gpu.get('temp_c')}℃"
            if gpu.get("power_w") is not None:
                text += f" · {gpu.get('power_w')}W"
            self._gpu_label.setText(text)

        cpu = data.get("cpu") or {}
        self._cpu_label.setText(self.tr("CPU：") + f"{cpu.get('cpu_percent', 0):.0f}%")

        memory = data.get("memory") or {}
        self._ram_label.setText(
            self.tr("内存：") + f"{memory.get('ram_percent', 0)}%"
            f"（{memory.get('ram_used_mb', 0)}/{memory.get('ram_total_mb', 0)} MB）"
        )
