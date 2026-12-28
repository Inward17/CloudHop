"""What Cloudhop makes of the shapes real repos come in: which services, how they start, and what stops a deploy.
test_demo_parity.py runs the same shapes through the demo's copy of the engine."""
import json

import pytest

from cloudhop.analyze import analyze_files, select_manifests
from cloudhop.generate import app_services, compose_for, deploy_issues, dockerfile_for
from cloudhop.portability import portability_report


def pkg(deps=(), dev=(), scripts=None, **extra):
    return json.dumps({'scripts': scripts or {}, 'dependencies': {dep: '1' for dep in deps}, 'devDependencies': {dep: '1' for dep in dev}, **extra})


EXPRESS = pkg(['express', 'pg'], scripts={'start': 'node .'})
SHAPES = {
    'fastapi in a package': {'requirements.txt': 'fastapi\n', 'app/main.py': 'from fastapi import FastAPI\n\napi: FastAPI = FastAPI(title="x")\n'},
    'fastapi in src': {'pyproject.toml': '[project]\ndependencies = ["fastapi[standard]>=0.1", "psycopg[binary]"]\n', 'src/shop/main.py': 'app = fastapi.FastAPI()\n'},
    'fastapi without its file': {'requirements.txt': 'fastapi\n'},
    'flask': {'requirements.txt': 'Flask==3\n', 'app.py': 'app = Flask(__name__)\n'},
    'django': {'requirements/base.txt': 'django\n', 'requirements/prod.txt': 'django\npsycopg\n', 'manage.py': 'os.environ.setdefault("DJANGO_SETTINGS_MODULE", "shop.settings.local")\n'},
    'streamlit': {'requirements.txt': 'streamlit\n', 'app.py': 'import streamlit as st\n'},
    'procfile': {'requirements.txt': 'django\ngunicorn\ncelery\nredis\n', 'Procfile': 'web: gunicorn "shop.wsgi"\nworker: celery -A shop\n'},
    'scripts only': {'requirements.txt': 'pandas\n'},
    'scripts next to an app': {'package.json': EXPRESS, 'tools/requirements.txt': 'pandas\n'},
    'express without start': {'package.json': pkg(['express'])},
    'next without start': {'package.json': pkg(['next'])},
    'next with its own server': {'package.json': pkg(['next'], scripts={'start': 'node server.js'})},
    'nuxt with its own server': {'package.json': pkg(['nuxt'], scripts={'start': 'node server.js'})},
    'sveltekit with its own server': {'package.json': pkg(dev=['@sveltejs/kit', '@sveltejs/adapter-node'], scripts={'start': 'node server.js'})},
    'nuxt': {'package.json': pkg(['nuxt'])},
    'sveltekit node': {'package.json': pkg(dev=['@sveltejs/kit', '@sveltejs/adapter-node', 'vite'])},
    'sveltekit static': {'package.json': pkg(dev=['@sveltejs/kit', '@sveltejs/adapter-static', 'vite'])},
    'sveltekit auto': {'package.json': pkg(dev=['@sveltejs/kit', 'vite'])},
    'angular': {'package.json': pkg(['@angular/core'], scripts={'start': 'ng serve'})},
    'vue cli': {'package.json': pkg(['vue'], ['@vue/cli-service'])},
    'mobile': {'package.json': pkg(['expo', 'react-native'], scripts={'start': 'expo start'})},
    'html': {'index.html': '<h1>'},
    'turbo and pnpm': {'package.json': pkg(dev=['turbo'], scripts={'start': 'turbo start'}, packageManager='pnpm@9.0.0'), 'pnpm-workspace.yaml': 'packages: [apps/*]\n',
                       'apps/web/package.json': pkg(['next']), 'packages/ui/package.json': pkg(['react'])},
    'yarn workspaces': {'package.json': pkg(workspaces=['apps/*', 'packages/*'], packageManager='yarn@4.5.0'), 'apps/api/package.json': EXPRESS, 'packages/ui/package.json': pkg()},
    'example next to the app': {'requirements.txt': 'fastapi\n', 'docs/app.py': 'from fastapi import FastAPI\napp = FastAPI()\n',
                                'src/shop/main.py': 'from fastapi import FastAPI\napi = FastAPI()\n'},
    'app listed before its packages': {'package.json': pkg(workspaces=['apps/*', 'packages/*']), 'apps/api/package.json': pkg(['express', '@x/ui'], scripts={'start': 'x'}),
                                      'packages/ui/package.json': pkg(['@x/core'], name='@x/ui'), 'packages/core/package.json': pkg(dev=['@x/ui'], name='@x/core'),
                                      'packages/other/package.json': pkg(name='@x/other')},
    'root build script': {'package.json': pkg(workspaces=['apps/*'], scripts={'build': 'node build-all.js'}), 'apps/api/package.json': EXPRESS},
    'development stage': {'Dockerfile': 'FROM node AS dev\nENV PORT=5173\nEXPOSE $PORT\nFROM nginx\nCOPY --from=dev /app /site\nEXPOSE 80\n'},
    'development stage and no port': {'Dockerfile': 'FROM node AS dev\nEXPOSE 5173\nFROM nginx:alpine\n'},
    'port of an inherited stage': {'Dockerfile': 'ARG WEB=7000\nFROM node AS Base\nARG WEB\nENV PORT=4100\nEXPOSE $PORT\nFROM base AS test\nEXPOSE 9999\nFROM base\nCMD x\n'},
    'port from before the first stage': {'Dockerfile': 'ARG WEB=7000\nFROM node\nARG WEB\nEXPOSE $WEB\n'},
    'only examples': {'examples/requirements.txt': 'fastapi\n', 'examples/app.py': 'from fastapi import FastAPI\nshow = FastAPI()\n'},
    'npm workspaces': {'package.json': pkg(workspaces=['apps/*']), 'apps/site/package.json': pkg(dev=['vite'])},
    'pnpm': {'package.json': '{}', 'pnpm-workspace.yaml': '', 'apps/api/package.json': EXPRESS},
    'workspace set up before': {'package.json': pkg(workspaces=['apps/*']), 'apps/api/package.json': EXPRESS, 'apps/api/Dockerfile': '# Generated by Cloudhop.\nFROM node\nWORKDIR /app\nWORKDIR /app/apps/api\nEXPOSE 3000\n'},
    'workspace set up by an older version': {'package.json': pkg(workspaces=['apps/*']), 'apps/api/package.json': EXPRESS,
                                             'apps/api/Dockerfile': '# Generated by Cloudhop.\nFROM node\nWORKDIR /app\nCOPY . .\nEXPOSE 3000\n'},
    'next and api': {'api/requirements.txt': 'fastapi\nredis\n', 'web/package.json': pkg(['next'])},
    'prisma': {'package.json': pkg(['express', '@prisma/client'], scripts={'start': 'x'}), 'prisma/schema.prisma': 'generator client {\n  provider = "prisma-client-js"\n}\ndatasource db {\n  provider = "postgresql"\n}\n'},
    'driver in the url': {'requirements.txt': 'fastapi\n', '.env.example': 'A=postgresql+asyncpg://u@h/d\nB=mysql+pymysql://u@h/d\n'},
    'development stores': {'package.json': pkg(['express', 'pg', 'sqlite3'], scripts={'start': 'x'}), 'compose.yml': 'services:\n  m:\n    image: mongo:7\n'},
    'only a compose store': {'package.json': pkg(['express'], scripts={'start': 'x'}), 'compose.yml': 'services:\n  m:\n    image: mongo:7\n'},
    'expose a variable': {'Dockerfile': 'FROM node\nENV HOST=x PORT=8080\nEXPOSE $PORT\n'},
    'expose a default': {'Dockerfile': 'FROM node\nEXPOSE ${PORT:-4000}/tcp\n'},
    'unprivileged nginx': {'Dockerfile': 'FROM node AS build\nFROM --platform=linux/amd64 docker.io/nginxinc/nginx-unprivileged:1.27\n'},
    'no port': {'Dockerfile': 'FROM node\n'},
    'twelve apps': {f's{index}/package.json': EXPRESS for index in range(12)},
}


