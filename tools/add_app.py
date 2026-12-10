#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把一个程序加进软件抽屉，可以带自定义图标。

有些东西抽屉自动扫不到 —— 安装在非标准位置、不在开始菜单里、或者你只是想给它
配一个好看图标的软件。这个脚本把整件事做完：

1.（可选）从一张图片生成多尺寸 ``.ico`` 当图标；
2. 在数据目录的 ``shortcuts\\`` 下建一个快捷方式，指向真正的可执行文件；
3. 把这个快捷方式交给抽屉入库；
4. 如果抽屉正在运行，发个消息让它立刻刷新 —— 不用重启。

用法::

    python tools/add_app.py --name Codex --target "E:\\codex\\npm\\codex.cmd" --icon "logo.png"

    # 图片本身就是要用的图标，别做裁切与配色处理
    python tools/add_app.py --name Foo --target "C:\\foo\\foo.exe" --icon "foo.ico" --raw-icon

    # 数据目录不在默认位置时显式指定
    ... --data "C:\\Users\\me\\AppData\\Roaming\\WinAppDrawer"
"""
from __future__ import annotations

import argparse
import os
import shutil
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QBuffer, QIODevice, QRect, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import shortcut  # noqa: E402
from app.db import Database  # noqa: E402
from app.service import Library  # noqa: E402

SINGLE_KEY = "WinAppDrawer-single-instance-5b2f"
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


# --------------------------------------------------------------------- 小工具
def _safe(name: str) -> str:
    bad = '<>:"/\\|?*'
    cleaned = "".join("_" if ch in bad else ch for ch in name).strip()
    return cleaned or "app"


def _luminance(c: QColor) -> float:
    return 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()


# --------------------------------------------------------------------- 图标
def find_logo_box(img: QImage, dark_threshold: float = 100.0):
    """找图形内容的包围盒。

    只看「很暗」的像素：这类截图里除了 logo 本身，底部往往还挂着一条浅灰小横条
    （macOS 的 Dock 指示器之类），它的亮度远高于线条，加个阈值就能顺手排除掉。
    """
    w, h = img.width(), img.height()
    minx, miny, maxx, maxy = w, h, -1, -1
    for y in range(h):
        for x in range(w):
            if _luminance(img.pixelColor(x, y)) < dark_threshold:
                minx = min(minx, x)
                maxx = max(maxx, x)
                miny = min(miny, y)
                maxy = max(maxy, y)
    if maxx < 0:
        return None
    return QRect(minx, miny, maxx - minx + 1, maxy - miny + 1)


def build_icon(
    source: Path,
    bg: tuple[int, int, int] = (26, 27, 30),
    padding: float = 0.15,
    size: int = 256,
):
    """从一张图片生成「圆角深色底 + 白色线条」的图标。

    做法是把深色线条抠成一张白色蒙版，再贴到圆角底板上 ——
    这样不管原图底色是浅蓝还是别的，贴上去都干净，
    而且在抽屉的深色/浅色主题下都看得清（图标自带底板）。
    """
    img = QImage(str(source))
    if img.isNull():
        return None
    img = img.convertToFormat(QImage.Format_ARGB32)
    box = find_logo_box(img)
    if box is None:
        return None
    cropped = img.copy(box)

    inner = max(1, int(size * (1 - padding * 2)))
    logo = cropped.scaled(inner, inner, Qt.KeepAspectRatio, Qt.SmoothTransformation)

    mask = QImage(logo.size(), QImage.Format_ARGB32)
    mask.fill(Qt.transparent)
    for y in range(logo.height()):
        for x in range(logo.width()):
            lum = _luminance(logo.pixelColor(x, y))
            # 225 ≈ 浅色底的亮度；除以 200 是把「底 → 线条」的过渡摊开一点
            t = (225.0 - lum) / 200.0
            if t <= 0.0:
                continue
            mask.setPixelColor(
                x, y, QColor(255, 255, 255, int(round(min(1.0, t) * 255)))
            )

    canvas = QImage(size, size, QImage.Format_ARGB32)
    canvas.fill(Qt.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    path = QPainterPath()
    radius = size * 0.22
    path.addRoundedRect(QRectF(0.0, 0.0, float(size), float(size)), radius, radius)
    painter.fillPath(path, QColor(*bg))
    painter.drawImage((size - mask.width()) // 2, (size - mask.height()) // 2, mask)
    painter.end()
    return canvas


def write_ico(canvas: QImage, path: Path) -> None:
    """写出 Vista+ 风格的多尺寸 ICO（每一帧都存成 PNG）。"""
    frames = [
        canvas.scaled(s, s, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        for s in ICO_SIZES
    ]
    blobs = []
    for frame in frames:
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        frame.save(buf, "PNG")
        blobs.append(bytes(buf.data()))
        buf.close()

    count = len(blobs)
    header = struct.pack("<HHH", 0, 1, count)
    offset = 6 + 16 * count
    entries = b""
    for frame, blob in zip(frames, blobs):
        w = 0 if frame.width() >= 256 else frame.width()
        h = 0 if frame.height() >= 256 else frame.height()
        entries += struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + entries + b"".join(blobs))


# --------------------------------------------------------------------- 通知
def notify_running() -> bool:
    """告诉正在运行的实例「库里有新东西了」。"""
    try:
        from PySide6.QtNetwork import QLocalSocket

        sock = QLocalSocket()
        sock.connectToServer(SINGLE_KEY)
        if not sock.waitForConnected(400):
            return False
        sock.write(b"rescan")
        sock.flush()
        sock.waitForBytesWritten(600)
        sock.disconnectFromServer()
        return True
    except Exception:
        return False


# --------------------------------------------------------------------- 主流程
def main() -> int:
    parser = argparse.ArgumentParser(description="把一个程序加进软件抽屉")
    parser.add_argument("--name", required=True, help="在抽屉里显示的名字")
    parser.add_argument("--target", required=True, help="真正的可执行文件（.exe/.cmd/.bat）")
    parser.add_argument("--icon", default="", help="图标来源图片（png / jpg / ico）")
    parser.add_argument("--raw-icon", action="store_true",
                        help="图片本身就是最终图标（例如从程序里抠出来的原版图标）。"
                             "保持原样，只补一份多尺寸 ico，不做去底 / 换色")
    parser.add_argument("--args", default="", help="启动参数")
    parser.add_argument("--workdir", default="", help="工作目录")
    parser.add_argument("--data", default="",
                        help=r"数据目录，默认 %APPDATA%\WinAppDrawer")
    opts = parser.parse_args()

    QApplication.instance() or QApplication([])

    data = Path(opts.data) if opts.data else Path(os.environ["APPDATA"]) / "WinAppDrawer"
    data.mkdir(parents=True, exist_ok=True)
    print(f"数据目录：{data}")

    target = Path(opts.target)
    if not target.is_file():
        print(f"[X] 找不到目标文件：{target}")
        return 1
    print(f"启动目标：{target}")

    # ---- 1) 图标
    icon_path = ""
    if opts.icon:
        src = Path(opts.icon)
        if not src.is_file():
            print(f"[X] 找不到图标图片：{src}")
            return 1
        out_dir = data / "custom_icons"
        out_ico = out_dir / f"{_safe(opts.name)}.ico"
        out_dir.mkdir(parents=True, exist_ok=True)
        if opts.raw_icon and src.suffix.lower() == ".ico":
            shutil.copy2(src, out_ico)
            print(f"图标：直接使用 {src.name}")
        elif opts.raw_icon:
            # 图片本身就是最终图标（比如从程序里抠出来的原版图标）：
            # 保持原样，只补一份多尺寸 ico，不做任何去底 / 换色
            raw = QImage(str(src))
            if raw.isNull():
                print(f"[X] 读不出这张图：{src}")
                return 1
            canvas = raw.convertToFormat(QImage.Format_ARGB32)
            write_ico(canvas, out_ico)
            preview = out_dir / f"{_safe(opts.name)}_256.png"
            canvas.save(str(preview), "PNG")
            print(f"图标：按原样生成 {out_ico}")
            print(f"      含 {len(ICO_SIZES)} 种尺寸 {list(ICO_SIZES)}；预览 {preview}")
        else:
            canvas = build_icon(src)
            if canvas is None:
                print("[X] 从这张图里没找到图形内容，做不出图标")
                return 1
            write_ico(canvas, out_ico)
            preview = out_dir / f"{_safe(opts.name)}_256.png"
            canvas.save(str(preview), "PNG")
            print(f"图标：已生成 {out_ico}")
            print(f"      含 {len(ICO_SIZES)} 种尺寸 {list(ICO_SIZES)}；预览 {preview}")
        icon_path = str(out_ico)

    # ---- 2) 快捷方式，放在自己的数据目录里，不污染桌面
    lnk_dir = data / "shortcuts"
    lnk_path = lnk_dir / f"{_safe(opts.name)}.lnk"
    ok = shortcut.create_shortcut(
        str(lnk_path),
        target=str(target),
        args=opts.args,
        workdir=opts.workdir or str(target.parent),
        icon=icon_path,
        description=opts.name,
    )
    if not ok:
        print("[X] 创建快捷方式失败")
        return 1
    print(f"快捷方式：{lnk_path}")

    # ---- 3) 入库
    db = Database(str(data / "drawer.db"))
    lib = Library(db)
    added, skipped = lib.add_paths([str(lnk_path)])
    print(f"入库：新增 {added} 个，跳过 {skipped} 个")

    # 名字以命令行给的为准（scanner 只能从文件名推，未必等于 --name）。
    # rename 会置 name_locked，之后扫描不会把它改回去。
    key = os.path.normcase(str(lnk_path))
    for app in db.all_apps():
        if os.path.normcase(app.lnk_path or "") == key:
            if app.name != opts.name:
                lib.rename(app.id, opts.name)
            print(f"条目：#{app.id} {opts.name}  图标源={app.icon_source or '(目标文件)'}")
            break
    db.close()

    # ---- 4) 顺手把图标缓存铺好
    # 抽屉如果正跑着一个还不认识「图片当图标」的旧版本，它提取 .ico 会走 Shell、
    # 拿到的是别的图标。先把缓存写好，它读缓存就是对的，不会先闪一个错图。
    if icon_path:
        try:
            from app import icons

            key = icons._cache_key(icon_path)   # noqa: SLF001
            pm = icons._extract(icon_path)      # noqa: SLF001
            if not pm.isNull():
                pm.setDevicePixelRatio(1.0)
                cache_dir = data / "icons"
                cache_dir.mkdir(parents=True, exist_ok=True)
                pm.save(str(cache_dir / f"{key}.png"), "PNG")
                print(f"图标缓存：已写入 {key}.png（{pm.width()}x{pm.height()}）")
        except Exception as exc:
            print(f"图标缓存：跳过（{exc}）")

    # ---- 5) 让正在运行的实例立刻刷新
    if notify_running():
        print("已通知正在运行的程序刷新")
    else:
        print("（程序当前没在运行，下次打开就能看到）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
