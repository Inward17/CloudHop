"""One adapter per code host: read files, open a change request, start the Cloudhop pipeline, list runs.

GitHub uses GitHub Actions; the others use their own CI with the shared .cloudhop/ci.sh.
"""
import asyncio
import base64
import inspect
import json
import re
from urllib.parse import quote, unquote

from . import net
from .analyze import MAX_FILES, select_manifests
from .errors import RepoError
from .github import github_api, installation_details, installation_token
from .store import decrypt_with_env
from .timeutil import now_ms

MAX_PAGES = 5

PROVIDERS = {
    'github': {'name': 'GitHub', 'kinds': ['github_app', 'github_token'], 'pattern': r'[\w.-]+/[\w.-]+', 'example': 'owner/repo'},
    'gitlab': {'name': 'GitLab', 'kinds': ['gitlab_token'], 'pattern': r'[\w.-]+(/[\w.-]+){1,9}', 'example': 'group/project'},
    'bitbucket': {'name': 'Bitbucket', 'kinds': ['bitbucket_token'], 'pattern': r'[\w.-]+/[\w.-]+', 'example': 'workspace/repo'},
    'azure': {'name': 'Azure DevOps', 'kinds': ['azure_token'], 'pattern': r'[\w.-]+/[\w. .-]+/[\w. .-]+', 'example': 'organization/project/repo'},
}


def provider_of(kind):
    for name, provider in PROVIDERS.items():
        if kind in provider['kinds']:
            return name
    raise RepoError(400, 'That account is not a code host')


def parse_repo_for(provider, text):
    """Accepts a pasted URL or a plain path, and returns the canonical repo path for that provider."""
    value = re.sub(r'/+$', '', re.sub(r'\.git$', '', str(text if text is not None else '').strip()))
    value = re.sub(r'^https?://(www\.)?github\.com/', '', value)
    value = re.sub(r'^https?://gitlab\.com/', '', value)
    value = re.sub(r'^https?://bitbucket\.org/', '', value)
    value = re.sub(r'^https?://dev\.azure\.com/([^/]+)/([^/]+)/_git/([^/]+)$', r'\1/\2/\3', value)
    value = unquote(value)
    spec = PROVIDERS[provider]
    if not re.fullmatch(spec['pattern'], value, re.ASCII) or any(part.startswith('.') or not part.strip() for part in value.split('/')):
        raise RepoError(400, f"Enter a {spec['name']} repository, like {spec['example']}")
    return value


def enc(text):
    """encodeURIComponent."""
    return quote(str(text), safe="!~*'()")


def enc_path(path):
    return '/'.join(enc(part) for part in path.split('/'))


async def http(url, auth, method='GET', body=None, form=None, raw=False, with_headers=False):
    headers = {'Accept': '*/*' if raw else 'application/json'}
    if auth:
        headers['Authorization'] = auth
    # Bitbucket's commit endpoint takes multipart form fields, one per file.
    files = [(key, (None, value)) for key, value in form] if form else None
    # A renamed repo answers with a redirect to its new address. httpx drops the token when the host changes.
    response = await net.client.request(method, url, headers=headers, json=body, files=files, follow_redirects=True)
    if response.is_success:
        if raw:
            return response.text
        try:
            data = None if response.status_code == 204 else response.json()
        except ValueError:
            data = None
        return (data, response.headers) if with_headers else data
    if response.status_code == 401:
        raise RepoError(401, 'The code host rejected the credentials. Reconnect that account.')
    if response.status_code == 404:
        raise RepoError(404, 'The code host could not find that. Check the repo name, account access, and that the Cloudhop change is merged.')
    if response.status_code in (403, 429):
        raise RepoError(429, 'The code host refused this: rate limit reached or missing permission.')
    try:
        detail = response.json()
    except ValueError:
        detail = {}
    detail = detail if isinstance(detail, dict) else {}
    error = detail.get('error')
    message = detail.get('message') or (error.get('message') if isinstance(error, dict) else None)
    raise RepoError(502, f'The code host returned {response.status_code}' + (f': {message}' if message else ''))


def _basic(user, secret):
    return 'Basic ' + base64.b64encode(f'{user}:{secret}'.encode()).decode()


async def credentials_for(env, account):
    """Turns a saved account row into what each adapter needs to authenticate."""
    data = json.loads(account['data'])
    kind = account['kind']
    if kind == 'github_app':
        return {'auth': f"Bearer {await installation_token(env, data['installationId'])}"}
    secret = decrypt_with_env(env, account['secret_enc'], account['id'])
    if kind in ('github_token', 'gitlab_token'):
        return {'auth': f'Bearer {secret}'}
    if kind == 'bitbucket_token':
        parsed = json.loads(secret)
        return {'auth': _basic(parsed['email'], parsed['token'])}
    if kind == 'azure_token':
        return {'auth': _basic('', secret), 'organization': data['organization']}
    raise RepoError(400, 'Unknown account type')


