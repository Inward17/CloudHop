"""Activity logs, operator logs and platform status."""

import json
import re

from fastapi import APIRouter, Request

from .. import db, oplog, status
from ..errors import RepoError
from ..store import report_data
from ..timeutil import now_ms
from ..jobs import JOBS, jobs_state
from ..web import DAY, Operator, Session, get_row

router = APIRouter()

# Logs: one timeline per project (or across all of them) from Cloudhop's own records.

LOG_LEVEL = {
    'switch_failed': 'error', 'run_failed': 'error', 'destroyed': 'warn', 'paused': 'warn', 'report_token_rotated': 'warn',
    'deployed': 'ok', 'switched': 'ok', 'rolled_back': 'ok', 'moved': 'ok', 'verified': 'ok',
}
LOG_SOURCE = {
    'requested': 'you', 'move_started': 'you', 'move_stopped': 'you', 'paused': 'you', 'report_token_rotated': 'you', 'hosting_found': 'you',
    'move_step': 'agent', 'moved': 'agent', 'agent_read': 'agent',
}


# Each failed check with the check before it and the one after it. That is enough for uptime_log to see every change,
# without reading the week of good checks in between. CROSS JOIN makes SQLite start from these few: sorted by time, it
# would otherwise walk every project's checks.
_BESIDE = '(SELECT n.rowid FROM checks n WHERE n.project_id = d.project_id AND (n.at, n.rowid) {} (d.at, d.rowid) ORDER BY n.at {way}, n.rowid {way} LIMIT 1)'
AROUND_OUTAGES = f"""WITH d AS MATERIALIZED (SELECT rowid, project_id, at FROM checks WHERE project_id = ? AND ok = 0),
  near (id) AS (SELECT rowid FROM d UNION SELECT {_BESIDE.format('<', way='DESC')} FROM d UNION SELECT {_BESIDE.format('>', way='ASC')} FROM d)
  SELECT c.rowid AS id, c.at, c.ok, c.status, c.ms FROM near CROSS JOIN checks c ON c.rowid = near.id ORDER BY c.at, c.rowid"""
MANY_FAILED = 200  # With more failed checks than this, looking up each one's neighbours is slower than reading them all.


def outage_checks(project_id):
    """The checks uptime_log needs to find every outage of a project."""
    if db.one('SELECT COUNT(*) AS n FROM checks WHERE project_id = ? AND ok = 0', project_id)['n'] > MANY_FAILED:
        return db.all('SELECT rowid AS id, at, ok, status, ms FROM checks WHERE project_id = ? ORDER BY at, rowid', project_id)
    return db.all(AROUND_OUTAGES, project_id)


def uptime_log(checks, repo, project_id):
    """Turns raw uptime checks into "went down" and "back up" lines, one per change."""
    lines, previous = [], None
    for check in checks:
        up = bool(check['ok'])
        if previous is not None and up != previous:
            lines.append({'at': check['at'], 'level': 'ok' if up else 'error', 'source': 'uptime', 'event': 'site_up' if up else 'site_down',
                          'projectId': project_id, 'repo': repo, 'data': {'status': check['status'], 'ms': check['ms']}, 'key': (check['at'], 'c', check['id'])})
        previous = up
    return lines


def report_entry(row):
    data = report_data(row['data'])
    level = LOG_LEVEL.get(row['event'], 'info')
    if row['event'] == 'move_step':
        level = {'failed': 'error', 'waiting': 'warn', 'done': 'ok'}.get(str(data.get('status')), 'info')
    return {'at': row['at'], 'level': level, 'source': LOG_SOURCE.get(row['event'], 'pipeline'), 'event': row['event'], 'projectId': row['project_id'],
            'repo': row['repo'], 'data': data, 'key': (row['at'], 'r', row['id'])}


def parse_cursor(text):
    """`at.kind.id` from a previous page, so entries that share a timestamp are never skipped. A bare time still works."""
    if not text:
        return None
    # At most 18 digits per number, which always fits a SQLite integer.
    if not re.fullmatch(r'-?[0-9]{1,18}(\.[cr]\.-?[0-9]{1,18})?', str(text)):
        raise RepoError(400, 'Unknown page cursor')
    parts = str(text).split('.')
    if len(parts) == 1:
        return (int(parts[0]), '', 0)
    at, kind, row_id = parts
    return (int(at), kind, int(row_id))


LOG_BATCH = 500
LOG_SCAN_LIMIT = 50_000  # ponytail: a filter that matches almost nothing stops after this many rows and returns a cursor to continue.


