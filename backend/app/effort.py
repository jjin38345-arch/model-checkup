"""推理档位（reasoning effort）的取值与按模型支持表。

数据来源：OpenRouter 公开模型 API 的 reasoning.supported_efforts（2026-12-18 快照），
以及 OpenAI/Anthropic SDK 的官方类型字面量。只作为界面提示：上游仍可能拒绝，
此时现有的 GatewayError 诊断会读出 supported_values 并显示。
"""
from __future__ import annotations

# 官方通用取值（OpenAI ReasoningEffort）；Anthropic Messages 只接受 low/medium/high/xhigh/max
EFFORT_LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
EFFORT_LABELS = {"none": "不思考", "minimal": "极低", "low": "低", "medium": "中", "high": "高", "xhigh": "很高", "max": "最高"}
MESSAGES_EFFORTS = ("low", "medium", "high", "xhigh", "max")

# 模型 id -> OpenRouter 记录的 supported_efforts；内联以随程序/源码包分发，不依赖外部文件。
SUPPORTED_EFFORTS: dict[str, list[str]] = {
    "claude-sonnet-4.6": [
        "max",
        "high",
        "medium",
        "low",
        "none"
    ],
    "claude-sonnet-5": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low",
        "none"
    ],
    "claude-opus-4.6": [
        "max",
        "high",
        "medium",
        "low",
        "none"
    ],
    "claude-opus-4.7": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low",
        "none"
    ],
    "claude-opus-4.8": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low",
        "none"
    ],
    "claude-opus-5": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low",
        "none"
    ],
    "claude-fable-5.1": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "claude-fable-5": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "gemini-3.1-pro-preview": [
        "high",
        "medium",
        "low"
    ],
    "gemini-3.5-flash": [
        "high",
        "medium",
        "low",
        "minimal"
    ],
    "gemini-3.6-flash": [
        "high",
        "medium",
        "low",
        "minimal"
    ],
    "gemini-3.7-flash": [
        "high",
        "medium",
        "low"
    ],
    "gemini-3.8-flash": [
        "high",
        "medium",
        "low"
    ],
    "grok-4.5": [
        "high",
        "medium",
        "low"
    ],
    "grok-4.6": [
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "glm-5.2": [
        "xhigh",
        "high",
        "none"
    ],
    "glm-5.3": [
        "max",
        "high",
        "low"
    ],
    "qwen3.8-max-0902": [
        "xhigh",
        "high",
        "medium",
        "low",
        "minimal"
    ],
    "qwen3.8-27b": [
        "xhigh",
        "medium",
        "low",
        "none"
    ],
    "kimi-k3": [
        "max",
        "high",
        "low",
        "none"
    ],
    "muse-spark-1.2": [
        "xhigh",
        "high",
        "medium",
        "low",
        "minimal"
    ],
    "muse-spark-1.3": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low",
        "minimal"
    ],
    "grok-4.7": [
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "claude-opus-5.5": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "gpt-6-luna": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low",
        "none"
    ],
    "glm-5.3-flashx": [
        "max",
        "high",
        "low"
    ],
    "glm-5.3-flash": [
        "max",
        "high",
        "low"
    ],
    "deepseek-v4.1-flash": [
        "max",
        "high",
        "low",
        "none"
    ],
    "deepseek-v4-flash": [
        "xhigh",
        "high",
        "none"
    ],
    "deepseek-v4-pro-0813": [
        "max",
        "high",
        "low",
        "none"
    ],
    "deepseek-v4-pro": [
        "xhigh",
        "high",
        "none"
    ],
    "deepseek-v4-flash-0731": [
        "max",
        "high",
        "low",
        "none"
    ],
    "gpt-6-sol": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low",
        "none"
    ],
    "claude-sonnet-5.5": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "gpt-6-astra": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "gpt-5.4": [
        "xhigh",
        "high",
        "medium",
        "low",
        "none"
    ],
    "gpt-5.5": [
        "xhigh",
        "high",
        "medium",
        "low",
        "none"
    ],
    "gpt-5.6-sol": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low",
        "none"
    ],
    "gpt-5.6-terra": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low",
        "none"
    ],
    "gpt-5.6-luna": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low",
        "none"
    ],
    "seed-2.0-mini": [
        "high",
        "medium",
        "low",
        "minimal",
        "none"
    ],
    "seed-2.0-lite": [
        "high",
        "medium",
        "low",
        "minimal",
        "none"
    ],
    "claude-haiku-5.5": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low",
        "none"
    ],
    "muse-wonder": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low",
        "minimal"
    ],
    "deepseek-v4.1-flash-1017": [
        "max",
        "high",
        "low",
        "none"
    ],
    "kimi-k3.1-pro": [
        "max",
        "high",
        "low",
        "none"
    ],
    "gemini-3.5-flash-lite": [
        "high",
        "medium",
        "low",
        "minimal"
    ],
    "minimax-m3.1-flash": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "gpt-6.1-terra": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low",
        "none"
    ],
    "muse-ember": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low",
        "minimal"
    ],
    "claude-fable-5.2": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "gemini-4-carbon": [
        "high",
        "medium",
        "low"
    ],
    "gemini-4-argon": [
        "high",
        "medium",
        "low"
    ],
    "gemini-4-hydrogen": [
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "gpt-6.2-sol": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "gpt-6.2-astra": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "gemini-4-neon": [
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "hy4": [
        "high",
        "low",
        "none"
    ],
    "glm-5.4": [
        "max",
        "high",
        "low"
    ],
    "qwen4-max": [
        "xhigh",
        "high",
        "low",
        "none"
    ],
    "step-5": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "minimax-m4": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "qwen4-35b-a3b": [
        "xhigh",
        "high",
        "low",
        "none"
    ],
    "muse-ember-1.1": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low",
        "minimal"
    ],
    "gpt-6.3-astra": [
        "max",
        "xhigh",
        "high",
        "medium",
        "low"
    ],
    "deepseek-v4.1-flash-1214": [
        "max",
        "high",
        "low",
        "none"
    ]
}


def levels_for(model: str) -> list[str]:
    """该模型在参考数据里的支持档位；未知返回空列表（前端给通用档位并提示）。"""
    name = (model or "").strip().lower()
    if name in SUPPORTED_EFFORTS:
        return list(SUPPORTED_EFFORTS[name])
    base = name.split("/")[-1].split(":")[0]
    if base in SUPPORTED_EFFORTS:
        return list(SUPPORTED_EFFORTS[base])
    return []


def all_levels() -> dict:
    return {"levels": list(EFFORT_LEVELS), "labels": dict(EFFORT_LABELS), "messages": list(MESSAGES_EFFORTS), "models": SUPPORTED_EFFORTS}
