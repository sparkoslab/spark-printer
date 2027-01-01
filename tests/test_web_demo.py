"""The browser demo: it builds from today's files, and through whole pretend prints its JavaScript gives the same answers as the real server."""
import argparse
import json
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools/web_demo")]
import server
from spark_printer import fire_safety, web

try:
    import build
except ImportError:                                        # needs Pillow
    build = None

NODE, T0 = shutil.which("node"), 1798800000.0
RUN = """
const fs = require("fs"), vm = require("vm"), [, , app, asks, out] = process.argv, src = fs.readFileSync(app, "utf8"), all = [];
(async () => {
  for (const list of JSON.parse(fs.readFileSync(asks))) {
    let now = %s; const box = {Date: {now: () => now * 1000}}, got = [];
    vm.runInNewContext(src.slice(0, src.indexOf("const $ = s =>")) + "\\nthis.DEMO = DEMO;", box);
    for (const [at, path, body] of list) { now = at; const r = await box.DEMO.ask(path, body ? {body: JSON.stringify(body)} : {}); got.push([r.status, await r.json()]); }
    all.push(got);
  }
  fs.writeFileSync(out, JSON.stringify(all));
})();
""" % T0


class AtOnce:
    """The power cut runs on its own thread for a few milliseconds. Here it runs on the spot, so both sides are asked about the same moment."""

    def __init__(self, target, daemon=None):
        self.start = target


def polls(seconds, start=0.0):
    """What an open page asks for: the status every 2 seconds, the safety page every second."""
    return [(start + k, "api/safety", None) for k in range(1, seconds)] + [(start + k + .5, "api/status", None) for k in range(0, seconds, 2)]


def story(*steps):
    """(seconds to wait, command or safety button, value)"""
    t, out = 0.0, []
    for wait, do, *value in steps:
        t += wait
        out.append((t + .25, "api/safety" if do in ("smoke", "overheat", "jam", "begin", "clear", "leave", "cut") else "api/command", {"do": do, **({"value": value[0]} if value else {})}))
    return sorted(out + polls(int(t) + 60), key=lambda x: x[0])


def stories():
    rnd = random.Random(451)
    buttons = [("pause",), ("resume",), ("smoke",), ("overheat",), ("jam",), ("jam",), ("begin",), ("begin",), ("clear",), ("clear",), ("leave",), ("cut",), ("light", True), ("light", False), ("backup", True), ("backup", False)]
    any_button = lambda: rnd.choice(buttons + [("speed", rnd.randint(1, 4)), (rnd.choice(["part", "aux", "chamber"]), rnd.randint(0, 100))] * 2)
    return {
        "a whole print, nobody touches it": polls(2050),
        "every speed to the end and round again": story((1, "speed", 4), (900, "speed", 1), (30, "speed", 2), (30, "speed", 3), (500, "pause"), (20, "resume")),
        "every fan step, the light, pause, and things it must refuse": story(*[(.5, f, v) for f in ("part", "aux", "chamber") for v in range(101)], (1, "light", False), (1, "light", True), (1, "pause"), (1, "pause"), (5, "speed", 3), (5, "resume"), (1, "resume"),
            *[(.5, *x) for x in (("stop",), ("cancel",), ("speed", 0), ("speed", 5), ("speed", "2"), ("speed",), ("speed", [1]), ("part", 101), ("part", -1), ("part", 2.5), ("part", True), ("light", 1), ("light",), ("gcode", "G28"), ("toString", 1), ("constructor",), ("",))]),
        "smoke alarm": story((3, "smoke"), (4, "resume"), (2, "smoke"), (5, "light", False), (5, "clear"), (5, "smoke"), (5, "clear"), (5, "pause"), (5, "begin"), (20, "smoke"), (700, "smoke"), (5, "begin")),
        "nozzle overheats": story((3, "overheat"), (40, "clear"), (3, "begin"), (10, "pause"), (3, "overheat"), (40, "begin"), (3, "speed", 4), (370, "overheat")),
        "AMS jams": story((3, "jam"), (40, "jam"), (4, "leave"), (30, "resume"), (20, "jam"), (10, "jam"), (10, "jam"), (30, "resume"), (30, "jam"), (4, "resume"), (2, "pause"), (20, "resume"), (5, "jam"), (10, "pause"), (30, "jam"), (3, "smoke"), (20, "begin"), (5, "jam"), (3, "resume"), (.5, "pause"), (30, "begin")),
        "cut by hand, backup switched off": story((3, "cut"), (5, "begin"), (5, "backup", False), (20, "begin"), (30, "cut"), (5, "cut"), (5, "smoke"), (5, "overheat"), (5, "clear"), (5, "begin")),
        **{"mashing buttons %d" % n: story(*[(rnd.choice([.125, .5, 1, 3, 9, 14, 40]), *any_button()) for _ in range(160)]) for n in range(4)},
    }


