"""Platform sites: find the current site, saved secrets, and moves between platforms."""

import json
import re
import uuid

from fastapi import APIRouter, BackgroundTasks, Request

from .. import db
from ..analyze import analyze_files
from ..errors import RepoError, Unreachable
from ..generate import CLOUD_TITLES
from .. import hosting
from ..providers import read_manifests
from ..store import decrypt_with_env, encrypt, random_token
from ..timeutil import now_ms
from ..web import Session, env, get_row, log, project_access, read_json

router = APIRouter()

# Platform hosting: where the site runs now, secrets for it, moves between platforms, and pausing.

SITE_ACCOUNT = {'cloudflare': 'cloudflare_pages', 'vercel': 'vercel', 'render': 'render', 'netlify': 'netlify', 'koyeb': 'koyeb', 'railway': 'railway', 'heroku': 'heroku', 'flyio': 'flyio',
                'northflank': 'northflank', 'do_apps': 'do_apps', 'coolify': 'coolify'}


def platform_token(account):
    return decrypt_with_env(env, account['secret_enc'], account['id'])


def platform_accounts(user_id):
    return [row for row in db.all('SELECT * FROM accounts WHERE user_id = ? ORDER BY created_at', user_id) if row['kind'] in SITE_ACCOUNT]


def site_key(site):
    """What identifies a site: the same id can exist in two Northflank projects or two Cloudflare accounts."""
    return tuple(site.get(key) for key in ('platform', 'accountId', 'scope', 'id'))


def set_hosting(row, update):
    """Merges into the stored hosting, read again under the lock: callers hold `row` across slow platform calls (a move
    for minutes), so merging into their copy would undo a pause or a move that finished meanwhile. `update` is a dict,
    or a function of the stored hosting that returns one."""
    with db.locked():
        stored = db.one('SELECT hosting FROM projects WHERE id = ?', row['id'])
        current = json.loads((stored or {}).get('hosting') or '{}')
        current.update(update(current) if callable(update) else update)
        db.run('UPDATE projects SET hosting = ? WHERE id = ?', json.dumps(current), row['id'])
    return current


def stored_secret_names(project_id):
    return {item['name'] for item in db.all('SELECT name FROM project_secrets WHERE project_id = ?', project_id)}


def report(project_id, event, data):
    # Only while the project exists: a move still running when the project (or profile) is deleted writes nothing back.
    db.run('INSERT INTO reports (project_id, at, event, data) SELECT ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM projects WHERE id = ?)',
           project_id, now_ms(), event, json.dumps({'event': event, **data}), project_id)


@router.get('/api/projects/{project_id}/hosting/find')
async def find_hosting(project_id: str, session=Session):
    """Looks through the user's Cloudflare and Vercel accounts for a site built from this repo."""
    row = get_row('projects', project_id, session['user']['id'])
    sites, searched, errors = [], [], []
    for account in platform_accounts(session['user']['id']):
        platform = SITE_ACCOUNT[account['kind']]
        searched.append(account['label'])
        try:
            for site in await hosting.SITES[platform].find(platform_token(account), row['repo']):
                sites.append({**site, 'accountId': account['id'], 'accountLabel': account['label']})
        except RepoError as error:
            errors.append(f"{account['label']}: {error.message}")
    return {'sites': sites, 'searched': searched, 'errors': errors}


@router.put('/api/projects/{project_id}/hosting/current')
async def set_current_hosting(project_id: str, request: Request, session=Session):
    """"It already runs on...": records where the site runs now, from a fresh lookup (never trusted from the browser)."""
    row = get_row('projects', project_id, session['user']['id'])
    body = await read_json(request)
    if body.get('none') is True:
        set_hosting(row, {'current': None})
        return {'current': None}
    account = get_row('accounts', str(body.get('accountId') or ''), session['user']['id'])
    if account['kind'] not in SITE_ACCOUNT:
        raise RepoError(400, 'That account is not a hosting platform')
    sites = await hosting.SITES[SITE_ACCOUNT[account['kind']]].find(platform_token(account), row['repo'])
    site = next((item for item in sites if item['id'] == body.get('siteId')), None)
    if not site:
        raise RepoError(404, 'That site was not found for this repo')
    site = {**site, 'accountId': account['id']}
    set_hosting(row, {'current': site})
    db.run('UPDATE projects SET url = ?, active = ? WHERE id = ?', (site['domains'] and f"https://{site['domains'][0]}") or site['url'], site['platform'], row['id'])
    report(row['id'], 'hosting_found', {'platform': site['platform'], 'name': site['name'], 'url': site['url']})
    return {'current': site}


