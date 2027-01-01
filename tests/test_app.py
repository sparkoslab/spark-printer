"""The server's locks, and the real page in a hidden browser (that part needs `pip install playwright` and `playwright install chromium`)."""
import argparse
import http.client
import ipaddress
import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import server
from spark_printer import web
from test_fire import FakePlug

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


PUBLIC = str(ipaddress.ip_address(2 ** 27))                    # some address out on the internet
REAL = {"host": "127.0.0.1", "serial": "01S00A000000000", "access_code": "s3cretc0de"}


def start(test, lan=False, config=None):
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    app = server.build(config, Path(tmp.name))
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
        with self.assertRaisesRegex(SystemExit, "Can't use port 99999 .*65535.*--port"):
            web.start(app, argparse.Namespace(port=99999, lan=False, host_name=[]), "")

    def test_key(self):
        app, self.port = start(self, lan=True)
        for p in ("/", "/api/status", "/api/camera"):
            self.assertEqual(self.ask("GET", p)[0], 401)
        self.assertEqual(self.ask("GET", "/api/status", Cookie="key=" + app.key)[0], 200)

    def test_the_code_stays_here(self):
        _, self.port = start(self, config=REAL)
        for p in ("/api/status", "/api/privacy", "/api/safety"):
            code, body = self.ask("GET", p)
            self.assertEqual(code, 200)
            self.assertNotIn(b"s3cretc0de", body)
            self.assertNotIn(b"01S00A", body)


