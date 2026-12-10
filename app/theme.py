"""主题：深色 / 浅色 / 跟随 Windows。

颜色一律存成 (r, g, b, a) 四元组。原因：
QColor 不认 CSS 的 "rgba(...)" 字符串（会得到一个无效颜色），
所以绘制走 color() / QColor(*tuple)，样式表走 css()，两条路都不出错。
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor

from .winapi import system_uses_light_theme

THEME_DARK = "dark"
THEME_LIGHT = "light"
THEME_SYSTEM = "system"

RGBA = tuple[int, int, int, int]


@dataclass(frozen=True)
class Theme:
    key: str
    is_dark: bool

    # 面板
    panel_rgb: tuple[int, int, int]
    border_rgba: RGBA

    # 文字
    text_primary: RGBA
    text_secondary: RGBA
    text_muted: RGBA

    # 磁贴 / 按钮
    tile_hover_rgba: RGBA
    tile_pressed_rgba: RGBA
    input_bg_rgba: RGBA
    input_border_rgba: RGBA
    separator_rgba: RGBA
    scroll_handle_rgba: RGBA

    # 分类胶囊
    chip_bg_rgba: RGBA
    chip_active_rgba: RGBA
    chip_text: RGBA
    chip_active_text: RGBA

    # 强调 / 语义色
    accent: RGBA
    danger: RGBA
    star: RGBA
    success: RGBA

    # 页码点
    indicator_on: RGBA
    indicator_off: RGBA

    # 菜单 / 对话框
    menu_bg: RGBA
    menu_text: RGBA
    menu_hover_bg: RGBA
    menu_disabled: RGBA
    dialog_bg: RGBA
    dialog_text: RGBA
    dialog_sub: RGBA

    # ------------------------------------------------------------- 取色接口
    def color(self, name: str) -> QColor:
        """给 QPainter 用。"""
        value = getattr(self, name)
        if isinstance(value, tuple):
            return QColor(*value) if len(value) == 4 else QColor(*value, 255)
        return QColor(value)

    def css(self, name: str, alpha: int | None = None) -> str:
        """给 Qt 样式表用。"""
        value = getattr(self, name)
        if isinstance(value, tuple):
            r, g, b = value[0], value[1], value[2]
            a = value[3] if len(value) == 4 else 255
        else:
            c = QColor(value)
            r, g, b, a = c.red(), c.green(), c.blue(), c.alpha()
        if alpha is not None:
            a = alpha
        return f"rgba({r},{g},{b},{a})"

    def css_rgb(self, name: str) -> str:
        return self.css(name, alpha=255)

    def hex(self, name: str) -> str:
        return self.color(name).name()


DARK = Theme(
    key=THEME_DARK,
    is_dark=True,
    panel_rgb=(21, 21, 26),
    border_rgba=(255, 255, 255, 30),
    text_primary=(244, 244, 246, 255),
    text_secondary=(244, 244, 246, 178),
    text_muted=(244, 244, 246, 112),
    tile_hover_rgba=(255, 255, 255, 28),
    tile_pressed_rgba=(255, 255, 255, 48),
    input_bg_rgba=(255, 255, 255, 24),
    input_border_rgba=(255, 255, 255, 34),
    separator_rgba=(255, 255, 255, 28),
    scroll_handle_rgba=(255, 255, 255, 60),
    chip_bg_rgba=(255, 255, 255, 24),
    chip_active_rgba=(255, 255, 255, 64),
    chip_text=(244, 244, 246, 182),
    chip_active_text=(255, 255, 255, 255),
    accent=(143, 166, 255, 255),
    danger=(255, 123, 114, 255),
    star=(255, 197, 92, 255),
    success=(122, 209, 148, 255),
    indicator_on=(255, 255, 255, 255),
    indicator_off=(255, 255, 255, 74),
    menu_bg=(38, 38, 44, 252),
    menu_text=(236, 236, 239, 255),
    menu_hover_bg=(58, 58, 68, 255),
    menu_disabled=(113, 113, 122, 255),
    dialog_bg=(30, 30, 35, 236),
    dialog_text=(240, 240, 243, 255),
    dialog_sub=(240, 240, 243, 160),
)

LIGHT = Theme(
    key=THEME_LIGHT,
    is_dark=False,
    panel_rgb=(250, 250, 252),
    border_rgba=(0, 0, 0, 28),
    text_primary=(28, 28, 31, 255),
    text_secondary=(28, 28, 31, 180),
    text_muted=(28, 28, 31, 116),
    tile_hover_rgba=(0, 0, 0, 20),
    tile_pressed_rgba=(0, 0, 0, 38),
    input_bg_rgba=(255, 255, 255, 168),
    input_border_rgba=(0, 0, 0, 34),
    separator_rgba=(0, 0, 0, 26),
    scroll_handle_rgba=(0, 0, 0, 56),
    chip_bg_rgba=(0, 0, 0, 16),
    chip_active_rgba=(0, 0, 0, 56),
    chip_text=(28, 28, 31, 184),
    chip_active_text=(28, 28, 31, 255),
    accent=(59, 91, 219, 255),
    danger=(203, 44, 34, 255),
    star=(214, 148, 12, 255),
    success=(38, 140, 84, 255),
    indicator_on=(28, 28, 31, 255),
    indicator_off=(28, 28, 31, 70),
    menu_bg=(255, 255, 255, 253),
    menu_text=(28, 28, 31, 255),
    menu_hover_bg=(235, 235, 241, 255),
    menu_disabled=(154, 154, 162, 255),
    dialog_bg=(255, 255, 255, 240),
    dialog_text=(28, 28, 31, 255),
    dialog_sub=(28, 28, 31, 158),
)


def resolve(theme_key: str) -> Theme:
    if theme_key == THEME_SYSTEM:
        return LIGHT if system_uses_light_theme() else DARK
    if theme_key == THEME_LIGHT:
        return LIGHT
    return DARK


def all_choices() -> list[tuple[str, str, str]]:
    return [
        (THEME_DARK, "深色", "透明黑/灰背景"),
        (THEME_LIGHT, "浅色", "透明白色背景"),
        (THEME_SYSTEM, "跟随 Windows", "自动读取系统主题"),
    ]