@router.get('/api/projects/{project_id}/secrets')
def list_secrets(project_id: str, session=Session):
    get_row('projects', project_id, session['user']['id'])
    return {'names': sorted(stored_secret_names(project_id))}


@router.put('/api/projects/{project_id}/secrets')
async def save_secrets(project_id: str, request: Request, session=Session):
    """Option 1 for secrets: Cloudhop keeps them encrypted, bound to the project and name, and adds them for you."""
    get_row('projects', project_id, session['user']['id'])
    values = (await read_json(request)).get('values')
    if not isinstance(values, dict) or not values or len(values) > 100:
        raise RepoError(400, 'Send between 1 and 100 values')
    for name, value in values.items():
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,127}', str(name)) or not isinstance(value, str) or not value or len(value) > 8000:
            raise RepoError(400, f'Check {name}: names are letters, digits and _, values up to 8000 characters')
    for name, value in values.items():
        db.run('INSERT INTO project_secrets (project_id, name, value_enc, created_at) VALUES (?, ?, ?, ?) ON CONFLICT (project_id, name) DO UPDATE SET value_enc = excluded.value_enc',
               project_id, name, encrypt(value, env['ENCRYPTION_KEY'], f'{project_id}:{name}'), now_ms())
    return {'names': sorted(stored_secret_names(project_id))}


@router.delete('/api/projects/{project_id}/secrets/{name}')
def delete_secret(project_id: str, name: str, session=Session):
    get_row('projects', project_id, session['user']['id'])
    db.run('DELETE FROM project_secrets WHERE project_id = ? AND name = ?', project_id, name)
    return {'names': sorted(stored_secret_names(project_id))}


def move_summary(move):
    """Status of a move for lists: where it goes and, when it waits or failed, the step and what it says."""
    plan, state = json.loads(move['plan']), json.loads(move['state'])
    stuck = next(((key, step) for key, step in (state.get('steps') or {}).items() if step.get('status') in ('waiting', 'failed')), (None, {}))
    return {'status': move['status'], 'to': plan.get('to'), 'step': stuck[0], 'detail': stuck[1].get('detail'), 'action': stuck[1].get('action')}


def public_move(move):
    return {'id': move['id'], 'status': move['status'], 'createdAt': move['created_at'], 'plan': json.loads(move['plan']), 'state': json.loads(move['state'])}


def get_move(project_id, move_id):
    move = db.one('SELECT * FROM moves WHERE id = ? AND project_id = ?', move_id, project_id)
    if not move:
        raise RepoError(404, 'Move not found')
    return move


@router.post('/api/projects/{project_id}/moves', status_code=201)
async def plan_move(project_id: str, request: Request, session=Session):
    """The dry run: nothing changes on any platform until the plan is approved."""
    row = get_row('projects', project_id, session['user']['id'])
    body = await read_json(request)
    return await make_move_plan(row, session['user']['id'], str(body.get('to')), body.get('accountId'))


