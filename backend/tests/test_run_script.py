"""Runs the generated run.sh and ci.sh for real, with stand-in tofu, aws, gcloud and curl commands that
record every call. Proves step order, secret handling and failure recovery without a cloud account."""
import json
import os
import re
import shutil
import signal
import subprocess
import time

import pytest

from cloudhop.analyze import analyze_files
from cloudhop.generate import cloud_config, install_files
from cloudhop.templates import TEMPLATE_DIR

BASH = shutil.which('bash')
JQ_DIR = os.environ.get('CLOUDHOP_TEST_JQ_DIR', '')
PATH = os.pathsep.join(filter(None, [JQ_DIR, os.environ.get('PATH', '')]))
HAS_JQ = bool(BASH) and subprocess.run([BASH, '-c', 'command -v jq'], env={**os.environ, 'PATH': PATH}, capture_output=True).returncode == 0
pytestmark = pytest.mark.skipif(not HAS_JQ, reason='bash and jq are needed')

LOG = 'echo "{name} $*" | tr \'\\r\\n\' \'  \' | tr -d \'\\\\\' >> "$STUB_DIR/log"; echo >> "$STUB_DIR/log"'
STUBS = {
    'tofu': '''
case "$*" in
  *"output -raw instance_id"*) [ -z "${FAIL_LOOKUP:-}" ] || ! grep -q "$FAIL_LOOKUP" "$STUB_DIR/log" || exit 1; echo i-0abc ;;
  *"state list"*) [ -n "${NO_SERVER:-}" ] || echo aws_instance.vm ;;
  *"output -raw public_ip"*) case "$*" in *infra/aws*) echo 203.0.113.10 ;; *) echo 203.0.113.20 ;; esac ;;
  *"output -raw data_bucket"*) echo cloudhop-data ;;
  *"output -raw db_password"*) echo test-db-password ;;
  *"output -raw zone"*) echo us-central1-a ;;
  *apply*) [ -z "${FAIL_APPLY:-}" ] || exit 1 ;;
esac
exit 0
''',
    'aws': '''
case "$*" in
  *"ssm send-command"*) echo "$*" > "$STUB_DIR/last-remote"; echo cmd-1 ;;
  *"get-command-invocation"*"--query Status"*)
    if [ -n "${REMOTE_PENDING:-}" ]; then echo InProgress
    elif [ -n "${REMOTE_FAIL:-}" ] && grep -q -- "$REMOTE_FAIL" "$STUB_DIR/last-remote"; then echo Failed; else echo Success; fi ;;
  *StandardOutputContent*) grep -q moved: "$STUB_DIR/last-remote" && echo "${APP_STATE:-running}"
    grep -q 'echo kept' "$STUB_DIR/last-remote" && echo "${KEPT_RELEASE:-}"
    grep -q cpuLoadPercent "$STUB_DIR/last-remote" && echo '{"cpuLoadPercent":12.5,"memoryPercent":40,"diskPercent":20}'
    echo ;;  # The real AWS CLI prints a blank line after the output.
  *StandardErrorContent*) echo "remote command failed" ;;
  *"ce get-cost-and-usage"*) echo '{"Amount": "4.20", "Unit": "USD"}' ;;
  *"billing get-credits"*) echo '[{"amount":"100.00","ends":1}]' ;;
  *"--query Account"*) echo 123456789012 ;;
  *"simulate-principal-policy"*"--action-names ssm:SendCommand"*)
    echo '{"EvaluationResults":[{"EvalDecision":"allowed","ResourceSpecificResults":[{"EvalResourceDecision":"allowed"},{"EvalResourceDecision":"'"${SEND_DOC_DECISION:-allowed}"'"}]}]}' ;;
  *"simulate-principal-policy"*) echo '[{"action":"ec2:RunInstances","allowed":true},{"action":"ec2:TerminateInstances","allowed":true},{"action":"ec2:AuthorizeSecurityGroupIngress","allowed":true},{"action":"iam:CreateUser","allowed":false}]' ;;
esac
exit 0
''',
    'gcloud': '''
case "$*" in
  *"compute ssh"*)
    if [ -n "${REMOTE_FAIL:-}" ] && printf '%s' "$*" | grep -q -- "$REMOTE_FAIL"; then exit 1; fi
    case "$*" in *moved:*) echo "${APP_STATE_GCP:-empty}" ;; *cpuLoadPercent*) echo '{"cpuLoadPercent":5,"memoryPercent":30,"diskPercent":10}' ;; esac ;;
  *"instances describe"*) [ "${GCP_STATUS:-}" != error ] || exit 1
    if grep -q "instances describe.*instances describe" <<<"$(tr '\n' ' ' < "$STUB_DIR/log")"; then echo "${GCP_STATUS_NEXT:-${GCP_STATUS:-RUNNING}}"; else echo "${GCP_STATUS:-RUNNING}"; fi ;;
  *"auth print-access-token"*) echo gcp-access-token ;;
esac
exit 0
''',
    'curl': '''
if printf '%s ' "$@" | grep -q 'http_code'; then
  url="${!#}"
  if printf '%s ' "$@" | grep -q '"event":"started"'; then printf '%s\n%s' "${STARTED_ANSWER:-}" "${STARTED_CODE:-200}"; exit 0; fi
  if [ -n "${HEALTH_FAIL:-}" ] && [[ "$url" == *"$HEALTH_FAIL"* ]]; then echo "${HEALTH_CODE:-503}"; else echo 200; fi
  exit 0
fi
if printf '%s ' "$@" | grep -q testIamPermissions; then echo '{"permissions":["compute.instances.create","compute.instances.delete"]}'; exit 0; fi
while [ $# -gt 0 ]; do [ "$1" = -d ] && printf "%s" "$2" | tr -d "\\r\\n" >> "$STUB_DIR/reports" && echo >> "$STUB_DIR/reports"; shift; done
[ -z "${REPORT_FAIL:-}" ] || exit 22
printf '%s' "${REPORT_ANSWER:-}"
exit 0
''',
}


