"""软件抽屉 —— 像手机桌面一样管理 Windows 软件的透明悬浮工作台。

入口文件：只负责组装（单实例、托盘、快捷键、主窗口），业务逻辑都在 app/ 里。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _boot_failed(message: str) -> None:
    """启动前的失败也要留痕。

    用 pythonw 启动时没有控制台，ImportError 之类会「静默死掉」，
    用户只看到双击没反应。这里把原因写进 %APPDATA%\\WinAppDrawer\\drawer.log。
    """
    try:
        from app.paths import log_path

        path = log_path()
    except Exception:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "drawer_boot_error.log")
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n=== 启动失败 ===\n")
            fh.write(message + "\n")
    except Exception:
        pass
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            None,
            f"{message}\n\n详细信息已写入：\n{path}",
            "软件抽屉 启动失败",
            0x10,
        )
    except Exception:
        pass


try:
    from PySide6.QtCore import QPoint, QRectF, Qt, QTimer  # noqa: E402
    from PySide6.QtGui import (  # noqa: E402
        QAction, QColor, QFont, QIcon, QPainter, QPainterPath, QPixmap,
    )
    from PySide6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402
    from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon  # noqa: E402
except ImportError as exc:  # pragma: no cover
    _boot_failed(
        f"缺少运行依赖：{exc}\n"
        "请在项目目录执行：\n"
        "    pip install -r requirements.txt\n"
        "（国内网络建议加镜像：-i https://pypi.tuna.tsinghua.edu.cn/simple）"
    )
    raise SystemExit(1) from exc

from app.db import Database  # noqa: E402
from app.hotkey import GlobalHotkey  # noqa: E402
from app.paths import APP_DISPLAY_NAME, APP_NAME, APP_VERSION, data_dir, log_path  # noqa: E402
from app.service import Library  # noqa: E402
from app.ui.drawer import DrawerWindow, _menu_qss  # noqa: E402
from app.winapi import dpi_awareness, get_desktop_icons_visible, set_startup  # noqa: E402

SINGLE_KEY = "WinAppDrawer-single-instance-5b2f"

# 退出码约定（和 setup_and_run.py 里的 EXIT_ALREADY_RUNNING 保持一致）：
# 不是所有「早退」都叫失败。「本来就已经有一个在跑」是正常情况，
# 用单独的退出码表达，启动器才能给出准确提示，而不是报一句「启动失败」。
EXIT_ALREADY_RUNNING = 3


def _log_line(text: str) -> None:
    """往 drawer.log 追加一行生命周期记录。

    pythonw 没有控制台，进程「无声无息地消失」时没有任何痕迹可查
    （开机自启到底跑没跑、跑了多久，都只能靠这里回答）。
    """
    import datetime

    try:
        with open(log_path(), "a", encoding="utf-8") as fh:
            stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            fh.write(f"[{stamp}] {text}\n")
    except Exception:
        pass


def _probe_existing_instance(notify: bool = True) -> bool:
    """已经有一个实例在跑吗？是的话顺手让它把窗口切出来。"""
    sock = QLocalSocket()
    sock.connectToServer(SINGLE_KEY)
    if not sock.waitForConnected(400):
        return False
    if notify:
        try:
            sock.write(b"toggle")
            sock.flush()
            sock.waitForBytesWritten(400)
        except Exception:
            pass
    try:
        sock.disconnectFromServer()
    except Exception:
        pass
    return True


def make_app_icon(size: int = 64, accent: str = "#5B7FB4") -> QIcon:
    """画一个属于这个软件的图标：圆角底板 + 3×3 应用点阵。"""
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(s, s)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        radius = s * 0.26
        path = QPainterPath()
        path.addRoundedRect(0.0, 0.0, float(s), float(s), radius, radius)
        p.fillPath(path, QColor(accent))
        dot = max(2.0, s * 0.13)
        gap = s * 0.235
        start = (s - (dot * 3 + gap * 2)) / 2
        for r in range(3):
            for c in range(3):
                p.setBrush(QColor(255, 255, 255, 235 if (r + c) % 2 == 0 else 165))
                p.setPen(Qt.NoPen)
                p.drawEllipse(
                    QRectF(start + c * (dot + gap), start + r * (dot + gap), dot, dot)
                )
        p.end()
        icon.addPixmap(pm)
    return icon


class SingleInstance:
    """第二个实例启动时，通知已有实例把窗口切出来，然后自己退出。"""

    def __init__(self, on_message) -> None:
        self._on_message = on_message
        self._server = QLocalServer()
        self._server.newConnection.connect(self._handle_connection)
        if not self._server.listen(SINGLE_KEY):
            QLocalServer.removeServer(SINGLE_KEY)
            self._server.listen(SINGLE_KEY)

    def _handle_connection(self) -> None:
        sock = self._server.nextPendingConnection()
        if sock is None:
            return
        sock.waitForReadyRead(250)
        message = bytes(sock.readAll()).decode("utf-8", "ignore").strip()
        sock.disconnectFromServer()
        if not message:
            # 静默探测（--startup-task）：只确认实例存在，不带任何动作，
            # 绝不能把空消息当成 toggle，否则每次兜底探测都会把抽屉弹出来。
            return
        try:
            self._on_message(message)
        except Exception:
            pass

    @staticmethod
    def notify_existing() -> bool:
        return _probe_existing_instance()

    def close(self) -> None:
        try:
            self._server.close()
        except Exception:
            pass
        QLocalServer.removeServer(SINGLE_KEY)


class DrawerApp:
    def __init__(self, qt_app: QApplication) -> None:
        self.qt_app = qt_app
        self.db = Database()
        self.library = Library(self.db)
        self.window = DrawerWindow(self.db, self.library)
        self.hotkey: GlobalHotkey | None = None

        self.tray = QSystemTrayIcon(make_app_icon(), qt_app)
        self.tray.setToolTip(f"{APP_DISPLAY_NAME} v{APP_VERSION}")
        self._build_tray_menu()
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

        self.window.hotkeyChanged.connect(self.install_hotkey)
        self.window.minimizeRequested.connect(self.minimize_to_tray)
        self.install_hotkey()

        # 开机启动设置与注册表实际状态对齐
        try:
            from app.winapi import get_startup

            actual = get_startup()
            if self.db.get_bool("startup", False) != actual:
                self.db.set("startup", 1 if actual else 0)
        except Exception:
            pass

    # ----------------------------------------------------------------- 托盘
    def _build_tray_menu(self) -> None:
        theme = self.window.theme
        menu = QMenu()
        menu.setStyleSheet(_menu_qss(theme))
        self._tray_menu = menu

        act_toggle = QAction("显示 / 隐藏窗口", menu)
        act_toggle.triggered.connect(self.toggle_window)
        self._act_toggle = act_toggle
        menu.addAction(act_toggle)

        self._act_drawer = QAction("展开 / 收起抽屉", menu)
        self._act_drawer.triggered.connect(self._toggle_drawer_from_tray)
        menu.addAction(self._act_drawer)

        self._act_desktop_icons = QAction("隐藏桌面图标（清爽桌面）", menu)
        self._act_desktop_icons.triggered.connect(self.window.toggle_desktop_icons)
        menu.addAction(self._act_desktop_icons)
        menu.addSeparator()

        act_organize = QAction("一键整理", menu)
        act_organize.triggered.connect(lambda: self._with_window(self.window.run_organize))
        menu.addAction(act_organize)

        act_manage = QAction("管理软件", menu)
        act_manage.triggered.connect(lambda: self._with_window(self.window.open_manage))
        menu.addAction(act_manage)

        act_scan = QAction("重新扫描软件", menu)
        act_scan.triggered.connect(lambda: self._with_window(lambda: self.window.run_scan(force=True)))
        menu.addAction(act_scan)

        act_settings = QAction("设置", menu)
        act_settings.triggered.connect(lambda: self._with_window(self.window.open_settings))
        menu.addAction(act_settings)

        act_desktop = QAction("桌面盘点（只读）", menu)
        act_desktop.triggered.connect(lambda: self._with_window(self.window.open_desktop_report))
        menu.addAction(act_desktop)

        menu.addSeparator()
        act_quit = QAction("退出", menu)
        act_quit.triggered.connect(self.quit)
        menu.addAction(act_quit)

        menu.aboutToShow.connect(self._sync_tray_menu)
        self.tray.setContextMenu(menu)

    def _sync_tray_menu(self) -> None:
        """按当前模式调整菜单项文案与可用状态。"""
        drawer = self.window.drawer_mode()
        hotkey = self.db.get("hotkey", "Ctrl+Space")
        self._act_toggle.setText(
            "抽屉：展开 / 收起" if drawer else f"显示 / 隐藏窗口（{hotkey}）"
        )
        self._act_drawer.setVisible(drawer)
        if drawer:
            self._act_drawer.setText(
                "现在收起抽屉" if self.window._edge_shown else "现在展开抽屉"  # noqa: SLF001
            )
        self._act_drawer.setEnabled(drawer)
        vis = get_desktop_icons_visible()
        if vis is False:
            self._act_desktop_icons.setText("恢复显示桌面图标")
        else:
            self._act_desktop_icons.setText("隐藏桌面图标（清爽桌面）")
        self._act_desktop_icons.setEnabled(vis is not None)

    def _toggle_drawer_from_tray(self) -> None:
        if not self.window.drawer_mode():
            return
        if not self.window.isVisible():
            self.show_window()
            return
        self.window.toggle_drawer()

    def _on_tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.Trigger,
            QSystemTrayIcon.DoubleClick,
            QSystemTrayIcon.MiddleClick,
        ):
            self.toggle_window()

    def _with_window(self, fn) -> None:
        self.show_window()
        QTimer.singleShot(120, fn)

    # ----------------------------------------------------------------- 窗口
    def start(self) -> None:
        """开机/首次启动时的出场方式。

        抽屉模式下必须以「收起」的样子出现 —— 用户要的就是干净的桌面，
        一上来就把抽屉拉开等于没开这个功能。
        """
        self.window.note_user_summoned()
        self.window.show()
        self.window._refresh_blur()  # noqa: SLF001
        if not self.window.drawer_mode():
            self.window.raise_()
            self.window.activateWindow()

    def show_window(self) -> None:
        # 先把可能跑到屏幕外的窗口拉回来，再显示
        repaired = self.window.ensure_on_screen()
        self.window.note_user_summoned()
        if not self.window.isVisible():
            self.window.show()
        if self.window.drawer_mode():
            # 抽屉模式：唤起 = 把抽屉拉出来
            self.window.open_drawer()
        self.window.raise_()
        self.window.activateWindow()
        self.window._refresh_blur()  # noqa: SLF001
        if repaired:
            self.window.toast.show_message("窗口已移回屏幕可见区域")

    def toggle_window(self) -> None:
        if self.window.drawer_mode():
            # 抽屉模式：快捷键 / 托盘点击 = 展开与收起来回切；彻底藏起来交给 ✕
            if not self.window.isVisible():
                self.show_window()
            else:
                self.window.toggle_drawer()
            return
        if self.window.isVisible() and self.window.is_on_screen_now():
            self.window.save_geometry()
            self.window.hide()
        else:
            self.show_window()

    def minimize_to_tray(self) -> None:
        """点窗口右上角的 ✕：连把手一起收起来，程序继续留在托盘。"""
        self.window.save_geometry()
        self.window.hide()
        if not self.db.get_bool("tray_tip_shown", False):
            self.db.set("tray_tip_shown", 1)
            hotkey = self.db.get("hotkey", "Ctrl+Space")
            tip = "按 {} 或点击托盘图标可以随时叫出来；想彻底退出请右键托盘图标选「退出」。"
            if self.window.drawer_mode():
                tip = "按 {} 或点击托盘图标即可展开抽屉；想彻底退出请右键托盘图标选「退出」。"
            self.tray.showMessage(
                f"{APP_DISPLAY_NAME}已缩到托盘",
                tip.format(hotkey),
                QSystemTrayIcon.Information,
                4000,
            )

    def handle_message(self, message: str) -> None:
        if message == "toggle":
            self.toggle_window()
        elif message == "rescan":
            # 外部工具（例如 tools/add_app.py）往库里写了新软件之后，让它立刻刷新一遍，
            # 用户不用重启程序就能看到。
            self.window.run_scan(silent=True)
            self.show_window()
        else:
            self.show_window()

    # ------------------------------------------------------------- 全局快捷键
    def install_hotkey(self) -> None:
        if self.hotkey is not None:
            self.hotkey.stop()
            self.hotkey = None
        text = self.db.get("hotkey", "Ctrl+Space")
        hk = GlobalHotkey(text)
        hk.triggered.connect(self.toggle_window)
        hk.failed.connect(self._on_hotkey_failed)
        hk.start()
        self.hotkey = hk
        self._tray_menu.actions()[0].setText(f"显示 / 隐藏窗口（{text}）")

    def _on_hotkey_failed(self, message: str) -> None:
        self.tray.showMessage(
            APP_DISPLAY_NAME, f"{message}。可以在设置里换一个组合键。",
            QSystemTrayIcon.Warning, 4000,
        )

    # ------------------------------------------------------------------ 退出
    def shutdown(self) -> None:
        """按「先子后父」的顺序显式拆掉，避免 PySide 在解释器收尾时二次析构崩溃。"""
        try:
            self.window.save_geometry()
        except Exception:
            pass
        if self.hotkey is not None:
            try:
                self.hotkey.stop()
            except Exception:
                pass
            self.hotkey = None
        try:
            self.tray.hide()
            self.tray.setContextMenu(None)
        except Exception:
            pass
        try:
            self.window._edge_timer.stop()  # noqa: SLF001
            self.window._fullscreen_timer.stop()  # noqa: SLF001
            self.window._fs_debounce.stop()  # noqa: SLF001
            worker = getattr(self.window, "_scan_worker", None)
            if worker is not None and worker.isRunning():
                worker.quit()
                worker.wait(800)
            self.window.hide()
            self.window.close()
            self.window.deleteLater()
        except Exception:
            pass
        try:
            self.db.close()
        except Exception:
            pass
        try:
            from app import icons

            icons.clear_memory_cache()
        except Exception:
            pass

    def quit(self) -> None:
        _log_line("=== 正常退出（用户主动） ===")
        self.shutdown()
        self.qt_app.quit()


def main() -> int:
    dpi_awareness()
    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName(APP_NAME)
    qt_app.setApplicationDisplayName(APP_DISPLAY_NAME)
    qt_app.setApplicationVersion(APP_VERSION)
    qt_app.setQuitOnLastWindowClosed(False)
    qt_app.setWindowIcon(make_app_icon())

    controller: dict[str, DrawerApp] = {}

    def on_message(message: str) -> None:
        app_obj = controller.get("app")
        if app_obj is not None:
            app_obj.handle_message(message)

    # --startup-task：开机兜底计划任务专用。已有实例在跑时直接退出，
    # 不发 toggle（否则每次开机 90 秒后抽屉会自己弹出来一下）。
    startup_task = "--startup-task" in sys.argv

    # 先看有没有已存在的实例 —— 有就让它把窗口切出来，然后自己悄悄退出
    # （自动化测试可以用 WAD_IGNORE_INSTANCE=1 跳过这一步，免得被别人的实例挡住）
    if not os.environ.get("WAD_IGNORE_INSTANCE") and _probe_existing_instance(
        notify=not startup_task
    ):
        if startup_task:
            _log_line("=== 兜底自启触发：已有实例在跑，静默退出 ===")
        return EXIT_ALREADY_RUNNING

    single = SingleInstance(on_message)

    app_obj = DrawerApp(qt_app)
    controller["app"] = app_obj
    qt_app.aboutToQuit.connect(single.close)

    _log_line(
        f"=== 启动 pid={os.getpid()} args={' '.join(sys.argv[1:]) or '（无）'} "
        f"python={os.path.basename(sys.executable)}"
    )

    app_obj.start()

    # 自检钩子：WAD_DIAG=1 时把窗口真实状态打到 stdout 并写一份 diag.json。
    # 从外部用 Win32 查窗口很容易被宿主机上别人开着的实例干扰，
    # 想知道「自己这个进程的窗口到底长什么样」就靠它（--windowed 打包后没有 stdout）。
    if os.environ.get("WAD_DIAG"):
        import json

        from app.paths import data_dir as _data_dir

        def _diag(tag: str) -> None:
            w = app_obj.window
            tab = w._tab_rect()  # noqa: SLF001
            tab_top_left = w.mapToGlobal(tab.toRect().topLeft())
            shot = {
                "tag": tag,
                "drawer_mode": w.drawer_mode(),
                "dock_side": w.dock_side(),
                "tab_width": w._tab_width(),          # noqa: SLF001
                "expanded": w._edge_shown,
                "visible": w.isVisible(),
                "geom": list(w.geometry().getRect()),
                "tab_screen": [                              # 逻辑坐标
                    tab_top_left.x(), tab_top_left.y(),
                    int(tab.width()), int(tab.height()),
                ],
                "win_id": int(w.winId()) if w.isVisible() else 0,
                "pid": os.getpid(),
            }
            print(f"DIAG {json.dumps(shot, ensure_ascii=False)}", flush=True)
            try:
                with open(_data_dir() / "diag.json", "w", encoding="utf-8") as fh:
                    json.dump(shot, fh, ensure_ascii=False)
            except Exception:
                pass

        QTimer.singleShot(800, lambda: _diag("0.8s"))
        QTimer.singleShot(3000, lambda: _diag("3s"))

    # 第一次运行：弹出进度框，把电脑里的软件认全；
    # 以后启动就在后台静默刷新，不挡用户。
    if not app_obj.db.get_bool("first_run_done", False) or app_obj.db.count() == 0:
        QTimer.singleShot(350, lambda: app_obj.window.run_scan(force=True))
    else:
        QTimer.singleShot(1200, lambda: app_obj.window.run_scan(silent=True))

    # 自检用：跑若干秒后自动退出，方便无人值守地验证整条链路
    if "--exit-after" in sys.argv:
        idx = sys.argv.index("--exit-after")
        try:
            seconds = int(sys.argv[idx + 1])
        except (IndexError, ValueError):
            seconds = 10
        QTimer.singleShot(seconds * 1000, app_obj.quit)

    code = qt_app.exec()
    # 显式收尾后直接退出进程：跳过解释器最终化阶段，
    # 否则 PySide6 的对象析构顺序不可控，容易在退出瞬间访问越界。
    try:
        app_obj.shutdown()
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os._exit(code if isinstance(code, int) else 0)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # pragma: no cover
        try:
            with open(log_path(), "a", encoding="utf-8") as fh:
                import traceback

                fh.write("\n=== crash ===\n")
                fh.write(traceback.format_exc())
        except Exception:
            pass
        raise SystemExit(f"启动失败：{exc}")
