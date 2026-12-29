"""统一预算与可比性：计划只依赖输入和版本，不取随机指纹挑战或水印内容。"""
import hashlib
import json
import re

from vendor.dubias.tokenizer import PROBE_OUTPUT_TOKENS
from .fingerprint import MAX_TOKENS, DUBIAS_MAX_TOKENS, TOKENIZER_MAX_REQUESTS
from .outcomes import PELICAN, LIMITS
from .scoring import SCORING_VERSION


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def output_cap(case, config):
    if case["id"] == PELICAN:
        return config.case_output_limits.get(PELICAN, LIMITS[0])
    return max(case.get("min_output_tokens", 0), min(config.max_output_tokens, case.get("max_output_tokens", config.max_output_tokens)))


def case_digest(case):
    # 修改其他题、显示标题或水印值不应影响本题的可比性。
    return digest({k: case.get(k) for k in (
        "id", "module", "messages", "expected", "scorer", "tools", "json_mode", "watermark",
        "asset_sha256", "manual", "requires_vision", "requires_tools",
    )})


def connection_view(storage, profile):
    """与确认页面共享的公开字段。版本依赖随机凭据世代，不从密钥或密文派生。"""
    if not profile:
        return None
    public = {k: profile.get(k) for k in ("id", "name", "base_url", "protocol", "masked")}
    generation = storage.meta("credential_version:" + profile["id"])
    public["connection_version"] = digest([profile["id"], profile["base_url"], profile["protocol"], generation])
    return public


def skip_json_mode(case, protocol):
    # Messages 不提供兼容的 JSON 对象开关；这道题在本地记为不适用。
    return protocol == "messages" and bool(case.get("json_mode"))


def estimate(config, cases, engine, protocol=None, jobs=None):
    """算实际组合，不用补测涉及的模型数与题目数做笛卡尔积。"""
    has_fingerprint = any(c["module"] == "fingerprint" for c in cases)
    mode = engine.mode() if has_fingerprint else {}
    counts = {}
    for model, cid, _ in jobs or [(m, c["id"], n) for m in config.models for c in cases for n in range(config.repeats)]:
        counts.setdefault(cid, []).append(model)
    requests = worst_requests = estimated_input = base_output = worst_output = 0
    limits = {}
    for case in cases:
        cid = case["id"]
        models = counts.get(cid, [])
        if case.get("scorer") == "effort_probe" and protocol is not None:
            pattern = (case.get("expected") or {}).get("models", "")
            models = [m for m in models if protocol != "messages" and pattern and re.search(pattern, m, re.I)]
        n = 0 if skip_json_mode(case, protocol) else len(models)
        cap = output_cap(case, config)
        estimated_input += n * case.get("estimated_input_tokens", 0)
        if case["module"] == "fingerprint":
            engines = ["dubias", "modeltrace"] if mode["engine"] == "both" else [mode["engine"]]
            caps = [min(config.max_output_tokens, MAX_TOKENS if e == "modeltrace" else DUBIAS_MAX_TOKENS) for e in engines]
            limits[cid] = max(caps)
            requests += n * engine.base_requests_per_case()
            worst_requests += n * engine.requests_per_case()
            base_output += n * sum(caps) * 3
            worst_output += n * sum(caps) * 6
            if mode["tokenizer_probe"] and protocol == "messages":
                base_output += n * TOKENIZER_MAX_REQUESTS * PROBE_OUTPUT_TOKENS
                worst_output += n * TOKENIZER_MAX_REQUESTS * PROBE_OUTPUT_TOKENS * 2
            continue
        limits[cid] = cap
        chain = 3 if case.get("tools") else 1
        judge = int(bool(config.judge and case["module"] == "svg" and case.get("manual") and case.get("scorer") != "html_anim"))
        requests += n * (chain + judge)
        worst_requests += n * 2 * (chain + judge)
        tokens = n * (chain * cap + judge * min(config.max_output_tokens, 1024))
        base_output += tokens
        worst_output += tokens * 2
    if worst_requests > 240:
        raise ValueError("单轮最多 240 次预计请求，请减少模型、题目或重复次数")
    warnings = ["所选连接会向其配置的模型服务发起请求并产生费用；停止请求不保证停止上游计费。", "没有可靠价格表，不估造美元金额；输出上限不包括接口未披露的额外开销。", "请求规模为逻辑请求数；普通请求和裁判瞬时失败时最多自动重发一次（工具流程最多 3 次逻辑请求、每次最多重发一次），失败请求仍可能计费，所有尝试都会记录。指纹挑战不自动重发。"]
    if any(skip_json_mode(c, protocol) for c in cases):
        warnings.append("Messages 不支持显式 JSON 模式；对应题目记为不适用，不发送请求。")
    if config.judge:
        warnings.append("已启用额外模型裁判：静态 SVG 作品与对应题面会发送给所选裁判，裁判消耗单独记录；HTML 动画不发送给裁判，始终人工评审。")
    if any(c["module"] == "fingerprint" for c in cases):
        mode = engine.mode()
        warnings.append("指纹包含长整数挑战；过低的输出上限可能导致有效样本不足，无法归因。" if mode["engine"] != "both"
                        else "指纹同时运行 Dubias 和 ModelTrace，两组挑战分别评分；各自最多 6 次实际请求。")
        warnings.append("每个指纹引擎先请求 3 条挑战；有效样本少于 3 条时才逐条补采，最多 6 次实际请求。低置信度不会触发补采，双引擎最多 12 次请求。实际用量见请求记录。")
        if mode["tokenizer_probe"]:
            warnings.append("已开启分词器探测：通常约 12 次逻辑请求；按最多 22 次探测、每次至多一次重发，预估最多 44 次实际请求。结果只作参考。")
    slow = [c for c in cases if c.get("timeout_seconds")]
    if slow:
        warnings.append("、".join(f"{c['title']}最长等 {c['timeout_seconds'] // 60} 分钟" for c in slow)
                        + "：作品类题目生成很慢（高推理强度可能要几十分钟），期间会一直显示进行中；超时后不自动重发。")
    if any(c["module"] == "context" for c in cases):
        warnings.append("长上下文长度是估算，不同分词器的实际 token 数量不同。")
    if mode.get("tokenizer_probe") and protocol != "messages":
        worst_output = None
        warnings.append("分词器探测不设置输出上限，无法给出全部请求的 token 上限。")
    if PELICAN in limits:
        warnings.append(f"鹈鹕动画每次最多输出 {limits[PELICAN]:,} tokens。推理也可能占用输出额度；服务商不支持时请手动调低，不会自动重发截断的回答。")
    return {"requests": requests, "worst_requests": worst_requests, "case_limits": limits,
            "max_output_tokens": base_output, "worst_output_tokens": worst_output,
            "estimated_input_tokens": None if has_fingerprint else estimated_input, "warnings": warnings}


def sign_preview(preview, config, cases, connections, snapshot=None, source_revision=None):
    # 仅返回修订指纹，不把连接内部材料、答案或指纹挑战发给客户端。
    snapshot = snapshot or {}
    material = [config.model_dump(mode="json", exclude={"watermark_code"}), cases, connections,
                SCORING_VERSION, preview, source_revision,
                {k: snapshot.get(k) for k in ("id", "engine", "tokenizer_probe", "version")} ]
    return {**preview, "revision": digest(material)}
