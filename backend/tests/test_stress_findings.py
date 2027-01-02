"""What the load and scale tests found: requests sent together, many open pages, a code host that does not answer, and
two server processes on one database."""
import asyncio
import sqlite3

import httpx
import pytest
from test_api import ORIGIN, PUBLIC_HOST, approved_run, client, fresh_db, github_routes  # noqa: F401
from test_state_and_costs import shop  # noqa: F401

from cloudhop import db, net, web
from cloudhop.errors import RepoError, Unreachable
from cloudhop.main import app
from cloudhop.providers import ADAPTERS
from cloudhop.timeutil import now_ms

API = 'api.github.com/repos/acme/shop'
PROTECT = f'PUT {API}/environments/cloudhop'


def install(client, shop):  # noqa: F811
    return client.post(f'/api/projects/{shop.id}/install', headers=ORIGIN)


def opened(shop):  # noqa: F811
    return sum(call['method'] == 'POST' and call['url'].endswith('/pulls') for call in shop.hosts.calls)


# Installing

def test_installs_sent_together_open_one_pull_request(client, shop):  # noqa: F811
    async def slow(request):
        await asyncio.sleep(0.01)
        return shop.hosts.handler(request)

    async def burst():
        net.use(httpx.MockTransport(slow))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=str(client.base_url), cookies=dict(client.cookies), headers=ORIGIN) as person:
            return await asyncio.gather(*(person.post(f'/api/projects/{shop.id}/install') for _ in range(20)))
    answers = asyncio.run(burst())
    assert sorted(answer.status_code for answer in answers) == [200] + [409] * 19
    assert 'already installing' in next(answer for answer in answers if answer.status_code == 409).json()['error']
    assert opened(shop) == 1


@pytest.mark.parametrize('failure', [httpx.Response(500, json={}), httpx.ConnectError('refused')])
def test_a_failed_install_does_not_block_the_next_one(client, shop, failure):  # noqa: F811
    def fail(_request):
        if isinstance(failure, Exception):
            raise failure
        return failure
    shop.host(**{f'POST {API}/pulls': fail})
    assert install(client, shop).status_code in (502, 504)
    shop.host()
    assert install(client, shop).status_code == 200


def test_an_install_cut_off_by_a_restart_blocks_only_for_a_while(client, shop):  # noqa: F811
    db.run('UPDATE projects SET installing_at = ? WHERE id = ?', now_ms(), shop.id)
    assert install(client, shop).status_code == 409
    db.run('UPDATE projects SET installing_at = ? WHERE id = ?', now_ms() - web.INSTALL_RESERVE_MS - 1, shop.id)
    assert install(client, shop).status_code == 200


FILES = [{'path': '.cloudhop/ci.sh', 'content': 'new'}, {'path': 'same.yml', 'content': 'same'}, {'path': 'added.yml', 'content': 'added'}, {'path': 'api/Dockerfile', 'content': 'generated'}]


def on_branch(ref):
    """The earlier install's branch: ci.sh is old, same.yml is current, the Dockerfile was corrected by hand."""
    def read(request):
        url = httpx.URL(str(request.url))
        assert ref in str(url), 'files must be compared with the open request, not the default branch'
        text = next((text for path, text in {'ci.sh': 'old', 'same.yml': 'same', 'Dockerfile': 'mine'}.items() if path in str(url)), None)
        return httpx.Response(404, json={}) if text is None else text
    return read


HOSTS = {
    'gitlab': {
        'repo': 'group/app', 'previous': 'https://gitlab.com/group/app/-/merge_requests/7', 'info': {},
        'routes': lambda state: {'GET /merge_requests/7': {'state': 'opened' if state else 'merged', 'source_branch': 'cloudhop/install-1', 'target_branch': 'main', 'web_url': 'https://gitlab.com/group/app/-/merge_requests/7'},
                                 'GET /repository/files/': on_branch('ref=cloudhop%2Finstall-1'), 'POST /repository/commits': {}, 'PUT /merge_requests/7': {},
                                 'POST /merge_requests': {'web_url': 'new'}},
        'push': '/repository/commits', 'open': '/merge_requests'},
    'bitbucket': {
        'repo': 'team/shop', 'previous': 'https://bitbucket.org/team/shop/pull-requests/7', 'info': {},
        'routes': lambda state: {'GET /pullrequests/7': {'state': 'OPEN' if state else 'MERGED', 'title': 't', 'source': {'branch': {'name': 'cloudhop/install-1'}, 'commit': {'hash': 'short'}},
                                                         'destination': {'branch': {'name': 'main'}}, 'links': {'html': {'href': 'https://bitbucket.org/team/shop/pull-requests/7'}}},
                                 'GET /commit/short': {'hash': 'short-and-the-rest'}, 'GET /src/': on_branch('/src/short-and-the-rest/'), 'GET /refs/branches/main': {'target': {'hash': 'main-tip'}},
                                 'POST /src': {}, 'PUT /pullrequests/7': {}, 'POST /pullrequests': {'links': {'html': {'href': 'new'}}}},
        'push': '/src', 'open': '/pullrequests'},
    'azure': {
        'repo': 'contoso/web/api', 'previous': 'https://dev.azure.com/contoso/web/_git/api/pullrequest/7', 'info': {'repositoryId': 'id'},
        'routes': lambda state: {'GET /pullrequests/7': {'status': 'active' if state else 'completed', 'sourceRefName': 'refs/heads/cloudhop/install-1', 'targetRefName': 'refs/heads/main'},
                                 'GET /items?path': on_branch('version=cloudhop%2Finstall-1'), 'GET /refs?filter=heads%2Fcloudhop%2Finstall-1': {'value': [{'objectId': 'branch-tip'}]},
                                 'GET /refs?filter=heads%2Fmain': {'value': [{'objectId': 'main-tip'}]}, 'POST /pushes': {}, 'PATCH /pullrequests/7': {},
                                 'POST /pullrequests': {'pullRequestId': 8}},
        'push': '/pushes', 'open': '/pullrequests'},
}


