"""Guards added after the security review: outbound address checks, repo scope for GitHub App accounts,
one-at-a-time runs and moves, admin sign-in limits, body limits and the agent's secret-file filter."""
import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from cloudhop import agent, auth, db, net
from cloudhop.errors import RepoError
from cloudhop.main import app
from cloudhop.web import check_repo_allowed
from cloudhop.jobs import interrupted_moves
from cloudhop import web
from cloudhop.routes import signin as signin_routes

ORIGIN = {'Origin': 'http://localhost:5173'}


@pytest.fixture(autouse=True)
def fresh_db():
    db.connect(':memory:')
    auth._admin_failures.clear()


@pytest.fixture
def client():
    return TestClient(app, base_url='http://localhost:5173')


def test_site_checks_refuse_private_addresses_and_private_redirects():
    def handler(request):
        return httpx.Response(302, headers={'location': 'http://169.254.169.254/latest/meta-data/'})
    net.use(httpx.MockTransport(handler))
    net.check_addresses = True
    try:
        for url in ['http://127.0.0.1:6379/', 'http://10.0.0.5/', 'http://169.254.169.254/', 'http://[::1]/', 'file:///etc/passwd', 'http://localhost/']:
            with pytest.raises(net.UnsafeAddress):
                asyncio.run(net.public_get(url))
        # A public address that redirects to the metadata service is stopped at the redirect.
        with pytest.raises(net.UnsafeAddress):
            asyncio.run(net.public_get('http://93.184.215.14/'))
    finally:
        net.check_addresses = False


def test_github_app_accounts_reach_only_repos_the_user_confirmed():
    account = {'kind': 'github_app', 'data': json.dumps({'installationId': '1', 'repos': ['acme/shop']})}
    check_repo_allowed(account, 'Acme/Shop')
    with pytest.raises(RepoError) as refused:
        check_repo_allowed(account, 'acme/payroll')
    assert refused.value.status == 404
    with pytest.raises(RepoError) as old:
        check_repo_allowed({'kind': 'github_app', 'data': json.dumps({'installationId': '1'})}, 'acme/shop')
    assert old.value.status == 403 and 'Reconnect' in old.value.message
    check_repo_allowed({'kind': 'github_token', 'data': '{}'}, 'anything/at-all')


def test_a_planned_move_starts_once_and_a_restart_leaves_running_moves_failed():
    db.run("INSERT INTO moves (id, project_id, created_at, status, plan, state) VALUES ('m', 'p', 1, 'planned', '{}', '{}')")
    assert db.run("UPDATE moves SET status = 'running' WHERE id = 'm' AND status = 'planned'") == 1
    assert db.run("UPDATE moves SET status = 'running' WHERE id = 'm' AND status = 'planned'") == 0
    db.run("UPDATE moves SET state = ? WHERE id = 'm'", json.dumps({'steps': {'create': {'status': 'done'}, 'deploy': {'status': 'running'}}}))
    interrupted_moves()
    move = db.one("SELECT status, state FROM moves WHERE id = 'm'")
    steps = json.loads(move['state'])['steps']
    assert move['status'] == 'failed' and steps['deploy']['status'] == 'failed' and steps['create']['status'] == 'done'


def test_admin_sign_in_is_off_on_https_and_pauses_after_many_wrong_tokens(client):
    assert auth.admin_enabled({'ADMIN_TOKEN': 'x', 'PUBLIC_URL': 'https://cloudhop.example'}) is False
    assert auth.admin_enabled({'ADMIN_TOKEN': 'x', 'PUBLIC_URL': 'http://localhost:5173'}) is True
    for _ in range(auth.ADMIN_FAILURE_LIMIT):
        assert client.post('/api/auth/login', json={'token': 'wrong'}, headers=ORIGIN).status_code == 401
    assert client.post('/api/auth/login', json={'token': 'test-admin-token'}, headers=ORIGIN).status_code == 429
    # Only that address is paused: someone else still signs in.
    other = TestClient(app, base_url='http://localhost:5173', client=('10.0.0.2', 50000))
    assert other.post('/api/auth/login', json={'token': 'test-admin-token'}, headers=ORIGIN).status_code == 200


