"""对话框与弹出菜单的样式表。

悬浮主窗口是自绘的，但设置/管理这类对话框里有输入框、下拉框、滑块、表格，
用 QSS 统一成同一套视觉，避免出现"系统默认白底"的割裂感。
"""
from __future__ import annotations

import os

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap

from ..paths import data_dir
from ..theme import Theme


def _tick_asset(color: str, name: str) -> str:
    """生成一个勾选图标 PNG（QSS 里只能用图片，没法直接画）。"""
    path = str(data_dir() / f"ui_{name}.png")
    if os.path.isfile(path):
        return path.replace("\\", "/")
    pm = QPixmap(16, 16)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    pen = p.pen()
    pen.setColor(QColor(color))
    pen.setWidthF(2.2)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.drawPolyline(
        [
            QRectF(3.6, 8.4, 0, 0).topLeft(),
            QRectF(6.8, 11.6, 0, 0).topLeft(),
            QRectF(12.6, 4.8, 0, 0).topLeft(),
        ]
    )
    p.end()
    try:
        pm.save(path, "PNG")
    except Exception:
        return ""
    return path.replace("\\", "/")


def _dash_asset(color: str, name: str) -> str:
    path = str(data_dir() / f"ui_{name}.png")
    if os.path.isfile(path):
        return path.replace("\\", "/")
    pm = QPixmap(16, 16)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    pen = p.pen()
    pen.setColor(QColor(color))
    pen.setWidthF(2.2)
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    p.drawLine(4, 8, 12, 8)
    p.end()
    try:
        pm.save(path, "PNG")
    except Exception:
        return ""
    return path.replace("\\", "/")


def _arrow_asset(color: str, name: str) -> str:
    """下拉框的小箭头。QSS 只能用图片，所以现场画一个。"""
    path = str(data_dir() / f"ui_{name}.png")
    if os.path.isfile(path):
        return path.replace("\\", "/")
    pm = QPixmap(12, 12)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    pen = p.pen()
    pen.setColor(QColor(color))
    pen.setWidthF(1.7)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.drawPolyline(
        [
            QRectF(2.8, 4.4, 0, 0).topLeft(),
            QRectF(6.0, 7.8, 0, 0).topLeft(),
            QRectF(9.2, 4.4, 0, 0).topLeft(),
        ]
    )
    p.end()
    try:
        pm.save(path, "PNG")
    except Exception:
        return ""
    return path.replace("\\", "/")


def message_box_qss(theme: Theme) -> str:
    """确认框专用：不能用 dialog 的透明背景，否则按钮区会花掉。"""
    t = theme
    panel = QColor(*t.panel_rgb).name()
    input_border = "rgba(255,255,255,0.16)" if t.is_dark else "rgba(0,0,0,0.14)"
    hover = "rgba(255,255,255,0.10)" if t.is_dark else "rgba(0,0,0,0.06)"
    return f"""
QMessageBox {{ background: {panel}; }}
QMessageBox QLabel {{ color: {t.css('dialog_text')}; font-size: 13px; }}
QPushButton {{
    background: {"rgba(255,255,255,0.07)" if t.is_dark else "rgba(0,0,0,0.05)"};
    border: 1px solid {input_border};
    border-radius: 8px;
    padding: 6px 18px;
    color: {t.css('dialog_text')};
    font-size: 13px;
    min-width: 62px;
}}
QPushButton:hover {{ background: {hover}; }}
QPushButton:default {{
    background: {t.css('accent')};
    border: 1px solid {t.css('accent')};
    color: #FFFFFF;
}}
"""


