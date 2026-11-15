"""流式编码：处理后的帧 → ffmpeg 编码管道，音频从源视频流复制合并。

单进程方案：rawvideo（管道）+ 源文件双输入，音频 -c:a copy 直接合并，
音画对齐由 ffmpeg 时间戳保证；输出先写 .part，成功后原子改名。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from core.exceptions import EncodeError
from utils.logger import get_logger

log = get_logger("frameflow.writer")

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

# 音频流复制到 MP4 时不受支持的常见编码（PCM 等）→ 转 AAC
_COPY_INCOMPATIBLE_IN_MP4 = {"pcm_s16le", "pcm_s24le", "pcm_f32le", "pcm_s8", "flac"}


class VideoWriter:
    def __init__(
        self,
        output_path: Path,
        width: int,
        height: int,
        fps_str: str,
        source: Path | None = None,
        audio_keep: bool = True,
        source_audio_codec: str = "",
        vcodec: str = "libx264",
        crf: int = 18,
        preset: str = "medium",
        pixel_format: str = "bgr24",
        stderr_log: Path | None = None,
        container: str | None = None,
    ) -> None:
        self._output = Path(output_path)
        self._container = (container or self._output.suffix.lstrip(".")).lower()
        self._width = width
        self._height = height
        self._fps_str = fps_str or "30"
        self._source = Path(source) if source else None
        self._audio_keep = audio_keep
        self._source_audio_codec = source_audio_codec
        self._vcodec = vcodec
        self._crf = crf
        self._preset = preset
        self._pixel_format = pixel_format
        self._stderr_log = stderr_log
        self._proc: subprocess.Popen | None = None
        self._stderr_file = None
        if width % 2 or height % 2:
            raise EncodeError(
                f"尺寸 {width}x{height}",
                user_message="视频宽高必须为偶数才能编码（yuv420p 要求），当前源不满足",
            )

    # ---- 生命周期 ----
    def open(self) -> None:
        cmd = [
            _ffmpeg_binary(), "-y", "-nostdin", "-v", "error",
            "-f", "rawvideo", "-pix_fmt", self._pixel_format,
            "-s", f"{self._width}x{self._height}", "-r", self._fps_str,
            "-i", "pipe:0",
        ]
        keep_audio = (
            self._audio_keep and self._source is not None and bool(self._source_audio_codec)
        )
        if self._source is not None:
            cmd += ["-i", str(self._source)]
        cmd += ["-map", "0:v:0"]
        if keep_audio:
            audio_codec = self._source_audio_codec.lower()
            if self._container == "mp4" and audio_codec in _COPY_INCOMPATIBLE_IN_MP4:
                cmd += ["-map", "1:a:0?", "-c:a", "aac", "-b:a", "160k"]
                log.info("源音频 %s 与 MP4 不兼容流复制，转 AAC", audio_codec)
            else:
                cmd += ["-map", "1:a:0?", "-c:a", "copy"]
        else:
            cmd += ["-an"]
        cmd += [
            "-c:v", self._vcodec, "-crf", str(self._crf), "-preset", self._preset,
            "-pix_fmt", "yuv420p",
        ]
        if self._container == "mp4":
            cmd += ["-movflags", "+faststart"]
        cmd += ["-f", self._container]  # .part 临时名无法推断封装，显式指定
        cmd += [str(self._output)]

        self._stderr_file = open(self._stderr_log, "wb") if self._stderr_log else None
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=self._stderr_file or subprocess.DEVNULL,
                creationflags=_CREATE_NO_WINDOW,
            )
        except OSError as exc:
            self._close_stderr()
            raise EncodeError(str(exc), user_message="无法启动 FFmpeg 编码进程") from exc
        log.debug("编码进程已启动：%s（%s crf=%s）", self._output.name, self._vcodec, self._crf)

    def __enter__(self) -> "VideoWriter":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is None:
            self.close()
        else:
            self.abort()

    # ---- 写入 ----
    def write_frame(self, frame_bytes: bytes) -> None:
        if self._proc is None or self._proc.stdin is None:
            raise EncodeError(user_message="编码进程未启动")
        try:
            self._proc.stdin.write(frame_bytes)
        except BrokenPipeError as exc:
            raise self._encode_failed("编码进程已中断") from exc
        except OSError as exc:
            raise self._encode_failed(str(exc)) from exc

    # ---- 关闭 ----
    def close(self, timeout: int = 300) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            self._close_stderr()
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            proc.kill()
            raise self._encode_failed("编码超时") from exc
        if proc.returncode != 0:
            raise self._encode_failed(f"FFmpeg 退出码 {proc.returncode}")
        self._close_stderr()

    def abort(self) -> None:
        """取消场景：立即终止，不留半截输出（.part 由任务管理器删除）。"""
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except OSError:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                except OSError:
                    pass
        self._close_stderr()

    # ---- 内部 ----
    def _encode_failed(self, brief: str) -> EncodeError:
        tail = _stderr_tail(self._stderr_log)
        return EncodeError(
            f"{brief}; {tail}" if tail else brief,
            user_message="视频编码失败，请查看日志获取细节",
        )

    def _close_stderr(self) -> None:
        if self._stderr_file:
            try:
                self._stderr_file.close()
            except OSError:
                pass
            self._stderr_file = None


def _stderr_tail(path: Path | None, limit: int = 400) -> str:
    if not path or not Path(path).is_file():
        return ""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text.strip()[-limit:]


def _ffmpeg_binary() -> str:
    from utils.ffmpeg_utils import find_ffmpeg

    path = find_ffmpeg()
    if not path:
        raise EncodeError(
            "ffmpeg 未找到",
            user_message="未找到 FFmpeg：请将其放入项目 bin/ffmpeg/ 目录，或在设置中指定位置",
        )
    return path
