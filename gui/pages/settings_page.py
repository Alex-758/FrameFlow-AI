"""设置页：全部设置项真实读写并持久化；环境自检为真实检测结果。

布局要点：整页 QScrollArea 包裹（内容超出窗口高度时不再被压扁）；
目录行统一“输入框 + 浏览按钮”水平排列；表单行最小高度保证呼吸感。
"""
from __future__ import annotations

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from gui.styles.theme import THEME_DISPLAY
from utils.file_utils import (
    default_models_dir,
    default_output_dir,
    default_temp_dir,
    ensure_dir,
)

_LOG_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR"]

_BROWSE_WIDTH = 88


def _dir_row(edit: QLineEdit, browse: QPushButton) -> QWidget:
    """输入框（弹性宽度）+ 浏览按钮（固定宽）水平一行。"""
    row = QFrame()
    row.setObjectName("dirRow")
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    edit.setMinimumHeight(30)
    browse.setFixedWidth(_BROWSE_WIDTH)
    browse.setMinimumHeight(30)
    layout.addWidget(edit, 1)
    layout.addWidget(browse, 0)
    return row


def _make_form(group: QGroupBox) -> QFormLayout:
    form = QFormLayout(group)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
    form.setHorizontalSpacing(14)
    form.setVerticalSpacing(10)
    return form


