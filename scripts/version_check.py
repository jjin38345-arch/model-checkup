"""统一的发布版本检查；只读取项目文件，不执行发布或构建。"""
import json
import re
import tomllib
from pathlib import Path


def check_versions(root: Path) -> str:
    root = Path(root)
    version = tomllib.loads((root / "backend" / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    lock = json.loads((root / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    main_text = (root / "backend" / "app" / "main.py").read_text(encoding="utf-8")
    compose_text = (root / "compose.yml").read_text(encoding="utf-8")
    main_match = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', main_text)
    compose_match = re.search(r"image:\s*local/model-bench:(\S+)", compose_text)
    if not main_match or not compose_match:
        raise ValueError("找不到 APP_VERSION 或 compose 镜像版本。")
    found = {
        "backend/app/main.py": main_match.group(1),
        "compose.yml": compose_match.group(1),
        "frontend/package.json": json.loads((root / "frontend" / "package.json").read_text(encoding="utf-8"))["version"],
        "frontend/package-lock.json": lock.get("version"),
        "frontend/package-lock.json (packages[''])": (lock.get("packages") or {}).get("", {}).get("version"),
    }
    wrong = {name: value for name, value in found.items() if value != version}
    if wrong:
        raise ValueError(f"版本号不一致（pyproject 为 {version}）：{wrong}")
    return version


if __name__ == "__main__":
    project = Path(__file__).resolve().parents[1]
    try:
        print(f"版本号一致：{check_versions(project)}")
    except (OSError, KeyError, ValueError, tomllib.TOMLDecodeError) as error:
        raise SystemExit(f"[失败] {error}")
