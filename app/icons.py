"""图标抽取与缓存。

直接从 Windows 软件自身取图标（走系统 image list，能拿到高清大图），
把结果落成 PNG 放在 %APPDATA%\\WinAppDrawer\\icons，之后启动只读缓存，
不再去碰 exe —— 否则软件一多，启动会明显卡顿。
"""
from __future__ import annotations

import hashlib
import os
from typing import Callable, Iterable, Optional

from PySide6.QtCore import QFileInfo, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPixmap

from .paths import icon_cache_dir

_provider = None
_mem_cache: dict[str, QPixmap] = {}
_fallback_cache: dict[str, QPixmap] = {}

MAX_CACHE_SIZE = 256

# 兜底字母块用的一组低饱和配色，保证在深浅两套主题下都看得清
_FALLBACK_COLORS = [
    "#5B7FB4", "#4E8C79", "#A2664F", "#7A6BA8", "#4E7E96",
    "#9A7B4F", "#A85E70", "#5E8A5C", "#6B7C93", "#8C6E4A",
]


def _file_provider():
    global _provider
    if _provider is None:
        from PySide6.QtWidgets import QFileIconProvider

        _provider = QFileIconProvider()
    return _provider


# 这些后缀自身携带独立图标，必须按文件本身缓存，不能按扩展名复用
_PER_FILE_ICON_EXT = frozenset(
    {".exe", ".lnk", ".ico", ".url", ".dll", ".scr", ".cur", ".ani", ".cpl", ".msi"}
)


def _cache_key(source: str) -> str:
    """路径 + 大小 + 修改时间 一起做键，程序升级后图标会自动刷新。

    普通文档（如 .xlsx / .docx / .txt / .pdf）共用系统扩展名关联图标，
    按扩展名共享同一份缓存，避免 50 个 Word 文档重复抽 50 份一模一样的 PNG。
    """
    low = os.path.normcase(source)
    ext = os.path.splitext(low)[1]
    if os.path.isdir(source):
        # 含自定义图标的文件夹（带 desktop.ini）按路径缓存；普通文件夹共享同一份目录图标
        ini = os.path.join(source, "desktop.ini")
        if os.path.isfile(ini):
            try:
                st = os.stat(ini)
                raw = f"dir|{low}|{st.st_size}|{int(st.st_mtime)}"
            except OSError:
                raw = f"dir|{low}"
        else:
            raw = "dir|__default_folder__"
        return hashlib.sha1(raw.encode("utf-8", "ignore")).hexdigest()[:24]

    if ext and ext not in _PER_FILE_ICON_EXT and ext not in _IMAGE_EXT:
        raw = f"ext|{ext}"
        return hashlib.sha1(raw.encode("utf-8", "ignore")).hexdigest()[:24]

    try:
        st = os.stat(source)
        raw = f"{low}|{st.st_size}|{int(st.st_mtime)}"
    except OSError:
        raw = low
    return hashlib.sha1(raw.encode("utf-8", "ignore")).hexdigest()[:24]


def _disk_path(key: str) -> str:
    return str(icon_cache_dir() / f"{key}.png")


# 这些后缀可以直接当图片读进来当图标用
_IMAGE_EXT = (".ico", ".png", ".jpg", ".jpeg", ".bmp", ".webp")


def _load_image_file(source: str) -> QPixmap:
    """把图片文件直接读成 QPixmap。

    .ico 里通常塞了好几个尺寸，而 ``QPixmap`` 只会给你**最小的那一帧**（16x16），
    糊成那样当图标就白做了。所以 ico 单独走 QIcon —— 它能列出所有帧，
    让我们挑最大的那一份。
    """
    if source.lower().endswith(".ico"):
        icon = QIcon(source)
        if not icon.isNull():
            sizes = icon.availableSizes()
            side = MAX_CACHE_SIZE
            if sizes:
                biggest = max(sizes, key=lambda s: s.width() * s.height())
                side = min(max(biggest.width(), biggest.height()), MAX_CACHE_SIZE) or 32
            pm = icon.pixmap(QSize(side, side))
            if not pm.isNull():
                pm.setDevicePixelRatio(1.0)
                return pm
    pm = QPixmap(source)
    if not pm.isNull() and (pm.width() > MAX_CACHE_SIZE or pm.height() > MAX_CACHE_SIZE):
        pm = pm.scaled(
            MAX_CACHE_SIZE, MAX_CACHE_SIZE,
            Qt.KeepAspectRatio, Qt.SmoothTransformation,
        )
    if not pm.isNull():
        pm.setDevicePixelRatio(1.0)
    return pm


