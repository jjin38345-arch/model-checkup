@echo off
rem Build the Windows portable package and source archive.
rem Keep this file ASCII-only: cmd.exe misparses UTF-8 batch lines after chcp 65001.
rem Use the base interpreter from pyvenv.cfg because venv launchers fail under non-ASCII paths.
chcp 65001 >nul
setlocal
cd /d "%~dp0.."

set "PYHOME="
for /f "usebackq tokens=1,* delims==" %%A in (".venv\pyvenv.cfg") do (
  if /i "%%~A"=="home " set "PYHOME=%%~B"
)
if not defined PYHOME (
  echo [FAIL] Cannot read Python home from .venv\pyvenv.cfg
  goto :fail
)
set "PYHOME=%PYHOME:~1%"
set "PY=%PYHOME%\python.exe"
if not exist "%PY%" (
  echo [FAIL] Python interpreter not found: %PY%
  goto :fail
)

set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONPATH=%CD%\backend;%CD%\.venv\Lib\site-packages"
set "BUILD_TMP=%CD%\.tmp\packaging\job-%RANDOM%-%RANDOM%"
if exist "%BUILD_TMP%" goto :fail
mkdir "%BUILD_TMP%" || goto :fail
set "TMP=%BUILD_TMP%"
set "TEMP=%BUILD_TMP%"
set "TMPDIR=%BUILD_TMP%"
set "PIP_CACHE_DIR=%BUILD_TMP%\pip-cache"
set "npm_config_cache=%BUILD_TMP%\npm-cache"
set "XDG_CACHE_HOME=%BUILD_TMP%\cache"
set "NODE_COMPILE_CACHE=%BUILD_TMP%\node-cache"
set "PYINSTALLER_CONFIG_DIR=%BUILD_TMP%\pyinstaller"

echo Using Python: %PY%
"%PY%" -S -B -c "import zstandard" 2>nul
if errorlevel 1 (
  echo ==^> Installing dependency: zstandard
  "%PY%" -m pip install --disable-pip-version-check --no-deps --target "%CD%\.venv\Lib\site-packages" -c backend\constraints.txt zstandard || goto :fail
)
"%PY%" -S -B -c "import httpx2" 2>nul
if errorlevel 1 (
  echo ==^> Installing test dependency: httpx2
  "%PY%" -m pip install --disable-pip-version-check --no-deps --target "%CD%\.venv\Lib\site-packages" -c backend\constraints.txt httpx2==2.18.1 || goto :fail
)
"%PY%" -S -B -c "import fastapi, PyInstaller, httpx2, sys; print('Dependency check passed: Python', sys.version.split()[0])" || goto :fail

echo.
echo ==^> Checking project versions
"%PY%" -S -B scripts\version_check.py || goto :fail

echo.
echo ==^> Testing build support guards
"%PY%" -S -B scripts\test_build_support.py || goto :fail

echo.
echo ==^> Running backend tests
"%PY%" -S -B -m pytest backend\tests -q -p no:cacheprovider --basetemp "%BUILD_TMP%\pytest" || goto :fail

echo.
echo ==^> Running frontend tests, type checks, and portable build
"%PY%" -S -B scripts\build_native.py || goto :fail

echo.
echo ==^> Building source archive for Docker
"%PY%" -S -B scripts\make_source.py || goto :fail

echo.
echo Done. Packages are in the release directory.
pause
exit /b 0

:fail
echo.
echo [FAIL] Build stopped. Review the error output above.
pause
exit /b 1
