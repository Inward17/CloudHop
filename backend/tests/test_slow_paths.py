"""Paths that waited or read far more than they had to: the project page's run list, the logs and the cleanup of old checks."""
import asyncio
import random

import pytest

from cloudhop import db, web
from cloudhop.errors import RepoError
from cloudhop.routes import logs

ROW = {'account_id': 'a', 'repo': 'acme/shop'}
KEY = ('runs', 'a', 'acme/shop')


@pytest.fixture(autouse=True)
def fresh_db():
    db.connect(':memory:')


def expire(seconds_ago=1):
    web._answers[KEY] = (web.time.monotonic() - seconds_ago, web._answers[KEY][1])


def test_an_expired_run_list_is_shown_at_once_while_one_request_renews_it():
    async def scenario():
        answers, gate = iter(['old', 'new']), asyncio.Event()
        gate.set()
        asked = []

        async def ask():
            asked.append(1)
            await gate.wait()
            return next(answers)

        def view():
            return asyncio.wait_for(web.remembered('runs', web.RUNS_SECONDS, ROW, ask), 5)

        assert await view() == 'old' and not web.renewing(ROW)
        expire()
        gate.clear()  # The code host does not answer yet.
        assert await view() == 'old' and web.renewing(ROW)
        assert await view() == 'old'
        await asyncio.sleep(0)
        assert len(asked) == 2, 'two views share one new request'
        assert not web.renewing({**ROW, 'repo': 'acme/other'})
        gate.set()
        await web._renewing[KEY]
        assert await view() == 'new' and not web.renewing(ROW)
    asyncio.run(scenario())


def test_a_run_list_that_expired_long_ago_is_never_shown():
    async def scenario():
        async def ask():
            return 'new'
        web._answers[KEY] = (0, 'old')
        expire(web.STALE_SECONDS + 1)
        assert await web.remembered('runs', web.RUNS_SECONDS, ROW, ask) == 'new'
    asyncio.run(scenario())


def test_when_renewing_fails_the_next_view_shows_the_error():
    async def scenario():
        async def ask():
            raise RepoError(401, 'The token no longer works')
        web._answers[KEY] = (0, 'old')
        expire()
        assert await web.remembered('runs', web.RUNS_SECONDS, ROW, ask) == 'old'
        await web._renewing[KEY]
        with pytest.raises(RepoError, match='no longer works'):
            await web.remembered('runs', web.RUNS_SECONDS, ROW, ask)
    asyncio.run(scenario())


def test_a_list_asked_for_before_a_run_started_is_not_kept():
    async def scenario():
        async def ask():
            await asyncio.sleep(0)
            return 'without the new run'
        web._answers[KEY] = (0, 'old')
        expire()
        await web.remembered('runs', web.RUNS_SECONDS, ROW, ask)
        task = web._renewing[KEY]
        await asyncio.sleep(0)
        web.forget_runs(ROW)
        await asyncio.gather(task, return_exceptions=True)
        assert KEY not in web._answers and not web.renewing(ROW)
    asyncio.run(scenario())


def test_logs_find_the_same_outages_from_the_failed_checks_alone(monkeypatch):
    pick = random.Random(7)
    for index in range(150):
        project, at, chance = f'p{index}', 1000, pick.choice([0, .1, .5, .9, 1])
        for _ in range(pick.choice([0, 1, 2, 3, 40])):
            at += pick.choice([0, 0, 5])  # Several checks can share one time.
            db.run('INSERT INTO checks VALUES (?, ?, ?, ?, ?)', project, at, int(pick.random() < chance), 200, 5)
        every = db.all('SELECT rowid AS id, at, ok, status, ms FROM checks WHERE project_id = ? ORDER BY at, rowid', project)
        expected = logs.uptime_log(every, 'acme/shop', project)
        for many in (200, 2):  # Both ways of reading them.
            monkeypatch.setattr(logs, 'MANY_FAILED', many)
            assert logs.uptime_log(logs.outage_checks(project), 'acme/shop', project) == expected


def plan(sql, *args):
    return ' '.join(row['detail'] for row in db.all(f'EXPLAIN QUERY PLAN {sql}', *args))


def test_the_logs_and_the_cleanup_do_not_read_every_check():
    outages = plan(logs.AROUND_OUTAGES, 'p')
    assert 'checks_down' in outages and 'checks_by_time' not in outages and 'SCAN c' not in outages
    cleanup = plan('DELETE FROM checks WHERE at < ?', 1)
    assert 'checks_by_time' in cleanup and 'SCAN' not in cleanup
    # The time index must not tempt SQLite away from the index per project.
    assert 'checks_by_project' in plan('SELECT at, ok FROM checks WHERE project_id = ? AND at > ? ORDER BY at', 'p', 1)