def _scopes_from(headers, name):
    """Scopes from a response header, or None when the host does not send one."""
    value = headers.get(name)
    return None if value is None else [scope for scope in re.split(r'[ ,]+', value) if scope]


def _status_from(running, ok, failed):
    if running:
        return {'status': 'in_progress', 'conclusion': None}
    return {'status': 'completed', 'conclusion': 'success' if ok else 'failure' if failed else 'cancelled'}


def _branch_name():
    from .generate import _base36
    return f'cloudhop/install-{_base36(now_ms())}'


async def _open_request(cred, url, state, branches):
    """An earlier install's change request, when it is still open, else None. `state` is its (field, value) when open;
    `branches` reads its source branch and whether it goes to the default branch."""
    try:
        request = await http(url, cred['auth'])
    except RepoError as error:
        if error.status != 404:
            raise
        return None
    source, to_default = branches(request)
    return request if request.get(state[0]) == state[1] and source.startswith('cloudhop/install-') and to_default else None


async def _against_branch(adapter, cred, repo, info, ref, files):
    """What an earlier install's branch still needs: the paths it already has, and the files to write to it. Asked one
    by one: file lists stop early in a large repo."""
    async def read(path):
        try:
            return await adapter.read_file(cred, repo, {**info, 'defaultBranch': ref}, path)
        except RepoError as error:
            if error.status != 404:
                raise
            return None
    texts = dict(zip([file['path'] for file in files], await asyncio.gather(*(read(file['path']) for file in files)), strict=True))
    there = {path for path, text in texts.items() if text is not None}
    return there, [file for file in _keep_dockerfiles(files, there) if texts[file['path']] != file['content']]


def _keep_dockerfiles(files, there):
    """A Dockerfile already in the pull request may have been corrected by hand, so it stays as it is."""
    return [file for file in files if not (file['path'].rsplit('/', 1)[-1] == 'Dockerfile' and file['path'] in there)]


def _variables(inputs):
    pairs = [('CLOUDHOP_ACTION', inputs['action']), ('CLOUDHOP_CLOUD', inputs['cloud']), ('CLOUDHOP_SOURCE', inputs['source'])]
    # Only approved actions carry a request id; scheduled cost runs do not, so pipelines installed earlier still accept them.
    if inputs.get('request'):
        pairs.append(('CLOUDHOP_REQUEST', inputs['request']))
    return [{'key': key, 'value': value} for key, value in pairs]


# access(): what an account lets Cloudhop reach, straight from the code host. Shape:
# {kind: 'code', selection, owner, repos: [{name, access}], total, more, permissions, scopes, expires, note, manageUrl}.


LOG_TAIL = 256_000


async def log_tail(url, headers, keep=LOG_TAIL, timeout=60):
    """Status and the last `keep` bytes of a job log, streamed: a log can be hundreds of MB and only its end matters."""
    async def read():
        async with net.client.stream('GET', url, headers=headers, follow_redirects=True, timeout=30) as answer:
            if not answer.is_success:
                return answer.status_code, ''
            tail = bytearray()
            async for chunk in answer.aiter_bytes():
                tail += chunk
                if len(tail) > 2 * keep:
                    del tail[:-keep]
            return answer.status_code, bytes(tail[-keep:]).decode('utf-8', 'replace')
    try:
        return await asyncio.wait_for(read(), timeout)
    except asyncio.TimeoutError:
        return 504, ''


