"""Cloudhop's own health check, the platform status page and the operator log. Every status endpoint is faked."""
import asyncio
import json
import logging
import os
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from cloudhop import db, oplog, status
from cloudhop.main import app
from cloudhop import jobs, web

ORIGIN = {'Origin': 'http://localhost:5173'}


@pytest.fixture(autouse=True)
def fresh_db():
    db.connect(':memory:')
    status.clear_cache()


@pytest.fixture
def client():
    return TestClient(app, base_url='http://localhost:5173')


def sign_in(client):
    assert client.post('/api/auth/login', json={'token': 'test-admin-token'}, headers=ORIGIN).status_code == 200
    return client


def github_user(login, github_id=7):
    """A signed-in GitHub user (not the local admin), by inserting the user and a session directly."""
    from cloudhop.store import sha256
    db.run('INSERT INTO users (id, github_id, login, name, created_at, last_login_at) VALUES (?, ?, ?, ?, 0, 0)', f'u-{login}', github_id, login, login)
    db.run('INSERT INTO sessions (id_hash, user_id, created_at, expires_at) VALUES (?, ?, 0, ?)', sha256(f'session-{login}'), f'u-{login}', 2**62)
    return {'cookie': f'cloudhop_session=session-{login}'}


def statuspage(indicator, description='x'):
    return {'page': {'id': 'p'}, 'status': {'indicator': indicator, 'description': description}}


# One answer per status format, in the shapes each service documents.
STATUS_ROUTES = {
    'GET www.githubstatus.com': statuspage('none', 'All Systems Operational'),
    'GET www.vercel-status.com': statuspage('major', 'Partial System Outage'),
    'GET www.cloudflarestatus.com': statuspage('minor', 'Minor Service Outage'),
    'GET status.digitalocean.com': statuspage('maintenance', 'Service Under Maintenance'),
    'GET status.koyeb.com/summary.json': {'page': {'name': 'Koyeb', 'status': 'HASISSUES'}},
    'GET status.northflank.com/summary.json': {'page': {'name': 'Northflank', 'status': 'UP'}},
    'GET status.heroku.com': {'status': [{'system': 'Apps', 'status': 'green'}, {'system': 'Data', 'status': 'yellow'}], 'incidents': []},
    'GET api.status.io': {'result': {'status_overall': {'status': 'Service Disruption', 'status_code': 500}}},
    'GET status.dev.azure.com': {'status': {'health': 'healthy', 'message': 'Everything is looking good'}},
    'GET status.cloud.google.com': [{'service_name': 'Compute Engine', 'status_impact': 'SERVICE_OUTAGE', 'end': None},
                                    {'service_name': 'Cloud SQL', 'status_impact': 'SERVICE_DISRUPTION', 'end': '2026-01-01T00:00:00+00:00'}],
    'GET status.firebase.google.com': [{'service_name': 'Hosting', 'status_impact': 'SERVICE_INFORMATION'}],
    # The AWS feed is UTF-16.
    'GET health.aws.amazon.com': lambda _request: httpx.Response(200, content=json.dumps([{'status': '3', 'service_name': 'EC2', 'region_name': 'N. Virginia'}]).encode('utf-16'),
                                                                 headers={'content-type': 'application/json;charset=utf-16'}),
    'GET status.render.com': httpx.Response(503, text='down for maintenance'),
    'GET status.supabase.com': 'not json',
}


def test_health_reports_process_database_and_jobs(client, monkeypatch):
    body = client.get('/api/health').json()
    assert body['ok'] is True and body['checks'] == {'process': 'ok', 'database': 'ok', 'backgroundJobs': 'off'}

    # With the scheduler on: running and recent is ok; a stopped task or a long gap since the last run is a 503.
    monkeypatch.setitem(web.env, 'CLOUDHOP_SCHEDULER', 'on')

    class Task:
        def __init__(self, done):
            self._done = done

        def done(self):
            return self._done

    monkeypatch.setitem(jobs.JOBS, 'task', Task(False))
    monkeypatch.setitem(jobs.JOBS, 'lastRun', web.now_ms())
    assert client.get('/api/health').json()['checks']['backgroundJobs'] == 'ok'
    monkeypatch.setitem(jobs.JOBS, 'lastRun', web.now_ms() - jobs.JOB_LATE_MS - 1000)
    response = client.get('/api/health')
    assert response.status_code == 503 and response.json()['checks']['backgroundJobs'] == 'late'
    # Docker's check may restart the container, which does not help a job that is only late.
    assert client.get('/api/health/container').status_code == 200
    assert '/api/health/container' in (Path(__file__).parents[2] / 'Dockerfile').read_text(encoding='utf-8')
    monkeypatch.setitem(jobs.JOBS, 'task', Task(True))
    assert client.get('/api/health').json()['checks']['backgroundJobs'] == 'stopped'
    assert client.get('/api/health/container').status_code == 503


