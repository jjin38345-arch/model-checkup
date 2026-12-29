"""Output limits are explicit signals, not estimates from latency or usage totals."""
import asyncio
import time

import pytest
from pydantic import ValidationError

from app.gateway import _StreamState
from app.outcomes import annotate, LEGACY_LIMIT
from app.runner import RunConfig, Runner, _request_limit
from app.catalog import get_case
from app.scoring import score_case


def config(**fields):
    return RunConfig(profile_id="synthetic", models=["sim"], case_ids=["svg.pelican"], **fields)


async def test_explicit_json_not_billed_on_messages():
    from app.execution import estimate

    class NoRequests:
        async def generate(self, **kwargs):
            raise AssertionError("local protocol skip must not reach the gateway")

    case = get_case("compatibility.json")
    c = RunConfig(profile_id="sim", models=["m"+str(i) for i in range(8)], case_ids=[case["id"]], repeats=3)
    budget = estimate(c, [case], None, "messages")
    assert (budget["requests"], budget["worst_requests"], budget["worst_output_tokens"]) == (0, 0, 0)
    ordinary = [dict(case, id=f"test.{i}", json_mode=False) for i in range(5)]
    assert estimate(c, ordinary + [case], None, "messages")["worst_requests"] == 240
    result = await Runner(None, None, NoRequests(), None)._case("m0", case, c,
        {"base_url":"https://example.com", "protocol":"messages"}, "fake", None, None, {})
    assert result["status"] == "unsupported" and result["attempts"] == []


@pytest.mark.parametrize("limit", [8192, 16384, 32768])
def test_pelican_caps_are_independent(limit):
    case = get_case("svg.pelican")
    assert Runner.output_cap(case, config(max_output_tokens=128)) == 8192
    assert Runner.output_cap(case, config(case_output_limits={"svg.pelican": limit})) == limit
    assert Runner.output_cap(get_case("svg.qinshihuang"), config()) == 8192


@pytest.mark.parametrize("overrides", [{"svg.pelican": 65536}, {"svg.pelican": "32768"}, {"svg.qinshihuang": 32768}])
def test_unsupported_cap_is_rejected(overrides):
    with pytest.raises(ValidationError):
        config(case_output_limits=overrides)


def test_legacy_labels_without_mutation():
    item = {"status": "failed", "score": 0, "reason": LEGACY_LIMIT, "module": "svg"}
    assert annotate(item)["display_status"] == "truncated"
    assert item["score"] == 0 and "display_status" not in item
    for reason in ("回答中没有找到 HTML 或 SVG", "答案被截断或拦截，不能用部分内容判定通过"):
        assert annotate(dict(item, reason=reason))["display_status"] == "failed"


@pytest.mark.parametrize("finish", ["length", "max_output_tokens", "max_tokens"])
def test_never_preview_partial_documents(finish):
    result = score_case(get_case("svg.pelican"), {"finish_reason": finish, "text": "<svg></svg>"})
    assert result["status"] == "truncated" and result["score"] is None and "artifact_html" not in result


@pytest.mark.parametrize("name", ["completion_tokens_details", "output_tokens_details"])
def test_reasoning_usage_is_not_inferred(name):
    state = _StreamState(time.perf_counter())
    state.usage({"output_tokens": 8192, name: {"reasoning_tokens": 9000}})
    assert "reasoning_tokens" not in state.metrics
    state.usage({"output_tokens": 8192, name: {"reasoning_tokens": 8192}})
    assert state.metrics["reasoning_tokens"] == 8192 and state.metrics["first_text_ms"] is None


@pytest.mark.parametrize("concurrency", [1, 2, 3])
async def test_nested_requests_obey_both_limits(concurrency):
    class Counter:
        live = peak = 0

        async def generate(self, **kwargs):
            self.live += 1
            self.peak = max(self.live, self.peak)
            await asyncio.sleep(0.005)
            self.live -= 1
            return {"metrics": {}}

    runner = Runner(None, None, None, None)
    gates = [Counter() for _ in range(3)]
    total = Counter()

    async def batch(counter):
        class Probe:
            async def generate(self):
                counter.live += 1
                counter.peak = max(counter.peak, counter.live)
                result = await total.generate()
                counter.live -= 1
                return result
        _request_limit.set(asyncio.Semaphore(concurrency))
        await asyncio.gather(*(runner._request([], "tokenizer", gateway=Probe()) for _ in range(10)))

    await asyncio.gather(*(batch(gate) for gate in gates))
    assert total.peak == 3 and all(gate.peak <= concurrency for gate in gates)


@pytest.mark.parametrize("finish,tools,expected", [("length", True, "truncated"), ("tool_calls", False, "error")])
async def test_no_followup_on_truncated_or_unexpected_tools(finish, tools, expected):
    class Unexpected:
        calls = 0

        async def generate(self, **kwargs):
            self.calls += 1
            return {"text": "", "metrics": {}, "tool_calls": [{"name": "calculate_total", "arguments": "{"}],
                    "finish_reason": finish}

    gateway = Unexpected()
    runner = Runner(None, None, gateway, None)
    case = get_case("coding.tool_total" if tools else "svg.pelican")
    result = await runner._case("sim", case, config(), {"base_url":"https://example.com", "protocol":"chat"},
                                "mock-only", None, None, {})
    assert result["status"] == expected and gateway.calls == 1


def test_closed_fence_is_not_proof_of_complete_markup():
    for text in ("```html\n<html><svg><path\n```", "```svg\n<svg><path\n```", "<html><svg><g></html>"):
        result = score_case(get_case("svg.pelican"), {"text": text, "finish_reason": "stop"})
        assert result["status"] == "failed" and not result.get("artifact_html")


def test_refusal_and_incomplete_documents_do_not_pass():
    refusal = score_case({"scorer":"number", "expected":42}, {"text":"42", "finish_reason":"refusal"})
    assert refusal["status"] != "passed"
    bad = score_case(get_case("svg.pelican"), {"text":"<html><body><svg></svg><script>incomplete"})
    assert bad["status"] == "failed" and "artifact_html" not in bad
