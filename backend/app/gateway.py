"""Explicit streaming protocols for a user-configured model endpoint."""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import re
import time
from typing import Any

import httpx

from .effort import MESSAGES_EFFORTS
from .endpoints import normalize_base_url

MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_TEXT_BYTES = 1024 * 1024
MAX_MODELS_BYTES = 1024 * 1024
MAX_MODELS = 1000
TOTAL_TIMEOUT = 180.0
READ_TIMEOUT = 30.0
#: Upper bound for per-question limits (artwork questions on high reasoning effort can take tens of minutes).
MAX_TIMEOUT = 7200.0
_KINDS = {"unsupported", "auth", "network", "rate_limit", "upstream", "invalid_response", "timeout"}
_SAFE_MESSAGES = {
    "unsupported": "所选接口明确不支持该协议或功能。",
    "auth": "模型服务拒绝鉴权，请核对地址、密钥和权限。",
    "network": "无法连接配置的模型服务。",
    "rate_limit": "模型服务触发了请求限流。",
    "upstream": "模型服务报告请求或服务错误。",
    "invalid_response": "模型服务返回了无效或不完整的响应。",
    "timeout": "模型服务请求超过允许时限。"
}


def _empty_metrics() -> dict:
    return dict(first_event_ms=None, first_text_ms=None, total_ms=0.0,
                input_tokens=None, output_tokens=None, tokens_per_second=None)


MAX_DETAIL_CHARS = 1500
# 常见密钥形态；上游把密钥原样写进报错时一并遮掉（调用方还会把本次用的密钥整串替换掉）
_SECRET_RE = re.compile(r"(?:sk|ak|rk|pk)-[A-Za-z0-9_\-]{12,}|Bearer\s+[A-Za-z0-9._\-]{12,}|AKIA[0-9A-Z]{16}")


def _clean_detail(text: Any) -> str | None:
    """上游原始报错，做长度限制和密钥遮挡后用于排查；按纯文本展示，不执行。"""
    if text is None:
        return None
    if not isinstance(text, str):
        try:
            text = json.dumps(text, ensure_ascii=False)
        except (TypeError, ValueError):
            text = str(text)
    text = "".join(c if c in "\n\t" or ord(c) >= 32 else " " for c in text).strip()
    if not text:
        return None
    text = _SECRET_RE.sub("[已隐藏密钥]", text)
    return text if len(text) <= MAX_DETAIL_CHARS else text[:MAX_DETAIL_CHARS] + " …（已截断）"


class GatewayError(Exception):
    """kind 是本地分类，message 是本地写的说明；detail 是上游返回的原始报错（已遮挡密钥），便于排查。"""

    def __init__(self, kind: str, message: str | None = None, retryable: bool = False,
                 partial: bool = False, metrics: dict | None = None, diagnostic: dict | None = None,
                 detail: Any = None):
        self.kind = kind if kind in _KINDS else "upstream"
        self.diagnostic = dict(diagnostic) if isinstance(diagnostic, dict) else None
        self.message = _SAFE_MESSAGES[self.kind]
        self.detail = _clean_detail(detail)
        self.retryable = bool(retryable)
        self.partial = bool(partial)
        self.metrics = dict(metrics) if metrics is not None else _empty_metrics()
        super().__init__(self.message)

    def hide(self, secret: str | None) -> "GatewayError":
        if secret and self.detail:
            self.detail = self.detail.replace(secret, "[已隐藏密钥]")
        return self

    def __str__(self) -> str:
        return self.message + (f"\n上游返回：{self.detail}" if self.detail else "")


def _loads(value: str | bytes) -> Any:
    def invalid_constant(_: str):
        raise ValueError("Non-finite JSON")
    return json.loads(value, parse_constant=invalid_constant)