def read(name):
    files = SHAPES[name]
    chosen = {entry['path'] for entry in select_manifests([{'path': path, 'size': len(text)} for path, text in files.items()])['selected']}
    return analyze_files([{'path': path, 'text': text} for path, text in files.items() if path in chosen])


def command(name):
    return json.loads(dockerfile_for(read(name)['services'][0]).strip().splitlines()[-1].removeprefix('CMD '))


@pytest.mark.parametrize('name, expected', [
    ('fastapi in a package', 'uvicorn app.main:api --host 0.0.0.0 --port 8000'),
    ('fastapi in src', 'uvicorn shop.main:app --host 0.0.0.0 --port 8000 --app-dir src'),
    ('fastapi without its file', 'uvicorn main:app --host 0.0.0.0 --port 8000'),
    ('flask', 'gunicorn --bind 0.0.0.0:8000 app:app'),
    ('django', 'gunicorn --bind 0.0.0.0:8000 shop.wsgi'),
    ('streamlit', 'streamlit run app.py --server.port 8000 --server.address 0.0.0.0'),
    ('procfile', 'sh -c gunicorn "shop.wsgi"'),
    ('next without start', 'npx next start'),
    ('next with its own server', 'npm start'),
    ('nuxt with its own server', 'npm start'),
    ('sveltekit with its own server', 'npm start'),
    ('nuxt', 'node .output/server/index.mjs'),
    ('sveltekit node', 'node build'),
])
def test_an_app_starts_the_way_its_files_say(name, expected):
    assert ' '.join(command(name)) == expected
    assert deploy_issues(read(name)) == []


