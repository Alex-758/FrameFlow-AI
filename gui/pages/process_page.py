"""视频处理页：五分区布局（导入 / 预览 / 增强 / 输出 / 任务），阶段 3 全链路联动。"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QGridLayout,
    QGroupBox,
    QMessageBox,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.exceptions import FrameFlowError
from core.task_manager import TaskSpec, make_task_id
from core.video_info import VideoInfo
from gui.components.enhancement_panel import EnhancementPanel
from gui.components.output_panel import OutputPanel
from gui.components.task_panel import TaskPanel
from gui.components.video_import_card import VideoImportCard
from gui.components.video_preview import VideoPreview
from utils.file_utils import human_size
from utils.logger import get_logger

log = get_logger("frameflow.ui.process")


class ProcessPage(QWidget):
    def __init__(self, app_context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = app_context
        self._current_video: VideoInfo | None = None

        inner = QWidget()
        grid = QGridLayout(inner)
        grid.setContentsMargins(16, 16, 16, 16)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(4)

        import_group = QGroupBox(self.tr("① 视频导入"))
        import_layout = QVBoxLayout(import_group)
        self._import_card = VideoImportCard(app_context)
        import_layout.addWidget(self._import_card)

        preview_group = QGroupBox(self.tr("② 视频预览"))
        preview_layout = QVBoxLayout(preview_group)
        self._preview = VideoPreview()
        preview_layout.addWidget(self._preview)

        enhance_group = QGroupBox(self.tr("③ 画质增强设置"))
        enhance_layout = QVBoxLayout(enhance_group)
        self._enhance = EnhancementPanel()
        self._enhance.bind(app_context)
        enhance_layout.addWidget(self._enhance)

        output_group = QGroupBox(self.tr("④ 输出设置"))
        output_layout = QVBoxLayout(output_group)
        self._output_panel = OutputPanel(app_context)
        output_layout.addWidget(self._output_panel)

        task_group = QGroupBox(self.tr("⑤ 任务处理"))
        task_layout = QVBoxLayout(task_group)
        self._task_panel = TaskPanel(app_context)
        task_layout.addWidget(self._task_panel)

        grid.addWidget(import_group, 0, 0)
        grid.addWidget(preview_group, 0, 1)
        grid.addWidget(enhance_group, 1, 0)
        grid.addWidget(output_group, 1, 1)
        grid.addWidget(task_group, 2, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(2, 1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(inner)

        page_layout = QVBoxLayout(self)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.addWidget(scroll)

        # ---- 联动 ----
        self._import_card.video_selected.connect(self._on_video_selected)
        self._import_card.video_cleared.connect(self._on_video_cleared)
        self._enhance.engine_changed.connect(self._update_controls)
        self._enhance.mode_combo.currentIndexChanged.connect(self._update_controls)
        self._task_panel.start_requested.connect(self._start_task)
        self._task_panel.pause_requested.connect(self._ctx.task_manager.pause)
        self._task_panel.resume_requested.connect(self._ctx.task_manager.resume)
        self._task_panel.cancel_requested.connect(self._ctx.task_manager.cancel)
        self._ctx.task_manager.progress_updated.connect(self._on_progress)
        self._ctx.task_manager.state_changed.connect(self._on_state)
        self._ctx.task_manager.task_finished.connect(self._on_finished)

    # ---- 导入联动 ----
    def _on_video_selected(self, info: VideoInfo) -> None:
        self._current_video = info
        self._preview.set_video(info)
        self._task_panel.set_task_info(info.path.name)
        self._output_panel.reset_estimate()
        self._update_controls()

    def _on_video_cleared(self) -> None:
        self._current_video = None
        self._preview.clear()
        self._task_panel.set_task_info("—")
        self._task_panel.output_path_label.clear()
        self._output_panel.reset_estimate()
        self._update_controls()

    def _update_controls(self) -> None:
        manager = self._ctx.task_manager
        engine = self._ctx.engine_registry.get(self._enhance.selected_engine_id() or "")
        self._task_panel.set_engine(engine)
        ready = (
            self._current_video is not None
            and engine is not None
            and not manager.is_busy()
        )
        self._task_panel.set_start_enabled(ready)

    # ---- 任务控制 ----
    def _start_task(self) -> None:
        info = self._current_video
        engine_id = self._enhance.selected_engine_id()
        if info is None or not engine_id:
            return
        settings = self._ctx.settings
        engine_params: dict = {}
        scale = self._enhance.current_scale()
        if scale:
            engine_params["scale"] = scale
        denoise = self._enhance.current_denoise()
        if denoise is not None:
            engine_params["denoise_strength"] = denoise
        engine_params["multiplier"] = self._enhance.current_multiplier()

        spec = TaskSpec(
            task_id=make_task_id(),
            name=info.path.name,
            source=info.path,
            output_path=self._output_panel.build_output_path(info.path, scale_hint=scale),
            width=info.width,
            height=info.height,
            fps_str=info.fps_str or "30",
            total_frames=info.estimated_frames,
            duration_s=info.duration_s,
            source_size_bytes=info.size_bytes,
            source_audio_codec=info.audio_streams[0].codec if info.has_audio else "",
            engine_id=engine_id,
            vcodec=settings.get_str("output.codec", "libx264"),
            crf=settings.get_int("output.quality_crf", 18),
            audio_keep=settings.get_bool("output.audio_keep", True),
            overwrite=settings.get_bool("output.overwrite", False),
            engine_params=engine_params,
        )
        try:
            if self._enhance.is_chain_mode():
                sr_id = self._enhance.selected_engine_id_for_chain()
                if not sr_id:
                    QMessageBox.warning(
                        self, self.tr("无法开始任务"),
                        self.tr("引擎链需先选择一个超分类引擎（再自动接插帧）"),
                    )
                    return
                sr_engine = self._ctx.engine_registry.get(sr_id)
                rife_engine = self._ctx.engine_registry.get("rife-v4.26")
                if sr_engine is None or rife_engine is None:
                    if self.isVisible():
                        QMessageBox.warning(self, self.tr("无法开始任务"), self.tr("链式引擎未就绪"))
                    return
                self._ctx.task_manager.submit_chain(spec, sr_engine, rife_engine)
            else:
                engine = self._ctx.engine_registry.get(engine_id)
                if engine is None:
                    QMessageBox.warning(self, self.tr("无法开始任务"), self.tr("所选引擎不可用"))
                    return
                self._ctx.task_manager.submit(spec, engine)
        except FrameFlowError as exc:
            log.warning("任务提交被拒绝：%s | %s", exc.user_message, exc.detail)
            if self.isVisible():  # 离屏测试不弹模态框
                QMessageBox.warning(self, self.tr("无法开始任务"), exc.user_message)
            return
        self._task_panel.set_output_path(spec.output_path)
        self._update_controls()

    def _on_progress(self, data: dict) -> None:
        self._task_panel.update_progress(data)
        size = data.get("output_size_bytes", 0)
        if size:
            self._output_panel.set_estimate(
                self.tr("输出文件（写入中）：") + human_size(size)
            )

    def _on_state(self, state: str, message: str) -> None:
        self._task_panel.set_state(state, message)
        if state in ("running", "paused"):
            self._output_panel.set_estimate(
                self.tr("输出文件（写入中）：写入完成后自动更新")
            )

    def _on_finished(self, task_id: str, status: str, message: str) -> None:
        output_path = self._ctx.task_manager.current_output_path
        if status == "done" and output_path and output_path.is_file():
            self._output_panel.set_estimate(
                self.tr("输出文件：") + human_size(output_path.stat().st_size)
                + self.tr(" · 完整性校验已通过")
            )
            if self.isVisible():  # 离屏/无窗口场景不弹模态框（会阻塞事件循环）
                QMessageBox.information(
                    self, self.tr("任务完成"), self.tr(f"{message}\n输出：{output_path}")
                )
            else:
                log.info("任务完成：%s → %s", message, output_path)
        elif status == "failed":
            log.warning("任务失败提示：%s", message)
            if self.isVisible():
                QMessageBox.warning(self, self.tr("任务失败"), message)
        elif status == "cancelled":
            self._output_panel.reset_estimate()
        self._update_controls()

    def refresh(self) -> None:
        """页面切换时同步最新持久化设置。"""
        self._output_panel.refresh_from_settings()
        self._update_controls()
