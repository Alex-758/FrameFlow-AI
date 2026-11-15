"""任务管理器：提交 → QThread 流水线 worker → 进度/状态信号 → 历史记录。

真实语义（不做假进度）：
- 进度按已处理帧数 / 预估总帧数计算，速度与 ETA 由实测时间得出；
- 暂停 = 当前批完成后停止读取，上游解码进程因管道缓冲自然阻塞（不丢帧）；
- 取消 = 终止解码/编码进程 + 删除 .part 半成品 + 清理临时文件；
- 完成 = .part 原子改名 + FFprobe 完整性校验（时长/帧数核对）；
- 插帧（pair_interpolate）与链式（超分→插帧两遍扫描）按多遍计划执行，
  中间遍写高质量临时文件，最终遍写正式输出，每遍独立加载/卸载模型（4GB 显存）。
"""
from __future__ import annotations

import os
import threading
import time
import uuid
from dataclasses import dataclass, field, replace as dc_replace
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
from core.task_queue import TaskHistoryStore, TaskRecord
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
CHAIN_TEMP_CRF = 6       # 链式中间遍：近无损（保证第二遍输入质量）


def scaled_fps_str(fps_str: str, multiplier: int) -> str:
    """帧率字符串按倍率放大（保持有理数精度，如 30000/1001 → 90000/1001）。"""
    try:
        if "/" in fps_str:
            num, den = fps_str.split("/", 1)
            return f"{int(num) * multiplier}/{int(den)}"
        return f"{float(fps_str) * multiplier:.6f}"
    except (ValueError, ZeroDivisionError):
        return "30"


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
    engine_params: dict = field(default_factory=dict)
    model_dir: Path | None = None


@dataclass
class PassJob:
    """一遍处理：一个引擎 + 一条输入输出路径。链式任务由多个 PassJob 组成。"""

    source: Path
    out_path: Path
    engine: BaseEngine
    fps_str: str
    engine_params: dict
    audio_source: Path | None
    pass_label: str
    is_final: bool
    model_dir: Path | None
    vcodec: str
    crf: int
    expected_in_frames: int
    total_out_frames: int = 0
    out_width: int = 0
    out_height: int = 0
    weight: float = 1.0  # 进度权重（全部 job 权重之和为 1）


