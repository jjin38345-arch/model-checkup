"""可选的 Windows Authenticode 签名与验证；不伪造未签名状态。"""
import os
import re
import shutil
import subprocess
from pathlib import Path


def find_signtool() -> str | None:
    configured = os.environ.get("SIGNTOOL")
    candidates = [configured, shutil.which("signtool.exe")]
    kits = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits" / "10" / "bin"
    if kits.is_dir():
        candidates.extend(str(path) for path in sorted(kits.glob("*/x64/signtool.exe"), reverse=True))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def _run(arguments: list[str]) -> str:
    result = subprocess.run(arguments, capture_output=True, text=True, encoding="utf-8", errors="replace")
    output = ((result.stdout or "") + (result.stderr or "")).strip()
    if result.returncode:
        raise RuntimeError(f"Signtool 执行失败（退出码 {result.returncode}）：{output[-3000:]}")
    return output


def sign_and_verify(executable: Path) -> bool:
    executable = Path(executable)
    if os.environ.get("MODELCHECKUP_SIGN_PFX") or os.environ.get("MODELCHECKUP_SIGN_PASSWORD"):
        raise RuntimeError("为避免密码进入进程命令行，不支持 PFX/密码参数；请把证书导入 Windows 证书库并只设置 MODELCHECKUP_SIGN_THUMBPRINT。")
    thumbprint = re.sub(r"\s+", "", os.environ.get("MODELCHECKUP_SIGN_THUMBPRINT", ""))
    if not thumbprint:
        print("Authenticode：未配置签名证书，本次交付未签名包。可设置 MODELCHECKUP_SIGN_THUMBPRINT。", flush=True)
        return False
    if not re.fullmatch(r"[0-9A-Fa-f]{40}", thumbprint):
        raise RuntimeError("MODELCHECKUP_SIGN_THUMBPRINT 必须是 40 位 SHA-1 证书指纹。")
    if not executable.is_file():
        raise RuntimeError(f"找不到待签名程序：{executable}")
    signtool = find_signtool()
    if not signtool:
        raise RuntimeError("已配置证书，但找不到 signtool.exe。请安装 Windows SDK 或设置 SIGNTOOL。")
    arguments = [signtool, "sign", "/fd", "SHA256", "/td", "SHA256", "/sha1", thumbprint]
    timestamp = os.environ.get("MODELCHECKUP_SIGN_TIMESTAMP", "http://timestamp.digicert.com").strip()
    if timestamp:
        arguments.extend(["/tr", timestamp])
    arguments.append(str(executable))
    _run(arguments)
    _run([signtool, "verify", "/pa", "/v", str(executable)])
    print(f"Authenticode：签名并通过验证：{executable.name}", flush=True)
    return True


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 2:
        raise SystemExit("用法：python scripts/sign_windows.py 路径\\ModelCheckup.exe")
    try:
        sign_and_verify(Path(sys.argv[1]))
    except RuntimeError as error:
        raise SystemExit(f"[失败] {error}")
