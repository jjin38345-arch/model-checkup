"""Watermark (pelican verify code) and reasoning effort. Mock gateway only."""
import pytest
from fastapi.testclient import TestClient

from app import gateway as api
from app import scoring
from app.config import Settings
from app.main import create_app
from run_client import retry_run, start_run
from app.question_packs import EXAMPLE
from app.runner import RunConfig
from mock_server import MockGateway


def _client(tmp_path, gateway=None):
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], allowed_origins=["http://testserver"], dist_dir=tmp_path / "dist")
    return TestClient(create_app(settings, gateway or MockGateway()))


def _start(client):
    r = client.post("/api/vault/setup", json={"password": "local-test-password1"})
    csrf = r.json()["csrf"]
    p = client.post("/api/profiles", headers={"X-CSRF-Token": csrf}, json={"name": "k", "base_url": "https://api.example.com/v1", "key": "sk-not-real-key"}).json()
    return {"X-CSRF-Token": csrf}, p["id"]


def test_pelican_watermark_code_is_visible_in_prompt_and_result(tmp_path):
    with _client(tmp_path) as client:
        headers, pid = _start(client)
        body = {"profile_id": pid, "models": ["mock-precise"], "case_ids": ["svg.pelican"], "watermark": {"mode": "custom", "value": "TEST42"}}
        rid = start_run(client, headers, body).json()["id"]
        client.get(f"/api/runs/{rid}/events")
        run = client.get(f"/api/runs/{rid}").json()
        assert run["config"]["watermark_code"] == "TEST42"
        result = run["results"][0]
        assert result["watermark_code"] == "TEST42"
        assert "校验码 TEST42" in result["answer"]
        assert "校验码：TEST42" in result["case_snapshot"]["messages"][-1]["content"]
        assert result["watermark_text_found"] is True
        assert "静态文字中找到校验码 TEST42" in result["reason"]


def test_random_watermark_is_six_chars_and_differs(tmp_path):
    with _client(tmp_path) as client:
        headers, pid = _start(client)
        codes = []
        for _ in range(2):
            body = {"profile_id": pid, "models": ["mock-precise"], "case_ids": ["svg.pelican"]}
            rid = start_run(client, headers, body).json()["id"]
            client.get(f"/api/runs/{rid}/events")
            codes.append(client.get(f"/api/runs/{rid}").json()["config"]["watermark_code"])
        assert all(len(c) == 6 for c in codes) and codes[0] != codes[1]


def test_custom_watermark_validation(tmp_path):
    with _client(tmp_path) as client:
        headers, pid = _start(client)
        invalid = [{"mode": "custom", "value": v} for v in ("", "ab", "bad code!", "x" * 17)]
        for watermark in [{"mode": "custom"}, *invalid]:
            body = {"profile_id": pid, "models": ["mock-precise"], "case_ids": ["svg.pelican"], "watermark": watermark}
            for url in ("/api/runs/preview", "/api/runs"):
                assert client.post(url, headers=headers, json=body).status_code == 422
        assert client.get("/api/runs").json() == []


@pytest.mark.parametrize("fragment", [
    '<svg><text>ABC234</text></svg>',
    '<svg><text>ABC<tspan>234</tspan></text></svg>',
    '<svg></svg><p>校验码：ABC&#50;34</p>',
    '<svg><g hidden><text>ignore</text></g><text>ABC234</text></svg>',
    '<svg fill="none"><text fill="#fff">ABC234</text></svg>',
    '<svg><text fill="none" stroke="black">ABC234</text></svg>',
])
def test_watermark_detects_static_text_not_markup(fragment):
    result = scoring.score_html_anim(f"<html><body>{fragment}</body></html>", "ABC234")
    assert result["watermark_text_found"] is True
    assert "静态文字中找到校验码 ABC234" in result["reason"]
    assert result["status"] == "review" and result["score"] is None


@pytest.mark.parametrize("fragment", [
    '<!-- ABC234 -->', '<script>write("ABC234")</script>', '<style>/*ABC234*/</style>',
    '<p hidden>ABC234</p>', '<div style="display: none !important"><p>ABC234</p></div>',
    '<svg><defs><text>ABC234</text></defs><title>ABC234</title></svg>',
    '<svg><g visibility="hidden"><text>ABC234</text></g></svg>',
    '<svg><text opacity="0.0">ABC234</text><desc>ABC234</desc></svg>',
    '<svg><text fill="none">ABC234</text></svg>',
    '<svg><text fill-opacity="0">ABC234</text></svg>',
    '<p id="ABC234" title="ABC234">XABC2345</p>', '<p>abc234</p>',
])
def test_watermark_excludes_non_display_text(fragment):
    result = scoring.score_html_anim(f"<html><body><svg></svg>{fragment}</body></html>", "ABC234")
    assert result["watermark_text_found"] is False
    assert "静态文字中未找到校验码 ABC234" in result["reason"]
    assert "已出现在作品中" not in result["reason"]


