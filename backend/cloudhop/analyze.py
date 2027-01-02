"""Turns manifest files into a provider-neutral service map. Pure: no network.

Repo content is untrusted, so it is only ever matched against fixed tables.
"""
import json
import re


def _keep(service, why):
    # A hosted backend the app calls over the network: it keeps working from any host once its variables move.
    return {'binding': {'service': service, 'tier': 'auto', 'why': why}}


CONVEX = _keep('Convex', 'Functions and data stay on Convex. A build that runs convex deploy needs CONVEX_DEPLOY_KEY as a secret on the new host')
SUPABASE = _keep('Supabase', 'Keeps calling Supabase. Move its URL and anon key; the service_role key stays a server-only secret')
APPWRITE = _keep('Appwrite', 'Keeps calling Appwrite. Add the new domain as a web platform in the Appwrite project')
POCKETBASE = _keep('PocketBase', 'Keeps calling your PocketBase server, which runs on any host with a persistent disk')


def _code(service, why):
    return {'binding': {'service': service, 'tier': 'code', 'why': why}}


def _redesign(service, why):
    return {'binding': {'service': service, 'tier': 'redesign', 'why': why}}


def _blocked(service, why):
    return {'binding': {'service': service, 'tier': 'blocked', 'why': why}}


def _web(framework):
    return {'framework': framework, 'kind': 'web'}


def _static(framework):
    return {'framework': framework, 'kind': 'static'}


NODE_DEPS = {
    'next': _web('Next.js'), 'nuxt': _web('Nuxt'), 'express': _web('Express'), 'fastify': _web('Fastify'),
    '@nestjs/core': _web('NestJS'), 'hono': _web('Hono'), 'koa': _web('Koa'), '@remix-run/node': _web('Remix'),
    '@angular/core': _static('Angular'), '@vue/cli-service': _static('Vue CLI'),
    'vite': _static('Vite'), 'astro': _static('Astro'), 'react-scripts': _static('Create React App'),
    'pg': {'datastore': 'postgres'}, 'postgres': {'datastore': 'postgres'}, 'mysql': {'datastore': 'mysql'},
    'mysql2': {'datastore': 'mysql'}, 'mongoose': {'datastore': 'mongodb'}, 'mongodb': {'datastore': 'mongodb'},
    'redis': {'datastore': 'redis'}, 'ioredis': {'datastore': 'redis'},
    'better-sqlite3': {'datastore': 'sqlite'}, 'sqlite3': {'datastore': 'sqlite'},
    'bullmq': {'datastore': 'redis', 'worker': True}, 'bull': {'datastore': 'redis', 'worker': True},
    'aws-sdk': _code('AWS SDK v2', 'Calls need review for AWS-only services'),
    '@aws-sdk/client-s3': _code('S3 SDK', 'Swap client or use S3-compatible endpoint'),
    '@aws-sdk/client-sqs': _code('SQS', 'Replace with target queue service'),
    '@aws-sdk/client-sns': _code('SNS', 'Replace with target pub/sub service'),
    '@aws-sdk/client-ses': _code('SES', 'Change email provider; sender reputation does not move'),
    '@aws-sdk/client-bedrock-runtime': _code('Bedrock', 'Swap model client'),
    '@aws-sdk/client-secrets-manager': _code('Secrets Manager', 'Read secrets from environment instead'),
    '@aws-sdk/client-dynamodb': _redesign('DynamoDB', 'No equal API elsewhere; data model must change'),
    '@aws-sdk/client-cognito-identity-provider': _redesign('Cognito', 'User pools have no direct equal elsewhere'),
    '@aws-sdk/client-sfn': _redesign('Step Functions', 'Workflows must be rebuilt'),
    '@aws-sdk/client-kms': _blocked('KMS', 'Keys cannot be exported; re-encrypt data'),
    '@google-cloud/storage': _code('Cloud Storage SDK', 'Swap client'),
    '@google-cloud/pubsub': _code('Pub/Sub', 'Replace with target queue service'),
    '@google-cloud/vertexai': _code('Vertex AI', 'Swap model client'),
    '@google-cloud/firestore': _redesign('Firestore', 'No equal API elsewhere; data model must change'),
    'firebase-admin': _redesign('Firebase', 'Auth and Firestore have no direct equal elsewhere'),
    '@google-cloud/bigquery': _redesign('BigQuery', 'Queries and pipelines must be rebuilt'),
    '@azure/storage-blob': _code('Blob Storage SDK', 'Swap client'),
    '@azure/service-bus': _code('Service Bus', 'Replace with target queue service'),
    '@azure/cosmos': _redesign('Cosmos DB', 'No equal API elsewhere; data model must change'),
    'convex': CONVEX, '@supabase/supabase-js': SUPABASE, '@supabase/ssr': SUPABASE, 'appwrite': APPWRITE, 'node-appwrite': APPWRITE, 'pocketbase': POCKETBASE,
    'firebase': _keep('Firebase client', 'Keeps calling Firebase. Add the new domain to Authentication, Authorized domains'),
    '@nhost/nhost-js': _keep('Nhost', 'Keeps calling Nhost. Add the new domain to its allowed redirect URLs'),
}

