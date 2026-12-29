import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from run_client import retry_run, start_run
from app.question_packs import EXAMPLE
from app.fingerprint_updates import make_bundle
from vendor.modeltrace.validation import BUNDLED_BANK


class FakeGateway:
    async def models(self, key):
        return [{"id": "mock-model"}]

    async def generate(self, **kwargs):
        await asyncio.sleep(0.01)
        return {"text": "42", "tool_calls": [], "metrics": {"first_event_ms": 10, "first_text_ms": 12, "total_ms": 30, "input_tokens": 15, "output_tokens": 2, "tokens_per_second": None}, "finish_reason": "stop"}


@pytest.fixture
def client(tmp_path):
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], allowed_origins=["http://testserver"], dist_dir=tmp_path / "dist")
    with TestClient(create_app(settings, FakeGateway())) as client:
        yield client


def unlock(client):
    response = client.post("/api/vault/setup", json={"password": "local-test-password"})
    assert response.status_code == 200
    return {"X-CSRF-Token": response.json()["csrf"]}


def test_status_auth_and_csrf(client):
    assert client.get("/api/status").json()["configured"] is False
    assert client.get("/api/profiles").status_code == 401
    headers = unlock(client)
    assert client.get("/api/status").json()["unlocked"] is True
    assert client.post("/api/profiles", json={"name": "x", "base_url": "https://api.example.com", "key": "sk-not-real"}).status_code == 403
    assert client.post("/api/profiles", headers=headers, json={"name": "x", "base_url": "https://api.example.com", "key": "sk-not-real"}).status_code == 200
    assert "key" not in client.get("/api/profiles").json()[0]
    assert client.post("/api/vault/lock", headers=headers, json={}).status_code == 200
    assert client.get("/api/runs").status_code == 401


