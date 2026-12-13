from fastapi.testclient import TestClient

from app.catalog import public_catalog
from app.config import Settings
from app.main import create_app
from app.question_packs import EXAMPLE
from mock_server import MockGateway


def test_every_module_judge_export_and_unsupported(tmp_path):
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], allowed_origins=["http://testserver"])
    with TestClient(create_app(settings, MockGateway())) as client:
        auth = client.post("/api/vault/setup", json={"password": "mock-local-password"}).json()
        headers = {"X-CSRF-Token": auth["csrf"]}
        profile = client.post("/api/profiles", headers=headers, json={"name": "SIMULATION", "base_url": "https://api.example.com/v1", "key": "sk-integration-not-real", "protocol": "chat"}).json()
        config = {"profile_id": profile["id"], "models": ["mock-precise"], "case_ids": [c["id"] for c in public_catalog()["cases"]], "judge": {"profile_id": profile["id"], "model": "mock-precise"}}
        rid = client.post("/api/runs", headers=headers, json=config).json()["id"]
        assert '"done"' in client.get(f"/api/runs/{rid}/events").text
        report = client.get(f"/api/runs/{rid}").json()
        assert report["status"] == "completed"
        assert report["completed"] == report["total"] == 28
        assert len({r["module"] for r in report["results"]}) == 8
        assert not any(r["status"] in {"error", "failed"} for r in report["results"])
        assert len([r for r in report["results"] if r.get("judge", {}).get("score") == 75]) == 3
        assert all(r["status"] == "observed" for r in report["results"] if r["module"] in {"speed", "fingerprint"})
        svg = next(r for r in report["results"] if r["module"] == "svg")
        artifact = client.get(svg["artifact_url"])
        assert artifact.status_code == 200
        assert "sandbox" in artifact.headers["Content-Security-Policy"]
        reviewed = client.post(f"/api/runs/{rid}/results/{svg['id']}/review", headers=headers, json={"score": 70, "note": "模拟评审"})
        assert reviewed.status_code == 200
        exported = client.get(f"/api/runs/{rid}/export/json")
        assert "sk-integration-not-real" not in exported.text
        assert client.get(f"/api/runs/{rid}/export/csv").status_code == 200
        second = client.post("/api/profiles", headers=headers, json={"name": "Messages fixture", "base_url": "https://messages.example.com", "key": "sk-integration-messages", "protocol": "messages"}).json()
        response = client.post("/api/runs", headers=headers, json={"profile_id": second["id"], "models": ["mock-precise"], "case_ids": ["compatibility.json"]})
        rid2 = response.json()["id"]
        client.get(f"/api/runs/{rid2}/events")
        unsupported = client.get(f"/api/runs/{rid2}").json()["results"][0]
        assert unsupported["status"] == "unsupported" and unsupported["score"] is None
        assert client.post("/api/packs/import", headers=headers, json=EXAMPLE).status_code == 200
        assert any(c["id"].startswith("custom.") for c in client.get("/api/catalog").json()["cases"])
        bundle = client.get("/api/fingerprints/export").json()
        assert bundle["schema"] == "modeltrace-data-bundle-v1"
        before = client.get("/api/fingerprints").json()["active"]
        assert client.post("/api/fingerprints/import", headers=headers, json=bundle).status_code == 200
        assert client.get("/api/fingerprints").json()["active"] == before
