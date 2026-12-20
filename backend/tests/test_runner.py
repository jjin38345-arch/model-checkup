import asyncio

import pytest

from app.runner import RunConfig, Runner, redact
from app.storage import Storage
from app.gateway import GatewayError
from app.vault import Vault


class Engine:
    def snapshot(self):
        return {"id": "fixture-v1"}


class Gateway:
    def __init__(self, slow=False):
        self.calls = 0
        self.slow = slow

    async def generate(self, **kwargs):
        self.calls += 1
        if self.slow:
            await asyncio.sleep(60)
        return {"text": "42", "tool_calls": [], "metrics": {"total_ms": 12, "input_tokens": 10, "output_tokens": 2}, "finish_reason": "stop"}


@pytest.fixture
def environment(tmp_path, monkeypatch):
    import app.runner as module
    case = {"id": "unit-case", "title": "Fixture", "module": "ability", "messages": [{"role": "user", "content": "6*7"}], "estimated_input_tokens": 5, "max_output_tokens": 128}
    monkeypatch.setattr(module, "get_case", lambda *args: dict(case))
    monkeypatch.setattr(module, "load_catalog", lambda: {"version": "unit-v1"})
    monkeypatch.setattr(module, "score_case", lambda *args: {"score": 100, "status": "passed", "reason": "exact"})
    storage = Storage(tmp_path / "unit.sqlite3")
    vault = Vault(storage, 3600)
    _, session = vault.setup("test-fixture-password")
    profile = vault.encrypt_profile(session, "fixture", "sk-dummy-fixture-123", "chat", "https://api.example.com")
    config = RunConfig(profile_id=profile["id"], models=["mock-model"], case_ids=["unit-case"])
    yield storage, vault, session, config
    storage.close()


async def test_run_completion_and_attempts(environment):
    storage, vault, session, config = environment
    gateway = Gateway()
    runner = Runner(storage, vault, gateway, Engine())
    rid = runner.create(config, session)
    task = runner.tasks[rid]
    await task
    result = storage.run(rid)
    assert result["status"] == "completed"
    assert result["completed"] == 1
    assert result["results"][0]["score"] == 100
    assert len(result["results"][0]["attempts"]) == 1
    assert gateway.calls == 1


async def test_rerun_creates_new_run_and_executes_every_original_combination(environment):
    import copy

    storage, vault, session, config = environment
    config.models = ["mock-a", "mock-b"]
    config.repeats = 2
    gateway = Gateway()
    runner = Runner(storage, vault, gateway, Engine())
    source_id = runner.create(config, session)
    await runner.tasks[source_id]
    source_before = copy.deepcopy(storage.run(source_id))

    preview = runner.rerun_preview(source_id, session)
    new_id = runner.rerun(source_id, session, preview["revision"])
    new_run = storage.run(new_id)
    assert new_id != source_id
    assert new_run["rerun_of"] == source_id
    assert new_run["total"] == 4
    assert new_run["config"]["models"] == ["mock-a", "mock-b"]
    assert new_run["config"]["repeats"] == 2
    assert storage.run(source_id) == source_before

    await runner.tasks[new_id]
    assert storage.run(new_id)["status"] == "completed"
    assert len(storage.run(new_id)["results"]) == 4
    assert gateway.calls == 8
    assert storage.run(source_id) == source_before


async def test_rerun_rejects_active_run(environment):
    storage, vault, session, config = environment
    runner = Runner(storage, vault, Gateway(slow=True), Engine())
    source_id = runner.create(config, session)
    with pytest.raises(ValueError, match="仍在进行"):
        runner.rerun(source_id, session, "0" * 64)
    assert len(storage.runs()) == 1
    await runner.cancel(source_id)


async def test_rerun_preview_revalidates_current_config_and_requires_confirmation(environment):
    storage, vault, session, config = environment
    config.models = ["mock-a", "mock-b"]
    config.repeats = 2
    gateway = Gateway()
    runner = Runner(storage, vault, gateway, Engine())
    source_id = runner.create(config, session)
    await runner.tasks[source_id]
    source_before = storage.run(source_id)

    preview = runner.rerun_preview(source_id, session)
    assert preview["total"] == 4
    assert preview["preview"]["requests"] == 4
    assert preview["preview"]["worst_requests"] == 8
    assert preview["profile_name"] == "fixture"
    assert preview["revision"] and len(preview["revision"]) == 64
    with pytest.raises(ValueError, match="预估已过期"):
        runner.rerun(source_id, session, "0" * 64)
    with pytest.raises(ValueError, match="先查看预估并确认"):
        runner.rerun(source_id, session, None)
    assert len(storage.runs()) == 1
    assert storage.run(source_id) == source_before

    new_id = runner.rerun(source_id, session, preview["revision"])
    await runner.tasks[new_id]
    assert storage.run(new_id)["rerun_of"] == source_id
    assert storage.run(source_id) == source_before
    assert gateway.calls == 8


async def test_cancel_does_not_replay(environment):
    storage, vault, session, config = environment
    gateway = Gateway(slow=True)
    runner = Runner(storage, vault, gateway, Engine())
    rid = runner.create(config, session)
    await asyncio.sleep(0.01)
    await runner.cancel(rid)
    assert storage.run(rid)["status"] == "cancelled"
    assert gateway.calls <= 1


def test_recursive_secret_redaction():
    assert redact({"a": ["output sk-abcdef leaked"]}, ["sk-abcdef", None]) == {"a": ["output [已脱敏] leaked"]}


def test_preview_caps_total_requests(environment):
    storage, vault, session, config = environment
    runner = Runner(storage, vault, Gateway(), Engine())
    assert runner.preview(config)["requests"] == 1
    assert runner.preview(config)["worst_requests"] == 2
    config.models = [f"mock-{i}" for i in range(8)]
    config.case_ids = [f"case-{i}" for i in range(40)]
    config.repeats = 3
    with pytest.raises(ValueError, match="240"):
        runner.preview(config)


def test_failed_attempts_usage_not_presented_as_complete():
    result = Runner._sum_metrics([
        {"status": "error", "metrics": {"total_ms": 50}},
        {"status": "completed", "metrics": {"total_ms": 100, "input_tokens": 10, "output_tokens": 5}},
    ])
    assert result["total_ms"] == 150
    assert result["failed_attempts_usage_unknown"] is True
    assert result["tokens_per_second"] is None
