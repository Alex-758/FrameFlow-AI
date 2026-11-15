"""画质增强参数面板：引擎选项按注册表 × 模型文件就绪状态动态生成。

真实原则：引擎已注册且模型权重就绪才可选；未就绪的如实标注原因。
控件联动：RIFE 显示插帧倍率；general-x4v3 显示降噪强度；直通保持源分辨率。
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


class EnhancementPanel(QWidget):
    engine_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        form = QFormLayout()
        form.setSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem(self.tr("单引擎处理（当前可用）"))
        self.mode_combo.addItem(self.tr("超分 + 插帧链（先超分后插帧，需两类引擎就绪）"))
        self.mode_combo.currentIndexChanged.connect(lambda _: self._sync_widgets())

        self.engine_combo = QComboBox()
        self.engine_combo.currentIndexChanged.connect(lambda _: self.engine_changed.emit())

        self.enhance_slider = self._make_disabled_slider()
        self.denoise_slider = QSlider(Qt.Orientation.Horizontal)
        self.denoise_slider.setRange(0, 100)
        self.denoise_slider.setValue(50)
        self.denoise_slider.setEnabled(False)
        self.denoise_slider.setToolTip(self.tr("general-x4v3 的降噪强度（0=保留原始纹理，100=最大降噪）"))
        self.sharpen_slider = self._make_disabled_slider()

        self.resolution_combo = QComboBox()
        self.resolution_combo.setEnabled(False)
        self.resolution_combo.setToolTip(self.tr("输出倍率（随所选引擎支持范围联动）"))

        self.rife_multiplier_combo = QComboBox()
        for m in (2, 3, 4, 5):
            self.rife_multiplier_combo.addItem(self.tr(f"×{m}（帧率 ×{m}）"), m)
        self.rife_multiplier_combo.setEnabled(False)
        self.rife_multiplier_combo.setToolTip(self.tr("插帧倍率：60fps→120fps 选 ×2；倍率越大伪影风险越高"))

        form.addRow(self.tr("处理模式"), self.mode_combo)
        form.addRow(self.tr("处理引擎"), self.engine_combo)
        form.addRow(self.tr("增强强度"), self.enhance_slider)
        form.addRow(self.tr("去噪强度"), self.denoise_slider)
        form.addRow(self.tr("锐化强度"), self.sharpen_slider)
        form.addRow(self.tr("输出分辨率"), self.resolution_combo)
        form.addRow(self.tr("插帧倍率"), self.rife_multiplier_combo)

        note = QLabel()
        note.setObjectName("sectionHint")
        note.setWordWrap(True)
        self._note = note

        layout.addLayout(form)
        layout.addWidget(note)

    # ---- 数据注入 ----
    def bind(self, app_context) -> None:
        self._ctx = app_context
        self.refresh_engines()

    def refresh_engines(self) -> None:
        if self._ctx is None:
            return
        registry = self._ctx.engine_registry
        manager = self._ctx.core.model_manager
        statuses = {s.id: s for s in manager.scan(self._ctx.models_dir)}

        self.engine_combo.blockSignals(True)
        self.engine_combo.clear()

        # 直通验证：始终可用
        self.engine_combo.addItem(self.tr("直通验证 · 无 AI 处理（管线自检，当前可用）"), "passthrough")

        self._items_ready = {"passthrough": True}
        for engine in registry.all_engines():
            if engine.engine_id == "passthrough":
                continue
            status = statuses.get(engine.engine_id)
            files_total = len(status.files) if status else 0
            files_ready = status.files_ready if status else 0
            ready = (
                status is not None
                and status.availability == "registry"
                and files_total > 0
                and files_ready == files_total
            )
            gpu_ok, gpu_msg = engine.validate_environment()
            label = engine.display_name
            if not gpu_ok:
                label += self.tr(f" — 不可用（{gpu_msg}）")
            elif not ready:
                label += self.tr(f" — 模型文件未就绪（{files_ready}/{files_total}）")
            self.engine_combo.addItem(label, engine.engine_id)
            item_index = self.engine_combo.count() - 1
            if not (ready and gpu_ok):
                self._disable_item(self.engine_combo, item_index)
            self._items_ready[engine.engine_id] = ready and gpu_ok

        # 恢复选择：优先第一个“就绪”的 AI 引擎，否则回落到直通
        restore_index = 0
        for index in range(1, self.engine_combo.count()):
            engine_id = self.engine_combo.itemData(index)
            if self._items_ready.get(engine_id):
                restore_index = index
                break
        self.engine_combo.setCurrentIndex(restore_index)
        self.engine_combo.blockSignals(False)

        chain_ready = self._chain_available()
        self.mode_combo.model().item(1).setEnabled(chain_ready)
        hint = self.tr(
            "“直通验证”真实走完 解码→逐帧处理→编码→音频合并 全链路但不做画质增强。"
            "AI 引擎由注册表×模型文件状态自动解锁；模型在“模型管理”页查看详情。"
        )
        self._note.setText(hint)
        self._sync_widgets()

    # ---- 状态查询 ----
    def selected_engine_id(self) -> str | None:
        return self.engine_combo.currentData()

    def selected_engine_id_for_chain(self) -> str | None:
        """链式模式：选中项必须是超分类引擎。"""
        engine_id = self.selected_engine_id()
        if engine_id and engine_id.startswith("realesrgan-"):
            return engine_id
        return None

    def is_chain_mode(self) -> bool:
        return self.mode_combo.currentIndex() == 1

    def current_multiplier(self) -> int:
        return int(self.rife_multiplier_combo.currentData() or 2)

    def current_scale(self) -> int | None:
        text = self.resolution_combo.currentText()
        for token in ("×2", "x2", "×3", "x3", "×4", "x4"):
            if text.startswith(token[:2]) and (token[1] in text):
                return int(token[1])
        return None

    def current_denoise(self) -> float | None:
        if not self.denoise_slider.isEnabled():
            return None
        return self.denoise_slider.value() / 100.0

    # ---- 内部 ----
    def _sync_widgets(self) -> None:
        engine_id = self.selected_engine_id()
        engine = self._ctx.engine_registry.get(engine_id) if engine_id else None
        scales = tuple(getattr(engine, "_supported_scales", ())) if engine else ()
        model_scale = getattr(engine, "default_scale", 1) if engine else 1

        # 分辨率：仅多倍率引擎开放
        self.resolution_combo.blockSignals(True)
        self.resolution_combo.clear()
        if engine is not None and engine.frame_mode == "1:1" and engine_id != "passthrough":
            for s in sorted(scales):
                mark = self.tr("（默认）") if s == model_scale else ""
                self.resolution_combo.addItem(self.tr(f"x{s}{mark}"), s)
            self.resolution_combo.setEnabled(len(scales) > 1)
            target_index = self.resolution_combo.findData(model_scale)
            self.resolution_combo.setCurrentIndex(max(target_index, 0))
        else:
            self.resolution_combo.addItem(self.tr("保持源分辨率"))
            self.resolution_combo.setEnabled(False)
        self.resolution_combo.blockSignals(False)

        # 降噪：仅 general-x4v3
        self.denoise_slider.setEnabled(engine_id == "realesrgan-general-x4v3")

        # 插帧倍率：仅 RIFE 或链式
        is_rife = engine_id == "rife-v4.26"
        self.rife_multiplier_combo.setEnabled(is_rife or self.is_chain_mode())

        self.engine_changed.emit()

    @staticmethod
    def _disable_item(combo: QComboBox, index: int) -> None:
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
        slider.setToolTip("预留参数：当前 AI 引擎不含此项，开放时会如实标注")
        return slider

    def _chain_available(self) -> bool:
        if self._ctx is None:
            return False
        registry = self._ctx.engine_registry
        sr_ready = any(
            eid.startswith("realesrgan-") and ready
            for eid, ready in self._items_ready.items()
        )
        return sr_ready and registry.is_available("rife-v4.26") and self._items_ready.get("rife-v4.26", False)
