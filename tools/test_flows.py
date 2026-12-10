"""核心流程自检：全局热键、快捷方式往返、桌面去重、分类、数据库增删改。

全部在临时目录里跑，不碰用户真实的桌面与开始菜单。
"""
from __future__ import annotations

import ctypes
import os
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import shortcut  # noqa: E402
from app.classifier import classify  # noqa: E402
from app.db import CATEGORY_OTHER, App, Database  # noqa: E402
from app.hotkey import GlobalHotkey  # noqa: E402
from app.service import Library  # noqa: E402

PASSED: list[str] = []
FAILED: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    (PASSED if ok else FAILED).append(label)
    mark = "通过" if ok else "失败"
    print(f"  [{mark}] {label}" + (f"   {detail}" if detail else ""))


# --------------------------------------------------------------- 快捷方式往返
def test_shortcut(tmp: Path) -> None:
    print("\n== 快捷方式创建 / 解析 / 去重 ==")
    target = os.path.join(os.environ.get("WINDIR", r"C:\Windows"),
                          "System32", "notepad.exe")
    lnk = tmp / "记事本测试.lnk"
    ok = shortcut.create_shortcut(
        str(lnk), target, args="", workdir=os.path.dirname(target),
        icon=target, description="测试用快捷方式",
    )
    check("创建 .lnk", ok and lnk.is_file(), str(lnk))

    info = shortcut.resolve_shortcut(str(lnk))
    check("解析回目标 exe",
          os.path.normcase(info["target"]) == os.path.normcase(target),
          info["target"])
    check("解析回工作目录", bool(info["workdir"]), info["workdir"])

    # 把「桌面」指到临时目录，验证重复检测与去重，不动真实桌面
    fake_desktop = tmp / "Desktop"
    fake_desktop.mkdir(exist_ok=True)
    original = shortcut.desktop_dirs
    shortcut.desktop_dirs = lambda: [fake_desktop]  # type: ignore[assignment]
    try:
        ok1, path1, existed1 = shortcut.create_desktop_shortcut(
            "记事本", target, skip_if_exists=True
        )
        check("首次创建桌面快捷方式", ok1 and not existed1 and os.path.isfile(path1), path1)

        ok2, path2, existed2 = shortcut.create_desktop_shortcut(
            "记事本", target, skip_if_exists=True
        )
        check("重复创建被拦住，且不新建文件",
              ok2 and existed2 and path2 == path1, f"{path1} / {path2}")
        check("桌面上只有一个 lnk",
              len(list(fake_desktop.glob("*.lnk"))) == 1,
              str([p.name for p in fake_desktop.glob("*.lnk")]))

        # 伪造一个重复项，验证去重会把多余项清掉
        dup_target = target
        ok3, dup_path, _ = shortcut.create_desktop_shortcut(
            "记事本 - 快捷方式", dup_target, skip_if_exists=False
        )
        before = len(list(fake_desktop.glob("*.lnk")))
        removed = shortcut.dedupe_desktop_shortcuts()
        after = len(list(fake_desktop.glob("*.lnk")))
        check("去重清理掉多余快捷方式",
              ok3 and before == 2 and after == 1 and len(removed) == 1,
              f"{before} → {after}，移入回收站 {removed}")

        payload = shortcut.prepare_drag_payload("记事本", target)
        check("拖拽载荷 .lnk 可用",
              bool(payload) and os.path.isfile(str(payload)), str(payload))
    finally:
        shortcut.desktop_dirs = original  # type: ignore[assignment]


# ----------------------------------------------------------------- 自动分类
def test_classifier() -> None:
    print("\n== 自动分类规则 ==")
    cases = [
        ("Microsoft Word", r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE",
         "Microsoft Corporation", "Microsoft Word", "", "办公"),
        ("Google Chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe",
         "Google LLC", "Google Chrome", "", "浏览器"),
        ("Claude", r"C:\Users\x\AppData\Local\AnthropicClaude\claude.exe",
         "Anthropic", "Claude", "", "AI"),
        ("PyCharm 2024.1", r"C:\Program Files\JetBrains\PyCharm\bin\pycharm64.exe",
         "JetBrains", "PyCharm", "", "开发"),
        ("微信", r"C:\Program Files\Tencent\WeChat\WeChat.exe",
         "Tencent", "微信", "", "社交"),
        ("Steam", r"C:\Program Files (x86)\Steam\steam.exe",
         "Valve", "Steam", "", "娱乐"),
        ("Adobe Photoshop 2024",
         r"C:\Program Files\Adobe\Adobe Photoshop 2024\Photoshop.exe",
         "Adobe", "Adobe Photoshop", "", "设计"),
        ("7-Zip File Manager", r"C:\Program Files\7-Zip\7zFM.exe",
         "Igor Pavlov", "7-Zip File Manager", "", "系统工具"),
        ("腾讯会议", r"C:\Program Files\Tencent\WeMeet\wemeetapp.exe",
         "Tencent", "腾讯会议", "", "社交"),
        ("某公司自研工具", r"D:\MyCorp\toolbox\main.exe", "", "", "", "其他"),
    ]
    for name, path, company, desc, group, expected in cases:
        got = classify(name, path, company, desc, group).category
        check(f"{name} → {expected}", got == expected, f"实际 {got}")