def test_watermark_check_is_optional_and_never_uses_tag_name():
    assert scoring.score_html_anim("<svg></svg>", "svg")["watermark_text_found"] is False
    result = scoring.score_html_anim("<svg></svg>")
    assert "watermark_text_found" not in result and "校验码" not in result["reason"]


def test_watermark_inconclusive_keeps_artifact_for_manual_review():
    html = "<svg>" + "<g>" * 300 + "<text>ABC234</text>" + "</g>" * 300 + "</svg>"
    result = scoring.score_html_anim(html, "ABC234")
    assert result["watermark_text_found"] is None and result["status"] == "review"
    assert html in result["artifact_html"]


def test_effort_levels_endpoint(tmp_path):
    with _client(tmp_path) as client:
        client.post("/api/vault/setup", json={"password": "local-test-password1"})
        data = client.get("/api/effort-levels").json()
        assert "max" in data["levels"] and "none" in data["levels"]
        assert data["models"]["gpt-6.3-astra"] == ["max", "xhigh", "high", "medium", "low"]


def test_reasoning_effort_per_model_validation():
    cfg = RunConfig(profile_id="p", models=["a"], case_ids=["c"], reasoning_effort={"a": "high"})
    assert cfg.reasoning_effort == {"a": "high"}
    try:
        RunConfig(profile_id="p", models=["a"], case_ids=["c"], reasoning_effort={"b": "high"})
    except Exception:
        pass
    else:
        raise AssertionError("expected validation error")
    try:
        RunConfig(profile_id="p", models=["a"], case_ids=["c"], reasoning_effort={"a": "turbo"})
    except Exception:
        pass
    else:
        raise AssertionError("expected validation error")


def test_messages_effort_uses_output_config():
    msgs = [{"role": "user", "content": "hi"}]
    payload = api._build_payload("claude-x", "messages", msgs, 64, None, False, "high")
    assert payload["output_config"] == {"effort": "high"}
    assert "reasoning_effort" not in payload
    try:
        api._build_payload("claude-x", "messages", msgs, 64, None, False, "none")
    except api.GatewayError:
        pass
    else:
        raise AssertionError("messages none should be rejected")


class RetryGateway(MockGateway):
    def __init__(self):
        super().__init__()
        self.fail = set()
        self.calls = []

    async def generate(self, **kwargs):
        model = kwargs["model"]
        self.calls.append((model, kwargs.get("reasoning_effort")))
        if model in self.fail:
            raise api.GatewayError("network")
        return await super().generate(**kwargs)


def _finish(client, rid):
    client.get(f"/api/runs/{rid}/events")
    return client.get(f"/api/runs/{rid}").json()


def _run(client, headers, pid, case_ids, **options):
    body = {"profile_id": pid, "models": ["mock-precise"], "case_ids": case_ids, **options}
    resp = start_run(client, headers, body)
    assert resp.status_code == 200, resp.text
    return _finish(client, resp.json()["id"])


def _protocol(client, headers, pid, protocol):
    profile = {"name": "k", "base_url": "https://api.example.com/v1", "protocol": protocol}
    assert client.put(f"/api/profiles/{pid}", headers=headers, json=profile).status_code == 200


@pytest.mark.parametrize("level", ["none", "minimal"])
def test_protocol_conflict_never_consumes_retry(tmp_path, level):
    gateway = RetryGateway()
    with _client(tmp_path, gateway) as client:
        headers, pid = _start(client)
        gateway.fail.add("mock-precise")
        run = _run(client, headers, pid, ["ability.candy"], reasoning_effort={"mock-precise": level})
        rid = run["id"]
        original = client.app.state.storage.run(rid)
        assert run["results"][0]["status"] == "error"
        gateway.fail.clear()
        _protocol(client, headers, pid, "messages")
        for url in ("/api/runs/preview", f"/api/runs/{rid}/retry-preview"):
            resp = client.post(url, headers=headers, json=run["config"])
            assert resp.status_code == 400 and "Messages" in resp.json()["detail"]
            assert level in resp.json()["detail"]
        assert client.app.state.storage.run(rid) == original
        assert gateway.calls == [("mock-precise", level)]
        _protocol(client, headers, pid, "chat")
        assert retry_run(client, headers, rid).status_code == 202
        result = _finish(client, rid)["results"][0]
        assert result["status"] not in {"error", "unsupported"} and result["previous_errors"]
        assert gateway.calls == [("mock-precise", level)] * 2


