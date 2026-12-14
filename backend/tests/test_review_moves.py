"""Regression tests: one move at a time, hosting writes that keep concurrent changes, the branch a move records,
retries while waiting for a build, deleting during a move, the job log tail and the report cap."""
import asyncio
import json

import httpx
import pytest
import test_hosting
from test_hosting import ORIGIN, routes, setup_project

from cloudhop import db, hosting, providers, store, web
from cloudhop.routes import moves as move_routes

client, fresh_db = test_hosting.client, test_hosting.fresh_db  # The same fixtures, used by name.


def approve(http, project, move_id):
    return http.post(f"/api/projects/{project}/moves/{move_id}/approve", json={'approved': True, 'secretsMode': 'manual'}, headers=ORIGIN)


def test_only_one_move_runs_at_a_time(client, fake_hosts):
    fake_hosts(routes())
    project, cloudflare, vercel = setup_project(client)
    client.put(f'/api/projects/{project}/hosting/current', json={'accountId': cloudflare, 'siteId': 'shop'}, headers=ORIGIN)
    first = client.post(f'/api/projects/{project}/moves', json={'to': 'vercel', 'accountId': vercel}, headers=ORIGIN).json()
    second = client.post(f'/api/projects/{project}/moves', json={'to': 'vercel', 'accountId': vercel}, headers=ORIGIN).json()
    assert db.one('SELECT status FROM moves WHERE id = ?', first['id'])['status'] == 'superseded'
    assert approve(client, project, first['id']).status_code == 409, 'an older plan cannot start a second move'

    # A move that is still going (waiting on the user) blocks approving another plan, and continuing another move.
    db.run("UPDATE moves SET status = 'waiting' WHERE id = ?", first['id'])
    assert approve(client, project, second['id']).status_code == 409
    db.run("UPDATE moves SET status = 'failed' WHERE id = ?", first['id'])
    assert approve(client, project, second['id']).status_code == 202


def test_hosting_writes_build_on_what_is_stored_now(client, fake_hosts):
    fake_hosts(routes())
    project, _, _ = setup_project(client)
    stale = db.one('SELECT * FROM projects WHERE id = ?', project)
    old = {'platform': 'cloudflare_pages', 'id': 'shop', 'name': 'shop'}
    db.run('UPDATE projects SET hosting = ? WHERE id = ?', json.dumps({'current': None, 'previous': {**old, 'paused': True}}), project)
    move_routes.set_hosting(stale, {'current': {'platform': 'vercel', 'id': 'prj_1'}})
    stored = json.loads(db.one('SELECT hosting FROM projects WHERE id = ?', project)['hosting'])
    assert stored['previous']['paused'] is True and stored['current']['id'] == 'prj_1', 'the pause made meanwhile is kept'


def test_a_finished_move_records_the_branch_it_deployed(client, fake_hosts):
    fake_hosts({**routes(), 'GET api.github.com/repos/acme/shop': {'default_branch': 'trunk'}})
    project, _, vercel = setup_project(client)
    plan = client.post(f'/api/projects/{project}/moves', json={'to': 'vercel', 'accountId': vercel}, headers=ORIGIN).json()
    assert approve(client, project, plan['id']).status_code == 202
    move = client.get(f'/api/projects/{project}/moves/latest').json()['move']
    assert move['status'] == 'done', move
    assert json.loads(db.one('SELECT hosting FROM projects WHERE id = ?', project)['hosting'])['current']['branch'] == 'trunk'


class Flaky:
    def __init__(self, errors):
        self.errors = list(errors)

    async def deployment_state(self, _token, _site, _deployment):
        if self.errors:
            raise self.errors.pop(0)
        return 'READY', None


def test_waiting_for_a_build_rides_out_network_blips_but_not_real_errors():
    blips = [hosting.PlatformUnavailable('api.example.com'), hosting.PlatformError(503, '', 'busy')]
    assert asyncio.run(hosting.wait_for_deploy(Flaky(blips), 't', {}, 'd', delay=0)) == ('READY', None)
    with pytest.raises(hosting.PlatformError):
        asyncio.run(hosting.wait_for_deploy(Flaky([hosting.PlatformError(403, '', 'no')]), 't', {}, 'd', delay=0))
    with pytest.raises(hosting.PlatformUnavailable):
        asyncio.run(hosting.wait_for_deploy(Flaky([hosting.PlatformUnavailable('x')] * 3), 't', {}, 'd', delay=0))


