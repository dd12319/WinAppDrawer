"""业务层：把扫描 / 分类 / 图标 / 启动 / 持久化串起来。

UI 只跟这一层打交道，不直接碰数据库和 Windows API。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

from . import classifier, icons, launcher, scanner, shortcut
from .db import (
    CATEGORY_OTHER, LAYER_APPS, LAYER_DOCS, LAYER_FOLDERS,
    App, Database, DrawerItem, IgnoredEntry,
)

ProgressCb = Callable[[int, int, str], None]


@dataclass
class SyncStats:
    discovered: int = 0
    added: int = 0
    updated: int = 0
    missing: int = 0
    restored: int = 0
    # 用户手动移除过、这次扫描按意愿跳过的（它们不会再自动加回来）
    skipped: int = 0

    @property
    def summary(self) -> str:
        text = (
            f"发现 {self.discovered} 个软件，新增 {self.added} 个，"
            f"更新 {self.updated} 个，失效 {self.missing} 个"
        )
        if self.skipped:
            text += f"，按你的意愿跳过 {self.skipped} 个已移除的"
        return text


@dataclass
class MoveProposal:
    app_id: int
    name: str
    from_category: str
    to_category: str
    reason: str = ""


@dataclass
class SearchHit:
    layer: str
    item_id: int
    name: str
    subtitle: str
    path: str
    icon_source: str


@dataclass
class OrganizePlan:
    proposals: list[MoveProposal] = field(default_factory=list)
    untouched: int = 0

    @property
    def count(self) -> int:
        return len(self.proposals)


class Library:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ------------------------------------------------------------ 扫描入库
    def sync_from_system(self, progress: Optional[ProgressCb] = None) -> SyncStats:
        stats = SyncStats()
        include_admin = self.db.get_bool("include_admin_tools", False)
        discovered = scanner.scan_installed(include_admin)
        stats.discovered = len(discovered)
        if progress:
            progress(0, max(1, len(discovered)), "正在识别软件…")

        existing = self.db.all_apps()
        by_key: dict[str, App] = {}
        for a in existing:
            for k in (a.path, a.lnk_path):
                if k:
                    by_key[os.path.normcase(os.path.normpath(k))] = a

        # 用户手动移除过的软件：扫描时直接跳过。
        # 这是「移除能记住」的关键 —— 少了这一步，每次启动扫描都会把它
        # 重新发现一遍，删掉的图标就自己长回来了。
        ignored = self.db.ignored_keys()

        touched: set[int] = set()
        for item in discovered:
            key = item.dedupe_key()
            if key in ignored:
                stats.skipped += 1
                continue
            old = by_key.get(key)
            if old is None:
                app = App(
                    name=item.name,
                    path=item.target,
                    lnk_path=item.lnk_path,
                    args=item.args,
                    workdir=item.workdir,
                    icon_source=item.icon_source or item.target,
                    category_id=self._auto_category(item),
                    company=item.company,
                    description=item.description,
                    source=item.source,
                    source_group=item.group,
                )
                try:
                    self.db.insert_app(app)
                except Exception:
                    continue
                touched.add(app.id)
                stats.added += 1
            else:
                touched.add(old.id)
                fields: dict[str, object] = {}
                if not old.name_locked and old.name != item.name:
                    fields["name"] = item.name
                if old.company != item.company and item.company:
                    fields["company"] = item.company
                if old.description != item.description and item.description:
                    fields["description"] = item.description
                if item.icon_source and old.icon_source != item.icon_source:
                    fields["icon_source"] = item.icon_source
                if item.lnk_path and old.lnk_path != item.lnk_path:
                    fields["lnk_path"] = item.lnk_path
                if old.missing:
                    fields["missing"] = 0
                    stats.restored += 1
                if fields:
                    # 同目标的另一个条目可能已占用 (path,lnk) 唯一键
                    # （比如 Steam 本体和带参数的 Steam 游戏），撞上就跳过，
                    # 不能让整个扫描崩掉。
                    try:
                        self.db.update_fields(old.id, **fields)
                        stats.updated += 1
                    except Exception:
                        pass

        # 系统里已经找不到的，只标记失效，绝不删除记录
        for a in existing:
            if a.id in touched or a.missing:
                continue
            if not self._still_exists(a):
                self.db.update_fields(a.id, missing=1)
                stats.missing += 1
        return stats

    def _still_exists(self, app: App) -> bool:
        for p in (app.lnk_path, app.path):
            if p and os.path.exists(p):
                return True
        return False

    def _auto_category(self, item: scanner.DiscoveredApp) -> str:
        result = classifier.classify(
            item.name, item.target, item.company, item.description, item.group
        )
        return result.category

    def add_paths(self, paths: Iterable[str]) -> tuple[int, int]:
        """拖入 / 手动添加软件。返回 (新增数, 跳过数)。"""
        added = 0
        skipped = 0
        # 主动拖进来就说明用户又想要它了 → 顺手解除忽略，别被自己的名单挡住
        ignore_keys = self.db.ignored_keys()
        existing_keys: set[str] = set()
        for a in self.db.all_apps():
            for p in (a.path, a.lnk_path):
                if p:
                    existing_keys.add(os.path.normcase(os.path.normpath(p)))

        for item in scanner.scan_paths(list(paths)):
            key = item.dedupe_key()
            if key in ignore_keys:
                self.db.remove_ignored([key])
                ignore_keys.discard(key)
            if key in existing_keys:
                skipped += 1
                continue
            app = App(
                name=item.name,
                path=item.target,
                lnk_path=item.lnk_path,
                args=item.args,
                workdir=item.workdir,
                icon_source=item.icon_source or item.target,
                category_id=self._auto_category(item),
                company=item.company,
                description=item.description,
                source="manual",
            )
            try:
                self.db.insert_app(app)
                existing_keys.add(key)
                if app.lnk_path:
                    existing_keys.add(os.path.normcase(os.path.normpath(app.lnk_path)))
                added += 1
            except Exception:
                skipped += 1
        return added, skipped

    # ------------------------------------------------------ 文档 / 文件夹层同步
    def _sync_layer_items(self, layer: str, discovered: list[scanner.DiscoveredItem]) -> SyncStats:
        stats = SyncStats(discovered=len(discovered))
        existing = self.db.all_items(layer)
        by_key: dict[str, DrawerItem] = {
            os.path.normcase(os.path.normpath(it.path)): it for it in existing if it.path
        }
        ignored = self.db.ignored_keys()
        touched: set[int] = set()

        for item in discovered:
            key = item.dedupe_key()
            if key in ignored:
                stats.skipped += 1
                continue
            old = by_key.get(key)
            if old is None:
                entry = DrawerItem(
                    layer=layer,
                    name=item.name,
                    path=item.path,
                    ext=item.ext,
                    doc_group=item.doc_group,
                    file_size=item.file_size,
                    mtime=item.mtime,
                    source=item.source,
                )
                try:
                    self.db.insert_item(entry)
                    touched.add(entry.id)
                    stats.added += 1
                except Exception:
                    continue
            else:
                touched.add(old.id)
                fields: dict[str, object] = {}
                if not old.name_locked and old.name != item.name:
                    fields["name"] = item.name
                if old.ext != item.ext:
                    fields["ext"] = item.ext
                if old.doc_group != item.doc_group and item.doc_group:
                    fields["doc_group"] = item.doc_group
                if old.file_size != item.file_size:
                    fields["file_size"] = item.file_size
                if abs(old.mtime - item.mtime) > 0.5:
                    fields["mtime"] = item.mtime
                if old.missing:
                    fields["missing"] = 0
                    stats.restored += 1
                if fields:
                    try:
                        self.db.update_item_fields(old.id, **fields)
                        stats.updated += 1
                    except Exception:
                        pass

        # 桌面自动同步项如果已从桌面移除/改名，自动清理；手动添加项则标记失效保留记录
        for it in existing:
            if it.id in touched:
                continue
            if it.source == "desktop":
                self.db.delete_item(it.id)
                stats.missing += 1
            elif not os.path.exists(it.path):
                if not it.missing:
                    self.db.update_item_fields(it.id, missing=1)
                    stats.missing += 1
            elif it.missing:
                self.db.update_item_fields(it.id, missing=0)
                stats.restored += 1
        return stats

    def sync_desktop_docs(self) -> SyncStats:
        if not self.db.get_bool("sync_desktop_docs", True):
            return SyncStats()
        return self._sync_layer_items(LAYER_DOCS, scanner.scan_desktop_docs())

    def sync_desktop_folders(self) -> SyncStats:
        if not self.db.get_bool("sync_desktop_folders", True):
            return SyncStats()
        return self._sync_layer_items(LAYER_FOLDERS, scanner.scan_desktop_folders())

    def sync_desktop_layers(self) -> tuple[SyncStats, SyncStats]:
        return self.sync_desktop_docs(), self.sync_desktop_folders()

    def add_items(
        self,
        paths: Iterable[str],
        target_layer: Optional[str] = None,
    ) -> dict[str, int]:
        """智能拖入/添加：自动识别软件、文档、文件夹并路由到对应抽屉层。"""
        counts = {LAYER_APPS: 0, LAYER_DOCS: 0, LAYER_FOLDERS: 0, "skipped": 0}
        app_candidates: list[str] = []
        item_candidates: list[scanner.DiscoveredItem] = []

        for raw in paths:
            if not raw or not os.path.exists(raw):
                counts["skipped"] += 1
                continue
            p = os.path.abspath(raw)
            low = p.lower()

            if os.path.isdir(p):
                # 在软件层拖入含快捷方式/程序的目录时仍兼容原行为，否则当文件夹收进第三层
                if target_layer == LAYER_APPS:
                    found_apps = scanner.scan_paths([p])
                    if found_apps:
                        app_candidates.append(p)
                        continue
                di = scanner.make_discovered_item(p, source="manual", force_layer=LAYER_FOLDERS)
                if di:
                    item_candidates.append(di)
                else:
                    counts["skipped"] += 1
                continue

            if low.endswith((".exe", ".com", ".bat", ".cmd")):
                app_candidates.append(p)
                continue

            if low.endswith(".lnk"):
                info = shortcut.resolve_shortcut(p)
                tgt = info.get("target", "")
                if tgt and os.path.isdir(tgt):
                    di = scanner.make_discovered_item(p, source="manual", force_layer=LAYER_FOLDERS)
                    if di:
                        item_candidates.append(di)
                        continue
                if tgt and scanner._is_excluded_target(tgt):  # noqa: SLF001
                    di = scanner.make_discovered_item(p, source="manual", force_layer=LAYER_DOCS)
                    if di:
                        item_candidates.append(di)
                        continue
                app_candidates.append(p)
                continue

            # 普通文档/文件 -> 第二层文档
            di = scanner.make_discovered_item(p, source="manual", force_layer=LAYER_DOCS)
            if di:
                item_candidates.append(di)
            else:
                counts["skipped"] += 1

        if app_candidates:
            a_added, a_skipped = self.add_paths(app_candidates)
            counts[LAYER_APPS] += a_added
            counts["skipped"] += a_skipped

        if item_candidates:
            ignore_keys = self.db.ignored_keys()
            existing_by_layer = {
                LAYER_DOCS: {
                    os.path.normcase(os.path.normpath(it.path))
                    for it in self.db.all_items(LAYER_DOCS)
                },
                LAYER_FOLDERS: {
                    os.path.normcase(os.path.normpath(it.path))
                    for it in self.db.all_items(LAYER_FOLDERS)
                },
            }
            for di in item_candidates:
                key = di.dedupe_key()
                if key in ignore_keys:
                    self.db.remove_ignored([key])
                    ignore_keys.discard(key)
                if key in existing_by_layer.get(di.layer, set()):
                    counts["skipped"] += 1
                    continue
                entry = DrawerItem(
                    layer=di.layer,
                    name=di.name,
                    path=di.path,
                    ext=di.ext,
                    doc_group=di.doc_group,
                    file_size=di.file_size,
                    mtime=di.mtime,
                    source="manual",
                )
                try:
                    self.db.insert_item(entry)
                    existing_by_layer.setdefault(di.layer, set()).add(key)
                    counts[di.layer] += 1
                except Exception:
                    counts["skipped"] += 1
        return counts

    def launch_item(self, item: DrawerItem) -> bool:
        if not item.path or not os.path.exists(item.path):
            self.db.update_item_fields(item.id, missing=1)
            return False
        ok = launcher.launch_file(item.path)
        if ok:
            self.db.touch_item_launch(item.id)
        return ok

    def open_item_location(self, item: DrawerItem) -> None:
        if item.path:
            launcher.open_location(item.path)

    def rename_item(self, item_id: int, new_name: str) -> bool:
        new_name = new_name.strip()
        if not new_name:
            return False
        self.db.update_item_fields(item_id, name=new_name, name_locked=1)
        return True

    def toggle_item_favorite(self, item_id: int) -> bool:
        it = self.db.item_by_id(item_id)
        if not it:
            return False
        val = 0 if it.favorite else 1
        self.db.update_item_fields(item_id, favorite=val)
        return bool(val)

    def remove_item(self, item_id: int) -> None:
        it = self.db.item_by_id(item_id)
        if it is not None and it.source == "desktop":
            self.db.add_ignored_item(it)
        self.db.delete_item(item_id)

    def reorder_items(self, ordered_ids: Iterable[int]) -> None:
        self.db.set_item_order(ordered_ids)

    # ------------------------------------------------------------ 一键整理
    def plan_organize(self) -> OrganizePlan:
        plan = OrganizePlan()
        for app in self.db.all_apps():
            if app.user_modified:
                # 用户手动放过的位置，永远不再自动移动
                plan.untouched += 1
                continue
            result = classifier.classify(
                app.name, app.path, app.company, app.description, app.source_group
            )
            if result.category != app.category_id:
                plan.proposals.append(
                    MoveProposal(
                        app_id=app.id,
                        name=app.name,
                        from_category=self.db.category_name(app.category_id),
                        to_category=result.category,
                        reason=result.reason,
                    )
                )
        plan.proposals.sort(key=lambda p: (p.to_category, p.name.lower()))
        return plan

    def apply_organize(self, proposals: Iterable[MoveProposal]) -> int:
        n = 0
        for p in proposals:
            self.db.update_fields(
                p.app_id, category_id=p.to_category, user_modified=0
            )
            n += 1
        return n

    # ---------------------------------------------------------------- 启动
    def launch(self, app: App) -> bool:
        path = app.lnk_path or app.path
        if not path or not os.path.exists(path):
            # 快捷方式被删了，但 exe 还在，退回直接跑 exe
            if app.path and os.path.exists(app.path):
                path = app.path
            else:
                return False
        if path.lower().endswith(".lnk"):
            ok = launcher.launch_shortcut(path)
        else:
            ok = launcher.launch_executable(path, app.args, app.workdir)
        if ok:
            self.db.touch_launch(app.id)
        return ok

    # ------------------------------------------------------------ 手动修改
    def move_to_category(self, app_id: int, category_id: str) -> None:
        """用户手动分类优先级最高，从此不参与自动整理。"""
        self.db.update_fields(
            app_id, category_id=category_id, user_modified=1
        )

    def rename(self, app_id: int, new_name: str) -> bool:
        new_name = new_name.strip()
        if not new_name:
            return False
        self.db.update_fields(app_id, name=new_name, name_locked=1)
        return True

    def remove(self, app_id: int) -> None:
        """从抽屉里移除。

        除了删记录，还要把它的路径写进「忽略名单」—— 否则下次启动扫描会
        重新发现这个软件，它又自己冒出来了。软件本身绝不会被卸载、
        也不会动到任何文件。
        """
        app = self.db.app_by_id(app_id)
        if app is not None:
            self.db.add_ignored(app)
        self.db.delete_app(app_id)

    # ---------------------------------------------------------- 已移除的软件
    def list_ignored(self) -> list[IgnoredEntry]:
        return self.db.list_ignored()

    def count_ignored(self) -> int:
        return self.db.count_ignored()

    def restore_ignored(self, keys: Optional[Iterable[str]] = None) -> int:
        """把移除过的软件放回抽屉，返回解除的条目数。

        ``keys=None`` 表示全部恢复。解除之后要跑一次 ``sync_from_system()``
        才会真的重新出现在抽屉里。
        """
        if keys is None:
            return self.db.clear_ignored()
        return self.db.remove_ignored(list(keys))

    def toggle_favorite(self, app_id: int) -> bool:
        app = self.db.app_by_id(app_id)
        if not app:
            return False
        value = 0 if app.favorite else 1
        self.db.update_fields(app_id, favorite=value)
        return bool(value)

    def reorder(self, ordered_ids: Iterable[int]) -> None:
        self.db.set_order(ordered_ids)

    def reset_user_layout(self) -> int:
        """把所有软件交还给自动整理（用户手动标记全部解除）。"""
        n = 0
        for app in self.db.all_apps():
            if app.user_modified or app.name_locked:
                self.db.update_fields(app.id, user_modified=0, name_locked=0)
                n += 1
        return n

    # ------------------------------------------------------------ 桌面快捷方式
    def create_desktop_shortcut(self, app: App) -> tuple[bool, str, bool]:
        return shortcut.create_desktop_shortcut(
            name=app.name,
            target=app.path or app.lnk_path,
            args=app.args,
            workdir=app.workdir,
            icon=app.icon_source,
            description=app.description or app.name,
            skip_if_exists=True,
        )

    def open_location(self, app: App) -> None:
        target = app.lnk_path or app.path
        launcher.open_location(target)

    def warm_icons(self, progress: Optional[ProgressCb] = None) -> int:
        targets: list[object] = list(self.db.all_apps()) + list(self.db.all_items())
        return icons.warmup(targets, progress)

    def search(self, keyword: str) -> list[App]:
        kw = (keyword or "").strip().lower()
        if not kw:
            return []
        apps = self.db.all_apps()

        def score(a: App) -> tuple[int, int, str]:
            name = a.name.lower()
            if name.startswith(kw):
                rank = 0
            elif kw in name:
                rank = 1
            elif kw in (a.company or "").lower():
                rank = 2
            elif kw in (a.path or "").lower():
                rank = 3
            else:
                rank = 99
            return (rank, len(name), name)

        hits = [a for a in apps if score(a)[0] < 99]
        hits.sort(key=score)
        return hits[:60]

    def search_all(self, keyword: str) -> list[SearchHit]:
        """跨三层搜索（软件 + 文档 + 文件夹），支持扩展名与中文类型词命中。"""
        kw = (keyword or "").strip().lower()
        if not kw:
            return []

        scored: list[tuple[tuple[int, int, str], SearchHit]] = []

        # 1. 软件层
        for a in self.db.all_apps():
            name = a.name.lower()
            if name.startswith(kw):
                rank = 0
            elif kw in name:
                rank = 1
            elif kw in (a.company or "").lower():
                rank = 2
            elif kw in (a.path or "").lower():
                rank = 3
            else:
                continue
            cat = self.db.category_name(a.category_id)
            scored.append((
                (rank, len(name), name),
                SearchHit(
                    layer=LAYER_APPS,
                    item_id=a.id,
                    name=a.name,
                    subtitle=f"软件 · {cat}",
                    path=a.path or a.lnk_path,
                    icon_source=a.icon_source or a.path,
                ),
            ))

        # 2. 文档层 + 3. 文件夹层
        for it in self.db.all_items():
            name = it.name.lower()
            ext = (it.ext or "").lower()
            grp = (it.doc_group or "").lower()
            if name.startswith(kw):
                rank = 0
            elif kw in name:
                rank = 1
            elif ext and (kw == ext or kw == ext.lstrip(".")):
                rank = 2
            elif grp and kw in grp:
                rank = 2
            elif it.layer == LAYER_FOLDERS and kw in ("文件夹", "目录", "folder"):
                rank = 2
            elif kw in (it.path or "").lower():
                rank = 3
            else:
                continue
            sub = (
                f"文档 · {it.doc_group}"
                if it.layer == LAYER_DOCS
                else ("文件夹 · 桌面" if it.source == "desktop" else "文件夹 · 已添加")
            )
            scored.append((
                (rank, len(name), name),
                SearchHit(
                    layer=it.layer,
                    item_id=it.id,
                    name=it.name,
                    subtitle=sub,
                    path=it.path,
                    icon_source=it.path,
                ),
            ))

        scored.sort(key=lambda pair: pair[0])
        return [hit for _, hit in scored[:80]]