def test_health_is_503_when_the_database_fails(client, monkeypatch):
    def broken(*_args):
        raise RuntimeError('disk I/O error')
    monkeypatch.setattr(db, 'one', broken)
    response = client.get('/api/health')
    assert response.status_code == 503 and response.json()['checks']['database'] == 'failing'
    assert client.get('/api/health/container').status_code == 503


def test_platform_statuses_follow_each_format_and_are_cached(client, fake_hosts):
    hosts = fake_hosts(STATUS_ROUTES)
    assert client.get('/api/status/platforms').status_code == 401
    sign_in(client)
    db.run("INSERT INTO projects (id, user_id, provider, repo, account_id, report_hash, active, hosting, created_at) VALUES "
           "('p1', 'local-admin', 'gitlab', 'a/b', 'acc', 'h', 'vercel', ?, 0)", json.dumps({'platform': 'cloudflare_pages'}))
    db.run("INSERT INTO accounts (id, user_id, kind, label, created_at) VALUES ('a1', 'local-admin', 'anthropic', 'Claude', 0)")
    body = client.get('/api/status/platforms').json()
    states = {item['key']: item['state'] for item in body['platforms']}
    assert states['github'] == 'up'
    assert states['vercel'] == 'down'
    assert states['cloudflare'] == 'degraded'
    assert states['digitalocean'] == 'maintenance'
    assert states['koyeb'] == 'degraded' and states['northflank'] == 'up'
    assert states['heroku'] == 'degraded'
    assert states['gitlab'] == 'down'
    assert states['azure'] == 'up'
    assert states['gcp'] == 'down'  # The open outage counts; the ended disruption does not.
    assert states['firebase'] == 'up'  # Information notices are not trouble.
    assert states['aws'] == 'degraded'
    assert states['render'] == 'unknown' and states['supabase'] == 'unknown'  # Errors and junk never guess.
    assert states['hetzner'] == 'unknown'  # No public API: link only, nothing fetched.
    assert {item['key']: item['page'] for item in body['platforms']}['hetzner'] == 'https://status.hetzner.com'
    assert set(body['used']) == {'gitlab', 'vercel', 'cloudflare', 'anthropic'}

    # Only the fixed list is ever fetched, and a second visit within the cache time fetches nothing.
    fetched = {call['url'] for call in hosts.calls}
    assert fetched <= {url for *_rest, url, _page in status.PLATFORMS if url}
    calls = len(hosts.calls)
    client.get('/api/status/platforms')
    assert len(hosts.calls) == calls


def test_status_route_takes_no_url_from_the_user(client, fake_hosts):
    hosts = fake_hosts(STATUS_ROUTES)
    sign_in(client)
    client.get('/api/status/platforms', params={'url': 'http://169.254.169.254/latest/meta-data'})
    assert not any('169.254' in call['url'] for call in hosts.calls)


