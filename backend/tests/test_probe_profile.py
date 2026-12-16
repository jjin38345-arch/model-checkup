"""Key liveness probe (测试连接). Mock gateway only."""
import asyncio

from fastapi.testclient import TestClient

from app.config import Settings
from app.gateway import GatewayError
from app.main import create_app, probe_with_disconnect


class Gateway:
    def __init__(self):
        self.calls = []

    async def models(self, key):
        return [{"id": "m"}]

    async def generate(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs["model"] == "bad":
            raise GatewayError("auth")
        return {"text": "Hi! What can I help you with?", "tool_calls": [], "finish_reason": "stop",
                "metrics": {"first_text_ms": 120, "total_ms": 300, "input_tokens": 8, "output_tokens": 9}}


def test_probe_records_last_result(tmp_path):
    gateway = Gateway()
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], allowed_origins=["http://testserver"], dist_dir=tmp_path / "dist")
    with TestClient(create_app(settings, gateway)) as client:
        headers = {"X-CSRF-Token": client.post("/api/vault/setup", json={"password": "local-test-password1"}).json()["csrf"]}
        profile = client.post("/api/profiles", headers=headers, json={"name": "k", "base_url": "https://api.example.com/v1", "key": "sk-not-real-key"}).json()
        assert client.get("/api/profiles").json()[0]["last_probe"] is None
        assert client.post(f"/api/profiles/{profile['id']}/probe", json={"model": "m"}).status_code == 403
        ok = client.post(f"/api/profiles/{profile['id']}/probe", headers=headers, json={"model": "m"}).json()
        assert ok["ok"] and ok["text"].startswith("Hi!") and ok["prompt"] == "hi"
        call = gateway.calls[-1]
        assert call["messages"] == [{"role": "user", "content": "hi"}] and call["max_tokens"] == 256 and call["timeout"] == 60
        last = client.get("/api/profiles").json()[0]["last_probe"]
        assert last["ok"] is True and last["model"] == "m" and last["total_ms"] == 300
        bad = client.post(f"/api/profiles/{profile['id']}/probe", headers=headers, json={"model": "bad", "prompt": "ping"}).json()
        assert bad["ok"] is False and bad["error_kind"] == "auth" and "sk-not-real-key" not in str(bad) and "detail" in bad
        assert client.get("/api/profiles").json()[0]["last_probe"]["ok"] is False
        assert client.post("/api/profiles/nope/probe", headers=headers, json={"model": "m"}).status_code == 404


def test_probe_cancels_upstream_when_client_disconnects():
    class Request:
        def __init__(self):
            self.checks = 0

        async def is_disconnected(self):
            self.checks += 1
            return self.checks >= 2

    state = {"cancelled": False, "finished": False}

    async def slow_call():
        try:
            await asyncio.sleep(30)
            state["finished"] = True
            return {"text": "late"}
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise

    async def scenario():
        return await probe_with_disconnect(Request(), slow_call)

    result = asyncio.run(asyncio.wait_for(scenario(), timeout=3))
    assert result is None
    assert state["cancelled"] is True and state["finished"] is False


def test_probe_returns_result_when_client_stays():
    class Request:
        async def is_disconnected(self):
            return False

    async def fast_call():
        return {"text": "ok"}

    result = asyncio.run(asyncio.wait_for(probe_with_disconnect(Request(), fast_call), timeout=3))
    assert result == {"text": "ok"}


def test_upstream_detail_hides_keys():
    from app.gateway import GatewayError, _remote_detail
    detail = _remote_detail(401, {"error": {"message": "Incorrect API key provided: sk-abcdefghijklmnop1234", "type": "invalid_request_error", "code": "invalid_api_key"}})
    error = GatewayError("auth", detail=detail)
    assert "sk-abcdefghijklmnop" not in error.detail and "[已隐藏密钥]" in error.detail
    assert error.detail.startswith("HTTP 401 · Incorrect API key") and "code=invalid_api_key" in error.detail
    assert "my-own-secret" not in GatewayError("upstream", detail="echo my-own-secret").hide("my-own-secret").detail
    assert "<html>" in GatewayError("upstream", detail=_remote_detail(502, None, b"<html>Bad Gateway</html>")).detail
    assert len(GatewayError("upstream", detail="x" * 5000).detail) < 1600
