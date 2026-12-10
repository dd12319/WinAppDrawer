"""Windows 原生能力封装（ctypes），全部失败可降级，不影响主流程。"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
from typing import Optional

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)


# ============================================================ 窗口毛玻璃
class ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_uint),
        ("AnimationId", ctypes.c_int),
    ]


class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.POINTER(ctypes.c_int)),
        ("SizeOfData", ctypes.c_size_t),
    ]


ACCENT_DISABLED = 0
ACCENT_ENABLE_BLURBEHIND = 3
ACCENT_ENABLE_ACRYLICBLURBEHIND = 4
WCA_ACCENT_POLICY = 19


def _set_composition(hwnd: int, state: int, tint_abgr: int = 0) -> bool:
    """通过 SetWindowCompositionAttribute 打开 DWM 模糊/亚克力。"""
    try:
        set_attr = user32.SetWindowCompositionAttribute
    except AttributeError:
        return False
    accent = ACCENT_POLICY()
    accent.AccentState = state
    accent.AccentFlags = 0x20 | 0x40 | 0x80 | 0x100  # 四边都画
    accent.GradientColor = tint_abgr
    data = WINDOWCOMPOSITIONATTRIBDATA()
    data.Attribute = WCA_ACCENT_POLICY
    data.SizeOfData = ctypes.sizeof(accent)
    data.Data = ctypes.cast(ctypes.pointer(accent), ctypes.POINTER(ctypes.c_int))
    try:
        return bool(set_attr(hwnd, ctypes.byref(data)))
    except Exception:
        return False


def enable_blur(hwnd: int, enabled: bool, tint_rgb: tuple[int, int, int] = (24, 24, 28),
                tint_alpha: int = 40, acrylic: bool = False) -> bool:
    """开启/关闭窗口毛玻璃。tint_alpha 为 0-255 的额外着色不透明度。"""
    if not enabled:
        return _set_composition(hwnd, ACCENT_DISABLED)
    r, g, b = tint_rgb
    abgr = (int(tint_alpha) << 24) | (b << 16) | (g << 8) | r
    state = ACCENT_ENABLE_ACRYLICBLURBEHIND if acrylic else ACCENT_ENABLE_BLURBEHIND
    ok = _set_composition(hwnd, state, abgr)
    if not ok and acrylic:
        ok = _set_composition(hwnd, ACCENT_ENABLE_BLURBEHIND, abgr)
    return ok


# ============================================================ 窗口/光标
def cursor_pos() -> tuple[int, int]:
    """鼠标位置（**物理像素**）。

    ⚠️ 不要拿它去和 Qt 的坐标比。窗口定位/贴边判定一律用 `QCursor.pos()`（逻辑像素），
    两者在 150% 缩放下差 1.5 倍，混用会把窗口丢到屏幕外面。
    这里只留给纯 Win32 场景使用。
    """
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def get_class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value or ""


def get_window_title(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 2)
    user32.GetWindowTextW(hwnd, buf, n + 2)
    return buf.value or ""


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return (0, 0, 0, 0)
    return (r.left, r.top, r.right, r.bottom)


def work_area_for_window(hwnd: int) -> tuple[int, int, int, int]:
    """返回该窗口所在显示器的**工作区**（已扣除任务栏）。

    ⚠️ 返回的是**物理像素**，只在纯 Win32 比较中使用。
    Qt 侧（窗口定位、贴边唤出、可见性判断）请用
    `app.ui.drawer.logical_available_geometry()`，否则缩放屏上会算错。
    """
    MONITOR_DEFAULTTONEAREST = 2

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wt.DWORD),
            ("rcMonitor", wt.RECT),
            ("rcWork", wt.RECT),
            ("dwFlags", wt.DWORD),
        ]

    mon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if mon and user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        r = mi.rcWork
        return (r.left, r.top, r.right, r.bottom)
    return (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))


def monitor_rect_for_window(hwnd: int) -> tuple[int, int, int, int]:
    MONITOR_DEFAULTTONEAREST = 2

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wt.DWORD),
            ("rcMonitor", wt.RECT),
            ("rcWork", wt.RECT),
            ("dwFlags", wt.DWORD),
        ]

    mon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if mon and user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        r = mi.rcMonitor
        return (r.left, r.top, r.right, r.bottom)
    return (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))


SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                 "Windows.UI.Core.CoreWindow", "ApplicationManager_DesktopShellWindow"}


def foreground_is_fullscreen(exclude_hwnds: tuple[int, ...] = ()) -> bool:
    """前台窗口是否真的全屏（游戏 / PPT / 视频 / 全屏浏览器），用于自动隐藏悬浮窗。

    注意：**最大化窗口不算全屏**。任务栏设成自动隐藏时，最大化窗口的矩形和显示器
    矩形完全重合；如果只比矩形，用户一开浏览器就会被误判成"全屏"，
    悬浮窗刚露头就被收走 —— 这是最容易误伤人的一种情况。
    """
    hwnd = user32.GetForegroundWindow()
    if not hwnd or hwnd in exclude_hwnds:
        return False
    if get_class_name(hwnd) in SHELL_CLASSES:
        return False
    if user32.IsIconic(hwnd):
        return False
    # 最大化（含贴边缩放后被最大化）一律不算全屏
    if user32.IsZoomed(hwnd):
        return False
    left, top, right, bottom = window_rect(hwnd)
    if right - left <= 0 or bottom - top <= 0:
        return False
    ml, mt, mr, mb = monitor_rect_for_window(hwnd)
    # 允许 2px 容差（部分程序会有 1px 描边）
    tol = 2
    return (
        left <= ml + tol and top <= mt + tol
        and right >= mr - tol and bottom >= mb - tol
    )


# ============================================================ 启动 / 资源管理器
def shell_execute(path: str, args: str = "", workdir: str = "") -> bool:
    """用系统默认方式打开（exe / lnk / 文件夹 / 文件都支持）。"""
    if not path:
        return False
    SW_SHOWNORMAL = 1
    try:
        rc = shell32.ShellExecuteW(
            None, "open", path,
            args or None,
            workdir or None,
            SW_SHOWNORMAL,
        )
        return int(rc) > 32
    except Exception:
        return False


def reveal_in_explorer(path: str) -> None:
    """在资源管理器中定位并选中该文件。"""
    if not path:
        return
    try:
        if os.path.isdir(path):
            os.startfile(path)  # noqa: S606
            return
        normalized = os.path.normpath(path)
        subprocess.Popen(["explorer", f"/select,{normalized}"])
    except Exception:
        try:
            os.startfile(os.path.dirname(path))  # noqa: S606
        except Exception:
            pass


def open_with_default(path: str) -> None:
    try:
        os.startfile(path)  # noqa: S606
    except Exception:
        shell_execute(path)


def is_admin() -> bool:
    try:
        return bool(shell32.IsUserAnAdmin())
    except Exception:
        return False


# ============================================================ 文件版本信息
def file_version_info(path: str) -> dict[str, str]:
    """读取 exe 的厂商/描述/产品名，供自动分类的「厂商」层使用。"""
    out = {"company": "", "description": "", "product": ""}
    if not path or not os.path.isfile(path):
        return out
    try:
        import win32api  # type: ignore

        try:
            trans = win32api.GetFileVersionInfo(path, r"\VarFileInfo\Translation")
            lang, codepage = trans[0]
        except Exception:
            lang, codepage = 0x0409, 0x04B0
        prefix = r"\StringFileInfo\%04X%04X" % (lang, codepage)
        for key, field in (
            ("CompanyName", "company"),
            ("FileDescription", "description"),
            ("ProductName", "product"),
        ):
            try:
                val = win32api.GetFileVersionInfo(path, prefix + "\\" + key)
                if isinstance(val, str) and val.strip():
                    out[field] = val.strip()
            except Exception:
                pass
    except Exception:
        pass
    return out


# ============================================================ 开机启动
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "WinAppDrawer"


def installed_base():
    """「正式安装」的目录：``%LOCALAPPDATA%\\WinAppDrawer``。

    装没装好的判据是那里有没有 ``app\\main.py``。常驻工具的启动入口
    必须指向这一份 —— 工作区里的代码随时可能随开发环境被清理。
    """
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return None
    path = os.path.join(base, "WinAppDrawer")
    if os.path.isfile(os.path.join(path, "app", "main.py")):
        return path
    return None


def _startup_command() -> str:
    """开机启动要执行的命令。

    优先用「正式安装」的那一份：``%LOCALAPPDATA%\\WinAppDrawer`` 下的
    app 源码 + 专属运行时。它们装在用户自己的目录里，不依赖任何开发环境 ——
    常驻工具必须经得起开发环境被清理这种变动。

    还没有正式安装时，回退到「当前这个解释器 + 旁边的 main.py」。
    """
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'

    base = installed_base()
    if base:
        pythonw = os.path.join(base, "runtime", "Scripts", "pythonw.exe")
        entry = os.path.join(base, "app", "main.py")
        if os.path.isfile(pythonw) and os.path.isfile(entry):
            return f'"{pythonw}" "{entry}"'

    entry = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py"
    )
    return f'"{sys.executable}" "{entry}"'


def set_startup(enabled: bool, command=None) -> bool:
    """写 / 删开机自启动项。

    ``command`` 用于显式指定启动命令 —— install.py 这类工具在环境变量被
    重定向的隔离环境里运行时，``_startup_command()`` 自动探测会拿到错路径，
    必须把真实安装位置直接传进来。
    """
    try:
        import winreg  # type: ignore

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        )
        try:
            if enabled:
                winreg.SetValueEx(
                    key, RUN_VALUE, 0, winreg.REG_SZ,
                    command or _startup_command(),
                )
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE)
                except FileNotFoundError:
                    pass
        finally:
            winreg.CloseKey(key)
        return True
    except Exception:
        return False


def get_startup() -> bool:
    try:
        import winreg  # type: ignore

        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ)
        try:
            winreg.QueryValueEx(key, RUN_VALUE)
            return True
        except FileNotFoundError:
            return False
        finally:
            winreg.CloseKey(key)
    except Exception:
        return False


# ============================================================ 系统主题
def system_uses_light_theme() -> bool:
    try:
        import winreg  # type: ignore

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            0,
            winreg.KEY_READ,
        )
        try:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(val) == 1
        finally:
            winreg.CloseKey(key)
    except Exception:
        return False


# ============================================================ 全局热键
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

_MOD_MAP = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "cmd": MOD_WIN,
    "super": MOD_WIN,
}

_VK_SPECIAL = {
    "space": 0x20, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "esc": 0x1B,
    "escape": 0x1B, "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
    "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21,
    "pagedown": 0x22, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "`": 0xC0, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD, "\\": 0xDC,
    ";": 0xBA, "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF,
}


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """把 "Ctrl+Space" 解析为 (modifiers, virtual_key)。"""
    if not text:
        return None
    parts = [p.strip().lower() for p in text.replace("＋", "+").split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    vk = None
    for p in parts:
        if p in _MOD_MAP:
            mods |= _MOD_MAP[p]
        elif p in _VK_SPECIAL:
            vk = _VK_SPECIAL[p]
        elif len(p) == 1 and (p.isalnum()):
            vk = ord(p.upper())
        elif p.startswith("f") and p[1:].isdigit() and 1 <= int(p[1:]) <= 24:
            vk = 0x6F + int(p[1:])  # VK_F1 = 0x70
        else:
            return None
    if vk is None or mods == 0:
        return None
    return mods, vk


def hotkey_to_text(mods: int, vk: int) -> str:
    parts = []
    if mods & MOD_CONTROL:
        parts.append("Ctrl")
    if mods & MOD_ALT:
        parts.append("Alt")
    if mods & MOD_SHIFT:
        parts.append("Shift")
    if mods & MOD_WIN:
        parts.append("Win")
    for name, code in _VK_SPECIAL.items():
        if code == vk:
            parts.append(name.capitalize() if len(name) > 1 else name)
            return "+".join(parts)
    if 0x70 <= vk <= 0x87:
        parts.append(f"F{vk - 0x6F}")
    else:
        parts.append(chr(vk))
    return "+".join(parts)


def register_hotkey(hotkey_id: int, mods: int, vk: int) -> bool:
    try:
        return bool(user32.RegisterHotKey(None, hotkey_id, mods | MOD_NOREPEAT, vk))
    except Exception:
        return False


def unregister_hotkey(hotkey_id: int) -> None:
    try:
        user32.UnregisterHotKey(None, hotkey_id)
    except Exception:
        pass


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wt.HWND),
        ("message", wt.UINT),
        ("wParam", wt.WPARAM),
        ("lParam", wt.LPARAM),
        ("time", wt.DWORD),
        ("pt_x", wt.LONG),
        ("pt_y", wt.LONG),
    ]


def get_message(msg_ptr: ctypes.POINTER(MSG)) -> int:
    return int(user32.GetMessageW(msg_ptr, None, 0, 0))


def post_thread_quit() -> None:
    try:
        user32.PostThreadMessageW(kernel32.GetCurrentThreadId(), WM_QUIT, 0, 0)
    except Exception:
        pass


# ============================================================ 回收站删除
class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wt.HWND),
        ("wFunc", wt.UINT),
        ("pFrom", ctypes.c_wchar_p),
        ("pTo", ctypes.c_wchar_p),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", wt.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", ctypes.c_wchar_p),
    ]


FO_DELETE = 3
FOF_ALLOWUNDO = 0x0040
FOF_NOCONFIRMATION = 0x0010
FOF_SILENT = 0x0004
FOF_NOERRORUI = 0x0400


def move_to_recycle_bin(path: str) -> bool:
    """把文件移入回收站（可还原），绝不永久删除。"""
    if not path or not os.path.exists(path):
        return False
    try:
        op = SHFILEOPSTRUCTW()
        op.hwnd = None
        op.wFunc = FO_DELETE
        op.pFrom = os.path.abspath(path) + "\0\0"
        op.pTo = None
        op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
        rc = shell32.SHFileOperationW(ctypes.byref(op))
        return int(rc) == 0
    except Exception:
        return False


def dpi_awareness() -> None:
    """尽量开启 Per-Monitor V2，避免高分屏模糊。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def is_windows() -> bool:
    return sys.platform.startswith("win")


