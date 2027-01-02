"""Turns a service map into the files committed to the user's repo, for review in a PR."""
import json
import re

from .analyze import BUILT_IN, STATIC_OUTPUT, starts
from .templates import TEMPLATES

DEPLOYABLE_STORES = {'postgres', 'redis'}
MAX_SERVICES = 11  # The first on 443, the others on 8081 to 8090: the ports the servers' firewalls open.
# Every cloud a project can run on. AWS and GCP trust the CI's OIDC token; the rest are reached over SSH with a key the
# user keeps in CI secrets, and DigitalOcean and Hetzner also with a scoped API token there (see SSH_SETUP).
CLOUD_KINDS = ('aws', 'gcp', 'digitalocean', 'hetzner', 'hostinger')
SSH_CLOUDS = {'digitalocean', 'hetzner', 'hostinger'}
CLOUD_TITLES = {'aws': 'AWS', 'gcp': 'GCP', 'digitalocean': 'DigitalOcean', 'hetzner': 'Hetzner', 'hostinger': 'Hostinger'}


def deploy_issues(service_map):
    issues = []
    if not service_map['services']:
        issues.append('No runnable service was found.')
    for store in service_map['datastores']:
        if store['kind'] not in DEPLOYABLE_STORES and not store['local']:
            issues.append(f"{store['kind']} cannot be deployed yet. Postgres and Redis work.")
    for service in service_map['services']:
        if service['runtime'] not in BUILT_IN and not service['hasDockerfile']:
            issues.append(f"{service['path']} needs a Dockerfile, because {service['runtime']} has no built-in build support.")
        elif not starts(service):
            how = 'a start script to its package.json' if service['runtime'] == 'node' else 'a Procfile with a "web:" line'
            issues.append(f"{service['path']} does not say how it starts. Add {how}, or a Dockerfile.")
    if len(service_map['services']) > MAX_SERVICES:
        issues.append(f"{len(service_map['services'])} apps were found, and one server can run {MAX_SERVICES}. Split the repo, or connect only part of it.")
    names = set()
    for service in app_services(service_map):
        if service['name'] in names:
            issues.append(f"Multiple service paths generate the Compose name {service['name']}. Rename one directory before installing.")
        names.add(service['name'])
    return issues


def _slug(text):
    return re.sub(r'^-|-$', '', re.sub(r'[^a-z0-9]+', '-', text.lower()))


def _base36(number):
    digits = '0123456789abcdefghijklmnopqrstuvwxyz'
    out = ''
    while True:
        number, rest = divmod(number, 36)
        out = digits[rest] + out
        if number == 0:
            return out


def project_slug(repo):
    """Short and unique per repo, so two projects named "app" under different owners never share cloud names."""
    value = 2166136261  # 32-bit FNV-1a, same result as the original JavaScript.
    for char in repo.lower():
        code = ord(char)
        if code > 0xFFFF:
            code = 0xD800 + ((code - 0x10000) >> 10)
        value = ((value ^ code) * 16777619) & 0xFFFFFFFF
    name = re.sub(r'-$', '', _slug(repo.split('/')[-1])[:16])
    return f'{name}-{_base36(value)[:4]}'


def resource_name(repo):
    return f'cloudhop-{project_slug(repo)}'


def _service_port(service):
    if service.get('port'):
        return service['port']
    if service['kind'] == 'static':
        return 80
    return 8000 if service['runtime'] == 'python' else 3000


PYTHON_START = {
    'FastAPI': lambda port: f'["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "{port}"]',
    'Flask': lambda port: f'["flask", "run", "--host", "0.0.0.0", "--port", "{port}"]',
    'Django': lambda port: f'["python", "manage.py", "runserver", "0.0.0.0:{port}"]',
}