def test_split_requirements_install_the_production_list():
    assert 'RUN pip install -r requirements/prod.txt\nRUN pip install gunicorn\n' in dockerfile_for(read('django')['services'][0])


@pytest.mark.parametrize('name, output', [('sveltekit static', '/app/build'), ('vue cli', '/app/dist'), ('angular', '/site'), ('npm workspaces', '/app/apps/site/dist')])
def test_static_sites_serve_their_own_build_folder(name, output):
    service = read(name)['services'][0]
    assert service['kind'] == 'static' and f'COPY --from=build {output} ' in dockerfile_for(service)


def test_plain_html_is_served_as_it_is():
    service_map = read('html')
    assert deploy_issues(service_map) == [] and 'npm' not in dockerfile_for(service_map['services'][0])


@pytest.mark.parametrize('name, reason', [('express without start', 'start script'), ('sveltekit auto', 'start script'), ('scripts only', 'Procfile'), ('mobile', 'No runnable service'),
                                          ('only a compose store', 'mongodb'), ('driver in the url', 'mysql'), ('twelve apps', 'one server can run 11')])
def test_a_deploy_that_cannot_work_is_stopped_with_the_reason(name, reason):
    assert any(reason in issue for issue in deploy_issues(read(name)))


def test_scripts_next_to_an_app_are_left_out_and_said():
    service_map = read('scripts next to an app')
    assert [service['path'] for service in service_map['services']] == ['.']
    assert any(note.startswith('tools: left out') for note in service_map['unknowns'])


@pytest.mark.parametrize('name, build', [('turbo and pnpm', 'npx turbo run build --filter=./apps/web'), ('pnpm', 'pnpm --filter "./apps/api..." run'), ('npm workspaces', 'npm --prefix apps/site run build'), ('yarn workspaces', 'npm --prefix apps/api run build')])
def test_a_workspace_app_builds_from_the_whole_repo(name, build):
    service_map = read(name)
    assert len(service_map['services']) == 1, 'the root only starts the apps inside it'
    path = service_map['services'][0]['path']
    assert build in dockerfile_for(service_map['services'][0])
    assert f'    build:\n      context: ./src\n      dockerfile: {path}/Dockerfile\n' in compose_for(service_map)


