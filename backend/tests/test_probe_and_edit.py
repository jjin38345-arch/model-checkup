"""GPT degradation probe and local question edits. Mock transport only."""
import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from app import gateway as api
from app.config import Settings
from app.main import create_app
from run_client import start_run

REJECT = {"error": {"message": "Unsupported value: 'disabled' is not supported with the 'gpt-6.3-astra' model. "
                               "Supported values are: 'none', 'low', 'medium', 'high', 'xhigh', and 'max'.",
                    "type": "invalid_request_error", "param": "reasoning.effort", "code": "unsupported_value"}}


def test_diagnose_keeps_only_tokens():
    facts = api._diagnose(400, REJECT)
    assert facts == {"http_status": 400, "param": "reasoning.effort", "rejected_value": "disabled",
                     "supported_values": ["none", "low", "medium", "high", "xhigh", "max"]}
    assert api._diagnose(400, {"error": {"message": "model not found"}}) is None
    assert api._diagnose(500, "plain text") is None


def test_payload_carries_reasoning_effort():
    msgs = [{"role": "user", "content": "Reply with OK."}]
    assert api._build_payload("m", "responses", msgs, 64, None, False, "disabled")["reasoning"] == {"effort": "disabled"}
    assert api._build_payload("m", "chat", msgs, 64, None, False, "disabled")["reasoning_effort"] == "disabled"
    assert "reasoning" not in api._build_payload("m", "responses", msgs, 64, None, False)
    for protocol, effort in (("messages", "disabled"), ("chat", "Disabled!"), ("chat", "x" * 40)):
        with pytest.raises(api.GatewayError):
            api._build_payload("m", protocol, msgs, 64, None, False, effort)


def test_gateway_rejection_has_diagnostic():
    def handler(request):
        return httpx.Response(400, json=REJECT)
    gateway = api.Gateway("http://127.0.0.1:8080")
    gateway._client = lambda read=api.READ_TIMEOUT: httpx.AsyncClient(base_url=gateway.base_url, transport=httpx.MockTransport(handler), trust_env=False)
    with pytest.raises(api.GatewayError) as error:
        asyncio.run(gateway.generate("sk-test-not-real", "gpt-6.3-astra", "responses", [{"role": "user", "content": "hi"}], max_tokens=64, reasoning_effort="disabled"))
    assert error.value.diagnostic["rejected_value"] == "disabled"
    assert "gpt-6.3-astra" in error.value.detail and "上游返回" in str(error.value)  # 保留上游原文便于排查


class ProbeGateway:
    def __init__(self, reject):
        self.reject, self.calls = reject, []

    async def models(self, key):
        return [{"id": "gpt-6.3-astra"}]

    async def generate(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs.get("reasoning_effort") == "disabled" and self.reject:
            raise api.GatewayError("upstream", diagnostic=api._diagnose(400, REJECT))
        return {"text": "OK", "tool_calls": [], "finish_reason": "stop", "metrics": {"total_ms": 5, "input_tokens": 9, "output_tokens": 1}}


def start(tmp_path, gateway, model, protocol="responses"):
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], allowed_origins=["http://testserver"], dist_dir=tmp_path / "dist")
    client = TestClient(create_app(settings, gateway))
    client.__enter__()
    headers = {"X-CSRF-Token": client.post("/api/vault/setup", json={"password": "local-test-password"}).json()["csrf"]}
    profile = client.post("/api/profiles", headers=headers, json={"name": "x", "base_url": "https://api.example.com/v1", "key": "sk-not-real", "protocol": protocol}).json()
    return client, headers, profile


def run_probe(client, headers, profile, model):
    rid = start_run(client, headers, {"profile_id": profile["id"], "models": [model], "case_ids": ["compatibility.degrade"]}).json()["id"]
    client.get(f"/api/runs/{rid}/events")
    return client.get(f"/api/runs/{rid}").json()["results"][0]


@pytest.mark.parametrize("reject, status", [(True, "failed"), (False, "passed")])
def test_degrade_probe_verdicts(tmp_path, reject, status):
    gateway = ProbeGateway(reject)
    client, headers, profile = start(tmp_path, gateway, "gpt-6.3-astra")
    try:
        result = run_probe(client, headers, profile, "gpt-6.3-astra")
        assert result["status"] == status and len(gateway.calls) == 1
        assert gateway.calls[0]["reasoning_effort"] == "disabled"
        if reject:
            assert "疑似降智" in result["reason"] and result["probe"]["supported_values"][-1] == "max"
        # other models: no request, N/A
        other = run_probe(client, headers, profile, "gpt-5.5")
        assert other["status"] == "unsupported" and len(gateway.calls) == 1
    finally:
        client.__exit__(None, None, None)


def test_degrade_probe_skips_messages_protocol(tmp_path):
    gateway = ProbeGateway(True)
    client, headers, profile = start(tmp_path, gateway, "gpt-6.3-astra", protocol="messages")
    try:
        assert run_probe(client, headers, profile, "gpt-6.3-astra")["status"] == "unsupported" and not gateway.calls
    finally:
        client.__exit__(None, None, None)


