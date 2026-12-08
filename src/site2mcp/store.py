"""SQLite store for one crawled site, with full-text search that works inside Arabic-script words."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from pathlib import Path

from .text import normalize, snippet

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS pages(
    id INTEGER PRIMARY KEY, url TEXT UNIQUE, title TEXT, description TEXT, text TEXT,
    kind TEXT, extra TEXT, fetched_at TEXT, status INTEGER, norm TEXT);
CREATE TABLE IF NOT EXISTS queue(url TEXT PRIMARY KEY, depth INTEGER, added_at TEXT);
CREATE TABLE IF NOT EXISTS failures(url TEXT PRIMARY KEY, error TEXT, tries INTEGER, at TEXT);
CREATE TABLE IF NOT EXISTS files(url TEXT PRIMARY KEY, content_type TEXT, found_on TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(norm, content='pages', content_rowid='id', tokenize='trigram');
CREATE TRIGGER IF NOT EXISTS pages_ai AFTER INSERT ON pages BEGIN
  INSERT INTO fts(rowid, norm) VALUES (new.id, new.norm); END;
CREATE TRIGGER IF NOT EXISTS pages_ad AFTER DELETE ON pages BEGIN
  INSERT INTO fts(fts, rowid, norm) VALUES('delete', old.id, old.norm); END;
CREATE TRIGGER IF NOT EXISTS pages_au AFTER UPDATE ON pages BEGIN
  INSERT INTO fts(fts, rowid, norm) VALUES('delete', old.id, old.norm);
  INSERT INTO fts(rowid, norm) VALUES (new.id, new.norm); END;
"""


def home() -> Path:
    return Path(os.environ.get("SITE2MCP_HOME") or Path.home() / ".site2mcp")


