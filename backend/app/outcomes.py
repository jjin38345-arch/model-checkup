"""只接受协议明确的预算终止信号；旧记录只作展示解释，永不重写。"""

LIMITS = (8192, 16384, 32768)
PELICAN = "svg.pelican"
LEGACY_LIMIT = "回答达到输出上限，不能按完整答案判分"


def is_truncated(response):
    reason = response.get("finish_reason")
    return reason in ("length", "max_tokens", "max_output_tokens") or (
        reason == "incomplete" and response.get("finish_detail") == "max_output_tokens"
    )


def is_blocked(response):
    return response.get("finish_reason") in ("content_filter", "incomplete", "refusal")


def finish_fields(response):
    return {key: response[key][:100] for key in ("finish_reason", "finish_detail")
            if isinstance(response.get(key), str)}


def annotate(item):
    status = item.get("status")
    if (status == "failed" and not item.get("finish_reason") and item.get("reason") == LEGACY_LIMIT
            and item.get("module") not in ("fingerprint", "speed") and item.get("case_id") != "compatibility.degrade"
            and item.get("score_source") != "human"):
        status = "truncated"
    return {**item, "display_status": status}


def history_outcome(item):
    """历史状态用于筛选和待办；作品本身仍是人工评审类，0 分也是已评。"""
    status = item.get("display_status") or item.get("status")
    score = item.get("score")
    if status == "review" and type(score) in (float, int) and 0 <= score <= 100:
        return "reviewed"
    return status or "unknown"