def test_edit_objective_question_and_reset(tmp_path):
    gateway = ProbeGateway(False)
    client, headers, profile = start(tmp_path, gateway, "m")
    try:
        packs = client.app.state.runner.get_case.__self__
        info = client.get("/api/cases/ability.candy/edit").json()
        assert info["expected"] == 21 and info["edited"] is False and "黑色的袋子" in info["prompt"]
        assert client.put("/api/cases/ability.candy/edit", json={"prompt": "x", "expected": 3}).status_code == 403  # CSRF
        assert client.put("/api/cases/ability.candy/edit", headers=headers, json={"prompt": "新题面", "expected": "21"}).status_code == 400
        saved = client.put("/api/cases/ability.candy/edit", headers=headers, json={"prompt": "新题面：答案是 22", "expected": 22}).json()
        assert saved["edited"] is True and saved["original_expected"] == 21
        case = packs.case("ability.candy")
        assert case["expected"] == 22 and case["messages"][-1]["content"] == "新题面：答案是 22" and "+edit-" in case["pack_version"]
        listed = next(c for c in client.get("/api/catalog").json()["cases"] if c["id"] == "ability.candy")
        assert listed["edited"] is True and listed["editable"] is True and "expected" not in listed
        assert "+edit-" in client.get("/api/catalog").json()["version"]
        for cid in ("svg.pelican", "fingerprint.modeltrace", "compatibility.tools", "context.front"):
            assert client.get(f"/api/cases/{cid}/edit").status_code == 400
        assert client.put("/api/cases/ability.sets/edit", headers=headers, json={"prompt": "p", "expected": {"a": 1}}).status_code == 400
        titled = client.put("/api/cases/ability.candy/edit", headers=headers, json={"title": "我的糖果题", "prompt": "新题面：答案是 22", "expected": 22}).json()
        assert titled["title"] == "我的糖果题" and titled["original_title"] == "经典糖果题"
        listed = next(c for c in client.get("/api/catalog").json()["cases"] if c["id"] == "ability.candy")
        assert listed["title"] == "我的糖果题" and listed["title_edited"] is True
        reset = client.delete("/api/cases/ability.candy/edit", headers=headers).json()
        assert reset["title"] == "经典糖果题"
        assert reset["edited"] is False and packs.case("ability.candy")["expected"] == 21
        # saving the original text back also clears the edit
        client.put("/api/cases/ability.candy/edit", headers=headers, json={"prompt": info["prompt"], "expected": 21})
        assert client.get("/api/cases/ability.candy/edit").json()["edited"] is False
    finally:
        client.__exit__(None, None, None)


def test_edit_astra_probe_target_and_effort(tmp_path):
    gateway = ProbeGateway(True)
    client, headers, profile = start(tmp_path, gateway, "m")
    try:
        info = client.get("/api/cases/compatibility.degrade/edit").json()
        assert info["scorer"] == "effort_probe" and info["expected"]["label"] == "gpt-6.3-astra"
        for bad in ({"label": "gpt.*", "effort": "disabled"}, {"label": "gpt-7", "effort": "Disabled!"}, "x"):
            assert client.put("/api/cases/compatibility.degrade/edit", headers=headers, json={"prompt": "Reply with OK.", "expected": bad}).status_code == 400
        saved = client.put("/api/cases/compatibility.degrade/edit", headers=headers,
                           json={"title": "gpt-7-astra专用检测", "prompt": "Reply with OK.", "expected": {"label": "gpt-7-astra", "effort": "disabled", "models": ".*"}}).json()
        assert saved["edited"] and saved["expected"]["models"] != ".*"  # 匹配规则由型号名生成
        assert run_probe(client, headers, profile, "gpt-6.3-astra")["status"] == "unsupported"
        result = run_probe(client, headers, profile, "openai/gpt-7-astra")
        assert result["status"] == "failed" and result["title"] == "gpt-7-astra专用检测"
        assert run_probe(client, headers, profile, "gpt-7-astra-mini")["status"] == "unsupported"
        # 改回原型号、原值、原标题即恢复原题
        client.put("/api/cases/compatibility.degrade/edit", headers=headers, json={"prompt": "Reply with OK.", "expected": {"label": "gpt-6.3-astra", "effort": "disabled"}})
        assert client.get("/api/cases/compatibility.degrade/edit").json()["edited"] is False
    finally:
        client.__exit__(None, None, None)


def test_custom_wait_time(tmp_path):
    gateway = ProbeGateway(False)
    client, headers, profile = start(tmp_path, gateway, "m")
    try:
        packs = client.app.state.runner.get_case.__self__
        assert client.put("/api/cases/svg.qinshihuang/timeout", json={"minutes": 90}).status_code == 403
        for bad in (0, 121):
            assert client.put("/api/cases/svg.qinshihuang/timeout", headers=headers, json={"minutes": bad}).status_code == 422
        assert client.put("/api/cases/ability.sets/timeout", headers=headers, json={"minutes": 5}).status_code == 400
        saved = client.put("/api/cases/svg.qinshihuang/timeout", headers=headers, json={"minutes": 90}).json()
        assert saved == {"id": "svg.qinshihuang", "timeout_seconds": 5400, "default_seconds": 3600, "timeout_edited": True}
        assert packs.case("svg.qinshihuang")["timeout_seconds"] == 5400
        listed = next(c for c in client.get("/api/catalog").json()["cases"] if c["id"] == "svg.qinshihuang")
        assert listed["timeout_seconds"] == 5400 and listed["timeout_edited"] and listed["default_timeout_seconds"] == 3600
        # 糖果题同时有改题和自定义等待时间，两者互不影响
        client.put("/api/cases/ability.candy/timeout", headers=headers, json={"minutes": 5})
        client.put("/api/cases/ability.candy/edit", headers=headers, json={"prompt": "新题面", "expected": 3})
        candy = packs.case("ability.candy")
        assert candy["timeout_seconds"] == 300 and candy["expected"] == 3
        assert client.put("/api/cases/svg.qinshihuang/timeout", headers=headers, json={"minutes": None}).json()["timeout_seconds"] == 3600
        assert client.put("/api/cases/ability.candy/timeout", headers=headers, json={"minutes": 15}).json()["timeout_edited"] is False
    finally:
        client.__exit__(None, None, None)
