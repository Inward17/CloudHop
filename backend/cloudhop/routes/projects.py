"""Project routes: create, connect clouds, install, run actions, plain-words commands, pipeline reports."""

import asyncio
import ipaddress
import json
import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .. import agent, db, mcp_client
from ..analyze import analyze_files
from ..errors import RepoError, Unreachable
from ..generate import CLOUD_TITLES, bootstrap_for, cloud_config, deploy_issues, install_files, trust_for, validate_cloud_input
from ..github import fetch_manifests, parse_repo
from .. import hosting
from ..intent import proposal_for
from ..plans import rank_plans
from ..portability import portability_report
from ..providers import ADAPTERS, credentials_for, parse_repo_for, provider_of, read_manifests
from ..store import decrypt_with_env, next_state, public_project, random_token, report_data, sha256, summarize_checks, uptime_summary
from ..timeutil import js_round, now_ms
from .moves import move_summary, platform_accounts, platform_token, set_hosting
from ..web import (
    ACTIONS, CLOUDS, DAY, HOUR, INSTALL_RESERVE_MS, RANGES, REPORTS_PER_HOUR, REPORT_DAYS, REPO_INFO_SECONDS, RESERVE_MS, RUNS_SECONDS, SSLIP_URL, STATE_EVENTS,
    Session, check_repo_allowed, check_still_allowed, code_access, env, forget_runs, get_row, install_description, log, parse_credits, project_access, read_json, remembered, renewing,
)

router = APIRouter()

# Public routes.

@router.post('/api/report')
async def receive_report(request: Request):
    """Reached by the pipeline in the user's repo, so it uses that repo's report token, not a session."""
    token = request.headers.get('authorization', '').removeprefix('Bearer ')
    row = db.one('SELECT * FROM projects WHERE report_hash = ?', sha256(token)) if token else None
    if not row:
        return JSONResponse({'error': 'Unauthorized'}, status_code=401)
    body = await read_json(request)
    if not isinstance(body.get('event'), str) or str(body.get('cloud')) not in CLOUDS or not isinstance(body.get('from'), (str, type(None))):
        raise RepoError(400, 'Bad report')
    raw = json.dumps(body, separators=(',', ':'))
    if len(raw) > 20_000:
        raise RepoError(413, 'Report too large')
    if body['event'] == 'started':
        # The pipeline asks this before it changes anything: the token works, and this is the path to check. Not stored.
        return {'ok': True, 'healthPath': row['health_path'] or '/'}
    if body['event'] not in STATE_EVENTS:
        # Each 20 KB row lives REPORT_DAYS: a leaked report token must not fill the database. A pipeline sends a few
        # reports per run, so this cap is far above real use. State reports are limited by approved runs instead.
        if db.one("SELECT COUNT(*) AS n FROM reports WHERE project_id = ? AND at > ? AND event != 'agent_read'", row['id'], now_ms() - HOUR)['n'] >= REPORTS_PER_HOUR:
            raise RepoError(429, 'Too many reports for this project in the last hour')
        writes = [('INSERT INTO reports (project_id, at, event, data) VALUES (?, ?, ?, ?)', (row['id'], now_ms(), body['event'], raw))]
        if body['event'] == 'report' and isinstance(body.get('requestId'), str) and body['requestId']:
            # The daily refresh this answers is done (see daily_report). One transaction with the report itself, so a
            # refresh is never counted as done without its data saved.
            writes.append(("UPDATE runs SET status = 'reported' WHERE id = ? AND project_id = ? AND action = 'report' AND status IN ('requested', 'failed')",
                           (body['requestId'], row['id'])))
        if body['event'] == 'run_failed' and isinstance(body.get('requestId'), str) and body['requestId']:
            writes.append(("UPDATE runs SET status = 'failed' WHERE id = ? AND project_id = ? AND status = 'requested'", (body['requestId'], row['id'])))
        db.batch(writes)
        return {'ok': True}
    # Moving the active-cloud pointer needs the approved run this report belongs to: the newest one for the project,
    # for the same action and cloud, not already used. Delayed, duplicate or unrelated reports are kept but change nothing.
    # The check, the row it builds on (an approval may have changed it since the read above) and the writes happen under
    # one lock and in one transaction: a restart in between must not use up the run without moving the app.
    with db.locked():
        reason = report_rejection(row['id'], body)
        if reason:
            db.run('INSERT INTO reports (project_id, at, event, data) VALUES (?, ?, ?, ?)', row['id'], now_ms(), 'report_ignored',
                   json.dumps({'event': 'report_ignored', 'reported': body['event'], 'cloud': body['cloud'], 'reason': reason}))
            # The same report again (its first answer got lost, or the job was run again): nothing to change, nothing wrong.
            again = reason == ALREADY_REPORTED and body['cloud'] == db.one('SELECT active FROM projects WHERE id = ?', row['id'])['active']
            again = again or (reason == ALREADY_REPORTED and body['event'] == 'destroyed')
            return {'ok': True, 'applied': False, 'current': again, 'reason': reason}
        row = db.one('SELECT * FROM projects WHERE id = ?', row['id'])
        following = next_state(public_project(row), {**body, 'url': deployed_url(body.get('url'))})
        db.batch([
            ("UPDATE runs SET status = 'reported' WHERE id = ?", (body['requestId'],)),
            ('INSERT INTO reports (project_id, at, event, data) VALUES (?, ?, ?, ?)', (row['id'], now_ms(), body['event'], raw)),
            ('UPDATE projects SET active = ?, previous = ?, url = ?, servers = ? WHERE id = ?',
             (following['active'], following['previous'], following['url'], json.dumps(next_servers(billed_servers(row), body)), row['id'])),
        ])
    return {'ok': True, 'applied': True}


