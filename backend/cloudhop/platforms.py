"""Hosting platforms (Render, Vercel, Cloudflare, Netlify, Koyeb, Railway, Heroku, Fly.io, Northflank, DigitalOcean App Platform, Coolify)
and backend platforms (Convex, Supabase, Firebase), which are not move targets. Tokens are checked
against the platform, and shown on the Access view. Finding and moving sites lives in hosting.py.

Each adapter: whoami(token) -> label, access(token) -> {kind: 'platform', ...}.
"""
import asyncio
import json
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from . import net
from .errors import RepoError
from .github import _b64url


async def _get(url, token, missing_ok=False, headers=None, body=None):
    # body: a JSON POST instead of a GET (Railway's GraphQL API).
    request_headers = {'Authorization': f'Bearer {token}', 'Accept': 'application/json', **(headers or {})}
    response = await (net.client.post(url, headers=request_headers, json=body) if body is not None else net.client.get(url, headers=request_headers))
    if response.is_success:
        return response.json()
    if missing_ok:
        return None
    if response.status_code in (400, 401, 403):  # Cloudflare answers a malformed token with 400.
        raise RepoError(401, 'The platform rejected the token. Check it and its permissions.')
    raise RepoError(502, f'The platform returned {response.status_code}')


def _iso_from_ms(value):
    from datetime import UTC, datetime
    return datetime.fromtimestamp(int(value) / 1000, tz=UTC).isoformat() if value else None


@net.guard('The platform')
class Render:
    API = 'https://api.render.com/v1'
    name = 'Render'

    async def owners(self, token):
        return [item['owner'] for item in await _get(f'{self.API}/owners?limit=100', token)]

    async def whoami(self, token):
        owners = await self.owners(token)
        if not owners:
            raise RepoError(401, 'The token reaches no Render workspace.')
        return owners[0].get('name') or owners[0].get('email') or 'Render'

    async def access(self, token):
        owners = await self.owners(token)
        return {
            'kind': 'platform', 'platform': 'render',
            'scopes': [{'name': owner.get('name') or owner.get('id'), 'detail': 'Workspace' if owner.get('type') == 'team' else 'Personal workspace'} for owner in owners],
            'expires': None,
            'note': 'Render API keys act as you in every workspace listed, with full access. Render does not offer narrower keys, so use a separate account or workspace for testing.',
            'manageUrl': 'https://dashboard.render.com/u/settings#api-keys',
        }


@net.guard('The platform')
class Vercel:
    API = 'https://api.vercel.com'
    name = 'Vercel'

    async def whoami(self, token):
        user = (await _get(f'{self.API}/v2/user', token)).get('user') or {}
        return user.get('username') or user.get('email') or 'Vercel'

    async def access(self, token):
        meta, teams = await asyncio.gather(
            _get(f'{self.API}/v5/user/tokens/current', token, missing_ok=True),
            _get(f'{self.API}/v2/teams?limit=100', token, missing_ok=True),
        )
        names = {team['id']: team.get('name') or team.get('slug') for team in (teams or {}).get('teams', [])}
        token_info = (meta or {}).get('token') or {}
        scopes = [{'name': 'Your personal account' if scope.get('type') == 'user' else names.get(scope.get('teamId'), scope.get('teamId') or 'A team'),
                   'detail': 'Personal account' if scope.get('type') == 'user' else 'Team'} for scope in token_info.get('scopes', [])]
        if not scopes:
            scopes = [{'name': name, 'detail': 'Team'} for name in names.values()]
        return {
            'kind': 'platform', 'platform': 'vercel',
            'scopes': scopes,
            'expires': _iso_from_ms(token_info.get('expiresAt')),
            'note': 'Vercel tokens act as you in the scopes listed. Create one limited to a single team and with an expiry date.',
            'manageUrl': 'https://vercel.com/account/settings/tokens',
        }


