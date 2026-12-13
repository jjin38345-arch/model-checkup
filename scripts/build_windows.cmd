@echo off
rem 运行后端测试并重新打包 Windows 免安装版，产物在 release\ 目录。
rem 不经过 .venv\Scripts\python.exe 启动器（它在含中文的路径下会报 "failed to locate pyvenv.cfg"），
rem 而是直接调用 pyvenv.cfg 里记录的真实解释器，并通过 PYTHONPATH 加载虚拟环境里的依赖。
rem -S：不加载 Anaconda 自带的 site-packages，避免把 matplotlib/PyQt5 等无关大包打进 EXE。
chcp 65001 >nul
setlocal
cd /d "%~dp0.."

set "PYHOME="
for /f "usebackq tokens=1,* delims==" %%A in (".venv\pyvenv.cfg") do (
  if /i "%%~A"=="home " set "PYHOME=%%~B"
)
if not defined PYHOME (
  echo [失败] 无法从 .venv\pyvenv.cfg 读取 Python 位置。
  goto :fail
)
set "PYHOME=%PYHOME:~1%"
set "PY=%PYHOME%\python.exe"
if not exist "%PY%" (
  echo [失败] 找不到解释器：%PY%
  goto :fail
)

set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH=%CD%\backend;%CD%\.venv\Lib\site-packages"
set "TMP=%CD%\.tmp"
set "TEMP=%CD%\.tmp"
if not exist ".tmp" mkdir ".tmp"

echo 使用解释器：%PY%
rem 0.3.0 adds zstandard (Dubias data updates); install it into .venv once if missing.
"%PY%" -S -c "import zstandard" 2>nul
if errorlevel 1 (
  echo ==^> Installing new dependency: zstandard
  "%PY%" -m pip install --disable-pip-version-check --no-deps --target "%CD%\.venv\Lib\site-packages" -c backend\constraints.txt zstandard || goto :fail
)
"%PY%" -S -c "import fastapi, PyInstaller, sys; print('依赖检查通过 Python', sys.version.split()[0])" || goto :fail

echo.
echo ==^> 运行后端测试
"%PY%" -S -m pytest backend\tests -q || goto :fail

echo.
echo ==^> 打包 Windows 免安装版（几分钟）
"%PY%" -S scripts\build_native.py || goto :fail

echo.
echo ==^> 生成源码包（Docker 升级用）
"%PY%" -S scripts\make_source.py || goto :fail

echo.
echo 完成。新包在 release\ 目录下。
pause
exit /b 0

:fail
echo.
echo [失败] 请把上面的输出发给助手。
pause
exit /b 1