def test_origin_and_host(client):
    assert client.get("/api/status", headers={"Host": "evil.example"}).status_code == 400
    assert client.post("/api/vault/setup", headers={"Origin": "https://evil.example"}, json={"password": "local-test-password"}).status_code == 403
    assert client.get("/api/status", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_validation_does_not_reflect_secrets(client):
    headers = unlock(client)
    response = client.post("/api/profiles", headers=headers, json={"name": "x", "base_url": "https://api.example.com", "key": "sk-secret-never-reflect", "protocol": "sk-secret-never-reflect"})
    assert response.status_code == 422
    assert "sk-secret-never-reflect" not in response.text


def test_models_and_catalog(client):
    headers = unlock(client)
    profile = client.post("/api/profiles", headers=headers, json={"name": "mock", "base_url": "https://api.example.com/v1", "key": "sk-not-real"}).json()
    assert client.get(f"/api/profiles/{profile['id']}/models").json() == {"models": [], "fetched_at": None, "cached": False}
    refreshed = client.post(f"/api/profiles/{profile['id']}/models/refresh", headers=headers).json()
    assert [m["id"] for m in refreshed["models"]] == ["mock-model"] and refreshed["cached"] is True
    assert [m["id"] for m in client.get(f"/api/profiles/{profile['id']}/models").json()["models"]] == ["mock-model"]
    catalog = client.get("/api/catalog").json()
    assert len(catalog["modules"]) == 8
    assert all("expected" not in case for case in catalog["cases"])
    preview = client.post("/api/runs/preview", headers=headers, json={"profile_id": profile["id"], "models": ["mock-model"], "case_ids": [catalog["cases"][0]["id"]]})
    assert preview.status_code == 200
    assert preview.json()["requests"] >= 1


def test_export_csv_formula_and_no_secret(client):
    unlock(client)
    document = {"id": "testexport", "status": "completed", "results": [{"id": "r1", "model": "=HYPERLINK(1)", "title": "x", "module": "ability", "status": "failed", "score": 0, "reason": "x", "answer": "@SUM(1)", "metrics": {}}]}
    client.app.state.storage.save_run(document)
    response = client.get("/api/runs/testexport/export/csv")
    assert response.status_code == 200
    assert "'=HYPERLINK" in response.text
    assert "'@SUM" in response.text


def test_unknown_api_does_not_return_frontend(client):
    assert client.get("/api/does-not-exist").status_code == 404


def test_import_limit(client):
    headers = unlock(client)
    response = client.post("/api/fingerprints/import", headers=headers, json={"version": "../../danger", "files": {}})
    assert response.status_code in {400, 422}


@pytest.mark.parametrize("key_patch", [{}, {"key": None}, {"key": ""}, {"key": "   "}])
def test_edit_profile_preserves_key_and_reencrypts_metadata(client, key_patch):
    headers = unlock(client)
    original_key = "sk-original-not-real-1111"
    profile = client.post("/api/profiles", headers=headers, json={"name": "old", "key": original_key, "protocol": "chat", "base_url": "https://old.example.com"}).json()
    storage = client.app.state.storage
    before = storage.profile(profile["id"])
    body = {"name": "edited", "base_url": "https://new.example.com/prefix/v1", "protocol": "responses", **key_patch}
    response = client.put(f"/api/profiles/{profile['id']}", headers=headers, json=body)
    assert response.status_code == 200
    assert response.json()["connection_version"] != profile["connection_version"]
    assert {k: v for k, v in response.json().items() if k != "connection_version"} == {"id": profile["id"], "name": "edited", "base_url": "https://new.example.com/prefix", "protocol": "responses", "masked": profile["masked"], "model_cache": None}
    assert original_key not in response.text
    after = storage.profile(profile["id"])
    assert before["nonce"] != after["nonce"] and before["ciphertext"] != after["ciphertext"]
    vault = client.app.state.vault
    session = vault.get_session(client.cookies.get("modelbench_session"))
    assert vault.decrypt_profile(session, profile["id"]) == original_key
    assert len(client.get("/api/profiles").json()) == 1
    assert client.get(f"/api/profiles/{profile['id']}/models").status_code == 200


def test_edit_profile_replaces_secret_without_changing_history(client):
    headers = unlock(client)
    profile = client.post("/api/profiles", headers=headers, json={"name": "old", "key": "sk-original-not-real-1111", "protocol": "chat", "base_url": "https://api.example.com"}).json()
    record = {"id": "history", "status": "completed", "config": {"profile_id": profile["id"]}, "profile_name": "old", "endpoint": "https://api.example.com"}
    client.app.state.storage.save_run(record)
    response = client.put(f"/api/profiles/{profile['id']}", headers=headers, json={"name": "new", "key": "sk-replacement-not-real-2222", "protocol": "messages", "base_url": "https://other.example.com"})
    assert response.status_code == 200
    assert response.json()["masked"] == "••••2222"
    assert "sk-replacement-not-real-2222" not in response.text
    vault = client.app.state.vault
    session = vault.get_session(client.cookies.get("modelbench_session"))
    assert vault.decrypt_profile(session, profile["id"]) == "sk-replacement-not-real-2222"
    assert client.app.state.storage.run("history") == record


@pytest.mark.parametrize("invalid", [{"key": "short"}, {"name": "   "}, {"base_url": "http://public.example.com"}])
def test_invalid_edit_keeps_original_record(client, invalid):
    headers = unlock(client)
    payload = {"name": "original", "key": "sk-not-real-1111", "protocol": "chat", "base_url": "https://api.example.com"}
    profile = client.post("/api/profiles", headers=headers, json=payload).json()
    before = client.app.state.storage.profile(profile["id"])
    response = client.put(f"/api/profiles/{profile['id']}", headers=headers, json={**payload, **invalid})
    assert response.status_code == 422
    assert client.app.state.storage.profile(profile["id"]) == before


def test_profile_edit_auth_and_missing_record(client):
    payload = {"name": "new", "key": "", "protocol": "chat", "base_url": "https://api.example.com"}
    assert client.put("/api/profiles/missing", json=payload).status_code == 401
    headers = unlock(client)
    assert client.put("/api/profiles/missing", json=payload).status_code == 403
    assert client.put("/api/profiles/missing", headers=headers, json=payload).status_code == 404


@pytest.mark.parametrize("judge", [False, True])
def test_profile_in_use_cannot_be_edited(client, judge):
    headers = unlock(client)
    profile = client.post("/api/profiles", headers=headers, json={"name": "fixture", "key": "sk-not-real-1111", "protocol": "chat", "base_url": "https://api.example.com"}).json()
    config = {"profile_id": "other", "judge": {"profile_id": profile["id"]}} if judge else {"profile_id": profile["id"]}
    client.app.state.storage.save_run({"id": "busy", "config": config, "status": "running"})
    client.app.state.runner.tasks["busy"] = object()
    try:
        response = client.put(f"/api/profiles/{profile['id']}", headers=headers, json={"name": "new", "key": "", "protocol": "chat", "base_url": "https://api.example.com"})
        assert response.status_code == 409
        assert client.app.state.storage.profile(profile["id"])["name"] == "fixture"
    finally:
        client.app.state.runner.tasks.pop("busy")


def test_profile_referenced_by_schedule_explains_locked_edit_and_delete(client):
    headers = unlock(client)
    profile = client.post("/api/profiles", headers=headers, json={"name": "scheduled", "key": "sk-not-real-2222", "protocol": "chat", "base_url": "https://api.example.com"}).json()
    created = client.post("/api/schedules", headers=headers, json={"name": "probe", "kind": "probe", "interval_minutes": 60, "enabled": False, "profile_id": profile["id"], "model": "mock-model"})
    assert created.status_code == 201
    plan = created.json()
    # 暂停/改名/改间隔都不能解除引用：提示只说先归档计划。
    assert client.patch(f"/api/schedules/{plan['id']}", headers=headers, json={"name": "renamed", "interval_minutes": 90}).status_code == 200
    edit = client.put(f"/api/profiles/{profile['id']}", headers=headers, json={"name": "new", "key": "", "protocol": "chat", "base_url": "https://api.example.com"})
    assert edit.status_code == 409 and edit.json()["detail"] == "有定时计划引用此密钥；请先归档相关计划，再进行编辑"
    delete = client.delete(f"/api/profiles/{profile['id']}", headers=headers)
    assert delete.status_code == 409 and delete.json()["detail"] == "有定时计划引用此密钥；请先归档相关计划，再删除密钥"
    assert client.delete(f"/api/schedules/{plan['id']}", headers=headers).status_code == 204
    assert client.put(f"/api/profiles/{profile['id']}", headers=headers, json={"name": "new", "key": "", "protocol": "chat", "base_url": "https://api.example.com"}).status_code == 200

def test_display_and_proxy_settings_are_local_and_opt_in(client):
    assert client.get("/api/settings").status_code == 401
    headers = unlock(client)
    defaults = {"font_size": 16, "update_proxy_mode": "system", "update_proxy_url": "",
                "fingerprint_engine": "dubias", "tokenizer_probe": False}
    assert client.get("/api/settings").json() == defaults
    fixture = {"update_proxy_mode": "custom", "update_proxy_url": "http://proxy-user:proxy-password@localhost:7897"}
    assert client.patch("/api/settings", json=fixture).status_code == 403
    response = client.patch("/api/settings", headers=headers, json=fixture)
    assert response.status_code == 422 and "proxy-password" not in response.text
    assert client.get("/api/settings").json() == defaults
    response = client.patch("/api/settings", headers=headers, json={"font_size": 18})
    assert response.json() == {**defaults, "font_size": 18}
    response = client.patch("/api/settings", headers=headers, json={"update_proxy_mode": "custom", "update_proxy_url": "http://host.docker.internal:7897/"})
    assert response.json() == {**defaults, "font_size": 18, "update_proxy_mode": "custom", "update_proxy_url": "http://host.docker.internal:7897"}
    assert client.app.state.fingerprint_store._network() == {"mode": "custom", "url": "http://host.docker.internal:7897"}


def test_old_saved_default_font_becomes_16_but_explicit_choice_stays(client):
    headers = unlock(client)
    storage = client.app.state.storage
    storage.set_meta("app_preferences", {"font_size": 14, "update_proxy_mode": "direct", "update_proxy_url": ""})
    assert client.get("/api/settings").json()["font_size"] == 16  # 旧版顺带存下的默认值
    assert client.get("/api/settings").json()["update_proxy_mode"] == "direct"
    client.patch("/api/settings", headers=headers, json={"font_size": 14})
    client.patch("/api/settings", headers=headers, json={"tokenizer_probe": True})
    assert client.get("/api/settings").json()["font_size"] == 14  # 用户亲自选的保留


def test_change_password_requires_csrf_and_relocks(client):
    headers = unlock(client)
    payload = {"old_password": "local-test-password", "new_password": "local-new-test-password"}
    assert client.post("/api/vault/change-password", json=payload).status_code == 403
    assert client.post("/api/vault/change-password", headers=headers, json=payload).json() == {"locked": True}
    assert client.get("/api/settings").status_code == 401
    assert client.post("/api/vault/unlock", json={"password": payload["old_password"]}).status_code == 400
    assert client.post("/api/vault/unlock", json={"password": payload["new_password"]}).status_code == 200


def test_fingerprint_activate_export_and_remove_leave_report(client):
    headers = unlock(client)
    original = client.get("/api/fingerprints").json()["active"]
    raw = BUNDLED_BANK.read_bytes()
    imported = make_bundle(raw, "1" * 40)
    alternate = client.post("/api/fingerprints/import", headers=headers, json=imported).json()["active"]
    client.app.state.storage.save_run({"id": "old-report", "status": "completed", "fingerprint_version": alternate, "results": [{"module": "fingerprint"}]})
    assert client.delete(f"/api/fingerprints/{alternate}", headers=headers).status_code == 409
    result = client.post("/api/fingerprints/activate", headers=headers, json={"version": original}).json()
    assert result["active"] == original
    row = next(row for row in result["versions"] if row["id"] == alternate)
    assert row["can_delete"] and row["report_count"] == 1
    assert client.get("/api/fingerprints/export", params={"version": alternate}).json() == imported
    result = client.delete(f"/api/fingerprints/{alternate}", headers=headers).json()
    assert result["active"] == original and [row["id"] for row in result["versions"]] == [original]
    assert client.get("/api/runs/old-report").json()["fingerprint_version"] == alternate


def test_delete_pack_and_history_requires_session_and_keeps_unrelated_data(client):
    headers = unlock(client)
    record = client.post("/api/packs/import", headers=headers, json=EXAMPLE).json()
    assert client.get("/api/packs").json() == [record]
    before = client.get("/api/fingerprints").json()["active"]
    store = client.app.state.storage
    store.save_run({"id": "current", "status": "queued", "results": []})
    store.save_run({"id": "finished", "status": "completed", "results": []})
    assert client.delete("/api/runs/current", headers=headers).status_code == 409
    assert client.delete("/api/runs/finished").status_code == 403
    assert client.delete("/api/runs/finished", headers=headers).status_code == 204
    assert store.run("current") and store.run("finished") is None
    assert client.delete(f"/api/packs/{record['hash']}", headers=headers).status_code == 204
    assert client.get("/api/packs").json() == []
    assert client.get("/api/fingerprints").json()["active"] == before


def test_maintenance_rejects_active_tests(client):
    headers = unlock(client)
    store = client.app.state.storage
    version = client.get("/api/fingerprints").json()["active"]
    store.save_run({"id": "working", "status": "running", "fingerprint_version": version, "results": []})
    client.app.state.runner.tasks["working"] = object()
    try:
        row = client.get("/api/fingerprints").json()["versions"][0]
        assert row["in_use"] and not row["can_delete"]
        assert client.delete(f"/api/fingerprints/{version}", headers=headers).status_code == 409
        assert client.post("/api/vault/change-password", headers=headers, json={"old_password": "local-test-password", "new_password": "local-new-test-password"}).status_code == 409
    finally:
        client.app.state.runner.tasks.pop("working")


def test_manual_probe_does_not_block_unrelated_idle_guards(client):
    """手动探活进行中只跳过到期计划；改题等无关操作仍应成功。"""
    headers = unlock(client)
    schedules = client.app.state.schedules
    schedules.begin_manual_probe()
    try:
        row = client.get("/api/catalog").json()["cases"][0]
        before = client.get(f"/api/cases/{row['id']}/edit").json()
        response = client.put(f"/api/cases/{row['id']}/edit", headers=headers,
                              json={"title": before["title"], "prompt": before["prompt"], "expected": before["expected"]})
        assert response.status_code == 200
    finally:
        schedules.end_manual_probe()


def test_docker_runtime_reports_mapping_without_trying_to_change_host(tmp_path):
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], runtime_mode="docker", public_port=8795)
    with TestClient(create_app(settings, FakeGateway())) as client:
        headers = unlock(client)
        runtime = client.get("/api/settings/runtime").json()
        assert runtime["mode"] == "docker" and runtime["port"] == 8795 and not runtime["can_change_port"]
        assert "BENCH_PORT" in runtime["port_help"]
        assert client.post("/api/settings/port", headers=headers, json={"port": 8796}).status_code == 409


