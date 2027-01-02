"""Shared pieces of the API: settings, request helpers, sign-in dependencies and repo access checks."""

import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, Request
from fastapi.responses import JSONResponse

from . import db, net, oplog
from .auth import check_origin, current_session, github_as_user, is_operator, with_cookies
from .errors import RepoError
from .generate import CLOUD_KINDS
from .github import github_api
from .platforms import PLATFORMS
from .providers import ADAPTERS, credentials_for
from .store import strict_json
from .timeutil import now_ms, parse_date_ms

log = logging.getLogger('cloudhop')
oplog.install(log)
BACKEND_DIR = Path(__file__).resolve().parent.parent
DAY = 24 * 3600 * 1000
HOUR = 3600 * 1000
REPORTS_PER_HOUR = 300
ACTIONS = {'verify', 'plan', 'deploy', 'switch', 'rollback', 'destroy', 'report'}
# Reports that move the active-cloud pointer, and the approved action each must belong to.
# Reports older than this are deleted by the background job.
REPORT_DAYS = 365
OUTAGE_CHECKS = 3  # Failed checks in a row (15 minutes) before an outage goes into the project's activity.
STATE_EVENTS = {'deployed': 'deploy', 'switched': 'switch', 'switch_failed': 'switch', 'rolled_back': 'rollback', 'destroyed': 'destroy'}
# A new run takes a moment to appear in the code host's run list. Within this window the reservation alone blocks a second start.
RESERVE_MS = 120_000
# An install takes seconds. This only matters when the server stopped in the middle of one: how long until the next may start.
INSTALL_RESERVE_MS = 5 * 60_000
SSLIP_URL = re.compile(r'https?://(\d{1,3})-(\d{1,3})-(\d{1,3})-(\d{1,3})\.sslip\.io/?', re.ASCII)
CLOUDS = set(CLOUD_KINDS)
RANGES = {'24h': (DAY, 48), '7d': (7 * DAY, 56)}


def load_env_file(path):
    """Local settings file (gitignored). Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding='utf-8').splitlines():
        key, sep, value = line.strip().partition('=')
        if sep and key and not key.startswith('#'):
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


# The tests point this at a file that does not exist, so a developer's own settings never change their result.
load_env_file(Path(os.environ.get('CLOUDHOP_ENV_FILE') or BACKEND_DIR / '.env'))
env = os.environ


def json_ok(body, status=200, cookies=()):
    return with_cookies(JSONResponse(body, status_code=status), cookies)


async def read_json(request):
    try:
        body = strict_json(await request.body())
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise RepoError(400, 'Request body must be JSON')
    return body


def get_row(table, row_id, user_id):
    """Another user's row looks exactly like a missing one, so ids reveal nothing."""
    row = db.one(f'SELECT * FROM {table} WHERE id = ? AND user_id = ?', row_id, user_id)
    if not row:
        raise RepoError(404, 'Project not found' if table == 'projects' else 'Account not found')
    return row


@net.guard('GitHub')
async def user_sees_installation(token, installation_id, pages=10):
    """Whether this GitHub user can see the installation, reading every page of their installations."""
    for page in range(1, pages + 1):
        installations = (await github_as_user(token, f'/user/installations?per_page=100&page={page}'))['installations']
        if any(str(item['id']) == str(installation_id) for item in installations):
            return True
        if len(installations) < 100:
            return False
    return False


@net.guard('GitHub')
async def user_installation_repos(token, installation_id, pages=10):
    """Repos this GitHub user can reach through the installation, lowercased."""
    repos = []
    for page in range(1, pages + 1):
        data = await github_as_user(token, f'/user/installations/{installation_id}/repositories?per_page=100&page={page}')
        repos += [repo['full_name'].lower() for repo in data.get('repositories', [])]
        if len(data.get('repositories', [])) < 100:
            break
    return repos


RECONNECT = 'Reconnect this GitHub App in Accounts so Cloudhop can confirm which repos you can use.'


