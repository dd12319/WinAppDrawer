#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把软件抽屉「正式安装」到用户目录，并设置开机自启动。

用法::

    python tools/install.py                  # 安装 + 设置开机启动
    python tools/install.py --no-autostart   # 只安装，不动开机启动

装到哪里、为什么
----------------
常驻工具的启动入口必须经得起「开发环境被清理」。所以正式安装放在
``%LOCALAPPDATA%\\WinAppDrawer``::

    WinAppDrawer\\
      app\\       ← 程序源码（从本项目复制）
      runtime\\   ← 专属 Python 运行时（venv，底座是你自己装的 Python）

自启动注册表写的是 ``runtime\\Scripts\\pythonw.exe + app\\main.py`` ——
静默启动、无黑窗口，且不依赖任何开发环境（WorkBuddy 工作区、沙箱 venv
被清理都不影响）。**用户数据不受影响**：数据库、图标缓存仍在
``%APPDATA%\\WinAppDrawer``，安装版和开发态共用同一份数据。

重复运行就是升级：``app\\`` 会被覆盖，数据和运行时保持不动。
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

CREATE_NO_WINDOW = 0x08000000

# 复制源码时跳过这些东西
SKIP_DIRS = {"dist", "build", "__pycache__", ".workbuddy", "_testdata", "shots"}
SKIP_EXT = (".pyc", ".pyo", ".log")


# --------------------------------------------------------------------- 底座
def pick_base_python():
    """挑一个**路径持久**的解释器当运行时的底座。

    千万别用开发机 / 沙箱里的 python：venv 的 pyvenv.cfg 会记下底座路径，
    底座一没，整个运行时就跟着废了。所以只认用户自己装的 Python。
    """
    local = os.environ.get("LOCALAPPDATA") or ""
    out = []
    # 1) 用户目录下自己装的 Python（最持久）
    # 注意顺序：PySide6 目前没有 3.14 的 wheel，所以 314 排在最后兜底
    for ver in ("313", "312", "311", "310", "314"):
        out.append(Path(local) / "Programs" / "Python" / f"Python{ver}" / "python.exe")
    # 2) py 启动器指向的真实解释器（通常也是用户装的）
    for name in ("py.exe", "py"):
        which = shutil.which(name)
        if which:
            try:
                proc = subprocess.run(
                    [which, "-3", "-c", "import sys; print(sys.executable)"],
                    capture_output=True, timeout=30,
                    creationflags=CREATE_NO_WINDOW,
                )
                if proc.returncode == 0 and proc.stdout:
                    out.append(Path(proc.stdout.decode().strip()))
            except Exception:
                pass
    # 3) PATH 上的 python（排除商店假货和开发机路径）
    which = shutil.which("python.exe") or shutil.which("python")
    if which:
        low = which.lower()
        if "windowsapps" not in low and "workbuddy" not in low:
            out.append(Path(which))

    for cand in out:
        if cand.is_file():
            return cand
    return None


# --------------------------------------------------------------------- 安装
def install_source(dest: Path) -> int:
    """把项目源码复制到 <dest>\\app\\，返回复制的文件数。"""
    target = dest / "app"
    target.mkdir(parents=True, exist_ok=True)

    def ignore(_dir, names):
        skipped = set()
        for n in names:
            low = n.lower()
            if low in SKIP_DIRS:
                skipped.add(n)
            elif low.endswith(SKIP_EXT):
                skipped.add(n)
        return skipped

    shutil.copytree(ROOT, target, ignore=ignore, dirs_exist_ok=True)
    count = sum(1 for _ in target.rglob("*") if _.is_file())
    return count


def ensure_runtime(dest: Path, data_hint: str = "") -> Path:
    """确保 <dest>\\runtime 存在且依赖齐全，返回它的 python.exe。"""
    sys.path.insert(0, str(ROOT))
    import setup_and_run as sar

    runtime = dest / "runtime"
    venv_python = runtime / "Scripts" / "python.exe"
    if venv_python.is_file():
        ok, detail = sar.probe(venv_python)
        if ok:
            print(f"  运行时已就绪：{runtime}   ({detail})")
            return venv_python
        print(f"  运行时存在但依赖不齐（{detail}），重新安装依赖…")
    else:
        base = pick_base_python()
        if base is None:
            print("[X] 没找到可以当运行时底座的 Python。")
            print("    请先安装 Python 3.10+（勾选 Add to PATH），再重新运行本脚本。")
            raise SystemExit(1)
        try:
            ver_proc = subprocess.run(
                [str(base), "-c", "import sys; print(sys.version.split()[0])"],
                capture_output=True, timeout=30, creationflags=CREATE_NO_WINDOW,
            )
            ver = ver_proc.stdout.decode().strip() if ver_proc.returncode == 0 else "?"
        except Exception:
            ver = "?"
        print(f"  运行时底座：{base}   Python {ver}")
        result = sar.bootstrap(base)
        if result is None:
            print("[X] 运行时创建失败，请把上面的输出发给我。")
            raise SystemExit(1)
        # bootstrap 建在它自己的 runtime_dir()；如果和 dest 不一致就挪过来
        sar_runtime = sar.runtime_dir()
        if sar_runtime.resolve() != runtime.resolve():
            if runtime.exists():
                shutil.rmtree(runtime, ignore_errors=True)
            shutil.move(str(sar_runtime), str(runtime))
    ok, detail = sar.probe(venv_python)
    if not ok:
        print(f"[X] 运行时依赖仍不可用：{detail}")
        raise SystemExit(1)
    print(f"  运行时就绪：{runtime}   ({detail})")
    return venv_python


