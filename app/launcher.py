"""启动软件 / 定位文件。

一律走系统 Shell 的「打开」动作，和用户双击桌面图标完全等价，
不注入进程、不修改任何软件。
"""
from __future__ import annotations

import os
import subprocess
import sys

from .winapi import reveal_in_explorer, shell_execute


def launch_shortcut(lnk_path: str) -> bool:
    if not lnk_path or not os.path.isfile(lnk_path):
        return False
    return shell_execute(lnk_path)


def launch_executable(exe_path: str, args: str = "", workdir: str = "") -> bool:
    if not exe_path or not os.path.isfile(exe_path):
        return False
    wd = workdir if workdir and os.path.isdir(workdir) else os.path.dirname(exe_path)
    return shell_execute(exe_path, args, wd)


def launch_file(path: str) -> bool:
    if path and os.path.exists(path):
        return shell_execute(path)
    return False


def open_location(path: str) -> None:
    if not path:
        return
    if not os.path.exists(path):
        parent = os.path.dirname(path)
        if parent and os.path.isdir(parent):
            try:
                os.startfile(parent)  # noqa: S606
                return
            except Exception:
                return
        return
    reveal_in_explorer(path)


def open_url(url: str) -> bool:
    return shell_execute(url)


def run_detached(cmd: list[str]) -> bool:
    try:
        subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
            close_fds=True,
        )
        return True
    except Exception:
        return False


def restart_self() -> bool:
    """重启自己（设置改到需要重启的项目时用）。"""
    if getattr(sys, "frozen", False):
        return run_detached([sys.executable])
    entry = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py"
    )
    return run_detached([sys.executable, entry])
