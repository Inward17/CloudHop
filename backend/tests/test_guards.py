"""Checks whose removal no other test noticed."""
import asyncio
import json
import os
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from cloudhop import auth, db, generate, mcp_client, mcp_server, net, oplog, store, web
from cloudhop.errors import RepoError
from cloudhop.intent import proposal_for
from cloudhop.main import app
from cloudhop.routes import moves as move_routes
from cloudhop.routes import projects as project_routes
from test_api import ORIGIN, REPO, TOKEN, github_routes, sign_in
from test_hosting import routes, setup_project


@pytest.fixture(autouse=True)
def fresh_db():
    db.connect(':memory:')


@pytest.fixture
def client():
    return TestClient(app, base_url='http://localhost:5173')


def cloud_project(client, *clouds):
    sign_in(client)
    account = client.post('/api/accounts', json={'kind': 'github_token', 'token': TOKEN}, headers=ORIGIN).json()['id']
    project = client.post('/api/projects', json={'accountId': account, 'repo': REPO}, headers=ORIGIN).json()['id']
    db.run('UPDATE projects SET clouds = ? WHERE id = ?', json.dumps({cloud: {} for cloud in clouds}), project)
    return project


# Sign-in.

def test_the_admin_token_does_not_sign_in_on_an_https_site(client, monkeypatch):
    monkeypatch.setenv('PUBLIC_URL', 'https://cloudhop.example')
    answer = client.post('/api/auth/login', json={'token': 'test-admin-token'}, headers={'Origin': 'https://cloudhop.example'})
    assert answer.status_code == 404 and not answer.cookies
    assert not db.all('SELECT * FROM sessions')