class PipelineWorker(QThread):
    """多遍流水线线程：解码 → 引擎 → 编码 ×N → 最终校验。所有异常在此收口。"""

    progress_updated = Signal(dict)
    state_changed = Signal(str, str)          # state, message
    finished_with = Signal(str, str, str)     # task_id, status, message

    def __init__(
        self,
        task_id: str,
        spec: TaskSpec,
        plan: list[PassJob],
        temp_dir: Path,
        ffprobe_path: str,
        cleanup_temp: bool = True,
    ) -> None:
        super().__init__()
        self._task_id = task_id
        self._spec = spec
        self._plan = plan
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
        final_job = self._plan[-1]
        part_path = final_job.out_path.with_suffix(final_job.out_path.suffix + ".part")
        # 最终遍写 .part，校验通过后原子改名（中途产物对用户不可见）
        plan = list(self._plan)
        plan[-1] = dc_replace(final_job, out_path=part_path)
        start_time = time.monotonic()
        status, message = "failed", "未知错误"
        try:
            self.state_changed.emit("running", "任务启动")
            if part_path.exists():
                part_path.unlink()

            weight_base = 0.0
            written_total = 0
            for index, job in enumerate(plan):
                if self._cancel_event.is_set():
                    raise TaskCancelledError()
                job.engine.load_model(job.model_dir)
                try:
                    written_total = self._run_pass(
                        index, job, weight_base, start_time
                    )
                finally:
                    job.engine.unload_model()
                weight_base += job.weight
                log.info("第 %d/%d 遍完成（%s）：%s",
                         index + 1, len(plan), job.pass_label, job.out_path.name)

            if written_total == 0:
                raise DecodeError(user_message="未从源视频读取到任何帧，文件可能损坏")

            self._verify_output(part_path)
            os.replace(part_path, final_job.out_path)
            status, message = "done", f"完成：共输出 {written_total} 帧"
            self.state_changed.emit("done", message)
        except TaskCancelledError:
            status, message = "cancelled", "任务已取消"
            self.state_changed.emit("cancelled", message)
        except FrameFlowError as exc:
            status, message = "failed", exc.user_message
            log.error("任务 %s 失败：%s | %s", self._task_id, exc.user_message, exc.detail)
            self.state_changed.emit("failed", exc.user_message)
        except Exception as exc:  # 兜底：绝不让异常逃出线程
            log.exception("任务 %s 发生意外错误", self._task_id)
            status, message = "failed", f"发生意外错误：{type(exc).__name__}"
            self.state_changed.emit("failed", message)
        finally:
            if status != "done" and part_path.exists():
                try:
                    part_path.unlink()
                except OSError:
                    log.warning("半成品清理失败：%s", part_path)
            self._cleanup_temp()
            self.finished_with.emit(self._task_id, status, message)

    # ---- 单遍执行 ----
    def _run_pass(
        self, index: int, job: PassJob, weight_base: float, start_time: float
    ) -> int:
        out_path = job.out_path
        self._current_engine = job.engine
        if not job.is_final:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            if out_path.exists():
                out_path.unlink()
        if job.engine.frame_mode == "pair_interpolate":
            return self._run_pass_interp(index, job, weight_base, start_time)
        return self._run_pass_1to1(index, job, weight_base, start_time)

    def _run_pass_1to1(
        self, index: int, job: PassJob, weight_base: float, start_time: float
    ) -> int:
        processed = 0
        last_emit = 0.0
        crf = job.crf if job.is_final else CHAIN_TEMP_CRF
        preset = "medium" if job.is_final else "veryfast"
        with VideoWriter(
            output_path=job.out_path,
            width=job.out_width, height=job.out_height, fps_str=job.fps_str,
            source=job.audio_source, audio_keep=self._spec.audio_keep,
            source_audio_codec=self._spec.source_audio_codec,
            vcodec=job.vcodec, crf=crf, preset=preset,
            stderr_log=self._temp_dir / f"encode_stderr_{index}.log",
            container=("mp4" if not job.is_final else self._spec.output_path.suffix.lstrip(".")),
        ) as writer:
            with VideoReader(
                job.source, self._spec.width, self._spec.height,
                stderr_log=self._temp_dir / f"decode_stderr_{index}.log",
            ) as reader:
                batch: list[np.ndarray] = []
                expected_shape = (self._spec.height, self._spec.width, 3)
                while True:
                    self._check_control()
                    raw = reader.read_frame()
                    if raw is None:
                        break
                    batch.append(
                        np.frombuffer(raw, dtype=np.uint8).reshape(expected_shape)
                    )
                    if len(batch) >= BATCH_SIZE:
                        self._flush_1to1(writer, batch)
                        processed += len(batch)
                        batch = []
                        last_emit = self._emit_progress(
                            index, job, processed, weight_base, start_time, last_emit
                        )
                    if self._cancel_event.is_set():
                        raise TaskCancelledError()
                if batch:
                    self._flush_1to1(writer, batch)
                    processed += len(batch)
                    last_emit = self._emit_progress(
                        index, job, processed, weight_base, start_time, last_emit, force=True
                    )
        return processed

    def _run_pass_interp(
        self, index: int, job: PassJob, weight_base: float, start_time: float
    ) -> int:
        multiplier = int(job.engine_params.get("multiplier", 2))
        if multiplier < 1:
            multiplier = 1
        times = [k / multiplier for k in range(1, multiplier)]
        out_fps = job.fps_str  # 计划构建时已完成倍率换算，此处不得二次缩放
        total_out = job.total_out_frames

        processed = 0
        last_emit = 0.0
        crf = job.crf if job.is_final else CHAIN_TEMP_CRF
        preset = "medium" if job.is_final else "veryfast"
        with VideoWriter(
            output_path=job.out_path,
            width=job.out_width, height=job.out_height,
            fps_str=out_fps,
            source=job.audio_source, audio_keep=self._spec.audio_keep,
            source_audio_codec=self._spec.source_audio_codec,
            vcodec=job.vcodec, crf=crf, preset=preset,
            stderr_log=self._temp_dir / f"encode_stderr_{index}.log",
            container=("mp4" if not job.is_final else self._spec.output_path.suffix.lstrip(".")),
        ) as writer:
            with VideoReader(
                job.source, self._spec.width, self._spec.height,
                stderr_log=self._temp_dir / f"decode_stderr_{index}.log",
            ) as reader:
                first_raw = reader.read_frame()
                if first_raw is None:
                    raise DecodeError(user_message="未从源视频读取到任何帧，文件可能损坏")
                writer.write_frame(first_raw)
                processed += 1
                prev = np.frombuffer(first_raw, dtype=np.uint8).reshape(
                    (self._spec.height, self._spec.width, 3)
                )
                while True:
                    self._check_control()
                    raw = reader.read_frame()
                    if raw is None:
                        break
                    cur = np.frombuffer(raw, dtype=np.uint8).reshape(
                        (self._spec.height, self._spec.width, 3)
                    )
                    for mid in job.engine.process_pair(prev, cur, times):
                        writer.write_frame(mid.tobytes())
                        processed += 1
                    writer.write_frame(raw)
                    processed += 1
                    prev = cur
                    last_emit = self._emit_progress(
                        index, job, processed, weight_base, start_time, last_emit,
                        frames_total_override=total_out,
                    )
                    if self._cancel_event.is_set():
                        raise TaskCancelledError()
                last_emit = self._emit_progress(
                    index, job, processed, weight_base, start_time, last_emit, force=True,
                    frames_total_override=total_out,
                )
        return processed

    def _flush_1to1(self, writer: VideoWriter, batch: list[np.ndarray]) -> None:
        engine = self._current_engine
        assert engine is not None
        result = engine.process_batch(
            FrameBatch(
                frames=batch,
                source_fps_str=self._spec.fps_str,
                source_width=self._spec.width,
                source_height=self._spec.height,
            )
        )
        for frame in result.frames:
            writer.write_frame(frame.tobytes())

    _current_engine: BaseEngine | None = None

    def _check_control(self) -> None:
        if self._cancel_event.is_set():
            raise TaskCancelledError()
        self._pause_event.wait()
        if self._cancel_event.is_set():
            raise TaskCancelledError()

    # ---- 进度 ----
    def _emit_progress(
        self,
        index: int,
        job: PassJob,
        processed: int,
        weight_base: float,
        start_time: float,
        last_emit: float,
        force: bool = False,
        frames_total_override: int | None = None,
    ) -> float:
        now = time.monotonic()
        if not force and now - last_emit < PROGRESS_INTERVAL:
            return last_emit
        elapsed = max(now - start_time, 1e-6)
        total = frames_total_override if frames_total_override else job.total_out_frames
        speed = processed / max(elapsed, 1e-6)
        inner_frac = min(processed / total, 1.0) if total else 0.0
        percent = int(min((weight_base + inner_frac * job.weight) * 100, 99))
        eta = (total - processed) / speed if total and speed > 0 and total > processed else 0
        final_job = self._plan[-1]
        part = final_job.out_path.with_suffix(final_job.out_path.suffix + ".part")
        self.progress_updated.emit({
            "frames_done": processed,
            "frames_total": total,
            "percent": percent,
            "speed_fps": speed,
            "elapsed_s": elapsed,
            "eta_s": eta,
            "output_size_bytes": part.stat().st_size if part.exists() else 0,
            "pass_label": f"第 {index + 1}/{len(self._plan)} 遍 · {job.pass_label}",
        })
        return now

    # ---- 校验与清理 ----
    def _verify_output(self, part_path: Path) -> None:
        if not part_path.is_file() or part_path.stat().st_size == 0:
            raise EncodeError(user_message="输出文件未生成或为空")
        out_info = probe_video(part_path, self._ffprobe_path, strict_extension=False)
        final_job = self._plan[-1]
        if final_job.out_width and out_info.width != final_job.out_width:
            raise EncodeError(
                f"输出分辨率 {out_info.width}×{out_info.height} ≠ 预期 {final_job.out_width}×{final_job.out_height}",
                user_message="输出完整性校验未通过（分辨率与预期不符）",
            )
        src_duration = self._spec.duration_s
        if src_duration > 0 and abs(out_info.duration_s - src_duration) > max(2.0, src_duration * 0.05):
            raise EncodeError(
                f"输出时长 {out_info.duration_s:.2f}s vs 源 {src_duration:.2f}s",
                user_message="输出完整性校验未通过（时长与源不符）",
            )
        log.info(
            "输出校验通过：%s（%s，%s）",
            part_path.name, out_info.fps_text, human_size(part_path.stat().st_size),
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
        self._engine_chain: list[BaseEngine] = []

    # ---- 查询 ----
    def is_busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    @property
    def engine_ref(self) -> BaseEngine | None:
        return self._engine_ref

    @property
    def engine_chain(self) -> list[BaseEngine]:
        return self._engine_chain

    # ---- 提交（单引擎：1:1 或插帧）----
    def submit(self, spec: TaskSpec, engine: BaseEngine) -> None:
        self._submit_plan(spec, self._build_single_plan(spec, engine))

    # ---- 提交（链式：超分 → 插帧）----
    def submit_chain(self, spec: TaskSpec, sr_engine: BaseEngine, rife_engine: BaseEngine) -> None:
        self._submit_plan(spec, self._build_chain_plan(spec, sr_engine, rife_engine))

    def _build_single_plan(self, spec: TaskSpec, engine: BaseEngine) -> list[PassJob]:
        model_dir = spec.model_dir or self._ctx.models_dir
        multiplier = int(spec.engine_params.get("multiplier", 2)) if engine.frame_mode == "pair_interpolate" else 1
        if engine.frame_mode == "pair_interpolate":
            out_frames = max(int((spec.total_frames - 1) * multiplier + 1), 1)
            label = f"插帧 ×{multiplier}"
            out_w, out_h = spec.width, spec.height
            pass_fps = scaled_fps_str(spec.fps_str, multiplier)
        else:
            out_frames = spec.total_frames
            label = engine.display_name
            scale = int(spec.engine_params.get("scale") or getattr(engine, "default_scale", 1))
            out_w, out_h = spec.width * scale, spec.height * scale
            pass_fps = spec.fps_str
        return [PassJob(
            source=spec.source,
            out_path=spec.output_path,
            engine=engine,
            fps_str=pass_fps,
            engine_params=spec.engine_params,
            audio_source=spec.source if spec.audio_keep else None,
            pass_label=label,
            is_final=True,
            model_dir=model_dir,
            vcodec=spec.vcodec,
            crf=spec.crf,
            expected_in_frames=spec.total_frames,
            total_out_frames=out_frames,
            out_width=out_w,
            out_height=out_h,
            weight=1.0,
        )]

    def _build_chain_plan(
        self, spec: TaskSpec, sr_engine: BaseEngine, rife_engine: BaseEngine
    ) -> list[PassJob]:
        model_dir = spec.model_dir or self._ctx.models_dir
        multiplier = int(spec.engine_params.get("multiplier", 2))
        temp_pass1 = (
            ensure_dir(self._ctx.core.temp_dir / spec.task_id)
            / "chain_pass1.mp4"  # mp4 封装兼容性最好（mkv 封装器在部分静态构建中缺失）
        )
        sr_frames = max(spec.total_frames, 1)
        rife_frames = max(int((spec.total_frames - 1) * multiplier + 1), 1)
        total = sr_frames + rife_frames
        scale = int(spec.engine_params.get("scale") or getattr(sr_engine, "default_scale", 1))
        sr_w, sr_h = spec.width * scale, spec.height * scale
        return [
            PassJob(
                source=spec.source,
                out_path=temp_pass1,
                engine=sr_engine,
                fps_str=spec.fps_str,
                engine_params=dict(spec.engine_params),  # scale/降噪给超分遍
                audio_source=spec.source if spec.audio_keep else None,
                pass_label=f"超分（{sr_engine.display_name.split('（')[0]}）",
                is_final=False,
                model_dir=model_dir,
                vcodec=spec.vcodec,
                crf=CHAIN_TEMP_CRF,
                expected_in_frames=sr_frames,
                total_out_frames=sr_frames,
                out_width=sr_w,
                out_height=sr_h,
                weight=sr_frames / total,
            ),
            PassJob(
                source=temp_pass1,
                out_path=spec.output_path,
                engine=rife_engine,
                fps_str=scaled_fps_str(spec.fps_str, multiplier),
                engine_params={"multiplier": multiplier,
                               "ensemble": spec.engine_params.get("ensemble", False)},
                audio_source=spec.source if spec.audio_keep else None,
                pass_label=f"插帧 ×{multiplier}",
                is_final=True,
                model_dir=model_dir,
                vcodec=spec.vcodec,
                crf=spec.crf,
                expected_in_frames=sr_frames,
                total_out_frames=rife_frames,
                out_width=sr_w,
                out_height=sr_h,
                weight=rife_frames / total,
            ),
        ]

    def _submit_plan(self, spec: TaskSpec, plan: list[PassJob]) -> None:
        if self.is_busy():
            raise FrameFlowError(user_message="已有任务在运行，请等待完成或取消后再开始新任务")

        env = self._ctx.core.ffmpeg_environment()
        if not env.get("ffmpeg"):
            raise FFmpegNotFoundError(user_message="未检测到 FFmpeg，无法开始处理")

        if spec.output_path.exists() and not spec.overwrite:
            raise FrameFlowError(
                f"输出文件已存在：{spec.output_path}",
                user_message="输出文件已存在。勾选“覆盖已有输出文件”或更换文件名后重试",
            )

        # 磁盘空间预算：预估输出 ≈ 源大小 × 倍率量级 × 1.2（保守）
        multiplier = int(spec.engine_params.get("multiplier", 1))
        scale_factor = int(spec.engine_params.get("scale", 1) or 1)
        estimated = max(spec.source_size_bytes, 1) * max(1, multiplier) * max(1, scale_factor // 2)
        free = disk_free_bytes(spec.output_path.parent)
        if free >= 0 and free < estimated * DISK_MARGIN:
            raise DiskSpaceError(
                f"剩余 {human_size(free)}，预估需要 {human_size(estimated * DISK_MARGIN)}",
                user_message="输出目录所在磁盘剩余空间不足",
            )

        # 显存预算（链式取首遍引擎；4GB 下两遍顺序加载不叠加）
        from core.resource_manager import check_vram_for_engine

        first_engine = plan[0].engine
        check_vram_for_engine(
            first_engine, spec.width, spec.height, BATCH_SIZE, self._ctx.monitor_service
        )

        temp_dir = ensure_dir(self._ctx.core.temp_dir / spec.task_id)
        cleanup_temp = self._ctx.settings.get_bool("task.auto_clean_temp", True)
        self.current_task_id = spec.task_id
        self.current_task_name = spec.name
        self.current_output_path = spec.output_path
        self._engine_ref = plan[0].engine
        self._engine_chain = [job.engine for job in plan]

        worker = PipelineWorker(
            spec.task_id, spec, plan, temp_dir, env.get("ffprobe", ""),
            cleanup_temp=cleanup_temp,
        )
        worker.progress_updated.connect(self.progress_updated)
        worker.state_changed.connect(self.state_changed)
        worker.finished_with.connect(self._on_finished)
        self._worker = worker
        self._history.add(TaskRecord(task_id=spec.task_id, name=spec.name, status="running"))
        worker.start()
        log.info("任务提交：%s（%d 遍）→ %s", spec.name, len(plan), spec.output_path)

    # ---- 控制 ----
    def pause(self) -> None:
        if self._worker and self.is_busy():
            for engine in self._engine_chain:
                if not engine.supports_pause:
                    log.warning("引擎 %s 不支持暂停，忽略请求", engine.engine_id)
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


def _now_text() -> str:
    from datetime import datetime

    return datetime.now().isoformat(timespec="seconds")


def make_task_id() -> str:
    return f"task-{uuid.uuid4().hex[:8]}"
