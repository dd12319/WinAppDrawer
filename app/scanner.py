"""软件扫描：只走「开始菜单 + 桌面快捷方式 + 用户手动添加」三条正路。

绝不递归遍历整个硬盘 —— 那样只会捞回一堆系统 exe、缓存和游戏资源。
从源头保证找到的是「用户真正可以启动的软件」。

过滤分四道闸：
1. 名称闸：卸载器 / 帮助文档 / 安装器 / 官网链接等一律不算软件
2. 通用名闸：「设置」「帮助」这种脱离产品就没有意义的条目
3. 目标闸：指向 .url / .html / .pdf / 图片视频的，是文档不是软件
4. 分组闸：Windows「管理工具」里的控制台插件默认不收（可开关）
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import shortcut
from .db import (
    DOC_GROUP_OTHER, DOC_GROUP_PDF, DOC_GROUP_PPT, DOC_GROUP_SPREADSHEET,
    DOC_GROUP_TEXT, DOC_GROUP_WORD, LAYER_DOCS, LAYER_FOLDERS,
)
from .paths import desktop_dirs, start_menu_dirs
from .winapi import file_version_info

# ---------------------------------------------------------------- 规则表
# 1. 名称闸：名称里出现这些词，基本不是「用户要启动的软件」
_EXCLUDE_NAME_PARTS = (
    "uninstall", "卸载", "反安装", "unins", "移除程序", "remove program",
    "帮助", "help", "readme", "read me", "说明", "使用手册", "用户手册",
    "官网", "官方网站", "官方论坛", "官方商城", "在线客服", "用户反馈",
    "website", "主页", "homepage", "licence", "license", "许可",
    "changelog", "更新日志", "release note", "what's new", "更新说明",
    "repair", "修复", "modify", "更改", "change program",
    "setup", "安装程序", "安装向导", "install shield", "installshield",
    "redistributable", "redist", "visual c++", "vc_redist", "vcredist",
    "update for", "hotfix", "service pack", "补丁", "patch for",
    ".net framework", "dotnet", "文档", "documentation", "dokumentation",
    "手册", "manual", "tutorial", "教程", "示例", "sample", "demo app",
    "sdk tools", "about", "关于", "feedback", "反馈", "activate", "激活",
    "support tool", "诊断", "diagnose", "crash", "崩溃报告", "error report",
    "维护", "maintenance", "清理工具", "工具箱文档",
    "command line tool", "命令行工具", "console", "调试",
    "皮肤下载", "皮肤盒子", "皮肤中心", "皮肤商城", "皮肤管理器",
    "打字入门", "细胞词库", "在线升级", "检查更新",
)

# 2. 通用名闸：脱离具体产品就没意义的条目（搜狗输入法的「设置」之类）
_EXCLUDE_GENERIC_NAMES = frozenset(
    {
        "设置", "setting", "settings", "配置", "选项", "参数", "首选项",
        "帮助", "help", "关于", "about", "更新", "升级", "卸载", "uninstall",
        "退出", "exit", "关闭", "close", "首页", "主页", "登录", "注册",
        "反馈", "意见反馈", "更多", "其他", "misc", "other", "readme",
        "垃圾清理", "弹窗拦截", "开机加速", "优化加速", "软件管家",
        "驱动管理", "网络修复", "系统修复", "文件粉碎", "隐私清理",
        "设置向导", "配置向导", "首次运行", "新手引导", "引导程序",
    }
)

# 3. 目标闸：目标是这些类型的文件 → 是文档/素材，不是可启动的软件
_EXCLUDE_TARGET_EXT = frozenset(
    {
        ".url", ".html", ".htm", ".mht", ".chm", ".hlp",
        ".txt", ".md", ".pdf", ".rtf", ".doc", ".docx",
        ".xls", ".xlsx", ".ppt", ".pptx", ".csv",
        ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".ico", ".svg",
        ".mp3", ".wav", ".flac", ".mp4", ".avi", ".mkv", ".mov",
        ".log", ".ini", ".cfg", ".xml", ".json", ".zip", ".rar", ".7z",
    }
)

# 4. 分组闸：Windows 自带的控制台插件（事件查看器、磁盘管理…）
_EXCLUDE_GROUPS = frozenset(
    {
        "administrative tools", "windows administrative tools",
        "windows 管理工具", "管理工具", "windows tools", "windows 工具",
    }
)

# 目标是这些目录里的东西，一律不算「用户软件」
_EXCLUDE_DIR_PARTS = (
    "\\windows\\temp", "\\temp\\", "\\tmp\\", "\\$recycle.bin",
    "\\softwaredistribution\\", "\\node_modules\\",
    "\\appdata\\local\\temp",
)

_SPLIT_RE = re.compile(r"[\\/]+")


@dataclass
class DiscoveredApp:
    name: str
    target: str
    lnk_path: str = ""
    args: str = ""
    workdir: str = ""
    icon_source: str = ""
    company: str = ""
    description: str = ""
    source: str = "startmenu"
    group: str = ""

    @property
    def launch_path(self) -> str:
        return self.lnk_path or self.target

    def dedupe_key(self) -> str:
        # 目标相同但启动参数不同的（比如 Steam 本体和 steam -applaunch 的游戏）
        # 是两个软件，去重键必须把参数带上，否则会互相覆盖。
        base = os.path.normcase(os.path.normpath(self.target or self.lnk_path))
        return f"{base}|{self.args.strip()}" if self.args.strip() else base


# ------------------------------------------------------------------ 工具函数
def _clean_name(raw: str) -> str:
    name = raw.strip()
    if name.lower().endswith(".lnk"):
        name = name[:-4]
    for suffix in (" - 快捷方式", " - Shortcut", "（快捷方式）", " (快捷方式)"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    return name.strip()


def _is_excluded_name(name: str) -> bool:
    low = name.lower().strip()
    if not low:
        return True
    if low.startswith(("http", "www.", "ftp")):
        return True
    if low.endswith(".url"):
        return True
    if low in _EXCLUDE_GENERIC_NAMES:
        return True
    return any(part in low for part in _EXCLUDE_NAME_PARTS)


def _is_excluded_target(target: str) -> bool:
    if not target:
        return False
    low = os.path.normcase(target)
    if any(part in low for part in _EXCLUDE_DIR_PARTS):
        return True
    ext = os.path.splitext(low)[1]
    return ext in _EXCLUDE_TARGET_EXT


def _in_excluded_group(rel_dir: str) -> bool:
    if not rel_dir or rel_dir in (".", ""):
        return False
    for comp in _SPLIT_RE.split(rel_dir):
        if comp.strip().lower() in _EXCLUDE_GROUPS:
            return True
    return False


def _icon_source_from(info: dict[str, str], target: str) -> str:
    """决定从哪里取图标：优先快捷方式里显式指定的图标。"""
    icon = (info.get("icon") or "").strip()
    if icon:
        path = icon.split(",")[0].strip().strip('"')
        if path and os.path.isfile(path):
            return path
    if target and os.path.isfile(target):
        return target
    return ""


def make_discovered(
    target_or_lnk: str,
    source: str = "manual",
    group: str = "",
) -> DiscoveredApp | None:
    """把一个 .lnk / .exe 路径解析成待入库的软件条目。不合法则返回 None。"""
    p = os.path.abspath(target_or_lnk)
    if not os.path.exists(p):
        return None
    low = p.lower()

    if low.endswith(".lnk"):
        info = shortcut.resolve_shortcut(p)
        target = info.get("target", "")
        args = info.get("args", "")
        workdir = info.get("workdir", "")
        description = info.get("description", "")
        if not target:
            return None
        if _is_excluded_target(target):
            return None
        name = _clean_name(Path(p).stem) or _clean_name(Path(target).stem)
        if _is_excluded_name(name):
            return None
        icon_source = _icon_source_from(info, target)
    elif low.endswith((".exe", ".com", ".bat", ".cmd")):
        target = p
        args = ""
        workdir = os.path.dirname(p)
        description = ""
        name = _clean_name(Path(p).stem)
        if _is_excluded_name(name):
            return None
        icon_source = p
    else:
        return None

    ver = file_version_info(target) if target.lower().endswith(".exe") else {}
    desc = ver.get("description", "") or description
    return DiscoveredApp(
        name=name,
        target=target,
        lnk_path=p if low.endswith(".lnk") else "",
        args=args,
        workdir=workdir,
        icon_source=icon_source or target,
        company=ver.get("company", ""),
        description=desc,
        source=source,
        group=group,
    )


# ------------------------------------------------------------------ 扫描入口
def _iter_start_menu_lnks(include_admin_tools: bool):
    for root in start_menu_dirs():
        try:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [
                    d for d in dirnames
                    if not d.startswith(".") and "uninstall" not in d.lower()
                ]
                rel = os.path.relpath(dirpath, root)
                if not include_admin_tools and _in_excluded_group(rel):
                    continue
                group = "" if rel == "." else _SPLIT_RE.split(rel)[0]
                for fn in filenames:
                    if fn.lower().endswith(".lnk"):
                        yield Path(dirpath) / fn, "startmenu", group
        except OSError:
            continue


def scan_start_menu(include_admin_tools: bool = False) -> list[DiscoveredApp]:
    found: list[DiscoveredApp] = []
    for path, source, group in _iter_start_menu_lnks(include_admin_tools):
        item = make_discovered(str(path), source, group)
        if item:
            found.append(item)
    return found


def scan_desktop() -> list[DiscoveredApp]:
    found: list[DiscoveredApp] = []
    for root in desktop_dirs():
        try:
            entries = list(root.iterdir())
        except OSError:
            continue
        for entry in entries:
            low = entry.name.lower()
            if not low.endswith((".lnk", ".exe")):
                continue
            item = make_discovered(str(entry), "desktop")
            if item:
                found.append(item)
    return found


def _quality(item: DiscoveredApp) -> tuple[int, int, int]:
    """同名不同来源时，谁更适合当代表条目。"""
    source_rank = {"startmenu": 0, "desktop": 1, "manual": 2}.get(item.source, 3)
    has_lnk = 0 if item.lnk_path else 1        # 有快捷方式的优先（能带图标和参数）
    return (source_rank, has_lnk, len(item.name))


def scan_installed(include_admin_tools: bool = False) -> list[DiscoveredApp]:
    """扫描开始菜单与桌面，按真实目标去重，返回最终软件列表。"""
    merged: dict[str, DiscoveredApp] = {}
    items = scan_start_menu(include_admin_tools) + scan_desktop()
    for item in items:
        key = item.dedupe_key()
        if not key:
            continue
        old = merged.get(key)
        if old is None or _quality(item) < _quality(old):
            merged[key] = item
    return sorted(merged.values(), key=lambda a: a.name.lower())


def scan_paths(paths: list[str]) -> list[DiscoveredApp]:
    """拖入 / 手动添加时用：把一批文件路径变成软件条目。"""
    out: list[DiscoveredApp] = []
    for p in paths:
        if os.path.isdir(p):
            # 拖进来一个文件夹，就把里面第一层的快捷方式都收下
            try:
                for entry in Path(p).iterdir():
                    if entry.name.lower().endswith((".lnk", ".exe")):
                        item = make_discovered(str(entry), "manual")
                        if item:
                            out.append(item)
            except OSError:
                continue
            continue
        item = make_discovered(p, "manual")
        if item:
            out.append(item)
    return out


# ------------------------------------------------------------- 桌面文档 & 文件夹扫描
_APP_EXEC_EXT = frozenset({".exe", ".com", ".bat", ".cmd", ".msi", ".scr", ".cpl"})

_DOC_GROUP_MAP: dict[str, str] = {}
for _grp, _exts in (
    (DOC_GROUP_SPREADSHEET, (".xls", ".xlsx", ".xlsm", ".xlsb", ".csv", ".et", ".ods", ".tsv")),
    (DOC_GROUP_WORD, (".doc", ".docx", ".docm", ".wps", ".rtf", ".odt", ".pages")),
    (
        DOC_GROUP_TEXT,
        (
            ".txt", ".md", ".markdown", ".log", ".ini", ".cfg", ".conf",
            ".json", ".yaml", ".yml", ".xml", ".sql", ".py", ".js", ".ts",
            ".html", ".htm", ".css",
        ),
    ),
    (DOC_GROUP_PDF, (".pdf", ".epub", ".caj", ".xps")),
    (DOC_GROUP_PPT, (".ppt", ".pptx", ".pptm", ".dps", ".odp", ".key")),
):
    for _e in _exts:
        _DOC_GROUP_MAP[_e] = _grp

_DESKTOP_NOISE_NAMES = frozenset({"desktop.ini", "thumbs.db", ".ds_store", "$recycle.bin"})
_DESKTOP_NOISE_EXT = frozenset({".tmp", ".crdownload", ".part", ".download"})


def classify_doc_group(path_or_ext: str) -> str:
    """按扩展名把文档归入「表格 / 文档 / 记事本 / PDF / 演示 / 其他」。"""
    if not path_or_ext:
        return DOC_GROUP_OTHER
    ext = path_or_ext.lower()
    if not ext.startswith("."):
        ext = os.path.splitext(ext)[1].lower()
    return _DOC_GROUP_MAP.get(ext, DOC_GROUP_OTHER)


def _is_desktop_noise(name: str) -> bool:
    low = name.lower().strip()
    if not low or low in _DESKTOP_NOISE_NAMES:
        return True
    if low.startswith("~$") or low.startswith("."):
        return True
    return os.path.splitext(low)[1] in _DESKTOP_NOISE_EXT


@dataclass
class DiscoveredItem:
    """扫描到的文档或文件夹条目。"""

    layer: str
    name: str
    path: str
    ext: str = ""
    doc_group: str = DOC_GROUP_OTHER
    file_size: int = 0
    mtime: float = 0.0
    source: str = "desktop"

    def dedupe_key(self) -> str:
        return os.path.normcase(os.path.normpath(self.path))


def _stat_safe(path: str) -> tuple[int, float]:
    try:
        st = os.stat(path)
        return int(st.st_size), float(st.st_mtime)
    except OSError:
        return 0, 0.0


def make_discovered_item(
    raw_path: str,
    source: str = "manual",
    force_layer: str | None = None,
) -> DiscoveredItem | None:
    """把一个文档文件或文件夹路径（含指向它们的 .lnk）解析为 DiscoveredItem。"""
    if not raw_path:
        return None
    p = os.path.abspath(raw_path)
    if not os.path.exists(p):
        return None

    display_name = ""
    target = p
    if p.lower().endswith(".lnk"):
        info = shortcut.resolve_shortcut(p)
        resolved = info.get("target", "")
        if not resolved or not os.path.exists(resolved):
            return None
        display_name = _clean_name(Path(p).stem)
        target = os.path.abspath(resolved)

    if os.path.isdir(target):
        if force_layer == LAYER_DOCS:
            return None
        name = display_name or os.path.basename(target.rstrip("\\/")) or target
        if _is_desktop_noise(name):
            return None
        _, mtime = _stat_safe(target)
        return DiscoveredItem(
            layer=LAYER_FOLDERS,
            name=name,
            path=target,
            ext="",
            doc_group="",
            file_size=0,
            mtime=mtime,
            source=source,
        )

    if force_layer == LAYER_FOLDERS:
        return None

    ext = os.path.splitext(target)[1].lower()
    if ext in _APP_EXEC_EXT:
        return None
    base_name = os.path.basename(target)
    if _is_desktop_noise(base_name):
        return None
    name = display_name or base_name
    size, mtime = _stat_safe(target)
    return DiscoveredItem(
        layer=LAYER_DOCS,
        name=name,
        path=target,
        ext=ext,
        doc_group=classify_doc_group(ext),
        file_size=size,
        mtime=mtime,
        source=source,
    )


def scan_desktop_docs() -> list[DiscoveredItem]:
    """扫描桌面上的文档文件（以及指向文档的桌面快捷方式）。"""
    merged: dict[str, DiscoveredItem] = {}
    for root in desktop_dirs():
        try:
            entries = list(root.iterdir())
        except OSError:
            continue
        for entry in entries:
            if _is_desktop_noise(entry.name) or entry.is_dir():
                continue
            item = make_discovered_item(str(entry), source="desktop", force_layer=LAYER_DOCS)
            if item is None:
                continue
            key = item.dedupe_key()
            if key not in merged:
                merged[key] = item
    return sorted(merged.values(), key=lambda i: (-i.mtime, i.name.lower()))


def scan_desktop_folders() -> list[DiscoveredItem]:
    """扫描桌面上的文件夹（以及指向文件夹的桌面快捷方式）。"""
    merged: dict[str, DiscoveredItem] = {}
    for root in desktop_dirs():
        try:
            entries = list(root.iterdir())
        except OSError:
            continue
        for entry in entries:
            if _is_desktop_noise(entry.name):
                continue
            if not entry.is_dir() and entry.suffix.lower() != ".lnk":
                continue
            item = make_discovered_item(str(entry), source="desktop", force_layer=LAYER_FOLDERS)
            if item is None:
                continue
            key = item.dedupe_key()
            if key not in merged:
                merged[key] = item
    return sorted(merged.values(), key=lambda i: (-i.mtime, i.name.lower()))


# ------------------------------------------------------------- 桌面只读盘点
@dataclass
class DesktopReport:
    shortcuts: list[str]
    files: list[str]
    folders: list[str]

    @property
    def shortcut_count(self) -> int:
        return len(self.shortcuts)

    @property
    def file_count(self) -> int:
        return len(self.files)

    @property
    def folder_count(self) -> int:
        return len(self.folders)


def desktop_report() -> DesktopReport:
    """只读统计桌面上有什么。第一版不做任何清理动作。"""
    shortcuts: list[str] = []
    files: list[str] = []
    folders: list[str] = []
    seen: set[str] = set()
    for root in desktop_dirs():
        try:
            entries = list(root.iterdir())
        except OSError:
            continue
        for entry in entries:
            key = os.path.normcase(str(entry))
            if key in seen or entry.name.lower() in ("desktop.ini", "thumbs.db"):
                continue
            seen.add(key)
            if entry.is_dir():
                folders.append(entry.name)
            elif entry.name.lower().endswith(".lnk"):
                shortcuts.append(entry.name)
            else:
                files.append(entry.name)
    return DesktopReport(shortcuts, files, folders)