PYTHON_DEPS = {
    'django': _web('Django'), 'flask': _web('Flask'), 'fastapi': _web('FastAPI'), 'streamlit': _web('Streamlit'),
    'psycopg': {'datastore': 'postgres'}, 'psycopg2': {'datastore': 'postgres'},
    'psycopg2-binary': {'datastore': 'postgres'}, 'asyncpg': {'datastore': 'postgres'},
    'pymysql': {'datastore': 'mysql'}, 'mysqlclient': {'datastore': 'mysql'}, 'aiomysql': {'datastore': 'mysql'},
    'pymongo': {'datastore': 'mongodb'}, 'motor': {'datastore': 'mongodb'},
    'redis': {'datastore': 'redis'}, 'rq': {'datastore': 'redis', 'worker': True}, 'celery': {'worker': True},
    'boto3': _code('AWS SDK', 'Calls need review for AWS-only services'),
    'google-cloud-storage': _code('Cloud Storage SDK', 'Swap client'),
    'google-cloud-pubsub': _code('Pub/Sub', 'Replace with target queue service'),
    'google-cloud-firestore': _redesign('Firestore', 'No equal API elsewhere; data model must change'),
    'google-cloud-bigquery': _redesign('BigQuery', 'Queries and pipelines must be rebuilt'),
    'firebase-admin': _redesign('Firebase', 'Auth and Firestore have no direct equal elsewhere'),
    'azure-storage-blob': _code('Blob Storage SDK', 'Swap client'),
    'azure-cosmos': _redesign('Cosmos DB', 'No equal API elsewhere; data model must change'),
    'convex': CONVEX, 'supabase': SUPABASE, 'appwrite': APPWRITE, 'pocketbase': POCKETBASE,
}

COMPOSE_IMAGES = {
    'postgres': 'postgres', 'postgis': 'postgres', 'mysql': 'mysql', 'mariadb': 'mysql', 'redis': 'redis', 'valkey': 'redis',
    'mongo': 'mongodb', 'minio': 'objects', 'rabbitmq': 'rabbitmq', 'elasticsearch': 'elasticsearch', 'kafka': 'kafka',
}

OTHER_RUNTIMES = {
    'pom.xml': 'java', 'build.gradle': 'java', 'build.gradle.kts': 'java', 'go.mod': 'go',
    'Gemfile': 'ruby', 'Cargo.toml': 'rust', 'composer.json': 'php',
}
ENV_FILES = {'.env.example', '.env.sample', '.env.template'}  # Never a real .env: it holds secrets.
COMPOSE_FILES = {'docker-compose.yml', 'docker-compose.yaml', 'compose.yml', 'compose.yaml'}

MANIFESTS = {'package.json', 'pnpm-workspace.yaml', 'requirements.txt', 'pyproject.toml', 'schema.prisma', 'Dockerfile', 'Procfile', *ENV_FILES, *COMPOSE_FILES, *OTHER_RUNTIMES}
SPLIT_REQUIREMENTS = re.compile(r'(^|/)requirements/(base|common|main|prod|production)\.txt$')
# Read only to find how a Python app starts, never to run it.
ENTRY_FILES = {'main.py', 'app.py', 'server.py', 'manage.py', 'streamlit_app.py'}
MAX_ENTRY_FILES = 10
BUILT_IN = ('node', 'python', 'static')  # Runtimes generate.dockerfile_for can write a Dockerfile for.
# Where each static framework's build puts the site. Angular's folder is named after the project, so it is looked up.
STATIC_OUTPUT = {'Create React App': 'build', 'SvelteKit': 'build', 'Angular': None}

