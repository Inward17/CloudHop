"""Where Cloudhop says an app runs, what still bills for it, and what stops an action: the cases that used to go wrong."""
import asyncio
import json
from datetime import datetime, timezone

import httpx
import pytest
from test_api import ORIGIN, PUBLIC_HOST, REPO, TOKEN, approved_run, client, fresh_db, github_routes, sign_in  # noqa: F401

from cloudhop import db, hosting, jobs, web
from cloudhop.timeutil import now_ms

GCP = {'projectId': 'acme-shop', 'projectNumber': '123456789', 'region': 'us-central1'}


@pytest.fixture
def shop(client, fake_hosts):  # noqa: F811
    """A project with AWS and Google Cloud connected. shop.live() puts the app on a cloud; shop.hosts records calls."""
    class Shop:
        def host(self, runs=(), **more):
            self.hosts = fake_hosts({**more, **{key: value for key, value in github_routes(runs).items() if key not in more}, 'GET ' + PUBLIC_HOST: 'ok'})
            return self.hosts

        def live(self, active='aws', previous=None, servers=('aws',)):
            db.run('UPDATE projects SET active = ?, previous = ?, url = ?, servers = ? WHERE id = ?', active, previous, f'https://{PUBLIC_HOST}', json.dumps(list(servers)), self.id)

        def run(self, action, cloud, **more):
            return client.post(f'/api/projects/{self.id}/run', json={'action': action, 'cloud': cloud, 'approved': True, **more}, headers=ORIGIN)

        def report(self, **body):
            return client.post('/api/report', json=body, headers={'Authorization': f'Bearer {self.token}'})

        def status(self):
            return client.get(f'/api/projects/{self.id}/status').json()

        def connect(self, **change):
            return client.put(f'/api/projects/{self.id}/clouds/gcp', json={**GCP, **change}, headers=ORIGIN)
    made = Shop()
    sign_in(client)
    made.host()
    account = client.post('/api/accounts', json={'kind': 'github_token', 'token': TOKEN}, headers=ORIGIN).json()['id']
    created = client.post('/api/projects', json={'accountId': account, 'repo': REPO}, headers=ORIGIN).json()
    made.id, made.token = created['id'], created['reportToken']
    made.aws = client.post('/api/accounts', json={'kind': 'aws', 'accountId': '123456789012', 'region': 'us-east-1', 'label': 'Main'}, headers=ORIGIN).json()['id']
    assert client.put(f'/api/projects/{made.id}/clouds/aws', json={'accountId': made.aws}, headers=ORIGIN).status_code == 200
    assert made.connect().status_code == 200
    return made


def test_a_late_switch_report_counts_after_a_check_or_refresh(shop):
    shop.live()
    hour_ago = now_ms() - 3600_000
    switch = approved_run(shop.id, 'switch', 'gcp', 'aws', at=hour_ago)
    approved_run(shop.id, 'verify', 'aws', at=hour_ago + 1)
    approved_run(shop.id, 'report', 'aws', at=hour_ago + 2)
    refused = approved_run(shop.id, 'deploy', 'aws', at=hour_ago + 3)
    db.run("UPDATE runs SET status = 'failed' WHERE id = ?", refused)
    body = {'event': 'switched', 'cloud': 'gcp', 'from': 'aws', 'requestId': switch, 'url': f'https://{PUBLIC_HOST}'}
    assert shop.report(**body).json()['applied'] is True
    assert shop.status()['project']['active'] == 'gcp'
    again = shop.report(**body).json()
    assert (again['applied'], again['current']) == (False, True), 'sending it twice is no error'


def test_a_run_github_started_despite_an_error_still_counts(shop):
    shop.live()
    dispatch = 'POST api.github.com/repos/acme/shop/actions/workflows/cloudhop.yml/dispatches'
    shop.host(**{dispatch: httpx.Response(502, text='bad gateway')})
    assert shop.run('deploy', 'aws').status_code == 502
    request_id = db.one('SELECT id FROM runs')['id']
    assert shop.report(event='deployed', cloud='aws', requestId=request_id, url=f'https://{PUBLIC_HOST}').json()['applied'] is True


