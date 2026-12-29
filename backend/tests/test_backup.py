"""一致性备份、敏感边界和打开数据目录能力。"""
import hashlib
import io
import json
import os
import sqlite3
import zipfile
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import backup
from app import dubias_store as dubias
from app import fingerprint_updates as modeltrace
from app.config import Settings
from app.main import create_app
from app.storage import Storage


@pytest.fixture
def backup_dir(request, tmp_path):
    # Windows 长路径会让指纹版本目录初始化失败；在隔离区内使用独立短路径。
    path = tmp_path.parent / ("app-zip" if "zip" in request.node.name else "app-open")
    path.mkdir()
    return path


def _settings(backup_dir, mode="docker"):
    return Settings(data_dir=backup_dir, allowed_hosts=["testserver"], allowed_origins=["http://testserver"], dist_dir=backup_dir / "dist", runtime_mode=mode)


def _run():
    return {"id": "backup-run", "status": "completed", "created_at": "2026-01-01T00:00:00Z", "models": ["mock"], "total": 1, "completed": 1, "config": {"profile_id": "p"}, "results": [], "profile_name": "合成密钥"}


def test_backup_zip_has_consistent_sqlite_and_excludes_wal_logs_locks(backup_dir):
    with TestClient(create_app(_settings(backup_dir))) as client:
        headers = {"X-CSRF-Token": client.post("/api/vault/setup", json={"password": "local-test-password"}).json()["csrf"]}
        profile_response = client.post("/api/profiles", headers=headers, json={"name": "合成密钥", "base_url": "https://api.example.com/v1", "key": "sk-backup-secret"})
        assert profile_response.status_code == 200
        storage = client.app.state.storage
        storage.save_run(_run())
        (backup_dir / "native.json").write_text('{"port":8789}\n', encoding="utf-8")
        (backup_dir / "native.lock").write_bytes(b"lock")
        (backup_dir / "logs").mkdir(exist_ok=True)
        (backup_dir / "logs" / "modelcheckup.log").write_text("sk-backup-secret", encoding="utf-8")
        version_dir = backup_dir / "fingerprints" / "versions" / "synthetic"
        version_dir.mkdir(parents=True, exist_ok=True)
        (version_dir / "manifest.json").write_text('{"synthetic":true}', encoding="utf-8")
        staging_dir = backup_dir / "fingerprints" / "versions" / ".staging-synthetic"
        staging_dir.mkdir()
        (staging_dir / "partial.json").write_text("sk-backup-secret", encoding="utf-8")
        (backup_dir / "fingerprints" / "fingerprint.lock").write_bytes(b"lock")
        dubias_dir = backup_dir / "dubias" / "versions" / "synthetic"
        dubias_dir.mkdir(parents=True, exist_ok=True)
        (dubias_dir / "data.json").write_text('{"synthetic":true}', encoding="utf-8")

        response = client.get("/api/backup")
        assert response.status_code == 200 and response.headers["content-type"].startswith("application/zip")
        assert "modelcheckup-backup-" in response.headers["content-disposition"]
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        names = set(archive.namelist())
        assert {"manifest.json", "bench.sqlite3", "native.json", "fingerprints/versions/synthetic/manifest.json", "dubias/versions/synthetic/data.json"} <= names
        assert not any("wal" in name or "shm" in name or "lock" in name or "logs/" in name or ".staging" in name or name.startswith(".backup-") for name in names)
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["schema"] == "model-checkup-backup-v1"
        assert manifest["contains_plaintext_runs"] is True and manifest["contains_encrypted_profiles"] is True
        assert manifest["contains_sessions_or_cookies"] is False and manifest["contains_logs_or_locks"] is False
        assert "明文测试报告" in manifest["warning"]

        snapshot = backup_dir / "restored.sqlite3"
        snapshot.write_bytes(archive.read("bench.sqlite3"))
        connection = sqlite3.connect(snapshot)
        try:
            assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            document = json.loads(connection.execute("SELECT document FROM runs WHERE id='backup-run'").fetchone()[0])
            assert document["profile_name"] == "合成密钥"
            profile = connection.execute("SELECT ciphertext FROM profiles WHERE id=?", (profile_response.json()["id"],)).fetchone()
            assert profile and profile[0] and "sk-backup-secret" not in profile[0]
        finally:
            connection.close()
        assert not list(backup_dir.glob(".backup-snapshot-*")) and not list(backup_dir.glob(".backup-export-*"))


