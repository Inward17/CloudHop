"""Regression tests: profile and project deletion clean runs, the daily data refresh, GitHub App install paging,
and platform answers that are not JSON objects."""
import asyncio
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from cloudhop import db, hosting, jobs, main, store, web
from cloudhop.routes import moves as move_routes

ORIGIN = {'Origin': 'http://localhost:5173'}


@pytest.fixture(autouse=True)
def fresh_db():
    db.connect(':memory:')


def add_project(user_id, project_id='p1'):
    db.run("""INSERT INTO projects (id, user_id, provider, repo, account_id, report_hash, kind, clouds, active, created_at)
              VALUES (?, ?, 'github', 'acme/' || ?, 'a1', 'hash', 'cloud', '{"aws": {}}', 'aws', 1)""", project_id, user_id, project_id)
    db.run("INSERT INTO runs (id, project_id, action, cloud, source, requested_by, at, status) VALUES (?, ?, 'deploy', 'aws', '', 'admin', 1, 'reported')",
           f'run-{project_id}', project_id)


def test_deleting_the_profile_or_a_project_removes_its_runs_and_late_reports_write_nothing():
    client = TestClient(main.app, base_url='http://localhost:5173')
    client.post('/api/auth/login', json={'token': 'test-admin-token'}, headers=ORIGIN)
    user_id = db.one("SELECT id FROM users WHERE login = 'admin'")['id']
    add_project(user_id, 'p1')
    add_project(user_id, 'p2')
    assert client.request('DELETE', '/api/projects/p1', json={'confirm': 'acme/p1'}, headers=ORIGIN).status_code == 200
    assert [row['project_id'] for row in db.all('SELECT project_id FROM runs')] == ['p2']
    assert client.request('DELETE', '/api/profile', json={'confirm': 'admin'}, headers=ORIGIN).status_code == 200
    assert db.all('SELECT * FROM runs') == []
    # A move still running for a deleted project.
    move_routes.report('p2', 'move_step', {'step': 'create', 'status': 'done'})
    assert db.all('SELECT * FROM reports') == []


class FakeAdapter:
    def __init__(self, busy=False):
        self.busy, self.triggered, self.started = busy, [], None

    async def runs(self, _cred, _repo):
        return [{'status': 'in_progress' if self.busy else 'completed', 'startedAt': self.started}]

    async def trigger(self, _cred, _repo, _info, inputs):
        self.triggered.append(inputs)


def test_the_daily_refresh_catches_up_after_a_missed_tick_runs_once_a_day_and_waits_for_other_runs(monkeypatch):
    db.run("INSERT INTO users (id, login, created_at, last_login_at) VALUES ('u1', 'octo', 1, 1)")
    add_project('u1')
    db.run('DELETE FROM runs')
    row = db.one('SELECT * FROM projects')
    adapter = FakeAdapter(busy=True)

    async def access(_row):
        return adapter, {}, {}
    monkeypatch.setattr(jobs, 'project_access', access)
    day = datetime(2026, 12, 10, tzinfo=timezone.utc)
    monkeypatch.setattr(jobs, 'now_ms', lambda: int(day.replace(hour=7, minute=20).timestamp() * 1000))

    asyncio.run(jobs.daily_report(row, day.replace(hour=7, minute=20)))
    adapter.started = '2026-12-10T06:00:00Z'
    asyncio.run(jobs.daily_report(row, day.replace(hour=7, minute=20)))
    assert adapter.triggered == [], 'another run is going'
    adapter.started = '2026-12-09T06:00:00Z'  # Stuck since yesterday: it no longer counts.
    asyncio.run(jobs.daily_report(row, day.replace(hour=7, minute=25)))
    assert [inputs['action'] for inputs in adapter.triggered] == ['report'], '07:25 catches up the missed 06:00 tick'
    asyncio.run(jobs.daily_report(row, day.replace(hour=9)))
    assert len(adapter.triggered) == 1, 'once a day'
    assert db.one("SELECT requested_by FROM runs WHERE action = 'report'")['requested_by'] == 'cloudhop'


