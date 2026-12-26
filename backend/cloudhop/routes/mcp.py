"""The MCP endpoint: Cloudhop tools for MCP clients, scoped to the signed-in user."""

from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from .. import agent, db, mcp_server
from ..auth import _origin as auth_origin, user_allowed
from ..errors import RepoError
from .. import hosting
from ..intent import proposal_for
from ..store import public_project, sha256, strict_json, uptime_summary
from ..timeutil import now_ms
from .logs import report_entry
from .moves import make_move_plan, move_summary
from .projects import billed_servers
from .signin import MCP_TOKEN_PREFIX
from ..web import DAY, env, get_row

router = APIRouter()

def dashboard_link(path):
    return f"{env['PUBLIC_URL']}/#/{path}"


def mcp_project(user, project_id):
    return get_row('projects', project_id, user['id'])


async def tool_list_projects(user):
    rows = db.all('SELECT * FROM projects WHERE user_id = ? ORDER BY created_at DESC', user['id'])
    return {'projects': [{'id': row['id'], 'repo': row['repo'], 'kind': row.get('kind') or 'cloud', 'runsOn': row['active'], 'previous': row['previous'],
                          'url': row['url'], 'installed': bool(row['pr_url']), 'link': dashboard_link(f"p/{row['id']}")} for row in rows]}


async def tool_get_project(user, project_id):
    row = mcp_project(user, project_id)
    checks = db.all('SELECT at, ok, status, ms FROM checks WHERE project_id = ? AND at > ? ORDER BY at', row['id'], now_ms() - DAY)
    move = db.one('SELECT * FROM moves WHERE project_id = ? ORDER BY created_at DESC LIMIT 1', row['id'])
    project = public_project(row)
    current = (project['hosting'] or {}).get('current') or {}
    return {
        'id': project['id'], 'repo': project['repo'], 'kind': project['kind'], 'runsOn': project['active'], 'previous': project['previous'],
        'url': project['url'], 'connectedClouds': sorted(project['clouds']), 'installPullRequest': project['prUrl'],
        # Names only: values of settings and secrets stay in Cloudhop.
        'hosting': {'platform': current.get('platform'), 'url': current.get('url'), 'variables': [item['name'] for item in current.get('variables') or []]} if current else None,
        'uptime24h': uptime_summary(checks), 'latestMove': move_summary(move) if move else None, 'link': dashboard_link(f"p/{row['id']}"),
    }


async def tool_get_activity(user, project_id='', limit='30'):
    """Newest first. The same entries as the dashboard's Logs, without uptime lines."""
    try:
        count = min(max(int(limit), 1), 100)
    except ValueError as error:
        raise RepoError(400, 'limit is a number from 1 to 100') from error
    scope, args = 'p.user_id = ?', [user['id']]
    if project_id:
        scope, args = scope + ' AND p.id = ?', [*args, mcp_project(user, project_id)['id']]
    rows = db.all(f'SELECT r.id, r.at, r.event, r.data, p.id AS project_id, p.repo FROM reports r JOIN projects p ON p.id = r.project_id '
                  f'WHERE {scope} ORDER BY r.at DESC, r.id DESC LIMIT ?', *args, count)
    return {'entries': [{key: value for key, value in report_entry(row).items() if key != 'key'} for row in rows]}


async def tool_propose_action(user, project_id, request):
    """Turns a request into the same proposal the dashboard shows. Nothing runs: the link opens it for approval."""
    row = mcp_project(user, project_id)
    # Same inputs as the dashboard's command route, so the cost estimate counts every billed server.
    proposal = proposal_for(request, {**public_project(row), 'servers': billed_servers(row)})
    if proposal.get('reply'):
        return {'proposed': False, 'reply': proposal['reply']}
    # The link carries the short command this proposal stands for ("switch to gcp"), not the request, which can be long
    # or mention the action anywhere: the dashboard rebuilds exactly this proposal from it.
    command = agent.PHRASES[proposal['action']].format(proposal['cloud'])
    return {'proposed': True, 'summary': proposal['summary'], 'action': proposal['action'], 'cloud': proposal['cloud'], 'warnings': proposal.get('warnings') or [],
            'costChange': proposal.get('costChange'),
            'approve': dashboard_link(f"p/{row['id']}?ask={quote(command)}"),
            'note': 'Not started. The user approves it in the Cloudhop dashboard by opening the approve link.'}


