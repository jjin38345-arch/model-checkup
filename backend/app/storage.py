import json
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import run_index


def utcnow():
    return datetime.now(timezone.utc).isoformat()


class Storage:
    def __init__(self, path: Path):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        try:
            with self.lock, self.connection:
                # executescript 会先隐式提交；显式把建表、旧库回填放进同一笔事务。
                self.connection.executescript("""
                    PRAGMA journal_mode=WAL;
                    PRAGMA foreign_keys=ON;
                    BEGIN IMMEDIATE;
                    CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS profiles (
                        id TEXT PRIMARY KEY, name TEXT NOT NULL, masked TEXT NOT NULL,
                        protocol TEXT NOT NULL, base_url TEXT NOT NULL, nonce TEXT NOT NULL, ciphertext TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS runs (
                        id TEXT PRIMARY KEY, document TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1
                    );
                    CREATE TABLE IF NOT EXISTS schedules (
                        id TEXT PRIMARY KEY, document TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1
                    );
                """ + run_index.SCHEMA)
                run_index.backfill(self.connection)
        except BaseException:
            self.connection.close()
            raise

    def meta(self, key):
        with self.lock:
            row = self.connection.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            return json.loads(row[0]) if row else None

    def set_meta(self, key, value):
        with self.lock, self.connection:
            self.connection.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, json.dumps(value, ensure_ascii=False)))

    def profiles(self):
        with self.lock:
            return [dict(row) for row in self.connection.execute("SELECT id,name,masked,protocol,base_url FROM profiles ORDER BY rowid")]

    def profile(self, profile_id):
        with self.lock:
            row = self.connection.execute("SELECT * FROM profiles WHERE id=?", (profile_id,)).fetchone()
            return dict(row) if row else None

    def add_profile(self, profile):
        with self.lock, self.connection:
            self.connection.execute("INSERT INTO profiles VALUES (:id,:name,:masked,:protocol,:base_url,:nonce,:ciphertext)", profile)

    def update_profile(self, profile, credential_changed=False):
        with self.lock, self.connection:
            updated = self.connection.execute(
                "UPDATE profiles SET name=:name,masked=:masked,protocol=:protocol,base_url=:base_url,nonce=:nonce,ciphertext=:ciphertext WHERE id=:id",
                profile,
            )
            if credential_changed and updated.rowcount:
                # 不从密钥派生；改连接属性或轮换保险库加密口令不改变凭据身份。
                self.connection.execute(
                    "INSERT OR REPLACE INTO meta VALUES (?, ?)",
                    ("credential_version:" + profile["id"], json.dumps(secrets.token_hex(12))),
                )

    def replace_vault(self, verifier, profiles):
        with self.lock, self.connection:
            self.connection.executemany("UPDATE profiles SET nonce=:nonce,ciphertext=:ciphertext WHERE id=:id", profiles)
            self.connection.execute("UPDATE meta SET value=? WHERE key='vault'", (json.dumps(verifier, ensure_ascii=False),))

    def delete_profile(self, profile_id):
        with self.lock, self.connection:
            self.connection.execute("DELETE FROM profiles WHERE id=?", (profile_id,))
            self.connection.execute("DELETE FROM meta WHERE key=?", ("credential_version:" + profile_id,))

    def save_run(self, document):
        with self.lock, self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            run_index.save(self.connection, document)

    def append_result(self, run_id, result):
        """调用方传入已脱敏单题；暂存、摘要、进度和修订号要么同时落盘，要么一起回滚。"""
        with self.lock, self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            run_index.append(self.connection, run_id, result)

    def run(self, run_id):
        with self.lock, self.connection:
            self.connection.execute("BEGIN")
            return run_index.load(self.connection, run_id)

    def run_state(self, run_id) -> dict | None:
        with self.lock:
            row = self.connection.execute(
                "SELECT status,revision,completed,total FROM run_summaries WHERE id=?", (run_id,)
            ).fetchone()
            return dict(row) if row else None

    def run_summary(self, run_id, since: int | None = None) -> dict | None:
        with self.lock, self.connection:
            self.connection.execute("BEGIN")
            return run_index.summary(self.connection, run_id, since)

    def revision(self, run_id):
        state = self.run_state(run_id)
        return state["revision"] if state else 0

    def runs(self):
        """旧内部调用需要最近 200 份完整报告；历史页面只用 recent_runs / run_page。"""
        with self.lock, self.connection:
            self.connection.execute("BEGIN")
            ids = self.connection.execute("SELECT id FROM run_summaries ORDER BY ordinal DESC LIMIT 200")
            return [run_index.load(self.connection, row[0]) for row in ids]

    @staticmethod
    def _run_filters(status=None, query=None, case_id=None, outcome=None):
        clauses, params = [], []
        if status:
            clauses.append("r.status=?")
            params.append(status)
        if query:
            # 只搜索摘要字段，不匹配回答、题面或内部配置；通配符按普通字符处理。
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_").lower()
            like = f"%{escaped}%"
            fields = ["r.id", "coalesce(r.profile_name, '')", "r.models", "coalesce(p.name, '')"]
            clauses.append("(" + " OR ".join(f"lower({field}) LIKE ? ESCAPE '\\'" for field in fields) + ")")
            params.extend([like] * len(fields))
        if case_id or outcome:
            # 两个条件同时给出时，必须由同一题满足，不能跨题拼接。
            test = "EXISTS (SELECT 1 FROM run_result_summaries i WHERE i.run_id=r.id"
            if case_id:
                test += " AND i.case_id=?"
                params.append(case_id)
            if outcome:
                test += " AND i.display_status=?"
                params.append(outcome)
            test += ")"
            if case_id and not outcome:
                # 排队、取消或中断未返回的题也属于这份报告。
                test = f"({test} OR EXISTS (SELECT 1 FROM json_each(r.header, '$.config.case_ids') WHERE value=?))"
                params.append(case_id)
            clauses.append(test)
        return (" WHERE " + " AND ".join(clauses) if clauses else ""), params

    _RUN_JOIN = " FROM run_summaries r LEFT JOIN profiles p ON p.id=r.profile_id"
    _RUN_ORDER = " ORDER BY r.created_at DESC, r.ordinal DESC"

    def run_ids(self, status=None, query=None, exclude_live=False, case_id=None, outcome=None):
        where, params = self._run_filters(status, query, case_id, outcome)
        if exclude_live:
            where += (" AND " if where else " WHERE ") + "r.status NOT IN ('queued','running')"
        with self.lock:
            rows = self.connection.execute("SELECT r.id" + self._RUN_JOIN + where + self._RUN_ORDER, params)
            return [row["id"] for row in rows]

    def _history_items(self, suffix, params):
        rows = self.connection.execute(
            """SELECT r.id,r.status,r.created_at,r.models,r.total,r.completed,
                      coalesce(r.profile_name,p.name) AS profile_name,
                      p.id IS NOT NULL AS profile_exists,r.protocol""" + self._RUN_JOIN + suffix, params,
        )
        items = []
        for row in rows:
            item = dict(row)
            try:
                models = json.loads(item["models"] or "[]")
            except (TypeError, ValueError):
                models = []
            item["models"] = models if isinstance(models, list) else []
            item["profile_exists"] = bool(item["profile_exists"])
            items.append(item)
        run_index.add_retry_progress(self.connection, items)
        counts = self.result_counts_for(item["id"] for item in items)
        for item in items:
            item["result_counts"] = counts.get(item["id"], {})
        return items

    def result_counts_for(self, ids) -> dict[str, dict[str, int]]:
        """只读轻表；已删除的报告不返回，存在但无结果的报告返回空统计。"""
        selected = list(dict.fromkeys(key for key in ids if isinstance(key, str) and key))
        if not selected:
            return {}
        # 整批只绑定一个 JSON 参数，超过 SQLite 的变量数上限也无需逐报告查询。
        with self.lock:
            rows = self.connection.execute(
                """SELECT r.id,i.display_status,count(i.display_status)
                   FROM run_summaries r LEFT JOIN run_result_summaries i
                     ON i.run_id=r.id AND i.display_status IS NOT NULL
                   WHERE r.id IN (SELECT value FROM json_each(?))
                   GROUP BY r.id,i.display_status""", (json.dumps(selected),),
            )
            counts = {}
            for run_id, status, count in rows:
                by_status = counts.setdefault(run_id, {})
                if status is not None:
                    by_status[status] = count
            return counts

    def recent_runs(self):
        with self.lock, self.connection:
            self.connection.execute("BEGIN")
            return self._history_items(" ORDER BY r.ordinal DESC LIMIT 200", ())

    def run_page(self, limit=25, offset=0, status=None, query=None, case_id=None, outcome=None):
        where, params = self._run_filters(status, query, case_id, outcome)
        with self.lock, self.connection:
            self.connection.execute("BEGIN")
            total = self.connection.execute("SELECT COUNT(*)" + self._RUN_JOIN + where, params).fetchone()[0]
            overall, live = self.connection.execute(
                "SELECT count(*),sum(status IN ('queued','running')) FROM run_summaries"
            ).fetchone()
            items = self._history_items(where + self._RUN_ORDER + " LIMIT ? OFFSET ?", [*params, limit, offset])
        return {"items": items, "total": total, "overall_total": overall, "live_total": live or 0,
                "limit": limit, "offset": offset}

    def interrupt_runs(self):
        # 只取在途报告，不受列表上限影响；save 在同一事务合并并清理其逐题日志。
        with self.lock, self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            rows = self.connection.execute(
                "SELECT id FROM run_summaries WHERE status IN ('queued','running')"
            ).fetchall()
            for row in rows:
                raw = self.connection.execute("SELECT document FROM runs WHERE id=?", (row[0],)).fetchone()
                run = json.loads(raw[0])
                run.update(status="interrupted", finished_at=utcnow())
                run_index.save(self.connection, run)

    def delete_run(self, run_id):
        with self.lock, self.connection:
            self.connection.execute("DELETE FROM runs WHERE id=?", (run_id,))

    def fingerprint_references(self):
        with self.lock:
            rows = self.connection.execute(
                "SELECT fingerprint_version AS version, COUNT(*) AS count FROM run_summaries GROUP BY version"
            ).fetchall()
            return {row["version"]: row["count"] for row in rows if row["version"]}

    def backup_to(self, destination: Path):
        """在当前数据目录创建独立、完整的一致性 SQLite 快照，不复制 WAL。"""
        destination = Path(destination)
        if destination.exists() or destination.is_symlink() or destination.parent.resolve() != self.path.parent:
            raise ValueError("备份快照必须是指向当前数据目录内的新文件")
        with self.lock:
            target = sqlite3.connect(destination)
            try:
                target.execute("PRAGMA journal_mode=DELETE")
                self.connection.backup(target)
                result = target.execute("PRAGMA integrity_check").fetchone()[0]
                if result != "ok":
                    raise RuntimeError("SQLite 备份完整性检查失败")
            except BaseException:
                target.close()
                destination.unlink(missing_ok=True)
                raise
            else:
                target.close()
        return destination

    def close(self):
        with self.lock:
            self.connection.close()

    def schedules(self):
        with self.lock:
            return [json.loads(row[0]) for row in self.connection.execute('SELECT document FROM schedules ORDER BY rowid')]

    def schedule(self, schedule_id):
        with self.lock:
            row = self.connection.execute('SELECT document FROM schedules WHERE id=?', (schedule_id,)).fetchone()
            return json.loads(row[0]) if row else None

    def save_schedule(self, document, expected_revision=None):
        with self.lock, self.connection:
            encoded = json.dumps(document, ensure_ascii=False, allow_nan=False)
            if expected_revision is None:
                self.connection.execute('INSERT INTO schedules(id,document) VALUES (?,?)', (document['id'], encoded))
            else:
                changed = self.connection.execute('UPDATE schedules SET document=?, revision=revision+1 WHERE id=? AND revision=?', (encoded, document['id'], expected_revision)).rowcount
                if changed != 1:
                    return False
            return True

    def delete_schedule(self, schedule_id):
        with self.lock, self.connection:
            self.connection.execute('DELETE FROM schedules WHERE id=?', (schedule_id,))
