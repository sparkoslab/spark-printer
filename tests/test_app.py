"""The server's locks, and the real page in a hidden browser (that part needs `pip install playwright` and `playwright install chromium`)."""
import argparse
import http.client
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import server
from spark_printer import web

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


def start(test, lan=False, config=None):
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    app = server.build(config)
    srv = web.start(app, argparse.Namespace(port=0, lan=lan, host_name=[]), tmp.name)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    test.addCleanup(srv.server_close)
    test.addCleanup(srv.shutdown)
    return app, srv.server_address[1]


class Locks(unittest.TestCase):
    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.request(method, path, json.dumps(body) if body is not None else None, {k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        return r.status, r.read()

    def test_locks(self):
        app, self.port = start(self)
        self.assertEqual(self.ask("GET", "/api/status")[0], 200)
        self.assertEqual(self.ask("GET", "/api/camera.jpg")[1][:2], b"\xff\xd8")
        self.assertEqual(self.ask("GET", "/api/plate.png")[1][:4], b"\x89PNG")
        self.assertEqual(self.ask("GET", "/api/status", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/api/command", {"do": "pause"})[0], 403)
        self.assertEqual(app.printer.status()["state"], "printing")
        for bad in ({"do": "stop"}, {"do": "speed", "value": [1]}, {"do": ["pause"]}, {}):
            self.assertEqual(self.ask("POST", "/api/command", bad, X_Spark="1")[0], 400, bad)
        self.assertEqual(json.loads(self.ask("POST", "/api/command", {"do": "pause"}, X_Spark="1")[1])["state"], "paused")

    def test_busy_port(self):
        app, self.port = start(self)
        with self.assertRaisesRegex(SystemExit, "Can't use port %d .*--port 8331" % self.port):
            web.start(app, argparse.Namespace(port=self.port, lan=False, host_name=[]), "")

    def test_key(self):
        app, self.port = start(self, lan=True)
        for p in ("/", "/api/status", "/api/camera"):
            self.assertEqual(self.ask("GET", p)[0], 401)
        self.assertEqual(self.ask("GET", "/api/status", Cookie="key=" + app.key)[0], 200)

    def test_the_code_stays_here(self):
        _, self.port = start(self, config={"host": "127.0.0.1", "serial": "01S00A000000000", "access_code": "s3cretc0de"})
        for p in ("/api/status", "/api/privacy"):
            code, body = self.ask("GET", p)
            self.assertEqual(code, 200)
            self.assertNotIn(b"s3cretc0de", body)
            self.assertNotIn(b"01S00A", body)


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(args=["--mute-audio"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, **kw):
        self.app, port = start(self)
        self.url = "http://localhost:%d" % port
        ctx = self.browser.new_context(**{"viewport": {"width": 1280, "height": 860}, **kw})
        self.addCleanup(ctx.close)
        page, self.bad, self.away = ctx.new_page(), [], []
        page.on("pageerror", lambda e: self.bad.append(str(e)))
        page.on("console", lambda m: self.bad.append(m.text) if m.type == "error" else None)
        page.on("request", lambda r: self.away.append(r.url) if r.url.startswith("http") and not r.url.startswith(self.url) else None)
        page.goto(self.url)
        page.wait_for_selector("#nopic", state="hidden")
        return page

    def until(self, page, js, secs=10):
        end = time.time() + secs
        while not page.evaluate(js):
            self.assertLess(time.time(), end, "waited too long for: " + js)
            page.wait_for_timeout(50)

    def test_desktop(self):
        p = self.open()
        self.until(p, "document.querySelector('#pic').naturalWidth === 960 && document.querySelector('#plate').naturalWidth > 0")
        self.assertEqual(p.inner_text("#name"), "Twisted Planter")
        first = p.inner_text("#layer")
        self.until(p, "document.querySelector('#layer').textContent !== %r" % first, 15)      # it really runs
        p.click("#hold")
        p.wait_for_selector("text=Resume")
        self.assertEqual(p.inner_text("#state"), "Paused")
        p.click("#hold")
        p.wait_for_selector("text=Pause")
        p.click("#speed [data-v='4']")
        p.wait_for_selector("#speed [data-v='4'][aria-pressed=true]")
        p.click("#light")
        p.wait_for_selector("#cam.dark")
        p.fill("[data-fan=aux] input", "20")
        self.until(p, "document.querySelector('[data-fan=aux] output').textContent === '20%'")
        self.assertEqual(self.app.printer.status()["fans"]["aux"], 20)
        p.click("[data-tab=private]")
        p.wait_for_selector("text=Block the printer's way out")
        self.assertIn("8883", p.inner_text("#private"))
        self.assertLessEqual(p.evaluate("Math.max(...[...document.querySelectorAll('.step > div')].map(x => x.getBoundingClientRect().right - x.parentNode.getBoundingClientRect().right))"), 0)
        self.assertEqual((self.bad, self.away), ([], []))

    def test_phone(self):
        p = self.open(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 390)
        p.click("[data-tab=private]")
        p.wait_for_selector(".step")
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 390)
        self.assertEqual((self.bad, self.away), ([], []))


if __name__ == "__main__":
    unittest.main()
