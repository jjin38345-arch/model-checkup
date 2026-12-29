from __future__ import annotations

import asyncio
import threading

import pytest

from app.catalog import get_case
from app.fingerprint import FingerprintEngine, TOKENIZER_MAX_REQUESTS
from app.gateway import GatewayError
from app.runner import JudgeConfig, RunConfig, Runner


KEY = "sk-fingerprint-sampling-secret"
NUMBERS = ", ".join(str((index * 73 % 355) + 1) for index in range(350))


class MockGateway:
    def __init__(self, outcomes=()):
        self.outcomes = list(outcomes)
        self.calls = []

    async def generate(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0) if self.outcomes else None
        if isinstance(outcome, BaseException):
            raise outcome
        text = outcome if isinstance(outcome, str) else NUMBERS
        return {"text": text, "metrics": {"total_ms": 5, "input_tokens": 20, "output_tokens": 350},
                "tool_calls": [], "finish_reason": "stop"}


def setup_runner(tmp_path, mode="modeltrace", probe=False, outcomes=()):
    engine = FingerprintEngine(tmp_path,
                               mode_provider=lambda: {"engine": mode, "tokenizer_probe": probe})
    gateway = MockGateway(outcomes)
    runner = Runner(None, None, gateway, engine)
    config = RunConfig(profile_id="fixture-profile", models=["mock-model"],
                       case_ids=["fingerprint.modeltrace"], max_output_tokens=2048)
    profile = {"base_url": "https://mock.example", "protocol": "chat"}
    return engine, gateway, runner, config, profile, get_case("fingerprint.modeltrace")


async def run_case(engine, gateway, runner, config, profile, case, snapshot=None):
    return await runner._case("mock-model", case, config, profile, KEY, None, None,
                              snapshot if snapshot is not None else engine.snapshot())


def test_fixed_three_item_dubias_mock_keeps_legacy_pool(tmp_path, monkeypatch):
    import app.fingerprint as module

    def fixed_three(count=3):
        return [{"id": f"fixed-{index}", "expected_count": number,
                 "prompt": f"请写 {number} 个 1–355 的整数"}
                for index, number in enumerate((300, 310, 320))]

    monkeypatch.setattr(module.dubias, "generate_challenges", fixed_three)
    engine = FingerprintEngine(tmp_path, mode_provider=lambda: {"engine": "dubias"})
    snapshot = engine.snapshot()
    assert len(snapshot["challenges"]) == len(engine.initial_challenges(snapshot)) == 3
    assert engine.additional_challenges(snapshot) == []


def test_old_three_challenge_snapshot_and_diagnostics_stay_compatible(tmp_path):
    engine = FingerprintEngine(tmp_path, mode_provider=lambda: {"engine": "modeltrace"})
    snapshot = engine.snapshot()
    legacy = {**snapshot, "challenges": snapshot["challenges"][:3]}

    result = engine.classify([NUMBERS] * 3, legacy)

    assert len(legacy["challenges"]) == 3
    assert result["used_outputs"] == 3
    assert len(result["diagnostics"]) == 3


async def test_one_failed_sample_is_replaced_until_three_valid_at_four_requests(tmp_path):
    failure = GatewayError("upstream", retryable=True, detail=f"mock upstream failure {KEY}")
    engine, gateway, runner, config, profile, case = setup_runner(tmp_path, outcomes=[failure, NUMBERS, NUMBERS, NUMBERS])

    result = await run_case(engine, gateway, runner, config, profile, case)

    assert result["status"] == "observed"
    assert result["fingerprint"]["used_outputs"] == 3
    assert len(gateway.calls) == len(result["attempts"]) == len(result["fingerprint_challenges"]) == 4
    assert [attempt["status"] for attempt in result["attempts"]] == ["error", "completed", "completed", "completed"]
    assert all(KEY not in attempt.get("reason", "") for attempt in result["attempts"])
    assert len(result["fingerprint"]["diagnostics"]) == 4