@net.guard('The platform')
class Cloudflare:
    API = 'https://api.cloudflare.com/client/v4'
    name = 'Cloudflare'

    async def accounts(self, token):
        data = await _get(f'{self.API}/accounts?per_page=50', token)
        return data.get('result') or []

    async def whoami(self, token):
        accounts = await self.accounts(token)
        if not accounts:
            raise RepoError(401, 'The token reaches no Cloudflare account.')
        return accounts[0].get('name') or 'Cloudflare'

    async def access(self, token):
        # /user/tokens/verify works for tokens you own; account-owned tokens answer 4xx there, so it is optional.
        accounts, verify = await asyncio.gather(self.accounts(token), _get(f'{self.API}/user/tokens/verify', token, missing_ok=True))
        result = (verify or {}).get('result') or {}
        return {
            'kind': 'platform', 'platform': 'cloudflare',
            'scopes': [{'name': account.get('name') or account.get('id'), 'detail': 'Account'} for account in accounts],
            'expires': result.get('expires_on'),
            'note': 'Cloudflare does not let a token list its own permissions. You can see them where you created it. Give it only what Cloudhop will need and an expiry date.',
            'manageUrl': 'https://dash.cloudflare.com/profile/api-tokens',
        }


def _access(platform, scopes, note, manage, expires=None):
    return {'kind': 'platform', 'platform': platform, 'scopes': scopes, 'expires': expires, 'note': note, 'manageUrl': manage}


@net.guard('The platform')
class Netlify:
    API = 'https://api.netlify.com/api/v1'
    name = 'Netlify'

    async def whoami(self, token):
        user = await _get(f'{self.API}/user', token)
        return user.get('full_name') or user.get('email') or 'Netlify'

    async def access(self, token):
        teams = await _get(f'{self.API}/accounts', token) or []
        return _access('netlify', [{'name': team.get('name') or team.get('slug'), 'detail': 'Team'} for team in teams],
                       'Netlify personal access tokens act as you in every team listed. Set an expiry date when you create one. Cloudhop uses the first team.',
                       'https://app.netlify.com/user/applications#personal-access-tokens')


@net.guard('The platform')
class Koyeb:
    API = 'https://app.koyeb.com/v1'
    name = 'Koyeb'

    async def whoami(self, token):
        user = (await _get(f'{self.API}/account/profile', token)).get('user') or {}
        return user.get('name') or user.get('email') or 'Koyeb'

    async def access(self, token):
        user = (await _get(f'{self.API}/account/profile', token)).get('user') or {}
        return _access('koyeb', [{'name': user.get('email') or user.get('name') or 'Your organization', 'detail': 'Organization'}],
                       "Koyeb API tokens act for the whole organization they belong to. Create one in a separate organization while testing.",
                       'https://app.koyeb.com/user/settings/api')


@net.guard('The platform')
class Railway:
    API = 'https://backboard.railway.com/graphql/v2'
    name = 'Railway'

    async def me(self, token):
        data = await _get(self.API, token, body={'query': '{ me { name email } }'})
        if (data or {}).get('errors'):
            raise RepoError(401, 'Railway did not accept the token. Use an account token (a workspace token cannot identify you).')
        return ((data or {}).get('data') or {}).get('me') or {}

    async def whoami(self, token):
        me = await self.me(token)
        return me.get('name') or me.get('email') or 'Railway'

    async def access(self, token):
        me = await self.me(token)
        return _access('railway', [{'name': me.get('email') or me.get('name') or 'Your account', 'detail': 'Account'}],
                       'Railway account tokens act as you in every workspace. Cloudhop creates a new project for each move.',
                       'https://railway.com/account/tokens')


HEROKU = {'Accept': 'application/vnd.heroku+json; version=3'}


@net.guard('The platform')
class Heroku:
    API = 'https://api.heroku.com'
    name = 'Heroku'

    async def whoami(self, token):
        account = await _get(f'{self.API}/account', token, headers=HEROKU)
        return account.get('name') or account.get('email') or 'Heroku'

    async def access(self, token):
        account = await _get(f'{self.API}/account', token, headers=HEROKU)
        return _access('heroku', [{'name': account.get('email') or 'Your account', 'detail': 'Account'}],
                       'Heroku API keys act as you on every app you can reach. Prefer an authorization limited to one app, with an expiry date. Heroku has no free dynos.',
                       'https://dashboard.heroku.com/account/applications')


