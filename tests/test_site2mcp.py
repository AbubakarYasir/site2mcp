import time

from site2mcp.crawl import crawl
from site2mcp.store import Store
from site2mcp.text import normalize


def test_normalize_folds_arabic_and_urdu():
    assert normalize("وَالصَّبْرُ ضِيَاءٌ") == normalize("والصبر ضياء")
    assert normalize("تحقیق") == normalize("تحقيق")          # Farsi/Urdu ye vs Arabic ya
    assert normalize("صلاة") == normalize("صلاۃ")              # ta marbuta forms
    assert normalize("أحمد إبراهيم") == "احمد ابراہیم"
    assert normalize("۱۲۳ ١٢٣") == "123 123"


def test_crawl_search_read(site, home):
    t0 = time.time()
    res = crawl("t", site + "/", delay=0, max_time=3, log=lambda m: None)
    took = time.time() - t0
    assert res["stored"] == 4                      # /, /en/, /ar/, /ur/
    assert res["failed"] == 1                      # /slow cut off by the hard time limit
    assert took < 25, "slow page must not hold the crawl"
    st = Store("t", readonly=True)
    assert not st.has_page(site + "/private/x")   # robots.txt Disallow obeyed
    # Arabic: no diacritics in query, finds the vowelled word inside «وَالصَّبْرُ»
    r = st.search("صبر")
    assert any("/ar/" in h["url"] for h in r["hits"]) and any("/ur/" in h["url"] for h in r["hits"])
    assert st.search("تحقيق")["total"] == 1          # Arabic ya finds Urdu ye
    assert st.search("patience light", mode="phrase")["total"] == 0
    assert st.search("patience is light", mode="phrase")["total"] == 1
    p = st.page(site + "/en/")
    assert "menu" not in p["text"] and "Second paragraph" in p["text"]
    assert p["description"] == "An English page"
    fails = dict(st.db.execute("SELECT url, error FROM failures").fetchall())
    assert any("over 3s" in e for e in fails.values())


def test_resume_skips_stored(site, home):
    crawl("r", site + "/", delay=0, max_time=2, max_pages=2, log=lambda m: None)
    assert Store("r", readonly=True).stats()["pages"] == 2
    res = crawl("r", delay=0, log=lambda m: None)   # no URL: continues the saved queue and settings
    assert res["pages"] == 4 and res["stored"] == 2  # only the 2 missing pages; max_pages was for run 1 only
    assert res["queued"] == 0
    res = crawl("r", delay=0, log=lambda m: None)
    assert res["stored"] == 0 and res["skipped"] == 4  # finished site: stored pages are not fetched again


def test_server_tools(site, home):
    crawl("s", site + "/", delay=0, max_time=2, log=lambda m: None)
    from site2mcp.server import build
    mcp = build("s")
    names = {t.name for t in mcp._tool_manager.list_tools()}
    assert {"search", "read_page", "site_info", "list_pages", "list_files"} <= names
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    hit = tools["search"]("الصبر")["hits"][0]
    page = tools["read_page"](str(hit["id"]), max_chars=500)
    assert "الصبر" in page["text"]
    assert any(f["url"].endswith("/doc.pdf") for f in tools["list_files"]())