def _node_build(service, build):
    """The lines that install and build a Node app. An app in a workspace needs the whole repo: its packages live there."""
    workspace, path = service.get('workspace'), service['path']
    if not workspace:
        return f'WORKDIR /app\nCOPY . .\nRUN npm ci || npm install\nRUN {build}\n', '/app'
    manager = workspace['manager']
    install = 'npm ci || npm install' if manager == 'npm' else f'corepack enable && {manager} install'
    if workspace['turbo']:
        build = f'npx turbo run build --filter=./{path}'
    elif manager == 'pnpm':
        build = f'pnpm --filter "./{path}..." run --if-present build'
    else:
        # npm builds in the order package.json lists, which can put an app before a package it needs. The root's own
        # build script knows the order, but may leave this app out.
        steps = [f'npm --prefix {folder} run build --if-present' for folder in workspace['order']]
        build = f'npm run build && {steps[-1]}' if workspace['rootBuild'] else ' && '.join(steps)
    # Yarn 2 and later may install without node_modules (Plug'n'Play), where npm, npx and node find no packages.
    linker = 'ENV YARN_NODE_LINKER=node-modules\n' if manager == 'yarn' else ''
    return f'WORKDIR /app\nCOPY . .\n{linker}RUN {install}\nRUN {build}\nWORKDIR /app/{path}\n', f'/app/{path}'


def dockerfile_for(service):
    port = _service_port(service)
    review = '# Generated by Cloudhop. Check the start command before merging.\n'
    if service.get('framework') == 'HTML':
        site = '/usr/share/nginx/html'
        return f'{review}FROM nginx:alpine\nCOPY . {site}\nRUN rm -rf {site}/.[!.]* {site}/Dockerfile\nEXPOSE 80\n'
    if service['kind'] == 'static':
        build, folder = _node_build(service, 'npm run build')
        output = STATIC_OUTPUT.get(service.get('framework'), 'dist')
        if output:
            output = f'{folder}/{output}'
        else:
            build, output = f'{build}RUN cp -r "$(dirname "$(find dist -name index.html | head -1)")" /site\n', '/site'
        return f'{review}FROM node:22-slim AS build\n{build}\nFROM nginx:alpine\nCOPY --from=build {output} /usr/share/nginx/html\nEXPOSE 80\n'
    start = json.dumps([part.replace('{port}', str(port)) for part in service['start']], ensure_ascii=False) if service.get('start') else None
    if service['runtime'] == 'python':
        start = start or PYTHON_START.get(service.get('framework'), PYTHON_START['FastAPI'])(port)
        wanted = service.get('requirements') or 'requirements.txt'
        install = 'if [ -f requirements.txt ]; then pip install -r requirements.txt; else pip install .; fi' if wanted == 'requirements.txt' else f'pip install -r {wanted}'
        server = 'RUN pip install gunicorn\n' if start.startswith('["gunicorn"') else ''
        return f'{review}FROM python:3.12-slim\nWORKDIR /app\nCOPY . .\nRUN {install}\n{server}ENV PORT={port}\nEXPOSE {port}\nCMD {start}\n'
    build, _folder = _node_build(service, 'npm run build --if-present')
    npm_start = '["npm", "start"]'
    return f'{review}FROM node:22-slim\n{build}ENV PORT={port}\nEXPOSE {port}\nCMD {npm_start if start is None else start}\n'


# Frameworks that render the pages people open, so they get the main address before an API.
PAGES = {'Next.js', 'Nuxt', 'Remix', 'SvelteKit', 'Streamlit'}


def app_services(service_map):
    # The first one gets the main address: an app that renders pages, then a backend, then a static frontend.
    ordered = sorted(service_map['services'], key=lambda service: 0 if service['framework'] in PAGES and service['kind'] == 'web' else 1 if service['kind'] == 'web' else 2)
    return [{
        'name': 'app' if service['path'] == '.' else f"app-{_slug(service['path'])}",
        'path': service['path'],
        'port': _service_port(service),
        'publicPort': 80 if index == 0 else 8080 + index,
    } for index, service in enumerate(ordered)]


CADDY_IMAGE = 'caddy:2.11.6'


def caddyfile_for(service_map):
    """Caddy gets a certificate for the server's name and forwards to each app. SITE_HOST comes from .env."""
    blocks = ['# Generated by Cloudhop. HTTPS for every app; plain HTTP only redirects.']
    for service in app_services(service_map):
        address = '{$SITE_HOST}' if service['publicPort'] == 80 else f"{{$SITE_HOST}}:{service['publicPort']}"
        blocks.append(f"{address} {{\n\treverse_proxy {service['name']}:{service['port']}\n}}")
    return '\n\n'.join(blocks) + '\n'


