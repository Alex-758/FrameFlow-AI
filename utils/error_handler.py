"""全局异常兜底：未捕获异常一律记录日志（含完整堆栈），不惊扰进程。

本模块保持无 GUI 依赖；界面弹窗由 gui.dialogs.error_dialog 提供，
main.py 安装钩子时通过回调把两者连起来。
"""
from __future__ import annotations

import sys
import threading
import traceback
from typing import Callable

from core.exceptions import FrameFlowError
from utils.logger import get_logger

log = get_logger("frameflow.error")

UncaughtCallback = Callable[[BaseException, str], None]


def user_friendly_message(exc: BaseException) -> str:
    """异常 → 用户可读文案：业务异常用其 user_message，其余用通用文案。"""
    if isinstance(exc, FrameFlowError):
        return exc.user_message
    return "发生意外错误，操作未完成。详细信息已写入日志。"


def format_traceback(exc: BaseException) -> str:
    return "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).strip()


def install_global_handlers(on_uncaught: UncaughtCallback | None = None) -> None:
    """接管主线程与子线程的未捕获异常。"""

    def _report(exc: BaseException) -> None:
        log.error("未捕获异常：%s\n%s", type(exc).__name__, format_traceback(exc))
        if on_uncaught is not None:
            try:
                on_uncaught(exc, user_friendly_message(exc))
            except Exception:  # 回调自身不能再抛
                log.error("异常回调执行失败\n%s", format_traceback(sys.exc_info()[1]))

    def _sys_hook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        _report(exc_value)

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        _report(args.exc_value or Exception(args.exc_type))

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook
    log.debug("全局异常钩子已安装")
