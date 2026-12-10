"""软件磁贴与分页网格。

一个分类里软件太多就自动翻页；滚轮、拖动、点页面指示器、方向键四种方式都能翻。
"""
from __future__ import annotations

import datetime
import math
import os
from typing import Optional

from PySide6.QtCore import (
    QEasingCurve, QEvent, QPoint, QPropertyAnimation, QRect, QRectF, QSize, Qt,
    Signal,
)
from PySide6.QtGui import QColor, QDrag, QFont, QFontMetrics, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QAbstractItemView, QGridLayout, QListWidget, QListWidgetItem, QStackedLayout,
    QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from .. import icons
from ..db import App, DrawerItem, LAYER_DOCS, LAYER_FOLDERS
from ..theme import Theme
from . import glyphs
from .widgets import PageDots, rgba

MIME_APP_ID = "application/x-winappdrawer-app"

# (图标尺寸, 单格宽, 单格高)
TILE_PRESETS: dict[str, tuple[int, int, int]] = {
    "small": (36, 64, 64),
    "medium": (46, 78, 74),
    "large": (54, 90, 84),
}

DRAG_THRESHOLD = 8


class AppTile(QWidget):
    """一个软件磁贴：图标 + 名称，悬停高亮，单击启动，右键菜单，可拖出。"""

    activated = Signal(int)
    context_requested = Signal(int, QPoint)
    drag_requested = Signal(int, QPoint)

    def __init__(
        self,
        app: App,
        icon_size: int,
        theme: Theme | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.app = app
        self._icon_size = icon_size
        self._theme = theme
        self._hover = False
        self._pressed = False
        self._drag_origin: Optional[QPoint] = None
        self._pixmap = None
        self._load_pixmap()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.NoFocus)
        tip = app.name
        if app.path:
            tip += f"\n{app.path}"
        cat = getattr(app, "category_id", "")
        if cat:
            tip += f"\n分类：{cat}"
        elif getattr(app, "layer", "") == LAYER_DOCS:
            grp = getattr(app, "doc_group", "")
            if grp:
                tip += f"\n类型：{grp}"
        elif getattr(app, "layer", "") == LAYER_FOLDERS:
            src = "桌面文件夹" if getattr(app, "source", "") == "desktop" else "已添加目录"
            tip += f"\n来源：{src}"
        self.setToolTip(tip)

    # ------------------------------------------------------------------ 数据
    def _load_pixmap(self) -> None:
        size = self._icon_size
        raw = icons.pixmap_for(self.app.icon_source or self.app.path, self.app.name, size)
        self._pixmap = icons.scaled(raw, size) if not raw.isNull() else None

    def set_app(self, app: App) -> None:
        self.app = app
        self._load_pixmap()
        self.update()

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.update()

    def set_icon_size(self, size: int) -> None:
        self._icon_size = size
        self._load_pixmap()
        self.update()

    def set_cell(self, w: int, h: int) -> None:
        self.setFixedSize(w, h)
        self.update()

    def refresh_icon(self) -> None:
        self._load_pixmap()
        self.update()

    # ------------------------------------------------------------------ 事件
    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self._pressed = False
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._pressed = True
            self._drag_origin = event.position().toPoint()
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_origin is None or not (event.buttons() & Qt.LeftButton):
            return
        delta = event.position().toPoint() - self._drag_origin
        if math.hypot(delta.x(), delta.y()) >= DRAG_THRESHOLD:
            origin = self._drag_origin
            self._drag_origin = None
            self._pressed = False
            self.update()
            self.drag_requested.emit(self.app.id, origin)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        was = self._pressed
        self._pressed = False
        self._drag_origin = None
        self.update()
        if was and event.button() == Qt.LeftButton:
            self.activated.emit(self.app.id)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        self.context_requested.emit(self.app.id, event.globalPos())

    # ------------------------------------------------------------------ 绘制
    def paintEvent(self, event) -> None:  # noqa: N802
        if self._theme is None:
            return
        t = self._theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)

        if self.app.missing:
            p.setOpacity(0.45)

        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        if self._pressed:
            bg = rgba(t.tile_pressed_rgba)
        elif self._hover:
            bg = rgba(t.tile_hover_rgba)
        else:
            bg = QColor(0, 0, 0, 0)
        if bg.alpha() > 0:
            path = QPainterPath()
            path.addRoundedRect(r, 12.0, 12.0)
            p.fillPath(path, bg)

        size = self._icon_size
        ix = int((self.width() - size) / 2)
        iy = 6
        if self._pixmap is not None and not self._pixmap.isNull():
            p.drawPixmap(QRect(ix, iy, size, size), self._pixmap)
        else:
            fallback = icons.letter_pixmap(self.app.name, size)
            p.drawPixmap(QRect(ix, iy, size, size), fallback)

        if self.app.favorite:
            badge = 13.0
            bx = ix + size - badge + 1
            by = iy + size - badge + 1
            bubble = QPainterPath()
            bubble.addRoundedRect(QRectF(bx - 2.0, by - 2.0, badge + 4.0, badge + 4.0), 5.0, 5.0)
            p.fillPath(bubble, QColor(t.panel_rgb[0], t.panel_rgb[1], t.panel_rgb[2], 210))
            glyphs.draw_glyph(
                p, "star", QRectF(bx, by, badge, badge), t.color('star'), 1.4
            )

        label_rect = QRectF(4.0, iy + size + 4.0, self.width() - 8.0, 15.0)
        f = QFont(self.font())
        f.setPixelSize(11)
        p.setFont(f)
        fm = QFontMetrics(f)
        text = fm.elidedText(self.app.name, Qt.ElideRight, int(label_rect.width()))
        p.setPen(t.color('text_primary') if self._hover else t.color('text_secondary'))
        p.drawText(label_rect, Qt.AlignHCenter | Qt.AlignVCenter, text)

        if self.app.missing:
            p.setPen(t.color('danger'))
            p.setOpacity(0.9)
            small = QFont(self.font())
            small.setPixelSize(9)
            p.setFont(small)
            p.drawText(
                QRectF(4.0, self.height() - 13.0, self.width() - 8.0, 11.0),
                Qt.AlignHCenter | Qt.AlignVCenter,
                "已失效",
            )
        p.end()


