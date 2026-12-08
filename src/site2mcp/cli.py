"""Command line: site2mcp crawl | serve | list | info | search | remove."""
from __future__ import annotations

import argparse
import json
import shutil
import sys

from . import __version__


def _print(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="site2mcp", description="Crawl a website politely and serve it to AI assistants as an MCP server.")
    ap.add_argument("--version", action="version", version=f"site2mcp {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("crawl", help="crawl a site, or continue/refresh an earlier crawl")
    c.add_argument("name", help="a short name for the site, e.g. 'mysite'")
    c.add_argument("url", nargs="?", help="start URL (needed the first time)")
    c.add_argument("--recipe", help="built-in recipe name (generic, ishaatulhadith) or path to a .py recipe")
    c.add_argument("--include", action="append", help="regex; only crawl URLs matching it (repeatable)")
    c.add_argument("--exclude", action="append", help="regex; skip URLs matching it (repeatable)")
    c.add_argument("--delay", type=float, help="seconds between requests to the site (default 1.0; robots.txt Crawl-delay wins if larger)")
    c.add_argument("--max-time", type=float, help="hard time limit per request in seconds (default 45)")
    c.add_argument("--max-pages", type=int, help="stop after storing this many new pages (0 = no limit)")
    c.add_argument("--max-depth", type=int, help="link depth when following links (default 5)")
    c.add_argument("--no-sitemap", dest="use_sitemap", action="store_false", default=None, help="do not read sitemaps")
    c.add_argument("--follow-links", dest="follow_links", action="store_true", default=None, help="follow links even when a sitemap exists")
    c.add_argument("--no-follow-links", dest="follow_links", action="store_false", help="only crawl sitemap/start URLs")
    c.add_argument("--ignore-robots", dest="respect_robots", action="store_false", default=None,
                   help="do not obey robots.txt (only for sites you own or have permission for)")
    c.add_argument("--user-agent", help="User-Agent header")
    c.add_argument("--refresh", action="store_true", help="fetch pages again even if already stored")
    c.add_argument("--retry-failures", action="store_true", help="try failed URLs again")
    c.add_argument("--quiet", action="store_true", help="only print the summary")

    s = sub.add_parser("serve", help="run the MCP server (stdio) for a crawled site")
    s.add_argument("name")

    sub.add_parser("list", help="list crawled sites")

    i = sub.add_parser("info", help="settings and counts of a crawled site")
    i.add_argument("name")

    q = sub.add_parser("search", help="search a crawled site from the command line")
    q.add_argument("name")
    q.add_argument("query")
    q.add_argument("--phrase", action="store_true")
    q.add_argument("--limit", type=int, default=10)

    r = sub.add_parser("remove", help="delete a crawled site's local data")
    r.add_argument("name")
    r.add_argument("--yes", action="store_true", help="do not ask for confirmation")

    a = ap.parse_args(argv)

    if a.cmd == "crawl":
        from .crawl import crawl
        opts = {k: getattr(a, k) for k in ("recipe", "include", "exclude", "delay", "max_time", "max_pages", "max_depth",
                                           "use_sitemap", "follow_links", "respect_robots", "user_agent")}
        log = (lambda m: None) if a.quiet else (lambda m: print(m, flush=True))
        try:
            res = crawl(a.name, a.url, refresh=a.refresh, retry_failures=a.retry_failures, log=log, **opts)
        except KeyboardInterrupt:
            print("\nstopped; run the same command again to continue where it left off")
            return 130
        _print(res)
    elif a.cmd == "serve":
        from .server import serve
        serve(a.name)
    elif a.cmd == "list":
        from .store import Store, list_sites
        rows = []
        for n in list_sites():
            st = Store(n, readonly=True)
            rows.append({"name": n, "url": (st.get_meta("config") or {}).get("url"), **st.stats()})
        _print(rows)
    elif a.cmd == "info":
        from .store import Store
        st = Store(a.name, readonly=True)
        _print({"config": st.get_meta("config"), "last_crawl": st.get_meta("last_crawl"), **st.stats(),
                "sections": st.sections(1)[:30], "path": str(st.dir)})
    elif a.cmd == "search":
        from .store import Store
        _print(Store(a.name, readonly=True).search(a.query, mode="phrase" if a.phrase else "words", limit=a.limit))
    elif a.cmd == "remove":
        from .store import site_dir
        d = site_dir(a.name)
        if not d.exists():
            print(f"no site named {a.name}")
            return 1
        if not a.yes and input(f"delete {d}? [y/N] ").strip().lower() != "y":
            return 1
        shutil.rmtree(d)
        print(f"deleted {d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
