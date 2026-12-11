@echo off
rem Publish to GitHub. Usage: scripts\publish_github.cmd REPO [public^|private]
rem Keep this file ASCII-only: cmd.exe misparses UTF-8 batch lines after chcp 65001.
setlocal
cd /d "%~dp0.."
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PY=python"
set "PYHOME="
if exist ".venv\pyvenv.cfg" for /f "usebackq tokens=1,* delims==" %%A in (".venv\pyvenv.cfg") do if /i "%%~A"=="home " set "PYHOME=%%~B"
if defined PYHOME set "PY=%PYHOME:~1%\python.exe"
"%PY%" scripts\publish_github.py %*
set "CODE=%ERRORLEVEL%"
echo.
pause
exit /b %CODE%
