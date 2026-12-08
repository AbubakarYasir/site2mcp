"""A small local website for tests: sitemap, robots.txt rule, Arabic/Urdu pages, a PDF link, and a page
that drips one byte every second (to prove the hard per-request time limit)."""
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

PAGES = {
    "/": "<html><head><title>Home</title></head><body><nav>menu</nav><main><h1>Home</h1>"
         "<a href='/en/'>en</a> <a href='/ar/'>ar</a> <a href='/ur/'>ur</a> <a href='/doc.pdf'>pdf</a>"
         "<a href='/private/x'>p</a> <a href='/slow'>slow</a></main><footer>foot</footer></body></html>",
    "/en/": "<html><head><title>English</title><meta name='description' content='An English page'></head>"
            "<body><article><h1>Patience</h1><p>Patience is light.</p><p>Second paragraph about prayer.</p>"
            "</article></body></html>",
    "/ar/": "<html><head><title>عربي</title></head><body><article><h1>الصبر</h1>"
            "<p>قَالَ رَسُولُ اللَّهِ: وَالصَّبْرُ ضِيَاءٌ</p></article></body></html>",
    "/ur/": "<html><head><title>اردو</title></head><body><article><h1>صبر</h1>"
            "<p>حدیث کی تحقیق اور تخریج کا بیان۔ یہ صفحہ اردو میں ہے</p></article></body></html>",
    "/private/x": "<html><body><p>secret</p></body></html>",
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        p = self.path
        if p == "/robots.txt":
            return self._send("text/plain", "User-agent: *\nDisallow: /private/\nSitemap: http://%s/sitemap.xml\n"
                              % self.headers["Host"])
        if p == "/sitemap.xml":
            host = self.headers["Host"]
            locs = "".join(f"<url><loc>http://{host}{u}</loc></url>" for u in ("/", "/en/", "/ar/", "/ur/", "/slow"))
            return self._send("application/xml", f"<urlset>{locs}</urlset>")
        if p == "/slow":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            try:
                for _ in range(30):
                    self.wfile.write(b" ")
                    self.wfile.flush()
                    time.sleep(1)
            except OSError:
                pass
            return
        if p == "/doc.pdf":
            return self._send("application/pdf", "%PDF-1.4")
        if p in PAGES:
            return self._send("text/html; charset=utf-8", PAGES[p])
        self.send_response(404)
        self.end_headers()

    def _send(self, ct, body):
        b = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


@pytest.fixture(scope="session")
def site():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SITE2MCP_HOME", str(tmp_path))
    return tmp_path
