"""路径与运行环境。

所有可写数据都放在 %APPDATA%\\WinAppDrawer 下，绝不写入程序目录，
这样打包成单文件 exe 后放到任意位置都能正常工作，也不污染系统。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "WinAppDrawer"
APP_DISPLAY_NAME = "软件抽屉"
APP_VERSION = "2.0.0"


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default) or default


def is_frozen() -> bool:
    """是否运行在 PyInstaller 打包出的 exe 中。"""
    return getattr(sys, "frozen", False)


def resource_dir() -> Path:
    """只读资源目录（打包后为 _MEIPASS）。"""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    base = _env("APPDATA") or str(Path.home())
    d = Path(base) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def icon_cache_dir() -> Path:
    d = data_dir() / "icons"
    d.mkdir(parents=True, exist_ok=True)
    return d


def drag_cache_dir() -> Path:
    """拖出到桌面时使用的临时快捷方式目录。"""
    d = data_dir() / "dragcache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path() -> Path:
    return data_dir() / "drawer.db"


def log_path() -> Path:
    return data_dir() / "drawer.log"


def _known_folder(folder_id: str) -> Path | None:
    """用 Windows SHGetKnownFolderPath 拿真实路径（兼容 OneDrive / 自定义桌面位置）。"""
    try:
        import ctypes
        import uuid

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_ulong),
                ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        u = uuid.UUID(folder_id)
        guid = GUID(
            u.time_low,
            u.time_mid,
            u.time_hi_version,
            (ctypes.c_ubyte * 8)(*u.bytes[8:]),
        )
        p_path = ctypes.c_wchar_p()
        hr = ctypes.windll.shell32.SHGetKnownFolderPath(
            ctypes.byref(guid), 0, None, ctypes.byref(p_path)
        )
        if hr == 0 and p_path.value:
            val = Path(p_path.value)
            ctypes.windll.ole32.CoTaskMemFree(p_path)
            if val.exists():
                return val
    except Exception:
        pass
    return None


def desktop_dirs() -> list[Path]:
    """用户桌面 + 公共桌面（优先读取系统真实 KnownFolder，兼容 OneDrive 与自定义目录）。"""
    out: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path | None) -> None:
        if p is None or not p.exists():
            return
        k = os.path.normcase(os.path.normpath(str(p)))
        if k not in seen:
            seen.add(k)
            out.append(p)

    # FOLDERID_Desktop / FOLDERID_PublicDesktop
    _add(_known_folder("{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}"))
    _add(_known_folder("{C4AA340D-F20F-4863-AFEF-F87EF2E6BA25}"))

    if not out:
        user = _env("USERPROFILE")
        if user:
            _add(Path(user) / "Desktop")
        public = _env("PUBLIC")
        if public:
            _add(Path(public) / "Desktop")
    return out


def start_menu_dirs() -> list[Path]:
    """当前用户 + 所有用户的开始菜单程序目录。"""
    out: list[Path] = []
    appdata = _env("APPDATA")
    if appdata:
        out.append(Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    programdata = _env("PROGRAMDATA")
    if programdata:
        out.append(Path(programdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    return [p for p in out if p.exists()]
