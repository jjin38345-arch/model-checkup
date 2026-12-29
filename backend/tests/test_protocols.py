"""Mock transport only: these tests never contact Sub2API or a paid model."""
import asyncio
import base64
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import gateway as api


def event(data, name=None):
    raw = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    return ((f"event: {name}\n" if name else "") + "data: " + raw + "\n\n").encode()


class Stream(httpx.AsyncByteStream):
    def __init__(self, chunks, exception=None):
        self.chunks = chunks
        self.exception = exception
        self.closed = False

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk
        if self.exception:
            raise self.exception

    async def aclose(self):
        self.closed = True


class ProtocolTests(unittest.TestCase):
    def gateway(self, chunks=(), status=200, body=None, exception=None):
        stream = Stream(chunks, exception)
        self.requests = []
        def handler(request):
            self.requests.append(request)
            if body is not None:
                return httpx.Response(status, json=body)
            return httpx.Response(status, headers={"content-type": "text/event-stream"}, stream=stream)
        gateway = api.Gateway("http://127.0.0.1:8080")
        gateway._client = lambda: httpx.AsyncClient(base_url=gateway.base_url, transport=httpx.MockTransport(handler), follow_redirects=False, trust_env=False)
        return gateway, stream

    def generate(self, gateway, protocol="chat", **kwargs):
        return asyncio.run(gateway.generate("test-secret-never-real", "mock-model", protocol,
                                            kwargs.pop("messages", [{"role": "user", "content": "hi"}]), **kwargs))

    def chat_events(self, usage=True):
        items = [event({"choices": [{"index": 0, "delta": {"role": "assistant"}}]}),
                 event({"choices": [{"delta": {"content": "你"}}]}),
                 event({"choices": [{"delta": {"content": "好"}, "finish_reason": "stop"}]})]
        if usage:
            items.append(event({"choices": [], "usage": {"prompt_tokens": 4, "completion_tokens": 2}}))
        return items + [event("[DONE]")]

    def test_chat_incremental_utf8_metrics(self):
        data = b"".join(self.chat_events()).replace(b"\n", b"\r\n")
        gateway, stream = self.gateway([data[i:i + 7] for i in range(0, len(data), 7)])
        result = self.generate(gateway)
        self.assertEqual(result["text"], "你好")
        self.assertEqual(result["metrics"]["output_tokens"], 2)
        self.assertLessEqual(result["metrics"]["first_event_ms"], result["metrics"]["first_text_ms"])
        self.assertAlmostEqual(result["metrics"]["tokens_per_second"], 2000 / result["metrics"]["total_ms"])
        self.assertTrue(stream.closed)
        self.assertEqual(self.requests[0].url.path, "/v1/chat/completions")

    def test_usage_missing_stays_null(self):
        gateway, _ = self.gateway(self.chat_events(False))
        metrics = self.generate(gateway)["metrics"]
        self.assertIsNone(metrics["input_tokens"])
        self.assertIsNone(metrics["output_tokens"])
        self.assertIsNone(metrics["tokens_per_second"])

    def test_responses_success(self):
        gateway, _ = self.gateway([
            event({"type": "response.created", "response": {"id": "r1"}}),
            event({"type": "response.output_text.delta", "delta": "hello "}),
            event({"type": "response.output_text.delta", "delta": "world"}),
            event({"type": "response.completed", "response": {"status": "completed", "usage": {"input_tokens": 9, "output_tokens": 2}, "output": [
                {"type": "message", "content": [{"type": "output_text", "text": "hello world"}]}]}}),
        ])
        result = self.generate(gateway, "responses")
        self.assertEqual(result["text"], "hello world")
        self.assertEqual(result["metrics"]["input_tokens"], 9)
        self.assertEqual(result["finish_reason"], "stop")

    def test_messages_success(self):
        gateway, _ = self.gateway([
            event({"type": "message_start", "message": {"usage": {"input_tokens": 8, "output_tokens": 0}}}),
            event({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
            event({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "hello"}}),
            event({"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 1}}),
            event({"type": "message_stop"}),
        ])
        result = self.generate(gateway, "messages")
        self.assertEqual(result["text"], "hello")
        self.assertEqual(result["metrics"]["output_tokens"], 1)
        self.assertEqual(result["finish_reason"], "end_turn")
        self.assertEqual(self.requests[0].headers["x-api-key"], "test-secret-never-real")
        self.assertNotIn("authorization", self.requests[0].headers)

    def test_tools_all_protocols(self):
        streams = {
            "chat": [event({"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call1", "function": {"name": "calculate_total", "arguments": "{\"x\":"}}]}}]}),
                     event({"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "2}"}}]}, "finish_reason": "tool_calls"}]}), event("[DONE]")],
            "responses": [event({"type": "response.output_item.added", "output_index": 0, "item": {"type": "function_call", "id": "fc1", "call_id": "call1", "name": "calculate_total", "arguments": ""}}),
                          event({"type": "response.function_call_arguments.delta", "output_index": 0, "delta": "{\"x\":2}"}),
                          event({"type": "response.completed", "response": {"output": [{"type": "function_call", "call_id": "call1", "name": "calculate_total", "arguments": "{\"x\":2}"}]}})],
            "messages": [event({"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "call1", "name": "calculate_total", "input": {}}}),
                         event({"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": "{\"x\":2}"}}),
                         event({"type": "message_delta", "delta": {"stop_reason": "tool_use"}}), event({"type": "message_stop"})],
        }
        for protocol, chunks in streams.items():
            with self.subTest(protocol=protocol):
                gateway, _ = self.gateway(chunks)
                result = self.generate(gateway, protocol)
                self.assertEqual(result["tool_calls"], [{"id": "call1", "name": "calculate_total", "arguments": {"x": 2}}])
                self.assertIsNone(result["metrics"]["first_text_ms"])

    def test_tool_history_and_png_conversion(self):
        png = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\nmock").decode()
        messages = [{"role": "system", "content": "system rule"},
                    {"role": "user", "content": [{"type": "text", "text": "look"}, {"type": "image_url", "image_url": {"url": png}}]},
                    {"role": "assistant", "content": None, "tool_calls": [{"id": "call1", "type": "function", "function": {"name": "calculate_total", "arguments": "{\"x\":2}"}}]},
                    {"role": "tool", "tool_call_id": "call1", "content": "{\"total\":2}"}]
        tool = {"type": "function", "function": {"name": "calculate_total", "parameters": {"type": "object"}}}
        for protocol in ("chat", "responses", "messages"):
            payload = api._build_payload("m", protocol, messages, 128, [tool], False)
            if protocol == "messages":
                self.assertEqual(payload["system"], "system rule")
                self.assertEqual(payload["messages"][0]["content"][1]["source"]["media_type"], "image/png")
                self.assertEqual(payload["messages"][-2]["content"][0]["input"], {"x": 2})
                self.assertEqual(payload["messages"][-1]["content"][0]["tool_use_id"], "call1")
            elif protocol == "responses":
                self.assertEqual(payload["input"][-1]["type"], "function_call_output")
                self.assertEqual(payload["input"][-2]["call_id"], "call1")
            else:
                self.assertEqual(payload["messages"][-1]["tool_call_id"], "call1")
                self.assertEqual(payload["messages"][-2]["tool_calls"][0]["function"]["arguments"], '{"x":2}')

    def test_json_modes_are_explicit(self):
        messages = [{"role": "user", "content": "JSON please"}]
        self.assertEqual(api._build_payload("m", "chat", messages, 10, None, True)["response_format"], {"type": "json_object"})
        self.assertEqual(api._build_payload("m", "responses", messages, 10, None, True)["text"]["format"], {"type": "json_object"})
        gateway, _ = self.gateway()
        with self.assertRaises(api.GatewayError) as context:
            self.generate(gateway, "messages", json_mode=True)
        self.assertEqual(context.exception.kind, "unsupported")
        self.assertFalse(self.requests)

    def test_invalid_endpoints_and_remote_images(self):
        for url in ("http://public.example.com", "file:///tmp/private", "http://127.0.0.1:8080@evil.test", "http://169.254.169.254", "http://127.0.0.1:8080?x=1"):
            with self.assertRaises(ValueError):
                api.Gateway(url)
        gateway, _ = self.gateway()
        with self.assertRaises(api.GatewayError):
            self.generate(gateway, messages=[{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "https://example.com/a.png"}}]}])
        self.assertFalse(self.requests)

    def test_prefix_and_optional_v1_are_preserved(self):
        gateway, _ = self.gateway(self.chat_events())
        gateway.base_url = api.normalize_base_url("https://models.example.com/proxy/v1")
        self.generate(gateway)
        self.assertEqual(self.requests[0].url.path, "/proxy/v1/chat/completions")
        self.assertEqual(self.requests[0].url.host, "models.example.com")

    def test_client_security_options(self):
        with patch.object(api.httpx, "AsyncClient") as client:
            api.Gateway("http://sub2api:8080")._client()
            self.assertIs(client.call_args.kwargs["follow_redirects"], False)
            self.assertIs(client.call_args.kwargs["trust_env"], False)
            self.assertEqual(client.call_args.kwargs["timeout"].read, 30)

    def test_http_errors_never_reflect_key_and_do_not_probe(self):
        for status, code, kind in [(400, "invalid_request_error", "upstream"), (400, "unsupported_parameter", "unsupported"),
                                   (401, "invalid_api_key", "auth"), (429, "rate_limit_error", "rate_limit"), (503, "service_error", "upstream"),
                                   (302, "redirect", "upstream")]:
            gateway, _ = self.gateway(status=status, body={"error": {"code": code, "message": "test-secret-never-real reflected upstream"}})
            with self.assertRaises(api.GatewayError) as context:
                self.generate(gateway)
            self.assertEqual(context.exception.kind, kind)
            self.assertNotIn("test-secret", str(context.exception))  # 本次用的密钥被遮挡
            self.assertIn("reflected upstream", context.exception.detail)
            self.assertIn(f"HTTP {status}", context.exception.detail)
            self.assertEqual(len(self.requests), 1)

    def test_only_explicit_unsupported_features_are_na(self):
        self.assertEqual(api._error_kind(400, {"error": {"code": "unsupported_value", "message": "Bad numeric value"}}), "upstream")
        self.assertEqual(api._error_kind(400, {"error": {"code": "model_not_found", "message": "Unknown model"}}), "upstream")
        for message in ("This model does not support images.", "JSON mode is not supported by this model.", "Unsupported tool calling"):
            self.assertEqual(api._error_kind(400, {"error": {"message": message}}), "unsupported")

    def test_service_errors_all_protocols(self):
        for protocol in ("chat", "responses", "messages"):
            gateway, _ = self.gateway([event({"type": "error", "error": {"type": "overloaded_error", "message": "secret"}})])
            with self.assertRaises(api.GatewayError) as context:
                self.generate(gateway, protocol)
            self.assertEqual(context.exception.kind, "upstream")
            # 上游原始报错要保留，便于排查
            self.assertIn("secret", context.exception.detail)
            self.assertIn("上游返回", str(context.exception))

    def test_disconnect_all_protocols_partial(self):
        events = {"chat": {"choices": [{"delta": {"content": "partial"}}]},
                  "responses": {"type": "response.output_text.delta", "delta": "partial"},
                  "messages": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "partial"}}}
        for protocol, data in events.items():
            gateway, stream = self.gateway([event(data)])
            with self.assertRaises(api.GatewayError) as context:
                self.generate(gateway, protocol)
            self.assertEqual(context.exception.kind, "invalid_response")
            self.assertTrue(context.exception.partial)
            self.assertIsNotNone(context.exception.metrics["first_text_ms"])
            self.assertTrue(stream.closed)

    def test_stream_failure_retry_requires_explicit_transient_error(self):
        for code, retryable in (("unsupported_value", False), ("invalid_request_error", False),
                                ("unspecified", False), ("overloaded_error", True),
                                ("rate_limit_exceeded", True), ("server_error", True)):
            error = {"code": code, "message": "unavailable test-secret-never-real"}
            for message in ({"type": "error", "error": error},
                            {"type": "response.failed", "response": {"error": error}}):
                gateway, _ = self.gateway([event(message)])
                with self.assertRaises(api.GatewayError) as caught:
                    self.generate(gateway, "responses")
                self.assertEqual(caught.exception.retryable, retryable, code)
                self.assertNotIn("test-secret-never-real", caught.exception.detail)
                self.assertIn("unavailable", caught.exception.detail)
                self.assertNotIn("502", caught.exception.detail)

    def test_disconnect_after_usage_or_finish_is_not_replayable(self):
        for protocol, message, reason in (
            ("chat", {"choices": [{"delta": {}, "finish_reason": "length"}],
                      "usage": {"completion_tokens": 8192}}, "length"),
            ("messages", {"type": "message_delta", "delta": {"stop_reason": "max_tokens"},
                          "usage": {"output_tokens": 8192}}, "max_tokens"),
            ("chat", {"choices": [{"delta": {}, "finish_reason": "stop"}]}, None),
            ("chat", {"choices": [], "usage": {"completion_tokens": 42}}, None),
        ):
            for failure in (None, httpx.RemoteProtocolError("lost final frame")):
                gateway, _ = self.gateway([event(message)], exception=failure)
                if reason:
                    output = self.generate(gateway, protocol)
                    self.assertEqual(output["finish_reason"], reason)
                    self.assertEqual(output["metrics"]["output_tokens"], 8192)
                else:
                    with self.assertRaises(api.GatewayError) as caught:
                        self.generate(gateway, protocol)
                    self.assertTrue(caught.exception.partial)

    def test_native_refusal_wins_over_normal_stop_and_matching_prefix(self):
        prefix = event({"type": "response.output_text.delta", "delta": "42"})
        completed = event({"type": "response.completed", "response": {}})
        for protocol, events in (
            ("chat", [event({"choices": [{"delta": {"content": "42"}}]}),
                      event({"choices": [{"delta": {"refusal": "declined"}, "finish_reason": "stop"}]}),
                      event("[DONE]")]),
            ("responses", [prefix, event({"type": "response.refusal.delta", "delta": "declined"}), completed]),
            ("responses", [prefix, event({"type": "response.completed", "response": {"output": [
                {"type": "message", "content": [{"type": "refusal", "refusal": "declined"}]}]}})]),
        ):
            gateway, _ = self.gateway(events)
            response = self.generate(gateway, protocol)
            self.assertEqual(response["finish_reason"], "refusal")
            self.assertEqual(response["tool_calls"], [])

    def test_network_timeout_and_cancellation(self):
        for exc, kind in ((httpx.RemoteProtocolError("key reflected"), "network"), (httpx.ReadTimeout("key reflected"), "timeout")):
            gateway, _ = self.gateway(self.chat_events()[:2], exception=exc)
            with self.assertRaises(api.GatewayError) as context:
                self.generate(gateway)
            self.assertEqual(context.exception.kind, kind)
            self.assertTrue(context.exception.partial)
        for protocol in ("chat", "responses", "messages"):
            gateway, stream = self.gateway(exception=asyncio.CancelledError())
            with self.assertRaises(asyncio.CancelledError):
                self.generate(gateway, protocol)
            self.assertTrue(stream.closed)

    def test_total_timeout(self):
        class HangingStream(Stream):
            async def __aiter__(self):
                yield b": heartbeat\n\n"
                await asyncio.Event().wait()
        gateway, _ = self.gateway()
        gateway._client = lambda: httpx.AsyncClient(base_url=gateway.base_url, transport=httpx.MockTransport(
            lambda req: httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=HangingStream([]))))
        with patch.object(api, "TOTAL_TIMEOUT", 0.01), self.assertRaises(api.GatewayError) as context:
            self.generate(gateway)
        self.assertEqual(context.exception.kind, "timeout")

    def test_limits_and_malformed_sse(self):
        gateway, _ = self.gateway(self.chat_events())
        with patch.object(api, "MAX_TEXT_BYTES", 2), self.assertRaises(api.GatewayError):
            self.generate(gateway)
        gateway, _ = self.gateway([b"data: " + b"x" * 100])
        with patch.object(api, "MAX_RESPONSE_BYTES", 20), self.assertRaises(api.GatewayError):
            self.generate(gateway)
        for raw in (event("not json"), event("[DONE]"), b"data: \xff\n\n", event({"choices": None})):
            gateway, _ = self.gateway([raw])
            with self.assertRaises(api.GatewayError):
                self.generate(gateway)

    def test_sse_cr_bom_comments_and_event_name(self):
        wire = b"\xef\xbb\xbf: keepalive\r\r" + b"".join(self.chat_events()).replace(b"\n", b"\r")
        gateway, _ = self.gateway([wire[i:i + 1] for i in range(len(wire))])
        self.assertEqual(self.generate(gateway)["text"], "你好")
        gateway, _ = self.gateway([event({"error": {"type": "authentication_error", "message": "reflected key"}}, "error")])
        with self.assertRaises(api.GatewayError) as context:
            self.generate(gateway, "messages")
        self.assertEqual(context.exception.kind, "auth")
        self.assertFalse(context.exception.retryable)

    def test_messages_provisional_output_usage_is_not_final(self):
        gateway, _ = self.gateway([
            event({"type": "message_start", "message": {"usage": {"input_tokens": 8, "output_tokens": 1}}}),
            event({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "many tokens here"}}),
            event({"type": "message_delta", "delta": {"stop_reason": "end_turn"}}),
            event({"type": "message_stop"}),
        ])
        result = self.generate(gateway, "messages")
        self.assertEqual(result["metrics"]["input_tokens"], 8)
        self.assertIsNone(result["metrics"]["output_tokens"])
        self.assertIsNone(result["metrics"]["tokens_per_second"])

    def test_responses_terminal_snapshot_and_incomplete(self):
        gateway, _ = self.gateway([
            event({"type": "response.output_text.delta", "delta": "42"}),
            event({"type": "response.completed", "response": {"output": [{"type": "message", "content": [{"type": "output_text", "text": "420"}]}]}}),
        ])
        self.assertEqual(self.generate(gateway, "responses")["text"], "420")
        gateway, _ = self.gateway([
            event({"type": "response.output_text.done", "text": "42"}),
            event({"type": "response.incomplete", "response": {"incomplete_details": {"reason": "max_output_tokens"}}}),
        ])
        result = self.generate(gateway, "responses")
        self.assertEqual(result["text"], "42")
        self.assertEqual(result["finish_reason"], "length")
        self.assertEqual(result["finish_detail"], "max_output_tokens")
        gateway, _ = self.gateway([
            event({"type": "response.incomplete", "response": {"incomplete_details": {"reason": "content_filter"},
                   "usage": {"output_tokens": 2}}}),
        ])
        filtered = self.generate(gateway, "responses")
        self.assertEqual(filtered["finish_reason"], "content_filter")
        self.assertEqual(filtered["metrics"]["output_tokens"], 2)
        gateway, _ = self.gateway([event({"type": "response.failed", "response": {"error": {"code": "server_error", "message": "key"}}})])
        with self.assertRaises(api.GatewayError) as context:
            self.generate(gateway, "responses")
        self.assertEqual(context.exception.kind, "upstream")

    def test_partial_tool_termination_does_not_need_call_id(self):
        gateway, _ = self.gateway([
            event({"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "{"}}]}}]}),
            event({"choices": [{"delta": {}, "finish_reason": "length"}], "usage": {"completion_tokens": 8192}}),
            event("[DONE]"),
        ])
        output = self.generate(gateway)
        self.assertEqual(output["finish_reason"], "length")
        self.assertEqual(output["tool_calls"], [])
        self.assertEqual(output["metrics"]["output_tokens"], 8192)
        gateway, _ = self.gateway([
            event({"type": "message_start", "message": {}}),
            event({"type": "content_block_delta", "delta": {"type":"text_delta", "text":"42"}}),
            event({"type": "message_delta", "delta": {"stop_reason": "refusal"}}),
            event({"type": "message_stop"}),
        ])
        self.assertEqual(self.generate(gateway, "messages")["finish_reason"], "refusal")

    def test_tool_history_accepts_gateway_normalized_calls(self):
        messages = [{"role": "assistant", "content": "Using a tool", "tool_calls": [
            {"id": "call1", "name": "calculate_total", "arguments": {"prices": [1], "quantities": [1], "discount_percent": 0}}]},
            {"role": "tool", "tool_call_id": "call1", "content": '{"total":1}'}]
        payload = api._build_payload("m", "responses", messages, 128, None, False)
        self.assertEqual(payload["input"][0], {"role": "assistant", "content": "Using a tool"})
        self.assertEqual(payload["input"][1]["type"], "function_call")
        self.assertEqual(payload["input"][2]["call_id"], "call1")

    def test_models_strips_metadata_and_bounds_list(self):
        gateway, _ = self.gateway(body={"data": [{"id": "a", "owner": "ignored"}]})
        self.assertEqual(asyncio.run(gateway.models("test-key")), [{"id": "a"}])
        self.assertEqual(self.requests[0].url.path, "/v1/models")
        gateway, _ = self.gateway(body={"data": [{"id": "a"}, {"id": "b"}]})
        with patch.object(api, "MAX_MODELS", 1), self.assertRaises(api.GatewayError):
            asyncio.run(gateway.models("test-key"))
        gateway, _ = self.gateway(body={"data": []})
        with patch.object(api, "MAX_MODELS_BYTES", 2), self.assertRaises(api.GatewayError):
            asyncio.run(gateway.models("test-key"))


if __name__ == "__main__":
    unittest.main()
