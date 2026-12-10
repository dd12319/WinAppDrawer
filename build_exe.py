"""打包成单文件 exe。

    python build_exe.py

产物：dist/软件抽屉.exe —— 双击即用，目标电脑不需要装 Python。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
APP_NAME = "软件抽屉"

# PySide6 默认会把整套 Qt 拖进来，这里把用不到的大块头排除掉，体积能小一大半
EXCLUDES = [
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2", "PySide6.QtQuickTest",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic", "PySide6.Qt3DAnimation", "PySide6.Qt3DExtras",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtGraphs",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning",
    "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSerialBus",
    "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtTest",
    "PySide6.QtSql", "PySide6.QtSvg", "PySide6.QtSvgWidgets",
    "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtPdf",
    "PySide6.QtPdfWidgets", "PySide6.QtScxml", "PySide6.QtStateMachine",
    "PySide6.QtRemoteObjects", "PySide6.QtTextToSpeech", "PySide6.QtUiTools",
    "PySide6.QtNetworkAuth", "PySide6.QtHttpServer", "PySide6.QtSpatialAudio",
    "PySide6.QtVirtualKeyboard", "PySide6.QtLocation", "PySide6.QtConcurrent",
    "mkdir", "numpy", "PIL", "tkinter", "unittest", "pydoc", "doctest", "pytest",
    "setuptools", "pip", "wheel", "email_validator",
]

HIDDEN = [
    "win32com.client", "win32com.shell", "pythoncom", "pywintypes",
    "win32api", "win32con",
]


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("缺少 PyInstaller，请先执行：pip install pyinstaller")
        return 1

    for folder in ("build", "dist"):
        path = os.path.join(HERE, folder)
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--onefile",
        "--windowed",
        "--name", APP_NAME,
        "--distpath", os.path.join(HERE, "dist"),
        "--workpath", os.path.join(HERE, "build"),
        "--specpath", HERE,
    ]
    for item in EXCLUDES:
        cmd += ["--exclude-module", item]
    for item in HIDDEN:
        cmd += ["--hidden-import", item]
    cmd.append("main.py")

    print("执行：", " ".join(cmd))
    result = subprocess.run(cmd, cwd=HERE)
    if result.returncode != 0:
        print("打包失败。")
        return result.returncode

    exe = os.path.join(HERE, "dist", f"{APP_NAME}.exe")
    if os.path.isfile(exe):
        size = os.path.getsize(exe) / 1024 / 1024
        print(f"\n打包完成：{exe}  （{size:.1f} MB）")
        print("可以直接拷到任意 Windows 电脑双击运行。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