def test_a_daily_refresh_that_never_reports_back_is_asked_for_again_and_one_that_did_is_done(monkeypatch):
    db.run("INSERT INTO users (id, login, created_at, last_login_at) VALUES ('u1', 'octo', 1, 1)")
    add_project('u1')
    db.run('DELETE FROM runs')
    db.run("UPDATE projects SET report_hash = ?", store.sha256('report-token'))
    row = db.one('SELECT * FROM projects')
    adapter = FakeAdapter()

    async def access(_row):
        return adapter, {}, {}
    monkeypatch.setattr(jobs, 'project_access', access)
    day = datetime(2026, 12, 10, tzinfo=timezone.utc)
    clock = {'now': day.replace(hour=6, minute=1)}
    monkeypatch.setattr(jobs, 'now_ms', lambda: int(clock['now'].timestamp() * 1000))

    def tick(hour, minute=0):
        clock['now'] = day.replace(hour=hour, minute=minute)
        asyncio.run(jobs.daily_report(row, clock['now']))

    tick(6, 1)
    tick(7)
    assert len(adapter.triggered) == 1, 'still waiting for the first request'
    tick(9)
    assert len(adapter.triggered) == 2, 'the unanswered request is given up and asked again'
    request_id = adapter.triggered[-1]['request']
    client = TestClient(main.app, base_url='http://localhost:5173')
    sent = client.post('/api/report', json={'event': 'report', 'cloud': 'aws', 'requestId': request_id}, headers={'Authorization': 'Bearer report-token'})
    assert sent.status_code == 200
    assert db.one('SELECT status FROM runs WHERE id = ?', request_id)['status'] == 'reported'
    tick(15)
    assert len(adapter.triggered) == 2, 'answered, so done for the day'


def test_an_installation_on_a_later_page_is_still_found(fake_hosts):
    def installations(request):
        page = int(request.url.params.get('page', 1))
        items = [{'id': 1000 + n} for n in range(100)] if page == 1 else [{'id': 42}]
        return httpx.Response(200, json={'installations': items})
    fake_hosts({'GET api.github.com/user/installations': installations})
    assert asyncio.run(web.user_sees_installation('token', '42')) is True
    assert asyncio.run(web.user_sees_installation('token', '7')) is False


@pytest.mark.parametrize('response', [
    httpx.Response(200, text='<html>maintenance</html>'),
    httpx.Response(400, json=['bad request']),
    httpx.Response(500, text='"oops"'),
])
def test_platform_answers_that_are_not_json_objects_give_a_clear_error(fake_hosts, response):
    fake_hosts({'GET api.example.com': response})
    with pytest.raises(hosting.PlatformError):
        asyncio.run(hosting._call('GET', 'https://api.example.com/x', 'token'))


def test_encryption_keys_must_be_32_random_bytes_as_hex_or_base64():
    from cloudhop.store import key_bytes
    assert key_bytes('0123456789abcdef' * 4) == 32
    assert key_bytes('A' * 43 + '=') == 32
    assert key_bytes('my secret passphrase that is long enough') == 0
    assert key_bytes('abcd' * 8) == 16


def test_analyze_reads_a_repo_once_per_ten_minutes_and_explains_the_anonymous_limit(fake_hosts):
    from cloudhop import github
    from cloudhop.errors import RepoError
    hosts = fake_hosts({'GET api.github.com/repos/acme/shop/git/trees': {'tree': [], 'truncated': False}})
    repo = {'owner': 'acme', 'repo': 'shop'}
    asyncio.run(github.fetch_manifests(repo))
    asyncio.run(github.fetch_manifests({'owner': 'ACME', 'repo': 'Shop'}))
    assert len(hosts.calls) == 1
    fake_hosts({'GET api.github.com': httpx.Response(403, json={'message': 'API rate limit exceeded'})})
    with pytest.raises(RepoError, match='GITHUB_TOKEN'):
        asyncio.run(github.fetch_manifests({'owner': 'acme', 'repo': 'other'}))


def test_a_refresh_is_not_counted_as_done_when_its_report_was_not_saved():
    db.run("INSERT INTO users (id, login, created_at, last_login_at) VALUES ('u1', 'octo', 1, 1)")
    add_project('u1')
    db.run("UPDATE projects SET report_hash = ?", store.sha256('report-token'))
    db.run("INSERT INTO runs (id, project_id, action, cloud, source, requested_by, at, status) VALUES ('daily', 'p1', 'report', 'aws', '', 'cloudhop', 1, 'requested')")
    db.run("CREATE TRIGGER no_reports BEFORE INSERT ON reports BEGIN SELECT RAISE(ABORT, 'disk full'); END")
    client = TestClient(main.app, base_url='http://localhost:5173', raise_server_exceptions=False)
    sent = client.post('/api/report', json={'event': 'report', 'cloud': 'aws', 'requestId': 'daily'}, headers={'Authorization': 'Bearer report-token'})
    assert sent.status_code == 500
    assert db.one("SELECT status FROM runs WHERE id = 'daily'")['status'] == 'requested', 'retried later, not skipped'


def test_a_run_that_waited_long_for_a_reviewer_still_blocks_the_daily_refresh():
    # The code host's start time is when the run was made, also when it waited hours for approval before it ran.
    now = int(datetime(2026, 12, 10, 12, tzinfo=timezone.utc).timestamp() * 1000)
    assert jobs.blocks_report({'status': 'in_progress', 'startedAt': '2026-12-10T02:00:00Z'}, now) is True
    assert jobs.blocks_report({'status': 'in_progress', 'startedAt': '2026-12-09T11:00:00Z'}, now) is False