def test_redaction_removes_secrets_tokens_and_env_values(monkeypatch):
    monkeypatch.setenv('STRIPE_SECRET_KEY', 'live-value-that-must-not-leak')
    samples = {
        # Fake values are built at run time so secret scanners do not flag the test file.
        'Authorization: Bearer ' + 'fake' * 5: 'fake' * 5,
        'token=ghp_' + 'A' * 36: 'ghp_' + 'A' * 36,
        '{"client_secret": "s3cr3t-value"}': 's3cr3t-value',
        'password=hunter22&user=bob': 'hunter22',
        'DATABASE_URL=postgres://app:pw@db/prod': 'postgres://app:pw@db',
        'connect to postgres://app:Sup3rPass@db.internal/prod': 'Sup3rPass',
        'key sk-ant-api03-' + 'z' * 30: 'sk-ant-api03-',
        'aws AKIAABCDEFGHIJKLMNOP': 'AKIAABCDEFGHIJKLMNOP',
        'jwt ' + '.'.join(['eyJ' + 'x' * 16, 'eyJ' + 'y' * 16, 'z' * 16]): 'eyJ' + 'x' * 16,
        '-----BEGIN PRIVATE KEY-----\nMIIEvQ\n-----END PRIVATE KEY-----': 'MIIEvQ',
        'value was live-value-that-must-not-leak': 'live-value-that-must-not-leak',
        f"the server key {os.environ['ENCRYPTION_KEY']} leaked": os.environ['ENCRYPTION_KEY'],
        'session id Zx81kQ2m9PwL4nR7tY3vB6cH0jF5sD2aG8eK1uI': 'Zx81kQ2m9PwL4nR7tY3vB6cH0jF5sD2aG8eK1uI',
    }
    for text, secret in samples.items():
        assert secret not in oplog.redact(text), text
    # Ordinary text stays readable.
    assert oplog.redact('GET /api/projects/550e8400-e29b-41d4-a716-446655440000/status answered 502') == \
        'GET /api/projects/550e8400-e29b-41d4-a716-446655440000/status answered 502'


def test_redaction_stays_fast_on_long_unbroken_words():
    # Agent tool results (a minified file, a generated fixture) go through redact() whole, on the event loop. These
    # took 2-5 seconds each when patterns could start a match at every position of a long word.
    import time
    for text in ('a' * 30000, 'token' * 6000, '"' + 'token' * 6000 + '"', 'x://' + 'b' * 30000, 'ab1-' * 7500):
        started = time.perf_counter()
        oplog.redact(text, limit=None)
        assert time.perf_counter() - started < 0.5, text[:12]
    assert oplog.redact('a' * 30000 + ' db_password=p1', limit=None).endswith('db_password=[redacted]')


def test_operator_log_is_redacted_when_stored_and_shown(client):
    sign_in(client)
    secret = 'ghp_' + 'B' * 36
    logging.getLogger('cloudhop').warning('pipeline answered with token=%s and API_KEY=abc123', secret)
    try:
        raise ValueError(f'bad header Authorization: Bearer {secret}')
    except ValueError:
        logging.getLogger('cloudhop').exception('provider call failed')
    stored = json.dumps(db.all('SELECT * FROM ops_log'))
    assert secret not in stored and 'abc123' not in stored
    body = client.get('/api/ops/logs').json()
    shown = json.dumps(body)
    assert secret not in shown and 'abc123' not in shown
    kinds = [entry['kind'] for entry in body['entries']]
    assert kinds == ['exception', 'warning']
    exception = body['entries'][0]
    assert exception['message'].startswith('ValueError') and 'test_health_status.py' in exception['detail']['frames']


def test_operator_log_is_admin_only(client, monkeypatch):
    assert client.get('/api/ops/logs').status_code == 401
    regular = github_user('octo')
    assert client.get('/api/ops/logs', headers=regular).status_code == 403
    assert client.get('/api/auth/me', headers=regular).json()['user']['operator'] is False
    monkeypatch.setitem(web.env, 'OPERATOR_GITHUB_USERS', 'someone, Octo')
    assert client.get('/api/ops/logs', headers=regular).status_code == 200
    assert client.get('/api/auth/me', headers=regular).json()['user']['operator'] is True
    # The local admin is an operator only while admin sign-in is allowed (never on an https site).
    sign_in(client)
    assert client.get('/api/ops/logs').status_code == 200
    monkeypatch.setitem(web.env, 'PUBLIC_URL', 'https://cloudhop.example')
    assert web.is_operator(web.env, db.one("SELECT * FROM users WHERE id = 'local-admin'")) is False