MOVING_ACTIONS = tuple(sorted(set(STATE_EVENTS.values())))
ALREADY_REPORTED = 'This run already reported.'


def report_rejection(project_id, body):
    """Why a state-changing report must not be applied, or None. The caller marks the run as reported."""
    request_id = body.get('requestId')
    run = db.one('SELECT * FROM runs WHERE id = ? AND project_id = ?', request_id, project_id) if isinstance(request_id, str) and request_id else None
    if not run:
        return 'No approved run matches this report.'
    expected_cloud = run['source'] if body['event'] == 'switch_failed' else run['cloud']
    if run['action'] != STATE_EVENTS[body['event']] or body['cloud'] != expected_cloud:
        return 'The report does not match the approved action.'
    # 'from' becomes the project's previous cloud (the rollback target), so it must be the source this run was approved with.
    if body['event'] in ('switched', 'rolled_back') and body.get('from') != run['source']:
        return 'The report does not match the approved source.'
    # Only a newer action that can move the app makes this report old news. A check, a cost refresh or one that failed
    # does not, and refusing this report for those would leave Cloudhop showing the wrong cloud.
    if db.one(f"SELECT 1 FROM runs WHERE project_id = ? AND at > ? AND status != 'failed' AND action IN ({', '.join('?' * len(MOVING_ACTIONS))})",
              project_id, run['at'], *MOVING_ACTIONS):
        return 'A newer action was approved since this run started.'
    # 'failed' still counts: the code host can answer an error to the start and run it anyway.
    if run['status'] not in ('requested', 'failed'):
        return ALREADY_REPORTED
    return None


def action_conflict(row, action, cloud, source):
    """Why an approved action no longer fits where the app runs now, or None. An approval can be old: a second tab, a
    saved link. A switch copies its source's database over the target's, so from the wrong cloud it would overwrite
    live data with an old copy."""
    active, previous = row['active'], row['previous']
    if active in hosting.PLATFORM_TARGETS and action in ('deploy', 'switch', 'rollback'):
        return f"The app runs on {hosting.PLATFORM_TARGETS[active]['name']}. Move it on the Hosting tab."
    if action in ('switch', 'rollback') and source != active:
        return f"The app now runs on {CLOUD_TITLES[active]}, not {CLOUD_TITLES[source]}. Refresh the page and start again." if active in CLOUD_TITLES else 'The app is not running on a cloud yet. Deploy it first.'
    if action == 'rollback' and cloud != previous:
        return f'There is no earlier version on {CLOUD_TITLES[cloud]} to roll back to.'
    if action == 'deploy' and active in CLOUD_TITLES and cloud != active:
        return f'The app runs on {CLOUD_TITLES[active]}. To move it with its data, switch to {CLOUD_TITLES[cloud]} instead.'
    return None


def deployed_url(url):
    """Only the address shape the generated pipeline reports (a public IP as an sslip.io name). Anything else is ignored,
    so a report cannot point the uptime checker somewhere else."""
    match = SSLIP_URL.fullmatch(url) if isinstance(url, str) else None
    if not match:
        return None
    try:
        address = ipaddress.ip_address('.'.join(match.groups()))
    except ValueError:
        return None
    return url if address.is_global else None


@router.post('/api/analyze')
async def analyze(request: Request, _session=Session):
    body = await read_json(request)
    repo = parse_repo(body.get('repo'))
    credits = parse_credits(body.get('credits'))
    requests_per_day = body.get('requestsPerDay', 1000)
    if not isinstance(requests_per_day, (int, float)) or isinstance(requests_per_day, bool) or not 0 <= requests_per_day <= 1e9:
        raise RepoError(400, 'Requests per day is out of range')
    fetched = await fetch_manifests(repo, env.get('GITHUB_TOKEN'))
    service_map = analyze_files(fetched['files'])
    return {
        'repo': f"{repo['owner']}/{repo['repo']}",
        'filesRead': [file['path'] for file in fetched['files']],
        'warnings': fetched['warnings'],
        'map': service_map,
        'portability': portability_report(service_map),
        'deployIssues': deploy_issues(service_map),
        **rank_plans(service_map, requests_per_day=requests_per_day, credits=credits),
    }


@router.get('/api/home')
def home(session=Session):
    """One call for the home dashboard: this user's projects with latest uptime and spend, plus recent activity."""
    user_id = session['user']['id']
    mine = 'SELECT id FROM projects WHERE user_id = ?'
    projects = db.all('SELECT * FROM projects WHERE user_id = ? ORDER BY created_at DESC', user_id)
    events = db.all("SELECT r.at, r.event, r.data, p.id AS project_id, p.repo FROM reports r JOIN projects p ON p.id = r.project_id WHERE p.user_id = ? AND r.event NOT IN ('move_step', 'agent_read') ORDER BY r.at DESC, r.id DESC LIMIT 15", user_id)
    costs = db.all(f"SELECT project_id, at, data FROM reports WHERE id IN (SELECT MAX(id) FROM reports WHERE event = 'report' AND project_id IN ({mine}) GROUP BY project_id)", user_id)
    uptime = db.all(f'SELECT project_id, AVG(ok) * 100 AS uptime, AVG(CASE WHEN ok = 1 THEN ms END) AS ms FROM checks WHERE at > ? AND project_id IN ({mine}) GROUP BY project_id', now_ms() - DAY, user_id)
    cost_by = {row['project_id']: {**report_data(row['data']), 'at': row['at']} for row in costs}
    uptime_by = {row['project_id']: row for row in uptime}
    latest_moves = db.all(f'SELECT * FROM moves m WHERE project_id IN ({mine}) AND created_at = (SELECT MAX(created_at) FROM moves WHERE project_id = m.project_id)', user_id)
    move_by = {row['project_id']: move_summary(row) for row in latest_moves}

    def card(row):
        cost = cost_by.get(row['id']) or {}
        checks = uptime_by.get(row['id']) or {}
        return {
            **project_view(row),
            'uptimePercent': checks.get('uptime'),
            'averageMs': None if checks.get('ms') is None else js_round(checks['ms']),
            'costMonthToDate': cost_amount(cost),
            'costCloud': cost.get('cloud'),
            # What the number covers: AWS reports the whole account's spend, not only this app.
            'costScope': cost.get('costScope'),
            'costCurrency': cost['currency'] if isinstance(cost.get('currency'), str) else None,
            'costAt': cost.get('at'),
            # The latest platform move, so lists can say what waits on the user without opening each project.
            'move': move_by.get(row['id']),
        }
    cards = [card(row) for row in projects]
    return {
        'projects': cards,
        'spend': spend_total(cards, cost_by),
        'events': [{**report_data(row['data']), 'at': row['at'], 'event': row['event'], 'projectId': row['project_id'], 'repo': row['repo']} for row in events],
    }


