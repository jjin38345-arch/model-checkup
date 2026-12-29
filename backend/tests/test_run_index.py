"""仅本地合成报告：升级、在途恢复、读写边界及断线后的一致性。"""
import json
import sqlite3
from contextlib import closing

import pytest

from app import run_index
from app.outcomes import LEGACY_LIMIT
from app.storage import Storage


def _item(key, case="a", **extra):
    return {
        "id": key, "model": "model", "case_id": case, "module": "ability", "repeat": 1,
        "status": "passed", "score": 100, "answer": "原始回答", "reason": "判定说明",
        "metrics": {"output_tokens": 20, "reasoning_tokens": 10}, "output_limit": 8192, **extra,
    }


def _run(key="r", items=(), **extra):
    return {
        "id": key, "models": ["model"], "status": "running", "created_at": "2026-01-01T00:00:00Z",
        "config": {"profile_id": "p", "case_ids": ["a", "b"]}, "protocol": "chat",
        "total": 2, "completed": len(items), "results": list(items), **extra,
    }


def _legacy(path, documents):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE runs (id TEXT PRIMARY KEY, document TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1);
            CREATE INDEX runs_status_created_idx ON runs(
                json_extract(document, '$.status'), json_extract(document, '$.created_at') DESC
            );
        """)
        db.executemany("INSERT INTO runs VALUES (?,?,7)", (
            (doc["id"], json.dumps(doc, ensure_ascii=False)) for doc in documents
        ))


def _raw(db, key="r"):
    return tuple(db.execute("SELECT document,revision FROM runs WHERE id=?", (key,)).fetchone())


def _pending(db):
    return db.execute("SELECT count(*) FROM run_pending").fetchone()[0]


def test_credential_version_updates_only_with_credentials_and_in_same_transaction(tmp_path):
    profile = {"id": "p", "name": "mock", "masked": "***", "protocol": "chat",
               "base_url": "https://mock.invalid", "nonce": "first", "ciphertext": "mock-value"}
    key = "credential_version:p"
    with closing(Storage(tmp_path / "profiles.db")) as store:
        store.add_profile(profile)
        store.update_profile({**profile, "protocol": "responses", "nonce": "second"})
        assert store.meta(key) is None
        store.update_profile(profile, credential_changed=True)
        first = store.meta(key)
        assert isinstance(first, str) and len(first) == 24
        store.update_profile({**profile, "name": "重命名"})
        assert store.meta(key) == first
        store.connection.execute("""CREATE TRIGGER fail_change BEFORE INSERT ON meta
                                    BEGIN SELECT RAISE(ABORT, 'version failed'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="version failed"):
            store.update_profile(profile, credential_changed=True)
        assert store.profile("p")["name"] == "重命名" and store.meta(key) == first
        store.connection.execute("DROP TRIGGER fail_change")
        store.update_profile(profile, credential_changed=True)
        assert store.meta(key) != first
        store.delete_profile("p")
        assert store.meta(key) is None


