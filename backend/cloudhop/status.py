"""Health of the platforms Cloudhop works with, read from each one's public status page.

Only the fixed addresses below are fetched, never one a user supplies. Answers are cached for a few minutes, so
dashboards opening at once cost one round of requests. No model reads them: each status format has a plain rule.
"""
import asyncio
import json

from . import net
from .timeutil import now_ms

CACHE_MS = 5 * 60 * 1000
STATES = ('up', 'maintenance', 'degraded', 'down', 'unknown')

# (key, name, group, format, status API, page people read). A format of None has no public machine-readable status,
# so the dashboard links its page instead of guessing.
PLATFORMS = [
    ('aws', 'AWS', 'Clouds', 'aws', 'https://health.aws.amazon.com/public/currentevents', 'https://health.aws.amazon.com/health/status'),
    ('gcp', 'Google Cloud', 'Clouds', 'google', 'https://status.cloud.google.com/incidents.json', 'https://status.cloud.google.com'),
    ('digitalocean', 'DigitalOcean', 'Clouds', 'statuspage', 'https://status.digitalocean.com/api/v2/status.json', 'https://status.digitalocean.com'),
    ('hetzner', 'Hetzner', 'Clouds', None, None, 'https://status.hetzner.com'),
    ('hostinger', 'Hostinger', 'Clouds', 'statuspage', 'https://statuspage.hostinger.com/api/v2/status.json', 'https://statuspage.hostinger.com'),
    ('cloudflare', 'Cloudflare', 'Hosting', 'statuspage', 'https://www.cloudflarestatus.com/api/v2/status.json', 'https://www.cloudflarestatus.com'),
    ('vercel', 'Vercel', 'Hosting', 'statuspage', 'https://www.vercel-status.com/api/v2/status.json', 'https://www.vercel-status.com'),
    ('netlify', 'Netlify', 'Hosting', 'statuspage', 'https://www.netlifystatus.com/api/v2/status.json', 'https://www.netlifystatus.com'),
    ('render', 'Render', 'Hosting', 'statuspage', 'https://status.render.com/api/v2/status.json', 'https://status.render.com'),
    ('heroku', 'Heroku', 'Hosting', 'heroku', 'https://status.heroku.com/api/v4/current-status', 'https://status.heroku.com'),
    ('flyio', 'Fly.io', 'Hosting', 'statuspage', 'https://status.flyio.net/api/v2/status.json', 'https://status.flyio.net'),
    ('railway', 'Railway', 'Hosting', None, None, 'https://status.railway.com'),
    ('koyeb', 'Koyeb', 'Hosting', 'instatus', 'https://status.koyeb.com/summary.json', 'https://status.koyeb.com'),
    ('northflank', 'Northflank', 'Hosting', 'instatus', 'https://status.northflank.com/summary.json', 'https://status.northflank.com'),
    ('supabase', 'Supabase', 'Backends', 'statuspage', 'https://status.supabase.com/api/v2/status.json', 'https://status.supabase.com'),
    ('convex', 'Convex', 'Backends', 'statuspage', 'https://status.convex.dev/api/v2/status.json', 'https://status.convex.dev'),
    ('firebase', 'Firebase', 'Backends', 'google', 'https://status.firebase.google.com/incidents.json', 'https://status.firebase.google.com'),
    ('github', 'GitHub', 'Code hosts', 'statuspage', 'https://www.githubstatus.com/api/v2/status.json', 'https://www.githubstatus.com'),
    ('gitlab', 'GitLab', 'Code hosts', 'statusio', 'https://api.status.io/1.0/status/5b36dc6502d06804c08349f7', 'https://status.gitlab.com'),
    ('bitbucket', 'Bitbucket', 'Code hosts', 'statuspage', 'https://bitbucket.status.atlassian.com/api/v2/status.json', 'https://bitbucket.status.atlassian.com'),
    ('azure', 'Azure DevOps', 'Code hosts', 'azure', 'https://status.dev.azure.com/_apis/status/health?api-version=7.1-preview.1', 'https://status.dev.azure.com'),
    ('anthropic', 'Claude', 'AI providers', 'statuspage', 'https://status.claude.com/api/v2/status.json', 'https://status.claude.com'),
    ('openai', 'OpenAI', 'AI providers', 'statuspage', 'https://status.openai.com/api/v2/status.json', 'https://status.openai.com'),
    ('gemini', 'Google Gemini', 'AI providers', None, None, 'https://aistudio.google.com/status'),
    ('mistral', 'Mistral', 'AI providers', 'statuspage', 'https://status.mistral.ai/api/v2/status.json', 'https://status.mistral.ai'),
    ('groq', 'Groq', 'AI providers', 'statuspage', 'https://groqstatus.com/api/v2/status.json', 'https://groqstatus.com'),
    ('xai', 'xAI Grok', 'AI providers', None, None, 'https://status.x.ai'),
    ('deepseek', 'DeepSeek', 'AI providers', None, None, 'https://status.deepseek.com'),
    ('together', 'Together AI', 'AI providers', None, None, 'https://status.together.ai'),
    ('openrouter', 'OpenRouter', 'AI providers', None, None, 'https://status.openrouter.ai'),
]
KEYS = {key for key, *_ in PLATFORMS}
# Names Cloudhop uses for projects, hosting and accounts, mapped to the status entry that covers them.
ALIASES = {'cloudflare_pages': 'cloudflare', 'do_apps': 'digitalocean', 'github_pages': 'github', 'github_app': 'github', 'github_token': 'github',
           'gitlab_token': 'gitlab', 'bitbucket_token': 'bitbucket', 'azure_token': 'azure'}


