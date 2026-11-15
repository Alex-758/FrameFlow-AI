"""诊断脚本：复现 UI 流程卡死点，90 秒后自动转储所有线程栈。"""
from __future__ import annotations

import faulthandler
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_pipeline import _generate_sample  # noqa: E402


def main() -> int:
    tmp = TemporaryDirectory(prefix="ff_dbg_")
    os.environ["FRAMEFLOW_CONFIG_DIR"] = str(Path(tmp.name) / "config")
    os.environ["FRAMEFLOW_DATA_DIR"] = str(Path(tmp.name) / "data")

    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication

    app = QApplication([])

    faulthandler.dump_traceback_later(90, exit=True)

    from gui.app_context import AppContext
    from gui.main_window import MainWindow

    ctx = AppContext()
    ctx.settings.set("models.directory", "")  # 仅直通
    window = MainWindow(ctx)
    window.resize(1600, 1000)
    print("[dbg] window built", flush=True)

    sample = _generate_sample(Path(tmp.name), "dbg_src.mp4", duration=2)
    print("[dbg] sample ready", flush=True)

    page = window.process_page
    page._import_card.load_video(sample)
    print("[dbg] video loaded", flush=True)

    page._enhance.engine_combo.setCurrentIndex(0)
    print("[dbg] passthrough selected", flush=True)

    page._start_task()
    print("[dbg] task started", flush=True)

    loop = QEventLoop()
    QTimer.singleShot(60_000, loop.quit)
    loop.exec()
    print("[dbg] finished waiting; state =", page._task_panel._current_state, flush=True)
    faulthandler.cancel_dump_traceback_later()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
