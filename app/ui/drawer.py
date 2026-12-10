"""悬浮抽屉主窗口。

一个无边框、半透明、可拖动可缩放的常驻小窗口，像手机 App Drawer 一样管理软件。
"""
from __future__ import annotations

import os
from typing import Optional

from PySide6.QtCore import (
    QEasingCurve, QEvent, QFileSystemWatcher, QMimeData, QPoint, QPointF,
    QPropertyAnimation, QRect, QRectF, QSize, Qt, QThread, QTimer, QUrl, Signal,
)
from PySide6.QtGui import (
    QColor, QDrag, QCursor, QFont, QFontMetrics, QGuiApplication, QIcon,
    QKeyEvent, QPainter, QPainterPath, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QProgressBar, QStackedWidget,
    QVBoxLayout, QWidget,
)

from .. import icons, scanner, shortcut
from ..db import (
    ALL_LAYERS, CAT_ALL, CAT_FAVORITE, CAT_RECENT, DOC_GROUPS,
    FOLDER_GROUP_DESKTOP, FOLDER_GROUP_MANUAL, LAYER_APPS, LAYER_DOCS,
    LAYER_FOLDERS, LAYER_LABELS, App, Database, DrawerItem,
)
from ..paths import APP_VERSION, desktop_dirs
from ..scanner import desktop_report
from ..service import Library
from ..theme import Theme, resolve as resolve_theme
from ..winapi import (
    enable_blur, foreground_is_fullscreen, get_desktop_icons_visible,
    open_terminal_at, parse_hotkey, set_desktop_icons_visible,
)
from . import glyphs
from .dialogs import (
    DesktopReportDialog, GlassDialog, ManageDialog, OrganizeDialog,
    SettingsDialog, TextInputDialog, hint,
)
from .style import message_box_qss
from .tile import (
    MIME_APP_ID, ItemListView, PagedGrid, TILE_PRESETS, format_file_size,
)
from .widgets import ChipBar, GhostButton, LayerBar, Toast, rgba

MIN_W, MIN_H = 240, 280
EDGE = 6            # 缩放热区宽度
VIRTUAL = {CAT_ALL, CAT_FAVORITE, CAT_RECENT}

# 窗口至少要露出这么多像素，才算「用户真的能看见」
VISIBLE_MIN_W = 120
VISIBLE_MIN_H = 80


def logical_available_geometry(anchor: Optional[QPoint] = None) -> QRect:
    """Qt 逻辑坐标下的可用桌面区域（已扣掉任务栏）。

    这里必须是 Qt 的逻辑像素：Windows API 给的是物理像素，
    在 150% 缩放下两者差 1.5 倍，混用会把窗口丢到屏幕外面去。
    """
    screen = None
    if anchor is not None:
        screen = QGuiApplication.screenAt(anchor)
    if screen is None:
        screen = QGuiApplication.screenAt(QCursor.pos())
    if screen is None:
        screen = QGuiApplication.primaryScreen()
    if screen is None:  # pragma: no cover
        return QRect(0, 0, 1280, 720)
    return screen.availableGeometry()


def logical_anchor_geometry(rect: QRect) -> QRect:
    """按「窗口中心所在的那块屏幕」取可用区域；中心落在屏幕外就用主屏。

    不能用鼠标位置当锚点：贴边收起的窗口鼠标早就不在它附近了，
    那样会算到另一块屏幕上，位置就飘了。
    """
    screen = QGuiApplication.screenAt(rect.center())
    if screen is None:
        screen = QGuiApplication.primaryScreen()
    if screen is None:  # pragma: no cover
        return QRect(0, 0, 1280, 720)
    return screen.availableGeometry()


def visible_area(rect: QRect) -> QRect:
    """窗口矩形与所有屏幕的交集里最大的那一块。"""
    best = QRect()
    for screen in QGuiApplication.screens():
        piece = screen.availableGeometry().intersected(rect)
        if piece.width() * piece.height() > best.width() * best.height():
            best = piece
    return best


def is_on_screen(rect: QRect) -> bool:
    piece = visible_area(rect)
    return piece.width() >= VISIBLE_MIN_W and piece.height() >= VISIBLE_MIN_H


class ScanProgressDialog(GlassDialog):
    def __init__(self, theme: Theme, parent: Optional[QWidget] = None) -> None:
        super().__init__("正在识别电脑里的软件", theme, parent, 440, 200,
                         resizable=False)
        self.body().addWidget(
            hint("扫描开始菜单和桌面上的快捷方式，不会遍历整个硬盘。", self)
        )
        self.bar = QProgressBar(self)
        self.bar.setRange(0, 0)
        self.body().addWidget(self.bar)
        self.status = QLabel("准备中…", self)
        self.status.setObjectName("hint")
        self.body().addWidget(self.status)
        self.body().addStretch(1)

    def set_status(self, text: str) -> None:
        self.status.setText(text)


