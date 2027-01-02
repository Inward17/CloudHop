"""The 5-minute background job checks many sites, but only a few at a time."""
import asyncio
from datetime import datetime, timezone

import pytest

from cloudhop import db, jobs


@pytest.fixture(autouse=True)
def fresh_db():
    db.connect(':memory:')


def test_uptime_checks_run_a_limited_number_at_a_time(monkeypatch):
    total = jobs.CHECK_CONCURRENCY * 3
    for index in range(total):
        db.run("INSERT INTO projects (id, user_id, repo, account_id, report_hash, url, created_at) VALUES (?, 'u', ?, 'a', 'h', 'http://site.example', 1)",
               f'p{index}', f'o/r{index}')
    running, peak, checked = 0, 0, []

    async def slow_check(row):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01)
        running -= 1
        checked.append(row['id'])

    monkeypatch.setattr(jobs, 'check_site', slow_check)
    asyncio.run(jobs.scheduled())
    assert len(checked) == total
    assert peak == jobs.CHECK_CONCURRENCY


def test_daily_reports_have_their_own_limit_and_do_not_hold_uptime_check_slots(monkeypatch):
    total = jobs.CHECK_CONCURRENCY * 2
    for index in range(total):
        db.run("""INSERT INTO projects (id, user_id, repo, account_id, report_hash, url, active, kind, created_at)
                  VALUES (?, 'u', ?, 'a', 'h', 'http://site.example', 'aws', 'cloud', 1)""", f'p{index}', f'o/r{index}')
    state = {'checks': 0, 'reports': 0, 'peak_reports': 0, 'peak_both': 0}

    def note():
        state['peak_reports'] = max(state['peak_reports'], state['reports'])
        state['peak_both'] = max(state['peak_both'], state['checks'] + state['reports'])

    async def check(_row):
        state['checks'] += 1
        note()
        await asyncio.sleep(0.01)
        state['checks'] -= 1

    async def report(_row, _when):
        state['reports'] += 1
        note()
        await asyncio.sleep(0.05)
        state['reports'] -= 1

    monkeypatch.setattr(jobs, 'check_site', check)
    monkeypatch.setattr(jobs, 'daily_report', report)
    asyncio.run(jobs.scheduled(int(datetime(2026, 12, 10, 7, tzinfo=timezone.utc).timestamp() * 1000)))
    assert state['peak_reports'] == jobs.REPORT_CONCURRENCY
    assert state['peak_both'] > jobs.CHECK_CONCURRENCY, 'running reports must not use up uptime check slots'


def test_old_rows_go_in_small_batches_that_let_requests_in_between(monkeypatch):
    monkeypatch.setattr(jobs, 'PRUNE_ROWS', 10)
    for at in range(35):
        db.run("INSERT INTO checks (project_id, at, ok) VALUES ('p', ?, 1)", at)
        db.run("INSERT INTO reports (project_id, at, event, data) VALUES ('p', ?, 'verified', '{}')", at)

    async def main():
        turns = 0

        async def someone_else():
            nonlocal turns
            while True:
                turns += 1
                await asyncio.sleep(0)
        other = asyncio.create_task(someone_else())
        for table in ('checks', 'reports'):
            await jobs.prune(table, 30)
        other.cancel()
        return turns
    assert asyncio.run(main()) >= 6, 'other work runs between batches'
    for table in ('checks', 'reports'):
        assert [row['at'] for row in db.all(f'SELECT at FROM {table} ORDER BY at')] == [30, 31, 32, 33, 34]
        plan = db.all(f'EXPLAIN QUERY PLAN SELECT rowid FROM {table} WHERE at < ? LIMIT 10', 1)
        assert 'USING COVERING INDEX' in plan[0]['detail'], 'finding old rows never reads the whole table'
