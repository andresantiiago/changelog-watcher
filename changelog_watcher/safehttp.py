"""Outbound HTTP for user-configured sources, Prometheus and webhooks."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from contextvars import ContextVar

import httpcore
import httpx

from .config import get_settings
from .i18n import _

# HTTPX's INFO request log includes the full URL, including webhook credentials.
logging.getLogger("httpx").setLevel(logging.WARNING)

_ALLOW_PRIVATE: ContextVar[bool] = ContextVar("outbound_allow_private", default=False)
_CREDENTIAL_HEADERS = ("Authorization", "Private-Token")


class BlockedDestination(httpx.RequestError):
    pass


class _BlockedAddress(httpcore.ConnectError):
    pass


def origin(value: str | httpx.URL) -> tuple[str, str, int] | None:
    try:
        url = httpx.URL(value)
        if url.scheme in ("http", "https") and url.raw_host and not url.userinfo:
            port = url.port if url.port is not None else (443 if url.scheme == "https" else 80)
            return url.scheme, url.raw_host.decode("ascii"), port
    except httpx.InvalidURL, ValueError:
        pass
    return None


def _allowed(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, private: bool) -> bool:
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        return False
    return private or ip.is_global


async def _guard(request: httpx.Request) -> None:
    target = origin(request.url)
    if target is None:
        raise BlockedDestination(_("destination not allowed: {host}", host=request.url.host), request=request)

    # HTTPX preserves extensions across redirects. It only strips its standard Authorization header.
    credential_origin = request.extensions.get("credential_origin")
    if credential_origin is not None and target != credential_origin:
        for header in _CREDENTIAL_HEADERS:
            request.headers.pop(header, None)
    elif any(h in request.headers for h in _CREDENTIAL_HEADERS):
        if target[0] != "https":
            raise BlockedDestination(_("destination not allowed: {host}", host=target[1]), request=request)
        request.extensions["credential_origin"] = target


class _NetworkBackend(httpcore.AnyIOBackend):
    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        try:
            async with asyncio.timeout(timeout):
                records = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
                addresses = dict.fromkeys(ipaddress.ip_address(record[4][0]) for record in records)
                if not addresses or any(not _allowed(ip, _ALLOW_PRIVATE.get()) for ip in addresses):
                    raise _BlockedAddress(_("destination not allowed: {host}", host=host))
                error = None
                for ip in addresses:
                    try:
                        return await super().connect_tcp(str(ip), port, timeout, local_address, socket_options)
                    except httpcore.ConnectError as exc:
                        error = exc
                raise httpcore.ConnectError(f"Could not connect to {host}") from error
        except TimeoutError as exc:
            raise httpcore.ConnectTimeout(f"Timed out connecting to {host}") from exc
        except OSError as exc:
            raise httpcore.ConnectError(f"Could not resolve {host}") from exc


class _Transport(httpx.AsyncHTTPTransport):
    def __init__(self, verify: bool, private_origins: tuple[str, ...]):
        self._private_origins = {target for url in private_origins if (target := origin(url))}
        # Use HTTPX's HTTP adapter with a pool that validates and connects in one DNS lookup.
        # The pool still sees the original origin for connection reuse, Host, and TLS verification.
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(verify=verify), network_backend=_NetworkBackend(), keepalive_expiry=5
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        token = _ALLOW_PRIVATE.set(origin(request.url) in self._private_origins)
        try:
            return await super().handle_async_request(request)
        except httpx.ConnectError as exc:
            if isinstance(exc.__cause__, _BlockedAddress):
                raise BlockedDestination(str(exc), request=request) from exc
            raise
        finally:
            _ALLOW_PRIVATE.reset(token)


def client(*, verify: bool = True, **kwargs) -> httpx.AsyncClient:
    settings = get_settings()
    transport = _Transport(verify, settings.outbound_private_origins)
    kwargs = {"timeout": settings.http_timeout, "headers": {"User-Agent": "changelog-watcher"}} | kwargs
    # A proxy selected through the environment would resolve the destination outside this policy.
    return httpx.AsyncClient(transport=transport, trust_env=False, event_hooks={"request": [_guard]}, **kwargs)