async def test_all_failed_samples_stop_after_six_retryable_http_errors(tmp_path):
    failures = [GatewayError("upstream", retryable=True, detail=f"upstream failure {index} {KEY}")
                for index in range(6)]
    engine, gateway, runner, config, profile, case = setup_runner(tmp_path, outcomes=failures)

    result = await run_case(engine, gateway, runner, config, profile, case)

    assert result["status"] == "error"
    assert result["fingerprint"]["used_outputs"] == 0
    assert len(gateway.calls) == len(result["attempts"]) == len(result["fingerprint_challenges"]) == 6
    assert all(attempt["status"] == "error" for attempt in result["attempts"])
    assert all("upstream failure" in attempt["reason"] for attempt in result["attempts"])
    assert all(KEY not in attempt["reason"] for attempt in result["attempts"])
    assert len(result["fingerprint"]["diagnostics"]) == 6


async def test_insufficient_returned_samples_remain_observations_not_retry_targets(tmp_path):
    engine, gateway, runner, config, profile, case = setup_runner(tmp_path, outcomes=["short"] * 6)
    result = await run_case(engine, gateway, runner, config, profile, case)
    assert result["status"] == "observed" and result["fingerprint"]["used_outputs"] == 0
    assert len(gateway.calls) == 6 and result["answer"].count("short") == 6
    assert not runner.retry_jobs({"config": config.model_dump(), "results": [result]})


async def test_three_valid_but_unknown_result_does_not_trigger_more_sampling(tmp_path, monkeypatch):
    engine, gateway, runner, config, profile, case = setup_runner(tmp_path)
    original = engine.classify

    def unknown(outputs, snapshot):
        result = original(outputs, snapshot)
        result.update(verdict="unknown", name=None, reason="mock low confidence")
        return result

    monkeypatch.setattr(engine, "classify", unknown)
    result = await run_case(engine, gateway, runner, config, profile, case)

    assert result["fingerprint"]["verdict"] == "unknown"
    assert result["fingerprint"]["used_outputs"] == 3
    assert len(gateway.calls) == len(result["attempts"]) == len(result["fingerprint_challenges"]) == 3


async def test_both_engines_sample_independently_and_keep_one_engine_success(tmp_path):
    failures = [GatewayError("network", retryable=True, detail=f"dubias unavailable {KEY}")
                for _ in range(6)]
    engine, gateway, runner, config, profile, case = setup_runner(tmp_path, mode="both", outcomes=failures)

    result = await run_case(engine, gateway, runner, config, profile, case)
    fingerprint = result["fingerprint"]
    counts = {name: sum(item["engine"] == name for item in result["fingerprint_challenges"])
              for name in ("dubias", "modeltrace")}

    assert counts == {"dubias": 6, "modeltrace": 3}
    assert len(gateway.calls) == len(result["attempts"]) == 9
    assert fingerprint["dubias"]["used_outputs"] == 0
    assert fingerprint["modeltrace"]["used_outputs"] == 3
    assert fingerprint["used_outputs"] == 3 and result["status"] == "observed"
    assert len(fingerprint["dubias"]["diagnostics"]) == 6
    assert len(fingerprint["modeltrace"]["diagnostics"]) == 3


async def test_cancelled_tokenizer_keeps_the_completed_fingerprint(tmp_path, monkeypatch):
    from app.storage import Storage
    from app.vault import Vault

    engine, gateway, runner, config, profile, case = setup_runner(tmp_path, probe=True)
    store = Storage(tmp_path / "probe.sqlite3")
    vault = Vault(store, 60)
    _, session = vault.setup("simulation-only")
    config.profile_id = vault.encrypt_profile(session, "mock", KEY, "chat", "https://example.com")["id"]
    runner.storage, runner.vault = store, vault
    started = asyncio.Event()

    async def pending(ask, model):
        started.set()
        await asyncio.Future()

    monkeypatch.setattr(engine, "probe_tokenizer", pending)
    try:
        rid = runner.create(config, session)
        await asyncio.wait_for(started.wait(), 5)
        run = await runner.cancel(rid)
        assert run["status"] == "cancelled" and run["completed"] == 1
        row = run["results"][0]
        assert row["status"] == "observed" and row["fingerprint"]["used_outputs"] == 3
        assert "取消" in row["fingerprint"]["tokenizer"]["error"]
        assert row["answer"] and row["metrics"]["output_tokens"] == 1050
        assert len(gateway.calls) == 3 and runner.retry_jobs(run) == []
    finally:
        await runner.shutdown()
        store.close()


