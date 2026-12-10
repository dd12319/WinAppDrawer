"""设置、一键整理、软件管理、桌面盘点等对话框。"""
from __future__ import annotations

import os
from typing import Iterable, Optional

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame,
    QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
    QSlider, QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from ..db import CAT_FAVORITE, LAYER_LABELS, App, Database
from ..paths import APP_VERSION, data_dir
from ..service import MoveProposal, OrganizePlan
from ..theme import Theme, all_choices as theme_choices
from ..winapi import enable_blur, get_desktop_icons_visible
from .style import build_qss, message_box_qss
from .widgets import GhostButton, rgba

TILE_LABELS = {"small": "小", "medium": "中", "large": "大"}
SORT_LABELS = [
    ("manual", "手动顺序（文档默认按最新修改时间）"),
    ("usage", "按使用频率（越常用越靠前）"),
]
# 抽屉把手是竖向的，只支持贴左右两侧屏幕
DOCK_LABELS = [("left", "屏幕左侧"), ("right", "屏幕右侧")]


class GlassDialog(QDialog):
    """统一外观的无边框对话框：圆角 + 半透明 + 毛玻璃 + 可拖动。"""

    def __init__(
        self,
        title: str,
        theme: Theme,
        parent: Optional[QWidget] = None,
        width: int = 560,
        height: int = 600,
        resizable: bool = False,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._drag_offset: Optional[QPoint] = None
        self.setWindowFlags(
            Qt.Dialog | Qt.FramelessWindowHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle(title)
        self.resize(width, height)
        self.setStyleSheet(build_qss(theme))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)

        root = QWidget(self)
        root.setObjectName("glassRoot")
        outer.addWidget(root)

        self._root_layout = QVBoxLayout(root)
        self._root_layout.setContentsMargins(18, 14, 18, 16)
        self._root_layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(8)
        self._title = QLabel(title, root)
        self._title.setObjectName("bigTitle")
        f = QFont(self._title.font())
        f.setPixelSize(15)
        f.setWeight(QFont.DemiBold)
        self._title.setFont(f)
        header.addWidget(self._title)
        header.addStretch(1)
        self._close = GhostButton("close", "", theme, 13, root)
        self._close.clicked.connect(self.reject)
        header.addWidget(self._close)
        self._root_layout.addLayout(header)

        line = QFrame(root)
        line.setFixedHeight(1)
        line.setStyleSheet(
            "background: rgba(%d,%d,%d,%d);" % theme.separator_rgba
        )
        self._root_layout.addWidget(line)

        self._body = QVBoxLayout()
        self._body.setSpacing(12)
        self._root_layout.addLayout(self._body, 1)

    def body(self) -> QVBoxLayout:
        return self._body

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.setStyleSheet(build_qss(theme))

    # ---------------------------------------------------------------- 拖动
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and event.position().y() < 56:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        try:
            hwnd = int(self.winId())
            # 对话框里全是表单，底色比主窗略实一些保证可读；毛玻璃着色保持轻。
            tint = (255, 255, 255) if not self._theme.is_dark else (18, 18, 22)
            enable_blur(hwnd, True, tint, 96 if not self._theme.is_dark else 88)
        except Exception:
            pass

    def paintEvent(self, event) -> None:  # noqa: N802
        t = self._theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(10.5, 10.5, -10.5, -10.5)
        path = QPainterPath()
        path.addRoundedRect(r, 18.0, 18.0)
        base = QColor(t.panel_rgb[0], t.panel_rgb[1], t.panel_rgb[2], 228)
        p.fillPath(path, base)
        p.setPen(QColor(*t.border_rgba))
        p.drawPath(path)
        p.end()


# --------------------------------------------------------------------- 通用件
def section_title(text: str, parent: QWidget) -> QLabel:
    lab = QLabel(text, parent)
    lab.setObjectName("sectionTitle")
    f = QFont(lab.font())
    f.setPixelSize(12)
    f.setWeight(QFont.DemiBold)
    lab.setFont(f)
    lab.setStyleSheet(
        "color: rgba(150,150,160,1); letter-spacing: 0.5px;"
    )
    return lab


def hint(text: str, parent: QWidget) -> QLabel:
    lab = QLabel(text, parent)
    lab.setObjectName("hint")
    lab.setWordWrap(True)
    return lab


def make_scroll(inner: QWidget, parent: QWidget) -> QScrollArea:
    area = QScrollArea(parent)
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setWidget(inner)
    return area


class HotkeyEdit(QLineEdit):
    """点一下，然后按组合键即可录入。"""

    captured = Signal(str)

    def __init__(self, value: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setText(value)
        self.setReadOnly(True)
        self.setPlaceholderText("点这里再按组合键")
        self.setCursor(Qt.PointingHandCursor)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        mods = event.modifiers()
        if key in (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta):
            return
        if key == Qt.Key_Escape:
            self.clearFocus()
            return
        parts: list[str] = []
        if mods & Qt.ControlModifier:
            parts.append("Ctrl")
        if mods & Qt.AltModifier:
            parts.append("Alt")
        if mods & Qt.ShiftModifier:
            parts.append("Shift")
        if mods & Qt.MetaModifier:
            parts.append("Win")
        if not parts:
            return
        seq = QKeySequence(key)
        text = seq.toString(QKeySequence.PortableText)
        if not text:
            return
        parts.append(text)
        value = "+".join(parts)
        self.setText(value)
        self.captured.emit(value)


# ------------------------------------------------------------------- 设置
class SettingsDialog(GlassDialog):
    changed = Signal(str, object)
    rescanRequested = Signal()
    clearIconsRequested = Signal()
    resetWindowRequested = Signal()
    resetLayoutRequested = Signal()
    toggleDesktopIconsRequested = Signal()

    def __init__(self, db: Database, theme: Theme,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__("设置", theme, parent, 520, 640)
        self.db = db

        inner = QWidget()
        form = QVBoxLayout(inner)
        form.setContentsMargins(2, 2, 2, 2)
        form.setSpacing(10)

        # ---- 外观
        form.addWidget(section_title("外观", inner))
        row = QHBoxLayout()
        row.addWidget(QLabel("主题", inner))
        self.theme_box = QComboBox(inner)
        for key, label, desc in theme_choices():
            self.theme_box.addItem(f"{label}　·　{desc}", key)
        self._select_data(self.theme_box, db.get("theme", "dark"))
        self.theme_box.currentIndexChanged.connect(
            lambda _i: self.changed.emit("theme", self.theme_box.currentData())
        )
        row.addWidget(self.theme_box, 1)
        form.addLayout(row)

        form.addWidget(QLabel("背景不透明度", inner))
        orow = QHBoxLayout()
        self.opacity = QSlider(Qt.Horizontal, inner)
        self.opacity.setRange(5, 100)
        self.opacity.setValue(db.get_int("panel_alpha", 45))
        self.opacity_label = QLabel(f"{self.opacity.value()}%", inner)
        self.opacity_label.setFixedWidth(44)
        self.opacity.valueChanged.connect(self._on_opacity)
        orow.addWidget(self.opacity, 1)
        orow.addWidget(self.opacity_label)
        form.addLayout(orow)
        form.addWidget(
            hint("数字越小越透，能透过毛玻璃看见桌面；100% 则完全不透明。", inner)
        )

        form.addWidget(QLabel("圆角", inner))
        rrow = QHBoxLayout()
        self.radius = QSlider(Qt.Horizontal, inner)
        self.radius.setRange(0, 30)
        self.radius.setValue(db.get_int("corner_radius", 18))
        self.radius_label = QLabel(f"{self.radius.value()} px", inner)
        self.radius_label.setFixedWidth(44)
        self.radius.valueChanged.connect(self._on_radius)
        rrow.addWidget(self.radius, 1)
        rrow.addWidget(self.radius_label)
        form.addLayout(rrow)

        irow = QHBoxLayout()
        irow.addWidget(QLabel("图标大小", inner))
        self.tile_box = QComboBox(inner)
        for key, label in TILE_LABELS.items():
            self.tile_box.addItem(label, key)
        self._select_data(self.tile_box, db.get("tile_size", "medium"))
        self.tile_box.currentIndexChanged.connect(
            lambda _i: self.changed.emit("tile_size", self.tile_box.currentData())
        )
        irow.addWidget(self.tile_box, 1)
        form.addLayout(irow)

        srow = QHBoxLayout()
        srow.addWidget(QLabel("排序方式", inner))
        self.sort_box = QComboBox(inner)
        for key, label in SORT_LABELS:
            self.sort_box.addItem(label, key)
        self._select_data(self.sort_box, db.get("sort_mode", "manual"))
        self.sort_box.currentIndexChanged.connect(
            lambda _i: self.changed.emit("sort_mode", self.sort_box.currentData())
        )
        srow.addWidget(self.sort_box, 1)
        form.addLayout(srow)

        self.blur_check = QCheckBox("毛玻璃背景（模糊后面的桌面）", inner)
        self.blur_check.setChecked(db.get_bool("blur_enabled", True))
        self.blur_check.toggled.connect(
            lambda v: self.changed.emit("blur_enabled", 1 if v else 0)
        )
        form.addWidget(self.blur_check)

        # ---- 窗口行为
        form.addSpacing(6)
        form.addWidget(section_title("窗口行为", inner))
        self.top_check = QCheckBox("始终置顶", inner)
        self.top_check.setChecked(db.get_bool("always_on_top", True))
        self.top_check.toggled.connect(
            lambda v: self.changed.emit("always_on_top", 1 if v else 0)
        )
        form.addWidget(self.top_check)

        self.fullscreen_check = QCheckBox("全屏软件时自动隐藏（游戏 / PPT / 视频 / 全屏浏览器）", inner)
        self.fullscreen_check.setChecked(db.get_bool("auto_hide_fullscreen", True))
        self.fullscreen_check.toggled.connect(
            lambda v: self.changed.emit("auto_hide_fullscreen", 1 if v else 0)
        )
        form.addWidget(self.fullscreen_check)

        form.addSpacing(6)
        form.addWidget(section_title("抽屉模式", inner))
        self.edge_check = QCheckBox(
            "贴边收起：只在屏幕边缘留一个把手，桌面彻底清爽", inner
        )
        self.edge_check.setChecked(db.get_bool("edge_dock_enabled", False))
        self.edge_check.toggled.connect(self._on_drawer_toggled)
        form.addWidget(self.edge_check)
        form.addWidget(
            hint(
                "开启后：鼠标离开抽屉就自动收起，只在屏幕边缘留一个小把手；"
                "点一下把手就能把抽屉拉出来。",
                inner,
            )
        )

        drow = QHBoxLayout()
        self.dock_label = QLabel("停靠边", inner)
        drow.addWidget(self.dock_label)
        self.dock_box = QComboBox(inner)
        for key, label in DOCK_LABELS:
            self.dock_box.addItem(label, key)
        self._select_data(self.dock_box, db.get("edge_dock_side", "left"))
        self.dock_box.currentIndexChanged.connect(
            lambda _i: self.changed.emit("edge_dock_side", self.dock_box.currentData())
        )
        drow.addWidget(self.dock_box, 1)
        form.addLayout(drow)

        self.tab_label = QLabel("把手宽度", inner)
        form.addWidget(self.tab_label)
        wrow = QHBoxLayout()
        self.tab_width = QSlider(Qt.Horizontal, inner)
        self.tab_width.setRange(18, 56)
        self.tab_width.setValue(db.get_int("edge_dock_width", 30))
        self.tab_width_label = QLabel(f"{self.tab_width.value()} px", inner)
        self.tab_width_label.setFixedWidth(50)
        self.tab_width.valueChanged.connect(self._on_tab_width)
        wrow.addWidget(self.tab_width, 1)
        wrow.addWidget(self.tab_width_label)
        form.addLayout(wrow)

        self.hover_open_check = QCheckBox("鼠标移到把手上就直接展开（不用点）", inner)
        self.hover_open_check.setChecked(db.get_bool("edge_dock_hover_open", False))
        self.hover_open_check.toggled.connect(
            lambda v: self.changed.emit("edge_dock_hover_open", 1 if v else 0)
        )
        form.addWidget(self.hover_open_check)

        self.auto_collapse_check = QCheckBox("鼠标离开时自动收回", inner)
        self.auto_collapse_check.setChecked(db.get_bool("edge_dock_auto_collapse", True))
        self.auto_collapse_check.toggled.connect(
            lambda v: self.changed.emit("edge_dock_auto_collapse", 1 if v else 0)
        )
        form.addWidget(self.auto_collapse_check)

        self.collapse_launch_check = QCheckBox("点击打开软件/文档/文件夹后自动收起抽屉", inner)
        self.collapse_launch_check.setChecked(db.get_bool("collapse_on_launch", False))
        self.collapse_launch_check.toggled.connect(
            lambda v: self.changed.emit("collapse_on_launch", 1 if v else 0)
        )
        form.addWidget(self.collapse_launch_check)

        self._drawer_option_widgets = (
            self.dock_label, self.dock_box, self.tab_label, self.tab_width,
            self.tab_width_label, self.hover_open_check, self.auto_collapse_check,
            self.collapse_launch_check,
        )
        self._sync_drawer_options()

        # ---- 三层抽屉与清爽桌面
        form.addSpacing(6)
        form.addWidget(section_title("三层抽屉与清爽桌面", inner))
        self.sync_docs_check = QCheckBox("自动实时同步桌面文档到「文档」层（表格 / Word / 记事本 / PDF 等）", inner)
        self.sync_docs_check.setChecked(db.get_bool("sync_desktop_docs", True))
        self.sync_docs_check.toggled.connect(
            lambda v: self.changed.emit("sync_desktop_docs", 1 if v else 0)
        )
        form.addWidget(self.sync_docs_check)

        self.sync_folders_check = QCheckBox("自动实时同步桌面文件夹到「文件夹」层", inner)
        self.sync_folders_check.setChecked(db.get_bool("sync_desktop_folders", True))
        self.sync_folders_check.toggled.connect(
            lambda v: self.changed.emit("sync_desktop_folders", 1 if v else 0)
        )
        form.addWidget(self.sync_folders_check)

        desk_row = QHBoxLayout()
        self.btn_toggle_desktop = QPushButton("", inner)
        self.btn_toggle_desktop.clicked.connect(self._on_toggle_desktop)
        desk_row.addWidget(self.btn_toggle_desktop)
        desk_row.addStretch(1)
        form.addLayout(desk_row)
        self._refresh_desktop_toggle_label()
        form.addWidget(
            hint(
                "无损切换 Windows 原生桌面图标显示：文件保留在原路径不移动、不删除，"
                "桌面上新建的文件仍会实时同步到三层抽屉里，随时可一键恢复显示。",
                inner,
            )
        )

        form.addSpacing(6)
        form.addWidget(section_title("快捷键", inner))
        hrow = QHBoxLayout()
        hrow.addWidget(QLabel("显示/隐藏快捷键", inner))
        self.hotkey = HotkeyEdit(db.get("hotkey", "Ctrl+Space"), inner)
        self.hotkey.captured.connect(lambda v: self.changed.emit("hotkey", v))
        hrow.addWidget(self.hotkey, 1)
        form.addLayout(hrow)
        form.addWidget(hint("点输入框后直接按组合键，例如 Ctrl+Space、Alt+Space、Ctrl+Alt+A", inner))

        # ---- 系统
        form.addSpacing(6)
        form.addWidget(section_title("系统", inner))
        self.startup_check = QCheckBox("开机自动启动（登录后自动运行）", inner)
        self.startup_check.setChecked(db.get_bool("startup", False))
        self.startup_check.toggled.connect(
            lambda v: self.changed.emit("startup", 1 if v else 0)
        )
        form.addWidget(self.startup_check)

        self.admin_check = QCheckBox(
            "收录 Windows 管理工具（事件查看器、磁盘管理、任务计划等）", inner
        )
        self.admin_check.setChecked(db.get_bool("include_admin_tools", False))
        self.admin_check.toggled.connect(
            lambda v: self.changed.emit("include_admin_tools", 1 if v else 0)
        )
        form.addWidget(self.admin_check)
        form.addWidget(
            hint("默认不收这些控制台插件，它们平时用不到，只会让抽屉变乱。", inner)
        )

        # ---- 维护
        form.addSpacing(6)
        form.addWidget(section_title("维护", inner))
        brow = QHBoxLayout()
        b1 = QPushButton("重新扫描软件", inner)
        b1.clicked.connect(self.rescanRequested.emit)
        b2 = QPushButton("清空图标缓存", inner)
        b2.clicked.connect(self.clearIconsRequested.emit)
        brow.addWidget(b1)
        brow.addWidget(b2)
        brow.addStretch(1)
        form.addLayout(brow)

        brow2 = QHBoxLayout()
        b3 = QPushButton("窗口回到默认位置", inner)
        b3.clicked.connect(self.resetWindowRequested.emit)
        b4 = QPushButton("解除全部手动分类", inner)
        b4.clicked.connect(self.resetLayoutRequested.emit)
        brow2.addWidget(b3)
        brow2.addWidget(b4)
        brow2.addStretch(1)
        form.addLayout(brow2)

        form.addSpacing(6)
        form.addWidget(section_title("关于", inner))
        form.addWidget(
            hint(
                f"软件抽屉 v{APP_VERSION}\n"
                f"数据目录：{data_dir()}\n"
                "只管理软件入口，不修改、不卸载、不删除你电脑上的任何软件与文件。",
                inner,
            )
        )
        form.addStretch(1)

        self.body().addWidget(make_scroll(inner, self), 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        close_btn = QPushButton("完成", self)
        close_btn.setObjectName("primary")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        self.body().addLayout(footer)

    @staticmethod
    def _select_data(box: QComboBox, value: str) -> None:
        idx = box.findData(value)
        if idx >= 0:
            box.setCurrentIndex(idx)

    def _on_opacity(self, value: int) -> None:
        self.opacity_label.setText(f"{value}%")
        self.changed.emit("panel_alpha", value)

    def _on_tab_width(self, value: int) -> None:
        self.tab_width_label.setText(f"{value} px")
        self.changed.emit("edge_dock_width", value)

    def _on_drawer_toggled(self, checked: bool) -> None:
        self._sync_drawer_options()
        self.changed.emit("edge_dock_enabled", 1 if checked else 0)

    def _sync_drawer_options(self) -> None:
        on = self.edge_check.isChecked()
        for widget in getattr(self, "_drawer_option_widgets", ()):
            widget.setVisible(on)

    def _on_radius(self, value: int) -> None:
        self.radius_label.setText(f"{value} px")
        self.changed.emit("corner_radius", value)

    def _on_toggle_desktop(self) -> None:
        self.toggleDesktopIconsRequested.emit()
        self._refresh_desktop_toggle_label()

    def _refresh_desktop_toggle_label(self) -> None:
        vis = get_desktop_icons_visible()
        if vis is False:
            self.btn_toggle_desktop.setText("恢复显示 Windows 桌面图标")
        else:
            self.btn_toggle_desktop.setText("隐藏 Windows 桌面图标（让桌面清爽）")

    def set_startup_state(self, enabled: bool) -> None:
        self.startup_check.blockSignals(True)
        self.startup_check.setChecked(enabled)
        self.startup_check.blockSignals(False)


# --------------------------------------------------------------- 一键整理
class OrganizeDialog(GlassDialog):
    """把整理建议摆出来让用户逐项确认，绝不偷偷改动。"""

    def __init__(self, plan: OrganizePlan, theme: Theme,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__("一键整理", theme, parent, 600, 620)
        self.plan = plan

        self.body().addWidget(
            hint(
                f"共分析出 {plan.count} 条调整建议。你手动放过的 {plan.untouched} 个软件"
                "不会被自动移动。勾选你认可的条目后点「应用整理」。",
                self,
            )
        )

        self.tree = QTreeWidget(self)
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["软件 / 目标分类", "原分类", "判定依据"])
        self.tree.setAlternatingRowColors(False)
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tree.itemChanged.connect(self._on_item_changed)

        self._groups: dict[str, QTreeWidgetItem] = {}
        for p in plan.proposals:
            group = self._groups.get(p.to_category)
            if group is None:
                group = QTreeWidgetItem(self.tree, [p.to_category, "", ""])
                group.setFlags(
                    group.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsAutoTristate
                )
                group.setCheckState(0, Qt.Checked)
                f = QFont(group.font(0))
                f.setWeight(QFont.DemiBold)
                group.setFont(0, f)
                group.setExpanded(True)
                self._groups[p.to_category] = group
            child = QTreeWidgetItem(group, [p.name, p.from_category, p.reason or "—"])
            child.setFlags(child.flags() | Qt.ItemIsUserCheckable)
            child.setCheckState(0, Qt.Checked)
            child.setData(0, Qt.UserRole, p.app_id)
        self.tree.expandAll()
        self.body().addWidget(self.tree, 1)

        footer = QHBoxLayout()
        b_all = QPushButton("全部接受", self)
        b_all.clicked.connect(lambda: self._set_all(Qt.Checked))
        b_none = QPushButton("全部取消", self)
        b_none.clicked.connect(lambda: self._set_all(Qt.Unchecked))
        footer.addWidget(b_all)
        footer.addWidget(b_none)
        footer.addStretch(1)
        b_cancel = QPushButton("取消", self)
        b_cancel.clicked.connect(self.reject)
        b_apply = QPushButton("应用整理", self)
        b_apply.setObjectName("primary")
        b_apply.clicked.connect(self.accept)
        footer.addWidget(b_cancel)
        footer.addWidget(b_apply)
        self.body().addLayout(footer)

    def _set_all(self, state) -> None:
        self.tree.blockSignals(True)
        for i in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(i)
            for j in range(group.childCount()):
                group.child(j).setCheckState(0, state)
            group.setCheckState(0, state)
        self.tree.blockSignals(False)

    def _on_item_changed(self, _item, _col) -> None:
        pass

    def selected(self) -> list[MoveProposal]:
        chosen: set[int] = set()
        for i in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(i)
            for j in range(group.childCount()):
                child = group.child(j)
                if child.checkState(0) == Qt.Checked:
                    chosen.add(int(child.data(0, Qt.UserRole)))
        return [p for p in self.plan.proposals if p.app_id in chosen]


# --------------------------------------------------------------- 软件管理
class ManageDialog(GlassDialog):
    appsChanged = Signal()

    def __init__(self, db: Database, library, theme: Theme,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__("管理软件", theme, parent, 760, 620)
        self.db = db
        self.library = library
        self._loading = False

        top = QHBoxLayout()
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("按名称过滤…")
        self.search.textChanged.connect(self._reload)
        top.addWidget(self.search, 1)
        b_add = QPushButton("添加软件…", self)
        b_add.clicked.connect(self._add_apps)
        top.addWidget(b_add)
        self.body().addLayout(top)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["名称", "分类", "常用", "位置"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.setSectionResizeMode(2, QHeaderView.Fixed)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setColumnWidth(1, 156)
        self.table.setColumnWidth(2, 58)
        self.body().addWidget(self.table, 1)

        row = QHBoxLayout()
        b_loc = QPushButton("打开所在位置", self)
        b_loc.clicked.connect(self._open_location)
        b_ren = QPushButton("重命名", self)
        b_ren.clicked.connect(self._rename)
        b_fav = QPushButton("切换常用", self)
        b_fav.clicked.connect(self._toggle_favorite)
        b_rm = QPushButton("从抽屉移除", self)
        b_rm.setObjectName("danger")
        b_rm.clicked.connect(self._remove)
        for b in (b_loc, b_ren, b_fav, b_rm):
            row.addWidget(b)
        row.addStretch(1)
        self.body().addLayout(row)

        cats = QHBoxLayout()
        cats.addWidget(section_title("分类", self))
        b_new = QPushButton("新建", self)
        b_new.clicked.connect(self._new_category)
        b_rc = QPushButton("重命名选中分类", self)
        b_rc.clicked.connect(self._rename_category)
        b_dc = QPushButton("删除选中分类", self)
        b_dc.clicked.connect(self._delete_category)
        self.cat_box = QComboBox(self)
        cats.addWidget(b_new)
        cats.addWidget(b_rc)
        cats.addWidget(self.cat_box, 1)
        cats.addWidget(b_dc)
        self.body().addLayout(cats)

        removed = QHBoxLayout()
        self.b_removed = QPushButton("已移除的软件…", self)
        self.b_removed.clicked.connect(self._open_removed)
        removed.addWidget(self.b_removed)
        removed.addStretch(1)
        self.body().addLayout(removed)

        footer = QHBoxLayout()
        footer.addStretch(1)
        b_close = QPushButton("完成", self)
        b_close.setObjectName("primary")
        b_close.clicked.connect(self.accept)
        footer.addWidget(b_close)
        self.body().addLayout(footer)

        self._reload()
        self._reload_categories()
        self._refresh_removed_button()

    # -------------------------------------------------------------- 数据装载
    def _reload_categories(self) -> None:
        self.cat_box.clear()
        for c in self.db.categories():
            self.cat_box.addItem(c.name, c.id)

    def _reload(self) -> None:
        if self._loading:
            return
        self._loading = True
        keyword = self.search.text().strip().lower()
        apps = [a for a in self.db.all_apps() if not keyword or keyword in a.name.lower()]
        apps.sort(key=lambda a: a.name.lower())
        cats = self.db.categories()

        self.table.setRowCount(0)
        for row, app in enumerate(apps):
            self.table.insertRow(row)

            name_item = QTableWidgetItem(app.name)
            name_item.setData(Qt.UserRole, app.id)
            if app.missing:
                name_item.setForeground(self._theme.color('danger'))
                name_item.setToolTip("目标文件已失效")
            if app.user_modified:
                name_item.setToolTip("已手动分类，不参与自动整理")
            self.table.setItem(row, 0, name_item)

            combo = QComboBox()
            combo.setStyleSheet("")
            for c in cats:
                combo.addItem(c.name, c.id)
            idx = combo.findData(app.category_id)
            combo.setCurrentIndex(idx if idx >= 0 else len(cats) - 1)
            combo.currentIndexChanged.connect(
                lambda _i, aid=app.id, box=combo: self._category_changed(aid, box.currentData())
            )
            self.table.setCellWidget(row, 1, combo)

            fav = QCheckBox()
            fav.setChecked(bool(app.favorite))
            fav.toggled.connect(lambda v, aid=app.id: self._favorite_changed(aid, v))
            holder = QWidget()
            hl = QHBoxLayout(holder)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setAlignment(Qt.AlignCenter)
            hl.addWidget(fav)
            self.table.setCellWidget(row, 2, holder)

            loc = QTableWidgetItem(app.path or app.lnk_path)
            loc.setToolTip(app.lnk_path or app.path)
            self.table.setItem(row, 3, loc)
        self._loading = False

    def _current_app_id(self) -> Optional[int]:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return int(item.data(Qt.UserRole)) if item else None

    # ------------------------------------------------------------------ 操作
    def _category_changed(self, app_id: int, category_id: str) -> None:
        if self._loading:
            return
        self.library.move_to_category(app_id, category_id)
        self.appsChanged.emit()

    def _favorite_changed(self, app_id: int, value: bool) -> None:
        if self._loading:
            return
        self.db.update_fields(app_id, favorite=1 if value else 0)
        self.appsChanged.emit()

    def _open_location(self) -> None:
        aid = self._current_app_id()
        if aid is None:
            QMessageBox.information(self, "提示", "请先选中一个软件。")
            return
        app = self.db.app_by_id(aid)
        if app:
            self.library.open_location(app)

    def _rename(self) -> None:
        aid = self._current_app_id()
        if aid is None:
            QMessageBox.information(self, "提示", "请先选中一个软件。")
            return
        app = self.db.app_by_id(aid)
        if not app:
            return
        dlg = TextInputDialog("重命名", "给这个软件起个新名字", app.name, self._theme, self)
        if dlg.exec() == QDialog.Accepted and dlg.value():
            self.library.rename(aid, dlg.value())
            self._reload()
            self.appsChanged.emit()

    def _toggle_favorite(self) -> None:
        aid = self._current_app_id()
        if aid is None:
            return
        self.library.toggle_favorite(aid)
        self._reload()
        self.appsChanged.emit()

    def _remove(self) -> None:
        aid = self._current_app_id()
        if aid is None:
            QMessageBox.information(self, "提示", "请先选中一个软件。")
            return
        app = self.db.app_by_id(aid)
        if not app:
            return
        box = QMessageBox(self)
        box.setWindowTitle("从抽屉移除")
        box.setText(f"把「{app.name}」从这个抽屉里移除？")
        box.setInformativeText(
            "只会删掉这条记录，电脑上的软件本身不会被卸载，文件也不会被删除。\n"
            "移除后它不会再被自动扫描加回来；想找回来可以用下面的「已移除的软件」。"
        )
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        box.setStyleSheet(message_box_qss(self._theme))
        if box.exec() == QMessageBox.Yes:
            self.library.remove(aid)
            self._reload()
            self._refresh_removed_button()
            self.appsChanged.emit()

    def _refresh_removed_button(self) -> None:
        n = self.db.count_ignored()
        self.b_removed.setText(
            f"已移除的项目（{n}）…" if n else "已移除的项目…"
        )

    def _open_removed(self) -> None:
        dlg = RemovedDialog(self.db, self.library, self._theme, self)
        dlg.restored.connect(self._on_restored)
        dlg.exec()
        self._refresh_removed_button()

    def _on_restored(self) -> None:
        """有人被放回来了：重新同步一次，让它真的回到抽屉里。"""
        try:
            self.library.sync_from_system()
            self.library.sync_desktop_layers()
        except Exception:
            pass
        self._reload()
        self._refresh_removed_button()
        self.appsChanged.emit()

    def _add_apps(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择要添加的软件",
            "",
            "软件与快捷方式 (*.lnk *.exe *.bat *.cmd);;所有文件 (*.*)",
        )
        if not files:
            return
        added, skipped = self.library.add_paths(files)
        QMessageBox.information(
            self, "添加完成",
            f"新增 {added} 个，跳过 {skipped} 个（已存在或不是可启动的软件）。",
        )
        self._reload()
        self.appsChanged.emit()

    def _new_category(self) -> None:
        dlg = TextInputDialog("新建分类", "分类名称", "", self._theme, self)
        if dlg.exec() == QDialog.Accepted and dlg.value():
            self.db.add_category(dlg.value())
            self._reload_categories()
            self._reload()
            self.appsChanged.emit()

    def _selected_category(self) -> Optional[str]:
        data = self.cat_box.currentData()
        return str(data) if data else None

    def _rename_category(self) -> None:
        cid = self._selected_category()
        if not cid:
            return
        dlg = TextInputDialog(
            "重命名分类", "分类名称", self.db.category_name(cid), self._theme, self
        )
        if dlg.exec() == QDialog.Accepted and dlg.value():
            self.db.rename_category(cid, dlg.value())
            self._reload_categories()
            self._reload()
            self.appsChanged.emit()

    def _delete_category(self) -> None:
        cid = self._selected_category()
        if not cid:
            return
        name = self.db.category_name(cid)
        box = QMessageBox(self)
        box.setWindowTitle("删除分类")
        box.setText(f"删除分类「{name}」？")
        box.setInformativeText("该分类里的软件会被移到「其他」，不会被删除。")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        box.setStyleSheet(message_box_qss(self._theme))
        if box.exec() == QMessageBox.Yes:
            self.db.delete_category(cid)
            self._reload_categories()
            self._reload()
            self.appsChanged.emit()


class RemovedDialog(GlassDialog):
    """「已从抽屉移除」的软件清单，可以单独或一次性放回来。"""

    restored = Signal()

    def __init__(self, db: Database, library, theme: Theme,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__("已移除的软件", theme, parent, 640, 520)
        self.db = db
        self.library = library

        self.body().addWidget(
            hint(
                "这些是你从抽屉里移除过的软件。移除之后，它们不会再被自动扫描加回来。"
                "软件本身一直都在，既没有被卸载，也没有删掉任何文件 —— "
                "想放回来，选中后点「放回选中」就行。",
                self,
            )
        )

        self.count_label = QLabel("", self)
        self.count_label.setObjectName("hint")
        self.body().addWidget(self.count_label)

        self.list = QListWidget(self)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setAlternatingRowColors(False)
        self.body().addWidget(self.list, 1)

        self.empty = QLabel("还没有移除过任何软件。", self)
        self.empty.setObjectName("hint")
        self.body().addWidget(self.empty)

        row = QHBoxLayout()
        b_restore = QPushButton("放回选中", self)
        b_restore.setObjectName("primary")
        b_restore.clicked.connect(self._restore_selected)
        b_all = QPushButton("全部放回", self)
        b_all.clicked.connect(self._restore_all)
        b_close = QPushButton("关闭", self)
        b_close.clicked.connect(self.accept)
        row.addWidget(b_restore)
        row.addWidget(b_all)
        row.addStretch(1)
        row.addWidget(b_close)
        self.body().addLayout(row)

        self._reload()

    def _reload(self) -> None:
        self.list.clear()
        entries = self.db.list_ignored()
        for entry in entries:
            where = entry.path or entry.lnk_path
            base = entry.name or os.path.basename(where) or entry.key
            tag = LAYER_LABELS.get(entry.layer, "软件")
            label = f"[{tag}] {base}" if entry.layer != "apps" else base
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, entry.key)
            if where:
                item.setToolTip(where)
            self.list.addItem(item)
        count = len(entries)
        self.list.setVisible(count > 0)
        self.empty.setVisible(count == 0)
        self.count_label.setText(f"共 {count} 个" if count else "")

    def _restore_selected(self) -> None:
        keys = [it.data(Qt.UserRole) for it in self.list.selectedItems()]
        if not keys:
            self.count_label.setText("请先在上面选中要放回的软件")
            return
        self._finish(self.library.restore_ignored(keys))

    def _restore_all(self) -> None:
        if not self.db.count_ignored():
            return
        self._finish(self.library.restore_ignored(None))

    def _finish(self, done: int) -> None:
        self._reload()
        if done:
            self.count_label.setText(f"已放回 {done} 个")
            self.restored.emit()


# --------------------------------------------------------------- 文本输入
class TextInputDialog(GlassDialog):
    def __init__(self, title: str, label: str, value: str, theme: Theme,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(title, theme, parent, 420, 200)
        self.body().addWidget(QLabel(label, self))
        self.edit = QLineEdit(value, self)
        self.edit.selectAll()
        self.edit.returnPressed.connect(self.accept)
        self.body().addWidget(self.edit)
        self.body().addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("取消", self)
        cancel.clicked.connect(self.reject)
        ok = QPushButton("确定", self)
        ok.setObjectName("primary")
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        self.body().addLayout(row)
        self.edit.setFocus()

    def value(self) -> str:
        return self.edit.text().strip()


# --------------------------------------------------------------- 桌面盘点
class DesktopReportDialog(GlassDialog):
    """只读盘点。第一版不做任何清理动作，这里连按钮都不给。"""

    def __init__(self, report, theme: Theme,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__("桌面盘点（只读）", theme, parent, 520, 560)

        grid = QGridLayout()
        for i, (label, value) in enumerate(
            [
                ("软件快捷方式", report.shortcut_count),
                ("普通文件", report.file_count),
                ("文件夹", report.folder_count),
            ]
        ):
            card = QWidget(self)
            card.setStyleSheet(
                "background: rgba(140,140,150,0.14); border-radius: 10px;"
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 10, 12, 10)
            lab = QLabel(label, card)
            lab.setObjectName("hint")
            num = QLabel(str(value), card)
            num.setObjectName("metric")
            cl.addWidget(lab)
            cl.addWidget(num)
            grid.addWidget(card, 0, i)
        self.body().addLayout(grid)

        self.body().addWidget(
            hint(
                "这一版只做统计，不动你桌面上的任何东西。整理桌面属于后续版本，"
                "并且一定会先让你确认。",
                self,
            )
        )

        listing = QTreeWidget(self)
        listing.setColumnCount(1)
        listing.setHeaderLabels(["桌面内容"])
        root_s = QTreeWidgetItem(listing, [f"软件快捷方式（{report.shortcut_count}）"])
        for name in sorted(report.shortcuts):
            QTreeWidgetItem(root_s, [name])
        root_f = QTreeWidgetItem(listing, [f"文件（{report.file_count}）"])
        for name in sorted(report.files):
            QTreeWidgetItem(root_f, [name])
        root_d = QTreeWidgetItem(listing, [f"文件夹（{report.folder_count}）"])
        for name in sorted(report.folders):
            QTreeWidgetItem(root_d, [name])
        listing.expandItem(root_s)
        self.body().addWidget(listing, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton("知道了", self)
        close.setObjectName("primary")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        self.body().addLayout(row)