def test_large_bodies_are_refused_before_they_are_read(client):
    big = client.post('/api/report', content=b'{"x":"' + b'a' * 70_000 + b'"}', headers={'Content-Type': 'application/json', 'Authorization': 'Bearer x'})
    assert big.status_code == 413
    assert client.post('/api/auth/login', content=b'a' * 1_000_001, headers={**ORIGIN, 'Content-Type': 'application/json'}).status_code == 413


def test_agent_never_reads_likely_secret_files():
    for path in ['.env', 'config/.env.production', '.git-credentials', 'deploy/key.jks', 'infra/prod.tfvars.json', 'terraform.tfstate.backup',
                 '.docker/config.json', 'gcp/service-account-prod.json', '.pgpass', 'certs/server.pem']:
        assert agent.SECRET_NAME.search(path), path
    for path in ['.env.example', 'src/app.py', 'package.json', 'docs/keys.md']:
        assert not agent.SECRET_NAME.search(path), path


def test_old_github_app_account_asks_for_reconnect_and_reconnecting_saves_its_repos(client, monkeypatch, fake_hosts):
    monkeypatch.setenv('GITHUB_CLIENT_ID', 'cid')
    monkeypatch.setenv('GITHUB_CLIENT_SECRET', 'secret')
    monkeypatch.setenv('GITHUB_APP_ID', '1')
    monkeypatch.setenv('GITHUB_APP_SLUG', 'cloudhop')
    monkeypatch.setenv('GITHUB_APP_PRIVATE_KEY', 'unused')

    async def owner(_env, _installation):
        return 'acme'
    monkeypatch.setattr(signin_routes, 'installation_owner', owner)
    assert client.post('/api/auth/login', json={'token': 'test-admin-token'}, headers=ORIGIN).status_code == 200
    db.run("INSERT INTO accounts (id, user_id, kind, label, data, created_at) VALUES ('a1', ?, 'github_app', 'acme', ?, 1)",
           auth.LOCAL_ADMIN, json.dumps({'installationId': '42', 'owner': 'acme'}))

    listed = client.get('/api/accounts').json()['accounts']
    assert listed[0]['needsReconnect'] is True
    repos = client.get('/api/accounts/a1/repos')
    assert repos.status_code == 403 and 'Reconnect' in repos.json()['error']

    setup = client.get('/api/github/setup?installation_id=42', follow_redirects=False)
    assert setup.status_code == 302 and setup.headers['location'].startswith('https://github.com/login/oauth/authorize')
    fake_hosts({
        'POST github.com/login/oauth/access_token': {'access_token': 'user-token'},
        'GET api.github.com/user/installations/42/repositories': {'repositories': [{'full_name': 'Acme/Shop'}]},
        'GET api.github.com/user/installations': {'installations': [{'id': 42}]},
    })
    done = client.get(f"/api/auth/callback?code=c&state={client.cookies['cloudhop_state']}", follow_redirects=False)
    assert done.status_code == 302 and done.headers['location'].endswith('#/accounts?install=updated')
    account = client.get('/api/accounts').json()['accounts'][0]
    assert account['needsReconnect'] is False and account['data']['repos'] == ['acme/shop']
    assert len(client.get('/api/accounts').json()['accounts']) == 1


def _app_project(client, monkeypatch, permission_route):
    """A GitHub App account confirmed for acme/shop at install time, and a project on it ready to deploy."""
    from cloudhop import providers
    async def token(_env, _installation):
        return 'installation-token'
    monkeypatch.setattr(providers, 'installation_token', token)
    assert client.post('/api/auth/login', json={'token': 'test-admin-token'}, headers=ORIGIN).status_code == 200
    db.run("UPDATE users SET github_id = 7, login = 'octo' WHERE id = ?", auth.LOCAL_ADMIN)
    db.run("INSERT INTO accounts (id, user_id, kind, label, data, created_at) VALUES ('a1', ?, 'github_app', 'acme', ?, 1)",
           auth.LOCAL_ADMIN, json.dumps({'installationId': '42', 'owner': 'acme', 'repos': ['acme/shop']}))
    db.run("""INSERT INTO projects (id, user_id, provider, repo, account_id, report_hash, kind, clouds, pr_url, created_at)
              VALUES ('p1', ?, 'github', 'acme/shop', 'a1', 'h', 'cloud', ?, 'https://github.com/acme/shop/pull/1', 1)""",
           auth.LOCAL_ADMIN, json.dumps({'aws': {'region': 'us-east-1'}}))
    routes = {
        'GET api.github.com/repos/acme/shop/collaborators/octo/permission': permission_route,
        'GET api.github.com/repos/acme/shop/actions/workflows/cloudhop.yml/runs': {'workflow_runs': []},
        'POST api.github.com/repos/acme/shop/actions/workflows/cloudhop.yml/dispatches': '',
        'GET api.github.com/repos/acme/shop': {'default_branch': 'main', 'full_name': 'acme/shop'},
    }
    return routes