async def tool_plan_move(user, project_id, to, account_id=''):
    """A dry run saved as a plan. Approving it, and every change on a platform, happens in the dashboard."""
    row = mcp_project(user, project_id)
    if (row.get('kind') or 'cloud') != 'platform':
        raise RepoError(400, 'Moves are for hosting platform projects. For a cloud project, use propose_action, like "switch to gcp".')
    move = await make_move_plan(row, user['id'], to, account_id or None)
    plan = move['plan']
    return {'moveId': move['id'], 'status': move['status'], 'to': plan['to'], 'copy': plan['copy'], 'secrets': plan['secrets'],
            'missingSecrets': plan['missingSecrets'], 'warnings': plan['warnings'], 'steps': [step['title'] for step in plan['steps']],
            'approve': dashboard_link(f"p/{row['id']}/hosting"), 'note': 'Planned only. The user reviews and approves it in the Cloudhop dashboard.'}


async def tool_list_accounts(user):
    rows = db.all('SELECT * FROM accounts WHERE user_id = ? ORDER BY created_at', user['id'])
    return {'accounts': [{'id': row['id'], 'kind': row['kind'], 'label': row['label']} for row in rows]}


PROJECT_ID = {'project_id': {'type': 'string', 'description': 'A project id from list_projects.'}}
MCP_TOOLS = {tool.name: tool for tool in [
    mcp_server.Tool('list_projects', "The user's Cloudhop projects: repo, where each runs, its address and dashboard link.", {}, [], tool_list_projects),
    mcp_server.Tool('get_project', 'One project in detail: where it runs, connected clouds, hosting, 24-hour uptime and the latest move.', PROJECT_ID, ['project_id'], tool_get_project),
    mcp_server.Tool('get_activity', 'Recent activity, newest first: approvals, deploys, switches, move steps and errors. Leave project_id empty for every project.',
                    {**PROJECT_ID, 'limit': {'type': 'string', 'description': 'How many entries, 1 to 100. Default 30.'}}, [], tool_get_activity),
    mcp_server.Tool('list_accounts', 'Connected accounts by kind and name (code hosts, clouds, platforms). No credentials.', {}, [], tool_list_accounts),
    mcp_server.Tool('propose_action', 'Propose a deploy, switch, rollback, plan, connection check, cost refresh or removal, described in plain words '
                    '(like "deploy to aws" or "switch to gcp"). Returns what it would do and a link where the user approves it. Never runs it.',
                    {**PROJECT_ID, 'request': {'type': 'string', 'description': 'What to do, in plain words.'}}, ['project_id', 'request'], tool_propose_action),
    mcp_server.Tool('plan_move', 'Plan moving a hosting platform project to another platform (dry run). Returns the plan and a link where the user approves it.',
                    {**PROJECT_ID, 'to': {'type': 'string', 'enum': sorted(key for key, value in hosting.PLATFORM_TARGETS.items() if value['move_to'])},
                     'account_id': {'type': 'string', 'description': 'The target platform account id from list_accounts. Not needed for github_pages.'}},
                    ['project_id', 'to'], tool_plan_move, read_only=False),
]}


@router.post('/api/mcp')
async def mcp_endpoint(request: Request):
    """Streamable HTTP MCP endpoint. Bearer token only: cookies are ignored, so a web page cannot ride a signed-in session."""
    origin = request.headers.get('origin')
    if origin and origin != auth_origin(env['PUBLIC_URL']):
        # The MCP spec asks servers to refuse other origins, against DNS rebinding from a browser.
        return JSONResponse({'error': 'Origin not allowed'}, status_code=403)
    token = request.headers.get('authorization', '').removeprefix('Bearer ').strip()
    row = db.one('SELECT * FROM mcp_tokens WHERE token_hash = ?', sha256(token)) if token.startswith(MCP_TOKEN_PREFIX) else None
    user = db.one('SELECT * FROM users WHERE id = ?', row['user_id']) if row else None
    if not user or not user_allowed(env, user):
        return JSONResponse({'error': 'Unauthorized. Create an MCP token in Cloudhop, under Profile.'}, status_code=401,
                            headers={'WWW-Authenticate': 'Bearer realm="cloudhop"'})
    db.run('UPDATE mcp_tokens SET last_used_at = ? WHERE id = ?', now_ms(), row['id'])
    try:
        message = strict_json(await request.body())
    except ValueError:
        return JSONResponse(mcp_server._error(None, -32700, 'Parse error'), status_code=400)
    answer = await mcp_server.handle(message, MCP_TOOLS, user)
    return JSONResponse(answer) if answer else Response(status_code=202)


@router.api_route('/api/mcp', methods=['GET', 'DELETE'])
def mcp_no_stream():
    # No server-sent event stream and no sessions to end (see mcp_server).
    return Response(status_code=405, headers={'Allow': 'POST'})