def test_only_pending_model_effort_matters_and_watermark_is_reused(tmp_path):
    gateway = RetryGateway()
    with _client(tmp_path, gateway) as client:
        headers, pid = _start(client)
        gateway.fail.add("mock-precise")
        efforts = {"mock-precise": "high", "other": "minimal"}
        run = _run(client, headers, pid, ["svg.pelican"], repeats=2, models=list(efforts), reasoning_effort=efforts)
        code = run["config"]["watermark_code"]
        gateway.calls.clear()
        gateway.fail.clear()
        _protocol(client, headers, pid, "messages")
        rid = run["id"]
        before = client.app.state.storage.run(rid)
        blocked = retry_run(client, headers, rid)
        assert blocked.status_code == 400 and "原连接" in blocked.json()["detail"]
        assert not gateway.calls and client.app.state.storage.run(rid) == before
        _protocol(client, headers, pid, "chat")
        resp = retry_run(client, headers, rid)
        assert resp.status_code == 202 and resp.json()["retrying"] == 2
        updated = _finish(client, rid)
        assert gateway.calls == [("mock-precise", "high")] * 2
        assert updated["config"]["watermark_code"] == code
        assert len(updated["results"]) == 4
        for result in updated["results"]:
            assert result["watermark_code"] == code and result["watermark_text_found"] is True
            assert code in result["case_snapshot"]["messages"][-1]["content"]


def test_retry_ignores_removed_completed_pack_and_preserves_legacy_pelican(tmp_path, monkeypatch):
    gateway = RetryGateway()
    with _client(tmp_path, gateway) as client:
        headers, pid = _start(client)
        imported = client.post("/api/packs/import", headers=headers, json=EXAMPLE).json()
        custom = next(c["id"] for c in client.get("/api/catalog").json()["cases"] if c["id"].startswith("custom."))
        runner = client.app.state.runner
        current_case = runner.get_case

        def old_case(*args):
            case = current_case(*args)
            case.pop("watermark", None)
            return case

        with monkeypatch.context() as before_watermarks:
            before_watermarks.setattr(runner, "get_case", old_case)
            run = _run(client, headers, pid, [custom, "svg.pelican", "ability.candy"])
        rid = run["id"]
        storage = client.app.state.storage
        legacy = storage.run(rid)
        # 旧版：自定义题和鹈鹕已完成，糖果未返回，记录没有校验码配置。
        for key in ("watermark", "watermark_code", "reasoning_effort"):
            legacy["config"].pop(key, None)
        legacy["results"] = [item for item in legacy["results"] if item["case_id"] != "ability.candy"]
        legacy.update(status="interrupted", completed=2)
        pelican = next(item for item in legacy["results"] if item["case_id"] == "svg.pelican")
        assert "watermark_code" not in pelican and "校验码" not in pelican["answer"]
        storage.save_run(legacy)
        assert client.delete(f"/api/packs/{imported['hash']}", headers=headers).status_code == 204
        gateway.calls.clear()
        resp = retry_run(client, headers, rid)
        assert resp.status_code == 202 and resp.json()["retrying"] == 1
        updated = _finish(client, rid)
        assert gateway.calls == [("mock-precise", None)]
        assert updated["config"] == legacy["config"]
        assert storage.run(rid)["results"][:2] == legacy["results"]


def test_legacy_retry_generates_a_code_only_for_pending_watermarked_case(tmp_path):
    gateway = RetryGateway()
    with _client(tmp_path, gateway) as client:
        headers, pid = _start(client)
        run = _run(client, headers, pid, ["svg.pelican"], repeats=2)
        rid = run["id"]
        storage = client.app.state.storage
        old = storage.run(rid)
        old["config"].pop("watermark_code")
        old["config"].pop("watermark")
        old.update(results=[], status="interrupted", completed=0)
        storage.save_run(old)
        assert retry_run(client, headers, rid).status_code == 202
        updated = _finish(client, rid)
        code = updated["config"]["watermark_code"]
        assert len(code) == 6 and {r["watermark_code"] for r in updated["results"]} == {code}


def test_removed_pending_pack_stops_before_replacing_failures(tmp_path):
    gateway = RetryGateway()
    with _client(tmp_path, gateway) as client:
        headers, pid = _start(client)
        imported = client.post("/api/packs/import", headers=headers, json=EXAMPLE).json()
        custom = next(c["id"] for c in client.get("/api/catalog").json()["cases"] if c["id"].startswith("custom."))
        gateway.fail.add("mock-precise")
        run = _run(client, headers, pid, ["ability.candy", custom])
        assert client.delete(f"/api/packs/{imported['hash']}", headers=headers).status_code == 204
        gateway.calls.clear()
        reply = retry_run(client, headers, run['id'])
        assert reply.status_code == 400 and "题包" in reply.json()["detail"]
        assert not gateway.calls and _finish(client, run["id"]) == run