def _crop_jumbo_corner(pm: QPixmap) -> QPixmap:
    """修复 Windows SHIL_JUMBO 经典缺陷：老软件小图标缩在 256×256 左上角。

    如果大画布里非透明像素只占左上角很小一块，把有效图标裁出来并居中留少量留白，
    避免缩放到磁贴后只剩左上角一个芝麻点。
    """
    w, h = pm.width(), pm.height()
    if w < 96 or h < 96:
        return pm
    img = pm.toImage()
    if img.isNull():
        return pm
    from PySide6.QtGui import QImage

    img = img.convertToFormat(QImage.Format_ARGB32)
    # 采样步长 2px，256x256 只需扫 128x128，亚毫秒级
    min_x, min_y = w, h
    max_x, max_y = -1, -1
    step = 2
    for y in range(0, h, step):
        for x in range(0, w, step):
            if (img.pixel(x, y) >> 24) & 0xFF > 12:
                if x < min_x:
                    min_x = x
                if y < min_y:
                    min_y = y
                if x > max_x:
                    max_x = x
                if y > max_y:
                    max_y = y
    if max_x < min_x or max_y < min_y:
        return pm
    bw = max_x - min_x + step
    bh = max_y - min_y + step
    # 仅在有效内容明显缩在左上角小块（如 32/48px 挤在 256px 画布里）时才裁剪
    if max_x < w * 0.55 and max_y < h * 0.55 and max(bw, bh) <= int(max(w, h) * 0.45):
        pad = max(2, int(max(bw, bh) * 0.08))
        x0 = max(0, min_x - pad)
        y0 = max(0, min_y - pad)
        x1 = min(w, max_x + step + pad)
        y1 = min(h, max_y + step + pad)
        cropped = img.copy(x0, y0, x1 - x0, y1 - y0)
        side = max(cropped.width(), cropped.height())
        canvas = QPixmap(side, side)
        canvas.fill(Qt.transparent)
        p = QPainter(canvas)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawImage((side - cropped.width()) // 2, (side - cropped.height()) // 2, cropped)
        p.end()
        canvas.setDevicePixelRatio(1.0)
        return canvas
    return pm


def _extract(source: str) -> QPixmap:
    """从 exe / dll / ico / 文档 / 文件夹里取尽可能清晰的高清图标。

    source 本身就是一个图片文件时（自定义图标、工具生成的 .ico），
    直接把它读进来 —— 走 Shell 只会拿到「图片文件的关联图标」，
    也就是某个看图软件的图标，完全不是我们要的。
    """
    pm = QPixmap()
    if not source or not os.path.exists(source):
        return pm
    if not os.path.isdir(source) and source.lower().endswith(_IMAGE_EXT):
        direct = _load_image_file(source)
        if not direct.isNull():
            return direct
    try:
        icon: QIcon = _file_provider().icon(QFileInfo(source))
        if icon.isNull():
            return pm
        sizes = icon.availableSizes()
        if sizes:
            best = max(sizes, key=lambda s: s.width() * s.height())
            w = min(best.width(), MAX_CACHE_SIZE) or 32
            h = min(best.height(), MAX_CACHE_SIZE) or 32
            pm = icon.pixmap(QSize(w, h))
        if pm.isNull():
            pm = icon.pixmap(QSize(64, 64))
        if not pm.isNull():
            pm = _crop_jumbo_corner(pm)
    except Exception:
        return QPixmap()
    return pm


def load_icon(source: str) -> QPixmap:
    """取图标：内存缓存 → 磁盘缓存 → 现场抽取并回写缓存。"""
    if not source:
        return QPixmap()
    key = _cache_key(source)
    hit = _mem_cache.get(key)
    if hit is not None:
        return hit

    disk = _disk_path(key)
    if os.path.isfile(disk):
        pm = QPixmap(disk)
        if not pm.isNull():
            pm.setDevicePixelRatio(1.0)
            _mem_cache[key] = pm
            return pm

    pm = _extract(source)
    if not pm.isNull():
        pm.setDevicePixelRatio(1.0)
        try:
            pm.save(disk, "PNG")
        except Exception:
            pass
    _mem_cache[key] = pm
    return pm


def letter_pixmap(name: str, size: int = 64) -> QPixmap:
    """没有图标的软件，给一个带首字母的圆角色块，绝不留空白格。"""
    key = f"{name}|{size}"
    hit = _fallback_cache.get(key)
    if hit is not None:
        return hit

    idx = int(hashlib.md5(name.encode("utf-8", "ignore")).hexdigest()[:6], 16)
    color = QColor(_FALLBACK_COLORS[idx % len(_FALLBACK_COLORS)])

    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    path = QPainterPath()
    radius = size * 0.24
    path.addRoundedRect(0.0, 0.0, float(size), float(size), radius, radius)
    p.fillPath(path, color)

    text = (name.strip() or "?").lstrip("#")
    glyph = text[0].upper() if text else "?"
    font = QFont()
    font.setPixelSize(max(10, int(size * 0.46)))
    font.setWeight(QFont.DemiBold)
    p.setFont(font)
    p.setPen(QColor(255, 255, 255, 235))
    p.drawText(pm.rect(), Qt.AlignCenter, glyph)
    p.end()

    pm.setDevicePixelRatio(1.0)
    _fallback_cache[key] = pm
    return pm


def pixmap_for(source: str, name: str, size: int = 48) -> QPixmap:
    """给 UI 用的统一入口：有真图标就用真图标，没有就用字母块。"""
    pm = load_icon(source)
    if pm.isNull():
        return letter_pixmap(name, size)
    if pm.width() < size * 0.6:
        # 图标太小，硬放大会糊，干脆用字母块更干净
        return letter_pixmap(name, size)
    return pm


def scaled(pm: QPixmap, size: int) -> QPixmap:
    if pm.isNull():
        return pm
    if pm.width() == size and pm.height() == size:
        return pm
    return pm.scaled(
        size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation
    )


def warmup(
    apps: Iterable,
    progress: Optional[Callable[[int, int, str], None]] = None,
) -> int:
    """批量预热图标缓存。返回本次真正现场抽取的数量。"""
    from PySide6.QtWidgets import QApplication

    items = [
        (getattr(a, "icon_source", "") or getattr(a, "path", ""), getattr(a, "name", ""))
        for a in apps
    ]
    total = len(items)
    made = 0
    for i, (source, _name) in enumerate(items):
        if source:
            key = _cache_key(source)
            if key not in _mem_cache and not os.path.isfile(_disk_path(key)):
                load_icon(source)
                made += 1
        if progress is not None:
            progress(i + 1, total, os.path.basename(source or ""))
        if i % 8 == 0:
            QApplication.processEvents()
    return made


def clear_memory_cache() -> None:
    """只清内存缓存，不动磁盘上的 PNG。退出时调用，避免析构顺序出问题。"""
    _mem_cache.clear()
    _fallback_cache.clear()
    global _provider
    _provider = None


def clear_cache() -> None:
    _mem_cache.clear()
    _fallback_cache.clear()
    d = icon_cache_dir()
    for f in d.glob("*.png"):
        try:
            f.unlink()
        except OSError:
            pass


def cache_stats() -> tuple[int, int]:
    """返回 (缓存文件数, 占用字节数)。"""
    d = icon_cache_dir()
    n = 0
    size = 0
    for f in d.glob("*.png"):
        n += 1
        try:
            size += f.stat().st_size
        except OSError:
            pass
    return n, size
