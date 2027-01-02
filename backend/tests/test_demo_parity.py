"""The browser demo carries a JavaScript copy of the engine (demo/engine). It must give the same answers as the
backend, or the demo shows plans and findings the real app would not. Each case runs through both and is compared."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from cloudhop.analyze import analyze_files
from cloudhop.generate import deploy_issues, install_files
from cloudhop.plans import rank_plans
from cloudhop.portability import portability_report
from cloudhop.templates import TEMPLATES
from test_detection import SHAPES

ENGINE = Path(__file__).resolve().parents[2] / 'demo' / 'engine'
TODAY = 1765000000000
REPO = 'Acme/My_Shop.App'
URL = 'https://cloudhop.example'
RUN_DEMO = """
import { pathToFileURL } from 'node:url';
import { readFileSync } from 'node:fs';
const engine = (name) => import(pathToFileURL(process.argv[1] + '/' + name).href);
const { analyzeFiles } = await engine('analyze.js');
const { rankPlans } = await engine('plans.js');
const { portabilityReport } = await engine('portability.js');
const { deployIssues, installFiles } = await engine('generate.js');
const [, , today, repo, cloudhopUrl] = process.argv;
const cases = JSON.parse(readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(cases.map((files) => {
  const map = analyzeFiles(files);
  const install = (provider) => installFiles({ provider, repo, map, clouds: ['aws'], cloudhopUrl, existingPaths: new Set(['.gitlab-ci.yml']) });
  return {
    map, plans: rankPlans(map, { today: Number(today) }), portability: portabilityReport(map), issues: deployIssues(map),
    github: install('github'), gitlab: install('gitlab'),
  };
})));
"""

CASES = [
    [{'path': 'package.json', 'text': json.dumps({'dependencies': {'express': '4', 'pg': '8', 'bullmq': '5'}, 'scripts': {'start': 'node .'}})},
     {'path': 'Dockerfile', 'text': 'FROM node:22\nEXPOSE 3000'}, {'path': '.env.example', 'text': 'DATABASE_URL=postgres://x\nREDIS_URL=redis://y\n'}],
    [{'path': 'api/requirements.txt', 'text': '# flask\nFastAPI[all]==0.1\npsycopg2_binary>=2\nRedis\n'}],
    [{'path': 'package.json', 'text': json.dumps({'dependencies': {'next': '14', '@supabase/supabase-js': '2', 'convex': '1', 'firebase': '1', '@aws-sdk/client-s3': '3'}})}],
    [{'path': 'package.json', 'text': '[1, 2]'}],
    [{'path': 'package.json', 'text': json.dumps({'dependencies': 'next', 'scripts': ['start']})}],
    [{'path': 'package.json', 'text': json.dumps({'dependencies': {'toString': '1', 'constructor': '1'}, 'scripts': {'start': 'x'}})}],
    *([{'path': 'package.json', 'text': json.dumps({'workspaces': ['a'], 'packageManager': manager})}, {'path': 'a/package.json', 'text': json.dumps({'name': 'a', 'dependencies': {'express': '4'}, 'scripts': {'start': 'node .'}})}]
      for manager in (['pnpm@9'], {'pnpm': 9}, 9, True)),
    [{'path': 'Dockerfile', 'text': 'FROM node\nEXPOSE 53/udp 8080/tcp # web\nEXPOSE 9000'}],
    [{'path': 'Dockerfile', 'text': 'FROM node\nEXPOSE 0 99999 123456 8080/TCP\nEXPOSE 9000'}],
    [{'path': 'Dockerfile', 'text': 'FROM node\nEXPOSE 0\nEXPOSE 65536 65535'}],
    [{'path': 'Dockerfile', 'text': 'FROM node\nEXPOSE 99999'}],
    [{'path': 'compose.yaml', 'text': 'services:\n  db:\n    image: registry.local:5000/library/postgres:16\n  c:\n    image: "valkey/valkey"\n  q:\n    image: rabbitmq\n'}],
    [{'path': '.env.example', 'text': 'REDIS_URL=rediss://x\nMONGO=mongodb+srv://y\nexport DB="postgresql://z"\n'}],
    [{'path': 'web/package.json', 'text': '{"dependencies": {"Express": "4", "express": "4"}}'}, {'path': 'web/Dockerfile', 'text': 'EXPOSE 3000'}],
    [{'path': 'go.mod', 'text': 'module x'}, {'path': 'Dockerfile', 'text': 'EXPOSE 8080'}, {'path': 'Procfile', 'text': 'web: x\nworker: y'}],
    [{'path': 'site/package.json', 'text': json.dumps({'devDependencies': {'vite': '5'}})}],
    [{'path': 'pyproject.toml', 'text': '[project]\ndependencies = ["Django>=5", "celery", "boto3", "supabase"]\n'}],
    [{'path': 'Gemfile', 'text': "gem 'rails'"}],
    [{'path': 'package.json', 'text': json.dumps({'dependencies': {'express': '4', 'mongoose': '8', '@aws-sdk/client-dynamodb': '3', '@aws-sdk/client-kms': '3'}})}],
    [{'path': 'api/requirements.txt', 'text': 'django\npsycopg\n'}, {'path': 'web/package.json', 'text': json.dumps({'dependencies': {'vite': '5'}})},
     {'path': 'café app/package.json', 'text': json.dumps({'dependencies': {'next': '14'}})}, {'path': 'docker-compose.yml', 'text': 'services:\n  r:\n    image: redis\n'}],
    *([{'path': path, 'text': text} for path, text in files.items()] for files in SHAPES.values()),
]


def rounded(value):
    """Same answer up to float noise: Python's sum() compensates for rounding and JavaScript's reduce does not."""
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, dict):
        return {key: rounded(item) for key, item in value.items()}
    if isinstance(value, list):
        return [rounded(item) for item in value]
    return value


@pytest.mark.skipif(not shutil.which('node'), reason='needs Node to run the demo engine')
def test_demo_engine_gives_the_backend_answers(tmp_path):
    # The demo build bundles backend/templates as templates.gen.js; do the same here without building the site.
    for module in ENGINE.glob('*.js'):
        shutil.copy(module, tmp_path)
    (tmp_path / 'templates.gen.js').write_text(f'export const TEMPLATES = {json.dumps(TEMPLATES)};\n', encoding='utf-8')
    answer = subprocess.run(['node', '--input-type=module', '-e', RUN_DEMO, str(tmp_path), str(TODAY), REPO, URL],
                            input=json.dumps(CASES), capture_output=True, text=True, encoding='utf-8', check=True, timeout=60)
    demo = json.loads(answer.stdout)
    for files, shown in zip(CASES, demo, strict=True):
        service_map = analyze_files(files)

        def install(provider, service_map=service_map):
            return install_files(REPO, service_map, ['aws'], URL, provider=provider, existing_paths={'.gitlab-ci.yml'})
        backend = {
            'map': service_map, 'plans': rank_plans(service_map, today=TODAY), 'portability': portability_report(service_map),
            'issues': deploy_issues(service_map), 'github': install('github'), 'gitlab': install('gitlab'),
        }
        for part, value in backend.items():
            assert rounded(shown[part]) == rounded(json.loads(json.dumps(value))), f'{part} differs for {[file["path"] for file in files]}'
