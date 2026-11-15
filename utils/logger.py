"""日志系统：滚动文件（UTF-8）+ 控制台。

日志必须包含时间、级别、模块与详细信息；文件强制 UTF-8，
控制台输出在 Windows 上尝试切换为 UTF-8 以避免中文乱码。
"""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from utils.file_utils import project_root, user_data_dir

_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_LOG_NAME = "frameflow.log"
_MAX_BYTES = 1 * 1024 * 1024
_BACKUP_COUNT = 5

_log_path: Path | None = None
_configured = False


def _resolve_logs_dir() -> Path:
    """优先项目内 logs/（源码运行）；不可写时回退到用户数据目录。"""
    candidate = project_root() / "logs"
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        probe = candidate / ".write_probe"
        probe.write_text("", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return candidate
    except OSError:
        fallback = user_data_dir() / "logs"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def setup_logging(level: str = "INFO", force: bool = False) -> Path:
    """初始化根日志器并返回日志文件路径。默认只配置一次，测试可 force=True。"""
    global _configured, _log_path
    if _configured and not force:
        assert _log_path is not None
        return _log_path

    try:  # Windows 控制台默认 GBK，切成 UTF-8 避免中文乱码（失败不影响功能）
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError, ValueError):
        pass

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)  # 具体级别交给 handler 过滤
    for h in list(root.handlers):
        root.removeHandler(h)

    logs_dir = _resolve_logs_dir()
    file_handler = RotatingFileHandler(
        logs_dir / _LOG_NAME,
        maxBytes=_MAX_BYTES,
        backupCount=_BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setLevel(getattr(logging, level.upper(), logging.INFO))
    file_handler.setFormatter(logging.Formatter(_FORMAT))
    root.addHandler(file_handler)

    if sys.stderr is not None:  # 打包 --windowed 模式下 stderr 为 None，仅写文件
        console_handler = logging.StreamHandler(sys.stderr)
        console_handler.setLevel(logging.INFO)
        console_handler.setFormatter(logging.Formatter(_FORMAT))
        root.addHandler(console_handler)

    _log_path = logs_dir / _LOG_NAME
    first_setup = not _configured
    _configured = True
    if first_setup:
        logging.getLogger("frameflow").info(
            "日志系统初始化完成（级别 %s）：%s", level.upper(), _log_path
        )
    else:
        logging.getLogger("frameflow").info(
            "日志级别已更新（级别 %s）：%s", level.upper(), _log_path
        )
    return _log_path


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def set_log_level(level: str) -> None:
    """运行时调整日志级别（设置页即时生效；文件与控制台 handler 同步过滤）。"""
    logging.getLogger("frameflow").setLevel(
        getattr(logging, level.upper(), logging.INFO)
    )
