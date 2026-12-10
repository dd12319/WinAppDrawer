#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""软件抽屉 · 启动器 —— run.bat 真正执行的就是这个文件。

它做四件事：

  1. 找出一个已经装好 PySide6 / pywin32 的 Python；
  2. 一个都没有，就在 ``%LOCALAPPDATA%\\WinAppDrawer\\runtime`` 建一个专属运行时、
     把依赖装上（只会发生一次）；
  3. 用 pythonw 把 main.py 拉起来，不留黑窗口；
  4. 全过程写进 ``%APPDATA%\\WinAppDrawer\\launcher.log``。

为什么不把这些逻辑写在 .bat 里
------------------------------
``cmd.exe`` 读 .bat 时，是按**当前代码页**（中文系统是 GBK）去解码字节、
按 CRLF 去判断行尾的。文件只要存成「UTF-8 中文 + LF 换行」，
中文就会被解成乱码、行结构也会错位，整个脚本被拆成一堆无效命令、
执行几条就自己退出 —— 用户看到的现象就是「双击闪退、毫无反应」。

所以 bat 只保留「纯 ASCII + CRLF + goto」的最小骨架，
所有会出错的复杂逻辑都搬到这里，可读、可测、能写日志。

用法::

    python setup_and_run.py            # 后台启动（正常用法）
    python setup_and_run.py --debug    # 前台启动，报错直接显示在窗口里（排错用）
    python setup_and_run.py --check    # 只体检不启动（自动化测试用）
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAIN_PY = HERE / "main.py"
REQUIREMENTS = HERE / "requirements.txt"

PIP_INDEX = "https://pypi.tuna.tsinghua.edu.cn/simple"
FALLBACK_PACKAGES = ["PySide6", "pywin32"]

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200

# 与 main.py 保持一致：这个退出码表示「已经有一个实例在跑了」
EXIT_ALREADY_RUNNING = 3

# 只要能 import 这两样，就认为依赖齐全
PROBE_CODE = (
    "import PySide6, win32com.client, sys;"
    "print('WADOK', PySide6.__version__)"
)

_log_file = None


# --------------------------------------------------------------------- 目录 / 日志
def data_dir() -> Path:
    """程序自己的数据目录（和主程序 app/paths.py 保持一致）。"""
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    path = Path(base) / "WinAppDrawer"
    try:
        path.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return path


def local_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "WinAppDrawer"


def runtime_dir() -> Path:
    """专属 Python 运行时的位置（用户目录，可写，不依赖任何别的环境）。"""
    return local_dir() / "runtime"


def log(message: str) -> None:
    global _log_file
    try:
        if _log_file is None:
            _log_file = data_dir() / "launcher.log"
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(_log_file, "a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] {message}\n")
    except Exception:
        pass


def say(message: str = "") -> None:
    """同时打印到控制台和日志，保证「闪退」时也有据可查。"""
    try:
        print(message, flush=True)
    except Exception:
        try:
            safe = message.encode("ascii", "replace").decode("ascii")
            sys.stdout.write(safe + "\n")
            sys.stdout.flush()
        except Exception:
            pass
    log(message)


# --------------------------------------------------------------------- 进程工具
def run_capture(cmd, timeout=40):
    """跑一个命令并抓输出，返回 (退出码, stdout, stderr)。"""
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return (
            proc.returncode,
            (proc.stdout or b"").decode("utf-8", "replace").strip(),
            (proc.stderr or b"").decode("utf-8", "replace").strip(),
        )
    except subprocess.TimeoutExpired:
        return -1, "", "命令超时"
    except Exception as exc:  # 文件被删、权限不足等
        return -1, "", str(exc)


def is_store_alias(path) -> bool:
    """排除 Microsoft Store 那个「假 python」——执行它会弹应用商店。"""
    return "windowsapps" in str(path).lower()


def probe(python_exe):
    """这个解释器能跑起来吗？返回 (依赖齐全?, 说明文字)。"""
    if not python_exe:
        return False, ""
    exe = Path(python_exe)
    if not exe.is_file():
        return False, "文件不存在"
    code, out, err = run_capture([str(exe), "-c", PROBE_CODE], timeout=60)
    if code == 0 and out.startswith("WADOK"):
        return True, out.replace("WADOK", "").strip()
    lines = [ln for ln in (err or out).splitlines() if ln.strip()]
    return False, (lines[-1][:140] if lines else "无输出")