async def again(fake_hosts, name, still_open, files=FILES):
    host = HOSTS[name]
    hosts = fake_hosts(host['routes'](still_open))
    url = await ADAPTERS[name].open_change_request({'auth': 'x'}, host['repo'], {'defaultBranch': 'main', **host['info']}, files, set(), 'Add Cloudhop', 'desc', previous=host['previous'])
    posts = [call for call in hosts.calls if call['method'] == 'POST']
    return host, url, [call for call in posts if host['push'] in call['url']], [call for call in posts if call['url'].split('?')[0].endswith(host['open'])]


@pytest.mark.parametrize('name', HOSTS)
async def test_installing_again_updates_the_open_request_on_every_code_host(fake_hosts, name):
    host, url, pushes, requests = await again(fake_hosts, name, still_open=True)
    assert url == host['previous'] and not requests
    body = pushes[0]['body']
    assert len(pushes) == 1 and 'cloudhop/install-1' in body
    assert 'ci.sh' in body and 'added.yml' in body
    assert 'same.yml' not in body and 'Dockerfile' not in body, 'unchanged files and a corrected Dockerfile are left alone'
    if name == 'gitlab':
        assert '"update"' in body and '"create"' in body and 'start_branch' not in body
    if name == 'bitbucket':
        assert 'short-and-the-rest' in body
    if name == 'azure':
        assert 'branch-tip' in body and '"edit"' in body and '"add"' in body


@pytest.mark.parametrize('name', HOSTS)
async def test_nothing_is_pushed_when_the_open_request_is_current(fake_hosts, name):
    host, url, pushes, requests = await again(fake_hosts, name, still_open=True, files=FILES[1:2])
    assert (url, pushes, requests) == (host['previous'], [], [])


@pytest.mark.parametrize('name', HOSTS)
async def test_a_merged_request_is_followed_by_a_new_one(fake_hosts, name):
    host, url, pushes, requests = await again(fake_hosts, name, still_open=False)
    assert url != host['previous'] and len(pushes) == len(requests) == 1
    assert 'cloudhop/install-1"' not in pushes[0]['body'] and 'Dockerfile' in pushes[0]['body']


# Open project pages

def listed(shop):  # noqa: F811
    return sum('/runs?' in call['url'] for call in shop.hosts.calls)


@pytest.fixture
def open_page(shop):  # noqa: F811
    db.run("UPDATE projects SET pr_url = 'https://github.com/acme/shop/pull/1' WHERE id = ?", shop.id)
    shop.live()
    shop.host()
    return shop


def test_open_tabs_share_one_answer_from_github(open_page, monkeypatch):
    for _ in range(5):
        assert open_page.status()['runsError'] is None
    assert len(open_page.hosts.calls) == 2, 'one for the repo, one for its runs'
    real = web.time.monotonic
    monkeypatch.setattr(web.time, 'monotonic', lambda: real() + 15)
    open_page.status()
    assert (listed(open_page), len(open_page.hosts.calls)) == (2, 3), 'the next poll gets new runs, not the repo again'


def test_a_run_started_here_shows_at_once(open_page):
    open_page.status()
    assert open_page.run('deploy', 'aws').status_code == 202
    before = listed(open_page)
    open_page.status()
    assert listed(open_page) == before + 1


def test_starting_an_action_never_trusts_the_kept_list(open_page):
    assert open_page.status()['runs'] == []
    open_page.host(runs=[{'id': 1, 'display_title': 'cloudhop deploy aws', 'status': 'in_progress'}])
    assert open_page.status()['runs'] == [], 'still the kept list'
    assert open_page.run('deploy', 'aws').status_code == 409