async def make_move_plan(row, user_id, target, account_id):
    """Plans a move and saves it as 'planned'. Shared by the dashboard and the MCP tool; approving stays in the dashboard."""
    project_id = row['id']
    # The dashboard shows only the newest move. A new plan on top of an unfinished one would hide its continue and retry
    # controls, so the unfinished move has to be finished first.
    latest = db.one('SELECT * FROM moves WHERE project_id = ? ORDER BY created_at DESC LIMIT 1', project_id)
    if latest and latest['status'] in ('running', 'waiting', 'failed'):
        to_name = hosting.PLATFORM_TARGETS.get(json.loads(latest['plan']).get('to'), {}).get('name', 'another platform')
        raise RepoError(409, f'The move to {to_name} is not finished ({latest["status"]}). Continue or stop it on the Hosting tab before planning another.')
    if target not in hosting.PLATFORM_TARGETS or not hosting.PLATFORM_TARGETS[target]['move_to']:
        raise RepoError(400, 'Moving there is not available yet')
    if hosting.PLATFORM_TARGETS[target]['account'] is None:
        # GitHub Pages publishes from the repo itself, with the project's own GitHub access.
        if row['provider'] != 'github':
            raise RepoError(400, f"{hosting.PLATFORM_TARGETS[target]['name']} needs a GitHub repo")
        account = get_row('accounts', row['account_id'], user_id)
    else:
        account = get_row('accounts', str(account_id or ''), user_id)
        if account['kind'] != hosting.PLATFORM_TARGETS[target]['account']:
            raise RepoError(400, f"Pick a {hosting.PLATFORM_TARGETS[target]['name']} account")
    current = json.loads(row.get('hosting') or '{}').get('current')
    if current and current['platform'] == target:
        raise RepoError(400, f"It already runs on {hosting.PLATFORM_TARGETS[target]['name']}")
    detected, default_branch = None, None
    settings = (current or {}).get('settings') or {}
    try:
        adapter, cred, info = await project_access(row)
        default_branch = info.get('defaultBranch')
        # A site that leaves its build command or output folder to its framework (common on Vercel) gives the new
        # platform nothing to use, so the repo fills whichever is missing.
        if not (settings.get('buildCommand') and settings.get('outputDirectory')):
            detected = hosting.static_site_settings(analyze_files((await read_manifests(adapter, cred, row['repo'], info))['files']))
    except Exception:  # noqa: BLE001 - best effort: without it the plan says it found no build settings
        log.warning('could not read the repo for %s', row['repo'], exc_info=True)
    plan = {**hosting.move_plan(row['repo'], current, target, stored_secret_names(project_id), detected, default_branch), 'accountId': account['id']}
    if row['active'] in CLOUD_TITLES:
        cloud = CLOUD_TITLES[row['active']]
        plan['warnings'].insert(0, f'The app runs on a server on {cloud} today. Only the site is moved: the server and its database stay on {cloud}, '
                                   'running and billing, until you remove them under Danger zone.')
    move_id = str(uuid.uuid4())
    db.batch([
        # Only the newest plan can be approved: an older one, still shown nowhere, would start a second move.
        ("UPDATE moves SET status = 'superseded' WHERE project_id = ? AND status = 'planned'", (row['id'],)),
        ('INSERT INTO moves (id, project_id, created_at, status, plan, state) VALUES (?, ?, ?, ?, ?, ?)', (move_id, row['id'], now_ms(), 'planned', json.dumps(plan), '{}')),
    ])
    return public_move(get_move(project_id, move_id))


@router.get('/api/projects/{project_id}/moves/latest')
def latest_move(project_id: str, session=Session):
    get_row('projects', project_id, session['user']['id'])
    move = db.one('SELECT * FROM moves WHERE project_id = ? ORDER BY created_at DESC LIMIT 1', project_id)
    return {'move': public_move(move) if move else None}