def needs_reconnect(account):
    """GitHub App accounts saved before Cloudhop recorded which repos the person may use."""
    return account['kind'] == 'github_app' and json.loads(account['data']).get('repos') is None


def app_repos(account):
    """The repos a GitHub App account may be used for. Raises when the account must be reconnected first."""
    if needs_reconnect(account):
        raise RepoError(403, RECONNECT)
    return set(json.loads(account['data'])['repos'])


def check_repo_allowed(account, repo):
    """A GitHub App account may only be used for repos its owner confirmed access to at install time."""
    if account['kind'] != 'github_app':
        return
    if repo.lower() not in app_repos(account):
        raise RepoError(404, 'That repo is not one you can reach through this GitHub App. Install it there or ask an owner.')


# (account id, repo) -> when GitHub last confirmed the person can still push to it.
_repo_access = {}
REPO_ACCESS_SECONDS = 300
WRITE_PERMISSIONS = ('admin', 'write')


async def check_still_allowed(account, repo, user_id, cred):
    """A GitHub App token reaches every repo the app is installed on, and the saved repo list only says what the person
    could use at install time. People lose access later (removed from an org or a team), so ask GitHub again, as the
    app, whether this GitHub user can still push here. Cached for a few minutes, since pages poll."""
    if account['kind'] != 'github_app':
        return
    key = (account['id'], repo.lower())
    if time.monotonic() - _repo_access.get(key, -REPO_ACCESS_SECONDS) < REPO_ACCESS_SECONDS:
        return
    user = db.one('SELECT login, github_id FROM users WHERE id = ?', user_id)
    lost = RepoError(403, f'Your GitHub account can no longer push to {repo}, so Cloudhop will not use the GitHub App there for you. Ask an owner for write access.')
    if not user or not user['github_id']:
        raise lost
    try:
        permission = await github_api(f"/repos/{repo}/collaborators/{quote(user['login'], safe='')}/permission", cred['auth'].removeprefix('Bearer '))
    except RepoError as error:
        if error.status == 404:
            raise lost from error
        raise
    # The login may have changed hands since this person last signed in; the answer must be about the same GitHub user.
    if (permission.get('user') or {}).get('id') != user['github_id'] or permission.get('permission') not in WRITE_PERMISSIONS:
        raise lost
    now = time.monotonic()
    if len(_repo_access) > 10_000:  # Drop expired entries so the cache cannot grow without end.
        for stale in [item for item, at in _repo_access.items() if now - at >= REPO_ACCESS_SECONDS]:
            del _repo_access[stale]
    _repo_access[key] = now


RUNS_SECONDS = 14  # Just under the project page's 15 second poll, so one open page always gets a new list.
REPO_INFO_SECONDS = 300  # Only a rename changes it.
STALE_SECONDS = 300  # How long an expired answer may still be shown while a new one is fetched.
_answers = {}  # (what, account id, repo) -> (when it expires, answer)
_renewing = {}  # The same keys -> the task that is fetching a new answer
_forgotten = 0  # Goes up each time a run list is forgotten.


async def remembered(what, seconds, row, ask):
    """What the code host last said about a project's repo, for pages that poll: every open tab shares one answer instead
    of using up the account's hourly limit. An answer that expired a short while ago is returned at once and renewed in
    the background; `renewing` tells the page to ask again soon. Call it after code_access, and never to decide whether an
    action may start."""
    key = (what, row['account_id'], row['repo'])
    kept = _answers.get(key)
    now = time.monotonic()
    if kept and now < kept[0] + STALE_SECONDS:
        if now >= kept[0] and key not in _renewing:
            _renewing[key] = asyncio.create_task(_renew(key, seconds, ask))
        return kept[1]
    before = _forgotten
    answer = await ask()
    if before != _forgotten:  # A run was started meanwhile, and this answer may be from before it.
        return answer
    return _keep(key, seconds, answer)


async def _renew(key, seconds, ask):
    try:
        _keep(key, seconds, await ask())
    except Exception as error:
        # Forget the old answer, so the next page view asks again itself and shows what is wrong.
        _answers.pop(key, None)
        if not isinstance(error, RepoError):
            log.warning('renewing %s failed', key[0], exc_info=error)
    finally:
        if _renewing.get(key) is asyncio.current_task():
            del _renewing[key]


