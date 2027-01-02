"""Connected accounts: code hosts, clouds, platforms and model keys."""

import json
import re
import uuid

from fastapi import APIRouter, Request

from .. import agent, db, mcp_client
from ..auth import login_methods
from ..errors import RepoError
from ..generate import cloud_access, cloud_account, projects_using_cloud, validate_cloud_input
from ..platforms import PLATFORMS
from ..providers import ADAPTERS, PROVIDERS, credentials_for, provider_of
from ..store import decrypt_with_env, encrypt, public_account, public_project, report_data
from ..timeutil import now_ms
from .projects import llm_accounts, mcp_scope, mcp_server_for
from ..web import ACCOUNT_SECRETS, CLOUDS, PLATFORM_KINDS, RECONNECT, Session, _token, app_repos, env, get_row, needs_reconnect, read_json

router = APIRouter()

# Accounts: code hosts and cloud accounts, saved once and reused by projects.

@router.get('/api/accounts')
def list_accounts(session=Session):
    user_id = session['user']['id']
    accounts = [public_account(row) for row in db.all('SELECT * FROM accounts WHERE user_id = ? ORDER BY created_at DESC', user_id)]
    projects = [public_project(row) for row in db.all('SELECT * FROM projects WHERE user_id = ?', user_id)]

    # Code accounts are linked by id, platform accounts by the sites that run there, and cloud accounts by the account or
    # project the setup file targets.
    def using(account):
        if account['kind'] in CLOUDS:
            return projects_using_cloud(account, projects)
        return [project for project in projects if project['accountId'] == account['id'] or account['id'] in site_accounts(project)]
    return {'accounts': [{**account, 'projects': len(used := using(account)), 'usedBy': [project['repo'] for project in used], 'needsReconnect': needs_reconnect({**account, 'data': json.dumps(account['data'])})} for account in accounts],
            'methods': login_methods(env)}


def site_accounts(project):
    """The platform accounts that hold a project's current and earlier site."""
    return {site['accountId'] for site in (project['hosting'].get('current'), project['hosting'].get('previous')) if site and site.get('accountId')}


@router.post('/api/accounts', status_code=201)
async def create_account(request: Request, session=Session):
    body = await read_json(request)
    kind = str(body.get('kind'))
    account_id = str(uuid.uuid4())
    data, secret, label = {}, None, None
    if kind in ACCOUNT_SECRETS:
        plain = ACCOUNT_SECRETS[kind](body)
        if not plain:
            raise RepoError(400, 'Enter your Atlassian account email and an API token' if kind == 'bitbucket_token' else 'Enter an access token')
        if kind == 'azure_token':
            if not re.fullmatch(r'[\w.-]{1,50}', str(body.get('organization') or ''), re.ASCII):
                raise RepoError(400, 'Enter your Azure DevOps organization name')
            data = {'organization': body['organization']}
        secret = encrypt(plain, env['ENCRYPTION_KEY'], account_id)
        # Checks the credentials work before saving them.
        provider = provider_of(kind)
        try:
            label = await ADAPTERS[provider].whoami(await credentials_for(env, {'id': account_id, 'kind': kind, 'data': json.dumps(data), 'secret_enc': secret}))
        except RepoError as error:
            raise RepoError(400, f"{PROVIDERS[provider]['name']} did not accept those details. Check them and the token's permissions.") from error
        if kind == 'azure_token':
            label = f"{label} ({body['organization']})"
    elif kind in PLATFORM_KINDS:
        token = _token(body)
        if not token:
            raise RepoError(400, 'Enter an API token')
        if kind == 'coolify':
            # Coolify runs wherever the user put it, so its address is saved with the token (and checked on every call).
            address = str(body.get('url') or '').strip().rstrip('/')
            if not re.fullmatch(r'https://[A-Za-z0-9.-]+(:\d{1,5})?', address):
                raise RepoError(400, 'Enter your Coolify address, like https://coolify.example.com')
            token, data = json.dumps({'url': address, 'token': token}), {'url': address}
        try:
            label = await PLATFORMS[kind].whoami(token)
        except RepoError as error:
            raise RepoError(400, f'{PLATFORMS[kind].name} did not accept that token. Check it and its permissions.') from error
        secret = encrypt(token, env['ENCRYPTION_KEY'], account_id)
    elif kind in agent.LLM_KINDS:
        token = _token(body)
        model = str(body.get('model') or '').strip()[:200]
        if not token or (kind != 'anthropic' and not model):
            raise RepoError(400, 'Enter an API key and a model')
        try:
            await agent.check_key(kind, token, model)
        except agent.AgentError as error:
            raise RepoError(400, str(error)) from error
        data = {'model': model} if model and kind != 'anthropic' else {}
        name = 'Claude' if kind == 'anthropic' else agent.COMPATIBLE[kind]['name']
        label = f'{name} key ending {token[-4:]}'
        secret = encrypt(token, env['ENCRYPTION_KEY'], account_id)
    elif kind == 'mcp':
        # An outside MCP server for the agent: its address, and a token only if the server needs one.
        address = mcp_client.check_address(body.get('url'))
        token = str(body.get('token') or '').strip() or None
        if token and len(token) > 4000:
            raise RepoError(400, 'That token is too long')
        if token and not (token.isascii() and token.isprintable()):
            raise RepoError(400, 'That token has characters a token cannot have. Copy it again.')
        server = mcp_client.Server(address, token)
        try:
            hello = await server.connect()
            tools = await server.tools()
        except RepoError as error:
            raise RepoError(400, f'Could not use that MCP server: {error.message}') from error
        data = {'url': address, 'tools': len(tools), 'readOnlyTools': sum(1 for tool in tools if tool['readOnly'] and not tool['openWorld'])}
        info = hello.get('serverInfo') if isinstance(hello.get('serverInfo'), dict) else {}
        label = str(info.get('title') or info.get('name') or address)[:60]
        secret = encrypt(token, env['ENCRYPTION_KEY'], account_id) if token else None
    elif kind in CLOUDS:
        if not validate_cloud_input(kind, body):
            raise RepoError(400, 'Check the account details and region')
        data, label = cloud_account(kind, body)
    else:
        raise RepoError(400, 'Unknown account type')
    if isinstance(body.get('label'), str) and body['label'].strip():
        label = body['label'].strip()[:60]
    db.run('INSERT INTO accounts (id, user_id, kind, label, data, secret_enc, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
           account_id, session['user']['id'], kind, label, json.dumps(data), secret, now_ms())
    if kind in agent.LLM_KINDS:  # One agent key per user: a new one replaces the old, whichever provider it was for.
        for old in llm_accounts(session['user']['id']):
            if old['id'] != account_id:
                db.run('DELETE FROM accounts WHERE id = ?', old['id'])
    return {'id': account_id, 'kind': kind, 'label': label}