def cost_amount(report):
    """The spend a report gives, or None when it is not a believable number (sums of those would not be either)."""
    amount = report.get('costMonthToDate')
    return amount if isinstance(amount, (int, float)) and not isinstance(amount, bool) and abs(amount) <= 1e12 else None


def spend_total(cards, cost_by):
    """Month-to-date spend across projects. AWS reports a whole account, so projects that share one are counted once,
    keyed by the account in the report itself (not the project's current connection, which can change after it).
    Reports without an account are counted per project."""
    latest = {}
    for card in cards:
        if card['costMonthToDate'] is None:
            continue
        account = (cost_by.get(card['id']) or {}).get('costAccount')
        key = ('aws', account) if card['costScope'] == 'aws-account' and isinstance(account, str) and account else ('project', card['id'])
        if key not in latest or (card['costAt'] or 0) > (latest[key]['costAt'] or 0):
            latest[key] = card
    counted = list(latest.values())
    currencies = sorted({card['costCurrency'] or 'USD' for card in counted})
    return {
        'total': sum(card['costMonthToDate'] for card in counted) if len(currencies) == 1 else None,
        'currency': currencies[0] if len(currencies) == 1 else None,
        'currencies': currencies,
        'accounts': len(counted),
    }


# Projects.

@router.get('/api/projects')
def list_projects(session=Session):
    return {'projects': [project_view(row) for row in db.all('SELECT * FROM projects WHERE user_id = ? ORDER BY created_at DESC', session['user']['id'])]}


@router.post('/api/projects', status_code=201)
async def create_project(request: Request, session=Session):
    user_id = session['user']['id']
    body = await read_json(request)
    account = get_row('accounts', str(body.get('accountId') or ''), user_id)
    provider = provider_of(account['kind'])
    asked = parse_repo_for(provider, body.get('repo'))
    check_repo_allowed(account, asked)
    cred = await credentials_for(env, account)
    await check_still_allowed(account, asked, user_id, cred)
    # Fails early if the account cannot reach the repo, and uses the host's canonical spelling.
    name = (await ADAPTERS[provider].repo_info(cred, asked))['repo']
    if db.one('SELECT id FROM projects WHERE lower(repo) = lower(?) AND user_id = ?', name, user_id):
        raise RepoError(409, 'That repo is already added')
    project_id = str(uuid.uuid4())
    report_token = random_token()
    kind = 'platform' if body.get('kind') == 'platform' else 'cloud'
    # A new project has no servers yet; reports add them as they are applied.
    if not db.run("INSERT INTO projects (id, user_id, provider, repo, account_id, report_hash, kind, created_at, servers) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '[]') "
                  'ON CONFLICT (user_id, repo) DO NOTHING', project_id, user_id, provider, name, account['id'], sha256(report_token), kind, now_ms()):
        raise RepoError(409, 'That repo is already added')  # Another server process added it since the check above.
    # Shown once. Only its hash is stored.
    return {'id': project_id, 'repo': name, 'reportToken': report_token}


@router.delete('/api/projects/{project_id}')
async def delete_project(project_id: str, request: Request, session=Session):
    """Forgets a project: its settings, history and uptime checks. Nothing in the repo or the cloud is touched,
    and the report token stops working. The repo name must be typed to confirm."""
    row = get_row('projects', project_id, session['user']['id'])
    body = await read_json(request)
    if body.get('confirm') != row['repo']:
        raise RepoError(400, 'Type the repo name to confirm')
    if db.one("SELECT 1 FROM moves WHERE project_id = ? AND status IN ('running', 'waiting')", row['id']):
        raise RepoError(409, 'A move for this project is not finished. Finish it on the Hosting tab first, so the new site is not left untracked.')
    servers = billed_servers(row)
    if servers and body.get('leaveServers') is not True:
        names = ', '.join(CLOUD_TITLES[cloud] for cloud in servers)
        raise RepoError(409, f'This project still has a server on {names}, which keeps billing. Remove it under Danger zone first, or say that you will remove it in the cloud yourself.')
    db.batch([
        ('DELETE FROM project_secrets WHERE project_id = ?', (row['id'],)),
        ('DELETE FROM moves WHERE project_id = ?', (row['id'],)),
        ('DELETE FROM checks WHERE project_id = ?', (row['id'],)),
        ('DELETE FROM reports WHERE project_id = ?', (row['id'],)),
        ('DELETE FROM runs WHERE project_id = ?', (row['id'],)),
        ('DELETE FROM projects WHERE id = ? AND user_id = ?', (row['id'], session['user']['id'])),
    ])
    return {'ok': True}


