@echo off
setlocal
cd /d "%~dp0"

rem ====================================================================
rem  WinAppDrawer launcher
rem
rem  THIS FILE MUST STAY PURE ASCII WITH CRLF LINE ENDINGS.
rem
rem  cmd.exe decodes .bat bytes with the active code page (GBK on a
rem  Chinese Windows) and uses CRLF to find line endings. If this file is
rem  ever saved as "UTF-8 Chinese + LF", the Chinese bytes turn into
rem  garbage and the line structure is lost, so the whole script gets run
rem  as a bunch of invalid commands and cmd exits immediately. The user
rem  only sees the window flash and nothing happens.
rem
rem  So: keep it ASCII, keep it CRLF, keep it simple. All the real work
rem  lives in setup_and_run.py.
rem ====================================================================

set "ENTRY="

rem --- 1) Python Launcher: the most reliable, ignores PATH quirks ------
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 goto use_py

rem --- 2) a plain python on PATH ---------------------------------------
python -c "import sys" >nul 2>nul
if not errorlevel 1 goto use_python

rem --- 3) well known absolute locations --------------------------------
if exist "%LOCALAPPDATA%\Programs\Python\Python314\python.exe" set "ENTRY=%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "ENTRY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "ENTRY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" set "ENTRY=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if exist "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" set "ENTRY=%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
if exist "C:\ProgramData\WorkBuddy\chromium-env\1ig6u85\.workbuddy\binaries\python\envs\default\Scripts\python.exe" set "ENTRY=C:\ProgramData\WorkBuddy\chromium-env\1ig6u85\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
if not defined ENTRY goto no_python
goto use_entry

:use_py
py -3 "%~dp0setup_and_run.py" %*
goto finish

:use_python
python "%~dp0setup_and_run.py" %*
goto finish

:use_entry
"%ENTRY%" "%~dp0setup_and_run.py" %*
goto finish

:no_python
echo.
echo   [X] No Python found on this computer.
echo.
echo       Please install Python 3.10 or newer:
echo         https://www.python.org/downloads/
echo       During setup, tick "Add python.exe to PATH".
echo.
pause
exit /b 2

:finish
if errorlevel 1 goto failed
echo.
echo   Done. This window closes in 3 seconds...
ping -n 3 127.0.0.1 >nul 2>nul
exit /b 0

:failed
echo.
echo   Something went wrong. See the messages above.
echo.
pause
exit /b 1