class AppInfoDialog(GlassDialog):
    def __init__(self, app: App, category_name: str, theme: Theme,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__("属性", theme, parent, 520, 460)
        rows = [
            ("名称", app.name),
            ("分类", category_name),
            ("启动方式", app.lnk_path or app.path),
            ("程序路径", app.path),
            ("启动参数", app.args or "—"),
            ("工作目录", app.workdir or "—"),
            ("厂商", app.company or "—"),
            ("描述", app.description or "—"),
            ("来源", {"startmenu": "开始菜单", "desktop": "桌面快捷方式"}.get(app.source, "手动添加")),
            ("开始菜单分组", app.source_group or "—"),
            ("常用", "是" if app.favorite else "否"),
            ("已手动分类", "是" if app.user_modified else "否"),
            ("启动次数", str(app.launch_count)),
            ("最近使用", _fmt_time(app.last_used)),
            ("状态", "目标文件已失效" if app.missing else "正常"),
        ]
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        for i, (k, v) in enumerate(rows):
            key = QLabel(k, self)
            key.setObjectName("hint")
            key.setFixedWidth(76)
            val = QLabel(str(v) or "—", self)
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(key, i, 0, Qt.AlignTop)
            grid.addWidget(val, i, 1)
        grid.setColumnStretch(1, 1)
        holder = QWidget(self)
        holder.setLayout(grid)
        from .dialogs import make_scroll

        self.body().addWidget(make_scroll(holder, self), 1)
        row = QHBoxLayout()
        row.addStretch(1)
        from PySide6.QtWidgets import QPushButton

        close = QPushButton("关闭", self)
        close.setObjectName("primary")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        self.body().addLayout(row)


def _fmt_time(ts: float) -> str:
    if not ts:
        return "从未"
    import datetime

    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


class ItemInfoDialog(GlassDialog):
    """文档 / 文件夹属性对话框。"""

    def __init__(self, item: DrawerItem, theme: Theme,
                 parent: Optional[QWidget] = None) -> None:
        title = "文档属性" if item.layer == LAYER_DOCS else "文件夹属性"
        super().__init__(title, theme, parent, 500, 380)
        rows = [
            ("名称", item.name),
            ("所在层", LAYER_LABELS.get(item.layer, item.layer)),
            ("路径", item.path),
        ]
        if item.layer == LAYER_DOCS:
            rows.append(("文档类型", item.doc_group or "其他"))
            rows.append(("扩展名", item.ext or "—"))
            rows.append(("文件大小", format_file_size(item.file_size) or "0 B"))
        rows.extend([
            ("来源", "桌面实时同步" if item.source == "desktop" else "手动添加"),
            ("修改时间", _fmt_time(item.mtime)),
            ("收藏", "是" if item.favorite else "否"),
            ("打开次数", str(item.launch_count)),
            ("最近打开", _fmt_time(item.last_used)),
            ("状态", "目标已移动或不存在" if item.missing else "正常"),
        ])
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        for i, (k, v) in enumerate(rows):
            key = QLabel(k, self)
            key.setObjectName("hint")
            key.setFixedWidth(72)
            val = QLabel(str(v) or "—", self)
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(key, i, 0, Qt.AlignTop)
            grid.addWidget(val, i, 1)
        grid.setColumnStretch(1, 1)
        holder = QWidget(self)
        holder.setLayout(grid)
        from .dialogs import make_scroll

        self.body().addWidget(make_scroll(holder, self), 1)
        row = QHBoxLayout()
        row.addStretch(1)
        from PySide6.QtWidgets import QPushButton

        close = QPushButton("关闭", self)
        close.setObjectName("primary")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        self.body().addLayout(row)


class _ScanWorker(QThread):
    """后台扫描线程：只做磁盘 I/O 与快捷方式解析，不直接写 SQLite，保证线程安全且不卡 UI。"""

    finishedScan = Signal(list, list, list)

    def __init__(self, include_admin: bool, sync_docs: bool, sync_folders: bool,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._include_admin = include_admin
        self._sync_docs = sync_docs
        self._sync_folders = sync_folders

    def run(self) -> None:  # noqa: D102
        apps = scanner.scan_installed(self._include_admin)
        docs = scanner.scan_desktop_docs() if self._sync_docs else []
        folders = scanner.scan_desktop_folders() if self._sync_folders else []
        self.finishedScan.emit(apps, docs, folders)


class DrawerWindow(QWidget):
    """三层透明悬浮抽屉主窗口（软件 / 文档 / 文件夹）。"""

    layoutChanged = Signal()
    hotkeyChanged = Signal()
    minimizeRequested = Signal()
    desktopIconsChanged = Signal(bool)

    def __init__(self, db: Database, library: Library,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.db = db
        self.library = library
        self.theme: Theme = resolve_theme(db.get("theme", "dark"))
        saved_layer = db.get("active_layer", LAYER_APPS)
        self.current_layer: str = saved_layer if saved_layer in ALL_LAYERS else LAYER_APPS
        self.current_category: str = CAT_ALL
        self._layer_filters: dict[str, str] = {
            LAYER_APPS: CAT_ALL,
            LAYER_DOCS: CAT_ALL,
            LAYER_FOLDERS: CAT_ALL,
        }
        self._apps: list[App] = []
        self._items: list[DrawerItem] = []
        self._search_active = False
        self._drop_active = False
        self._resize_edges = 0
        self._resize_start: Optional[tuple[QPoint, QRect]] = None
        self._drag_offset: Optional[QPoint] = None
        self._hidden_for_fullscreen = False
        self._fullscreen_snooze = 0.0
        self._internal_drop = False
        self._last_geometry: Optional[QRect] = None
        self._needs_geometry_repair = False
        self._blur_ok = False
        self._tab_hot = False
        self._tab_pressed = False
        self._hot_tab_layer: Optional[str] = None
        self._pressed_tab_layer: Optional[str] = None
        self._leave_since = 0.0
        self._edge_shown = True
        self._scan_worker: Optional[_ScanWorker] = None
        # 本次展开后鼠标是否真的进过抽屉。没有进过就不自动收回：
        # 用快捷键/托盘/桌面图标唤起时鼠标往往在别处，若不看这个标志，
        # 抽屉会在 0.65 秒后自己缩回去，看起来就像「打开就被关闭」。
        self._pointer_inside_since_expand = False
        self._edge_anim: Optional[QPropertyAnimation] = None

        self.setWindowTitle(f"软件抽屉 v{APP_VERSION}")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setMinimumSize(MIN_W, MIN_H)

        self._build_ui()
        self._apply_window_flags()
        self.apply_theme()
        self.restore_geometry()
        self.grid.set_metrics(self.db.get("tile_size", "medium"))
        self.reload(initial=True)

        self._edge_timer = QTimer(self)
        self._edge_timer.setInterval(120)
        self._edge_timer.timeout.connect(self._poll_edge)

        self._fullscreen_timer = QTimer(self)
        self._fullscreen_timer.setInterval(700)
        self._fullscreen_timer.timeout.connect(self._poll_fullscreen)

        # 实时监听桌面目录变化：桌面新建/保存/删除文档或文件夹时秒级同步
        self._fs_watcher = QFileSystemWatcher(self)
        self._fs_debounce = QTimer(self)
        self._fs_debounce.setSingleShot(True)
        self._fs_debounce.setInterval(650)
        self._fs_debounce.timeout.connect(self._on_desktop_changed)
        self._fs_watcher.directoryChanged.connect(lambda _p: self._fs_debounce.start())
        self._setup_desktop_watcher()

    # ================================================================ 界面
    def _build_ui(self) -> None:
        self._root_layout = QVBoxLayout(self)
        root = self._root_layout
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(7)

        # 顶部：搜索 + 清爽桌面开关 + 设置 + 缩到托盘
        header = QHBoxLayout()
        header.setSpacing(3)
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("搜索软件、文档、文件夹")
        self.search.setClearButtonEnabled(False)
        self.search.textChanged.connect(self._on_search_text)
        self.search.installEventFilter(self)
        header.addWidget(self.search, 1)

        self.btn_desktop = GhostButton("eye", "", self.theme, 15, self)
        self.btn_desktop.clicked.connect(self.toggle_desktop_icons)
        self.btn_desktop.setToolTip("隐藏/显示 Windows 桌面图标（不删文件，让桌面彻底清爽）")
        header.addWidget(self.btn_desktop)

        self.btn_settings = GhostButton("gear", "", self.theme, 15, self)
        self.btn_settings.clicked.connect(self.open_settings)
        self.btn_settings.setToolTip("设置")
        header.addWidget(self.btn_settings)

        self.btn_minimize = GhostButton("close", "", self.theme, 13, self)
        self.btn_minimize.clicked.connect(self.minimizeRequested.emit)
        self.btn_minimize.setToolTip("缩到托盘（按快捷键或点托盘图标可以再叫出来）")
        header.addWidget(self.btn_minimize)
        root.addLayout(header)

        # 三层切换条：软件 | 文档 | 文件夹
        self.layer_bar = LayerBar(self.theme, self)
        self.layer_bar.set_current(self.current_layer)
        self.layer_bar.changed.connect(self.switch_layer)
        root.addWidget(self.layer_bar)

        # 分类胶囊
        self.chips = ChipBar(self.theme, self)
        self.chips.changed.connect(self.select_category)
        root.addWidget(self.chips)

        # 小标题 + 视图切换（文档/文件夹支持网格/列表切换）
        cap_row = QHBoxLayout()
        cap_row.setContentsMargins(0, 0, 0, 0)
        cap_row.setSpacing(4)
        self.caption = QLabel("", self)
        self.caption.setObjectName("hint")
        f = QFont(self.caption.font())
        f.setPixelSize(11)
        self.caption.setFont(f)
        cap_row.addWidget(self.caption, 1)

        self.btn_view_mode = GhostButton("list", "", self.theme, 13, self)
        self.btn_view_mode.setFixedSize(28, 22)
        self.btn_view_mode.clicked.connect(self._toggle_view_mode)
        self.btn_view_mode.setToolTip("切换网格 / 列表视图")
        cap_row.addWidget(self.btn_view_mode)
        root.addLayout(cap_row)

        # 内容区：0=分页网格，1=跨层搜索结果，2=空态提示，3=文档/文件夹列表视图
        self.stack = QStackedWidget(self)
        self.grid = PagedGrid(self.theme, self)
        self.grid.appActivated.connect(self._on_grid_activated)
        self.grid.appContext.connect(self.show_tile_menu)
        self.grid.appDragOut.connect(self._on_tile_drag_out)
        self.grid.filesDropped.connect(self.on_files_dropped)
        self.grid.dragActive.connect(self._set_drop_active)
        self.grid.reorderRequested.connect(self._on_reorder)
        self.stack.addWidget(self.grid)

        self.search_list = QListWidget(self)
        self.search_list.setUniformItemSizes(True)
        self.search_list.itemActivated.connect(self._launch_from_search)
        self.search_list.itemClicked.connect(self._launch_from_search)
        self.stack.addWidget(self.search_list)

        self.empty_page = QWidget(self)
        el = QVBoxLayout(self.empty_page)
        el.setAlignment(Qt.AlignCenter)
        self.empty_label = QLabel("还没有软件\n把桌面上的快捷方式拖进来试试", self.empty_page)
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setObjectName("hint")
        el.addWidget(self.empty_label)
        self.stack.addWidget(self.empty_page)

        self.item_list = ItemListView(self.theme, self)
        self.item_list.itemActivatedId.connect(self.launch_item)
        self.item_list.itemContext.connect(self.show_item_menu)
        self.item_list.itemDragOut.connect(self._on_item_drag_out)
        self.item_list.filesDropped.connect(self.on_files_dropped)
        self.item_list.dragActive.connect(self._set_drop_active)
        self.stack.addWidget(self.item_list)

        root.addWidget(self.stack, 1)

        # 底部
        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self.btn_add = GhostButton("plus", "添加", self.theme, 14, self)
        self.btn_add.clicked.connect(self.pick_files)
        self.btn_organize = GhostButton("sort", "整理", self.theme, 14, self)
        self.btn_organize.clicked.connect(self._on_middle_action)
        self.btn_manage = GhostButton("dots", "管理", self.theme, 14, self)
        self.btn_manage.clicked.connect(self.open_manage)
        bottom.addWidget(self.btn_add)
        bottom.addWidget(self.btn_organize)
        bottom.addStretch(1)
        bottom.addWidget(self.btn_manage)
        root.addLayout(bottom)

        self.toast = Toast(self.theme, self)
        self.sync_desktop_icon_button()

    def _setup_desktop_watcher(self) -> None:
        dirs = [str(p) for p in desktop_dirs() if p.exists()]
        if dirs:
            try:
                self._fs_watcher.addPaths(dirs)
            except Exception:
                pass

    def _on_desktop_changed(self) -> None:
        """桌面文件变动时自动刷新文档层和文件夹层。"""
        try:
            self.library.sync_desktop_layers()
        except Exception:
            return
        self._update_layer_counts()
        if self.current_layer in (LAYER_DOCS, LAYER_FOLDERS) and not self._search_active:
            self._rebuild_chips()
            self._reload_apps()

    def sync_desktop_icon_button(self) -> None:
        visible = get_desktop_icons_visible()
        if visible is None:
            self.btn_desktop.set_glyph("eye")
            self.btn_desktop.set_active(False)
            return
        if visible:
            self.btn_desktop.set_glyph("eye")
            self.btn_desktop.set_active(False)
            self.btn_desktop.setToolTip("隐藏 Windows 桌面图标（让桌面彻底清爽，文件留在原处）")
        else:
            self.btn_desktop.set_glyph("eye_off")
            self.btn_desktop.set_active(True)
            self.btn_desktop.setToolTip("桌面图标已隐藏 · 点击恢复显示桌面图标")

    def toggle_desktop_icons(self) -> None:
        current = get_desktop_icons_visible()
        if current is None:
            self.toast.show_message("暂时无法检测桌面视图状态")
            return
        target = not current
        if set_desktop_icons_visible(target):
            self.sync_desktop_icon_button()
            self.desktopIconsChanged.emit(target)
            if not target:
                self.toast.show_message("已隐藏桌面图标，桌面只剩纯净壁纸（随时可点眼睛恢复）", 2600)
            else:
                self.toast.show_message("已恢复显示 Windows 桌面图标")
        else:
            self.toast.show_message("切换桌面图标显示状态失败")

    def _apply_window_flags(self) -> None:
        flags = Qt.FramelessWindowHint | Qt.Tool
        if self.db.get_bool("always_on_top", True):
            flags |= Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

    # ============================================================ 抽屉把手
    def drawer_mode(self) -> bool:
        """是否处于「贴边收起、只留把手」的抽屉模式。"""
        return self.db.get_bool("edge_dock_enabled", False)

    def dock_side(self) -> str:
        side = self.db.get("edge_dock_side", "left")
        return side if side in ("left", "right") else "left"

    def _tab_width(self) -> int:
        if not self.drawer_mode():
            return 0
        return max(18, min(56, self.db.get_int("edge_dock_width", 30)))

    def _tab_on_left(self) -> bool:
        """把手画在窗口的哪一侧。

        停靠左侧屏幕时窗体贴着左边缘、向左收起，露出来的必然是窗口的**右侧**一条，
        所以把手画在窗口右边；停靠右侧时反过来。
        """
        return self.dock_side() == "right"

    def _panel_rect(self) -> QRectF:
        """玻璃面板在窗口内的矩形（把手占掉的那一条不算）。"""
        tw = self._tab_width()
        if tw <= 0:
            return QRectF(self.rect())
        if self._tab_on_left():
            return QRectF(self.rect()).adjusted(tw, 0, 0, 0)
        return QRectF(self.rect()).adjusted(0, 0, -tw, 0)

    def _tab_rects(self) -> list[tuple[str, QRectF]]:
        """三层把手各自的可点区域：上「软件」、中「文档」、下「文件夹」。"""
        tw = self._tab_width()
        if tw <= 0:
            return []
        gap = 6.0
        # 单个把手高度控制在 62~78px，三块叠加竖向居中
        avail_h = max(180.0, float(self.height()) - 28.0)
        each_h = max(62.0, min(78.0, (avail_h - gap * 2) / 3.0))
        total_h = each_h * 3.0 + gap * 2.0
        top = max(8.0, (self.height() - total_h) / 2.0)
        x = 0.0 if self._tab_on_left() else float(self.width() - tw)
        return [
            (layer, QRectF(x, top + i * (each_h + gap), float(tw), each_h))
            for i, layer in enumerate(ALL_LAYERS)
        ]

    def _tab_rect(self) -> QRectF:
        """当前激活层的把手区域（保持向后兼容与诊断定位）。"""
        for layer, rect in self._tab_rects():
            if layer == self.current_layer:
                return rect
        return QRectF()

    def _tab_at(self, pos: QPointF) -> Optional[str]:
        for layer, rect in self._tab_rects():
            if rect.contains(pos):
                return layer
        return None

    def _apply_tab_inset(self) -> None:
        """让内容区避开把手那一条。"""
        tw = self._tab_width()
        left = right = 12
        if tw > 0:
            if self._tab_on_left():
                left += tw
            else:
                right += tw
        self._root_layout.setContentsMargins(left, 10, right, 10)

    def open_drawer(self, animate: bool = True) -> None:
        if not self.drawer_mode():
            self._edge_shown = True
            return
        if not self.isVisible():
            self.show()
        self.ensure_on_screen()
        self._edge_slide(show=True, animate=animate)

    def collapse_drawer(self, animate: bool = True) -> None:
        if not self.drawer_mode():
            return
        self._edge_slide(show=False, animate=animate)

    def toggle_drawer(self) -> None:
        if not self.drawer_mode():
            return
        if self._edge_shown:
            self.collapse_drawer()
        else:
            self.open_drawer()

    # ================================================================ 主题
    def apply_theme(self) -> None:
        self.theme = resolve_theme(self.db.get("theme", "dark"))
        t = self.theme
        self.btn_desktop.set_theme(t)
        self.btn_settings.set_theme(t)
        self.btn_minimize.set_theme(t)
        self.btn_view_mode.set_theme(t)
        self.btn_add.set_theme(t)
        self.btn_organize.set_theme(t)
        self.btn_manage.set_theme(t)
        self.layer_bar.set_theme(t)
        self.chips.set_theme(t)
        self.grid.set_theme(t)
        self.item_list.set_theme(t)
        self.toast.set_theme(t)
        self.caption.setStyleSheet(f"color: {t.css('text_muted')};")
        self.search.setStyleSheet(
            f"""
            QLineEdit {{
                background: rgba({t.input_bg_rgba[0]},{t.input_bg_rgba[1]},{t.input_bg_rgba[2]},{t.input_bg_rgba[3]});
                border: 1px solid rgba({t.input_border_rgba[0]},{t.input_border_rgba[1]},{t.input_border_rgba[2]},{t.input_border_rgba[3]});
                border-radius: 9px;
                padding: 5px 10px;
                color: {t.css('text_primary')};
                selection-background-color: {t.css('accent')};
                font-size: 12px;
            }}
            QLineEdit:focus {{
                border: 1px solid {t.css('accent')};
            }}
            """
        )
        self.search_list.setStyleSheet(
            f"""
            QListWidget {{
                background: transparent;
                border: none;
                outline: none;
                color: {t.css('text_primary')};
                font-size: 13px;
            }}
            QListWidget::item {{
                padding: 6px 8px;
                border-radius: 8px;
                margin: 1px 2px;
            }}
            QListWidget::item:hover {{
                background: rgba({t.tile_hover_rgba[0]},{t.tile_hover_rgba[1]},{t.tile_hover_rgba[2]},{t.tile_hover_rgba[3]});
            }}
            QListWidget::item:selected {{
                background: rgba({t.chip_active_rgba[0]},{t.chip_active_rgba[1]},{t.chip_active_rgba[2]},{t.chip_active_rgba[3]});
                color: {t.css('chip_active_text')};
            }}
            """
        )
        self.empty_label.setStyleSheet(f"color: {t.css('text_muted')}; font-size: 12px;")
        self.update()
        self._refresh_blur()

    def _refresh_blur(self) -> None:
        """打开 DWM 毛玻璃。

        只做「模糊 + 很轻的一层着色」，真正的底色由 paintEvent 里的面板色负责。
        以前这里给到 alpha=120 的着色，叠加 88% 的面板色，结果就是一块纯黑，
        完全看不出透明 —— 所以两层都要收着来。
        """
        if not self.isVisible():
            return
        try:
            hwnd = int(self.winId())
            enabled = self.db.get_bool("blur_enabled", True)
            if self.theme.is_dark:
                tint, alpha = (14, 14, 18), 42
            else:
                tint, alpha = (252, 252, 255), 46
            self._blur_ok = enable_blur(hwnd, enabled, tint, alpha)
        except Exception:
            self._blur_ok = False

    # ============================================================ 几何位置
    def default_geometry(self) -> tuple[int, int, int, int]:
        """默认：竖向长条贴在屏幕一侧，全部用 Qt 逻辑坐标算。"""
        avail = logical_available_geometry()
        w = max(MIN_W, min(int(avail.width() * 0.22), 420))
        h = max(MIN_H, min(int(avail.height() * 0.82), avail.height()))
        w = min(w, max(MIN_W, avail.width() - 40))
        if self.drawer_mode():
            x = avail.left() if self.dock_side() == "left" else avail.right() - w + 1
        else:
            x = avail.right() - w - 22
        y = avail.top() + max(0, int((avail.height() - h) / 2))
        return (max(avail.left(), x), max(avail.top(), y), w, h)

    def restore_geometry(self) -> None:
        x_raw = self.db.get("window_x", "")
        y_raw = self.db.get("window_y", "")
        d_x, d_y, d_w, d_h = self.default_geometry()

        w = self.db.get_int("window_w", d_w)
        h = self.db.get_int("window_h", d_h)
        avail = logical_available_geometry()
        if not (x_raw and y_raw):
            # 从来没有存过位置：直接用「按屏幕算出来的」默认尺寸，
            # 不要用数据库里那两个写死的 300x620，否则大屏上会显得很小。
            w, h = d_w, d_h
        w = max(MIN_W, min(w, max(MIN_W, avail.width())))
        h = max(MIN_H, min(h, max(MIN_H, avail.height())))

        px, py = d_x, d_y
        if x_raw and y_raw:
            try:
                px, py = int(float(x_raw)), int(float(y_raw))
            except (TypeError, ValueError):
                px, py = d_x, d_y
        if self.drawer_mode():
            # 抽屉模式下位置由停靠边决定，存档只用来恢复纵向位置和尺寸
            px = d_x
            py = max(avail.top(), min(py, max(avail.top(), avail.bottom() - VISIBLE_MIN_H)))
        # 存档位置不合理（换屏幕 / 改缩放 / 老版本存了物理像素）→ 自动回到主屏
        elif not is_on_screen(QRect(px, py, w, h)):
            px, py, w, h = d_x, d_y, d_w, d_h
            self._needs_geometry_repair = True

        self.resize(w, h)
        self.move(px, py)
        self._clamp_into_screen()
        if self.drawer_mode():
            self._edge_slide(show=False, animate=False)
            self._edge_shown = False

    def save_geometry(self) -> None:
        """保存窗口位置。

        隐藏之后再读 self.geometry() 有可能拿到无效值，所以优先用「最后一次可见时」记下的矩形。
        """
        rect = self._last_geometry
        if rect is None or rect.width() < MIN_W:
            rect = self.logical_rect()
        self.db.set_many(
            {
                "window_x": rect.x(),
                "window_y": rect.y(),
                "window_w": rect.width(),
                "window_h": rect.height(),
            }
        )

    def logical_rect(self) -> QRect:
        """用于存档的矩形。

        抽屉模式下滑出去的位置没有意义，记的应该是「展开时」贴着屏幕的那一格，
        否则下次启动读到的是一半在屏幕外的坐标。
        """
        if self.drawer_mode() and self._last_geometry is not None:
            return QRect(self._last_geometry.x(), self._last_geometry.y(),
                         self.width(), self.height())
        return QRect(self.pos(), self.size())

    def _remember_geometry(self) -> None:
        """记下「展开时」的位置，滑出/滑回都不影响它。"""
        if not self.isVisible() or self.width() < MIN_W:
            return
        if self.drawer_mode():
            if self._edge_shown:
                self._last_geometry = QRect(self.pos(), self.size())
            elif self._last_geometry is None:
                _, shown, _side = self._dock_geometry()
                self._last_geometry = QRect(shown, self.size())
        else:
            self._last_geometry = QRect(self.pos(), self.size())

    def reset_position(self) -> None:
        x, y, w, h = self.default_geometry()
        self.resize(w, h)
        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        if self.drawer_mode():
            self._edge_slide(show=True, animate=False)
        self._remember_geometry()
        self.save_geometry()
        self.toast.show_message("窗口已回到默认位置")

    def _clamp_into_screen(self) -> None:
        """把窗口拉回到某块屏幕的可见区域内。

        抽屉模式下滑出的位置本来就在屏幕外，这里必须放过，否则会被硬拉回来。
        """
        if self.drawer_mode():
            return
        avail = logical_available_geometry(self.pos())
        x = min(max(self.x(), avail.left()), max(avail.left(), avail.right() - VISIBLE_MIN_W))
        y = min(max(self.y(), avail.top()), max(avail.top(), avail.bottom() - VISIBLE_MIN_H))
        if (x, y) != (self.x(), self.y()):
            self.move(x, y)

    # ============================================================ 数据刷新
    def reload(self, initial: bool = False) -> None:
        self._update_layer_counts()
        self._sync_layer_controls()
        self._rebuild_chips()
        self._reload_apps()
        if initial:
            self._mark_first_run()

    def _mark_first_run(self) -> None:
        if not self.db.get_bool("first_run_done", False):
            self.db.set("first_run_done", 1)

    def _update_layer_counts(self) -> None:
        self.layer_bar.set_counts({
            LAYER_APPS: self.db.count(),
            LAYER_DOCS: self.db.item_count(LAYER_DOCS),
            LAYER_FOLDERS: self.db.item_count(LAYER_FOLDERS),
        })

    def _view_mode_for(self, layer: str) -> str:
        if layer == LAYER_DOCS:
            return self.db.get("docs_view_mode", "list")
        if layer == LAYER_FOLDERS:
            return self.db.get("folders_view_mode", "grid")
        return "grid"

    def _sync_layer_controls(self) -> None:
        self.layer_bar.set_current(self.current_layer)
        is_apps = self.current_layer == LAYER_APPS
        self.btn_view_mode.setVisible(not is_apps)
        if not is_apps:
            mode = self._view_mode_for(self.current_layer)
            self.btn_view_mode.set_glyph("grid" if mode == "list" else "list")
            self.btn_view_mode.setToolTip(
                "切换到网格图标视图" if mode == "list" else "切换到详细列表视图"
            )
        if is_apps:
            self.btn_organize.set_glyph("sort")
            self.btn_organize.set_text("整理")
            self.btn_organize.setToolTip("一键自动整理软件分类")
            self.btn_add.setToolTip("手动添加软件或快捷方式")
        else:
            self.btn_organize.set_glyph("refresh")
            self.btn_organize.set_text("同步")
            self.btn_organize.setToolTip("立刻重新同步桌面上的文档和文件夹")
            self.btn_add.setToolTip(
                "手动添加常用文档" if self.current_layer == LAYER_DOCS else "手动添加常用文件夹"
            )

    def _toggle_view_mode(self) -> None:
        if self.current_layer == LAYER_APPS:
            return
        key = "docs_view_mode" if self.current_layer == LAYER_DOCS else "folders_view_mode"
        cur = self._view_mode_for(self.current_layer)
        nxt = "grid" if cur == "list" else "list"
        self.db.set(key, nxt)
        self._sync_layer_controls()
        self._reload_apps()

    def switch_layer(self, layer: str) -> None:
        if layer not in ALL_LAYERS:
            return
        if layer == self.current_layer and not self._search_active:
            return
        self.current_layer = layer
        self.db.set("active_layer", layer)
        self._clear_search()
        self._sync_layer_controls()
        self._rebuild_chips()
        self._reload_apps()
        self.update()

    def _current_filter(self) -> str:
        if self.current_layer == LAYER_APPS:
            return self.current_category
        return self._layer_filters.get(self.current_layer, CAT_ALL)

    def _rebuild_chips(self) -> None:
        if self.current_layer == LAYER_APPS:
            items: list[tuple[str, str]] = [
                (CAT_ALL, "全部"),
                (CAT_FAVORITE, "收藏"),
                (CAT_RECENT, "最近使用"),
            ]
            for c in self.db.categories():
                items.append((c.id, c.name))
            counts = self.db.counts_by_category()
            cur = self.current_category
            if cur not in [i for i, _ in items]:
                cur = CAT_ALL
                self.current_category = cur
                self._layer_filters[LAYER_APPS] = cur
        elif self.current_layer == LAYER_DOCS:
            items = [
                (CAT_ALL, "全部"),
                (CAT_FAVORITE, "收藏"),
                (CAT_RECENT, "最近打开"),
            ] + [(g, g) for g in DOC_GROUPS]
            counts = self.db.item_counts_by_group(LAYER_DOCS)
            cur = self._layer_filters.get(LAYER_DOCS, CAT_ALL)
            if cur not in [i for i, _ in items]:
                cur = CAT_ALL
                self._layer_filters[LAYER_DOCS] = cur
        else:
            items = [
                (CAT_ALL, "全部"),
                (CAT_FAVORITE, "收藏"),
                (CAT_RECENT, "最近访问"),
                (FOLDER_GROUP_DESKTOP, "桌面文件夹"),
                (FOLDER_GROUP_MANUAL, "已添加目录"),
            ]
            counts = self.db.item_counts_by_group(LAYER_FOLDERS)
            cur = self._layer_filters.get(LAYER_FOLDERS, CAT_ALL)
            if cur not in [i for i, _ in items]:
                cur = CAT_ALL
                self._layer_filters[LAYER_FOLDERS] = cur

        self.chips.set_items(items)
        self.chips.set_counts(counts)
        self.chips.set_current(cur, animate=False)

    def _reload_apps(self) -> None:
        self._update_layer_counts()
        if self.current_layer == LAYER_APPS:
            self._apps = self.db.apps_in(self.current_category)
            self._items = []
            self.grid.set_apps(self._apps)
            self._update_caption()
            if not self._search_active:
                if self._apps:
                    self.stack.setCurrentIndex(0)
                else:
                    self.empty_label.setText(
                        "这个分类还是空的\n把桌面上的快捷方式拖进来"
                        if self.current_category != CAT_ALL
                        else "还没有软件\n把桌面上的快捷方式拖进来试试"
                    )
                    self.stack.setCurrentIndex(2)
            return

        flt = self._current_filter()
        self._items = self.db.items_in(self.current_layer, flt)
        mode = self._view_mode_for(self.current_layer)
        if mode == "list":
            self.item_list.set_items(self._items)
        else:
            self.grid.set_apps(self._items)  # type: ignore[arg-type]
        self._update_caption()
        if not self._search_active:
            if self._items:
                self.stack.setCurrentIndex(3 if mode == "list" else 0)
            else:
                if self.current_layer == LAYER_DOCS:
                    msg = (
                        "这一类还没有文档\n桌面上保存的表格/Word/记事本会自动同步到这里，\n也可以直接把任意文档拖进来"
                        if flt == CAT_ALL
                        else "当前分组暂无文档"
                    )
                else:
                    msg = (
                        "还没有文件夹\n桌面文件夹会自动同步到这里，\n也可以把电脑里常用的项目目录拖进来"
                        if flt == CAT_ALL
                        else "当前分组暂无文件夹"
                    )
                self.empty_label.setText(msg)
                self.stack.setCurrentIndex(2)

    def _filter_display_name(self, layer: str, flt: str) -> str:
        if layer == LAYER_APPS:
            return self.db.category_name(flt)
        if flt == CAT_ALL:
            return "全部"
        if flt == CAT_FAVORITE:
            return "收藏"
        if flt == CAT_RECENT:
            return "最近打开" if layer == LAYER_DOCS else "最近访问"
        if flt == FOLDER_GROUP_DESKTOP:
            return "桌面文件夹"
        if flt == FOLDER_GROUP_MANUAL:
            return "已添加目录"
        return flt

    def _update_caption(self) -> None:
        if self._search_active:
            self.caption.setText(f"跨层搜索结果 · {self.search_list.count()} 个")
            return
        flt = self._current_filter()
        name = self._filter_display_name(self.current_layer, flt)
        if self.current_layer == LAYER_APPS:
            if flt in VIRTUAL:
                self.caption.setText(f"{name} · {len(self._apps)} 个")
            else:
                total_pages = self.grid.page_count()
                page = self.grid.current_page() + 1
                self.caption.setText(
                    f"{name} · 第 {page}/{max(1, total_pages)} 页 · 共 {len(self._apps)} 个"
                )
        else:
            mode = self._view_mode_for(self.current_layer)
            unit = "份文档" if self.current_layer == LAYER_DOCS else "个文件夹"
            if mode == "grid" and self.grid.page_count() > 1:
                page = self.grid.current_page() + 1
                self.caption.setText(
                    f"{name} · 第 {page}/{self.grid.page_count()} 页 · 共 {len(self._items)} {unit}"
                )
            else:
                self.caption.setText(f"{name} · 共 {len(self._items)} {unit}")

    def refresh_all(self, keep_category: bool = True) -> None:
        if not keep_category:
            self.current_category = CAT_ALL
            self._layer_filters[self.current_layer] = CAT_ALL
        self.reload()

    # ============================================================ 分类切换
    def select_category(self, category_id: str) -> None:
        self._layer_filters[self.current_layer] = category_id
        if self.current_layer == LAYER_APPS:
            self.current_category = category_id
        self._clear_search()
        self._reload_apps()
        self.chips.set_current(category_id, animate=False)
        self._update_caption()

    # ============================================================ 搜索（跨三层）
    def _clear_search(self) -> None:
        self._search_active = False
        if self.search.text():
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)

    def _on_search_text(self, text: str) -> None:
        keyword = text.strip()
        if not keyword:
            self._search_active = False
            self.search_list.clear()
            self._reload_apps()
            return
        self._search_active = True
        results = self.library.search_all(keyword)
        self.search_list.clear()
        icon_size = self.grid.metrics()[0] // 2 + 10
        for hit in results:
            pm = icons.pixmap_for(hit.icon_source or hit.path, hit.name, icon_size)
            item = QListWidgetItem(QIcon(pm), f"{hit.name}   [{hit.subtitle}]")
            item.setData(Qt.UserRole, (hit.layer, hit.item_id))
            item.setToolTip(f"{hit.name}\n{hit.subtitle}\n{hit.path}")
            item.setSizeHint(QSize(0, icon_size + 12))
            self.search_list.addItem(item)
        if results:
            self.search_list.setCurrentRow(0)
        self.stack.setCurrentIndex(1)
        self._update_caption()

    def _launch_from_search(self, item: QListWidgetItem) -> None:
        payload = item.data(Qt.UserRole)
        if isinstance(payload, tuple) and len(payload) == 2:
            layer, obj_id = payload
            if layer == LAYER_APPS:
                self.launch_app(int(obj_id))
            else:
                self.launch_item(int(obj_id))
        elif payload:
            self.launch_app(int(payload))

    # ============================================================ 启动软件 / 文档 / 文件夹
    def _on_grid_activated(self, obj_id: int) -> None:
        if self.current_layer == LAYER_APPS:
            self.launch_app(obj_id)
        else:
            self.launch_item(obj_id)

    def _maybe_collapse_after_launch(self) -> None:
        if self.drawer_mode() and self.db.get_bool("collapse_on_launch", False):
            QTimer.singleShot(140, self.collapse_drawer)

    def launch_app(self, app_id: int) -> None:
        app = self.db.app_by_id(app_id)
        if not app:
            return
        if self.library.launch(app):
            self.toast.show_message(f"正在启动 {app.name}")
            self._clear_search()
            self._reload_apps()
            self._maybe_collapse_after_launch()
        else:
            self.toast.show_message(f"启动失败：{app.name} 的路径已失效")

    def launch_item(self, item_id: int) -> None:
        it = self.db.item_by_id(item_id)
        if not it:
            return
        if self.library.launch_item(it):
            self.toast.show_message(f"正在打开 {it.name}")
            self._clear_search()
            self._reload_apps()
            self._maybe_collapse_after_launch()
        else:
            self.toast.show_message(f"打开失败：{it.name} 已移动或不存在")
            self._reload_apps()

    # ============================================================ 右键菜单
    def show_tile_menu(self, app_id: int, global_pos: QPoint) -> None:
        if self.current_layer != LAYER_APPS:
            self.show_item_menu(app_id, global_pos)
            return
        app = self.db.app_by_id(app_id)
        if not app:
            return
        t = self.theme
        menu = QMenu(self)
        menu.setStyleSheet(_menu_qss(t))

        act_open = menu.addAction("打开")
        act_loc = menu.addAction("打开所在位置")
        menu.addSeparator()
        act_fav = menu.addAction("取消收藏" if app.favorite else "添加到收藏")
        move_menu = menu.addMenu("移动到")
        move_menu.setStyleSheet(_menu_qss(t))
        target_map: dict[object, str] = {}
        for c in self.db.categories():
            a = move_menu.addAction(c.name)
            if c.id == app.category_id:
                a.setCheckable(True)
                a.setChecked(True)
            target_map[a] = c.id
        menu.addSeparator()
        act_rename = menu.addAction("重命名")
        act_shortcut = menu.addAction("创建桌面快捷方式")
        act_info = menu.addAction("属性")
        menu.addSeparator()
        act_remove = menu.addAction("从抽屉移除")

        chosen = menu.exec(global_pos)
        if chosen is None:
            return
        if chosen is act_open:
            self.launch_app(app_id)
        elif chosen is act_loc:
            self.library.open_location(app)
            self.toast.show_message("已在资源管理器中定位")
        elif chosen is act_fav:
            self.library.toggle_favorite(app_id)
            self.refresh_all()
            self.toast.show_message("已加入收藏" if not app.favorite else "已取消收藏")
        elif chosen in target_map:
            new_cat = target_map[chosen]
            self.library.move_to_category(app_id, new_cat)
            self._rebuild_chips()
            self._reload_apps()
            self.toast.show_message(f"已移动到「{self.db.category_name(new_cat)}」，以后不会再被自动整理")
        elif chosen is act_rename:
            dlg = TextInputDialog("重命名", "新的显示名称", app.name, t, self)
            if dlg.exec() == QDialog.Accepted and dlg.value():
                self.library.rename(app_id, dlg.value())
                self._reload_apps()
        elif chosen is act_shortcut:
            ok, path, existed = self.library.create_desktop_shortcut(app)
            if not ok:
                self.toast.show_message("创建失败，请检查目标路径")
            elif existed:
                self.toast.show_message("桌面已存在该快捷方式，未重复创建")
            else:
                self.toast.show_message("已在桌面创建快捷方式")
        elif chosen is act_info:
            dlg = AppInfoDialog(app, self.db.category_name(app.category_id), t, self)
            dlg.exec()
        elif chosen is act_remove:
            from PySide6.QtWidgets import QMessageBox

            mb = QMessageBox(self)
            mb.setWindowTitle("从抽屉移除")
            mb.setText(f"把「{app.name}」从这个抽屉里移除？")
            mb.setInformativeText(
                "只是删掉这条记录，不会卸载软件，也不会删除任何文件。\n"
                "移除后它不会再被自动扫描加回来；想找回来，可以到"
                "「管理 → 已移除的项目」里放回。"
            )
            mb.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            mb.setDefaultButton(QMessageBox.No)
            mb.setStyleSheet(message_box_qss(t))
            if mb.exec() != QMessageBox.Yes:
                return
            self.library.remove(app_id)
            self._rebuild_chips()
            self._reload_apps()
            self.toast.show_message("已移除，以后扫描不会再把它加回来")

    def show_item_menu(self, item_id: int, global_pos: QPoint) -> None:
        it = self.db.item_by_id(item_id)
        if not it:
            return
        t = self.theme
        menu = QMenu(self)
        menu.setStyleSheet(_menu_qss(t))

        act_open = menu.addAction("打开文件夹" if it.layer == LAYER_FOLDERS else "打开")
        act_loc = menu.addAction("在资源管理器中定位")
        act_term = menu.addAction("在终端中打开") if it.layer == LAYER_FOLDERS else None
        act_copy = menu.addAction("复制路径")
        menu.addSeparator()
        act_fav = menu.addAction("取消收藏" if it.favorite else "添加到收藏")
        act_rename = menu.addAction("重命名显示名")
        act_info = menu.addAction("属性")
        menu.addSeparator()
        act_remove = menu.addAction("从抽屉隐藏" if it.source == "desktop" else "从抽屉移除")

        chosen = menu.exec(global_pos)
        if chosen is None:
            return
        if chosen is act_open:
            self.launch_item(item_id)
        elif chosen is act_loc:
            self.library.open_item_location(it)
            self.toast.show_message("已在资源管理器中定位")
        elif act_term is not None and chosen is act_term:
            if open_terminal_at(it.path):
                self.toast.show_message("已在目录中打开终端")
            else:
                self.toast.show_message("无法打开终端，请检查目录是否存在")
        elif chosen is act_copy:
            QApplication.clipboard().setText(it.path)
            self.toast.show_message("路径已复制到剪贴板")
        elif chosen is act_fav:
            now_fav = self.library.toggle_item_favorite(item_id)
            self._rebuild_chips()
            self._reload_apps()
            self.toast.show_message("已加入收藏" if now_fav else "已取消收藏")
        elif chosen is act_rename:
            dlg = TextInputDialog("重命名显示名", "在抽屉中显示的名称（不改动原文件名）", it.name, t, self)
            if dlg.exec() == QDialog.Accepted and dlg.value():
                self.library.rename_item(item_id, dlg.value())
                self._reload_apps()
        elif chosen is act_info:
            ItemInfoDialog(it, t, self).exec()
        elif chosen is act_remove:
            from PySide6.QtWidgets import QMessageBox

            mb = QMessageBox(self)
            mb.setWindowTitle("从抽屉移除")
            mb.setText(f"把「{it.name}」从抽屉中移除？")
            mb.setInformativeText(
                "绝不会删除电脑上的原文件或原文件夹。\n"
                + (
                    "移除后不会再被桌面同步自动加回来，可随时在「管理 → 已移除的项目」恢复。"
                    if it.source == "desktop"
                    else "只是移除这个快捷入口，随时可重新拖入。"
                )
            )
            mb.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            mb.setDefaultButton(QMessageBox.No)
            mb.setStyleSheet(message_box_qss(t))
            if mb.exec() != QMessageBox.Yes:
                return
            self.library.remove_item(item_id)
            self._rebuild_chips()
            self._reload_apps()
            self.toast.show_message("已从抽屉移除（原文件完好无损）")

    # ============================================================ 拖入 / 拖出
    def _set_drop_active(self, active: bool) -> None:
        self._drop_active = active
        self.update()

    def on_files_dropped(self, paths: list[str]) -> None:
        if not paths:
            return
        counts = self.library.add_items(paths, target_layer=self.current_layer)
        total_added = counts[LAYER_APPS] + counts[LAYER_DOCS] + counts[LAYER_FOLDERS]
        skipped = counts["skipped"]
        if total_added:
            # 如果添加的全是另一层的项目，顺手切过去让用户立刻看到
            non_zero = [l for l in ALL_LAYERS if counts[l] > 0]
            if len(non_zero) == 1 and non_zero[0] != self.current_layer:
                self.current_layer = non_zero[0]
                self.db.set("active_layer", self.current_layer)
                self._sync_layer_controls()
            self._rebuild_chips()
            self._reload_apps()
            parts = []
            if counts[LAYER_APPS]:
                parts.append(f"{counts[LAYER_APPS]} 个软件")
            if counts[LAYER_DOCS]:
                parts.append(f"{counts[LAYER_DOCS]} 份文档")
            if counts[LAYER_FOLDERS]:
                parts.append(f"{counts[LAYER_FOLDERS]} 个文件夹")
            msg = "已添加 " + "、".join(parts)
            if skipped:
                msg += f"，跳过 {skipped} 个"
            self.toast.show_message(msg)
        elif skipped:
            self.toast.show_message("这些项目已经在抽屉里了")
        else:
            self.toast.show_message("没有识别出可添加的项目")

    def _on_tile_drag_out(self, app_id: int, origin: QPoint) -> None:
        if self.current_layer != LAYER_APPS:
            self._on_item_drag_out(app_id, origin)
            return
        app = self.db.app_by_id(app_id)
        if not app:
            return
        target = app.path or app.lnk_path
        if not target:
            return
        payload = shortcut.prepare_drag_payload(
            app.name, target, app.args, app.workdir, app.icon_source
        )
        if not payload:
            self.toast.show_message("无法准备拖拽，请改用右键创建快捷方式")
            return

        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(payload)])
        mime.setData(MIME_APP_ID, str(app_id).encode("utf-8"))

        drag = QDrag(self)
        drag.setMimeData(mime)
        pm = icons.pixmap_for(app.icon_source or target, app.name, 48)
        if not pm.isNull():
            drag.setPixmap(icons.scaled(pm, 48))
            drag.setHotSpot(QPoint(24, 24))

        before = {str(p) for p in shortcut.desktop_shortcut_paths()}
        self._internal_drop = False
        drag.exec(Qt.CopyAction | Qt.LinkAction | Qt.MoveAction)
        if self._internal_drop:
            return

        after = {str(p) for p in shortcut.desktop_shortcut_paths()}
        new_files = after - before
        if not new_files:
            return
        removed = shortcut.dedupe_desktop_shortcuts()
        still_there = new_files - set(removed)
        if removed and not still_there:
            self.toast.show_message("桌面已存在该快捷方式，未重复创建")
        elif still_there:
            self.toast.show_message("已在桌面创建快捷方式")
        else:
            self.toast.show_message("已处理桌面快捷方式")

    def _on_item_drag_out(self, item_id: int, _origin: QPoint) -> None:
        """从文档/文件夹层拖出：直接提供原文件 URL，方便拖进微信/邮件/其他软件发送。"""
        it = self.db.item_by_id(item_id)
        if not it or not it.path or not os.path.exists(it.path):
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(it.path)])
        mime.setData(MIME_APP_ID, str(item_id).encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        pm = icons.pixmap_for(it.path, it.name, 42)
        if not pm.isNull():
            drag.setPixmap(icons.scaled(pm, 42))
            drag.setHotSpot(QPoint(21, 21))
        self._internal_drop = False
        drag.exec(Qt.CopyAction | Qt.LinkAction)

    def _on_reorder(self, app_id: int, index: int) -> None:
        self._internal_drop = True
        flt = self._current_filter()
        if self.current_layer == LAYER_APPS:
            if flt in VIRTUAL:
                self.toast.show_message("「全部/收藏/最近使用」不能排序，请切到具体分类")
                return
            ids = [a.id for a in self._apps]
            if app_id not in ids:
                return
            ids.remove(app_id)
            index = max(0, min(index, len(ids)))
            ids.insert(index, app_id)
            self.library.reorder(ids)
            self._reload_apps()
            self.toast.show_message("顺序已保存")
        else:
            ids = [it.id for it in self._items]
            if app_id not in ids:
                return
            ids.remove(app_id)
            index = max(0, min(index, len(ids)))
            ids.insert(index, app_id)
            self.library.reorder_items(ids)
            self._reload_apps()
            self.toast.show_message("顺序已保存")

    # ============================================================ 添加 / 整理
    def _on_middle_action(self) -> None:
        if self.current_layer == LAYER_APPS:
            self.run_organize()
        else:
            s_doc, s_dir = self.library.sync_desktop_layers()
            self._rebuild_chips()
            self._reload_apps()
            self.toast.show_message(
                f"已同步桌面：{s_doc.discovered} 份文档、{s_dir.discovered} 个文件夹"
            )

    def pick_files(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        if self.current_layer == LAYER_FOLDERS:
            folder = QFileDialog.getExistingDirectory(self, "选择要添加到抽屉的文件夹", "")
            if folder:
                self.on_files_dropped([folder])
            return
        if self.current_layer == LAYER_DOCS:
            files, _ = QFileDialog.getOpenFileNames(
                self,
                "选择要添加到抽屉的文档（可多选）",
                "",
                "常用文档 (*.xlsx *.xls *.csv *.docx *.doc *.wps *.txt *.md *.pdf *.pptx *.ppt);;所有文件 (*.*)",
            )
            if files:
                self.on_files_dropped(files)
            return

        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择软件或快捷方式（可多选）",
            "",
            "软件与快捷方式 (*.lnk *.exe *.bat *.cmd);;所有文件 (*.*)",
        )
        if files:
            self.on_files_dropped(files)

    def run_organize(self) -> None:
        plan = self.library.plan_organize()
        if plan.count == 0:
            self.toast.show_message(
                f"已经整理好了（{plan.untouched} 个手动分类的软件保持不变）"
            )
            return
        dlg = OrganizeDialog(plan, self.theme, self)
        if dlg.exec() == QDialog.Accepted:
            chosen = dlg.selected()
            n = self.library.apply_organize(chosen)
            self._rebuild_chips()
            self._reload_apps()
            self.toast.show_message(f"已整理 {n} 个软件")

    def open_settings(self) -> None:
        dlg = SettingsDialog(self.db, self.theme, self)
        dlg.changed.connect(self._on_setting_changed)
        dlg.rescanRequested.connect(lambda: self.run_scan(force=True))
        dlg.clearIconsRequested.connect(self._clear_icon_cache)
        dlg.resetWindowRequested.connect(self.reset_position)
        dlg.resetLayoutRequested.connect(self._reset_layout)
        dlg.toggleDesktopIconsRequested.connect(self.toggle_desktop_icons)
        dlg.set_startup_state(self.db.get_bool("startup", False))
        dlg.exec()

    def open_manage(self) -> None:
        dlg = ManageDialog(self.db, self.library, self.theme, self)
        dlg.appsChanged.connect(lambda: self.refresh_all())
        dlg.exec()
        self.refresh_all()

    def open_desktop_report(self) -> None:
        report = desktop_report()
        DesktopReportDialog(report, self.theme, self).exec()

    def _clear_icon_cache(self) -> None:
        icons.clear_cache()
        for page in self.grid._host.pages():  # noqa: SLF001
            for tile in page.tiles():
                tile.refresh_icon()
        self.toast.show_message("图标缓存已清空，下次显示会重新读取")

    def _reset_layout(self) -> None:
        n = self.library.reset_user_layout()
        self.refresh_all(keep_category=False)
        self.toast.show_message(f"已解除 {n} 个软件的锁定，可以重新一键整理了")

    def _on_setting_changed(self, key: str, value) -> None:
        self.db.set(key, value)
        if key == "theme":
            self.apply_theme()
        elif key in ("tile_size",):
            self.grid.set_metrics(str(value))
            self._reload_apps()
        elif key == "sort_mode":
            self._reload_apps()
        elif key in ("sync_desktop_docs", "sync_desktop_folders"):
            self.library.sync_desktop_layers()
            self._rebuild_chips()
            self._reload_apps()
        elif key == "collapse_on_launch":
            pass
        elif key in ("panel_alpha", "corner_radius"):
            self.update()
        elif key == "blur_enabled":
            self._refresh_blur()
        elif key == "always_on_top":
            self._apply_window_flags()
            self.show()
            self._refresh_blur()
        elif key == "auto_hide_fullscreen":
            self._sync_behaviour_timers()
        elif key in ("edge_dock_enabled", "edge_dock_side", "edge_dock_width"):
            self._apply_tab_inset()
            self._sync_behaviour_timers()
            if self.drawer_mode():
                x, y, w, h = self.default_geometry()
                self.resize(w, h)
                self.move(x, y)
                self.show()
                self.raise_()
                self._edge_slide(show=True, animate=False)
                self._edge_shown = True
                side = "左侧" if self.dock_side() == "left" else "右侧"
                self.toast.show_message(
                    f"已开启抽屉模式：鼠标离开会自动收起到屏幕{side}，点把手可以再展开",
                    3200,
                )
            else:
                self._edge_slide(show=True, animate=False)
                self._edge_shown = True
                self._clamp_into_screen()
        elif key == "edge_dock_hover_open":
            self._sync_behaviour_timers()
        elif key == "include_admin_tools":
            self.run_scan(silent=True)
        elif key == "hotkey":
            self.hotkeyChanged.emit()
        elif key == "startup":
            from ..winapi import set_startup

            set_startup(bool(int(value)))

    # ============================================================ 扫描
    def run_scan(self, force: bool = False, silent: bool = False):
        """扫描系统软件 + 同步桌面文档与文件夹。

        silent=True 时走后台线程做磁盘扫描（不阻塞 UI），扫完回主线程合入数据库。
        """
        if silent and not force:
            if self._scan_worker is not None and self._scan_worker.isRunning():
                return None
            worker = _ScanWorker(
                include_admin=self.db.get_bool("include_admin_tools", False),
                sync_docs=self.db.get_bool("sync_desktop_docs", True),
                sync_folders=self.db.get_bool("sync_desktop_folders", True),
                parent=self,
            )
            worker.finishedScan.connect(self._apply_async_scan)
            worker.finished.connect(worker.deleteLater)
            self._scan_worker = worker
            worker.start()
            return None

        dlg: Optional[ScanProgressDialog] = None
        if not silent:
            dlg = ScanProgressDialog(self.theme, self)
            dlg.setModal(True)
            dlg.show()

        def progress(i: int, total: int, text: str) -> None:
            if dlg is not None:
                dlg.set_status(f"正在识别… {i}/{total}  {text}")
            QApplication.processEvents()

        if dlg is not None:
            dlg.set_status("正在扫描开始菜单与桌面软件…")
        QApplication.processEvents()
        stats = self.library.sync_from_system(progress)

        if dlg is not None:
            dlg.set_status("正在同步桌面文档与文件夹…")
        QApplication.processEvents()
        self.library.sync_desktop_layers()

        if dlg is not None:
            dlg.set_status("正在读取图标…")
        QApplication.processEvents()
        self.library.warm_icons(progress)
        if dlg is not None:
            dlg.accept()

        self.refresh_all()
        return stats

    def _apply_async_scan(self, apps_list: list, docs_list: list, folders_list: list) -> None:
        """后台线程扫描完成后，在主线程安全写入 SQLite 并刷新界面。"""
        self._scan_worker = None
        try:
            # 复用现有合入逻辑，避免跨线程共用 sqlite 连接
            orig_scan = scanner.scan_installed
            scanner.scan_installed = lambda _inc=False: apps_list  # type: ignore[assignment]
            try:
                self.library.sync_from_system()
            finally:
                scanner.scan_installed = orig_scan  # type: ignore[assignment]
            if self.db.get_bool("sync_desktop_docs", True):
                self.library._sync_layer_items(LAYER_DOCS, docs_list)  # noqa: SLF001
            if self.db.get_bool("sync_desktop_folders", True):
                self.library._sync_layer_items(LAYER_FOLDERS, folders_list)  # noqa: SLF001
        except Exception:
            pass
        self.refresh_all()

    # ============================================================ 窗口行为
    def _sync_behaviour_timers(self) -> None:
        if self.db.get_bool("auto_hide_fullscreen", True):
            self._fullscreen_timer.start()
        else:
            self._fullscreen_timer.stop()
            if self._hidden_for_fullscreen:
                self._hidden_for_fullscreen = False
                self.show()
        if self.db.get_bool("edge_dock_enabled", False):
            self._edge_timer.start()
        else:
            self._edge_timer.stop()

    def _poll_fullscreen(self) -> None:
        if not self.isVisible() and not self._hidden_for_fullscreen:
            return
        # 用户刚刚主动唤起过窗口，先给几秒钟不被自动隐藏
        import time

        if time.monotonic() < self._fullscreen_snooze:
            return
        own = (int(self.winId()),)
        full = foreground_is_fullscreen(own)
        if full and self.isVisible():
            self._hidden_for_fullscreen = True
            self.hide()
        elif not full and self._hidden_for_fullscreen:
            self._hidden_for_fullscreen = False
            self.show()
            self._refresh_blur()

    def note_user_summoned(self) -> None:
        """记录「是用户主动叫出来的窗口」，避免刚唤出就被全屏检测收走。"""
        import time

        self._fullscreen_snooze = time.monotonic() + 8.0
        self._hidden_for_fullscreen = False

    def _dock_geometry(self) -> tuple[QPoint, QPoint, str]:
        """返回 (收起位置, 展开位置, 停靠边)，全部用 Qt 逻辑坐标。

        收起时留在屏幕上的那一条，就是把手所在的那一条：
        停靠左侧 → 窗口向右滑出屏幕，露出来的是窗口最右边一条；停靠右侧反之。
        """
        avail = logical_anchor_geometry(QRect(self.pos(), self.size()))
        side = self.dock_side()
        w = self.width()
        tw = max(1, self._tab_width())
        y = min(max(self.y(), avail.top()), max(avail.top(), avail.bottom() - VISIBLE_MIN_H))
        if side == "left":
            shown = QPoint(avail.left(), y)
            hidden = QPoint(avail.left() - w + tw, y)
        else:
            shown = QPoint(avail.right() - w + 1, y)
            hidden = QPoint(avail.right() - tw + 1, y)
        return hidden, shown, side

    def _edge_slide(self, show: bool, animate: bool = True) -> None:
        hidden, shown, _side = self._dock_geometry()
        target = shown if show else hidden
        self._edge_shown = show
        if show:
            self._pointer_inside_since_expand = False
        if not animate:
            if self._edge_anim is not None:
                self._edge_anim.stop()
            self.move(target)
            self._remember_geometry()
            self.update()
            return
        if self._edge_anim is not None:
            self._edge_anim.stop()
        anim = QPropertyAnimation(self, b"pos", self)
        anim.setDuration(240)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.setStartValue(self.pos())
        anim.setEndValue(target)
        anim.start()
        self._edge_anim = anim
        self.update()

    def _collapsible_now(self) -> bool:
        """现在适合自动收起吗（正在搜索 / 开着对话框 / 拖着窗口时不要收）。"""
        from PySide6.QtWidgets import QApplication

        if not self.drawer_mode() or not self.isVisible():
            return False
        if self._search_active or self._resize_edges:
            return False
        if QApplication.activeModalWidget() is not None:
            return False
        if QApplication.activePopupWidget() is not None:
            return False
        if self._drag_offset is not None:
            return False
        return True

    def _poll_edge(self) -> None:
        if not self.drawer_mode() or not self.isVisible():
            return
        if not self._collapsible_now():
            self._leave_since = 0.0
            return

        import time

        now = time.monotonic()
        hidden, shown, side = self._dock_geometry()
        cursor = QCursor.pos()
        hovered_layer: Optional[str] = None
        for layer, rect in self._tab_rects():
            g_rect = QRect(
                self.mapToGlobal(rect.toRect().topLeft()),
                rect.size().toSize(),
            )
            if g_rect.contains(cursor):
                hovered_layer = layer
                break
        on_tab = hovered_layer is not None

        if not self._edge_shown:
            # 收起状态：鼠标碰到任意一层把手就高亮；允许"悬停即展开"就直接展开到该层
            if on_tab:
                if self.db.get_bool("edge_dock_hover_open", False):
                    if hovered_layer and hovered_layer != self.current_layer:
                        self.switch_layer(hovered_layer)
                    self._edge_slide(show=True)
                elif not self._tab_hot or self._hot_tab_layer != hovered_layer:
                    self._tab_hot = True
                    self._hot_tab_layer = hovered_layer
                    self.update()
            elif self._tab_hot or self._hot_tab_layer is not None:
                self._tab_hot = False
                self._hot_tab_layer = None
                self.update()
            self._leave_since = 0.0
            return

        # 展开状态：鼠标离开窗口一段时间就自动收回
        inside = self.frameGeometry().contains(cursor)
        if inside:
            self._pointer_inside_since_expand = True
            self._leave_since = 0.0
            if self._hot_tab_layer != hovered_layer:
                self._hot_tab_layer = hovered_layer
                self._tab_hot = hovered_layer is not None
                self.update()
            return
        if not self._pointer_inside_since_expand:
            # 唤起后鼠标一直没进来过：可能是刚用快捷键/托盘叫出来，
            # 手还停在别处 —— 这种情况不能算「用户用完离开了」，别收。
            return
        if not self.db.get_bool("edge_dock_auto_collapse", True):
            return
        if self._leave_since <= 0.0:
            self._leave_since = now
        elif now - self._leave_since >= 0.65:
            self._leave_since = 0.0
            self._edge_slide(show=False)

    # ============================================================ 事件
    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._clamp_into_screen()
        self._remember_geometry()
        self._refresh_blur()
        self._sync_behaviour_timers()
        if self._needs_geometry_repair:
            self._needs_geometry_repair = False
            QTimer.singleShot(
                500, lambda: self.toast.show_message("窗口原先在屏幕外，已移回可见区域")
            )
        if self.drawer_mode():
            self._apply_tab_inset()
            # 按当前状态重新贴边（收起就还收起、展开就还展开），不擅自改变状态
            self._edge_slide(show=self._edge_shown, animate=False)
            if self._last_geometry is None:
                _, shown, _side = self._dock_geometry()
                self._last_geometry = QRect(shown, self.size())

    def ensure_on_screen(self) -> bool:
        """窗口如果跑到屏幕外（换屏 / 改缩放 / 存档坏了），拉回可见区域。

        返回是否真的修过。托盘和快捷键唤起时都会先走这一步，
        避免「明明点了，却什么都没出现」。
        """
        if self.drawer_mode():
            # 抽屉模式位置由停靠边定，不需要（也不能）做「跑出屏幕」的抢救，
            # 只把纵向拉回可见范围。
            avail = logical_anchor_geometry(QRect(self.pos(), self.size()))
            if self.y() < avail.top() or self.y() > avail.bottom() - VISIBLE_MIN_H:
                self.move(self.x(), max(avail.top(), avail.bottom() - VISIBLE_MIN_H))
                self._edge_slide(show=self._edge_shown, animate=False)
                return True
            return False
        if not is_on_screen(QRect(self.pos(), self.size())):
            x, y, w, h = self.default_geometry()
            self.resize(w, h)
            self.move(x, y)
            self._remember_geometry()
            return True
        self._clamp_into_screen()
        return False

    def is_on_screen_now(self) -> bool:
        """当前是否真的有一块露在屏幕上（用于托盘「显示/隐藏」的判断）。"""
        if self.drawer_mode():
            # 抽屉模式只要把手那一条还在屏幕里就算可见
            piece = visible_area(QRect(self.pos(), self.size()))
            return piece.width() >= 8 and piece.height() >= 40
        return is_on_screen(QRect(self.pos(), self.size()))

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self.save_geometry()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.save_geometry()
        super().closeEvent(event)

    # ---------------------------------------------------------- 移动 / 缩放
    def _edge_hit(self, pos: QPoint) -> int:
        flags = 0
        tw = self._tab_width()
        # 抽屉模式下贴着屏幕的那一侧不放缩放手柄，否则会和「点把手」打架
        if not (tw and not self._tab_on_left()):
            if pos.x() <= EDGE:
                flags |= 1
        if not (tw and self._tab_on_left()):
            if pos.x() >= self.width() - EDGE:
                flags |= 2
        if pos.y() <= EDGE:
            flags |= 4
        if pos.y() >= self.height() - EDGE:
            flags |= 8
        return flags

    @staticmethod
    def _cursor_for(flags: int) -> Qt.CursorShape:
        if flags in (1, 2):
            return Qt.SizeHorCursor
        if flags in (4, 8):
            return Qt.SizeVerCursor
        if flags in (1 | 4, 2 | 8):
            return Qt.SizeFDiagCursor
        if flags in (2 | 4, 1 | 8):
            return Qt.SizeBDiagCursor
        return Qt.ArrowCursor

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.LeftButton:
            return
        pos = event.position().toPoint()
        # 抽屉模式下：点任意一层把手 = 展开到该层 / 切换层 / 再点当前层收起
        if self.drawer_mode():
            hit_layer = self._tab_at(QPointF(pos))
            if hit_layer is not None:
                self._tab_pressed = True
                self._pressed_tab_layer = hit_layer
                self.update()
                return
        flags = self._edge_hit(pos)
        if flags:
            self._resize_edges = flags
            self._resize_start = (event.globalPosition().toPoint(), self.geometry())
        else:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        if self._resize_edges and self._resize_start:
            start, geo = self._resize_start
            now = event.globalPosition().toPoint()
            dx = now.x() - start.x()
            dy = now.y() - start.y()
            left, top, w, h = geo.left(), geo.top(), geo.width(), geo.height()
            if self._resize_edges & 1:
                new_left = min(left + dx, left + w - MIN_W)
                w += left - new_left
                left = new_left
            if self._resize_edges & 2:
                w = max(MIN_W, w + dx)
            if self._resize_edges & 4:
                new_top = min(top + dy, top + h - MIN_H)
                h += top - new_top
                top = new_top
            if self._resize_edges & 8:
                h = max(MIN_H, h + dy)
            self.setGeometry(left, top, max(MIN_W, w), max(MIN_H, h))
            return
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            target = event.globalPosition().toPoint() - self._drag_offset
            if self.drawer_mode():
                # 抽屉模式：只能沿停靠边上下移动，横向由「展开/收起」控制
                avail = logical_anchor_geometry(QRect(self.pos(), self.size()))
                y = min(max(target.y(), avail.top()),
                        max(avail.top(), avail.bottom() - VISIBLE_MIN_H))
                self.move(self.x(), y)
            else:
                self.move(target)
            return
        if self.drawer_mode() and self._tab_at(QPointF(pos)) is not None:
            self.setCursor(Qt.PointingHandCursor)
            return
        self.setCursor(self._cursor_for(self._edge_hit(pos)))

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if getattr(self, "_tab_pressed", False):
            pressed_layer = self._pressed_tab_layer
            self._tab_pressed = False
            self._pressed_tab_layer = None
            self.update()
            hit_layer = self._tab_at(QPointF(event.position().toPoint()))
            if hit_layer is not None and hit_layer == pressed_layer:
                if not self._edge_shown:
                    self.switch_layer(hit_layer)
                    self.open_drawer()
                elif hit_layer == self.current_layer:
                    self.collapse_drawer()
                else:
                    self.switch_layer(hit_layer)
            return
        if self._resize_edges or self._drag_offset is not None:
            self._remember_geometry()
            self.save_geometry()
            if self.drawer_mode():
                # 松手后回到贴边的位置，别停在屏幕中间
                self._edge_slide(show=self._edge_shown, animate=False)
        self._resize_edges = 0
        self._resize_start = None
        self._drag_offset = None
        self.setCursor(Qt.ArrowCursor)

    def wheelEvent(self, event) -> None:  # noqa: N802
        if self.stack.currentIndex() == 0:
            self.grid.wheelEvent(event)
        else:
            super().wheelEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        if key == Qt.Key_Escape:
            if self._search_active:
                self._clear_search()
                self._reload_apps()
            elif self.drawer_mode():
                # 抽屉模式下 Esc = 收回抽屉，而不是整个关掉
                self.collapse_drawer()
            else:
                self.save_geometry()
                self.hide()
            return
        if self.search.hasFocus():
            if key in (Qt.Key_Return, Qt.Key_Enter):
                item = self.search_list.currentItem()
                if item:
                    self._launch_from_search(item)
                return
            if key == Qt.Key_Down:
                row = self.search_list.currentRow()
                self.search_list.setCurrentRow(min(row + 1, self.search_list.count() - 1))
                return
            if key == Qt.Key_Up:
                row = self.search_list.currentRow()
                self.search_list.setCurrentRow(max(row - 1, 0))
                return
        if key == Qt.Key_Left:
            self.grid.prev_page()
            self._update_caption()
            return
        if key == Qt.Key_Right:
            self.grid.next_page()
            self._update_caption()
            return
        if key == Qt.Key_F and event.modifiers() & Qt.ControlModifier:
            self.search.setFocus()
            self.search.selectAll()
            return
        if event.modifiers() & Qt.ControlModifier:
            if key == Qt.Key_1:
                self.switch_layer(LAYER_APPS)
                return
            if key == Qt.Key_2:
                self.switch_layer(LAYER_DOCS)
                return
            if key == Qt.Key_3:
                self.switch_layer(LAYER_FOLDERS)
                return
        super().keyPressEvent(event)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.search and event.type() == QEvent.KeyPress:
            key = event.key()
            if key in (Qt.Key_Return, Qt.Key_Enter) and self._search_active:
                item = self.search_list.currentItem()
                if item:
                    self._launch_from_search(item)
                    return True
            elif key == Qt.Key_Down and self._search_active and self.search_list.count() > 0:
                row = self.search_list.currentRow()
                self.search_list.setCurrentRow(min(row + 1, self.search_list.count() - 1))
                return True
            elif key == Qt.Key_Up and self._search_active and self.search_list.count() > 0:
                row = self.search_list.currentRow()
                self.search_list.setCurrentRow(max(row - 1, 0))
                return True
            elif key == Qt.Key_Escape:
                if self._search_active:
                    self._clear_search()
                    self._reload_apps()
                    self.search.clearFocus()
                    return True
        return super().eventFilter(obj, event)

    # ---------------------------------------------------------------- 绘制
    def _rounded_path(self, rect: QRectF, tl: float, tr: float, br: float,
                      bl: float) -> QPainterPath:
        path = QPainterPath()
        path.moveTo(rect.left() + tl, rect.top())
        path.lineTo(rect.right() - tr, rect.top())
        if tr:
            path.quadTo(rect.right(), rect.top(), rect.right(), rect.top() + tr)
        path.lineTo(rect.right(), rect.bottom() - br)
        if br:
            path.quadTo(rect.right(), rect.bottom(), rect.right() - br, rect.bottom())
        path.lineTo(rect.left() + bl, rect.bottom())
        if bl:
            path.quadTo(rect.left(), rect.bottom(), rect.left(), rect.bottom() - bl)
        path.lineTo(rect.left(), rect.top() + tl)
        if tl:
            path.quadTo(rect.left(), rect.top(), rect.left() + tl, rect.top())
        path.closeSubpath()
        return path

    def _drawn_side(self) -> int:
        """当前窗口的哪一侧正贴着屏幕：-1 左、0 没贴、1 右。"""
        if not self.drawer_mode() or not self._edge_shown:
            return 0
        return -1 if self.dock_side() == "left" else 1

    def paintEvent(self, event) -> None:  # noqa: N802
        t = self.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        alpha = int(255 * max(0, min(100, self.db.get_int("panel_alpha", 45))) / 100)
        radius = float(self.db.get_int("corner_radius", 18))
        drawn = self._drawn_side()

        # ---- 玻璃面板
        panel = self._panel_rect().adjusted(0.5, 0.5, -0.5, -0.5)
        r_tl = r_tr = r_br = r_bl = radius
        if drawn == -1:
            # 贴左屏边：左边两角拉平，才像从屏幕里长出来
            r_tl = r_bl = 0.0
        elif drawn == 1:
            r_tr = r_br = 0.0
        path = self._rounded_path(panel, r_tl, r_tr, r_br, r_bl)

        base = QColor(t.panel_rgb[0], t.panel_rgb[1], t.panel_rgb[2], alpha)
        p.fillPath(path, base)
        p.setPen(QColor(*t.border_rgba))
        p.drawPath(path)

        # ---- 抽屉把手
        if self.drawer_mode():
            self._paint_tab(p, t, alpha, drawn)

        if self._drop_active:
            pen = p.pen()
            pen.setColor(t.color('accent'))
            pen.setWidthF(2.0)
            pen.setStyle(Qt.DashLine)
            p.setPen(pen)
            inner = panel.adjusted(3, 3, -3, -3)
            p2 = QPainterPath()
            p2.addRoundedRect(inner, max(0.0, radius - 2), max(0.0, radius - 2))
            p.drawPath(p2)
            p.setPen(t.color('text_primary'))
            f = QFont(self.font())
            f.setPixelSize(12)
            p.setFont(f)
            p.drawText(
                QRectF(inner.left(), inner.bottom() - 34, inner.width(), 30),
                Qt.AlignCenter,
                "松手即可添加",
            )
        p.end()

    def _paint_tab(self, p: QPainter, t: Theme, panel_alpha: int, drawn: int) -> None:
        """画三层独立拉手：软件 / 文档 / 文件夹，点哪层直接拉开哪一层。"""
        tabs = self._tab_rects()
        if not tabs:
            return
        tw = self._tab_width()
        inset = 3.0
        meta = {
            LAYER_APPS: ("grid", "软件"),
            LAYER_DOCS: ("doc", "文档"),
            LAYER_FOLDERS: ("folder", "文件夹"),
        }
        on_left = self._tab_on_left()
        show_text = tw >= 24

        for layer, outer in tabs:
            if outer.isEmpty():
                continue
            # 贴着面板/屏幕边缘那一侧拉平紧贴，伸向桌面的外侧做圆角拉手
            bar_w = max(6.0, tw - 1.0)
            if on_left:
                # 停靠屏幕右侧：把手在窗口左边缘，右侧紧贴面板，左侧伸向桌面做圆角
                rect = QRectF(outer.left() + 0.5, outer.top(), bar_w, outer.height())
                flat_left, flat_right = False, True
            else:
                # 停靠屏幕左侧：把手在窗口右边缘，左侧紧贴面板，右侧伸向桌面做圆角
                rect = QRectF(outer.left() - 0.5, outer.top(), bar_w, outer.height())
                flat_left, flat_right = True, False

            active = layer == self.current_layer
            hot = (
                self._hot_tab_layer == layer
                or self._pressed_tab_layer == layer
            )
            # 收起状态时把手就是唯一可见的东西，给不可突破的可见度下限
            alpha = min(255, panel_alpha + (76 if not self._edge_shown else 38))
            if not self._edge_shown:
                alpha = max(alpha, 152 if active else 128)
            elif active:
                alpha = min(255, alpha + 28)
            if hot:
                alpha = min(255, alpha + 44)

            radius = min(10.0, rect.width() / 2.2)
            r_tl = r_bl = (0.0 if flat_left else radius)
            r_tr = r_br = (0.0 if flat_right else radius)

            path = self._rounded_path(rect, r_tl, r_tr, r_br, r_bl)
            fill = QColor(t.panel_rgb[0], t.panel_rgb[1], t.panel_rgb[2], alpha)
            p.fillPath(path, fill)

            border = t.color("accent") if (hot or (active and self._edge_shown)) else QColor(*t.border_rgba)
            pen = p.pen()
            pen.setColor(border)
            pen.setWidthF(1.4 if (hot or active) else 1.0)
            p.setPen(pen)
            p.drawPath(path)

            # 激活层的强调色指示条（放在靠内侧，干净不抢字）
            if active:
                accent_bar = QRectF(
                    rect.right() - 2.6 if on_left else rect.left() + 0.6,
                    rect.top() + 12.0,
                    2.2,
                    max(12.0, rect.height() - 24.0),
                )
                bar_path = QPainterPath()
                bar_path.addRoundedRect(accent_bar, 1.1, 1.1)
                p.fillPath(bar_path, t.color("accent"))

            glyph_name, label = meta[layer]
            fg = t.color("accent") if (active and hot) else (
                t.color("text_primary") if (active or hot) else t.color("text_secondary")
            )
            cx = rect.center().x()
            if show_text:
                icon_sz = 12.0
                chars = list(label)
                f = QFont(self.font())
                f.setPixelSize(10)
                f.setWeight(QFont.DemiBold if active else QFont.Normal)
                p.setFont(f)
                char_h = 12.0
                total_content = icon_sz + 4.0 + len(chars) * char_h
                y = rect.center().y() - total_content / 2.0
                glyphs.draw_glyph(
                    p, glyph_name,
                    QRectF(cx - icon_sz / 2.0, y, icon_sz, icon_sz),
                    t.color("accent") if active else fg,
                    1.7,
                )
                y += icon_sz + 4.0
                p.setPen(fg)
                for ch in chars:
                    p.drawText(
                        QRectF(rect.left(), y, rect.width(), char_h),
                        Qt.AlignCenter,
                        ch,
                    )
                    y += char_h
            else:
                icon_sz = max(10.0, min(14.0, rect.width() - 4.0))
                glyphs.draw_glyph(
                    p, glyph_name,
                    QRectF(cx - icon_sz / 2.0, rect.center().y() - icon_sz / 2.0, icon_sz, icon_sz),
                    t.color("accent") if active else fg,
                    1.7,
                )

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "toast"):
            self.toast._reposition()  # noqa: SLF001
        self._update_caption()
        self._remember_geometry()
        if self.drawer_mode():
            self._apply_tab_inset()

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        self._remember_geometry()


def _menu_qss(t: Theme) -> str:
    return f"""
    QMenu {{
        background: {t.css('menu_bg')};
        color: {t.css('menu_text')};
        border: 1px solid rgba({t.border_rgba[0]},{t.border_rgba[1]},{t.border_rgba[2]},{max(t.border_rgba[3], 30)});
        border-radius: 10px;
        padding: 6px;
        font-size: 13px;
    }}
    QMenu::item {{ padding: 7px 26px 7px 12px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {t.css('menu_hover_bg')}; }}
    QMenu::separator {{ height: 1px; background: rgba(140,140,150,0.28); margin: 5px 8px; }}
    """
