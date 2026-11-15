"""主题系统：QSS 文件加载与应用。

浅色为默认主题（与 UI 规格一致），深色为可选；切换通过
AppContext.apply_theme() 立即作用于 QApplication 并持久化到设置。
"""
from __future__ import annotations

from pathlib import Path

_STYLES_DIR = Path(__file__).resolve().parent

# 主题名 -> QSS 文件（键即 settings["appearance.theme"] 的合法值）
THEME_FILES: dict[str, str] = {
    "light": "light.qss",
    "dark": "dark.qss",
}

# 设置页下拉框显示名
THEME_DISPLAY: dict[str, str] = {
    "light": "浅色（默认）",
    "dark": "深色",
}

DEFAULT_THEME = "light"


def normalize_theme(theme: str | None) -> str:
    return theme if theme in THEME_FILES else DEFAULT_THEME


def load_qss(theme: str) -> str:
    theme = normalize_theme(theme)
    qss_path = _STYLES_DIR / THEME_FILES[theme]
    return qss_path.read_text(encoding="utf-8")
