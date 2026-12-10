"""回归测试：窗口位置必须落在屏幕可见区域内。

复现用户遇到的问题 —— 老版本把 Win32 物理像素当成 Qt 逻辑像素存下来，
在 150% 缩放的屏幕上窗口会被丢到屏幕右侧外面，托盘图标在、窗口却看不见。
"""
from __future__ import annotations

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.db import Database  # noqa: E402
from app.service import Library  # noqa: E402
from app.ui.drawer import DrawerWindow, is_on_screen  # noqa: E402
from app.winapi import dpi_awareness  # noqa: E402

PASSED: list[str] = []
FAILED: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    (PASSED if ok else FAILED).append(label)
    print(f"  [{'通过' if ok else '失败'}] {label}" + (f"   {detail}" if detail else ""))


def describe_screens() -> None:
    for screen in QGuiApplication.screens():
        g = screen.geometry()
        a = screen.availableGeometry()
        print(
            f"  屏幕 {screen.name()}: 逻辑 {g.width()}x{g.height()} "
            f"@({g.x()},{g.y()})  可用 {a.width()}x{a.height()} "
            f"缩放 {screen.devicePixelRatio():.2f}"
        )


def main() -> int:
    dpi_awareness()
    app = QApplication(sys.argv)
    print("== 显示器信息（Qt 逻辑坐标） ==")
    describe_screens()

    tmp = tempfile.mkdtemp(prefix="drawer_geo_")
    try:
        db_path = os.path.join(tmp, "geo.db")

        # --- 场景 1：坏掉的存档（用户真实遇到的 2116/153/420/1222）
        db = Database(db_path)
        db.set_many({
            "window_x": "2116", "window_y": "153",
            "window_w": "420", "window_h": "1222",
        })
        win = DrawerWindow(db, Library(db))
        win.show()
        app.processEvents()
        rect = win.geometry()
        print("\n== 场景 1：存档位置在屏幕外 ==")
        print(f"  修正后几何 {rect.x()},{rect.y()} {rect.width()}x{rect.height()}"
              f"  可见={win.is_on_screen_now()}")
        check("坏存档被自动修正到可见区域", win.is_on_screen_now(), str(rect.getRect()))
        check("窗口高度不超过屏幕",
              rect.height() <= max(s.availableGeometry().height()
                                   for s in QGuiApplication.screens()),
              str(rect.height()))
        win.hide()
        db.close()

        # --- 场景 2：存档完全没写过（首次运行）
        db2 = Database(os.path.join(tmp, "geo2.db"))
        win2 = DrawerWindow(db2, Library(db2))
        win2.show()
        app.processEvents()
        rect2 = win2.geometry()
        print("\n== 场景 2：首次运行（无存档） ==")
        print(f"  几何 {rect2.x()},{rect2.y()} {rect2.width()}x{rect2.height()}"
              f"  可见={win2.is_on_screen_now()}")
        check("首次运行窗口可见", win2.is_on_screen_now(), str(rect2.getRect()))
        win2.hide()
        db2.close()

        # --- 场景 3：窗口被手动拖到屏幕外后，唤起应能拉回来
        db3 = Database(os.path.join(tmp, "geo3.db"))
        win3 = DrawerWindow(db3, Library(db3))
        win3.show()
        app.processEvents()
        win3.move(99999, 99999)          # 模拟拖到屏幕外/换屏后残留
        repaired = win3.ensure_on_screen()
        print("\n== 场景 3：窗口跑到屏幕外后被唤起 ==")
        print(f"  修复={repaired}  几何 {win3.geometry().getRect()}"
              f"  可见={win3.is_on_screen_now()}")
        check("唤起时能把窗口拉回来", repaired and win3.is_on_screen_now())
        win3.hide()
        db3.close()

        # --- 场景 4：正常位置不应被改动
        db4 = Database(os.path.join(tmp, "geo4.db"))
        win4 = DrawerWindow(db4, Library(db4))
        win4.show()
        app.processEvents()
        before = win4.geometry().getRect()
        changed = win4.ensure_on_screen()
        after = win4.geometry().getRect()
        print("\n== 场景 4：正常位置 ==")
        print(f"  before={before} after={after} 修复={changed}")
        check("正常位置不会被无谓改动", not changed and before == after)
        win4.hide()
        db4.close()
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n===== 通过 {len(PASSED)} 项，失败 {len(FAILED)} 项 =====")
    for item in FAILED:
        print(f"  失败：{item}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
