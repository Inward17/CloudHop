"""Sign-up and sign-in.

Follows the usual hosted-platform pattern: Continue with GitHub creates the account on first visit,
then a random session id lives in an HttpOnly cookie. Only its hash is stored, and the browser never
holds a secret that scripts can read. No passwords are stored.
"""
import hmac
import time
import uuid
from collections import defaultdict, deque
from urllib.parse import urlencode, urlsplit

from fastapi.responses import JSONResponse, Response

from . import db, net
from .errors import AuthError
from .store import random_token, sha256, strict_json
from .timeutil import now_ms

SESSION_COOKIE = 'cloudhop_session'
STATE_COOKIE = 'cloudhop_state'
INSTALL_COOKIE = 'cloudhop_install'
SESSION_SECONDS = 7 * 24 * 3600
LOCAL_ADMIN = 'local-admin'


def read_cookie(request, name):
    for part in request.headers.get('cookie', '').split(';'):
        key, _, value = part.strip().partition('=')
        if key == name:
            return value
    return None


def cookie(env, name, value, max_age):
    secure = '; Secure' if str(env.get('PUBLIC_URL') or '').startswith('https://') else ''
    return f'{name}={value}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}{secure}'


def clear_cookie(env, name):
    return cookie(env, name, '', 0)


def login_methods(env):
    github = bool(env.get('GITHUB_CLIENT_ID') and env.get('GITHUB_CLIENT_SECRET'))
    return {
        'github': github,
        'adminToken': admin_enabled(env),
        # Installing the app is verified with a GitHub sign-in, so it needs the OAuth settings too.
        'githubApp': github and bool(env.get('GITHUB_APP_ID') and env.get('GITHUB_APP_SLUG') and env.get('GITHUB_APP_PRIVATE_KEY')),
        'openSignup': github and not env.get('ALLOWED_GITHUB_USERS'),
    }


def with_cookies(response, cookies):
    for value in cookies:
        response.headers.append('set-cookie', value)
    return response


def redirect(location, cookies=()):
    return with_cookies(Response(status_code=302, headers={'location': location}), cookies)


def create_session(env, user_id, request):
    session_id = random_token()
    agent = request.headers.get('user-agent', '')[:160]
    db.run('INSERT INTO sessions (id_hash, user_id, agent, created_at, expires_at) VALUES (?, ?, ?, ?, ?)',
           sha256(session_id), user_id, agent, now_ms(), now_ms() + SESSION_SECONDS * 1000)
    return cookie(env, SESSION_COOKIE, session_id, SESSION_SECONDS)


def current_session(request, env):
    """The signed-in user row plus the current session's hash, or None."""
    session_id = read_cookie(request, SESSION_COOKIE)
    if not session_id:
        return None
    digest = sha256(session_id)
    user = db.one('SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.id_hash = ? AND s.expires_at > ?', digest, now_ms())
    return {'user': user, 'sessionHash': digest} if user and user_allowed(env, user) else None


def user_allowed(env, user):
    """The local admin exists only while admin token sign-in is on. Once the server is on https (or the token is removed),
    sessions and MCP tokens made for it earlier stop working too, not just new sign-ins."""
    return user['id'] != LOCAL_ADMIN or admin_enabled(env)


def end_session(env, request):
    session_id = read_cookie(request, SESSION_COOKIE)
    if session_id:
        db.run('DELETE FROM sessions WHERE id_hash = ?', sha256(session_id))
    return clear_cookie(env, SESSION_COOKIE)


def _origin(url):
    parts = urlsplit(url)
    return f'{parts.scheme}://{parts.netloc}'


def check_origin(request, env):
    """Cookies ride along on cross-site form posts, so writes must come from our own page.

    SameSite=Lax already blocks most of these; the Origin check closes the rest.
    """
    if request.method in ('GET', 'HEAD'):
        return
    if request.headers.get('origin') != _origin(env['PUBLIC_URL']):
        raise AuthError(403, 'Request did not come from the Cloudhop site')


# Wrong admin tokens per client address in the last 15 minutes. Per address, so one guesser cannot lock everyone else
# out. The address is the direct peer: uvicorn only trusts X-Forwarded-For from 127.0.0.1, so it cannot be spoofed.
# ponytail: per process, in memory; a restart clears it. Fine for a sign-in that only exists on local http servers.
_admin_failures = defaultdict(deque)
ADMIN_FAILURE_LIMIT = 10
ADMIN_FAILURE_SECONDS = 900


def admin_enabled(env):
    """Admin token sign-in is for local testing. It is refused on an https site, so a forgotten token cannot open production."""
    return bool(env.get('ADMIN_TOKEN')) and not str(env.get('PUBLIC_URL') or '').startswith('https://')


