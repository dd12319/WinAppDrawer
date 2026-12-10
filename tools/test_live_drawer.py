"""真机验证抽屉模式：启动后确认屏幕上只剩一条把手，点开后抽屉完整出现。

窗口句柄直接由程序自己通过 `WAD_DIAG=1` 写进 diag.json，不靠外部按标题猜 ——
宿主机上可能同时开着别人的实例，按标题找会认错窗口。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import sqlite3
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from app.paths import data_dir  # noqa: E402
from app.winapi import dpi_awareness  # noqa: E402

# 先声明自己是 DPI 感知进程：这样 GetWindowRect / SetCursorPos 统一用物理像素，
# 不会和被测程序（也是 DPI 感知的）差一个 1.5 倍而互相看不懂。
dpi_awareness()

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
MONITOR_DEFAULTTONEAREST = 2


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("rcMonitor", wt.RECT),
        ("rcWork", wt.RECT),
        ("dwFlags", wt.DWORD),
    ]


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wt.RECT()
    user32.GetWindowRect(wt.HWND(hwnd), ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def monitor_rect(hwnd: int) -> tuple[int, int, int, int]:
    mon = user32.MonitorFromWindow(wt.HWND(hwnd), MONITOR_DEFAULTTONEAREST)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    user32.GetMonitorInfoW(mon, ctypes.byref(mi))
    m = mi.rcMonitor
    return (m.left, m.top, m.right, m.bottom)


def visible_width(rect, monitor) -> int:
    return max(0, min(rect[2], monitor[2]) - max(rect[0], monitor[0]))


def kill_tree(proc) -> None:
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=12)
    except Exception:
        pass
    try:
        proc.wait(timeout=6)
    except Exception:
        pass


def wait_for_diag(exe_hint: str = "") -> dict:
    """等程序自己把窗口状态写出来。"""
    path = os.path.join(str(data_dir()), "diag.json")
    if os.path.isfile(path):
        os.remove(path)
    deadline = time.time() + 25
    while time.time() < deadline:
        time.sleep(0.4)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:
            continue
        if data.get("win_id"):
            return data
    return {}


def click_at(x: int, y: int) -> None:
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.35)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.09)
    user32.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(1.4)


def shoot(name: str, rect, scale: float = 1.0) -> None:
    """rect 是物理像素；Qt 的 grabWindow 要逻辑像素，所以除一下缩放。"""
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication(sys.argv)
    screen = QGuiApplication.primaryScreen()
    m = 26
    shot = screen.grabWindow(
        0,
        int((rect[0] - m) / scale), int((rect[1] - m) / scale),
        int((rect[2] - rect[0] + m * 2) / scale),
        int((rect[3] - rect[1] + m * 2) / scale),
    )
    out = os.path.join(HERE, "tools", "shots", f"{name}.png")
    shot.save(out, "PNG")
    print(f"  已截图 {out}  ({shot.width()}x{shot.height()})")


def main() -> int:
    db_file = os.path.join(str(data_dir()), "drawer.db")
    if not os.path.isfile(db_file):
        print("数据库不存在，先跑一次 selftest")
        return 1
    os.makedirs(os.path.join(HERE, "tools", "shots"), exist_ok=True)

    conn = sqlite3.connect(db_file)
    for k, v in (
        ("edge_dock_enabled", "1"),
        ("edge_dock_side", "left"),
        ("edge_dock_width", "30"),
        ("edge_dock_auto_collapse", "0"),      # 测试时别自动收，方便截图
        ("window_x", ""), ("window_y", ""),
    ):
        conn.execute("update settings set value=? where key=?", (v, k))
    conn.commit()
    conn.close()
    print("已把设置改成：抽屉模式 / 停靠左侧 / 把手 30px")

    target = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "main.py")
    cmd = [target] if target.lower().endswith(".exe") else [sys.executable, target]
    env = dict(os.environ)
    env["WAD_IGNORE_INSTANCE"] = "1"
    env["WAD_DIAG"] = "1"
    print(f"启动：{' '.join(cmd)}")
    proc = subprocess.Popen(cmd, cwd=HERE, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=env,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    ok = True
    diag = wait_for_diag()
    if not diag:
        print("✗ 程序没有写出 diag.json（可能启动失败）")
        kill_tree(proc)
        return 1

    hwnd = int(diag["win_id"])
    print(f"\n程序自报：pid={diag['pid']} hwnd={hwnd} 窗口(逻辑)={diag['geom']}")

    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication(sys.argv)
    scale = QGuiApplication.primaryScreen().devicePixelRatio()

    time.sleep(2.0)
    rect = window_rect(hwnd)                      # 物理像素
    mon = monitor_rect(hwnd)                      # 物理像素
    vw = visible_width(rect, mon) / scale         # 换算回逻辑像素再比
    print(f"外部实测：窗口(物理)={rect} 显示器(物理)={mon}")
    print(f"          露在屏幕内的宽度 = {vw:.0f} 逻辑px（缩放 {scale}）")

    collapsed_ok = vw <= diag["tab_width"] + 4 and diag["dock_side"] == "left"
    ok = ok and collapsed_ok
    print(f"{'✓' if collapsed_ok else '✗'} "
          f"{'启动后是收起状态，屏幕上只有一条把手' if collapsed_ok else '收起状态不对'}")
    # 收起状态只截把手附近这一小块，够说明问题就行，也别把桌面内容截太多
    tab_x, tab_y, tab_w, tab_h = diag["tab_screen"]      # 逻辑坐标
    shoot(
        "11_drawer_collapsed",
        (
            (mon[0] / scale - 22) * scale,
            (tab_y - 46) * scale,
            (mon[0] / scale + 120) * scale,
            (tab_y + tab_h + 46) * scale,
        ),
        scale,
    )

    # ---- 点把手（位置直接取程序自报的把手矩形，不用猜）
    tx, ty, tw, th = diag["tab_screen"]          # 逻辑坐标
    phys_x = int((tx + tw / 2) * scale)
    phys_y = int((ty + th / 2) * scale)
    print(f"\n点把手：逻辑({tx + tw / 2:.0f}, {ty + th / 2:.0f}) → 物理({phys_x}, {phys_y})")

    # 窗口可能不是前台窗口，第一次点击可能只用于激活，所以最多点两次
    for attempt in (1, 2):
        click_at(phys_x, phys_y)
        rect2 = window_rect(hwnd)
        vw2 = visible_width(rect2, mon) / scale
        if vw2 > vw + 40:
            break
        print(f"  第 {attempt} 次点击后仍是 {vw2:.0f}px，再点一次")

    rect2 = window_rect(hwnd)
    vw2 = visible_width(rect2, mon) / scale
    expanded = vw2 > vw + 40
    ok = ok and expanded
    print(f"点击后：窗口={rect2}  露出宽度={vw2}px")
    print(f"{'✓' if expanded else '✗'} {'抽屉已完整拉出' if expanded else '抽屉没有展开'}")
    shoot("12_drawer_expanded", rect2, scale)

    kill_tree(proc)
    print("\n已结束测试进程（含子进程）")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