@router.post('/api/projects/{project_id}/report-token')
def regenerate_report_token(project_id: str, session=Session):
    """Issues a new report token. The old one stops working at once; only the new one's hash is stored."""
    row = get_row('projects', project_id, session['user']['id'])
    report_token = random_token()
    db.batch([
        ('UPDATE projects SET report_hash = ? WHERE id = ? AND user_id = ?', (sha256(report_token), row['id'], session['user']['id'])),
        ('INSERT INTO reports (project_id, at, event, data) VALUES (?, ?, ?, ?)',
         (row['id'], now_ms(), 'report_token_rotated', json.dumps({'event': 'report_token_rotated', 'by': session['user']['login']}))),
    ])
    return {'reportToken': report_token}


@router.get('/api/projects/{project_id}/status')
async def project_status(project_id: str, session=Session):
    row = get_row('projects', project_id, session['user']['id'])
    checks = db.all('SELECT at, ok, status, ms FROM checks WHERE project_id = ? AND at > ? ORDER BY at', project_id, now_ms() - DAY)
    reports = db.all("SELECT at, event, data FROM reports WHERE project_id = ? AND event NOT IN ('move_step', 'agent_read') ORDER BY at DESC, id DESC LIMIT 20", project_id)
    events = [{**report_data(report['data']), 'at': report['at'], 'event': report['event']} for report in reports]
    runs, runs_error, renamed = [], None, None
    if row['pr_url']:
        try:
            adapter, cred = await code_access(row)
            # Asked together: this page polls, and one after the other doubles its wait.
            info, listed = await asyncio.gather(
                remembered('info', REPO_INFO_SECONDS, row, lambda: adapter.repo_info(cred, row['repo'])),
                remembered('runs', RUNS_SECONDS, row, lambda: adapter.runs(cred, row['repo'])), return_exceptions=True)
            if isinstance(info, BaseException):
                raise info
            renamed = info['repo'] if info['repo'].lower() != row['repo'].lower() else None
            if isinstance(listed, BaseException):
                raise listed
            runs = listed
        except RepoError as error:
            runs_error = error.message
    cost = db.one("SELECT at, data FROM reports WHERE project_id = ? AND event = 'report' ORDER BY at DESC, id DESC LIMIT 1", project_id)
    return {
        'project': project_view(row),
        # The code host's new name for the repo. Everything but cloud sign-in goes on working under the old one.
        'renamedTo': renamed,
        'uptime': uptime_summary(checks),
        'timeline': [{'at': check['at'], 'ok': check['ok'], 'ms': check['ms']} for check in checks],
        'events': events,
        'latestCost': {**report_data(cost['data']), 'at': cost['at'], 'event': 'report'} if cost else None,
        'runs': runs,
        'runsError': runs_error,
        'renewing': renewing(row),  # The runs shown are the last known ones; a newer list is on its way.
    }


@router.get('/api/projects/{project_id}/metrics')
def project_metrics(project_id: str, request: Request, session=Session):
    get_row('projects', project_id, session['user']['id'])
    chosen = request.query_params.get('range')
    span, bucket_count = RANGES.get(chosen, RANGES['24h'])
    now = now_ms()
    since = now - span
    checks = db.all('SELECT at, ok, status, ms FROM checks WHERE project_id = ? AND at > ? ORDER BY at', project_id, since)
    reports = [{'at': row['at'], **report_data(row['data'])} for row in db.all("SELECT at, data FROM reports WHERE project_id = ? AND event = 'report' ORDER BY at DESC LIMIT 60", project_id)][::-1]
    return {
        'range': chosen if chosen in RANGES else '24h',
        'since': since,
        'now': now,
        **summarize_checks(checks, since, now, bucket_count),
        'costs': [{'at': report['at'], 'cloud': report.get('cloud'), 'amount': cost_amount(report), 'currency': report.get('currency'), 'scope': report.get('costScope')} for report in reports
                  if cost_amount(report) is not None],
        'resources': next((report['resources'] for report in reversed(reports) if report.get('resources')), None),
    }


HEALTH_PATH = re.compile(r'/[A-Za-z0-9._~!$&\'()*+,;=:@%/?-]{0,199}', re.ASCII)


@router.put('/api/projects/{project_id}/health')
async def save_health_path(project_id: str, request: Request, session=Session):
    """The path the uptime check requests, such as /health. Must start with / and stay on the site's own address."""
    row = get_row('projects', project_id, session['user']['id'])
    path = str((await read_json(request)).get('path') or '/').strip()
    if not HEALTH_PATH.fullmatch(path) or path.startswith('//'):
        raise RepoError(400, 'Enter a path on your site, like /health')
    db.run('UPDATE projects SET health_path = ? WHERE id = ?', path, row['id'])
    return {'healthPath': path}


# What decides where a server is. OpenTofu replaces a server when one of these changes, and its disk holds the database.
PLACEMENT = {'aws': ('accountId', 'region'), 'gcp': ('projectId', 'region'), 'digitalocean': ('region',), 'hetzner': ('region',), 'hostinger': ('host',)}


def placement_change(row, cloud, config):
    """Why the cloud's account or region cannot change now, or None. A run that failed before it reported may have made
    no server, so only a cloud the app was seen on counts: a mistyped region can still be corrected."""
    old = json.loads(row['clouds']).get(cloud)
    if not old or all(old.get(key) == config.get(key) for key in PLACEMENT[cloud]):
        return None
    servers = billed_servers(row)
    seen = cloud in (row['active'], row['previous']) or ((servers is None or cloud in servers) and any(
        cloud in (data.get('cloud'), data.get('from')) for data in
        (report_data(item['data']) for item in db.all("SELECT data FROM reports WHERE project_id = ? AND event IN ('deployed', 'switched', 'rolled_back')", row['id']))))
    if not seen:
        return None
    where = old.get('host') or old.get('region')
    return (f"This project has a server on {CLOUD_TITLES[cloud]} ({where}) with its database. Changing the account or region would replace it and lose that data. "
            f'Move the app to another cloud and remove {CLOUD_TITLES[cloud]} first, or keep {where}.')


