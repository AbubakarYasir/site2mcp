"""Recipes: optional site-specific rules on top of the generic crawler.

A recipe can
- pick which URLs to crawl (`include`, `exclude`, `start_urls`),
- turn a page into better text and structured data (`extract`),
- add MCP tools for that structured data (`register_tools`).

Write your own in a .py file that defines `RECIPE = MyRecipe()` and pass the file path with
`site2mcp crawl --recipe path/to/my_recipe.py`. See docs in README.md ("Writing a recipe").
"""
from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path


class Recipe:
    name: str = "generic"
    description: str = "Any website: main text of every page."
    #: regexes; when set, only matching URLs are crawled / stored
    include: list[str] = []
    exclude: list[str] = []
    #: CSS selector of the main content, if the generic guess is wrong for this site
    content_selector: str | None = None
    #: extra instructions for the AI client, shown by the MCP server
    instructions: str = ""

    def start_urls(self, root: str) -> list[str]:
        """Extra URLs to start from, besides the sitemap / the given URL."""
        return []

    def extract(self, url: str, html: str, soup) -> dict | None:
        """Return None to use generic extraction, or a dict with any of
        title, text, description, kind, extra (JSON-serialisable structured data), skip (True to not store)."""
        return None

    def register_tools(self, mcp, store) -> None:
        """Add site-specific MCP tools (FastMCP `mcp`, site `store`)."""


BUILTIN = {"generic": "site2mcp.recipes:Recipe", "ishaatulhadith": "site2mcp.recipes.ishaatulhadith:RECIPE"}


def load(ref: str | None) -> Recipe:
    """Load a recipe by built-in name or from a .py file path."""
    if not ref or ref == "generic":
        return Recipe()
    if ref in BUILTIN:
        mod, attr = BUILTIN[ref].split(":")
        obj = getattr(importlib.import_module(mod), attr)
        return obj() if isinstance(obj, type) else obj
    p = Path(ref)
    if p.suffix == ".py" and p.exists():
        spec = importlib.util.spec_from_file_location(f"site2mcp_user_recipe_{p.stem}", p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if not hasattr(mod, "RECIPE"):
            raise ValueError(f"{p} must define RECIPE = <Recipe instance>")
        return mod.RECIPE
    raise ValueError(f"unknown recipe {ref!r}: use one of {', '.join(BUILTIN)} or a path to a .py file")