def _error_kind(status: int | None, data: Any) -> str:
    if status in (401, 403):
        return "auth"
    if status == 429:
        return "rate_limit"
    error = data.get("error", data) if isinstance(data, dict) else {}
    if isinstance(error, dict):
        codes = {error.get("type"), error.get("code")} if all(
            isinstance(error.get(k), (str, type(None))) for k in ("type", "code")
        ) else set()
        if codes & {"authentication_error", "permission_error", "invalid_api_key"}:
            return "auth"
        if codes & {"rate_limit_error", "rate_limit_exceeded"}:
            return "rate_limit"
        if codes & {"unsupported_feature", "unsupported_protocol", "unsupported_parameter", "not_supported_error"}:
            return "unsupported"
        message = error.get("message", "")
        # A generic 400, unsupported VALUE, model-not-found, bad schema or bad
        # input is NOT N/A. Only explicit feature/protocol rejection qualifies.
        feature = (r"(?:stream(?:ing)?|tools?|tool calling|vision|images?|response[ _-]format|"
                   r"json(?:[ _-](?:mode|object))?|chat completions|responses api|messages api)")
        if isinstance(message, str) and (
            re.search(r"\b" + feature + r"\b.{0,60}\b(?:is |are )?not supported\b", message.lower())
            or re.search(r"\b(?:does not support|doesn't support|unsupported)\s+(?:the\s+)?" + feature + r"\b", message.lower())
        ):
            return "unsupported"
    return "upstream"


def _remote_detail(status: int | None, data: Any, raw: bytes | None = None) -> str:
    error = data.get("error", data) if isinstance(data, dict) else None
    if isinstance(error, dict) and isinstance(error.get("message"), str):
        extra = [f"{k}={error[k]}" for k in ("type", "code", "param") if isinstance(error.get(k), (str, int)) and error.get(k) != ""]
        text = error["message"] + (f"（{', '.join(extra)}）" if extra else "")
    elif isinstance(error, str):
        text = error
    elif data is not None:
        text = json.dumps(data, ensure_ascii=False)[:MAX_DETAIL_CHARS * 2]
    elif raw:
        text = raw[:MAX_DETAIL_CHARS * 4].decode("utf-8", errors="replace")
    else:
        text = "（响应体为空）"
    return f"HTTP {status} · {text}" if status is not None else text


def _raise_remote(status: int | None, data: Any, raw: bytes | None = None) -> None:
    # SSE 的 error 事件不是 HTTP 502。未知或参数错误不能自动重发。
    kind = _error_kind(status, data)
    transient = status is not None and status >= 500
    if status is None and isinstance(data, dict):
        error = data.get("error", data)
        codes = (error.get("type"), error.get("code")) if isinstance(error, dict) else ()
        transient = any(code in ("overloaded_error", "server_error", "service_unavailable") for code in codes)
    raise GatewayError(kind, retryable=kind == "rate_limit" or (kind == "upstream" and transient),
                       diagnostic=_diagnose(status, data), detail=_remote_detail(status, data, raw))

_EFFORT_RE = re.compile(r"[a-z][a-z_]{0,15}\Z")


def _diagnose(status: int | None, data: Any) -> dict | None:
    """Structured facts about an "unsupported parameter value" rejection (e.g. reasoning.effort).

    Only allowlisted short tokens are kept here; the full upstream text is carried separately in
    GatewayError.detail (keys hidden). Returns None for any other error.
    """
    error = data.get("error", data) if isinstance(data, dict) else None
    if not isinstance(error, dict):
        return None
    message = error.get("message")
    if not isinstance(message, str) or len(message) > 4000:
        return None
    q = "['\"\u2018\u2019\u201c\u201d]"  # straight or curly quotes
    found = re.search(r"unsupported value:?\s*" + q + r"([a-z][a-z_]{0,15})" + q, message, re.IGNORECASE) \
        or re.search(q + r"([a-z][a-z_]{0,15})" + q + r"\s+is not supported", message, re.IGNORECASE)
    if not found:
        return None
    supported = []
    tail = re.search(r"supported values are:?(.{0,400})", message, re.IGNORECASE | re.DOTALL)
    if tail:
        supported = [v.lower() for v in re.findall(q + r"([a-z][a-z_]{0,15})" + q, tail.group(1), re.IGNORECASE)][:16]
    param = error.get("param")
    return {"http_status": status if type(status) is int else None,
            "param": param if isinstance(param, str) and re.fullmatch(r"[a-z_.]{1,40}", param) else None,
            "rejected_value": found.group(1).lower(), "supported_values": supported}