def smoke_test(venv_python: Path, installed_entry: Path) -> bool:
    """用安装版完整启动一次（几秒后自动退出），确认真的能跑。"""
    env = dict(os.environ)
    env["WAD_IGNORE_INSTANCE"] = "1"   # 用户可能正开着开发态实例
    print("  冒烟测试：用安装版启动 8 秒 …")
    try:
        proc = subprocess.run(
            [str(venv_python), str(installed_entry), "--exit-after", "8"],
            capture_output=True, timeout=60,
            env=env, cwd=str(installed_entry.parent),
        )
    except Exception as exc:
        print(f"  [X] 启动失败：{exc}")
        return False
    if proc.returncode == 0:
        print("  冒烟测试通过（正常启动并退出）")
        return True
    err = (proc.stderr or b"").decode("utf-8", "replace").strip()
    print(f"  [X] 退出码 {proc.returncode}")
    if err:
        print("  " + err[-600:].replace("\n", "\n  "))
    return False


# --------------------------------------------------------------------- 主流程
def main() -> int:
    parser = argparse.ArgumentParser(description="正式安装软件抽屉（含开机自启动）")
    parser.add_argument("--no-autostart", action="store_true",
                        help="只安装，不设置开机启动")
    parser.add_argument("--dest", default="",
                        help=r"安装位置，默认 %LOCALAPPDATA%\WinAppDrawer。"
                             r"隔离 / 重定向环境里请显式指定真实路径")
    opts = parser.parse_args()

    dest = (
        Path(opts.dest)
        if opts.dest
        else Path(os.environ.get("LOCALAPPDATA") or "") / "WinAppDrawer"
    )
    if not opts.dest and not os.environ.get("LOCALAPPDATA"):
        print("[X] 拿不到 %LOCALAPPDATA%，请用 --dest 显式指定安装位置。")
        return 1
    print("=" * 56)
    print("  软件抽屉 · 正式安装")
    print("=" * 56)
    print(f"安装位置：{dest}")

    # 1) 运行时
    print("\n[1/4] 检查专属运行时")
    venv_python = ensure_runtime(dest)

    # 2) 源码
    print("\n[2/4] 复制程序文件")
    n = install_source(dest)
    entry = dest / "app" / "main.py"
    if not entry.is_file():
        print(f"[X] 复制后找不到 {entry}")
        return 1
    print(f"  已复制 {n} 个文件 -> {dest / 'app'}")

    # 3) 冒烟测试
    print("\n[3/4] 验证安装版能跑")
    if not smoke_test(venv_python, entry):
        print("[X] 安装版没能启动，先别开机自启。把上面的输出发给我。")
        return 1

    # 4) 开机启动
    if opts.no_autostart:
        print("\n[4/4] 按要求跳过开机启动设置。")
        print("\n安装完成。手动启动：")
        print(f'  "{venv_python.with_name("pythonw.exe")}" "{entry}"')
        return 0

    print("\n[4/4] 设置开机自启动")
    from app.winapi import set_startup   # noqa: SLF001

    # 启动命令显式按 dest 拼，不走 _startup_command() 的自动探测 ——
    # 隔离 / 重定向环境里探测会拿到错路径，写错注册表就白装了。
    pythonw = dest / "runtime" / "Scripts" / "pythonw.exe"
    if not (pythonw.is_file() and entry.is_file()):
        print(f"[X] 安装文件不完整（pythonw={pythonw.is_file()}，entry={entry.is_file()}），"
              "无法设置开机启动。")
        return 1
    command = f'"{pythonw}" "{entry}"'

    if not set_startup(True, command=command):
        print("[X] 写注册表失败（很少见）。可以稍后在抽屉设置里再勾一次。")
        return 1
    print(r"  注册表 HKCU\Software\Microsoft\Windows\CurrentVersion\Run")
    print(f"  启动命令：{command}")

    print("\n[OK] 安装完成。下次开机它会在屏幕边上安静地出现（抽屉模式是收起状态）。")
    print("   想取消开机启动：抽屉 → 设置 → 窗口行为 → 取消勾选「开机启动」。")
    print("   以后程序有更新，重新运行一次本脚本即可（覆盖 app，数据和运行时不动）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
