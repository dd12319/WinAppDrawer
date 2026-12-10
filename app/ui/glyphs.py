"""矢量小图标。

不依赖任何图片资源，全部用 QPainter 画出来 —— 打包成单文件 exe 时
不会有资源丢失问题，也能跟着主题颜色走。
每个图标都在 24×24 的逻辑坐标系里定义，再缩放到目标矩形。
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF

BASE = 24.0
GLYPHS = {
    "plus", "minus", "dots", "gear", "close", "search", "chevron_left",
    "chevron_right", "star", "star_outline", "folder", "tray", "refresh",
    "sort", "check", "external", "info", "trash", "edit", "move", "grid",
    "doc", "list", "eye", "eye_off",
}


def _pen(color: QColor, width: float) -> QPen:
    pen = QPen(color)
    pen.setWidthF(width)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


def _star_path() -> QPainterPath:
    path = QPainterPath()
    cx, cy, outer, inner = 12.0, 12.6, 9.4, 4.0
    pts: list[QPointF] = []
    for i in range(10):
        angle = -math.pi / 2 + i * math.pi / 5
        r = outer if i % 2 == 0 else inner
        pts.append(QPointF(cx + r * math.cos(angle), cy + r * math.sin(angle)))
    path.moveTo(pts[0])
    for p in pts[1:]:
        path.lineTo(p)
    path.closeSubpath()
    return path


_STAR = _star_path()


def draw_glyph(
    painter: QPainter,
    name: str,
    rect: QRectF,
    color: QColor,
    width: float = 1.9,
    filled_star: bool = True,
) -> None:
    """把名为 name 的图标画进 rect。"""
    if name not in GLYPHS or rect.width() <= 0 or rect.height() <= 0:
        return
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    side = min(rect.width(), rect.height())
    painter.translate(rect.center().x() - side / 2, rect.center().y() - side / 2)
    painter.scale(side / BASE, side / BASE)

    pen = _pen(color, width)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)

    if name == "plus":
        painter.drawLine(QPointF(12, 5), QPointF(12, 19))
        painter.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif name == "minus":
        painter.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif name == "dots":
        painter.setBrush(color)
        painter.setPen(Qt.NoPen)
        for y in (4.6, 12.0, 19.4):
            painter.drawEllipse(QPointF(12, y), 1.9, 1.9)
    elif name == "gear":
        painter.drawEllipse(QPointF(12, 12), 3.4, 3.4)
        for i in range(8):
            a = i * math.pi / 4
            r1, r2 = 6.6, 9.6
            painter.drawLine(
                QPointF(12 + r1 * math.cos(a), 12 + r1 * math.sin(a)),
                QPointF(12 + r2 * math.cos(a), 12 + r2 * math.sin(a)),
            )
    elif name == "close":
        painter.drawLine(QPointF(6, 6), QPointF(18, 18))
        painter.drawLine(QPointF(18, 6), QPointF(6, 18))
    elif name == "search":
        painter.drawEllipse(QPointF(10.5, 10.5), 6.0, 6.0)
        painter.drawLine(QPointF(15.0, 15.0), QPointF(20.0, 20.0))
    elif name == "chevron_left":
        painter.drawPolyline(QPolygonF([QPointF(15, 5), QPointF(8.5, 12), QPointF(15, 19)]))
    elif name == "chevron_right":
        painter.drawPolyline(QPolygonF([QPointF(9, 5), QPointF(15.5, 12), QPointF(9, 19)]))
    elif name in ("star", "star_outline"):
        if name == "star" and filled_star:
            painter.setBrush(color)
            painter.setPen(Qt.NoPen)
            painter.drawPath(_STAR)
        else:
            painter.drawPath(_STAR)
    elif name == "folder":
        path = QPainterPath()
        path.moveTo(3.5, 7.5)
        path.lineTo(3.5, 19.5)
        path.lineTo(20.5, 19.5)
        path.lineTo(20.5, 9.0)
        path.lineTo(11.5, 9.0)
        path.lineTo(9.0, 6.0)
        path.lineTo(5.0, 6.0)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "tray":
        painter.drawLine(QPointF(4, 13.5), QPointF(4, 19.5))
        painter.drawLine(QPointF(4, 19.5), QPointF(20, 19.5))
        painter.drawLine(QPointF(20, 19.5), QPointF(20, 13.5))
        painter.drawPolyline(
            QPolygonF([QPointF(7.5, 10.5), QPointF(12, 15), QPointF(16.5, 10.5)])
        )
        painter.drawLine(QPointF(12, 4), QPointF(12, 14.4))
    elif name == "refresh":
        path = QPainterPath()
        path.arcMoveTo(QRectF(3.5, 3.5, 17, 17), 60)
        path.arcTo(QRectF(3.5, 3.5, 17, 17), 60, 270)
        painter.drawPath(path)
        painter.drawPolyline(
            QPolygonF([QPointF(14.0, 2.6), QPointF(16.6, 6.6), QPointF(12.2, 7.2)])
        )
    elif name == "sort":
        for y, x2 in ((7.0, 17.0), (12.0, 14.0), (17.0, 11.0)):
            painter.drawLine(QPointF(6, y), QPointF(x2, y))
    elif name == "check":
        painter.drawPolyline(
            QPolygonF([QPointF(5, 12.6), QPointF(10, 17.6), QPointF(19, 6.6)])
        )
    elif name == "external":
        painter.drawPolyline(
            QPolygonF([QPointF(13, 4.5), QPointF(19.5, 4.5), QPointF(19.5, 11)])
        )
        painter.drawLine(QPointF(19.5, 4.5), QPointF(11, 13))
        painter.drawPolyline(
            QPolygonF(
                [QPointF(17, 14.5), QPointF(17, 19.5), QPointF(4.5, 19.5), QPointF(4.5, 7)]
            )
        )
    elif name == "info":
        painter.drawEllipse(QPointF(12, 12), 8.4, 8.4)
        painter.drawLine(QPointF(12, 11), QPointF(12, 16.6))
        painter.setBrush(color)
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(12, 7.8), 1.15, 1.15)
    elif name == "trash":
        painter.drawLine(QPointF(4.5, 7.0), QPointF(19.5, 7.0))
        painter.drawPolyline(
            QPolygonF(
                [
                    QPointF(7.0, 7.0),
                    QPointF(7.8, 19.5),
                    QPointF(16.2, 19.5),
                    QPointF(17.0, 7.0),
                ]
            )
        )
        painter.drawLine(QPointF(9.5, 4.5), QPointF(14.5, 4.5))
        painter.drawLine(QPointF(10, 10.5), QPointF(10.6, 16))
        painter.drawLine(QPointF(14, 10.5), QPointF(13.4, 16))
    elif name == "edit":
        painter.drawPolyline(
            QPolygonF(
                [QPointF(4.5, 19.5), QPointF(16.5, 7.5), QPointF(19.5, 10.5), QPointF(7.5, 22.0)]
            )
        )
        painter.drawLine(QPointF(15.0, 6.0), QPointF(18.0, 9.0))
        painter.drawPolyline(
            QPolygonF([QPointF(4.5, 19.5), QPointF(6.5, 15.0), QPointF(9.0, 17.5)])
        )
    elif name == "move":
        painter.drawPolyline(
            QPolygonF(
                [QPointF(4.5, 8.5), QPointF(11.0, 8.5), QPointF(13.0, 11.0), QPointF(19.5, 11.0)]
            )
        )
        painter.drawLine(QPointF(4.5, 8.5), QPointF(4.5, 19.5))
        painter.drawLine(QPointF(4.5, 19.5), QPointF(19.5, 19.5))
        painter.drawLine(QPointF(19.5, 19.5), QPointF(19.5, 11.0))
        painter.drawPolyline(
            QPolygonF([QPointF(15.0, 4.0), QPointF(19.0, 7.5), QPointF(15.0, 11.0)])
        )
    elif name == "grid":
        for r in range(3):
            for c in range(3):
                painter.drawRect(QRectF(4.5 + c * 5.6, 4.5 + r * 5.6, 4.0, 4.0))
    elif name == "doc":
        path = QPainterPath()
        path.moveTo(6.0, 3.5)
        path.lineTo(14.5, 3.5)
        path.lineTo(19.0, 8.0)
        path.lineTo(19.0, 20.5)
        path.lineTo(6.0, 20.5)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawPolyline(
            QPolygonF([QPointF(14.2, 3.8), QPointF(14.2, 8.2), QPointF(18.7, 8.2)])
        )
        painter.drawLine(QPointF(9.0, 12.2), QPointF(16.0, 12.2))
        painter.drawLine(QPointF(9.0, 16.0), QPointF(14.5, 16.0))
    elif name == "list":
        for y in (6.5, 12.0, 17.5):
            painter.setBrush(color)
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(QPointF(5.6, y), 1.35, 1.35)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(pen)
            painter.drawLine(QPointF(9.5, y), QPointF(19.5, y))
    elif name in ("eye", "eye_off"):
        path = QPainterPath()
        path.moveTo(2.8, 12.0)
        path.quadTo(12.0, 4.2, 21.2, 12.0)
        path.quadTo(12.0, 19.8, 2.8, 12.0)
        painter.drawPath(path)
        painter.drawEllipse(QPointF(12.0, 12.0), 2.8, 2.8)
        if name == "eye_off":
            painter.drawLine(QPointF(4.2, 4.2), QPointF(19.8, 19.8))
    painter.restore()
