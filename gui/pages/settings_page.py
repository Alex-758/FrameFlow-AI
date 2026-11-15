"""设置页：全部设置项真实读写并持久化；环境自检为真实检测结果。"""
from __future__ import annotations

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from gui.styles.theme import THEME_DISPLAY
from utils.file_utils import ensure_dir, resolve_configured_dir
from utils.file_utils import default_models_dir, default_output_dir, default_temp_dir

_LOG_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR"]


class SettingsPage(QWidget):
    def __init__(self, app_context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = app_context

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(16, 16, 16, 16)
        root_layout.setSpacing(12)

        # ---------- 界面与语言 ----------
        appearance_group = QGroupBox(self.tr("界面与语言"))
        appearance_form = QFormLayout(appearance_group)
        appearance_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.language_combo = QComboBox()
        self.language_combo.addItem("中文（简体）", "zh-CN")
        self.language_combo.setToolTip(self.tr("界面文案已内建 tr() 翻译框架，后续版本可扩展语言"))
        self.theme_combo = QComboBox()
        for key, display in THEME_DISPLAY.items():
            self.theme_combo.addItem(display, key)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)

        appearance_form.addRow(self.tr("软件语言"), self.language_combo)
        appearance_form.addRow(self.tr("界面主题"), self.theme_combo)
        root_layout.addWidget(appearance_group)

        # ---------- 输出默认 ----------
        output_group = QGroupBox(self.tr("输出默认设置"))
        output_form = QFormLayout(output_group)
        output_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setPlaceholderText(self.tr("留空则使用项目 output 目录"))
        output_browse = QPushButton(self.tr("浏览…"))
        output_browse.clicked.connect(self._browse_output_dir)
        output_dir_row = QWidget()
        output_dir_layout = QVBoxLayout(output_dir_row)
        output_dir_layout.setContentsMargins(0, 0, 0, 0)
        output_dir_layout.setSpacing(4)
        output_dir_layout.addWidget(self.output_dir_edit)
        output_dir_layout.addWidget(output_browse)
        self.output_dir_edit.editingFinished.connect(self._save_output_dir)

        self.output_name_edit = QLineEdit()
        self.output_name_edit.editingFinished.connect(self._save_output_name)

        self.format_combo = QComboBox()
        self.format_combo.addItems(["mp4", "mkv"])
        self.format_combo.currentTextChanged.connect(
            lambda text: self._ctx.settings.set("output.format", text)
        )

        self.codec_combo = QComboBox()
        self.codec_combo.addItem("H.264（libx264）", "libx264")
        self.codec_combo.addItem("H.265 / HEVC（libx265）", "libx265")
        self.codec_combo.activated.connect(
            lambda _i: self._ctx.settings.set("output.codec", self.codec_combo.currentData())
        )

        self.crf_spin = QSpinBox()
        self.crf_spin.setRange(0, 51)
        self.crf_spin.valueChanged.connect(
            lambda value: self._ctx.settings.set("output.quality_crf", value)
        )

        output_form.addRow(self.tr("默认输出目录"), output_dir_row)
        output_form.addRow(self.tr("默认输出文件名"), self.output_name_edit)
        output_form.addRow(self.tr("默认输出格式"), self.format_combo)
        output_form.addRow(self.tr("默认视频编码"), self.codec_combo)
        output_form.addRow(self.tr("默认质量（CRF）"), self.crf_spin)
        root_layout.addWidget(output_group)

        # ---------- 模型与 AI ----------
        ai_group = QGroupBox(self.tr("模型与 AI"))
        ai_form = QFormLayout(ai_group)
        ai_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.models_dir_edit = QLineEdit()
        self.models_dir_edit.setPlaceholderText(
            self.tr(f"留空则使用默认：{default_models_dir()}")
        )
        models_browse = QPushButton(self.tr("浏览…"))
        models_browse.clicked.connect(self._browse_models_dir)
        models_row = QWidget()
        models_layout = QVBoxLayout(models_row)
        models_layout.setContentsMargins(0, 0, 0, 0)
        models_layout.setSpacing(4)
        models_layout.addWidget(self.models_dir_edit)
        models_layout.addWidget(models_browse)
        self.models_dir_edit.editingFinished.connect(self._save_models_dir)

        self.gpu_combo = QComboBox()
        self.gpu_combo.addItem(self.tr("自动（检测 NVIDIA GPU）"), "auto")
        self.gpu_combo.setEnabled(False)
        self.gpu_combo.setToolTip(self.tr("GPU 设备列表将在阶段 4（资源监控）提供"))

        self.vram_combo = QComboBox()
        self.vram_combo.addItem(self.tr("保守（默认，适配 4GB 显存）"), "conservative")
        self.vram_combo.setEnabled(False)
        self.vram_combo.setToolTip(self.tr("显存策略与动态批次将在阶段 5 随 AI 引擎启用"))

        ai_form.addRow(self.tr("模型目录"), models_row)
        ai_form.addRow(self.tr("GPU 设备"), self.gpu_combo)
        ai_form.addRow(self.tr("显存使用策略"), self.vram_combo)
        root_layout.addWidget(ai_group)

        # ---------- 日志与临时文件 ----------
        log_group = QGroupBox(self.tr("日志与临时文件"))
        log_form = QFormLayout(log_group)
        log_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.log_level_combo = QComboBox()
        self.log_level_combo.addItems(_LOG_LEVELS)
        self.log_level_combo.currentTextChanged.connect(
            lambda level: self._ctx.settings.set("log.level", level)
        )
        open_logs_btn = QPushButton(self.tr("打开日志文件夹"))
        open_logs_btn.clicked.connect(self._open_logs_dir)

        self.temp_dir_edit = QLineEdit()
        self.temp_dir_edit.setPlaceholderText(self.tr(f"留空则使用默认：{default_temp_dir()}"))
        temp_browse = QPushButton(self.tr("浏览…"))
        temp_browse.clicked.connect(self._browse_temp_dir)
        temp_row = QWidget()
        temp_layout = QVBoxLayout(temp_row)
        temp_layout.setContentsMargins(0, 0, 0, 0)
        temp_layout.setSpacing(4)
        temp_layout.addWidget(self.temp_dir_edit)
        temp_layout.addWidget(temp_browse)
        self.temp_dir_edit.editingFinished.connect(self._save_temp_dir)

        self.auto_clean_check = QCheckBox(self.tr("任务结束后自动清理临时文件"))
        self.auto_clean_check.toggled.connect(
            lambda checked: self._ctx.settings.set("task.auto_clean_temp", checked)
        )

        log_form.addRow(self.tr("日志等级"), self.log_level_combo)
        log_form.addRow("", open_logs_btn)
        log_form.addRow(self.tr("临时文件目录"), temp_row)
        log_form.addRow("", self.auto_clean_check)
        root_layout.addWidget(log_group)

        # ---------- 环境自检 ----------
        env_group = QGroupBox(self.tr("环境自检（真实检测结果）"))
        env_layout = QVBoxLayout(env_group)
        env_form = QFormLayout()
        env_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.ffmpeg_label = QLabel(self.tr("未检测"))
        self.ffprobe_label = QLabel(self.tr("未检测"))
        self.version_label = QLabel(self.tr("未检测"))
        env_form.addRow(self.tr("FFmpeg"), self.ffmpeg_label)
        env_form.addRow(self.tr("FFprobe"), self.ffprobe_label)
        env_form.addRow(self.tr("FFmpeg 版本"), self.version_label)
        env_layout.addLayout(env_form)

        env_buttons = QHBoxLayout()
        self.check_btn = QPushButton(self.tr("立即检测"))
        self.check_btn.setObjectName("primary")
        self.check_btn.clicked.connect(lambda: self._run_env_check(refresh=True))
        env_buttons.addWidget(self.check_btn)
        env_buttons.addStretch(1)
        env_layout.addLayout(env_buttons)

        self.env_hint = QLabel(
            self.tr(
                "视频处理（阶段 2 起）需要 FFmpeg。检测顺序：设置中的自定义路径 → 系统 PATH → "
                "项目 bin\\ffmpeg 目录。未检测到时，可下载 Windows x64 构建并解压到项目 bin\\ffmpeg。"
            )
        )
        self.env_hint.setObjectName("sectionHint")
        self.env_hint.setWordWrap(True)
        env_layout.addWidget(self.env_hint)
        root_layout.addWidget(env_group)

        root_layout.addStretch(1)
        self.refresh()

    # ---- 刷新（页面切换时调用，读取最新持久化值）----
    def refresh(self) -> None:
        s = self._ctx.settings
        theme_index = self.theme_combo.findData(self._ctx.theme)
        if theme_index >= 0:
            self.theme_combo.blockSignals(True)
            self.theme_combo.setCurrentIndex(theme_index)
            self.theme_combo.blockSignals(False)

        self.output_dir_edit.setText(s.get_str("output.directory"))
        self.output_name_edit.setText(s.get_str("output.filename") or "enhanced")
        format_index = self.format_combo.findText(s.get_str("output.format", "mp4"))
        self.format_combo.setCurrentIndex(max(format_index, 0))
        codec = s.get_str("output.codec", "libx264")
        for i in range(self.codec_combo.count()):
            if self.codec_combo.itemData(i) == codec:
                self.codec_combo.setCurrentIndex(i)
                break
        self.crf_spin.blockSignals(True)
        self.crf_spin.setValue(s.get_int("output.quality_crf", 18))
        self.crf_spin.blockSignals(False)

        self.models_dir_edit.setText(s.get_str("models.directory"))
        self.temp_dir_edit.setText(s.get_str("task.temp_directory"))
        level_index = self.log_level_combo.findText(s.get_str("log.level", "INFO"))
        self.log_level_combo.setCurrentIndex(max(level_index, 0))
        self.auto_clean_check.blockSignals(True)
        self.auto_clean_check.setChecked(s.get_bool("task.auto_clean_temp", True))
        self.auto_clean_check.blockSignals(False)

        self._run_env_check(refresh=False)

    # ---- 动作 ----
    def _on_theme_changed(self, index: int) -> None:
        theme = self.theme_combo.itemData(index)
        if theme:
            self._ctx.apply_theme(theme)

    def _browse_output_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, self.tr("选择默认输出目录"),
            self.output_dir_edit.text() or str(default_output_dir()),
        )
        if chosen:
            self.output_dir_edit.setText(chosen)
            self._save_output_dir()

    def _save_output_dir(self) -> None:
        self._ctx.settings.set("output.directory", self.output_dir_edit.text().strip())

    def _save_output_name(self) -> None:
        self._ctx.settings.set("output.filename", self.output_name_edit.text().strip() or "enhanced")

    def _browse_models_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, self.tr("选择模型目录"),
            self.models_dir_edit.text() or str(default_models_dir()),
        )
        if chosen:
            self.models_dir_edit.setText(chosen)
            self._save_models_dir()

    def _save_models_dir(self) -> None:
        self._ctx.settings.set("models.directory", self.models_dir_edit.text().strip())

    def _browse_temp_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, self.tr("选择临时文件目录"),
            self.temp_dir_edit.text() or str(default_temp_dir()),
        )
        if chosen:
            self.temp_dir_edit.setText(chosen)
            self._save_temp_dir()

    def _save_temp_dir(self) -> None:
        self._ctx.settings.set("task.temp_directory", self.temp_dir_edit.text().strip())

    def _open_logs_dir(self) -> None:
        from utils.logger import setup_logging

        logs_dir = setup_logging().parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(ensure_dir(logs_dir))))

    def _run_env_check(self, *, refresh: bool) -> None:
        env = self._ctx.core.ffmpeg_environment(refresh=refresh)
        self.ffmpeg_label.setText(env.get("ffmpeg") or self.tr("未找到"))
        self.ffprobe_label.setText(env.get("ffprobe") or self.tr("未找到"))
        version = env.get("ffmpeg_version")
        self.version_label.setText(version or self.tr("—"))

        resolved = resolve_configured_dir(
            self._ctx.settings.get_str("ffmpeg.custom_path"), None
        ) if self._ctx.settings.get_str("ffmpeg.custom_path") else None
        _ = resolved  # 自定义路径在 check_environment 内部已生效，此处仅保留扩展位
