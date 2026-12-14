"""Builds a throwaway Cloudhop database for load tests: the local admin with 20 projects, 7 days of uptime checks
every 5 minutes, and 30 days of cost reports. Project p00 accepts the report token `load-report-token`.

Usage, from backend/: python scripts/loadtest/seed.py <database path>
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
DAY = 86_400_000


def seed(path):
    conn = db.connect(path)
    now = int(time.time() * 1000)
    conn.execute("INSERT OR IGNORE INTO users (id, login, name, created_at, last_login_at) VALUES ('local-admin', 'admin', 'Local admin', ?, ?)", (now, now))
    checks, reports = [], []
    for index in range(PROJECTS):
        project = f'p{index:02}'
        token = 'load-report-token' if index == 0 else f'unused-{index}'
        # url stays NULL, so the background job never calls out to the internet.
        conn.execute("""INSERT OR REPLACE INTO projects (id, user_id, repo, account_id, report_hash, clouds, active, created_at)
                        VALUES (?, 'local-admin', ?, 'acct', ?, '{"aws":{}}', 'aws', ?)""", (project, f'demo-org/app{index}', sha256(token), now - 30 * DAY))
        for step in range(7 * 288):
            ok = 0 if random.random() < 0.01 else 1
            checks.append((project, now - step * 300_000, ok, 200 if ok else 503, random.randint(60, 180) if ok else None))
        for day in range(30):
            reports.append((project, now - day * DAY, 'report', json.dumps({'event': 'report', 'cloud': 'aws', 'costMonthToDate': round(5 - day * 0.1, 2)})))
    conn.executemany('INSERT INTO checks (project_id, at, ok, status, ms) VALUES (?, ?, ?, ?, ?)', checks)
    conn.executemany('INSERT INTO reports (project_id, at, event, data) VALUES (?, ?, ?, ?)', reports)
    print(f'Seeded {PROJECTS} projects, {len(checks)} checks and {len(reports)} reports in {path}')


if __name__ == '__main__':
    if len(sys.argv) != 2 or sys.argv[1] == ':memory:':
        sys.exit('Usage: python scripts/loadtest/seed.py <database path>')
    seed(sys.argv[1])
