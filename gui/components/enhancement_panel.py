"""画质增强参数面板。

阶段 3 现状：直通验证引擎真实可用（管线自检）；AI 引擎随阶段 5 上线，
下拉项与真实规划一一对应并如实标注，绝不放假选项（规范 11/12）。
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QLabel,
    QSlider,
    QVBoxLayout,
    QWidget,
)

# (engine_id, 显示文本)：None = 尚未实现，置灰不可选
_ENGINE_ITEMS = [
    ("passthrough", "直通验证 · 无 AI 处理（管线自检，当前可用）"),
    (None, "通用超分 · Real-ESRGAN x4plus（待阶段 5）"),
    (None, "动漫超分 · realesr-animevideov3（待阶段 5）"),
    (None, "通用快速档 · realesr-general-x4v3（待阶段 5）"),
    (None, "社区超分 · 4x-UltraSharp（待阶段 5）"),
    (None, "视频插帧 · RIFE v4.26（待阶段 5）"),
    (None, "视频时序超分 · BasicVSR++（待阶段 5）"),
]

_AI_TIP = "该 AI 引擎将在阶段 5（AI 模型框架）实现后自动启用"


class EnhancementPanel(QWidget):
    engine_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        form = QFormLayout()
        form.setSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        # 处理模式（链式处理随阶段 5 引擎链启用）
        self.mode_combo = QComboBox()
        self.mode_combo.addItems([self.tr("单引擎处理（当前可用）"), self.tr("超分 + 插帧链（待阶段 5）")])
        self._disable_item(self.mode_combo, 1)

        # AI 模型 / 引擎选择
        self.engine_combo = QComboBox()
        for engine_id, text in _ENGINE_ITEMS:
            self.engine_combo.addItem(text, engine_id)
        self._disable_unavailable(self.engine_combo)
        self.engine_combo.currentIndexChanged.connect(lambda _: self.engine_changed.emit())

        self.enhance_slider = self._make_disabled_slider()
        self.denoise_slider = self._make_disabled_slider()
        self.sharpen_slider = self._make_disabled_slider()

        self.resolution_combo = QComboBox()
        self.resolution_combo.addItems([self.tr("保持源分辨率"), self.tr("2x 放大（待阶段 5）"), self.tr("4x 放大（待阶段 5）")])
        self.resolution_combo.setEnabled(False)
        self.resolution_combo.setToolTip(self.tr("直通模式保持源分辨率；放大倍率随 AI 引擎上线启用"))

        form.addRow(self.tr("处理模式"), self.mode_combo)
        form.addRow(self.tr("处理引擎"), self.engine_combo)
        form.addRow(self.tr("增强强度"), self.enhance_slider)
        form.addRow(self.tr("去噪强度"), self.denoise_slider)
        form.addRow(self.tr("锐化强度"), self.sharpen_slider)
        form.addRow(self.tr("输出分辨率"), self.resolution_combo)

        note = QLabel(
            self.tr(
                "当前可选“直通验证”：真实走完 解码 → 逐帧处理 → 编码 → 音频合并 全链路，"
                "但不对画面做任何增强（输出元数据会如实标注）。AI 引擎上线后此下拉自动解锁。"
            )
        )
        note.setObjectName("sectionHint")
        note.setWordWrap(True)

        layout.addLayout(form)
        layout.addWidget(note)

    # ---- 公共接口 ----
    def selected_engine_id(self) -> str | None:
        """当前选中的引擎 ID；未实现项返回 None。"""
        return self.engine_combo.currentData()

    def is_chain_mode(self) -> bool:
        return self.mode_combo.currentIndex() != 0

    def _disable_unavailable(self, combo: QComboBox) -> None:
        for index in range(combo.count()):
            if combo.itemData(index) is None:
                self._disable_item(combo, index)

    @staticmethod
    def _disable_item(combo: QComboBox, index: int) -> None:
        """QComboBox 默认模型是 QStandardItemModel，直接改条目 flags 最可靠。"""
        model = combo.model()
        item = model.item(index)
        if item is not None:
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)

    @staticmethod
    def _make_disabled_slider() -> QSlider:
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, 100)
        slider.setValue(50)
        slider.setEnabled(False)
        slider.setToolTip("随 AI 引擎上线启用（阶段 5）")
        return slider