class SettingsPage(QWidget):
    def __init__(self, app_context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = app_context

        page_layout = QVBoxLayout(self)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)

        # 整页滚动容器：内容再高也不会被压缩坍塌
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        inner = QWidget()
        root_layout = QVBoxLayout(inner)
        root_layout.setContentsMargins(20, 16, 20, 16)
        root_layout.setSpacing(14)

        # ---------- 界面与语言 ----------
        appearance_group = QGroupBox(self.tr("界面与语言"))
        appearance_form = _make_form(appearance_group)

        self.language_combo = QComboBox()
        self.language_combo.addItem("中文（简体）", "zh-CN")
        self.language_combo.setMinimumHeight(30)
        self.language_combo.setToolTip(self.tr("界面文案已内建 tr() 翻译框架，后续版本可扩展语言"))
        self.theme_combo = QComboBox()
        self.theme_combo.setMinimumHeight(30)
        for key, display in THEME_DISPLAY.items():
            self.theme_combo.addItem(display, key)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)

        appearance_form.addRow(self.tr("软件语言"), self.language_combo)
        appearance_form.addRow(self.tr("界面主题"), self.theme_combo)
        root_layout.addWidget(appearance_group)

        # ---------- 输出默认 ----------
        output_group = QGroupBox(self.tr("输出默认设置"))
        output_form = _make_form(output_group)

        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setPlaceholderText(self.tr("留空则使用项目 output 目录"))
        output_browse = QPushButton(self.tr("浏览…"))
        output_browse.clicked.connect(self._browse_output_dir)
        self.output_dir_edit.editingFinished.connect(self._save_output_dir)
        output_form.addRow(self.tr("默认输出目录"), _dir_row(self.output_dir_edit, output_browse))

        self.output_name_edit = QLineEdit()
        self.output_name_edit.setMinimumHeight(30)
        self.output_name_edit.editingFinished.connect(self._save_output_name)
        output_form.addRow(self.tr("默认输出文件名"), self.output_name_edit)

        self.format_combo = QComboBox()
        self.format_combo.setMinimumHeight(30)
        self.format_combo.addItems(["mp4", "mkv"])
        self.format_combo.currentTextChanged.connect(
            lambda text: self._ctx.settings.set("output.format", text)
        )

        self.codec_combo = QComboBox()
        self.codec_combo.setMinimumHeight(30)
        self.codec_combo.addItem("H.264（libx264）", "libx264")
        self.codec_combo.addItem("H.265 / HEVC（libx265）", "libx265")
        self.codec_combo.activated.connect(
            lambda _i: self._ctx.settings.set("output.codec", self.codec_combo.currentData())
        )

        self.crf_spin = QSpinBox()
        self.crf_spin.setMinimumHeight(30)
        self.crf_spin.setRange(0, 51)
        self.crf_spin.valueChanged.connect(
            lambda value: self._ctx.settings.set("output.quality_crf", value)
        )

        output_form.addRow(self.tr("默认输出格式"), self.format_combo)
        output_form.addRow(self.tr("默认视频编码"), self.codec_combo)
        output_form.addRow(self.tr("默认质量（CRF）"), self.crf_spin)
        root_layout.addWidget(output_group)

        # ---------- 模型与 AI ----------
        ai_group = QGroupBox(self.tr("模型与 AI"))
        ai_form = _make_form(ai_group)

        self.models_dir_edit = QLineEdit()
        self.models_dir_edit.setMinimumHeight(30)
        self.models_dir_edit.setPlaceholderText(
            self.tr(f"留空则使用默认：{default_models_dir()}")
        )
        models_browse = QPushButton(self.tr("浏览…"))
        models_browse.clicked.connect(self._browse_models_dir)
        self.models_dir_edit.editingFinished.connect(self._save_models_dir)
        ai_form.addRow(self.tr("模型目录"), _dir_row(self.models_dir_edit, models_browse))

        self.gpu_combo = QComboBox()
        self.gpu_combo.setMinimumHeight(30)
        self.gpu_combo.addItem(self.tr("自动（检测 NVIDIA GPU）"), "auto")
        self.gpu_combo.setEnabled(False)
        self.gpu_combo.setToolTip(self.tr("多 GPU 选择将在后续版本提供；当前自动使用第一块 NVIDIA GPU"))

        self.vram_combo = QComboBox()
        self.vram_combo.setMinimumHeight(30)
        self.vram_combo.addItem(self.tr("保守（默认，适配 4GB 显存）"), "conservative")
        self.vram_combo.setEnabled(False)
        self.vram_combo.setToolTip(self.tr("显存策略与动态批次随 AI 引擎启用后开放调节"))

        ai_form.addRow(self.tr("GPU 设备"), self.gpu_combo)
        ai_form.addRow(self.tr("显存使用策略"), self.vram_combo)
        root_layout.addWidget(ai_group)

        # ---------- 日志与临时文件 ----------
        log_group = QGroupBox(self.tr("日志与临时文件"))
        log_form = _make_form(log_group)

        self.log_level_combo = QComboBox()
        self.log_level_combo.setMinimumHeight(30)
        self.log_level_combo.addItems(_LOG_LEVELS)
        self.log_level_combo.currentTextChanged.connect(self._on_log_level_changed)
        log_form.addRow(self.tr("日志等级"), self.log_level_combo)

        open_logs_btn = QPushButton(self.tr("打开日志文件夹"))
        open_logs_btn.setMinimumHeight(30)
        open_logs_btn.clicked.connect(self._open_logs_dir)
        logs_hint = QLabel(self.tr("日志写入项目 logs 目录（打包后为 EXE 同目录）"))
        logs_hint.setObjectName("muted")
        logs_row = QHBoxLayout()
        logs_row.addWidget(open_logs_btn, 0)
        logs_row.addWidget(logs_hint, 1)
        logs_row_widget = QWidget()
        logs_row_widget.setLayout(logs_row)
        log_form.addRow(self.tr("日志文件"), logs_row_widget)

        self.temp_dir_edit = QLineEdit()
        self.temp_dir_edit.setMinimumHeight(30)
        self.temp_dir_edit.setPlaceholderText(self.tr(f"留空则使用默认：{default_temp_dir()}"))
        temp_browse = QPushButton(self.tr("浏览…"))
        temp_browse.clicked.connect(self._browse_temp_dir)
        self.temp_dir_edit.editingFinished.connect(self._save_temp_dir)
        log_form.addRow(self.tr("临时文件目录"), _dir_row(self.temp_dir_edit, temp_browse))

        self.auto_clean_check = QCheckBox(self.tr("任务结束后自动清理临时文件"))
        self.auto_clean_check.toggled.connect(
            lambda checked: self._ctx.settings.set("task.auto_clean_temp", checked)
        )
        log_form.addRow("", self.auto_clean_check)
        root_layout.addWidget(log_group)

        # ---------- FFmpeg 环境（原“环境自检”，含自定义路径）----------
        env_group = QGroupBox(self.tr("FFmpeg 环境"))
        env_form = _make_form(env_group)

        self.ffmpeg_custom_edit = QLineEdit()
        self.ffmpeg_custom_edit.setMinimumHeight(30)
        self.ffmpeg_custom_edit.setPlaceholderText(self.tr("留空则按默认顺序查找；填 ffmpeg.exe 所在目录"))
        ffmpeg_browse = QPushButton(self.tr("浏览…"))
        ffmpeg_browse.clicked.connect(self._browse_ffmpeg_dir)
        self.ffmpeg_custom_edit.editingFinished.connect(self._save_ffmpeg_custom)
        env_form.addRow(self.tr("自定义路径"), _dir_row(self.ffmpeg_custom_edit, ffmpeg_browse))

        self.ffmpeg_label = QLabel(self.tr("未检测"))
        self.ffmpeg_label.setWordWrap(False)
        self.ffprobe_label = QLabel(self.tr("未检测"))
        self.version_label = QLabel(self.tr("未检测"))
        env_form.addRow(self.tr("FFmpeg"), self.ffmpeg_label)
        env_form.addRow(self.tr("FFprobe"), self.ffprobe_label)
        env_form.addRow(self.tr("FFmpeg 版本"), self.version_label)

        env_actions = QHBoxLayout()
        self.check_btn = QPushButton(self.tr("立即检测"))
        self.check_btn.setObjectName("primary")
        self.check_btn.setMinimumHeight(30)
        self.check_btn.clicked.connect(lambda: self._run_env_check(refresh=True))
        env_actions.addWidget(self.check_btn)
        env_actions.addStretch(1)
        env_actions_widget = QWidget()
        env_actions_widget.setLayout(env_actions)
        env_form.addRow("", env_actions_widget)

        self.env_hint = QLabel(
            self.tr(
                "检测顺序：自定义路径 → 系统 PATH → 项目 bin\\ffmpeg 目录（打包后为 EXE 同目录）。"
                "未检测到时可下载 Windows x64 构建并解压到该目录。"
            )
        )
        self.env_hint.setObjectName("sectionHint")
        self.env_hint.setWordWrap(True)
        env_form.addRow("", self.env_hint)
        root_layout.addWidget(env_group)

        root_layout.addStretch(1)
        scroll.setWidget(inner)
        page_layout.addWidget(scroll)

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
        self.ffmpeg_custom_edit.setText(s.get_str("ffmpeg.custom_path"))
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

    def _on_log_level_changed(self, level: str) -> None:
        self._ctx.settings.set("log.level", level)
        from utils.logger import set_log_level

        set_log_level(level)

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

    def _browse_ffmpeg_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, self.tr("选择 FFmpeg 所在目录"),
            self.ffmpeg_custom_edit.text() or "",
        )
        if chosen:
            self.ffmpeg_custom_edit.setText(chosen)
            self._save_ffmpeg_custom()
            self._run_env_check(refresh=True)

    def _save_ffmpeg_custom(self) -> None:
        value = self.ffmpeg_custom_edit.text().strip()
        self._ctx.settings.set("ffmpeg.custom_path", value)
        self._run_env_check(refresh=True)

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
