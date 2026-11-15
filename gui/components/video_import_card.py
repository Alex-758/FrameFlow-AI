"""视频导入卡片（阶段 2 真实实现：选择 / 拖拽 / FFprobe 解析 / 缩略图）。

解析结果为真实 FFprobe 数据；缩略图在后台线程抽取，失败如实提示不阻塞界面。
"""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.exceptions import FrameFlowError
from core.video_info import SUPPORTED_EXTENSIONS, VideoInfo
from utils.ffmpeg_utils import extract_frame
from utils.file_utils import ensure_dir
from utils.logger import get_logger

log = get_logger("frameflow.ui.import")

_FILTER = "视频文件 (*.mp4 *.mkv *.mov *.avi *.webm *.m4v);;所有文件 (*.*)"


class VideoImportCard(QWidget):
    video_selected = Signal(object)   # VideoInfo
    video_cleared = Signal()
    _thumb_ready = Signal(str)        # 缩略图临时文件路径（内部）

    def __init__(self, app_context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = app_context
        self._current: VideoInfo | None = None
        self._thumb_token = 0
        self.setAcceptDrops(True)
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._thumb_ready.connect(self._on_thumb_ready)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self._thumbnail = QLabel()
        self._thumbnail.setObjectName("thumbnailCard")
        self._thumbnail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._thumbnail.setMinimumHeight(120)
        self._thumbnail.setText(self.tr("导入视频后显示缩略图"))
        self._thumbnail.hide()

        self._drop_area = QLabel()
        self._drop_area.setObjectName("dropArea")
        self._drop_area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drop_area.setMinimumHeight(64)
        self._drop_area.setText(
            self.tr("点击“选择视频文件”，或把视频文件拖到这里\n支持 MP4 / MKV / MOV / AVI 等常见格式")
        )

        buttons = QHBoxLayout()
        self._select_button = QPushButton(self.tr("选择视频文件"))
        self._select_button.setObjectName("primary")
        self._select_button.clicked.connect(self._choose_file)
        self._clear_button = QPushButton(self.tr("清除"))
        self._clear_button.setEnabled(False)
        self._clear_button.clicked.connect(self.clear)
        buttons.addWidget(self._select_button)
        buttons.addWidget(self._clear_button)
        buttons.addStretch(1)

        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self._info_values: dict[str, QLabel] = {}
        for index, (key, title) in enumerate([
            ("file", self.tr("文件名")), ("size", self.tr("文件大小")),
            ("resolution", self.tr("分辨率")), ("fps", self.tr("帧率")),
            ("duration", self.tr("时长")), ("codec", self.tr("编码 / 音频")),
        ]):
            row, col = divmod(index, 2)
            title_label = QLabel(title)
            title_label.setObjectName("muted")
            value_label = QLabel("—")
            value_label.setWordWrap(False)  # 长文件名截断显示，不换行错位
            grid.addWidget(title_label, row * 2, col)
            grid.addWidget(value_label, row * 2 + 1, col)
            self._info_values[key] = value_label

        layout.addWidget(self._thumbnail)
        layout.addWidget(self._drop_area)
        layout.addLayout(buttons)
        layout.addLayout(grid)

    # ---- 公共 ----
    @property
    def current_video(self) -> VideoInfo | None:
        return self._current

    def clear(self) -> None:
        self._current = None
        self._thumb_token += 1
        self._thumbnail.hide()
        self._drop_area.show()
        self._clear_button.setEnabled(False)
        for label in self._info_values.values():
            label.setText("—")
        self.video_cleared.emit()

    # ---- 选择与拖拽 ----
    def _choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self.tr("选择视频文件"), "", _FILTER)
        if path:
            self.load_video(Path(path))

    def dragEnterEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        urls = event.mimeData().urls() if event.mimeData() else []
        if urls and urls[0].toLocalFile().lower().endswith(tuple(SUPPORTED_EXTENSIONS)):
            event.acceptProposedAction()
            self._drop_area.setProperty("dragOver", True)
            self._drop_area.style().unpolish(self._drop_area)
            self._drop_area.style().polish(self._drop_area)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._set_drag_over(False)

    def dropEvent(self, event) -> None:  # noqa: N802
        self._set_drag_over(False)
        urls = event.mimeData().urls() if event.mimeData() else []
        if urls:
            self.load_video(Path(urls[0].toLocalFile()))

    def _set_drag_over(self, on: bool) -> None:
        self._drop_area.setProperty("dragOver", on)
        self._drop_area.style().unpolish(self._drop_area)
        self._drop_area.style().polish(self._drop_area)

    # ---- 解析 ----
    def load_video(self, path: Path) -> None:
        self._info_values["file"].setText(self.tr("解析中…"))
        try:
            info = self._ctx.core.probe_video(path)
        except FrameFlowError as exc:
            log.warning("导入失败：%s | %s", exc.user_message, exc.detail)
            QMessageBox.warning(self, self.tr("无法导入视频"), exc.user_message)
            if self._current is None:
                self._info_values["file"].setText("—")
            return
        self._current = info
        self._update_info(info)
        self._clear_button.setEnabled(True)
        self._drop_area.hide()
        self._thumbnail.show()
        self._request_thumbnail(info)
        self.video_selected.emit(info)

    def _update_info(self, info: VideoInfo) -> None:
        self._info_values["file"].setText(info.path.name)
        self._info_values["size"].setText(info.size_text)
        self._info_values["resolution"].setText(info.resolution_text)
        self._info_values["fps"].setText(info.fps_text)
        self._info_values["duration"].setText(info.duration_text)
        self._info_values["codec"].setText(f"{info.video_codec} · {info.audio_text}")

    # ---- 缩略图（后台线程）----
    def _request_thumbnail(self, info: VideoInfo) -> None:
        self._thumb_token += 1
        token = self._thumb_token
        position = min(info.duration_s * 0.1, 5.0) if info.duration_s else 0.0
        target = ensure_dir(self._ctx.core.temp_dir) / f"thumb_{info.path.stem}_{token}.jpg"

        def work() -> None:
            ffmpeg_path = self._ctx.core.ffmpeg_environment().get("ffmpeg", "")
            ok = extract_frame(ffmpeg_path, info.path, target, position_seconds=position)
            self._thumb_ready.emit(str(target) if ok else "")

        threading.Thread(target=work, daemon=True, name="thumb").start()

    def _on_thumb_ready(self, image_path: str) -> None:
        if not image_path:
            self._thumbnail.setText(self.tr("缩略图抽取失败（不影响导入与处理）"))
            return
        pixmap = QPixmap(image_path)
        if pixmap.isNull():
            self._thumbnail.setText(self.tr("缩略图抽取失败（不影响导入与处理）"))
            return
        scaled = pixmap.scaled(
            self._thumbnail.width() or 480, 220,
            Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
        )
        self._thumbnail.setPixmap(scaled)
        self._thumbnail.setMinimumHeight(min(scaled.height() + 8, 228))
        # 清理临时文件（延迟 2 秒，避免句柄未释放）
        from PySide6.QtCore import QTimer

        QTimer.singleShot(2000, lambda: Path(image_path).unlink(missing_ok=True))