def test_native_port_change_prepares_and_runs_restart_after_response(tmp_path):
    class Controller:
        port = None
        restarted = False

        def prepare_port_change(self, port):
            self.port = port
            return f"http://127.0.0.1:{port}"

        def restart(self):
            self.restarted = True

    control = Controller()
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], runtime_mode="native", public_port=8795, native_control=control)
    with TestClient(create_app(settings, FakeGateway())) as client:
        headers = unlock(client)
        assert client.post("/api/settings/port", headers=headers, json={"port": 80}).status_code == 422
        assert client.get("/api/settings/runtime").json()["can_change_port"]
        assert "modelbench_session_native_8789" in client.cookies
        assert "modelbench_session" not in client.cookies
        response = client.post("/api/settings/port", headers=headers, json={"port": 8796})
        assert response.status_code == 202
        assert response.json() == {"new_url": "http://127.0.0.1:8796", "restarting": True}
        assert control.port == 8796 and control.restarted
        assert "modelbench_session_native_8789" not in client.cookies
        assert client.get("/api/settings").status_code == 401


def test_native_quit_closes_launcher_after_response(tmp_path):
    class Controller:
        closed = False

        def prepare_port_change(self, port):
            raise AssertionError("quit must not change ports")

        def restart(self):
            raise AssertionError("quit must not restart")

        def close(self):
            self.closed = True

    control = Controller()
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], runtime_mode="native", public_port=8795, native_control=control)
    with TestClient(create_app(settings, FakeGateway())) as client:
        headers = unlock(client)
        assert client.get("/api/settings/runtime").json()["can_quit"]
        response = client.post("/api/app/quit", headers=headers)
        assert response.status_code == 202 and response.json() == {"quitting": True}
        assert control.closed
        assert client.get("/api/settings").status_code == 401