def test_a_project_or_profile_cannot_be_deleted_while_a_move_is_going(client, fake_hosts):
    fake_hosts(routes())
    project, _, _ = setup_project(client)
    db.run("INSERT INTO moves (id, project_id, created_at, status, plan, state) VALUES ('m1', ?, 1, 'running', '{}', '{}')", project)
    assert client.request('DELETE', f'/api/projects/{project}', json={'confirm': 'acme/shop'}, headers=ORIGIN).status_code == 409
    assert client.request('DELETE', '/api/profile', json={'confirm': 'admin'}, headers=ORIGIN).status_code == 409
    db.run("UPDATE moves SET status = 'done'")
    assert client.request('DELETE', f'/api/projects/{project}', json={'confirm': 'acme/shop'}, headers=ORIGIN).status_code == 200


class BigLog(httpx.AsyncByteStream):
    async def __aiter__(self):
        for n in range(2000):
            yield b''.join(f'line {n}-{i}\n'.encode() for i in range(100))


def test_the_job_log_is_streamed_and_only_its_end_kept(fake_hosts):
    fake_hosts({'GET api.github.com/logs': lambda request: httpx.Response(200, stream=BigLog())})
    status, tail = asyncio.run(providers.log_tail('https://api.github.com/logs', {}))
    assert status == 200 and len(tail) <= providers.LOG_TAIL
    assert tail.rstrip().endswith('line 1999-99')


def test_reports_that_change_nothing_are_capped_per_hour(client, fake_hosts):
    fake_hosts(routes())
    db.run("INSERT INTO users (id, login, created_at, last_login_at) VALUES ('u9', 'octo', 1, 1)")
    db.run("""INSERT INTO projects (id, user_id, provider, repo, account_id, report_hash, kind, clouds, created_at)
              VALUES ('p9', 'u9', 'github', 'acme/x', 'a1', ?, 'cloud', '{}', 1)""", store.sha256('report-token'))
    db.batch([('INSERT INTO reports (project_id, at, event, data) VALUES (?, ?, ?, ?)', ('p9', web.now_ms(), 'report', '{}'))] * web.REPORTS_PER_HOUR)
    sent = client.post('/api/report', json={'event': 'report', 'cloud': 'aws'}, headers={'Authorization': 'Bearer report-token'})
    assert sent.status_code == 429


def test_pausing_marks_only_the_site_with_the_same_scope(client, fake_hosts, monkeypatch):
    fake_hosts(routes())
    project, _, _ = setup_project(client)
    current = {'platform': 'northflank', 'id': 'web', 'scope': 'proj-new', 'accountId': 'a1', 'name': 'web'}
    previous = {**current, 'scope': 'proj-old'}
    db.run('UPDATE projects SET hosting = ? WHERE id = ?', json.dumps({'current': current, 'previous': previous}), project)
    db.run("INSERT INTO accounts (id, user_id, kind, label, data, created_at) SELECT 'a1', user_id, 'northflank', 'nf', '{}', 1 FROM projects WHERE id = ?", project)

    async def pause(_token, _site):
        return None
    monkeypatch.setattr(hosting.SITES['northflank'], 'pause', pause)
    monkeypatch.setattr(move_routes, 'platform_token', lambda _account: 'token')
    monkeypatch.setitem(hosting.PLATFORM_TARGETS['northflank'], 'pause', True)
    assert client.post(f'/api/projects/{project}/hosting/pause', json={'which': 'previous', 'approved': True}, headers=ORIGIN).status_code == 200
    stored = json.loads(db.one('SELECT hosting FROM projects WHERE id = ?', project)['hosting'])
    assert stored['previous']['paused'] is True
    assert stored['current'] == current, 'the other project with the same service id is left alone'
