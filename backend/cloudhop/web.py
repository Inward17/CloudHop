"""Shared pieces of the API: settings, request helpers, sign-in dependencies and repo access checks."""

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
STATE_EVENTS = {'deployed': 'deploy', 'switched': 'switch', 'switch_failed': 'switch', 'rolled_back': 'rollback', 'destroyed': 'destroy'}
# A new run takes a moment to appear in the code host's run list. Within this window the reservation alone blocks a second start.
RESERVE_MS = 120_000
SSLIP_URL = re.compile(r'https?://(\d{1,3})-(\d{1,3})-(\d{1,3})-(\d{1,3})\.sslip\.io/?', re.ASCII)
CLOUDS = set(CLOUD_KINDS)
RANGES = {'24h': (DAY, 48), '7d': (7 * DAY, 56)}


def load_env_file(path=BACKEND_DIR / '.env'):
    """Local settings file (gitignored). Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding='utf-8').splitlines():
        key, sep, value = line.strip().partition('=')
        if sep and key and not key.startswith('#'):
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env_file()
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


async def project_access(row):
    """Everything needed to talk to a project's code host: the adapter, credentials and repo details."""
    account = get_row('accounts', row['account_id'], row['user_id'])
    check_repo_allowed(account, row['repo'])
    adapter = ADAPTERS[row['provider']]
    cred = await credentials_for(env, account)
    await check_still_allowed(account, row['repo'], row['user_id'], cred)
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
        lines += ['', 'Cloud access is limited to the `cloudhop` GitHub environment, which only the default branch may use. Add required reviewers to it for a second approval on every run.']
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
    started = now_ms()
    ok, code = 0, None
    try:
        response = await net.public_get(health_url(project), timeout=10)
        code = response.status_code
        # 401, 403 and 404 mean the app is not serving this page, so they count as down. Set a health path that answers 2xx.
        ok = 1 if 200 <= code < 400 else 0
    except Exception:  # Unreachable counts as down.
        pass
    db.run('INSERT INTO checks (project_id, at, ok, status, ms) VALUES (?, ?, ?, ?, ?)', project['id'], now_ms(), ok, code, now_ms() - started if ok else None)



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