def test_the_pipeline_can_check_its_token_and_gets_the_health_path(client, shop):  # noqa: F811
    db.run("UPDATE projects SET health_path = '/api/health' WHERE id = ?", shop.id)
    assert shop.report(event='started', cloud='aws', requestId='r1').json() == {'ok': True, 'healthPath': '/api/health'}
    assert not db.one("SELECT 1 FROM reports WHERE event = 'started'"), 'not part of the history'
    assert client.post('/api/report', json={'event': 'started', 'cloud': 'aws'}, headers={'Authorization': 'Bearer wrong'}).status_code == 401


def test_a_failed_run_is_shown_and_does_not_block_the_next_one(shop):
    shop.live()
    first = shop.run('deploy', 'aws').json()['requestId']
    assert shop.run('deploy', 'aws').status_code == 409
    shop.report(event='run_failed', cloud='aws', action='deploy', restored=True, requestId=first)
    assert shop.status()['events'][0]['event'] == 'run_failed'
    assert shop.run('deploy', 'aws').status_code == 202


def test_a_cloud_with_the_apps_server_keeps_its_region_and_account(shop):
    assert shop.connect(region='europe-west1').status_code == 200, 'nothing runs there yet'
    approved_run(shop.id, 'deploy', 'gcp')
    db.run("UPDATE projects SET servers = '[\"gcp\"]' WHERE id = ?", shop.id)
    assert shop.connect(region='us-central1').status_code == 200, 'a deploy that never worked can be corrected'
    shop.live('gcp', None, ['gcp'])
    for change in ({'region': 'europe-west1'}, {'projectId': 'other-shop'}):
        answer = shop.connect(**change)
        assert answer.status_code == 409 and 'lose that data' in answer.json()['error']
    assert shop.connect().status_code == 200, 'saving the same values again is fine'
    # Left behind by two switches: neither live nor standby, but the server is there.
    shop.live('hetzner', 'aws', ['aws', 'gcp', 'hetzner'])
    db.run("INSERT INTO reports (project_id, at, event, data) VALUES (?, 1, 'deployed', ?)", shop.id, json.dumps({'event': 'deployed', 'cloud': 'gcp'}))
    assert shop.connect(region='europe-west1').status_code == 409
    shop.live('hetzner', 'aws', ['aws', 'hetzner'])
    assert shop.connect(region='europe-west1').status_code == 200, 'removed, so it can be set up anew'


def workflow_run(status, title='cloudhop deploy aws', run_id=5):
    return {'id': run_id, 'display_title': title, 'status': status, 'conclusion': None, 'html_url': 'https://github.com/acme/shop/actions/runs/5', 'run_started_at': '2026-01-01T00:00:00Z'}


@pytest.mark.parametrize('status, words', [('waiting', 'waiting for approval on GitHub'), ('action_required', 'waiting for approval on GitHub'),
                                           ('queued', 'still waiting to start'), ('pending', 'still waiting to start'), ('in_progress', 'still running')])
def test_a_held_run_says_what_holds_it_and_where(shop, status, words):
    shop.live()
    shop.host(runs=[workflow_run(status)])
    answer = shop.run('deploy', 'aws')
    assert answer.status_code == 409 and words in answer.json()['error']
    assert ('actions/runs/5' in answer.json()['error']) is (status != 'in_progress')