SKIP = re.compile(r'(^|/)(node_modules|vendor|dist|build|tests?|__tests__|fixtures|\.[^/]+)/')
SIDE = re.compile(r'(^|/)(examples?|samples?|docs)/')  # Skipped unless the repo has nothing else.
MAX_FILES = 40  # Files read per analysis, so one repo cannot make Cloudhop download thousands of files.
MAX_BYTES = 200_000
SCHEMES = {'postgres://': 'postgres', 'postgresql://': 'postgres', 'mysql://': 'mysql', 'mongodb://': 'mongodb', 'redis://': 'redis', 'rediss://': 'redis', 'mongodb+srv://': 'mongodb'}


PLAIN_PATH = re.compile(r'[A-Za-z0-9_./-]+')  # Safe to write in a Dockerfile command.
PRISMA = {'postgresql': 'postgres', 'postgres': 'postgres', 'mysql': 'mysql', 'mongodb': 'mongodb', 'sqlite': 'sqlite'}
# Frameworks whose build output starts the same way in every project, for a package.json without a start script.
NODE_START = {'Next.js': ['npx', 'next', 'start'], 'Nuxt': ['node', '.output/server/index.mjs']}


def _base_name(path):
    return path[path.rfind('/') + 1:]


def _dir_name(path):
    return path[:path.rfind('/')] if '/' in path else '.'


def select_manifests(entries):
    """Picks the manifest files worth reading, shallowest first, within the file budget. Then, for a Python app, the few
    files that can hold its start, and for a repo with no manifest, the page of a plain HTML site."""
    small = [entry for entry in entries if (entry.get('size') or 0) <= MAX_BYTES and not SKIP.search(entry['path'])]
    small.sort(key=lambda entry: len(entry['path'].split('/')))
    manifests = [entry for entry in small if _base_name(entry['path']) in MANIFESTS or SPLIT_REQUIREMENTS.search(entry['path'])]
    wanted = [entry for entry in manifests if not SIDE.search(entry['path'])] or manifests
    more = []
    if any(entry['path'].endswith(('.txt', 'pyproject.toml')) for entry in wanted):
        # An app in docs or examples must not be started instead of the real one, unless the repo has nothing else.
        side = SIDE.search(wanted[0]['path'])
        more = [entry for entry in small if _base_name(entry['path']) in ENTRY_FILES and (side or not SIDE.search(entry['path']))][:MAX_ENTRY_FILES]
    elif not wanted:
        more = [entry for entry in small if entry['path'] == 'index.html']
    return {'selected': [*wanted, *more][:MAX_FILES], 'total': len(wanted)}


def _table(obj, key):
    """A package.json section, or {} when it is missing or not an object (repo content is untrusted)."""
    value = obj.get(key)
    return value if isinstance(value, dict) else {}


def _line_of(text, needle):
    for index, line in enumerate(text.split('\n')):
        if needle.casefold() in line.casefold():
            return index + 1
    return None


def _final_stage(text):
    """The part of a Dockerfile that ends up running: its last stage, then the earlier stages that one is built from.
    Also the image it all starts from, and the lines before the first FROM."""
    shared, named, last, image = '', {}, None, ''
    for part in re.split(r'^(?=[ \t]*FROM[ \t])', text, flags=re.IGNORECASE | re.MULTILINE):
        start = re.match(r'[ \t]*FROM[ \t]+(?:--[^ \t\r\n]+[ \t]+)*([^ \t\r\n]+)(?:[ \t]+AS[ \t]+([^ \t\r\n]+))?', part, re.IGNORECASE)
        if not start:
            shared += part
            continue
        parent = named.get(start[1].lower())
        image = parent[1] if parent else start[1]
        last = (part, image, parent)
        if start[2]:
            named[start[2].lower()] = last
    parts = []
    while last:
        parts.append(last[0])
        last = last[2]
    return '\n'.join(parts), image, shared