def site_dir(name: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", name):
        raise ValueError("site name: letters, digits, '.', '_' or '-' (max 64)")
    return home() / "sites" / name


def list_sites() -> list[str]:
    d = home() / "sites"
    return sorted(p.name for p in d.iterdir() if (p / "site.db").exists()) if d.exists() else []


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


class Store:
    def __init__(self, name: str, create: bool = False, readonly: bool = False):
        self.name = name
        self.dir = site_dir(name)
        db = self.dir / "site.db"
        if not db.exists() and not create:
            raise FileNotFoundError(f"no crawled site named {name!r} (looked in {self.dir})")
        self.dir.mkdir(parents=True, exist_ok=True)
        uri = f"file:{db.as_posix()}?mode=ro" if readonly else f"file:{db.as_posix()}"
        # default rollback journal: a server can read while a crawl writes (commits are short)
        self.db = sqlite3.connect(uri, uri=True, check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        if not readonly:
            self.db.executescript(SCHEMA)

    # config / meta ----------------------------------------------------------------------------
    def get_meta(self, key: str, default=None):
        r = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else default

    def set_meta(self, key: str, value):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, json.dumps(value, ensure_ascii=False)))
        self.db.commit()

    # writing ----------------------------------------------------------------------------------
    def has_page(self, url: str) -> bool:
        return self.db.execute("SELECT 1 FROM pages WHERE url=?", (url,)).fetchone() is not None

    def save_page(self, url, title, text, description="", kind="page", extra=None, status=200):
        norm = normalize(" ".join(x for x in (title, description, text) if x))
        self.db.execute(
            "INSERT INTO pages(url,title,description,text,kind,extra,fetched_at,status,norm) VALUES(?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(url) DO UPDATE SET title=excluded.title, description=excluded.description, text=excluded.text,"
            " kind=excluded.kind, extra=excluded.extra, fetched_at=excluded.fetched_at, status=excluded.status,"
            " norm=excluded.norm",
            (url, title, description, text, kind, json.dumps(extra, ensure_ascii=False) if extra is not None else None,
             now(), status, norm))
        self.db.execute("DELETE FROM failures WHERE url=?", (url,))
        self.db.execute("DELETE FROM queue WHERE url=?", (url,))

    def fail(self, url: str, error: str):
        self.db.execute("INSERT INTO failures VALUES(?,?,1,?) ON CONFLICT(url) DO UPDATE SET error=excluded.error,"
                        " tries=tries+1, at=excluded.at", (url, error[:500], now()))
        self.db.execute("DELETE FROM queue WHERE url=?", (url,))

    def add_file(self, url: str, content_type: str, found_on: str):
        self.db.execute("INSERT OR IGNORE INTO files VALUES(?,?,?)", (url, content_type, found_on))

    def enqueue(self, urls: list[str], depth: int):
        self.db.executemany("INSERT OR IGNORE INTO queue VALUES(?,?,?)", [(u, depth, now()) for u in urls])

    def queued(self) -> list[tuple[str, int]]:
        return [(r[0], r[1]) for r in self.db.execute("SELECT url, depth FROM queue ORDER BY rowid")]

    def commit(self):
        self.db.commit()

    # reading ----------------------------------------------------------------------------------
    def stats(self) -> dict:
        q = lambda sql: self.db.execute(sql).fetchone()[0]
        return {"pages": q("SELECT COUNT(*) FROM pages"), "failures": q("SELECT COUNT(*) FROM failures"),
                "queued": q("SELECT COUNT(*) FROM queue"), "files": q("SELECT COUNT(*) FROM files"),
                "last_fetch": q("SELECT MAX(fetched_at) FROM pages")}

    def page(self, ref) -> sqlite3.Row | None:
        if isinstance(ref, int) or (isinstance(ref, str) and ref.isdigit()):
            return self.db.execute("SELECT * FROM pages WHERE id=?", (int(ref),)).fetchone()
        r = self.db.execute("SELECT * FROM pages WHERE url=?", (ref,)).fetchone()
        if r is None and isinstance(ref, str):  # tolerate a missing/extra trailing slash
            alt = ref[:-1] if ref.endswith("/") else ref + "/"
            r = self.db.execute("SELECT * FROM pages WHERE url=?", (alt,)).fetchone()
        return r

    def pages_with_prefix(self, prefix: str, kind: str | None = None):
        sql, args = "SELECT * FROM pages WHERE url LIKE ?", [prefix + "%"]
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        return self.db.execute(sql + " ORDER BY url", args).fetchall()

    def search(self, query: str, mode: str = "words", url_prefix: str | None = None, kind: str | None = None,
               limit: int = 20, offset: int = 0) -> dict:
        q = normalize(query)
        if not q:
            return {"total": 0, "hits": [], "note": "empty query"}
        terms = [q] if mode == "phrase" else q.split()
        long_ = [t for t in terms if len(t) >= 3]
        short = [t for t in terms if len(t) < 3]
        base, args, conds = "FROM pages p", [], []
        if long_:
            base += " JOIN fts f ON f.rowid = p.id"
            conds.append("fts MATCH ?")
            args.append(" AND ".join('"' + t.replace('"', "") + '"' for t in long_))
        for t in short:  # trigram index needs 3+ characters; shorter words are checked directly
            conds.append("(' ' || p.norm || ' ') LIKE ?")
            args.append(f"% {t} %")
        if url_prefix:
            conds.append("p.url LIKE ?")
            args.append(url_prefix + "%")
        if kind:
            conds.append("p.kind = ?")
            args.append(kind)
        base += " WHERE " + " AND ".join(conds)
        order = " ORDER BY bm25(fts)" if long_ else " ORDER BY p.id"
        total = self.db.execute("SELECT COUNT(*) " + base, args).fetchone()[0]
        rows = self.db.execute(f"SELECT p.id, p.url, p.title, p.kind, p.text, p.description {base}{order} LIMIT ? OFFSET ?",
                               args + [max(1, min(limit, 100)), offset]).fetchall()
        hits = [{"id": r["id"], "url": r["url"], "title": r["title"], "kind": r["kind"],
                 "snippet": snippet(r["text"] or r["description"] or "", terms)} for r in rows]
        return {"total": total, "offset": offset, "hits": hits}

    def sections(self, depth: int = 1) -> list[dict]:
        counts: dict[str, int] = {}
        for (url,) in self.db.execute("SELECT url FROM pages"):
            path = re.sub(r"^https?://[^/]+", "", url).strip("/").split("/")
            key = "/" + "/".join(path[:depth]) + ("/" if path[:depth] and path[0] else "")
            counts[key] = counts.get(key, 0) + 1
        return [{"section": k, "pages": v} for k, v in sorted(counts.items(), key=lambda kv: -kv[1])]