def build_qss(theme: Theme) -> str:
    t = theme
    check = _tick_asset(t.hex('chip_active_text') if t.is_dark else "#FFFFFF", f"check_{t.key}")
    dash = _dash_asset(t.hex('chip_active_text') if t.is_dark else "#FFFFFF", f"dash_{t.key}")
    arrow = _arrow_asset(t.hex('dialog_text'), f"arrow_{t.key}")
    panel = QColor(*t.panel_rgb)
    panel_hex = panel.name()
    input_bg = "rgba(255,255,255,0.07)" if t.is_dark else "rgba(0,0,0,0.05)"
    input_border = "rgba(255,255,255,0.16)" if t.is_dark else "rgba(0,0,0,0.14)"
    hover = "rgba(255,255,255,0.10)" if t.is_dark else "rgba(0,0,0,0.06)"
    row_alt = "rgba(255,255,255,0.03)" if t.is_dark else "rgba(0,0,0,0.02)"
    check_bg = t.css('accent')
    return f"""
QDialog {{ background: transparent; }}
QWidget#glassRoot {{ background: transparent; }}
QLabel {{ color: {t.css('dialog_text')}; background: transparent; font-size: 13px; }}
QLabel#hint {{ color: {t.css('dialog_sub')}; font-size: 12px; }}
QLabel#sectionTitle {{ color: {t.css('dialog_text')}; font-size: 13px; }}
QLabel#bigTitle {{ color: {t.css('dialog_text')}; font-size: 15px; }}
QLabel#metric {{ color: {t.css('dialog_text')}; font-size: 20px; }}

QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {{
    background: {input_bg};
    border: 1px solid {input_border};
    border-radius: 8px;
    padding: 6px 10px;
    color: {t.css('dialog_text')};
    selection-background-color: {t.css('accent')};
    min-height: 20px;
    font-size: 13px;
}}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{
    border: 1px solid {t.css('accent')};
}}
QLineEdit:disabled, QComboBox:disabled {{ color: {t.css('menu_disabled')}; }}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 20px;
    border: none;
    background: transparent;
}}
QComboBox::down-arrow {{
    image: url("{arrow}");
    width: 11px;
    height: 11px;
}}
QComboBox QAbstractItemView {{
    background: {t.css('menu_bg')};
    color: {t.css('menu_text')};
    border: 1px solid {input_border};
    border-radius: 8px;
    padding: 4px;
    outline: none;
    selection-background-color: {t.css('menu_hover_bg')};
}}

QPushButton {{
    background: {input_bg};
    border: 1px solid {input_border};
    border-radius: 8px;
    padding: 6px 14px;
    color: {t.css('dialog_text')};
    font-size: 13px;
    min-height: 20px;
}}
QPushButton:hover {{ background: {hover}; }}
QPushButton:pressed {{ background: {input_border}; }}
QPushButton:disabled {{ color: {t.css('menu_disabled')}; }}
QPushButton#primary {{
    background: {t.css('accent')};
    border: 1px solid {t.css('accent')};
    color: {"#FFFFFF" if t.is_dark else "#FFFFFF"};
    font-size: 13px;
}}
QPushButton#primary:hover {{ background: {t.color('accent').lighter(112).name()}; }}
QPushButton#danger {{ color: {t.css('danger')}; border-color: {t.css('danger')}; }}

QCheckBox, QRadioButton {{ color: {t.css('dialog_text')}; font-size: 13px; spacing: 8px; background: transparent; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 16px; height: 16px;
    border: 1.5px solid {input_border};
    border-radius: 5px;
    background: {input_bg};
}}
QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator:checked {{
    background: {check_bg};
    border: 1px solid {check_bg};
    image: url("{check}");
}}
QCheckBox::indicator:indeterminate {{
    background: {check_bg};
    border: 1px solid {check_bg};
    image: url("{dash}");
}}
QRadioButton::indicator:checked {{
    background: {check_bg};
    border: 3px solid {input_bg};
}}

QSlider::groove:horizontal {{
    height: 4px; border-radius: 2px;
    background: {input_border};
}}
QSlider::sub-page:horizontal {{ background: {t.css('accent')}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    width: 14px; height: 14px; margin: -6px 0;
    border-radius: 7px; background: {t.css('accent')};
}}

QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

QTableWidget, QListWidget {{
    background: {"rgba(255,255,255,0.03)" if t.is_dark else "rgba(255,255,255,0.65)"};
    alternate-background-color: {row_alt};
    border: 1px solid {input_border};
    border-radius: 10px;
    color: {t.css('dialog_text')};
    font-size: 13px;
    outline: none;
    gridline-color: transparent;
}}
QTableWidget::item, QListWidget::item {{ padding: 4px 6px; border: none; }}
QTableWidget::item:selected, QListWidget::item:selected {{
    background: {t.css('menu_hover_bg')}; color: {t.css('dialog_text')};
}}
QHeaderView::section {{
    background: transparent; color: {t.css('dialog_sub')};
    border: none; border-bottom: 1px solid {input_border};
    padding: 6px 8px; font-size: 12px;
}}
QTableCornerButton::section {{ background: transparent; border: none; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{
    background: rgba({"255,255,255" if t.is_dark else "0,0,0"},0.22);
    border-radius: 4px; min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{ background: rgba({"255,255,255" if t.is_dark else "0,0,0"},0.36); }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{
    background: rgba({"255,255,255" if t.is_dark else "0,0,0"},0.22);
    border-radius: 4px; min-width: 28px;
}}

QMenu {{
    background: {t.css('menu_bg')};
    color: {t.css('menu_text')};
    border: 1px solid {input_border};
    border-radius: 10px;
    padding: 6px;
    font-size: 13px;
}}
QMenu::item {{ padding: 7px 26px 7px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {t.css('menu_hover_bg')}; }}
QMenu::item:disabled {{ color: {t.css('menu_disabled')}; }}
QMenu::separator {{ height: 1px; background: {input_border}; margin: 5px 8px; }}

QToolTip {{
    background: {t.css('menu_bg')};
    color: {t.css('menu_text')};
    border: 1px solid {input_border};
    border-radius: 6px;
    padding: 5px 8px;
    font-size: 12px;
}}
QProgressBar {{
    background: {input_bg}; border: none; border-radius: 5px;
    height: 6px; text-align: center; color: transparent;
}}
QProgressBar::chunk {{ background: {t.css('accent')}; border-radius: 5px; }}
QSplitter::handle {{ background: transparent; }}
"""
