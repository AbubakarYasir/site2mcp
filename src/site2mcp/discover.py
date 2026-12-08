"""Finding pages: sitemaps (including sitemap indexes and .gz) and links inside pages."""
from __future__ import annotations

import gzip
import re
from urllib.parse import urldefrag, urljoin, urlsplit

from .fetch import FetchError, Fetcher

SKIP_EXT = re.compile(r"\.(?:jpe?g|png|gif|webp|svg|ico|bmp|tiff?|mp3|m4a|wav|ogg|mp4|m4v|webm|mov|avi|mkv|"
                      r"zip|rar|7z|tar|gz|bz2|exe|msi|apk|dmg|iso|css|js|woff2?|ttf|otf|eot)$", re.I)
DOC_EXT = re.compile(r"\.(?:pdf|docx?|xlsx?|pptx?|epub|txt|csv|json|xml)$", re.I)


def same_site(url: str, root: str) -> bool:
    a, b = urlsplit(url).netloc.lower(), urlsplit(root).netloc.lower()
    return a.removeprefix("www.") == b.removeprefix("www.")


def clean_url(url: str) -> str:
    url = urldefrag(url)[0].strip()
    parts = urlsplit(url)
    if not parts.path:
        url = url + "/"
    return url


def sitemap_urls(fetcher: Fetcher, start: str, explicit: list[str] | None = None, limit: int = 500_000) -> list[str]:
    """All page URLs listed in the site's sitemaps (robots.txt Sitemap: lines, or /sitemap.xml)."""
    root = f"{urlsplit(start).scheme}://{urlsplit(start).netloc}"
    todo = list(explicit or []) or fetcher.sitemaps_from_robots(start) or [root + "/sitemap.xml"]
    seen_maps, pages = set(), []
    while todo and len(pages) < limit:
        sm = todo.pop(0)
        if sm in seen_maps:
            continue
        seen_maps.add(sm)
        try:
            r = fetcher.get(sm, check_robots=False)
        except FetchError:
            continue
        if r.status >= 400:
            continue
        body = r.body
        if sm.endswith(".gz") or body[:2] == b"\x1f\x8b":
            try:
                body = gzip.decompress(body)
            except OSError:
                continue
        xml = body.decode("utf-8", "replace")
        locs = [l.strip().replace("&amp;", "&") for l in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", xml)]
        if "<sitemapindex" in xml:
            todo.extend(locs)
        else:
            pages.extend(locs)
    seen, out = set(), []
    for u in pages:
        u = clean_url(u)
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def links_in(soup, base: str) -> list[str]:
    out = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "whatsapp:", "#")):
            continue
        out.append(clean_url(urljoin(base, href)))
    return out
