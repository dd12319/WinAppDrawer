"""自检脚本：扫一遍本机软件、打印分类结果、把各个界面渲染成 PNG 便于核对。

    python tools/selftest.py            # 只扫描 + 打印分类
    python tools/selftest.py --render   # 顺便把界面渲染到 tools/shots/
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import icons  # noqa: E402
from app.classifier import classify  # noqa: E402
from app.db import Database  # noqa: E402
from app.service import Library  # noqa: E402
from app.ui.drawer import DrawerWindow  # noqa: E402
from app.winapi import dpi_awareness  # noqa: E402

SHOT_DIR = os.path.join(HERE, "tools", "shots")


def pump(ms: int) -> None:
    """在不开事件循环的情况下把界面推进到画完。"""
    from PySide6.QtCore import QThread

    step = 30
    for _ in range(max(1, ms // step)):
        QApplication.processEvents()
        QThread.msleep(step)
    QApplication.processEvents()


def grab(widget, name: str) -> None:
    """把窗口截下来并合成到模拟桌面背景上 —— 半透明窗单独截图看不出真实观感。"""
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QPainter, QPixmap

    os.makedirs(SHOT_DIR, exist_ok=True)
    widget.show()
    widget.raise_()
    pump(700)

    window_pm = widget.grab()
    margin = 36
    canvas = QPixmap(window_pm.width() + margin * 2, window_pm.height() + margin * 2)
    p = QPainter(canvas)
    p.fillRect(canvas.rect(), QColor("#4C566A"))
    palette = ["#7F77DD", "#378ADD", "#1D9E75", "#BA7517", "#D4537E", "#639922"]
    step = max(70, canvas.width() // 7)
    for i, color in enumerate(palette):
        p.fillRect(
            QRect(18 + i * step, 18 + (i % 3) * 96, 58, 58), QColor(color)
        )
    p.drawPixmap(margin, margin, window_pm)
    p.end()

    path = os.path.join(SHOT_DIR, f"{name}.png")
    canvas.save(path, "PNG")
    print(f"  已渲染 {path}  ({canvas.width()}x{canvas.height()})")


def report(db: Database) -> None:
    apps = db.all_apps()
    print(f"\n共识别 {len(apps)} 个软件")
    dist: dict[str, list[str]] = {}
    for a in apps:
        dist.setdefault(a.category_id, []).append(a.name)
    for cid, names in sorted(dist.items(), key=lambda kv: -len(kv[1])):
        print(f"\n【{cid}】{len(names)} 个")
        for n in sorted(names):
            print(f"    {n}")

    print("\n--- 未命中规则的软件（会进「其他」） ---")
    for a in apps:
        r = classify(a.name, a.path, a.company, a.description)
        if r.category == "其他":
            print(f"    {a.name}   ← 厂商={a.company!r} 描述={a.description!r}")


def main() -> int:
    render = "--render" in sys.argv
    dpi_awareness()
    qt = QApplication(sys.argv)

    db = Database()
    lib = Library(db)

    print("正在扫描开始菜单与桌面…")
    stats = lib.sync_from_system()
    print(stats.summary)
    print("正在预热图标缓存…")
    lib.warm_icons()
    n, size = icons.cache_stats()
    print(f"图标缓存：{n} 个文件，{size / 1024:.0f} KB")

    report(db)

    if not render:
        return 0

    window = DrawerWindow(db, lib)
    window.resize(320, 640)
    window.move(60, 60)
    grab(window, "01_drawer_all")

    cats = [c.id for c in db.categories()]
    for cid in ("AI", "办公", "开发"):
        if cid in cats:
            window.select_category(cid)
            grab(window, f"02_category_{cid}")

    from app.theme import LIGHT

    window.db.set("theme", "light")
    window.apply_theme()
    window.select_category("all")
    grab(window, "03_drawer_light")
    window.db.set("theme", "dark")
    window.apply_theme()

    from app.ui.dialogs import (
        DesktopReportDialog, ManageDialog, OrganizeDialog, SettingsDialog,
    )
    from app.scanner import desktop_report
    from app.theme import resolve as resolve_theme

    theme = resolve_theme("dark")
    plan = lib.plan_organize()
    print(f"\n一键整理建议：{plan.count} 条，手动锁定 {plan.untouched} 个")

    dlg = SettingsDialog(db, theme)
    grab(dlg, "04_settings")

    dlg2 = ManageDialog(db, lib, theme)
    grab(dlg2, "05_manage")

    if plan.count:
        dlg3 = OrganizeDialog(plan, theme)
        grab(dlg3, "06_organize")

    dlg4 = DesktopReportDialog(desktop_report(), theme)
    grab(dlg4, "07_desktop_report")

    # 已移除的软件：先造几条假记录，只为看界面样子，截完再清掉
    from app.db import App
    from app.ui.dialogs import RemovedDialog

    demo = [
        ("视频剪辑套装", r"C:\Program Files\VideoSuite\vs.exe"),
        ("某游戏启动器", r"C:\Games\Launcher\launcher.exe"),
        ("扫描仪驱动工具", r"C:\Program Files\Scanner\scan.exe"),
    ]
    for name, path in demo:
        db.add_ignored(App(name=name, path=path))
    dlg5 = RemovedDialog(db, lib, theme)
    grab(dlg5, "08_removed")
    dlg2._refresh_removed_button()      # noqa: SLF001
    grab(dlg2, "05_manage")
    db.clear_ignored()

    window.hide()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
