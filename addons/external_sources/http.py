"""
The one way this app talks to outside data sites.

Every request goes to an allow-listed host (settings.COLONY_EXTERNAL_HOSTS) with a timeout, a
generic User-Agent (no personal names or emails), a polite per-host pace, retries with backoff for
transient failures, and a cache so repeated questions don't hit the source again.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.cache import cache

log = logging.getLogger("colony.external")

MAX_BYTES = 20 * 1024 * 1024
RETRY_STATUSES = {429, 500, 502, 503, 504}
MIN_INTERVAL = {"www.ebi.ac.uk": 0.2, "www.informatics.jax.org": 1.0,
                # PubChem's own throttling page is JavaScript-rendered and could not be read; NCBI's
                # general scripting guidance is no more than 3 requests/s, so stay well under it.
                "pubchem.ncbi.nlm.nih.gov": 1.0,
                # RGD states no rate limit anywhere this app could read, so stay slow.
                "rest.rgd.mcw.edu": 1.0}    # seconds between requests per host
_last_call: dict[str, float] = {}
_pace_lock = threading.Lock()


class SourceError(Exception):
    """A source is down, slow, refused the request, or sent something unreadable. The message is safe to show."""


def _check_host(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in settings.COLONY_EXTERNAL_HOSTS:
        raise SourceError(f"{parts.hostname or url} isn't an allowed outside source")
    return parts.hostname


def _pace(host: str) -> None:
    with _pace_lock:
        wait = _last_call.get(host, 0) + MIN_INTERVAL.get(host, 0.5) - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call[host] = time.monotonic()


def _open(url: str) -> bytes:
    """One GET. Split out so tests can replace the network with recorded responses."""
    request = urllib.request.Request(url, headers={"User-Agent": settings.COLONY_EXTERNAL_USER_AGENT,
                                                   "Accept": "application/json, text/plain, */*"})
    with urllib.request.urlopen(request, timeout=settings.COLONY_EXTERNAL_TIMEOUT) as response:  # noqa: S310 (host checked)
        final_host = urllib.parse.urlsplit(response.geturl()).hostname
        if final_host not in settings.COLONY_EXTERNAL_HOSTS:
            raise SourceError(f"redirected to {final_host}, which isn't an allowed source")
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise SourceError("the source sent more data than expected")
    return data


def fetch(url: str, params: dict | None = None, *, cache_seconds: int = 3600, attempts: int = 3) -> bytes:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    host = _check_host(url)
    key = "ext:" + hashlib.sha256(url.encode()).hexdigest()
    cached = cache.get(key)
    if cached is not None:
        return cached
    delay = 1.0
    for attempt in range(1, attempts + 1):
        _pace(host)
        started = time.monotonic()
        try:
            data = _open(url)
            log.info("external GET %s %d bytes in %.1fs", host, len(data), time.monotonic() - started)
            cache.set(key, data, cache_seconds)
            return data
        except urllib.error.HTTPError as exc:
            if exc.code not in RETRY_STATUSES or attempt == attempts:
                raise SourceError(f"{host} answered HTTP {exc.code}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            if attempt == attempts:
                raise SourceError(f"{host} couldn't be reached ({type(exc).__name__})") from None
        time.sleep(delay)
        delay *= 2
    raise SourceError(f"{host} couldn't be reached")
