"""Sign-in, profile, GitHub App install and MCP access tokens."""

import json
import re
import uuid
from urllib.parse import quote

from fastapi import APIRouter, Request

from .. import db
from ..auth import (INSTALL_COOKIE, SESSION_COOKIE, STATE_COOKIE, admin_login, allowed_login, check_origin, check_state, clear_cookie, cookie, create_session,
                     current_session, end_session, exchange_code, github_as_user, github_authorize, is_operator, login_methods, read_cookie, redirect, upsert_github_user)
from ..errors import RepoError
from ..github import installation_owner
from ..store import public_user, random_token, sha256
from ..timeutil import now_ms
from ..web import Session, env, json_ok, read_json, user_installation_repos, user_sees_installation

router = APIRouter()

@router.get('/api/auth/methods')
def auth_methods():
    return login_methods(env)


@router.get('/api/auth/github')
def auth_github():
    return github_authorize(env)


@router.get('/api/auth/callback')
async def auth_callback(request: Request):
    """Handles both sign-up/sign-in and confirming a GitHub App install."""
    session = current_session(request, env)
    check_state(request)
    token = await exchange_code(env, request.query_params.get('code'))
    pending_install = read_cookie(request, INSTALL_COOKIE)
    cleared = [clear_cookie(env, STATE_COOKIE), clear_cookie(env, INSTALL_COOKIE)]
    public_url = env['PUBLIC_URL']

    if pending_install:
        # The installation id in GitHub's redirect can be forged, so only accept installations this GitHub user can see.
        if not session:
            return redirect(f'{public_url}/#/', cleared)
        if not await user_sees_installation(token, pending_install):
            return redirect(f'{public_url}/#/accounts?install=denied', cleared)
        owner = await installation_owner(env, pending_install)
        # The installation's token reaches every repo it is installed on, which can be more than this person may
        # use (an org install, for one). Keep only the repos GitHub says this person can reach through it.
        repos = await user_installation_repos(token, pending_install)
        data = json.dumps({'installationId': pending_install, 'owner': owner, 'repos': repos})
        existing = db.one("SELECT id FROM accounts WHERE user_id = ? AND kind = 'github_app' AND json_extract(data, '$.installationId') = ?", session['user']['id'], pending_install)
        if existing:
            db.run('UPDATE accounts SET data = ? WHERE id = ?', data, existing['id'])
        else:
            db.run('INSERT INTO accounts (id, user_id, kind, label, data, created_at) VALUES (?, ?, ?, ?, ?, ?)',
                   str(uuid.uuid4()), session['user']['id'], 'github_app', owner, data, now_ms())
        return redirect(f"{public_url}/#/accounts?install={'updated' if existing else 'added'}", cleared)

    profile = await github_as_user(token, '/user')
    if not isinstance(profile, dict) or not isinstance(profile.get('login'), str) or not isinstance(profile.get('id'), int):
        raise RepoError(502, 'GitHub sent an answer Cloudhop does not understand. Try again in a few minutes.')
    if not allowed_login(env, profile['login'], profile.get('id')):
        return redirect(f'{public_url}/#/denied', cleared)
    user_id, is_new = upsert_github_user(profile)
    return redirect(f"{public_url}/#/{'?welcome' if is_new else ''}", [*cleared, create_session(env, user_id, request)])


@router.post('/api/auth/login')
async def auth_login(request: Request):
    check_origin(request, env)
    return await admin_login(request, env)


# Signed-in routes.

@router.get('/api/auth/me')
def auth_me(session=Session):
    return {'user': {**public_user(session['user']), 'operator': is_operator(env, session['user'])}, 'methods': login_methods(env)}


@router.post('/api/auth/logout')
def auth_logout(request: Request, _session=Session):
    return json_ok({'ok': True}, cookies=[end_session(env, request)])


@router.get('/api/profile')
def profile(session=Session):
    user_id = session['user']['id']
    rows = db.all('SELECT id_hash, agent, created_at, expires_at FROM sessions WHERE user_id = ? AND expires_at > ? ORDER BY created_at DESC', user_id, now_ms())
    counts = db.one('SELECT (SELECT COUNT(*) FROM projects WHERE user_id = ?1) AS projects, (SELECT COUNT(*) FROM accounts WHERE user_id = ?1) AS accounts', user_id)
    return {
        'user': public_user(session['user']),
        'counts': counts,
        # A short prefix of the hash identifies a session without exposing anything usable.
        'sessions': [{'id': row['id_hash'][:12], 'agent': row['agent'], 'createdAt': row['created_at'], 'expiresAt': row['expires_at'], 'current': row['id_hash'] == session['sessionHash']} for row in rows],
    }


@router.patch('/api/profile')
async def update_profile(request: Request, session=Session):
    body = await read_json(request)
    name = body['name'].strip()[:80] if isinstance(body.get('name'), str) else ''
    email = body['email'].strip()[:254] if isinstance(body.get('email'), str) else ''
    if not name:
        raise RepoError(400, 'Enter a name')
    if email and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
        raise RepoError(400, 'Enter a valid email or leave it empty')
    db.run('UPDATE users SET name = ?, email = ? WHERE id = ?', name, email or None, session['user']['id'])
    return {'ok': True}


