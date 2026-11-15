"""路径与文件系统工具。

规范 7：不硬编码本机绝对路径。所有用户目录均从系统环境推导，
并可用 FRAMEFLOW_CONFIG_DIR / FRAMEFLOW_DATA_DIR 覆盖（测试与打包用）。
"""
from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

_APP_DIR_NAME = "FrameFlowAI"


def project_root() -> Path:
    """项目根目录；PyInstaller 打包后为可执行文件所在目录（bin/ffmpeg 随包查找）。"""
    if getattr(sys, "frozen", False):  # 打包运行（阶段 6）
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def user_config_dir() -> Path:
    """用户配置目录（settings.json 存放处，Windows 为 %APPDATA%\\FrameFlowAI）。"""
    base = os.environ.get("FRAMEFLOW_CONFIG_DIR") or os.environ.get("APPDATA") \
        or str(Path.home() / ".config")
    return Path(base) / _APP_DIR_NAME


def user_data_dir() -> Path:
    """用户数据目录（模型/临时文件/任务记录，Windows 为 %LOCALAPPDATA%\\FrameFlowAI）。"""
    base = os.environ.get("FRAMEFLOW_DATA_DIR") or os.environ.get("LOCALAPPDATA") \
        or str(Path.home() / ".local" / "share")
    return Path(base) / _APP_DIR_NAME


def default_models_dir() -> Path:
    return user_data_dir() / "models"


def default_temp_dir() -> Path:
    return user_data_dir() / "temp"


def default_output_dir() -> Path:
    """源码运行时的默认输出目录（项目内 output/）。"""
    return project_root() / "output"


def ensure_dir(path: str | Path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def disk_free_bytes(path: str | Path) -> int:
    """返回路径所在盘符的剩余空间（字节）。路径不存在时向上回溯。"""
    p = Path(path)
    while not p.exists():
        parent = p.parent
        if parent == p:
            break
        p = parent
    try:
        return shutil.disk_usage(str(p)).free
    except OSError:
        return -1


_UNSAFE_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_filename(name: str, fallback: str = "file") -> str:
    """把任意字符串清理成 Windows 安全文件名。"""
    cleaned = _UNSAFE_CHARS.sub("_", name).strip(" .")
    return cleaned or fallback


def human_size(num_bytes: float) -> str:
    """字节数 → 人类可读大小（B/KB/MB/GB，1 位小数）。"""
    if num_bytes < 0:
        return "未知"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num_bytes < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(num_bytes)} {unit}"
            return f"{num_bytes:.1f} {unit}"
        num_bytes /= 1024
    return f"{num_bytes:.1f} TB"


def resolve_configured_dir(configured: str | None, fallback: Path) -> Path:
    """把设置里保存的目录值解析为实际目录：空值回退到默认。"""
    value = (configured or "").strip()
    return Path(value) if value else fallback