@router.post('/api/projects/{project_id}/moves/{move_id}/approve', status_code=202)
async def approve_move(project_id: str, move_id: str, request: Request, background: BackgroundTasks, session=Session):
    row = get_row('projects', project_id, session['user']['id'])
    move = get_move(project_id, move_id)
    body = await read_json(request)
    if move['status'] != 'planned':
        raise RepoError(409, 'This move was already started')
    if body.get('approved') is not True:
        raise RepoError(400, 'The move needs approval')
    mode = body.get('secretsMode')
    if mode not in ('cloudhop', 'manual'):
        raise RepoError(400, 'Choose who adds the secrets')
    plan = json.loads(move['plan'])
    missing = [name for name in plan['secrets'] if name not in stored_secret_names(project_id)]
    if mode == 'cloudhop' and missing:
        raise RepoError(400, f"Enter these secrets first, or choose to add them yourself: {', '.join(missing)}")
    if mode == 'cloudhop' and plan['secrets'] and getattr(hosting.SITES[plan['to']], 'secrets_by_hand', False):
        raise RepoError(400, f"Cloudhop cannot add secrets on {hosting.PLATFORM_TARGETS[plan['to']]['name']}. Choose to add them yourself.")
    state = {'secretsMode': mode, 'steps': {step['id']: {'status': 'pending'} for step in plan['steps']}, 'by': session['user']['login']}
    # Only one approval can start it, even when two arrive at once.
    if not db.run("""UPDATE moves SET status = 'running', state = ? WHERE id = ? AND status = 'planned'
                     AND NOT EXISTS (SELECT 1 FROM moves WHERE project_id = ? AND status IN ('running', 'waiting'))""", json.dumps(state), move_id, row['id']):
        raise RepoError(409, 'This move was already started, or another move for this project is not finished')
    report(row['id'], 'move_started', {'to': plan['to'], 'by': session['user']['login']})
    background.add_task(run_move, project_id, move_id)
    return {'started': True}


@router.post('/api/projects/{project_id}/moves/{move_id}/continue', status_code=202)
def continue_move(project_id: str, move_id: str, background: BackgroundTasks, session=Session):
    """After the user did their part (added secrets, installed the platform's GitHub app), pick up where it stopped."""
    get_row('projects', project_id, session['user']['id'])
    get_move(project_id, move_id)
    if not db.run("""UPDATE moves SET status = 'running' WHERE id = ? AND status IN ('waiting', 'failed')
                     AND NOT EXISTS (SELECT 1 FROM moves WHERE project_id = ? AND id != ? AND status IN ('running', 'waiting'))""", move_id, project_id, move_id):
        raise RepoError(409, 'This move is not waiting for you')
    background.add_task(run_move, project_id, move_id)
    return {'started': True}


@router.post('/api/projects/{project_id}/moves/{move_id}/stop')
def stop_move(project_id: str, move_id: str, session=Session):
    """Gives up on a move that waits or failed (its account may be gone, say), so another can be planned. Nothing is
    deleted: the current site stays where it is, and anything already created on the new platform is the user's to remove."""
    get_row('projects', project_id, session['user']['id'])
    move = get_move(project_id, move_id)
    if not db.run("UPDATE moves SET status = 'stopped' WHERE id = ? AND status IN ('waiting', 'failed')", move_id):
        raise RepoError(409, 'Only a move that waits for you or failed can be stopped')
    report(project_id, 'move_stopped', {'to': json.loads(move['plan'])['to'], 'by': session['user']['login']})
    return {'stopped': True}


