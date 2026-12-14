"""The 5-minute background job checks many sites, but only a few at a time."""
import asyncio
from datetime import datetime, timezone

import pytest

from cloudhop import db, main


@pytest.fixture(autouse=True)
def fresh_db():
    db.connect(':memory:')


def test_uptime_checks_run_a_limited_number_at_a_time(monkeypatch):
    total = main.CHECK_CONCURRENCY * 3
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

    monkeypatch.setattr(main, 'check_site', slow_check)
    asyncio.run(main.scheduled())
    assert len(checked) == total
    assert peak == main.CHECK_CONCURRENCY


def test_daily_reports_have_their_own_limit_and_do_not_hold_uptime_check_slots(monkeypatch):
    total = main.CHECK_CONCURRENCY * 2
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

    monkeypatch.setattr(main, 'check_site', check)
    monkeypatch.setattr(main, 'daily_report', report)
    asyncio.run(main.scheduled(int(datetime(2026, 12, 10, 7, tzinfo=timezone.utc).timestamp() * 1000)))
    assert state['peak_reports'] == main.REPORT_CONCURRENCY
    assert state['peak_both'] > main.CHECK_CONCURRENCY, 'running reports must not use up uptime check slots'
