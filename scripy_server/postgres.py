"""PostgreSQL transport for the store's deliberately small SQL dialect.

Write transactions take a database-wide advisory lock, preserving SQLite's
single-writer quota, queue-claim and lease semantics across API processes.
Values always remain separately bound parameters.
"""
from contextlib import contextmanager
import re
import sqlite3


class Row(dict):
    def __getitem__(self, key):
        return tuple(self.values())[key] if isinstance(key, int) else super().__getitem__(key)


def row_factory(cursor):
    names = [column.name for column in cursor.description] if cursor.description else []
    return lambda values: Row(zip(names, values))


def translate(query, parameters=False):
    query = query.replace('length(CAST(payload AS BLOB))', 'octet_length(payload)')
    query = query.replace('instr(lower(payload),lower(?))', 'strpos(lower(payload),lower(?))')
    if query.startswith('INSERT OR IGNORE INTO records'):
        query = query.replace('INSERT OR IGNORE', 'INSERT', 1) + ' ON CONFLICT(job,identity) DO NOTHING'
    # The SQL is application-owned. Skip quoted strings/identifiers when binding.
    parts = re.split(r"('(?:''|[^'])*'|\"(?:\"\"|[^\"])*\")", query)
    if parameters:
        parts = [part.replace('%', '%%') for part in parts]
        parts[::2] = [part.replace('?', '%s') for part in parts[::2]]
    return ''.join(parts)


class Cursor:
    def __init__(self, cursor, lastrowid=None):
        self.cursor, self.lastrowid = cursor, lastrowid
    @property
    def rowcount(self): return self.cursor.rowcount
    def fetchone(self): return self.cursor.fetchone()
    def fetchall(self): return self.cursor.fetchall()
    def __iter__(self): return iter(self.cursor)


class Connection:
    def __init__(self, connection): self.connection = connection
    def execute(self, query, params=()):
        if query == 'PRAGMA user_version':
            return self.execute('SELECT version FROM scripy_schema WHERE id=1')
        if query == 'PRAGMA journal_mode=WAL' or query == 'BEGIN IMMEDIATE':
            return self.execute('SELECT 1')
        if query == 'PRAGMA table_info(jobs)':
            return self.execute("SELECT ordinal_position,column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='jobs'")
        if query == 'PRAGMA user_version=4':
            return self.execute('UPDATE scripy_schema SET version=4 WHERE id=1')
        returning = query.startswith('INSERT INTO audit(')
        if returning: query += ' RETURNING id'
        sql = translate(query, bool(params))
        try:
            cursor = self.connection.execute(sql, tuple(params) if params else None)
        except Exception as exc:
            import psycopg
            if isinstance(exc, psycopg.IntegrityError):
                raise sqlite3.IntegrityError('Saved-data constraint violation.') from None
            raise
        return Cursor(cursor, cursor.fetchone()[0] if returning else None)
    def executescript(self, script):
        script = script.replace('INTEGER PRIMARY KEY AUTOINCREMENT', 'BIGSERIAL PRIMARY KEY')
        script = re.sub(r'\bREAL\b', 'DOUBLE PRECISION', script)
        for statement in script.split(';'):
            if statement.strip(): self.execute(statement)


class Postgres:
    def __init__(self, url): self.url = url
    @contextmanager
    def connection(self, write=False, initialize=False):
        import psycopg
        try:
            db = psycopg.connect(self.url, connect_timeout=10, row_factory=row_factory,
                options='-c statement_timeout=15000 -c lock_timeout=10000', prepare_threshold=None)
        except psycopg.Error:
            raise RuntimeError('The saved-data database is unavailable. Check the private database configuration.') from None
        try:
            with db:
                if write or initialize:
                    db.execute('SELECT pg_advisory_xact_lock(1935895929)')
                if initialize:
                    db.execute('CREATE TABLE IF NOT EXISTS scripy_schema (id INTEGER PRIMARY KEY, version INTEGER NOT NULL)')
                    db.execute('INSERT INTO scripy_schema VALUES (1,0) ON CONFLICT(id) DO NOTHING')
                yield Connection(db)
        finally:
            db.close()
