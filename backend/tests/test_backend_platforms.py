"""Convex and Supabase as backend platforms (accounts and Access view), and detection of the hosted backends an app calls.
Request shapes follow each platform's management API reference; none has run on a real account yet."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from test_hosting import ORIGIN

from cloudhop import db
from cloudhop.analyze import analyze_files
from cloudhop.main import app
from cloudhop.portability import portability_report
from cloudhop.routes import moves as move_routes

CONVEX = 'api.convex.dev/v1'
SUPABASE = 'api.supabase.com/v1'


@pytest.fixture(autouse=True)
def fresh_db():
    db.connect(':memory:')


@pytest.fixture
def client():
    signed_in = TestClient(app, base_url='http://localhost:5173')
    assert signed_in.post('/api/auth/login', json={'token': 'test-admin-token'}, headers=ORIGIN).status_code == 200
    return signed_in


def save(client, kind, token):
    return client.post('/api/accounts', json={'kind': kind, 'token': token}, headers=ORIGIN)


def test_convex_team_token_is_checked_and_lists_its_projects(client, fake_hosts):
    hosts = fake_hosts({
        f'GET {CONVEX}/token_details': {'type': 'teamToken', 'teamId': 41, 'id': 7, 'name': 'cloudhop', 'createTime': 0},
        f'GET {CONVEX}/teams/41/projects': {'items': [{'id': 1, 'name': 'Shop backend', 'slug': 'shop', 'teamId': 41, 'teamSlug': 'acme', 'createTime': 0, 'tags': [],
                                                        'prodDeploymentName': 'happy-otter-123'}], 'pagination': {'hasMore': False}},
    })
    saved = save(client, 'convex', 'convex-team-token-0123456789')
    assert saved.status_code == 201, saved.text
    assert {call['auth'] for call in hosts.calls} == {'Bearer convex-team-token-0123456789'}
    accounts = client.get('/api/accounts').json()['accounts']
    assert next(item for item in accounts if item['kind'] == 'convex')['label'] == 'acme'
    access = client.get(f"/api/accounts/{saved.json()['id']}/access").json()
    assert access['platform'] == 'convex'
    assert access['scopes'] == [{'name': 'Shop backend', 'detail': 'Project, production happy-otter-123'}]
    assert 'CONVEX_DEPLOY_KEY' in access['note']


def test_convex_refuses_project_tokens_and_rejected_tokens(client, fake_hosts):
    fake_hosts({f'GET {CONVEX}/token_details': {'type': 'projectToken', 'projectId': 3, 'id': 7, 'name': 'x', 'createTime': 0}})
    assert save(client, 'convex', 'convex-project-token-0123456789').status_code == 400
    fake_hosts({f'GET {CONVEX}/token_details': httpx.Response(401, json={'code': 'Unauthorized'})})
    assert save(client, 'convex', 'convex-bad-token-0123456789').status_code == 400
    assert not [item for item in client.get('/api/accounts').json()['accounts'] if item['kind'] == 'convex']


def test_supabase_token_is_checked_and_lists_projects_with_their_organization(client, fake_hosts):
    fake_hosts({
        f'GET {SUPABASE}/organizations': [{'id': 'org1', 'name': 'Acme'}],
        f'GET {SUPABASE}/projects': [{'id': 'abcd', 'name': 'shop-db', 'organization_id': 'org1', 'region': 'eu-central-1'}],
    })
    saved = save(client, 'supabase', 'sbp_0123456789abcdefghij')
    assert saved.status_code == 201, saved.text
    access = client.get(f"/api/accounts/{saved.json()['id']}/access").json()
    assert access['platform'] == 'supabase'
    assert access['scopes'] == [{'name': 'shop-db', 'detail': 'Project in Acme, eu-central-1'}]
    assert 'service_role' in access['note']


def test_backend_accounts_are_not_hosting_targets(client, fake_hosts):
    fake_hosts({f'GET {SUPABASE}/organizations': [{'id': 'org1', 'name': 'Acme'}]})
    assert save(client, 'supabase', 'sbp_0123456789abcdefghij').status_code == 201
    from cloudhop import hosting
    assert 'supabase' not in move_routes.SITE_ACCOUNT and 'convex' not in move_routes.SITE_ACCOUNT
    assert not {'supabase', 'convex', 'firebase'} & (set(move_routes.SITE_ACCOUNT) | set(hosting.PLATFORM_TARGETS))


def test_hosted_backends_are_detected_with_evidence_and_stay_portable():
    package = json.dumps({'scripts': {'build': 'npx convex deploy --cmd "vite build"'},
                          'dependencies': {'vite': '5', 'convex': '1', '@supabase/supabase-js': '2', 'firebase': '10', 'appwrite': '16', '@nhost/nhost-js': '3', 'pocketbase': '0.21'}})
    requirements = 'fastapi\nsupabase==2.4\nconvex\n'
    found = analyze_files([{'path': 'web/package.json', 'text': package}, {'path': 'api/requirements.txt', 'text': requirements}])
    bindings = {item['service']: item for item in found['bindings']}
    assert {'Convex', 'Supabase', 'Firebase client', 'Appwrite', 'Nhost', 'PocketBase'} <= set(bindings)
    assert all(bindings[name]['tier'] == 'auto' for name in ('Convex', 'Supabase', 'Firebase client', 'Appwrite', 'Nhost', 'PocketBase'))
    assert bindings['Convex']['evidence']['file'] == 'web/package.json' and bindings['Convex']['evidence']['line'] == 1
    assert 'CONVEX_DEPLOY_KEY' in bindings['Convex']['why']
    assert portability_report(found)['worst'] == 'auto'


def test_firebase_admin_still_needs_redesign_next_to_the_client_sdk():
    package = json.dumps({'dependencies': {'next': '14', 'firebase': '10', 'firebase-admin': '12'}})
    found = analyze_files([{'path': 'package.json', 'text': package}])
    tiers = {item['service']: item['tier'] for item in found['bindings']}
    assert tiers == {'Firebase client': 'auto', 'Firebase': 'redesign'}


FIREBASE = 'firebase.googleapis.com/v1beta1'


def service_account_key(**changes):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    pem = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    return json.dumps({'type': 'service_account', 'project_id': 'shop-prod', 'client_email': 'cloudhop@shop-prod.iam.gserviceaccount.com',
                       'private_key': pem, 'token_uri': 'https://oauth2.googleapis.com/token', **changes})


def test_firebase_service_account_is_checked_and_lists_projects_read_only(client, fake_hosts):
    hosts = fake_hosts({
        'POST oauth2.googleapis.com/token': {'access_token': 'ya29.firebase-read', 'expires_in': 3600},
        f'GET {FIREBASE}/projects': {'results': [{'projectId': 'shop-prod', 'displayName': 'Shop'}]},
    })
    # The key names another token address; Cloudhop must send the signed request to Google's only.
    saved = save(client, 'firebase', service_account_key(token_uri='https://attacker.example/token'))
    assert saved.status_code == 201, saved.text
    assert not any('attacker.example' in call['url'] for call in hosts.calls)
    exchange = next(call for call in hosts.calls if 'oauth2.googleapis.com' in call['url'])
    assertion = dict(part.split('=', 1) for part in exchange['body'].split('&'))['assertion']
    import base64
    claims = json.loads(base64.urlsafe_b64decode(assertion.split('.')[1] + '=='))
    assert claims['scope'] == 'https://www.googleapis.com/auth/firebase.readonly' and claims['aud'] == 'https://oauth2.googleapis.com/token'
    assert claims['exp'] - claims['iat'] <= 3600
    assert next(call for call in hosts.calls if FIREBASE in call['url'])['auth'] == 'Bearer ya29.firebase-read'
    assert next(item for item in client.get('/api/accounts').json()['accounts'] if item['kind'] == 'firebase')['label'] == 'shop-prod'
    access = client.get(f"/api/accounts/{saved.json()['id']}/access").json()
    assert access['platform'] == 'firebase' and access['scopes'] == [{'name': 'Shop', 'detail': 'Project shop-prod'}]
    assert 'never goes into a site build' in access['note']


def test_firebase_refuses_keys_that_are_not_service_accounts_or_that_google_rejects(client, fake_hosts):
    hosts = fake_hosts({'POST oauth2.googleapis.com/token': httpx.Response(400, json={'error': 'invalid_grant'})})
    assert save(client, 'firebase', 'not json at all, just a long string').status_code == 400
    assert save(client, 'firebase', service_account_key(type='authorized_user')).status_code == 400
    assert save(client, 'firebase', service_account_key(private_key='-----BEGIN PRIVATE KEY-----\nbroken\n-----END PRIVATE KEY-----')).status_code == 400
    assert not hosts.calls, 'bad keys are refused before any request'
    assert save(client, 'firebase', service_account_key()).status_code == 400
    assert not [item for item in client.get('/api/accounts').json()['accounts'] if item['kind'] == 'firebase']