def compose_for(service_map):
    kinds = {store['kind'] for store in service_map['datastores']}
    has_postgres, has_redis = 'postgres' in kinds, 'redis' in kinds
    depends_on = (['      db: {condition: service_healthy}'] if has_postgres else []) + (['      redis: {condition: service_started}'] if has_redis else [])
    shared = {service['path'] for service in service_map['services'] if service.get('workspace')}
    # postgresql:// and not postgres://, which SQLAlchemy refuses.
    env = (['      DATABASE_URL: postgresql://app:${DB_PASSWORD}@db:5432/app'] if has_postgres else []) + (['      REDIS_URL: redis://redis:6379'] if has_redis else [])
    services = app_services(service_map)
    # Apps are reachable only through Caddy, which serves HTTPS. No app port is published.
    published = ['"80:80"', '"443:443"', *(f"\"{service['publicPort']}:{service['publicPort']}\"" for service in services if service['publicPort'] != 80)]
    lines = ['# Generated by Cloudhop.', 'services:',
             '  proxy:',
             f'    image: {CADDY_IMAGE}',
             '    restart: unless-stopped',
             '    environment:',
             '      SITE_HOST: ${SITE_HOST}',  # Only this: the app's secrets are not the proxy's business.
             f"    ports: [{', '.join(published)}]",
             '    volumes: [./Caddyfile:/etc/caddy/Caddyfile:ro, caddy:/data]',
             f"    depends_on: [{', '.join(service['name'] for service in services)}]"]
    for service in services:
        context = './src' if service['path'] == '.' else './src/' + service['path']
        if not re.fullmatch(r'[\w./-]+', context):
            context = json.dumps(context, ensure_ascii=False)
        lines += [
            f"  {service['name']}:",
            *(['    build:', '      context: ./src', f"      dockerfile: {service['path']}/Dockerfile"] if service['path'] in shared else [f'    build: {context}']),
            '    restart: unless-stopped',
            '    env_file: .env',
            '    environment:',
            f"      PORT: \"{service['port']}\"",  # Wins over a PORT in .env, which would leave the proxy on the wrong port.
            *env,
        ]
        if depends_on:
            lines += ['    depends_on:', *depends_on]
    if has_postgres:
        lines += [
            '  db:',
            '    image: postgres:16',
            '    restart: unless-stopped',
            '    environment:',
            '      POSTGRES_USER: app',
            '      POSTGRES_DB: app',
            '      POSTGRES_PASSWORD: ${DB_PASSWORD}',
            '    volumes: [db:/var/lib/postgresql/data]',
            '    healthcheck:',
            '      test: [CMD, pg_isready, -U, app]',
            '      interval: 5s',
            '      retries: 20',
        ]
    if has_redis:
        lines += ['  redis:', '    image: redis:7', '    restart: unless-stopped', '    volumes: [redis:/data]']
    lines += ['volumes:', '  caddy:', *(['  db:'] if has_postgres else []), *(['  redis:'] if has_redis else [])]
    return '\n'.join(lines) + '\n'


def cloud_config(cloud, data, repo):
    """Role, pool and service account are named per project, so several projects can share one cloud account."""
    name = project_slug(repo)
    if cloud == 'digitalocean':
        return {'region': data.get('region'), 'size': 's-1vcpu-1gb'}
    if cloud == 'hetzner':
        return {'region': data.get('region'), **({'serverType': data['serverType']} if data.get('serverType') else {})}
    if cloud == 'hostinger':
        return {'host': data.get('host'), 'user': data.get('user') or 'root'}
    if cloud == 'aws':
        return {
            'region': data.get('region'),
            'accountId': data.get('accountId'),
            'roleArn': f"arn:aws:iam::{data.get('accountId')}:role/cloudhop-{name}-deploy",
            'stateBucket': f"cloudhop-state-{data.get('accountId')}",
        }
    return {
        'region': data.get('region'),
        'projectId': data.get('projectId'),
        'projectNumber': data.get('projectNumber'),
        'workloadIdentityProvider': f"projects/{data.get('projectNumber')}/locations/global/workloadIdentityPools/ch-{name}/providers/ci",
        'serviceAccount': f"ch-{name}@{data.get('projectId')}.iam.gserviceaccount.com",
        'stateBucket': f"{data.get('projectId')}-cloudhop-state",
    }


