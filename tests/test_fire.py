"""Fire watch: made-up alarms, runaways and plugs. Nothing real is switched off."""
import http.server
import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from spark_printer import demo, fire_safety
from spark_printer.bambu import view

socket.getfqdn = lambda name="": name                       # Python's web server asks the network for this computer's name first, 35 seconds on GitHub's Macs


class FakePlug(http.server.ThreadingHTTPServer):
    """Speaks like the three kinds of plug. `sticks` = says OK but stays on; `down` = that many answers fail first."""
    daemon_threads = True

    def __init__(self, sticks=False, down=0):
        self.on, self.sticks, self.down, self.asked = True, sticks, down, []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                outer.asked.append(self.path)
                if outer.down:
                    outer.down -= 1
                    return self.send_error(500)
                if self.path in ("/rpc/Switch.Set?id=0&on=false", "/relay/0?turn=off", "/cm?cmnd=Power1%20Off"):
                    outer.on = outer.sticks
                    out = {}
                else:
                    out = {"/rpc/Switch.GetStatus?id=0": {"id": 0, "output": outer.on, "apower": 117.6}, "/status": {"relays": [{"ison": outer.on}], "meters": [{"power": 117.6}]},
                           "/cm?cmnd=Status%200": {"Status": {"Power": "1" if outer.on else "0"}, "StatusSNS": {"ENERGY": {"Power": 118}}}}[self.path]
                body = json.dumps(out).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        super().__init__(("127.0.0.1", 0), H)
        threading.Thread(target=self.serve_forever, daemon=True).start()


def report(nozzle=220, goal=220, bed=55, bed_goal=55, chamber=32, state="RUNNING", limit="240"):
    st = demo.DemoPrinter().snapshot()
    st.update(nozzle_temper=nozzle, nozzle_target_temper=goal, bed_temper=bed, bed_target_temper=bed_goal, gcode_state=state)
    st["device"]["ctc"]["info"]["temp"] = chamber
    st["ams"]["ams"][0]["tray"][0]["nozzle_temp_max"] = limit
    return view(st)


class Case(unittest.TestCase):
    def plug(self, kind="shelly", auto=True, **kw):
        srv = FakePlug(**kw)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv, fire_safety.Plug({"type": kind, "host": "127.0.0.1:%d" % srv.server_address[1], "auto_cut": auto})

    def until(self, true, secs=6):
        end = time.time() + secs
        while not true():
            self.assertLess(time.time(), end, "waited too long")
            time.sleep(.02)


class PlugTest(Case):
    def test_all_kinds(self):
        for kind in fire_safety.PLUGS:
            srv, plug = self.plug(kind)
            self.assertEqual(plug.status(), {"on": True, "watts": 118}, kind)
            plug.cut()
            self.assertFalse(srv.on, kind)
            self.assertFalse(plug.status()["on"], kind)

    def test_off_only_counts_when_checked(self):
        with self.assertRaisesRegex(fire_safety.PlugError, "still says it is on"):
            self.plug(sticks=True)[1].cut()

    def test_strange_answers(self):
        srv, plug = self.plug()
        plug.read = "/rpc/Switch.Set?id=0&on=false"             # answers {}
        with self.assertRaisesRegex(fire_safety.PlugError, "doesn't know"):
            plug.status()