@net.guard('The platform')
class FlyIO:
    API = 'https://api.fly.io/graphql'
    name = 'Fly.io'

    async def orgs(self, token):
        headers = {'Authorization': token} if token.startswith('FlyV1 ') else None
        data = await _get(self.API, token, headers=headers, body={'query': '{ organizations { nodes { slug name } } }'})
        if (data or {}).get('errors'):
            raise RepoError(401, 'Fly.io did not accept the token. Use an organization token (fly tokens create org).')
        return (((data or {}).get('data') or {}).get('organizations') or {}).get('nodes') or []

    async def whoami(self, token):
        orgs = await self.orgs(token)
        return (orgs[0].get('name') or orgs[0].get('slug')) if orgs else 'Fly.io'

    async def access(self, token):
        orgs = await self.orgs(token)
        return _access('flyio', [{'name': org.get('name') or org.get('slug'), 'detail': 'Organization'} for org in orgs],
                       'Fly.io organization tokens can create and change every app in the organization. Cloudhop uses the first one listed. '
                       'Deploys use a separate deploy token for one app, kept as a GitHub secret.',
                       'https://fly.io/dashboard/personal/tokens')


@net.guard('The platform')
class Northflank:
    API = 'https://api.northflank.com/v1'
    name = 'Northflank'

    async def info(self, token):
        return (await _get(f'{self.API}/auth', token)).get('data') or {}

    async def whoami(self, token):
        info = await self.info(token)
        return info.get('entityId') or 'Northflank'

    async def access(self, token):
        info = await self.info(token)
        role = (info.get('role') or {}).get('name')
        return _access('northflank', [{'name': info.get('entityId') or 'Your team', 'detail': f"{(info.get('entityType') or 'team').title()}{f', role {role}' if role else ''}"}],
                       'Northflank API tokens act with the role you gave them in one team. Give the role only Projects and Services, and limit it to the projects Cloudhop makes.',
                       'https://app.northflank.com/s/account/settings/api/tokens')


@net.guard('The platform')
class DigitalOceanApps:
    API = 'https://api.digitalocean.com/v2'
    name = 'DigitalOcean App Platform'

    async def whoami(self, token):
        account = (await _get(f'{self.API}/account', token)).get('account') or {}
        return account.get('email') or 'DigitalOcean'

    async def access(self, token):
        account = (await _get(f'{self.API}/account', token)).get('account') or {}
        team = (account.get('team') or {}).get('name')
        return _access('do_apps', [{'name': team or account.get('email') or 'Your account', 'detail': 'Team' if team else 'Account'}],
                       'Create a custom-scoped token with only the app scopes (create, read, update). A full-access token can change every droplet and database in the team.',
                       'https://cloud.digitalocean.com/account/api/tokens')


@net.guard('The platform')
class Coolify:
    """The saved secret is JSON with the instance address and its token; the address is checked before every call."""
    name = 'Coolify'

    async def team(self, token):

        saved = json.loads(token)
        url = f"{saved['url'].rstrip('/')}/api/v1/team"
        try:
            await net.check_public(url)
        except net.UnsafeAddress as error:
            raise RepoError(400, 'The Coolify address must be a public https address.') from error
        return await _get(url, saved['token']) or {}

    async def whoami(self, token):
        team = await self.team(token)
        return f"Coolify, {team.get('name') or 'team'}"

    async def access(self, token):

        team = await self.team(token)
        return _access('coolify', [{'name': team.get('name') or 'Your team', 'detail': 'Team'}],
                       'Coolify API tokens act for one team. Give the token read and write, without root access, and remove it when you are done testing.',
                       f"{json.loads(token)['url'].rstrip('/')}/security/api-tokens")


@net.guard('The platform')
class Convex:
    """Backend platform: functions and database. Sites keep deploying from their own host; this checks the team token."""
    API = 'https://api.convex.dev/v1'
    name = 'Convex'

    async def projects(self, token):
        details = await _get(f'{self.API}/token_details', token)
        if details.get('type') != 'teamToken' or not isinstance(details.get('teamId'), int):
            raise RepoError(401, 'Use a Convex team access token (Team settings, Access tokens), not a project or deploy key.')
        data = await _get(f"{self.API}/teams/{details['teamId']}/projects?limit=100", token)
        return details, data.get('items') or []

    async def whoami(self, token):
        details, projects = await self.projects(token)
        return (projects[0].get('teamSlug') if projects else None) or details.get('name') or 'Convex'

    async def access(self, token):
        _details, projects = await self.projects(token)
        return _access('convex', [{'name': project.get('name') or project.get('slug'), 'detail': f"Project, production {project.get('prodDeploymentName') or 'not deployed'}"} for project in projects],
                       'Convex team tokens can change every project and deployment in the team. Builds that run convex deploy need '
                       'their own CONVEX_DEPLOY_KEY, kept secret on the site host; moving the site does not move the Convex backend.',
                       'https://dashboard.convex.dev/team/settings/access-tokens')