# ============================================================ 桌面图标显隐（无损）
def _configure_desktop_winapi() -> None:
    """确保 64 位 Python 下 HWND 句柄不被默认 c_int 截断。"""
    if getattr(_configure_desktop_winapi, "_done", False):
        return
    try:
        user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
        user32.FindWindowW.restype = wt.HWND
        user32.FindWindowExW.argtypes = [wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR]
        user32.FindWindowExW.restype = wt.HWND
        user32.IsWindowVisible.argtypes = [wt.HWND]
        user32.IsWindowVisible.restype = wt.BOOL
        user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        user32.SendMessageW.restype = ctypes.c_ssize_t
    except Exception:
        pass
    _configure_desktop_winapi._done = True  # type: ignore[attr-defined]


def _find_desktop_defview() -> tuple[int, int]:
    """定位 Windows 桌面的 (SHELLDLL_DefView, SysListView32) 句柄。"""
    _configure_desktop_winapi()
    try:
        progman = user32.FindWindowW("Progman", None)
        defview = user32.FindWindowExW(progman, None, "SHELLDLL_DefView", None) if progman else None
        if not defview:
            # Windows 10/11 动态壁纸或切换壁纸后，SHELLDLL_DefView 会挂在某个 WorkerW 下
            worker = None
            for _ in range(128):
                worker = user32.FindWindowExW(None, worker, "WorkerW", None)
                if not worker:
                    break
                dv = user32.FindWindowExW(worker, None, "SHELLDLL_DefView", None)
                if dv:
                    defview = dv
                    break
        if not defview:
            return (0, 0)
        listview = user32.FindWindowExW(defview, None, "SysListView32", None)
        return (int(defview or 0), int(listview or 0))
    except Exception:
        return (0, 0)


