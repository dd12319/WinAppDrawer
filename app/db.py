"""SQLite 数据层。

三张表：apps / categories / settings，字段按需求文档第十八章落地。
软件只写自己的库，不碰 Windows 里任何软件与文件。
"""
from __future__ import annotations

import os
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from .paths import db_path

# 虚拟分类（不落库、不可删除、不参与自动整理）
CAT_ALL = "all"
CAT_FAVORITE = "fav"
CAT_RECENT = "recent"

VIRTUAL_CATEGORY_IDS = (CAT_ALL, CAT_FAVORITE, CAT_RECENT)

# 三层抽屉定义：第一层软件 / 第二层文档 / 第三层文件夹
LAYER_APPS = "apps"
LAYER_DOCS = "docs"
LAYER_FOLDERS = "folders"
ALL_LAYERS = (LAYER_APPS, LAYER_DOCS, LAYER_FOLDERS)
LAYER_LABELS = {
    LAYER_APPS: "软件",
    LAYER_DOCS: "文档",
    LAYER_FOLDERS: "文件夹",
}

# 第二层（文档）自动分组
DOC_GROUP_SPREADSHEET = "表格"
DOC_GROUP_WORD = "文档"
DOC_GROUP_TEXT = "记事本"
DOC_GROUP_PDF = "PDF"
DOC_GROUP_PPT = "演示"
DOC_GROUP_OTHER = "其他"
DOC_GROUPS: tuple[str, ...] = (
    DOC_GROUP_SPREADSHEET,
    DOC_GROUP_WORD,
    DOC_GROUP_TEXT,
    DOC_GROUP_PDF,
    DOC_GROUP_PPT,
    DOC_GROUP_OTHER,
)

# 第三层（文件夹）来源分组
FOLDER_GROUP_DESKTOP = "desktop"
FOLDER_GROUP_MANUAL = "manual"

# 文档第四章的默认分类，首次初始化时写入
DEFAULT_CATEGORIES: list[tuple[str, str, int]] = [
    ("常用", "star", 0),
    ("办公", "doc", 10),
    ("浏览器", "globe", 20),
    ("AI", "spark", 30),
    ("开发", "code", 40),
    ("社交", "chat", 50),
    ("娱乐", "play", 60),
    ("设计", "palette", 70),
    ("系统工具", "gear", 80),
    ("其他", "dots", 900),
]

CATEGORY_OTHER = "其他"

DEFAULT_SETTINGS: dict[str, str] = {
    "window_x": "",
    "window_y": "",
    "window_w": "300",
    "window_h": "620",
    # 面板底色的不透明度（百分比）。数值越小越透，100 = 完全不透明。
    # v1.0.1 之前用的是 "opacity"，语义正好相反且默认 88（几乎纯黑），已废弃。
    "panel_alpha": "45",
    "corner_radius": "18",
    "blur_enabled": "1",
    "theme": "dark",
    "always_on_top": "1",
    "startup": "0",
    # 抽屉模式：贴边收起，只在屏幕边缘留一个把手。
    # edge_dock_side 只支持 left / right（把手是竖向的）。
    "edge_dock_enabled": "0",
    "edge_dock_side": "left",
    "edge_dock_width": "30",
    "edge_dock_hover_open": "0",
    "edge_dock_auto_collapse": "1",
    "auto_hide_fullscreen": "1",
    "hotkey": "Ctrl+Space",
    "tile_size": "medium",
    "sort_mode": "manual",
    "active_layer": LAYER_APPS,
    "docs_view_mode": "list",
    "folders_view_mode": "grid",
    "collapse_on_launch": "0",
    "sync_desktop_docs": "1",
    "sync_desktop_folders": "1",
    "include_admin_tools": "0",
    "tray_tip_shown": "0",
    "first_run_done": "0",
}


def _now() -> float:
    return time.time()


@dataclass
class Category:
    id: str
    name: str
    icon: str = "dots"
    sort_order: int = 0
    is_virtual: bool = False
    count: int = 0


