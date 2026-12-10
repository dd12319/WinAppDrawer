"""端到端验证：把坏掉的窗口位置写进去，然后完整启动程序，确认窗口真的出现在屏幕内。

启动后从外部用 Win32 查这个窗口的实际矩形（物理像素），和显示器矩形比一比，
再截一张窗口所在区域的图作为证据。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from app.paths import data_dir  # noqa: E402

user32 = ctypes.WinDLL("user32", use_last_error=True)

MONITOR_DEFAULTTONEAREST = 2


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("rcMonitor", wt.RECT),
        ("rcWork", wt.RECT),
        ("dwFlags", wt.DWORD),
    ]


def find_window(title_part: str) -> int:
    found: list[int] = []
    EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def callback(hwnd, _lparam):
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 2)
        user32.GetWindowTextW(hwnd, buf, length + 2)
        if title_part in buf.value:
            found.append(int(hwnd))
        return True

    user32.EnumWindows(EnumProc(callback), 0)
    return found[0] if found else 0


def window_report(hwnd: int) -> dict:
    rect = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    mon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    user32.GetMonitorInfoW(mon, ctypes.byref(mi))
    m = mi.rcMonitor
    visible = bool(user32.IsWindowVisible(hwnd))
    inside = (
        rect.left >= m.left - 4 and rect.top >= m.top - 4
        and rect.right <= m.right + 4 and rect.bottom <= m.bottom + 4
    )
    return {
        "visible": visible,
        "rect": (rect.left, rect.top, rect.right, rect.bottom),
        "monitor": (m.left, m.top, m.right, m.bottom),
        "inside": inside,
        "title": "",
    }


def main() -> int:
    # 1. 把用户真实遇到的坏坐标写进（沙箱）数据库，模拟他那台机器的状态
    import sqlite3

    db_file = os.path.join(str(data_dir()), "drawer.db")
    if not os.path.isfile(db_file):
        print("数据库不存在，先跑一次 selftest 生成")
        return 1
    conn = sqlite3.connect(db_file)
    for k, v in (("window_x", "2116"), ("window_y", "153"),
                 ("window_w", "420"), ("window_h", "1222")):
        conn.execute("update settings set value=? where key=?", (v, k))
    conn.commit()
    conn.close()
    print("已写入坏坐标 2116,153 420x1222")

    # 2. 完整启动程序（可以传参指定要跑的目标，默认跑源码）
    target = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "main.py")
    if target.lower().endswith(".exe"):
        cmd = [target]
    else:
        cmd = [sys.executable, target]
    print(f"启动：{' '.join(cmd)}")
    proc = subprocess.Popen(
        cmd,
        cwd=HERE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    hwnd = 0
    for _ in range(40):
        time.sleep(0.5)
        hwnd = find_window("软件抽屉")
        if hwnd:
            break

    ok = True
    if not hwnd:
        print("✗ 没找到「软件抽屉」窗口")
        ok = False
    else:
        time.sleep(1.2)
        info = window_report(hwnd)
        print(f"\n窗口可见 = {info['visible']}")
        print(f"窗口物理矩形 = {info['rect']}")
        print(f"显示器矩形   = {info['monitor']}")
        ok = info["visible"] and info["inside"]
        print(f"\n{'✓' if ok else '✗'} 窗口{'完全落在显示器内' if ok else '仍然跑到屏幕外'}")

        # 3. 截一张窗口所在区域的图作证据
        try:
            from PySide6.QtGui import QGuiApplication
            from PySide6.QtWidgets import QApplication

            app = QApplication.instance() or QApplication(sys.argv)
            screen = QGuiApplication.primaryScreen()
            left, top, right, bottom = info["rect"]
            ratio = screen.devicePixelRatio()
            margin = 24
            shot = screen.grabWindow(
                0,
                int(left) - margin, int(top) - margin,
                int(right - left) + margin * 2, int(bottom - top) + margin * 2,
            )
            out = os.path.join(HERE, "tools", "shots", "10_live_window.png")
            shot.save(out, "PNG")
            print(f"已截图 {out}  ({shot.width()}x{shot.height()}, dpr={ratio:.2f})")
        except Exception as exc:  # pragma: no cover
            print(f"截图失败：{exc}")

    kill_tree(proc)
    print("已结束测试进程（含子进程）")
    return 0 if ok else 1


def kill_tree(proc) -> None:
    """连子进程一起杀。

    打包成单文件 exe 后，PyInstaller 的引导程序会再拉起一个子进程跑真正的程序；
    只 terminate 父进程的话，子进程会继续活着并占住单实例，
    之后启动的程序探测到它就直接退出了，看起来就像"新版本没生效"。
    """
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=12,
        )
    except Exception:
        pass
    try:
        proc.wait(timeout=6)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
