import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path


def utcnow():
    return datetime.now(timezone.utc).isoformat()


class Storage:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, check_same_thread=False)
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
        with self.lock:
            return [json.loads(row[0]) for row in self.connection.execute("SELECT document FROM runs ORDER BY rowid DESC LIMIT 200")]

    def interrupt_runs(self):
        for run in self.runs():
            if run["status"] in {"queued", "running"}:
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