@pytest.fixture
def setup(tmp_path):
    def make(provider='github'):
        case = tmp_path / f'case-{len(list(tmp_path.iterdir()))}'
        stubs, repo = case / 'stubs', case / 'repo'
        stubs.mkdir(parents=True)
        repo.mkdir()
        for name, body in STUBS.items():
            (stubs / name).write_text('#!/usr/bin/env bash\n' + LOG.format(name=name) + body, newline='\n')
        (stubs / 'sleep').write_text('#!/usr/bin/env bash\nexit 0\n', newline='\n')
        for stub in stubs.iterdir():
            stub.chmod(0o755)
        service_map = analyze_files([{'path': 'package.json', 'text': '{"scripts":{"start":"node ."},"dependencies":{"express":"4","pg":"8"}}'}])
        name = 'acme/shop'
        clouds = {
            'aws': cloud_config('aws', {'accountId': '123456789012', 'region': 'us-east-1'}, name),
            'gcp': cloud_config('gcp', {'projectId': 'acme-shop', 'projectNumber': '123456789', 'region': 'us-central1'}, name),
        }
        (repo / 'package.json').write_text('{}')
        for file in install_files(name, service_map, clouds, 'http://cloudhop.test', provider=provider)['files']:
            target = repo / file['path']
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(file['content'], newline='\n')
        git = ['git', '-c', 'user.email=t@example.com', '-c', 'user.name=t']
        subprocess.run(['git', 'init', '-q'], cwd=repo, check=True)
        subprocess.run([*git, 'add', '-A'], cwd=repo, check=True)
        subprocess.run([*git, 'commit', '-q', '-m', 'init'], cwd=repo, check=True)
        return case
    return make


def run(case, script, args, **extra):
    result = subprocess.run([BASH, f'.cloudhop/{script}', *args], cwd=case / 'repo', capture_output=True, text=True, env={
        **os.environ,
        'PATH': os.pathsep.join([str(case / 'stubs'), PATH]),
        'STUB_DIR': str(case),
        'CLOUDHOP_REPORT_TOKEN': 'report-token',
        # Fixed run identity, so results match on a laptop and inside CI (which sets its own GITHUB_* values).
        'CLOUDHOP_RUN_ID': 'run-7', 'GITHUB_RUN_ID': '', 'GITHUB_SHA': '',
        'CLOUDHOP_ENV': 'API_KEY=super-secret-value',
        **extra,
    })

    def read(name):
        path = case / name
        return path.read_text() if path.exists() else ''
    log = [line for line in read('log').split('\n') if line]
    reports = [json.loads(line) for line in read('reports').split('\n') if line]
    return {'status': result.returncode, 'output': result.stdout + result.stderr, 'log': log, 'reports': reports}


def at(log, fragments, start=0):
    """Index of the first log line containing every fragment, searching from `start`."""
    for index in range(start, len(log)):
        if all(fragment in log[index] for fragment in fragments):
            return index
    raise AssertionError(f"expected a call with {' + '.join(fragments)}")


def test_deploy_provisions_ships_config_and_source_builds_starts_checks_and_reports(setup):
    result = run(setup(), 'run.sh', ['deploy', 'aws', '', 'req7AbC'])
    assert result['status'] == 0, result['output']
    log = result['log']
    apply = at(log, ['tofu', 'infra/aws', 'apply'])
    ready = at(log, ['send-command', 'test -f /opt/cloudhop/ready'], apply)
    env = at(log, ['aws s3 cp', 's3://cloudhop-data/deploy/.env'], ready)
    source = at(log, ['aws s3 cp', 'deploy/source.tgz'], env)
    build = at(log, ['send-command', 'docker compose build'], source)
    removed = at(log, ['aws s3 rm', 'deploy/.env'], build)
    up = at(log, ['send-command', 'docker compose up -d'], removed)
    at(log, ['curl', 'http_code', 'https://203-0-113-10.sslip.io'], up)
    assert result['reports'][-1] == {'event': 'deployed', 'cloud': 'aws', 'runId': 'run-7', 'requestId': 'req7AbC', 'url': 'https://203-0-113-10.sslip.io'}, 'the approval id goes back'
    assert 'super-secret-value' not in '\n'.join(log), 'app secrets must never appear in remote commands or arguments'
    assert 'test-db-password' not in '\n'.join(log), 'database password must stay out of remote commands'


def test_switch_stops_the_old_app_copies_the_database_starts_the_new_one_and_reports_downtime(setup):
    result = run(setup(), 'run.sh', ['switch', 'gcp', 'aws'])
    assert result['status'] == 0, result['output']
    log = result['log']
    apply = at(log, ['tofu', 'infra/gcp', 'apply'])
    stop_old = at(log, ['aws ssm send-command', 'docker compose ps --services'], apply)
    dump = at(log, ['aws ssm send-command', 'pg_dump'], stop_old)
    restore = at(log, ['gcloud compute ssh', 'pg_restore'], dump)
    start_new = at(log, ['gcloud compute ssh', 'docker compose up -d'], restore)
    at(log, ['curl', 'http_code', 'https://203-0-113-20.sslip.io'], start_new)
    report = result['reports'][-1]
    assert (report['event'], report['cloud'], report['from']) == ('switched', 'gcp', 'aws')
    assert isinstance(report['downtimeSeconds'], int)