@dataclass
class App:
    id: int = 0
    name: str = ""
    path: str = ""
    lnk_path: str = ""
    args: str = ""
    workdir: str = ""
    icon_source: str = ""
    icon_key: str = ""
    category_id: str = ""
    sort_order: int = 0
    favorite: int = 0
    user_modified: int = 0
    name_locked: int = 0
    last_used: float = 0.0
    launch_count: int = 0
    company: str = ""
    description: str = ""
    source: str = ""
    source_group: str = ""
    missing: int = 0
    created_at: float = field(default_factory=_now)

    @property
    def launch_path(self) -> str:
        """真正用于启动的路径：优先快捷方式，其次直接跑 exe。"""
        return self.lnk_path or self.path


@dataclass
class DrawerItem:
    """第二层（文档）与第三层（文件夹）条目。"""

    id: int = 0
    layer: str = LAYER_DOCS
    name: str = ""
    path: str = ""
    ext: str = ""
    doc_group: str = DOC_GROUP_OTHER
    sort_order: int = 0
    favorite: int = 0
    name_locked: int = 0
    last_used: float = 0.0
    launch_count: int = 0
    file_size: int = 0
    mtime: float = 0.0
    source: str = "desktop"
    missing: int = 0
    created_at: float = field(default_factory=_now)

    @property
    def icon_source(self) -> str:
        return self.path

    @property
    def launch_path(self) -> str:
        return self.path


@dataclass
class IgnoredEntry:
    """被用户手动移除、并且扫描时不再自动加回来的条目（软件 / 文档 / 文件夹）。"""

    key: str = ""
    name: str = ""
    path: str = ""
    lnk_path: str = ""
    removed_at: float = 0.0
    layer: str = LAYER_APPS


def _norm_key(path: str) -> str:
    """把路径归一化成「比对用的键」。

    必须和 ``scanner.DiscoveredApp.dedupe_key()`` 用同一套规则，
    否则「记住的」和「扫描发现的」对不上，删掉的东西还是会自己冒出来。
    """
    if not path:
        return ""
    try:
        return os.path.normcase(os.path.normpath(path))
    except Exception:
        return path.lower()


