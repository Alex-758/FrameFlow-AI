"""任务管理器：提交 → QThread 流水线 worker → 进度/状态信号 → 历史记录。

真实语义（不做假进度）：
- 进度按已解码帧数 / 预估总帧数计算，速度与 ETA 由实测时间得出；
- 暂停 = 当前批完成后停止读取，上游解码进程因管道缓冲自然阻塞（不丢帧）；
- 取消 = 终止解码/编码进程 + 删除 .part 半成品 + 清理临时文件；
- 完成 = .part 原子改名 + FFprobe 完整性校验（时长/流核对）。
"""
from __future__ import annotations

import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QThread, Signal

from core.exceptions import (
    DecodeError,
    DiskSpaceError,
    EncodeError,
    FFmpegNotFoundError,
    FrameFlowError,
    TaskCancelledError,
)
from core.task_queue import TaskHistoryStore
from core.video_info import VideoInfo, probe_video
from core.video_reader import VideoReader
from core.video_writer import VideoWriter
from engines.base_engine import BaseEngine, FrameBatch
from utils.file_utils import disk_free_bytes, ensure_dir, human_size
from utils.logger import get_logger

log = get_logger("frameflow.tasks")

BATCH_SIZE = 4          # 保守批次（4GB 显存基线；阶段 5 由 ResourceManager 动态调整）
DISK_MARGIN = 1.2       # 输出目录剩余空间需 ≥ 预估输出 × 1.2
PROGRESS_INTERVAL = 0.2  # 进度信号节流（秒）


@dataclass
class TaskSpec:
    task_id: str
    name: str
    source: Path
    output_path: Path
    width: int
    height: int
    fps_str: str
    total_frames: int
    duration_s: float
    source_size_bytes: int
    source_audio_codec: str
    engine_id: str
    vcodec: str
    crf: int
    audio_keep: bool
    overwrite: bool
    model_dir: Path | None = field(default=None)