@net.guard('The platform')
class Supabase:
    """Backend platform: Postgres, auth and storage. Checks a personal access token and lists what it reaches."""
    API = 'https://api.supabase.com/v1'
    name = 'Supabase'

    async def whoami(self, token):
        orgs = await _get(f'{self.API}/organizations', token) or []
        return (orgs[0].get('name') if orgs else None) or 'Supabase'

    async def access(self, token):
        orgs, projects = await asyncio.gather(_get(f'{self.API}/organizations', token), _get(f'{self.API}/projects', token))
        names = {org.get('id'): org.get('name') for org in orgs or []}
        return _access('supabase', [{'name': project.get('name') or project.get('id'), 'detail': f"Project in {names.get(project.get('organization_id')) or 'an organization'}, {project.get('region') or 'region unknown'}"}
                                    for project in projects or []],
                       'Supabase personal access tokens act as you in every organization. Set an expiry date. Keep the service_role key out of '
                       'browser builds; only the anon key and project URL belong in public variables.',
                       'https://supabase.com/dashboard/account/tokens')


GOOGLE_TOKEN_URL = 'https://oauth2.googleapis.com/token'


@net.guard('The platform')
class Firebase:
    """Backend platform: lists the Firebase projects a service account can read. The saved secret is its JSON key;
    each check signs a one-hour token request with read-only Firebase scope. The key's own token_uri is ignored."""
    API = 'https://firebase.googleapis.com/v1beta1'
    name = 'Firebase'

    def _key(self, token):
        try:
            key = json.loads(token)
            if key.get('type') != 'service_account' or not isinstance(key.get('client_email'), str):
                raise ValueError
            private = serialization.load_pem_private_key(str(key.get('private_key')).encode(), password=None)
            if not isinstance(private, rsa.RSAPrivateKey):
                raise ValueError
            return key, private
        except (ValueError, TypeError, AttributeError) as error:
            raise RepoError(401, 'Paste the whole JSON key of a Google service account.') from error

    async def access_token(self, token):
        key, private = self._key(token)
        now = int(time.time())
        claims = {'iss': key['client_email'], 'scope': 'https://www.googleapis.com/auth/firebase.readonly', 'aud': GOOGLE_TOKEN_URL, 'iat': now, 'exp': now + 3600}
        unsigned = '.'.join(_b64url(json.dumps(part, separators=(',', ':')).encode()) for part in ({'alg': 'RS256', 'typ': 'JWT'}, claims))
        assertion = f'{unsigned}.{_b64url(private.sign(unsigned.encode(), padding.PKCS1v15(), hashes.SHA256()))}'
        response = await net.client.post(GOOGLE_TOKEN_URL, data={'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer', 'assertion': assertion})
        if not response.is_success:
            raise RepoError(401, 'Google did not accept the service account key. It may be disabled or deleted.')
        return key, response.json().get('access_token') or ''

    async def projects(self, token):
        key, access = await self.access_token(token)
        return key, (await _get(f'{self.API}/projects?pageSize=100', access)).get('results') or []

    async def whoami(self, token):
        key, projects = await self.projects(token)
        return key.get('project_id') or (projects[0].get('projectId') if projects else None) or 'Firebase'

    async def access(self, token):
        _key, projects = await self.projects(token)
        return _access('firebase', [{'name': project.get('displayName') or project.get('projectId'), 'detail': f"Project {project.get('projectId')}"} for project in projects],
                       'A service account reaches every project it was given a role in. Give it only Firebase Viewer. '
                       'When a site moves, the web app config (apiKey, authDomain, projectId) is public and moves as plain variables; '
                       'a service account key never goes into a site build or public variable.',
                       'https://console.cloud.google.com/iam-admin/serviceaccounts')


PLATFORMS = {'render': Render(), 'vercel': Vercel(), 'cloudflare': Cloudflare(), 'netlify': Netlify(), 'koyeb': Koyeb(), 'railway': Railway(), 'heroku': Heroku(), 'flyio': FlyIO(),
             'northflank': Northflank(), 'do_apps': DigitalOceanApps(), 'coolify': Coolify(),
             'convex': Convex(), 'supabase': Supabase(), 'firebase': Firebase()}

