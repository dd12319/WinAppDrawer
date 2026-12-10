@echo off
cd /d "%~dp0\.."
"%LOCALAPPDATA%\WinAppDrawer\runtime\Scripts\python.exe" tools\scatter_desktop_icons.py
pause
