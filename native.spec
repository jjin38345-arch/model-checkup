from pathlib import Path

root = Path(SPECPATH)
reference = root / "backend" / "vendor" / "modeltrace"
dubias = root / "backend" / "vendor" / "dubias"
a = Analysis(
    [str(root / "backend" / "native_launcher.py")],
    pathex=[str(root / "backend")],
    binaries=[],
    datas=[
        (str(root / "frontend" / "dist"), "frontend/dist"),
        (str(root / "packs" / "*.json"), "packs"),
        (str(root / "packs" / "assets" / "*.png"), "packs/assets"),
        (str(reference / "data" / "unified_bank.json"), "vendor/modeltrace/data"),
        (str(reference / "LICENSE"), "vendor/modeltrace"),
        (str(reference / "provenance.json"), "vendor/modeltrace"),
        (str(dubias / "data" / "bundle.json"), "vendor/dubias/data"),
        (str(dubias / "data" / "shared_detector.bin"), "vendor/dubias/data"),
        (str(dubias / "data" / "tokenizer_bank.json"), "vendor/dubias/data"),
        (str(dubias / "templates.json"), "vendor/dubias"),
        (str(dubias / "LICENSE"), "vendor/dubias"),
        (str(dubias / "provenance.json"), "vendor/dubias"),
    ],
    hiddenimports=[
        "anyio._backends._asyncio",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.lifespan.on",
    ],
    # 只排除 Anaconda 带进来、项目确实不用的大包；.venv 里的依赖（如 fastapi 需要的 opentelemetry）不能排除。
    excludes=["pytest", "IPython", "tkinter", "matplotlib", "PyQt5", "PyQt6", "PySide2", "PySide6",
              "zmq", "jinja2", "pandas", "scipy", "notebook", "jupyter_client", "traitlets", "psutil", "gi",
              "cloudpickle", "dateutil"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="ModelCheckup", console=False, upx=False)
bundle = COLLECT(exe, a.binaries, a.datas, upx=False, name="ModelCheckup")
