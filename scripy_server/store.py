"""SQLite durable queue with workspace ownership and fenced worker leases."""
from contextlib import contextmanager
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sqlite3
import time
import uuid

from scripy_core import record_key

TERMINAL = {"succeeded", "partial", "failed", "cancelled"}


class Conflict(ValueError):
    pass


class LostLease(RuntimeError):
    pass


class Store:
    def __init__(self, path):
        self.postgres = None
        if str(path).startswith(('postgresql://', 'postgres://')):
            from .postgres import Postgres
            self.postgres = Postgres(str(path))
            self.path = str(path)
        else:
            self.path = Path(path)
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection(initialize=True) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] > 4:
                raise ValueError("This database needs a newer Scripy version.")
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, config TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued', created REAL NOT NULL, updated REAL NOT NULL,
                    lease_owner TEXT, lease_until REAL, cancel INTEGER NOT NULL DEFAULT 0,
                    checkpoint TEXT NOT NULL DEFAULT '{}', pages INTEGER NOT NULL DEFAULT 0,
                    row_count INTEGER NOT NULL DEFAULT 0, errors TEXT NOT NULL DEFAULT '[]',
                    limited INTEGER NOT NULL DEFAULT 0, recoveries INTEGER NOT NULL DEFAULT 0, idem TEXT, fingerprint TEXT NOT NULL,
                    UNIQUE(owner,idem)
                );
                CREATE INDEX IF NOT EXISTS jobs_owner ON jobs(owner, created DESC);
                CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(status,created);
                CREATE TABLE IF NOT EXISTS records (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                    identity TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
                    UNIQUE(job,identity)
                );
                CREATE INDEX IF NOT EXISTS records_job ON records(job,seq);
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                    at REAL NOT NULL, message TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS events_job ON events(job,seq);
                CREATE TABLE IF NOT EXISTS workers (id TEXT PRIMARY KEY, heartbeat REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS submissions (owner TEXT NOT NULL, at REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, action TEXT NOT NULL,
                    actor TEXT NOT NULL, method TEXT NOT NULL, path TEXT NOT NULL, status INTEGER NOT NULL,
                    resource TEXT NOT NULL, peer TEXT NOT NULL, user_agent TEXT NOT NULL,
                    request_id TEXT NOT NULL, duration_ms INTEGER NOT NULL, details TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS audit_at ON audit(at);
                CREATE INDEX IF NOT EXISTS audit_action ON audit(action,id);
                CREATE TABLE IF NOT EXISTS admin_sessions (
                    digest TEXT PRIMARY KEY, key_version TEXT NOT NULL, expires REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS admin_attempts (peer TEXT NOT NULL, at REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
                    recovery_digest TEXT NOT NULL, created REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS user_sessions (
                    digest TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    expires REAL NOT NULL, created REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS user_session_owner ON user_sessions(user_id,created);
                CREATE TABLE IF NOT EXISTS user_auth_attempts (
                    kind TEXT NOT NULL, peer TEXT NOT NULL, subject TEXT NOT NULL, at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS user_auth_at ON user_auth_attempts(at);
            """)
            db.execute("BEGIN IMMEDIATE")
            if "recoveries" not in {row[1] for row in db.execute("PRAGMA table_info(jobs)")}:
                db.execute("ALTER TABLE jobs ADD COLUMN recoveries INTEGER NOT NULL DEFAULT 0")
            db.execute("PRAGMA user_version=4")

    @contextmanager
    def connection(self, write=False, initialize=False):
        if self.postgres:
            with self.postgres.connection(write=write, initialize=initialize) as db:
                yield db
            return
        db = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=10000")
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def decode(row, detailed=False):
        if row is None:
            return None
        result = {key: row[key] for key in ("id", "status", "created", "updated", "pages", "row_count", "limited")}
        result["config"] = json.loads(row["config"])
        result["errors"] = json.loads(row["errors"])
        if detailed:
            result["checkpoint"] = json.loads(row["checkpoint"])
        return result

    def create(self, owner, config, *, idempotency=None, max_active=5, max_jobs=100):
        document = asdict(config)
        encoded = json.dumps(document, sort_keys=True)
        fingerprint = hashlib.sha256(encoded.encode()).hexdigest()
        now = time.time()
        with self.connection(write=True) as db:
            if idempotency:
                existing = db.execute("SELECT * FROM jobs WHERE owner=? AND idem=?", (owner, idempotency)).fetchone()
                if existing:
                    if existing["fingerprint"] != fingerprint:
                        raise Conflict("This submission ID was already used with different settings.")
                    return self.decode(existing)
            if db.execute("SELECT count(*) FROM jobs WHERE owner=? AND status NOT IN ('succeeded','partial','failed','cancelled')", (owner,)).fetchone()[0] >= max_active:
                raise Conflict("Your workspace queue is full. Wait for a collection to finish or cancel a queued job.")
            if db.execute("SELECT count(*) FROM jobs WHERE owner=?", (owner,)).fetchone()[0] >= max_jobs:
                raise Conflict("Your saved-job quota is full. Export and delete old jobs first.")
            db.execute("DELETE FROM submissions WHERE at<?", (now-60,))
            if db.execute("SELECT count(*) FROM submissions WHERE owner=?", (owner,)).fetchone()[0] >= 10:
                raise Conflict("Too many collections submitted. Try again in a minute.")
            db.execute("INSERT INTO submissions VALUES (?,?)", (owner, now))
            identifier = uuid.uuid4().hex
            db.execute("INSERT INTO jobs (id,owner,config,created,updated,idem,fingerprint) VALUES (?,?,?,?,?,?,?)",
                (identifier, owner, encoded, now, now, idempotency, fingerprint))
            return self.decode(db.execute("SELECT * FROM jobs WHERE id=?", (identifier,)).fetchone())

    def get(self, owner, identifier, detailed=False):
        with self.connection() as db:
            return self.decode(db.execute("SELECT * FROM jobs WHERE owner=? AND id=?", (owner, identifier)).fetchone(), detailed)

    def jobs(self, owner):
        with self.connection() as db:
            return [self.decode(row) for row in db.execute("SELECT * FROM jobs WHERE owner=? ORDER BY created DESC LIMIT 1000", (owner,))]

    def claim(self, worker, lease=30):
        now = time.time()
        with self.connection(write=True) as db:
            # Expired workers can be recovered without taking a live worker's lease.
            db.execute("""UPDATE jobs SET
                status=CASE WHEN cancel=1 THEN 'cancelled' WHEN recoveries>=2 THEN CASE WHEN row_count>0 THEN 'partial' ELSE 'failed' END ELSE 'queued' END,
                errors=CASE WHEN cancel=0 AND recoveries>=2 THEN ? ELSE errors END,
                recoveries=recoveries+1,updated=?,lease_owner=NULL,lease_until=NULL
                WHERE status IN ('running','cancelling') AND lease_until<?""",
                (json.dumps(["The worker repeatedly stopped before completion. Saved records are retained. Review worker resources before resuming."]),now,now))
            row = db.execute("SELECT * FROM jobs WHERE status='queued' AND cancel=0 ORDER BY created LIMIT 1").fetchone()
            if not row:
                return None
            db.execute("UPDATE jobs SET status='running',lease_owner=?,lease_until=?,updated=? WHERE id=?", (worker, now+lease, now, row["id"]))
            from .audit import AuditStore
            AuditStore(self).emit('collection.started',actor='worker',resource=row['id'],status=200,db=db)
            return self.decode(db.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone(), True)

    @staticmethod
    def fence(db, identifier, worker):
        row = db.execute("SELECT * FROM jobs WHERE id=? AND lease_owner=? AND status IN ('running','cancelling') AND lease_until>?", (identifier, worker, time.time())).fetchone()
        if not row:
            raise LostLease("Worker no longer owns this job.")
        return row

    def heartbeat(self, worker, identifier=None):
        now = time.time()
        with self.connection(write=True) as db:
            db.execute("INSERT INTO workers VALUES (?,?) ON CONFLICT(id) DO UPDATE SET heartbeat=excluded.heartbeat", (worker, now))
            if identifier:
                row = self.fence(db, identifier, worker)
                db.execute("UPDATE jobs SET lease_until=?,updated=? WHERE id=?", (now+30, now, identifier))
                return bool(row["cancel"])
        return False

    def worker_ready(self):
        with self.connection() as db:
            return db.execute("SELECT 1 FROM workers WHERE heartbeat>? LIMIT 1", (time.time()-45,)).fetchone() is not None

    def add_records(self, identifier, worker, records):
        with self.connection(write=True) as db:
            job = self.fence(db, identifier, worker)
            remaining = json.loads(job["config"])["max_records"]-job["row_count"]
            size = db.execute("SELECT coalesce(sum(length(CAST(payload AS BLOB))),0) FROM records WHERE job=?", (identifier,)).fetchone()[0]
            for record in records:
                if remaining <= 0:
                    break
                payload = json.dumps(record, ensure_ascii=False)
                if len(record) > 200 or len(payload.encode("utf-8")) > 262144:
                    raise ValueError("A record exceeds 200 columns or 256 KB. Select narrower fields or a JSON pointer.")
                if size+len(payload.encode("utf-8")) > 32*1024*1024:
                    raise ValueError("This collection reached its 32 MB saved-data budget. Export saved records and narrow the source or fields.")
                cursor = db.execute("INSERT OR IGNORE INTO records(job,identity,kind,payload) VALUES (?,?,?,?)",
                    (identifier, record_key(record), str(record.get("Type", "Other")), payload))
                remaining -= cursor.rowcount
                size += len(payload.encode("utf-8"))*cursor.rowcount
            db.execute("UPDATE jobs SET row_count=(SELECT count(*) FROM records WHERE job=?),updated=? WHERE id=?", (identifier, time.time(), identifier))

    def checkpoint(self, identifier, worker, state):
        with self.connection(write=True) as db:
            self.fence(db, identifier, worker)
            db.execute("UPDATE jobs SET checkpoint=?,pages=?,updated=? WHERE id=?", (json.dumps(state), state["pages"], time.time(), identifier))

    def event(self, identifier, worker, message):
        with self.connection(write=True) as db:
            self.fence(db, identifier, worker)
            db.execute("INSERT INTO events(job,at,message) VALUES (?,?,?)", (identifier, time.time(), str(message)[:3000]))
            db.execute("DELETE FROM events WHERE job=? AND seq NOT IN (SELECT seq FROM events WHERE job=? ORDER BY seq DESC LIMIT 1000)", (identifier, identifier))

    def finish(self, identifier, worker, status, *, errors=None, limited=False, pages=0):
        with self.connection(write=True) as db:
            self.fence(db, identifier, worker)
            db.execute("UPDATE jobs SET status=?,errors=?,limited=?,pages=?,updated=?,lease_owner=NULL,lease_until=NULL WHERE id=?",
                (status, json.dumps(errors or []), int(limited), pages, time.time(), identifier))
            from .audit import AuditStore
            AuditStore(self).emit('collection.finished',actor='worker',resource=identifier,status=200,
                details={'outcome':status,'pages':pages,'limited':bool(limited),'error_count':len(errors or [])},db=db)

    def cancel(self, owner, identifier):
        with self.connection(write=True) as db:
            row = db.execute("SELECT * FROM jobs WHERE owner=? AND id=?", (owner, identifier)).fetchone()
            if not row:
                return None
            status = row["status"]
            if status not in TERMINAL:
                status = "cancelled" if status == "queued" else "cancelling"
                db.execute("UPDATE jobs SET cancel=1,status=?,updated=? WHERE id=?", (status, time.time(), identifier))
            return self.decode(db.execute("SELECT * FROM jobs WHERE id=?", (identifier,)).fetchone())

    def resume(self, owner, identifier, max_active=5):
        with self.connection(write=True) as db:
            row = db.execute("SELECT * FROM jobs WHERE owner=? AND id=?", (owner, identifier)).fetchone()
            if not row:
                return None
            if row["status"] not in ("cancelled", "failed", "partial"):
                raise Conflict("Only stopped, failed or partial collections can be resumed.")
            if db.execute("SELECT count(*) FROM jobs WHERE owner=? AND status IN ('queued','running','cancelling')", (owner,)).fetchone()[0] >= max_active:
                raise Conflict("Your workspace queue is full.")
            state = json.loads(row["checkpoint"])
            if not state.get("pending"):
                state = {}
            db.execute("UPDATE jobs SET status='queued',cancel=0,recoveries=0,errors='[]',checkpoint=?,updated=? WHERE id=?", (json.dumps(state), time.time(), identifier))
            return self.decode(db.execute("SELECT * FROM jobs WHERE id=?", (identifier,)).fetchone())

    def delete(self, owner, identifier):
        with self.connection(write=True) as db:
            row = db.execute("SELECT status FROM jobs WHERE owner=? AND id=?", (owner, identifier)).fetchone()
            if not row:
                return False
            if row["status"] not in TERMINAL:
                raise Conflict("Stop the collection before deleting it.")
            db.execute("DELETE FROM jobs WHERE owner=? AND id=?", (owner, identifier))
            return True

    def rows(self, identifier, *, after=0, limit=200, query="", kind=""):
        filters, values = ["job=?", "seq>?"], [identifier, after]
        if query:
            filters.append("instr(lower(payload),lower(?))>0")
            values.append(query)
        if kind:
            filters.append("kind=?")
            values.append(kind)
        with self.connection() as db:
            items, size = [], 0
            for row in db.execute("SELECT seq,payload FROM records WHERE " + " AND ".join(filters) + " ORDER BY seq LIMIT ?", [*values, limit]):
                size += len(row["payload"].encode("utf-8"))
                if items and size > 1024*1024:
                    break
                items.append({"cursor": row["seq"], "record": json.loads(row["payload"])})
            return items

    def snapshot(self, identifier):
        with self.connection() as db:
            return db.execute("SELECT coalesce(max(seq),0) FROM records WHERE job=?", (identifier,)).fetchone()[0]

    def all_rows(self, identifier, query="", kind="", upper=None):
        upper = self.snapshot(identifier) if upper is None else upper
        after = 0
        while batch := self.rows(identifier, after=after, query=query, kind=kind, limit=200):
            for row in batch:
                if row["cursor"] > upper:
                    return
                yield row["record"]
            after = batch[-1]["cursor"]

    def counts(self, identifier):
        with self.connection() as db:
            return {row[0]: row[1] for row in db.execute("SELECT kind,count(*) FROM records WHERE job=? GROUP BY kind", (identifier,))}

    def events(self, identifier, after=0):
        with self.connection() as db:
            return [dict(row) for row in db.execute("SELECT seq,at,message FROM events WHERE job=? AND seq>? ORDER BY seq LIMIT 200", (identifier, after))]

    def cleanup(self, days, audit_days=30, account_days=0):
        with self.connection(write=True) as db:
            db.execute("DELETE FROM jobs WHERE owner NOT LIKE 'user:%' AND status IN ('succeeded','partial','failed','cancelled') AND updated<?", (time.time()-days*86400,))
            if account_days:
                db.execute("DELETE FROM jobs WHERE owner LIKE 'user:%' AND status IN ('succeeded','partial','failed','cancelled') AND updated<?", (time.time()-account_days*86400,))
            db.execute("DELETE FROM workers WHERE heartbeat<?", (time.time()-3600,))
            db.execute("DELETE FROM audit WHERE at<?", (time.time()-audit_days*86400,))
            db.execute("DELETE FROM admin_sessions WHERE expires<?", (time.time(),))
            db.execute("DELETE FROM user_sessions WHERE expires<?", (time.time(),))
            db.execute("DELETE FROM user_auth_attempts WHERE at<?", (time.time()-86400,))