async def run_move(project_id, move_id):
    """Runs the move's steps in order, saving progress after each, and stops where the user has to act."""
    move = get_move(project_id, move_id)
    row = db.one('SELECT * FROM projects WHERE id = ?', project_id)
    plan, state = json.loads(move['plan']), json.loads(move['state'])
    steps = state['steps']

    def save(status=None):
        db.run('UPDATE moves SET state = ?, status = COALESCE(?, status) WHERE id = ?', json.dumps(state), status, move_id)

    def mark(step, status, detail=None, **extra):
        steps[step] = {'status': status, 'detail': detail, 'at': now_ms(), **extra}
        save()
        if status != 'running' or step == 'deploy':
            report(project_id, 'move_step', {'step': step, 'status': status, 'detail': detail, 'to': plan['to']})

    try:
        account = db.one('SELECT * FROM accounts WHERE id = ? AND user_id = ?', plan['accountId'], row['user_id'])
        if not account:
            raise RepoError(400, 'The account for this move was removed')
        adapter = hosting.SITES[plan['to']]
        if getattr(adapter, 'uses_code_host', False):
            _code_adapter, code_cred, _info = await project_access(row)
            token = code_cred['auth'].removeprefix('Bearer ')
        else:
            token = platform_token(account)
        current = json.loads(row.get('hosting') or '{}').get('current')
        # The plan holds the branch: the current site's, else the repo's default (not always main).
        branch = plan.get('branch') or (current or {}).get('branch') or 'main'
        plain = {item['name']: item['value'] for item in (current or {}).get('variables', []) if not item['secret'] and item.get('value') is not None}
        secrets = {}
        if state['secretsMode'] == 'cloudhop':
            for item in db.all('SELECT name, value_enc FROM project_secrets WHERE project_id = ?', project_id):
                if item['name'] in plan['secrets']:
                    secrets[item['name']] = decrypt_with_env(env, item['value_enc'], f"{project_id}:{item['name']}")

        if steps['create']['status'] != 'done':
            mark('create', 'running')
            # Within the platform's name limit, so a retry's suffix is never cut off (that would resend the same name).
            limit = getattr(adapter, 'name_limit', 90)
            name = re.sub(r'[^a-z0-9-]+', '-', row['repo'].split('/')[-1].lower()).strip('-')[:limit].strip('-') or 'site'
            # A platform that cannot find its projects by repo reports what it made as it goes, so a retry carries on
            # with that (and its name) instead of making a second one.
            name = (state.get('createPartial') or {}).get('name') or name

            async def create(project_name):
                # Recorded before the call: if the answer is lost (timeout, restart), a retry finds this project
                # instead of creating a second one.
                state['createRequested'] = project_name
                save()
                extra = {}
                if getattr(adapter, 'resumable', False):
                    def progress(done):
                        state['createPartial'] = {**done, 'name': project_name}
                        save()
                    partial = state.get('createPartial') or {}
                    extra = {'resume': partial if partial.get('name') == project_name else None, 'progress': progress}
                return await adapter.create(token, row['repo'], project_name, plan['settings'], {**plain, **secrets}, branch=branch, **extra)
            try:
                if 'existingSites' not in state:
                    # Before this move creates anything: projects already on the platform for this repo. A retry
                    # never adopts one of these, so a same-name project the user already had still gets renamed.
                    state['existingSites'] = [site_identity(site) for site in await adapter.find(token, row['repo'])]
                    save()
                site = await created_earlier(adapter, token, row['repo'], state.get('createRequested'), state['existingSites'])
                if not site:
                    try:
                        site = await create(name)
                    except hosting.PlatformError as error:
                        if error.http_status != 409:
                            raise
                        site = await create(f"{name[:limit - 5].rstrip('-')}-{random_token()[:4].lower()}")
            except hosting.NeedsGitAccess as error:
                mark('create', 'waiting', error.message, link=error.link, action='git')
                save('waiting')
                return
            state['site'] = site
            mark('create', 'done', f"Created {site['name']}.", url=site['url'])

        site = state['site']
        if steps['variables']['status'] != 'done':
            mark('variables', 'running')
            if state['secretsMode'] == 'manual' and plan['secrets']:
                # A build the platform started on create ran before these were added, so deploy afresh with them.
                site.pop('firstDeploy', None)
                have = await adapter.env_names(token, site)
                missing = [name for name in plan['secrets'] if name not in have]
                if missing:
                    mark('variables', 'waiting', f"Add these on {hosting.PLATFORM_TARGETS[plan['to']]['name']}: {', '.join(missing)}. Then continue.",
                         missing=missing, link=adapter.settings_url(site), action='secrets')
                    save('waiting')
                    return
            # Platforms that take variables in a call of their own get them here, so a retry after a failed write, or
            # after adopting a project an interrupted attempt made, writes them again. The write replaces by name.
            if getattr(adapter, 'set_variables', None) and (plain or secrets):
                await adapter.set_variables(token, site, {**plain, **secrets})
            mark('variables', 'done', f"{len(plain)} settings copied, {len(plan['secrets'])} secrets in place.")

        mark('deploy', 'running')
        if getattr(adapter, 'needs_pipeline', False):
            waiting = await ensure_pipeline(row, adapter, site, plan, state, branch, plain)
            if waiting:
                mark('deploy', 'waiting', waiting, link=state['pipelinePr'], action='pipeline')
                save('waiting')
                return
        archive = None
        if getattr(adapter, 'needs_archive', False):
            # Platforms without a GitHub link (Heroku) build from a short-lived source archive from the code host.
            code_adapter, cred, _info = await project_access(row)
            if not hasattr(code_adapter, 'archive_url'):
                raise RepoError(400, f"{hosting.PLATFORM_TARGETS[plan['to']]['name']} moves need a GitHub repo for now.")
            archive = await code_adapter.archive_url(cred, row['repo'], branch)
        deployment = await adapter.deploy(token, site, row['repo'], branch, **({'archive': archive} if archive else {}))
        result, message = await hosting.wait_for_deploy(adapter, token, site, deployment)
        if result != 'READY':
            mark('deploy', 'failed', message or f'The build ended as {result}.')
            save('failed')
            return
        mark('deploy', 'done', 'Built and deployed.')

        mark('verify', 'running')
        check = await hosting.check_site(site['url'], (current or {}).get('url'))
        if not check['ok']:
            mark('verify', 'failed', check['detail'])
            save('failed')
            return
        mark('verify', 'done', check['detail'])
        mark('domain', 'skipped', 'Coming soon. Move your domain on the platform for now.')
        mark('old', 'pending', 'Your old site is still live. Pause it or delete it when you are ready.')

        fresh = {**site, 'platform': plan['to'], 'accountId': account['id'], 'variables': hosting.moved_variables(plan['to'], plan, current),
                 'settings': plan['settings'], 'branch': branch,
                 'domains': site.get('domains') or [], 'manageUrl': site.get('manageUrl') or adapter.settings_url(site)}
        set_hosting(row, {'previous': current, 'current': fresh})
        # The project is a platform site from here on. Servers it still has stay listed and removable (project_view).
        db.run("UPDATE projects SET url = ?, active = ?, previous = ?, kind = 'platform' WHERE id = ?", site['url'], plan['to'], (current or {}).get('platform'), project_id)
        report(project_id, 'moved', {'from': (current or {}).get('platform'), 'to': plan['to'], 'url': site['url']})
        for name in plan['secrets']:
            db.run('DELETE FROM project_secrets WHERE project_id = ? AND name = ?', project_id, name)
        save('done')
    except Exception as error:  # noqa: BLE001 - every failure must end as a failed move the user can continue
        # CancelledError is not an Exception, so a cancelled task still stops at once.
        if not isinstance(error, RepoError):
            log.exception('move %s failed', move_id)
        running = next((key for key, value in steps.items() if value['status'] == 'running'), 'create')
        mark(running, 'failed', error.message if isinstance(error, RepoError) else 'Something went wrong on our side. Check the platform, then continue.')
        save('failed')


