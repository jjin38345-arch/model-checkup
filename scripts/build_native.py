import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import tomllib
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "release"


def copy_licenses(bundle, dependencies):
    destination = bundle / "licenses"
    python_root = Path(sys.base_prefix)
    python_license = next((python_root / name for name in ("LICENSE.txt", "LICENSE_PYTHON.txt") if (python_root / name).is_file()), None)
    if python_license is None:
        raise SystemExit("构建所用 Python 缺少许可证文件。")
    destination.mkdir()
    shutil.copy2(python_license, destination / "Python.txt")
    for name in ("vue", "lucide-vue-next"):
        shutil.copy2(ROOT / "frontend" / "node_modules" / name / "LICENSE", destination / f"{name}.txt")

    pending = [*dependencies, "pyinstaller"]
    copied = set()
    while pending:
        requirement = Requirement(pending.pop())
        if requirement.marker and not requirement.marker.evaluate():
            continue
        package = distribution(requirement.name)
        name = package.metadata["Name"].lower()
        if name in copied:
            continue
        copied.add(name)
        if name != "pyinstaller":
            pending.extend(package.requires or ())
        for entry in package.files or ():
            metadata, *parts = entry.parts
            if metadata.endswith(".dist-info") and parts and (parts[0] == "licenses" or parts[0].lower().startswith(("license", "copying", "notice"))):
                output = destination / name / Path(*parts)
                output.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(package.locate_file(entry), output)


def build_frontend(npm):
    """在纯英文临时目录构建前端，再把 dist 拷回项目。

    esbuild 在含中文的项目路径下读取上级目录时会报
    "Cannot read directory '..': Access is denied"，管理员身份也一样；前端目录自包含，
    整体复制到工作区内 .tmp/build-frontend/<短名>/frontend 下构建即可绕开，也便于统一清理。
    独立副本（不是目录联接）必须保留足够短的工作路径，避免 Windows esbuild 权限错误。
    """
    source = ROOT / "frontend"
    base = ROOT / ".tmp" / "build-frontend"
    base.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="fe-", dir=base))
    work = root / "work"
    try:
        target = work / "frontend"
        top_level_skip = {"dist"}
        shutil.copytree(source, target, ignore=lambda folder, names: top_level_skip & set(names) if Path(folder) == source else set())
        print(f"前端构建目录：{target}", flush=True)
        # 工作区内临时副本用 Vite 原生配置加载器，绕开 Windows 下 esbuild 读取上级目录的权限问题。
        subprocess.run([npm, "exec", "--", "vue-tsc", "-b"], cwd=target, check=True)
        subprocess.run([npm, "exec", "--", "vite", "build", "--configLoader", "native"], cwd=target, check=True)
        built = target / "dist"
        if not (built / "index.html").is_file():
            raise SystemExit("前端构建未生成 dist/index.html。")
        staging = source / ".dist-new"
        shutil.rmtree(staging, ignore_errors=True)
        shutil.copytree(built, staging)
        old_dist = source / "dist"
        if old_dist.exists():
            shutil.rmtree(old_dist)
        os.replace(staging, old_dist)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def check_versions():
    """发布前确认各处版本号一致：pyproject、状态接口、compose 镜像、前端 package.json 与 package-lock.json。"""
    import json, re
    version = tomllib.loads((ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    lock = json.loads((ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    found = {
        "backend/app/main.py": re.search(r'"version": "([^"]+)"', (ROOT / "backend" / "app" / "main.py").read_text(encoding="utf-8")).group(1),
        "compose.yml": re.search(r"image: local/model-bench:(\S+)", (ROOT / "compose.yml").read_text(encoding="utf-8")).group(1),
        "frontend/package.json": json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))["version"],
        "frontend/package-lock.json": lock.get("version"),
        "frontend/package-lock.json (packages[''])": (lock.get("packages") or {}).get("", {}).get("version"),
    }
    wrong = {k: v for k, v in found.items() if v != version}
    if wrong:
        raise SystemExit(f"版本号不一致（pyproject 为 {version}）：{wrong}")
    print(f"版本号一致：{version}", flush=True)


def main():
    if sys.platform != "win32" or platform.machine().upper() not in {"AMD64", "X86_64"} or sys.maxsize <= 2**32:
        raise SystemExit("请使用 Windows x64 的 64 位 Python 构建免安装包。")
    npm = shutil.which("npm.cmd")
    if not npm:
        raise SystemExit("未找到 npm.cmd。请安装 Node.js 并执行 npm --prefix frontend ci。")
    check_versions()
    project = tomllib.loads((ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    destination = RELEASE / f"ModelCheckup-{project['version']}-windows-x64.zip"
    RELEASE.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="modelcheckup-build-", dir=RELEASE) as temporary:
        build = Path(temporary)
        build_frontend(npm)
        subprocess.run([
            sys.executable, *(["-S"] if sys.flags.no_site else []), "-m", "PyInstaller", "--noconfirm", "--workpath", str(build / "work"),
            "--distpath", str(build / "dist"), str(ROOT / "native.spec"),
        ], cwd=ROOT, check=True)
        bundle = build / "dist" / "ModelCheckup"
        for name in ("README.md", "LICENSE"):
            shutil.copy2(ROOT / name, bundle / name)
        copy_licenses(bundle, project["dependencies"])
        archive = build / destination.name
        with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=6) as output:
            for path in sorted(bundle.rglob("*")):
                if path.is_file():
                    output.write(path, path.relative_to(bundle.parent).as_posix())
        with archive.open("rb") as handle:
            checksum = hashlib.file_digest(handle, "sha256").hexdigest()
        os.replace(archive, destination)
    print(f"{destination}\nSHA-256 {checksum}")


if __name__ == "__main__":
    main()