class PipelineWorker(QThread):
    """流水线线程：解码 → 引擎 → 编码 → 校验。所有异常在此收口。"""

    progress_updated = Signal(dict)
    state_changed = Signal(str, str)          # state, message
    finished_with = Signal(str, str, str)     # task_id, status, message

    def __init__(
        self,
        spec: TaskSpec,
        engine: BaseEngine,
        temp_dir: Path,
        ffprobe_path: str,
        cleanup_temp: bool = True,
    ) -> None:
        super().__init__()
        self._spec = spec
        self._engine = engine
        self._temp_dir = temp_dir
        self._ffprobe_path = ffprobe_path
        self._cleanup_temp_enabled = cleanup_temp
        self._pause_event = threading.Event()
        self._pause_event.set()          # set = 运行；clear = 暂停
        self._cancel_event = threading.Event()

    # ---- 控制接口（主线程调用，线程安全）----
    def pause(self) -> None:
        self._pause_event.clear()

    def resume(self) -> None:
        self._pause_event.set()

    def cancel(self) -> None:
        self._cancel_event.set()
        self._pause_event.set()  # 若正暂停，唤醒以便尽快退出

    # ---- 主流程 ----
    def run(self) -> None:
        spec = self._spec
        part_path = spec.output_path.with_suffix(spec.output_path.suffix + ".part")
        reader_log = self._temp_dir / "decode_stderr.log"
        writer_log = self._temp_dir / "encode_stderr.log"
        start_time = time.monotonic()
        processed = 0
        last_emit = 0.0
        status, message = "failed", "未知错误"
        try:
            self.state_changed.emit("running", "任务启动")
            if part_path.exists():
                part_path.unlink()

            self._engine.load_model(spec.model_dir)
            try:
                ensure_dir(spec.output_path.parent)
                with VideoWriter(
                    output_path=part_path,
                    width=spec.width, height=spec.height, fps_str=spec.fps_str,
                    source=spec.source, audio_keep=spec.audio_keep,
                    source_audio_codec=spec.source_audio_codec,
                    vcodec=spec.vcodec, crf=spec.crf,
                    stderr_log=writer_log,
                    container=spec.output_path.suffix.lstrip("."),
                ) as writer:
                    with VideoReader(
                        spec.source, spec.width, spec.height, stderr_log=reader_log
                    ) as reader:
                        batch: list[np.ndarray] = []
                        expected_shape = (spec.height, spec.width, 3)
                        while True:
                            if self._cancel_event.is_set():
                                raise TaskCancelledError()
                            self._pause_event.wait()
                            if self._cancel_event.is_set():
                                raise TaskCancelledError()

                            raw = reader.read_frame()
                            if raw is None:
                                break
                            batch.append(
                                np.frombuffer(raw, dtype=np.uint8).reshape(expected_shape)
                            )
                            if len(batch) >= BATCH_SIZE:
                                self._flush(writer, batch)
                                processed += len(batch)
                                batch = []
                                last_emit = self._emit_progress(
                                    processed, start_time, last_emit
                                )
                        if batch:
                            self._flush(writer, batch)
                            processed += len(batch)
                            last_emit = self._emit_progress(processed, start_time, last_emit)
            finally:
                self._engine.unload_model()

            if processed == 0:
                raise DecodeError(user_message="未从源视频读取到任何帧，文件可能损坏")

            self._verify_output(part_path, processed)
            os.replace(part_path, spec.output_path)
            status, message = "done", f"完成：共 {processed} 帧"
            self.state_changed.emit("done", message)
        except TaskCancelledError:
            status, message = "cancelled", "任务已取消"
            self.state_changed.emit("cancelled", message)
        except FrameFlowError as exc:
            status, message = "failed", exc.user_message
            log.error("任务 %s 失败：%s | %s", spec.task_id, exc.user_message, exc.detail)
            self.state_changed.emit("failed", exc.user_message)
        except Exception as exc:  # 兜底：绝不让异常逃出线程
            log.exception("任务 %s 发生意外错误", spec.task_id)
            status, message = "failed", f"发生意外错误：{type(exc).__name__}"
            self.state_changed.emit("failed", message)
        finally:
            self._emit_progress(processed, start_time, last_emit, force=True)
            if status != "done" and part_path.exists():
                try:
                    part_path.unlink()
                except OSError:
                    log.warning("半成品清理失败：%s", part_path)
            self._cleanup_temp()
            self.finished_with.emit(spec.task_id, status, message)

    # ---- 内部 ----
    def _flush(self, writer: VideoWriter, batch: list[np.ndarray]) -> None:
        result = self._engine.process_batch(
            FrameBatch(
                frames=batch,
                source_fps_str=self._spec.fps_str,
                source_width=self._spec.width,
                source_height=self._spec.height,
            )
        )
        if self._engine.output_frames_per_input != 1:
            raise EncodeError(
                "阶段 3 管线仅支持 1:1 引擎输出",
                user_message="插帧引擎将在阶段 5 支持后启用",
            )
        for frame in result.frames:
            writer.write_frame(frame.tobytes())

    def _emit_progress(
        self, processed: int, start_time: float, last_emit: float, force: bool = False
    ) -> float:
        now = time.monotonic()
        if not force and now - last_emit < PROGRESS_INTERVAL:
            return last_emit
        elapsed = max(now - start_time, 1e-6)
        total = self._spec.total_frames
        speed = processed / elapsed
        eta = (total - processed) / speed if total and speed > 0 and total > processed else 0
        part = self._spec.output_path.with_suffix(self._spec.output_path.suffix + ".part")
        self.progress_updated.emit({
            "frames_done": processed,
            "frames_total": total,
            "percent": min(int(processed / total * 100), 99) if total else 0,
            "speed_fps": speed,
            "elapsed_s": elapsed,
            "eta_s": eta,
            "output_size_bytes": part.stat().st_size if part.exists() else 0,
        })
        return now

    def _verify_output(self, part_path: Path, expected_frames: int) -> None:
        """输出完整性校验：可探测 + 时长接近源 + 有视频流（规范：检查输出完整性）。"""
        if not part_path.is_file() or part_path.stat().st_size == 0:
            raise EncodeError(user_message="输出文件未生成或为空")
        out_info = probe_video(part_path, self._ffprobe_path, strict_extension=False)
        src_duration = self._spec.duration_s
        if src_duration > 0 and abs(out_info.duration_s - src_duration) > max(2.0, src_duration * 0.05):
            raise EncodeError(
                f"输出时长 {out_info.duration_s:.2f}s vs 源 {src_duration:.2f}s",
                user_message="输出完整性校验未通过（时长与源不符）",
            )
        if expected_frames and out_info.estimated_frames and abs(
            out_info.estimated_frames - expected_frames
        ) > max(3, expected_frames * 0.02):
            raise EncodeError(
                f"输出帧数 {out_info.estimated_frames} vs 处理 {expected_frames}",
                user_message="输出完整性校验未通过（帧数不符）",
            )
        log.info(
            "输出校验通过：%s（%s 帧，%s）",
            part_path.name, out_info.estimated_frames, human_size(part_path.stat().st_size),
        )

    def _cleanup_temp(self) -> None:
        if not self._cleanup_temp_enabled:
            log.info("任务临时文件保留（auto_clean_temp 已关闭）：%s", self._temp_dir)
            return
        try:
            import shutil

            shutil.rmtree(self._temp_dir, ignore_errors=True)
        except OSError as exc:
            log.warning("临时目录清理失败（%s）：%s", self._temp_dir, exc)


