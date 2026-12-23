import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path


def utcnow():
    return datetime.now(timezone.utc).isoformat()


class Storage:
    def __init__(self, path: Path):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.connection.executescript("""
                PRAGMA journal_mode=WAL;
                PRAGMA foreign_keys=ON;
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
                CREATE INDEX IF NOT EXISTS runs_status_created_idx
                    ON runs(json_extract(document, '$.status'), json_extract(document, '$.created_at') DESC);
            """)
            self.connection.commit()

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

    def update_profile(self, profile):
        with self.lock, self.connection:
            self.connection.execute(
                "UPDATE profiles SET name=:name,masked=:masked,protocol=:protocol,base_url=:base_url,nonce=:nonce,ciphertext=:ciphertext WHERE id=:id",
                profile,
            )

    def replace_vault(self, verifier, profiles):
        with self.lock, self.connection:
            self.connection.executemany("UPDATE profiles SET nonce=:nonce,ciphertext=:ciphertext WHERE id=:id", profiles)
            self.connection.execute("UPDATE meta SET value=? WHERE key='vault'", (json.dumps(verifier, ensure_ascii=False),))

    def delete_profile(self, profile_id):
        with self.lock, self.connection:
            self.connection.execute("DELETE FROM profiles WHERE id=?", (profile_id,))

    def save_run(self, document):
        with self.lock, self.connection:
            self.connection.execute(
                "INSERT INTO runs(id,document) VALUES (?,?) ON CONFLICT(id) DO UPDATE SET document=excluded.document, revision=runs.revision+1",
                (document["id"], json.dumps(document, ensure_ascii=False, allow_nan=False)),
            )

    def run(self, run_id):
        with self.lock:
            row = self.connection.execute("SELECT document FROM runs WHERE id=?", (run_id,)).fetchone()
            return json.loads(row[0]) if row else None

    def revision(self, run_id):
        with self.lock:
            row = self.connection.execute("SELECT revision FROM runs WHERE id=?", (run_id,)).fetchone()
            return row[0] if row else 0

    def runs(self):
        """兼容内部旧调用；列表页面应使用 run_page，避免解析整份报告。"""
        with self.lock:
            return [json.loads(row[0]) for row in self.connection.execute("SELECT document FROM runs ORDER BY rowid DESC LIMIT 200")]

    @staticmethod
    def _run_filters(status=None, query=None):
        clauses, params = [], []
        if status:
            clauses.append("json_extract(r.document, '$.status')=?")
            params.append(status)
        if query:
            # 只搜索摘要字段，不匹配回答、题面或内部配置；通配符按普通字符处理。
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_").lower()
            like = f"%{escaped}%"
            fields = [
                "r.id",
                "coalesce(json_extract(r.document, '$.profile_name'), '')",
                "coalesce(json_extract(r.document, '$.models'), '')",
                "coalesce(p.name, '')",
            ]
            clauses.append("(" + " OR ".join(f"lower({field}) LIKE ? ESCAPE '\\'" for field in fields) + ")")
            params.extend([like] * len(fields))
        return (" WHERE " + " AND ".join(clauses) if clauses else ""), params

    _RUN_JOIN = " FROM runs r LEFT JOIN profiles p ON p.id=json_extract(r.document, '$.config.profile_id')"

    def run_ids(self, status=None, query=None, exclude_live=False):
        where, params = self._run_filters(status, query)
        if exclude_live:
            where += (" AND " if where else " WHERE ") + "json_extract(r.document, '$.status') NOT IN ('queued','running')"
        with self.lock:
            rows = self.connection.execute(
                "SELECT r.id" + self._RUN_JOIN + where + " ORDER BY json_extract(r.document, '$.created_at') DESC, r.rowid DESC",
                params,
            ).fetchall()
            return [row["id"] for row in rows]

    def run_page(self, limit=25, offset=0, status=None, query=None):
        where, params = self._run_filters(status, query)
        with self.lock:
            total = self.connection.execute("SELECT COUNT(*)" + self._RUN_JOIN + where, params).fetchone()[0]
            overall = self.connection.execute("SELECT COUNT(*), SUM(CASE WHEN json_extract(document, '$.status') IN ('queued','running') THEN 1 ELSE 0 END) FROM runs").fetchone()
            rows = self.connection.execute(
                """SELECT r.id, json_extract(r.document, '$.status') AS status,
                       json_extract(r.document, '$.created_at') AS created_at,
                       json_extract(r.document, '$.models') AS models,
                       coalesce(json_extract(r.document, '$.total'), 0) AS total,
                       coalesce(json_extract(r.document, '$.completed'), 0) AS completed,
                       coalesce(json_extract(r.document, '$.profile_name'), p.name) AS profile_name,
                       p.id IS NOT NULL AS profile_exists,
                       json_extract(r.document, '$.protocol') AS protocol
                """ + self._RUN_JOIN + where + " ORDER BY json_extract(r.document, '$.created_at') DESC, r.rowid DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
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
        return {"items": items, "total": total, "overall_total": overall[0], "live_total": overall[1] or 0, "limit": limit, "offset": offset}

    def interrupt_runs(self):
        # 启动恢复只解析在途报告，不受旧列表 200 条上限影响。
        with self.lock:
            rows = self.connection.execute("SELECT document FROM runs WHERE json_extract(document, '$.status') IN ('queued','running')").fetchall()
        for row in rows:
            run = json.loads(row[0])
            run["status"] = "interrupted"
            run["finished_at"] = utcnow()
            self.save_run(run)

    def delete_run(self, run_id):
        with self.lock, self.connection:
            self.connection.execute("DELETE FROM runs WHERE id=?", (run_id,))

    def fingerprint_references(self):
        with self.lock:
            rows = self.connection.execute("SELECT json_extract(document, '$.fingerprint_version') AS version, COUNT(*) AS count FROM runs GROUP BY version").fetchall()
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