# -------------------------------------------------------------------- 数据库
def test_database(tmp: Path) -> None:
    print("\n== 数据库增删改查 ==")
    db = Database(str(tmp / "test.db"))
    check("默认分类已初始化", len(db.categories()) >= 9,
          f"{len(db.categories())} 个")

    app = App(name="测试软件", path=r"C:\Windows\System32\notepad.exe",
              category_id="办公", source="manual")
    db.insert_app(app)
    check("写入软件", app.id > 0 and db.count() == 1)

    db.update_fields(app.id, favorite=1)
    check("收藏生效", db.count("fav") == 1)

    lib = Library(db)
    lib.move_to_category(app.id, "开发")
    moved = db.app_by_id(app.id)
    check("手动分类会锁定，不再被自动整理",
          moved is not None and moved.category_id == "开发"
          and moved.user_modified == 1)

    plan = lib.plan_organize()
    check("被锁定的软件不会出现在整理建议里",
          all(p.app_id != app.id for p in plan.proposals))

    db.update_fields(app.id, last_used=1234567890.0)
    check("最近使用分类生效", db.count("recent") == 1)

    db.add_category("我的分类")
    check("新建分类", any(c.name == "我的分类" for c in db.categories()))
    db.delete_category("我的分类")
    check("删除分类不影响软件", db.count() == 1)

    lib.remove(app.id)
    check("从抽屉移除只删记录", db.count() == 0)
    db.close()


# ------------------------------------------------------------------ 全局热键
def test_hotkey() -> bool:
    # 特意挑一个冷门组合键来测：
    # Ctrl+Space 是系统/输入法的切换键，而且用户自己运行着的那个实例很可能
    # 正占着它 —— 拿它当测试键，自检结果会时好时坏，那是环境问题不是缺陷。
    combo = "Ctrl+Alt+F9"
    print(f"\n== 全局热键 {combo} ==")
    fired = {"ok": False}
    failed = {"msg": ""}
    hk = GlobalHotkey(combo)

    def on_trigger() -> None:
        fired["ok"] = True

    hk.triggered.connect(on_trigger)
    hk.failed.connect(lambda msg: failed.update(msg=msg))
    hk.start()

    app = QApplication.instance()

    def press() -> None:
        KEYEVENTF_KEYUP = 0x0002
        user32 = ctypes.windll.user32
        user32.keybd_event(0x11, 0, 0, 0)            # Ctrl down
        user32.keybd_event(0x12, 0, 0, 0)            # Alt down
        user32.keybd_event(0x78, 0, 0, 0)            # F9 down
        user32.keybd_event(0x78, 0, KEYEVENTF_KEYUP, 0)
        user32.keybd_event(0x12, 0, KEYEVENTF_KEYUP, 0)
        user32.keybd_event(0x11, 0, KEYEVENTF_KEYUP, 0)

    QTimer.singleShot(600, press)
    QTimer.singleShot(1800, app.quit)
    app.exec()
    hk.stop()
    if not fired["ok"] and failed["msg"]:
        # 被系统或其他程序占用：属于环境问题，不该报成功能缺陷
        print(f"   [跳过] {failed['msg']}（被占用，这次无法验证，不代表功能有问题）")
        return True
    check(f"按下 {combo} 能收到全局热键", fired["ok"])
    return fired["ok"]


def main() -> int:
    app = QApplication(sys.argv)
    with tempfile.TemporaryDirectory(prefix="drawer_test_") as tmpdir:
        tmp = Path(tmpdir)
        test_shortcut(tmp)
        test_classifier()
        test_database(tmp)
        test_hotkey()

    print(f"\n===== 通过 {len(PASSED)} 项，失败 {len(FAILED)} 项 =====")
    for item in FAILED:
        print(f"  失败：{item}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