@net.guard('GitHub')
class GitHub:
    API = 'https://api.github.com'

    async def whoami(self, cred):
        return (await github_api('/user', cred['auth'][7:]))['login']

    async def repo_info(self, cred, repo):
        info = await http(f'{self.API}/repos/{repo}', cred['auth'])
        # GitHub's own spelling, so Owner/Repo and owner/repo are one project.
        return {'repo': info.get('full_name') or repo, 'defaultBranch': info['default_branch']}

    async def subject_prefix(self, cred, repo):
        """How this repo's GitHub Actions jobs name it to AWS and GCP: "repo:owner/name", or "repo:owner@ID/name@ID" for
        repos created, renamed or transferred after 15 July 2026. A cloud that trusts the other form refuses every run."""
        claim = await http(f'{self.API}/repos/{repo}/actions/oidc/customization/sub', cred['auth']) or {}
        if claim.get('use_default') is False:
            raise RepoError(400, f'{repo} uses its own sign-in format for GitHub Actions, which Cloudhop cannot set up. Go back to the default with '
                                 f'"gh api -X PUT repos/{repo}/actions/oidc/customization/sub -F use_default=true", then connect the cloud again. '
                                 'Other clouds that trust the current format need updating too.')
        prefix = str(claim.get('sub_claim_prefix'))
        # The cloud trusts exactly this text, so it must name this repo and nothing else.
        if re.sub(r'@[0-9]+(?=/|$)', '', prefix).lower() != f'repo:{repo}'.lower():
            raise RepoError(502, 'GitHub did not say how this repo signs in to a cloud. Try again in a few minutes.')
        return prefix

    async def list_paths(self, cred, repo, info):
        tree = await http(f"{self.API}/repos/{repo}/git/trees/{enc(info['defaultBranch'])}?recursive=1", cred['auth'])
        return {'entries': [{'path': entry['path'], 'size': entry.get('size')} for entry in tree['tree'] if entry['type'] == 'blob'], 'truncated': tree.get('truncated', False)}

    async def read_file(self, cred, repo, info, path):
        return await http(f"https://raw.githubusercontent.com/{repo}/{enc(info['defaultBranch'])}/{enc_path(path)}", cred['auth'], raw=True)

    async def open_change_request(self, cred, repo, info, files, existing, title, description, previous=None):
        """Opens a pull request with the files. `previous` is the address of an earlier one: while that is still open, it
        gets a new commit instead, so installing again does not leave several pull requests to choose from.
        `description` is the text, or an awaitable that gives it. Nothing is pushed before that is done, so the caller can
        finish protecting the repo while the files are prepared."""
        async def api(path, **options):
            return await http(f'{self.API}/repos/{repo}{path}', cred['auth'], **options)

        def entries(items):
            return [{'path': file['path'], 'mode': '100755' if file.get('executable') else '100644', 'type': 'blob', 'content': file['content']} for file in items]
        number = re.search(r'/pull/(\d+)$', previous or '')
        if number:
            try:
                pr = await api(f'/pulls/{number.group(1)}')
            except RepoError as error:
                if error.status != 404:
                    raise
                pr = {}
            head = pr.get('head') or {}
            if pr.get('state') == 'open' and str(head.get('ref')).startswith('cloudhop/install-') and pr['base']['ref'] == info['defaultBranch']:
                tip = await api(f"/git/commits/{head['sha']}")
                there = {entry['path'] for entry in (await api(f"/git/trees/{tip['tree']['sha']}?recursive=1"))['tree']}
                files = _keep_dockerfiles(files, there)
                tree = await api('/git/trees', method='POST', body={'base_tree': tip['tree']['sha'], 'tree': entries(files)})
                text = await description if inspect.isawaitable(description) else description
                if tree['sha'] != tip['tree']['sha']:
                    commit = await api('/git/commits', method='POST', body={'message': title, 'tree': tree['sha'], 'parents': [head['sha']]})
                    await api(f"/git/refs/heads/{enc_path(head['ref'])}", method='PATCH', body={'sha': commit['sha']})
                await api(f'/pulls/{number.group(1)}', method='PATCH', body={'body': text})
                return pr['html_url']
        head = await api(f"/git/ref/heads/{enc(info['defaultBranch'])}")
        base = await api(f"/git/commits/{head['object']['sha']}")
        tree = await api('/git/trees', method='POST', body={'base_tree': base['tree']['sha'], 'tree': entries(files)})
        commit = await api('/git/commits', method='POST', body={'message': title, 'tree': tree['sha'], 'parents': [head['object']['sha']]})
        text = await description if inspect.isawaitable(description) else description
        branch = f"cloudhop/install-{commit['sha'][:8]}"
        await api('/git/refs', method='POST', body={'ref': f'refs/heads/{branch}', 'sha': commit['sha']})
        pr = await api('/pulls', method='POST', body={'title': title, 'head': branch, 'base': info['defaultBranch'], 'body': text})
        return pr['html_url']

    async def protect_environment(self, cred, repo, info):
        """Cloud roles trust the `cloudhop` environment. Limit it to the default branch, so a pushed branch with its
        own workflow cannot use it. Needs admin rights on the repo; raises RepoError when they are missing."""
        await http(f'{self.API}/repos/{repo}/environments/cloudhop', cred['auth'], method='PUT',
                   body={'deployment_branch_policy': {'protected_branches': False, 'custom_branch_policies': True}})
        policies = await http(f'{self.API}/repos/{repo}/environments/cloudhop/deployment-branch-policies', cred['auth'])
        names = {policy.get('name') for policy in (policies or {}).get('branch_policies', [])}
        if info['defaultBranch'] not in names:
            await http(f'{self.API}/repos/{repo}/environments/cloudhop/deployment-branch-policies', cred['auth'], method='POST',
                       body={'name': info['defaultBranch'], 'type': 'branch'})

    async def trigger(self, cred, repo, info, inputs, workflow='cloudhop.yml'):
        await http(f'{self.API}/repos/{repo}/actions/workflows/{enc(workflow)}/dispatches', cred['auth'], method='POST', body={'ref': info['defaultBranch'], 'inputs': inputs})

    async def rerun_latest(self, cred, repo, workflow, branch):
        """Runs a workflow's latest run on a branch again. For branches other than the default, where GitHub may not
        start a workflow by dispatch."""
        runs = (await http(f'{self.API}/repos/{repo}/actions/workflows/{enc(workflow)}/runs?branch={enc(branch)}&per_page=1', cred['auth']) or {}).get('workflow_runs') or []
        if not runs:
            raise RepoError(400, f'The deploy workflow has not run on {branch} yet. Push to {branch} once, then continue.')
        await http(f"{self.API}/repos/{repo}/actions/runs/{runs[0]['id']}/rerun", cred['auth'], method='POST')

    async def runs(self, cred, repo):
        data = await http(f'{self.API}/repos/{repo}/actions/workflows/cloudhop.yml/runs?per_page=10', cred['auth'])
        return [{'id': run['id'], 'title': run.get('display_title'), 'status': self.RUN_STATUS.get(run['status'], 'in_progress'), 'conclusion': run.get('conclusion'), 'url': run.get('html_url'), 'startedAt': run.get('run_started_at')}
                for run in data['workflow_runs']]

    # A run held by the environment's required reviewers is "waiting"; one GitHub found no machine for yet is "queued".
    RUN_STATUS = {'completed': 'completed', 'waiting': 'waiting', 'action_required': 'waiting', 'queued': 'queued', 'pending': 'queued', 'requested': 'queued'}

    async def cancel_run(self, cred, repo, run_id):
        await http(f'{self.API}/repos/{repo}/actions/runs/{enc(run_id)}/cancel', cred['auth'], method='POST')

    async def archive_url(self, cred, repo, ref):
        """A short-lived download link for the repo at `ref`. GitHub answers with a redirect to a signed link that
        works without credentials for a few minutes, which a platform can fetch to build from."""
        answer = await net.client.get(f'{self.API}/repos/{repo}/tarball/{enc(ref)}', headers={'Authorization': cred['auth']}, follow_redirects=False)
        location = answer.headers.get('location')
        if answer.status_code not in (301, 302, 307) or not location:
            raise RepoError(502, f'GitHub did not give a source archive for {repo} ({answer.status_code}).')
        return location

    async def run_log(self, cred, repo, run_id):
        """The first failed job's failed steps and the end of its log. GitHub masks registered secrets in logs."""
        jobs = (await http(f'{self.API}/repos/{repo}/actions/runs/{enc(run_id)}/jobs?per_page=100', cred['auth']))['jobs']
        job = next((job for job in jobs if job.get('conclusion') == 'failure'), None)
        if not job:
            return 'No job failed in this run.'
        steps = ', '.join(step['name'] for step in job.get('steps', []) if step.get('conclusion') == 'failure')
        # The log endpoint redirects to storage; httpx drops the token when the host changes.
        status, tail = await log_tail(f"{self.API}/repos/{repo}/actions/jobs/{job['id']}/logs", {'Authorization': cred['auth']})
        if status != 200:
            return f"Failed job: {job['name']}. Failed steps: {steps or 'unknown'}. The log could not be read (HTTP {status})."
        return f"Failed job: {job['name']}\nFailed steps: {steps or 'unknown'}\n\n" + '\n'.join(tail.splitlines()[-300:])[-20000:]

    async def list_repos(self, cred, account):
        if account['kind'] == 'github_app':
            return [repo['full_name'] for repo in (await http(f'{self.API}/installation/repositories?per_page=100', cred['auth']))['repositories']]
        return [repo['full_name'] for repo in await http(f'{self.API}/user/repos?per_page=100&sort=updated', cred['auth'])]

    async def access(self, cred, account, env):
        if account['kind'] == 'github_app':
            listing, installation = await asyncio.gather(
                http(f'{self.API}/installation/repositories?per_page=100', cred['auth']),
                installation_details(env, json.loads(account['data'])['installationId']),
            )
            return {
                'kind': 'code', 'selection': installation.get('repository_selection'), 'owner': (installation.get('account') or {}).get('login'),
                'repos': [{'name': repo['full_name'], 'access': None} for repo in listing['repositories']], 'total': listing['total_count'], 'more': listing['total_count'] > len(listing['repositories']),
                'permissions': [{'name': name, 'level': level} for name, level in (installation.get('permissions') or {}).items()],
                'scopes': None, 'expires': None, 'note': 'Each use gets a new token that expires within an hour. These permissions apply to every repo listed.',
                'manageUrl': installation.get('html_url'),
            }
        data, headers = await http(f'{self.API}/user/repos?per_page=100&sort=updated', cred['auth'], with_headers=True)
        scopes = _scopes_from(headers, 'x-oauth-scopes')

        def level(repo):
            permissions = repo.get('permissions') or {}
            return 'admin' if permissions.get('admin') else 'write' if permissions.get('push') else 'read'
        return {
            'kind': 'code', 'selection': 'selected', 'owner': None,
            'repos': [{'name': repo['full_name'], 'access': level(repo)} for repo in data], 'total': len(data), 'more': len(data) == 100,
            'permissions': None, 'scopes': scopes, 'expires': headers.get('github-authentication-token-expiration'),
            'note': 'Fine-grained token: GitHub does not report its permissions through the API. The repos listed are the ones it can reach.' if scopes is None else None,
            'manageUrl': 'https://github.com/settings/tokens',
        }