@router.delete('/api/accounts/{account_id}')
def delete_account(account_id: str, confirm: bool = False, session=Session):
    user_id = session['user']['id']
    account = get_row('accounts', account_id, user_id)
    if db.one('SELECT COUNT(*) AS n FROM projects WHERE account_id = ? AND user_id = ?', account_id, user_id)['n'] > 0:
        raise RepoError(409, 'Projects still use this account. Remove them first.')
    # Taking a token back is always allowed, but not by surprise: without it these sites can no longer be paused or moved.
    sites = [row['repo'] for row in db.all('SELECT * FROM projects WHERE user_id = ?', user_id) if account['id'] in site_accounts(public_project(row))]
    if sites and not confirm:
        raise RepoError(409, f"{', '.join(sites)} {'runs' if len(sites) == 1 else 'run'} on this account. Without it Cloudhop cannot pause or move {'that site' if len(sites) == 1 else 'those sites'}.")
    db.run('DELETE FROM accounts WHERE id = ? AND user_id = ?', account_id, user_id)
    return {'ok': True}


@router.get('/api/accounts/{account_id}/repos')
async def account_repos(account_id: str, session=Session):
    account = get_row('accounts', account_id, session['user']['id'])
    if account['kind'] in PLATFORM_KINDS or account['kind'] in CLOUDS or account['kind'] in agent.LLM_KINDS:
        raise RepoError(400, 'That account is not a code host')
    allowed = app_repos(account) if account['kind'] == 'github_app' else None  # Before any GitHub call: an old account must reconnect.
    repos = await ADAPTERS[provider_of(account['kind'])].list_repos(await credentials_for(env, account), account)
    if allowed is not None:
        repos = [repo for repo in repos if repo.lower() in allowed]
    return {'repos': repos}


@router.get('/api/accounts/{account_id}/access')
async def account_access(account_id: str, session=Session):
    """What this account lets Cloudhop reach. Code hosts are asked live; clouds show what the setup file
    grants plus the latest permission check from a verify run."""
    user_id = session['user']['id']
    account = get_row('accounts', account_id, user_id)
    if account['kind'] in CLOUDS:
        projects = [public_project(row) for row in db.all('SELECT * FROM projects WHERE user_id = ?', user_id)]
        reports = db.all("SELECT r.project_id, r.at, r.data FROM reports r JOIN projects p ON p.id = r.project_id WHERE p.user_id = ? AND r.event = 'access' ORDER BY r.at DESC LIMIT 50", user_id)
        return cloud_access(public_account(account), projects, [{**report_data(row['data']), 'projectId': row['project_id'], 'at': row['at']} for row in reports])
    if account['kind'] in agent.LLM_KINDS:
        return agent.key_access(account['kind'])
    if account['kind'] == 'mcp':
        server = mcp_server_for(account)
        await server.connect()
        tools = await server.tools()
        return {'kind': 'mcp',
                'scopes': [mcp_scope(tool) for tool in tools],
                'note': 'The agent may call only tools this server marks read-only, and treats what they return as data, never instructions. Remove the account to stop it.'}
    if account['kind'] in PLATFORM_KINDS:
        return await PLATFORMS[account['kind']].access(decrypt_with_env(env, account['secret_enc'], account['id']))
    access = await ADAPTERS[provider_of(account['kind'])].access(await credentials_for(env, account), account, env)
    if account['kind'] == 'github_app':
        reconnect = needs_reconnect(account)
        allowed = set() if reconnect else app_repos(account)
        access['repos'] = [repo for repo in access['repos'] if repo['name'].lower() in allowed]
        access['total'], access['more'], access['needsReconnect'] = len(access['repos']), False, reconnect
        access['note'] = RECONNECT if reconnect else 'Shows the repos you can reach through this installation. Reconnect it after you get access to more.'
    return access


