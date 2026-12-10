"""验证「缩到托盘」按钮：点右上角 ✕ → 窗口隐藏、程序仍在托盘；再唤起能回来。"""
from __future__ import annotations

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.db import Database  # noqa: E402
from app.service import Library  # noqa: E402
from app.ui.drawer import DrawerWindow  # noqa: E402
from app.winapi import dpi_awareness  # noqa: E402

PASSED: list[str] = []
FAILED: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    (PASSED if ok else FAILED).append(label)
    print(f"  [{'通过' if ok else '失败'}] {label}" + (f"   {detail}" if detail else ""))


def main() -> int:
    dpi_awareness()
    qt = QApplication(sys.argv)
    qt.setQuitOnLastWindowClosed(False)
    tmp = tempfile.mkdtemp(prefix="drawer_tray_")

    # ---- 1. 只测信号链路：按钮点击 → minimizeRequested
    print("== 按钮本身 ==")
    db = Database(os.path.join(tmp, "a.db"))
    win = DrawerWindow(db, Library(db))
    fired = {"n": 0}
    win.minimizeRequested.connect(lambda: fired.__setitem__("n", fired["n"] + 1))
    win.show()
    QApplication.processEvents()
    check("右上角有 ✕ 按钮",
          hasattr(win, "btn_minimize") and win.btn_minimize.isVisible())
    check("✕ 按钮排在齿轮右侧",
          win.btn_minimize.x() > win.btn_settings.x(),
          f"齿轮 x={win.btn_settings.x()}  ✕ x={win.btn_minimize.x()}")
    QTest.mouseClick(win.btn_minimize, Qt.LeftButton)
    QApplication.processEvents()
    check("点击 ✕ 会发出「缩到托盘」信号", fired["n"] == 1, f"触发 {fired['n']} 次")
    win.hide()
    db.close()

    # ---- 2. 测完整控制器：托盘 + 主窗协作
    print("\n== 完整控制器（托盘 / 快捷键） ==")
    from main import DrawerApp

    app = DrawerApp(qt)
    app.window.show()
    QApplication.processEvents()
    check("初始窗口可见", app.window.isVisible())

    QTest.mouseClick(app.window.btn_minimize, Qt.LeftButton)
    QApplication.processEvents()
    check("点 ✕ 后窗口隐藏（缩到托盘）", not app.window.isVisible())
    check("托盘图标仍然存在（没有退出程序）", app.tray.isVisible())

    app.show_window()
    QApplication.processEvents()
    check("再次唤起能回来", app.window.isVisible())

    # 托盘 / 快捷键的切换：普通模式是「显示/隐藏」，抽屉模式是「展开/收起」
    app.toggle_window()
    QApplication.processEvents()
    if app.window.drawer_mode():
        collapsed = not app.window._edge_shown      # noqa: SLF001
        app.toggle_window()
        QApplication.processEvents()
        check("抽屉模式下快捷键 = 展开 / 收起",
              collapsed and app.window._edge_shown and app.window.isVisible())
    else:
        hidden = not app.window.isVisible()
        app.toggle_window()
        QApplication.processEvents()
        check("托盘菜单的显示/隐藏切换正常", hidden and app.window.isVisible())

    app.shutdown()
    import shutil

    shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n===== 通过 {len(PASSED)} 项，失败 {len(FAILED)} 项 =====")
    for item in FAILED:
        print(f"  失败：{item}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