@net.guard('GitLab')
class GitLab:
    """gitlab.com, with a personal or group access token that has the `api` scope."""
    API = 'https://gitlab.com/api/v4'
    LEVELS = {10: 'guest', 20: 'reporter', 30: 'developer', 40: 'maintainer', 50: 'owner'}

    def project(self, repo):
        return f'{self.API}/projects/{enc(repo)}'

    async def whoami(self, cred):
        return (await http(f'{self.API}/user', cred['auth']))['username']

    async def repo_info(self, cred, repo):
        project = await http(self.project(repo), cred['auth'])
        return {'repo': project['path_with_namespace'], 'defaultBranch': project['default_branch']}

    async def list_paths(self, cred, repo, info):
        entries = []
        for page in range(1, MAX_PAGES + 1):
            items = await http(f"{self.project(repo)}/repository/tree?recursive=true&per_page=100&page={page}&ref={enc(info['defaultBranch'])}", cred['auth'])
            entries += [{'path': item['path'], 'size': 0} for item in items if item['type'] == 'blob']
            if len(items) < 100:
                return {'entries': entries, 'truncated': False}
        return {'entries': entries, 'truncated': True}

    async def read_file(self, cred, repo, info, path):
        return await http(f"{self.project(repo)}/repository/files/{enc(path)}/raw?ref={enc(info['defaultBranch'])}", cred['auth'], raw=True)

    async def open_change_request(self, cred, repo, info, files, existing, title, description, previous=None):
        number = re.search(r'/merge_requests/(\d+)$', previous or '')
        earlier = number and await _open_request(cred, f'{self.project(repo)}/merge_requests/{number.group(1)}', ('state', 'opened'),
                                                 lambda old: (old['source_branch'], old['target_branch'] == info['defaultBranch']))
        branch = earlier['source_branch'] if earlier else _branch_name()
        if earlier:
            existing, files = await _against_branch(self, cred, repo, info, branch, files)
        if files:
            await http(f'{self.project(repo)}/repository/commits', cred['auth'], method='POST', body={
                'branch': branch, **({} if earlier else {'start_branch': info['defaultBranch']}), 'commit_message': title,
                'actions': [{'action': 'update' if file['path'] in existing else 'create', 'file_path': file['path'], 'content': file['content'], 'execute_filemode': bool(file.get('executable'))} for file in files],
            })
        if earlier:
            await http(f'{self.project(repo)}/merge_requests/{number.group(1)}', cred['auth'], method='PUT', body={'description': description})
            return earlier['web_url']
        request = await http(f'{self.project(repo)}/merge_requests', cred['auth'], method='POST', body={'source_branch': branch, 'target_branch': info['defaultBranch'], 'title': title, 'description': description, 'remove_source_branch': True})
        return request['web_url']

    async def trigger(self, cred, repo, info, inputs):
        await http(f'{self.project(repo)}/pipeline', cred['auth'], method='POST', body={'ref': info['defaultBranch'], 'variables': _variables(inputs)})

    async def runs(self, cred, repo):
        # Cloudhop's file names its pipelines; one without that name is the user's own.
        pipelines = await http(f'{self.project(repo)}/pipelines?per_page=10', cred['auth'])
        return [{
            'id': pipeline['id'], 'title': pipeline['name'], 'url': pipeline.get('web_url'), 'startedAt': pipeline.get('created_at'),
            **_status_from(pipeline['status'] in ('created', 'pending', 'running', 'preparing', 'waiting_for_resource'), pipeline['status'] == 'success', pipeline['status'] == 'failed'),
        } for pipeline in pipelines if (pipeline.get('name') or '').startswith('cloudhop')]

    async def list_repos(self, cred, account=None):
        return [project['path_with_namespace'] for project in await http(f'{self.API}/projects?membership=true&simple=true&per_page=100&order_by=last_activity_at', cred['auth'])]

    async def access(self, cred, account=None, env=None):
        async def token_info():
            try:
                return await http(f'{self.API}/personal_access_tokens/self', cred['auth'])
            except RepoError:
                return None
        token, projects = await asyncio.gather(token_info(), http(f'{self.API}/projects?membership=true&per_page=100&order_by=last_activity_at', cred['auth']))

        def level(project):
            permissions = project.get('permissions') or {}
            return self.LEVELS.get(max((permissions.get('project_access') or {}).get('access_level') or 0, (permissions.get('group_access') or {}).get('access_level') or 0))
        return {
            'kind': 'code', 'selection': 'selected', 'owner': None,
            'repos': [{'name': project['path_with_namespace'], 'access': level(project)} for project in projects], 'total': len(projects), 'more': len(projects) == 100,
            'permissions': None, 'scopes': (token or {}).get('scopes'), 'expires': (token or {}).get('expires_at'),
            'note': None if token else "GitLab did not report this token's scopes.",
            'manageUrl': 'https://gitlab.com/-/user_settings/personal_access_tokens',
        }


