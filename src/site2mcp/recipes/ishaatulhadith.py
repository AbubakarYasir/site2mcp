"""Recipe for ishaatulhadith.com (IshaatulHadith Hazro): Monthly Al-Hadith Hazro issues and books.

The issue and book pages hold a contents table (article / chapter titles, writers, page numbers) as text,
while the pages themselves are images. This recipe stores the contents as searchable text and structured
data, and adds tools to list an issue's or book's contents and to fetch page images for reading.
Unicode and English articles are ordinary text pages and use the generic extraction.
"""
from __future__ import annotations

import io
import json
import re

from . import Recipe

IMG = "https://alhadithhazro.github.io/b"
BASE = "https://ishaatulhadith.com"


def _text(fragment: str) -> str:
    import html as h
    return re.sub(r"\s+", " ", h.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def _pad(n: int, maxp: int) -> str:
    return str(n).zfill(3 if maxp > 99 else 2 if maxp > 9 else 1)


class IshaatulHadith(Recipe):
    name = "ishaatulhadith"
    description = "IshaatulHadith Hazro: Al-Hadith Hazro issue and book contents (pages are images), Unicode/English articles."
    exclude = [r"/books/?$", r"/ishaatul-hadith/?$", r"/writers/?$", r"/unicode/?$", r"/english/?$", r"/about/?$"]
    instructions = ("Issue and book pages hold contents only (titles, writers, page numbers); read the printed pages "
                    "with page_images. Cite as «الحدیث حضرو: <issue> ص <page>» or book and page. Shaykh Zubair Ali Zai "
                    "accepted as his only books from Maktabah al-Hadith Hazro / Maktabah Islamiyyah (Al-Hadith 94 pp. 6-9).")

    def extract(self, url, html, soup):
        m = re.search(r"/ishaatul-hadith/pdf/([^/]+)/?$", url)
        if m:
            return self._issue(m.group(1), html, soup)
        m = re.search(r"/books/pdf/([^/]+)/?$", url)
        if m:
            return self._book(m.group(1), html)
        return None

    def _issue(self, iid, html, soup):
        info = re.search(r"var alhadith_info = (\[.*?\]);", html)
        info = json.loads(info.group(1)) if info else None
        data = [json.loads(x) for x in re.findall(r"alhadith_data\.push\((\[.*?\])\)\s*</script>", html, flags=re.S)]
        if not data:
            return {"skip": True}
        writers = {}
        for a in soup.select("#topics a.search-name[href*='#']"):
            span = a.find_next_sibling("span")
            writers[a["href"].split("#")[-1]] = span.get_text(" ", strip=True) if span else ""
        arts = [{"title": d[0], "page": d[1], "pages": d[2], "writer": writers.get(f"{d[1]}-{d[2]}", ""),
                 "subs": [{"title": s[0], "page": s[1], "pages": s[2]} for s in d[4]]} for d in data]
        date = info[3] if info and len(info) > 3 else ""
        lines = [f"الحدیث حضرو شمارہ {iid} — {date}"]
        for a in arts:
            lines.append(f"{a['title']} — {a['writer']} — ص {a['page']}")
            lines += [f"    {s['title']} — ص {s['page']}" for s in a["subs"]]
        return {"title": f"Al-Hadith Hazro {iid} (الحدیث حضرو: {iid})", "kind": "issue", "text": "\n".join(lines),
                "extra": {"id": iid, "max_pages": info[0] if info else None, "offset": info[1] if info else 0,
                          "date": date, "articles": arts}}

    def _book(self, slug, html):
        m = re.search(r"var book = (\[.*?\]);\s*var hash", html, flags=re.S)
        if not m:
            return {"skip": True}  # some book pages on the site are empty templates
        b = json.loads(m.group(1))
        bd = re.search(r"var book_data = \{ max_pages: (\d+), start: (-?\d+) \}", html)
        topics = [{"title": t[0], "page": t[1], "pages": t[2],
                   "subs": [{"title": s[0], "page": s[1], "pages": s[2]} for s in (t[3] if len(t) > 3 and t[3] else [])]}
                  for t in b[8]]
        numbers = [{"n": h[0], "page": h[1], "pages": h[2]} for h in (b[9] if len(b) > 9 and b[9] else [])]
        lines = [f"{b[2]} — {b[1]}"]
        for t in topics:
            lines.append(f"{t['title']} — ص {t['page']}")
            lines += [f"    {s['title']} — ص {s['page']}" for s in t["subs"]]
        price = re.search(r"(\d[\d,]*)\s*روپے", html)
        return {"title": b[2], "description": b[1], "kind": "book", "text": "\n".join(lines),
                "extra": {"id": slug, "title_en": b[1], "title_ur": b[2],
                          "max_pages": int(bd.group(1)) if bd else b[3], "offset": int(bd.group(2)) if bd else 0,
                          "folder": b[11] if len(b) > 11 else None, "dnumber": b[13] if len(b) > 13 else None,
                          "topics": topics, "numbers": numbers, "price_rs": price.group(1) if price else None}}

    # tools ------------------------------------------------------------------------------------
    def register_tools(self, mcp, store):
        def find(kind, id_):
            path = f"{BASE}/ishaatul-hadith/pdf/{id_}/" if kind == "issue" else f"{BASE}/books/pdf/{id_}/"
            r = store.page(path)
            return json.loads(r["extra"]) if r is not None and r["extra"] else None

        @mcp.tool()
        def contents(kind: str, id: str, include_numbers: bool = False) -> dict:
            """Contents of an issue (kind="issue", id = issue number) or a book (kind="book", id = book id from
            list_pages(kind="book")): titles, writers, first page, length, sub-headings, links.
            include_numbers: for books, the hadith/number → page index where the site has one."""
            kind = "issue" if kind.lower().startswith(("i", "m")) else "book"
            x = find(kind, id)
            if not x:
                return {"error": f"no {kind} {id!r}; use list_pages(kind='{kind}')"}
            link = f"{BASE}/ishaatul-hadith/pdf/{id}/" if kind == "issue" else f"{BASE}/books/pdf/{id}/"
            items = x["articles"] if kind == "issue" else x["topics"]
            out = {k: v for k, v in x.items() if k not in ("articles", "topics", "numbers", "folder", "dnumber", "offset")}
            out["url"] = link
            out["items"] = [i | {"url": f"{link}#{i['page']}-{i['pages']}"} for i in items]
            if include_numbers and kind == "book":
                out["numbers"] = x.get("numbers", [])
            return out

        @mcp.tool()
        def page_images(kind: str, id: str, page: int, count: int = 1) -> list:
            """Fetch printed page images of an issue or book so they can be read. kind: issue | book;
            page: as printed in the contents; count: 1-4."""
            from mcp.server.fastmcp import Image
            import httpx
            kind = "issue" if kind.lower().startswith(("i", "m")) else "book"
            x = find(kind, id)
            if not x:
                return [f"no {kind} {id!r}"]
            out = []
            for p in range(page, page + max(1, min(count, 4))):
                n = p + (x.get("offset") or 0)
                maxp = x.get("max_pages") or 100
                if kind == "issue":
                    d = 7 if int(re.split(r"[^0-9]", id)[0] or 0) > 70 else 6
                    url = f"{IMG}{d}/{id}/{id}-{_pad(n, maxp)}.png"
                else:
                    url = f"{IMG}{x['dnumber']}/{id}/{x['folder']}/{id}-{_pad(n, maxp)}.png"
                try:
                    data = httpx.get(url, timeout=60, follow_redirects=True).raise_for_status().content
                    fmt = "png"
                    try:
                        from PIL import Image as PImage
                        im = PImage.open(io.BytesIO(data)).convert("RGB")
                        if im.width > 1400:
                            im = im.resize((1400, round(im.height * 1400 / im.width)))
                        buf = io.BytesIO()
                        im.save(buf, "JPEG", quality=85)
                        data, fmt = buf.getvalue(), "jpeg"
                    except ImportError:
                        pass
                    out.append(f"{kind} {id}, page {p}: {BASE}/{'ishaatul-hadith' if kind == 'issue' else 'books'}/pdf/{id}/#{p}-1")
                    out.append(Image(data=data, format=fmt))
                except Exception as e:
                    out.append(f"page {p}: could not fetch {url} ({e})")
            return out


RECIPE = IshaatulHadith()