def test_github_app_access_is_rechecked_so_people_removed_from_a_repo_lose_it(client, fake_hosts, monkeypatch):
    web._repo_access.clear()
    # GitHub now says this person may only read the repo: an org removed their write access after the install.
    routes = _app_project(client, monkeypatch, {'permission': 'read', 'user': {'id': 7, 'login': 'octo'}})
    hosts = fake_hosts(routes)
    deploy = {'action': 'deploy', 'cloud': 'aws', 'approved': True}
    refused = client.post('/api/projects/p1/run', json=deploy, headers=ORIGIN)
    assert refused.status_code == 403, refused.text
    assert not any('dispatches' in call['url'] for call in hosts.calls), 'the installation token was used on a repo the person lost'

    # Someone else now holds the login: a permission that belongs to another GitHub user does not count.
    web._repo_access.clear()
    hosts = fake_hosts({**routes, 'GET api.github.com/repos/acme/shop/collaborators/octo/permission': {'permission': 'admin', 'user': {'id': 99, 'login': 'octo'}}})
    assert client.post('/api/projects/p1/run', json=deploy, headers=ORIGIN).status_code == 403

    # Not a collaborator at all.
    web._repo_access.clear()
    fake_hosts({**routes, 'GET api.github.com/repos/acme/shop/collaborators/octo/permission': httpx.Response(404, json={'message': 'Not Found'})})
    assert client.post('/api/projects/p1/run', json=deploy, headers=ORIGIN).status_code == 403

    # Still a writer: the action goes ahead.
    web._repo_access.clear()
    hosts = fake_hosts({**routes, 'GET api.github.com/repos/acme/shop/collaborators/octo/permission': {'permission': 'write', 'user': {'id': 7, 'login': 'octo'}}})
    assert client.post('/api/projects/p1/run', json=deploy, headers=ORIGIN).status_code == 202
    assert any('dispatches' in call['url'] for call in hosts.calls)


def test_analyze_never_reads_private_repos_with_the_servers_token(client, fake_hosts, monkeypatch):
    monkeypatch.setitem(web.env, 'GITHUB_TOKEN', 'server-token')
    assert client.post('/api/auth/login', json={'token': 'test-admin-token'}, headers=ORIGIN).status_code == 200
    manifest = {
        'GET api.github.com/repos/acme/secret/git/trees/HEAD': {'tree': [{'path': 'package.json', 'type': 'blob', 'size': 40}], 'truncated': False},
        'GET raw.githubusercontent.com/acme/secret/HEAD/package.json': '{"dependencies":{"express":"4","pg":"8"}}',
    }
    hosts = fake_hosts({'GET api.github.com/repos/acme/secret': {'private': True, 'visibility': 'private'}, **manifest})
    refused = client.post('/api/analyze', json={'repo': 'acme/secret'}, headers=ORIGIN)
    assert refused.status_code == 404
    assert not any('git/trees' in call['url'] or 'raw.githubusercontent' in call['url'] for call in hosts.calls), 'a private repo was read'

    hosts = fake_hosts({**manifest, 'GET api.github.com/repos/acme/secret': {'private': False, 'visibility': 'public'}})
    assert client.post('/api/analyze', json={'repo': 'acme/secret'}, headers=ORIGIN).status_code == 200


def test_random_tokens_are_always_43_letters_and_digits():
    from cloudhop.store import random_token
    tokens = [random_token() for _ in range(2000)]
    # Stripping + and / from base64 made some 39 characters long, so length checks failed now and then.
    assert {len(token) for token in tokens} == {43}
    assert all(token.isascii() and token.isalnum() for token in tokens)
    assert len(set(tokens)) == len(tokens)