async def ensure_pipeline(row, adapter, site, plan, state, branch, build_args=None):
    """For platforms that deploy from a workflow in the repo (Fly.io), on the planned branch: opens a pull request
    that adds the workflow and config for this app (once per app), waits until the branch has them, then starts the
    workflow there. Config left by an earlier move to another app is replaced, not reused. Returns what the user must
    do, or None."""
    name = hosting.PLATFORM_TARGETS[plan['to']]['name']
    if row['provider'] != 'github':
        raise RepoError(400, f'{name} moves need a GitHub repo for now: they deploy from a GitHub Actions workflow.')
    code_adapter, cred, info = await project_access(row)
    branch = branch or info['defaultBranch']
    on_branch = {**info, 'defaultBranch': branch}  # read, change and run on the planned branch, not the default one
    root = (plan['settings'].get('rootDirectory') or '').strip('/')
    prefix = f'{root}/' if root else ''

    async def read(path):
        try:
            return await code_adapter.read_file(cred, row['repo'], on_branch, path)
        except RepoError as error:
            if error.status != 404:
                raise
            return None
    config_path = adapter.config_path(prefix)
    workflow, config = await read(adapter.WORKFLOW), (await read(config_path) if config_path else None)
    if not adapter.pipeline_current(site, workflow, config):
        if state.get('pipelineFor') != site['id']:
            dockerfile = await read(f'{prefix}Dockerfile') if adapter.uses_dockerfile else None
            existing = {path for path, text in ((adapter.WORKFLOW, workflow), (config_path, config), (f'{prefix}Dockerfile', dockerfile)) if path and text}
            # A Dockerfile an earlier Fly move generated is generated afresh; one the user wrote is kept.
            files = adapter.repo_files(site, plan['settings'], branch, None if (dockerfile or '').startswith(adapter.GENERATED) else dockerfile, build_args, plan['secrets'])
            state['pipelinePr'] = await code_adapter.open_change_request(
                cred, row['repo'], on_branch, files, existing, f'Deploy to {name} with Cloudhop',
                f"Adds what {name} needs to deploy {site['name']} from `{branch}`: " + ', '.join(f"`{item['path']}`" for item in files) +
                f'.\n\n{adapter.pr_note(site, branch)}')
            state['pipelineFor'] = site['id']
        return adapter.waiting_note(site, branch)
    workflow_file = adapter.WORKFLOW.rsplit('/', 1)[-1]
    if hasattr(adapter, 'run_marker'):
        # The newest run before this one starts, so only a run started after it counts as this deploy.
        site['runMarker'] = await adapter.run_marker(cred['auth'].removeprefix('Bearer '), row['repo'], branch)
    try:
        await code_adapter.trigger(cred, row['repo'], on_branch, {}, workflow=workflow_file)
    except RepoError as error:
        if branch == info['defaultBranch'] or isinstance(error, Unreachable):  # No answer: it may have started.
            raise
        # GitHub may refuse to dispatch a workflow that is not on the default branch; run its latest run again.
        await code_adapter.rerun_latest(cred, row['repo'], workflow_file, branch)
    return None