def get_desktop_icons_visible() -> Optional[bool]:
    """查询当前 Windows 桌面图标是否处于显示状态。查不到时返回 None。"""
    _defview, listview = _find_desktop_defview()
    if not listview:
        return None
    try:
        return bool(user32.IsWindowVisible(listview))
    except Exception:
        return None


def set_desktop_icons_visible(visible: bool) -> bool:
    """无损切换 Windows 桌面图标显示/隐藏（与右键桌面→查看→显示桌面图标等价）。

    不移动、不删除任何文件，只切换资源管理器桌面视图的显示状态。
    """
    WM_COMMAND = 0x0111
    TOGGLE_DESKTOP_ICONS_CMD = 0x7402
    defview, listview = _find_desktop_defview()
    if not defview or not listview:
        return False
    try:
        current = bool(user32.IsWindowVisible(listview))
        if current == bool(visible):
            return True
        user32.SendMessageW(defview, WM_COMMAND, TOGGLE_DESKTOP_ICONS_CMD, 0)
        return bool(user32.IsWindowVisible(listview)) == bool(visible)
    except Exception:
        return False


def open_terminal_at(folder_path: str) -> bool:
    """在指定目录打开 Windows 终端（优先 wt，其次 cmd）。"""
    if not folder_path or not os.path.isdir(folder_path):
        return False
    for cmd in (
        ["wt.exe", "-d", folder_path],
        ["cmd.exe", "/k", "cd", "/d", folder_path],
    ):
        try:
            subprocess.Popen(cmd, cwd=folder_path)
            return True
        except Exception:
            continue
    return False


def _noop() -> None:  # pragma: no cover
    return None
