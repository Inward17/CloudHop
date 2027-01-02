"""Input nobody planned for: malformed requests, odd repos and odd answers from other services. Each one must get a
clear answer and leave nothing behind that breaks later requests."""
import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from cloudhop import db, net, oplog
from cloudhop.analyze import analyze_files
from cloudhop.errors import RepoError, Unreachable
from cloudhop.intent import proposal_for
from cloudhop.main import app
from cloudhop.store import report_data, strict_json
from test_api import ORIGIN, REPO, TOKEN, approved_run, github_routes, sign_in
from test_hosting import CF_TOKEN, routes, setup_project
from test_mcp import new_token, rpc

DEEP = '[' * 300 + ']' * 300
HUGE = '9' * 5000


@pytest.fixture(autouse=True)
def fresh_db():
    db.connect(':memory:')


@pytest.fixture
def client():
    # Errors come back as answers, as on a real server, instead of being raised into the test.
    return TestClient(app, base_url='http://localhost:5173', raise_server_exceptions=False)


def project(client, clouds=('aws', 'gcp')):
    sign_in(client)
    account = client.post('/api/accounts', json={'kind': 'github_token', 'token': TOKEN}, headers=ORIGIN).json()['id']
    created = client.post('/api/projects', json={'accountId': account, 'repo': REPO}, headers=ORIGIN).json()
    db.run('UPDATE projects SET clouds = ? WHERE id = ?', json.dumps({cloud: {} for cloud in clouds}), created['id'])
    return created['id'], created['reportToken']


def post_raw(client, path, text, headers=ORIGIN):
    return client.post(path, content=text, headers={**headers, 'Content-Type': 'application/json'})


@pytest.mark.parametrize('text', ['{"a": NaN}', '{"a": -Infinity}', '{"a": 1e999}', '{"a": "\\ud800"}', f'{{"a": {HUGE}}}', DEEP, '[' * 100_000, b'\xff', '', '{'])
def test_only_json_that_can_be_sent_back_is_accepted(text):
    with pytest.raises(ValueError):
        strict_json(text)


def test_ordinary_json_is_unchanged():
    value = {'a': [1, 2.5, None, True, 'café \U0001f600'], 'b': {'c': {}}}
    assert strict_json(json.dumps(value)) == value == report_data(json.dumps(value))


@pytest.mark.parametrize('field', ['"costMonthToDate": NaN', '"costMonthToDate": 1e999', '"note": "\\ud800"', f'"note": {DEEP}'])
def test_a_report_that_cannot_be_shown_is_refused(client, fake_hosts, field):
    fake_hosts(github_routes())
    _, token = project(client)
    answer = post_raw(client, '/api/report', f'{{"event": "report", "cloud": "aws", {field}}}', {'Authorization': f'Bearer {token}'})
    assert answer.status_code == 400
    assert not db.all('SELECT * FROM reports')


@pytest.mark.parametrize('data', ['{"costMonthToDate": NaN, "currency": "USD"}', '{"costMonthToDate": Infinity}', '{"note": "\\ud800"}', f'{{"note": {DEEP}}}',
                                  '{"costMonthToDate": 5, "currency": ["USD"]}', '{"costMonthToDate": 5, "costScope": "aws-account", "costAccount": {}}',
                                  '{"costMonthToDate": 1' + '0' * 400 + '}', '{"status": []}', '{"checks": [1, null]}', 'not json'])
def test_a_bad_report_saved_earlier_does_not_break_the_pages_that_list_it(client, fake_hosts, data):
    fake_hosts(github_routes())
    project_id, token = project(client)
    cloud = client.post('/api/accounts', json={'kind': 'aws', 'accountId': '123456789012', 'region': 'us-east-1'}, headers=ORIGIN).json()['id']
    client.put(f'/api/projects/{project_id}/clouds/aws', json={'accountId': cloud}, headers=ORIGIN)
    for event in ('report', 'access', 'move_step'):
        db.run('INSERT INTO reports (project_id, at, event, data) VALUES (?, ?, ?, ?)', project_id, db.one('SELECT created_at FROM projects')['created_at'], event,
               data.replace('{', f'{{"event": "{event}", "cloud": "aws", ', 1))
    for path in ('/api/home', '/api/logs', f'/api/projects/{project_id}/status', f'/api/projects/{project_id}/metrics', f'/api/accounts/{cloud}/access'):
        answer = client.get(path)
        assert answer.status_code == 200, (path, answer.text)
    good = client.post('/api/report', json={'event': 'report', 'cloud': 'aws', 'costMonthToDate': 7.5, 'currency': 'USD'}, headers={'Authorization': f'Bearer {token}'})
    assert good.status_code == 200
    assert client.get('/api/home').json()['spend']['total'] == 7.5


