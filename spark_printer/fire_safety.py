"""Fire watch: the second layer. When something is clearly wrong it switches off the printer's smart plug, over your own network.

What sets it off:
- a smoke alarm: heard by a microphone (smoke_ear.py) or reported by a detector that can call a web address
- the printer's own temperatures: past what the hardware may reach, or climbing when they shouldn't

It can't put a fire out, and it is not a certified safety device. The printer's error codes never cut the power: which of them mean a
heater fault isn't known for every model, and a wrong guess ruins good prints."""
import json
import os
import re
import threading
import time
import urllib.request

NOZZLE_MAX, BED_MAX, CHAMBER_MAX = 320, 120, 70     # C. If the printer is told to run hotter than these allow (H2), the limit moves up with it.
MAX_HOLD_S = 4                     # past the limit in three reports in a row, so one bad reading can't cut the power
OVER_TARGET = 25                   # this far above everything it was told in the last 90 s ...
SUSTAIN_S = 30                     # ... for this long and still climbing. Heat-ups report their new target a few seconds late.
NOZZLE_CEILING = 280               # and hotter than the loaded filament allows + 20 (or this, when the filament is unknown)
HOT_WHEN_OFF = 80                  # the heater is off, yet it is hotter than this and climbing for a minute
RETRY_S = 120                      # keep trying the plug this long
SAME_ALARM_S = 600                 # a smoke alarm repeats itself; within this time it is one line in the log


def fahrenheit(c):
    return round(c * 9 / 5 + 32)


# ---------------- the smart plug ----------------
# kind: (address that switches it off, address that reads it, how to find on/off and watts in the answer)
PLUGS = {
    "shelly": ("/rpc/Switch.Set?id=0&on=false", "/rpc/Switch.GetStatus?id=0", lambda d: (d["output"], d.get("apower"))),          # Plus, Pro, Gen3, Gen4
    "shelly1": ("/relay/0?turn=off", "/status", lambda d: (d["relays"][0]["ison"], (d.get("meters") or [{}])[0].get("power"))),    # first generation
    "tasmota": ("/cm?cmnd=Power1%20Off", "/cm?cmnd=Status%200", lambda d: (str(d["Status"]["Power"]) not in ("0", "00"), ((d.get("StatusSNS") or {}).get("ENERGY") or {}).get("Power"))),
}


class PlugError(Exception):
    pass


class Plug:
    def __init__(self, config):
        self.off, self.read, self.pick = PLUGS[config["type"]]
        self.host, self.auto = config["host"], config.get("auto_cut", True)
        self.open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open        # straight to the plug, never through a proxy

    def ask(self, path):
        try:
            with self.open("http://" + self.host + path, timeout=5) as r:
                return r.read(65536)
        except (OSError, ValueError) as e:
            raise PlugError("the plug at %s doesn't answer (%s)" % (self.host, getattr(e, "reason", None) or e)) from None

    def status(self):
        try:
            on, watts = self.pick(json.loads(self.ask(self.read)))
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise PlugError("the plug at %s gave an answer this app doesn't know" % self.host) from None
        return {"on": bool(on), "watts": round(watts) if isinstance(watts, (int, float)) else None}

    def cut(self):
        """Off, and checked: it only counts when the plug itself says it is off."""
        self.ask(self.off)
        if self.status()["on"]:
            raise PlugError("the plug still says it is on")


