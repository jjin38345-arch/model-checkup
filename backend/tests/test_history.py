"""History list shows key names; batch delete skips live runs."""
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_list_has_key_name_and_batch_delete(tmp_path):
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], allowed_origins=["http://testserver"], dist_dir=tmp_path / "dist")
    with TestClient(create_app(settings)) as client:
        headers = {"X-CSRF-Token": client.post("/api/vault/setup", json={"password": "local-test-password"}).json()["csrf"]}
        profile = client.post("/api/profiles", headers=headers, json={"name": "中转A", "base_url": "https://api.example.com/v1", "key": "sk-not-real"}).json()
        storage = client.app.state.storage
        ids = [f"{n:024x}" for n in range(1, 5)]
        storage.save_run({"id": ids[0], "status": "completed", "created_at": "2026-12-14T00:00:00Z", "models": ["m"], "total": 1, "completed": 1, "results": [], "profile_name": "当时的名字", "config": {"profile_id": profile["id"]}})
        storage.save_run({"id": ids[1], "status": "completed", "created_at": "2026-12-14T00:00:01Z", "models": ["m"], "total": 1, "completed": 1, "results": [], "config": {"profile_id": profile["id"]}})
        storage.save_run({"id": ids[2], "status": "running", "created_at": "2026-12-14T00:00:02Z", "models": ["m"], "total": 1, "completed": 0, "results": [], "config": {"profile_id": "gone"}})
        storage.save_run({"id": ids[3], "status": "failed", "created_at": "2026-12-14T00:00:03Z", "models": ["m"], "total": 1, "completed": 0, "results": [], "config": {"profile_id": "gone"}})
        rows = {r["id"]: r for r in client.get("/api/runs").json()}
        assert rows[ids[0]]["profile_name"] == "当时的名字" and rows[ids[1]]["profile_name"] == "中转A"
        assert rows[ids[3]]["profile_name"] is None and rows[ids[3]]["profile_exists"] is False
        assert client.post("/api/runs/delete", json={"ids": ids}).status_code == 403  # CSRF
        assert client.post("/api/runs/delete", headers=headers, json={"ids": ["../x"]}).status_code == 422
        result = client.post("/api/runs/delete", headers=headers, json={"ids": ids + ["f" * 24]}).json()
        assert sorted(result["deleted"]) == sorted([ids[0], ids[1], ids[3]]) and result["skipped"] == [ids[2]]
        assert [r["id"] for r in client.get("/api/runs").json()] == [ids[2]]