def status_key(name):
    key = ALIASES.get(name, name)
    return key if key in KEYS else None


def _statuspage(body):
    # Atlassian Statuspage, and the pages that copy its API (incident.io): indicator is none, minor, major, critical
    # or maintenance.
    status = body['status']
    state = {'none': 'up', 'minor': 'degraded', 'major': 'down', 'critical': 'down', 'maintenance': 'maintenance'}.get(status['indicator'], 'unknown')
    return state, status.get('description') or ''


def _instatus(body):
    state = {'UP': 'up', 'HASISSUES': 'degraded', 'UNDERMAINTENANCE': 'maintenance'}.get(body['page']['status'], 'unknown')
    return state, {'up': 'All systems operational', 'degraded': 'Some systems have issues', 'maintenance': 'Under maintenance'}.get(state, '')


def _heroku(body):
    colors = {item['status'] for item in body['status']}
    state = 'down' if 'red' in colors else 'degraded' if 'yellow' in colors else 'up' if colors <= {'green'} else 'unknown'
    troubled = [item['system'] for item in body['status'] if item['status'] != 'green']
    return state, f"Issues with {', '.join(troubled)}" if troubled else 'All systems operational'


def _statusio(body):
    # status.io codes: 100 operational, 200 planned maintenance, 300 degraded, 400 partial disruption,
    # 500 service disruption, 600 security event.
    overall = body['result']['status_overall']
    code = int(overall['status_code'])
    state = 'up' if code == 100 else 'maintenance' if code == 200 else 'down' if code == 500 else 'degraded' if code in (300, 400, 600) else 'unknown'
    return state, overall.get('status') or ''


def _azure(body):
    status = body['status']
    # healthy, advisory (a notice such as maintenance), degraded, unhealthy.
    state = {'healthy': 'up', 'advisory': 'maintenance', 'degraded': 'degraded', 'unhealthy': 'down'}.get(status['health'], 'unknown')
    return state, status.get('message') or ''


def _google(body):
    # Google Cloud and Firebase list incidents; one without an end is still open.
    open_incidents = [item for item in body if not item.get('end') and item.get('status_impact') != 'SERVICE_INFORMATION']
    if not open_incidents:
        return 'up', 'No open incidents'
    state = 'down' if any(item.get('status_impact') == 'SERVICE_OUTAGE' for item in open_incidents) else 'degraded'
    names = sorted({item.get('service_name') or 'A service' for item in open_incidents})
    return state, f"{len(open_incidents)} open incident{'s' if len(open_incidents) != 1 else ''}: {', '.join(names)}"


def _aws(body):
    # Current events only. status 1 is informational, 2 degraded, 3 disruption; one region's trouble is not all of AWS,
    # so a disruption shows as degraded.
    troubled = [item for item in body if str(item.get('status')) in ('2', '3')]
    if not troubled:
        return 'up', 'No current events' if not body else 'Informational notices only'
    places = sorted({f"{item.get('service_name') or 'A service'} ({item.get('region_name') or 'global'})" for item in troubled})
    return 'degraded', f"{len(troubled)} current event{'s' if len(troubled) != 1 else ''}: {', '.join(places[:3])}{' and more' if len(places) > 3 else ''}"


READERS = {'statuspage': _statuspage, 'instatus': _instatus, 'heroku': _heroku, 'statusio': _statusio, 'azure': _azure, 'google': _google, 'aws': _aws}


async def check(platform):
    key, name, group, kind, url, page = platform
    entry = {'key': key, 'name': name, 'group': group, 'page': page, 'state': 'unknown', 'description': 'No public status API. Open the status page.'}
    if not kind:
        return entry
    try:
        response = await net.public_get(url, timeout=8)
        response.raise_for_status()
        # json.loads on bytes reads UTF-16 too, which the AWS feed uses.
        state, description = READERS[kind](json.loads(response.content))
        return {**entry, 'state': state, 'description': description[:200]}
    except Exception as error:  # Any failure: unknown, never a guess.
        return {**entry, 'description': f'Could not read the status page ({type(error).__name__})'}


_cache = {'at': 0, 'platforms': None}
_lock = asyncio.Lock()


async def platform_statuses():
    async with _lock:
        if _cache['platforms'] is None or now_ms() - _cache['at'] > CACHE_MS:
            _cache['platforms'] = await asyncio.gather(*(check(platform) for platform in PLATFORMS))
            _cache['at'] = now_ms()
        return _cache['at'], _cache['platforms']


def clear_cache():
    _cache.update(at=0, platforms=None)
