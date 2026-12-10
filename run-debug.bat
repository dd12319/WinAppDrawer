@echo off
setlocal
cd /d "%~dp0"

rem ====================================================================
rem  WinAppDrawer launcher -- debug mode
rem
rem  Same probe as run.bat, but the app runs in the FOREGROUND so every
rem  error message stays on screen instead of disappearing behind a
rem  windowless pythonw process.
rem
rem  Use this when run.bat seems to do nothing. Keep it ASCII + CRLF.
rem ====================================================================

call "%~dp0run.bat" --debug

echo.
echo   ==================================================
echo    Debug run finished. Scroll up for the real error.
echo   ==================================================
echo.
pause
