"""流式解码：ffmpeg 子进程 → rawvideo 管道，逐帧读取。

内存峰值与视频时长无关（每帧一次 read，不整段载入），这是“支持长视频”的根基。
stderr 全程写入日志文件，失败时供错误信息提取（不吞异常细节）。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from core.exceptions import DecodeError
from utils.logger import get_logger

log = get_logger("frameflow.reader")

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


class VideoReader:
    def __init__(
        self,
        source: Path,
        width: int,
        height: int,
        pixel_format: str = "bgr24",
        stderr_log: Path | None = None,
    ) -> None:
        self._source = Path(source)
        self._width = width
        self._height = height
        self._pixel_format = pixel_format
        self._stderr_log = stderr_log
        self._proc: subprocess.Popen | None = None
        self._stderr_file = None
        self.frame_size = width * height * 3  # bgr24：每像素 3 字节

    # ---- 生命周期 ----
    def open(self) -> None:
        cmd = [
            _ffmpeg_binary(), "-nostdin", "-v", "error",
            "-i", str(self._source), "-map", "0:v:0",
            "-f", "rawvideo", "-pix_fmt", self._pixel_format, "pipe:1",
        ]
        self._stderr_file = open(self._stderr_log, "wb") if self._stderr_log else None
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=self._stderr_file or subprocess.DEVNULL,
                creationflags=_CREATE_NO_WINDOW,
            )
        except OSError as exc:
            self._close_stderr()
            raise DecodeError(str(exc), user_message="无法启动 FFmpeg 解码进程") from exc
        log.debug("解码进程已启动：%s", self._source.name)

    def __enter__(self) -> "VideoReader":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # ---- 读取 ----
    def read_frame(self) -> bytes | None:
        """读取一帧原始数据；流结束返回 None；半帧视为文件损坏。"""
        if self._proc is None or self._proc.stdout is None:
            raise DecodeError(user_message="解码进程未启动")
        buf = self._proc.stdout.read(self.frame_size)
        if not buf:
            return None
        if len(buf) < self.frame_size:
            self.close()
            raise DecodeError(
                f"读到 {len(buf)}/{self.frame_size} 字节",
                user_message="视频解码中断：文件可能损坏，或与探测到的参数不符",
            )
        return buf

    # ---- 关闭 ----
    def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.stdout:
                    proc.stdout.close()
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
            if proc.poll() not in (0, None):
                log.debug("解码进程退出码 %s（取消/中断场景属正常）", proc.returncode)
        self._close_stderr()

    def _close_stderr(self) -> None:
        if self._stderr_file:
            try:
                self._stderr_file.close()
            except OSError:
                pass
            self._stderr_file = None


def _ffmpeg_binary() -> str:
    from utils.ffmpeg_utils import find_ffmpeg

    path = find_ffmpeg()
    if not path:
        raise DecodeError(
            "ffmpeg 未找到",
            user_message="未找到 FFmpeg：请将其放入项目 bin/ffmpeg/ 目录，或在设置中指定位置",
        )
    return path