@router.put('/api/projects/{project_id}/clouds/{cloud}')
async def connect_cloud(project_id: str, cloud: str, request: Request, session=Session):
    user_id = session['user']['id']
    if cloud not in CLOUDS:
        raise RepoError(400, 'Unknown cloud')
    body = await read_json(request)
    if body.get('accountId'):
        account = get_row('accounts', str(body['accountId']), user_id)
        if account['kind'] != cloud:
            raise RepoError(400, f'That is not a {cloud.upper()} account')
        body = {**json.loads(account['data']), **({'region': body['region']} if body.get('region') else {})}
    if not validate_cloud_input(cloud, body):
        raise RepoError(400, 'Check the account details and region')
    row = get_row('projects', project_id, user_id)
    config = cloud_config(cloud, body, row['repo'])
    changed = placement_change(row, cloud, config)
    if changed:
        raise RepoError(409, changed)
    # The setup file trusts this repo's CI identity, which depends on the code host.
    adapter, cred, info = await project_access(row)
    if cloud in ('aws', 'gcp') and hasattr(adapter, 'subject_prefix'):
        info = {**info, 'subjectPrefix': await adapter.subject_prefix(cred, info['repo'])}
    try:
        trust = trust_for(row['provider'], info)
    except ValueError as error:
        raise RepoError(400, str(error)) from error
    if cloud == 'hostinger':
        # One app per server (run.sh refuses too): /opt/cloudhop holds a single app.
        for other in db.all('SELECT repo, clouds FROM projects WHERE user_id = ? AND id != ?', user_id, project_id):
            if (json.loads(other['clouds']).get('hostinger') or {}).get('host') == body.get('host'):
                raise RepoError(409, f"{other['repo']} already uses the Hostinger server {body.get('host')}. Use one server per project.")
    # Read again: another cloud may have been connected, or the app deployed, while this request waited for the code host.
    with db.locked():
        fresh = get_row('projects', project_id, user_id)
        changed = placement_change(fresh, cloud, config)
        if changed:
            raise RepoError(409, changed)
        clouds = {**json.loads(fresh['clouds']), cloud: config}
        db.run('UPDATE projects SET clouds = ? WHERE id = ? AND user_id = ?', json.dumps(clouds), project_id, user_id)
    name = 'cloudhop-aws.yml' if cloud == 'aws' else 'cloudhop-gcp.sh' if cloud == 'gcp' else f'cloudhop-{cloud}-setup.txt'
    return {'clouds': clouds, 'bootstrap': bootstrap_for(cloud, row['repo'], body, trust, row['provider']), 'bootstrapName': name}


@router.post('/api/projects/{project_id}/install')
async def install(project_id: str, session=Session):
    user_id = session['user']['id']
    if get_row('projects', project_id, user_id)['clouds'] == '{}':
        raise RepoError(400, 'Connect a cloud first')
    # Reserve in one statement: installs sent together (a double click, a second tab) would each open a pull request,
    # because none of them sees the others' yet.
    started = now_ms()
    if not db.run('UPDATE projects SET installing_at = ? WHERE id = ? AND user_id = ? AND (installing_at IS NULL OR installing_at < ?)',
                  started, project_id, user_id, started - INSTALL_RESERVE_MS):
        raise RepoError(409, 'Cloudhop is already installing in this repo. Wait a minute, then refresh the page.')
    try:
        # Read after reserving, so it holds the pull request an install that just finished has opened.
        return await install_in_repo(get_row('projects', project_id, user_id))
    finally:
        db.run('UPDATE projects SET installing_at = NULL WHERE id = ? AND installing_at = ?', project_id, started)


async def install_in_repo(row):
    clouds = json.loads(row['clouds'])
    adapter, cred, info = await project_access(row)
    manifests = await read_manifests(adapter, cred, row['repo'], info)
    service_map = analyze_files(manifests['files'])
    issues = deploy_issues(service_map)
    if issues:
        return JSONResponse({'error': 'This app cannot be deployed yet', 'issues': issues}, status_code=422)
    # The pipeline in the user's repo reports back to this address.
    cloudhop_url = env['PUBLIC_URL'].rstrip('/')
    generated = install_files(row['repo'], service_map, clouds, cloudhop_url, provider=row['provider'], existing_paths=manifests['paths'])
    notes = list(generated['notes'])

    async def protect_and_describe():
        try:
            await adapter.protect_environment(cred, row['repo'], info)
        except Unreachable:
            raise  # Trying again can still protect it. The note is for repos where Cloudhop may not.
        except RepoError:
            notes.append(f"Cloudhop could not protect the `cloudhop` environment. In repo Settings > Environments > cloudhop, limit deployment branches to {info['defaultBranch']}. "
                         'Without that, anyone who can push a branch can use your cloud access.')
        return install_description(row['provider'], notes)

    change = (cred, row['repo'], info, generated['files'], manifests['paths'], 'Add Cloudhop deployment files')
    if row['provider'] == 'github':
        # The environment is protected while the files are prepared, and always before they are pushed.
        described = asyncio.create_task(protect_and_describe())
        try:
            pr_url = await adapter.open_change_request(*change, described, previous=row['pr_url'])
        finally:
            await asyncio.gather(described, return_exceptions=True)  # Never leave it running, or its error unread.
    else:
        pr_url = await adapter.open_change_request(*change, install_description(row['provider'], notes), previous=row['pr_url'])
    portability = portability_report(service_map)['worst']
    db.run('UPDATE projects SET pr_url = ?, portability = ? WHERE id = ? AND user_id = ?', pr_url, portability, row['id'], row['user_id'])
    return {'prUrl': pr_url, 'portability': portability, 'reachable': not re.search(r'localhost|127\.0\.0\.1', cloudhop_url)}


