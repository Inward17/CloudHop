"""The 5-minute background job checks many sites, but only a few at a time."""
import asyncio

import pytest

from cloudhop import db, main


@pytest.fixture(autouse=True)
def fresh_db():
    db.connect(':memory:')


def test_uptime_checks_run_a_limited_number_at_a_time(monkeypatch):
    total = main.SCHEDULED_CONCURRENCY * 3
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
    assert peak == main.SCHEDULED_CONCURRENCY
