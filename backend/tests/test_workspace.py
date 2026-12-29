"""0.8 控制面回归：仅模拟网关，付费操作必须与用户看到的计划一致。"""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from mock_server import MockGateway
from run_client import approved


class RecordingGateway(MockGateway):
    def __init__(self):
        super().__init__()
        self.calls = []

    async def generate(self, **kwargs):
        self.calls.append(kwargs["max_tokens"])
        output = await super().generate(**kwargs)
        if kwargs["model"] == "limit" and kwargs["max_tokens"] == 8192:
            output.update(finish_reason="length", text="<html><svg>partial")
            output["metrics"].update(output_tokens=8192, reasoning_tokens=7600)
        return output


@pytest.fixture
def workspace(tmp_path):
    gateway = RecordingGateway()
    app = create_app(Settings(data_dir=tmp_path, allowed_hosts=["testserver"]), gateway)
    with TestClient(app) as client:
        session = client.post("/api/vault/setup", json={"password": "mock-integration-only"}).json()
        headers = {"X-CSRF-Token": session["csrf"]}
        profile = client.post("/api/profiles", headers=headers, json={
            "name": "测试连接", "key": "sk-private-fixture-only", "base_url": "https://example.com/v1",
            "protocol": "responses",
        }).json()
        config = {"profile_id": profile["id"], "case_ids": ["svg.pelican"], "models": ["limit"]}
        yield client, headers, config, gateway


def test_preview_exposes_only_current_public_connections_and_rejects_rotated_key(workspace):
    client, headers, config, gateway = workspace
    profile = client.get("/api/profiles").json()[0]
    judge = client.post("/api/profiles", headers=headers, json={
        "name": "独立裁判", "key": "fake-judge-key", "base_url": "https://judge.example.com", "protocol": "chat"
    }).json()
    config = dict(config, case_ids=["svg.dashboard"], judge={"profile_id": judge["id"], "model": "judge"})
    original = client.post("/api/runs/preview", headers=headers, json=config).json()
    assert original["profile"]["connection_version"] == profile["connection_version"]
    assert original["judge_profile"] == judge
    assert not ({"nonce", "key", "ciphertext"} & original["profile"].keys())
    assert "fake-judge-key" not in str(original)
    updated = {k: judge[k] for k in ("name", "base_url", "protocol")}
    changed = client.put("/api/profiles/" + judge["id"], headers=headers, json=dict(updated, key="different-judge-key")).json()
    assert changed["masked"] == judge["masked"]
    assert changed["connection_version"] != judge["connection_version"]
    fresh = client.post("/api/runs/preview", headers=headers, json=config).json()
    assert fresh["judge_profile"]["connection_version"] == changed["connection_version"]
    assert client.post("/api/runs", headers=approved(headers, original), json=config).status_code == 409
    assert not gateway.calls