@router.get('/api/logs')
def logs(request: Request, session=Session):
    """Newest first. project= narrows to one project; before= pages back; level= and source= filter."""
    user_id = session['user']['id']
    query = request.query_params
    project_id = query.get('project')
    if project_id:
        get_row('projects', project_id, user_id)
    try:
        limit = min(max(int(query.get('limit') or 100), 1), 500)
    except ValueError as error:
        raise RepoError(400, 'limit is a number') from error
    cursor = parse_cursor(query.get('before'))
    level, source = query.get('level'), query.get('source')
    wanted = lambda entry: (not level or entry['level'] == level) and (not source or entry['source'] == source)  # noqa: E731
    scope = 'p.user_id = ?' + (' AND p.id = ?' if project_id else '')
    args = [user_id] + ([project_id] if project_id else [])

    # Uptime lines come from at most a week of checks (older ones are deleted), so they are worked out in full.
    entries = []
    if not source or source == 'uptime':
        for project in db.all(f'SELECT id, repo FROM projects p WHERE {scope}', *args):
            checks = outage_checks(project['id'])
            entries += [line for line in uptime_log(checks, project['repo'], project['id']) if wanted(line) and (not cursor or line['key'] < cursor)]

    # Reports are read newest first in batches, filtered as they come, until there are enough for this page.
    # Any matching report past the first limit + 1 cannot be on this page, so reading can stop there.
    matched, scanned, more_unread = 0, 0, False
    batch = LOG_BATCH if level or source else limit + 1  # Without a filter every row counts, so read only this page.
    position = cursor
    while matched <= limit:
        if position and position[1] == 'r':
            after, after_args = '(r.at < ? OR (r.at = ? AND r.id < ?))', [position[0], position[0], position[2]]
        elif position:
            after, after_args = 'r.at < ?', [position[0]]
        else:
            after, after_args = '1', []
        rows = db.all(f'SELECT r.id, r.at, r.event, r.data, p.id AS project_id, p.repo FROM reports r JOIN projects p ON p.id = r.project_id '
                      f"WHERE {scope} AND r.event NOT IN ('outage', 'recovered') AND {after} "  # The uptime lines above already tell this.
                      f'ORDER BY r.at DESC, r.id DESC LIMIT ?', *args, *after_args, batch)
        for row in rows:
            entry = report_entry(row)
            if wanted(entry):
                entries.append(entry)
                matched += 1
        scanned += len(rows)
        if len(rows) < batch:
            break
        position = (rows[-1]['at'], 'r', rows[-1]['id'])
        if scanned >= LOG_SCAN_LIMIT:
            more_unread = True
            break

    if more_unread:
        # Reading stopped at `position`; reports older than it are unread. An uptime line older than that boundary could
        # be newer than one of those reports, so it waits for a later page, which continues from the boundary.
        entries = [entry for entry in entries if entry['key'] >= position]  # The boundary report itself was read, so it stays.
    entries.sort(key=lambda entry: entry['key'], reverse=True)
    page = entries[:limit]
    if len(entries) > limit or (more_unread and page):
        next_cursor = '.'.join(str(part) for part in page[-1]['key'])
    elif more_unread:
        next_cursor = '.'.join(str(part) for part in position)
    else:
        next_cursor = None
    for entry in page:
        entry.pop('key')
    return {'entries': page, 'next': next_cursor}


# Platform status and the operator log.

def used_platforms(user_id):
    """Status keys of the platforms this user's projects and accounts depend on."""
    names = set()
    for row in db.all('SELECT provider, active, previous, clouds, hosting FROM projects WHERE user_id = ?', user_id):
        names |= {row['provider'], row['active'], row['previous'], *json.loads(row['clouds'] or '{}'), json.loads(row['hosting'] or '{}').get('platform')}
    names |= {row['kind'] for row in db.all('SELECT kind FROM accounts WHERE user_id = ?', user_id)}
    return sorted({status.status_key(name) for name in names if name} - {None})


@router.get('/api/status/platforms')
async def platform_status(session=Session):
    checked_at, platforms = await status.platform_statuses()
    return {'checkedAt': checked_at, 'platforms': platforms, 'used': used_platforms(session['user']['id'])}


@router.get('/api/ops/logs')
def ops_logs(request: Request, _session=Operator):
    kind = request.query_params.get('kind') or None
    if kind and kind not in oplog.KINDS:
        raise RepoError(400, 'Unknown kind')
    before = request.query_params.get('before') or ''
    limit = request.query_params.get('limit') or '100'
    if not re.fullmatch(r'[0-9]{0,18}', before) or not re.fullmatch(r'[0-9]{1,18}', limit):
        raise RepoError(400, 'Bad cursor')
    entries = oplog.entries(kind, int(before) if before else None, max(1, min(int(limit), 200)))
    return {'entries': entries, 'counts24h': oplog.counts(now_ms() - DAY), 'health': {'backgroundJobs': jobs_state(), 'lastJobRunAt': JOBS['lastRun']},
            'limits': {'rows': oplog.MAX_ROWS, 'days': oplog.RETENTION_DAYS, 'slowMs': oplog.SLOW_MS}}