def test_quit_is_rejected_outside_native(tmp_path):
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], runtime_mode="docker", public_port=8795)
    with TestClient(create_app(settings, FakeGateway())) as client:
        headers = unlock(client)
        assert not client.get("/api/settings/runtime").json()["can_quit"]
        assert client.post("/api/app/quit", headers=headers).status_code == 409


def test_retry_reruns_only_failed_items(tmp_path):
    from app.gateway import GatewayError

    class FlakyGateway(FakeGateway):
        fail = True
        calls = 0

        async def generate(self, **kwargs):
            self.calls += 1
            if self.fail:
                raise GatewayError("network", retryable=False)
            return await super().generate(**kwargs)

    gateway = FlakyGateway()
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], allowed_origins=["http://testserver"], dist_dir=tmp_path / "dist")
    with TestClient(create_app(settings, gateway)) as client:
        headers = unlock(client)
        profile = client.post("/api/profiles", headers=headers, json={"name": "mock", "base_url": "https://api.example.com/v1", "key": "sk-not-real"}).json()
        cases = [c["id"] for c in client.get("/api/catalog").json()["cases"] if c["module"] not in {"fingerprint", "svg", "vision"}][:2]
        rid = start_run(client, headers, {"profile_id": profile["id"], "models": ["mock-model"], "case_ids": cases}).json()["id"]
        client.get(f"/api/runs/{rid}/events")
        first = client.get(f"/api/runs/{rid}").json()
        assert first["status"] == "completed" and all(r["status"] == "error" for r in first["results"])
        gateway.fail = False
        response = retry_run(client, headers, rid)
        assert response.status_code == 202 and response.json()["retrying"] == 2
        client.get(f"/api/runs/{rid}/events")
        second = client.get(f"/api/runs/{rid}").json()
        assert second["status"] == "completed" and second["completed"] == second["total"] == 2
        assert all(r["status"] != "error" and r["previous_errors"] for r in second["results"])
        assert len(second["retry_history"]) == 1
        calls = gateway.calls
        assert retry_run(client, headers, rid).status_code == 400
        assert gateway.calls == calls


