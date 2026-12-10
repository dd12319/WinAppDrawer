"""自绘的基础控件：幽灵按钮、分类胶囊条、页码指示器、轻提示。

全部自绘而不是用 QSS 堆样式，是为了精确控制透明度 —— 悬浮窗是半透明的，
系统控件的默认背景会把毛玻璃彻底盖住，看起来就很"重"。
"""
from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve, QPoint, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

from ..theme import Theme
from . import glyphs


def rgba(rgb: tuple[int, ...]) -> QColor:
    if len(rgb) == 4:
        return QColor(int(rgb[0]), int(rgb[1]), int(rgb[2]), int(rgb[3]))
    return QColor(int(rgb[0]), int(rgb[1]), int(rgb[2]))


class GhostButton(QWidget):
    """只有图标+文字、悬停才浮现浅色背景的按钮。"""

    clicked = Signal()

    def __init__(
        self,
        glyph: str,
        text: str = "",
        theme: Theme | None = None,
        glyph_size: int = 14,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._glyph = glyph
        self._text = text
        self._theme = theme
        self._glyph_size = glyph_size
        self._hover = False
        self._pressed = False
        self._danger = False
        self._active = False
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setFocusPolicy(Qt.NoFocus)

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.update()

    def set_glyph(self, glyph: str) -> None:
        self._glyph = glyph
        self.update()

    def set_active(self, active: bool) -> None:
        self._active = active
        self.update()

    def set_text(self, text: str) -> None:
        self._text = text
        self.updateGeometry()
        self.update()

    def set_danger(self, danger: bool) -> None:
        self._danger = danger
        self.update()

    def sizeHint(self) -> QSize:
        fm = QFontMetrics(self.font())
        w = 10 + self._glyph_size
        if self._text:
            w += 6 + fm.horizontalAdvance(self._text)
        w += 12
        return QSize(max(34, w), 30)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self._pressed = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._pressed = True
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        was = self._pressed
        self._pressed = False
        self.update()
        if was and event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._theme is None:
            return
        t = self._theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)

        if self._pressed:
            bg = rgba(t.tile_pressed_rgba)
        elif self._hover:
            bg = rgba(t.tile_hover_rgba)
        elif self._active:
            bg = rgba(t.chip_active_rgba)
        else:
            bg = QColor(0, 0, 0, 0)
        if bg.alpha() > 0:
            path = QPainterPath()
            path.addRoundedRect(r, 9.0, 9.0)
            p.fillPath(path, bg)

        if self._danger and self._hover:
            color = t.color('danger')
        elif self._active:
            color = t.color('accent')
        else:
            color = t.color('text_primary') if self._hover else t.color('text_secondary')

        x = r.left() + 10
        if self._glyph:
            g = QRectF(x, r.center().y() - self._glyph_size / 2,
                       self._glyph_size, self._glyph_size)
            glyphs.draw_glyph(p, self._glyph, g, color, 2.0)
            x += self._glyph_size + 6
        if self._text:
            p.setPen(color)
            f = QFont(self.font())
            f.setPixelSize(12)
            p.setFont(f)
            p.drawText(
                QRectF(x, r.top(), r.right() - x - 8, r.height()),
                Qt.AlignVCenter | Qt.AlignLeft,
                self._text,
            )
        p.end()