class TaskManager(QObject):
    """任务生命周期管理（主线程对象；worker 在 QThread 中）。"""

    progress_updated = Signal(dict)
    state_changed = Signal(str, str)
    task_finished = Signal(str, str, str)     # task_id, status, message

    def __init__(self, app_context, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = app_context
        self._history = TaskHistoryStore()
        self._worker: PipelineWorker | None = None
        self.current_task_id = ""
        self.current_task_name = ""
        self.current_output_path: Path | None = None
        self._engine_ref: BaseEngine | None = None

    # ---- 查询 ----
    def is_busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    @property
    def engine_ref(self) -> BaseEngine | None:
        return self._engine_ref

    # ---- 提交 ----
    def submit(self, spec: TaskSpec, engine: BaseEngine) -> None:
        """校验并启动任务。校验失败抛 FrameFlowError（界面显示 user_message）。"""
        if self.is_busy():
            raise FrameFlowError(user_message="已有任务在运行，请等待完成或取消后再开始新任务")

        env = self._ctx.core.ffmpeg_environment()
        if not env.get("ffmpeg"):
            raise FFmpegNotFoundError(user_message="未检测到 FFmpeg，无法开始处理")

        # 覆盖检查（.part 残留不影响最终文件判断）
        if spec.output_path.exists() and not spec.overwrite:
            raise FrameFlowError(
                f"输出文件已存在：{spec.output_path}",
                user_message="输出文件已存在。勾选“覆盖已有输出文件”或更换文件名后重试",
            )

        # 磁盘空间预算：预估输出 ≈ 源大小（直通保守口径）× 1.2
        estimated = max(spec.source_size_bytes, 1)
        free = disk_free_bytes(spec.output_path.parent)
        if free >= 0 and free < estimated * DISK_MARGIN:
            raise DiskSpaceError(
                f"剩余 {human_size(free)}，预估需要 {human_size(estimated * DISK_MARGIN)}",
                user_message="输出目录所在磁盘剩余空间不足",
            )

        # 显存预算（直通引擎 needs_gpu=False 自动跳过；阶段 5 AI 引擎生效）
        from core.resource_manager import check_vram_for_engine

        check_vram_for_engine(
            engine, spec.width, spec.height, BATCH_SIZE, self._ctx.monitor_service
        )

        temp_dir = ensure_dir(self._ctx.core.temp_dir / spec.task_id)
        cleanup_temp = self._ctx.settings.get_bool("task.auto_clean_temp", True)
        self.current_task_id = spec.task_id
        self.current_task_name = spec.name
        self.current_output_path = spec.output_path
        self._engine_ref = engine

        worker = PipelineWorker(
            spec, engine, temp_dir, env.get("ffprobe", ""), cleanup_temp=cleanup_temp
        )
        worker.progress_updated.connect(self.progress_updated)
        worker.state_changed.connect(self.state_changed)
        worker.finished_with.connect(self._on_finished)
        self._worker = worker
        self._history.add(_history_record(spec, "running"))
        worker.start()
        log.info("任务提交：%s → %s", spec.name, spec.output_path)

    # ---- 控制 ----
    def pause(self) -> None:
        if self._worker and self.is_busy():
            engine = self._engine_ref
            if engine is not None and not engine.supports_pause:
                log.warning("引擎不支持暂停，忽略请求")
                return
            self._worker.pause()
            self.state_changed.emit("paused", "已暂停（批次边界，帧数据无损）")

    def resume(self) -> None:
        if self._worker and self.is_busy():
            self._worker.resume()
            self.state_changed.emit("running", "已恢复")

    def cancel(self) -> None:
        if self._worker and self.is_busy():
            self._worker.cancel()

    # ---- 收尾（主线程）----
    def _on_finished(self, task_id: str, status: str, message: str) -> None:
        self._history.update(
            task_id,
            status=status,
            finished_at=_now_text(),
            output_file=str(self.current_output_path) if status == "done" else "",
            message=message,
        )
        self._worker = None
        self.task_finished.emit(task_id, status, message)
        log.info("任务结束：%s → %s（%s）", task_id, status, message)


def _history_record(spec: TaskSpec, status: str):
    from core.task_queue import TaskRecord

    return TaskRecord(task_id=spec.task_id, name=spec.name, status=status)


def _now_text() -> str:
    from datetime import datetime

    return datetime.now().isoformat(timespec="seconds")


def make_task_id() -> str:
    return f"task-{uuid.uuid4().hex[:8]}"
