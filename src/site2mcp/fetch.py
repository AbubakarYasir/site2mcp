"""Polite HTTP fetching: robots.txt, per-host delay, hard total deadline per request, size cap, retries."""
from __future__ import annotations

import gzip
import time
import urllib.robotparser
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from . import __version__

DEFAULT_UA = f"site2mcp/{__version__} (+https://github.com/AbubakarYasir/site2mcp)"


class FetchError(Exception):
    pass


@dataclass
class Response:
    url: str
    status: int
    content_type: str
    body: bytes
    elapsed: float

    @property
    def text(self) -> str:
        return self.body.decode(_charset(self.content_type) or "utf-8", "replace")

    @property
    def is_html(self) -> bool:
        ct = self.content_type.lower()
        return "html" in ct or (not ct and self.body.lstrip()[:15].lower().startswith((b"<!doctype html", b"<html")))


def _charset(ct: str) -> str | None:
    for part in ct.split(";"):
        part = part.strip()
        if part.lower().startswith("charset="):
            return part.split("=", 1)[1].strip("\"' ") or None
    return None


@dataclass
class Fetcher:
    """One HTTP client for a crawl.

    `max_time` is a hard limit on the whole request (connect + headers + body). It is enforced while
    the body streams, so a server that sends one byte every few seconds cannot hold a crawl up
    (plain read timeouts only limit the gap between bytes)."""

    user_agent: str = DEFAULT_UA
    delay: float = 1.0
    max_time: float = 45.0
    max_bytes: int = 15_000_000
    retries: int = 2
    respect_robots: bool = True
    headers: dict = field(default_factory=dict)
    _client: httpx.Client | None = None
    _last: dict = field(default_factory=dict)
    _robots: dict = field(default_factory=dict)

    def __post_init__(self):
        self._client = httpx.Client(
            follow_redirects=True,
            headers={"User-Agent": self.user_agent, "Accept-Encoding": "gzip, deflate", **self.headers},
            timeout=httpx.Timeout(connect=min(20, self.max_time), read=min(30, self.max_time),
                                  write=20, pool=20),
        )

    def close(self):
        if self._client:
            self._client.close()

    # robots.txt -------------------------------------------------------------------------------
    def robots(self, url: str) -> urllib.robotparser.RobotFileParser | None:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self._get_once(origin + "/robots.txt")
                if r.status >= 400:
                    rp.parse([])  # no robots.txt: everything allowed
                else:
                    rp.parse(r.text.splitlines())
            except Exception:
                rp.parse([])
            self._robots[origin] = rp
        return self._robots[origin]

    def allowed(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        return self.robots(url).can_fetch(self.user_agent, url)

    def crawl_delay(self, url: str) -> float:
        d = self.delay
        if self.respect_robots:
            rd = self.robots(url).crawl_delay(self.user_agent)
            if rd:
                d = max(d, float(rd))
        return d

    def sitemaps_from_robots(self, url: str) -> list[str]:
        rp = self.robots(url)
        return list(rp.site_maps() or [])

    # fetching ---------------------------------------------------------------------------------
    def _wait(self, url: str):
        host = urlsplit(url).netloc
        gap = self.crawl_delay(url) if self.respect_robots else self.delay
        last = self._last.get(host)
        if last is not None:
            sleep = gap - (time.monotonic() - last)
            if sleep > 0:
                time.sleep(sleep)
        self._last[host] = time.monotonic()

    def _get_once(self, url: str) -> Response:
        start = time.monotonic()
        chunks, size = [], 0
        with self._client.stream("GET", url) as r:
            for chunk in r.iter_raw():
                chunks.append(chunk)
                size += len(chunk)
                if time.monotonic() - start > self.max_time:
                    raise FetchError(f"over {self.max_time:.0f}s")
                if size > self.max_bytes:
                    raise FetchError(f"over {self.max_bytes} bytes")
            body = b"".join(chunks)
            enc = r.headers.get("content-encoding", "").lower()
            if enc:
                body = _decode(body, enc)  # raw bytes were streamed, so decode gzip/deflate here
            return Response(str(r.url), r.status_code, r.headers.get("content-type", ""), body,
                            time.monotonic() - start)

    def get(self, url: str, check_robots: bool = True) -> Response:
        if check_robots and not self.allowed(url):
            raise FetchError("disallowed by robots.txt")
        err = None
        for attempt in range(self.retries + 1):
            self._wait(url)
            try:
                r = self._get_once(url)
                if r.status in (429, 500, 502, 503, 504) and attempt < self.retries:
                    err = FetchError(f"HTTP {r.status}")
                    time.sleep(5 * (attempt + 1))
                    continue
                return r
            except (httpx.HTTPError, FetchError) as e:
                err = e
                if attempt < self.retries:
                    time.sleep(3 * (attempt + 1))
        raise FetchError(str(err) or err.__class__.__name__)


def _decode(body: bytes, encoding: str) -> bytes:
    import zlib
    for enc in [e.strip() for e in encoding.split(",")][::-1]:
        if enc == "gzip":
            body = gzip.decompress(body)
        elif enc == "deflate":
            try:
                body = zlib.decompress(body)
            except zlib.error:
                body = zlib.decompress(body, -zlib.MAX_WBITS)
        elif enc in ("identity", ""):
            pass
        else:
            raise FetchError(f"unsupported content-encoding {enc}")
    return body