@pytest.fixture
def snapshot_data(tmp_path_factory):
    # 版本号很长，尤其 Windows 上使用隔离区内的短目录。
    root = tmp_path_factory.mktemp("bk").resolve()
    with closing(Storage(root / "bench.sqlite3")) as storage:
        yield storage, root


def _mock_library(data, name, *, invalid_data=False):
    # 用程序自带的离线样本模拟已安装版本，不调用安装/更新接口；同 ID 也不能跳过 ZIP 内的副本。
    root = data / name
    created = "2026-01-01T00:00:00Z"
    if name == "fingerprints":
        raw = b"{}" if invalid_data else modeltrace.BUNDLED_BANK.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        commit = "a" * 40
        version = f"mt-{commit}-{sha}"
        manifest = {
            "id": version, "sha256": sha, "commit": commit, "created_at": created,
            "models": 2 if invalid_data else len(json.loads(raw)["models"]),
            "source": f"{modeltrace.SOURCE}@{commit}", "origin": "offline-declared",
            "algorithm": modeltrace.ALGORITHM, "bank_schema": modeltrace.BANK_SCHEMA,
            "code_commit": modeltrace.CODE_COMMIT,
        }
        pointer = {"active": version, "previous": None}
        files = {modeltrace.FILE_NAME: raw}
    else:
        raw = b"{}" if invalid_data else (dubias.BUNDLED_DIR / dubias.DETECTOR).read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        version = f"db-{sha}"
        bundle = json.loads((dubias.BUNDLED_DIR / dubias.BUNDLE).read_bytes())
        if invalid_data:
            bundle["files"][dubias.DETECTOR].update(sha256=sha, parts=[f"{dubias.DETECTOR}.{sha[:16]}.0.zst"])
        manifest = {
            "id": version, "sha256": sha, "built_at": bundle["built_at"], "created_at": created,
            "models": len(bundle["models"]), "origin": "online", "source": dubias.SOURCES[0] + dubias.BUNDLE,
            "data_schema": dubias.DATA_SCHEMA, "detector_schema": dubias.DETECTOR_SCHEMA,
        }
        pointer = {"active": version}
        files = {dubias.BUNDLE: json.dumps(bundle).encode(), dubias.DETECTOR: raw}
    directory = root / "versions" / version
    directory.mkdir(parents=True)
    (root / "active.json").write_text(json.dumps(pointer), encoding="utf-8")
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for filename, content in files.items():
        (directory / filename).write_bytes(content)
    return directory


def _assert_clean(data):
    assert not list(data.glob(".backup-*"))


