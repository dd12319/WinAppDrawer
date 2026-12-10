"""一键把 Windows 桌面图标打乱散布到整个屏幕（营造“满屏凌乱”拍摄效果）。

必须在你的真实桌面会话里双击运行（运行 tools\\打乱桌面图标排列.bat）。
前提：先在桌面空白处右键 → 查看 → 取消勾选「自动排列图标」。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import random

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowW.restype = wt.HWND
user32.FindWindowExW.argtypes = [wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowExW.restype = wt.HWND
user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.SendMessageW.restype = ctypes.c_ssize_t

LVM_GETITEMCOUNT = 0x1004
LVM_SETITEMPOSITION = 0x100F


def find_desktop_listview() -> int:
    progman = user32.FindWindowW("Progman", None)
    defview = user32.FindWindowExW(progman, None, "SHELLDLL_DefView", None) if progman else None
    if not defview:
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
        return 0
    lv = user32.FindWindowExW(defview, None, "SysListView32", None)
    return int(lv or 0)


def main() -> int:
    lv = find_desktop_listview()
    if not lv:
        print("未找到桌面图标列表窗口，请直接在桌面双击运行。")
        return 1
    count = int(user32.SendMessageW(lv, LVM_GETITEMCOUNT, 0, 0))
    if count <= 0:
        print("桌面没有图标。")
        return 0

    rect = wt.RECT()
    user32.GetClientRect(lv, ctypes.byref(rect))
    w = max(800, rect.right - rect.left)
    h = max(600, rect.bottom - rect.top)
    margin_x, margin_y = 24, 24
    usable_w = max(400, w - 120)
    usable_h = max(300, h - 140)

    # 先按松散网格分桶再加大幅随机抖动，保证铺满全屏又显得杂乱无章（不会全都叠在角落）
    cols = max(8, int((count * usable_w / usable_h) ** 0.5))
    rows = max(5, (count + cols - 1) // cols)
    cell_w = usable_w / cols
    cell_h = usable_h / rows

    indices = list(range(count))
    random.shuffle(indices)
    for slot, idx in enumerate(indices):
        r, c = divmod(slot, cols)
        # 故意留几个乱七八糟的堆叠区 + 随机偏移
        jitter_x = random.uniform(-cell_w * 0.45, cell_w * 0.45)
        jitter_y = random.uniform(-cell_h * 0.45, cell_h * 0.45)
        x = int(max(margin_x, min(w - 90, margin_x + c * cell_w + jitter_x)))
        y = int(max(margin_y, min(h - 110, margin_y + r * cell_h + jitter_y)))
        lparam = (y << 16) | (x & 0xFFFF)
        user32.SendMessageW(lv, LVM_SETITEMPOSITION, idx, lparam)

    print(f"已将桌面 {count} 个图标全部随机打乱散布到满屏！")
    print("（如果图标没动，请先在桌面空白处右键 → 查看 → 取消勾选「自动排列图标」，再双击一次）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
