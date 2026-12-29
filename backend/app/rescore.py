"""离线重新判分：只读取报告快照，不取得题目、不访问网关。"""
from __future__ import annotations

import copy

from .scoring import SCORING_VERSION, score_case
from .storage import utcnow
from .outcomes import is_blocked, is_truncated

RESCORABLE_SCORERS = {"json", "json_set", "number", "text_exact", "final_number"}
SKIP_STATUSES = {"error", "truncated", "cancelled", "unsupported"}


def _assessment(item):
    snapshot = item.get("case_snapshot")
    if not isinstance(snapshot, dict):
        return None, "缺少报告内题目快照"
    scorer = snapshot.get("scorer")
    if scorer not in RESCORABLE_SCORERS:
        return None, "人工、指纹、测速、裁判、作品或专用检测不重判"
    if item.get("module") in {"fingerprint", "speed"}:
        return None, "指纹与测速只保留原观测结果"
    if is_blocked(item) or is_truncated(item):
        return None, "上游拦截、拒答或截断，不能离线重判"
    if item.get("status") in SKIP_STATUSES:
        return None, "请求错误、输出截断、取消或不支持的项目保持原状态"
    if item.get("score_source") == "human":
        return None, "人工评分保持原结果"
    reason = str(item.get("reason") or "")
    if any(text in reason for text in ("输出上限", "截断", "工具调用", "工具闭环")):
        return None, "截断或工具闭环失败不是评分规则结果，保持原状态"
    if "expected" not in snapshot:
        return None, "题目快照缺少参考答案"
    graded = score_case(snapshot, {"text": item.get("answer") or ""})
    return {key: graded.get(key) for key in ("status", "score", "max_score", "reason")}, None


def _changed(item, graded):
    return any(item.get(key) != graded.get(key) for key in ("status", "score", "reason"))


def rescore_preview(run):
    items, eligible, skipped, changed = [], 0, 0, 0
    for item in run.get("results") or []:
        graded, skip_reason = _assessment(item)
        if graded is None:
            action = "skip"
            skipped += 1
        else:
            action = "rescore"
            eligible += 1
            changed += int(_changed(item, graded))
        entry = {
            "id": item.get("id"), "title": item.get("title"), "model": item.get("model"),
            "action": action, "old_status": item.get("status"), "old_score": item.get("score"),
        }
        if graded is None:
            entry["reason"] = skip_reason
        else:
            entry.update(new_status=graded["status"], new_score=graded["score"], new_reason=graded["reason"], changed=_changed(item, graded))
        items.append(entry)
    return {"scoring_version": SCORING_VERSION, "eligible": eligible, "skipped": skipped, "changed": changed, "items": items}


def apply_rescore(run, source="user", now=None):
    document = copy.deepcopy(run)
    at = now or utcnow()
    changed_ids, eligible, skipped = [], 0, 0
    for item in document.get("results") or []:
        graded, _ = _assessment(item)
        if graded is None:
            skipped += 1
            # 跳过项保留原规则版本（旧报告没有逐项版本时取重判前的报告版本），
            # 避免导出把从未按新规则评过的项目也标成新版本。
            if not item.get("scoring_version"):
                item["scoring_version"] = run.get("scoring_version") or "rules-v1"
            continue
        eligible += 1
        previous = {
            "status": item.get("status"), "score": item.get("score"), "reason": item.get("reason"),
            "scoring_version": item.get("scoring_version") or run.get("scoring_version"),
        }
        changed = _changed(item, graded)
        if changed:
            changed_ids.append(item.get("id"))
        item.update(graded)
        item["scoring_version"] = SCORING_VERSION
        item["score_source"] = "offline_rescore"
        audit = {
            "at": at, "source": source, "scoring_version": SCORING_VERSION,
            "previous": previous,
            "current": {"status": item.get("status"), "score": item.get("score"), "reason": item.get("reason"), "scoring_version": SCORING_VERSION},
        }
        item.setdefault("rescore_history", []).append(audit)
        item["last_rescore"] = {"at": at, "source": source, "scoring_version": SCORING_VERSION, "previous": previous}
    summary = {"at": at, "source": source, "scoring_version": SCORING_VERSION, "eligible": eligible, "skipped": skipped, "changed": len(changed_ids), "changed_ids": changed_ids}
    document["scoring_version"] = SCORING_VERSION
    document["rescored_at"] = at
    document.setdefault("rescore_history", []).append(summary)
    return document, summary