def test_confirmed_start_and_duplicate_submission(workspace):
    client, headers, config, gateway = workspace
    url = "/api/runs"
    assert client.post(url, json=config, headers=headers).status_code == 409
    snapshot = client.post(url + "/preview", json=config, headers=headers).json()
    assert snapshot["case_limits"]["svg.pelican"] == 8192
    request = approved(headers, snapshot)
    changed = dict(config, case_output_limits={"svg.pelican": 32768})
    assert client.post(url, json=changed, headers=request).status_code == 409
    assert not gateway.calls
    first = client.post(url, json=config, headers=request)
    assert first.status_code == 200, first.text
    assert client.post(url, json=config, headers=request).json() == first.json()
    assert client.post(url, json=changed, headers=request).status_code == 409
    run = url + "/" + first.json()["id"]
    assert "done" in client.get(run + "/events").text
    assert gateway.calls == [8192]
    full = client.get(run).json()
    result = full["results"][0]
    assert result["status"] == result["display_status"] == "truncated"
    assert result["score"] is None and not result.get("artifact_url")
    assert result["output_limit"] == 8192 and result["metrics"]["reasoning_tokens"] == 7600
    assert client.get(run + "/rescore-preview").json()["eligible"] == 0
    assert client.post(run + "/retry-preview", headers=headers).status_code == 400
    summary = client.get(run + "?view=summary").json()
    light = summary["results"][0]
    assert not light["detail_loaded"] and "partial" not in str(light)
    assert not light.get("answer") and not light.get("case_snapshot") and not light.get("attempts")
    assert client.get(run + "/results/" + light["id"]).json() == result
    assert client.get(run + "?view=summary&since=" + str(summary["revision"])).json()["results"] == []
    criteria = "?case_id=svg.pelican&outcome=truncated"
    assert client.get(url + criteria).json()["total"] == 1
    assert client.get(url + "/ids" + criteria).json()["ids"] == [full["id"]]
    assert client.get(url + "/ids?outcome=failed").json()["ids"] == []
    changed.update(source_run_id=full["id"], source_result_id=result["id"])
    snapshot = client.post(url + "/preview", headers=headers, json=changed).json()
    assert snapshot["case_limits"]["svg.pelican"] == 32768
    second = client.post(url, headers=approved(headers, snapshot), json=changed).json()
    new_run = url + "/" + second["id"]
    client.get(new_run + "/events")
    new = client.get(new_run + "?view=summary").json()
    assert new["rerun_of"] == full["id"] and new["source_result_id"] == result["id"]
    assert new["results"][0]["status"] == "review"
    artifact = client.get(new["results"][0]["artifact_url"])
    assert artifact.status_code == 200 and "allow-same-origin" not in artifact.headers["content-security-policy"]
    assert gateway.calls == [8192, 32768]
    path = new_run + "/results/" + new["results"][0]["id"] + "/review"
    receipt = client.post(path + "?view=receipt", headers=headers, json={"score": 0})
    assert receipt.status_code == 204 and not receipt.content
    cancelled = client.post(new_run + "/cancel?view=receipt", headers=headers)
    assert cancelled.status_code == 204 and not cancelled.content
    reviewed = client.get(url + "?outcome=reviewed").json()
    assert reviewed["total"] == 1 and reviewed["items"][0]["result_counts"] == {"reviewed": 1}
    assert client.get(url + "/ids?outcome=review").json()["ids"] == []
    assert client.get(run).json() == full


def test_stale_confirmation_after_config_edit(workspace):
    client, headers, config, gateway = workspace
    snapshot = client.post("/api/runs/preview", json=config, headers=headers).json()
    changed = client.put("/api/cases/svg.pelican/timeout", json={"minutes": 50}, headers=headers)
    assert changed.status_code == 200
    assert client.post("/api/runs", json=config, headers=approved(headers, snapshot)).status_code == 409
    assert gateway.calls == []


def test_rerun_is_also_idempotent(workspace):
    client, headers, config, gateway = workspace
    snapshot = client.post("/api/runs/preview", json=config, headers=headers).json()
    run = client.post("/api/runs", json=config, headers=approved(headers, snapshot)).json()["id"]
    path = "/api/runs/" + run
    client.get(path + "/events")
    revision = client.get(path + "/rerun-preview").json()["revision"]
    repeat = {**headers, "X-Request-Id": uuid4().hex}
    targets = [client.post(path + "/rerun", json={"revision": revision}, headers=repeat).json()["id"] for _ in range(2)]
    assert targets[0] == targets[1] != run
    client.get("/api/runs/" + targets[0] + "/events")
    assert gateway.calls == [8192, 8192]


def test_presets_only_retain_reusable_input(workspace):
    client, headers, config, gateway = workspace
    url = "/api/presets"
    config.update(watermark={"mode": "custom", "value": "CANARY"}, watermark_code="CANARY",
                  case_output_limits={"svg.pelican": 32768})
    payload = {"name": "  作品对照  ", "config": config}
    assert client.post(url, json=payload).status_code == 403
    saved = client.post(url, json=payload, headers=headers)
    assert saved.status_code == 201, saved.text
    assert "CANARY" not in saved.text and "sk-private" not in saved.text
    assert saved.json()["name"] == "作品对照" and saved.json()["config"]["case_output_limits"] == config["case_output_limits"]
    assert client.post(url, json=payload, headers=headers).status_code == 409
    target = url + "/" + saved.json()["id"]
    assert client.patch(target, headers=headers, json={"name": "A"}).json()["name"] == "A"
    assert client.get(url).json()[0]["name"] == "A"
    assert client.delete(target, headers=headers).status_code == 204
    assert client.get(url).json() == [] and not gateway.calls
    client.post("/api/vault/lock", headers=headers)
    assert client.get(url).status_code == 401


