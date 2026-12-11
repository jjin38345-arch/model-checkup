@echo off
rem 把项目发布到 GitHub。用法：scripts\publish_github.cmd 仓库名 [public^|private]
rem 发布前会检查：git / gh 已安装并登录、提交者邮箱、没有密钥和运行数据混进仓库。
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0.."
set "REPO=%~1"
set "VIS=%~2"
if "%REPO%"=="" (echo 用法：scripts\publish_github.cmd 仓库名 [public^|private] & goto :fail)
if "%VIS%"=="" set "VIS=public"
if /i not "%VIS%"=="public" if /i not "%VIS%"=="private" (echo 第二个参数只能是 public 或 private & goto :fail)

where git >nul 2>&1 || (echo [失败] 没有安装 Git：https://git-scm.com/download/win & goto :fail)
where gh >nul 2>&1 || (echo [失败] 没有安装 GitHub CLI：https://cli.github.com & goto :fail)
gh auth status >nul 2>&1 || (echo [失败] GitHub CLI 未登录，请先运行：gh auth login & goto :fail)
for /f "delims=" %%U in ('gh api user --jq .login') do set "GHUSER=%%U"
echo GitHub 账号：%GHUSER%

set "EMAIL="
for /f "delims=" %%E in ('git config user.email 2^>nul') do set "EMAIL=%%E"
if "%EMAIL%"=="" (
  echo [失败] 还没设置提交者信息。为保护隐私，建议用 GitHub 提供的 noreply 邮箱：
  echo   git config --global user.name "%GHUSER%"
  echo   git config --global user.email "%GHUSER%@users.noreply.github.com"
  goto :fail
)
echo 提交者邮箱：%EMAIL%  （会公开在提交记录里；不想公开请改成 %GHUSER%@users.noreply.github.com）

if not exist ".git" git init -b main >nul || goto :fail
git add -A || goto :fail

echo.
echo ==^> 检查待提交文件里有没有密钥和运行数据
git ls-files --cached | findstr /r /i "\.env$ \.sqlite3 native\.json native\.lock ^data/ ^\.data/ ^release/ ^backups/ \.zip$ \.log$ node_modules/ \.venv/" && (echo [失败] 上面这些文件不应该进仓库，已中止 & goto :fail)
git grep -I -n -E "sk-(proj-)?[A-Za-z0-9]{32,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|BEGIN [A-Z ]*PRIVATE KEY" --cached -- ":!backend/vendor" && (echo [失败] 发现疑似真实密钥，已中止 & goto :fail)
for /f %%N in ('git ls-files --cached ^| find /c /v ""') do echo 共 %%N 个文件，检查通过

git diff --cached --quiet && (echo 没有新的改动需要提交) || (git commit -q -m "ModelCheckup 0.2.6" || goto :fail)

git remote get-url origin >nul 2>&1
if errorlevel 1 (
  echo.
  echo ==^> 创建 %VIS% 仓库 %GHUSER%/%REPO% 并推送
  gh repo create "%REPO%" --%VIS% --source . --remote origin --push --description "本地优先的模型体检台：能力题、ModelTrace 指纹、兼容性、测速、SVG/动画作品评审" || goto :fail
) else (
  echo.
  echo ==^> 推送到已有远程仓库
  git push -u origin main || goto :fail
)
echo.
for /f "delims=" %%L in ('gh repo view --json url --jq .url') do echo 完成：%%L
pause
exit /b 0

:fail
echo.
echo [失败] 请把上面的输出发给助手。
pause
exit /b 1
