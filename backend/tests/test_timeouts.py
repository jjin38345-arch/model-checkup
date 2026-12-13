"""Per-question wait time for slow artwork questions. Mock transport only."""
import asyncio

import httpx
import pytest

from app import gateway as api
from app.runner import Runner


def make_gateway(seen):
    def handler(request):
        seen.append(request.extensions.get("timeout"))
        body = (b'data: {"choices":[{"index":0,"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\n'
                b'data: [DONE]\n\n')
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)
    gateway = api.Gateway("http://127.0.0.1:8080")
    original = gateway._client
    gateway._client = lambda read=api.READ_TIMEOUT: httpx.AsyncClient(
        base_url=gateway.base_url, transport=httpx.MockTransport(handler), follow_redirects=False, trust_env=False,
        timeout=httpx.Timeout(connect=10.0, read=read, write=30.0, pool=10.0))
    return gateway, original


def run(gateway, **kwargs):
    return asyncio.run(gateway.generate("sk-test-not-real", "m", "chat", [{"role": "user", "content": "hi"}], **kwargs))


def test_long_timeout_also_allows_long_silent_gaps():
    seen = []
    gateway, _ = make_gateway(seen)
    assert run(gateway)["text"] == "ok"
    assert run(gateway, timeout=3600)["text"] == "ok"
    assert seen[0]["read"] == api.READ_TIMEOUT and seen[1]["read"] == 3600
    for bad in (0, True, "60", api.MAX_TIMEOUT + 1):
        with pytest.raises(api.GatewayError):
            run(gateway, timeout=bad)


def test_long_timeout_is_not_retried():
    calls = []

    class Slow:
        async def generate(self, **kwargs):
            calls.append(kwargs.get("timeout"))
            raise api.GatewayError("timeout", retryable=True)

    runner = Runner.__new__(Runner)
    runner.gateway = Slow()
    with pytest.raises(api.GatewayError):
        asyncio.run(runner._request([], "test", timeout=3600))
    assert calls == [3600]
    calls.clear()
    with pytest.raises(api.GatewayError):
        asyncio.run(runner._request([], "test"))
    assert calls == [None, None]  # ordinary requests keep one retry