@router.delete('/api/profile')
async def delete_profile(request: Request, session=Session):
    """Removes everything Cloudhop stores for this user. Cloud resources and repo files are untouched."""
    body = await read_json(request)
    if body.get('confirm') != session['user']['login']:
        raise RepoError(400, 'Type your username to confirm')
    user_id = session['user']['id']
    mine = 'SELECT id FROM projects WHERE user_id = ?'
    if db.one(f"SELECT 1 FROM moves WHERE project_id IN ({mine}) AND status IN ('running', 'waiting')", user_id):
        raise RepoError(409, 'A move is not finished. Finish it on its Hosting tab first, so the new site is not left untracked.')
    db.batch([
        (f'DELETE FROM project_secrets WHERE project_id IN ({mine})', (user_id,)),
        (f'DELETE FROM moves WHERE project_id IN ({mine})', (user_id,)),
        (f'DELETE FROM checks WHERE project_id IN ({mine})', (user_id,)),
        (f'DELETE FROM reports WHERE project_id IN ({mine})', (user_id,)),
        (f'DELETE FROM runs WHERE project_id IN ({mine})', (user_id,)),
        ('DELETE FROM projects WHERE user_id = ?', (user_id,)),
        ('DELETE FROM accounts WHERE user_id = ?', (user_id,)),
        ('DELETE FROM sessions WHERE user_id = ?', (user_id,)),
        ('DELETE FROM mcp_tokens WHERE user_id = ?', (user_id,)),
        ('DELETE FROM users WHERE id = ?', (user_id,)),
    ])
    return json_ok({'ok': True}, cookies=[cookie(env, SESSION_COOKIE, '', 0)])


@router.delete('/api/profile/sessions')
def end_other_sessions(session=Session):
    db.run('DELETE FROM sessions WHERE user_id = ? AND id_hash != ?', session['user']['id'], session['sessionHash'])
    return {'ok': True}


@router.get('/api/github/install')
def github_install(_session=Session):
    if not login_methods(env)['githubApp']:
        raise RepoError(404, 'GitHub App is not set up. See docs/setup.md.')
    return redirect(f"https://github.com/apps/{quote(env['GITHUB_APP_SLUG'], safe='')}/installations/new")


@router.get('/api/github/setup')
def github_setup(request: Request, _session=Session):
    """After GitHub installs the app, confirm through a GitHub sign-in that this user really owns that installation."""
    installation_id = request.query_params.get('installation_id') or ''
    if not re.fullmatch(r'\d+', installation_id):
        raise RepoError(400, 'Missing installation')
    return github_authorize(env, [cookie(env, INSTALL_COOKIE, installation_id, 600)])


# MCP: AI assistants (Claude, Cursor and others) connect with a personal token. They read and propose; approving stays in
# the dashboard, so a leaked token or a misled model cannot change a cloud.

MCP_TOKEN_PREFIX = 'chmcp_'
MAX_MCP_TOKENS = 10


@router.get('/api/profile/mcp-tokens')
def list_mcp_tokens(session=Session):
    rows = db.all('SELECT id, name, created_at, last_used_at FROM mcp_tokens WHERE user_id = ? ORDER BY created_at DESC', session['user']['id'])
    return {'tokens': [{'id': row['id'], 'name': row['name'], 'createdAt': row['created_at'], 'lastUsedAt': row['last_used_at']} for row in rows],
            'url': f"{env['PUBLIC_URL']}/api/mcp"}


@router.post('/api/profile/mcp-tokens', status_code=201)
async def create_mcp_token(request: Request, session=Session):
    name = str((await read_json(request)).get('name') or '').strip()[:60]
    if not name:
        raise RepoError(400, 'Name the token after the assistant that uses it, like Claude Desktop')
    user_id = session['user']['id']
    if db.one('SELECT COUNT(*) AS n FROM mcp_tokens WHERE user_id = ?', user_id)['n'] >= MAX_MCP_TOKENS:
        raise RepoError(400, f'You have {MAX_MCP_TOKENS} MCP tokens. Revoke one you no longer use first.')
    token = MCP_TOKEN_PREFIX + random_token()
    token_id = str(uuid.uuid4())
    db.run('INSERT INTO mcp_tokens (id, user_id, name, token_hash, created_at) VALUES (?, ?, ?, ?, ?)', token_id, user_id, name, sha256(token), now_ms())
    # Shown once. Only its hash is stored.
    return {'id': token_id, 'name': name, 'token': token, 'url': f"{env['PUBLIC_URL']}/api/mcp"}


@router.delete('/api/profile/mcp-tokens/{token_id}')
def revoke_mcp_token(token_id: str, session=Session):
    if not db.run('DELETE FROM mcp_tokens WHERE id = ? AND user_id = ?', token_id, session['user']['id']):
        raise RepoError(404, 'Token not found')
    return {'ok': True}