class Safety(Locks):
    test_locks = test_busy_port = test_key = test_the_code_stays_here = None

    def until(self, true, secs=8):
        end = time.time() + secs
        while not true():
            self.assertLess(time.time(), end, "waited too long")
            time.sleep(.02)

    def with_plug(self, **kw):
        plug = FakePlug(**kw)
        self.addCleanup(plug.server_close)
        self.addCleanup(plug.shutdown)
        app, self.port = start(self, lan=True, config={**REAL, "fire": {"plug": {"type": "shelly", "host": "127.0.0.1"}}})
        app.printer.fire.plug.host = "127.0.0.1:%d" % plug.server_address[1]
        return app, plug

    def test_a_detector_calls(self):
        """From the detector's call to a plug that is off, over real web requests. The detector's key opens nothing else."""
        app, plug = self.with_plug()
        key = app.printer.alarm_key
        self.assertEqual(self.ask("GET", "/api/alarm")[0], 401)
        self.assertEqual(self.ask("GET", "/api/alarm?key=wrong")[0], 401)
        self.assertEqual(self.ask("GET", "/api/alarm?key=" + app.key)[0], 401)
        self.assertEqual(self.ask("GET", "/api/safety?k=" + key)[0], 401)
        self.assertEqual(self.ask("GET", "/api/alarm?test=1&from=Hallway&key=" + key)[0], 200)
        time.sleep(.2)
        self.assertTrue(plug.on)
        self.assertIsNone(app.printer.fire.alarm)
        self.assertEqual(self.ask("GET", "/api/alarm?from=Hallway&key=" + key)[0], 200)
        self.until(lambda: app.printer.fire.alarm["power"] == "off")
        self.assertFalse(plug.on)
        got = json.loads(self.ask("GET", "/api/status", Cookie="key=" + app.key)[1])["alarm"]
        self.assertEqual((got["why"], got["power"]), ("Smoke alarm: Hallway", "off"))

    def test_any_kind_of_call(self):
        """An alarm is never turned away for how it is written: no body, a form, broken JSON, half a body, a name full of code."""
        app, plug = self.with_plug()
        head = "POST /api/alarm HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer %s\r\n" % app.printer.alarm_key
        for rest in ("\r\n", "Content-Length: 5\r\n\r\na=b&c", "Content-Length: 3\r\n\r\n{\"a", "Content-Length: 900\r\n\r\n{", "Content-Length: x\r\n\r\n", "Content-Length: 27\r\n\r\n{\"from\": \"<img src=x>\\u0000\"}"):
            app.printer.fire.alarm, plug.on = None, True
            with socket.create_connection(("127.0.0.1", self.port), timeout=10) as c:
                c.sendall((head + rest).encode())
                self.assertIn(b" 200 ", c.recv(1000).split(b"\r\n")[0], rest)
            self.assertNotIn("<", app.printer.fire.alarm["why"])
            self.until(lambda: not plug.on)

    def test_the_whole_watch(self):
        """The demo printer's nozzle runs away; the watch loop itself sees it and cuts the (pretend) power."""
        app, self.port = start(self)
        a = app.printer
        a.link.overheat()
        end = time.time() + 40
        now, then = time.time(), 0
        while not a.fire.alarm and time.time() < end:                    # the loop's work, five times faster than life
            then += 1
            a.link.tick(now + then)
            a.fire.check(server.bambu.view(a.link.state), then, now=now + then)
        self.assertIn("past its safe limit", a.fire.alarm["why"])
        self.until(lambda: not a.link.connected)
        code, body = self.ask("POST", "/api/command", {"do": "resume"}, X_Spark="1")
        self.assertEqual((code, b"All clear" in body), (409, True))
        self.assertEqual(self.ask("POST", "/api/safety", {"do": "clear"}, X_Spark="1")[0], 200)
        self.assertIsNone(a.fire.alarm)

    def test_no_resume_during_an_alarm(self):
        app, self.port = start(self)
        a, sent = app.printer, []
        a.link.command = lambda *c: sent.append(c)
        a.link.jam()
        a.guard.wait = 0
        a.fire.plug = None
        a.fire.trip("Smoke alarm: test")
        a.watch()
        a.watch()
        self.assertEqual(sent, [])
        a.fire.clear()
        a.watch()
        a.watch()
        self.assertEqual(sent, [("resume", None)])

    def test_buttons(self):
        app, plug = self.with_plug()
        me = {"Cookie": "key=" + app.key}
        self.assertEqual(self.ask("POST", "/api/safety", {"do": "cut"}, **me)[0], 403)
        for bad in ("smoke", "overheat", "jam", "begin", "", None, ["cut"]):               # the demo's tricks don't exist on a real printer
            self.assertEqual(self.ask("POST", "/api/safety", {"do": bad}, X_Spark="1", **me)[0], 400, bad)
        self.assertEqual(self.ask("POST", "/api/safety", {"do": "cut"}, X_Spark="1", **me)[0], 200)
        self.assertFalse(plug.on)
        plug.on = plug.sticks = True
        code, body = self.ask("POST", "/api/safety", {"do": "cut"}, X_Spark="1", **me)
        self.assertEqual((code, b"Pull the plug by hand" in body), (502, True))

    def test_config_mistakes_stop_the_start(self):
        ok = {"plug": {"type": "tasmota", "host": "192.0.2.60", "auto_cut": False}, "ear": "rtsp://user:pw@192.0.2.70:8554/mic"}
        server.check_config({**REAL, "fire": ok, "ams": {"auto_resume": True}})
        for bad in ({"fire": {"plugg": {}}}, {"fire": {"plug": "192.0.2.60"}}, {"fire": {"plug": {"type": "kasa", "host": "192.0.2.60"}}}, {"fire": {"plug": {"type": "shelly"}}},
                    {"fire": {"plug": {"type": "shelly", "host": PUBLIC}}}, {"fire": {"plug": {"type": "shelly", "host": "192.0.2.60/x"}}}, {"fire": {"plug": {"type": "shelly", "host": "192.0.2.60", "auto_cut": "no"}}},
                    {"fire": {"plug": {"type": "shelly", "host": "192.0.2.60", "autocut": True}}}, {"fire": {"ear": "rtsp://%s/x" % PUBLIC}}, {"fire": {"ear": "https://x"}}, {"fire": {"ear": True}}, {"fire": []},
                    {"ams": {"auto_resume": "yes"}}, {"ams": {"resume": True}}):
            with self.assertRaises(SystemExit, msg=str(bad)):
                server.check_config({**REAL, **bad})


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
        self.app.printer.start()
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

    def test_safety_page(self):
        """A visitor's round: jam, smoke alarm, start over, runaway, all clear."""
        p = self.open()
        p.click("[data-tab=safety]")
        p.wait_for_selector("#watching.ok")
        self.until(p, "document.querySelector('.tube img').naturalWidth > 0 && document.querySelectorAll('.gauge').length === 3 && /On, 118 W/.test(document.querySelector('#plug').textContent)")
        p.click("[data-do=jam]")
        p.wait_for_selector("#leave")
        p.wait_for_selector("text=That worked: printing again", timeout=30000)
        p.click("[data-do=smoke]")
        p.wait_for_selector("#alarm.off")
        self.assertEqual(p.inner_text("#why"), "Smoke alarm heard by the microphone")
        self.assertIn("FIRE ALARM", p.title())
        p.click("[data-tab=now]")
        p.wait_for_selector("text=No picture while the printer is offline")
        self.assertTrue(p.is_visible("#alarm"))
        p.click("[data-tab=safety]")
        p.click("[data-do=begin]")
        p.wait_for_selector("#alarm", state="hidden")
        p.wait_for_selector("#watching.ok")
        p.click("[data-do=overheat]")
        p.wait_for_selector("#alarm.off", timeout=30000)
        self.assertRegex(p.inner_text("#why"), "The nozzle is .*(limit|climbing)")
        p.click("#clear")
        p.wait_for_selector("#alarm", state="hidden")
        p.click("[data-do=begin]")
        p.wait_for_selector("#watching.ok")
        p.click("#cut")
        self.assertTrue(self.app.printer.link.connected)                                   # one tap does nothing yet
        p.click("text=Tap again to cut")
        p.wait_for_selector("text=Off. Switch it on at the plug itself")
        self.assertEqual((self.bad, self.away), ([], []))

    def test_words_are_only_words(self):
        p = self.open()
        self.app.printer.fire.plug = None
        self.app.printer.fire.trip("<img src=x onerror=alert(1)>")
        p.click("[data-tab=safety]")
        p.wait_for_selector("#events li")
        self.assertIn("<img", p.inner_text("#events"))
        self.assertIn("no smart plug is set up", p.inner_text("#power"))
        self.assertEqual((self.bad, self.away), ([], []))

    def test_phone(self):
        p = self.open(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 390)
        p.click("[data-tab=safety]")
        p.click("[data-do=smoke]")
        p.wait_for_selector("#alarm.off")
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 390)
        p.click("[data-tab=private]")
        p.wait_for_selector(".step")
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 390)
        self.assertEqual((self.bad, self.away), ([], []))


if __name__ == "__main__":
    unittest.main()
