"""Fetch OCPI 2.2.1 modules from operator feeds, politely.

Handles the auth methods in the registry (none, header with optional scheme,
query_param, basic), OCPI paging (Link rel="next", or X-Total-Count with offset), and
rate limits: a gap per operator and endpoint taken from the registry, and at least
HOST_GAP seconds between any two requests to one host, because many operators share
Eco-Movement's host.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from .registry import Operator

HOST_GAP = 1.0
PAGE_SIZE = 1000  # Eco-Movement's maximum; others cap it lower themselves
USER_AGENT = "uk-chargepoint-data (+https://github.com/hatstand/uk-chargepoint-data)"


class FeedError(Exception):
    pass


class MissingKey(FeedError):
    pass


@dataclass
class Page:
    url: str
    fetched_at: datetime
    items: list[dict[str, Any]]
    total: int | None


@dataclass
class Pacer:
    """Remembers when each key was last used and sleeps until its gap has passed."""

    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    _last: dict[str, float] = field(default_factory=dict)
    _locks: dict[str, threading.Lock] = field(default_factory=dict)
    _guard: threading.Lock = field(default_factory=threading.Lock)

    def lock(self, key: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(key, threading.Lock())

    def wait(self, key: str, gap: float) -> None:
        last = self._last.get(key)
        if last is not None:
            remaining = last + gap - self.clock()
            if remaining > 0:
                self.sleep(remaining)
        self._last[key] = self.clock()


def credentials(op: Operator, env: Mapping[str, str] = os.environ) -> dict[str, Any]:
    """httpx request kwargs (headers, params, auth) for an operator."""
    auth = op.auth
    if auth.method == "none":
        return {}
    secret = env.get(auth.secret_name or "")
    if not secret:
        raise MissingKey(f"{op.id}: set {auth.secret_name} to fetch this feed")
    if auth.method == "header":
        value = f"{auth.scheme} {secret}" if auth.scheme else secret
        return {"headers": {auth.name or "Authorization": value}}
    if auth.method == "query_param":
        return {"params": {auth.name: secret}}
    if auth.method == "basic":
        user, _, password = secret.partition(":")
        return {"auth": (user, password)}
    raise FeedError(f"{op.id}: auth method {auth.method} not supported")


def unwrap(op: Operator, url: str, body: Any) -> list[dict[str, Any]]:
    if isinstance(body, dict):
        if op.response_envelope == "ocpi":
            code = body.get("status_code")
            if code is not None and not (1000 <= int(code) < 2000):
                raise FeedError(f"{op.id}: {url} answered OCPI status {code}: {body.get('status_message')}")
        data = body.get("data")
        if isinstance(data, list):
            return data
        if isinstance(data, dict):  # a single object, e.g. one location
            return [data]
        if data is None:
            return []
    elif isinstance(body, list):  # some feeds send a bare list
        return body
    raise FeedError(f"{op.id}: {url} did not answer with OCPI records")


def _int_header(resp: httpx.Response, name: str) -> int | None:
    try:
        return int(resp.headers[name])
    except (KeyError, ValueError):
        return None


class Fetcher:
    def __init__(
        self,
        client: httpx.Client | None = None,
        pacer: Pacer | None = None,
        env: Mapping[str, str] = os.environ,
        timeout: float = 60.0,
    ) -> None:
        self.client = client or httpx.Client(
            timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=True
        )
        self.pacer = pacer or Pacer()
        self.env = env

    def _get(self, op: Operator, endpoint: str, url: str, kwargs: dict[str, Any]) -> httpx.Response:
        host = urlsplit(url).netloc
        with self.pacer.lock(host):
            self.pacer.wait(f"{op.id}:{endpoint}", op.gap_for(endpoint))
            self.pacer.wait(f"host:{host}", HOST_GAP)
            resp = self.client.get(url, **kwargs)
        if resp.status_code == 429:
            raise FeedError(f"{op.id}: {url} rate limited us (429)")
        if resp.status_code >= 400:
            raise FeedError(f"{op.id}: {url} answered HTTP {resp.status_code}")
        return resp

    def pages(self, op: Operator, endpoint: str, max_pages: int | None = None) -> Iterator[Page]:
        ep = op.endpoints.get(endpoint)
        if ep is None:
            raise FeedError(f"{op.id}: no {endpoint} endpoint known")
        auth = credentials(op, self.env)
        params = {**auth.get("params", {})}
        if endpoint != "statuses":
            params["limit"] = str(PAGE_SIZE)
        kwargs = {k: v for k, v in auth.items() if k != "params"}
        url = ep.url
        received = 0
        seen: set[str] = set()
        for _ in range(max_pages or 10_000):
            resp = self._get(op, endpoint, url, {**kwargs, "params": params})
            items = unwrap(op, url, resp.json())
            total = _int_header(resp, "X-Total-Count")
            received += len(items)
            yield Page(url=str(resp.url), fetched_at=datetime.now(UTC), items=items, total=total)

            if not items or (total is not None and received >= total):
                return
            nxt = resp.links.get("next", {}).get("url")
            if nxt:
                if nxt in seen:
                    return
                seen.add(nxt)
                # The next link carries the paging params; add back only the key.
                # (httpx replaces a URL's query string with `params`, so merge them.)
                link = httpx.URL(nxt)
                url = str(link.copy_with(query=None))
                params = {**dict(link.params), **auth.get("params", {})}
            elif total is not None:
                params = {**params, "offset": str(received)}
            else:
                return