def dockerfile_port(text):
    """The first TCP port of the first EXPOSE that names one, also through a variable set in the same file. A web
    server image that names none listens on its usual port. Stages that only build or test the app do not count."""
    stage, image, shared = _final_stage(text)
    text = f'{stage}\n{shared}'
    exposed = re.findall(r'^[ \t]*EXPOSE[ \t]+([^\r\n]+)', text, re.IGNORECASE | re.MULTILINE)
    for token in [token for ports in exposed for token in ports.split('#', 1)[0].split()][:50]:
        variable = re.fullmatch(r'\$(?:\{([A-Za-z_][A-Za-z0-9_]*)(?::-([0-9]{1,5}))?\}|([A-Za-z_][A-Za-z0-9_]*))(?:/tcp)?', token)
        if variable:
            name = variable[1] or variable[3]
            value = re.search(rf'^[ \t]*(?:ENV|ARG)[ \t][^\r\n]*?\b{name}[= \t]+["\']?([0-9]{{1,5}})\b', text, re.MULTILINE)
            token = value[1] if value else variable[2] or ''
        match = re.fullmatch(r'([0-9]{1,5})(?:/tcp)?', token, re.IGNORECASE)
        if match and 1 <= int(match[1]) <= 65535:
            return int(match[1])
    image = re.split(r'[:@]', image.split('/')[-1])[0].lower()
    return {'nginx-unprivileged': 8080, 'nginx': 80, 'httpd': 80, 'caddy': 80}.get(image)


def _python_start(service, entries):
    """The command that starts a Python web app, from its framework and entry file, or None. {port} is filled in later."""
    prefix = '' if service['path'] == '.' else service['path'] + '/'
    for path, text in entries:
        relative = path[len(prefix):]
        if not path.startswith(prefix) or not re.fullmatch(r'([A-Za-z0-9_]+/)*[A-Za-z0-9_]+\.py', relative):
            continue
        folder = _dir_name(relative)
        if service['framework'] == 'Streamlit' and re.search(r'^(import|from) streamlit\b', text, re.MULTILINE):
            return ['streamlit', 'run', relative, '--server.port', '{port}', '--server.address', '0.0.0.0']
        if service['framework'] == 'Django' and _base_name(relative) == 'manage.py':
            settings = re.search(r'DJANGO_SETTINGS_MODULE["\'],\s*["\']([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*?)\.settings', text)
            if settings:
                return ['gunicorn', '--bind', '0.0.0.0:{port}', *([] if folder == '.' else ['--chdir', folder]), f'{settings[1]}.wsgi']
        app = re.search(r'^([A-Za-z0-9_]+)[ \t]*(?::[^=\r\n]+)?=[ \t]*(?:[A-Za-z0-9_]+\.)?(FastAPI|Flask)\(', text, re.MULTILINE)
        if app and app[2] == service['framework']:
            in_src = relative.startswith('src/')
            target = f"{(relative[4:] if in_src else relative)[:-3].replace('/', '.')}:{app[1]}"
            if app[2] == 'FastAPI':
                return ['uvicorn', target, '--host', '0.0.0.0', '--port', '{port}', *(['--app-dir', 'src'] if in_src else [])]
            return ['gunicorn', '--bind', '0.0.0.0:{port}', *(['--chdir', 'src'] if in_src else []), target]
    return None


def starts(service):
    """Whether Cloudhop knows how to start this service."""
    return bool(service['hasDockerfile'] or service['kind'] == 'static' or service['hasStart'] or service['start'] or service['framework'] in ('FastAPI', 'Flask', 'Django')
                or service['runtime'] not in BUILT_IN)