@pytest.mark.parametrize("mode", ["missing", "empty", "bundled", "installed"])
def test_backup_allows_new_or_complete_fingerprint_libraries(snapshot_data, monkeypatch, mode):
    storage, data = snapshot_data
    if mode == "empty":
        for name in ("fingerprints", "dubias"):
            (data / name / "versions").mkdir(parents=True)
    elif mode == "bundled":
        bundled = "db-" + "d" * 64
        monkeypatch.setattr(backup, "_bundled_dubias_id", lambda: bundled)
        (data / "dubias").mkdir()
        (data / "dubias" / "active.json").write_text(json.dumps({"active": bundled}), encoding="utf-8")
    elif mode == "installed":
        mt = _mock_library(data, "fingerprints")
        db = _mock_library(data, "dubias")

        def no_init(*args, **kwargs):
            pytest.fail("备份校验不得初始化或迁移指纹库")

        monkeypatch.setattr(modeltrace.FingerprintStore, "__init__", no_init)
        monkeypatch.setattr(dubias.DubiasStore, "__init__", no_init)
    output, _ = backup.create_backup(storage, data, "mock")
    with zipfile.ZipFile(output) as archive:
        assert "bench.sqlite3" in archive.namelist()
        if mode == "installed":
            assert json.loads(archive.read("fingerprints/active.json"))["active"] == mt.name
            assert json.loads(archive.read("dubias/active.json"))["active"] == db.name
            mt_prefix = mt.relative_to(data).as_posix() + "/"
            db_prefix = db.relative_to(data).as_posix() + "/"
            mt_manifest = json.loads(archive.read(mt_prefix + "manifest.json"))
            bank = modeltrace.validated_bank(archive.read(mt_prefix + modeltrace.FILE_NAME), mt_manifest["sha256"])
            assert len(bank["models"]) == mt_manifest["models"]
            db_manifest = json.loads(archive.read(db_prefix + "manifest.json"))
            bundle = dubias.validate_bundle(archive.read(db_prefix + dubias.BUNDLE))
            detector = archive.read(db_prefix + dubias.DETECTOR)
            assert hashlib.sha256(detector).hexdigest() == db_manifest["sha256"] == bundle["files"][dubias.DETECTOR]["sha256"]
            assert dubias.build_scorer(bundle, detector) is not None
    output.unlink()
    _assert_clean(data)


@pytest.mark.parametrize("name", ["fingerprints", "dubias"])
def test_backup_rejects_invalid_nonempty_data_even_with_matching_digest(snapshot_data, name):
    storage, data = snapshot_data
    directory = _mock_library(data, name, invalid_data=True)
    digest = hashlib.sha256(b"{}").hexdigest()
    assert json.loads((directory / "manifest.json").read_bytes())["sha256"] == digest
    with pytest.raises(ValueError, match=f"{name} 当前启用的指纹版本缺少有效清单或数据，已停止备份"):
        backup.create_backup(storage, data, "mock")
    _assert_clean(data)


@pytest.mark.parametrize(("name", "member", "damage"), [
    ("fingerprints", "manifest.json", "id-only"), ("dubias", "manifest.json", "id-only"),
    ("fingerprints", "manifest.json", "models"), ("dubias", "manifest.json", "models"),
    ("fingerprints", "unified_bank.json", "digest"), ("dubias", "shared_detector.bin", "digest"),
    ("dubias", "bundle.json", "schema"), ("fingerprints", "active.json", "previous"),
    ("dubias", "bundle.json", "model-id"),
])
def test_backup_rejects_damaged_zip_bytes_with_intact_source(snapshot_data, monkeypatch, name, member, damage):
    storage, data = snapshot_data
    directory = _mock_library(data, name)
    target = (data / name if member == "active.json" else directory) / member
    original = target.read_bytes()
    if damage == "id-only":
        damaged = json.dumps({"id": directory.name}).encode()
    elif damage == "digest":
        damaged = original + b" "
    else:
        document = json.loads(original)
        if damage == "model-id":
            # 格式、摘要、数量全对，但这份 bundle 与检测器不匹配；不能复用已缓存的评分器。
            document["models"][0]["id"] = "mock-incompatible"
            monkeypatch.setattr(dubias, "_SCORERS", {directory.name.removeprefix("db-"): object()})
        elif damage == "models":
            document["models"] = 3 if document["models"] == 2 else 2
        else:
            document[damage] = "invalid"
        damaged = json.dumps(document).encode()
    write = zipfile.ZipFile.write

    def tamper(archive, filename, arcname, *args, **kwargs):
        if filename == target:
            return archive.writestr(arcname, damaged)
        return write(archive, filename, arcname, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "write", tamper)
    with pytest.raises(ValueError, match="已停止备份"):
        backup.create_backup(storage, data, "mock")
    assert target.read_bytes() == original
    _assert_clean(data)