# ---------------- the watch ----------------
class FireWatch:
    def __init__(self, plug=None, file=None):
        self.plug, self.file = plug, file
        self.lock, self.cutting, self.called = threading.RLock(), threading.Lock(), False
        self.recent = {}
        self.history, self.heard = [], 0           # (time, nozzle, bed, chamber, nozzle target, bed target)
        self.alarm, self.events = None, []
        self.plug_state = {"error": "not asked yet"}
        try:
            old = json.loads(file.read_text())
            self.alarm, self.events = old["alarm"], old["events"]
        except (AttributeError, OSError, ValueError, KeyError, TypeError):
            pass

    def save(self):
        if self.file:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(".new")
            tmp.write_text(json.dumps({"alarm": self.alarm, "events": self.events}))
            os.replace(tmp, self.file)

    def note(self, words, tone="", now=None):
        with self.lock:
            self.events = [{"at": round(now or time.time()), "words": words, "tone": tone}] + self.events[:19]
            self.keep()

    def keep(self):
        try:
            self.save()
        except OSError as e:                       # a full disk must not stop the power cut
            print("fire watch can't write its log: %s" % e, flush=True)

    def pick_up(self):
        """This computer restarted in the middle of a power cut: finish it."""
        if self.alarm and self.alarm["power"] == "cutting" and self.plug:
            threading.Thread(target=self.cut, daemon=True).start()

    def refresh(self):
        """Ask the plug how it is. Runs on its own thread: a slow plug must not hold up the watch."""
        if self.plug:
            try:
                self.plug_state = self.plug.status()
            except PlugError as e:
                self.plug_state = {"error": str(e)}

    # ---- something is wrong ----
    def trip(self, why, kind="", now=None):
        """Raise the alarm and cut the power. Every call tries the plug again, also when the alarm is already on."""
        now, kind = now or time.time(), kind or why
        auto = bool(self.plug and self.plug.auto)
        with self.lock:
            fresh = not self.alarm or now - self.recent.get(kind, 0) >= SAME_ALARM_S
            if not self.alarm:
                self.alarm = {"why": why, "at": round(now), "power": "on", "error": "" if self.plug else "no smart plug is set up"}
            if auto and self.alarm["power"] != "off":
                self.alarm["power"] = "cutting"
            if fresh:
                self.recent[kind] = now
                self.note(why, "bad", now)
            self.history = []                      # if the power comes back, the temperatures get a fresh look
        if auto:
            self.called = True
            threading.Thread(target=self.cut, daemon=True).start()

    def cut(self, retry=RETRY_S):
        """Switch the plug off and make sure. True when the plug says it is off."""
        if not self.cutting.acquire(blocking=False):
            return False                           # already at it
        try:
            self.called = False
            until, wait, was_on = time.time() + retry, 1.0, self.plug_state.get("on", True)
            while True:
                try:
                    self.plug.cut()
                except PlugError as e:
                    error = str(e)
                else:
                    self.plug_state = {"on": False, "watts": 0}
                    self.result("off", "")
                    if was_on:
                        self.note("Power cut. The plug says it is off.", "ok")
                    return True
                self.plug_state = {"error": error}
                if time.time() + wait > until:
                    self.result("failed", error)
                    return False
                self.result("cutting", error)
                time.sleep(wait)
                wait = min(wait * 2, 15)
        finally:
            self.cutting.release()
            if self.called:               # an alarm came in during the last moments: it gets its own cut
                threading.Thread(target=self.cut, daemon=True).start()

    def result(self, power, error):
        with self.lock:
            if self.alarm:
                self.alarm.update(power=power, error=error)
                self.keep()
        if power == "failed":
            self.note("The power is NOT cut: " + error, "bad")

    def clear(self):
        with self.lock:
            if self.alarm:
                self.alarm = None
                self.note("All clear, said by you")

    # ---- the printer's temperatures ----
    def check(self, v, heard, now=None):
        """v = bambu.view(), heard = when the printer last reported. Returns the reason when it trips."""
        now = now or time.time()
        if heard == self.heard:
            return ""                              # nothing new from the printer; old numbers prove nothing
        self.heard = heard
        (n, nt), (b, bt), (c, _) = (v["temps"][k] for k in ("nozzle", "bed", "chamber"))
        self.history = [h for h in self.history if now - h[0] < 180] + [(now, n, b, c, nt or 0, bt or 0)]
        why = self.too_hot(v, n, b, c)
        if why:
            self.trip(why, re.sub(r"\d+", "", why), now)
        return why

    def too_hot(self, v, n, b, c):
        nozzle_max, bed_max = max(NOZZLE_MAX, self.told(4) + 20), max(BED_MAX, self.told(5) + 10)
        for name, i, temp, limit in (("The nozzle", 1, n, nozzle_max), ("The bed", 2, b, bed_max), ("The chamber", 3, c, CHAMBER_MAX)):
            if temp is not None and temp > limit and self.held(lambda h, _: (h[i] or 0) > limit, 0, MAX_HOLD_S):
                return "%s is at %d°F (%d°C), past its safe limit" % (name, fahrenheit(temp), temp)
        filament = next((s["max_temp"] for u in v["ams"] for s in u["slots"] if s["active"] and s.get("max_temp")), None)
        if n is not None and n > (filament + 20 if filament else NOZZLE_CEILING) and self.climbing(1, SUSTAIN_S) and self.held(lambda h, top: (h[1] or 0) > top + OVER_TARGET, 4, SUSTAIN_S):
            return "The nozzle is %d°F hotter than it was told, and climbing" % round((n - self.told(4)) * 9 / 5)
        if v["state"] not in ("printing", "paused", "preparing"):                   # a running job drives its own heaters
            for name, i, temp in (("The nozzle", 1, n), ("The bed", 2, b)):
                if temp is not None and temp > HOT_WHEN_OFF and self.climbing(i, 60) and self.held(lambda h, top: top == 0, i + 3, 60):
                    return "%s heats by itself: %d°F (%d°C) with the heater off" % (name, fahrenheit(temp), temp)
        return ""

    def told(self, i, window=90):
        last = self.history[-1][0]
        return max(h[i] for h in self.history if last - h[0] < window)

    def held(self, true, i, window):
        """Did every report of the last `window` seconds meet true(report, the highest target in the 90 s before it)? They must really cover that time."""
        last = self.history[-1][0]
        recent = [h for h in self.history if last - h[0] <= window]
        if len(recent) < 3 or recent[-1][0] - recent[0][0] < window * .75:
            return False
        return all(true(h, max(x[i] for x in self.history if h[0] - 90 <= x[0] <= h[0])) for h in recent)

    def climbing(self, i, window):
        last = self.history[-1][0]
        t = [h[i] for h in self.history if h[i] is not None and last - h[0] < window]
        return len(t) >= 3 and t[-1] - t[0] >= 3