def test_a_daily_refresh_waiting_for_a_reviewer_gives_way(shop):
    shop.live()
    cancel = 'POST api.github.com/repos/acme/shop/actions/runs/5/cancel'
    created = 1767225600_000  # When workflow_run() says the run was made.

    def refresh(by, at=created - 1000):
        db.run('DELETE FROM runs')
        db.run("INSERT INTO runs (id, project_id, action, cloud, source, requested_by, at, status) VALUES ('daily', ?, 'report', 'aws', '', ?, ?, 'requested')", shop.id, by, at)

    def cancelled(hosts):
        return any(call['url'].endswith('/runs/5/cancel') for call in hosts.calls)

    def daily():
        return db.one("SELECT status FROM runs WHERE id = 'daily'")['status']
    runs = [workflow_run('waiting', 'cloudhop report aws')]
    refresh('cloudhop')
    hosts = shop.host(runs=runs, **{cancel: {}})
    assert shop.run('deploy', 'aws').status_code == 202
    assert cancelled(hosts) and daily() == 'failed', 'so it is asked for again later that day'
    # An action that is refused leaves it alone: it does not fit, or another was just started.
    refresh('cloudhop')
    hosts = shop.host(runs=runs, **{cancel: {}})
    assert shop.run('deploy', 'gcp').status_code == 409
    approved_run(shop.id, 'verify', 'aws', at=now_ms())
    assert shop.run('deploy', 'aws').status_code == 409
    assert not cancelled(hosts) and daily() == 'requested'
    # One a person asked for, in Cloudhop or on GitHub, is theirs.
    for by, at in (('octo', created - 1000), ('cloudhop', created + 3600_000)):
        refresh(by, at)
        hosts = shop.host(runs=runs, **{cancel: {}})
        assert 'waiting for approval' in shop.run('deploy', 'aws').json()['error']
        assert not cancelled(hosts)
    # It finished just before it could be cancelled.
    refresh('cloudhop')
    shop.host(runs=runs, **{cancel: httpx.Response(409, json={'message': 'Cannot cancel a workflow run that is completed.'})})
    assert shop.run('deploy', 'aws').status_code == 202 and daily() == 'requested'


def test_every_billed_server_is_listed_and_deleting_the_project_asks_first(client, shop):  # noqa: F811
    shop.live('hetzner', 'gcp', ['aws', 'gcp', 'hetzner'])
    assert shop.status()['project']['servers'] == ['aws', 'gcp', 'hetzner']

    def delete(**more):
        return client.request('DELETE', f'/api/projects/{shop.id}', json={'confirm': REPO, **more}, headers=ORIGIN)
    refused = delete()
    assert refused.status_code == 409 and 'AWS, GCP, Hetzner' in refused.json()['error']
    assert delete(leaveServers=True).status_code == 200


def test_the_last_known_cost_stays_after_many_newer_events(shop):
    shop.live()
    shop.report(event='report', cloud='aws', costMonthToDate=42.0, currency='USD', costScope='aws-account')
    for _ in range(25):
        shop.report(event='access', cloud='aws', checks=[])
    assert shop.status()['latestCost']['costMonthToDate'] == 42.0


def test_installing_again_updates_the_open_pull_request(client, shop):  # noqa: F811
    api = 'api.github.com/repos/acme/shop'
    pull = {'state': 'open', 'html_url': 'https://github.com/acme/shop/pull/1', 'head': {'ref': 'cloudhop/install-abc', 'sha': 'tip'}, 'base': {'ref': 'main'}}
    more = {f'GET {api}/pulls/1': lambda _request: httpx.Response(200, json=pull), f'GET {api}/git/commits/tip': {'tree': {'sha': 'tree-tip'}},
            f'GET {api}/git/trees/tree-tip': {'tree': [{'path': 'Dockerfile'}]}, f'PATCH {api}/git/refs/heads/cloudhop/install-abc': {}, f'PATCH {api}/pulls/1': {}}
    hosts = shop.host(**more)

    def opened():
        return sum(call['method'] == 'POST' and call['url'].endswith('/pulls') for call in hosts.calls)
    for _ in range(3):
        assert client.post(f'/api/projects/{shop.id}/install', headers=ORIGIN).status_code == 200
    assert opened() == 1
    assert sum(call['method'] == 'PATCH' and '/git/refs/' in call['url'] for call in hosts.calls) == 2
    trees = [json.loads(call['body']) for call in hosts.calls if call['method'] == 'POST' and call['url'].endswith('/git/trees')]
    assert 'Dockerfile' in [item['path'] for item in trees[0]['tree']]
    assert 'Dockerfile' not in [item['path'] for item in trees[1]['tree']], 'one corrected by hand in the pull request is kept'
    pull['state'] = 'closed'
    client.post(f'/api/projects/{shop.id}/install', headers=ORIGIN)
    assert opened() == 2, 'a merged or closed one is not touched'


def test_a_renamed_repo_is_named_with_its_new_name(shop):
    db.run("UPDATE projects SET pr_url = 'https://github.com/acme/shop/pull/1' WHERE id = ?", shop.id)
    assert shop.status()['renamedTo'] is None
    renamed = {**github_routes(), 'GET api.github.com/repos/acme/shop': {'default_branch': 'main', 'full_name': 'acme/store'}}
    shop.hosts.routes = renamed
    web._answers.clear()  # The name is kept for a few minutes.
    assert shop.status()['renamedTo'] == 'acme/store'


