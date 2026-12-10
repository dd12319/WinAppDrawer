"""抽屉模式自检：贴边收起只留把手、点把手能展开、自动收回、屏幕外不被误抢救。"""
from __future__ import annotations

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.db import Database  # noqa: E402
from app.service import Library  # noqa: E402
from app.ui.drawer import DrawerWindow, visible_area  # noqa: E402
from app.winapi import dpi_awareness  # noqa: E402

PASSED: list[str] = []
FAILED: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    (PASSED if ok else FAILED).append(label)
    print(f"  [{'通过' if ok else '失败'}] {label}" + (f"   {detail}" if detail else ""))


def pump(ms: int = 420) -> None:
    """等滑动动画跑完。"""
    from PySide6.QtCore import QThread

    for _ in range(max(1, ms // 30)):
        QApplication.processEvents()
        QThread.msleep(30)
    QApplication.processEvents()


def teardown(win, db) -> None:
    win._edge_timer.stop()
    win._fullscreen_timer.stop()
    win.hide()
    db.close()


def main() -> int:
    dpi_awareness()
    app = QApplication(sys.argv)
    avail = QGuiApplication.primaryScreen().availableGeometry()
    print(f"屏幕可用区域（逻辑）: {avail.getRect()}")

    tmp = tempfile.mkdtemp(prefix="drawer_mode_")

    # ============================================== 停靠左侧
    print("\n== 停靠屏幕左侧 ==")
    db = Database(os.path.join(tmp, "left.db"))
    db.set_many({
        "edge_dock_enabled": "1",
        "edge_dock_side": "left",
        "edge_dock_width": "30",
        "edge_dock_auto_collapse": "1",
    })
    win = DrawerWindow(db, Library(db))
    win.show()
    app.processEvents()

    tw = win._tab_width()
    check("把手宽度生效", tw == 30, f"{tw}px")

    # 启动即处于收起状态
    check("启动后处于收起状态", not win._edge_shown)
    hidden_x = win.x()
    expected_hidden = avail.left() - win.width() + tw
    check("收起位置正确", hidden_x == expected_hidden,
          f"x={hidden_x} 期望={expected_hidden}")

    piece = visible_area(QRect(win.pos(), win.size()))
    check("收起后屏幕上只露把手那一条",
          piece.width() == tw and piece.height() > 60,
          f"露出 {piece.width()}x{piece.height()}")
    check("收起时也算「可见」，不会被托盘误判",
          win.is_on_screen_now())
    check("收起状态下 ensure_on_screen 不会把它拉回来",
          not win.ensure_on_screen() and win.x() == hidden_x)

    # 把手必须画在窗口贴着屏幕的那一侧
    tab = win._tab_rect()
    check("把手在窗口右边缘（停靠左侧时正确）",
          abs(tab.right() - win.width()) <= 1.5,
          f"tab.right={tab.right():.1f}  window.w={win.width()}")
    check("把手竖向居中且高度合适",
          60 <= tab.height() <= 110, f"高 {tab.height():.0f}px")

    # 内容区不能压在把手上
    self_margins = win._root_layout.contentsMargins()
    check("内容区避开了把手那一条",
          self_margins.right() >= 12 + tw - 1,
          f"右边距 {self_margins.right()}px")

    # 点把手 → 展开
    tab_center = QPoint(int(tab.center().x()), int(tab.center().y()))
    QTest.mouseClick(win, Qt.LeftButton, pos=tab_center)
    pump()
    check("点一下把手就展开", win._edge_shown and win.x() == avail.left(),
          f"x={win.x()} 期望={avail.left()}")

    # 再点 → 收起
    QTest.mouseClick(win, Qt.LeftButton, pos=tab_center)
    pump()
    check("再点一下把手就收起", not win._edge_shown and win.x() == hidden_x,
          f"x={win.x()}")

    # 展开状态下鼠标离开 → 自动收回
    QTest.mouseClick(win, Qt.LeftButton, pos=tab_center)
    pump()
    check("先展开以便测试自动收回", win._edge_shown and win.x() == avail.left())
    # 把鼠标位置换掉，测试才不会被真实光标位置搞得不稳定
    import app.ui.drawer as drawer_mod

    real_cursor = drawer_mod.QCursor

    def fake_cursor(at):
        class _C:
            @staticmethod
            def pos():
                return QPoint(*at)
        return _C

    drawer_mod.QCursor = fake_cursor((avail.left() + 80, 400))
    win._leave_since = 1.0
    win._poll_edge()
    pump(150)
    check("鼠标还在抽屉里时不会收起", win._edge_shown, f"x={win.x()}")

    drawer_mod.QCursor = fake_cursor((avail.left() + 900, 400))
    win._leave_since = 1.0
    win._poll_edge()
    pump()
    check("鼠标离开后自动收回", not win._edge_shown, f"x={win.x()}")
    drawer_mod.QCursor = real_cursor

    # 存档记的应该是展开时的位置
    win._edge_shown = True
    win.move(avail.left(), 200)
    win._remember_geometry()
    saved = win.logical_rect()
    check("存档记的是展开位置，不是滑出去的位置",
          saved.x() == avail.left(), f"saved.x={saved.x()}")
    teardown(win, db)

    # ============================================== 停靠右侧
    print("\n== 停靠屏幕右侧 ==")
    db2 = Database(os.path.join(tmp, "right.db"))
    db2.set_many({
        "edge_dock_enabled": "1",
        "edge_dock_side": "right",
        "edge_dock_width": "34",
    })
    win2 = DrawerWindow(db2, Library(db2))
    win2.show()
    app.processEvents()
    tw2 = win2._tab_width()
    hidden_x2 = win2.x()
    expected2 = avail.right() - tw2 + 1
    check("收起后贴着右屏幕边", hidden_x2 == expected2,
          f"x={hidden_x2} 期望={expected2}")
    tab2 = win2._tab_rect()
    check("把手在窗口左边缘（停靠右侧时正确）",
          abs(tab2.left()) <= 1.5, f"tab.left={tab2.left():.1f}")
    piece2 = visible_area(QRect(win2.pos(), win2.size()))
    check("右侧同样只露把手那一条", piece2.width() == tw2,
          f"露出 {piece2.width()}px")
    win2.open_drawer(animate=False)
    pump(120)
    check("右侧展开后贴齐屏幕右边",
          win2.x() + win2.width() - 1 == avail.right(),
          f"right={win2.x() + win2.width() - 1} 期望={avail.right()}")
    teardown(win2, db2)

    # ============================================== 关闭抽屉模式后恢复原样
    print("\n== 关闭抽屉模式 ==")
    db3 = Database(os.path.join(tmp, "off.db"))
    win3 = DrawerWindow(db3, Library(db3))
    win3.show()
    app.processEvents()
    check("没开抽屉模式时不画把手", win3._tab_width() == 0)
    check("没开抽屉模式时内容边距正常",
          win3._root_layout.contentsMargins().right() == 12)
    check("没开抽屉模式时不占用空闲轮询", not win3._edge_timer.isActive())
    teardown(win3, db3)

    import shutil

    shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n===== 通过 {len(PASSED)} 项，失败 {len(FAILED)} 项 =====")
    for item in FAILED:
        print(f"  失败：{item}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
