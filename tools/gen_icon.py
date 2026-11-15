"""生成应用图标：简约风 —— 蓝色圆角方块 + 白色“帧→帧”运动符号。

产物：assets/icon.png（256×256，供窗口图标与打包资源）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)


def render(size: int = 256) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    s = size / 256.0

    # 圆角方块底（纵向微渐变，克制不花哨）
    radius = int(56 * s)
    grad = QLinearGradient(0, 0, 0, size)
    grad.setColorAt(0.0, QColor("#3572ff"))
    grad.setColorAt(1.0, QColor("#1d4fd8"))
    p.setPen(QPen(Qt.PenStyle.NoPen))
    p.setBrush(grad)
    p.drawRoundedRect(0, 0, size, size, radius, radius)

    # 两层“帧”轮廓：后帧浅、前帧实，表达逐帧处理
    pen_back = QPen(QColor(255, 255, 255, 90), 10 * s)
    pen_back.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen_back)
    p.setBrush(Qt.BrushStyle.NoBrush)
    back = QPainterPath()
    back.addRoundedRect(52 * s, 66 * s, 120 * s, 120 * s, 18 * s, 18 * s)
    p.drawPath(back)

    front = QPainterPath()
    pen_front = QPen(QColor(255, 255, 255, 235), 14 * s)
    pen_front.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen_front)
    front.addRoundedRect(96 * s, 96 * s, 120 * s, 120 * s, 18 * s, 18 * s)
    p.drawPath(front)

    # 播放三角（实心，位于前帧中心）
    p.setPen(QPen(Qt.PenStyle.NoPen))
    p.setBrush(QColor(255, 255, 255))
    cx, cy = 150 * s, 156 * s
    triangle = [
        QPointF(cx - 22 * s, cy - 30 * s),
        QPointF(cx + 34 * s, cy),
        QPointF(cx - 22 * s, cy + 30 * s),
    ]
    p.drawPolygon(triangle)

    p.end()
    return pixmap


def main() -> int:
    _app = QGuiApplication([])  # noqa: F841 QPixmap 需要 GUI 应用实例
    out = ROOT / "assets" / "icon.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    icon = render(256)
    icon.save(str(out))
    print(f"[icon] {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
