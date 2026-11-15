"""FFmpeg / FFprobe 定位与环境检测。

查找顺序（阶段 2 起编码命令也经此定位）：
  1. 设置中的自定义路径（ffmpeg.custom_path）
  2. 系统 PATH
  3. 项目内 bin/ffmpeg/（随包分发的位置，不硬编码绝对路径）

本阶段只做真实检测，不构建命令、不伪造结果。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from utils.file_utils import project_root

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def _is_executable(path: Path) -> bool:
    return path.is_file() and (path.suffix.lower() == ".exe" or path.suffix == "")


def find_binary(binary_name: str, custom_path: str = "") -> str | None:
    """按查找顺序定位 ffmpeg / ffprobe，返回绝对路径或 None。"""
    # 1) 用户自定义路径
    if custom_path:
        candidate = Path(custom_path)
        if candidate.is_dir():
            candidate = candidate / f"{binary_name}.exe"
        if _is_executable(candidate):
            return str(candidate)
    # 2) 系统 PATH
    which = shutil.which(binary_name)
    if which:
        return which
    # 3) 项目内 bin/ffmpeg/
    bundled = project_root() / "bin" / "ffmpeg" / f"{binary_name}.exe"
    if _is_executable(bundled):
        return str(bundled)
    return None


def find_ffmpeg(custom_path: str = "") -> str | None:
    return find_binary("ffmpeg", custom_path)


def find_ffprobe(custom_path: str = "") -> str | None:
    return find_binary("ffprobe", custom_path)


def binary_version(path: str) -> str | None:
    """运行 -version 取首行版本信息；失败返回 None（真实结果，不猜测）。"""
    try:
        result = subprocess.run(
            [path, "-version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=_CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    first_line = (result.stdout or "").splitlines()
    return first_line[0].strip() if first_line else None


def check_environment(custom_path: str = "") -> dict:
    """环境自检结果（供设置页真实展示）。

    返回字段：ffmpeg / ffprobe（路径或 None）、ffmpeg_version（str 或 None）。
    """
    ffmpeg = find_ffmpeg(custom_path)
    ffprobe = find_ffprobe(custom_path)
    version = binary_version(ffmpeg) if ffmpeg else None
    return {
        "ffmpeg": ffmpeg,
        "ffprobe": ffprobe,
        "ffmpeg_version": version,
    }


def extract_frame(
    ffmpeg_path: str,
    source: str | Path,
    output_image: str | Path,
    position_seconds: float = 0.0,
    quality: int = 3,
) -> bool:
    """从视频中抽取一帧存为 JPEG（缩略图用）。成功返回 True，失败返回 False。"""
    if not ffmpeg_path:
        return False
    cmd = [
        ffmpeg_path, "-y", "-nostdin", "-v", "error",
        "-ss", f"{max(0.0, position_seconds):.3f}",
        "-i", str(source),
        "-frames:v", "1", "-q:v", str(quality),
        str(output_image),
    ]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=30, creationflags=_CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        from utils.logger import get_logger

        get_logger("frameflow.ffmpeg").warning("缩略图抽取失败：%s", exc)
        return False
    return result.returncode == 0 and Path(output_image).is_file()