def test_changed_credentials_block_in_place_retry(workspace):
    client, headers, config, gateway = workspace
    preview = client.post("/api/runs/preview", headers=headers, json=config).json()
    rid = client.post("/api/runs", headers=approved(headers, preview), json=config).json()["id"]
    url = "/api/runs/" + rid
    client.get(url + "/events")
    store = client.app.state.storage
    before = store.run(rid)
    before.update(status="interrupted", completed=0, results=[])
    store.save_run(before)
    changed = client.put("/api/profiles/" + config["profile_id"], headers=headers, json={
        "name":"测试连接", "protocol":"responses", "base_url":"https://example.com/v1", "key":"sk-replacement-fixture-only",
    })
    assert changed.status_code == 200
    denied = client.post(url + "/retry-preview", headers=headers)
    assert denied.status_code == 400 and "原连接" in denied.text
    assert store.run(rid) == before and gateway.calls == [8192]


def test_retest_source_requires_original_connection_and_warns_on_legacy(workspace):
    client, headers, config, gateway = workspace
    url = "/api/runs/preview"
    store = client.app.state.storage
    plan = client.post(url, headers=headers, json=config).json()
    rid = client.post("/api/runs", headers=approved(headers, plan), json=config).json()["id"]
    client.get(f"/api/runs/{rid}/events")
    run = store.run(rid)
    single = dict(config, source_run_id=rid, source_result_id=run["results"][0]["id"])
    assert client.post(url, headers=headers, json=single).status_code == 200
    changed = client.put("/api/profiles/" + config["profile_id"], headers=headers, json={
        "name":"同名新连接", "protocol":"responses", "base_url":"https://example.com", "key":"mock-other-only",
    })
    assert changed.status_code == 200
    denied = client.post(url, headers=headers, json=single)
    assert denied.status_code == 400 and "普通测试" in denied.text
    del run["connection_versions"]
    store.save_run(run)
    historical = client.post(url, headers=headers, json=single)
    assert historical.status_code == 200 and "无法核实" in historical.text
    run["protocol"] = "chat"
    store.save_run(run)
    assert client.post(url, headers=headers, json=single).status_code == 400
    assert gateway.calls == [8192]


def test_one_frozen_fingerprint_snapshot_for_confirm_and_start(workspace, monkeypatch):
    client, headers, config, gateway = workspace
    runner = client.app.state.runner
    config.update(case_ids=["fingerprint.modeltrace"])
    real = runner.engine.snapshot
    snapshots = []
    def changing():
        value = real()
        if len(snapshots) >= 2:
            value["id"] = "version-not-confirmed"
        snapshots.append(value["id"])  # 每次获取模拟不同版本
        return value
    monkeypatch.setattr(runner.engine, "snapshot", changing)
    preview = client.post("/api/runs/preview", headers=headers, json=config).json()
    assert preview["estimated_input_tokens"] is None
    launched = client.post("/api/runs", headers=approved(headers, preview), json=config)
    assert launched.status_code == 200, launched.text
    url = "/api/runs/" + launched.json()["id"]
    client.get(url + "/events")
    assert len(snapshots) == 2 and client.get(url).json()["fingerprint_version"] == snapshots[0]


@pytest.mark.parametrize("suffix", ["rescore-preview", "rescore", "results/item/review"])
def test_scoring_wait_does_not_outlive_the_session(workspace, monkeypatch, suffix):
    client, headers, _, _ = workspace
    vault = client.app.state.vault
    # 在路由获得维护锁之前失效，不能再查阅或写入。
    monkeypatch.setattr(vault, "is_active", lambda session: False)
    path = "/api/runs/fixture/" + suffix
    result = (client.get(path) if suffix == "rescore-preview" else
              client.post(path, headers=headers, json={"revision":1} if suffix == "rescore" else {"score":0}))
    assert result.status_code == 401