def test_switch_that_fails_its_health_check_puts_the_app_back_on_the_old_cloud(setup):
    result = run(setup(), 'run.sh', ['switch', 'gcp', 'aws'], HEALTH_FAIL='203-0-113-20')
    assert result['status'] != 0
    log = result['log']
    stop_old = at(log, ['aws ssm send-command', 'docker compose ps --services'])
    # The old app comes back first: a cancelled job can have only seconds left.
    back = at(log, ['aws ssm send-command', 'docker compose up -d'], stop_old)
    at(log, ['gcloud compute ssh', 'docker compose stop'], back)
    assert [report['event'] for report in result['reports']] == ['switch_failed']
    assert result['reports'][0]['cloud'] == 'aws'


def test_switch_that_fails_while_copying_data_also_puts_the_app_back(setup):
    result = run(setup(), 'run.sh', ['switch', 'gcp', 'aws'], REMOTE_FAIL='pg_restore')
    assert result['status'] != 0
    assert at(result['log'], ['aws ssm send-command', 'docker compose up -d'], at(result['log'], ['pg_restore'])) > 0
    assert [report['event'] for report in result['reports']] == ['switch_failed']


def test_rollback_stops_the_current_cloud_and_starts_the_previous_one(setup):
    result = run(setup(), 'run.sh', ['rollback', 'aws', 'gcp'])
    assert result['status'] == 0, result['output']
    stop = at(result['log'], ['gcloud compute ssh', 'docker compose ps --services'])
    at(result['log'], ['aws ssm send-command', 'docker compose up -d'], stop)
    assert result['reports'][-1]['event'] == 'rolled_back'


def test_rollback_that_fails_its_health_check_restarts_the_app_where_it_was(setup):
    result = run(setup(), 'run.sh', ['rollback', 'aws', 'gcp'], HEALTH_FAIL='203-0-113-10')
    assert result['status'] != 0
    back = at(result['log'], ['gcloud compute ssh', 'docker compose up -d'], at(result['log'], ['curl', 'http_code']))
    at(result['log'], ['aws ssm send-command', 'docker compose ps --services'], back)
    assert not [report for report in result['reports'] if report['event'] == 'rolled_back']


def test_a_404_or_401_page_is_not_a_healthy_deploy(setup):
    for code in ('404', '401'):
        result = run(setup(), 'run.sh', ['deploy', 'aws', '', 'req1'], HEALTH_FAIL='203-0-113-10', HEALTH_CODE=code)
        assert result['status'] != 0, code
        assert not [report for report in result['reports'] if report['event'] == 'deployed'], code


def test_destroy_and_report_do_what_they_say(setup):
    destroyed = run(setup(), 'run.sh', ['destroy', 'gcp'])
    assert destroyed['status'] == 0, destroyed['output']
    at(destroyed['log'], ['tofu', 'infra/gcp', 'destroy'])
    assert destroyed['reports'][-1]['event'] == 'destroyed'
    reported = run(setup(), 'run.sh', ['report', 'aws'])
    assert reported['status'] == 0, reported['output']
    report = reported['reports'][-1]
    assert (report['costMonthToDate'], report['currency'], report['costScope']) == (4.2, 'USD', 'aws-account'), 'account-wide, with its currency'
    assert report['costAccount'] == '123456789012', 'the account the total belongs to'
    assert report['resources'] == {'cpuLoadPercent': 12.5, 'memoryPercent': 40, 'diskPercent': 20}
    assert report['credits'][0]['amount'] == '100.00'
    gcp = run(setup(), 'run.sh', ['report', 'gcp'])['reports'][-1]
    assert (gcp['costMonthToDate'], gcp['costScope']) == (None, 'unavailable'), 'GCP spend is marked unavailable, not left out'


def test_a_remote_command_that_never_settles_stops_waiting(setup):
    # Found with the Floci emulator, which never finishes SSM commands: the wait used to have no end.
    reported = run(setup(), 'run.sh', ['report', 'aws'], REMOTE_PENDING='1', CLOUDHOP_REMOTE_WAIT='5')
    assert 'did not finish the command in 5 s (last status: InProgress)' in reported['output'], reported['output']
    assert reported['reports'] and reported['reports'][-1]['event'] == 'report', 'the report still goes out, without server load'
    at(reported['log'], ['ssm send-command', '--timeout-seconds 120'])


def test_run_script_refuses_unknown_actions_clouds_and_unconnected_clouds_before_touching_anything(setup):
    case = setup()
    for args in [['delete-everything', 'aws'], ['deploy', 'azure'], ['deploy', '../../etc'], ['switch', 'gcp', 'aws;rm -rf /'], ['deploy', 'aws"; cat /etc/passwd; "'], ['deploy', 'aws', '', 'id; rm -rf /'], ['deploy', 'aws', '', 'x' * 65]]:
        result = run(case, 'run.sh', args)
        assert result['status'] == 2, ' '.join(args)
        assert result['log'] == [], f"nothing may run for {' '.join(args)}"
    # A project connected only to AWS refuses GCP even though GCP is a known cloud.
    config_path = case / 'repo' / '.cloudhop' / 'config.json'
    config = json.loads(config_path.read_text())
    del config['clouds']['gcp']
    config_path.write_text(json.dumps(config))
    refused = run(case, 'run.sh', ['deploy', 'gcp'])
    assert refused['status'] == 2
    assert 'not connected' in refused['output']
    assert refused['log'] == []