async def test_cancellation_waits_for_scoring_worker_before_returning(tmp_path, monkeypatch):
    engine, gateway, runner, config, profile, case = setup_runner(tmp_path)
    started, release, finished = threading.Event(), threading.Event(), threading.Event()
    original = engine.classify

    def slow_classify(outputs, snapshot):
        started.set()
        release.wait(5)
        try:
            return original(outputs, snapshot)
        finally:
            finished.set()

    monkeypatch.setattr(engine, "classify", slow_classify)
    task = asyncio.create_task(run_case(engine, gateway, runner, config, profile, case))
    assert await asyncio.wait_for(asyncio.to_thread(started.wait, 2), timeout=3)
    task.cancel()
    await asyncio.sleep(0.02)
    assert not task.done()

    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert finished.is_set()


@pytest.mark.parametrize(("mode", "probe", "expected"), [
    ("dubias", False, 6), ("modeltrace", False, 6), ("both", False, 12),
    ("dubias", True, 6 + 2 * TOKENIZER_MAX_REQUESTS),
    ("both", True, 12 + 2 * TOKENIZER_MAX_REQUESTS),
])
def test_fingerprint_request_estimate_includes_worst_case(tmp_path, mode, probe, expected):
    engine = FingerprintEngine(tmp_path, mode_provider=lambda: {"engine": mode, "tokenizer_probe": probe})
    runner = Runner(None, None, MockGateway(), engine)
    config = RunConfig(profile_id="fixture-profile", models=["mock-model"],
                       case_ids=["fingerprint.modeltrace"] )
    estimate = runner._estimate(config, [{"id": "fingerprint.modeltrace", "module": "fingerprint"}])

    assert estimate["requests"] == (6 if mode == "both" else 3) + (TOKENIZER_MAX_REQUESTS if probe else 0)
    assert any("指纹挑战不自动重发" in warning for warning in estimate["warnings"])
    assert estimate["worst_requests"] == expected
    assert any("低置信度不会触发补采" in warning for warning in estimate["warnings"])


def test_request_estimate_counts_nonfingerprint_retries_and_respects_cap(tmp_path):
    engine = FingerprintEngine(tmp_path, mode_provider=lambda: {"engine": "both"})
    runner = Runner(None, None, MockGateway(), engine)
    config = RunConfig(profile_id="fixture-profile", models=["mock-model"], case_ids=["case"] )

    assert runner._estimate(config, [{"id": "case", "module": "ability"}])["requests"] == 1
    assert runner._estimate(config, [{"id": "case", "module": "ability"}])["worst_requests"] == 2
    assert runner._estimate(config, [{"id": "case", "module": "ability", "tools": [{}]}])["requests"] == 3
    assert runner._estimate(config, [{"id": "case", "module": "ability", "tools": [{}]}])["worst_requests"] == 6
    assert runner._estimate(config, [{"id": "fingerprint.modeltrace", "module": "fingerprint"}])["requests"] == 6
    assert runner._estimate(config, [{"id": "fingerprint.modeltrace", "module": "fingerprint"}])["worst_requests"] == 12
    judged = RunConfig(profile_id="fixture-profile", models=["mock-model"], case_ids=["case"],
                       judge=JudgeConfig(profile_id="fixture-judge", model="mock-judge"))
    assert runner._estimate(judged, [{"id": "case", "module": "svg", "manual": True, "scorer": "svg"}])["requests"] == 2
    assert runner._estimate(judged, [{"id": "case", "module": "svg", "manual": True, "scorer": "svg"}])["worst_requests"] == 4
    html_preview = runner._estimate(judged, [{"id": "html", "module": "svg", "manual": True, "scorer": "html_anim"}])
    assert html_preview["requests"] == 1 and html_preview["worst_requests"] == 2
    assert any("HTML 动画不发送给裁判" in warning for warning in html_preview["warnings"])

    many = RunConfig(profile_id="fixture-profile", models=[f"m{index}" for index in range(8)],
                     case_ids=["fingerprint.modeltrace"], repeats=3)
    with pytest.raises(ValueError, match="240"):
        runner._estimate(many, [{"id": "fingerprint.modeltrace", "module": "fingerprint"}])