def test_first_running_save_failure_ends_queue_without_requests(workspace, monkeypatch):
    client, headers, config, gateway = workspace
    store = client.app.state.storage
    save = store.save_run
    failed = False

    def fail_once(run):
        nonlocal failed
        if run["status"] == "running" and not failed:
            failed = True
            raise OSError("synthetic write failure")
        save(run)

    monkeypatch.setattr(store, "save_run", fail_once)
    preview = client.post("/api/runs/preview", headers=headers, json=config).json()
    rid = client.post("/api/runs", headers=approved(headers, preview), json=config).json()["id"]
    assert failed and not gateway.calls
    assert client.get(f"/api/runs/{rid}?view=summary").json()["status"] == "interrupted"


async def test_active_phase_removes_fast_case_before_slow_case_finishes(tmp_path, monkeypatch):
    import asyncio
    from app.catalog import get_case
    from app.runner import Runner, RunConfig
    from app.storage import Storage

    slow, fast = get_case("svg.pelican"), get_case("compatibility.json")
    release, finished = asyncio.Event(), asyncio.Event()
    store = Storage(tmp_path / "progress.sqlite3")
    runner = Runner(store, None, None, None)
    c = RunConfig(profile_id="synthetic", models=["fixture"], concurrency=2, case_ids=[slow["id"], fast["id"]])
    doc = {"id":"active", "total":2, "config":c.model_dump(), "results":[], "models":c.models}

    async def respond(model, case, *args):
        if case["id"] == slow["id"]:
            await release.wait()
        else:
            finished.set()
        return {"id":case["id"], "case_id":case["id"], "model":model, "status":"passed"}

    monkeypatch.setattr(runner, "_case", respond)
    task = asyncio.create_task(runner._run(doc, c, {"protocol":"chat"}, "mock", None, None, {},
                                         {item["id"]:item for item in (slow, fast)}))
    try:
        await asyncio.wait_for(finished.wait(), 2)
        assert slow["title"] in runner.phases["active"] and fast["title"] not in runner.phases["active"]
    finally:
        release.set()
        await asyncio.wait_for(task, 2)
        store.close()
    assert not runner.phases


async def test_judge_cancellation_keeps_answer_and_excludes_it_from_retry(tmp_path, monkeypatch):
    import asyncio
    from app.runner import Runner, JudgeConfig, RunConfig
    from app.storage import Storage
    from app.vault import Vault

    received = asyncio.Event()
    class WaitingJudge(MockGateway):
        async def generate(self, **kwargs):
            if kwargs.get("model") == "judge":
                received.set()
                await asyncio.Future()
            return await super().generate(**kwargs)

    class Engine:
        def snapshot(self):
            return {"id":"synthetic"}

    store = Storage(tmp_path / "cancel.sqlite3")
    vault = Vault(store, 60)
    _, session = vault.setup("only-demo-values")
    pid = vault.encrypt_profile(session, "fixture", "mock-unusable-key", "chat", "https://example.com")["id"]
    runner = Runner(store, vault, WaitingJudge(), Engine())
    monkeypatch.setattr("app.runner.render_svg_png", lambda *a: b"mock")
    config = RunConfig(profile_id=pid, models=["mock-precise"], case_ids=["svg.dashboard"],
                       judge=JudgeConfig(profile_id=pid, model="judge"))
    try:
        rid = runner.create(config, session)
        await asyncio.wait_for(received.wait(), 3)
        run = await runner.cancel(rid)
        assert run["status"] == "cancelled" and run["completed"] == 1
        assert run["results"][0]["artifact_svg"] and "取消" in run["results"][0]["judge"]["error"]
        assert runner.retry_jobs(run) == []
    finally:
        await runner.shutdown()
        store.close()