def daily_refresh_of(run, project_id):
    """The id of Cloudhop's own daily refresh behind a run the code host lists, or None. The refresh a user approves has
    the same title, so the newest request made before the run was created decides."""
    try:
        created = datetime.fromisoformat(run['startedAt']).timestamp() * 1000
    except (KeyError, TypeError, ValueError):
        return None
    asked = db.one("SELECT id, requested_by FROM runs WHERE project_id = ? AND action = 'report' AND at <= ? ORDER BY at DESC LIMIT 1", project_id, created + 60_000)
    return asked['id'] if asked and asked['requested_by'] == 'cloudhop' else None


@router.post('/api/projects/{project_id}/run', status_code=202)
async def run_action(project_id: str, request: Request, session=Session):
    body = await read_json(request)
    row = get_row('projects', project_id, session['user']['id'])
    clouds = json.loads(row['clouds'])
    action, cloud = str(body.get('action')), str(body.get('cloud'))
    if action not in ACTIONS or cloud not in CLOUDS or cloud not in clouds:
        raise RepoError(400, 'That action or cloud is not available')
    if body.get('approved') is not True:
        raise RepoError(400, 'Action needs approval')
    if action == 'destroy' and body.get('confirmText') != cloud:
        raise RepoError(400, 'Type the cloud name to confirm')
    needs_source = action in ('switch', 'rollback')
    source = str(body.get('source')) if needs_source else ''
    if needs_source and (source not in CLOUDS or source == cloud or source not in clouds):
        raise RepoError(400, 'Needs a different, connected source cloud')
    adapter, cred, info = await project_access(row)
    # Guardrail: one action at a time per project, so a deploy can never race a switch or a destroy.
    in_the_way = []
    for run in await adapter.runs(cred, row['repo']):
        if run['status'] == 'completed':
            continue
        if run['status'] in ('waiting', 'queued') and str(run['title']).startswith('cloudhop report ') and hasattr(adapter, 'cancel_run'):
            # The daily cost refresh waits for a reviewer or a machine like any run. It must not hold up what the user asks for.
            refresh = daily_refresh_of(run, row['id'])
            if refresh:
                in_the_way.append((run['id'], refresh))
                continue
        link = f" {run['url']}" if run.get('url') else ''
        if run['status'] == 'waiting':
            raise RepoError(409, f'An earlier action is waiting for approval on GitHub. Approve or reject it there, then try again:{link}')
        if run['status'] == 'queued':
            raise RepoError(409, f'An earlier action is still waiting to start on GitHub. Wait for it, or cancel it there:{link}')
        raise RepoError(409, 'Another action is still running for this project. Wait for it to finish.')
    # Read again: a report may have moved the app since this request started. Nothing below waits before the reservation.
    conflict = action_conflict(get_row('projects', row['id'], session['user']['id']), action, cloud, source)
    if conflict:
        raise RepoError(409, conflict)
    # Reserve in one statement: two approvals that both passed the check above cannot both get here. The window covers
    # a run the code host has not listed yet.
    request_id = random_token()[:32]
    started = now_ms()
    if not db.run("""INSERT INTO runs (id, project_id, action, cloud, source, requested_by, at, status)
                     SELECT ?, ?, ?, ?, ?, ?, ?, 'requested' WHERE NOT EXISTS (SELECT 1 FROM runs WHERE project_id = ? AND at > ? AND status != 'failed')""",
                  request_id, row['id'], action, cloud, source, session['user']['login'], started, row['id'], started - RESERVE_MS):
        raise RepoError(409, 'An action was just started for this project. Wait a minute, then check Deployments.')
    # Only now that the action goes ahead: a refused one leaves the refresh alone.
    for run_id, refresh in in_the_way:
        try:
            await adapter.cancel_run(cred, row['repo'], run_id)
            db.run("UPDATE runs SET status = 'failed' WHERE id = ? AND status = 'requested'", refresh)  # Asked for again later that day.
        except RepoError as error:  # It finished or started meanwhile. The code host runs one at a time, so the action waits for it.
            log.info('could not cancel the daily refresh: %s', error)
    try:
        await adapter.trigger(cred, row['repo'], info, {'action': action, 'cloud': cloud, 'source': source, 'request': request_id})
    except Exception:
        db.run("UPDATE runs SET status = 'failed' WHERE id = ?", request_id)
        raise
    finally:
        forget_runs(row)
    # Audit trail: who approved what, shown in the project's history. The same write counts the server the run may create.
    requested = {'event': 'requested', 'action': action, 'cloud': cloud, 'source': source, 'by': session['user']['login'], 'requestId': request_id}
    # `row` is from before the awaits above, and a report (a destroy, say) may have changed the list since: read it again
    # under the lock so that change is kept.
    with db.locked():
        fresh = db.one('SELECT * FROM projects WHERE id = ?', row['id'])
        db.batch([
            ('INSERT INTO reports (project_id, at, event, data) VALUES (?, ?, ?, ?)', (row['id'], now_ms(), 'requested', json.dumps(requested))),
            ('UPDATE projects SET servers = ? WHERE id = ?', (json.dumps(next_servers(billed_servers(fresh), requested)), row['id'])),
        ])
    return {'started': True, 'requestId': request_id}