class LayerBar(QWidget):
    """三层抽屉分段切换栏：软件 | 文档 | 文件夹。"""

    changed = Signal(str)

    ITEMS: tuple[tuple[str, str, str], ...] = (
        ("apps", "软件", "grid"),
        ("docs", "文档", "doc"),
        ("folders", "文件夹", "folder"),
    )

    def __init__(self, theme: Theme | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._current = "apps"
        self._hover = -1
        self._counts: dict[str, int] = {}
        self.setMouseTracking(True)
        self.setFixedHeight(32)
        self.setFocusPolicy(Qt.NoFocus)

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.update()

    def set_current(self, layer: str) -> None:
        if layer != self._current:
            self._current = layer
            self.update()

    def current(self) -> str:
        return self._current

    def set_counts(self, counts: dict[str, int]) -> None:
        self._counts = dict(counts)
        self.update()

    def _segment_rect(self, index: int) -> QRectF:
        pad = 3.0
        n = len(self.ITEMS)
        w = max(1.0, (self.width() - pad * 2) / n)
        return QRectF(pad + index * w, pad, w, self.height() - pad * 2)

    def _index_at(self, x: float) -> int:
        for i in range(len(self.ITEMS)):
            r = self._segment_rect(i)
            if r.left() <= x <= r.right():
                return i
        return -1

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        idx = self._index_at(event.position().x())
        if idx != self._hover:
            self._hover = idx
            self.setCursor(Qt.PointingHandCursor if idx >= 0 else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = -1
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.LeftButton:
            return
        idx = self._index_at(event.position().x())
        if idx >= 0:
            layer = self.ITEMS[idx][0]
            if layer != self._current:
                self._current = layer
                self.update()
                self.changed.emit(layer)

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._theme is None:
            return
        t = self._theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        track = QPainterPath()
        track.addRoundedRect(outer, 10.0, 10.0)
        p.fillPath(track, rgba(t.input_bg_rgba))
        p.setPen(rgba(t.input_border_rgba))
        p.drawPath(track)

        f = QFont(self.font())
        f.setPixelSize(11)
        p.setFont(f)
        fm = QFontMetrics(f)

        for i, (layer, label, glyph_name) in enumerate(self.ITEMS):
            r = self._segment_rect(i)
            active = layer == self._current
            if active:
                pill = QPainterPath()
                pill.addRoundedRect(r, 7.5, 7.5)
                p.fillPath(pill, rgba(t.chip_active_rgba))
                fg = t.color("chip_active_text")
                f.setWeight(QFont.DemiBold)
            else:
                if i == self._hover:
                    pill = QPainterPath()
                    pill.addRoundedRect(r, 7.5, 7.5)
                    p.fillPath(pill, rgba(t.tile_hover_rgba))
                    fg = t.color("text_primary")
                else:
                    fg = t.color("chip_text")
                f.setWeight(QFont.Normal)
            p.setFont(f)

            cnt = self._counts.get(layer, 0)
            full_text = f"{label} {cnt}" if cnt else label
            icon_sz = 12.0
            gap = 4.0
            tw = float(fm.horizontalAdvance(full_text))
            if tw + icon_sz + gap + 8 > r.width():
                full_text = label
                tw = float(fm.horizontalAdvance(full_text))
            show_icon = (tw + icon_sz + gap + 6) <= r.width()
            group_w = tw + (icon_sz + gap if show_icon else 0.0)
            gx = r.left() + (r.width() - group_w) / 2.0
            if show_icon:
                icon_color = t.color("accent") if active else fg
                glyphs.draw_glyph(
                    p, glyph_name,
                    QRectF(gx, r.center().y() - icon_sz / 2.0, icon_sz, icon_sz),
                    icon_color, 1.8,
                )
                gx += icon_sz + gap
            p.setPen(fg)
            p.drawText(
                QRectF(gx, r.top(), tw + 4.0, r.height()),
                Qt.AlignVCenter | Qt.AlignLeft,
                full_text,
            )
        p.end()


class ChipBar(QWidget):
    """分类胶囊条。放不下时可以滚轮/拖动横向滚动，并自动把当前项滚进视野。"""

    changed = Signal(str)

    CHIP_H = 26
    GAP = 6
    PAD = 2

    def __init__(self, theme: Theme | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._items: list[tuple[str, str, bool]] = []  # (id, label, enabled)
        self._widths: list[int] = []
        self._current = ""
        self._hover = -1
        self._offset = 0.0
        self._selected_x = 0.0
        self._drag_from: QPoint | None = None
        self._drag_start_offset = 0.0
        self._moved = False
        self.setMouseTracking(True)
        self.setCursor(Qt.ArrowCursor)
        self.setMinimumHeight(self.CHIP_H + 6)
        self.setMaximumHeight(self.CHIP_H + 6)
        self._anim = QPropertyAnimation(self, b"scrollOffset", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    # -------------------------------------------------- Qt property for anim
    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, value: float) -> None:
        self._offset = float(value)
        self.update()

    from PySide6.QtCore import Property as _Property

    scrollOffset = _Property(float, _get_offset, _set_offset)

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.update()

    def set_items(self, items: list[tuple[str, str]]) -> None:
        self._items = [(i, label, True) for i, label in items]
        self._measure()

    def set_counts(self, counts: dict[str, int]) -> None:
        """把数量拼到标签后面，例如「AI 12」。"""
        out: list[tuple[str, str, bool]] = []
        for cid, label, enabled in self._items:
            base = label.split("  ")[0]
            n = counts.get(cid, 0)
            out.append((cid, f"{base}  {n}" if n else base, enabled))
        self._items = out
        self._measure()
        self.update()

    def set_current(self, category_id: str, animate: bool = True) -> None:
        if self._current == category_id:
            return
        self._current = category_id
        self._scroll_to_current(animate)
        self.update()

    def current(self) -> str:
        return self._current

    # ------------------------------------------------------------- geometry
    def _measure(self) -> None:
        fm = QFontMetrics(self._chip_font())
        self._widths = [
            fm.horizontalAdvance(label) + 22 + (17 if cid == "fav" else 0)
            for cid, label, _en in self._items
        ]
        self.updateGeometry()
        self._clamp()

    def _chip_font(self) -> QFont:
        f = QFont(self.font())
        f.setPixelSize(11)
        return f

    def _total_width(self) -> float:
        if not self._widths:
            return 0.0
        return sum(self._widths) + self.GAP * (len(self._widths) - 1) + self.PAD * 2

    def _chip_x(self, index: int) -> float:
        x = self.PAD
        for i in range(index):
            x += self._widths[i] + self.GAP
        return x

    def _clamp(self) -> None:
        limit = max(0.0, self._total_width() - self.width())
        self._offset = max(0.0, min(self._offset, limit))

    def _scroll_to_current(self, animate: bool = True) -> None:
        try:
            idx = [c for c, _l, _e in self._items].index(self._current)
        except ValueError:
            return
        x = self._chip_x(idx)
        w = self._widths[idx]
        view = float(self.width())
        target = self._offset
        if x - self._offset < 0:
            target = x
        elif x + w - self._offset > view:
            target = x + w - view
        limit = max(0.0, self._total_width() - view)
        target = max(0.0, min(target, limit))
        if animate:
            self._anim.stop()
            self._anim.setStartValue(self._offset)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._offset = target
            self.update()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._clamp()
        self._scroll_to_current(animate=False)

    # ---------------------------------------------------------------- events
    def _index_at(self, x: float) -> int:
        local = x + self._offset
        for i in range(len(self._widths)):
            cx = self._chip_x(i)
            if cx <= local <= cx + self._widths[i]:
                return i
        return -1

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._drag_from = event.position().toPoint()
            self._drag_start_offset = self._offset
            self._moved = False

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        idx = self._index_at(event.position().x())
        if idx != self._hover:
            self._hover = idx
            self.setCursor(
                Qt.PointingHandCursor if idx >= 0 else Qt.ArrowCursor
            )
            self.update()
        if self._drag_from is not None and event.buttons() & Qt.LeftButton:
            dx = event.position().x() - self._drag_from.x()
            if abs(dx) > 4:
                self._moved = True
            if self._moved:
                self._anim.stop()
                self._offset = max(
                    0.0,
                    min(
                        self._drag_start_offset - dx,
                        max(0.0, self._total_width() - self.width()),
                    ),
                )
                self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and not self._moved:
            idx = self._index_at(event.position().x())
            if idx >= 0:
                cid = self._items[idx][0]
                if cid != self._current:
                    self._current = cid
                    self._scroll_to_current()
                    self.update()
                    self.changed.emit(cid)
        self._drag_from = None
        self._moved = False

    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = event.angleDelta().y() or event.angleDelta().x()
        if delta == 0:
            return
        self._anim.stop()
        self._offset = max(
            0.0,
            min(
                self._offset - delta * 0.5,
                max(0.0, self._total_width() - self.width()),
            ),
        )
        self.update()
        event.accept()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = -1
        self.update()
        super().leaveEvent(event)

    # --------------------------------------------------------------- paint
    def paintEvent(self, event) -> None:  # noqa: N802
        if self._theme is None:
            return
        t = self._theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setClipRect(self.rect())

        f = self._chip_font()
        p.setFont(f)
        fm = QFontMetrics(f)

        for i, (cid, label, _en) in enumerate(self._items):
            x = self._chip_x(i) - self._offset
            w = self._widths[i]
            r = QRectF(x, self.PAD, float(w), float(self.CHIP_H))
            if cid == self._current:
                self._selected_x = x
            if r.right() < -4 or r.left() > self.width() + 4:
                continue
            active = cid == self._current
            if active:
                bg = rgba(t.chip_active_rgba)
                fg = t.color('chip_active_text')
            elif i == self._hover:
                bg = rgba(t.tile_hover_rgba)
                fg = t.color('text_primary')
            else:
                bg = rgba(t.chip_bg_rgba)
                fg = t.color('chip_text')

            path = QPainterPath()
            path.addRoundedRect(r, r.height() / 2, r.height() / 2)
            p.fillPath(path, bg)

            star_w = 11.0 if cid == "fav" else 0.0
            label_w = float(fm.horizontalAdvance(label))
            group_w = label_w + (star_w + 5.0 if star_w else 0.0)
            gx = r.left() + (r.width() - group_w) / 2.0
            if star_w:
                glyphs.draw_glyph(
                    p, "star",
                    QRectF(gx, r.center().y() - star_w / 2, star_w, star_w),
                    fg, 1.5,
                )
                gx += star_w + 5.0
            p.setPen(fg)
            p.drawText(
                QRectF(gx, r.top(), label_w + 2.0, r.height()),
                Qt.AlignVCenter | Qt.AlignLeft,
                label,
            )

        # 还有更多分类没露出来时，在两端画个箭头，提示可以横向滚动
        limit = self._total_width() - self.width()
        if limit > 1.0:
            hint_color = t.color("text_muted")
            cy = self.PAD + self.CHIP_H / 2
            if self._offset > 1.0:
                glyphs.draw_glyph(
                    p, "chevron_left",
                    QRectF(1.0, cy - 5.0, 10.0, 10.0), hint_color, 2.2,
                )
            if self._offset < limit - 1.0:
                glyphs.draw_glyph(
                    p, "chevron_right",
                    QRectF(self.width() - 11.0, cy - 5.0, 10.0, 10.0),
                    hint_color, 2.2,
                )
        p.end()


class PageDots(QWidget):
    """页面指示器 ● ○ ○，点一下直接跳页。"""

    clicked = Signal(int)

    def __init__(self, theme: Theme | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._pages = 0
        self._current = 0
        self._hover = -1
        self.setMouseTracking(True)
        self.setFixedHeight(16)

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.update()

    def set_pages(self, pages: int, current: int = 0) -> None:
        self._pages = max(0, pages)
        self._current = max(0, min(current, max(0, pages - 1)))
        self.update()

    def _dot_r(self) -> float:
        return 3.0 if self._pages <= 12 else 2.2

    def _positions(self) -> list[float]:
        r = self._dot_r()
        gap = r * 2.6
        total = self._pages * (r * 2) + max(0, self._pages - 1) * (gap - r * 2)
        start = (self.width() - total) / 2 + r
        return [start + i * gap for i in range(self._pages)]

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        r = self._dot_r()
        hover = -1
        for i, x in enumerate(self._positions()):
            if abs(event.position().x() - x) <= r + 3:
                hover = i
                break
        if hover != self._hover:
            self._hover = hover
            self.setCursor(Qt.PointingHandCursor if hover >= 0 else Qt.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.LeftButton:
            return
        r = self._dot_r()
        for i, x in enumerate(self._positions()):
            if abs(event.position().x() - x) <= r + 3:
                self.clicked.emit(i)
                return

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._theme is None or self._pages <= 1:
            return
        t = self._theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        r = self._dot_r()
        cy = self.height() / 2
        for i, x in enumerate(self._positions()):
            if i == self._current:
                p.setBrush(t.color('indicator_on'))
                rr = r * 1.05
            elif i == self._hover:
                p.setBrush(t.color('indicator_off').lighter(160))
                rr = r
            else:
                p.setBrush(t.color('indicator_off'))
                rr = r
            p.drawEllipse(QRectF(x - rr, cy - rr, rr * 2, rr * 2))
        p.end()


class Toast(QWidget):
    """窗口内的一条轻提示，2 秒后自己淡出。"""

    def __init__(self, theme: Theme | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._text = ""
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.hide()
        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(0.0)
        self.setGraphicsEffect(self._effect)
        self._anim = QPropertyAnimation(self._effect, b"opacity", self)
        self._anim.setDuration(220)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade_out)

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme

    def show_message(self, text: str, msec: int = 1900) -> None:
        self._text = text
        fm = QFontMetrics(self.font())
        w = min(fm.horizontalAdvance(text) + 32, max(160, (self.parent().width() if self.parent() else 260) - 24))
        self.setFixedSize(w, 32)
        self._reposition()
        self.show()
        self.raise_()
        self._anim.stop()
        self._anim.setStartValue(self._effect.opacity())
        self._anim.setEndValue(1.0)
        self._anim.start()
        self._timer.start(msec)

    def _reposition(self) -> None:
        parent = self.parentWidget()
        if not parent:
            return
        self.move(
            int((parent.width() - self.width()) / 2),
            int(parent.height() - self.height() - 58),
        )

    def _fade_out(self) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._effect.opacity())
        self._anim.setEndValue(0.0)
        self._anim.start()
        self._anim.finished.connect(self._maybe_hide)

    def _maybe_hide(self) -> None:
        try:
            self._anim.finished.disconnect(self._maybe_hide)
        except (RuntimeError, TypeError):
            pass
        if self._effect.opacity() < 0.05:
            self.hide()

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._theme is None:
            return
        t = self._theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        path = QPainterPath()
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path.addRoundedRect(r, 9.0, 9.0)
        base = QColor(t.panel_rgb[0], t.panel_rgb[1], t.panel_rgb[2], 235)
        p.fillPath(path, base)
        p.setPen(QColor(*t.border_rgba))
        p.drawPath(path)
        p.setPen(t.color('text_primary'))
        f = QFont(self.font())
        f.setPixelSize(12)
        p.setFont(f)
        p.drawText(self.rect(), Qt.AlignCenter, self._text)
        p.end()
