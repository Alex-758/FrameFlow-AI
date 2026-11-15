"""视频预览播放器（阶段 2 真实实现）。

QMediaPlayer（Qt 6 Windows 默认 FFmpeg 后端）+ 完整控制：
播放/暂停 · 时间轴拖动 · 音量/静音 · 全屏。错误如实显示（如系统缺解码器）。
"""
from __future__ import annotations

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from core.video_info import VideoInfo, format_duration


class _FullscreenDialog(QDialog):
    """全屏预览：临时把播放器画面切到本对话框，关闭后切回内嵌画面。"""

    def __init__(self, player: QMediaPlayer, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("全屏预览（Esc 关闭）")
        self._video = QVideoWidget(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._video)
        self.setModal(True)
        screen = self.screen() or parent.screen() if parent else None
        if screen is not None:
            self.resize(int(screen.geometry().width() * 0.9), int(screen.geometry().height() * 0.9))
        player.setVideoOutput(self._video)


class VideoPreview(QWidget):
    playback_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(220)

        self._player = QMediaPlayer(self)
        self._audio = QAudioOutput(self)
        self._player.setAudioOutput(self._audio)
        self._audio.setVolume(0.8)
        self._seeking = False

        video_area = QWidget()
        stack = QStackedLayout(video_area)
        stack.setStackingMode(QStackedLayout.StackingMode.StackAll)
        self._video_widget = QVideoWidget()
        self._video_widget.setMinimumHeight(200)
        self._player.setVideoOutput(self._video_widget)
        self._placeholder = QLabel(
            self.tr("尚未导入视频\n导入后在此预览（播放 / 时间轴 / 音量 / 全屏）")
        )
        self._placeholder.setObjectName("placeholder")
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._placeholder.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        stack.addWidget(self._video_widget)
        stack.addWidget(self._placeholder)
        stack.setCurrentWidget(self._video_widget)
        self._stack = stack

        # 控制条
        self._play_button = QPushButton(self.tr("▶ 播放"))
        self._play_button.setObjectName("primary")
        self._play_button.setEnabled(False)
        self._play_button.setFixedWidth(96)
        self._play_button.clicked.connect(self._toggle_play)

        self._time_label = QLabel("00:00 / 00:00")
        self._time_label.setObjectName("muted")

        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(0, 0)
        self._slider.setEnabled(False)
        self._slider.sliderPressed.connect(lambda: setattr(self, "_seeking", True))
        self._slider.sliderReleased.connect(self._on_slider_released)
        self._slider.sliderMoved.connect(self._on_slider_moved)

        self._mute_button = QPushButton(self.tr("🔊"))
        self._mute_button.setFixedWidth(36)
        self._mute_button.setToolTip(self.tr("静音切换"))
        self._mute_button.setCheckable(True)
        self._mute_button.toggled.connect(self._on_mute_toggled)

        self._volume_slider = QSlider(Qt.Orientation.Horizontal)
        self._volume_slider.setRange(0, 100)
        self._volume_slider.setValue(80)
        self._volume_slider.setFixedWidth(90)
        self._volume_slider.setToolTip(self.tr("音量"))
        self._volume_slider.valueChanged.connect(
            lambda v: self._audio.setVolume(v / 100)
        )

        self._fullscreen_button = QPushButton(self.tr("全屏"))
        self._fullscreen_button.setEnabled(False)
        self._fullscreen_button.clicked.connect(self._open_fullscreen)

        controls = QHBoxLayout()
        controls.addWidget(self._play_button)
        controls.addWidget(self._time_label)
        controls.addWidget(self._slider, 1)
        controls.addWidget(self._mute_button)
        controls.addWidget(self._volume_slider)
        controls.addWidget(self._fullscreen_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(video_area, 1)
        layout.addLayout(controls)

        # 播放器信号
        self._player.positionChanged.connect(self._on_position_changed)
        self._player.durationChanged.connect(self._on_duration_changed)
        self._player.playbackStateChanged.connect(self._on_state_changed)
        self._player.errorOccurred.connect(self._on_media_error)

    # ---- 公共 ----
    def set_video(self, info: VideoInfo) -> None:
        self._player.stop()
        self._player.setSource(QUrl.fromLocalFile(str(info.path)))
        self._stack.setCurrentWidget(self._video_widget)
        for widget in (self._play_button, self._slider, self._fullscreen_button):
            widget.setEnabled(True)
        self._player.play()

    def stop_and_release(self) -> None:
        """彻底停播并释放媒体句柄（窗口关闭时调用，避免占用源文件）。"""
        self._player.stop()
        self._player.setSource(QUrl())

    def clear(self) -> None:
        self._player.stop()
        self._player.setSource(QUrl())
        self._stack.setCurrentWidget(self._video_widget)
        self._placeholder.setText(self.tr("尚未导入视频\n导入后在此预览（播放 / 时间轴 / 音量 / 全屏）"))
        for widget in (self._play_button, self._slider, self._fullscreen_button):
            widget.setEnabled(False)
        self._slider.setRange(0, 0)
        self._time_label.setText("00:00 / 00:00")
        self._play_button.setText(self.tr("▶ 播放"))

    # ---- 内部 ----
    def _toggle_play(self) -> None:
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.pause()
        else:
            self._player.play()

    def _on_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self._play_button.setText(self.tr("⏸ 暂停"))
        else:
            self._play_button.setText(self.tr("▶ 播放"))

    def _on_duration_changed(self, duration_ms: int) -> None:
        self._slider.blockSignals(True)
        self._slider.setRange(0, max(duration_ms, 0))
        self._slider.blockSignals(False)

    def _on_position_changed(self, position_ms: int) -> None:
        if not self._seeking:
            self._slider.blockSignals(True)
            self._slider.setValue(position_ms)
            self._slider.blockSignals(False)
        self._time_label.setText(
            f"{format_duration(position_ms / 1000)} / "
            f"{format_duration(self._player.duration() / 1000)}"
        )

    def _on_slider_moved(self, value: int) -> None:
        self._time_label.setText(
            f"{format_duration(value / 1000)} / {format_duration(self._player.duration() / 1000)}"
        )

    def _on_slider_released(self) -> None:
        self._seeking = False
        self._player.setPosition(self._slider.value())

    def _on_mute_toggled(self, muted: bool) -> None:
        self._audio.setMuted(muted)
        self._mute_button.setText(self.tr("🔇") if muted else self.tr("🔊"))

    def _open_fullscreen(self) -> None:
        dialog = _FullscreenDialog(self._player, self)
        dialog.finished.connect(lambda: self._player.setVideoOutput(self._video_widget))
        dialog.show()

    def _on_media_error(self, error, error_string: str) -> None:
        self._placeholder.setText(
            self.tr(f"预览播放出错：{error_string or '未知错误'}\n（系统可能缺少对应解码器，不影响处理功能）")
        )
        self._stack.setCurrentWidget(self._placeholder)