# Which CI identity the clouds trust. Each CI issues its own OIDC tokens; AWS and GCP accept a
# token only from this repo (and branch or environment where the CI puts that in the token).
SAFE = re.compile(r'^[\w.\-/{}:*@ ]+$', re.ASCII)


def trust_for(provider, info):
    if provider == 'github':
        # GitHub has two forms of this name; the route asks which one the repo uses (GitHub.subject_prefix).
        subject = f"{info.get('subjectPrefix') or 'repo:' + info['repo']}:environment:cloudhop"
        trust = {'issuer': 'token.actions.githubusercontent.com', 'gcpIssuer': 'https://token.actions.githubusercontent.com', 'awsAudience': 'sts.amazonaws.com', 'gcpAudience': '', 'subject': subject, 'gcpCondition': f"assertion.sub == '{subject}'"}
    elif provider == 'gitlab':
        subject = f"project_path:{info['repo']}:ref_type:branch:ref:{info['defaultBranch']}"
        trust = {'issuer': 'gitlab.com', 'gcpIssuer': 'https://gitlab.com/', 'awsAudience': 'https://gitlab.com', 'gcpAudience': 'https://gitlab.com', 'subject': subject, 'gcpCondition': f"assertion.sub == '{subject}'"}
    elif provider == 'bitbucket':
        issuer = f"api.bitbucket.org/2.0/workspaces/{info['workspace']}/pipelines-config/identity/oidc"
        audience = f"ari:cloud:bitbucket::workspace/{re.sub(r'[{}]', '', info['workspaceUuid'])}"
        trust = {'issuer': issuer, 'gcpIssuer': f'https://{issuer}', 'awsAudience': audience, 'gcpAudience': audience, 'subject': f"{info['repositoryUuid']}*", 'gcpCondition': f"assertion.sub.startsWith('{info['repositoryUuid']}')"}
    elif provider == 'azure':
        subject = f"sc://{info['organization']}/{info['project']}/cloudhop"
        issuer = f"vstoken.dev.azure.com/{info['organizationId']}"
        trust = {'issuer': issuer, 'gcpIssuer': f'https://{issuer}', 'awsAudience': 'api://AzureADTokenExchange', 'gcpAudience': 'api://AzureADTokenExchange', 'subject': subject, 'gcpCondition': f"assertion.sub == '{subject}'"}
    else:
        raise ValueError(f'Unknown provider {provider}')
    # These values go into a CloudFormation file and a shell script, so refuse anything that could break out.
    for value in (trust['issuer'], trust['awsAudience'], trust['gcpAudience'], trust['subject']):
        if value and not SAFE.fullmatch(value):  # fullmatch: Python's $ would also accept a trailing newline.
            raise ValueError('Repository details contain characters Cloudhop cannot put in a setup file')
    return trust


def _ipv4(value):
    return _matches(r'(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)', value)


def _matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value, re.ASCII) is not None


def validate_cloud_input(cloud, data):
    """These values end up in generated files and scripts, so only safe characters pass."""
    data = data if isinstance(data, dict) else {}
    if cloud == 'digitalocean':
        return _matches(r'[a-z]{3}\d', data.get('region'))
    if cloud == 'hetzner':
        return _matches(r'[a-z]{3}\d?', data.get('region')) and (not data.get('serverType') or _matches(r'[a-z0-9-]{2,20}', data['serverType']))
    if cloud == 'hostinger':
        # A public IPv4 address: it goes into the repo's config and an ssh command line, and the site's https
        # address (<ip>.sslip.io) is built from it, so a host name would give a name that points nowhere.
        return _ipv4(data.get('host')) and (not data.get('user') or _matches(r'[a-z_][a-z0-9_-]{0,31}', data['user']))
    # Each cloud's own form, so a region of the other one or a zone (us-central1-a) is caught here and not in the deploy.
    compass = '(?:north|south|east|west|central|northeast|northwest|southeast|southwest)'
    if cloud == 'aws':
        return _matches(rf'(?:us|eu|ap|sa|ca|af|me|il|mx)-{compass}-\d', data.get('region')) and _matches(r'\d{12}', data.get('accountId'))
    if cloud == 'gcp':
        return _matches(rf'(?:us|europe|asia|australia|southamerica|northamerica|me|africa)-{compass}\d{{1,2}}', data.get('region')) and _matches(r'[a-z][a-z0-9-]{4,28}[a-z0-9]', data.get('projectId')) and _matches(r'\d{6,20}', data.get('projectNumber'))
    return False