def renewing(row):
    """Whether a newer answer about this project's repo is on its way."""
    return any(key[1:] == (row['account_id'], row['repo']) for key in _renewing)


def _keep(key, seconds, answer):
    now = time.monotonic()
    if len(_answers) > 10_000:  # Drop expired entries so the cache cannot grow without end.
        for stale in [item for item, (expires, _answer) in _answers.items() if expires + STALE_SECONDS <= now]:
            del _answers[stale]
    _answers[key] = (now + seconds, answer)
    return answer


def forget_runs(row):
    """A run was just started, so the next page view must ask for the list again. Answers on their way are not kept
    either, whichever repo they are for: one counter is enough, and it only costs those one more question."""
    global _forgotten
    _forgotten += 1
    key = ('runs', row['account_id'], row['repo'])
    _answers.pop(key, None)
    task = _renewing.pop(key, None)
    if task:
        task.cancel()  # It may have read the list before the run started.


async def code_access(row):
    """The adapter and credentials for a project's code host, once this person may still use the repo."""
    account = get_row('accounts', row['account_id'], row['user_id'])
    check_repo_allowed(account, row['repo'])
    adapter = ADAPTERS[row['provider']]
    cred = await credentials_for(env, account)
    await check_still_allowed(account, row['repo'], row['user_id'], cred)
    return adapter, cred


async def project_access(row):
    """Everything needed to talk to a project's code host: the adapter, credentials and repo details."""
    adapter, cred = await code_access(row)
    return adapter, cred, await adapter.repo_info(cred, row['repo'])


def parse_credits(raw):
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 20:
        raise RepoError(400, 'Credits must be a list of at most 20 items')
    out = []
    for credit in raw:
        amount = credit.get('amount') if isinstance(credit, dict) else None
        valid = isinstance(credit, dict) and str(credit.get('cloud')) in CLOUDS and isinstance(amount, (int, float)) and not isinstance(amount, bool) and 0 < amount <= 1e9 \
            and parse_date_ms(credit.get('expiresOn')) is not None
        if not valid:
            raise RepoError(400, 'Each credit needs a cloud, a positive amount and an expiry date')
        out.append({'cloud': credit['cloud'], 'amount': amount, 'expiresOn': credit['expiresOn']})
    return out


def _token(body):
    token = body.get('token')
    # ASCII only: tokens go in request headers, which cannot carry anything else.
    return token if isinstance(token, str) and len(token) >= 20 and token.isascii() else None


def _bitbucket_secret(body):
    token, email = _token(body), body.get('email')
    if token and isinstance(email, str) and re.fullmatch(r'[^\s@]+@[^\s@]+', email.strip()):
        return json.dumps({'email': email.strip(), 'token': token})
    return None


ACCOUNT_SECRETS = {'github_token': _token, 'gitlab_token': _token, 'bitbucket_token': _bitbucket_secret, 'azure_token': _token}
# Hosting platforms: saved and checked now; deploying to them is not built yet.
PLATFORM_KINDS = set(PLATFORMS)

SECRET_PLACES = {
    'github': 'repo Settings > Environments > cloudhop > Environment secrets (not repository secrets, which any branch can read)',
    'gitlab': 'project Settings > CI/CD > Variables, marked masked',
    'bitbucket': 'repository settings > Repository variables, marked secured. Pipelines must be enabled there too',
    'azure': 'the cloudhop pipeline > Edit > Variables, marked secret',
}