def test_verify_reports_which_actions_the_deploy_identity_may_do_on_each_cloud(setup):
    aws = run(setup(), 'run.sh', ['verify', 'aws'])
    assert aws['status'] == 0, aws['output']
    general = at(aws['log'], ['aws iam simulate-principal-policy', 'role/cloudhop-', '-deploy', 'iam:CreateUser'])
    # Server actions are asked as for this project's tagged resources; without the tag the simulator denies them.
    assert 'ContextKeyName=aws:ResourceTag/cloudhop-project,ContextKeyValues=cloudhop-' in aws['log'][general]
    assert 'ssm:SendCommand' not in aws['log'][general]
    send = at(aws['log'], ['aws iam simulate-principal-policy', '--action-names ssm:SendCommand', 'ssm:resourceTag/cloudhop-project', ':instance/', 'document/AWS-RunShellScript'])
    assert send > general
    access = next(report for report in aws['reports'] if report['event'] == 'access')
    assert access['checks'] == [{'action': 'ec2:RunInstances', 'allowed': True}, {'action': 'ec2:TerminateInstances', 'allowed': True},
                                {'action': 'ec2:AuthorizeSecurityGroupIngress', 'allowed': True}, {'action': 'ssm:SendCommand', 'allowed': True},
                                {'action': 'iam:CreateUser', 'allowed': False}]
    # One resource denied (say, the document) means the command cannot be sent.
    denied = run(setup(), 'run.sh', ['verify', 'aws'], SEND_DOC_DECISION='implicitDeny')
    assert {'action': 'ssm:SendCommand', 'allowed': False} in next(report for report in denied['reports'] if report['event'] == 'access')['checks']

    gcp = run(setup(), 'run.sh', ['verify', 'gcp'])
    assert gcp['status'] == 0, gcp['output']
    at(gcp['log'], ['curl', 'cloudresourcemanager.googleapis.com/v3/projects/', ':testIamPermissions'])
    access = next(report for report in gcp['reports'] if report['event'] == 'access')
    assert access['cloud'] == 'gcp'
    assert [check['action'] for check in access['checks'] if check['allowed']] == ['compute.instances.create', 'compute.instances.delete']
    assert any(check['action'] == 'resourcemanager.projects.setIamPolicy' and not check['allowed'] for check in access['checks'])


def test_switch_refuses_the_same_cloud_as_source(setup):
    result = run(setup(), 'run.sh', ['switch', 'aws', 'aws'])
    assert result['status'] != 0
    assert not any('apply' in line for line in result['log']), 'nothing may be created'


def test_ci_sh_turns_a_non_github_ci_token_into_cloud_access_then_runs_the_action(setup):
    for provider in ['gitlab', 'bitbucket', 'azure']:
        result = run(setup(provider), 'ci.sh', [], CLOUDHOP_OIDC_TOKEN='oidc-token-from-ci', CLOUDHOP_ACTION='verify', CLOUDHOP_CLOUD='aws')
        assert result['status'] == 0, f"{provider}: {result['output']}"
        at(result['log'], ['gcloud iam workload-identity-pools create-cred-config', 'workloadIdentityPools/ch-', '--credential-source-file'])
        at(result['log'], ['gcloud auth login --cred-file'])
        at(result['log'], ['aws sts get-caller-identity'])
        assert any(report['event'] == 'verified' for report in result['reports']), provider
    missing = run(setup('gitlab'), 'ci.sh', [], CLOUDHOP_OIDC_TOKEN='', CLOUDHOP_ACTION='verify', CLOUDHOP_CLOUD='aws')
    assert missing['status'] != 0
    assert 'No OIDC token' in missing['output']