# What the setup files grant, in plain words. Keep in step with bootstrap-aws.yml and bootstrap-gcp.sh.
CLOUD_GRANTS = {
    'aws': [
        ['EC2', 'Create servers, disks, networks and firewalls. Stop, delete or open up only ones tagged for this project.'],
        ['Systems Manager', "Run commands only on this project's server, and read Amazon's public image ids."],
        ['S3', "Only this project's buckets and the shared cloudhop-state bucket."],
        ['IAM', "Only this project's server role, capped by a boundary at Systems Manager and its own bucket. It cannot change its own role."],
        ['Billing', 'Read month-to-date cost and credits.'],
    ],
    'gcp': [
        ['Compute Admin', 'Create, change and delete VMs, disks, networks and firewalls anywhere in the project. Use a project that holds only Cloudhop apps.'],
        ['Storage', "Only this app's data bucket and the shared state bucket."],
        ['Service Account User', "Run VMs only as this app's own server account."],
        ['IAP tunnel and OS Admin Login', "Reach VMs through IAP, and sign in only to this app's server."],
    ],
    'digitalocean': [
        ['Droplets', 'Create, read and delete servers. DigitalOcean tokens cannot be limited to one project, so the token reaches every droplet in the account or team. Use one that holds only Cloudhop apps.'],
        ['Firewalls, SSH keys, tags', 'Create and read. The firewall is deleted with the app.'],
        ['Where the token lives', 'Only in your CI secrets, with an expiry date. Cloudhop never sees it. Revoke it in DigitalOcean to cut access at once.'],
    ],
    'hetzner': [
        ['Servers, firewalls, SSH keys', 'Read and write in one Hetzner Cloud project. Use a project that holds only Cloudhop apps.'],
        ['Where the token lives', 'Only in your CI secrets. Cloudhop never sees it. Delete it in the Hetzner console to cut access at once.'],
    ],
    'hostinger': [
        ['SSH', 'Root (or passwordless sudo) sign-in to this one server with the Cloudhop key from your CI secrets.'],
        ['No API token', "Cloudhop never buys, cancels or deletes the server. Destroy stops the app and leaves the server and its data."],
    ],
}
# Which saved account a project's cloud setup belongs to.
CLOUD_KEYS = {'aws': 'accountId', 'gcp': 'projectId', 'digitalocean': 'region', 'hetzner': 'region', 'hostinger': 'host'}


def cloud_account(kind, body):
    """What a saved cloud account holds, and its default label. Never a key: those stay in the user's CI."""
    if kind == 'aws':
        return {'accountId': body['accountId'], 'region': body['region']}, f"AWS {body['accountId']}"
    if kind == 'gcp':
        return {'projectId': body['projectId'], 'projectNumber': body['projectNumber'], 'region': body['region']}, f"GCP {body['projectId']}"
    if kind == 'hostinger':
        return {'host': body['host'], 'user': body.get('user') or 'root'}, f"Hostinger {body['host']}"
    return ({'region': body['region'], **({'serverType': body['serverType']} if body.get('serverType') else {})},
            f"{CLOUD_TITLES[kind]} {body['region']}")


