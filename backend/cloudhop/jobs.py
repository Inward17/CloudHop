"""The 5-minute background job: uptime checks, the daily cost report and cleanup."""

import asyncio
import json
from datetime import datetime, timezone


from . import db, oplog
from .store import random_token
from .timeutil import now_ms
from .web import CLOUDS, DAY, REPORT_DAYS, RESERVE_MS, check_site, env, forget_runs, log, project_access

DAILY_REPORT_HOUR = 6
REPORT_WAIT_MS = 2 * 3600 * 1000  # How long a daily refresh may take before it is asked for again.


# A pipeline run stops after 90 minutes, but the code host counts from when it was made, so that includes the time it
# waited for a reviewer. One older than a day that never finished is stuck.
RUN_BLOCKS_MS = 24 * 3600 * 1000


def blocks_report(run, now):
    if run['status'] != 'in_progress':
        return run['status'] != 'completed'  # One that waits for a reviewer or a machine can still start, so do not add another.
    try:
        return now - datetime.fromisoformat(run['startedAt']).timestamp() * 1000 < RUN_BLOCKS_MS
    except (KeyError, TypeError, ValueError):  # No start time to judge by.
        return True


async def daily_report(row, when):
    """The daily data refresh, from DAILY_REPORT_HOUR (UTC) on: any later tick that day catches up if one was missed.
    Like an action the user approves, it waits while another run is going and reserves its slot, so it never races one."""
    day_start = int(when.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    now = int(when.timestamp() * 1000)
    # A request the pipeline never answered (a restart before dispatch, a run that died) is given up after a while,
    # so a later tick that day asks again instead of counting it as done.
    db.run("UPDATE runs SET status = 'failed' WHERE project_id = ? AND action = 'report' AND status = 'requested' AND at < ?", row['id'], now - REPORT_WAIT_MS)
    if db.one("SELECT 1 FROM runs WHERE project_id = ? AND action = 'report' AND at >= ? AND status IN ('requested', 'reported')", row['id'], day_start):
        return
    adapter, cred, info = await project_access(row)
    if any(blocks_report(run, now) for run in await adapter.runs(cred, row['repo'])):
        return  # The next tick tries again.
    request_id = random_token()[:32]
    started = now_ms()
    if not db.run("""INSERT INTO runs (id, project_id, action, cloud, source, requested_by, at, status)
                     SELECT ?, ?, 'report', ?, '', 'cloudhop', ?, 'requested' WHERE NOT EXISTS (SELECT 1 FROM runs WHERE project_id = ? AND at > ? AND status != 'failed')""",
                  request_id, row['id'], row['active'], started, row['id'], started - RESERVE_MS):
        return
    try:
        await adapter.trigger(cred, row['repo'], info, {'action': 'report', 'cloud': row['active'], 'source': '', 'request': request_id})
    except Exception:
        db.run("UPDATE runs SET status = 'failed' WHERE id = ?", request_id)
        raise
    finally:
        forget_runs(row)


# How many uptime checks and daily report requests the background job runs at once, so thousands of projects do not
# open thousands of connections together. They have separate limits, so slow report calls never hold up uptime checks.
# Capacity: a check that gets no answer takes about 10 s (longer if it follows redirects), so 20 at a time is about 120
# unreachable sites a minute, or 600 per 5-minute run. A run that takes longer delays the next one; /api/health shows
# "late" after two missed runs. Reachable sites answer in well under a second, so the real limit is much higher.
CHECK_CONCURRENCY = 20
REPORT_CONCURRENCY = 5
PRUNE_ROWS = 500


async def prune(table, before):
    """Deletes old rows a few at a time and lets requests in between: 400,000 at once would hold every page for seconds."""
    while db.run(f'DELETE FROM {table} WHERE rowid IN (SELECT rowid FROM {table} WHERE at < ? LIMIT {PRUNE_ROWS})', before) == PRUNE_ROWS:
        await asyncio.sleep(0)


async def scheduled(when_ms=None):
    when = datetime.fromtimestamp((when_ms or now_ms()) / 1000, tz=timezone.utc)
    check_slots = asyncio.Semaphore(CHECK_CONCURRENCY)
    report_slots = asyncio.Semaphore(REPORT_CONCURRENCY)

    async def one(row):
        async with check_slots:
            await check_site(row)
        # Once a day, ask the user's pipeline for cost and server data. Platform sites have no pipeline.
        if row['active'] in CLOUDS and (row.get('kind') or 'cloud') == 'cloud' and when.hour >= DAILY_REPORT_HOUR:
            async with report_slots:
                await daily_report(row, when)

    results = await asyncio.gather(*(one(row) for row in db.all('SELECT * FROM projects WHERE url IS NOT NULL')), return_exceptions=True)
    for result in results:
        if isinstance(result, Exception):
            log.warning('scheduled job: %s', result)
    await prune('checks', now_ms() - 7 * DAY)
    await prune('reports', now_ms() - REPORT_DAYS * DAY)
    db.run('DELETE FROM sessions WHERE expires_at < ?', now_ms())
    oplog.prune(now_ms())


# For the health check: when this process started and when the background job last finished without an error.
JOBS = {'started': now_ms(), 'lastRun': None, 'task': None}
JOB_LATE_MS = 11 * 60 * 1000  # Two missed 5-minute runs, plus a minute's grace.


async def scheduler():
    while True:
        await asyncio.sleep(300 - (now_ms() / 1000) % 300)  # On the next 5-minute mark, like a cron.
        try:
            await scheduled()
            JOBS['lastRun'] = now_ms()
        except Exception:
            log.exception('scheduled job failed')


def jobs_state():
    if env.get('CLOUDHOP_SCHEDULER') == 'off':
        return 'off'
    if JOBS['task'] is None or JOBS['task'].done():
        return 'stopped'
    if now_ms() - (JOBS['lastRun'] or JOBS['started']) > JOB_LATE_MS:
        return 'late'
    return 'ok' if JOBS['lastRun'] else 'starting'


def interrupted_moves():
    """A restart stops a move mid-step. Mark it failed, so the user sees it and can continue.

    Assumes one server process (the Dockerfile's default): a second worker starting would mark the first one's running
    moves failed. lifespan warns when WEB_CONCURRENCY asks for more."""
    for move in db.all("SELECT id, state FROM moves WHERE status = 'running'"):
        state = json.loads(move['state'])
        for step in (state.get('steps') or {}).values():
            if step.get('status') == 'running':
                step.update(status='failed', detail='Cloudhop restarted during this step. Check the platform, then continue.')
        db.run("UPDATE moves SET status = 'failed', state = ? WHERE id = ?", json.dumps(state), move['id'])