def test_an_outage_is_noted_once_and_so_is_its_end(shop, monkeypatch):
    shop.live()

    def check(times):
        for _ in range(times):
            asyncio.run(web.check_site(db.one('SELECT * FROM projects WHERE id = ?', shop.id)))

    def events():
        return [row['event'] for row in db.all("SELECT event FROM reports WHERE event IN ('outage', 'recovered') ORDER BY id")]
    shop.host()
    shop.hosts.routes = {f'GET {PUBLIC_HOST}': httpx.Response(503)}
    check(2)
    assert events() == [], 'one or two failed checks can be a restart'
    check(5)
    assert events() == ['outage']
    shop.hosts.routes = {f'GET {PUBLIC_HOST}': 'ok'}
    check(3)
    assert events() == ['outage', 'recovered']


def test_a_paused_site_is_not_an_outage(shop):
    site = {'platform': 'netlify', 'accountId': 'x', 'paused': True, 'pausedAt': now_ms()}
    shop.live('netlify', None, [])
    db.run('UPDATE projects SET hosting = ? WHERE id = ?', json.dumps({'current': site}), shop.id)

    def check():
        asyncio.run(web.check_site(db.one('SELECT * FROM projects WHERE id = ?', shop.id)))
        return db.one('SELECT COUNT(*) AS n FROM checks')['n'], shop.status()['project']['hosting']['current'].get('paused')
    shop.hosts.routes = {f'GET {PUBLIC_HOST}': httpx.Response(503)}
    assert check() == (0, True)
    db.run("UPDATE projects SET hosting = json_set(hosting, '$.current.pausedAt', ?) WHERE id = ?", now_ms() - 2 * 3600_000, shop.id)
    assert check() == (0, True)
    shop.hosts.routes = {f'GET {PUBLIC_HOST}': 'ok'}
    assert check() == (1, None), 'resumed on the platform: checks count again'


def test_a_pause_saved_during_a_health_check_is_kept(shop, monkeypatch):
    shop.live('netlify', None, [])
    site = {'platform': 'netlify', 'accountId': 'x', 'id': 's1', 'paused': True, 'pausedAt': now_ms() - 2 * 3600_000}
    db.run('UPDATE projects SET hosting = ? WHERE id = ?', json.dumps({'current': site}), shop.id)
    again = now_ms()

    async def answers_while_paused_again(*_, **__):
        db.run("UPDATE projects SET hosting = json_set(hosting, '$.current.pausedAt', ?) WHERE id = ?", again, shop.id)
        return httpx.Response(200)
    monkeypatch.setattr(web.net, 'public_get', answers_while_paused_again)
    asyncio.run(web.check_site(db.one('SELECT * FROM projects WHERE id = ?', shop.id)))
    current = json.loads(db.one('SELECT hosting FROM projects WHERE id = ?', shop.id)['hosting'])['current']
    assert (current['paused'], current['pausedAt']) == (True, again)
    assert db.one('SELECT COUNT(*) AS n FROM checks')['n'] == 0


def test_removing_an_account_a_live_site_uses_asks_first(client, shop):  # noqa: F811
    db.run("INSERT INTO accounts (id, user_id, kind, label, data, created_at) SELECT 'nf', user_id, 'netlify', 'Sites', '{}', 1 FROM projects WHERE id = ?", shop.id)
    db.run('UPDATE projects SET hosting = ? WHERE id = ?', json.dumps({'current': {'platform': 'netlify', 'accountId': 'nf', 'id': 's1', 'name': 'shop'}}), shop.id)
    listed = {account['id']: account['usedBy'] for account in client.get('/api/accounts').json()['accounts']}
    assert listed['nf'] == [REPO] and listed[shop.aws] == [REPO]
    refused = client.delete('/api/accounts/nf', headers=ORIGIN)
    assert refused.status_code == 409 and REPO in refused.json()['error']
    assert client.delete('/api/accounts/nf?confirm=true', headers=ORIGIN).status_code == 200
    paused = client.post(f'/api/projects/{shop.id}/hosting/pause', json={'which': 'current', 'approved': True}, headers=ORIGIN)
    assert paused.status_code == 409 and 'Connect it again' in paused.json()['error']