def test_migrate_once_keep_original_document_and_legacy_verdict(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    old = _item("old", status="failed", score=0, reason=LEGACY_LIMIT, module="svg",
                artifact_html="<html>原作</html>", rescore_history=[{"note": "审计"}])
    old.pop("repeat")
    doc = _run(items=[old, _item("other", "b", status="failed", score=0)], status="completed")
    _legacy(path, [doc])
    with closing(Storage(path)) as store:
        summary = store.run_summary("r")
        assert summary["revision"] == 7 and not summary["delta"]
        item = summary["results"][0]
        assert item["status"] == "failed" and item["score"] == 0 and item["display_status"] == "truncated"
        assert item["has_html"] and not item["has_svg"] and "case_hash" not in item
        assert "rescore_history" not in item and "artifact_html" not in item
        assert store.run_ids(case_id="a", outcome="truncated") == ["r"]
        assert store.run_ids(case_id="a", outcome="failed") == []
        assert store.run_ids(case_id="b", outcome="failed") == ["r"]
        assert store.run_page(case_id="b", outcome="truncated")["total"] == 0
        assert store.run("r") == doc
        assert _raw(store.connection) == (json.dumps(doc, ensure_ascii=False), 7)

    monkeypatch.setattr(run_index, "annotate", lambda item: pytest.fail("不应重复迁移"))
    with closing(Storage(path)) as store:
        assert store.run_summary("r") == summary
        assert _raw(store.connection) == (json.dumps(doc, ensure_ascii=False), 7)


def test_old_rows_without_slot_fields_are_not_dropped_or_rewritten(tmp_path):
    path = tmp_path / "legacy.db"
    items = [{"id": tag, "status": "observed", "answer": tag} for tag in ("old-a", "old-b")]
    items[0]["fingerprint"] = {"tokenizer": {"classes": 10}}
    doc = _run(items=items, status="completed")
    _legacy(path, [doc])
    with closing(Storage(path)) as store:
        assert store.run("r") == doc
        assert [item["id"] for item in store.run_summary("r")["results"]] == ["old-a", "old-b"]
        assert store.run_page()["items"][0]["result_counts"] == {"observed": 2}


def test_failed_migration_rolls_back_schema_and_can_be_retried(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    documents = [_run(key, [_item(key)], status="completed") for key in ("one", "two")]
    _legacy(path, documents)
    original = run_index.annotate

    def fail_on_second(item):
        if item["id"] == "two":
            raise RuntimeError("模拟迁移失败")
        return original(item)

    with monkeypatch.context() as patch:
        patch.setattr(run_index, "annotate", fail_on_second)
        with pytest.raises(RuntimeError, match="模拟迁移失败"):
            Storage(path)
    with closing(sqlite3.connect(path)) as db:
        names = {row[0] for row in db.execute("SELECT name FROM sqlite_master")}
        assert "runs_status_created_idx" in names
        assert not names.intersection({"run_summaries", "run_result_summaries", "run_pending"})
        for doc in documents:
            assert _raw(db, doc["id"]) == (json.dumps(doc, ensure_ascii=False), 7)
    with closing(Storage(path)) as store:
        assert store.run_ids() == ["two", "one"]


def test_replace_only_same_slot_retain_five_errors_and_invalidate_stale_delta(tmp_path):
    previous = _item("bad", status="error", reason="失败0", previous_errors=["更早失败"])
    previous.pop("repeat")
    initial = _run(items=[previous, _item("other-case", "b")], total=4)
    with closing(Storage(tmp_path / "runs.db")) as store:
        store.save_run(initial)
        base = store.revision("r")
        store.append_result("r", _item("other-repeat", repeat=2))
        store.append_result("r", _item("other-model", model="model-b"))
        cursor = store.revision("r")
        for n in range(1, 7):
            store.append_result("r", _item(f"bad-{n}", status="error", reason=f"失败{n}"))
        success = _item("success")
        store.append_result("r", success)
        assert "previous_errors" not in success
        assert store.run_state("r") == {"status": "running", "completed": 4, "total": 4, "revision": base + 9}
        current = store.run("r")
        assert store.runs() == [current]
        assert [item["id"] for item in current["results"]] == ["success", "other-case", "other-repeat", "other-model"]
        assert current["results"][0]["previous_errors"] == [f"失败{n}" for n in range(2, 7)]
        assert store.run_ids(outcome="error") == []
        change = store.run_summary("r", cursor)
        assert change["delta"] and [r["id"] for r in change["results"]] == ["success"]
        assert "previous_errors" not in change["results"][0]
        assert store.run_summary("r", change["revision"])["results"] == []
        assert store.run_summary("r", base - 1) == store.run_summary("r", change["revision"] + 1) == store.run_summary("r")
        # 即使结束方持有旧的开跑文档，也不能覆盖已经提交的逐题日志。
        store.save_run({**initial, "status": "completed"})
        assert store.run("r") == {**current, "status": "completed"}
        assert _pending(store.connection) == 0
        assert store.run_summary("r", cursor) == store.run_summary("r")
        assert store.revision("r") == base + 10
        with pytest.raises(ValueError):
            store.append_result("r", _item("late"))
        assert store.revision("r") == base + 10


def test_review_during_run_survives_more_returns_and_restart(tmp_path):
    with closing(Storage(tmp_path / "review.db")) as store:
        store.save_run(_run())
        store.append_result("r", _item("art", module="svg", status="review", artifact_html="<html/>", score=None))
        current = store.run("r")
        old_revision = store.revision("r")
        current["results"][0].update(score_source="human", score=90, reviews=[{"note": "人工评分"}])
        store.save_run(current)
        changed = store.run_summary("r", old_revision)
        assert not changed["delta"] and changed["results"][0]["score"] == 90
        assert changed["results"][0]["display_status"] == "review"
        assert "reviews" not in changed["results"][0]
        store.append_result("r", _item("last", "b"))
        store.interrupt_runs()
        assert store.run("r")["results"][0] == current["results"][0]
        assert store.recent_runs()[0]["result_counts"] == {"reviewed": 1, "passed": 1}


@pytest.mark.parametrize("terminal", ["completed", "cancelled", "interrupted", "failed"])
def test_atomic_append_and_final_save(tmp_path, terminal):
    with closing(Storage(tmp_path / "runs.db")) as store:
        db = store.connection
        store.save_run(_run())
        original = _raw(db)
        db.execute("""CREATE TRIGGER fail_summary BEFORE INSERT ON run_result_summaries
                      BEGIN SELECT RAISE(ABORT, 'summary failed'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="summary failed"):
            store.append_result("r", _item("first"))
        assert _pending(db) == 0 and store.run_summary("r")["results"] == [] and store.revision("r") == 1
        db.execute("DROP TRIGGER fail_summary")
        store.append_result("r", _item("first"))
        current = store.run("r")
        final = {**current, "status": terminal}
        db.execute("""CREATE TRIGGER fail_finalize BEFORE DELETE ON run_pending
                      BEGIN SELECT RAISE(ABORT, 'finalize failed'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="finalize failed"):
            store.save_run(final)
        assert _raw(db) == original and _pending(db) == 1 and store.run("r") == current
        assert store.run_summary("r")["status"] == "running" and store.revision("r") == 2
        db.execute("DROP TRIGGER fail_finalize")
        store.save_run(final)
        raw, revision = _raw(db)
        assert json.loads(raw) == final and revision == store.revision("r") == 3 and _pending(db) == 0


def test_restart_and_backup_keep_pending_even_when_rebuilding_indexes(tmp_path):
    path, copy = tmp_path / "runs.db", tmp_path / "copy.db"
    with closing(Storage(path)) as store:
        store.save_run(_run(items=[_item("old-error", status="error", reason="暂时失败")]))
        store.save_run(_run("queued", status="queued"))
        store.append_result("r", _item("new", "b", artifact_svg="<svg/>"))
        store.append_result("r", _item("replaced"))
        current = store.run("r")
        assert current["results"][0]["previous_errors"] == ["暂时失败"]
        revision = store.revision("r")
        assert store.backup_to(copy) == copy
        with store.connection:
            store.connection.execute("DELETE FROM run_summaries WHERE id='r'")
        assert _pending(store.connection) == 2

    for source in (path, copy):
        with closing(Storage(source)) as store:
            assert store.run("r") == current and store.revision("r") == revision
            assert store.run_summary("r")["results"][1]["has_svg"]
            store.interrupt_runs()
            recovered = store.run("r")
            assert recovered["status"] == "interrupted" and recovered["finished_at"]
            assert recovered["results"] == current["results"] and recovered["completed"] == 2
            assert store.run("queued")["status"] == "interrupted"
            assert _pending(store.connection) == 0 and json.loads(_raw(store.connection)[0]) == recovered
            store.interrupt_runs()
            assert store.revision("r") == revision + 1 and store.run("r") == recovered
            store.delete_run("r")
            assert store.run("r") is store.run_state("r") is store.run_summary("r") is None
            assert store.revision("r") == 0 and store.run_ids() == ["queued"]
            assert not store.connection.execute("SELECT * FROM run_result_summaries").fetchall()
            assert not store.connection.execute("PRAGMA foreign_key_check").fetchall()


def test_summary_keeps_diagnostics_not_evidence_or_audits(tmp_path):
    from app.fingerprint import fingerprint_summary

    secret = "仅在完整详情出现"
    fingerprint = {
        "engine": "both", "version": "v1+v2",
        "dubias": {"engine": "dubias", "version": "v1", "verdict": "ranked", "name": "D",
                   "family": "F", "probability": 0.5, "used_outputs": 3, "sequence": secret,
                   "diagnostics": [{"index": 0, "accepted": True, "text": secret}]},
        "modeltrace": {"engine": "modeltrace", "version": "v2", "verdict": "matched", "name": "M",
                       "candidates": [{"name": "M", "score": 0.9, "raw": secret}]},
        "tokenizer": {"verdict": "exact", "top": {"series": "S", "answer": secret}, "steps": [{"probe": secret}]},
    }
    items = [_item(str(n), module="fingerprint", repeat=n, status="observed", fingerprint=fingerprint,
                   answer=secret, case_snapshot={"messages": [secret]}, fingerprint_challenges=[secret],
                   attempts=[secret], reviews=[secret], tool_trace=[secret], last_rescore={"at": secret},
                   rescore_history=[secret], case_hash="snapshot-v1", protocol="responses") for n in (1, 2)]
    items.append(_item("art", "b", module="svg", status="review", answer=secret, artifact_html=secret,
                       judge={"score": 85, "attempts": [secret]}, watermark_text_found=False))
    items[0]["metrics"]["attempts"] = [secret]
    doc = _run(items=items, total=3, rescore_history=[secret], case_snapshots=[secret], status="completed")
    with closing(Storage(tmp_path / "runs.db")) as store:
        store.save_run(doc)
        summary = store.run_summary("r")
        assert secret not in json.dumps(summary, ensure_ascii=False)
        assert fingerprint_summary(summary["results"]) == fingerprint_summary(items)
        first, _, art = summary["results"]
        assert first["case_hash"] == "snapshot-v1" and first["protocol"] == "responses"
        assert first["metrics"]["reasoning_tokens"] == 10 and first["output_limit"] == 8192
        assert first["fingerprint"]["dubias"]["diagnostics"] == [{"index": 0, "accepted": True}]
        assert first["fingerprint"]["modeltrace"]["candidates"] == [{"name": "M", "score": 0.9}]
        assert first["fingerprint"]["tokenizer"]["top"]["series"] == "S"
        assert art["has_html"] and art["watermark_text_found"] is False and art["judge"] == {"score": 85}
        assert store.run("r") == doc


def _deny_reads(*columns):
    def authorize(action, table, column, database, source):
        if action == sqlite3.SQLITE_READ and (table, column) in columns:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    return authorize


def test_retry_progress_tracks_current_slots_not_original_totals(tmp_path):
    address = "https://private.invalid"
    history = [{"at": "2026-01-02T00:00:00Z", "items": 1, "protocol": "chat"},
               {"at": "2026-01-03T00:00:00Z", "items": 2, "protocol": "responses"}]
    doc = _run(items=[_item("old-a", status="error"), _item("old-b", "b", status="error")],
               status="queued", endpoint=address, connection_versions=[["p", "chat", address, None]],
               retry_history=[{**entry, "endpoint": address, "extra": "private"} for entry in history])
    with closing(Storage(tmp_path / "retry.db")) as store:
        db = store.connection
        store.save_run(doc)
        queued = store.run_summary("r")
        assert queued["retry_history"] == history and "private" not in json.dumps(queued)
        assert queued["retry_progress"] == {"completed": 0, "total": 2}
        assert store.recent_runs()[0]["retry_progress"] == queued["retry_progress"]
        store.save_run({**doc, "status": "running"})
        raw = _raw(db)
        cursor = store.revision("r")
        db.set_authorizer(_deny_reads(("runs", "document"), ("run_pending", "payload")))
        for new, done in [(_item("new-a", status="error"), 1), (_item("replace-a"), 1), (_item("new-b", "b"), 2)]:
            store.append_result("r", new)
            change = store.run_summary("r", cursor)
            assert change["delta"] and [r["id"] for r in change["results"]] == [new["id"]]
            assert change["retry_history"] == history
            cursor = change["revision"]
            same = store.run_summary("r", cursor)
            assert same["delta"] and not same["results"]
            for view in (change, same, store.run_page()["items"][0], store.recent_runs()[0]):
                assert view["completed"] == view["total"] == 2
                assert view["retry_progress"] == {"completed": done, "total": 2}
        db.set_authorizer(None)
        assert _raw(db) == raw
        store.save_run({**store.run("r"), "status": "completed"})
        final = store.run_summary("r", cursor)
        assert not final["delta"] and final["retry_history"] == history
        for view in (final, store.run_page()["items"][0], store.recent_runs()[0]):
            assert "retry_progress" not in view
        assert store.run("r")["retry_history"] == doc["retry_history"]


def test_retry_history_migration_and_batched_progress_ignore_unrelated_runs(tmp_path):
    path = tmp_path / "old.db"
    entry = {"at": "2026-01-02T00:00:00Z", "items": 2, "protocol": "chat"}
    docs = [_run(str(n), retry_history=[{**entry, "endpoint": "https://old.invalid"}]) for n in range(12)]
    _legacy(path, [*docs, _run("normal"), _run("empty", retry_history=[])])
    with closing(Storage(path)) as store:
        db = store.connection
        store.append_result("normal", _item("other"))
        store.append_result("0", _item("first"))
        assert _raw(db, "0") == (json.dumps(docs[0], ensure_ascii=False), 7)
        assert "retry_progress" not in store.run_summary("normal")
        assert "retry_progress" not in store.run_summary("empty")
        db.set_authorizer(_deny_reads(("runs", "document"), ("run_pending", "payload"),
                                      ("run_result_summaries", "summary")))
        statements = []
        db.set_trace_callback(statements.append)
        try:
            page = store.run_page()["items"]
            assert store.recent_runs() == page
        finally:
            db.set_trace_callback(None)
            db.set_authorizer(None)
        assert len([sql for sql in statements if "run_pending" in sql]) == 2
        assert len(page) == 14
        for item in page:
            if item["id"] in ("normal", "empty"):
                assert "retry_progress" not in item
            else:
                assert item["retry_progress"] == {"completed": int(item["id"] == "0"), "total": 2}
        store.interrupt_runs()
        recovered = store.run_summary("0")
        assert recovered["retry_history"] == [entry] and "retry_progress" not in recovered
        assert recovered["status"] == "interrupted" and recovered["completed"] == 1
        assert recovered["results"][0]["id"] == "first"


def test_history_1200_uses_only_index_and_counts_current_page(tmp_path):
    path = tmp_path / "history.db"
    legacy = _item("legacy", status="failed", reason=LEGACY_LIMIT, score=0, answer="原文" * 2000)
    other = _item("other", "b", status="failed", score=0)
    _legacy(path, (
        _run(f"{n:024x}", [legacy, other], status="completed", profile_name="合成连接%_",
             fingerprint_version="v1", created_at=f"2026-01-01T00:{n // 60:02d}:{n % 60:02d}Z")
        for n in range(1200)
    ))
    with closing(Storage(path)) as store:
        # 创建时间刻意更早，旧列表按插入顺序，分页按创建时间。
        store.save_run(_run("late", created_at="2025-01-01T00:00:00Z"))
        store.append_result("late", _item("new", status="error"))
        store.connection.set_authorizer(_deny_reads(
            ("runs", "document"), ("run_pending", "payload"), ("run_result_summaries", "summary"),
        ))
        filters = {"case_id": "a", "outcome": "truncated", "query": "%_", "status": "completed"}
        page = store.run_page(25, 500, **filters)
        ids = store.run_ids(exclude_live=True, **filters)
        assert page["total"] == len(ids) == 1200 and page["overall_total"] == 1201 and page["live_total"] == 1
        assert [item["id"] for item in page["items"]] == ids[500:525]
        assert all(item["result_counts"] == {"truncated": 1, "failed": 1} for item in page["items"])
        assert len(json.dumps(page, ensure_ascii=False).encode()) < 15000
        recent = store.recent_runs()
        assert len(recent) == 200 and recent[0]["id"] == "late" and recent[0]["result_counts"] == {"error": 1}
        assert store.run_ids()[-1] == "late" and store.run_ids(exclude_live=True) == ids
        assert store.run_ids(case_id="a", outcome="failed") == []
        assert store.run_ids(case_id="b", status="running") == ["late"]
        assert store.run_ids(query="原文") == [] and store.run_page(query="not_%")["total"] == 0
        assert store.fingerprint_references() == {"v1": 1200}
        assert store.run_state("late")["completed"] == 1

        # 旧定时历史可跨多页；同一批 ID 最多一条查询、一个绑定变量。
        db = store.connection
        statements = []
        old_limit = db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 1)
        db.set_trace_callback(statements.append)
        try:
            counts = store.result_counts_for(iter([*ids, *ids[:10], "late", "missing"]))
            assert store.result_counts_for([]) == {}
        finally:
            db.set_trace_callback(None)
            db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, old_limit)
        assert len([sql for sql in statements if sql.lstrip().upper().startswith("SELECT")]) == 1
        assert len(counts) == 1201 and counts["late"] == {"error": 1} and "missing" not in counts
        assert all(counts[rid] == {"truncated": 1, "failed": 1} for rid in ids)


def test_result_counts_distinguish_empty_and_deleted_runs(tmp_path):
    with closing(Storage(tmp_path / "counts.db")) as store:
        store.save_run(_run("empty"))
        store.save_run(_run("deleted", [_item("old")], status="completed"))
        store.delete_run("deleted")
        assert store.result_counts_for(["empty", "deleted", "missing", "empty"]) == {"empty": {}}


def test_100_long_answers_no_full_rewrites_or_retransmission_and_reconnect(tmp_path):
    with closing(Storage(tmp_path / "large.db")) as store:
        db = store.connection
        store.save_run(_run(total=100))
        db.executescript("""
            CREATE TABLE full_writes (id TEXT);
            CREATE TRIGGER count_writes AFTER UPDATE ON runs BEGIN INSERT INTO full_writes VALUES (NEW.id); END;
            CREATE TRIGGER count_replacements AFTER INSERT ON runs BEGIN INSERT INTO full_writes VALUES (NEW.id); END;
        """)
        db.set_authorizer(_deny_reads(("runs", "document"), ("run_pending", "payload")))
        cursor = store.revision("r")
        received = []
        transferred = 0
        for n in range(100):
            text = "长回答" * 4096
            store.append_result("r", _item(str(n), str(n), answer=text, case_snapshot={"messages": [text]},
                                          attempts=[{"text": text}], artifact_svg=text))
            if 32 <= n < 99:  # 模拟断线，最后一次取回所有漏掉的轻量项。
                continue
            update = store.run_summary("r", cursor)
            assert update["delta"] and update["revision"] == n + 2 and update["completed"] == n + 1
            assert len(update["results"]) == (68 if n == 99 else 1)
            received.extend(update["results"])
            cursor = update["revision"]
            transferred += len(json.dumps(update, ensure_ascii=False).encode())
        assert received == store.run_summary("r")["results"]
        assert transferred < 100000 and _pending(db) == 100
        assert db.execute("SELECT count(*) FROM full_writes").fetchone()[0] == 0
        db.set_authorizer(None)
        full = store.run("r")
        assert [entry["id"] for entry in received] == [entry["id"] for entry in full["results"]]
        assert all(r["answer"] == text for r in full["results"])
        assert len(json.dumps(full, ensure_ascii=False).encode()) > transferred * 100
        store.save_run({**full, "status": "completed"})
        assert db.execute("SELECT count(*) FROM full_writes").fetchone()[0] == 1 and _pending(db) == 0
        assert store.run_summary("r")["results"] == received
        assert store.run("r")["results"] == full["results"]