def py_launcher_target():
    """问 py 启动器：3.x 的真实解释器在哪。

    ``py`` 是官方启动器，能绕开 PATH 里各种同名的假 python。
    """
    for name in ("py.exe", "py"):
        which = shutil.which(name)
        if not which:
            continue
        code, out, _err = run_capture(
            [which, "-3", "-c", "import sys; print(sys.executable)"], timeout=30
        )
        if code == 0 and out and Path(out.strip()).is_file():
            return out.strip()
    return None


def candidates():
    """按「越可能直接能用」的顺序列出候选解释器。"""
    found = []
    seen = set()

    def add(path):
        if not path:
            return
        try:
            item = Path(path)
        except Exception:
            return
        key = str(item).lower()
        if key in seen or not item.is_file():
            return
        seen.add(key)
        found.append(item)

    # 1) 自己建在用户目录下的专属运行时 —— 最稳，且不依赖任何别的环境
    add(runtime_dir() / "Scripts" / "python.exe")
    # 2) 开发工作区里那个已经装好依赖的环境（有就直接用，省一次安装）
    add(
        r"C:\ProgramData\WorkBuddy\chromium-env\1ig6u85\.workbuddy\binaries"
        r"\python\envs\default\Scripts\python.exe"
    )
    # 3) py 启动器指向的真实解释器
    add(py_launcher_target())
    # 4) 当前这个解释器本身
    add(sys.executable)
    # 5) PATH 上的 python（跳过商店假货）
    for name in ("python.exe", "python3.exe"):
        which = shutil.which(name)
        if which and not is_store_alias(which):
            add(which)
    # 6) 常见安装位置
    local = os.environ.get("LOCALAPPDATA") or ""
    roots = [
        Path(local) / "Programs" / "Python",
        Path("C:/"),
        Path("C:/Program Files"),
        Path("C:/Program Files (x86)"),
    ]
    for root in roots:
        for version in ("314", "313", "312", "311", "310"):
            add(root / f"Python{version}" / "python.exe")
            add(root / version / "python.exe")
    return found


def resolve():
    """找一个依赖齐全的解释器。

    返回 ``(可用的解释器 or None, 能拿来建环境的解释器 or None, 版本说明)``。
    """
    fallback = None
    for cand in candidates():
        if is_store_alias(cand):
            continue
        ok, detail = probe(cand)
        if ok:
            return cand, cand, detail
        log(f"候选不可用：{cand} -> {detail}")
        if fallback is None:
            fallback = cand
    return None, fallback, ""


# --------------------------------------------------------------------- 装环境
def bootstrap(base_python: Path):
    """在用户目录建一个专属运行时并装好依赖。成功返回它的 python.exe。"""
    target = runtime_dir()
    venv_python = target / "Scripts" / "python.exe"

    say("")
    say("  ------------------------------------------------------------")
    say("   首次运行：需要先准备一个运行环境（只做这一次）")
    say("   会下载 PySide6 等组件，网络顺畅时大约 1 分钟")
    say("  ------------------------------------------------------------")
    say("")

    if not venv_python.is_file():
        say("[1/2] 正在创建独立运行环境 ...")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            say(f"      [X] 无法创建目录 {target.parent}：{exc}")
            return None
        code, out, err = run_capture(
            [str(base_python), "-m", "venv", str(target)], timeout=600
        )
        if code != 0 or not venv_python.is_file():
            say(f"      [X] 创建失败（代码 {code}）：{(err or out)[:300]}")
            return None
        say(f"      完成 -> {target}")
    else:
        say(f"[1/2] 已有运行环境 -> {target}")

    say("[2/2] 正在安装依赖（PySide6 / pywin32）...")
    cmd = [
        str(venv_python), "-m", "pip", "install",
        "--disable-pip-version-check",
        "--timeout", "30",
        "--retries", "3",
        "-i", PIP_INDEX,
    ]
    if REQUIREMENTS.is_file():
        cmd += ["-r", str(REQUIREMENTS)]
    else:
        cmd += FALLBACK_PACKAGES
    say(f"      命令：{' '.join(cmd)}")
    try:
        # 直接继承控制台，让用户能看到 pip 的下载进度
        code = subprocess.call(cmd)
    except Exception as exc:
        say(f"      [X] 无法运行 pip：{exc}")
        return None
    if code != 0:
        say(f"      [X] pip 安装失败（退出码 {code}）。")
        say("          可以手动在本目录执行：")
        say(f'          "{venv_python}" -m pip install -r requirements.txt -i {PIP_INDEX}')
        return None

    ok, detail = probe(venv_python)
    if not ok:
        say(f"      [X] 装完后依赖仍然不可用：{detail}")
        return None
    say(f"      完成，PySide6 {detail}")
    return venv_python


