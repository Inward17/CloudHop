"""Builds a fresh, throwaway Cloudhop database for load tests: the local admin with 20 projects, 7 days of uptime checks
every 5 minutes, and 30 days of cost reports. A separate user owns 100 report-only projects that accept the report
tokens `load-report-token-0` to `-99`, so load.js can send reports without reaching the per-project hourly cap and the
dashboard numbers do not change.

The path must not exist yet: every run starts from the same data. Delete the old file (and its -wal and -shm files) first.

Usage, from backend/: python scripts/loadtest/seed.py <new database path>
"""
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cloudhop import db  # noqa: E402
from cloudhop.store import sha256  # noqa: E402

PROJECTS = 20
REPORT_PROJECTS = 100  # Must match REPORT_PROJECTS in load.js.
DAY = 86_400_000


def seed(path):
    conn = db.connect(path)
    now = int(time.time() * 1000)
    conn.execute("INSERT OR IGNORE INTO users (id, login, name, created_at, last_login_at) VALUES ('local-admin', 'admin', 'Local admin', ?, ?)", (now, now))
    checks, reports = [], []
    for index in range(PROJECTS):
        project = f'p{index:02}'
        # url stays NULL, so the background job never calls out to the internet.
        conn.execute("""INSERT OR REPLACE INTO projects (id, user_id, repo, account_id, report_hash, clouds, active, created_at)
                        VALUES (?, 'local-admin', ?, 'acct', ?, '{"aws":{}}', 'aws', ?)""", (project, f'demo-org/app{index}', sha256(f'unused-{index}'), now - 30 * DAY))
        for step in range(7 * 288):
            ok = 0 if random.random() < 0.01 else 1
            checks.append((project, now - step * 300_000, ok, 200 if ok else 503, random.randint(60, 180) if ok else None))
        for day in range(30):
            reports.append((project, now - day * DAY, 'report', json.dumps({'event': 'report', 'cloud': 'aws', 'costMonthToDate': round(5 - day * 0.1, 2)})))
    conn.execute("INSERT INTO users (id, login, name, created_at, last_login_at) VALUES ('load-reporter', 'reporter', 'Load reporter', ?, ?)", (now, now))
    for index in range(REPORT_PROJECTS):
        conn.execute("""INSERT INTO projects (id, user_id, repo, account_id, report_hash, clouds, active, created_at)
                        VALUES (?, 'load-reporter', ?, 'acct', ?, '{"aws":{}}', 'aws', ?)""", (f'r{index:03}', f'demo-org/report{index}', sha256(f'load-report-token-{index}'), now))
    conn.executemany('INSERT INTO checks (project_id, at, ok, status, ms) VALUES (?, ?, ?, ?, ?)', checks)
    conn.executemany('INSERT INTO reports (project_id, at, event, data) VALUES (?, ?, ?, ?)', reports)
    print(f'Seeded {PROJECTS} projects, {REPORT_PROJECTS} report-only projects, {len(checks)} checks and {len(reports)} reports in {path}')


if __name__ == '__main__':
    if len(sys.argv) != 2 or sys.argv[1] == ':memory:':
        sys.exit('Usage: python scripts/loadtest/seed.py <new database path>')
    if Path(sys.argv[1]).exists():
        sys.exit(f'{sys.argv[1]} already exists. Delete it (and its -wal and -shm files) so the run starts from fresh data.')
    seed(sys.argv[1])
