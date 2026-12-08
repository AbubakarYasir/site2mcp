"""Text helpers: HTML to clean text, titles, and search normalisation for Arabic, Urdu and Persian."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

# Arabic-script diacritics (harakat, shadda, sukun, superscript alef, Quranic marks) and tatweel
_DIACRITICS = re.compile("[ؐ-ًؚ-ٰٟۖ-ۭـ]")
# Letter forms that writers and keyboards mix; folded to one form on both sides of a search
_FOLD = str.maketrans({
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",
    "ي": "ی", "ى": "ی", "ئ": "ی", "ې": "ی",
    "ة": "ہ", "ۃ": "ہ", "ه": "ہ", "ۂ": "ہ", "ھ": "ہ",
    "ك": "ک", "ؤ": "و",
    "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4", "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
    "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4", "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9",
})
_PUNCT = re.compile(r"[\s‌‍ ،؛؟۔«»“”‘’'\"()\[\]{}<>:;.,!?\-–—_/\\|*#=+~`^]+")
ARABIC_SCRIPT = re.compile("[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")

DROP_TAGS = ("script", "style", "noscript", "template", "svg", "nav", "header", "footer", "aside", "form", "iframe")
BLOCK_TAGS = ("p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "section",
              "article", "pre", "table", "ul", "ol", "dd", "dt", "figcaption")


def normalize(s: str | None) -> str:
    """Fold a string for matching: no diacritics or tatweel, one form per letter, ASCII digits, lower case,
    punctuation to single spaces. Apply to both the stored text and the query."""
    s = _DIACRITICS.sub("", s or "").translate(_FOLD).lower()
    return _PUNCT.sub(" ", s).strip()


def soup_of(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def title_of(soup: BeautifulSoup) -> str:
    for sel in ("meta[property='og:title']", "meta[name='twitter:title']"):
        m = soup.select_one(sel)
        if m and m.get("content"):
            return m["content"].strip()
    h1 = soup.find("h1")
    if h1 and h1.get_text(strip=True):
        return h1.get_text(" ", strip=True)
    return soup.title.get_text(" ", strip=True) if soup.title else ""


def description_of(soup: BeautifulSoup) -> str:
    m = soup.select_one("meta[name='description']") or soup.select_one("meta[property='og:description']")
    return (m.get("content") or "").strip() if m else ""


def main_text(soup: BeautifulSoup, selector: str | None = None) -> str:
    """Readable text of the page's main content. Uses `selector` if given, else <article>, <main>,
    [role=main], then <body>. Navigation, headers, footers, scripts and forms are dropped."""
    root = None
    if selector:
        root = soup.select_one(selector)
    for sel in ("article", "main", "[role=main]"):
        if root is None:
            found = soup.select(sel)
            if found:
                root = max(found, key=lambda e: len(e.get_text()))
    root = root or soup.body or soup
    for t in root.find_all(DROP_TAGS):
        t.decompose()
    for t in root.find_all(BLOCK_TAGS):
        t.insert_before("\n")
        t.insert_after("\n")
    text = root.get_text()
    text = re.sub(r"[ \t ​]+", " ", text)
    lines = [ln.strip() for ln in text.split("\n")]
    out, blank = [], False
    for ln in lines:
        if ln:
            out.append(ln)
            blank = False
        elif not blank and out:
            out.append("")
            blank = True
    return "\n".join(out).strip()


def snippet(text: str, terms: list[str], width: int = 240) -> str:
    """A window of `text` around the first term found (matching on normalised text)."""
    if not text:
        return ""
    n = normalize(text)
    pos = min((p for p in (n.find(t) for t in terms) if p >= 0), default=-1)
    if pos < 0:
        return text[:width].strip()
    # normalised and original positions drift a little; map by proportion
    ratio = len(text) / max(1, len(n))
    start = max(0, int(pos * ratio) - width // 3)
    s = text[start:start + width].replace("\n", " ").strip()
    return ("… " if start else "") + s + (" …" if start + width < len(text) else "")