@net.guard('Bitbucket')
class Bitbucket:
    """Bitbucket Cloud, with an Atlassian API token plus the account email (app passwords stop working June 2026)."""
    API = 'https://api.bitbucket.org/2.0'

    async def whoami(self, cred):
        user = await http(f'{self.API}/user', cred['auth'])
        return user.get('username') or user.get('display_name')

    async def repo_info(self, cred, repo):
        data = await http(f'{self.API}/repositories/{repo}', cred['auth'])
        return {'repo': data['full_name'], 'defaultBranch': (data.get('mainbranch') or {}).get('name') or 'main', 'repositoryUuid': data['uuid'], 'workspace': data['workspace']['slug'], 'workspaceUuid': data['workspace']['uuid']}

    async def list_paths(self, cred, repo, info):
        entries = []
        url = f"{self.API}/repositories/{repo}/src/{enc(info['defaultBranch'])}/?max_depth=10&pagelen=100"
        page = 0
        while url and page < MAX_PAGES:
            data = await http(url, cred['auth'])
            entries += [{'path': item['path'], 'size': item.get('size') or 0} for item in data['values'] if item['type'] == 'commit_file']
            url = data.get('next')
            page += 1
        return {'entries': entries, 'truncated': bool(url)}

    async def read_file(self, cred, repo, info, path):
        return await http(f"{self.API}/repositories/{repo}/src/{enc(info['defaultBranch'])}/{enc_path(path)}", cred['auth'], raw=True)

    async def open_change_request(self, cred, repo, info, files, existing, title, description, previous=None):
        number = re.search(r'/pull-requests/(\d+)$', previous or '')
        earlier = number and await _open_request(cred, f'{self.API}/repositories/{repo}/pullrequests/{number.group(1)}', ('state', 'OPEN'),
                                                 lambda old: (old['source']['branch']['name'], old['destination']['branch']['name'] == info['defaultBranch']))
        if earlier:
            branch = earlier['source']['branch']['name']
            # The pull request gives a short hash, and a new commit needs its parent's full one.
            parent = (await http(f"{self.API}/repositories/{repo}/commit/{enc(earlier['source']['commit']['hash'])}", cred['auth']))['hash']
            # Read at the commit: Bitbucket cannot look files up by a branch name with a slash in it.
            _there, files = await _against_branch(self, cred, repo, info, parent, files)
        else:
            head = await http(f"{self.API}/repositories/{repo}/refs/branches/{enc(info['defaultBranch'])}", cred['auth'])
            branch, parent = _branch_name(), head['target']['hash']
        if files:
            form = [('message', title), ('branch', branch), ('parents', parent), *((file['path'], file['content']) for file in files)]
            await http(f'{self.API}/repositories/{repo}/src', cred['auth'], method='POST', form=form)
        if earlier:
            await http(f'{self.API}/repositories/{repo}/pullrequests/{number.group(1)}', cred['auth'], method='PUT', body={'title': earlier['title'], 'description': description})
            return earlier['links']['html']['href']
        request = await http(f'{self.API}/repositories/{repo}/pullrequests', cred['auth'], method='POST', body={
            'title': title, 'description': description, 'source': {'branch': {'name': branch}}, 'destination': {'branch': {'name': info['defaultBranch']}}, 'close_source_branch': True,
        })
        return request['links']['html']['href']

    async def trigger(self, cred, repo, info, inputs):
        await http(f'{self.API}/repositories/{repo}/pipelines/', cred['auth'], method='POST', body={
            'target': {'type': 'pipeline_ref_target', 'ref_type': 'branch', 'ref_name': info['defaultBranch'], 'selector': {'type': 'custom', 'pattern': 'cloudhop'}},
            'variables': _variables(inputs),
        })

    async def runs(self, cred, repo):
        data = await http(f'{self.API}/repositories/{repo}/pipelines/?sort=-created_on&pagelen=10', cred['auth'])
        out = []
        for run in data['values']:
            if ((run.get('target') or {}).get('selector') or {}).get('pattern') != 'cloudhop':
                continue
            state = run.get('state') or {}
            result = (state.get('result') or {}).get('name')
            out.append({'id': run['build_number'], 'title': f"Cloudhop pipeline #{run['build_number']}", 'url': f"https://bitbucket.org/{repo}/pipelines/results/{run['build_number']}", 'startedAt': run.get('created_on'),
                        **_status_from(state.get('name') != 'COMPLETED', result == 'SUCCESSFUL', result == 'FAILED')})
        return out

    async def list_repos(self, cred, account=None):
        return [item['repository']['full_name'] for item in (await http(f'{self.API}/user/permissions/repositories?pagelen=100', cred['auth']))['values']]

    async def access(self, cred, account=None, env=None):
        data, headers = await http(f'{self.API}/user/permissions/repositories?pagelen=100', cred['auth'], with_headers=True)
        scopes = _scopes_from(headers, 'x-oauth-scopes')
        return {
            'kind': 'code', 'selection': 'selected', 'owner': None,
            'repos': [{'name': item['repository']['full_name'], 'access': item.get('permission')} for item in data['values']], 'total': data.get('size', len(data['values'])), 'more': bool(data.get('next')),
            'permissions': None, 'scopes': scopes, 'expires': None,
            'note': "Bitbucket did not report this token's scopes. You can see them where you created it." if scopes is None else None,
            'manageUrl': 'https://id.atlassian.com/manage-profile/security/api-tokens',
        }


