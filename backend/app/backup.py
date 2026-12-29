"""受控一致性备份：SQLite 快照 + 明确允许的数据文件，不打包 WAL、日志或锁。"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import zipfile

from vendor.modeltrace.validation import strict_json, text, timestamp

from . import dubias_store as dubias
from . import fingerprint_updates as modeltrace
from .storage import Storage, utcnow


def _walk_error(error: OSError):
    # os.walk 默认吞掉 scandir 异常，连未启用版本也可能悄悄漏备。
    raise error


def _is_link(info: os.stat_result) -> bool:
    # 包括 Windows 目录联接点，不能通过链接把库外文件放入私有备份。
    return stat.S_ISLNK(info.st_mode) or (
        os.name == "nt" and bool(info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    )


def _allowed_files(root: Path):
    try:
        info = root.lstat()
    except FileNotFoundError:
        return  # 从未初始化的库允许不存在，其余读取错误必须中止。
    if _is_link(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError("指纹库目录无效，已停止备份")
    for current, directories, files in os.walk(root, followlinks=False, onerror=_walk_error):
        current_path = Path(current)
        if current_path == root and "active.json" in directories:
            raise ValueError("指纹库启用指针不是普通文件，已停止备份")
        directories[:] = sorted(
            name for name in directories
            if not name.startswith(".") and name not in {"logs", "tmp", "temp", "__pycache__"}
            and not _is_link((current_path / name).lstat())
        )
        for name in sorted(files):
            if name.endswith((".lock", ".tmp", ".sqlite3-wal", ".sqlite3-shm")):
                continue
            path = current_path / name
            info = path.lstat()
            if _is_link(info):
                if path == root / "active.json":
                    raise ValueError("指纹库启用指针不能是链接，已停止备份")
                continue
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("指纹库含非普通文件，已停止备份")
            yield path


def _bundled_dubias_id() -> str:
    # 内置 Dubias 不复制到用户目录。只读程序清单，不能初始化存储或触发默认版本迁移。
    with (dubias.BUNDLED_DIR / dubias.BUNDLE).open("rb") as handle:
        bundle = dubias.validate_bundle(handle.read(dubias.MAX_BUNDLE_BYTES + 1))
    return "db-" + bundle["files"][dubias.DETECTOR]["sha256"]


def _member(archive: zipfile.ZipFile, name: str, limit: int) -> zipfile.ZipInfo:
    info = archive.getinfo(name)
    if not 0 < info.file_size <= limit:
        raise ValueError("指纹库文件长度异常")
    return info


class _ArchivedModelTrace(modeltrace.FingerprintStore):
    """只给读取器绑定隔离路径，不执行存储初始化、迁移或加锁。"""

    def __init__(self, root: Path):
        self.root = self.versions_dir = root
        self.pointer = root / "active.json"

    def verify(self):
        self._validated_data(self._active_manifest())


class _ArchivedDubias(dubias.DubiasStore):
    def __init__(self, root: Path):
        self.versions_dir = root

    def _bundled(self) -> dict:
        # 已有归档副本时，即使恰好与新内置版同 ID，也必须读取归档而不是程序文件。
        return {"id": None}

    def verify(self, version: str):
        manifest = self._manifest(version)
        bundle, detector = self._files(manifest)
        # 列表还会读取来源和创建时间；仅能载入检测器并不代表版本信息完整。
        text(manifest["source"], 2048)
        timestamp(manifest["created_at"])
        if (manifest["models"] != len(bundle["models"]) or manifest["built_at"] != bundle["built_at"]
                or manifest["data_schema"] != bundle["schema"] or manifest["detector_schema"] != bundle["detector_schema"]):
            raise ValueError("Dubias 清单与数据不一致")
        # _scorer 按摘要复用进程缓存，不能证明本次归档里的检测器与 bundle 能一起加载。
        dubias.build_scorer(bundle, detector)


def _validate_active_versions(archive: zipfile.ZipFile, data_dir: Path):
    """校验实际写入 ZIP 的版本及必需文件，不用源目录的存在性推断备份完整。"""
    names = set(archive.namelist())
    for root, pattern, required in (
        ("fingerprints", modeltrace.VERSION_RE, ((modeltrace.FILE_NAME, modeltrace.MAX_BANK_BYTES),)),
        ("dubias", dubias.VERSION_RE, ((dubias.BUNDLE, dubias.MAX_BUNDLE_BYTES),
                                       (dubias.DETECTOR, dubias.MAX_DETECTOR_BYTES))),
    ):
        pointer = f"{root}/active.json"
        versions = f"{root}/versions/"
        if pointer not in names:
            try:
                (data_dir / pointer).lstat()
            except FileNotFoundError:
                pass
            else:
                raise ValueError("指纹库启用指针未写入压缩包，已停止备份")
            if root == "fingerprints" and any(name.startswith(versions) for name in names):
                raise ValueError("ModelTrace 有已保存版本但缺少启用指针，已停止备份")
            continue  # 空新库，或 Dubias 使用程序内置默认版。
        try:
            raw_pointer = archive.read(_member(archive, pointer, 2048))
            metadata = strict_json(raw_pointer, 2048)
            version = metadata.get("active") if isinstance(metadata, dict) else None
            if not isinstance(version, str) or not pattern.fullmatch(version):
                raise ValueError("指纹库版本号异常")
            prefix = f"{versions}{version}/"
            if root == "dubias" and not any(name.startswith(prefix) for name in names):
                if version == _bundled_dubias_id():
                    continue
            # 只复制经版本正则约束的目录和固定文件名，不解压其他用户数据。短路径兼顾 Windows。
            with tempfile.TemporaryDirectory(prefix=".backup-", dir=data_dir) as temporary:
                directory = Path(temporary)
                staged = directory / version
                staged.mkdir()
                for filename, limit in (("manifest.json", 16384), *required):
                    info = _member(archive, prefix + filename, limit)
                    with archive.open(info) as source, (staged / filename).open("xb") as target:
                        shutil.copyfileobj(source, target)
                if root == "fingerprints":
                    (directory / "active.json").write_bytes(raw_pointer)
                    _ArchivedModelTrace(directory).verify()
                else:
                    _ArchivedDubias(directory).verify(version)
        except (KeyError, ValueError) as exc:
            raise ValueError(f"{root} 当前启用的指纹版本缺少有效清单或数据，已停止备份") from exc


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
                for path in _allowed_files(root):
                    archive.write(path, f"{directory_name}/{path.relative_to(root).as_posix()}")
            archive.comment = manifest["warning"].encode("utf-8")
        with zipfile.ZipFile(output) as archive:
            if archive.testzip() is not None:
                raise RuntimeError("备份压缩包校验失败")
            _validate_active_versions(archive, data_dir)
        return output, download_name
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    finally:
        snapshot.unlink(missing_ok=True)
