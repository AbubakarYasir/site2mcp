# site2mcp

Turn a website into a searchable local library that AI assistants can use through the
[Model Context Protocol](https://modelcontextprotocol.io) (MCP).

`site2mcp` crawls a site politely, keeps the readable text of every page in a local SQLite file,
and serves it as an MCP server with search and reading tools. Search understands Arabic, Urdu and
Persian: it ignores diacritics (harakat), treats ي/ی, ة/ہ/ه, ك/ک and the alef forms as the same letter,
and finds a word inside longer words (so «صبر» finds «وَالصَّبْرُ»).

It was written for Islamic libraries and magazines on the web, but it works on any website.

## Features

- **Finds pages** from the site's sitemaps (including sitemap indexes and `.gz`), or by following links.
- **Polite by default**: obeys `robots.txt` (including `Crawl-delay`), waits between requests (1 s by default),
  identifies itself with a clear User-Agent, and retries gently on errors.
- **Never hangs**: every request has a hard total time limit (45 s by default), enforced while the page
  downloads, so a server that trickles bytes cannot stall the crawl.
- **Resumable**: stop at any time (Ctrl+C) and run the same command again; it continues the queue and
  skips pages it already has. `--refresh` fetches everything again, `--retry-failures` retries what failed.
- **Clean text**: takes the main content (`<article>`, `<main>`, …) and drops menus, headers, footers and scripts.
- **Lists documents** (PDF, Word, …) that the site links to, without downloading them.
- **Recipes** for sites that need special handling: pick URLs, extract structured data, add MCP tools.
  One is built in: `ishaatulhadith` (contents of the monthly *Al-Hadith Hazro* and its books, with page images).

## Install

Python 3.10 or newer.

```
pip install "site2mcp[images] @ git+https://github.com/AbubakarYasir/site2mcp"
```

or, as an isolated command-line tool:

```
uv tool install "site2mcp[images] @ git+https://github.com/AbubakarYasir/site2mcp"
```

(`[images]` adds Pillow, used to shrink page images that recipes return. It is optional.)

## Quick start

```
site2mcp crawl mysite https://example.org/        # first crawl: a name and a start URL
site2mcp info mysite                               # counts, settings, main sections
site2mcp search mysite "patience"                  # try a search from the terminal
site2mcp crawl mysite                              # later: continue or update with the saved settings
```

Then add the server to your MCP client. Most clients accept a JSON entry like this:

```json
{
  "mcpServers": {
    "mysite": {
      "command": "site2mcp",
      "args": ["serve", "mysite"]
    }
  }
}
```

Clients with a command line usually have an equivalent, for example
`<client> mcp add mysite -- site2mcp serve mysite`.

## MCP tools

| Tool | What it does |
|---|---|
| `site_info` | Site URL, recipe, counts, last crawl, main sections |
| `search` | Full-text search; `mode` = `words` (all words) or `phrase`; filter by `url_prefix` or `kind` |
| `read_page` | Read a page by id or URL, in parts for long pages (`start` / `next_start`) |
| `list_pages` | Browse stored pages under a URL prefix |
| `list_files` | Documents (PDF, Word, …) the site links to |

Recipes can add more tools (see below).

## Command line

```
site2mcp crawl NAME [URL] [options]
    --recipe NAME|FILE.py     built-in recipe (generic, ishaatulhadith) or your own recipe file
    --include REGEX           only crawl matching URLs (repeatable)
    --exclude REGEX           skip matching URLs (repeatable)
    --delay SECONDS           wait between requests (default 1.0; a larger robots.txt Crawl-delay wins)
    --max-time SECONDS        hard limit per request (default 45)
    --max-pages N             stop after N new pages (run again to continue)
    --max-depth N             link depth when following links (default 5)
    --no-sitemap              do not read sitemaps
    --follow-links / --no-follow-links
                              by default links are followed only when the site has no sitemap
    --user-agent TEXT         custom User-Agent
    --refresh                 fetch stored pages again
    --retry-failures          try failed URLs again
    --ignore-robots           only for sites you own or have permission to crawl
site2mcp serve NAME           run the MCP server (stdio)
site2mcp list                 crawled sites
site2mcp info NAME            settings, counts, sections, data folder
site2mcp search NAME QUERY [--phrase]
site2mcp remove NAME
```

Data lives in `~/.site2mcp/sites/NAME/site.db` (change the base folder with the `SITE2MCP_HOME`
environment variable). Each site is one SQLite file you can copy or back up.

## Writing a recipe

A recipe is a Python file that defines `RECIPE`:

```python
# my_recipe.py
import re
from site2mcp.recipes import Recipe

class Fatwas(Recipe):
    name = "fatwas"
    description = "Fatwa pages only, with question and answer split out."
    include = [r"/fatwa/\d+"]                 # crawl only these URLs
    content_selector = "div.fatwa-body"        # where the main text is
    instructions = "Cite the fatwa number and URL."

    def extract(self, url, html, soup):
        q = soup.select_one(".question")
        a = soup.select_one(".answer")
        if not (q and a):
            return None                        # fall back to generic extraction
        num = re.search(r"/fatwa/(\d+)", url).group(1)
        return {"title": f"Fatwa {num}", "kind": "fatwa",
                "text": q.get_text("\n", strip=True) + "\n\n" + a.get_text("\n", strip=True),
                "extra": {"number": int(num)}}

    def register_tools(self, mcp, store):
        @mcp.tool()
        def fatwa(number: int) -> dict:
            """Read a fatwa by its number."""
            for row in store.pages_with_prefix("https://example.org/fatwa/", kind="fatwa"):
                if f"/fatwa/{number}" in row["url"]:
                    return {"url": row["url"], "text": row["text"]}
            return {"error": "not found"}

RECIPE = Fatwas()
```

```
site2mcp crawl fatwas https://example.org/ --recipe my_recipe.py
```

`extract` may return `title`, `text`, `description`, `kind`, `extra` (any JSON data) or `skip: True`.
The recipe file path is saved with the site, so `serve` loads it again.

### Built-in: `ishaatulhadith`

```
site2mcp crawl ishaatulhadith https://ishaatulhadith.com/ --recipe ishaatulhadith
```

Stores the contents of every issue of *Al-Hadith Hazro* and every book on the site (titles, writers,
page numbers) as searchable text, and the Unicode and English articles in full. Extra tools:
`contents(kind, id)` lists an issue's or book's contents with links, and `page_images(kind, id, page)`
fetches the printed pages (they are images on the site) so an assistant can read them.

## Good manners

Crawl only what you may use, keep the default delay or a slower one, and respect a site's terms.
`robots.txt` is obeyed unless you pass `--ignore-robots`, which is meant for your own sites.

## Development

```
git clone https://github.com/AbubakarYasir/site2mcp
cd site2mcp
pip install -e ".[dev]"
pytest
```

The tests start a small local website (with a robots rule, Arabic and Urdu pages, a PDF link and a page
that never finishes) and check crawling, the time limit, resuming, search and the MCP tools.

## License

MIT © 2026 Abu Bakar bin Yasir Gondal