def test_an_impossible_cost_reads_as_no_cost(client, fake_hosts):
    fake_hosts(github_routes())
    project_id, token = project(client)
    client.post('/api/report', json={'event': 'report', 'cloud': 'aws', 'costMonthToDate': 1.7e308}, headers={'Authorization': f'Bearer {token}'})
    assert client.get('/api/home').json()['projects'][0]['costMonthToDate'] is None
    assert client.get(f'/api/projects/{project_id}/metrics').json()['costs'] == []


@pytest.mark.parametrize('wrong', [[], {}, 5, None, ['aws']])
def test_fields_of_the_wrong_type_are_refused(client, fake_hosts, wrong):
    fake_hosts(github_routes())
    project_id, token = project(client)
    report = {'Authorization': f'Bearer {token}'}
    run = {'action': 'deploy', 'cloud': 'aws', 'approved': True}
    for path, body, headers in [
        ('/api/accounts', {'kind': wrong}, ORIGIN),
        ('/api/report', {'event': 'report', 'cloud': wrong}, report),
        (f'/api/projects/{project_id}/run', {**run, 'action': wrong}, ORIGIN),
        (f'/api/projects/{project_id}/run', {**run, 'cloud': wrong}, ORIGIN),
        (f'/api/projects/{project_id}/run', {**run, 'action': 'switch', 'source': wrong}, ORIGIN),
        (f'/api/projects/{project_id}/moves', {'to': wrong}, ORIGIN),
        ('/api/analyze', {'repo': REPO, 'credits': [{'cloud': wrong, 'amount': 5, 'expiresOn': '2030-01-01'}]}, ORIGIN),
    ]:
        assert client.post(path, json=body, headers=headers).status_code == 400, (path, body)
    if wrong is not None:
        run_id = approved_run(project_id, 'deploy', 'aws')
        body = {'event': 'deployed', 'cloud': 'aws', 'requestId': run_id, 'from': wrong}
        assert client.post('/api/report', json=body, headers=report).status_code == 400
        assert db.one('SELECT status FROM runs WHERE id = ?', run_id)['status'] == 'requested', 'a refused report does not use up the run'


def test_page_cursors_must_be_ordinary_numbers(client, fake_hosts):
    fake_hosts(github_routes())
    project(client)
    for bad in ('9' * 30, HUGE, '²', '1.r.' + '9' * 30, '1.x.1', '1.r', '1.r.1.1', 'a', '١'):
        assert client.get('/api/logs', params={'before': bad}).status_code == 400, bad[:20]
        assert client.get('/api/ops/logs', params={'before': bad}).status_code == 400, bad[:20]
    for bad in ('²', HUGE, '-1', 'a'):
        assert client.get('/api/ops/logs', params={'limit': bad}).status_code == 400, bad[:20]
    assert client.get('/api/logs', params={'before': '1765000000000.r.12'}).status_code == 200
    assert client.get('/api/ops/logs', params={'before': '12', 'limit': '5'}).status_code == 200


def test_tokens_that_cannot_go_in_a_header_are_refused(client, fake_hosts):
    hosts = fake_hosts(github_routes())
    sign_in(client)
    assert client.post('/api/accounts', json={'kind': 'mcp', 'url': 'https://mcp.example.com/mcp', 'token': 'İ' * 30}, headers=ORIGIN).status_code == 400
    assert client.post('/api/accounts', json={'kind': 'github_token', 'token': 'İ' * 30}, headers=ORIGIN).status_code == 400
    assert not hosts.calls


def test_the_mcp_endpoint_and_the_sign_in_form_refuse_the_same_input(client):
    sign_in(client)
    token = new_token(client)['token']
    assert rpc(client, token, 'tools/call', {'name': ['list_projects'], 'arguments': {}}).json()['error']['code'] == -32602
    for text in ('{"id": NaN}', '[' * 5000):
        assert post_raw(client, '/api/mcp', text, {'Authorization': f'Bearer {token}'}).json()['error']['code'] == -32700
        assert post_raw(client, '/api/auth/login', text).status_code == 401


def test_repos_nobody_would_write_by_hand_are_still_read():
    deep = analyze_files([{'path': 'package.json', 'text': '{"a":' * 100_000}])
    assert 'Could not parse package.json' in deep['unknowns']

    def port(line):
        return analyze_files([{'path': 'Dockerfile', 'text': f'FROM node\nEXPOSE {line}\n'}])['services'][0].get('port')
    assert [port(line) for line in ('8080', '65535', '0', '99999', HUGE, '0 8080', '٣٠٠٠', '99999 80/tcp')] == [8080, 65535, None, None, None, 8080, None, 80]


@pytest.mark.parametrize('text', [
    'password="correct horse battery staple"', "password='correct horse, battery; staple'", '{"db_password": "correct&horse,battery staple"}',
    '{"password": "correct \\"horse\\" battery staple"}', 'password: correct,battery;staple', 'password="correct horse battery staple',
    r'{"body": "{\"password\": \"correct horse battery staple\"}"}', "{'api_key': 'correct \"horse\" battery staple'}",
])
def test_redaction_covers_the_whole_value(text):
    shown = oplog.redact(text)
    assert not any(word in shown for word in ('correct', 'horse', 'battery', 'staple')), shown


