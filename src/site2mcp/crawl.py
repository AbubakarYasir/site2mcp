"""The crawler: discover pages, fetch them politely, extract text, store; resumable at any point."""
from __future__ import annotations

import re
import time
from collections import deque
from typing import Callable
from urllib.parse import urlsplit

from . import recipes
from .discover import DOC_EXT, SKIP_EXT, clean_url, links_in, same_site, sitemap_urls
from .fetch import DEFAULT_UA, FetchError, Fetcher
from .store import Store
from .text import description_of, main_text, soup_of, title_of

DEFAULTS = {"delay": 1.0, "max_time": 45.0, "max_depth": 5, "use_sitemap": True,
            "follow_links": "auto", "respect_robots": True, "include": [], "exclude": [], "recipe": "generic",
            "user_agent": DEFAULT_UA, "same_site_only": True}


def crawl(name: str, url: str | None = None, *, refresh: bool = False, retry_failures: bool = False,
          log: Callable[[str], None] = print, **options) -> dict:
    """Crawl (or resume crawling) site `name`. The first call needs `url`; later calls reuse the saved
    settings, continue the queue and skip pages already stored (unless refresh=True)."""
    store = Store(name, create=True)
    cfg = {**DEFAULTS, **(store.get_meta("config") or {})}
    run_only = {"max_pages"}  # limits for this run; not saved with the site
    for k, v in options.items():
        if v is not None:
            cfg[k] = v
    if url:
        cfg["url"] = clean_url(url)
    if not cfg.get("url"):
        raise ValueError("first crawl of a site needs a start URL")
    max_pages = int(options.get("max_pages") or 0)

    def save_cfg():
        store.set_meta("config", {k: v for k, v in cfg.items() if k not in run_only})

    save_cfg()

    recipe = recipes.load(cfg["recipe"])
    inc = [re.compile(p) for p in (cfg["include"] or []) + list(recipe.include)]
    exc = [re.compile(p) for p in (cfg["exclude"] or []) + list(recipe.exclude)]
    root = cfg["url"]

    def wanted(u: str) -> bool:
        if cfg["same_site_only"] and not same_site(u, root):
            return False
        if SKIP_EXT.search(urlsplit(u).path):
            return False
        if inc and not any(p.search(u) for p in inc):
            return False
        return not any(p.search(u) for p in exc)

    f = Fetcher(user_agent=cfg["user_agent"], delay=float(cfg["delay"]), max_time=float(cfg["max_time"]),
                respect_robots=bool(cfg["respect_robots"]))
    started = time.time()
    counts = {"stored": 0, "skipped": 0, "failed": 0, "files": 0}
    try:
        queue = deque(store.queued())
        fresh_start = not queue or refresh
        if fresh_start:
            seeds = [root] + [clean_url(u) for u in recipe.start_urls(root)]
            from_sitemap = []
            if cfg["use_sitemap"]:
                from_sitemap = [u for u in sitemap_urls(f, root) if wanted(u)]
                log(f"sitemap: {len(from_sitemap)} pages")
            if cfg["follow_links"] == "auto":
                cfg["follow_links"] = not from_sitemap
                save_cfg()
            for u in seeds + from_sitemap:
                queue.append((u, 0))
        if retry_failures:
            for (u,) in store.db.execute("SELECT url FROM failures").fetchall():
                queue.append((u, 0))
        store.enqueue([u for u, _ in queue], 0)
        store.commit()

        seen = set()
        new_pages = 0
        while queue:
            u, depth = queue.popleft()
            if u in seen:
                continue
            seen.add(u)
            if store.has_page(u) and not refresh and not retry_failures:
                store.db.execute("DELETE FROM queue WHERE url=?", (u,))
                counts["skipped"] += 1
                continue
            if max_pages and new_pages >= max_pages:
                log(f"max_pages {max_pages} reached; run again to continue")
                break
            if not wanted(u) and u != root:
                store.db.execute("DELETE FROM queue WHERE url=?", (u,))
                continue
            try:
                r = f.get(u)
            except FetchError as e:
                store.fail(u, str(e))
                counts["failed"] += 1
                log(f"FAIL {u} ({e})")
                continue
            if r.status >= 400:
                store.fail(u, f"HTTP {r.status}")
                counts["failed"] += 1
                log(f"FAIL {u} (HTTP {r.status})")
                continue
            if not r.is_html:
                store.add_file(u, r.content_type, "")
                store.db.execute("DELETE FROM queue WHERE url=?", (u,))
                counts["files"] += 1
                continue
            html = r.text
            soup = soup_of(html)
            links = links_in(soup, r.url)  # before main_text, which trims the tree
            data = recipe.extract(u, html, soup) or {}
            if data.get("skip"):
                store.db.execute("DELETE FROM queue WHERE url=?", (u,))
            else:
                title = data.get("title") or title_of(soup)
                desc = data.get("description") or description_of(soup)
                text = data.get("text") if data.get("text") is not None else main_text(soup, recipe.content_selector)
                store.save_page(u, title, text, desc, data.get("kind", "page"), data.get("extra"), r.status)
                new_pages += 1
                counts["stored"] += 1
                log(f"{time.strftime('%H:%M:%S')} {counts['stored']:>6} {u}")
            fresh = []
            for link in links:
                if DOC_EXT.search(urlsplit(link).path):
                    if same_site(link, root):
                        store.add_file(link, "", u)  # documents are listed, not downloaded
                    continue
                if (cfg["follow_links"] and depth < int(cfg["max_depth"]) and link not in seen
                        and wanted(link) and not store.has_page(link)):
                    fresh.append(link)
            if fresh:
                store.enqueue(fresh, depth + 1)
                queue.extend((x, depth + 1) for x in fresh)
            if counts["stored"] % 10 == 0:
                store.commit()
        store.commit()
    finally:
        f.close()
        store.commit()
    stats = store.stats()
    store.set_meta("last_crawl", {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": round(time.time() - started),
                                  **counts, **stats})
    return {**counts, **stats}