def test_packages_are_built_before_the_app_that_uses_them():
    text = dockerfile_for(read('app listed before its packages')['services'][0])
    assert 'RUN ' + ' && '.join(f'npm --prefix {folder} run build --if-present' for folder in ('packages/core', 'packages/ui', 'apps/api')) + '\n' in text
    assert 'RUN npm run build && npm --prefix apps/api run build --if-present\n' in dockerfile_for(read('root build script')['services'][0])


def test_yarn_installs_packages_where_npm_and_node_find_them():
    text = dockerfile_for(read('yarn workspaces')['services'][0])
    assert -1 < text.find('ENV YARN_NODE_LINKER=node-modules\n') < text.find('yarn install')
    assert 'YARN' not in dockerfile_for(read('pnpm')['services'][0])


def test_an_example_is_not_started_instead_of_the_app():
    assert command('example next to the app')[1:] == ['shop.main:api', '--host', '0.0.0.0', '--port', '8000', '--app-dir', 'src']
    assert command('only examples')[1] == 'app:show', 'a repo with nothing else'


def test_a_workspace_app_still_builds_from_the_whole_repo_after_the_setup_is_merged():
    assert 'context: ./src\n      dockerfile: apps/api/Dockerfile' in compose_for(read('workspace set up before'))


def test_a_dockerfile_from_an_older_setup_keeps_building_from_its_own_folder():
    compose = compose_for(read('workspace set up by an older version'))
    assert '    build: ./src/apps/api\n' in compose and 'dockerfile:' not in compose


def test_the_app_people_open_gets_the_main_address():
    assert [(service['name'], service['publicPort']) for service in app_services(read('next and api'))] == [('app-web', 80), ('app-api', 8081)]


def test_databases_are_found_through_prisma_and_driver_urls():
    assert [store['kind'] for store in read('prisma')['datastores']] == ['postgres']
    assert [store['kind'] for store in read('driver in the url')['datastores']] == ['postgres', 'mysql']


def test_development_databases_next_to_postgres_do_not_stop_a_deploy_or_a_switch():
    service_map = read('development stores')
    assert deploy_issues(service_map) == [] and portability_report(service_map)['worst'] == 'auto'
    assert sum('development tool' in note for note in service_map['unknowns']) == 2


@pytest.mark.parametrize('name, port', [('expose a variable', 8080), ('expose a default', 4000), ('unprivileged nginx', 8080), ('no port', None),
                                        ('development stage', 80), ('development stage and no port', 80), ('port of an inherited stage', 4100), ('port from before the first stage', 7000)])
def test_dockerfile_port(name, port):
    service_map = read(name)
    assert service_map['services'][0]['port'] == port
    assert any('names no port' in note for note in service_map['unknowns']) == (port is None)


def test_a_worker_that_will_not_run_is_said():
    assert any('starts only the web process' in note for note in read('procfile')['unknowns'])


def test_docs_and_samples_count_only_when_there_is_nothing_else():
    def chosen(*paths):
        return [entry['path'] for entry in select_manifests([{'path': path, 'size': 1} for path in paths])['selected']]
    assert chosen('package.json', 'docs/package.json', '.devcontainer/Dockerfile') == ['package.json']
    assert chosen('docs/package.json', 'README.md') == ['docs/package.json']


def test_compose_gives_each_app_its_port_and_the_proxy_only_the_host_name():
    compose = compose_for(read('next and api'))
    proxy = compose.split('  app-web:')[0]
    assert 'env_file' not in proxy and 'SITE_HOST: ${SITE_HOST}' in proxy
    assert 'PORT: "3000"' in compose and 'PORT: "8000"' in compose
    assert 'volumes: [redis:/data]' in compose and compose.endswith('volumes:\n  caddy:\n  redis:\n')
    assert 'db: {condition: service_healthy}' in compose_for(read('prisma'))