def test_a_failed_answer_is_not_kept(open_page):
    good = open_page.hosts.routes
    open_page.hosts.routes = {}
    assert open_page.status()['runsError']
    open_page.hosts.routes = good
    assert open_page.status()['runsError'] is None


# A code host that does not answer

SILENT = 'GitHub is not answering. Try again in a few minutes.'


def no_answer(request):
    raise httpx.ConnectTimeout('timed out', request=request)


def test_a_code_host_that_does_not_answer_is_named(client, open_page):  # noqa: F811
    net.use(httpx.MockTransport(no_answer))
    status = open_page.status()
    assert status['runsError'] == SILENT and status['project']['active'] == 'aws', 'the rest of the page still shows'
    for answer in (open_page.run('deploy', 'aws'), install(client, open_page)):
        assert (answer.status_code, answer.json()['error']) == (504, SILENT)
    assert db.one("SELECT COUNT(*) AS n FROM ops_log WHERE kind = 'provider_error' AND message LIKE 'GitHub did not answer%'")['n']


async def test_every_code_host_is_named(fake_hosts):
    net.use(httpx.MockTransport(no_answer))
    for name, title in (('gitlab', 'GitLab'), ('bitbucket', 'Bitbucket'), ('azure', 'Azure DevOps')):
        with pytest.raises(Unreachable, match=f'{title} is not answering'):
            await ADAPTERS[name].whoami({'auth': 'x', 'organization': 'contoso'})


def test_no_pull_request_opens_when_protecting_the_repo_got_no_answer(client, shop):  # noqa: F811
    shop.host(**{PROTECT: no_answer})
    assert install(client, shop).status_code == 504
    assert opened(shop) == 0


# Two server processes on one database

@pytest.fixture
def shared_db(tmp_path):
    before = db._conn
    db.connect(str(tmp_path / 'shared.db'))
    other = sqlite3.connect(tmp_path / 'shared.db', timeout=0, isolation_level=None)
    yield other
    other.close()
    db._conn.close()
    db._conn = before


def test_the_lock_also_holds_for_another_process(shared_db):
    with db.locked():
        assert db.one('SELECT COUNT(*) AS n FROM ops_log')['n'] == 0
        with pytest.raises(sqlite3.OperationalError, match='locked'):
            shared_db.execute("INSERT INTO ops_log (at, kind, message) VALUES (1, 'x', 'other')")
        db.batch([("INSERT INTO ops_log (at, kind, message) VALUES (1, 'x', 'mine')", ())])
        assert shared_db.execute('SELECT COUNT(*) FROM ops_log').fetchone() == (0,), 'saved together, at the end'
    shared_db.execute("INSERT INTO ops_log (at, kind, message) VALUES (1, 'x', 'other')")
    assert db.one('SELECT COUNT(*) AS n FROM ops_log')['n'] == 2


def test_nothing_is_saved_when_locked_work_fails(shared_db):
    with pytest.raises(RepoError), db.locked():
        db.batch([("INSERT INTO ops_log (at, kind, message) VALUES (1, 'x', 'mine')", ())])
        raise RepoError(409, 'no')
    assert db.one('SELECT COUNT(*) AS n FROM ops_log')['n'] == 0
    db.run("INSERT INTO ops_log (at, kind, message) VALUES (1, 'x', 'later')")
    assert shared_db.execute('SELECT COUNT(*) FROM ops_log').fetchone() == (1,)


def test_a_repo_another_process_just_added_is_refused_not_an_error(client, shop, monkeypatch):  # noqa: F811
    real = db.one
    monkeypatch.setattr(db, 'one', lambda sql, *args: None if 'lower(repo)' in sql else real(sql, *args))
    account = real('SELECT account_id FROM projects')['account_id']
    answer = client.post('/api/projects', json={'accountId': account, 'repo': 'acme/shop'}, headers=ORIGIN)
    assert (answer.status_code, answer.json()['error']) == (409, 'That repo is already added')


def test_a_deploy_report_is_checked_and_applied_under_that_lock(shop, monkeypatch):  # noqa: F811
    from cloudhop.routes import projects
    real, held = projects.report_rejection, []
    monkeypatch.setattr(projects, 'report_rejection', lambda *args: held.append(db.conn().in_transaction) or real(*args))
    shop.live()
    request_id = approved_run(shop.id, 'deploy', 'aws')
    body = {'event': 'deployed', 'cloud': 'aws', 'url': f'https://{PUBLIC_HOST}', 'requestId': request_id}
    assert [shop.report(**body).json()['applied'] for _ in range(2)] == [True, False]
    assert held == [True, True]
