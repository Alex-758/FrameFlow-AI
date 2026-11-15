"""PyInstaller 打包脚本（阶段 6）。

产物：dist/FrameFlowAI/ 目录版（onedir，启动快、便于随包分发 FFmpeg）。
包含：默认配置、模型注册表、两套主题 QSS；FFmpeg 由调用方复制到
dist/FrameFlowAI/bin/ffmpeg/（本脚本末尾自动尝试复制项目 bin/ffmpeg）。

用法：
    .venv/Scripts/python tools/build_exe.py          # 构建
    dist/FrameFlowAI/FrameFlowAI.exe --smoke         # 冒烟（2.5 秒自动退出）
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"
DIST_APP = ROOT / "dist" / "FrameFlowAI"


def build() -> int:
    if not VENV_PY.exists():
        print("[build] 未找到 .venv，请先创建虚拟环境", file=sys.stderr)
        return 1

    sep = ";" if sys.platform == "win32" else ":"
    cmd = [
        str(VENV_PY), "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--name", "FrameFlowAI",
        "--windowed",                # GUI 应用，不弹控制台
        "--add-data", f"config/defaults.json{sep}config",
        "--add-data", f"models/model_registry.json{sep}models",
        "--add-data", f"assets/icon.png{sep}assets",
        "--add-data", f"gui/styles/light.qss{sep}gui/styles",
        "--add-data", f"gui/styles/dark.qss{sep}gui/styles",
        "--hidden-import", "PySide6.QtMultimedia",
        "--hidden-import", "PySide6.QtMultimediaWidgets",
        "main.py",
    ]
    print("[build]", " ".join(cmd))
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode != 0:
        return result.returncode

    # FFmpeg 随包复制（供运行时查找顺序第 3 级使用）
    src = ROOT / "bin" / "ffmpeg"
    dst = DIST_APP / "bin" / "ffmpeg"
    if src.is_dir():
        dst.mkdir(parents=True, exist_ok=True)
        for exe in ("ffmpeg.exe", "ffprobe.exe"):
            if (src / exe).is_file():
                shutil.copy2(src / exe, dst / exe)
        print(f"[build] FFmpeg 已随包复制 → {dst}")
    else:
        print("[build] 警告：项目 bin/ffmpeg 不存在，打包产物将依赖 PATH 中的 FFmpeg")
    print(f"[build] 完成：{DIST_APP / 'FrameFlowAI.exe'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(build())