def test_redaction_leaves_the_rest_of_the_line_readable():
    assert oplog.redact('{"password": "a b", "name": "bob"}') == '{"password": "[redacted]", "name": "bob"}'
    assert oplog.redact('token=abc, user=bob') == 'token=[redacted], user=bob'
    assert oplog.redact('password=a b&user=bob') == 'password=[redacted] b&user=bob'
    assert oplog.redact('{"password": "", "name": "bob"}') == '{"password": "", "name": "bob"}'
    assert oplog.redact('password="a b\nnext line') == 'password="[redacted]"\nnext line'


def test_commands_on_a_site_that_runs_on_a_hosting_platform():
    site = {'clouds': {'aws': {}, 'gcp': {}}, 'active': 'cloudflare_pages', 'previous': 'vercel', 'servers': []}
    for text in ('deploy to aws', 'deploy', 'switch to gcp', 'roll back', 'refresh costs', 'plan', 'check'):
        reply = proposal_for(text, site)
        assert 'action' not in reply and 'Cloudflare Pages' in reply['reply'], text
    assert proposal_for('check aws connection', site)['cloud'] == 'aws'
    assert proposal_for('destroy aws', site)['action'] == 'destroy'
    assert proposal_for('refresh costs', {**site, 'clouds': {'aws': {}}})['cloud'] == 'aws', 'the only connected cloud'
    assert 'a hosting platform' in proposal_for('deploy', {**site, 'active': 'something_new'})['reply']


ODD = [None, [], {}, 'text', 5, [None], {'tree': None}, {'result': [None]}, {'login': 5}]


@pytest.mark.parametrize('odd', ODD)
def test_odd_answers_from_other_services_become_a_clear_error(client, fake_hosts, odd):
    fake_hosts(routes())
    sign_in(client)
    code, cloudflare, _ = setup_project(client)
    fake_hosts({'GET ': lambda _request: httpx.Response(200, json=odd), 'POST ': lambda _request: httpx.Response(200, json=odd)})
    for method, path, body in [
        ('POST', '/api/analyze', {'repo': REPO}), ('POST', f'/api/projects/{code}/moves', {'to': 'vercel', 'accountId': cloudflare}),
        ('GET', f'/api/projects/{code}/hosting/find?accountId={cloudflare}', None), ('GET', f'/api/projects/{code}/status', None), ('GET', f'/api/accounts/{cloudflare}/access', None),
        ('POST', '/api/accounts', {'kind': 'cloudflare', 'token': CF_TOKEN}), ('POST', '/api/accounts', {'kind': 'github_token', 'token': TOKEN}),
    ]:
        answer = client.request(method, path, json=body, headers=ORIGIN)
        assert answer.status_code != 500, (method, path, answer.text)
    code = db.one("SELECT id FROM accounts WHERE kind = 'github_token'")['id']
    assert client.get(f'/api/accounts/{code}/repos').status_code in (200, 502)


def test_the_operator_log_says_where_an_odd_answer_was_misread(client, fake_hosts):
    fake_hosts(github_routes())
    sign_in(client)
    fake_hosts({'GET api.github.com/repos/acme/shop/git/trees': {'unexpected': 1}})
    answer = client.post('/api/analyze', json={'repo': REPO}, headers=ORIGIN)
    assert (answer.status_code, answer.json()['error']) == (502, 'GitHub sent an answer Cloudhop does not understand. Try again in a few minutes.')
    entry = next(item for item in oplog.entries('exception') if 'GitHub sent an unexpected answer' in item['detail']['note'])
    assert entry['message'].startswith('KeyError') and '_fetch_manifests' in entry['detail']['frames']


async def _raise(error):
    raise error


def test_the_guard_passes_clear_errors_through():
    import asyncio
    clear = RepoError(404, 'Not there')
    with pytest.raises(RepoError) as caught:
        asyncio.run(net.guard('X')(_raise)(clear))
    assert caught.value is clear
    with pytest.raises(OSError):
        asyncio.run(net.guard('X')(_raise)(OSError('network')))


@pytest.mark.parametrize('error, may_have_worked', [(httpx.TooManyRedirects, False), (httpx.DecodingError, True), (httpx.ConnectError, True)])
def test_an_unusable_answer_is_told_apart_from_no_answer(error, may_have_worked):
    @net.guard('GitHub')
    async def ask():
        raise error('x')
    with pytest.raises(RepoError) as caught:
        asyncio.run(ask())
    assert isinstance(caught.value, Unreachable) is may_have_worked, 'callers never repeat a request that may have worked'
    assert ('not answering' in str(caught.value)) is (error is httpx.ConnectError)
