"""任务处理面板（阶段 3 真实实现）。

控制语义全部真实：开始/暂停/恢复/取消直连 TaskManager；
显存数值来自监控服务的真实采样；引擎不支持暂停时按钮禁用并说明。
"""
from __future__ import annotations

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.task_manager import TaskManager
from engines.base_engine import BaseEngine
from utils.file_utils import ensure_dir

_STATE_TEXT = {
    "idle": "空闲",
    "running": "处理中",
    "paused": "已暂停",
    "done": "已完成",
    "cancelled": "已取消",
    "failed": "失败",
}


class TaskPanel(QWidget):
    start_requested = Signal()
    pause_requested = Signal()
    resume_requested = Signal()
    cancel_requested = Signal()

    def __init__(self, app_context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = app_context
        self._start_ready = False
        self._engine: BaseEngine | None = None
        self._current_state = "idle"
        self._task_base_name = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        self.task_name = QLabel(self.tr("当前任务：—"))
        self.task_status = QLabel(self.tr("状态：空闲"))
        self.task_status.setObjectName("muted")
        header.addWidget(self.task_name)
        header.addStretch(1)
        header.addWidget(self.task_status)
        layout.addLayout(header)

        self.output_path_label = QLabel("")
        self.output_path_label.setObjectName("muted")
        self.output_path_label.setWordWrap(True)
        layout.addWidget(self.output_path_label)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        layout.addWidget(self.progress)

        stats = QGridLayout()
        stats.setHorizontalSpacing(20)
        stats.setVerticalSpacing(4)
        self._stat_labels: dict[str, QLabel] = {}
        for column, (key, title) in enumerate([
            ("frames", self.tr("已处理帧数")),
            ("total", self.tr("总帧数")),
            ("speed", self.tr("处理速度")),
            ("elapsed", self.tr("已用时间")),
            ("eta", self.tr("预计剩余")),
            ("vram", self.tr("GPU 显存占用")),
        ]):
            title_label = QLabel(title)
            title_label.setObjectName("muted")
            value_label = QLabel("—")
            value_label.setWordWrap(False)
            stats.addWidget(title_label, 0, column)
            stats.addWidget(value_label, 1, column)
            self._stat_labels[key] = value_label
        layout.addLayout(stats)

        buttons = QHBoxLayout()
        self.start_button = QPushButton(self.tr("开始处理"))
        self.start_button.setObjectName("primary")
        self.start_button.setEnabled(False)
        self.start_button.setToolTip(self.tr("导入视频并选择处理引擎后可用"))
        self.start_button.clicked.connect(self.start_requested)

        self.pause_button = QPushButton(self.tr("暂停"))
        self.pause_button.clicked.connect(self.pause_requested)

        self.resume_button = QPushButton(self.tr("恢复"))
        self.resume_button.clicked.connect(self.resume_requested)

        self.cancel_button = QPushButton(self.tr("取消任务"))
        self.cancel_button.setObjectName("danger")
        self.cancel_button.clicked.connect(self.cancel_requested)

        self.open_output_button = QPushButton(self.tr("打开输出文件夹"))
        self.open_output_button.clicked.connect(self._open_output_dir)

        for btn in (
            self.start_button, self.pause_button, self.resume_button,
            self.cancel_button, self.open_output_button,
        ):
            buttons.addWidget(btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.set_state("idle", "")

    # ---- 公共 ----
    def set_task_info(self, name: str) -> None:
        self._task_base_name = name
        self.task_name.setText(self.tr("当前任务：") + name)
        self.output_path_label.clear()

    def set_output_path(self, path) -> None:
        self.output_path_label.setText(self.tr("输出到：") + str(path))

    def set_engine(self, engine: BaseEngine | None) -> None:
        self._engine = engine
        if engine is not None and not engine.supports_pause:
            self.pause_button.setToolTip(self.tr("当前引擎不支持安全暂停，已禁用（避免伪装成功）"))
        else:
            self.pause_button.setToolTip("")

    def set_start_enabled(self, ready: bool) -> None:
        self._start_ready = ready
        self._refresh_buttons("idle" if not self._busy() else self._current_state)

    def update_progress(self, data: dict) -> None:
        self.progress.setValue(int(data.get("percent", 0)))
        pass_label = data.get("pass_label")
        if pass_label:
            self.task_name.setText(self.tr("当前任务：") + (self._task_base_name or "")
                                   + self.tr(f"　[{pass_label}]"))
        self._stat_labels["frames"].setText(str(data.get("frames_done", 0)))
        self._stat_labels["total"].setText(str(data.get("frames_total", 0)) or "—")
        self._stat_labels["speed"].setText(f"{data.get('speed_fps', 0):.1f} 帧/秒")
        self._stat_labels["elapsed"].setText(_format_seconds(data.get("elapsed_s", 0)))
        eta = data.get("eta_s", 0)
        self._stat_labels["eta"].setText(_format_seconds(eta) if eta else "—")
        self._stat_labels["vram"].setText(self._vram_text())

    def set_state(self, state: str, message: str) -> None:
        self._current_state = state
        text = _STATE_TEXT.get(state, state)
        if message:
            self.task_status.setText(f"状态：{text} · {message}")
        else:
            self.task_status.setText(f"状态：{text}")
        if state in ("done", "cancelled", "failed", "idle"):
            self.progress.setValue(0 if state != "done" else 100)
        self._refresh_buttons(state)

    # ---- 内部 ----
    def _busy(self) -> bool:
        return self._ctx.task_manager.is_busy()

    def _refresh_buttons(self, state: str) -> None:
        running = self._ctx.task_manager.is_busy()
        paused = state == "paused"
        engine_allows_pause = self._engine is None or self._engine.supports_pause
        self.start_button.setEnabled(self._start_ready and not running)
        self.pause_button.setEnabled(running and state == "running" and engine_allows_pause)
        self.resume_button.setEnabled(running and paused)
        self.cancel_button.setEnabled(running)

    def _vram_text(self) -> str:
        monitor = self._ctx.monitor_service
        snapshot = monitor.gpu_monitor.sample() if monitor is not None else None
        if snapshot is None:
            return "—（GPU 监控不可用）"
        text = f"{snapshot['vram_used_mb']}/{snapshot['vram_total_mb']} MB"
        if self._engine_ref_passthrough():
            text += "（直通模式不使用 GPU）"
        return text

    def _engine_ref_passthrough(self) -> bool:
        manager: TaskManager = self._ctx.task_manager
        return manager.engine_ref is not None and not manager.engine_ref.needs_gpu

    def _open_output_dir(self) -> None:
        target = ensure_dir(self._ctx.output_dir)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))


def _format_seconds(seconds: float) -> str:
    seconds = int(seconds)
    minutes, secs = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"