@router.post('/api/projects/{project_id}/command')
async def command(project_id: str, request: Request, session=Session):
    body = await read_json(request)
    row = get_row('projects', project_id, session['user']['id'])
    project = project_view(row)
    text = str(body.get('text') or '').strip()[:2000]
    # Rules first: a clear command ("switch to gcp") becomes a proposal without a model call, so it costs nothing and
    # answers at once. The model is only for questions and for what the rules cannot turn into a proposal.
    ruled = proposal_for(text, project)
    if not text or not needs_model(text, ruled):
        return ruled
    llm = user_llm(session['user']['id'])
    if not (llm or agent.enabled()):
        return ruled
    try:
        mcp, _notes = await user_mcp_tools(session['user']['id'])
        used = []
        try:
            return await agent.respond(text, project, lambda: project_access(row), lambda: recent_activity(project_id), session['user']['id'], llm=llm, mcp=mcp, used=used)
        finally:
            record_agent(project_id, session, 'command', llm, used)
    except agent.KeyRejected as error:
        return {'reply': str(error)}
    except agent.AgentError:
        return ruled


def record_agent(project_id, session, task, llm, used):
    """What the agent opened for one request: tool names and arguments (paths, run ids), never the contents. With the
    approval rows this shows what the agent saw and who acted."""
    data = {'event': 'agent_read', 'by': session['user']['login'], 'task': task, 'model': llm['kind'] if llm else 'cloudhop', 'tools': used[:50]}
    # Only while the project exists: a request still waiting on the model when the project (or profile) is deleted
    # must not write history back for it.
    db.run('INSERT INTO reports (project_id, at, event, data) SELECT ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM projects WHERE id = ?)',
           project_id, now_ms(), 'agent_read', json.dumps(data), project_id)


# A plain command is only these words: an action, a cloud and a little filler ("please switch to gcp", "check aws
# connection", "roll back"). Anything more ("show me the failed deploy logs", "why did the deploy fail?") goes to the
# model, since the keyword rules would read an incidental "deploy" as a deploy.
COMMAND_WORDS = {
    'deploy', 'ship', 'launch', 'release', 'update', 'redeploy', 'switch', 'move', 'migrate', 'hop', 'roll', 'rollback', 'back', 'undo', 'revert',
    'destroy', 'delete', 'remove', 'tear', 'teardown', 'down', 'refresh', 'report', 'cost', 'costs', 'spend', 'credits', 'bill', 'check', 'verify',
    'test', 'plan', 'connection', 'access', 'aws', 'amazon', 'gcp', 'google', 'digitalocean', 'hetzner', 'hostinger',
    'digital', 'ocean', 'web', 'services', 'go', 'live', 'push', 'latest',
    'please', 'now', 'to', 'on', 'from', 'the', 'it', 'app', 'my', 'this', 'again', 'a', 'cloud', 'server',
}


def plain_command(text):
    words = re.findall(r"[a-z]+", text.lower())
    return 0 < len(words) <= 8 and not re.search(r'[?]', text) and all(word in COMMAND_WORDS for word in words)


def needs_model(text, ruled):
    """The model is used only when the rules cannot answer for sure: the request is more than a plain command, or the
    rules could not turn it into a proposal."""
    return 'reply' in ruled or not plain_command(text)


# Events that change which servers exist: the approval ('requested') and the pipeline's reports.
SERVER_EVENTS = ('requested', *STATE_EVENTS)


def next_servers(servers, event):
    """The billed servers after one event. A run can create its server and then fail without reporting, so an approved
    deploy or switch counts its target at once ('requested'); the estimate can then run high after a failed run, never
    low. Reports add what they name (a switch keeps the old server as standby), and a destroy removes its cloud."""
    if servers is None:
        return None
    servers = set(servers)
    if event['event'] == 'requested':
        if event.get('action') in ('deploy', 'switch'):
            servers.add(event.get('cloud'))
    elif event['event'] == 'destroyed':
        servers.discard(event.get('cloud'))
    elif event['event'] != 'switch_failed':  # A failed switch's target was counted when it was approved.
        servers.update(cloud for cloud in (event.get('cloud'), event.get('from')) if cloud in CLOUDS)
    return sorted(cloud for cloud in servers if cloud in CLOUDS)


def billed_servers(row):
    """Clouds where this project still has a server, kept on the project as each report is applied, so deleting old
    reports cannot lose one. After two switches three can be billed, which active/previous alone would miss. A project
    saved before this was kept gets it from its reports once; if those may already be trimmed (older than the
    retention), it is unknown (None)."""
    if row.get('servers') is not None:
        return json.loads(row['servers'])
    if row['created_at'] < now_ms() - REPORT_DAYS * DAY:
        return None
    servers = sorted({cloud for cloud in (row['active'], row['previous']) if cloud in CLOUD_TITLES})  # Not a hosting platform.
    for report in db.all(f"SELECT event, data FROM reports WHERE project_id = ? AND event IN ({', '.join('?' * len(SERVER_EVENTS))}) ORDER BY at, id",
                         row['id'], *SERVER_EVENTS):
        servers = next_servers(servers, {**report_data(report['data']), 'event': report['event']})
    db.run('UPDATE projects SET servers = ? WHERE id = ? AND servers IS NULL', json.dumps(servers), row['id'])
    return servers


def project_view(row):
    """The browser's project, with every cloud that still bills for it: active and previous alone can miss one."""
    return {**public_project(row), 'servers': billed_servers(row)}


def llm_accounts(user_id):
    return [row for row in db.all('SELECT * FROM accounts WHERE user_id = ?', user_id) if row['kind'] in agent.LLM_KINDS]


def user_llm(user_id):
    """The user's own model key as {kind, key, model}, or None to use Cloudhop's."""
    row = next(iter(llm_accounts(user_id)), None)
    return {'kind': row['kind'], 'key': decrypt_with_env(env, row['secret_enc'], row['id']), 'model': json.loads(row['data']).get('model')} if row else None


