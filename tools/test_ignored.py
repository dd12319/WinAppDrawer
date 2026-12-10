#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""「移除」必须能记住：从抽屉里删掉的软件，下次扫描不能再自己长回来。

曾经的问题：在抽屉里移除一个图标，重启后扫描又把它发现了一遍，
图标又回来了，看起来像「没有记忆功能」。

实现靠的是 ``ignored`` 表：移除时把归一化路径记下来，扫描时命中就跳过。
这个自检把整条链路走一遍：

1. 扫描 → 移除其中一个 → 再扫，它不能回来
2. 换一个 ``Database`` 实例（模拟重启程序）→ 还是不能回来
3. 「已移除的软件」里能列出来、能放回，放回后再扫能回来
4. 手动拖进窗口应该自动解除忽略（用户主动要它了）
5. 缺 ``ignored`` 表的老库能自动补上

扫描被打桩成固定的三个候选，所以结果确定、也不受本机环境影响。

用法::

    python tools/test_ignored.py
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from app import scanner as scanner_mod  # noqa: E402
from app.db import Database  # noqa: E402
from app.service import Library  # noqa: E402

PASSED: list[str] = []
FAILED: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    (PASSED if ok else FAILED).append(label)
    print(f"  [{'通过' if ok else '失败'}] {label}" + (f"   {detail}" if detail else ""))


def real_targets() -> list[Path]:
    """挑几个真实存在的系统 exe 当假软件用（_still_exists 要检查文件存在）。"""
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    names = ("notepad.exe", "calc.exe", "mspaint.exe", "write.exe", "charmap.exe")
    found = [system / n for n in names]
    return [p for p in found if p.is_file()]


def fake_items(paths: list[Path]) -> list:
    return [
        scanner_mod.DiscoveredApp(
            name=f"测试软件{i}",
            target=str(p),
            lnk_path="",
            company="",
            description="",
            source="startmenu",
            group="",
        )
        for i, p in enumerate(paths, 1)
    ]


def main() -> int:
    paths = real_targets()
    print("=" * 56)
    print("  软件抽屉 · 「移除要能记住」自检")
    print("=" * 56)
    if len(paths) < 3:
        print(f"  这台电脑上只找到 {len(paths)} 个可用系统 exe，跳过")
        return 0

    tmp = Path(tempfile.mkdtemp(prefix="wad_ignored_"))
    original_scan = scanner_mod.scan_installed
    scanner_mod.scan_installed = lambda include_admin=False: fake_items(paths)
    try:
        db_file = tmp / "t.db"
        db = Database(str(db_file))
        lib = Library(db)

        print("\n== 第一次扫描 ==")
        stats = lib.sync_from_system()
        check("候选软件都入库了", db.count() == 3, f"count={db.count()}")
        check("没有跳过项", stats.skipped == 0, f"skipped={stats.skipped}")

        victim = {a.name: a for a in db.all_apps()}["测试软件2"]
        print(f"\n== 移除「{victim.name}」  path={victim.path} ==")
        lib.remove(victim.id)
        check("移除后库里少了它", db.count() == 2, f"count={db.count()}")
        check("忽略名单里有记录", db.count_ignored() >= 1, f"ignored={db.count_ignored()}")
        check("按路径能查到它被忽略", db.is_ignored(victim.path))

        print("\n== 再扫一次（模拟下次启动）==")
        stats = lib.sync_from_system()
        check("被移除的没有自己长回来", db.count() == 2, f"count={db.count()}")
        check("这次扫描跳过了 1 个", stats.skipped == 1, f"skipped={stats.skipped}")
        check("「测试软件2」确实不在抽屉里",
              "测试软件2" not in [a.name for a in db.all_apps()])
        db.close()

        print("\n== 换一个 Database 实例（模拟关掉程序再启动）==")
        db2 = Database(str(db_file))
        lib2 = Library(db2)
        stats = lib2.sync_from_system()
        check("重启后依然不会冒出来",
              db2.count() == 2 and stats.skipped == 1,
              f"count={db2.count()} skipped={stats.skipped}")

        print("\n== 「已移除的软件」里放回 ==")
        entries = lib2.list_ignored()
        check("能列出被移除的软件",
              bool(entries) and entries[0].name == "测试软件2",
              ", ".join(e.name for e in entries))
        n = lib2.restore_ignored([entries[0].key])
        check("解除了一条", n == 1, f"n={n}")
        stats = lib2.sync_from_system()
        check("放回后又能回到抽屉里", db2.count() == 3, f"count={db2.count()}")
        check("这时没有跳过项", stats.skipped == 0, f"skipped={stats.skipped}")

        print("\n== 手动拖入应该解除忽略 ==")
        other = {a.name: a for a in db2.all_apps()}["测试软件3"]
        lib2.remove(other.id)
        lib2.sync_from_system()
        check("先移除，确认不会再回来", db2.count() == 2, f"count={db2.count()}")
        added, skipped = lib2.add_paths([other.path])
        check("拖进窗口能把它加回来", added == 1, f"added={added} skipped={skipped}")
        check("顺手解除了忽略记录", db2.count_ignored() == 0,
              f"ignored={db2.count_ignored()}")

        print("\n== 全部放回 ==")
        lib2.remove(db2.all_apps()[0].id)
        check("先制造一条忽略记录", db2.count_ignored() == 1)
        n = lib2.restore_ignored(None)
        check("「全部放回」清空了名单", n == 1 and db2.count_ignored() == 0,
              f"n={n} ignored={db2.count_ignored()}")
        db2.close()

        print("\n== 老数据库自动补表 ==")
        forged = tmp / "forged.db"
        db3 = Database(str(forged))
        db3.close()
        conn = sqlite3.connect(str(forged))
        conn.execute("DROP TABLE ignored")
        conn.commit()
        conn.close()
        db4 = Database(str(forged))
        check("缺 ignored 表的老库能自动补上",
              db4.count_ignored() == 0 and db4.count() == 0)
        db4.close()
    finally:
        scanner_mod.scan_installed = original_scan
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 56)
    total = len(PASSED) + len(FAILED)
    if FAILED:
        print(f"  {len(PASSED)}/{total} 项通过，{len(FAILED)} 项失败：")
        for name in FAILED:
            print(f"    - {name}")
        return 1
    print(f"  全部 {total} 项通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
