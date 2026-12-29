"""报告的可重建投影与在途日志。事务和连接锁由 Storage 持有。"""
import json
import sqlite3

from .outcomes import annotate, history_outcome


# runs.revision 只随完整文档更新。逐题递增小表的 revision，不让 SQLite 重写大行。
# 在途日志直接依附 runs，而非可重建索引；恢复或重建摘要不能级联丢失答案。
SCHEMA = """
    DROP INDEX IF EXISTS runs_status_created_idx;
    CREATE TABLE IF NOT EXISTS run_summaries (
        id TEXT PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
        ordinal INTEGER NOT NULL, status TEXT, created_at TEXT, models TEXT NOT NULL,
        total INTEGER NOT NULL, completed INTEGER NOT NULL, profile_id TEXT, profile_name TEXT,
        protocol TEXT, fingerprint_version TEXT, header TEXT NOT NULL,
        base_revision INTEGER NOT NULL, revision INTEGER NOT NULL, item_count INTEGER NOT NULL
    );
    CREATE INDEX IF NOT EXISTS run_recent ON run_summaries(ordinal DESC);
    CREATE INDEX IF NOT EXISTS run_chronology ON run_summaries(created_at DESC, ordinal DESC);
    CREATE INDEX IF NOT EXISTS run_by_status ON run_summaries(status, created_at DESC, ordinal DESC);
    CREATE TABLE IF NOT EXISTS run_result_summaries (
        run_id TEXT NOT NULL REFERENCES run_summaries(id) ON DELETE CASCADE,
        model TEXT NOT NULL, case_id TEXT NOT NULL, repeat INTEGER NOT NULL,
        position INTEGER NOT NULL, revision INTEGER NOT NULL, display_status TEXT,
        summary TEXT NOT NULL, retry_errors TEXT,
        PRIMARY KEY (run_id, model, case_id, repeat)
    );
    CREATE INDEX IF NOT EXISTS run_by_case ON run_result_summaries(run_id, case_id, display_status);
    CREATE INDEX IF NOT EXISTS run_by_outcome ON run_result_summaries(run_id, display_status);
    CREATE INDEX IF NOT EXISTS run_changes ON run_result_summaries(run_id, revision);
    CREATE TABLE IF NOT EXISTS run_pending (
        run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        model TEXT NOT NULL, case_id TEXT NOT NULL, repeat INTEGER NOT NULL,
        position INTEGER NOT NULL, revision INTEGER NOT NULL, payload TEXT NOT NULL,
        PRIMARY KEY (run_id, model, case_id, repeat)
    );
    CREATE INDEX IF NOT EXISTS pending_order ON run_pending(run_id, position);
"""


def _encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _pick(data, fields):
    return {key: data[key] for key in fields if key in data}


def _fingerprint(data):
    """仅保留概览、样本诊断和多轮投票所需内容，不复制挑战原文和采样序列。"""
    compact = _pick(data, (
        "engine", "version", "built_at", "verdict", "decision", "name", "id", "family", "score",
        "probability", "ranking_score", "reference_models", "used_outputs", "reason", "score_note",
        "reject_reason", "unknown_weight", "rival_dominance_ratio", "unknown_dominance_ratio",
        "code_commit", "data_commit",
    ))
    for key in ("dubias", "modeltrace"):
        if isinstance(data.get(key), dict):
            compact[key] = _fingerprint(data[key])
    if isinstance(data.get("candidates"), list):
        compact["candidates"] = [
            _pick(c, ("id", "name", "family", "score", "probability", "engine_weight", "within_library_weight"))
            for c in data["candidates"][:5] if isinstance(c, dict)
        ]
    if isinstance(data.get("diagnostics"), list):
        compact["diagnostics"] = [
            _pick(d, ("index", "name", "parsed_numbers", "minimum_numbers", "expected_count", "accepted", "reason"))
            for d in data["diagnostics"] if isinstance(d, dict)
        ]
    tokenizer = data.get("tokenizer")
    if isinstance(tokenizer, dict):
        probe = _pick(tokenizer, ("verdict", "confidence", "unknown", "requests", "answered", "baseline_drift", "error"))
        class_fields = ("id", "series", "lab", "exact", "related", "matched", "compared", "note")
        classes = tokenizer.get("classes")
        if isinstance(classes, list):
            probe["classes"] = [_pick(c, class_fields) for c in classes[:5] if isinstance(c, dict)]
        if isinstance(tokenizer.get("top"), dict):
            probe["top"] = _pick(tokenizer["top"], class_fields)
        if isinstance(tokenizer.get("claim"), dict):
            probe["claim"] = _pick(tokenizer["claim"], (
                "expected", "expected_series", "vendor", "first_party", "probability", "status",
            ))
        if isinstance(tokenizer.get("bank"), dict):
            probe["bank"] = _pick(tokenizer["bank"], ("generated_at", "classes", "probes"))
        compact["tokenizer"] = probe
    return compact