async def admin_login(request, env):
    """Local testing only: one built-in user, no GitHub needed."""
    if not admin_enabled(env):
        raise AuthError(404, 'Admin token sign-in is turned off')
    now = time.monotonic()
    if len(_admin_failures) > 10_000:  # Drop addresses with no recent failures, so the table cannot grow without end.
        for stale in [address for address, times in _admin_failures.items() if not times or now - times[-1] > ADMIN_FAILURE_SECONDS]:
            del _admin_failures[stale]
    address = request.client.host if request.client else 'unknown'
    failures = _admin_failures[address]
    while failures and now - failures[0] > ADMIN_FAILURE_SECONDS:
        failures.popleft()
    if len(failures) >= ADMIN_FAILURE_LIMIT:
        raise AuthError(429, 'Too many wrong tokens. Try again in 15 minutes.')
    try:
        body = strict_json(await request.body())
    except ValueError:
        body = {}
    token = body.get('token') if isinstance(body, dict) else None
    if not isinstance(token, str) or not hmac.compare_digest(sha256(token), sha256(env['ADMIN_TOKEN'])):
        failures.append(now)
        raise AuthError(401, 'Wrong admin token')
    now = now_ms()
    db.run("""INSERT INTO users (id, github_id, login, name, created_at, last_login_at) VALUES (?, NULL, 'admin', 'Local admin', ?, ?)
              ON CONFLICT (id) DO UPDATE SET last_login_at = excluded.last_login_at""", LOCAL_ADMIN, now, now)
    return with_cookies(JSONResponse({'ok': True}), [create_session(env, LOCAL_ADMIN, request)])


def check_state(request):
    """Short-lived random state in a cookie defeats forged OAuth callbacks."""
    expected = read_cookie(request, STATE_COOKIE)
    if not expected or expected != request.query_params.get('state'):
        raise AuthError(400, 'Sign-in link expired. Try again.')


def github_authorize(env, extra_cookies=()):
    if not login_methods(env)['github']:
        raise AuthError(404, 'GitHub sign-in is not set up')
    state = random_token()
    query = urlencode({'client_id': env['GITHUB_CLIENT_ID'], 'redirect_uri': f"{env['PUBLIC_URL']}/api/auth/callback", 'state': state})
    return redirect(f'https://github.com/login/oauth/authorize?{query}', [cookie(env, STATE_COOKIE, state, 600), *extra_cookies])


@net.guard('GitHub')
async def exchange_code(env, code):
    """The GitHub user token is used during the callback only, then dropped."""
    response = await net.client.post('https://github.com/login/oauth/access_token', headers={'Accept': 'application/json'},
                                     json={'client_id': env['GITHUB_CLIENT_ID'], 'client_secret': env['GITHUB_CLIENT_SECRET'], 'code': code})
    try:
        token = response.json().get('access_token')
    except ValueError:
        token = None
    if not token:
        raise AuthError(401, 'GitHub sign-in failed')
    return token


@net.guard('GitHub')
async def github_as_user(token, path):
    response = await net.client.get(f'https://api.github.com{path}', headers={'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json'})
    if not response.is_success:
        raise AuthError(502, 'GitHub did not answer')
    return response.json()


def allowed_login(env, login, github_id=None):
    """ALLOWED_GITHUB_USERS lists numeric GitHub user ids (safer: a renamed or deleted login can be claimed by someone
    else) or logins."""
    allowed = env.get('ALLOWED_GITHUB_USERS')
    if not allowed:
        return True
    names = [name.strip().lower() for name in allowed.split(',') if name.strip()]
    return login.lower() in names or (github_id is not None and str(github_id) in names)


def is_operator(env, user):
    """People who run this Cloudhop server and may read its operator log: the local admin (local testing only), or a
    GitHub sign-in listed in OPERATOR_GITHUB_USERS by numeric user id (safer: a renamed login can be claimed by someone
    else) or by login."""
    if user['id'] == LOCAL_ADMIN:
        return admin_enabled(env)
    operators = [name.strip().lower() for name in str(env.get('OPERATOR_GITHUB_USERS') or '').split(',') if name.strip()]
    return user.get('github_id') is not None and (user['login'].lower() in operators or str(user['github_id']) in operators)


def upsert_github_user(profile):
    """First sign-in creates the user; later ones refresh the profile from GitHub."""
    now = now_ms()
    existing = db.one('SELECT id FROM users WHERE github_id = ?', profile['id'])
    user_id = existing['id'] if existing else str(uuid.uuid4())
    db.run("""INSERT INTO users (id, github_id, login, name, email, avatar_url, created_at, last_login_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
              ON CONFLICT (id) DO UPDATE SET login = excluded.login, avatar_url = excluded.avatar_url, email = COALESCE(users.email, excluded.email), last_login_at = excluded.last_login_at""",
           user_id, profile['id'], profile['login'], profile.get('name') or profile['login'], profile.get('email'), profile.get('avatar_url'), now, now)
    return user_id, existing is None