def test_the_admin_lockout_ends_after_its_time(client, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(auth, 'time', SimpleNamespace(monotonic=lambda: now[0]))  # Not time.monotonic itself: the event loop uses it.
    monkeypatch.setattr(auth, '_admin_failures', auth.defaultdict(auth.deque))
    for _ in range(auth.ADMIN_FAILURE_LIMIT):
        client.post('/api/auth/login', json={'token': 'wrong'}, headers=ORIGIN)
    login = lambda: client.post('/api/auth/login', json={'token': 'test-admin-token'}, headers=ORIGIN).status_code  # noqa: E731
    assert login() == 429
    now[0] += auth.ADMIN_FAILURE_SECONDS + 1
    assert login() == 200


def test_github_sign_in_is_offered_only_when_fully_set_up():
    oauth = {'GITHUB_CLIENT_ID': 'a', 'GITHUB_CLIENT_SECRET': 'b'}
    app_settings = {'GITHUB_APP_ID': '1', 'GITHUB_APP_SLUG': 's', 'GITHUB_APP_PRIVATE_KEY': 'k'}
    assert auth.login_methods(oauth)['github'] is True
    assert auth.login_methods({**oauth, **app_settings})['githubApp'] is True
    for name in oauth:
        assert auth.login_methods({name: 'a'})['github'] is False
    for name in app_settings:
        assert auth.login_methods({**oauth, **app_settings, name: ''})['githubApp'] is False
    assert auth.login_methods(app_settings)['githubApp'] is False
    with pytest.raises(RepoError) as error:
        auth.github_authorize({'PUBLIC_URL': 'http://localhost'})
    assert error.value.status == 404


def test_github_sign_in_stops_when_github_gives_no_token_or_an_error(fake_hosts):
    env = {'GITHUB_CLIENT_ID': 'a', 'GITHUB_CLIENT_SECRET': 'b'}
    fake_hosts({'POST github.com/login/oauth/access_token': {'error': 'bad_verification_code'}, 'GET api.github.com/user': httpx.Response(500, json={'login': 'octo', 'id': 1})})
    with pytest.raises(RepoError) as error:
        asyncio.run(auth.exchange_code(env, 'x'))
    assert error.value.status == 401
    with pytest.raises(RepoError) as error:
        asyncio.run(auth.github_as_user('t', '/user'))
    assert error.value.status == 502


def test_users_show_whether_they_came_through_github():
    row = {'id': 'u', 'login': 'l', 'name': None, 'email': None, 'avatar_url': None, 'created_at': 1, 'last_login_at': 1}
    assert [store.public_user({**row, 'github_id': value})['viaGithub'] for value in (7, None)] == [True, False]


def test_a_github_app_repo_needs_a_github_user():
    db.run("INSERT INTO users (id, github_id, login, created_at, last_login_at) VALUES ('u', NULL, 'admin', 1, 1)")
    for user in ('u', 'nobody'):
        with pytest.raises(RepoError) as error:
            asyncio.run(web.check_still_allowed({'id': 'a', 'kind': 'github_app'}, REPO, user, {'auth': 'Bearer t'}))
        assert error.value.status == 403


# Addresses, settings and the log.

@pytest.mark.parametrize('url', ['ftp://example.com/x', 'file:///etc/passwd', 'https://', 'http:///x', 'gopher://example.com'])
def test_only_web_addresses_with_a_host_are_fetched(url):
    with pytest.raises(net.UnsafeAddress):
        asyncio.run(net.check_public(url))


def test_short_and_ordinary_settings_are_not_redacted_by_value(monkeypatch):
    monkeypatch.setenv('SHORT_TOKEN', 'site')
    monkeypatch.setenv('SIX_TOKEN', 'sixsix')
    monkeypatch.setenv('CLOUDHOP_COLOUR', 'turquoise')
    assert oplog.redact('site sixsix turquoise') == 'site [redacted] turquoise'


def test_log_entries_keep_the_route_they_are_given():
    reset = oplog.current_route.set('GET /current')
    try:
        oplog.record('warning', 'a', route='GET /given')
        oplog.record('warning', 'b')
    finally:
        oplog.current_route.reset(reset)
    assert [entry['route'] for entry in oplog.entries()] == ['GET /current', 'GET /given']


def test_settings_file_skips_comments_and_lines_without_a_value(tmp_path, monkeypatch):
    monkeypatch.setattr(os, 'environ', {})
    (tmp_path / '.env').write_text('# NOTE=x\n#A=1\nplain\n=novalue\nB="2"\n', encoding='utf-8')
    web.load_env_file(tmp_path / '.env')
    assert os.environ == {'B': '2'}


def test_decrypting_without_a_key_says_so():
    with pytest.raises(RuntimeError, match='No encryption key'):
        store.decrypt_with_env({}, 'x', 'y')


def test_at_most_twenty_credits():
    credit = {'cloud': 'aws', 'amount': 5, 'expiresOn': '2030-01-01'}
    assert len(web.parse_credits([credit] * 20)) == 20
    for bad in ([credit] * 21, {'cloud': 'aws'}, 'aws'):
        with pytest.raises(RepoError):
            web.parse_credits(bad)


# Projects.

def test_switch_and_rollback_need_another_connected_source_cloud(client, fake_hosts):
    hosts = fake_hosts(github_routes())
    project = cloud_project(client, 'aws', 'gcp')
    db.run("UPDATE projects SET active = 'gcp' WHERE id = ?", project)
    for action in ('switch', 'rollback'):
        for source in ('aws', 'hetzner', 'azure', '', None):
            answer = client.post(f'/api/projects/{project}/run', json={'action': action, 'cloud': 'aws', 'source': source, 'approved': True}, headers=ORIGIN)
            assert answer.status_code == 400 and 'source cloud' in answer.json()['error'], (action, source)
    assert not any('dispatches' in call['url'] for call in hosts.calls) and not db.all('SELECT * FROM runs')
    good = client.post(f'/api/projects/{project}/run', json={'action': 'switch', 'cloud': 'aws', 'source': 'gcp', 'approved': True}, headers=ORIGIN)
    assert good.status_code == 202, good.text


def test_install_needs_a_cloud_and_an_app_that_can_be_deployed(client, fake_hosts, monkeypatch):
    hosts = fake_hosts(github_routes())
    project = cloud_project(client)
    answer = client.post(f'/api/projects/{project}/install', headers=ORIGIN)
    assert (answer.status_code, answer.json()['error']) == (400, 'Connect a cloud first')
    db.run('UPDATE projects SET clouds = ? WHERE id = ?', json.dumps({'aws': {}}), project)
    monkeypatch.setattr(project_routes, 'deploy_issues', lambda _map: ['No app found'])
    answer = client.post(f'/api/projects/{project}/install', headers=ORIGIN)
    assert (answer.status_code, answer.json()['issues']) == (422, ['No app found'])
    assert not any(call['method'] == 'POST' and '/repos/' in call['url'] for call in hosts.calls), 'nothing was written to the repo'


def test_a_move_fails_when_the_new_site_does_not_work(client, fake_hosts, monkeypatch):
    async def no_wait(*_args, **_kwargs):
        return None
    monkeypatch.setattr(move_routes.hosting.asyncio, 'sleep', no_wait)

    async def broken(*_args):
        return {'ok': False, 'detail': 'The new site answered 500.'}
    fake_hosts(routes())
    sign_in(client)
    project, _, vercel = setup_project(client)
    monkeypatch.setattr(move_routes.hosting, 'check_site', broken)
    plan = client.post(f'/api/projects/{project}/moves', json={'to': 'vercel', 'accountId': vercel}, headers=ORIGIN).json()
    client.post(f"/api/projects/{project}/moves/{plan['id']}/approve", json={'approved': True, 'secretsMode': 'cloudhop'}, headers=ORIGIN)
    move = client.get(f'/api/projects/{project}/moves/latest').json()['move']
    assert move['status'] == 'failed' and 'answered 500' in json.dumps(move['state'])
    assert db.one('SELECT active FROM projects WHERE id = ?', project)['active'] != 'vercel'


def test_moves_that_deploy_from_a_workflow_need_github():
    with pytest.raises(RepoError, match='need a GitHub repo'):
        asyncio.run(move_routes.ensure_pipeline({'provider': 'gitlab'}, None, None, {'to': 'flyio'}, {}, 'main'))


def test_install_notes_match_the_code_host():
    assert 'pipelines on the default branch' in web.install_description('gitlab', [])
    assert 'pipelines on the default branch' not in web.install_description('azure', [])


def test_a_service_uses_the_port_it_exposes():
    assert generate._service_port({'port': 8123, 'kind': 'web', 'runtime': 'python'}) == 8123
    assert generate._service_port({'kind': 'web', 'runtime': 'python'}) == 8000


def test_cost_requests_warn_about_the_aws_charge_and_checks_need_a_cloud():
    project = {'clouds': {'aws': {}, 'gcp': {}}}
    assert proposal_for('refresh aws costs', project)['warnings'] and not proposal_for('refresh gcp costs', project)['warnings']
    assert proposal_for('verify', project) == {'reply': 'Connect a cloud first.'}


# MCP, both ways.

@pytest.mark.parametrize('message', [[], 'x', None, {'id': 1, 'method': 'ping'}, {'jsonrpc': '1.0', 'id': 1, 'method': 'ping'}, {'jsonrpc': '2.0', 'id': 1}, {'jsonrpc': '2.0', 'id': 1, 'method': 5}])
def test_messages_that_are_not_json_rpc_are_refused(message):
    assert asyncio.run(mcp_server.handle(message, {}, {}))['error']['code'] == -32600


def test_a_refused_mcp_token_says_so(fake_hosts):
    fake_hosts({'POST mcp.example.com': httpx.Response(401)})
    with pytest.raises(RepoError, match='refused the token') as error:
        asyncio.run(mcp_client.Server('https://mcp.example.com/mcp', 't').connect())
    assert error.value.status == 400


def test_mcp_tools_without_a_usable_name_are_left_out(fake_hosts):
    names = [None, 5, '', 'x' * 257, 'x' * 256, 'ok']
    fake_hosts({'POST mcp.example.com': lambda request: httpx.Response(200, json={
        'jsonrpc': '2.0', 'id': json.loads(request.content).get('id'), 'result': {'tools': ['text', *({'name': name} for name in names)]}})})
    assert [tool['name'] for tool in asyncio.run(mcp_client.Server('https://mcp.example.com/mcp').tools())] == ['x' * 256, 'ok']


def test_mcp_tools_with_arguments_cloudhop_cannot_check_are_not_offered():
    tool = {'name': 't', 'readOnly': True, 'openWorld': False, 'inputSchema': {'type': 'object', 'anyOf': [{'required': ['a']}]}}
    assert mcp_client.schema(tool['inputSchema']) is None
    assert project_routes.mcp_scope(tool)['offered'] is False
    assert project_routes.mcp_scope({**tool, 'inputSchema': {'type': 'object', 'properties': {}}})['offered'] is True
