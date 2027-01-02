"""SQLite storage. Every account and project belongs to one user; queries always filter by user_id.

ponytail: one SQLite file and one connection behind one lock. FastAPI runs plain `def` routes in worker
threads, so every use takes the lock; a batch holds it for its whole transaction. Enough for one server;
move to Postgres when Cloudhop runs on more than one machine.
"""
import contextlib
import hashlib
from itertools import pairwise
import os
import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, github_id INTEGER UNIQUE, login TEXT NOT NULL, name TEXT, email TEXT, avatar_url TEXT,
  created_at INTEGER NOT NULL, last_login_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS accounts (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL, data TEXT NOT NULL DEFAULT '{}', secret_enc TEXT, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL, provider TEXT NOT NULL DEFAULT 'github', repo TEXT NOT NULL, account_id TEXT NOT NULL, report_hash TEXT NOT NULL,
  clouds TEXT NOT NULL DEFAULT '{}', active TEXT, previous TEXT, url TEXT, pr_url TEXT, portability TEXT, created_at INTEGER NOT NULL,
  UNIQUE (user_id, repo));
CREATE TABLE IF NOT EXISTS sessions (id_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, agent TEXT, created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS accounts_by_user ON accounts (user_id);
CREATE INDEX IF NOT EXISTS projects_by_user ON projects (user_id);
CREATE INDEX IF NOT EXISTS sessions_by_user ON sessions (user_id);
CREATE TABLE IF NOT EXISTS reports (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL, at INTEGER NOT NULL, event TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS checks (project_id TEXT NOT NULL, at INTEGER NOT NULL, ok INTEGER NOT NULL, status INTEGER, ms INTEGER);
CREATE INDEX IF NOT EXISTS checks_by_project ON checks (project_id, at);
-- The cleanup every 5 minutes finds old checks by time alone, and would read the whole table without this.
CREATE INDEX IF NOT EXISTS checks_by_time ON checks (at);
-- Failed checks are few. The logs find outages from these instead of reading a week of good ones.
CREATE INDEX IF NOT EXISTS checks_down ON checks (project_id, at) WHERE ok = 0;
CREATE INDEX IF NOT EXISTS reports_by_project ON reports (project_id, at);
-- For the same cleanup, as checks_by_time.
CREATE INDEX IF NOT EXISTS reports_by_time ON reports (at);
CREATE INDEX IF NOT EXISTS reports_chain_order ON reports (project_id, id);
CREATE TABLE IF NOT EXISTS project_secrets (project_id TEXT NOT NULL, name TEXT NOT NULL, value_enc TEXT NOT NULL, created_at INTEGER NOT NULL, PRIMARY KEY (project_id, name));
CREATE TABLE IF NOT EXISTS moves (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, created_at INTEGER NOT NULL, status TEXT NOT NULL, plan TEXT NOT NULL, state TEXT NOT NULL DEFAULT '{}');
-- Home and Projects read each project's newest move.
CREATE INDEX IF NOT EXISTS moves_by_project ON moves (project_id, created_at);
-- One row per approved pipeline action. Its id travels through the pipeline and back in the report, so only the run a
-- person approved can change where the app runs, and only once.
CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, action TEXT NOT NULL, cloud TEXT NOT NULL, source TEXT NOT NULL,
  requested_by TEXT NOT NULL, at INTEGER NOT NULL, status TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS runs_by_project ON runs (project_id, at);
-- Personal tokens for AI assistants that connect over MCP. Only the hash is stored; they read and propose, never approve.
CREATE TABLE IF NOT EXISTS mcp_tokens (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, name TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,
  created_at INTEGER NOT NULL, last_used_at INTEGER);
CREATE INDEX IF NOT EXISTS mcp_tokens_by_user ON mcp_tokens (user_id);
-- Operator log: problems in Cloudhop itself (see oplog.py). Redacted on write, capped by row count and age.
CREATE TABLE IF NOT EXISTS ops_log (id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, kind TEXT NOT NULL, route TEXT, message TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS ops_log_by_kind ON ops_log (kind, id);
"""
# Columns added after the first release. SQLite cannot add them in CREATE TABLE IF NOT EXISTS, so add when missing.
COLUMNS = {'projects': [('kind', "TEXT NOT NULL DEFAULT 'cloud'"), ('hosting', "TEXT NOT NULL DEFAULT '{}'"), ('health_path', "TEXT NOT NULL DEFAULT '/'"),
                         # Clouds still billed for this project, as JSON: a list, or null when unknown. NULL (never set) is
                         # worked out once from the reports; see main.billed_servers.
                         ('servers', 'TEXT'),
                         # When the install that is running now started, so a second one cannot start beside it.
                         ('installing_at', 'INTEGER')],
           # Hash of this row and the project's previous row, so an edited or removed row shows. See verify_chain.
           'reports': [('chain', 'TEXT')]}
# Runs after every insert into reports, whoever writes it.
CHAIN_TRIGGER = """CREATE TRIGGER IF NOT EXISTS reports_chain AFTER INSERT ON reports BEGIN
  UPDATE reports SET chain = chain_hash((SELECT chain FROM reports WHERE project_id = NEW.project_id AND id < NEW.id ORDER BY id DESC LIMIT 1),
                                        NEW.id, NEW.project_id, NEW.at, NEW.event, NEW.data) WHERE id = NEW.id;
END;"""


def chain_hash(previous, row_id, project_id, at, event, data):
    # ponytail: a plain hash, so someone with write access to the database can rebuild the whole chain. The head that
    # verify_chain returns, saved outside Cloudhop, catches that; an HMAC keyed outside the database would too.
    return hashlib.sha256('\n'.join(map(str, (previous or '', row_id, project_id, at, event, data))).encode()).hexdigest()

_conn = None
_lock = threading.RLock()


def connect(path=None):
    """Opens (and creates) the database. DATABASE_PATH picks the file; ':memory:' is for tests."""
    global _conn
    path = path or os.environ.get('DATABASE_PATH') or str(Path(__file__).resolve().parent.parent / 'data' / 'cloudhop.db')
    if path != ':memory:':
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    _conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    _conn.row_factory = lambda cursor, row: {column[0]: row[index] for index, column in enumerate(cursor.description)}
    _conn.create_function('chain_hash', 6, chain_hash, deterministic=True)
    _conn.execute('PRAGMA journal_mode=WAL')
    _conn.executescript(SCHEMA)
    for table, columns in COLUMNS.items():
        have = {row['name'] for row in _conn.execute(f'PRAGMA table_info({table})').fetchall()}
        for column, spec in columns:
            if column not in have:
                _conn.execute(f'ALTER TABLE {table} ADD COLUMN {column} {spec}')
    _conn.execute(CHAIN_TRIGGER)
    return _conn


def verify_chain(project_id):
    """Recomputes a project's activity chain. Rows from before the chain existed are skipped, and the oldest kept row is
    trusted as the start, since older rows are pruned. head is the newest hash: saved elsewhere, it also catches rows
    removed from the end or a chain rebuilt from scratch."""
    rows = all('SELECT id, project_id, at, event, data, chain FROM reports WHERE project_id = ? AND chain IS NOT NULL ORDER BY id', project_id)
    for previous, row in pairwise(rows):
        if row['chain'] != chain_hash(previous['chain'], row['id'], row['project_id'], row['at'], row['event'], row['data']):
            return {'ok': False, 'rows': len(rows), 'brokenAt': row['id'], 'head': rows[-1]['chain']}
    return {'ok': True, 'rows': len(rows), 'head': rows[-1]['chain'] if rows else None}


def conn():
    return _conn or connect()


def one(sql, *args):
    with _lock:
        return conn().execute(sql, args).fetchone()


def all(sql, *args):  # noqa: A001 - reads naturally at call sites: db.all(...)
    with _lock:
        return conn().execute(sql, args).fetchall()


def run(sql, *args):
    """Returns the number of rows changed, so callers can tell whether a conditional update won."""
    with _lock:
        return conn().execute(sql, args).rowcount


@contextlib.contextmanager
def locked():
    """For a read and the writes that depend on it: nothing else can write in between, in this process or in another one
    that uses the same file. All of it is saved, or none when it raises. Never await inside.
    Only the outermost block does that: one inside it is part of it, so catching an error from an inner block keeps what
    the inner block had already written."""
    with _lock:
        connection = conn()
        if connection.in_transaction:  # Already inside a locked() block, which saves everything at its end.
            yield
            return
        with connection:
            connection.execute('BEGIN IMMEDIATE')
            yield


def batch(statements):
    """Runs (sql, args) pairs in one transaction."""
    with locked():
        for sql, args in statements:
            conn().execute(sql, args)