# --------------------------------------------------------------------- 启动
def launch(python_exe: Path, extra_args=()):
    """后台把主程序拉起来。返回 None 表示还活着，否则返回它的退出码。"""
    pythonw = python_exe.with_name("pythonw.exe")
    runner = pythonw if pythonw.is_file() else python_exe
    cmd = [str(runner), str(MAIN_PY)] + list(extra_args)
    proc = subprocess.Popen(
        cmd,
        cwd=str(HERE),
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )
    log(f"已拉起 {' '.join(cmd)} (pid={proc.pid})")
    time.sleep(3.0)
    return proc.poll()


def run_foreground(python_exe: Path, extra_args=()) -> int:
    """前台运行，报错会直接打在控制台上——排查问题用。"""
    say("[调试模式] 前台运行，任何报错都会显示在下面。")
    say("")
    cmd = [str(python_exe), str(MAIN_PY)] + list(extra_args)
    try:
        return subprocess.call(cmd, cwd=str(HERE))
    except Exception as exc:
        say(f"[X] 无法启动：{exc}")
        return 1


# --------------------------------------------------------------------- 主流程
def main() -> int:
    argv = sys.argv[1:]
    check_only = "--check" in argv
    debug = "--debug" in argv

    say("=" * 56)
    say("  软件抽屉 · 启动器")
    say("=" * 56)
    log("=== 启动器开始 ===")
    log(f"脚本位置：{HERE}")
    log(f"入口解释器：{sys.executable}  Python {sys.version.split()[0]}")

    if not MAIN_PY.is_file():
        say(f"[X] 找不到主程序：{MAIN_PY}")
        say("    请确认 main.py 与本文件在同一个目录。")
        return 1

    if sys.version_info < (3, 8):
        say(f"[X] 入口 Python 版本太低（{sys.version.split()[0]}），需要 3.8 以上。")
        return 2

    ready, fallback, detail = resolve()

    if ready is None:
        if fallback is None:
            say("")
            say("[X] 这台电脑上没找到可用的 Python。")
            say("    请先安装 Python 3.10 或更新版本：https://www.python.org/downloads/")
            say('    安装时记得勾选 "Add python.exe to PATH"。')
            return 2
        say("")
        say(f"  找到 Python：{fallback}")
        say("  但它还缺运行依赖，现在自动准备（只需一次）。")
        ready = bootstrap(fallback)
        if ready is None:
            say("")
            say("[X] 运行环境准备失败。")
            say(f"    把上面这段信息发给我即可（完整记录：{data_dir() / 'launcher.log'}）。")
            return 2

    say(f"运行环境：{ready}")
    say(f"依赖版本：PySide6 {detail}")

    if check_only:
        say("[OK] 体检通过：依赖齐全，可以启动。")
        return 0

    # 其余参数原样透传给主程序（例如自检用的 --exit-after 5）
    passthrough = [a for a in argv if a not in ("--debug", "--check")]

    if debug:
        return run_foreground(ready, passthrough)

    code = launch(ready, passthrough)
    if code is None:
        say("")
        say("[OK] 已启动。")
        say("     窗口在屏幕边缘（抽屉模式的把手）或托盘图标里。")
        return 0

    # 3 秒内就退出了：正常 GUI 程序不会这样
    if code in (0, EXIT_ALREADY_RUNNING):
        say("")
        say("[OK] 软件抽屉本来就在运行，已帮你把窗口叫出来。")
        say("     如果屏幕上还是看不到，看托盘图标，或按 Ctrl+Space。")
        return 0

    say("")
    say(f"[X] 程序启动后立刻退出（退出码 {code}）。")
    say(f"    出错详情：{data_dir() / 'drawer.log'}")
    say("    想看完整报错，请双击 run-debug.bat。")
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception:
        import traceback

        traceback.print_exc()
        log("启动器自身出错：\n" + traceback.format_exc())
        sys.exit(1)