def _validate_png(url: Any) -> str:
    if not isinstance(url, str) or not url.startswith("data:image/png;base64,"):
        raise GatewayError("unsupported")
    encoded = url.split(",", 1)[1]
    if len(encoded) > 4 * 1024 * 1024:
        raise GatewayError("invalid_response")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise GatewayError("invalid_response") from None
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise GatewayError("invalid_response")
    return encoded


def _parts(content: Any, protocol: str) -> list[dict]:
    if content is None:
        return []
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    if not isinstance(content, list):
        raise GatewayError("invalid_response")
    result = []
    for part in content:
        if not isinstance(part, dict):
            raise GatewayError("invalid_response")
        if part.get("type") == "text" and isinstance(part.get("text"), str):
            result.append({"type": "input_text" if protocol == "responses" else "text", "text": part["text"]})
        elif part.get("type") == "image_url" and isinstance(part.get("image_url"), dict):
            url = part["image_url"].get("url")
            encoded = _validate_png(url)
            if protocol == "messages":
                result.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": encoded}})
            elif protocol == "responses":
                result.append({"type": "input_image", "image_url": url})
            else:
                result.append({"type": "image_url", "image_url": {"url": url}})
        else:
            raise GatewayError("unsupported")
    return result


def _tool_calls(message: dict) -> list[dict]:
    calls = message.get("tool_calls") or []
    if not isinstance(calls, list):
        raise GatewayError("invalid_response")
    normalized = []
    for call in calls:
        if not isinstance(call, dict):
            raise GatewayError("invalid_response")
        function = call.get("function", call)
        if not isinstance(function, dict) or not isinstance(function.get("name"), str) or not isinstance(call.get("id"), str):
            raise GatewayError("invalid_response")
        arguments = function.get("arguments", {})
        if not isinstance(arguments, (dict, str)):
            raise GatewayError("invalid_response")
        normalized.append({"id": call["id"], "name": function["name"], "arguments": arguments})
    return normalized


