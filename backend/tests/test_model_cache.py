"""Persistent per-profile model list cache. Mock gateway only."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.gateway import GatewayError
from app.main import create_app


class Gateway:
    def __init__(self):
        self.calls = 0
        self.model_ids = ["gpt-6.3-astra", "gpt-6.2-sol"]
        self.fail = False
        self.gate = None

    async def models(self, key):
        self.calls += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.fail:
            raise GatewayError("auth", detail="HTTP 401 · Incorrect API key provided: sk-abcdefghijklmnop1234")
        return [{"id": item} for item in self.model_ids]

    async def generate(self, **kwargs):
        return {"text": "ok", "tool_calls": [], "finish_reason": "stop", "metrics": {}}


@pytest.fixture
def client(tmp_path):
    gateway = Gateway()
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], allowed_origins=["http://testserver"], dist_dir=tmp_path / "dist")
    with TestClient(create_app(settings, gateway)) as client:
        yield client, gateway


def unlock(client):
    return {"X-CSRF-Token": client.post("/api/vault/setup", json={"password": "local-test-password"}).json()["csrf"]}


def add(client, headers, **extra):
    body = {"name": "key", "base_url": "https://api.example.com/v1", "key": "sk-not-real-key", "protocol": "chat", **extra}
    response = client.post("/api/profiles", headers=headers, json=body)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("action", ["probe", "models/refresh"])
def test_late_response_cannot_replace_rotated_connection(client, action):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    client, gateway = client
    headers = unlock(client)
    profile = add(client, headers)
    url = "/api/profiles/" + profile["id"]
    assert client.post(url + "/probe", headers=headers, json={"model": "m"}).status_code == 200
    started = threading.Event()
    release = asyncio.Event()

    async def delayed(*args, **kwargs):
        started.set()
        await asyncio.wait_for(release.wait(), 5)
        return [{"id": "stale"}] if args else {"text": "old", "metrics": {}}

    gateway.generate = gateway.models = delayed
    with ThreadPoolExecutor(max_workers=1) as pool:
        old = pool.submit(client.post, url + "/" + action, headers=headers, json={"model": "m"})
        try:
            assert started.wait(3)
            update = {"name":"changed", "protocol":"chat", "base_url":profile["base_url"], "key":"mock-new-real-key"}
            assert client.put(url, headers=headers, json=update).status_code == 200
            current = client.get("/api/profiles").json()[0]
            assert not current["last_probe"] and not current["model_cache"]
            stale = {**headers, "X-Connection-Version": profile["connection_version"]}
            assert client.post(url + "/probe", headers=stale, json={"model":"m"}).status_code == 409
            if action == "models/refresh":
                gateway.models = Gateway().models
                refresh = client.post(url + "/models/refresh", headers=headers)
                assert refresh.json()["models"][0]["id"] == "gpt-6.3-astra"
        finally:
            client.portal.call(release.set)
        assert old.result(timeout=5).status_code == 409
    current = client.get("/api/profiles").json()[0]
    assert not current["last_probe"]
    if action == "models/refresh":
        assert "stale" not in current["model_cache"]["models"]


def test_models_reads_cache_and_never_calls_upstream(client):
    client, gateway = client
    headers = unlock(client)
    profile = add(client, headers)
    first = client.get(f"/api/profiles/{profile['id']}/models").json()
    assert first == {"models": [], "fetched_at": None, "cached": False}
    assert gateway.calls == 0
    refreshed = client.post(f"/api/profiles/{profile['id']}/models/refresh", headers=headers).json()
    assert [m["id"] for m in refreshed["models"]] == ["gpt-6.3-astra", "gpt-6.2-sol"]
    assert refreshed["cached"] is True and refreshed["fetched_at"]
    assert gateway.calls == 1
    again = client.get(f"/api/profiles/{profile['id']}/models").json()
    assert [m["id"] for m in again["models"]] == ["gpt-6.3-astra", "gpt-6.2-sol"]
    assert again["fetched_at"] == refreshed["fetched_at"]
    assert gateway.calls == 1
    profiles = client.get("/api/profiles").json()
    assert profiles[0]["model_cache"]["models"] == ["gpt-6.3-astra", "gpt-6.2-sol"]
    assert "key" not in profiles[0]


def test_refresh_failure_keeps_old_cache_and_hides_key(client):
    client, gateway = client
    headers = unlock(client)
    profile = add(client, headers)
    client.post(f"/api/profiles/{profile['id']}/models/refresh", headers=headers)
    gateway.fail = True
    failed = client.post(f"/api/profiles/{profile['id']}/models/refresh", headers=headers)
    assert failed.status_code == 502
    assert "sk-abcdefghijklmnop1234" not in failed.text and "sk-not-real-key" not in failed.text
    cached = client.get(f"/api/profiles/{profile['id']}/models").json()
    assert [m["id"] for m in cached["models"]] == ["gpt-6.3-astra", "gpt-6.2-sol"]
    assert gateway.calls == 2


def test_edit_invalidation_rules(client):
    client, gateway = client
    headers = unlock(client)
    profile = add(client, headers)
    client.post(f"/api/profiles/{profile['id']}/models/refresh", headers=headers)
    base = {"name": "key", "base_url": "https://api.example.com", "protocol": "chat", "key": ""}
    renamed = client.put(f"/api/profiles/{profile['id']}", headers=headers, json={**base, "name": "renamed"})
    assert renamed.status_code == 200 and renamed.json()["model_cache"] is not None
    assert client.get(f"/api/profiles/{profile['id']}/models").json()["cached"] is True
    changed_url = client.put(f"/api/profiles/{profile['id']}", headers=headers, json={**base, "base_url": "https://other.example.com/v1"})
    assert changed_url.json()["model_cache"] is None
    assert client.get(f"/api/profiles/{profile['id']}/models").json() == {"models": [], "fetched_at": None, "cached": False}
    # 重新缓存后改协议也清空
    client.post(f"/api/profiles/{profile['id']}/models/refresh", headers=headers)
    changed_protocol = client.put(f"/api/profiles/{profile['id']}", headers=headers, json={**base, "base_url": "https://other.example.com", "protocol": "responses"})
    assert changed_protocol.json()["model_cache"] is None
    # 重新缓存后换密钥也清空
    client.post(f"/api/profiles/{profile['id']}/models/refresh", headers=headers)
    changed_key = client.put(f"/api/profiles/{profile['id']}", headers=headers, json={**base, "base_url": "https://other.example.com", "protocol": "responses", "key": "sk-replacement-not-real"})
    assert changed_key.json()["model_cache"] is None
    assert client.get(f"/api/profiles/{profile['id']}/models").json()["cached"] is False


def test_delete_profile_drops_cache(client):
    client, gateway = client
    headers = unlock(client)
    profile = add(client, headers)
    client.post(f"/api/profiles/{profile['id']}/models/refresh", headers=headers)
    assert client.delete(f"/api/profiles/{profile['id']}", headers=headers).status_code == 200
    storage = client.app.state.storage
    assert profile["id"] not in (storage.meta("profile_models") or {})
    assert client.get(f"/api/profiles/{profile['id']}/models").status_code == 404


def test_refresh_requires_session_and_csrf(client):
    client, gateway = client
    headers = unlock(client)
    profile = add(client, headers)
    assert client.post(f"/api/profiles/{profile['id']}/models/refresh").status_code == 403
    assert client.post("/api/profiles/nope/models/refresh", headers=headers).status_code == 404
    client.post("/api/vault/lock", headers=headers, json={})
    assert client.post(f"/api/profiles/{profile['id']}/models/refresh").status_code == 401
    assert gateway.calls == 0


def test_concurrent_refresh_shares_one_upstream_call(tmp_path):
    class SlowGateway(Gateway):
        async def models(self, key):
            self.calls += 1
            await asyncio.sleep(0.05)
            return [{"id": "m"}]

    gateway = SlowGateway()
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], allowed_origins=["http://testserver"], dist_dir=tmp_path / "dist")
    with TestClient(create_app(settings, gateway)) as client:
        headers = unlock(client)
        profile = add(client, headers)
        cache = client.app.state.model_cache
        key = "sk-not-real-key"

        async def run():
            first = asyncio.ensure_future(cache.fetch(profile["id"], lambda: gateway.models(key)))
            second = asyncio.ensure_future(cache.fetch(profile["id"], lambda: gateway.models(key)))
            return await asyncio.gather(first, second)

        results = client.portal.call(run)
        assert gateway.calls == 1
        assert results[0] == results[1] == [{"id": "m"}]
        assert cache.get(profile["id"]) is None  # fetch 本身不写缓存，由路由写


def test_empty_model_list_is_cached(client):
    client, gateway = client
    gateway.model_ids = []
    headers = unlock(client)
    profile = add(client, headers)
    response = client.post(f"/api/profiles/{profile['id']}/models/refresh", headers=headers).json()
    assert response["models"] == [] and response["fetched_at"] and response["cached"] is True
    assert client.get(f"/api/profiles/{profile['id']}/models").json()["cached"] is True
    assert gateway.calls == 1
