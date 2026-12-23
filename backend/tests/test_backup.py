"""一致性备份、敏感边界和打开数据目录能力。"""
import io
import json
import sqlite3
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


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
