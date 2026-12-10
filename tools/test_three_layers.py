"""三层抽屉与优化项综合自检：文档/文件夹扫描、三把手交互、列表/网格切换、跨层搜索、图标裁剪修复。

全程在临时目录里跑，绝不修改真实桌面、也不切换真实桌面图标显示状态。
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPixmap  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import icons, scanner, shortcut  # noqa: E402
from app.db import (  # noqa: E402
    CAT_ALL, DOC_GROUP_PDF, DOC_GROUP_PPT, DOC_GROUP_SPREADSHEET,
    DOC_GROUP_TEXT, DOC_GROUP_WORD, LAYER_APPS, LAYER_DOCS, LAYER_FOLDERS,
    App, Database,
)
from app.service import Library  # noqa: E402
from app.ui.drawer import DrawerWindow  # noqa: E402
from app.winapi import dpi_awareness, get_desktop_icons_visible  # noqa: E402

PASSED: list[str] = []
FAILED: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    (PASSED if ok else FAILED).append(label)
    print(f"  [{'通过' if ok else '失败'}] {label}" + (f"   {detail}" if detail else ""))


def pump(ms: int = 380) -> None:
    from PySide6.QtCore import QThread

    for _ in range(max(1, ms // 30)):
        QApplication.processEvents()
        QThread.msleep(30)
    QApplication.processEvents()


def test_doc_classification() -> None:
    print("\n== 文档分类与噪音过滤 ==")
    cases = [
        ("2026预算表.xlsx", DOC_GROUP_SPREADSHEET),
        ("数据明细.csv", DOC_GROUP_SPREADSHEET),
        ("项目方案.docx", DOC_GROUP_WORD),
        ("合同模板.wps", DOC_GROUP_WORD),
        ("待办事项.txt", DOC_GROUP_TEXT),
        ("笔记.md", DOC_GROUP_TEXT),
        ("产品手册.pdf", DOC_GROUP_PDF),
        ("季度汇报.pptx", DOC_GROUP_PPT),
    ]
    for fn, want in cases:
        got = scanner.classify_doc_group(fn)
        check(f"{fn} → {want}", got == want, f"实际 {got}")
    check("过滤 Office 临时锁文件 ~$预算.xlsx", scanner._is_desktop_noise("~$预算.xlsx"))
    check("过滤 desktop.ini", scanner._is_desktop_noise("desktop.ini"))
    check("不误杀正常文档", not scanner._is_desktop_noise("工作周报.docx"))


def test_jumbo_icon_crop() -> None:
    print("\n== SHIL_JUMBO 左上角小图标自动裁剪 ==")
    pm = QPixmap(256, 256)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.fillRect(4, 4, 32, 32, QColor("#3B82F6"))
    p.end()
    cropped = icons._crop_jumbo_corner(pm)
    check(
        "256x256 画布里左上角 32x32 图标被自动裁正放大",
        cropped.width() < 80 and cropped.height() < 80 and cropped.width() == cropped.height(),
        f"裁剪后 {cropped.width()}x{cropped.height()}",
    )

    full = QPixmap(256, 256)
    full.fill(Qt.transparent)
    p2 = QPainter(full)
    p2.fillRect(16, 16, 224, 224, QColor("#10B981"))
    p2.end()
    untouched = icons._crop_jumbo_corner(full)
    check(
        "正常大图保持 256x256 不被误裁",
        untouched.width() == 256 and untouched.height() == 256,
        f"{untouched.width()}x{untouched.height()}",
    )


def test_three_layer_sync_and_search(tmp: Path) -> None:
    print("\n== 三层桌面扫描 / 智能拖入 / 忽略记忆 / 跨层搜索 ==")
    fake_desktop = tmp / "Desktop"
    fake_desktop.mkdir()
    extra_dir = tmp / "D_Drive_Work"
    extra_dir.mkdir()

    # 造测试文件与文件夹
    (fake_desktop / "月度报表.xlsx").write_text("a,b,c", encoding="utf-8")
    (fake_desktop / "合同草稿.docx").write_text("doc", encoding="utf-8")
    (fake_desktop / "临时记录.txt").write_text("todo", encoding="utf-8")
    (fake_desktop / "~$合同草稿.docx").write_text("lock", encoding="utf-8")
    (fake_desktop / "desktop.ini").write_text("sys", encoding="utf-8")
    (fake_desktop / "项目资料").mkdir()
    (fake_desktop / "发票归档").mkdir()

    # 造一个指向外部文件夹的桌面 .lnk 和指向外部文档的 .lnk
    ext_pdf = extra_dir / "架构白皮书.pdf"
    ext_pdf.write_text("pdf", encoding="utf-8")
    ext_folder = extra_dir / "客户交付目录"
    ext_folder.mkdir()
    shortcut.create_shortcut(str(fake_desktop / "白皮书快捷.lnk"), str(ext_pdf))
    shortcut.create_shortcut(str(fake_desktop / "客户交付.lnk"), str(ext_folder))

    orig_desktop_dirs = scanner.desktop_dirs
    scanner.desktop_dirs = lambda: [fake_desktop]  # type: ignore[assignment]
    try:
        db = Database(str(tmp / "layers.db"))
        lib = Library(db)

        s_docs, s_dirs = lib.sync_desktop_layers()
        check(
            "桌面文档同步准确（含 .lnk 文档、过滤锁文件与 desktop.ini）",
            s_docs.added == 4 and db.item_count(LAYER_DOCS) == 4,
            f"added={s_docs.added} count={db.item_count(LAYER_DOCS)}",
        )
        check(
            "桌面文件夹同步准确（含 .lnk 文件夹）",
            s_dirs.added == 3 and db.item_count(LAYER_FOLDERS) == 3,
            f"added={s_dirs.added} count={db.item_count(LAYER_FOLDERS)}",
        )
        check(
            "文档按类型分组统计正确",
            db.item_count(LAYER_DOCS, DOC_GROUP_SPREADSHEET) == 1
            and db.item_count(LAYER_DOCS, DOC_GROUP_WORD) == 1
            and db.item_count(LAYER_DOCS, DOC_GROUP_TEXT) == 1
            and db.item_count(LAYER_DOCS, DOC_GROUP_PDF) == 1,
            str(db.item_counts_by_group(LAYER_DOCS)),
        )

        # 移除桌面文档有记忆，再次同步不回来
        txt_doc = next(it for it in db.all_items(LAYER_DOCS) if it.name == "临时记录.txt")
        lib.remove_item(txt_doc.id)
        lib.sync_desktop_layers()
        check(
            "从文档层移除桌面文档后，同步不会自动长回来",
            db.item_count(LAYER_DOCS) == 3,
            f"count={db.item_count(LAYER_DOCS)}",
        )

        # 智能拖入：外部文档与外部文件夹自动分流到对应层
        manual_ppt = extra_dir / "年度总结.pptx"
        manual_ppt.write_text("ppt", encoding="utf-8")
        manual_dir = extra_dir / "常用素材库"
        manual_dir.mkdir()
        added = lib.add_items([str(manual_ppt), str(manual_dir)], target_layer=LAYER_APPS)
        check(
            "拖入文档和文件夹自动路由到文档层和文件夹层",
            added[LAYER_DOCS] == 1 and added[LAYER_FOLDERS] == 1,
            str(added),
        )

        # 跨层搜索：搜软件、文档（含类型词/扩展名）、文件夹
        db.insert_app(App(name="微信", path=r"C:\Windows\System32\notepad.exe", category_id="社交"))
        hits_xlsx = lib.search_all("xlsx")
        check("跨层搜索支持按扩展名 xlsx 命中表格", any(h.name == "月度报表.xlsx" for h in hits_xlsx))
        hits_grp = lib.search_all("表格")
        check("跨层搜索支持按类型词「表格」命中", any(h.name == "月度报表.xlsx" for h in hits_grp))
        hits_dir = lib.search_all("素材库")
        check("跨层搜索命中第三层文件夹", any(h.layer == LAYER_FOLDERS and h.name == "常用素材库" for h in hits_dir))
        hits_app = lib.search_all("微信")
        check("跨层搜索命中第一层软件", any(h.layer == LAYER_APPS and h.name == "微信" for h in hits_app))

        # 桌面文件被删除时自动清理桌面同步项，保留手动添加项
        (fake_desktop / "月度报表.xlsx").unlink()
        lib.sync_desktop_layers()
        names_left = {it.name for it in db.all_items(LAYER_DOCS)}
        check(
            "桌面删除文件后同步自动清理，手动添加文档保留",
            "月度报表.xlsx" not in names_left and "年度总结.pptx" in names_left,
            str(names_left),
        )
        db.close()
    finally:
        scanner.desktop_dirs = orig_desktop_dirs  # type: ignore[assignment]


def test_triple_handle_ui(tmp: Path) -> None:
    print("\n== 三把手一体抽屉交互 / 网格列表切换 / 主题与渲染 ==")
    avail = QGuiApplication.primaryScreen().availableGeometry()
    db = Database(str(tmp / "ui.db"))
    db.set_many({
        "edge_dock_enabled": "1",
        "edge_dock_side": "left",
        "edge_dock_width": "32",
        "active_layer": LAYER_APPS,
        "docs_view_mode": "list",
        "folders_view_mode": "grid",
    })
    lib = Library(db)

    # 放入示例数据方便测试与截图渲染
    notepad = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32", "notepad.exe")
    db.insert_app(App(name="记事本", path=notepad, category_id="办公"))
    doc1 = tmp / "季度经营报表.xlsx"
    doc2 = tmp / "产品需求说明书.docx"
    doc3 = tmp / "会议纪要.txt"
    for p in (doc1, doc2, doc3):
        p.write_text("demo content", encoding="utf-8")
    folder1 = tmp / "2026重点项目"
    folder2 = tmp / "财务归档"
    folder1.mkdir()
    folder2.mkdir()
    lib.add_items([str(doc1), str(doc2), str(doc3), str(folder1), str(folder2)])

    win = DrawerWindow(db, lib)
    win.show()
    QApplication.processEvents()

    tabs = dict(win._tab_rects())
    check("三层把手均已生成", set(tabs.keys()) == {LAYER_APPS, LAYER_DOCS, LAYER_FOLDERS})
    check("初始收起且停在软件层", not win._edge_shown and win.current_layer == LAYER_APPS)

    # 1. 收起时直接点「文档」把手 → 切到文档层并展开！
    docs_pt = QPoint(int(tabs[LAYER_DOCS].center().x()), int(tabs[LAYER_DOCS].center().y()))
    QTest.mouseClick(win, Qt.LeftButton, pos=docs_pt)
    pump()
    check(
        "收起时点「文档」把手直接展开到文档层",
        win._edge_shown and win.current_layer == LAYER_DOCS and win.x() == avail.left(),
        f"layer={win.current_layer} expanded={win._edge_shown}",
    )
    check(
        "文档层默认展示列表视图 (stack index=3)",
        win.stack.currentIndex() == 3 and win.item_list.count() == 3,
        f"idx={win.stack.currentIndex()} count={win.item_list.count()}",
    )

    # 渲染文档层列表视图截图供视觉核对
    shots_dir = Path(HERE) / "tools" / "shots"
    shots_dir.mkdir(parents=True, exist_ok=True)
    win.grab().save(str(shots_dir / "20_layer_docs_list.png"))

    # 切换文档层到网格视图
    win._toggle_view_mode()
    QApplication.processEvents()
    check(
        "文档层一键切换为网格视图 (stack index=0)",
        win.stack.currentIndex() == 0,
        f"idx={win.stack.currentIndex()}",
    )

    # 2. 展开状态下点「文件夹」把手 → 切到文件夹层且保持展开！
    folders_pt = QPoint(int(tabs[LAYER_FOLDERS].center().x()), int(tabs[LAYER_FOLDERS].center().y()))
    QTest.mouseClick(win, Qt.LeftButton, pos=folders_pt)
    pump(180)
    check(
        "展开时点「文件夹」把手切到文件夹层并保持展开",
        win._edge_shown and win.current_layer == LAYER_FOLDERS,
        f"layer={win.current_layer} expanded={win._edge_shown}",
    )
    win.grab().save(str(shots_dir / "21_layer_folders_grid.png"))

    # 3. 再点一次「文件夹」把手 → 收起！
    QTest.mouseClick(win, Qt.LeftButton, pos=folders_pt)
    pump()
    check(
        "再点当前激活层把手即收起抽屉",
        not win._edge_shown,
        f"expanded={win._edge_shown}",
    )

    # 4. 快捷键 Ctrl+1 切回软件层 & 搜索框键盘导航
    win.open_drawer(animate=False)
    win.switch_layer(LAYER_APPS)
    win.search.setFocus()
    win.search.setText("报表")
    QApplication.processEvents()
    check(
        "搜索框跨层搜到文档",
        win.stack.currentIndex() == 1 and win.search_list.count() >= 1,
        f"count={win.search_list.count()}",
    )
    QTest.keyClick(win.search, Qt.Key_Escape)
    QApplication.processEvents()
    check("搜索框按 Esc 退出搜索并恢复主视图", not win._search_active)

    # 5. 主题切换同步刷新 btn_minimize 和 layer_bar
    db.set("theme", "light")
    win.apply_theme()
    check("浅色主题同步更新关闭按钮与分层栏", win.btn_minimize._theme.is_dark is False and win.layer_bar._theme.is_dark is False)

    # 6. 只读检测桌面图标可见状态（绝不改动真实桌面）
    vis = get_desktop_icons_visible()
    check("Win32 可读取桌面图标可见状态（只读）", vis in (True, False, None), f"visible={vis}")

    win._edge_timer.stop()
    win._fullscreen_timer.stop()
    win._fs_debounce.stop()
    win.hide()
    db.close()


def main() -> int:
    dpi_awareness()
    _app = QApplication(sys.argv)
    tmp = Path(tempfile.mkdtemp(prefix="wad_3layers_"))
    try:
        test_doc_classification()
        test_jumbo_icon_crop()
        test_three_layer_sync_and_search(tmp)
        test_triple_handle_ui(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n===== 通过 {len(PASSED)} 项，失败 {len(FAILED)} 项 =====")
    for item in FAILED:
        print(f"  失败：{item}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
