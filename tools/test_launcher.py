#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""启动链路自检：bat 的换行/编码、启动器能不能挑对运行时、老库迁移。

这三处都在真实使用中出过问题，所以单独看住：

* **.bat 的换行与编码** —— ``cmd.exe`` 按当前代码页（中文系统是 GBK）解码字节、
  按 CRLF 判断行尾。文件一旦是「UTF-8 中文 + LF」，中文会被解成乱码、
  行结构也会错位，整个脚本被拆成一堆无效命令、执行几条就退出。
  用户看到的现象就是「双击 run.bat 闪退、毫无反应」。
* **老库的抽屉默认值** —— v1.1.0 把抽屉的默认停靠边由 right 改成 left，
  而 settings 用的是 ``INSERT OR IGNORE``，不会覆盖旧值，必须显式迁移，
  否则用户开启抽屉后发现它跑到屏幕右边去了。
* **启动器挑运行时** —— 得能在一堆候选（专属运行时 / 工作区环境 / py 启动器 /
  PATH 上的 python / 常见安装位置）里挑出一个**真正装了 PySide6** 的，
  而不是随手指一个「能跑 python」的解释器。

用法::

    python tools/test_launcher.py
"""
from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

PASSED: list[str] = []
FAILED: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    (PASSED if ok else FAILED).append(label)
    print(f"  [{'通过' if ok else '失败'}] {label}" + (f"   {detail}" if detail else ""))


# --------------------------------------------------------------------- bat 文件
def test_bat_files() -> None:
    print("\n== .bat 文件的换行与编码 ==")
    import fix_bat_crlf

    bats = sorted(ROOT.glob("*.bat"))
    check("项目里存在 .bat 启动脚本", bool(bats), ", ".join(p.name for p in bats))
    for path in bats:
        bad, notes = fix_bat_crlf.audit(path)
        check(f"{path.name} 是 CRLF + 纯 ASCII", not bad, "; ".join(notes))


# --------------------------------------------------------------------- 启动器
def test_launcher_resolve() -> None:
    print("\n== 启动器挑运行时 ==")
    import setup_and_run

    ready, fallback, detail = setup_and_run.resolve()
    check("找到了装了依赖的解释器", ready is not None, str(ready))
    if ready is not None:
        check("版本信息非空", bool(detail), detail)
    check("至少有一个可用于建环境的解释器", (ready or fallback) is not None)
    check("专属运行时目录路径正确",
          str(setup_and_run.runtime_dir()).endswith("WinAppDrawer\\runtime")
          or str(setup_and_run.runtime_dir()).endswith("WinAppDrawer/runtime"),
          str(setup_and_run.runtime_dir()))


def test_main_exit_code() -> None:
    print("\n== main.py 的退出码约定 ==")
    text = (ROOT / "main.py").read_text(encoding="utf-8")
    check("main.py 定义了「已在运行」的退出码",
          "EXIT_ALREADY_RUNNING = 3" in text)
    check("探测到已有实例时返回该退出码",
          "return EXIT_ALREADY_RUNNING" in text)
    launcher = (ROOT / "setup_and_run.py").read_text(encoding="utf-8")
    check("启动器使用同一个退出码",
          "EXIT_ALREADY_RUNNING = 3" in launcher)
    check("启动器把「已在运行」当成功而非报错",
          "code in (0, EXIT_ALREADY_RUNNING)" in launcher)


# --------------------------------------------------------------------- 老库迁移
def _make_v1_0x_like_db(path: Path) -> None:
    """造一个「看起来像 v1.0.x 留下的」库：停靠边 right、没有 newly added 的键。"""
    from app.db import Database

    db = Database(str(path))
    db.set("edge_dock_side", "right")
    db.set("panel_alpha", "5")          # 用户自己调过的值，迁移不该动它
    db.close()

    conn = sqlite3.connect(str(path))
    conn.execute("DELETE FROM settings WHERE key='edge_dock_width'")
    conn.commit()
    conn.close()


def test_migration() -> None:
    print("\n== 老库迁移 ==")
    from app.db import Database

    tmp = Path(tempfile.mkdtemp(prefix="wad_launcher_test_"))
    try:
        # --- 情况一：从没用过抽屉模式的老库，旧默认值应被纠正
        old = tmp / "old.db"
        _make_v1_0x_like_db(old)
        db = Database(str(old))
        apps = db.count()
        check("旧库停靠边被纠正为 left", db.get("edge_dock_side") == "left",
              db.get("edge_dock_side"))
        check("补上把手宽度", db.get("edge_dock_width") == "30",
              db.get("edge_dock_width"))
        check("用户自己调过的不透明度保持不动", db.get("panel_alpha") == "5",
              db.get("panel_alpha"))
        check("软件条数不变", apps == db.count())
        db.close()

        # --- 情况二：已经跑过新版本的库，用户主动选的 right 不能被改回去
        kept = tmp / "kept.db"
        db = Database(str(kept))          # 新库，自带 edge_dock_width
        db.set("edge_dock_side", "right")
        db.close()
        db = Database(str(kept))
        check("跑过新版本后，用户选的 right 不会被改回 left",
              db.get("edge_dock_side") == "right", db.get("edge_dock_side"))
        db.close()

        # --- 情况三：迁移是幂等的，反复打开不会越改越乱
        db = Database(str(old))
        db.close()
        db = Database(str(old))
        check("迁移幂等：再打开一次结果不变",
              db.get("edge_dock_side") == "left"
              and db.get("edge_dock_width") == "30"
              and db.get("panel_alpha") == "5")
        db.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    print("=" * 56)
    print("  软件抽屉 · 启动链路自检")
    print("=" * 56)
    test_bat_files()
    test_main_exit_code()
    test_migration()
    test_launcher_resolve()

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