def _azure_parts(repo):
    organization, project, name = repo.split('/')
    return organization, project, name, f'https://dev.azure.com/{enc(organization)}/{enc(project)}/_apis'


@net.guard('Azure DevOps')
class Azure:
    """Azure DevOps Services, with a personal access token that has Code (read and write) and Build (read and execute)."""

    async def pipeline_id(self, cred, repo):
        api = _azure_parts(repo)[3]
        pipelines = await http(f'{api}/pipelines?api-version=7.1', cred['auth'])
        return next((pipeline['id'] for pipeline in pipelines['value'] if pipeline['name'] == 'cloudhop'), None)

    async def whoami(self, cred):
        data = await http(f"https://dev.azure.com/{enc(cred['organization'])}/_apis/connectionData", cred['auth'])
        return (data.get('authenticatedUser') or {}).get('providerDisplayName') or cred['organization']

    async def repo_info(self, cred, repo):
        organization, project, name, api = _azure_parts(repo)
        if organization != cred['organization']:
            raise RepoError(400, f"That repo is outside the {cred['organization']} organization this account uses")
        data = await http(f'{api}/git/repositories/{enc(name)}?api-version=7.1', cred['auth'])
        # The organization id is the issuer path in Azure DevOps OIDC tokens.
        connection = await http(f'https://dev.azure.com/{enc(organization)}/_apis/connectionData', cred['auth'])
        return {'repo': repo, 'defaultBranch': (data.get('defaultBranch') or 'refs/heads/main').replace('refs/heads/', ''), 'repositoryId': data['id'], 'organization': organization, 'project': project, 'organizationId': connection.get('instanceId')}

    async def list_paths(self, cred, repo, info):
        api = _azure_parts(repo)[3]
        data = await http(f"{api}/git/repositories/{info['repositoryId']}/items?recursionLevel=Full&versionDescriptor.version={enc(info['defaultBranch'])}&api-version=7.1", cred['auth'])
        return {'entries': [{'path': item['path'].lstrip('/'), 'size': 0} for item in data['value'] if not item.get('isFolder')], 'truncated': False}

    async def read_file(self, cred, repo, info, path):
        api = _azure_parts(repo)[3]
        return await http(f"{api}/git/repositories/{info['repositoryId']}/items?path={enc('/' + path)}&versionDescriptor.version={enc(info['defaultBranch'])}&$format=octetStream&api-version=7.1", cred['auth'], raw=True)

    async def open_change_request(self, cred, repo, info, files, existing, title, description, previous=None):
        organization, project, name, api = _azure_parts(repo)
        requests = f"{api}/git/repositories/{info['repositoryId']}/pullrequests"
        number = re.search(r'/pullrequest/(\d+)$', previous or '')
        earlier = number and await _open_request(cred, f'{requests}/{number.group(1)}?api-version=7.1', ('status', 'active'),
                                                 lambda old: (old['sourceRefName'].removeprefix('refs/heads/'), old['targetRefName'] == f"refs/heads/{info['defaultBranch']}"))
        branch = earlier['sourceRefName'].removeprefix('refs/heads/') if earlier else _branch_name()
        if earlier:
            existing, files = await _against_branch(self, cred, repo, info, branch, files)
        refs = await http(f"{api}/git/repositories/{info['repositoryId']}/refs?filter={enc('heads/' + (branch if earlier else info['defaultBranch']))}&api-version=7.1", cred['auth'])
        if files:
            await http(f"{api}/git/repositories/{info['repositoryId']}/pushes?api-version=7.1", cred['auth'], method='POST', body={
                'refUpdates': [{'name': f'refs/heads/{branch}', 'oldObjectId': refs['value'][0]['objectId']}],
                'commits': [{'comment': title, 'changes': [{'changeType': 'edit' if file['path'] in existing else 'add', 'item': {'path': f"/{file['path']}"}, 'newContent': {'content': file['content'], 'contentType': 'rawtext'}} for file in files]}],
            })
        if earlier:
            await http(f'{requests}/{number.group(1)}?api-version=7.1', cred['auth'], method='PATCH', body={'description': description})
            return previous
        request = await http(f'{requests}?api-version=7.1', cred['auth'], method='POST', body={
            'sourceRefName': f'refs/heads/{branch}', 'targetRefName': f"refs/heads/{info['defaultBranch']}", 'title': title, 'description': description,
        })
        return f"https://dev.azure.com/{enc(organization)}/{enc(project)}/_git/{enc(name)}/pullrequest/{request['pullRequestId']}"

    async def trigger(self, cred, repo, info, inputs):
        name, api = _azure_parts(repo)[2], _azure_parts(repo)[3]
        pipeline = await self.pipeline_id(cred, repo)
        if not pipeline:
            # First run: register .cloudhop/azure-pipelines.yml as a pipeline named "cloudhop".
            created = await http(f'{api}/pipelines?api-version=7.1', cred['auth'], method='POST', body={
                'name': 'cloudhop', 'folder': '\\', 'configuration': {'type': 'yaml', 'path': '/.cloudhop/azure-pipelines.yml', 'repository': {'id': info['repositoryId'], 'name': name, 'type': 'azureReposGit'}},
            })
            pipeline = created['id']
        await http(f'{api}/pipelines/{pipeline}/runs?api-version=7.1', cred['auth'], method='POST', body={
            'resources': {'repositories': {'self': {'refName': f"refs/heads/{info['defaultBranch']}"}}},
            'templateParameters': {'action': inputs['action'], 'cloud': inputs['cloud'], 'source': inputs['source'] or ' ', **({'request': inputs['request']} if inputs.get('request') else {})},
        })

    async def runs(self, cred, repo):
        pipeline = await self.pipeline_id(cred, repo)
        if not pipeline:
            return []
        api = _azure_parts(repo)[3]
        data = await http(f'{api}/pipelines/{pipeline}/runs?api-version=7.1', cred['auth'])
        return [{'id': run['id'], 'title': f"Cloudhop run {run.get('name')}", 'url': ((run.get('_links') or {}).get('web') or {}).get('href'), 'startedAt': run.get('createdDate'),
                 **_status_from(run.get('state') != 'completed', run.get('result') == 'succeeded', run.get('result') == 'failed')} for run in data['value'][:10]]

    async def list_repos(self, cred, account=None):
        data = await http(f"https://dev.azure.com/{enc(cred['organization'])}/_apis/git/repositories?api-version=7.1", cred['auth'])
        return [f"{cred['organization']}/{repo['project']['name']}/{repo['name']}" for repo in data['value']]

    async def access(self, cred, account=None, env=None):
        repos = await self.list_repos(cred)
        return {
            'kind': 'code', 'selection': 'selected', 'owner': cred['organization'],
            'repos': [{'name': name, 'access': None} for name in repos[:100]], 'total': len(repos), 'more': len(repos) > 100,
            'permissions': None, 'scopes': None, 'expires': None,
            'note': 'Azure DevOps does not let a token read its own scopes. You can see them in Azure DevOps under User settings, Personal access tokens.',
            'manageUrl': f"https://dev.azure.com/{enc(cred['organization'])}/_usersSettings/tokens",
        }


ADAPTERS = {'github': GitHub(), 'gitlab': GitLab(), 'bitbucket': Bitbucket(), 'azure': Azure()}


async def read_manifests(adapter, cred, repo, info):
    listing = await adapter.list_paths(cred, repo, info)
    chosen = select_manifests(listing['entries'])

    async def read(path):
        try:
            return {'path': path, 'text': await adapter.read_file(cred, repo, info, path)}
        except Exception:
            return None

    files = await asyncio.gather(*(read(entry['path']) for entry in chosen['selected']))
    warnings = []
    if listing['truncated']:
        warnings.append('Repo is very large, so only part of its file list was read.')
    if chosen['total'] > MAX_FILES:
        warnings.append(f"Read the {MAX_FILES} shallowest of {chosen['total']} manifest files.")
    if None in files:
        warnings.append('Some manifest files could not be downloaded.')
    return {'files': [file for file in files if file], 'warnings': warnings, 'paths': {entry['path'] for entry in listing['entries']}}