@unittest.skipUnless(build, "needs Pillow")
class WebDemo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = build.build(Path(cls.tmp.name) / "printer")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def real(self, asks):
        """The real server over HTTP, with its clock in our hands: its once-a-second jobs run on the second."""
        now, opener = [T0], urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with mock.patch("time.time", lambda: now[0]), mock.patch.object(fire_safety, "threading", types.SimpleNamespace(Thread=AtOnce, Lock=threading.Lock, RLock=threading.RLock)):
            site = server.build()
            srv = web.start(site, argparse.Namespace(port=0, lan=False, host_name=[]), self.tmp.name)
            threading.Thread(target=srv.serve_forever, args=(.01,), daemon=True).start()
            base, app, second, got = "http://127.0.0.1:%d/" % srv.server_address[1], site.printer, 0, []
            try:
                for at, path, body in asks:
                    while T0 + second <= at:
                        now[0] = T0 + second
                        app.watch()
                        if second % 10 == 0:
                            app.fire.refresh()
                        second += 1
                    now[0] = at
                    try:
                        with opener.open(urllib.request.Request(base + path, json.dumps(body).encode() if body else None, {"X-Spark": "1"})) as r:
                            got.append([r.status, json.loads(r.read())])
                    except urllib.error.HTTPError as e:
                        got.append([e.code, json.loads(e.read())])
            finally:
                srv.shutdown()
                srv.server_close()
        return got

    @unittest.skipUnless(NODE, "node isn't installed")
    def test_same_answers_as_the_server(self):
        tmp, tales = Path(self.tmp.name), stories()
        asks = [[(T0 + t, path, body) for t, path, body in tale] for tale in tales.values()]
        (tmp / "asks.json").write_text(json.dumps(asks))
        (tmp / "run.js").write_text(RUN)
        subprocess.run([NODE, str(tmp / "run.js"), str(self.out / "app.js"), str(tmp / "asks.json"), str(tmp / "got.json")], check=True, timeout=120)
        seen, codes, n = set(), set(), 0
        with mock.patch("sys.stderr"), mock.patch("builtins.print"):
            wanted = [self.real(a) for a in asks]
        for name, a, want, got in zip(tales, asks, wanted, json.loads((tmp / "got.json").read_text())):
            self.assertEqual(len(want), len(got))
            for ask, w, g in zip(a, want, got):
                self.assertEqual(w, g, "%s, %.3f s in: %s" % (name, ask[0] - T0, ask[1:]))
                n += 1
                codes.add(w[0])
                seen.update([w[1].get("state")] + [e["words"][:16] for e in w[1].get("events", [])])
        self.assertEqual(codes, {200, 400, 409})
        self.assertLessEqual({"printing", "paused", "preparing", "finished", "Smoke alarm hear", "Power cut. The p", "The nozzle is at", "All clear, said ", "That worked: pri", "Left paused, as ", "The AMS couldn't", "Filament Backup "}, seen)
        print("%d answers compared, all the same" % n, end=" ", flush=True)

    def test_what_it_promises(self):
        page, app = ((self.out / f).read_text(encoding="utf-8") for f in ("index.html", "app.js"))
        self.assertIn(build.SAY, page)
        self.assertIn("Never tested on a live fire", page)
        self.assertIn("connect-src 'none'", page)
        self.assertNotRegex(page + app, r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")
        self.assertNotIn('type="text"', page)
        self.assertNotIn("api/camera", app)
        self.assertLess(sum(f.stat().st_size for f in self.out.rglob("*") if f.is_file()), 1_500_000)


if __name__ == "__main__":
    unittest.main()