class LegacyMockEngine:
    def snapshot(self):
        return {"id": "legacy-mock-v1", "engine": "modeltrace"}

    def challenges(self, snapshot):
        return [{"name": f"legacy-{index}", "prompt": "mock prompt", "max_tokens": 2048}
                for index in range(3)]

    def classify(self, outputs, snapshot):
        used = sum(bool(output) for output in outputs)
        return {"engine": "modeltrace", "version": snapshot["id"], "used_outputs": used,
                "verdict": "unknown", "diagnostics": [{} for _ in outputs], "reason": "mock"}


async def test_legacy_mock_engine_without_sampling_extensions_still_runs(tmp_path):
    gateway = MockGateway()
    engine = LegacyMockEngine()
    runner = Runner(None, None, gateway, engine)
    config = RunConfig(profile_id="fixture-profile", models=["mock-model"],
                       case_ids=["fingerprint.modeltrace"], max_output_tokens=2048)
    result = await runner._case("mock-model", get_case("fingerprint.modeltrace"), config,
                                {"base_url": "https://mock.example", "protocol": "chat"},
                                KEY, None, None, engine.snapshot())

    assert result["status"] == "observed" and result["fingerprint"]["used_outputs"] == 3
    assert len(gateway.calls) == len(result["attempts"]) == 3


async def test_direct_both_classify_accepts_six_plus_six_and_keeps_legacy_shape(tmp_path):
    engine, gateway, runner, config, profile, case = setup_runner(tmp_path, mode="both")
    snapshot = engine.snapshot()
    valid = [", ".join(str((index * 73 % 355) + 1) for index in range(350))] * 6
    result = engine.classify(valid + valid, snapshot)
    assert result["engine"] == "both"
    assert result["dubias"]["used_outputs"] == 3 and result["modeltrace"]["used_outputs"] == 3
    assert result["used_outputs"] == 6
    assert len(result["dubias"]["diagnostics"]) == 6
    legacy_snapshot = {**snapshot,
                       "dubias": {**snapshot["dubias"], "challenges": snapshot["dubias"]["challenges"][:3]},
                       "modeltrace": {**snapshot["modeltrace"], "challenges": snapshot["modeltrace"]["challenges"][:3]}}
    legacy = engine.classify(valid[:3] + valid[:3], legacy_snapshot)
    assert legacy["used_outputs"] == 6
    with pytest.raises(ValueError):
        engine.classify(valid * 3, snapshot)


async def test_direct_both_classify_splits_by_each_pool_length_not_total(tmp_path):
    """双引擎池长不对称时按各池长度切分（4+3），不再按总长度硬切 3+3。"""
    engine, gateway, runner, config, profile, case = setup_runner(tmp_path, mode="both")
    snapshot = engine.snapshot()
    # 人为构造第一池 4 条、第二池 3 条的冻结快照
    snapshot = {**snapshot, "dubias": {**snapshot["dubias"], "challenges": snapshot["dubias"]["challenges"][:4]},
                "modeltrace": {**snapshot["modeltrace"], "challenges": snapshot["modeltrace"]["challenges"][:3]}}
    valid = [", ".join(str((index * 73 % 355) + 1) for index in range(350))] * 7
    result = engine.classify(valid, snapshot)
    assert result["dubias"]["used_outputs"] == 3 and result["modeltrace"]["used_outputs"] == 3
    assert len(result["dubias"]["diagnostics"]) == 4 and len(result["modeltrace"]["diagnostics"]) == 3
