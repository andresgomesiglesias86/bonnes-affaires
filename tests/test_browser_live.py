"""Test réel du repli Playwright contre un petit serveur local (ignoré si Chromium indisponible)."""
import os
import shutil
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from scrapers import PARSERS, browser, fetch
from scrapers.http import SiteSession

PAGE = """<!doctype html><html><body><div id="r"></div><script>
setTimeout(()=>{document.getElementById('r').innerHTML =
 '<article><a href="/fr/s1/product/ps5-slim-123456"><h2>Sony PlayStation 5 Slim</h2><b>CHF 429.–</b></a></article>'}, 300)
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(PAGE.encode())

    def log_message(self, *a):
        pass


@pytest.mark.skipif(not browser.available(), reason="playwright non installé")
async def test_js_rendered_prices_via_browser(monkeypatch):
    chrome = os.getenv("CHROMIUM_PATH") or shutil.which("chromium") or ("/opt/pw-browsers/chromium" if os.path.exists("/opt/pw-browsers/chromium") else None)
    if chrome:
        monkeypatch.setenv("CHROMIUM_PATH", chrome)
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/search?q=ps5"
    ss = SiteSession("local")
    try:
        try:
            ps = await fetch.fetch_products(PARSERS["galaxus"](), ss, url, allow_browser=True)
        except Exception as e:  # noqa: BLE001
            if "Executable doesn't exist" in str(e) or "launch" in str(e).lower():
                pytest.skip(f"Chromium indisponible : {e}")
            raise
    finally:
        await ss.aclose()
        srv.shutdown()
    assert [(p.title, p.price) for p in ps] == [("Sony PlayStation 5 Slim", 429.0)]