def _build_payload(model: str, protocol: str, messages: list[dict], max_tokens: int,
                   tools: list | None, json_mode: bool, reasoning_effort: str | None = None) -> dict:
    if protocol not in {"chat", "responses", "messages"}:
        raise GatewayError("unsupported")
    if reasoning_effort is not None:
        # OpenAI 协议用 reasoning_effort / reasoning.effort；Anthropic Messages 用 output_config.effort（仅低到最高五档）。
        if not isinstance(reasoning_effort, str) or not _EFFORT_RE.match(reasoning_effort):
            raise GatewayError("invalid_response")
        if protocol == "messages" and reasoning_effort not in MESSAGES_EFFORTS:
            raise GatewayError("unsupported")
    # max_tokens=None omits the output limit (tokenizer probes, like upstream Dubias); Messages always needs one.
    if not isinstance(model, str) or not model or len(model) > 512 or (max_tokens is None and protocol == "messages") \
            or (max_tokens is not None and (type(max_tokens) is not int or not 1 <= max_tokens <= 32768)):
        raise GatewayError("invalid_response")
    if not isinstance(messages, list) or not 1 <= len(messages) <= 256:
        raise GatewayError("invalid_response")
    # Messages has no portable JSON-object request parameter. Never silently fake it.
    if protocol == "messages" and json_mode:
        raise GatewayError("unsupported")
    payload: dict = {"model": model, "stream": True}
    converted: list[dict] = []
    system: list[str] = []
    for message in messages:
        if not isinstance(message, dict) or message.get("role") not in {"system", "user", "assistant", "tool"}:
            raise GatewayError("invalid_response")
        role = message["role"]
        parts = _parts(message.get("content"), protocol)
        calls = _tool_calls(message)
        if role != "assistant" and calls:
            raise GatewayError("invalid_response")
        if role == "tool":
            call_id = message.get("tool_call_id")
            if not isinstance(call_id, str) or not call_id or any(p["type"] not in {"text", "input_text"} for p in parts):
                raise GatewayError("invalid_response")
            text = "\n".join(p["text"] for p in parts)
            if protocol == "messages":
                converted.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": call_id, "content": text}]})
            elif protocol == "responses":
                converted.append({"type": "function_call_output", "call_id": call_id, "output": text})
            else:
                converted.append({"role": "tool", "tool_call_id": call_id, "content": text})
            continue
        if protocol == "messages" and role == "system":
            if any(p["type"] != "text" for p in parts):
                raise GatewayError("unsupported")
            system.extend(p["text"] for p in parts)
            continue
        if protocol == "responses":
            if role == "assistant":
                if any(p["type"] != "input_text" for p in parts):
                    raise GatewayError("unsupported")
                if parts:
                    # Easy input messages accept assistant text directly; output_text
                    # blocks belong to full response output items, not input blocks.
                    converted.append({"role": role, "content": "\n".join(p["text"] for p in parts)})
            elif parts:
                converted.append({"role": role, "content": parts})
            for call in calls:
                converted.append({"type": "function_call", "call_id": call["id"], "name": call["name"],
                                  "arguments": call["arguments"] if isinstance(call["arguments"], str) else json.dumps(call["arguments"])})
        elif protocol == "messages":
            for call in calls:
                try:
                    arguments = _loads(call["arguments"]) if isinstance(call["arguments"], str) else call["arguments"]
                except ValueError:
                    raise GatewayError("invalid_response") from None
                if not isinstance(arguments, dict):
                    raise GatewayError("invalid_response")
                parts.append({"type": "tool_use", "id": call["id"], "name": call["name"], "input": arguments})
            converted.append({"role": role, "content": parts})
        else:
            item: dict = {"role": role, "content": parts or None}
            if calls:
                item["tool_calls"] = [{"id": c["id"], "type": "function", "function": {
                    "name": c["name"], "arguments": c["arguments"] if isinstance(c["arguments"], str) else json.dumps(c["arguments"])
                }} for c in calls]
            converted.append(item)
    if reasoning_effort is not None:
        if protocol == "responses":
            payload["reasoning"] = {"effort": reasoning_effort}
        elif protocol == "messages":
            payload["output_config"] = {"effort": reasoning_effort}
        else:
            payload["reasoning_effort"] = reasoning_effort
    if protocol == "responses":
        payload.update(input=converted)
        if max_tokens is not None:
            payload["max_output_tokens"] = max_tokens
        if json_mode:
            payload["text"] = {"format": {"type": "json_object"}}
    else:
        payload.update(messages=converted)
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if protocol == "chat":
            payload["stream_options"] = {"include_usage": True}
            if json_mode:
                payload["response_format"] = {"type": "json_object"}
        elif system:
            payload["system"] = "\n\n".join(system)
    if tools:
        if not isinstance(tools, list) or len(tools) > 16:
            raise GatewayError("invalid_response")
        target_tools = []
        for tool in tools:
            f = tool.get("function") if isinstance(tool, dict) else None
            if not isinstance(f, dict) or not isinstance(f.get("name"), str) or not isinstance(f.get("parameters"), dict):
                raise GatewayError("invalid_response")
            if protocol == "messages":
                target_tools.append({"name": f["name"], "description": f.get("description", ""), "input_schema": f["parameters"]})
            elif protocol == "responses":
                target_tools.append({"type": "function", "name": f["name"], "description": f.get("description", ""), "parameters": f["parameters"]})
            else:
                target_tools.append({"type": "function", "function": f})
        payload["tools"] = target_tools
    return payload


