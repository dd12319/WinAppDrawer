"""视频拍摄专用：在桌面一键铺满逼真的软件快捷方式 / 文档 / 文件夹道具，并支持一键无痕清理。

绝不触碰桌面上原有的任何文件或文件夹（如「桌面文件」），只记录并清理本脚本生成的道具。

用法：
    python tools/demo_mess_desktop.py          # 在桌面生成演示道具
    python tools/demo_mess_desktop.py --clean  # 拍完一键清掉所有道具，恢复干净桌面
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import scanner, shortcut  # noqa: E402
from app.paths import desktop_dirs  # noqa: E402

MANIFEST = ROOT / "tools" / "_demo_desktop_manifest.json"

# 贴近真实打工/创作痛点的演示文档（文件名自带喜剧共鸣，且会精准归入第二层各分组）
DEMO_DOCS: list[tuple[str, int, int]] = [
    # (文件名, 演示大小 KB, 距今小时数)
    ("2026年度预算表_v3.xlsx", 48, 1),
    ("Q4销售数据汇总(最终版).xlsx", 86, 3),
    ("11月报销明细表.xlsx", 32, 8),
    ("客户报价单_不要改.xlsx", 54, 26),
    ("电商流量复盘数据.csv", 19, 30),
    ("员工排班表_11月.xlsx", 27, 52),
    ("产品需求文档_终版_改3.docx", 112, 2),
    ("合作协议草稿_待确认.docx", 64, 5),
    ("2026Q1工作计划.docx", 42, 22),
    ("会议纪要_周三下午.docx", 28, 35),
    ("短视频选题策划案.docx", 76, 48),
    ("项目复盘总结_绝对最终版.docx", 95, 74),
    ("临时备忘录别删.txt", 4, 1),
    ("待办事项TODO.txt", 3, 4),
    ("AI提示词灵感随手记.txt", 9, 18),
    ("视频口播草稿.md", 11, 6),
    ("常用网址和配置.txt", 5, 40),
    ("学习笔记_随手记.txt", 8, 65),
    ("2026行业趋势白皮书.pdf", 320, 12),
    ("电子发票_差旅报销.pdf", 145, 29),
    ("合同扫描件_已盖章.pdf", 210, 60),
    ("软件操作说明书.pdf", 180, 96),
    ("年终述职汇报PPT.pptx", 420, 7),
    ("AI项目演示_改完不改了.pptx", 360, 15),
    ("客户提案_1127.pptx", 290, 44),
    ("产品路演文稿.pptx", 510, 80),
    # 追加第二批：把桌面彻底铺满
    ("10月考勤统计表.xlsx", 44, 19),
    ("供应商报价对比表.xlsx", 67, 25),
    ("项目排期甘特图_v2.xlsx", 92, 33),
    ("竞品分析报告_最终不改版.docx", 138, 11),
    ("合同补充协议_v4.docx", 71, 28),
    ("新媒体运营复盘.docx", 88, 56),
    ("账号备忘_重要.txt", 3, 9),
    ("灵感碎片_深夜.txt", 6, 17),
    ("报销发票合并.pdf", 265, 21),
    ("体检报告_2026.pdf", 410, 90),
    ("团队季度OKR.pptx", 330, 38),
    ("活动策划方案_终极版.pptx", 470, 66),
    # 第三批：铺满整屏（含图片/压缩包/更多表格文档，颜色更花更乱）
    ("2025年终奖核算表.xlsx", 52, 41),
    ("客户跟进清单_每日更新.xlsx", 63, 7),
    ("库存盘点表_1127.xlsx", 78, 13),
    ("广告投放ROI统计.xlsx", 84, 27),
    ("周会纪要_最终版_再改.docx", 59, 6),
    ("合作方案_发老板看.docx", 104, 16),
    ("简历_2026最新.docx", 46, 70),
    ("合同模板_通用版.docx", 82, 55),
    ("密码提示_别忘.txt", 2, 12),
    ("临时链接汇总.txt", 4, 23),
    ("购物清单.txt", 2, 34),
    ("报错日志log.txt", 15, 8),
    ("电子合同_已签署.pdf", 240, 19),
    ("公司制度手册.pdf", 390, 110),
    ("差旅报销规范.pdf", 160, 82),
    ("月度复盘汇报.pptx", 310, 29),
    ("产品介绍_对外版.pptx", 440, 47),
    ("设计参考图_01.png", 120, 14),
    ("活动海报_终稿.jpg", 185, 22),
    ("历史资料打包.zip", 260, 64),
]

DEMO_FOLDERS: list[tuple[str, int]] = [
    # (文件夹名, 距今小时数)
    ("新建文件夹", 2),
    ("新建文件夹 (2)", 5),
    ("新建文件夹 (3)", 16),
    ("新建文件夹 (4)", 18),
    ("新建文件夹 (5)", 29),
    ("新建文件夹 (6)", 33),
    ("新建文件夹 (7)", 40),
    ("上次整理的桌面", 72),
    ("2026重点项目", 3),
    ("待发客户的资料", 10),
    ("发票与报销单", 24),
    ("视频剪辑素材", 1),
    ("临时下载备份", 36),
    ("截图归档_11月", 14),
    ("AI工具收藏", 20),
    ("合同与协议", 50),
    ("设计原稿", 62),
    ("周报归档", 88),
    ("千万别删", 45),
    ("老电脑拷过来的", 120),
    ("杂七杂八", 76),
    ("图片素材_未整理", 31),
    ("备份_2025", 150),
    ("安装包汇总", 95),
    ("重要文件_待整理", 19),
    ("临时中转站", 11),
    ("微信接收文件", 9),
    ("学习资料合集", 84),
]


def _user_desktop() -> Path:
    dirs = desktop_dirs()
    if not dirs:
        raise RuntimeError("找不到用户桌面目录")
    return dirs[0]


def _load_manifest() -> list[str]:
    if not MANIFEST.is_file():
        return []
    try:
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
        return [str(p) for p in data if isinstance(p, str)]
    except Exception:
        return []


def _save_manifest(paths: list[str]) -> None:
    MANIFEST.write_text(
        json.dumps(paths, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def create_mess() -> None:
    desktop = _user_desktop()
    created: list[str] = _load_manifest()
    created_set = {os.path.normcase(p) for p in created}
    now = time.time()

    def _record(p: Path) -> None:
        s = str(p)
        k = os.path.normcase(s)
        if k not in created_set:
            created_set.add(k)
            created.append(s)

    # 1. 从开始菜单挑真实软件创建桌面快捷方式（图标真实且色彩丰富）
    apps = scanner.scan_start_menu(include_admin_tools=False)
    # 优先选名字简洁、辨识度高的软件，总共铺满最多 42 个
    apps.sort(key=lambda a: (len(a.name), a.name.lower()))
    existing_lnks = sum(1 for p in created if p.lower().endswith(".lnk"))
    lnk_added = 0
    for app in apps:
        if existing_lnks + lnk_added >= 42:
            break
        safe = shortcut._safe_filename(app.name)  # noqa: SLF001
        dest = desktop / f"{safe}.lnk"
        if dest.exists():
            continue
        ok = shortcut.create_shortcut(
            str(dest),
            target=app.target,
            args=app.args,
            workdir=app.workdir,
            icon=app.icon_source,
            description=app.description or app.name,
        )
        if ok:
            _record(dest)
            lnk_added += 1

    # 2. 创建演示文档（带合理文件大小与错落修改时间，列表视图更好看）
    doc_added = 0
    for name, kb, hours_ago in DEMO_DOCS:
        dest = desktop / name
        if dest.exists():
            continue
        ext = dest.suffix.lower()
        if ext in (".txt", ".md", ".csv"):
            body = f"# {name}\n用于桌面抽屉视频录屏演示的临时文档。\n"
            dest.write_text(body * max(1, (kb * 1024) // max(1, len(body.encode("utf-8")))), encoding="utf-8")
        else:
            # 演示占位大小，保证系统关联图标与列表文件大小正常显示
            dest.write_bytes(b"DEMO_PLACEHOLDER_" + b"\x00" * max(0, kb * 1024 - 17))
        ts = now - hours_ago * 3600
        try:
            os.utime(dest, (ts, ts))
        except OSError:
            pass
        _record(dest)
        doc_added += 1

    # 3. 创建演示文件夹
    dir_added = 0
    for name, hours_ago in DEMO_FOLDERS:
        dest = desktop / name
        if dest.exists():
            continue
        dest.mkdir(exist_ok=True)
        ts = now - hours_ago * 3600
        try:
            os.utime(dest, (ts, ts))
        except OSError:
            pass
        _record(dest)
        dir_added += 1

    _save_manifest(created)
    print(f"桌面位置：{desktop}")
    print(f"本次新增：{lnk_added} 个软件快捷方式 + {doc_added} 份演示文档 + {dir_added} 个演示文件夹")
    print(f"清单总计：{len(created)} 项（原「桌面文件」完好无损）")
    print(f"拍完清理命令：python tools/demo_mess_desktop.py --clean")


def clean_mess() -> None:
    paths = _load_manifest()
    if not paths:
        print("没有需要清理的演示道具记录。")
        return
    removed = 0
    for raw in paths:
        p = Path(raw)
        if not p.exists():
            continue
        try:
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
            removed += 1
        except OSError as exc:
            print(f"跳过（无法删除）：{p} ({exc})")
    try:
        MANIFEST.unlink(missing_ok=True)
    except OSError:
        pass
    print(f"已清理 {removed} 个演示道具，桌面已恢复。")


def main() -> int:
    if "--clean" in sys.argv:
        clean_mess()
    else:
        create_mess()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
