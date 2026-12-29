"""生成不含运行数据、密钥和依赖缓存的源码 ZIP，版本号取自 backend/pyproject.toml。"""
import hashlib
import os
import tomllib
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "release"
VERSION = tomllib.loads((ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
DESTINATION = RELEASE / f"ModelCheckup-{VERSION}-source.zip"

paths = [ROOT / name for name in (
    "README.md", "CHANGELOG.md", "LICENSE", ".dockerignore", ".gitignore", ".env.example", "Dockerfile", "compose.yml", "native.spec", "frontend/public/boot-theme.js",
    "backend/native_launcher.py", "backend/pyproject.toml", "backend/constraints.txt",
    "frontend/index.html", "frontend/package.json", "frontend/package-lock.json", "frontend/tsconfig.json", "frontend/vite.config.ts",
    "packs/build_packs.py", "packs/core.json", "packs/specialized.json", "backend/vendor/modeltrace/LICENSE",
    "backend/vendor/modeltrace/provenance.json", "backend/vendor/modeltrace/data/unified_bank.json",
    "backend/vendor/dubias/LICENSE", "backend/vendor/dubias/provenance.json", "backend/vendor/dubias/templates.json",
    "backend/vendor/dubias/data/bundle.json", "backend/vendor/dubias/data/shared_detector.bin",
    "backend/vendor/dubias/data/tokenizer_bank.json", "backend/tests/dubias_conformance.json",
)]
for directory, suffixes in (
    ("backend/app", {".py"}), ("backend/vendor", {".py"}), ("backend/tests", {".py"}),
    ("frontend/src", {".ts", ".vue", ".css"}), ("packs/assets", {".png"}),
    ("scripts", {".py", ".cmd", ".sh"}), ("docs", {".md", ".png"}),
):
    paths.extend(p for p in (ROOT / directory).rglob("*") if p.is_file() and p.suffix in suffixes and "__pycache__" not in p.parts)

FORBIDDEN = {"backups", ".tmp", ".venv", ".data", "node_modules", "dist", "release", ".env", "bench.sqlite3", "native.json", "native.lock"}
RELEASE.mkdir(exist_ok=True)
work = ROOT / ".tmp" / "packaging"
work.mkdir(parents=True, exist_ok=True)
if not work.resolve().is_relative_to(ROOT / ".tmp"):
    raise SystemExit("源码归档目录超出项目临时目录")
with tempfile.TemporaryDirectory(prefix="src-", dir=work) as tmp:
    archive = Path(tmp) / DESTINATION.name
    with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=9) as output:
        for path in sorted(set(paths)):
            relative = path.relative_to(ROOT)
            assert not (set(relative.parts) & FORBIDDEN) and relative.parts[0] != "data", relative
            output.write(path, relative.as_posix())
    with ZipFile(archive) as package:
        assert package.testzip() is None
        names = set(package.namelist())
        assert {"frontend/src/components/SettingsView.vue", "backend/app/native.py", "backend/app/backup.py", "backend/app/diagnostics.py",
                "scripts/sign_windows.py", "scripts/version_check.py", "native.spec", "scripts/build_windows.cmd",
                "backend/app/dubias_store.py", "backend/vendor/dubias/data/shared_detector.bin",
                "backend/app/run_index.py", "backend/app/launch_guard.py", "backend/app/execution.py",
                "backend/app/outcomes.py", "backend/app/presets.py", "backend/app/runs_api.py",
                "frontend/src/styles/base.css", "frontend/src/components/ui/PulseDial.vue",
                "docs/images/overview.png", "docs/images/start.png", "docs/images/report.png",
                "docs/images/truncated.png", "docs/images/animation.png", "docs/images/themes.png"} <= names
    os.replace(archive, DESTINATION)
with DESTINATION.open("rb") as handle:
    print(DESTINATION, len(names), "files", DESTINATION.stat().st_size, "bytes", hashlib.file_digest(handle, "sha256").hexdigest())