def test_probe_uses_dedicated_effort_even_with_model_override(tmp_path):
    gateway = RetryGateway()
    model = "gpt-6.3-astra"
    with _client(tmp_path, gateway) as client:
        headers, pid = _start(client)
        _run(client, headers, pid, ["ability.candy", "compatibility.degrade"], models=[model],
             reasoning_effort={model: "max"})
        assert gateway.calls == [(model, "max"), (model, "disabled")]
        _protocol(client, headers, pid, "messages")
        gateway.calls.clear()
        run = _run(client, headers, pid, ["compatibility.degrade"], models=[model], reasoning_effort={model: "none"})
        assert not gateway.calls and run["results"][0]["status"] == "unsupported"


def test_legacy_watermark_notice_is_only_for_display_and_export(tmp_path):
    with _client(tmp_path) as client:
        headers, pid = _start(client)
        run = _run(client, headers, pid, ["svg.pelican"], watermark={"mode": "custom", "value": "ABC234"})
        storage = client.app.state.storage
        stored = storage.run(run["id"])
        item = stored["results"][0]
        item.pop("watermark_text_found")
        item.update(score=85, score_source="human")
        for note in ("校验码 ABC234 已出现在作品中 ✓", "未找到校验码 ABC234 ✗"):
            item["reason"] = f"HTML 已保存；{note}；动画效果需人工评审"
            storage.save_run(stored)
            url = "/api/runs/" + run["id"]
            for suffix in ("", "/export/json", "/export/csv"):
                response = client.get(url + suffix)
                assert "旧版仅检查源码" in response.text and note not in response.text
                assert "动画效果需人工评审" in response.text
                if suffix != "/export/csv":
                    result = response.json()["results"][0]
                    assert result["score"] == 85 and "watermark_text_found" not in result
            assert storage.run(run["id"]) == stored


def test_request_estimate_without_profile_remains_available_but_start_requires_one(tmp_path):
    with _client(tmp_path) as client:
        headers, _ = _start(client)
        body = {"profile_id": "missing", "models": ["test"], "case_ids": ["ability.candy"]}
        assert client.post("/api/runs/preview", headers=headers, json=body).json()["requests"] == 1
        assert start_run(client, headers, body).status_code == 400
        assert client.get("/api/runs").json() == []


@pytest.mark.parametrize("legacy_watermark", [{"mode": "custom"}, {"mode": "custom", "value": ""}])
@pytest.mark.parametrize("pending, saved_code", [("ability.candy", ""), ("svg.pelican", "OLD456")])
def test_retry_uses_only_needed_legacy_watermark_settings(tmp_path, legacy_watermark, pending, saved_code):
    gateway = RetryGateway()
    with _client(tmp_path, gateway) as client:
        headers, pid = _start(client)
        run = _run(client, headers, pid, ["svg.pelican", "ability.candy"],
                   watermark={"mode": "custom", "value": "OLD456"})
        storage = client.app.state.storage
        old = storage.run(run["id"])
        old["config"].update(watermark=legacy_watermark, watermark_code=saved_code)
        old["results"] = [r for r in old["results"] if r["case_id"] != pending]
        old.update(status="interrupted", completed=len(old["results"]))
        storage.save_run(old)
        gateway.calls.clear()
        response = retry_run(client, headers, run["id"])
        assert response.status_code == 202 and response.json()["retrying"] == 1
        updated = _finish(client, run["id"])
        assert updated["config"] == old["config"]
        assert storage.run(run["id"])["results"][0] == old["results"][0]
        assert gateway.calls == [("mock-precise", None)]
        if saved_code:
            assert updated["results"][-1]["watermark_code"] == saved_code


def test_retry_missing_legacy_custom_code_keeps_original_and_explains_recovery(tmp_path):
    gateway = RetryGateway()
    with _client(tmp_path, gateway) as client:
        headers, pid = _start(client)
        run = _run(client, headers, pid, ["svg.pelican"])
        storage = client.app.state.storage
        old = storage.run(run["id"])
        old["config"].update(watermark={"mode": "custom", "value": ""}, watermark_code="")
        old.update(status="interrupted", results=[], completed=0)
        storage.save_run(old)
        gateway.calls.clear()
        response = retry_run(client, headers, run["id"])
        assert response.status_code == 400
        assert "旧记录" in response.json()["detail"] and "新建测试" in response.json()["detail"]
        assert not gateway.calls and storage.run(run["id"]) == old