def _summary(item):
    # 用白名单，避免未来新增的正文/题图/审计字段意外进入订阅响应。
    summary = _pick(annotate(item), (
        "id", "model", "case_id", "repeat", "title", "module", "status", "display_status", "reason",
        "score", "max_score", "score_source", "scoring_version", "protocol", "reasoning_effort",
        "finish_reason", "finish_detail", "timeout_seconds", "watermark_code", "watermark_text_found", "output_limit",
    ))
    metrics = item["metrics"] if isinstance(item.get("metrics"), dict) else {}
    summary.update(
        has_html=bool(item.get("artifact_html")), has_svg=bool(item.get("artifact_svg")),
        metrics={k: v for k, v in metrics.items() if v is None or isinstance(v, (int, float))},
    )
    if item.get("case_hash"):
        summary["case_hash"] = item["case_hash"]
    if isinstance(item.get("fingerprint"), dict):
        summary["fingerprint"] = _fingerprint(item["fingerprint"])
    if isinstance(item.get("judge"), dict):
        summary["judge"] = _pick(item["judge"], ("model", "score", "error", "rubric_version"))
    return summary


def _slot(item):
    return item.get("model") or "", item.get("case_id") or "", item.get("repeat") or 1


def _index_item(db, run_id, slot, position, revision, item):
    summary = _summary(item)
    # 补测只需要之前的错误理由，不应为取它打开整个旧报告。该列不进入摘要响应。
    errors = list(item.get("previous_errors") or [])
    if item.get("status") == "error":
        errors.append(item.get("reason") or "请求失败")
    db.execute(
        """INSERT OR REPLACE INTO run_result_summaries
           (run_id,model,case_id,repeat,position,revision,display_status,summary,retry_errors)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (run_id, *slot, position, revision, history_outcome(summary), _encode(summary),
         _encode(errors[-5:]) if errors else None),
    )


def _index_document(db, document, base_revision, revision):
    run_id = document["id"]
    items = document.get("results") or []
    omit = {"results", "retry_history", "rescore_history", "case_snapshot", "case_snapshots", "reviews",
            "attempts", "answer", "artifact_html", "artifact_svg", "endpoint", "connection_versions",
            "retry_progress"}
    header = {k: v for k, v in document.items() if k not in omit}
    if isinstance(document.get("retry_history"), list):
        header["retry_history"] = [
            _pick(entry, ("at", "items", "protocol")) for entry in document["retry_history"] if isinstance(entry, dict)
        ]
    config = document["config"] if isinstance(document.get("config"), dict) else {}
    db.execute("DELETE FROM run_summaries WHERE id=?", (run_id,))
    db.execute(
        """INSERT INTO run_summaries
           (id,ordinal,status,created_at,models,total,completed,profile_id,profile_name,protocol,
            fingerprint_version,header,base_revision,revision,item_count)
           SELECT id,rowid,?,?,?,?,?,?,?,?,?,?,?,?,? FROM runs WHERE id=?""",
        (document.get("status"), document.get("created_at"), _encode(document.get("models") or []),
         document.get("total") or 0, document.get("completed", len(items)) or 0, config.get("profile_id"),
         document.get("profile_name"), document.get("protocol"), document.get("fingerprint_version"),
         _encode(header), base_revision, revision, len(items), run_id),
    )
    seen = set()
    for position, item in enumerate(items):
        slot = _slot(item)
        if slot in seen:
            # 极早期报告可能没有轮次或题号。保留每项原值，额外的索引键只在内部使用。
            slot = (*slot[:2], -position - 1)
        seen.add(slot)
        _index_item(db, run_id, slot, position, revision, item)


def _overlay(db, document, *, saving=False):
    """暂存按第一次返回的顺序嵌回原报告；同一题补测保留原位置。"""
    pending = db.execute(
        "SELECT position,payload FROM run_pending WHERE run_id=? ORDER BY position", (document["id"],)
    )
    results = None
    for row in pending:
        if results is None:
            results = list(document.get("results") or [])
        position = row["position"]
        item = json.loads(row["payload"])
        if position == len(results):
            results.append(item)
        elif 0 <= position < len(results) and _slot(results[position]) == _slot(item):
            current = results[position]
            if current == item:
                # 正常终态保存已经传入合并后的报告，不再保留第二份长回答。
                continue
            # 运行中可能手动评审已完成的作品；仅保留同一条记录的显式评审。
            if saving and item.get("id") and current.get("id") == item["id"] and current.get("score_source") == "human":
                item.update(_pick(current, ("reviews", "score", "score_source", "status")))
            results[position] = item
        else:
            raise sqlite3.IntegrityError("在途结果与报告位置不一致，已停止写入并保留原记录")
    if results is None:
        return document
    return {**document, "results": results, "completed": len(results)}


def load(db, run_id):
    row = db.execute("SELECT document FROM runs WHERE id=?", (run_id,)).fetchone()
    return _overlay(db, json.loads(row[0])) if row else None


def backfill(db):
    """只补缺失/过期的索引。迁移与建表同一事务，绝不回写旧文档。"""
    missing = db.execute("""
        SELECT r.id, r.revision FROM runs r LEFT JOIN run_summaries s ON s.id=r.id
        WHERE s.id IS NULL OR r.revision != s.base_revision
           OR s.item_count != (SELECT count(*) FROM run_result_summaries i WHERE i.run_id=r.id)
    """).fetchall()
    for run_id, base in missing:
        document = load(db, run_id)
        if document.get("id") != run_id:
            raise sqlite3.IntegrityError("报告 ID 不匹配，摘要迁移已停止")
        latest = db.execute("SELECT max(revision) FROM run_pending WHERE run_id=?", (run_id,)).fetchone()[0]
        _index_document(db, document, base, max(base, latest or 0))


def save(db, document):
    run_id = document["id"]
    row = db.execute("SELECT revision FROM run_summaries WHERE id=?", (run_id,)).fetchone()
    revision = row[0] + 1 if row else 1
    document = _overlay(db, document, saving=True)
    db.execute(
        """INSERT INTO runs(id,document,revision) VALUES (?,?,?) ON CONFLICT(id) DO UPDATE
           SET document=excluded.document, revision=excluded.revision""",
        (run_id, _encode(document), revision),
    )
    _index_document(db, document, revision, revision)
    db.execute("DELETE FROM run_pending WHERE run_id=?", (run_id,))


def append(db, run_id, item):
    state = db.execute("SELECT status,revision,item_count FROM run_summaries WHERE id=?", (run_id,)).fetchone()
    if not state or state["status"] not in ("queued", "running"):
        raise ValueError("只能向排队或运行中的报告写入结果")
    slot = _slot(item)
    old = db.execute(
        """SELECT position,retry_errors FROM run_result_summaries
           WHERE run_id=? AND model=? AND case_id=? AND repeat=?""", (run_id, *slot),
    ).fetchone()
    if old and old["retry_errors"]:
        item = {**item, "previous_errors": json.loads(old["retry_errors"])}
    position = old["position"] if old else state["item_count"]
    count = state["item_count"] + int(old is None)
    revision = state["revision"] + 1
    db.execute(
        """INSERT OR REPLACE INTO run_pending(run_id,model,case_id,repeat,position,revision,payload)
           VALUES (?,?,?,?,?,?,?)""", (run_id, *slot, position, revision, _encode(item)),
    )
    _index_item(db, run_id, slot, position, revision, item)
    db.execute("UPDATE run_summaries SET revision=?,completed=?,item_count=? WHERE id=?",
               (revision, count, count, run_id))


def add_retry_progress(db, runs):
    """补测原位替换，不增加总返回数。按当前页批量统计本轮已落盘的组合，不读取回答。"""
    live = {r["id"]: r for r in runs if r.get("status") in ("queued", "running")}
    if not live:
        return
    rows = db.execute(
        """SELECT r.id, json_extract(r.header, '$.retry_history[#-1].items'), count(p.run_id)
           FROM run_summaries r LEFT JOIN run_pending p ON p.run_id=r.id
           WHERE r.id IN (SELECT value FROM json_each(?)) AND json_array_length(r.header, '$.retry_history') > 0
           GROUP BY r.id""", (_encode(list(live)),),
    )
    for run_id, total, completed in rows:
        if type(total) is int and total > 0:
            live[run_id]["retry_progress"] = {"completed": completed, "total": total}


def summary(db, run_id, since):
    row = db.execute(
        "SELECT header,completed,base_revision,revision FROM run_summaries WHERE id=?", (run_id,)
    ).fetchone()
    if not row:
        return None
    header = json.loads(row["header"])
    if header.get("retry_history"):
        add_retry_progress(db, [header])
    # 整份保存可能删除结果或重写评分，跨越这个边界必须整份刷新轻摘要。
    delta = since is not None and row["base_revision"] <= since <= row["revision"]
    rows = db.execute(
        "SELECT summary FROM run_result_summaries WHERE run_id=? AND revision>? ORDER BY position",
        (run_id, since if delta else -1),
    )
    return {**header, "completed": row["completed"], "revision": row["revision"],
            "delta": delta, "results": [json.loads(item[0]) for item in rows]}