def start_then_kill(case, kill_group):
    """Runs a switch and stops it during the database copy: by a stop signal, or killed outright as a CI does."""
    (case / 'stubs/aws').write_text((case / 'stubs/aws').read_text().replace('case "$*" in', 'case "$*" in\n  *send-command*pg_dump*) touch "$STUB_DIR/copying"; /bin/sleep 3; echo cmd-1 ;;', 1), newline='\n')
    env = {**os.environ, 'PATH': os.pathsep.join([str(case / 'stubs'), PATH]), 'STUB_DIR': str(case), 'CLOUDHOP_REPORT_TOKEN': 'report-token', 'CLOUDHOP_RUN_ID': 'run-7', 'GITHUB_RUN_ID': '', 'GITHUB_SHA': ''}
    process = subprocess.Popen([BASH, '.cloudhop/run.sh', 'switch', 'gcp', 'aws', 'req1'], cwd=case / 'repo', env=env, start_new_session=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 30
    while not (case / 'copying').exists():
        assert time.time() < deadline
        time.sleep(0.05)
    os.killpg(process.pid, signal.SIGKILL if kill_group else signal.SIGTERM)
    process.wait(timeout=60)
    return process.returncode


@pytest.mark.skipif(os.name == 'nt', reason='needs POSIX signals')
def test_a_cancelled_switch_restarts_the_app_where_it_was(setup):
    case = setup()
    assert start_then_kill(case, kill_group=False) == 1
    log = [line for line in (case / 'log').read_text().split('\n') if line]
    at(log, ['aws ssm send-command', 'docker compose up -d'], at(log, ['aws ssm send-command', 'xargs -r docker compose stop']))
    assert json.loads((case / 'reports').read_text().splitlines()[-1])['event'] == 'switch_failed'


@pytest.mark.skipif(os.name == 'nt', reason='needs POSIX signals')
def test_a_killed_switch_is_put_back_by_the_pipelines_last_step(setup):
    case = setup()
    start_then_kill(case, kill_group=True)
    assert not (case / 'reports').exists()
    before = len([line for line in (case / 'log').read_text().split('\n') if line])
    recovered = run(case, 'run.sh', ['recover', 'gcp', 'aws', 'req1'])
    assert recovered['status'] == 0, recovered['output']
    up = at(recovered['log'], ['aws ssm send-command', 'docker compose up -d'], before)
    at(recovered['log'], ['gcloud compute ssh', 'docker compose stop'], up)
    assert [(report['event'], report['cloud'], report['requestId']) for report in recovered['reports']] == [('switch_failed', 'aws', 'req1')]
    again = run(case, 'run.sh', ['recover', 'gcp', 'aws', 'req1'])
    assert again['status'] == 0 and len(again['log']) == len(recovered['log']), 'nothing left to do'


def test_recover_does_nothing_after_a_finished_or_already_restored_switch(setup):
    for extra in ({}, {'HEALTH_FAIL': '203-0-113-20'}):
        case = setup()
        first = run(case, 'run.sh', ['switch', 'gcp', 'aws'], **extra)
        assert len(first['reports']) == 1, first['output']
        assert len(run(case, 'run.sh', ['recover', 'gcp', 'aws'])['log']) == len(first['log'])


SETTINGS = {'PLAIN': 'hello', 'DOLLAR': 'pa$$w0rd$HOME', 'BRACES': 'a${X}b', 'HASH': 'secret #1', 'QUOTE': "it's $5 \"q\" \\n", 'SLASH': 'C:\\dir\\', 'BOTH': "'a\\$b\\"[1:], 'EQUALS': 'a=b==',
            'URL': 'postgres://u:p$x@h/db?a=1&b=2', 'UNICODE': 'caf\u00e9'}


def app_env(value):
    script = (TEMPLATE_DIR / 'run.sh').read_text(encoding='utf-8')
    function = script[script.index('app_env() {'):]
    function = function[:function.index('\n}\n') + 3]
    return subprocess.run([BASH, '-c', function + 'app_env'], env={**os.environ, 'CLOUDHOP_ENV': value}, capture_output=True, encoding='utf-8', check=True).stdout


def test_app_settings_are_quoted_so_compose_keeps_them_as_typed():
    lines = app_env('\n'.join(f'{name}={value}' for name, value in SETTINGS.items())).splitlines()
    assert lines[1] == "DOLLAR='pa$$w0rd$HOME'" and lines[3] == "HASH='secret #1'"
    assert lines[4] == r"""QUOTE="it's \$5 \"q\" \\n" """.strip()
    # Already quoted values, comments and blank lines are the user's own; a line inside a quoted value is not a setting.
    kept = '# note\n\nA="x $B"\nB=\'y\'\nKEY="-----BEGIN\nabc=$x\nEND"\nEMPTY='
    assert app_env(kept).rstrip('\n') == kept
    assert app_env('A=1\r\nKEY="a\nb=c"\nZ=$9').splitlines() == ["A='1'", 'KEY="a', 'b=c"', "Z='$9'"]


@pytest.mark.skipif(not shutil.which('docker') or subprocess.run(['docker', 'compose', 'version'], capture_output=True).returncode != 0, reason='needs docker compose')
def test_docker_compose_reads_the_quoted_settings_back_unchanged(tmp_path):
    (tmp_path / '.env').write_text(app_env('\n'.join(f'{name}={value}' for name, value in SETTINGS.items())), encoding='utf-8', newline='\n')
    (tmp_path / 'compose.yml').write_text('services: {app: {image: x, env_file: .env}}')
    shown = subprocess.run(['docker', 'compose', 'config', '--format', 'json'], cwd=tmp_path, capture_output=True, encoding='utf-8')
    assert shown.returncode == 0, shown.stderr
    # config prints $ doubled, so its output can be used as a Compose file again.
    assert {name: value.replace('$$', '$') for name, value in json.loads(shown.stdout)['services']['app']['environment'].items()} == SETTINGS


def test_a_running_server_is_never_replaced_by_a_newer_image():
    # Its disk holds the database. Both providers replace the server when these change.
    assert 'ignore_changes = [ami, user_data]' in (TEMPLATE_DIR / 'aws.tf').read_text(encoding='utf-8')
    assert 'ignore_changes = [boot_disk[0].initialize_params[0].image, metadata_startup_script]' in (TEMPLATE_DIR / 'gcp.tf').read_text(encoding='utf-8')


def test_a_server_stopped_by_hand_is_started_again(setup):
    aws = (TEMPLATE_DIR / 'aws.tf').read_text(encoding='utf-8')
    assert re.search(r'resource "aws_ec2_instance_state" "vm" \{\n\s+instance_id = aws_instance\.vm\.id\n\s+state\s+= "running"\n\}', aws)
    stopped = run(setup(), 'run.sh', ['deploy', 'gcp'], GCP_STATUS='TERMINATED')
    assert stopped['status'] == 0, stopped['output']
    start = at(stopped['log'], ['gcloud compute instances start', '-vm --zone us-central1-a --project acme-shop'], at(stopped['log'], ['tofu', 'infra/gcp', 'apply']))
    at(stopped['log'], ['gcloud compute ssh', 'test -f /opt/cloudhop/ready'], start)
    running = run(setup(), 'run.sh', ['deploy', 'gcp'])
    assert running['status'] == 0 and not any('instances start' in line for line in running['log'])
    paused = run(setup(), 'run.sh', ['deploy', 'gcp'], GCP_STATUS='SUSPENDED')
    assert paused['status'] == 0 and at(paused['log'], ['gcloud compute instances resume'])
    stopping = run(setup(), 'run.sh', ['deploy', 'gcp'], GCP_STATUS='STOPPING', GCP_STATUS_NEXT='TERMINATED')
    assert stopping['status'] == 0 and at(stopping['log'], ['gcloud compute instances start'])
    unknown = run(setup(), 'run.sh', ['deploy', 'gcp'], GCP_STATUS='error')
    assert unknown['status'] != 0 and 'Could not look up the server on GCP' in unknown['output']


@pytest.mark.parametrize('shown, upgrades', [
    ('github.com/docker/buildx 0.12.2-m.2 e9943654268c252e90db95362d82b047b5b1c66d', True),  # Amazon Linux
    ('github.com/docker/buildx v0.12.1 30feaa1a915b869ebc2eea6328624b49facd4bfb', True),
    ('github.com/docker/buildx v0.17.0 abc1.2', False),
    ('github.com/docker/buildx 0.39.1 abc', False),
    ('', False),
])
def test_an_old_image_builder_is_replaced_however_its_version_is_written(tmp_path, shown, upgrades):
    text = (TEMPLATE_DIR / 'run.sh').read_text(encoding='utf-8')
    script = re.search(r"^NEW_BUILDER='(.*?)'$", text, re.S | re.M).group(1)
    # Only the decision runs here: the download is a stand-in that says it was asked for, then stops.
    stubs = f"docker() {{ echo '{shown}'; }}; uname() {{ echo x86_64; }}; curl() {{ echo upgrade; return 1; }}\n"
    result = subprocess.run([BASH, '-c', stubs + script], cwd=tmp_path, capture_output=True, text=True)
    assert ('upgrade' in result.stdout) is upgrades, result.stdout + result.stderr


def test_a_result_cloudhop_did_not_record_fails_the_run(setup):
    lost = run(setup(), 'run.sh', ['switch', 'gcp', 'aws', 'req1'], REPORT_FAIL='1')
    assert lost['status'] != 0 and 'did not record it' in lost['output'], lost['output']
    refused = run(setup(), 'run.sh', ['deploy', 'aws', '', 'req1'], REPORT_ANSWER='{"ok":true,"applied":false,"reason":"A newer action was approved."}')
    assert refused['status'] != 0 and 'A newer action was approved.' in refused['output']
    assert [report['event'] for report in refused['reports']] == ['deployed'], 'the app runs, so no failure is reported on top'
    again = run(setup(), 'run.sh', ['deploy', 'aws', '', 'req1'], REPORT_ANSWER='{"ok":true,"applied":false,"current":true,"reason":"This run already reported."}')
    assert again['status'] == 0, 'the same report twice is no error'
    by_hand = run(setup(), 'run.sh', ['deploy', 'aws'], REPORT_ANSWER='{"ok":true,"applied":false,"reason":"No approved run matches this report."}')
    assert by_hand['status'] == 0 and 'not started from Cloudhop' in by_hand['output']


def test_nothing_changes_without_a_working_report_token(setup):
    missing = run(setup(), 'run.sh', ['switch', 'gcp', 'aws', 'req1'], CLOUDHOP_REPORT_TOKEN='')
    assert missing['status'] != 0 and 'CLOUDHOP_REPORT_TOKEN secret is missing' in missing['output']
    assert missing['log'] == []
    refused = run(setup(), 'run.sh', ['switch', 'gcp', 'aws', 'req1'], STARTED_CODE='401')
    assert refused['status'] != 0 and 'refused CLOUDHOP_REPORT_TOKEN' in refused['output']
    assert not any('tofu' in line or 'ssm' in line for line in refused['log'])
    unreachable = run(setup(), 'run.sh', ['deploy', 'aws', '', 'req1'], STARTED_CODE='000')
    assert unreachable['status'] == 0, 'Cloudhop being down for a moment does not stop a deploy'
    # The health path is unknown then, so a 404 at "/" is an app that runs. A 5xx still is not.
    for code, works in (('404', True), ('502', False)):
        result = run(setup(), 'run.sh', ['deploy', 'aws', '', 'req1'], STARTED_CODE='000', HEALTH_FAIL='203-0-113-10', HEALTH_CODE=code)
        assert (result['status'] == 0) is works, result['output']


def test_a_switch_that_already_happened_only_updates_cloudhops_record(setup):
    done = run(setup(), 'run.sh', ['switch', 'gcp', 'aws', 'req2'], APP_STATE='moved:gcp stopped', APP_STATE_GCP='running')
    assert done['status'] == 0, done['output']
    assert not any('pg_dump' in line or 'compose stop' in line or 'apply' in line for line in done['log']), 'the old database copy stays where it is'
    assert [(report['event'], report['cloud'], report['from'], report['requestId']) for report in done['reports']] == [('switched', 'gcp', 'aws', 'req2')]
    elsewhere = run(setup(), 'run.sh', ['switch', 'gcp', 'aws', 'req2'], APP_STATE='moved:hetzner stopped')
    assert elsewhere['status'] != 0 and 'already moved from aws to hetzner' in elsewhere['output']
    stopped = run(setup(), 'run.sh', ['switch', 'gcp', 'aws', 'req2'], APP_STATE='stopped')
    assert stopped['status'] != 0 and 'may be an old copy' in stopped['output']
    for result in (elsewhere, stopped):
        assert not any('pg_dump' in line or 'compose stop' in line for line in result['log'])
        assert [report['event'] for report in result['reports']] == ['run_failed']


def test_a_deploy_does_not_wake_the_old_copy_after_a_move(setup):
    def deploy(case=None, **extra):
        return run(case or setup(), 'run.sh', ['deploy', 'aws', '', 'req1'], APP_STATE='moved:gcp stopped', **extra)

    def started(result):
        return any('docker compose up' in line for line in result['log'])
    # Running or not, answering or not: the server with the app has the newer data.
    for extra in ({'APP_STATE_GCP': 'running'}, {'APP_STATE_GCP': 'running', 'HEALTH_FAIL': '203-0-113-20'}, {'APP_STATE_GCP': 'stopped'}):
        result = deploy(**extra)
        assert result['status'] != 0 and 'moved from aws to gcp and lives there now' in result['output'], result['output']
        assert not started(result)
    unsure = deploy(REMOTE_FAIL='moved:')
    assert unsure['status'] != 0 and 'Could not read the server on aws' in unsure['output'] and not started(unsure)
    for extra in ({}, {'NO_SERVER': '1'}):
        gone = deploy(**extra)
        assert gone['status'] == 0 and started(gone), 'the app is not on the other cloud any more, so this one is used again'


def test_a_move_to_a_cloud_nobody_can_check_stops_a_deploy_until_the_user_says_it_is_gone(setup):
    case = setup()
    gcloud = case / 'stubs/gcloud'
    gcloud.write_text(gcloud.read_text().replace('case "$*" in', 'case "$*" in\n  *"compute ssh"*) exit 1 ;;', 1), newline='\n')
    args = ['deploy', 'aws', '', 'req1']
    unknown = run(case, 'run.sh', args, APP_STATE='moved:gcp stopped')
    assert unknown['status'] != 0 and 'could not be checked' in unknown['output'] and 'remove it from "clouds"' in unknown['output'], unknown['output']
    assert not any('docker compose up' in line for line in unknown['log'])
    path = case / 'repo/.cloudhop/config.json'
    config = json.loads(path.read_text())
    del config['clouds']['gcp']
    path.write_text(json.dumps(config))
    assert run(case, 'run.sh', args, APP_STATE='moved:gcp stopped')['status'] == 0


def test_a_move_is_only_recorded_again_where_the_app_really_is(setup):
    args = ['switch', 'gcp', 'aws', 'req2']
    for extra in ({}, {'NO_SERVER': '1'}):
        gone = run(setup(), 'run.sh', args, APP_STATE='moved:gcp stopped', **extra)
        assert gone['status'] != 0 and 'no longer on gcp' in gone['output'] and 'deploy on aws' in gone['output'], gone['output']
        assert [report['event'] for report in gone['reports']] == ['run_failed']
    # It lives there but is down: the record is put right, so the user can deploy there, and the run says what is wrong.
    down = run(setup(), 'run.sh', args, APP_STATE='moved:gcp stopped', APP_STATE_GCP='stopped', HEALTH_FAIL='203-0-113-20')
    assert down['status'] != 0 and 'Deploy on gcp to start it' in down['output'], down['output']
    assert [(report['event'], report.get('url')) for report in down['reports']] == [('switched', 'https://203-0-113-20.sslip.io')]


@pytest.mark.parametrize('action, source, cloud', [('switch', 'aws', 'gcp'), ('rollback', 'gcp', 'aws')])
def test_a_lookup_that_fails_during_a_switch_never_starts_the_old_app_while_the_switch_goes_on(setup, action, source, cloud):
    # From the moment the old app is told to stop, every lookup of the server's id fails.
    result = run(setup(), 'run.sh', [action, cloud, source], FAIL_LOOKUP='xargs -r docker compose stop')
    assert result['status'] == 0, result['output']
    assert 'did not finish' not in result['output']
    assert [report['event'] for report in result['reports']] == [{'switch': 'switched', 'rollback': 'rolled_back'}[action]]
    early = run(setup(), 'run.sh', [action, cloud, source], FAIL_LOOKUP='.')
    assert early['status'] != 0 and not any('compose stop' in line for line in early['log']), 'one that fails before changes nothing'


def test_a_failure_inside_a_command_substitution_puts_the_app_back_once(tmp_path):
    script = (TEMPLATE_DIR / 'run.sh').read_text(encoding='utf-8')
    options = '\n'.join(re.findall(r'^(?:set|shopt) -.*$', script, re.M)[:2])
    trap = next(line.strip() for line in script.splitlines() if line.strip().startswith('trap ') and 'BASHPID' in line)
    body = options + '\nput_back() { trap - ERR; echo "put back" >&2; }\n' + trap + '\nlook() { false; echo half; }\nvalue="$(look)"\necho "went on with $value"\n'
    (tmp_path / 't.sh').write_text(body, newline='\n')
    result = subprocess.run([BASH, 't.sh'], cwd=tmp_path, capture_output=True, text=True)
    assert (result.returncode, result.stdout, result.stderr.count('put back')) == (1, '', 1), result.stdout + result.stderr


def test_a_switch_leaves_a_note_on_the_old_server(setup):
    result = run(setup(), 'run.sh', ['switch', 'gcp', 'aws', 'req1'])
    assert result['status'] == 0, result['output']
    note = at(result['log'], ['ssm send-command', 'echo gcp > /opt/cloudhop/moved'])
    assert note > at(result['log'], ['curl', 'http_code', '203-0-113-20'])


def test_a_failed_deploy_brings_the_running_version_back_and_says_so(setup):
    result = run(setup(), 'run.sh', ['deploy', 'aws', '', 'req1'], KEPT_RELEASE='kept', HEALTH_FAIL='203-0-113-10', HEALTH_CODE='404')
    assert result['status'] != 0
    assert 'last answer: 404' in result['output'] and 'set the health path' in result['output']
    started = at(result['log'], ['ssm send-command', 'docker compose up -d'])
    at(result['log'], ['ssm send-command', 'cp -p previous/compose.yml'], started + 1)
    assert [(report['event'], report['action'], report['restored'], report['requestId']) for report in result['reports']] == [('run_failed', 'deploy', True, 'req1')]
    first = run(setup(), 'run.sh', ['deploy', 'aws', '', 'req1'], HEALTH_FAIL='203-0-113-10')
    assert first['reports'][-1]['restored'] is False and not any('previous/compose.yml .' in line for line in first['log']), 'a first deploy has nothing to go back to'


def test_the_health_path_from_cloudhop_is_the_one_checked(setup):
    result = run(setup(), 'run.sh', ['deploy', 'aws', '', 'req1'], STARTED_ANSWER='{"ok":true,"healthPath":"/api/health"}')
    assert result['status'] == 0, result['output']
    at(result['log'], ['curl', 'http_code', 'sslip.io/api/health'])


def test_settings_cloudhop_owns_are_left_out_of_the_env_file(setup):
    case = setup()
    text = 'A=1\nDB_PASSWORD="two\nlines"\nexport SITE_HOST=x.example.com\nB=2'
    functions = (case / 'repo/.cloudhop/run.sh').read_text()
    body = functions[functions.index('app_env() {'):]
    body = body[:body.index('\n}\n') + 3]
    result = subprocess.run([BASH, '-c', body + 'app_env'], env={**os.environ, 'CLOUDHOP_ENV': text}, capture_output=True, text=True)
    assert result.stdout.splitlines() == ["A='1'", "B='2'"]
    assert 'DB_PASSWORD' in result.stderr and 'SITE_HOST' in result.stderr and 'two' not in result.stderr


def test_waiting_for_another_command_on_the_server_has_an_end(setup):
    result = run(setup(), 'run.sh', ['switch', 'gcp', 'aws'])
    locks = [line for line in result['log'] if 'flock' in line]
    assert len(locks) >= 2 and all('flock -w 300 9' in line for line in locks)


DOCKER = bool(shutil.which('docker')) and subprocess.run(['docker', 'info'], capture_output=True).returncode == 0


@pytest.mark.skipif(not DOCKER, reason='needs a running Docker')
def test_redis_data_moves_into_the_named_volume_once(tmp_path):
    """Servers set up before the "redis" volume kept the data in an unnamed one, which Compose leaves behind."""
    keep = re.search(r"^KEEP_REDIS='(.*?)'$", (TEMPLATE_DIR / 'run.sh').read_text(encoding='utf-8'), re.S | re.M).group(1)
    project = f'cloudhop-test-{os.getpid()}'
    env = {**os.environ, 'COMPOSE_PROJECT_NAME': project, 'MSYS_NO_PATHCONV': '1'}
    before = 'services: {redis: {image: "redis:7"}}'
    after = 'services: {redis: {image: "redis:7", volumes: ["redis:/data"]}}\nvolumes: {redis: }'

    def start(compose):
        (tmp_path / 'compose.yml').write_text(compose)
        result = subprocess.run([BASH, '-c', f'{keep}\ndocker compose up -d --wait'], cwd=tmp_path, env=env, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr

    def redis(*command):
        return subprocess.run(['docker', 'compose', 'exec', '-T', 'redis', 'redis-cli', *command], cwd=tmp_path, env=env, capture_output=True, text=True).stdout.strip()

    def volumes():
        name = subprocess.run(['docker', 'compose', 'ps', '-q', 'redis'], cwd=tmp_path, env=env, capture_output=True, text=True).stdout.strip()
        return subprocess.run(['docker', 'inspect', '-f', '{{range .Mounts}}{{.Name}}{{end}}', name], capture_output=True, text=True).stdout.strip()
    unnamed = ''
    try:
        start(before)
        unnamed = volumes()
        redis('set', 'visits', '41')
        start(after)
        assert redis('get', 'visits') == '41'
        assert volumes() == f'{project}_redis'
        redis('set', 'visits', '42')
        start(after)
        assert redis('get', 'visits') == '42', 'an older copy never comes back'
    finally:
        subprocess.run(['docker', 'compose', 'down', '-v'], cwd=tmp_path, env=env, capture_output=True)
        if unnamed:
            subprocess.run(['docker', 'volume', 'rm', unnamed], capture_output=True)
