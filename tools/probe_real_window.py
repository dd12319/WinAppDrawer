#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按「用户真实设置」跑一遍并截图。

为什么需要它：开发时用的数据目录是隔离的，和用户真实那份不一样。
把用户数据库**复制**一份到临时目录、让它当 APPDATA 用，
就能在不碰用户数据的前提下还原「用户双击 run.bat 之后到底会看到什么」。

顺带这也是**唯一一条走完整链路**的端到端验证：
它调的是 `run.bat`（而不是直接跑 main.py），
所以 bat 的换行/编码、启动器挑运行时、主程序启动三件事一起被验证到。

用法::

    python tools/probe_real_window.py            # 走 run.bat
    python tools/probe_real_window.py --source   # 直接跑 main.py（跳过 bat）
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SHOTS = HERE / "shots"


def real_data_dir():
    """找到用户真实的数据目录。

    注意：在隔离环境里 ``%USERPROFILE%`` 可能是被重定向过的，
    直接用它拿到的路径里并没有真实数据，所以要再兜底扫一遍 ``C:\\Users\\*``。
    """
    for i, arg in enumerate(sys.argv):
        if arg == "--data" and i + 1 < len(sys.argv):
            return Path(sys.argv[i + 1])

    from_env = Path(os.path.expandvars(r"%USERPROFILE%")) / "AppData" / "Roaming" / "WinAppDrawer"
    if (from_env / "drawer.db").is_file():
        return from_env

    users = Path("C:/Users")
    if users.is_dir():
        found = [
            p for p in sorted(users.glob("*/AppData/Roaming/WinAppDrawer"))
            if (p / "drawer.db").is_file()
        ]
        if found:
            return found[0]
    return None


def prepare(tmp: Path) -> Path:
    """把真实数据目录复制一份到 tmp 下，返回它当 APPDATA 用。"""
    work = tmp / "WinAppDrawer"
    work.mkdir(parents=True, exist_ok=True)
    real = real_data_dir()
    if real is None:
        print("  没找到用户真实数据目录 —— 这次按「全新用户」跑")
        print("  （想指定的话加：--data \"C:\\Users\\...\\AppData\\Roaming\\WinAppDrawer\"）")
        return tmp
    print(f"  真实数据目录：{real}")
    for name in ("drawer.db", "drawer.db-wal", "drawer.db-shm"):
        src = real / name
        if src.is_file():
            shutil.copy2(src, work / name)
    src_icons = real / "icons"
    if src_icons.is_dir():
        shutil.copytree(src_icons, work / "icons", dirs_exist_ok=True)
    print(f"  已复制到临时目录：{work}")
    return tmp


def shoot(path: Path, rect) -> None:
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    x, y, w, h = rect
    margin = 26
    shot = QGuiApplication.primaryScreen().grabWindow(
        0, x - margin, max(0, y - margin), w + margin * 2, h + margin * 2
    )
    SHOTS.mkdir(parents=True, exist_ok=True)
    shot.save(str(path), "PNG")
    print(f"  已截图 {path}  ({shot.width()}x{shot.height()})")


def main() -> int:
    use_source = "--source" in sys.argv

    tmp = Path(tempfile.mkdtemp(prefix="wad_realsim_"))
    env = dict(os.environ)
    env["APPDATA"] = str(prepare(tmp))
    env["WAD_DIAG"] = "1"
    env["WAD_IGNORE_INSTANCE"] = "1"      # 别被用户自己开着的实例挡住

    diag_path = Path(env["APPDATA"]) / "WinAppDrawer" / "diag.json"
    if diag_path.exists():
        diag_path.unlink()

    if use_source:
        target = [sys.executable, str(ROOT / "main.py")]
        print(f"启动（源码）：{' '.join(target)}")
        proc = subprocess.Popen(target, cwd=str(ROOT), env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        child_pid = proc.pid
    else:
        target = ["cmd", "/c", str(ROOT / "run.bat")]
        print(f"启动（走 run.bat 真实链路）：{' '.join(target)}")
        done = subprocess.run(target, cwd=str(ROOT), env=env,
                              capture_output=True, timeout=200)
        print(f"  run.bat 退出码 = {done.returncode}")
        text = done.stdout.decode("gbk", "replace").strip()
        for line in text.splitlines():
            print(f"    | {line}")
        if done.returncode != 0:
            print("  [X] run.bat 没有正常结束")
            return 1
        child_pid = None

    print("\n等待程序自报状态 ...")
    diag = None
    for _ in range(30):
        time.sleep(1)
        if diag_path.is_file():
            import json

            diag = json.loads(diag_path.read_text(encoding="utf-8"))
            break
    if diag is None:
        print("[X] 没等到 diag.json，主程序可能没起来")
        log = Path(env["APPDATA"]) / "WinAppDrawer" / "launcher.log"
        if log.is_file():
            print(log.read_text(encoding="utf-8")[-1500:])
        return 1

    import json

    print("  程序自报：")
    for key in ("pid", "drawer_mode", "dock_side", "tab_width", "expanded",
                "visible", "geom", "tab_screen", "win_id"):
        print(f"    {key:12} = {diag.get(key)}")

    pid = diag.get("pid") or child_pid

    # ---- 截图：抽屉模式截把手那一小块，普通模式截整个窗口
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    screen = QGuiApplication.primaryScreen()
    avail = screen.availableGeometry()
    print(f"  屏幕可用区域（逻辑）：{avail.getRect()}")
    print(f"  缩放倍率：{screen.devicePixelRatio()}")

    if diag.get("drawer_mode") and not diag.get("expanded"):
        tx, ty, tw, th = diag["tab_screen"]
        shoot(SHOTS / "13_real_collapsed.png",
              (avail.left(), ty - 46, 120 + tw, th + 92))
    else:
        gx, gy, gw, gh = diag["geom"]
        shoot(SHOTS / "13_real_window.png", (gx, gy, gw, gh))

    # ---- 收尾
    if pid:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(f"  已结束进程 {pid}")
    shutil.rmtree(tmp, ignore_errors=True)
    print("  临时数据目录已清理")
    return 0


if __name__ == "__main__":
    sys.exit(main())
