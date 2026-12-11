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