@pytest.mark.parametrize("name", ["fingerprints", "dubias"])
@pytest.mark.parametrize("block_root", [True, False])
def test_backup_stops_on_unreadable_root_or_inactive_version(snapshot_data, monkeypatch, name, block_root):
    storage, data = snapshot_data
    older = _mock_library(data, name).parent / "older"
    older.mkdir()
    (older / "manifest.json").write_bytes(b"{}")
    blocked = data / name if block_root else older
    scandir = os.scandir

    def deny(target):
        if target in (blocked, str(blocked)):
            raise PermissionError("模拟指纹目录不可读")
        return scandir(target)

    with monkeypatch.context() as patch:
        patch.setattr(os, "scandir", deny)
        with pytest.raises(PermissionError, match="模拟指纹目录不可读"):
            backup.create_backup(storage, data, "mock")
    _assert_clean(data)


@pytest.mark.parametrize(("name", "missing"), [
    ("fingerprints", "active.json"), ("dubias", "active.json"),
    ("fingerprints", "manifest.json"), ("fingerprints", "unified_bank.json"),
    ("dubias", "manifest.json"), ("dubias", "bundle.json"), ("dubias", "shared_detector.bin"),
])
def test_backup_checks_actual_archive_not_only_source(snapshot_data, monkeypatch, name, missing):
    storage, data = snapshot_data
    directory = _mock_library(data, name)
    omit = (data / name if missing == "active.json" else directory) / missing
    walk = backup._allowed_files
    monkeypatch.setattr(backup, "_allowed_files", lambda root: (p for p in walk(root) if p != omit))
    with pytest.raises(ValueError, match="已停止备份"):
        backup.create_backup(storage, data, "mock")
    assert omit.is_file()
    _assert_clean(data)


@pytest.mark.parametrize("issue", ["missing-pointer", "invalid-pointer", "traversal", "wrong-id", "empty-bank"])
def test_backup_rejects_corrupt_active_modeltrace(snapshot_data, issue):
    storage, data = snapshot_data
    directory = _mock_library(data, "fingerprints")
    pointer = data / "fingerprints" / "active.json"
    if issue == "missing-pointer":
        pointer.unlink()
    elif issue == "invalid-pointer":
        pointer.write_bytes(b"{")
    elif issue == "traversal":
        pointer.write_bytes(b'{"active":"../elsewhere"}')
    elif issue == "wrong-id":
        (directory / "manifest.json").write_bytes(b'{"id":"another"}')
    else:
        (directory / "unified_bank.json").write_bytes(b"")
    with pytest.raises(ValueError, match="已停止备份"):
        backup.create_backup(storage, data, "mock")
    _assert_clean(data)


def test_backup_does_not_treat_missing_online_dubias_as_bundled(snapshot_data, monkeypatch):
    storage, data = snapshot_data
    (data / "dubias").mkdir()
    pointer = data / "dubias" / "active.json"
    pointer.write_text(json.dumps({"active": "db-" + "c" * 64}), encoding="utf-8")
    monkeypatch.setattr(backup, "_bundled_dubias_id", lambda: "db-" + "e" * 64)
    with pytest.raises(ValueError, match="已停止备份"):
        backup.create_backup(storage, data, "mock")
    _assert_clean(data)


def test_open_data_directory_is_native_only_and_uses_os_entry(monkeypatch, backup_dir):
    with TestClient(create_app(_settings(backup_dir, "docker"))) as client:
        headers = {"X-CSRF-Token": client.post("/api/vault/setup", json={"password": "local-test-password"}).json()["csrf"]}
        assert client.get("/api/settings/runtime").json()["can_open_data_dir"] is False
        response = client.post("/api/settings/open-data-dir", headers=headers)
        assert response.status_code == 400 and "Docker" in response.json()["detail"]

    native_dir = backup_dir / "native"
    with TestClient(create_app(_settings(native_dir, "native"))) as client:
        headers = {"X-CSRF-Token": client.post("/api/vault/setup", json={"password": "local-test-password"}).json()["csrf"]}
        opened = []
        monkeypatch.setattr("app.main.os.name", "nt")
        monkeypatch.setattr("app.main.os.startfile", lambda path: opened.append(path), raising=False)
        assert client.get("/api/settings/runtime").json()["can_open_data_dir"] is True
        response = client.post("/api/settings/open-data-dir", headers=headers)
        assert response.status_code == 204 and opened == [native_dir]