def test_an_app_that_moved_to_a_platform_is_not_deployed_to_its_old_server(shop):
    shop.live('netlify', 'aws', ['aws'])
    answer = shop.run('deploy', 'aws')
    assert answer.status_code == 409 and 'Netlify' in answer.json()['error']
    assert shop.run('destroy', 'aws', confirmText='aws').status_code == 202, 'its server can still be removed'


@pytest.mark.parametrize('domain, name, zone', [
    ('example.com', '@', 'example.com'), ('shop.example.com', 'shop', 'example.com'), ('a.b.example.com', 'a.b', 'example.com'),
    ('example.co.uk', '@', 'example.co.uk'), ('www.example.com.au', 'www', 'example.com.au'), ('me.io', '@', 'me.io'), ('app.me.io', 'app', 'me.io'), ('co.uk', '@', 'co.uk')])
def test_dns_record_names(domain, name, zone):
    assert hosting.split_domain(domain) == (name, zone)
    kind = hosting.dns_records_for('vercel', domain)[0]['type']
    assert kind == ('A' if name == '@' else 'CNAME')


def test_domains_with_other_letters_are_accepted_and_wildcards_explained(client, shop):  # noqa: F811
    shop.live()

    def save(domain):
        return client.put(f'/api/projects/{shop.id}/domain', json={'domain': domain}, headers=ORIGIN)
    assert save('bücher.example').status_code == 200
    assert json.loads(db.one('SELECT hosting FROM projects')['hosting'])['domain'] == 'xn--bcher-kva.example'
    assert 'Wildcard' in save('*.example.com').json()['error']
    assert save('a' * 70 + '.com').status_code == 400


def test_the_daily_refresh_does_not_pile_up_behind_one_waiting_for_a_reviewer(shop):
    shop.live()
    hosts = shop.host(runs=[workflow_run('waiting', 'cloudhop report aws')])
    asyncio.run(jobs.scheduled())
    assert not any('dispatches' in call['url'] for call in hosts.calls)


def test_a_hosting_platform_is_never_counted_as_a_server():
    from cloudhop.routes.projects import billed_servers
    row = {'id': 'none', 'servers': None, 'created_at': 9e15, 'active': 'vercel', 'previous': 'aws'}
    assert billed_servers(row) == ['aws']


def test_removing_an_old_server_does_not_talk_about_rolling_back():
    from cloudhop.intent import proposal_for
    project = {'clouds': {'aws': {}, 'gcp': {}, 'hetzner': {}}, 'active': 'gcp', 'previous': 'aws', 'servers': ['aws', 'gcp', 'hetzner']}
    assert 'rolling back' in proposal_for('destroy aws', project)['warnings'][0]
    assert 'rolling back' not in proposal_for('destroy hetzner', project)['warnings'][0]


def test_the_servers_of_an_older_project_are_worked_out_once(shop):
    shop.live()
    db.run('UPDATE projects SET servers = NULL WHERE id = ?', shop.id)
    assert shop.status()['project']['servers'] == ['aws']
    assert json.loads(db.one('SELECT servers FROM projects')['servers']) == ['aws']


def test_a_run_list_from_before_an_action_is_not_kept():
    row = {'account_id': 'a1', 'repo': REPO}

    async def page_and_action():
        answer = asyncio.Event()

        async def old():
            await answer.wait()
            return ['before']

        async def new():
            return ['after']
        page = asyncio.create_task(web.remembered('runs', 14, row, old))
        await asyncio.sleep(0)
        web.forget_runs(row)
        answer.set()
        await page
        return await web.remembered('runs', 14, row, new)
    assert asyncio.run(page_and_action()) == ['after']


def test_the_daily_refresh_shows_in_the_run_list_at_once(shop):
    shop.live()
    shop.host()
    key = ('runs', db.one('SELECT account_id FROM projects')['account_id'], REPO)
    web._answers[key] = (9e15, ['before'])
    asyncio.run(jobs.daily_report(db.one('SELECT * FROM projects'), datetime.now(timezone.utc)))
    assert db.one("SELECT 1 AS n FROM runs WHERE action = 'report'") and key not in web._answers
