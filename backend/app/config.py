import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2]


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("BENCH_DATA_DIR", ROOT / ".data")))
    allowed_hosts: list[str] = field(default_factory=lambda: os.getenv("BENCH_HOSTS", "localhost,127.0.0.1").split(","))
    allowed_origins: list[str] = field(default_factory=lambda: os.getenv(
        "BENCH_ORIGINS", "http://127.0.0.1:8789,http://localhost:8789,http://127.0.0.1:5173,http://localhost:5173"
    ).split(","))
    dist_dir: Path = ROOT / "frontend" / "dist"
    max_body_bytes: int = 24 * 1024 * 1024
    session_seconds: int = 8 * 60 * 60
    runtime_mode: str = field(default_factory=lambda: os.getenv("BENCH_RUNTIME", "server"))
    listen_port: int = 8789
    public_port: int | None = field(default_factory=lambda: int(os.environ["BENCH_PUBLIC_PORT"]) if os.getenv("BENCH_PUBLIC_PORT") else None)
    native_control: object | None = None

    def __post_init__(self):
        self.data_dir = Path(self.data_dir)