class Alarm(Case):
    def test_smoke_alarm_cuts_the_power(self):
        srv, plug = self.plug()
        w = fire_safety.FireWatch(plug)
        w.trip("Smoke alarm: hallway")
        self.until(lambda: w.alarm["power"] == "off")
        self.assertFalse(srv.on)
        self.assertEqual([e["words"] for e in w.events], ["Power cut. The plug says it is off.", "Smoke alarm: hallway"])

    def test_keeps_trying(self):
        srv, plug = self.plug(down=2)
        w = fire_safety.FireWatch(plug)
        w.trip("Smoke alarm: hallway")
        self.until(lambda: w.alarm["power"] == "off")
        self.assertFalse(srv.on)

    def test_an_alarm_during_the_last_moments_of_a_cut(self):
        """The plug has just said "off"; the power comes back and a new alarm calls before the first cut is done."""
        srv, plug = self.plug()
        w = fire_safety.FireWatch(plug)
        result, calls = w.result, []

        def late(power, error):
            result(power, error)
            if not calls:
                calls.append(1)
                w.alarm, srv.on = None, True
                w.trip("Smoke alarm: hallway again")
                time.sleep(.3)                                  # the new call finds the first one still busy
        w.result = late
        w.trip("Smoke alarm: hallway")
        self.until(lambda: not srv.on and w.alarm["power"] == "off")

    def test_says_so_when_it_fails(self):
        _, plug = self.plug(sticks=True)
        w = fire_safety.FireWatch(plug)
        w.alarm = {"why": "x", "at": 0, "power": "cutting", "error": ""}
        self.assertFalse(w.cut(retry=0))
        self.assertEqual(w.alarm["power"], "failed")
        self.assertIn("NOT cut", w.events[0]["words"])

    def test_alarm_goes_on_after_power_comes_back(self):
        """Someone switches the plug on again while the smoke alarm still sounds: it is cut again, and the log stays readable."""
        srv, plug = self.plug()
        w = fire_safety.FireWatch(plug)
        w.trip("Smoke alarm: hallway")
        self.until(lambda: not srv.on and not w.cutting.locked())
        srv.on = True
        w.refresh()
        w.trip("Smoke alarm: hallway")
        self.until(lambda: not srv.on and not w.cutting.locked())
        self.until(lambda: len(w.events) == 3)
        self.assertEqual(sum("Smoke" in e["words"] for e in w.events), 1)

    def test_without_plug_or_with_auto_off(self):
        w = fire_safety.FireWatch()
        w.trip("Smoke alarm: hallway")
        self.assertEqual((w.alarm["power"], w.alarm["error"]), ("on", "no smart plug is set up"))
        srv, plug = self.plug(auto=False)
        w = fire_safety.FireWatch(plug)
        w.trip("Smoke alarm: hallway")
        time.sleep(.2)
        self.assertTrue(srv.on)
        self.assertEqual(w.alarm["power"], "on")

    def test_alarm_survives_a_restart(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x" / "fire.json"
            fire_safety.FireWatch(file=f).trip("Smoke alarm: hallway")
            w = fire_safety.FireWatch(file=f)
            self.assertEqual(w.alarm["why"], "Smoke alarm: hallway")
            w.clear()
            self.assertIsNone(fire_safety.FireWatch(file=f).alarm)
            f.write_text("{broken")
            self.assertIsNone(fire_safety.FireWatch(file=f).alarm)

    def test_restart_in_the_middle_of_a_cut(self):
        srv, plug = self.plug()
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "fire.json"
            f.write_text(json.dumps({"alarm": {"why": "x", "at": 1, "power": "cutting", "error": ""}, "events": []}))
            w = fire_safety.FireWatch(plug, f)
            w.pick_up()
            self.until(lambda: not srv.on and not w.cutting.locked())
            self.assertEqual(json.loads(f.read_text())["alarm"]["power"], "off")
            srv.on = True                                           # switched on again later; another restart leaves it alone
            fire_safety.FireWatch(plug, f).pick_up()
            time.sleep(.2)
            self.assertTrue(srv.on)


class Temperatures(unittest.TestCase):
    """seq = (seconds, report) pairs, one report every 2 s. Returns what tripped, and when."""

    def run_it(self, make, secs=300, step=2):
        w = fire_safety.FireWatch()
        for t in range(0, secs, step):
            why = w.check(make(t), t + 1, now=1000.0 + t)
            if why:
                return t, why
        return None, ""

    def test_thermal_runaway(self):
        """The heater sticks on at 60 s: +1 C a second. It trips long before the hardware limit."""
        t, why = self.run_it(lambda t: report(nozzle=220 + max(0, t - 60)))
        self.assertIn("hotter than it was told, and climbing", why)
        self.assertLess(220 + t - 60, 300)

    def test_fast_runaway_hits_the_limit(self):
        t, why = self.run_it(lambda t: report(nozzle=220 + max(0, t - 60) * 8))
        self.assertIn("past its safe limit", why)
        self.assertLessEqual(t, 60 + 13 + 8)

    def test_bed_and_chamber(self):
        self.assertIn("The bed is at", self.run_it(lambda t: report(bed=55 + t))[1])
        self.assertIn("The chamber is at", self.run_it(lambda t: report(chamber=30 + t))[1])

    def test_heater_on_by_itself(self):
        self.assertIn("The nozzle heats by itself", self.run_it(lambda t: report(nozzle=30 + t, goal=0, bed=25, bed_goal=0, state="FINISH"))[1])
        self.assertIn("The bed heats by itself", self.run_it(lambda t: report(nozzle=30, goal=0, bed=25 + t / 2, bed_goal=0, state="IDLE"))[1])

    def test_normal_life_never_trips(self):
        """Heating up, a late target, a hot purge, cooling down after a print, an H2 told to run at 350 C."""
        late = lambda t: report(nozzle=min(220, 25 + 4 * t), goal=220 if t > 8 else 0, bed=min(60, 25 + t), bed_goal=60 if t > 8 else 0, state="PREPARE")   # noqa: E731
        purge = lambda t: report(nozzle=220 + (min(30, t - 60) if 60 < t < 120 else 0), goal=250 if 64 < t < 110 else 220)                                       # noqa: E731
        cool = lambda t: report(nozzle=max(30, 220 - t), goal=0, bed=max(25, 60 - t / 4), bed_goal=0, state="FINISH")                                           # noqa: E731
        h2 = lambda t: report(nozzle=min(352, 25 + 5 * t), goal=350, bed=min(121, 25 + t), bed_goal=120, limit="360")                                           # noqa: E731
        idle = lambda t: report(nozzle=25, goal=0, bed=24, bed_goal=0, state="IDLE")                                                                              # noqa: E731
        for name, make in (("late", late), ("purge", purge), ("cool", cool), ("h2", h2), ("idle", idle)):
            self.assertEqual(self.run_it(make), (None, ""), name)

    def test_one_bad_reading(self):
        self.assertEqual(self.run_it(lambda t: report(nozzle=999 if t == 100 else 220)), (None, ""))

    def test_old_news_proves_nothing(self):
        """The link hangs and the same report is read again and again: no new report, no decision."""
        w = fire_safety.FireWatch()
        for t in range(60):
            self.assertEqual(w.check(report(nozzle=400), 5, now=1000.0 + t), "")


if __name__ == "__main__":
    unittest.main()
