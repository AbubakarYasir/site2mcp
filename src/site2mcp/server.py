"""MCP server for one crawled site (stdio)."""
from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from . import recipes
from .store import Store

BASE_INSTRUCTIONS = (
    "Local copy of {url} made by site2mcp (last crawl {when}; {pages} pages). Search with `search` "
    "(Arabic, Urdu and Persian matching ignores diacritics and letter-form differences and finds words inside "
    "longer words), then read a page with `read_page`. Quote only text a tool returned and cite the page URL. "
    "No hits means not found in this copy of the site, not that it does not exist."
)


def build(name: str) -> FastMCP:
    store = Store(name, readonly=True)
    cfg = store.get_meta("config") or {}
    last = store.get_meta("last_crawl") or {}
    recipe = recipes.load(cfg.get("recipe"))
    stats = store.stats()
    instructions = BASE_INSTRUCTIONS.format(url=cfg.get("url", "?"), when=last.get("at", "?"), pages=stats["pages"])
    if recipe.instructions:
        instructions += " " + recipe.instructions
    mcp = FastMCP(f"site2mcp-{name}", instructions=instructions)

    @mcp.tool()
    def site_info() -> dict:
        """What this server holds: site URL, recipe, page counts, last crawl, and the main sections."""
        return {"name": name, "url": cfg.get("url"), "recipe": recipe.name, "recipe_description": recipe.description,
                **stats, "last_crawl": last, "sections": store.sections(1)[:40]}

    @mcp.tool()
    def search(query: str, mode: str = "words", url_prefix: str | None = None, kind: str | None = None,
               limit: int = 20, offset: int = 0) -> dict:
        """Full-text search of the site's pages.
        mode: "words" = all words, any order (default); "phrase" = exact sequence.
        url_prefix: only pages whose URL starts with this (see site_info sections), e.g. "https://site/blog/".
        kind: only pages of this kind (recipes set kinds; generic pages are "page").
        Returns page id, URL, title and a snippet; read the page with read_page."""
        return store.search(query, mode=mode, url_prefix=url_prefix, kind=kind, limit=limit, offset=offset)

    @mcp.tool()
    def read_page(page: str, start: int = 0, max_chars: int = 12000) -> dict:
        """Read a stored page by its id or URL. Long pages come in parts: pass `start` = the previous
        `next_start` to continue."""
        r = store.page(page)
        if r is None:
            return {"error": "no such page in this copy; use search to find its id or URL"}
        text = r["text"] or ""
        part = text[start:start + max(500, min(max_chars, 50000))]
        nxt = start + len(part)
        out = {"id": r["id"], "url": r["url"], "title": r["title"], "kind": r["kind"], "fetched_at": r["fetched_at"],
               "length": len(text), "start": start, "text": part, "next_start": nxt if nxt < len(text) else None}
        if start == 0 and r["description"]:
            out["description"] = r["description"]
        return out

    @mcp.tool()
    def list_pages(url_prefix: str = "", kind: str | None = None, limit: int = 100, offset: int = 0) -> dict:
        """List stored pages (id, URL, title), optionally under a URL prefix or of one kind."""
        sql, args = "SELECT id, url, title, kind FROM pages WHERE url LIKE ?", [url_prefix + "%"]
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        total = store.db.execute(sql.replace("id, url, title, kind", "COUNT(*)"), args).fetchone()[0]
        rows = store.db.execute(sql + " ORDER BY url LIMIT ? OFFSET ?", args + [min(limit, 500), offset]).fetchall()
        return {"total": total, "offset": offset, "pages": [dict(x) for x in rows]}

    @mcp.tool()
    def list_files(url_contains: str = "", limit: int = 200) -> list[dict]:
        """Documents the site links to (PDF, Word, etc.) that were found but not stored as pages."""
        rows = store.db.execute("SELECT url, content_type, found_on FROM files WHERE url LIKE ? ORDER BY url LIMIT ?",
                                (f"%{url_contains}%", min(limit, 2000))).fetchall()
        return [dict(x) for x in rows]

    recipe.register_tools(mcp, store)
    return mcp


def serve(name: str):
    build(name).run()
