"""Operator log: problems in Cloudhop itself, for the people who run it. Failed and slow requests, exceptions,
warnings from the background job, and errors from the platforms Cloudhop calls.

Everything is redacted before it is stored, and the table keeps only the newest MAX_ROWS rows and RETENTION_DAYS days.
"""
import contextvars
import json
import logging
import os
import re
import traceback

from . import db
from .timeutil import now_ms

MAX_ROWS = 5000
RETENTION_DAYS = 14
SLOW_MS = 3000
KINDS = ('request_failed', 'slow_request', 'exception', 'provider_error', 'warning')
# The request being served, so a log line written deep inside it says which route it came from.
current_route = contextvars.ContextVar('current_route', default=None)

# Name parts are capped at 64 characters, and name=value matches start only at a word start: together they keep a
# long unbroken word (a minified file, a long run of "token") linear instead of taking seconds.
SECRET_NAME = r'[\w-]{0,64}(?:token|secret|password|passwd|pwd|api[_-]?key|private[_-]?key|access[_-]?key|authorization|cookie|session|credential|signature)[\w-]{0,64}'
PATTERNS = [
    # PEM blocks: private keys, certificates.
    (re.compile(r'-----BEGIN [A-Z ]+-----[\s\S]*?(?:-----END [A-Z ]+-----|$)'), '[redacted key]'),
    # Bearer and Basic credentials, wherever they appear.
    (re.compile(r'\b(Bearer|Basic)\s+[\w\-.~+/=]{8,}', re.I), r'\1 [redacted]'),
    # name=value and "name": "value" where the name sounds secret. A quoted value goes whole, spaces and all, up to its
    # closing quote or the end of the line; the same for JSON inside a string, where the quotes are escaped.
    (re.compile(rf'((?<![\w-]){SECRET_NAME}(?:\\*["\'])?\s*[:=]\s*)"(?:[^"\\\n]|\\[^\n])+"?', re.I), r'\1"[redacted]"'),
    (re.compile(rf"((?<![\w-]){SECRET_NAME}(?:\\*[\"'])?\s*[:=]\s*)'(?:[^'\\\n]|\\[^\n])+'?", re.I), r"\1'[redacted]'"),
    (re.compile(rf'((?<![\w-]){SECRET_NAME}(?:\\*["\'])?\s*[:=]\s*\\+["\'])[^"\'\\\n]+', re.I), r'\1[redacted]'),
    # Unquoted: up to a space, a quote, & or }. A comma or semicolon ends it only when nothing follows directly.
    (re.compile(rf'((?<![\w-]){SECRET_NAME}["\']?\s*[:=]\s*)(?!\[redacted)[^\s"\',;&}}\\][^\s"\',;&}}]*(?:[,;]+[^\s"\',;&}}]+)*', re.I), r'\1[redacted]'),
    # Environment-style assignments: DATABASE_URL=..., API_KEY=...
    (re.compile(r'\b([A-Z][A-Z0-9_]{2,})=(?!\[redacted)\S+'), r'\1=[redacted]'),
    # Passwords inside URLs: scheme://user:password@host. Starts only at a word start, so long words stay linear.
    (re.compile(r'((?<!\w)\w+://[^\s/:@]+:)[^\s/@]+@'), r'\1[redacted]@'),
    # Well-known token shapes.
    (re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|glpat-[\w-]{20,}|xox[abprs]-[\w-]{10,}|sk-[\w-]{16,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,})'), '[redacted]'),
    # JSON web tokens.
    (re.compile(r'\beyJ[\w-]+\.[\w-]+\.[\w-]+'), '[redacted]'),
    # Anything else long and random-looking: letters mixed with digits, 32 or more, no slashes or dashes (paths and ids stay readable).
    (re.compile(r'\b(?=[\w+]*\d)(?=[\w+]*[A-Za-z])[A-Za-z0-9+_]{32,}={0,2}'), '[redacted]'),
]
SECRET_ENV = re.compile(r'KEY|TOKEN|SECRET|PASSWORD|PRIVATE|CREDENTIAL|DSN|DATABASE_URL', re.I)


def redact(text, limit=2000):
    text = str(text)
    # The server's own secret settings, by value, in case one turns up without a telltale name next to it.
    for name, value in os.environ.items():
        if SECRET_ENV.search(name) and len(value) >= 6:
            text = text.replace(value, '[redacted]')
    for pattern, replacement in PATTERNS:
        text = pattern.sub(replacement, text)
    return text[:limit] if limit else text


def record(kind, message, route=None, **detail):
    """Stores one entry. Never raises: losing a log line must not break the request that wrote it."""
    try:
        route = route or current_route.get()
        clean = {key: redact(value) if isinstance(value, str) else value for key, value in detail.items() if value is not None}
        with db.locked():
            row_id = db.conn().execute('INSERT INTO ops_log (at, kind, route, message, detail) VALUES (?, ?, ?, ?, ?)',
                                       (now_ms(), kind, redact(route) if route else None, redact(message), json.dumps(clean))).lastrowid
            # Bounded by size and age on every write, so the limits hold even with the background job turned off
            # (CLOUDHOP_SCHEDULER=off). At most MAX_ROWS rows, so the age delete stays cheap.
            db.conn().execute('DELETE FROM ops_log WHERE id <= ? OR at < ?', (row_id - MAX_ROWS, cutoff(now_ms())))
    except Exception:  # noqa: BLE001 - see docstring
        pass


def cutoff(now):
    return now - RETENTION_DAYS * 24 * 3600 * 1000


def prune(now):
    db.run('DELETE FROM ops_log WHERE at < ?', cutoff(now))


def entries(kind=None, before=None, limit=100):
    prune(now_ms())  # Reading deletes expired entries too, so they go even when nothing new is written.
    sql, args = 'SELECT * FROM ops_log WHERE 1 = 1', []
    if kind:
        sql, args = sql + ' AND kind = ?', [*args, kind]
    if before:
        sql, args = sql + ' AND id < ?', [*args, before]
    rows = db.all(sql + ' ORDER BY id DESC LIMIT ?', *args, limit)
    return [{**row, 'detail': json.loads(row['detail'])} for row in rows]


def counts(since):
    return {row['kind']: row['n'] for row in db.all('SELECT kind, COUNT(*) AS n FROM ops_log WHERE at >= ? GROUP BY kind', since)}


class Handler(logging.Handler):
    """Copies Cloudhop's own warnings and errors (the 'cloudhop' logger) into the operator log."""

    def emit(self, entry):
        if entry.exc_info and entry.exc_info[1]:
            error = entry.exc_info[1]
            # Where it happened, file and line only: frame variables can hold secrets.
            frames = [f'{frame.filename.rsplit("/", 1)[-1].rsplit(chr(92), 1)[-1]}:{frame.lineno} {frame.name}' for frame in traceback.extract_tb(error.__traceback__)[-6:]]
            record('exception', f'{type(error).__name__}: {error}', note=entry.getMessage(), frames=' < '.join(reversed(frames)))
        else:
            record('warning', entry.getMessage(), level=entry.levelname)


def install(logger):
    if not any(isinstance(handler, Handler) for handler in logger.handlers):
        handler = Handler(level=logging.WARNING)
        logger.addHandler(handler)