class GridPage(QWidget):
    """一页磁贴。自己算行列，把磁贴摆正中间。"""

    def __init__(self, theme: Theme | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._layout = QGridLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(2)
        self._tiles: list[AppTile] = []

    def clear_tiles(self) -> None:
        for tile in self._tiles:
            self._layout.removeWidget(tile)
            tile.setParent(None)
            tile.deleteLater()
        self._tiles = []

    def set_tiles(self, tiles: list[AppTile], cols: int) -> None:
        self.clear_tiles()
        for i, tile in enumerate(tiles):
            r, c = divmod(i, cols)
            self._layout.addWidget(tile, r, c, Qt.AlignCenter)
            tile.show()
        self._tiles = tiles

    def tiles(self) -> list[AppTile]:
        return self._tiles

    def apply_margins(self, left: int, top: int, right: int, bottom: int) -> None:
        self._layout.setContentsMargins(left, top, right, bottom)

    def tile_at(self, pos: QPoint) -> Optional[AppTile]:
        for tile in self._tiles:
            if tile.geometry().contains(pos):
                return tile
        return None

    def hit_index(self, pos: QPoint) -> int:
        """把鼠标位置换算成「插到第几个位置」。"""
        if not self._tiles:
            return 0
        best = len(self._tiles)
        for i, tile in enumerate(self._tiles):
            g = tile.geometry()
            if pos.x() < g.center().x() and pos.y() < g.bottom():
                best = i
                break
        return best


class PageHost(QWidget):
    """承载多页并做横向滑动动画的容器。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pages: list[GridPage] = []
        self._offset = 0.0
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)
        self._anim = QPropertyAnimation(self, b"slideOffset", self)
        self._anim.setDuration(230)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.finished.connect(self._sync_visibility)

    from PySide6.QtCore import Property as _Property

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, value: float) -> None:
        self._offset = float(value)
        self._relayout_pages()

    slideOffset = _Property(float, _get_offset, _set_offset)

    def pages(self) -> list[GridPage]:
        return self._pages

    def set_pages(self, pages: list[GridPage]) -> None:
        for old in self._pages:
            old.setParent(None)
            old.deleteLater()
        self._pages = pages
        for page in pages:
            page.setParent(self)
            page.show()
        self._relayout_pages()
        self._sync_visibility()

    def _relayout_pages(self) -> None:
        w = self.width()
        h = self.height()
        for i, page in enumerate(self._pages):
            page.setGeometry(int(round((i - self._offset) * w)), 0, w, h)

    def _sync_visibility(self) -> None:
        idx = int(round(self._offset))
        for i, page in enumerate(self._pages):
            page.setAttribute(Qt.WA_TransparentForMouseEvents, i != idx)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._relayout_pages()

    def animate_to(self, page: int) -> None:
        page = max(0, min(page, len(self._pages) - 1))
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(float(page))
        self._anim.start()

    def snap_to(self, page: int) -> None:
        self._anim.stop()
        self._offset = float(max(0, min(page, len(self._pages) - 1)))
        self._relayout_pages()
        self._sync_visibility()

    def current_page(self) -> int:
        return int(round(self._offset))


class PagedGrid(QWidget):
    """分页网格 = 页面容器 + 页码指示器。"""

    appActivated = Signal(int)
    appContext = Signal(int, QPoint)
    appDragOut = Signal(int, QPoint)
    filesDropped = Signal(list)
    dragActive = Signal(bool)
    reorderRequested = Signal(int, int)

    def __init__(self, theme: Theme | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._apps: list[App] = []
        self._cols = 3
        self._rows = 3
        self._per_page = 9
        self._icon_size = 46
        self._cell_w, self._cell_h = 78, 74

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self._host = PageHost(self)
        self._dots = PageDots(theme, self)
        layout.addWidget(self._host, 1)
        layout.addWidget(self._dots, 0)

        self._dots.clicked.connect(self.go_to_page)
        self.setAcceptDrops(True)
        self._drop_hint_index = -1

    # ------------------------------------------------------------------ 配置
    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self._dots.set_theme(theme)
        for page in self._host.pages():
            for tile in page.tiles():
                tile.set_theme(theme)
        self.update()

    def set_metrics(self, preset: str) -> None:
        icon, cw, ch = TILE_PRESETS.get(preset, TILE_PRESETS["medium"])
        if (icon, cw, ch) == (self._icon_size, self._cell_w, self._cell_h):
            return
        self._icon_size, self._cell_w, self._cell_h = icon, cw, ch
        self._rebuild(keep_page=False)

    def metrics(self) -> tuple[int, int, int]:
        return self._icon_size, self._cell_w, self._cell_h

    def set_apps(self, apps: list[App]) -> None:
        self._apps = list(apps)
        self._rebuild(keep_page=False)

    def apps(self) -> list[App]:
        return list(self._apps)

    def update_app(self, app: App) -> None:
        for i, a in enumerate(self._apps):
            if a.id == app.id:
                self._apps[i] = app
                break
        for page in self._host.pages():
            for tile in page.tiles():
                if tile.app.id == app.id:
                    tile.set_app(app)
                    return

    # ------------------------------------------------------------------ 布局
    def _compute_grid(self) -> None:
        avail_w = max(40, self._host.width() - 4)
        avail_h = max(40, self._host.height() - 4)
        self._cols = max(1, int(avail_w // self._cell_w))
        self._rows = max(1, int(avail_h // self._cell_h))
        self._per_page = max(1, self._cols * self._rows)

    def _margins(self, count_on_page: int) -> tuple[int, int, int, int]:
        cols = self._cols
        rows = max(1, math.ceil(max(1, count_on_page) / cols))
        used_w = cols * self._cell_w
        used_h = rows * self._cell_h
        left = max(0, int((self._host.width() - used_w) / 2))
        top = max(0, int((self._host.height() - used_h) / 2))
        return (left, top, left, top)

    def _rebuild(self, keep_page: bool = True) -> None:
        current = self._host.current_page() if keep_page else 0
        self._compute_grid()

        chunks: list[list[App]] = []
        for i in range(0, len(self._apps), self._per_page):
            chunks.append(self._apps[i:i + self._per_page])
        if not chunks:
            chunks = [[]]

        pages: list[GridPage] = []
        for chunk in chunks:
            page = GridPage(self._theme, self._host)
            tiles: list[AppTile] = []
            for app in chunk:
                tile = AppTile(app, self._icon_size, self._theme, page)
                tile.set_cell(self._cell_w, self._cell_h)
                tile.activated.connect(self.appActivated.emit)
                tile.context_requested.connect(self.appContext.emit)
                tile.drag_requested.connect(self.appDragOut.emit)
                tiles.append(tile)
            page.set_tiles(tiles, self._cols)
            l, t, r, b = self._margins(len(chunk))
            page.apply_margins(l, t, r, b)
            pages.append(page)

        self._host.set_pages(pages)
        self._dots.set_pages(len(pages), min(current, len(pages) - 1))
        self._host.snap_to(min(current, len(pages) - 1))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._host.width() <= 0 or self._host.height() <= 0:
            return
        old_cols, old_rows = self._cols, self._rows
        self._compute_grid()
        if (old_cols, old_rows) != (self._cols, self._rows):
            self._rebuild(keep_page=True)
        else:
            for page in self._host.pages():
                l, t, r, b = self._margins(len(page.tiles()))
                page.apply_margins(l, t, r, b)

    # ------------------------------------------------------------------ 翻页
    def page_count(self) -> int:
        return max(1, len(self._host.pages()))

    def current_page(self) -> int:
        return self._host.current_page()

    def go_to_page(self, index: int) -> None:
        index = max(0, min(index, self.page_count() - 1))
        self._host.animate_to(index)
        self._dots.set_pages(self.page_count(), index)

    def next_page(self) -> None:
        self.go_to_page(self.current_page() + 1)

    def prev_page(self) -> None:
        self.go_to_page(self.current_page() - 1)

    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = event.angleDelta().y()
        if delta == 0:
            return
        if delta < 0:
            self.next_page()
        else:
            self.prev_page()
        event.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Left:
            self.prev_page()
            event.accept()
        elif event.key() == Qt.Key_Right:
            self.next_page()
            event.accept()
        else:
            super().keyPressEvent(event)

    # -------------------------------------------------------------- 拖入/排序
    def _internal_drag(self, event) -> Optional[int]:
        data = event.mimeData()
        if not data.hasFormat(MIME_APP_ID):
            return None
        try:
            return int(bytes(data.data(MIME_APP_ID)).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

    def _has_files(self, event) -> bool:
        return event.mimeData().hasUrls()

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._internal_drag(event) is not None:
            event.acceptProposedAction()
        elif self._has_files(event):
            event.acceptProposedAction()
            self.dragActive.emit(True)
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if self._internal_drag(event) is not None:
            event.acceptProposedAction()
        elif self._has_files(event):
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self.dragActive.emit(False)

    def dropEvent(self, event) -> None:  # noqa: N802
        app_id = self._internal_drag(event)
        if app_id is not None:
            page = self._host.pages()[self._host.current_page()] if self._host.pages() else None
            if page is not None:
                index = page.hit_index(event.position().toPoint())
                self.reorderRequested.emit(app_id, index)
            event.acceptProposedAction()
            return
        if self._has_files(event):
            paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            if paths:
                self.filesDropped.emit(paths)
            event.acceptProposedAction()
            self.dragActive.emit(False)
            return
        event.ignore()


# ============================================================ 列表视图（文档 / 文件夹）
def format_file_size(num: int) -> str:
    if num <= 0:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024.0
    return ""


def format_mtime(ts: float) -> str:
    if not ts or ts <= 0:
        return ""
    try:
        dt = datetime.datetime.fromtimestamp(ts)
        now = datetime.datetime.now()
        if dt.date() == now.date():
            return f"今天 {dt.strftime('%H:%M')}"
        if (now.date() - dt.date()).days == 1:
            return f"昨天 {dt.strftime('%H:%M')}"
        if dt.year == now.year:
            return dt.strftime("%m-%d %H:%M")
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return ""


class _ItemRowDelegate(QStyledItemDelegate):
    """自绘文档/文件夹列表行：图标 + 完整名称 + 类型/大小/修改时间。"""

    def __init__(self, view: "ItemListView") -> None:
        super().__init__(view)
        self._view = view

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(0, 48)

    def paint(self, painter: QPainter, option, index) -> None:  # noqa: N802
        theme = self._view._theme  # noqa: SLF001
        item: DrawerItem | None = index.data(Qt.UserRole + 1)
        if theme is None or item is None:
            return

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        if item.missing:
            painter.setOpacity(0.48)

        rect = QRectF(option.rect).adjusted(2.0, 2.0, -2.0, -2.0)
        hovered = bool(option.state & QStyle.State_MouseOver)
        selected = bool(option.state & QStyle.State_Selected)
        if selected:
            path = QPainterPath()
            path.addRoundedRect(rect, 9.0, 9.0)
            painter.fillPath(path, rgba(theme.tile_pressed_rgba))
        elif hovered:
            path = QPainterPath()
            path.addRoundedRect(rect, 9.0, 9.0)
            painter.fillPath(path, rgba(theme.tile_hover_rgba))

        # 左侧图标
        icon_sz = 28
        ix = int(rect.left() + 8)
        iy = int(rect.center().y() - icon_sz / 2)
        pm = icons.pixmap_for(item.path, item.name, icon_sz)
        if not pm.isNull():
            painter.drawPixmap(QRect(ix, iy, icon_sz, icon_sz), icons.scaled(pm, icon_sz))

        right_pad = 10.0
        if item.favorite:
            star_sz = 12.0
            sx = rect.right() - star_sz - 10.0
            sy = rect.center().y() - star_sz / 2.0
            glyphs.draw_glyph(
                painter, "star", QRectF(sx, sy, star_sz, star_sz), theme.color("star"), 1.4
            )
            right_pad = star_sz + 18.0

        text_left = rect.left() + 8 + icon_sz + 10
        text_w = max(20.0, rect.right() - right_pad - text_left)

        # 第一行：文件名
        f_title = QFont(option.font)
        f_title.setPixelSize(12)
        f_title.setWeight(QFont.Medium if hovered else QFont.Normal)
        painter.setFont(f_title)
        fm_title = QFontMetrics(f_title)
        title = fm_title.elidedText(item.name, Qt.ElideMiddle, int(text_w))
        painter.setPen(theme.color("text_primary"))
        painter.drawText(
            QRectF(text_left, rect.top() + 5.0, text_w, 18.0),
            Qt.AlignVCenter | Qt.AlignLeft,
            title,
        )

        # 第二行：类型 · 大小 · 修改时间（或目录位置）
        parts: list[str] = []
        if item.missing:
            parts.append("文件已移动或失效")
        elif item.layer == LAYER_DOCS:
            if item.doc_group:
                parts.append(item.doc_group)
            sz = format_file_size(item.file_size)
            if sz:
                parts.append(sz)
            mt = format_mtime(item.mtime)
            if mt:
                parts.append(mt)
        else:
            parts.append("桌面" if item.source == "desktop" else "已添加")
            parent_dir = os.path.basename(os.path.dirname(item.path.rstrip("\\/")))
            if parent_dir and item.source != "desktop":
                parts.append(parent_dir)
            mt = format_mtime(item.mtime)
            if mt:
                parts.append(mt)

        sub_text = " · ".join(parts)
        f_sub = QFont(option.font)
        f_sub.setPixelSize(10)
        painter.setFont(f_sub)
        fm_sub = QFontMetrics(f_sub)
        sub_elided = fm_sub.elidedText(sub_text, Qt.ElideRight, int(text_w))
        painter.setPen(theme.color("danger") if item.missing else theme.color("text_muted"))
        painter.drawText(
            QRectF(text_left, rect.top() + 24.0, text_w, 15.0),
            Qt.AlignVCenter | Qt.AlignLeft,
            sub_elided,
        )

        painter.restore()


class ItemListView(QListWidget):
    """文档与文件夹的透明列表视图：看清完整名称与修改时间，支持拖入/拖出/右键。"""

    itemActivatedId = Signal(int)
    itemContext = Signal(int, QPoint)
    itemDragOut = Signal(int, QPoint)
    filesDropped = Signal(list)
    dragActive = Signal(bool)

    def __init__(self, theme: Theme | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._items: list[DrawerItem] = []
        self._drag_origin: Optional[QPoint] = None
        self._drag_item_id: Optional[int] = None

        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setFocusPolicy(Qt.NoFocus)
        self.setItemDelegate(_ItemRowDelegate(self))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context)
        self.set_theme(theme)

    def set_theme(self, theme: Theme | None) -> None:
        self._theme = theme
        if theme is None:
            return
        sh = theme.scroll_handle_rgba
        self.setStyleSheet(
            f"""
            QListWidget {{
                background: transparent;
                border: none;
                outline: none;
            }}
            QScrollBar:vertical {{ background: transparent; width: 6px; margin: 2px 0; }}
            QScrollBar::handle:vertical {{
                background: rgba({sh[0]},{sh[1]},{sh[2]},{sh[3]});
                border-radius: 3px; min-height: 24px;
            }}
            QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
            QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
            """
        )
        self.viewport().update()

    def set_items(self, items: list[DrawerItem]) -> None:
        self._items = list(items)
        self.clear()
        for it in self._items:
            row = QListWidgetItem(it.name)
            row.setData(Qt.UserRole, it.id)
            row.setData(Qt.UserRole + 1, it)
            tip = f"{it.name}\n{it.path}"
            if it.layer == LAYER_DOCS and it.doc_group:
                tip += f"\n类型：{it.doc_group}"
            row.setToolTip(tip)
            row.setSizeHint(QSize(0, 48))
            self.addItem(row)

    def _on_context(self, pos: QPoint) -> None:
        row = self.itemAt(pos)
        if row is None:
            return
        iid = row.data(Qt.UserRole)
        if iid is not None:
            self.itemContext.emit(int(iid), self.viewport().mapToGlobal(pos))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            row = self.itemAt(pos)
            self._drag_origin = pos if row is not None else None
            self._drag_item_id = int(row.data(Qt.UserRole)) if row is not None else None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if (
            self._drag_origin is not None
            and self._drag_item_id is not None
            and event.buttons() & Qt.LeftButton
        ):
            delta = event.position().toPoint() - self._drag_origin
            if math.hypot(delta.x(), delta.y()) >= DRAG_THRESHOLD:
                iid = self._drag_item_id
                origin = self._drag_origin
                self._drag_origin = None
                self._drag_item_id = None
                self.itemDragOut.emit(iid, origin)
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self._drag_item_id is not None:
            pos = event.position().toPoint()
            row = self.itemAt(pos)
            iid = self._drag_item_id
            self._drag_origin = None
            self._drag_item_id = None
            if row is not None and int(row.data(Qt.UserRole)) == iid:
                self.itemActivatedId.emit(iid)
                self.clearSelection()
                return
        self._drag_origin = None
        self._drag_item_id = None
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.dragActive.emit(True)
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self.dragActive.emit(False)

    def dropEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            if paths:
                self.filesDropped.emit(paths)
            event.acceptProposedAction()
            self.dragActive.emit(False)
            return
        event.ignore()
