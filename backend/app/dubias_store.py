"""Dubias reference data: the bundled build plus data-only online updates.

An update downloads ``bundle.json`` and the zstd chunks of ``shared_detector.bin`` from a fixed list of
mirrors of the ``lmfpd-data`` npm package (the same files the upstream SDK uses), checks the SHA-256
named in ``bundle.json``, decodes the detector and scores a fixed self-test before activation. Python
code is never downloaded. Checksums give traceability, not signatures.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import shutil
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path

import vendor.dubias as upstream
from vendor.modeltrace.validation import BankValidationError, require, strict_json, text

from .fingerprint_updates import (
    FingerprintUpdateError, _fsync_directory, _json_bytes, _not_link, _open, _transport_error,
    _write_fsynced, file_lock, update_network_options,
)

REPOSITORY = "Ikaleio/dubias"
SOURCE = f"https://github.com/{REPOSITORY}"
DATA_SCHEMA = "lmfpd-data-v1"
DETECTOR_SCHEMA = "shared-detector-v2"
DETECTOR = "shared_detector.bin"
BUNDLE = "bundle.json"
#: Tried in order. jsDelivr and its mainland-China mirror serve the npm package; the last is the upstream site.
SOURCES = (
    "https://cdn.jsdelivr.net/npm/lmfpd-data@latest/",
    "https://cdn.jsdmirror.com/npm/lmfpd-data@latest/",
    "https://lm.ikale.io/data/",
)
BUNDLED_DIR = Path(upstream.__file__).resolve().parent / "data"
VERSION_RE = re.compile(r"db-[0-9a-f]{64}\Z")
SHA_RE = re.compile(r"[0-9a-f]{64}\Z")
PART_RE = re.compile(r"shared_detector\.bin\.[0-9a-f]{16}\.[0-9]{1,2}\.zst\Z")
MAX_BUNDLE_BYTES = 1024 * 1024
MAX_DETECTOR_BYTES = 32 * 1024 * 1024
MAX_PART_BYTES = 16 * 1024 * 1024
MAX_PARTS = 16
CHUNK_SECONDS = 180
NOTE = ("Dubias 的置信度只在参考库内的模型之间分配；库外模型也会得到一个「最像」的候选，"
        "排名和置信度都不是身份证明。SHA256 仅用于校验/追溯，不是签名。")
_HEADERS = {"Accept": "*/*", "User-Agent": "local-model-checkup-data/1"}
_ERRORS = {
    "source_http": "数据源返回错误状态；已依次尝试所有数据源，当前指纹库未改变。",
    "schema_incompatible": "数据格式或检测器版本与本程序不兼容，未激活；请升级程序。",
    "checksum": "下载的检测器校验不一致（可能是数据源正在同步），未激活；请稍后重试。",
    "self_test": "新数据未通过离线自检，未激活。",
    "storage_error": "指纹库存储读取或写入失败；请检查本地文件及权限。",
    "version_not_found": "指纹版本不存在。",
    "active_version": "不能删除当前启用的指纹版本；请先切换版本。",
    "protected_version": "该指纹版本正在被任务使用，不能删除。",
    "bundled_version": "程序内置的版本不能删除。",
    "delete_failed": "删除失败，目标版本尚未删除；当前启用版本未改变。",
}
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_SCORERS: dict[str, object] = {}
_SCORERS_LOCK = threading.Lock()


def _error(code: str) -> FingerprintUpdateError:
    return FingerprintUpdateError(_ERRORS[code], code)


def _source_error(exc: Exception) -> FingerprintUpdateError:
    error = _transport_error(exc)
    if error.code.startswith("github_") or error.code == "http_error":
        return _error("source_http")
    return error


def validate_bundle(raw: bytes) -> dict:
    """Shape of the npm ``bundle.json``; it also stands in for ``unified_bank.json`` when scoring."""
    bundle = strict_json(raw, MAX_BUNDLE_BYTES)
    require(type(bundle) is dict and bundle.get("schema") == DATA_SCHEMA
            and bundle.get("detector_schema") == DETECTOR_SCHEMA, "Unsupported Dubias data schema")
    text(bundle.get("built_at"), 64)
    models = bundle.get("models")
    require(type(models) is list and 2 <= len(models) <= 512, "Invalid Dubias model list")
    ids = set()
    for model in models:
        require(type(model) is dict, "Invalid Dubias model")
        for key in ("id", "display_name", "family", "family_name"):
            text(model.get(key), 200)
        require(model["id"] not in ids, "Duplicate Dubias model")
        ids.add(model["id"])
        require(type(model.get("response_count")) is int and 0 < model["response_count"] < 10**6, "Invalid response count")
    files = bundle.get("files")
    require(type(files) is dict and type(files.get(DETECTOR)) is dict, "Missing detector entry")
    entry = files[DETECTOR]
    parts = entry.get("parts")
    require(type(parts) is list and 1 <= len(parts) <= MAX_PARTS and all(type(p) is str and PART_RE.fullmatch(p) for p in parts)
            and len(set(parts)) == len(parts), "Invalid detector parts")
    require(type(entry.get("sha256")) is str and SHA_RE.fullmatch(entry["sha256"]) is not None, "Invalid detector checksum")
    return bundle


def _supports(bank: dict, detector: dict) -> bool:
    """Port of lmfpd._data._supports: the bank and detector describe the same models and build."""
    models = bank.get("models")
    ids, counts = detector.get("model_ids"), detector.get("response_counts")
    if (detector.get("schema") != DETECTOR_SCHEMA or bank.get("built_at") != detector.get("bank_built_at")
            or not isinstance(ids, list) or counts is None or len(models) != len(ids) or len(counts) < len(ids)):
        return False
    return all(model.get("id") == model_id and model.get("response_count") == count
               for model, model_id, count in zip(models, ids, counts))


def _self_test_outputs() -> list[dict]:
    outputs = []
    for count, seed, step in ((300, 5, 31), (310, 11, 43), (320, 23, 59)):
        values, x = [], seed
        for k in range(count):
            x = (x * step + 17) % 177 + 1
            values.append(x if k % 2 else 356 - x)
        outputs.append({"text": ", ".join(map(str, values)), "expected_count": count})
    return outputs


def build_scorer(bundle: dict, detector_bytes: bytes):
    """Decode, bind and self-test; raises BankValidationError for anything unusable."""
    try:
        detector = upstream.decode_detector(detector_bytes)
        require(type(detector) is dict and _supports(bundle, detector), "Detector does not match bundle")
        scorer = upstream.Scorer(bundle, detector)
        result = scorer.analyze(_self_test_outputs(), False)
    except BankValidationError:
        raise
    except Exception:
        raise BankValidationError("Dubias detector self-test failed") from None
    require(result.get("decision") == "scored" and len(result.get("results", [])) == len(bundle["models"])
            and all(math.isfinite(item["score"]) for item in result["results"]), "Dubias detector self-test failed")
    return scorer


def _decompress(data: bytes, limit: int) -> bytes:
    try:
        import zstandard
    except ImportError:  # pragma: no cover - dependency declared in pyproject
        raise _error("schema_incompatible") from None
    chunks, total = [], 0
    with zstandard.ZstdDecompressor().stream_reader(data, read_across_frames=True) as reader:
        while True:
            chunk = reader.read(1 << 20)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise _error("schema_incompatible")
            chunks.append(chunk)
    return b"".join(chunks)


class DubiasStore:
    def __init__(self, data_dir: Path, network_provider=None):
        self._network_provider = network_provider
        self.root = Path(data_dir).resolve() / "dubias"
        self.versions_dir = self.root / "versions"
        self.pointer = self.root / "active.json"
        for directory in (self.root, self.versions_dir):
            _not_link(directory)
            directory.mkdir(parents=True, exist_ok=True)
        with _LOCKS_GUARD:
            self._thread_lock = _LOCKS.setdefault(os.path.normcase(str(self.root)), threading.RLock())

    # ----- bundled build (read in place from the program files; it follows the program version)
    @staticmethod
    def _read(path: Path, limit: int) -> bytes:
        _not_link(path)
        with path.open("rb") as handle:
            require(os.fstat(handle.fileno()).st_size <= limit, "Local file size limit exceeded")
            raw = handle.read(limit + 1)
        require(len(raw) <= limit, "Local file size limit exceeded")
        return raw

    def _bundled(self) -> dict:
        bundle = validate_bundle(self._read(BUNDLED_DIR / BUNDLE, MAX_BUNDLE_BYTES))
        sha = bundle["files"][DETECTOR]["sha256"]
        return {"id": f"db-{sha}", "sha256": sha, "built_at": bundle["built_at"], "models": len(bundle["models"]),
                "created_at": bundle["built_at"], "origin": "bundled", "source": f"{SOURCE}（程序内置）"}

    def _manifest(self, version: str) -> dict:
        require(type(version) is str and VERSION_RE.fullmatch(version) is not None, "非法指纹版本 ID")
        bundled = self._bundled()
        if version == bundled["id"]:
            return bundled
        directory = self.versions_dir / version
        for path in (self.versions_dir, directory):
            _not_link(path)
        manifest = strict_json(self._read(directory / "manifest.json", 16384), 16384)
        require(type(manifest) is dict and manifest.get("id") == version == f"db-{manifest.get('sha256')}",
                "Manifest/version mismatch")
        require(manifest.get("origin") == "online" and type(manifest.get("models")) is int, "Invalid source metadata")
        text(manifest.get("built_at"), 64)
        return manifest

    def _files(self, manifest: dict) -> tuple[dict, bytes]:
        directory = BUNDLED_DIR if manifest["origin"] == "bundled" else self.versions_dir / manifest["id"]
        bundle = validate_bundle(self._read(directory / BUNDLE, MAX_BUNDLE_BYTES))
        detector = self._read(directory / DETECTOR, MAX_DETECTOR_BYTES)
        require(hashlib.sha256(detector).hexdigest() == manifest["sha256"] == bundle["files"][DETECTOR]["sha256"],
                "Dubias detector checksum mismatch")
        return bundle, detector

    def _active_id(self) -> str:
        bundled = self._bundled()["id"]
        if not self.pointer.exists():
            return bundled
        try:
            pointer = strict_json(self._read(self.pointer, 2048), 2048)
            version = pointer["active"]
            self._manifest(version)
            return version
        except (KeyError, TypeError, OSError, ValueError):
            # The pointed build was an older bundled build (program upgraded) or was removed: use the bundled one.
            return bundled

    def _write_pointer(self, version: str) -> None:
        _not_link(self.pointer)
        fd, temporary = tempfile.mkstemp(prefix=".active-", suffix=".tmp", dir=self.root)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(_json_bytes({"active": version}))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.pointer)
            _fsync_directory(self.root)
        finally:
            Path(temporary).unlink(missing_ok=True)

    def _locked(self):
        return file_lock(self.root, self._thread_lock)

    def _scorer(self, manifest: dict):
        key = manifest["sha256"]
        with _SCORERS_LOCK:
            hit = _SCORERS.get(key)
        if hit is not None:
            return hit
        bundle, detector = self._files(manifest)
        scorer = build_scorer(bundle, detector)
        with _SCORERS_LOCK:
            if len(_SCORERS) >= 2:
                _SCORERS.clear()
            _SCORERS[key] = scorer
        return scorer

    # ----- public API
    def _status(self) -> dict:
        active = self._active_id()
        manifests = {self._bundled()["id"]: self._bundled()}
        for entry in self.versions_dir.iterdir():
            if VERSION_RE.fullmatch(entry.name) and entry.name not in manifests:
                try:
                    manifests[entry.name] = self._manifest(entry.name)
                except (OSError, ValueError):
                    continue
        bundle, _ = self._files(manifests[active])
        families: dict[str, int] = {}
        for model in bundle["models"]:
            families[model["family_name"]] = families.get(model["family_name"], 0) + 1
        versions = sorted(({key: m[key] for key in ("id", "sha256", "built_at", "created_at", "models", "origin", "source")}
                           for m in manifests.values()), key=lambda m: (m["built_at"], m["id"]), reverse=True)
        return {"engine": "dubias", "active": active, "versions": versions, "source": SOURCE,
                "coverage": [model["display_name"] for model in bundle["models"]],
                "families": [{"name": name, "count": count} for name, count in families.items()], "note": NOTE}

    def status(self) -> dict:
        with self._locked():
            return self._status()

    def snapshot(self) -> dict:
        with self._locked():
            manifest = self._manifest(self._active_id())
        return {"engine": "dubias", "id": manifest["id"], "version": manifest["id"], "sha256": manifest["sha256"],
                "built_at": manifest["built_at"], "origin": manifest["origin"], "source": SOURCE}

    def scorer_for_snapshot(self, snapshot: dict):
        require(type(snapshot) is dict and type(snapshot.get("id")) is str, "Invalid snapshot")
        with self._locked():
            manifest = self._manifest(snapshot["id"])
        require(snapshot.get("sha256") == manifest["sha256"], "Snapshot mismatch")
        return self._scorer(manifest)

    def _network(self) -> dict:
        try:
            return update_network_options(self._network_provider() if self._network_provider is not None else None)
        except Exception:
            raise FingerprintUpdateError("网络设置无效；自定义代理仅支持无凭据的 HTTP/HTTPS 主机与端口。", "network_config") from None

    def _fetch_bundle(self, network) -> tuple[str, bytes, dict]:
        """The first source that serves a valid bundle.json."""
        failure = None
        for source in SOURCES:
            try:
                raw = _open(source + BUNDLE, MAX_BUNDLE_BYTES, headers=_HEADERS, network=network)
                return source, raw, validate_bundle(raw)
            except BankValidationError:
                failure = failure or _error("schema_incompatible")
            except (OSError, HTTPException, ValueError) as exc:
                failure = _source_error(exc)
        raise failure

    def check(self) -> dict:
        current = ""
        try:
            with self._locked():
                current = self._active_id()
                active = self._manifest(current)
            _, _, bundle = self._fetch_bundle(self._network())
            remote = bundle["files"][DETECTOR]["sha256"]
            available = remote != active["sha256"]
            return {"status": "available" if available else "current", "available": available, "current": current,
                    "remote": {"built_at": bundle["built_at"], "models": len(bundle["models"]), "sha256": remote},
                    "message": f"发现新的 Dubias 指纹数据（{bundle['built_at'][:10]}，{len(bundle['models'])} 个模型）；"
                               "通过校验和离线自检后才会启用。" if available else "当前指纹数据已是最新版本。"}
        except FingerprintUpdateError as error:
            return {"status": "error", "available": False, "current": current,
                    "message": "检查失败，未安装任何数据。" + str(error), "error_code": error.code}
        except (OSError, ValueError):
            return {"status": "error", "available": False, "current": current,
                    "message": "检查失败，未安装任何数据。" + _ERRORS["storage_error"], "error_code": "storage_error"}

    def update(self) -> dict:
        network = self._network()
        source, raw_bundle, bundle = self._fetch_bundle(network)
        entry = bundle["files"][DETECTOR]
        compressed, total = [], 0
        try:
            for part in entry["parts"]:
                chunk = _open(f"{source}chunks/{part}", MAX_PART_BYTES, headers=_HEADERS, network=network,
                              seconds=CHUNK_SECONDS)
                total += len(chunk)
                if total > MAX_DETECTOR_BYTES:
                    raise _error("schema_incompatible")
                compressed.append(chunk)
        except FingerprintUpdateError as error:
            raise _source_error(error) if error.code.startswith("github_") else error from None
        except (OSError, HTTPException, ValueError) as exc:
            raise _source_error(exc) from None
        try:
            detector = _decompress(b"".join(compressed), MAX_DETECTOR_BYTES)
        except FingerprintUpdateError:
            raise
        except Exception:
            raise _error("schema_incompatible") from None
        if hashlib.sha256(detector).hexdigest() != entry["sha256"]:
            raise _error("checksum")
        try:
            build_scorer(bundle, detector)
        except BankValidationError:
            raise _error("self_test") from None
        with self._locked():
            try:
                version = self._install(raw_bundle, bundle, detector, source)
                self._write_pointer(version)
                return self._status()
            except (OSError, ValueError):
                raise _error("storage_error") from None

    def _install(self, raw_bundle: bytes, bundle: dict, detector: bytes, source: str) -> str:
        sha = bundle["files"][DETECTOR]["sha256"]
        version = f"db-{sha}"
        if version == self._bundled()["id"]:
            return version
        destination = self.versions_dir / version
        _not_link(destination)
        if destination.exists():
            self._files(self._manifest(version))
            return version
        stage = Path(tempfile.mkdtemp(prefix=".staging-", dir=self.versions_dir))
        try:
            manifest = {"id": version, "sha256": sha, "built_at": bundle["built_at"], "models": len(bundle["models"]),
                        "created_at": datetime.now(timezone.utc).isoformat(), "origin": "online",
                        "source": source + BUNDLE, "data_schema": DATA_SCHEMA, "detector_schema": DETECTOR_SCHEMA}
            _write_fsynced(stage / BUNDLE, raw_bundle)
            _write_fsynced(stage / DETECTOR, detector)
            _write_fsynced(stage / "manifest.json", _json_bytes(manifest))
            _fsync_directory(stage)
            os.replace(stage, destination)
            _fsync_directory(self.versions_dir)
        finally:
            if stage.exists():
                shutil.rmtree(stage)
        return version

    def activate(self, version: str) -> dict:
        with self._locked():
            try:
                manifest = self._manifest(version)
            except (OSError, ValueError):
                raise _error("version_not_found") from None
            self._scorer(manifest)  # Re-verify checksum and self-test before switching.
            self._write_pointer(version)
            return self._status()

    def delete(self, version: str, protected_versions=()) -> dict:
        with self._locked():
            require(type(version) is str and VERSION_RE.fullmatch(version) is not None, "非法指纹版本 ID")
            if version == self._bundled()["id"]:
                raise _error("bundled_version")
            if version == self._active_id():
                raise _error("active_version")
            if version in protected_versions:
                raise _error("protected_version")
            directory = self.versions_dir / version
            if not directory.is_dir():
                raise _error("version_not_found")
            for parent, directories, files in os.walk(directory, followlinks=False):
                _not_link(Path(parent))
                for name in directories + files:
                    _not_link(Path(parent) / name)
            quarantine = self.versions_dir / f".deleting-{uuid.uuid4().hex}"
            try:
                os.rename(directory, quarantine)
            except OSError:
                raise _error("delete_failed") from None
            shutil.rmtree(quarantine, ignore_errors=True)
            return self._status()
