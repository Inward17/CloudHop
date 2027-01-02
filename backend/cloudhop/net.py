"""One shared HTTP client for every outside call. Tests swap it for one with a fake transport."""
import asyncio
import functools
import inspect
import ipaddress
import logging
import socket
from urllib.parse import urljoin, urlsplit

import httpx

from . import oplog
from .errors import RepoError, Unreachable

log = logging.getLogger('cloudhop')


async def _note_provider_error(response):
    """Platform errors and rate limits go to the operator log: host and path only, never the query or the body."""
    if response.status_code >= 500 or response.status_code == 429:
        url = response.request.url
        oplog.record('provider_error', f'{response.request.method} {url.host}{url.path} answered {response.status_code}', host=url.host, status=response.status_code)


# Idle connections are kept for 30 seconds, not httpx's 5, so that an open project page, which asks every 15 seconds, finds
# one ready. Keep the count low: httpx checks every idle connection on every call, and with 100 of them that check took
# most of the CPU at 400 users and halved what the server could do.
LIMITS = httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=30)


def _client(transport=None):
    return httpx.AsyncClient(timeout=30, limits=LIMITS, headers={'User-Agent': 'cloudhop'}, transport=transport, event_hooks={'response': [_note_provider_error]})


client = _client()
# Fake transports in tests answer made-up hosts that do not resolve, so the address check is off there.
check_addresses = True


def use(transport):
    """Tests: route all outside calls through `transport` (an httpx.MockTransport)."""
    global client, check_addresses
    client = _client(transport)
    check_addresses = False


def guard(service):
    """Decorator for the code that reads another service's answers: a function, or every async method of a class. An
    answer in an unexpected shape becomes one clear error for the user instead of a crash. The details, with where it
    happened, go to the operator log, so a mistake in Cloudhop's own code is still found. No answer at all (a timeout,
    a refused or dropped connection) becomes one that names the service."""
    def wrap(call):
        if isinstance(call, type):
            for name, method in list(vars(call).items()):
                if inspect.iscoroutinefunction(method):
                    setattr(call, name, wrap(method))
            return call

        @functools.wraps(call)
        async def guarded(*args, **kwargs):
            try:
                return await call(*args, **kwargs)
            except (httpx.TooManyRedirects, httpx.DecodingError) as error:
                # An answer came, but not a usable one. Redirects that go round did nothing; an unreadable answer may be
                # to a request that was carried out, so it counts as no answer and nothing is started a second time.
                oplog.record('provider_error', f'{service} sent an unusable answer: {type(error).__name__}')
                kind, status = (RepoError, 502) if isinstance(error, httpx.TooManyRedirects) else (Unreachable, 504)
                raise kind(status, f'{service} sent an answer Cloudhop does not understand. Try again in a few minutes.') from error
            except httpx.RequestError as error:
                oplog.record('provider_error', f'{service} did not answer: {type(error).__name__}')
                raise Unreachable(504, f'{service} is not answering. Try again in a few minutes.') from error
            except (LookupError, TypeError, AttributeError, ValueError, RecursionError) as error:
                log.warning('%s sent an unexpected answer, or Cloudhop misread it', service, exc_info=error)
                raise RepoError(502, f'{service} sent an answer Cloudhop does not understand. Try again in a few minutes.') from error
        return guarded
    return wrap


class UnsafeAddress(Exception):
    """The address is not a public internet host."""


async def check_public(url):
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise UnsafeAddress(url)
    if not check_addresses:
        return
    host = parts.hostname
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            found = await asyncio.get_running_loop().getaddrinfo(host, parts.port or None, type=socket.SOCK_STREAM)
        except OSError as error:
            raise UnsafeAddress(url) from error
        addresses = [ipaddress.ip_address(info[4][0].split('%')[0]) for info in found]
    if not addresses or not all(address.is_global for address in addresses):
        raise UnsafeAddress(url)


async def public_get(url, timeout=15, max_redirects=5):
    """GET for addresses that users or pipelines supply (site URLs). Refuses private, loopback and cloud metadata
    addresses, on the first request and on every redirect.

    ponytail: checks the name, then httpx resolves it again, so a DNS answer that changes in between (rebinding)
    is not caught. Pin the checked IP in the connection if Cloudhop ever runs next to sensitive internal services.
    """
    for _ in range(max_redirects + 1):
        await check_public(url)
        response = await client.get(url, follow_redirects=False, timeout=timeout)
        location = response.headers.get('location')
        if not (response.is_redirect and location):
            return response
        url = urljoin(url, location)
    raise UnsafeAddress('Too many redirects')
