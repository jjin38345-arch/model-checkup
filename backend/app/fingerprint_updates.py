"""Immutable data-only updates; checksums do not authenticate offline provenance."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import ipaddress
import os
import re
import shutil
import socket
import ssl
import stat
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from vendor.modeltrace.validation import (
    ALGORITHM, BANK_SCHEMA, BUNDLED_BANK, BUNDLED_COMMIT, BUNDLED_SHA256, CODE_COMMIT,
    COMMIT_RE, MAX_BANK_BYTES, MAX_BUNDLE_BYTES, REPOSITORY, SCORE_NOTE,
    SHA_RE, VERSION_RE, BankValidationError, decode_base64, obj, require,
    strict_json, timestamp, validated_bank,
)

SOURCE = f"https://github.com/{REPOSITORY}"
BUNDLE_SCHEMA = "modeltrace-data-bundle-v1"
DATA_PATH = "data/unified_bank.json"
FILE_NAME = "unified_bank.json"
API_ROOT = f"https://api.github.com/repos/{REPOSITORY}"
COMMITS_URL = f"{API_ROOT}/commits?path={DATA_PATH}&per_page=1"
CONTENTS_URL = f"{API_ROOT}/contents/{DATA_PATH}"
MAX_COMMIT_BYTES = 262144
# Accommodate base64, line wrapping and JSON overhead even for a 16 MiB bank.
# GitHub may instead send encoding=none for files above 1 MiB.
MAX_METADATA_BYTES = 2 * MAX_BANK_BYTES + 65536
DOWNLOAD_SECONDS = 45
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


class FingerprintUpdateError(ValueError):
    """Safe-to-display message and stable machine-readable code."""

    def __init__(self, message: str, code: str = "update_failed"):
        super().__init__(message)
        self.code = code


_ERRORS = {
    "network_config": "网络设置无效；自定义代理仅支持无凭据的 HTTP/HTTPS 主机与端口。",
    "untrusted_url": "只允许请求固定数据仓库的提交和指纹数据路径。",
    "redirect_blocked": "数据更新不允许重定向；当前指纹库未改变。",
    "tls_error": "TLS 握手或证书验证失败；可检查网络或手动设置代理，不会关闭 TLS 验证。",
    "dns_error": "数据源或代理主机的 DNS 解析失败；请检查网络设置。",
    "connection_error": "无法连接数据源或代理；请检查网络或手动设置代理。",
    "timeout": "数据源请求超时；当前指纹库未改变，请稍后重试。",
    "github_rate_limit": "GitHub 请求限流；请稍后重试。",
    "github_forbidden": "GitHub 拒绝请求（HTTP 403）；请检查网络或稍后重试。",
    "github_not_found": "GitHub 未找到该固定提交或数据文件（HTTP 404）。",
    "http_error": "GitHub 返回异常 HTTP 状态；请稍后重试。",
    "response_format": "数据源响应格式无效或不完整；当前指纹库未改变。",
    "response_size": "数据源响应超过允许的体积上限；当前指纹库未改变。",
    "schema_incompatible": "数据 schema、算法或张量不兼容或无效，未激活；请升级程序或选择兼容版本。",
    "invalid_commit": "commit 必须为 40 位小写十六进制固定提交，不允许分支或 URL。",
    "storage_error": "指纹库存储读取或写入失败；请检查本地文件及权限。",
    "active_version": "不能删除当前启用的指纹版本；请先切换版本。",
    "protected_version": "该指纹版本正在被任务使用，不能删除。",
    "version_not_found": "待删除的本地指纹版本不存在。",
    "delete_failed": "删除失败，目标版本尚未删除；当前启用版本未改变。",
    "delete_incomplete": "版本已隔离并从列表移除，但隔离目录清理失败；当前启用版本未改变，请检查存储权限。",
}


def _error(code: str) -> FingerprintUpdateError:
    return FingerprintUpdateError(_ERRORS[code], code)


def update_network_options(network=None) -> dict:
    if network is None:
        return {"mode": "system", "url": ""}
    if (type(network) is not dict or set(network) - {"mode", "url"}
            or network.get("mode") not in ("system", "direct", "custom")
            or type(network.get("url", "")) is not str):
        raise _error("network_config")
    mode, url = network["mode"], network.get("url", "")
    if mode != "custom":
        return {"mode": mode, "url": ""}
    try:
        if (not url or len(url) > 2048 or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url)
                or any(c in url for c in ("\\", "?", "#"))):
            raise ValueError
        parsed = urlsplit(url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.path not in ("", "/") or parsed.netloc.endswith(":")):
            raise ValueError
        host, port = parsed.hostname, parsed.port
        if port is not None and not 1 <= port <= 65535:
            raise ValueError
        if ":" in host:
            host = f"[{ipaddress.IPv6Address(host).compressed}]"
        else:
            host = host.encode("idna").decode("ascii").lower()
            if len(host) > 253 or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                                      for label in host.rstrip(".").split(".")):
                raise ValueError
        # No credentials, path, query or fragment survive normalization.
        return {"mode": mode, "url": f"{parsed.scheme}://{host}" + (f":{port}" if port is not None else "")}
    except (ValueError, UnicodeError):
        raise _error("network_config") from None


class _ExplicitProxyHandler(ProxyHandler):
    def proxy_open(self, req, proxy, type):
        # Unlike the system mode, a user's explicit proxy must not be bypassed
        # by process-wide NO_PROXY. The target is always the allowlisted HTTPS URL.
        parsed = urlsplit(proxy)
        req.set_proxy(parsed.netloc, parsed.scheme)
        return None


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise _error("redirect_blocked")


def _transport_error(exc: Exception) -> FingerprintUpdateError:
    if isinstance(exc, FingerprintUpdateError):
        return exc
    if isinstance(exc, HTTPError):
        if exc.code == 429 or (exc.code == 403 and
                (exc.headers.get("X-RateLimit-Remaining") == "0" or exc.headers.get("Retry-After"))):
            code = "github_rate_limit"
        else:
            code = {403: "github_forbidden", 404: "github_not_found"}.get(exc.code, "http_error")
            if 300 <= exc.code < 400:
                code = "redirect_blocked"
        return _error(code)
    reason = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(reason, ssl.SSLError):
        return _error("tls_error")
    if isinstance(reason, socket.gaierror):
        return _error("dns_error")
    if isinstance(reason, TimeoutError):
        return _error("timeout")
    if isinstance(reason, (OSError, URLError)) or isinstance(exc, URLError):
        return _error("connection_error")
    return _error("response_format")


def _fetch(url: str, limit: int, *, accept: str = "application/vnd.github+json", network=None) -> bytes:
    if type(url) is not str or not (url == COMMITS_URL or
            (url.startswith(CONTENTS_URL + "?ref=") and
             COMMIT_RE.fullmatch(url[len(CONTENTS_URL + "?ref="):]) is not None)):
        raise _error("untrusted_url")
    if type(limit) is not int or not 0 < limit <= MAX_METADATA_BYTES:
        raise _error("response_size")
    return _open(url, limit, headers={"Accept": accept, "User-Agent": "local-modeltrace-data/1",
                                      "X-GitHub-Api-Version": "2022-11-28"}, network=network)


def _open(url: str, limit: int, *, headers: dict, network=None, seconds: float = DOWNLOAD_SECONDS) -> bytes:
    """Bounded HTTPS GET without redirects. Callers must allowlist ``url`` first."""
    if type(url) is not str or not url.startswith("https://"):
        raise _error("untrusted_url")
    if type(limit) is not int or not 0 < limit <= 64 * 1024 * 1024:
        raise _error("response_size")
    options = update_network_options(network)
    handlers = [_NoRedirect()]
    if options["mode"] == "direct":
        handlers.append(ProxyHandler({}))
    elif options["mode"] == "custom":
        handlers.append(_ExplicitProxyHandler({"http": options["url"], "https": options["url"]}))
    request = Request(url, headers=headers)
    deadline = time.monotonic() + seconds
    try:
        # Default HTTPSHandler performs normal certificate/hostname verification.
        # No auth handler, model key, GitHub credential, or global opener is used.
        with build_opener(*handlers).open(request, timeout=20) as response:
            if getattr(response, "status", 200) != 200:
                raise _error("http_error")
            length = response.headers.get("Content-Length")
            if length is not None:
                if not re.fullmatch(r"[0-9]{1,20}", length) or int(length) > limit:
                    raise _error("response_size")
                length = int(length)
            if response.headers.get("Content-Encoding", "identity") != "identity":
                raise _error("response_format")
            chunks, total = [], 0
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise _error("timeout")
                # Bound every socket read by the remaining total deadline too.
                sock = getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None)
                if sock is not None:
                    sock.settimeout(min(20, remaining))
                chunk = response.read1(min(65536, limit + 1 - total))
                if time.monotonic() > deadline:
                    raise _error("timeout")
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise _error("response_size")
                chunks.append(chunk)
            if length is not None and total != length:
                raise _error("response_format")
            return b"".join(chunks)
    except (OSError, URLError, HTTPException, ValueError) as exc:
        # Never include exception strings, proxy URLs, or response bodies.
        error = _transport_error(exc)
        if isinstance(exc, HTTPError):
            exc.close()
        raise error from None


def _remote_json(raw: bytes, limit: int):
    try:
        return strict_json(raw, limit)
    except ValueError:
        raise _error("response_format") from None


def _git_blob_sha(raw: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()


def _commit(value: str) -> str:
    if type(value) is not str or COMMIT_RE.fullmatch(value) is None:
        raise _error("invalid_commit")
    return value


def make_bundle(raw: bytes, commit: str = BUNDLED_COMMIT) -> dict:
    """Build an offline import example from complete upstream JSON bytes."""
    _commit(commit)
    require(type(raw) is bytes and len(raw) <= MAX_BANK_BYTES, "Bank size limit exceeded")
    return {"schema": BUNDLE_SCHEMA, "repository": REPOSITORY, "commit": commit,
            "algorithm": ALGORITHM, "files": {FILE_NAME: {
                "encoding": "base64", "sha256": hashlib.sha256(raw).hexdigest(),
                "content": base64.b64encode(raw).decode("ascii")}}}


def _json_bytes(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _write_fsynced(path: Path, data: bytes) -> None:
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _fsync_directory(path: Path) -> None:
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _not_link(path: Path) -> None:
    require(not path.is_symlink() and not (hasattr(path, "is_junction") and path.is_junction()),
            "Fingerprint storage does not allow symbolic links/junctions")
    # Python < 3.12 has no Path.is_junction(), but Windows exposes reparse flags.
    if os.name == "nt":
        try:
            attributes = getattr(path.lstat(), "st_file_attributes", 0)
        except FileNotFoundError:
            return
        require(not attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                "Fingerprint storage does not allow reparse points")


@contextmanager
def file_lock(root: Path, thread_lock):
    """Serialize threads, multiple store instances, and application processes (one lock file per root)."""
    with thread_lock:
        lock_path = root / ".update.lock"
        _not_link(lock_path)
        with lock_path.open("a+b") as handle:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            deadline = time.monotonic() + 120
            acquired = False
            while not acquired:
                try:
                    handle.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    acquired = True
                except OSError:
                    if time.monotonic() >= deadline:
                        raise FingerprintUpdateError("指纹库正被另一更新占用，请稍后重试")
                    time.sleep(0.05)
            try:
                yield
            finally:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class FingerprintStore:
    def __init__(self, data_dir: Path, network_provider=None):
        if network_provider is not None and not callable(network_provider):
            raise _error("network_config")
        self._network_provider = network_provider
        self.data_dir = Path(data_dir).resolve()
        self.root = self.data_dir / "fingerprints"
        self.versions_dir = self.root / "versions"
        self.pointer = self.root / "active.json"
        for directory in (self.root, self.versions_dir):
            _not_link(directory)
            directory.mkdir(parents=True, exist_ok=True)
        with _LOCKS_GUARD:
            self._thread_lock = _LOCKS.setdefault(os.path.normcase(str(self.root)), threading.RLock())
        with self._locked():
            if not self.pointer.exists():
                raw = self._read_bytes(BUNDLED_BANK, MAX_BANK_BYTES)
                require(hashlib.sha256(raw).hexdigest() == BUNDLED_SHA256, "Bundled bank checksum mismatch")
                self._install(raw, BUNDLED_COMMIT, "bundled")
            else:
                active = self._active_manifest()  # Never silently overwrite corrupt existing state.
                followed = self.root / "bundled-followed.json"
                last_followed = ""
                if followed.exists():
                    try:
                        meta = strict_json(self._read_bytes(followed, 2048), 2048)
                        if type(meta) is dict and type(meta.get("sha256")) is str and SHA_RE.fullmatch(meta["sha256"]):
                            last_followed = meta["sha256"]
                    except (OSError, ValueError):
                        last_followed = ""
                if (active["origin"] == "bundled" and active["sha256"] != BUNDLED_SHA256
                        and last_followed != BUNDLED_SHA256):
                    # Follow the program's new bundled default at most once per bundled build, and only
                    # when the user has not manually switched to an online/offline version. A manual switch
                    # back afterwards is respected across restarts.
                    try:
                        raw = self._read_bytes(BUNDLED_BANK, MAX_BANK_BYTES)
                        require(hashlib.sha256(raw).hexdigest() == BUNDLED_SHA256, "Bundled bank checksum mismatch")
                        self._install(raw, BUNDLED_COMMIT, "bundled")
                    except (OSError, ValueError):
                        # Best-effort default migration: never block startup when the previous active build is intact.
                        return
                    temporary_marker = self.root / f".bundled-followed-{uuid.uuid4().hex}.tmp"
                    try:
                        _write_fsynced(temporary_marker, _json_bytes({"sha256": BUNDLED_SHA256}))
                        os.replace(temporary_marker, followed)
                    except OSError:
                        pass  # Bookkeeping marker failure must never block startup after a successful switch.
                    finally:
                        try:
                            temporary_marker.unlink(missing_ok=True)
                        except OSError:
                            pass

    @contextmanager
    def _locked(self):
        """Serialize threads, multiple store instances, and application processes."""
        with file_lock(self.root, self._thread_lock):
            yield

    @staticmethod
    def _read_bytes(path: Path, limit: int) -> bytes:
        _not_link(path)
        with path.open("rb") as handle:
            require(os.fstat(handle.fileno()).st_size <= limit, "Local file size limit exceeded")
            raw = handle.read(limit + 1)
        require(len(raw) <= limit, "Local file size limit exceeded")
        return raw

    def _version_dir(self, version: str) -> Path:
        require(type(version) is str and VERSION_RE.fullmatch(version) is not None, "非法指纹版本 ID")
        directory = self.versions_dir / version
        for path in (self.root, self.versions_dir, directory):
            _not_link(path)
        require(directory.resolve() == directory, "Version path escaped immutable store")
        return directory

    def _manifest(self, version: str) -> dict:
        directory = self._version_dir(version)
        manifest = strict_json(self._read_bytes(directory / "manifest.json", 16384), 16384)
        obj(manifest, "id commit sha256 created_at models source origin algorithm bank_schema code_commit")
        _commit(manifest["commit"])
        require(type(manifest["sha256"]) is str and SHA_RE.fullmatch(manifest["sha256"]) is not None,
                "Invalid manifest checksum")
        require(manifest["id"] == version == f"mt-{manifest['commit']}-{manifest['sha256']}", "Manifest/version mismatch")
        require(manifest["algorithm"] == ALGORITHM and manifest["bank_schema"] == BANK_SCHEMA
                and manifest["code_commit"] == CODE_COMMIT, "存储算法不兼容，请升级程序")
        require(manifest["source"] == f"{SOURCE}@{manifest['commit']}"
                and manifest["origin"] in ("bundled", "github", "offline-declared"), "Invalid source metadata")
        require(type(manifest["models"]) is int and 2 <= manifest["models"] <= 64, "Invalid model count")
        timestamp(manifest["created_at"])
        return manifest

    def _active_pointer(self) -> dict:
        _not_link(self.pointer)
        active = strict_json(self._read_bytes(self.pointer, 2048), 2048)
        obj(active, "active previous")
        self._version_dir(active["active"])
        if active["previous"] is not None:
            self._version_dir(active["previous"])
        return active

    def _active_manifest(self) -> dict:
        return self._manifest(self._active_pointer()["active"])

    def _validated_data(self, manifest: dict) -> tuple[bytes, dict]:
        raw = self._read_bytes(self._version_dir(manifest["id"]) / FILE_NAME, MAX_BANK_BYTES)
        bank = validated_bank(raw, manifest["sha256"])
        require(len(bank["models"]) == manifest["models"], "Manifest/model count mismatch")
        return raw, bank

    def _bank(self, manifest: dict) -> dict:
        return self._validated_data(manifest)[1]

    def _write_pointer(self, pointer: dict) -> None:
        _not_link(self.pointer)
        before = self._read_bytes(self.pointer, 2048) if self.pointer.exists() else None
        fd, temporary = tempfile.mkstemp(prefix=".active-", suffix=".tmp", dir=self.root)
        temporary_path = Path(temporary)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(_json_bytes(pointer))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_path, self.pointer)
            try:
                _fsync_directory(self.root)
            except OSError:
                # If the durability check fails after replace, restore the old
                # pointer rather than report a failed update with a new active.
                if before is not None:
                    _write_fsynced(temporary_path, before)
                    os.replace(temporary_path, self.pointer)
                else:
                    self.pointer.unlink()
                raise
        finally:
            temporary_path.unlink(missing_ok=True)

    def _activate(self, version: str) -> None:
        previous = self._active_manifest()["id"] if self.pointer.exists() else None
        if previous != version:
            self._write_pointer({"active": version, "previous": previous})

    def _install(self, raw: bytes, commit: str, origin: str, *, activate: bool = True) -> str:
        _commit(commit)
        bank = validated_bank(raw)  # Full structure/tensors + original offline inference BEFORE activation.
        sha = hashlib.sha256(raw).hexdigest()
        version = f"mt-{commit}-{sha}"
        destination = self._version_dir(version)
        if not destination.exists():
            stage = Path(tempfile.mkdtemp(prefix=".staging-", dir=self.versions_dir))
            try:
                manifest = {"id": version, "commit": commit, "sha256": sha,
                            "created_at": datetime.now(timezone.utc).isoformat(),
                            "models": len(bank["models"]), "source": f"{SOURCE}@{commit}",
                            "origin": origin, "algorithm": ALGORITHM, "bank_schema": BANK_SCHEMA,
                            "code_commit": CODE_COMMIT}
                _write_fsynced(stage / FILE_NAME, raw)
                _write_fsynced(stage / "manifest.json", _json_bytes(manifest))
                _fsync_directory(stage)
                os.replace(stage, destination)
                _fsync_directory(self.versions_dir)
            finally:
                if stage.exists():
                    shutil.rmtree(stage)
        else:
            self._bank(self._manifest(version))
        if activate:
            self._activate(version)
        # No automatic GC. Only explicit deletion may remove an unused version;
        # never rewrite a version's bank, even during rollback.
        return version

    def _status(self, active_version: str | None = None) -> dict:
        active = self._active_manifest() if active_version is None else self._manifest(active_version)
        bank = self._bank(active)
        versions = []
        for entry in self.versions_dir.iterdir():
            if VERSION_RE.fullmatch(entry.name):
                manifest = self._manifest(entry.name)
                versions.append({**{key: manifest[key] for key in
                                    ("id", "created_at", "models", "source", "commit", "sha256", "origin")},
                                 "hash": manifest["sha256"]})
        versions.sort(key=lambda item: (item["created_at"], item["id"]), reverse=True)
        return {"active": active["id"], "versions": versions,
                "coverage": [model["display_name"] for model in bank["models"]], "source": active["source"],
                "note": SCORE_NOTE + " SHA256 仅用于校验/追溯，不是签名；离线包来源为导入者声明。"
                        "程序与数据独立锁版；不兼容 schema/算法需升级程序。"}

    def status(self) -> dict:
        with self._locked():
            return self._status()

    def snapshot(self) -> dict:
        with self._locked():
            active = self._active_manifest()
            self._bank(active)
            return {"id": active["id"], "version": active["id"],
                    "path": str(self._version_dir(active["id"]) / FILE_NAME),
                    "sha256": active["sha256"], "data_commit": active["commit"],
                    "code_commit": CODE_COMMIT, "algorithm": ALGORITHM,
                    "source": active["source"], "origin": active["origin"]}

    def bank_for_snapshot(self, snapshot: dict) -> dict:
        require(type(snapshot) is dict, "Invalid snapshot")
        with self._locked():
            manifest = self._manifest(snapshot.get("id"))
            expected_path = str(self._version_dir(manifest["id"]) / FILE_NAME)
            require(snapshot.get("version") == manifest["id"] and snapshot.get("path") == expected_path
                    and snapshot.get("sha256") == manifest["sha256"]
                    and snapshot.get("data_commit") == manifest["commit"]
                    and snapshot.get("code_commit") == CODE_COMMIT and snapshot.get("algorithm") == ALGORITHM,
                    "Snapshot mismatch; cannot substitute active version/path")
            return self._bank(manifest)

    def export_bundle(self, version: str | None = None) -> dict:
        # Read and validate the exact bytes under the deletion/activation lock;
        # do not return a path that another operation could delete before export.
        with self._locked():
            manifest = self._active_manifest() if version is None else self._manifest(version)
            raw, _ = self._validated_data(manifest)
            return make_bundle(raw, manifest["commit"])

    def _network(self) -> dict:
        try:
            return update_network_options(self._network_provider() if self._network_provider is not None else None)
        except Exception:
            # A settings provider may itself fail with a secret in its message.
            raise _error("network_config") from None

    async def check(self) -> dict:
        return await asyncio.to_thread(self._check)

    def _check(self) -> dict:
        current = ""
        try:
            with self._locked():
                current = self._active_manifest()["id"]
            network = self._network()
            result = _remote_json(_fetch(COMMITS_URL, MAX_COMMIT_BYTES, network=network), MAX_COMMIT_BYTES)
            if (type(result) is not list or len(result) != 1 or type(result[0]) is not dict
                    or type(result[0].get("sha")) is not str
                    or COMMIT_RE.fullmatch(result[0]["sha"]) is None):
                raise _error("response_format")
            commit = result[0]["sha"]
            metadata = _remote_json(_fetch(f"{CONTENTS_URL}?ref={commit}", MAX_METADATA_BYTES,
                                          network=network), MAX_METADATA_BYTES)
            if (type(metadata) is not dict or metadata.get("type") != "file"
                    or metadata.get("path") != DATA_PATH or metadata.get("encoding") not in ("base64", "none")
                    or type(metadata.get("sha")) is not str or COMMIT_RE.fullmatch(metadata["sha"]) is None
                    or type(metadata.get("size")) is not int or metadata["size"] < 0
                    or type(metadata.get("content")) is not str):
                raise _error("response_format")
            if metadata["size"] > MAX_BANK_BYTES:
                raise _error("response_size")
            with self._locked():
                active = self._active_manifest()
                current = active["id"]
                raw, _ = self._validated_data(active)
            available = metadata["sha"] != _git_blob_sha(raw)
            return {"status": "available" if available else "current", "commit": commit,
                    "available": available, "current": current,
                    "message": "发现新的指纹数据；只有通过 schema、张量校验及离线推理后才可激活。"
                    if available else "当前指纹数据与数据源最新版本一致。"}
        except (OSError, HTTPException, ValueError) as exc:
            error = (_error("storage_error") if isinstance(exc, BankValidationError)
                     else _transport_error(exc))
            return {"status": "error", "commit": None, "available": False, "current": current,
                    "message": "检查失败，未安装任何数据。" + str(error), "error_code": error.code}

    async def update(self, commit: str) -> dict:
        _commit(commit)
        return await asyncio.to_thread(self._update, commit)

    def _update(self, commit: str) -> dict:
        _commit(commit)
        try:
            raw = _fetch(f"{CONTENTS_URL}?ref={commit}", MAX_BANK_BYTES,
                         accept="application/vnd.github.raw+json", network=self._network())
        except (OSError, HTTPException, ValueError) as exc:
            raise _transport_error(exc) from None
        _remote_json(raw, MAX_BANK_BYTES)
        with self._locked():
            try:
                version = self._install(raw, commit, "github", activate=False)
                result = self._status(version)
                self._activate(version)  # No fallible status reads after activation.
                return result
            except BankValidationError:
                raise _error("schema_incompatible") from None
            except (OSError, ValueError):
                raise _error("storage_error") from None

    def rollback(self, version: str) -> dict:
        with self._locked():
            manifest = self._manifest(version)
            self._bank(manifest)  # Revalidate checksum/selftest (content-addressed cache allowed).
            result = self._status(version)
            self._activate(version)
            return result

    def delete(self, version: str, protected_versions=()) -> dict:
        with self._locked():
            directory = self._version_dir(version)
            pointer = self._active_pointer()
            if version == pointer["active"]:
                raise _error("active_version")
            if version in protected_versions:
                raise _error("protected_version")
            if not directory.is_dir():
                raise _error("version_not_found")
            # Refuse nested links/reparse points as well. Do not follow a link
            # inserted into a local version, or touch reports outside this tree.
            for parent, directories, files in os.walk(directory, followlinks=False):
                _not_link(Path(parent))
                for name in directories + files:
                    _not_link(Path(parent) / name)
            # Keep the quarantine path shorter than the version path on Windows.
            quarantine = self.versions_dir / f".deleting-{uuid.uuid4().hex}"
            previous_changed = pointer["previous"] == version
            try:
                if previous_changed:
                    self._write_pointer({"active": pointer["active"], "previous": None})
                # The destination is a fresh name on the same filesystem. After
                # this atomic rename, no valid version ID refers to partial data.
                os.rename(directory, quarantine)
            except OSError:
                # A failed rename leaves the original version intact. Restore
                # previous when possible; a cleared previous is also consistent.
                if previous_changed and directory.is_dir():
                    try:
                        self._write_pointer(pointer)
                    except OSError:
                        pass
                raise _error("delete_failed") from None
            try:
                _fsync_directory(self.versions_dir)
                shutil.rmtree(quarantine)
                _fsync_directory(self.versions_dir)
            except OSError:
                # Never restore a potentially partly removed directory as a
                # valid version. Leave only this quarantine for manual recovery.
                raise _error("delete_incomplete") from None
            return self._status()

    def import_bundle(self, payload: dict) -> dict:
        with self._locked():
            # Exact, bounded envelope: not a ZIP/tar and never accepts arbitrary paths.
            obj(payload, "schema repository commit algorithm files")
            require(payload["schema"] == BUNDLE_SCHEMA and payload["algorithm"] == ALGORITHM,
                    "未知离线包 schema/算法，请升级程序")
            require(payload["repository"] == REPOSITORY, "只接受受信任仓库的声明来源")
            commit = _commit(payload["commit"])
            files = obj(payload["files"], FILE_NAME)
            item = obj(files[FILE_NAME], "encoding sha256 content")
            require(item["encoding"] == "base64" and type(item["sha256"]) is str
                    and SHA_RE.fullmatch(item["sha256"]) is not None, "Invalid offline encoding/checksum")
            # Check lengths before serializing/decoding untrusted payloads.
            raw = decode_base64(item["content"], MAX_BANK_BYTES)
            require(len(_json_bytes(payload)) <= MAX_BUNDLE_BYTES, "Offline bundle size limit exceeded")
            require(hashlib.sha256(raw).hexdigest() == item["sha256"], "Offline SHA256 mismatch; not a signature")
            self._install(raw, commit, "offline-declared")
            return self._status()
