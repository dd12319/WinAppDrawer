#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把所有 .bat 统一成「CRLF 换行 + 纯 ASCII」，并校验。

为什么必须做这件事
------------------
``cmd.exe`` 读 .bat 时按**当前代码页**（中文系统是 GBK）解码字节、
按 CRLF 判断行尾。只要文件是「UTF-8 中文 + LF 换行」：

* 中文字节被 GBK 解成乱码，乱码里可能出现引号、& 之类会破坏语法的字符；
* 行结构错位，``if (... )`` 块、``set`` 赋值全部失效。

结果是整个脚本被拆成一堆无效命令、执行几条就退出 ——
用户看到的现象就是「双击 bat 闪退、毫无反应」。

用法::

    python tools/fix_bat_crlf.py           # 修复并报告
    python tools/fix_bat_crlf.py --check   # 只检查，有问题就返回 1（可挂到自检里）
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def audit(path: Path):
    """返回 (是否有问题, 说明列表)。"""
    raw = path.read_bytes()
    notes = []

    has_crlf = b"\r\n" in raw
    lone_lf = raw.replace(b"\r\n", b"").count(b"\n")
    if not has_crlf or lone_lf:
        notes.append(f"换行不是 CRLF（发现 {lone_lf} 处单独的 LF）")

    try:
        raw.decode("ascii")
    except UnicodeDecodeError as exc:
        bad = raw[exc.start:exc.start + 12]
        notes.append(f"含非 ASCII 字节 {bad!r}（会被 cmd 按 GBK 误解码）")

    return bool(notes), notes


def fix(path: Path) -> bool:
    raw = path.read_bytes()
    fixed = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n").replace(b"\n", b"\r\n")
    if fixed != raw:
        path.write_bytes(fixed)
        return True
    return False


def main() -> int:
    check_only = "--check" in sys.argv
    bats = sorted(p for p in ROOT.glob("*.bat"))
    if not bats:
        print("没找到 .bat 文件")
        return 1

    problems = 0
    for path in bats:
        bad, notes = audit(path)
        if bad:
            problems += 1
            print(f"[!] {path.name}")
            for note in notes:
                print(f"      {note}")
            if not check_only:
                changed = fix(path)
                bad_after, notes_after = audit(path)
                print(f"      -> 已修复{'（有改动）' if changed else ''}"
                      f"{'，但仍有问题：' + '; '.join(notes_after) if bad_after else '，校验通过'}")
        else:
            print(f"[OK] {path.name}")

    if check_only and problems:
        print(f"\n发现 {problems} 个有问题的 .bat（用不带 --check 的方式运行可自动修复）")
        return 1
    print("\n全部 .bat 都是 CRLF + 纯 ASCII")
    return 0


if __name__ == "__main__":
    sys.exit(main())