def install_description(provider, notes):
    lines = [
        'Adds the pipeline, infrastructure and Compose files Cloudhop uses. Nothing runs until you merge this and start an action from Cloudhop.',
        '',
        f'Set CLOUDHOP_REPORT_TOKEN and CLOUDHOP_ENV in {SECRET_PLACES[provider]}.',
    ]
    if provider == 'github':
        lines += ['', 'Cloud access is limited to the `cloudhop` GitHub environment, which only the default branch may use. Add required reviewers to it for a second approval on every run, including the daily cost refresh.']
    if provider == 'gitlab':
        lines += ['', 'Cloud access is limited to pipelines on the default branch. Protect that branch.']
    if provider == 'bitbucket':
        lines += ['', '**Warning:** Bitbucket cloud access and repository variables are available to pipelines on every branch. '
                  'Only give write access to this repository to people you trust with your cloud account.']
    if provider == 'azure':
        lines += ['', 'Create a service connection named `cloudhop` that uses workload identity federation, then add its id as pipeline variable CLOUDHOP_SERVICE_CONNECTION_ID.']
    if notes:
        lines += ['', *(f'**Action needed:** {note}' for note in notes)]
    lines += ['', 'Check generated Dockerfiles carefully: start commands are best guesses.']
    return '\n'.join(lines)


# Background job: uptime checks every 5 minutes, a daily cost report, and cleanup.

def health_url(project):
    return project['url'].rstrip('/') + (project.get('health_path') or '/')


async def check_site(project):
    site = json.loads(project.get('hosting') or '{}').get('current') or {}
    started = now_ms()
    ok, code = 0, None
    try:
        response = await net.public_get(health_url(project), timeout=10)
        code = response.status_code
        # 401, 403 and 404 mean the app is not serving this page, so they count as down. Set a health path that answers 2xx.
        ok = 1 if 200 <= code < 400 else 0
    except Exception:  # Unreachable counts as down.
        pass
    if site.get('paused'):
        # Meant to be down, so it is no outage. When it answers an hour later the user resumed it on the platform; right
        # after pausing, the answer can still come from a cache.
        if not ok or now_ms() - (site.get('pausedAt') or 0) < HOUR:
            return
        # Only the pause this check started with: a newer one, or a move, may have been saved while it waited.
        cleared = db.run("UPDATE projects SET hosting = json_remove(hosting, '$.current.paused', '$.current.pausedAt') WHERE id = ? "
                         "AND json_extract(hosting, '$.current.pausedAt') IS ? AND json_extract(hosting, '$.current.id') IS ?",
                         project['id'], site.get('pausedAt'), site.get('id'))
        if not cleared:
            return
    db.run('INSERT INTO checks (project_id, at, ok, status, ms) VALUES (?, ?, ?, ?, ?)', project['id'], now_ms(), ok, code, now_ms() - started if ok else None)
    note_outage(project, code)


def note_outage(project, code):
    """Adds one activity row when a site has failed OUTAGE_CHECKS checks in a row, and one when it answers again."""
    recent = db.all('SELECT ok FROM checks WHERE project_id = ? ORDER BY at DESC, rowid DESC LIMIT ?', project['id'], OUTAGE_CHECKS)
    last = db.one("SELECT event FROM reports WHERE project_id = ? AND event IN ('outage', 'recovered') ORDER BY id DESC LIMIT 1", project['id'])
    down = bool(last) and last['event'] == 'outage'
    event = None
    if not down and len(recent) == OUTAGE_CHECKS and not any(check['ok'] for check in recent):
        event = {'event': 'outage', 'status': code, 'url': health_url(project)}
    elif down and recent and recent[0]['ok']:
        event = {'event': 'recovered', 'url': health_url(project)}
    if event:
        db.run('INSERT INTO reports (project_id, at, event, data) SELECT ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM projects WHERE id = ?)',
               project['id'], now_ms(), event['event'], json.dumps(event), project['id'])


def signed_in(request: Request):
    """Everything behind this needs a session, only ever touches that user's rows, and refuses cross-site writes."""
    session = current_session(request, env)
    if not session:
        raise RepoError(401, 'Sign in required')
    check_origin(request, env)
    return session


Session = Depends(signed_in)


def operator(request: Request):
    """Cloudhop operators only: the local admin, or a GitHub login in OPERATOR_GITHUB_USERS."""
    session = signed_in(request)
    if not is_operator(env, session['user']):
        raise RepoError(403, 'Operators only')
    return session


Operator = Depends(operator)


