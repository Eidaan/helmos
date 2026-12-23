"""Limits on sign-in attempts, kept in Postgres so they survive a restart and hold for every
server process, and the address they count by."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import socket
import time

from fastapi import Request
from sqlalchemy import text

from ..config import get_settings
from ..db import global_session
from ..kernel.errors import HelmosError

HOST_TTL_S = 30.0
_hosts: dict[str, tuple[float, frozenset[str]]] = {}


class TooMany(HelmosError):
    status = 429
    code = "rate_limited"


class RateLimiter:
    """At most ``limit`` tries per key in a window that opens with the first one. The key is stored
    as a keyed hash, so no email or address is written down."""

    def __init__(self, name: str, limit: int, window_s: int) -> None:
        self.name, self.limit, self.window = name, limit, window_s

    def _key(self, key: str) -> str:
        digest = hmac.new(get_settings().secret_key.encode(), f"{self.name}:{key}".encode(), hashlib.sha256)
        return f"{self.name}:{digest.hexdigest()[:40]}"

    def check(self, key: str) -> None:
        with global_session() as s:  # its own transaction, so a refused sign-in still counts
            hits = s.execute(
                text(
                    "INSERT INTO rate_limits (key, window_start, hits) VALUES (:k, now(), 1) "
                    "ON CONFLICT (key) DO UPDATE SET "
                    "hits = CASE WHEN rate_limits.window_start <= now() - make_interval(secs => :w) "
                    "THEN 1 ELSE rate_limits.hits + 1 END, "
                    "window_start = CASE WHEN rate_limits.window_start <= now() - make_interval(secs => :w) "
                    "THEN now() ELSE rate_limits.window_start END RETURNING hits"
                ),
                {"k": self._key(key), "w": self.window},
            ).scalar_one()
        if hits > self.limit:
            wait = "a minute" if self.window <= 60 else f"{max(1, self.window // 60)} minutes"
            raise TooMany(f"too many attempts; wait {wait} and try again")


def clear_old(hours: int = 24) -> int:
    with global_session() as s:
        q = text("DELETE FROM rate_limits WHERE window_start < now() - make_interval(hours => :h)")
        return int(s.execute(q, {"h": hours}).rowcount or 0)


def _addresses(host: str) -> frozenset[str]:
    """What a proxy's host name (``caddy``) points at now. Containers get new addresses, so the
    answer is kept only briefly."""
    now = time.monotonic()
    at, got = _hosts.get(host, (0.0, frozenset()))
    if at and now - at < HOST_TTL_S:
        return got
    try:
        got = frozenset(str(i[4][0]) for i in socket.getaddrinfo(host, None))
    except OSError:
        got = frozenset()
    _hosts[host] = (now, got)
    return got


def _trusted(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    for t in get_settings().trusted_proxy_list:
        try:
            if ip in ipaddress.ip_network(t, strict=False):
                return True
        except ValueError:  # a host name
            if addr in _addresses(t):
                return True
    return False


def client_ip(request: Request) -> str:
    """The visitor's address. ``X-Forwarded-For`` is believed only when the connection comes from a
    proxy named in ``HELMOS_TRUSTED_PROXIES``, and only as far back as those proxies go: anything
    a visitor adds to the header themselves sits to the left of that and is ignored."""
    addr = request.client.host if request.client else "?"
    hops = [h.strip() for h in ",".join(request.headers.getlist("x-forwarded-for")).split(",") if h.strip()]
    while hops and _trusted(addr):
        addr = hops.pop()
    return addr
