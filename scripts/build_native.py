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
    """在项目内独立副本构建前端，再把 dist 拷回项目。

    esbuild 在含中文的项目路径下读取上级目录时会报
    "Cannot read directory '..': Access is denied"，管理员身份也一样；前端目录自包含，
    整体复制到工作区内 .tmp/packaging/frontend/<短名>/work/frontend 下构建即可绕开，也便于统一清理。
    独立副本（不是目录联接）必须保留足够短的工作路径，避免 Windows esbuild 权限错误。
    """
    source = ROOT / "frontend"
    base = ROOT / ".tmp" / "packaging" / "frontend"
    base.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="fe-", dir=base))
    work = root / "work"
    try:
        target = work / "frontend"
        top_level_skip = {"dist"}
        shutil.copytree(source, target, ignore=lambda folder, names: top_level_skip & set(names) if Path(folder) == source else set())
        print(f"前端构建目录：{target}", flush=True)
        # 工作区内临时副本用 Vite 原生配置加载器，绕开 Windows 下 esbuild 读取上级目录的权限问题。
        subprocess.run([npm, "exec", "--", "vitest", "run", "--configLoader", "native"], cwd=target, check=True)
        subprocess.run([npm, "exec", "--", "vue-tsc", "-b"], cwd=target, check=True)
        subprocess.run([npm, "exec", "--", "vite", "build", "--configLoader", "native"], cwd=target, check=True)
        built = target / "dist"
        if not (built / "index.html").is_file():
            raise SystemExit("前端构建未生成 dist/index.html。")
        old_dist = source / "dist"
        if old_dist.is_symlink() or old_dist.is_junction():
            raise SystemExit("前端构建目录不能是链接。")
        previous = root / "previous-dist"
        if old_dist.exists():
            os.replace(old_dist, previous)
        try:
            os.replace(built, old_dist)
        except OSError:
            if previous.exists():
                os.replace(previous, old_dist)
            raise
    finally:
        shutil.rmtree(root, ignore_errors=True)


def check_versions():
    from version_check import check_versions as check_project_versions
    version = check_project_versions(ROOT)
    print(f"版本号一致：{version}", flush=True)


def main():
    if sys.platform != "win32" or platform.machine().upper() not in {"AMD64", "X86_64"} or sys.maxsize <= 2**32:
        raise SystemExit("请使用 Windows x64 的 64 位 Python 构建免安装包。")
    npm = shutil.which("npm.cmd")
    if not npm:
        raise SystemExit("未找到 npm.cmd。请安装 Node.js 并执行 npm --prefix frontend ci。")
    base = ROOT / ".tmp" / "packaging"
    incoming = Path(os.environ.get("TMP", ".")).resolve()
    temp_root = incoming if incoming.is_relative_to(base) else base / "native"
    temp_root.mkdir(exist_ok=True, parents=True)
    if not temp_root.resolve().is_relative_to(base):
        raise SystemExit("构建缓存超出项目临时目录")
    os.environ["TMP"] = os.environ["TEMP"] = os.environ["TMPDIR"] = str(temp_root)
    os.environ["npm_config_cache"] = str(temp_root / "npm-cache")
    os.environ["PYINSTALLER_CONFIG_DIR"] = str(temp_root / "pyinstaller")
    os.environ["NODE_COMPILE_CACHE"] = str(temp_root / "node-cache")
    check_versions()
    project = tomllib.loads((ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    destination = RELEASE / f"ModelCheckup-{project['version']}-windows-x64.zip"
    RELEASE.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="modelcheckup-build-", dir=temp_root) as temporary:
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
        from sign_windows import sign_and_verify
        signed = sign_and_verify(bundle / "ModelCheckup.exe")
        archive = build / destination.name
        with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=6) as output:
            for path in sorted(bundle.rglob("*")):
                if path.is_file():
                    output.write(path, path.relative_to(bundle.parent).as_posix())
        with archive.open("rb") as handle:
            checksum = hashlib.file_digest(handle, "sha256").hexdigest()
        os.replace(archive, destination)
    print(f"{destination}\nSHA-256 {checksum}\nAuthenticode {'signed and verified' if signed else 'unsigned (no certificate configured)'}")


if __name__ == "__main__":
    main()
