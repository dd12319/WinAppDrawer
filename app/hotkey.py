"""全局快捷键线程。

RegisterHotKey 要求注册和取消息在同一个线程里，所以单开一个线程跑消息循环，
收到 WM_HOTKEY 就通过 Qt 信号丢回主线程 —— 主线程只管响应，不阻塞。
"""
from __future__ import annotations

import ctypes

from PySide6.QtCore import QThread, Signal

from .winapi import (
    WM_HOTKEY, MSG, get_message, parse_hotkey, post_thread_quit,
    register_hotkey, unregister_hotkey,
)

HOTKEY_ID = 0xA17E


class GlobalHotkey(QThread):
    triggered = Signal()
    failed = Signal(str)

    def __init__(self, hotkey_text: str, parent=None) -> None:
        super().__init__(parent)
        self.hotkey_text = hotkey_text
        self._registered = False
        self._stop_requested = False
        self._tid = 0

    def run(self) -> None:  # noqa: D102
        parsed = parse_hotkey(self.hotkey_text)
        if parsed is None:
            self.failed.emit(f"快捷键「{self.hotkey_text}」无法识别")
            return
        mods, vk = parsed
        self._tid = int(ctypes.windll.kernel32.GetCurrentThreadId())
        if not register_hotkey(HOTKEY_ID, mods, vk):
            self.failed.emit(f"快捷键「{self.hotkey_text}」已被其他程序占用")
            return
        self._registered = True

        msg = MSG()
        ptr = ctypes.pointer(msg)
        while True:
            if self._stop_requested:
                break
            ret = get_message(ptr)
            if ret in (0, -1):
                break
            if msg.message == WM_HOTKEY and int(msg.wParam) == HOTKEY_ID:
                self.triggered.emit()
        if self._registered:
            unregister_hotkey(HOTKEY_ID)
            self._registered = False

    def stop(self) -> None:
        self._stop_requested = True
        if self._tid:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)
            except Exception:
                post_thread_quit()
        self.wait(1200)