def site_identity(site):
    """A project's identity across every account a token reaches. Cloudflare uses the project name as its id, so the
    same id can exist in two accounts; the account (scope) tells them apart."""
    return [site.get('scope'), site['id']]


async def created_earlier(adapter, token, repo, name, existing):
    """The project an earlier, interrupted attempt of this move asked the platform to create, if it exists there.
    Projects in `existing` were there before the move started, so they are never this move's."""
    if not name:
        return None
    # Moves saved before identities carried the account stored bare ids; those still match on id alone.
    known = {tuple(item) if isinstance(item, list) else item for item in existing}
    return next((site for site in await adapter.find(token, repo)
                 if site['name'] == name and tuple(site_identity(site)) not in known and site['id'] not in known), None)


@router.post('/api/projects/{project_id}/hosting/pause')
async def pause_site(project_id: str, request: Request, session=Session):
    """Stops a site to save cost, with approval. Never deletes: that stays with the user."""
    row = get_row('projects', project_id, session['user']['id'])
    body = await read_json(request)
    if body.get('approved') is not True:
        raise RepoError(400, 'Pausing needs approval')
    which = body.get('which') if body.get('which') in ('current', 'previous') else 'previous'
    site = json.loads(row.get('hosting') or '{}').get(which)
    if not site:
        raise RepoError(404, 'No such site')
    if not hosting.PLATFORM_TARGETS[site['platform']]['pause']:
        raise RepoError(400, f"{hosting.PLATFORM_TARGETS[site['platform']]['name']} cannot pause a site. Delete it yourself from its settings: {site.get('deleteUrl') or site.get('manageUrl')}")
    name = hosting.PLATFORM_TARGETS[site['platform']]['name']
    account = db.one('SELECT * FROM accounts WHERE id = ? AND user_id = ?', site['accountId'], session['user']['id'])
    if not account:
        raise RepoError(409, f'The {name} account for this site was removed from Cloudhop. Connect it again on the Accounts page, then find the site again on the Hosting tab, or pause it on {name} yourself.')
    await hosting.SITES[site['platform']].pause(platform_token(account), site)
    def paused(stored):
        # A move may have finished meanwhile and shifted this site from current to previous: mark it where it is now,
        # with what the platform's pause recorded on it (Heroku keeps the dyno count to restore).
        return {slot: {**value, **site, 'paused': True, 'pausedAt': now_ms()} for slot in ('current', 'previous')
                if (value := stored.get(slot)) and site_key(value) == site_key(site)}
    set_hosting(row, paused)
    report(row['id'], 'paused', {'platform': site['platform'], 'name': site['name'], 'by': session['user']['login']})
    return {'paused': True}