class _StreamState:
    def __init__(self, start: float):
        self.start = start
        self.metrics = _empty_metrics()
        self.text: list[str] = []
        self.text_bytes = 0
        self.calls: dict[Any, dict] = {}
        self.response_text_keys: set[tuple] = set()
        self.finish: str | None = None
        self.finish_detail: str | None = None
        self.done = False
        self.seen = False
        self.refused = False

    @property
    def non_success(self):
        return self.refused or self.finish in (
            "length", "max_tokens", "max_output_tokens", "refusal", "content_filter", "incomplete",
        )

    def elapsed(self) -> float:
        return (time.perf_counter() - self.start) * 1000

    def add_text(self, text: Any):
        if not isinstance(text, str):
            raise GatewayError("invalid_response")
        if not text:
            return
        self.text_bytes += len(text.encode("utf-8"))
        if self.text_bytes > MAX_TEXT_BYTES:
            raise GatewayError("invalid_response")
        if self.metrics["first_text_ms"] is None:
            self.metrics["first_text_ms"] = self.elapsed()
        self.text.append(text)

    def usage(self, usage: Any):
        if not isinstance(usage, dict):
            return
        for target, aliases in (("input_tokens", ("input_tokens", "prompt_tokens")),
                                ("output_tokens", ("output_tokens", "completion_tokens"))):
            for alias in aliases:
                value = usage.get(alias)
                if type(value) is int and 0 <= value <= 10**12:
                    self.metrics[target] = value
                    break
        for key in ("output_tokens_details", "completion_tokens_details"):
            details = usage.get(key)
            reasoning = details.get("reasoning_tokens") if isinstance(details, dict) else None
            total = self.metrics.get("output_tokens")
            if type(reasoning) is int and total is not None and 0 <= reasoning <= total:
                self.metrics["reasoning_tokens"] = reasoning
                break
        # Messages reports cache writes/reads outside input_tokens; the tokenizer probe adds them back.
        for name in ("cache_creation_input_tokens", "cache_read_input_tokens"):
            value = usage.get(name)
            if type(value) is int and 0 <= value <= 10**12:
                self.metrics[name] = value

    def call(self, index: Any) -> dict:
        if index not in self.calls:
            if len(self.calls) >= 64:
                raise GatewayError("invalid_response")
            self.calls[index] = {"id": "", "name": "", "arguments": ""}
        return self.calls[index]

    def response_item(self, index: Any, item: dict, final: bool = False):
        if item.get("type") == "message" and any(p.get("type") == "refusal" for p in item.get("content", [])):
            self.refused = True
        if item.get("type") == "function_call":
            c = self.call(index)
            c["id"] = item.get("call_id") or c["id"]
            c["name"] = item.get("name") or c["name"]
            if final or item.get("arguments"):
                c["arguments"] = item.get("arguments", c["arguments"])

    def event(self, protocol: str, event: str, raw: str):
        if self.metrics["first_event_ms"] is None:
            self.metrics["first_event_ms"] = self.elapsed()
        if raw.strip() == "[DONE]":
            if protocol == "chat" and self.seen and self.finish is not None:
                self.done = True
                return
            raise GatewayError("invalid_response")
        try:
            data = _loads(raw)
        except (ValueError, RecursionError):
            raise GatewayError("invalid_response") from None
        if not isinstance(data, dict):
            raise GatewayError("invalid_response")
        kind = data.get("type", event)
        if "error" in data or kind in {"error", "response.failed"}:
            failed = data.get("response", data)
            if isinstance(failed, dict):
                self.usage(failed.get("usage"))
            _raise_remote(None, failed)
        self.seen = True
        if protocol == "chat":
            self.usage(data.get("usage"))
            choices = data.get("choices", [])
            if not isinstance(choices, list):
                raise GatewayError("invalid_response")
            for choice in choices:
                if choice.get("index", 0) != 0:
                    continue
                delta = choice.get("delta", {})
                if delta.get("refusal"):
                    self.refused = True
                if delta.get("content") is not None:
                    self.add_text(delta["content"])
                for fragment in delta.get("tool_calls") or []:
                    c = self.call(fragment.get("index", 0))
                    if fragment.get("id"):
                        c["id"] += fragment["id"]
                    function = fragment.get("function", {})
                    c["name"] += function.get("name", "")
                    c["arguments"] += function.get("arguments", "")
                if choice.get("finish_reason") is not None:
                    self.finish = choice["finish_reason"]
        elif protocol == "responses":
            index = data.get("output_index", 0)
            if kind in ("response.refusal.delta", "response.refusal.done"):
                self.refused = True
            elif kind == "response.output_text.delta":
                self.response_text_keys.add((index, data.get("content_index", 0)))
                self.add_text(data.get("delta", ""))
            elif kind == "response.output_text.done":
                key = (index, data.get("content_index", 0))
                if key not in self.response_text_keys:
                    self.add_text(data.get("text", ""))
                    self.response_text_keys.add(key)
            elif kind in {"response.output_item.added", "response.output_item.done"}:
                self.response_item(index, data.get("item", {}), kind.endswith("done"))
            elif kind == "response.function_call_arguments.delta":
                self.call(index)["arguments"] += data.get("delta", "")
            elif kind == "response.function_call_arguments.done":
                self.call(index)["arguments"] = data.get("arguments", "")
            elif kind in {"response.completed", "response.incomplete"}:
                response = data.get("response", {})
                self.usage(response.get("usage"))
                if response.get("error"):
                    _raise_remote(None, response)
                for i, item in enumerate(response.get("output", [])):
                    self.response_item(i, item, True)
                final_text = []
                for item in response.get("output", []):
                    if item.get("type") == "message":
                        for part in item.get("content", []):
                            if part.get("type") == "output_text":
                                final_text.append(part.get("text", ""))
                if final_text:
                    # The terminal snapshot is authoritative, never return only a
                    # matching prefix if an adapter omitted one of the text deltas.
                    self.text = []
                    self.text_bytes = 0
                    for text in final_text:
                        self.add_text(text)
                if kind == "response.incomplete":
                    reason = (response.get("incomplete_details") or {}).get("reason")
                    if reason not in ("max_output_tokens", "content_filter"):
                        raise GatewayError("invalid_response")
                    self.finish = "length" if reason == "max_output_tokens" else "content_filter"
                    self.finish_detail = reason
                else:
                    self.finish = "tool_calls" if self.calls else "stop"
                self.done = True
        else:
            if kind == "message_start":
                usage = data.get("message", {}).get("usage")
                if isinstance(usage, dict):
                    # The start event's output count is provisional, not final usage.
                    self.usage({key: usage.get(key) for key in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")})
            elif kind == "content_block_start":
                block = data.get("content_block", {})
                if block.get("type") == "text":
                    self.add_text(block.get("text", ""))
                elif block.get("type") == "tool_use":
                    c = self.call(data.get("index", 0))
                    initial = block.get("input", {})
                    if not isinstance(initial, dict):
                        raise GatewayError("invalid_response")
                    c.update(id=block.get("id", ""), name=block.get("name", ""), arguments=initial)
            elif kind == "content_block_delta":
                delta = data.get("delta", {})
                if delta.get("type") == "text_delta":
                    self.add_text(delta.get("text", ""))
                elif delta.get("type") == "input_json_delta":
                    c = self.call(data.get("index", 0))
                    if c["arguments"] == {}:
                        c["arguments"] = ""
                    if not isinstance(c["arguments"], str):
                        raise GatewayError("invalid_response")
                    c["arguments"] += delta.get("partial_json", "")
            elif kind == "message_delta":
                self.usage(data.get("usage"))
                self.finish = data.get("delta", {}).get("stop_reason") or self.finish
            elif kind == "message_stop":
                if self.finish is None:
                    raise GatewayError("invalid_response")
                self.done = True

    def result(self) -> dict:
        self.metrics["total_ms"] = self.elapsed()
        tokens = self.metrics["output_tokens"]
        # Provider-reported output tokens / whole request time: end-to-end throughput.
        # Never infer tokens from characters or SSE chunk count.
        if tokens is not None and self.metrics["total_ms"] > 0:
            self.metrics["tokens_per_second"] = tokens * 1000 / self.metrics["total_ms"]
        calls = []
        # 上游已明确终止时工具描述可能只剩部分参数，不再尝试组装或执行。
        if self.refused and self.finish not in ("length", "max_tokens", "max_output_tokens", "content_filter"):
            self.finish = "refusal"
        for call in (() if self.non_success else self.calls.values()):
            if not isinstance(call["id"], str) or not call["id"] or not isinstance(call["name"], str) or not call["name"]:
                raise GatewayError("invalid_response")
            arguments = call["arguments"]
            if isinstance(arguments, str):
                try:
                    parsed = _loads(arguments)
                    if isinstance(parsed, dict):
                        arguments = parsed
                except (ValueError, RecursionError):
                    pass  # Preserve malformed arguments; the tool executor rejects them.
            if not isinstance(arguments, (str, dict)):
                raise GatewayError("invalid_response")
            calls.append({"id": call["id"], "name": call["name"], "arguments": arguments})
        if self.finish is not None and not isinstance(self.finish, str):
            raise GatewayError("invalid_response")
        result = {"text": "".join(self.text), "tool_calls": calls, "metrics": dict(self.metrics), "finish_reason": self.finish}
        if self.finish_detail:
            result["finish_detail"] = self.finish_detail
        return result


class Gateway:
    def __init__(self, base_url: str):
        self.base_url = normalize_base_url(base_url)

    def _client(self, read: float = READ_TIMEOUT) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, follow_redirects=False, trust_env=False,
                                 timeout=httpx.Timeout(connect=10.0, read=read, write=30.0, pool=10.0))

    @staticmethod
    def _headers(key: str, protocol: str = "chat") -> dict:
        if not isinstance(key, str) or not key or len(key) > 8192 or any(ord(c) < 33 or ord(c) > 126 for c in key):
            raise GatewayError("auth")
        if protocol == "messages":
            return {"x-api-key": key, "anthropic-version": "2023-06-01", "accept": "text/event-stream", "accept-encoding": "identity"}
        return {"authorization": "Bearer " + key, "accept": "text/event-stream", "accept-encoding": "identity"}

    @staticmethod
    async def _read_limited(response: httpx.Response, limit: int) -> bytes:
        # Do not let a compressed response allocate an unbounded decoded chunk.
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise GatewayError("invalid_response")
        chunks = []
        size = 0
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > limit:
                raise GatewayError("invalid_response")
            chunks.append(chunk)
        return b"".join(chunks)

    async def models(self, key: str) -> list[dict]:
        try:
            async with asyncio.timeout(TOTAL_TIMEOUT), self._client() as client:
                async with client.stream("GET", "/v1/models", headers=self._headers(key)) as response:
                    body = await self._read_limited(response, MAX_MODELS_BYTES)
                    try:
                        data = _loads(body)
                    except (ValueError, UnicodeError, RecursionError):
                        data = None
                    if response.status_code != 200:
                        _raise_remote(response.status_code, data, body)
                    if not isinstance(data, dict) or not isinstance(data.get("data"), list) or len(data["data"]) > MAX_MODELS:
                        raise GatewayError("invalid_response", detail="模型列表不是 {\"data\": [...]} 格式：" + body[:800].decode("utf-8", errors="replace"))
                    result = []
                    for item in data["data"]:
                        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not 1 <= len(item["id"]) <= 512:
                            raise GatewayError("invalid_response")
                        if any(ord(c) < 32 for c in item["id"]):
                            raise GatewayError("invalid_response")
                        result.append({"id": item["id"]})
                    return result
        except GatewayError as exc:
            raise exc.hide(key) from None
        except (httpx.TimeoutException, TimeoutError) as exc:
            raise GatewayError("timeout", retryable=True, detail=f"{type(exc).__name__} {exc}".strip()).hide(key) from None
        except httpx.RequestError as exc:
            raise GatewayError("network", retryable=True, detail=f"{type(exc).__name__}: {exc}").hide(key) from None

    async def generate(self, key: str, model: str, protocol: str, messages: list[dict],
                       max_tokens: int | None = 1024, tools: list | None = None, json_mode: bool = False,
                       timeout: float | None = None, reasoning_effort: str | None = None) -> dict:
        """``timeout``: whole-request limit in seconds for slow artwork questions (default TOTAL_TIMEOUT).
        A long limit also allows long silent gaps, since reasoning models may stream nothing while thinking."""
        state = _StreamState(time.perf_counter())
        try:
            if timeout is not None and (isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 1 <= timeout <= MAX_TIMEOUT):
                raise GatewayError("invalid_response")
            total = TOTAL_TIMEOUT if timeout is None else float(timeout)
            payload = _build_payload(model, protocol, messages, max_tokens, tools, json_mode, reasoning_effort)
            path = {"chat": "/v1/chat/completions", "responses": "/v1/responses", "messages": "/v1/messages"}[protocol]
            client = self._client() if timeout is None else self._client(read=total)
            async with asyncio.timeout(total), client:
                async with client.stream("POST", path, headers=self._headers(key, protocol), json=payload) as response:
                    if response.status_code != 200:
                        body = await self._read_limited(response, MAX_RESPONSE_BYTES)
                        try:
                            data = _loads(body)
                        except (ValueError, UnicodeError, RecursionError):
                            data = None
                        _raise_remote(response.status_code, data, body)
                    content_type = response.headers.get("content-type", "")
                    if (content_type.split(";", 1)[0].strip().lower() != "text/event-stream"
                            or response.headers.get("content-encoding", "identity").lower() != "identity"):
                        try:
                            preview = (await self._read_limited(response, 65536))[:1000].decode("utf-8", errors="replace")
                        except GatewayError:
                            preview = ""
                        raise GatewayError("invalid_response", detail=f"返回的不是流式响应（Content-Type: {content_type or '无'}）" + (f"：{preview}" if preview else ""))
                    size = 0
                    buffer = b""
                    event = ""
                    lines: list[str] = []
                    skip_lf = False
                    first_line = True
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > MAX_RESPONSE_BYTES:
                            raise GatewayError("invalid_response")
                        if not chunk:
                            continue
                        if skip_lf:
                            if chunk.startswith(b"\n"):
                                chunk = chunk[1:]
                            skip_lf = False
                        buffer += chunk
                        # CR is already a full line ending; suppress its optional LF
                        # even when the two bytes arrive in separate network chunks.
                        while True:
                            match = re.search(b"[\r\n]", buffer)
                            if match is None:
                                break
                            end = match.start()
                            skip_lf = buffer[end:] == b"\r"
                            width = 2 if buffer[end:end + 2] == b"\r\n" else 1
                            line = buffer[:end].decode("utf-8", errors="strict")
                            buffer = buffer[end + width:]
                            if first_line:
                                line = line.removeprefix("\ufeff")
                                first_line = False
                            if not line:
                                if lines:
                                    state.event(protocol, event, "\n".join(lines))
                                    lines = []
                                    if state.done:
                                        return state.result()
                                event = ""
                                continue
                            if line.startswith(":"):
                                continue
                            field, _, value = line.partition(":")
                            if value.startswith(" "):
                                value = value[1:]
                            if field == "data":
                                lines.append(value)
                            elif field == "event":
                                event = value
                    # 丢失结束帧不能当作完整成功；明确终止则保留失败信号和用量。
                    if state.non_success:
                        return state.result()
                    raise GatewayError("invalid_response", detail="连接已结束，但没有收到协议规定的结束事件（流被中断或格式不完整）")
        except (httpx.TimeoutException, TimeoutError) as exc:
            error = GatewayError("timeout", retryable=True, detail=f"{type(exc).__name__} {exc}".strip())
        except httpx.RequestError as exc:
            error = GatewayError("network", retryable=True, detail=f"{type(exc).__name__}: {exc}")
        except GatewayError as exc:
            error = exc
        except (ValueError, TypeError, KeyError, AttributeError, UnicodeError, RecursionError):
            error = GatewayError("invalid_response")
        # CancelledError inherits BaseException and intentionally propagates unchanged.
        if state.non_success and error.kind in ("timeout", "network"):
            return state.result()
        error.hide(key)
        state.metrics["total_ms"] = state.elapsed()
        error.metrics = dict(state.metrics)
        error.partial = bool(state.text or state.calls or state.refused or state.finish is not None or any(
            state.metrics.get(k) is not None for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        ))
        raise error from None
