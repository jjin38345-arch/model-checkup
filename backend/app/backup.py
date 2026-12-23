"""受控一致性备份：SQLite 快照 + 明确允许的数据文件，不打包 WAL、日志或锁。"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import zipfile

from .storage import Storage, utcnow


def _allowed_files(root: Path):
    if not root.is_dir() or root.is_symlink():
        return
    for current, directories, files in os.walk(root, followlinks=False):
        current_path = Path(current)
        directories[:] = sorted(name for name in directories if not name.startswith(".") and name not in {"logs", "tmp", "temp", "__pycache__"} and not (current_path / name).is_symlink())
        for name in sorted(files):
            path = current_path / name
            if path.is_symlink() or name.endswith((".lock", ".tmp", ".sqlite3-wal", ".sqlite3-shm")):
                continue
            yield path


def create_backup(storage: Storage, data_dir: Path, app_version: str):
    data_dir = Path(data_dir).resolve()
    if data_dir != storage.path.parent:
        raise ValueError("备份目录与数据库归属不一致")
    data_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    download_name = f"modelcheckup-backup-{stamp}.zip"
    snapshot_fd, snapshot_name = tempfile.mkstemp(prefix=".backup-snapshot-", suffix=".sqlite3", dir=data_dir)
    os.close(snapshot_fd)
    snapshot = Path(snapshot_name)
    snapshot.unlink()
    output_fd, output_name = tempfile.mkstemp(prefix=".backup-export-", suffix=".zip", dir=data_dir)
    os.close(output_fd)
    output = Path(output_name)
    manifest = {
        "schema": "model-checkup-backup-v1", "created_at": utcnow(), "app_version": app_version,
        "warning": "私人数据：包含加密保存的 API 密钥配置和明文测试报告，请像密码一样保管。",
        "contains_plaintext_runs": True, "contains_encrypted_profiles": True,
        "contains_sessions_or_cookies": False, "contains_logs_or_locks": False,
        "restore": "不提供一键覆盖恢复；请按受控文档流程停服后恢复。",
    }
    try:
        storage.backup_to(snapshot)
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            archive.write(snapshot, "bench.sqlite3")
            native_config = data_dir / "native.json"
            if native_config.is_file() and not native_config.is_symlink():
                archive.write(native_config, "native.json")
            for directory_name in ("fingerprints", "dubias"):
                root = data_dir / directory_name
                for path in _allowed_files(root) or ():
                    archive.write(path, f"{directory_name}/{path.relative_to(root).as_posix()}")
            archive.comment = manifest["warning"].encode("utf-8")
        with zipfile.ZipFile(output) as archive:
            if archive.testzip() is not None:
                raise RuntimeError("备份压缩包校验失败")
        return output, download_name
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    finally:
        snapshot.unlink(missing_ok=True)