def mcp_scope(tool):
    """One tool of an outside MCP server as the access view lists it, with why it is not offered."""
    if not tool['readOnly']:
        return {'name': tool['name'], 'offered': False, 'detail': 'Not offered: not marked read-only'}
    if tool.get('openWorld', True):
        return {'name': tool['name'], 'offered': False, 'detail': 'Not offered: may reach the open internet (openWorldHint is not false)'}
    if mcp_client.schema(tool['inputSchema']) is None:
        return {'name': tool['name'], 'offered': False, 'detail': 'Not offered: its arguments use a schema Cloudhop cannot check'}
    return {'name': tool['name'], 'offered': True, 'detail': 'Agent may use it (read-only)'}


def mcp_server_for(row):
    secret = decrypt_with_env(env, row['secret_enc'], row['id']) if row['secret_enc'] else None
    return mcp_client.Server(json.loads(row['data'])['url'], secret)


async def user_mcp_tools(user_id):
    """Read-only tools from the user's own MCP servers for the agent, and notes on servers that could not be reached."""
    rows = db.all("SELECT * FROM accounts WHERE user_id = ? AND kind = 'mcp' ORDER BY created_at", user_id)
    if not rows:
        return [], []
    return await mcp_client.agent_tools([(row['id'], row['label'], mcp_server_for(row)) for row in rows])


def recent_activity(project_id):
    rows = db.all("SELECT at, event, data FROM reports WHERE project_id = ? AND event != 'agent_read' ORDER BY at DESC, id DESC LIMIT 40", project_id)
    return [{**report_data(row['data']), 'at': datetime.fromtimestamp(row['at'] / 1000, timezone.utc).isoformat()} for row in rows]


@router.post('/api/projects/{project_id}/explain')
async def explain(project_id: str, request: Request, session=Session):
    """Plain-language reason for a failed pipeline run ({runId}) or the latest platform move ({}). Reads only."""
    body = await read_json(request)
    row = get_row('projects', project_id, session['user']['id'])
    llm = user_llm(session['user']['id'])
    if not (llm or agent.enabled()):
        return {'reply': 'Explanations need an AI model key. Add yours in Accounts.'}
    run_id = str(body.get('runId') or '')
    if run_id and not run_id.isalnum():
        raise RepoError(400, 'Unknown run')
    what = f'Pipeline run {run_id} failed. Read its log and explain why.' if run_id else "This project's latest platform move stopped or failed. Check recent activity and explain why."
    try:
        mcp, _notes = await user_mcp_tools(session['user']['id'])
        used = []
        try:
            return await agent.respond(what, public_project(row), lambda: project_access(row), lambda: recent_activity(project_id), session['user']['id'], can_propose=False, llm=llm, mcp=mcp, used=used)
        finally:
            record_agent(project_id, session, 'explain', llm, used)
    except agent.AgentError as error:
        raise RepoError(503, str(error)) from error


@router.get('/api/projects/{project_id}/activity/verify')
def verify_activity(project_id: str, session=Session):
    """Whether this project's activity log is unchanged since it was written. Save head somewhere outside Cloudhop and
    compare later: a different head means rows were changed or removed."""
    return db.verify_chain(get_row('projects', project_id, session['user']['id'])['id'])


# Domains: the user's custom domain, and a read-only check of what pointing it at the site would take.
# Moving it for real (changing DNS) is coming soon.

DOMAIN = re.compile(r'(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})', re.ASCII)


@router.put('/api/projects/{project_id}/domain')
async def save_domain(project_id: str, request: Request, session=Session):
    row = get_row('projects', project_id, session['user']['id'])
    domain = str((await read_json(request)).get('domain') or '').strip().lower().rstrip('.')
    if domain.startswith('*.'):
        raise RepoError(400, 'Enter one address, like shop.example.com. Wildcard domains are not supported.')
    try:
        domain = domain.encode('idna').decode() if domain else domain  # bücher.example is xn--bcher-kva.example in DNS.
    except UnicodeError:
        raise RepoError(400, 'Enter a domain like shop.example.com') from None
    if domain and not DOMAIN.fullmatch(domain):
        raise RepoError(400, 'Enter a domain like shop.example.com')
    set_hosting(row, {'domain': domain or None})
    return {'domain': domain or None}


@router.get('/api/projects/{project_id}/domain/check')
async def check_domain(project_id: str, session=Session):
    """Which DNS record the domain needs, and, when the zone is on the user's Cloudflare account, what would
    change there. Reads only: nothing on any platform or in DNS is changed."""
    row = get_row('projects', project_id, session['user']['id'])
    project = public_project(row)
    domain = project['hosting'].get('domain')
    if not domain:
        raise RepoError(400, 'Save a domain first')
    current = project['hosting'].get('current')
    if project['kind'] == 'platform':
        if not current:
            raise RepoError(400, 'Tell Cloudhop where the site runs first')
        if current['platform'] != 'vercel':
            return {'domain': domain, 'records': [], 'supported': False, 'note': f"Domain checks for {current['platform'].replace('_', ' ').title()} are coming soon."}
        records = hosting.dns_records_for('vercel', domain)
    else:
        match = re.match(r'^https?://(\d+)-(\d+)-(\d+)-(\d+)\.sslip\.io/?$', project['url'] or '')
        if not match:
            raise RepoError(400, 'Deploy first: the record points at the live server address')
        records = [{'type': 'A', 'name': hosting.split_domain(domain)[0], 'content': '.'.join(match.groups())}]
    result = {'domain': domain, 'records': records, 'supported': True, 'cloudflare': None}
    for account in [a for a in platform_accounts(session['user']['id']) if a['kind'] == 'cloudflare']:
        try:
            plan = await hosting.cloudflare_dns_plan(platform_token(account), domain, records)
        except RepoError as error:
            plan = {'managedHere': False, 'note': f"{account['label']}: {error.message}"}
        if plan.get('managedHere'):
            result['cloudflare'] = {**plan, 'account': account['label']}
            break
        result['cloudflare'] = plan
    return result