# The setup for clouds without CI sign-in: an SSH key and, where the cloud has an API, a scoped token, both kept as
# CI secrets. A text file of steps rather than a script, so nothing runs with the user's credentials unread.
SECRET_PLACES = {
    # Environment secrets, not repository secrets: only the default branch may use the cloudhop environment,
    # so a pushed branch cannot read these.
    'github': 'In GitHub: repo Settings, Environments, cloudhop (create it if it is missing), Add environment secret. '
              'Do not use repository secrets: any branch can read those.',
    'gitlab': 'In GitLab: Settings, CI/CD, Variables. Mark them Protected and Masked (the base64 key is one line, so it can be masked).',
    'bitbucket': 'In Bitbucket: Repository settings, Repository variables. Tick Secured.',
    'azure': 'In Azure DevOps: edit the cloudhop pipeline, Variables. Tick Keep this value secret.',
}
TOKEN_STEPS = {
    'digitalocean': ('DIGITALOCEAN_TOKEN', 'Create a DigitalOcean API token: API, Generate New Token, Custom Scopes, with an expiry date. Scopes: '
                     'droplet create, read, delete; firewall create, read, delete; ssh_key create, read; tag create, read. '
                     'DigitalOcean tokens reach every droplet in the account or team, so use one that holds only Cloudhop apps.'),
    'hetzner': ('HCLOUD_TOKEN', 'In the Hetzner Cloud console, open a project that holds only Cloudhop apps, then Security, API tokens, '
                'Generate API token, Read & Write. The token reaches every server in that project.'),
}


def ssh_setup(cloud, repo, data, provider):
    name = project_slug(repo)
    key = f'cloudhop-{name}'
    steps = [
        f'Make an SSH key for Cloudhop, with no passphrase:\n   ssh-keygen -t ed25519 -N "" -C {key} -f {key}\n'
        f'   This makes {key} (private) and {key}.pub (public).',
    ]
    secrets = [f'CLOUDHOP_SSH_KEY: the private key as one line of base64. Get it with: base64 -w0 {key}  (on macOS: base64 -i {key})']
    if cloud in TOKEN_STEPS:
        secret, how = TOKEN_STEPS[cloud]
        steps.append(how)
        secrets.append(f'{secret}: the token from step 2.')
    else:
        steps.append(f"In Hostinger's hPanel, open the server {data.get('host')}, then SSH keys, and add the contents of {key}.pub. "
                     'Open ports 22, 80, 443 and 8081-8090 in its firewall. The server must run Debian or Ubuntu, and the user '
                     f"{data.get('user') or 'root'} must be root or have passwordless sudo. Cloudhop never buys, cancels or deletes the server.")
    steps.append(SECRET_PLACES.get(provider, SECRET_PLACES['github']) + ' Add:\n' + '\n'.join(f'   - {item}' for item in secrets))
    steps.append(f'Delete {key} from your computer once it is saved as a secret. Keep {key}.pub if you like: it is public.')
    body = '\n\n'.join(f'{index}. {text}' for index, text in enumerate(steps, 1))
    return (f'Cloudhop setup for {repo} on {CLOUD_TITLES[cloud]}\n\n'
            f'{CLOUD_TITLES[cloud]} has no keyless sign-in for CI jobs, so the pipeline in your repo uses secrets you keep in your CI. '
            'They never reach Cloudhop.\n\n' + body + '\n\nThen open the install pull request from Cloudhop, merge it and run Verify.\n')



def projects_using_cloud(account, projects):
    """Projects whose setup targets this cloud account. `account['data']` and `project['clouds']` are parsed."""
    key = CLOUD_KEYS[account['kind']]
    return [project for project in projects if (project['clouds'].get(account['kind']) or {}).get(key) == account['data'].get(key)]


def cloud_access(account, projects, reports):
    """What the setup file grants, which repos' CI can use the account, and the latest live permission check."""
    using = projects_using_cloud(account, projects)
    repo_of = {project['id']: project['repo'] for project in using}
    checks = [report for report in reports
              if report.get('event') == 'access' and report.get('cloud') == account['kind'] and report.get('projectId') in repo_of and isinstance(report.get('checks'), list)]
    last = max(checks, key=lambda report: report['at'], default=None)
    return {
        'kind': 'cloud',
        'grants': CLOUD_GRANTS[account['kind']],
        'repos': [project['repo'] for project in using],
        'live': {'at': last['at'], 'repo': repo_of[last['projectId']], 'checks': [{'action': str(check.get('action')), 'allowed': check.get('allowed') is True} for check in last['checks'] if isinstance(check, dict)]} if last else None,
    }


