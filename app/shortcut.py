"""快捷方式(.lnk)的解析、创建与桌面去重。

一律通过 Windows 官方的 WScript.Shell COM 接口操作，
不安装驱动、不改注册表，只在需要时新建/删除自己创建的 lnk。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from .paths import desktop_dirs, drag_cache_dir

try:  # pywin32 在打包后偶尔加载慢，失败时降级
    import pythoncom  # type: ignore
    import win32com.client  # type: ignore

    _HAS_PYWIN32 = True
except Exception:  # pragma: no cover
    _HAS_PYWIN32 = False


def _shell():
    if not _HAS_PYWIN32:
        return None
    try:
        pythoncom.CoInitialize()
    except Exception:
        pass
    try:
        return win32com.client.Dispatch("WScript.Shell")
    except Exception:
        return None


def is_shortcut(path: str) -> bool:
    return str(path).lower().endswith(".lnk")


def resolve_shortcut(lnk_path: str) -> dict[str, str]:
    """读取 .lnk 的目标、参数、工作目录与图标位置。"""
    out = {"target": "", "args": "", "workdir": "", "icon": "", "description": ""}
    shell = _shell()
    if shell is None:
        return out
    try:
        sc = shell.CreateShortCut(os.path.abspath(lnk_path))
        out["target"] = str(sc.TargetPath or "")
        out["args"] = str(sc.Arguments or "")
        out["workdir"] = str(sc.WorkingDirectory or "")
        out["icon"] = str(sc.IconLocation or "")
        out["description"] = str(sc.Description or "")
    except Exception:
        pass
    # 有的快捷方式指向另一个快捷方式，再解开一层
    tgt = out["target"]
    if tgt and is_shortcut(tgt) and os.path.isfile(tgt):
        inner = resolve_shortcut(tgt)
        if inner.get("target"):
            inner["args"] = inner["args"] or out["args"]
            inner["icon"] = inner["icon"] or out["icon"]
            return inner
    return out


def create_shortcut(
    lnk_path: str,
    target: str,
    args: str = "",
    workdir: str = "",
    icon: str = "",
    description: str = "",
) -> bool:
    """在 lnk_path 处创建一个指向 target 的快捷方式。"""
    shell = _shell()
    if shell is None or not target:
        return False
    try:
        os.makedirs(os.path.dirname(os.path.abspath(lnk_path)), exist_ok=True)
        sc = shell.CreateShortCut(os.path.abspath(lnk_path))
        sc.TargetPath = target
        if args:
            sc.Arguments = args
        wd = workdir or os.path.dirname(target)
        if wd and os.path.isdir(wd):
            sc.WorkingDirectory = wd
        if icon:
            sc.IconLocation = icon
        if description:
            sc.Description = description
        sc.save()
        return os.path.isfile(lnk_path)
    except Exception:
        return False


def desktop_shortcut_paths() -> list[Path]:
    out: list[Path] = []
    for d in desktop_dirs():
        try:
            for p in d.iterdir():
                if p.suffix.lower() == ".lnk":
                    out.append(p)
        except OSError:
            continue
    return out


def desktop_targets() -> set[str]:
    """桌面上所有快捷方式指向的真实目标（小写），用于重复判断。"""
    targets: set[str] = set()
    for p in desktop_shortcut_paths():
        info = resolve_shortcut(str(p))
        if info["target"]:
            targets.add(os.path.normcase(os.path.normpath(info["target"])))
    return targets


def _safe_filename(name: str) -> str:
    bad = '<>:"/\\|?*'
    cleaned = "".join("_" if ch in bad else ch for ch in name).strip().strip(".")
    return cleaned or "App"


def create_desktop_shortcut(
    name: str,
    target: str,
    args: str = "",
    workdir: str = "",
    icon: str = "",
    description: str = "",
    skip_if_exists: bool = True,
) -> tuple[bool, str, bool]:
    """在桌面创建快捷方式。

    返回 (是否成功, 文件路径, 是否已存在而跳过)。
    如果桌面已存在指向同一目标的快捷方式，则不重复创建。
    """
    dirs = desktop_dirs()
    if not dirs:
        return (False, "", False)
    dest_dir = dirs[0]
    if skip_if_exists:
        want = os.path.normcase(os.path.normpath(target))
        for p in desktop_shortcut_paths():
            info = resolve_shortcut(str(p))
            if info["target"] and os.path.normcase(
                os.path.normpath(info["target"])
            ) == want:
                return (True, str(p), True)
    base = _safe_filename(name)
    dest = dest_dir / f"{base}.lnk"
    if dest.exists():
        dest = dest_dir / f"{base} (软件抽屉).lnk"
        n = 2
        while dest.exists():
            dest = dest_dir / f"{base} (软件抽屉 {n}).lnk"
            n += 1
    ok = create_shortcut(
        str(dest), target, args, workdir, icon, description or name
    )
    return (ok, str(dest), False)


def dedupe_desktop_shortcuts() -> list[str]:
    """清掉桌面上「指向同一目标」的重复快捷方式，优先保留名称最干净的那个。

    只对「本程序刚拖出造成的新增项」调用；被删除的文件进回收站，可还原。
    返回被移入回收站的文件路径。
    """
    from .winapi import move_to_recycle_bin

    groups: dict[str, list[Path]] = {}
    for p in desktop_shortcut_paths():
        info = resolve_shortcut(str(p))
        if not info["target"]:
            continue
        key = os.path.normcase(os.path.normpath(info["target"]))
        groups.setdefault(key, []).append(p)

    removed: list[str] = []
    for key, items in groups.items():
        if len(items) < 2:
            continue
        def rank(p: Path) -> tuple[int, int]:
            # 名字里带「快捷方式」或括号的排后面；名字短的优先
            penalty = 0
            if "快捷方式" in p.stem:
                penalty += 2
            if "(" in p.stem or ")" in p.stem:
                penalty += 1
            return (penalty, len(p.stem))

        items_sorted = sorted(items, key=rank)
        for extra in items_sorted[1:]:
            # 只清理带「快捷方式」标记的自动生成项，用户自己命名的保留
            if "快捷方式" in extra.stem or "软件抽屉" in extra.stem:
                if move_to_recycle_bin(str(extra)):
                    removed.append(str(extra))
    return removed


def prepare_drag_payload(
    name: str, target: str, args: str = "", workdir: str = "", icon: str = ""
) -> Optional[str]:
    """为「拖出到桌面」准备一个真实存在的 .lnk 作为拖拽载荷。

    放在程序自己的临时目录里，拖到桌面时由资源管理器复制过去。
    """
    if not target:
        return None
    payload = drag_cache_dir() / f"{_safe_filename(name)}.lnk"
    try:
        if payload.exists():
            payload.unlink()
    except OSError:
        pass
    ok = create_shortcut(str(payload), target, args, workdir, icon, name)
    return str(payload) if ok else None
