"""把项目发布到 GitHub。用法：python scripts/publish_github.py 仓库名 [public|private]

发布前检查：git / gh 已安装并登录；提交者邮箱是 GitHub 隐私邮箱；
待提交文件里没有密钥、运行数据、安装包、日志、本机路径。任何一项不通过都不会上传。
只用标准库，不依赖项目虚拟环境。
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

from version_check import check_versions

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTION = "本地运行的大模型检测工具：能力题、兼容性、测速，行为指纹可识别 GPT、Claude、Gemini、Grok、DeepSeek、Qwen、GLM、Kimi、Mistral 等 17 个家族 89 个模型"
FORBIDDEN = re.compile(
    r"^(data|\.data|release|backups|\.tmp|\.venv)/|(^|/)(node_modules|__pycache__|\.pytest_cache)/|^frontend/dist/"
    r"|(^|/)\.env$|\.(sqlite3|sqlite3-wal|sqlite3-shm|zip|log|pyc)$|(^|/)native\.(json|lock)$")
SECRET = re.compile(r"sk-(?:proj-)?[A-Za-z0-9]{32,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY")
# 拼接写法，避免本文件自己命中
PERSONAL = re.compile("Admini" + "strator|[A-Z]:[\\\\/]+Users[\\\\/]|/mnt/[a-z]/Ag" + "ent|D:[\\\\/]+Ag" + "ent", re.I)
SKIP_SCAN = ("backend/vendor/modeltrace/data/", "backend/vendor/dubias/data/", "backend/tests/dubias_conformance.json")


def run(*args, check=True, show=False):
    result = subprocess.run(args, cwd=ROOT, capture_output=not show, text=True, encoding="utf-8", errors="replace")
    if check and result.returncode:
        detail = "" if show else (result.stderr or result.stdout).strip()
        raise SystemExit(f"[失败] {' '.join(args)}\n{detail}")
    return result


def out(*args):
    return run(*args).stdout.strip()


def fail(message):
    raise SystemExit("[失败] " + message)


def main():
    if len(sys.argv) < 2:
        fail("用法：scripts\\publish_github.cmd 仓库名 [public|private]")
    repo = sys.argv[1]
    visibility = (sys.argv[2] if len(sys.argv) > 2 else "public").lower()
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", repo):
        fail("仓库名只能包含英文字母、数字、点、下划线和连字符")
    if visibility not in {"public", "private"}:
        fail("第二个参数只能是 public 或 private")
    try:
        version = check_versions(ROOT)
    except (OSError, KeyError, ValueError) as error:
        fail(str(error))
    print(f"版本号一致：{version}")
    for tool, url in (("git", "https://git-scm.com/download/win"), ("gh", "https://cli.github.com")):
        if not shutil.which(tool):
            fail(f"没有安装 {tool}：{url}")
    if run("gh", "auth", "status", check=False).returncode:
        fail("GitHub CLI 未登录，请先运行：gh auth login")
    user = out("gh", "api", "user", "--jq", ".login")
    uid = out("gh", "api", "user", "--jq", ".id")
    print(f"GitHub 账号：{user}")

    private_email = f"{uid}+{user}@users.noreply.github.com"
    email = run("git", "config", "user.email", check=False).stdout.strip()
    name = run("git", "config", "user.name", check=False).stdout.strip()
    if not name:
        fail('还没设置作者名，运行：git config --global user.name "你的昵称"')
    if not re.fullmatch(r"[A-Za-z0-9._%+-]+@users\.noreply\.github\.com", email):
        fail(f"提交者邮箱「{email or '未设置'}」不是 GitHub 隐私邮箱（注意不要带 * 号或空格）。运行：\n"
             f'  git config --global user.email "{private_email}"')
    print(f"作者：{name} <{email}>")

    if not (ROOT / ".git").exists():
        run("git", "init", "-b", "main")
    run("git", "add", "-A")
    files = [f for f in out("git", "ls-files", "--cached").splitlines() if f]

    print("\n==> 检查待提交文件")
    bad = [f for f in files if FORBIDDEN.search(f)]
    if bad:
        fail("这些文件不应该进仓库，已中止：\n  " + "\n  ".join(bad))
    for f in files:
        if f.startswith(SKIP_SCAN) or f.endswith((".png", ".jpg", ".ico")):
            continue
        text = (ROOT / f).read_text(encoding="utf-8", errors="ignore")
        for pattern, label in ((SECRET, "疑似真实密钥"), (PERSONAL, "本机路径或用户名")):
            match = pattern.search(text)
            if match:
                line = text.count("\n", 0, match.start()) + 1
                fail(f"{f}:{line} 发现{label}，已中止")
    print(f"共 {len(files)} 个文件，没有密钥、运行数据和本机路径")

    has_head = run("git", "rev-parse", "--verify", "HEAD", check=False).returncode == 0
    if not has_head or run("git", "diff", "--cached", "--quiet", check=False).returncode:
        run("git", "commit", "-q", "-m", f"ModelCheckup {version}")
    run("git", "branch", "-M", "main")

    pushed = run("git", "rev-parse", "--verify", "origin/main", check=False).returncode == 0
    authors = set(out("git", "log", "--format=%ae").splitlines())
    if authors != {email}:
        if pushed:
            fail(f"已推送的提交里有其他邮箱 {authors - {email}}，请联系助手处理")
        print("修正未推送提交的作者邮箱")
        run("git", "rebase", "-q", "-r", "--root", "--exec", "git commit --amend --reset-author --no-edit -q")

    full = f"{user}/{repo}"
    if run("gh", "repo", "view", full, "--json", "name", check=False).returncode:
        print(f"\n==> 创建 {visibility} 仓库 {full}")
        run("gh", "repo", "create", full, f"--{visibility}", "--description", DESCRIPTION)
    else:
        print(f"\n==> 仓库 {full} 已存在，直接推送")
        run("gh", "repo", "edit", full, "--description", DESCRIPTION, check=False)
    url = f"https://github.com/{full}.git"
    if run("git", "remote", "get-url", "origin", check=False).returncode:
        run("git", "remote", "add", "origin", url)
    else:
        run("git", "remote", "set-url", "origin", url)
    run("gh", "auth", "setup-git", check=False)
    run("git", "push", "-u", "origin", "main", show=True)
    print(f"\n完成：https://github.com/{full}")


if __name__ == "__main__":
    main()