def analyze_files(files):
    """Every finding keeps file and line so the user can check why it was detected."""
    services = {}
    datastores = {}
    bindings = {}
    workers = []
    env_vars = {}
    unknowns = []
    entries, commands, roots, generated = [], {}, {}, set()
    packages, uses, root_build = {}, {}, False  # Package name to folder, and folder to the packages it uses.

    def build_order(directory, done):
        """The folders to build for an app: the packages of this repo it uses first, itself last."""
        if directory in done:
            return []
        done.add(directory)
        first = [folder for name in uses.get(directory, []) if name in packages for folder in build_order(packages[name], done)]
        return [*first, directory]

    def service_at(directory):
        if directory not in services:
            services[directory] = {'path': directory, 'runtime': None, 'framework': None, 'kind': None, 'port': None, 'hasDockerfile': False, 'hasStart': False, 'start': None, 'requirements': None, 'workspace': None, 'evidence': []}
        return services[directory]

    def add_datastore(kind, evidence):
        datastores.setdefault(kind, {'kind': kind, 'evidence': []})['evidence'].append(evidence)

    def apply_dep(signal, dep, file, text, service, production, line=None):
        evidence = {'file': file, 'line': line or _line_of(text, dep), 'detail': dep}
        if signal.get('framework') and (not service['kind'] or signal['kind'] == 'web'):
            service['framework'] = signal['framework']
            service['kind'] = signal['kind']
            service['evidence'].append(evidence)
        if not production:
            return
        if signal.get('datastore'):
            add_datastore(signal['datastore'], evidence)
        if signal.get('worker'):
            workers.append({'path': service['path'], 'evidence': evidence})
        binding = signal.get('binding')
        if binding and binding['service'] not in bindings:
            bindings[binding['service']] = {**binding, 'evidence': evidence}

    for file in files:
        path, text = file['path'], file['text']
        name = _base_name(path)
        directory = _dir_name(path)

        if name == 'package.json':
            try:
                pkg = json.loads(text)
            except (ValueError, RecursionError):
                unknowns.append(f'Could not parse {path}')
                continue
            if not isinstance(pkg, dict):
                pkg = {}
            prod = list(_table(pkg, 'dependencies'))
            dev = list(_table(pkg, 'devDependencies'))
            uses[directory] = [*prod, *dev, *_table(pkg, 'peerDependencies'), *_table(pkg, 'optionalDependencies')]
            if directory == '.':
                script = _table(pkg, 'scripts').get('build')
                root_build = isinstance(script, str) and script != ''
            elif isinstance(pkg.get('name'), str) and PLAIN_PATH.fullmatch(directory):
                packages[pkg['name']] = directory
            start = _table(pkg, 'scripts').get('start')
            # A development server is not a way to run the app for its users.
            has_start = isinstance(start, str) and start != '' and not re.search(r'\b(ng serve|vue-cli-service serve|expo start)\b', start)
            manager = str(pkg.get('packageManager') or '').split('@')[0]
            if 'workspaces' in pkg or 'turbo' in prod + dev:
                roots[directory] = {'manager': roots[directory]['manager'] if directory in roots else manager if manager in ('pnpm', 'yarn') else 'npm', 'turbo': 'turbo' in prod + dev}
            framework = any(NODE_DEPS.get(dep, {}).get('framework') for dep in prod + dev)
            if not framework and ('expo' in prod or 'react-native' in prod):
                unknowns.append(f'{directory}: a mobile app, which Cloudhop does not deploy')
                continue
            is_app = has_start or framework or '@sveltejs/kit' in prod + dev
            if not is_app:
                continue  # Workspace root or shared library, not something that runs.
            service = service_at(directory)
            service['runtime'] = 'node'
            service['hasStart'] = has_start
            for dep in prod:
                if dep in NODE_DEPS:
                    apply_dep(NODE_DEPS[dep], dep, path, text, service, True)
            for dep in dev:
                if dep in NODE_DEPS:
                    apply_dep(NODE_DEPS[dep], dep, path, text, service, False)
            if '@sveltejs/kit' in prod + dev:
                service['framework'], service['kind'] = 'SvelteKit', 'static' if '@sveltejs/adapter-static' in prod + dev else 'web'
                service['evidence'].append({'file': path, 'line': _line_of(text, '@sveltejs/kit'), 'detail': '@sveltejs/kit'})
                if '@sveltejs/adapter-node' in prod + dev and not has_start:
                    service['start'] = ['node', 'build']
            if not has_start:  # The project's own start script may run a custom server, so it always wins.
                service['start'] = service['start'] or NODE_START.get(service['framework'])
        elif name == 'pnpm-workspace.yaml':
            roots[directory] = {'manager': 'pnpm', 'turbo': directory in roots and roots[directory]['turbo']}
        elif name in ENTRY_FILES:
            entries.append((path, text))
        elif name == 'schema.prisma':
            source = re.search(r'\bdatasource\s+[A-Za-z0-9_]+\s*\{[^}]{0,2000}?\bprovider\s*=\s*"([a-z]+)"', text)
            kind = PRISMA.get(source[1]) if source else None
            if kind:
                add_datastore(kind, {'file': path, 'line': _line_of(text, f'"{source[1]}"'), 'detail': f'provider {source[1]}'})
        elif name in ('requirements.txt', 'pyproject.toml') or SPLIT_REQUIREMENTS.search(path):
            split = name not in ('requirements.txt', 'pyproject.toml')
            if split:
                directory = _dir_name(directory)
            deps = []
            for index, line in enumerate(text.split('\n')):
                found_names = re.findall(r'''^\s*["']?([A-Za-z0-9][A-Za-z0-9_.-]*)''', line)
                inline = re.match(r'^\s*dependencies\s*=\s*\[(.*)', line) if name == 'pyproject.toml' else None
                if inline:
                    found_names = re.findall(r'''["']([A-Za-z0-9][A-Za-z0-9_.-]*)''', inline[1])
                for found_name in found_names:
                    name_key = re.sub(r'[-_.]+', '-', found_name.lower())
                    if name_key in PYTHON_DEPS:
                        # Kept with its line: the file may spell it psycopg2_binary, so searching for the key would miss it.
                        deps.append((name_key, index + 1))
            # A pyproject without a framework is usually a workspace root or library, not something that runs.
            is_app = name != 'pyproject.toml' or directory in services or any(PYTHON_DEPS[dep].get('framework') for dep, _ in deps)
            if not is_app:
                continue
            service = service_at(directory)
            service['runtime'] = 'python'
            if name == 'requirements.txt':
                service['requirements'] = name
            elif split and service['requirements'] != 'requirements.txt' and (not service['requirements'] or name.startswith('prod')):
                service['requirements'] = f'requirements/{name}'
            for dep, line_number in deps:
                apply_dep(PYTHON_DEPS[dep], dep, path, text, service, True, line=line_number)
        elif name == 'Dockerfile':
            service = service_at(directory)
            service['hasDockerfile'] = True
            service['runtime'] = service['runtime'] or 'container'
            service['port'] = dockerfile_port(text)
            # Only the ones written to build from the whole repo. Older ones expect just the app's own folder.
            if text.startswith('# Generated by Cloudhop') and re.search(rf'^WORKDIR /app/{re.escape(directory)}\s*$', text, re.MULTILINE):
                generated.add(directory)
        elif name == 'Procfile':
            command = re.search(r'^web:[ \t]*([^\r\n]+)', text, re.MULTILINE)
            if command:
                commands[directory] = command[1].strip()
            if re.search(r'^worker:', text, re.MULTILINE):
                workers.append({'path': directory, 'evidence': {'file': path, 'line': _line_of(text, 'worker:'), 'detail': 'worker'}})
        elif name in COMPOSE_FILES:
            for index, line in enumerate(text.split('\n')):
                match = re.match(r'''^\s*image:\s*["']?(?:[\w.-]+(?::\d+)?/)*([\w.-]+)''', line, re.ASCII)
                image = match.group(1).lower() if match else None
                if image in COMPOSE_IMAGES:
                    add_datastore(COMPOSE_IMAGES[image], {'file': path, 'line': index + 1, 'detail': f'image {image}'})
        elif name in ENV_FILES:
            for index, line in enumerate(text.split('\n')):
                match = re.match(r'''^\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=\s*["']?([A-Za-z][A-Za-z0-9+.-]*://)?''', line, re.ASCII)
                if not match:
                    continue
                env_vars[match.group(1)] = True  # Name only: values stay out of the map.
                # "postgresql+asyncpg://" names the driver after the plus.
                scheme = SCHEMES.get(match.group(2)) or SCHEMES.get(re.sub(r'\+[^:]*', '', match.group(2) or ''))
                if scheme:
                    add_datastore(scheme, {'file': path, 'line': index + 1, 'detail': match.group(1)})
        elif name in OTHER_RUNTIMES:
            service = service_at(directory)
            if not service['runtime'] or service['runtime'] == 'container':
                service['runtime'] = OTHER_RUNTIMES[name]

    if not services and any(file['path'] == 'index.html' for file in files):
        service_at('.').update(runtime='static', framework='HTML', kind='static', evidence=[{'file': 'index.html', 'line': 1, 'detail': 'index.html'}])
    for service in services.values():
        service['kind'] = service['kind'] or 'web'
        if service['path'] in commands and service['kind'] == 'web' and not service['hasDockerfile'] and not service['hasStart']:
            service['start'] = ['sh', '-c', commands[service['path']]]
        elif service['runtime'] == 'python' and not service['hasDockerfile']:
            service['start'] = _python_start(service, entries)
        # A Dockerfile Cloudhop wrote earlier still needs the whole repo to build.
        own = service['hasDockerfile'] and service['path'] not in generated
        if service['runtime'] == 'node' and not own and service['path'] != '.' and '.' in roots and PLAIN_PATH.fullmatch(service['path']):
            service['workspace'] = {**roots['.'], 'rootBuild': root_build, 'order': build_order(service['path'], set())}

    # The start script of a workspace root starts the apps inside it, and Python files without a web framework (scripts,
    # notebooks) are not an app: neither is a service of its own next to a real one.
    def is_side(service):
        if service['hasDockerfile'] or service['framework']:
            return False
        return service['path'] in roots or not starts(service) and service['runtime'] == 'python'
    found = [service for service in services.values() if not is_side(service)] or list(services.values())
    for service in services.values():
        if service not in found:
            unknowns.append(f"{service['path']}: left out, because it is not a web app of its own")
    if not found:
        unknowns.append('No runnable service found. Is the app in a language other than Node or Python, or in an excluded folder?')
    for service in found:
        if service['runtime'] not in BUILT_IN and not service['hasDockerfile']:
            unknowns.append(f"{service['path']}: {service['runtime']} has no built-in build support yet and no Dockerfile")
        if service['kind'] == 'web' and not service['framework'] and not service['hasDockerfile']:
            unknowns.append(f"{service['path']}: no known framework found, so start command needs confirming")
        if service['framework'] == 'FastAPI' and not service['hasDockerfile'] and not service['start']:
            unknowns.append(f"{service['path']}: no file that creates the FastAPI app was found, so main:app is assumed")
        if service['hasDockerfile'] and not service['port']:
            unknowns.append(f"{service['path']}: the Dockerfile names no port, so {80 if service['kind'] == 'static' else 8000 if service['runtime'] == 'python' else 3000} is assumed. Add an EXPOSE line if the app uses another")
    # SQLite, or a database named only in a compose file, next to a Postgres the code itself uses: a development tool.
    def from_code(store):
        return any(not str(item['detail']).startswith('image ') for item in store['evidence'])
    has_postgres = 'postgres' in datastores and from_code(datastores['postgres'])
    for kind, store in datastores.items():
        store['local'] = has_postgres and kind not in ('postgres', 'redis') and (kind == 'sqlite' or not from_code(store))
        if store['local']:
            unknowns.append(f'{kind}: looks like a development tool next to Postgres, so the server runs without it')
    if 'AWS SDK' in bindings or 'AWS SDK v2' in bindings:
        unknowns.append('Generic AWS SDK found. Source is not scanned yet, so which services it calls is unknown.')
    for path in dict.fromkeys(worker['path'] for worker in workers):
        unknowns.append(f'{path}: background worker found. Cloudhop starts only the web process, so start the worker from it or run the worker elsewhere')
    if workers and 'redis' not in datastores and 'rabbitmq' not in datastores:
        unknowns.append('Background worker found, but its message broker was not detected.')

    return {'services': found, 'datastores': list(datastores.values()), 'workers': workers, 'bindings': list(bindings.values()), 'envVars': list(env_vars), 'unknowns': unknowns}
