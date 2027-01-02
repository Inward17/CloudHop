"""Cloudhop API: FastAPI on one server, with SQLite and a 5-minute background job for uptime checks.

Run locally: uvicorn cloudhop.main:app --port 8787 (from backend/). Settings come from the
environment, or from backend/.env for local use. See docs/setup.md.
"""

import asyncio
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from . import db, oplog
from .errors import RepoError
from .store import key_bytes
from .timeutil import now_ms
from .jobs import JOBS, interrupted_moves, jobs_state, scheduler
from .web import BACKEND_DIR, env, log
from .routes import accounts, logs, mcp, moves, projects, signin


@asynccontextmanager
async def lifespan(_app):
    db.conn()
    if int(os.environ.get('WEB_CONCURRENCY') or 1) > 1:
        log.warning("Cloudhop runs as one process: with WEB_CONCURRENCY > 1, workers mark each other's moves failed and keep separate limits.")
    interrupted_moves()
    oplog.prune(now_ms())  # Expired operator log entries go at startup too, not only in the optional background job.
    task = None if env.get('CLOUDHOP_SCHEDULER') == 'off' else asyncio.create_task(scheduler())
    JOBS.update(started=now_ms(), task=task)
    yield
    if task:
        task.cancel()


# API docs only for local use: on an https site they would map every route for anyone.
LOCAL = not str(env.get('PUBLIC_URL') or '').startswith('https://')
app = FastAPI(title='Cloudhop API', lifespan=lifespan, docs_url='/api/docs' if LOCAL else None, openapi_url='/api/openapi.json' if LOCAL else None, redoc_url=None)
MAX_BODY = 1_000_000
MAX_REPORT_BODY = 64_000


@app.exception_handler(RepoError)
async def repo_error(_request, error):
    return JSONResponse({'error': error.message}, status_code=error.status)


@app.exception_handler(HTTPException)
async def http_error(_request, error):
    return JSONResponse({'error': 'Not found' if error.status_code == 404 else str(error.detail)}, status_code=error.status_code)


@app.exception_handler(RequestValidationError)
async def validation_error(_request, _error):
    return JSONResponse({'error': 'Bad request'}, status_code=400)


@app.exception_handler(Exception)
async def unexpected(_request, error):
    log.exception('unexpected error', exc_info=error)
    return JSONResponse({'error': 'Something went wrong'}, status_code=500)


@app.middleware('http')
async def settings_check(request, call_next):
    if request.url.path.startswith('/api/'):
        if not (env.get('ENCRYPTION_KEY') and env.get('PUBLIC_URL')):
            return JSONResponse({'error': 'Server is missing ENCRYPTION_KEY or PUBLIC_URL. See docs/setup.md.'}, status_code=500)
        if key_bytes(env['ENCRYPTION_KEY']) < 32:
            return JSONResponse({'error': 'ENCRYPTION_KEY must be 32 random bytes written as hex or base64, for example: openssl rand -hex 32. '
                                          'To replace an older key, move it to ENCRYPTION_KEY_PREVIOUS. See docs/setup.md.'}, status_code=500)
        # Bodies are read whole, so their size is capped before reading. The pipeline's report is small.
        limit = MAX_REPORT_BODY if request.url.path == '/api/report' else MAX_BODY
        length = request.headers.get('content-length')
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            if length is None and request.headers.get('transfer-encoding'):
                return JSONResponse({'error': 'Send a Content-Length header'}, status_code=411)
            if length is not None and (not length.isdigit() or int(length) > limit):
                return JSONResponse({'error': 'Request too large'}, status_code=413)
    return await call_next(request)


@app.middleware('http')
async def watch_requests(request, call_next):
    """Failed (5xx) and slow API requests go to the operator log. The path is kept, never the query string."""
    if not request.url.path.startswith('/api/'):
        return await call_next(request)
    route = f'{request.method} {request.url.path}'
    oplog.current_route.set(route)
    started = time.monotonic()
    try:
        response = await call_next(request)
    except Exception:
        oplog.record('request_failed', 'Unhandled error', route=route, status=500, ms=round((time.monotonic() - started) * 1000))
        raise
    ms = round((time.monotonic() - started) * 1000)
    if response.status_code >= 500:
        oplog.record('request_failed', f'Answered {response.status_code}', route=route, status=response.status_code, ms=ms)
    elif ms > oplog.SLOW_MS:
        oplog.record('slow_request', f'Took {ms} ms', route=route, status=response.status_code, ms=ms)
    return response


@app.get('/api/health/container')
def container_health():
    """For Docker's own check, which may restart the container: as /api/health, but a background job that is only late
    counts as working. A restart would not make it faster, and would stop moves in progress."""
    return health(fine=('ok', 'starting', 'off', 'late'))


def health(fine):
    try:
        database = 'ok' if db.one('SELECT 1 AS ok')['ok'] == 1 else 'failing'
    except Exception:
        log.exception('health check: database')
        database = 'failing'
    jobs = jobs_state()
    ok = database == 'ok' and jobs in fine
    return JSONResponse({'ok': ok, 'checks': {'process': 'ok', 'database': database, 'backgroundJobs': jobs}, 'lastJobRunAt': JOBS['lastRun']},
                        status_code=200 if ok else 503)


@app.get('/api/health')
def public_health():
    """For load balancers and uptime monitors: 200 when the process, its database and its background job work, else 503.
    Public, so it says nothing beyond those three answers."""
    return health(fine=('ok', 'starting', 'off'))


for _routes in (signin, accounts, projects, moves, logs, mcp):
    app.include_router(_routes.router)


@app.api_route('/api/{rest:path}', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'])
def api_not_found(rest: str):
    return JSONResponse({'error': 'Not found'}, status_code=404)


# The website, from the same address, so sign-in cookies stay first-party. Security headers come
# from frontend/public/_headers, the same file a static host would use.

FRONTEND_DIR = Path(env.get('FRONTEND_DIR') or BACKEND_DIR.parent / 'frontend' / 'public')


def _security_headers():
    path = FRONTEND_DIR / '_headers'
    if not path.exists():
        return {}
    pairs = (line.strip().partition(':') for line in path.read_text(encoding='utf-8').splitlines() if line.startswith((' ', '\t')) and ':' in line)
    return {name.strip(): value.strip() for name, _sep, value in pairs}


SECURITY_HEADERS = _security_headers()


@app.middleware('http')
async def security_headers(request, call_next):
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        if name == 'Strict-Transport-Security' and not str(env.get('PUBLIC_URL', '')).startswith('https://'):
            continue
        response.headers.setdefault(name, value)
    if request.url.path.startswith('/api/'):
        # API answers hold private data and secrets shown once (new tokens): no browser, proxy or CDN may keep them.
        response.headers.setdefault('Cache-Control', 'no-store')
    return response


if FRONTEND_DIR.is_dir():
    app.mount('/', StaticFiles(directory=FRONTEND_DIR, html=True), name='frontend')

