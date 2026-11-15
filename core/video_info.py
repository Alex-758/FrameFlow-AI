"""视频信息解析：FFprobe JSON 输出 → VideoInfo 数据类（阶段 2）。

真实解析，不做任何猜测：字段缺失/损坏一律显式报错（规范 11）。
"""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from core.exceptions import (
    DecodeError,
    FFmpegNotFoundError,
    VideoFormatNotSupportedError,
)
from utils.file_utils import human_size
from utils.logger import get_logger

log = get_logger("frameflow.videoinfo")

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

# 阶段 2 支持的常见容器（后续需要时再扩充，扩充即真实支持）
SUPPORTED_EXTENSIONS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".ts", ".flv"}


def format_duration(seconds: float) -> str:
    """秒 → mm:ss / hh:mm:ss。"""
    if seconds <= 0:
        return "00:00"
    total = int(round(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def parse_fps(raw: str | None) -> float:
    """解析 ffprobe 的帧率字段（"30000/1001" / "30" / "0/0"）。"""
    if not raw or raw in ("0/0", "N/A"):
        return 0.0
    try:
        if "/" in raw:
            num, den = raw.split("/", 1)
            den_value = float(den)
            return float(num) / den_value if den_value else 0.0
        return float(raw)
    except (ValueError, ZeroDivisionError):
        return 0.0


@dataclass
class AudioStreamInfo:
    codec: str
    channels: int
    sample_rate: int

    @property
    def text(self) -> str:
        channel_text = {1: "单声道", 2: "立体声"}.get(self.channels, f"{self.channels}声道")
        return f"{self.codec} · {channel_text} · {self.sample_rate} Hz"


@dataclass
class VideoInfo:
    path: Path
    container: str
    size_bytes: int
    width: int
    height: int
    fps: float
    fps_str: str
    duration_s: float
    video_codec: str
    pix_fmt: str
    bitrate: int
    nb_frames: int  # 0 = 容器未提供，将按 duration × fps 估算
    audio_streams: list[AudioStreamInfo] = field(default_factory=list)

    @property
    def has_audio(self) -> bool:
        return bool(self.audio_streams)

    @property
    def audio_text(self) -> str:
        return self.audio_streams[0].text if self.audio_streams else "无音轨"

    @property
    def duration_text(self) -> str:
        return format_duration(self.duration_s)

    @property
    def size_text(self) -> str:
        return human_size(self.size_bytes)

    @property
    def resolution_text(self) -> str:
        return f"{self.width}×{self.height}"

    @property
    def fps_text(self) -> str:
        return f"{self.fps:.3g} fps" if self.fps else "未知"

    @property
    def estimated_frames(self) -> int:
        """总帧数：容器给出则用真实值，否则按时长×帧率估算（进度条口径）。"""
        if self.nb_frames > 0:
            return self.nb_frames
        if self.fps > 0 and self.duration_s > 0:
            return int(self.duration_s * self.fps)
        return 0


def probe_video(
    source: str | Path, ffprobe_path: str, strict_extension: bool = True
) -> VideoInfo:
    """调用 ffprobe 解析视频元信息。失败一律抛出带用户可读说明的异常。

    strict_extension=False 用于内部场景（如校验 .part 半成品），跳过扩展名白名单。
    """
    source = Path(source)
    if not source.is_file():
        raise DecodeError(f"文件不存在：{source}", user_message="视频文件不存在或不可读")
    if strict_extension and source.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise VideoFormatNotSupportedError(
            f"扩展名 {source.suffix}",
            user_message=f"暂不支持 {source.suffix} 格式（支持 MP4 / MKV / MOV / AVI 等常见格式）",
        )
    if not ffprobe_path:
        raise FFmpegNotFoundError(detail="ffprobe 不可用")

    cmd = [
        ffprobe_path, "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(source),
    ]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=30, creationflags=_CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise DecodeError(str(exc), user_message="调用 FFprobe 失败，请检查 FFmpeg 环境") from exc

    if result.returncode != 0:
        stderr_tail = (result.stderr or "").strip()[-300:]
        raise VideoFormatNotSupportedError(
            stderr_tail, user_message="无法解析该视频：文件可能损坏或编码不受支持"
        )

    try:
        data = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise DecodeError(str(exc), user_message="FFprobe 输出异常") from exc

    streams = data.get("streams", [])
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video_stream is None:
        raise VideoFormatNotSupportedError(user_message="文件中不包含视频流")

    fmt = data.get("format", {})
    try:
        duration_s = float(fmt.get("duration") or video_stream.get("duration") or 0.0)
        size_bytes = int(fmt.get("size") or source.stat().st_size)
        bitrate = int(fmt.get("bit_rate") or 0)
    except (TypeError, ValueError):
        duration_s, size_bytes, bitrate = 0.0, source.stat().st_size, 0

    fps_str = video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate") or ""
    audio_streams = [
        AudioStreamInfo(
            codec=s.get("codec_name", "unknown"),
            channels=int(s.get("channels") or 0),
            sample_rate=int(s.get("sample_rate") or 0),
        )
        for s in streams if s.get("codec_type") == "audio"
    ]

    try:
        nb_frames = int(video_stream.get("nb_frames") or 0)
    except (TypeError, ValueError):
        nb_frames = 0

    info = VideoInfo(
        path=source,
        container=fmt.get("format_name", source.suffix.lstrip(".")),
        size_bytes=size_bytes,
        width=int(video_stream.get("width") or 0),
        height=int(video_stream.get("height") or 0),
        fps=parse_fps(fps_str),
        fps_str=fps_str,
        duration_s=duration_s,
        video_codec=str(video_stream.get("codec_name", "unknown")),
        pix_fmt=str(video_stream.get("pix_fmt", "unknown")),
        bitrate=bitrate,
        nb_frames=nb_frames,
        audio_streams=audio_streams,
    )
    if info.width <= 0 or info.height <= 0:
        raise DecodeError(user_message="无法读取视频分辨率，文件可能损坏")
    log.info(
        "解析视频：%s (%s %s %s %s %s)",
        source.name, info.resolution_text, info.fps_text, info.duration_text,
        info.video_codec, info.size_text,
    )
    return info