def bootstrap_for(cloud, repo, data, trust, provider='github'):
    if cloud in SSH_CLOUDS:
        return ssh_setup(cloud, repo, data, provider)
    name = project_slug(repo)
    replacements = {
        '__REPO__': repo, '__NAME__': name, '__ISSUER__': trust['issuer'], '__GCP_ISSUER__': trust['gcpIssuer'],
        '__AWS_AUDIENCE__': trust['awsAudience'], '__GCP_AUDIENCE__': trust['gcpAudience'], '__SUBJECT__': trust['subject'], '__GCP_CONDITION__': trust['gcpCondition'],
    }

    def fill(template):
        for key, value in replacements.items():
            template = template.replace(key, value)
        return template

    if cloud == 'aws':
        return fill(TEMPLATES['bootstrap-aws.yml'])
    return fill(TEMPLATES['bootstrap-gcp.sh']).replace('__PROJECT__', data['projectId']).replace('__REGION__', data['region'])


# Where each provider's CI reads its pipeline. GitLab and Bitbucket use one file at the repo root,
# so an existing one is left alone and the PR explains what to add.
CI_FILES = {
    'github': [{'path': '.github/workflows/cloudhop.yml', 'template': 'workflow.yml'}],
    'gitlab': [{'path': '.gitlab-ci.yml', 'template': 'gitlab-ci.yml', 'fallback': '.cloudhop/gitlab-ci.yml', 'note': 'This repo already has .gitlab-ci.yml. Add `include: { local: .cloudhop/gitlab-ci.yml }` to it. The Cloudhop job only runs when Cloudhop starts a pipeline.'}],
    'bitbucket': [{'path': 'bitbucket-pipelines.yml', 'template': 'bitbucket-pipelines.yml', 'fallback': '.cloudhop/bitbucket-pipelines.yml', 'note': 'This repo already has bitbucket-pipelines.yml. Copy the `custom: cloudhop` pipeline from .cloudhop/bitbucket-pipelines.yml into it.'}],
    'azure': [{'path': '.cloudhop/azure-pipelines.yml', 'template': 'azure-pipelines.yml'}],
}


def install_files(repo, service_map, clouds, cloudhop_url, provider='github', existing_paths=frozenset()):
    services = app_services(service_map)
    by_path = {service['path']: service for service in service_map['services']}
    config = {
        'name': resource_name(repo),
        'repo': repo,
        'cloudhopUrl': cloudhop_url,
        'hasPostgres': any(store['kind'] == 'postgres' for store in service_map['datastores']),
        'services': services,
        'clouds': clouds,
    }
    notes = []
    files = []
    for ci in CI_FILES[provider]:
        taken = bool(ci.get('fallback')) and ci['path'] in existing_paths
        files.append({'path': ci['fallback'] if taken else ci['path'], 'content': TEMPLATES[ci['template']]})
        if taken:
            notes.append(ci['note'])
    if provider != 'github':
        files.append({'path': '.cloudhop/ci.sh', 'content': TEMPLATES['ci.sh'], 'executable': True})
    files += [
        {'path': '.cloudhop/run.sh', 'content': TEMPLATES['run.sh'], 'executable': True},
        {'path': '.cloudhop/config.json', 'content': json.dumps(config, indent=2, ensure_ascii=False) + '\n'},
        {'path': '.cloudhop/compose.yml', 'content': compose_for(service_map)},
        {'path': '.cloudhop/Caddyfile', 'content': caddyfile_for(service_map)},
        {'path': '.cloudhop/infra/aws/main.tf', 'content': TEMPLATES['aws.tf']},
        {'path': '.cloudhop/infra/gcp/main.tf', 'content': TEMPLATES['gcp.tf']},
    ]
    for service in services:
        source = by_path[service['path']]
        if not source['hasDockerfile']:
            files.append({'path': 'Dockerfile' if service['path'] == '.' else f"{service['path']}/Dockerfile", 'content': dockerfile_for(source)})
    return {'files': files, 'notes': notes}
