"""输出设置面板（阶段 1 起真实可用：所有选项持久化；阶段 3 增加输出路径构建）。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.video_info import VideoInfo
from utils.file_utils import safe_filename


class OutputPanel(QWidget):
    def __init__(self, app_context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = app_context
        settings = app_context.settings

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        form = QFormLayout()
        form.setSpacing(8)

        # 输出目录（真实持久化）：输入框 + 浏览按钮水平一行
        self.dir_edit = QLineEdit(settings.get_str("output.directory"))
        self.dir_edit.setPlaceholderText(self.tr("留空则使用项目 output 目录"))
        self.dir_edit.setMinimumHeight(30)
        browse_btn = QPushButton(self.tr("浏览…"))
        browse_btn.setFixedWidth(88)
        browse_btn.setMinimumHeight(30)
        browse_btn.clicked.connect(self._browse_dir)
        dir_row = QWidget()
        dir_layout = QHBoxLayout(dir_row)
        dir_layout.setContentsMargins(0, 0, 0, 0)
        dir_layout.setSpacing(8)
        dir_layout.addWidget(self.dir_edit, 1)
        dir_layout.addWidget(browse_btn, 0)
        self.dir_edit.editingFinished.connect(self._save_dir)

        # 输出文件名
        self.name_edit = QLineEdit(settings.get_str("output.filename") or "enhanced")
        self.name_edit.editingFinished.connect(self._save_name)

        # 格式 / 编码
        self.format_combo = QComboBox()
        self.format_combo.addItems(["mp4", "mkv"])
        current_format = settings.get_str("output.format", "mp4")
        if (idx := self.format_combo.findText(current_format)) >= 0:
            self.format_combo.setCurrentIndex(idx)
        self.format_combo.currentTextChanged.connect(self._save_format)

        self.codec_combo = QComboBox()
        self.codec_combo.addItem("H.264（兼容性最好）", "libx264")
        self.codec_combo.addItem("H.265 / HEVC（体积更小）", "libx265")
        current_codec = settings.get_str("output.codec", "libx264")
        for i in range(self.codec_combo.count()):
            if self.codec_combo.itemData(i) == current_codec:
                self.codec_combo.setCurrentIndex(i)
                break
        self.codec_combo.activated.connect(self._save_codec)

        # 质量（CRF）
        self.crf_spin = QSpinBox()
        self.crf_spin.setRange(0, 51)
        self.crf_spin.setValue(settings.get_int("output.quality_crf", 18))
        self.crf_spin.setToolTip(self.tr("数值越小画质越高、文件越大；18 为高质量默认值"))
        self.crf_spin.valueChanged.connect(self._save_crf)

        # 音频 / 覆盖
        self.audio_check = QCheckBox(self.tr("保留原视频音频"))
        self.audio_check.setChecked(settings.get_bool("output.audio_keep", True))
        self.audio_check.toggled.connect(self._save_audio)

        self.overwrite_check = QCheckBox(self.tr("覆盖已有输出文件"))
        self.overwrite_check.setChecked(settings.get_bool("output.overwrite", False))
        self.overwrite_check.toggled.connect(self._save_overwrite)

        form.addRow(self.tr("输出目录"), dir_row)
        form.addRow(self.tr("输出文件名"), self.name_edit)
        form.addRow(self.tr("输出格式"), self.format_combo)
        form.addRow(self.tr("视频编码"), self.codec_combo)
        form.addRow(self.tr("质量（CRF）"), self.crf_spin)
        form.addRow("", self.audio_check)
        form.addRow("", self.overwrite_check)

        self.size_label = QLabel(self.tr("预计输出大小：—（阶段 3 处理流水线提供估算）"))
        self.size_label.setObjectName("muted")

        layout.addLayout(form)
        layout.addWidget(self.size_label)

    # ---- 输出路径构建（阶段 3 任务提交用）----
    def build_output_path(self, source_path, scale_hint: int | None = None) -> Path:
        """根据当前设置构建输出路径：<源文件名>_<模板>[倍率].<格式>。"""
        directory = self.dir_edit.text().strip() or str(self._ctx.output_dir)
        suffix_tag = f"_x{scale_hint}" if scale_hint and scale_hint > 1 else ""
        base = (
            f"{safe_filename(source_path.stem)}_"
            f"{safe_filename(self.name_edit.text().strip() or 'enhanced')}{suffix_tag}"
        )
        return Path(directory) / f"{base}.{self.format_combo.currentText()}"

    def set_estimate(self, text: str) -> None:
        self.size_label.setText(text)

    def reset_estimate(self) -> None:
        self.size_label.setText(self.tr("预计输出大小：将在任务启动时按源码率估算"))

    # ---- 刷新（页面切换时重读持久化值，避免与设置页双入口不同步）----
    def refresh_from_settings(self) -> None:
        s = self._ctx.settings
        self.dir_edit.setText(s.get_str("output.directory"))
        self.name_edit.setText(s.get_str("output.filename") or "enhanced")
        format_index = self.format_combo.findText(s.get_str("output.format", "mp4"))
        if format_index >= 0:
            self.format_combo.blockSignals(True)
            self.format_combo.setCurrentIndex(format_index)
            self.format_combo.blockSignals(False)
        codec = s.get_str("output.codec", "libx264")
        for i in range(self.codec_combo.count()):
            if self.codec_combo.itemData(i) == codec:
                self.codec_combo.blockSignals(True)
                self.codec_combo.setCurrentIndex(i)
                self.codec_combo.blockSignals(False)
                break
        self.crf_spin.blockSignals(True)
        self.crf_spin.setValue(s.get_int("output.quality_crf", 18))
        self.crf_spin.blockSignals(False)
        self.audio_check.blockSignals(True)
        self.audio_check.setChecked(s.get_bool("output.audio_keep", True))
        self.audio_check.blockSignals(False)
        self.overwrite_check.blockSignals(True)
        self.overwrite_check.setChecked(s.get_bool("output.overwrite", False))
        self.overwrite_check.blockSignals(False)

    # ---- 保存动作（设置即改即存）----
    def _browse_dir(self) -> None:
        current = self.dir_edit.text() or str(self._ctx.output_dir)
        chosen = QFileDialog.getExistingDirectory(self, self.tr("选择输出目录"), current)
        if chosen:
            self.dir_edit.setText(chosen)
            self._save_dir()

    def _save_dir(self) -> None:
        self._ctx.settings.set("output.directory", self.dir_edit.text().strip())

    def _save_name(self) -> None:
        self._ctx.settings.set("output.filename", self.name_edit.text().strip() or "enhanced")

    def _save_format(self, text: str) -> None:
        self._ctx.settings.set("output.format", text)

    def _save_codec(self, _index: int) -> None:
        self._ctx.settings.set("output.codec", self.codec_combo.currentData())

    def _save_crf(self, value: int) -> None:
        self._ctx.settings.set("output.quality_crf", value)

    def _save_audio(self, checked: bool) -> None:
        self._ctx.settings.set("output.audio_keep", checked)

    def _save_overwrite(self, checked: bool) -> None:
        self._ctx.settings.set("output.overwrite", checked)