def test_html_artifact_is_sandboxed_and_reviewable(tmp_path):
    class HtmlGateway(FakeGateway):
        async def generate(self, **kwargs):
            reply = await super().generate(**kwargs)
            reply["text"] = "<!DOCTYPE html><html><body><svg><animate/></svg><script>1</script></body></html>"
            return reply

    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], allowed_origins=["http://testserver"], dist_dir=tmp_path / "dist")
    with TestClient(create_app(settings, HtmlGateway())) as client:
        headers = unlock(client)
        profile = client.post("/api/profiles", headers=headers, json={"name": "mock", "base_url": "https://api.example.com/v1", "key": "sk-not-real"}).json()
        rid = start_run(client, headers, {"profile_id": profile["id"], "models": ["mock-model"], "case_ids": ["svg.pelican"]}).json()["id"]
        client.get(f"/api/runs/{rid}/events")
        result = client.get(f"/api/runs/{rid}").json()["results"][0]
        assert result["status"] == "review" and result["artifact_url"].endswith("/artifact.html")
        assert "artifact_html" not in result
        page = client.get(result["artifact_url"])
        policy = page.headers["Content-Security-Policy"]
        assert page.status_code == 200 and "sandbox allow-scripts" in policy and "connect-src 'none'" in policy
        assert "allow-same-origin" not in policy
        assert "modelcheckupHeight" in page.text and page.text.index("modelcheckupHeight") < page.text.index("</body>")
        reviewed = client.post(f"/api/runs/{rid}/results/{result['id']}/review", headers=headers, json={"score": 80, "note": "动画流畅"})
        assert reviewed.status_code == 200
        preview = client.post("/api/runs/preview", headers=headers, json={"profile_id": profile["id"], "models": ["mock-model"], "case_ids": ["svg.pelican"], "max_output_tokens": 2048}).json()
        assert preview["max_output_tokens"] == 8192


def test_rerun_route_requires_revision_and_rejects_stale_confirmation(client):
    headers = unlock(client)
    profile = client.post("/api/profiles", headers=headers, json={"name": "mock", "base_url": "https://api.example.com/v1", "key": "sk-not-real-1111"}).json()
    source = start_run(client, headers, {"profile_id": profile["id"], "models": ["mock-model"], "case_ids": ["ability.candy"]}).json()["id"]
    client.get(f"/api/runs/{source}/events")
    assert client.get(f"/api/runs/{source}/rerun-preview").status_code == 200
    assert client.post(f"/api/runs/{source}/rerun", headers=headers).status_code == 422
    assert client.post(f"/api/runs/{source}/rerun", headers=headers, json={}).status_code == 422
    assert client.post(f"/api/runs/{source}/rerun", headers=headers, json={"revision": "0" * 64}).status_code == 409
    assert len(client.get("/api/runs").json()) == 1