def test_failed_slow_and_provider_errors_are_recorded(client, fake_hosts, monkeypatch):
    fake_hosts({'GET api.github.com/rate': httpx.Response(429, json={}), 'GET api.github.com/boom': httpx.Response(502, json={})})

    @app.get('/api/test-only/fail')
    def fail():
        raise RuntimeError('kaboom password=letmein1')

    @app.get('/api/test-only/slow')
    def slow():
        return {'ok': True}

    @app.get('/api/test-only/outbound')
    async def outbound():
        from cloudhop import net
        await net.client.get('https://api.github.com/rate?access_token=querysecret123')
        await net.client.get('https://api.github.com/boom')
        return {'ok': True}

    # These test routes must come before the catch-all 404 route.
    app.router.routes.insert(0, app.router.routes.pop())
    app.router.routes.insert(0, app.router.routes.pop())
    app.router.routes.insert(0, app.router.routes.pop())
    try:
        quiet = TestClient(app, base_url='http://localhost:5173', raise_server_exceptions=False)
        assert quiet.get('/api/test-only/fail?token=abc').status_code == 500
        monkeypatch.setattr(oplog, 'SLOW_MS', -1)
        quiet.get('/api/test-only/slow')
        monkeypatch.setattr(oplog, 'SLOW_MS', 3000)
        quiet.get('/api/test-only/outbound')
    finally:
        app.router.routes[:] = [route for route in app.router.routes if '/test-only/' not in getattr(route, 'path', '')]
    rows = db.all('SELECT kind, route, message, detail FROM ops_log ORDER BY id')
    kinds = [row['kind'] for row in rows]
    assert 'request_failed' in kinds and 'exception' in kinds and 'slow_request' in kinds
    assert [row['message'] for row in rows if row['kind'] == 'provider_error'] == ['GET api.github.com/rate answered 429', 'GET api.github.com/boom answered 502']
    failed = next(row for row in rows if row['kind'] == 'request_failed')
    assert failed['route'] == 'GET /api/test-only/fail'  # No query string.
    text = json.dumps(rows)
    assert 'letmein1' not in text and 'querysecret123' not in text and 'abc' not in failed['route']


def test_operator_log_is_bounded(monkeypatch):
    monkeypatch.setattr(oplog, 'MAX_ROWS', 50)
    for index in range(120):
        oplog.record('warning', f'line {index}')
    rows = db.all('SELECT message FROM ops_log ORDER BY id')
    assert len(rows) == 50 and rows[-1]['message'] == 'line 119'
    db.run('UPDATE ops_log SET at = 0 WHERE id IN (SELECT id FROM ops_log ORDER BY id LIMIT 10)')
    oplog.prune(oplog.RETENTION_DAYS * 24 * 3600 * 1000 + 1)
    assert db.one('SELECT COUNT(*) AS n FROM ops_log')['n'] == 40


def test_old_entries_expire_without_the_background_job(monkeypatch):
    # CLOUDHOP_SCHEDULER=off (as in these tests): prune() never runs, yet nothing older than RETENTION_DAYS is kept or shown.
    oplog.record('warning', 'old')
    db.run('UPDATE ops_log SET at = ?', web.now_ms() - (oplog.RETENTION_DAYS + 1) * web.DAY)
    assert oplog.entries() == [] and db.all('SELECT * FROM ops_log') == [], 'reading deletes it too'
    oplog.record('warning', 'new')
    assert [row['message'] for row in db.all('SELECT message FROM ops_log')] == ['new']


def test_operators_can_be_listed_by_github_id():
    from cloudhop.auth import is_operator
    user = {'id': 'u1', 'github_id': 4242, 'login': 'renamed'}
    assert is_operator({'OPERATOR_GITHUB_USERS': '4242'}, user)
    assert not is_operator({'OPERATOR_GITHUB_USERS': 'someone-else'}, user)


def test_status_cache_expires(fake_hosts, monkeypatch):
    hosts = fake_hosts(STATUS_ROUTES)
    asyncio.run(status.platform_statuses())
    first = len(hosts.calls)
    monkeypatch.setitem(status._cache, 'at', status._cache['at'] - status.CACHE_MS - 1)
    asyncio.run(status.platform_statuses())
    assert len(hosts.calls) == 2 * first