class Database:
    def __init__(self, path: Optional[str] = None) -> None:
        self._path = str(path or db_path())
        self.conn = sqlite3.connect(self._path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._create_schema()
        self._migrate()
        self._seed()

    # ---------------------------------------------------------------- schema
    def _create_schema(self) -> None:
        c = self.conn
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS categories (
                id          TEXT PRIMARY KEY,
                name        TEXT NOT NULL,
                icon        TEXT DEFAULT 'dots',
                sort_order  INTEGER DEFAULT 0,
                is_system   INTEGER DEFAULT 0
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS apps (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                name          TEXT NOT NULL,
                path          TEXT DEFAULT '',
                lnk_path      TEXT DEFAULT '',
                args          TEXT DEFAULT '',
                workdir       TEXT DEFAULT '',
                icon_source   TEXT DEFAULT '',
                icon_key      TEXT DEFAULT '',
                category_id   TEXT DEFAULT '',
                sort_order    INTEGER DEFAULT 0,
                favorite      INTEGER DEFAULT 0,
                user_modified INTEGER DEFAULT 0,
                name_locked   INTEGER DEFAULT 0,
                last_used     REAL DEFAULT 0,
                launch_count  INTEGER DEFAULT 0,
                company       TEXT DEFAULT '',
                description   TEXT DEFAULT '',
                source        TEXT DEFAULT '',
                source_group  TEXT DEFAULT '',
                missing       INTEGER DEFAULT 0,
                created_at    REAL DEFAULT 0
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key   TEXT PRIMARY KEY,
                value TEXT
            )
            """
        )
        # 用户手动「从抽屉移除」过的软件。
        # 存的是归一化后的路径，扫描时命中就跳过 —— 否则下次启动扫描
        # 又会把这个软件发现一遍，删掉的图标就自己长回来了。
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS ignored (
                key        TEXT PRIMARY KEY,
                name       TEXT DEFAULT '',
                path       TEXT DEFAULT '',
                lnk_path   TEXT DEFAULT '',
                removed_at REAL DEFAULT 0,
                layer      TEXT DEFAULT 'apps'
            )
            """
        )
        # 第二层（文档）与第三层（文件夹）数据表，与 apps 解耦，老数据零风险
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS drawer_items (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                layer         TEXT NOT NULL,
                name          TEXT NOT NULL,
                path          TEXT NOT NULL,
                ext           TEXT DEFAULT '',
                doc_group     TEXT DEFAULT '其他',
                sort_order    INTEGER DEFAULT 0,
                favorite      INTEGER DEFAULT 0,
                name_locked   INTEGER DEFAULT 0,
                last_used     REAL DEFAULT 0,
                launch_count  INTEGER DEFAULT 0,
                file_size     INTEGER DEFAULT 0,
                mtime         REAL DEFAULT 0,
                source        TEXT DEFAULT 'desktop',
                missing       INTEGER DEFAULT 0,
                created_at    REAL DEFAULT 0
            )
            """
        )
        c.execute("CREATE INDEX IF NOT EXISTS idx_apps_cat ON apps(category_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_apps_path ON apps(path)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_items_layer ON drawer_items(layer)")
        c.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_items_uniq "
            "ON drawer_items(layer, lower(path))"
        )
        # 同一个真实程序不重复入账（按小写路径唯一）
        c.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_apps_uniq "
            "ON apps(lower(path), lower(lnk_path))"
        )
        c.commit()

    def _migrate(self) -> None:
        """老版本数据库缺列时补上，绝不丢用户已有数据。"""
        existing = {
            r["name"]
            for r in self.conn.execute("PRAGMA table_info(apps)").fetchall()
        }
        additions = {
            "name_locked": "INTEGER DEFAULT 0",
            "source_group": "TEXT DEFAULT ''",
        }
        for column, ddl in additions.items():
            if column not in existing:
                self.conn.execute(f"ALTER TABLE apps ADD COLUMN {column} {ddl}")
        ign_cols = {
            r["name"]
            for r in self.conn.execute("PRAGMA table_info(ignored)").fetchall()
        }
        if "layer" not in ign_cols:
            self.conn.execute("ALTER TABLE ignored ADD COLUMN layer TEXT DEFAULT 'apps'")
        # v1.0.2：旧的 "opacity"（数值越大越不透明、默认 88，视觉上几乎纯黑）
        # 换成语义相反的 "panel_alpha"（数值越小越透），旧值直接丢弃，
        # 由 _seed 补上新的默认值。
        self.conn.execute("DELETE FROM settings WHERE key='opacity'")

        # v1.1.0：抽屉模式的默认停靠边由「右侧」改成「左侧」，并新增了把手宽度等设置。
        # 老库里如果连 edge_dock_width 这个键都没有，说明用户从没用过抽屉模式，
        # 那它的 edge_dock_side='right' 只是旧版本的默认值，顺手纠正成新默认值，
        # 免得用户开启抽屉后发现跑到了屏幕右边。
        fresh = self.conn.execute(
            "SELECT COUNT(*) AS n FROM settings WHERE key='edge_dock_width'"
        ).fetchone()
        if fresh["n"] == 0:
            self.conn.execute(
                "UPDATE settings SET value='left' "
                "WHERE key='edge_dock_side' AND value='right'"
            )
        self.conn.commit()

    def _seed(self) -> None:
        rows = self.conn.execute("SELECT COUNT(*) AS n FROM categories").fetchone()
        if rows["n"] == 0:
            for name, icon, order in DEFAULT_CATEGORIES:
                self.conn.execute(
                    "INSERT OR IGNORE INTO categories(id,name,icon,sort_order,is_system) "
                    "VALUES(?,?,?,?,1)",
                    (name, name, icon, order),
                )
            self.conn.commit()
        for k, v in DEFAULT_SETTINGS.items():
            self.conn.execute(
                "INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v)
            )
        self.conn.commit()

    # ------------------------------------------------------------- settings
    def get(self, key: str, default: str = "") -> str:
        row = self.conn.execute(
            "SELECT value FROM settings WHERE key=?", (key,)
        ).fetchone()
        if row is None or row["value"] is None or row["value"] == "":
            return DEFAULT_SETTINGS.get(key, default)
        return str(row["value"])

    def get_int(self, key: str, default: int = 0) -> int:
        try:
            return int(self.get(key, str(default)))
        except (TypeError, ValueError):
            return default

    def get_bool(self, key: str, default: bool = False) -> bool:
        v = self.get(key, "1" if default else "0")
        return str(v) in ("1", "true", "True", "yes")

    def set(self, key: str, value: Any) -> None:
        self.conn.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )
        self.conn.commit()

    def set_many(self, values: dict[str, Any]) -> None:
        for k, v in values.items():
            self.conn.execute(
                "INSERT INTO settings(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (k, str(v)),
            )
        self.conn.commit()

    # ----------------------------------------------------------- categories
    def categories(self) -> list[Category]:
        rows = self.conn.execute(
            "SELECT * FROM categories ORDER BY sort_order, name"
        ).fetchall()
        return [
            Category(
                id=r["id"],
                name=r["name"],
                icon=r["icon"] or "dots",
                sort_order=r["sort_order"] or 0,
                is_virtual=False,
            )
            for r in rows
        ]

    def category_name(self, cid: str) -> str:
        if cid == CAT_ALL:
            return "全部"
        if cid == CAT_FAVORITE:
            return "收藏"
        if cid == CAT_RECENT:
            return "最近使用"
        row = self.conn.execute(
            "SELECT name FROM categories WHERE id=?", (cid,)
        ).fetchone()
        return row["name"] if row else CATEGORY_OTHER

    def add_category(self, name: str, icon: str = "dots") -> str:
        name = name.strip()
        if not name:
            raise ValueError("分类名不能为空")
        exists = self.conn.execute(
            "SELECT id FROM categories WHERE name=?", (name,)
        ).fetchone()
        if exists:
            return exists["id"]
        nxt = self.conn.execute(
            "SELECT COALESCE(MAX(sort_order),0)+10 AS o FROM categories"
        ).fetchone()["o"]
        self.conn.execute(
            "INSERT INTO categories(id,name,icon,sort_order,is_system) VALUES(?,?,?,?,0)",
            (name, name, icon, nxt),
        )
        self.conn.commit()
        return name

    def rename_category(self, cid: str, new_name: str) -> None:
        new_name = new_name.strip()
        if not new_name or cid in VIRTUAL_CATEGORY_IDS:
            return
        self.conn.execute(
            "UPDATE categories SET name=? WHERE id=?", (new_name, cid)
        )
        self.conn.commit()

    def delete_category(self, cid: str) -> None:
        """删除分类，其中软件回落到「其他」，绝不删除软件记录本身。"""
        if cid in VIRTUAL_CATEGORY_IDS:
            return
        self.conn.execute(
            "UPDATE apps SET category_id=? WHERE category_id=?", (CATEGORY_OTHER, cid)
        )
        self.conn.execute("DELETE FROM categories WHERE id=?", (cid,))
        self.conn.commit()

    def reorder_categories(self, ordered_ids: Iterable[str]) -> None:
        for i, cid in enumerate(ordered_ids):
            self.conn.execute(
                "UPDATE categories SET sort_order=? WHERE id=?", (i * 10, cid)
            )
        self.conn.commit()

    # ----------------------------------------------------------------- apps
    @staticmethod
    def _row_to_app(r: sqlite3.Row) -> App:
        return App(
            id=r["id"],
            name=r["name"],
            path=r["path"] or "",
            lnk_path=r["lnk_path"] or "",
            args=r["args"] or "",
            workdir=r["workdir"] or "",
            icon_source=r["icon_source"] or "",
            icon_key=r["icon_key"] or "",
            category_id=r["category_id"] or CATEGORY_OTHER,
            sort_order=r["sort_order"] or 0,
            favorite=r["favorite"] or 0,
            user_modified=r["user_modified"] or 0,
            name_locked=r["name_locked"] or 0,
            last_used=r["last_used"] or 0.0,
            launch_count=r["launch_count"] or 0,
            company=r["company"] or "",
            description=r["description"] or "",
            source=r["source"] or "",
            source_group=r["source_group"] or "",
            missing=r["missing"] or 0,
            created_at=r["created_at"] or 0.0,
        )

    def all_apps(self) -> list[App]:
        rows = self.conn.execute("SELECT * FROM apps").fetchall()
        return [self._row_to_app(r) for r in rows]

    def _sort_mode(self) -> str:
        """图标排序方式：manual=手动拖拽顺序（默认），usage=按使用次数排。"""
        r = self.conn.execute(
            "SELECT value FROM settings WHERE key='sort_mode'"
        ).fetchone()
        return (r[0] if r and r[0] else "manual")

    def apps_in(self, category_id: str) -> list[App]:
        # sort_mode=usage 时，越常用的排越前：先比次数，再比最近使用时间。
        if self._sort_mode() == "usage":
            usage_order = "ORDER BY launch_count DESC, last_used DESC, name COLLATE NOCASE"
        else:
            usage_order = "ORDER BY sort_order, name COLLATE NOCASE"
        if category_id == CAT_FAVORITE:
            rows = self.conn.execute(
                "SELECT * FROM apps WHERE favorite=1 ORDER BY name COLLATE NOCASE"
            ).fetchall()
        elif category_id == CAT_RECENT:
            rows = self.conn.execute(
                "SELECT * FROM apps WHERE last_used>0 "
                "ORDER BY last_used DESC LIMIT 20"
            ).fetchall()
        elif category_id == CAT_ALL:
            rows = self.conn.execute(
                f"SELECT * FROM apps {usage_order}"
            ).fetchall()
        else:
            rows = self.conn.execute(
                f"SELECT * FROM apps WHERE category_id=? {usage_order}",
                (category_id,),
            ).fetchall()
        return [self._row_to_app(r) for r in rows]

    def app_by_id(self, app_id: int) -> Optional[App]:
        r = self.conn.execute("SELECT * FROM apps WHERE id=?", (app_id,)).fetchone()
        return self._row_to_app(r) if r else None

    def find_by_target(self, target: str) -> Optional[App]:
        if not target:
            return None
        r = self.conn.execute(
            "SELECT * FROM apps WHERE lower(path)=lower(?) OR lower(lnk_path)=lower(?) "
            "LIMIT 1",
            (target, target),
        ).fetchone()
        return self._row_to_app(r) if r else None

    def count(self, category_id: str | None = None) -> int:
        if category_id is None or category_id == CAT_ALL:
            return self.conn.execute("SELECT COUNT(*) AS n FROM apps").fetchone()["n"]
        if category_id == CAT_FAVORITE:
            return self.conn.execute(
                "SELECT COUNT(*) AS n FROM apps WHERE favorite=1"
            ).fetchone()["n"]
        if category_id == CAT_RECENT:
            return self.conn.execute(
                "SELECT COUNT(*) AS n FROM apps WHERE last_used>0"
            ).fetchone()["n"]
        return self.conn.execute(
            "SELECT COUNT(*) AS n FROM apps WHERE category_id=?", (category_id,)
        ).fetchone()["n"]

    def counts_by_category(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in self.conn.execute(
            "SELECT category_id, COUNT(*) AS n FROM apps GROUP BY category_id"
        ).fetchall():
            out[r["category_id"]] = r["n"]
        out[CAT_ALL] = self.conn.execute(
            "SELECT COUNT(*) AS n FROM apps"
        ).fetchone()["n"]
        out[CAT_FAVORITE] = self.conn.execute(
            "SELECT COUNT(*) AS n FROM apps WHERE favorite=1"
        ).fetchone()["n"]
        out[CAT_RECENT] = self.conn.execute(
            "SELECT COUNT(*) AS n FROM apps WHERE last_used>0"
        ).fetchone()["n"]
        return out

    def insert_app(self, app: App) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO apps(name,path,lnk_path,args,workdir,icon_source,icon_key,
                             category_id,sort_order,favorite,user_modified,name_locked,
                             last_used,launch_count,company,description,source,
                             source_group,missing,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                app.name, app.path, app.lnk_path, app.args, app.workdir,
                app.icon_source, app.icon_key, app.category_id or CATEGORY_OTHER,
                app.sort_order, app.favorite, app.user_modified, app.name_locked,
                app.last_used, app.launch_count, app.company, app.description,
                app.source, app.source_group, app.missing, app.created_at,
            ),
        )
        self.conn.commit()
        app.id = int(cur.lastrowid or 0)
        return app.id

    def update_fields(self, app_id: int, **fields: Any) -> None:
        allowed = {
            "name", "path", "lnk_path", "args", "workdir", "icon_source",
            "icon_key", "category_id", "sort_order", "favorite",
            "user_modified", "name_locked", "last_used", "launch_count",
            "company", "description", "source", "source_group", "missing",
        }
        keys = [k for k in fields if k in allowed]
        if not keys:
            return
        sets = ", ".join(f"{k}=?" for k in keys)
        self.conn.execute(
            f"UPDATE apps SET {sets} WHERE id=?",
            [fields[k] for k in keys] + [app_id],
        )
        self.conn.commit()

    def delete_app(self, app_id: int) -> None:
        """只从本软件的库里删除记录，绝不卸载用户软件。"""
        self.conn.execute("DELETE FROM apps WHERE id=?", (app_id,))
        self.conn.commit()

    # ------------------------------------------------------- 文档 / 文件夹条目
    @staticmethod
    def _row_to_item(r: sqlite3.Row) -> DrawerItem:
        return DrawerItem(
            id=r["id"],
            layer=r["layer"],
            name=r["name"],
            path=r["path"] or "",
            ext=r["ext"] or "",
            doc_group=r["doc_group"] or DOC_GROUP_OTHER,
            sort_order=r["sort_order"] or 0,
            favorite=r["favorite"] or 0,
            name_locked=r["name_locked"] or 0,
            last_used=r["last_used"] or 0.0,
            launch_count=r["launch_count"] or 0,
            file_size=r["file_size"] or 0,
            mtime=r["mtime"] or 0.0,
            source=r["source"] or "desktop",
            missing=r["missing"] or 0,
            created_at=r["created_at"] or 0.0,
        )

    def all_items(self, layer: Optional[str] = None) -> list[DrawerItem]:
        if layer:
            rows = self.conn.execute(
                "SELECT * FROM drawer_items WHERE layer=?", (layer,)
            ).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM drawer_items").fetchall()
        return [self._row_to_item(r) for r in rows]

    def items_in(self, layer: str, filter_id: str = CAT_ALL) -> list[DrawerItem]:
        if self._sort_mode() == "usage":
            order = "ORDER BY launch_count DESC, last_used DESC, mtime DESC, name COLLATE NOCASE"
        else:
            order = "ORDER BY sort_order, mtime DESC, name COLLATE NOCASE"
        if filter_id == CAT_FAVORITE:
            rows = self.conn.execute(
                "SELECT * FROM drawer_items WHERE layer=? AND favorite=1 "
                "ORDER BY mtime DESC, name COLLATE NOCASE",
                (layer,),
            ).fetchall()
        elif filter_id == CAT_RECENT:
            rows = self.conn.execute(
                "SELECT * FROM drawer_items WHERE layer=? AND last_used>0 "
                "ORDER BY last_used DESC LIMIT 20",
                (layer,),
            ).fetchall()
        elif filter_id == CAT_ALL or not filter_id:
            rows = self.conn.execute(
                f"SELECT * FROM drawer_items WHERE layer=? {order}",
                (layer,),
            ).fetchall()
        elif layer == LAYER_FOLDERS and filter_id in (FOLDER_GROUP_DESKTOP, FOLDER_GROUP_MANUAL):
            rows = self.conn.execute(
                f"SELECT * FROM drawer_items WHERE layer=? AND source=? {order}",
                (layer, filter_id),
            ).fetchall()
        else:
            rows = self.conn.execute(
                f"SELECT * FROM drawer_items WHERE layer=? AND doc_group=? {order}",
                (layer, filter_id),
            ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def item_by_id(self, item_id: int) -> Optional[DrawerItem]:
        r = self.conn.execute(
            "SELECT * FROM drawer_items WHERE id=?", (item_id,)
        ).fetchone()
        return self._row_to_item(r) if r else None

    def item_count(self, layer: str, filter_id: str | None = None) -> int:
        if filter_id is None or filter_id == CAT_ALL:
            return self.conn.execute(
                "SELECT COUNT(*) AS n FROM drawer_items WHERE layer=?", (layer,)
            ).fetchone()["n"]
        if filter_id == CAT_FAVORITE:
            return self.conn.execute(
                "SELECT COUNT(*) AS n FROM drawer_items WHERE layer=? AND favorite=1",
                (layer,),
            ).fetchone()["n"]
        if filter_id == CAT_RECENT:
            return self.conn.execute(
                "SELECT COUNT(*) AS n FROM drawer_items WHERE layer=? AND last_used>0",
                (layer,),
            ).fetchone()["n"]
        if layer == LAYER_FOLDERS and filter_id in (FOLDER_GROUP_DESKTOP, FOLDER_GROUP_MANUAL):
            return self.conn.execute(
                "SELECT COUNT(*) AS n FROM drawer_items WHERE layer=? AND source=?",
                (layer, filter_id),
            ).fetchone()["n"]
        return self.conn.execute(
            "SELECT COUNT(*) AS n FROM drawer_items WHERE layer=? AND doc_group=?",
            (layer, filter_id),
        ).fetchone()["n"]

    def item_counts_by_group(self, layer: str) -> dict[str, int]:
        out: dict[str, int] = {}
        if layer == LAYER_DOCS:
            for r in self.conn.execute(
                "SELECT doc_group, COUNT(*) AS n FROM drawer_items "
                "WHERE layer=? GROUP BY doc_group",
                (layer,),
            ).fetchall():
                out[r["doc_group"]] = r["n"]
        elif layer == LAYER_FOLDERS:
            for r in self.conn.execute(
                "SELECT source, COUNT(*) AS n FROM drawer_items "
                "WHERE layer=? GROUP BY source",
                (layer,),
            ).fetchall():
                out[r["source"]] = r["n"]
        out[CAT_ALL] = self.item_count(layer, CAT_ALL)
        out[CAT_FAVORITE] = self.item_count(layer, CAT_FAVORITE)
        out[CAT_RECENT] = self.item_count(layer, CAT_RECENT)
        return out

    def insert_item(self, item: DrawerItem) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO drawer_items(
                layer,name,path,ext,doc_group,sort_order,favorite,name_locked,
                last_used,launch_count,file_size,mtime,source,missing,created_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                item.layer, item.name, item.path, item.ext,
                item.doc_group or DOC_GROUP_OTHER,
                item.sort_order, item.favorite, item.name_locked,
                item.last_used, item.launch_count, item.file_size, item.mtime,
                item.source or "desktop", item.missing, item.created_at,
            ),
        )
        self.conn.commit()
        item.id = int(cur.lastrowid or 0)
        return item.id

    def update_item_fields(self, item_id: int, **fields: Any) -> None:
        allowed = {
            "name", "path", "ext", "doc_group", "sort_order", "favorite",
            "name_locked", "last_used", "launch_count", "file_size", "mtime",
            "source", "missing",
        }
        keys = [k for k in fields if k in allowed]
        if not keys:
            return
        sets = ", ".join(f"{k}=?" for k in keys)
        self.conn.execute(
            f"UPDATE drawer_items SET {sets} WHERE id=?",
            [fields[k] for k in keys] + [item_id],
        )
        self.conn.commit()

    def delete_item(self, item_id: int) -> None:
        self.conn.execute("DELETE FROM drawer_items WHERE id=?", (item_id,))
        self.conn.commit()

    def set_item_order(self, ordered_ids: Iterable[int]) -> None:
        for i, iid in enumerate(ordered_ids):
            self.conn.execute(
                "UPDATE drawer_items SET sort_order=? WHERE id=?", ((i + 1) * 10, iid)
            )
        self.conn.commit()

    def touch_item_launch(self, item_id: int) -> None:
        self.conn.execute(
            "UPDATE drawer_items SET last_used=?, launch_count=launch_count+1 WHERE id=?",
            (_now(), item_id),
        )
        self.conn.commit()

    # ------------------------------------------------------------- 忽略名单
    def add_ignored(self, app: App) -> int:
        """记住「用户不想再看到它」，以后扫描时不再自动加回来。

        真实程序路径和快捷方式路径都记一份：同一个软件往往既有 .lnk 又有 exe，
        只记一个的话从另一个入口扫描时又会冒出来。
        """
        count = 0
        for raw in (app.path, app.lnk_path):
            key = _norm_key(raw)
            if not key:
                continue
            self.conn.execute(
                "INSERT INTO ignored(key,name,path,lnk_path,removed_at,layer) "
                "VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET removed_at=excluded.removed_at, layer=excluded.layer",
                (key, app.name, app.path, app.lnk_path, _now(), LAYER_APPS),
            )
            count += 1
        self.conn.commit()
        return count

    def add_ignored_item(self, item: DrawerItem) -> int:
        """记住用户从文档/文件夹层移除过的桌面项，后续实时同步不再自动加回来。"""
        key = _norm_key(item.path)
        if not key:
            return 0
        self.conn.execute(
            "INSERT INTO ignored(key,name,path,lnk_path,removed_at,layer) "
            "VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET removed_at=excluded.removed_at, layer=excluded.layer",
            (key, item.name, item.path, "", _now(), item.layer),
        )
        self.conn.commit()
        return 1

    def ignored_keys(self) -> set[str]:
        rows = self.conn.execute("SELECT key FROM ignored").fetchall()
        return {r["key"] for r in rows}

    def is_ignored(self, *paths: str) -> bool:
        keys = {_norm_key(p) for p in paths if p}
        keys.discard("")
        if not keys:
            return False
        marks = ",".join("?" for _ in keys)
        row = self.conn.execute(
            f"SELECT 1 FROM ignored WHERE key IN ({marks}) LIMIT 1", tuple(keys)
        ).fetchone()
        return row is not None

    def list_ignored(self) -> list[IgnoredEntry]:
        rows = self.conn.execute(
            "SELECT * FROM ignored ORDER BY removed_at DESC, name"
        ).fetchall()
        return [
            IgnoredEntry(
                key=r["key"],
                name=r["name"] or "",
                path=r["path"] or "",
                lnk_path=r["lnk_path"] or "",
                removed_at=r["removed_at"] or 0.0,
                layer=r["layer"] or LAYER_APPS,
            )
            for r in rows
        ]

    def count_ignored(self) -> int:
        row = self.conn.execute("SELECT COUNT(*) AS n FROM ignored").fetchone()
        return int(row["n"])

    def remove_ignored(self, keys: Iterable[str]) -> int:
        keys = [k for k in keys if k]
        if not keys:
            return 0
        marks = ",".join("?" for _ in keys)
        cur = self.conn.execute(
            f"DELETE FROM ignored WHERE key IN ({marks})", keys
        )
        self.conn.commit()
        return cur.rowcount

    def clear_ignored(self) -> int:
        cur = self.conn.execute("DELETE FROM ignored")
        self.conn.commit()
        return cur.rowcount

    def set_order(self, ordered_ids: Iterable[int]) -> None:
        for i, aid in enumerate(ordered_ids):
            self.conn.execute(
                "UPDATE apps SET sort_order=? WHERE id=?", (i * 10, aid)
            )
        self.conn.commit()

    def touch_launch(self, app_id: int) -> None:
        self.conn.execute(
            "UPDATE apps SET last_used=?, launch_count=launch_count+1 WHERE id=?",
            (_now(), app_id),
        )
        self.conn.commit()

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass
