"""Pages that wait on a code host ask it for independent things at the same time, over connections that stay open."""
import asyncio

import httpx
import pytest
from test_api import ORIGIN, client, fresh_db, github_routes  # noqa: F401
from test_state_and_costs import shop  # noqa: F401

from cloudhop import db, net

API = 'api.github.com/repos/acme/shop'


def together(hosts, *fragments):
    """Holds the first request to each fragment until all of them have arrived. Asked one after the other, they never do."""
    waiting, everyone = set(), {}

    async def handler(request):
        key = next((item for item in fragments if f'{request.method} {request.url}'.endswith(item)), None)
        if key and key not in waiting:
            event = everyone.setdefault('event', asyncio.Event())
            waiting.add(key)
            if len(waiting) == len(fragments):
                event.set()
            await asyncio.wait_for(event.wait(), 2)
        return hosts.handler(request)
    net.use(httpx.MockTransport(handler))


def test_the_project_page_asks_for_the_repo_and_its_runs_together(shop):  # noqa: F811
    db.run("UPDATE projects SET pr_url = 'https://github.com/acme/shop/pull/1' WHERE id = ?", shop.id)
    together(shop.hosts, '/repos/acme/shop', '/runs?per_page=10')
    assert shop.status()['runsError'] is None


def test_a_new_name_shows_even_when_the_runs_cannot_be_read(shop):  # noqa: F811
    db.run("UPDATE projects SET pr_url = 'https://github.com/acme/shop/pull/1' WHERE id = ?", shop.id)
    shop.hosts.routes = {'GET api.github.com/repos/acme/shop/actions': httpx.Response(404, json={}), f'GET {API}': {'default_branch': 'main', 'full_name': 'acme/store'}}
    status = shop.status()
    assert status['renamedTo'] == 'acme/store' and 'could not find' in status['runsError'] and status['runs'] == []


PROTECT = f'PUT {API}/environments/cloudhop'
POLICIES = f'GET {API}/environments/cloudhop/deployment-branch-policies'


def install(client, shop):  # noqa: F811
    return client.post(f'/api/projects/{shop.id}/install', headers=ORIGIN)


def test_install_protects_the_environment_while_it_prepares_the_files(client, shop):  # noqa: F811
    hosts = shop.host(**{PROTECT: {}, POLICIES: {'branch_policies': [{'name': 'main'}]}})
    together(hosts, '/environments/cloudhop', '/git/ref/heads/main')
    assert install(client, shop).status_code == 200


@pytest.mark.parametrize('again', [False, True])
def test_nothing_is_pushed_before_the_environment_is_protected(client, shop, again):  # noqa: F811
    more = {PROTECT: {}, POLICIES: {'branch_policies': []}, f'POST {API}/environments/cloudhop/deployment-branch-policies': {}}
    if again:
        db.run("UPDATE projects SET pr_url = 'https://github.com/acme/shop/pull/1' WHERE id = ?", shop.id)
        more |= {f'GET {API}/pulls/1': {'state': 'open', 'html_url': 'u', 'head': {'ref': 'cloudhop/install-abc', 'sha': 'tip'}, 'base': {'ref': 'main'}},
                 f'GET {API}/git/commits/tip': {'tree': {'sha': 'tree-tip'}}, f'GET {API}/git/trees/tree-tip': {'tree': []},
                 f'PATCH {API}/git/refs/heads/cloudhop/install-abc': {}, f'PATCH {API}/pulls/1': {}}
    hosts = shop.host(**more)

    async def slow_protection(request):
        if '/environments/' in str(request.url):
            await asyncio.sleep(0.05)
        return hosts.handler(request)
    net.use(httpx.MockTransport(slow_protection))
    assert install(client, shop).status_code == 200
    order = [f"{call['method']} {call['url']}" for call in hosts.calls]
    protected = next(index for index, call in enumerate(order) if call.startswith('POST') and call.endswith('/deployment-branch-policies'))
    pushed = next(index for index, call in enumerate(order) if '/git/refs' in call and not call.startswith('GET'))
    assert protected < pushed


def test_a_repo_that_cannot_be_protected_says_so_in_the_pull_request(client, shop):  # noqa: F811
    hosts = shop.host(**{PROTECT: httpx.Response(403, json={})})
    assert install(client, shop).status_code == 200
    assert 'could not protect' in hosts.json(lambda call: call['method'] == 'POST' and call['url'].endswith('/pulls'))['body']


async def test_connections_to_a_host_are_reused_after_a_busy_moment():
    opened = []

    async def answer(reader, writer):
        opened.append(1)
        try:
            while await reader.readuntil(b'\r\n\r\n'):
                await asyncio.sleep(0.05)  # Slow enough that the whole burst is open at once.
                writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}')
        except (asyncio.IncompleteReadError, ConnectionError):
            writer.close()
    server = await asyncio.start_server(answer, '127.0.0.1', 0, backlog=100)
    address = f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}/'
    async with net._client() as outside:
        for _ in range(2):
            await asyncio.gather(*(outside.get(address) for _ in range(50)))
    server.close()
    assert len(opened) == 50, 'the second burst opened no new connections'
