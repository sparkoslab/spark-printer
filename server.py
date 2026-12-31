#!/usr/bin/env python3
"""Spark Printer: watch and steer a Bambu Lab printer from your own computer, with the cloud switched off.

    python3 server.py            open http://localhost:8331 (a demo printer until you add config.json)
    python3 server.py --lan      also usable from other devices on your home network, with a key

It talks only to what config.json names, on your own network: the printer and, if you add them, a smart plug and a microphone."""
import ftplib
import ipaddress
import json
import re
import secrets
import sys
import threading
import time
from pathlib import Path

from spark_printer import ams_guard, bambu, camera, demo, files, fire_safety, smoke_ear, web

ROOT = Path(__file__).resolve().parent


class App:
    def __init__(self, link, cam, config=None, data=None):
        self.link, self.cam, self.config = link, cam, config
        self.plates, self.looking = {}, threading.Lock()
        fire, ams, demoing = (config or {}).get("fire") or {}, (config or {}).get("ams") or {}, config is None
        plug = demo.DemoPlug(link) if demoing else fire_safety.Plug(fire["plug"]) if "plug" in fire else None
        self.fire = fire_safety.FireWatch(plug, data / "fire.json" if data else None)
        self.ear = smoke_ear.Ear(fire["ear"], lambda _: self.fire.trip("Smoke alarm heard by the microphone")) if "ear" in fire else None
        self.guard = (ams_guard.Guard(True, True, self.fire.note, wait=8, settle=12) if demoing else
                      ams_guard.Guard(ams.get("auto_resume", False), ams.get("backup", False), self.fire.note))
        self.alarm_key, self.beat, self.tested = alarm_key(data) if fire else None, 0.0, 0.0

    # ---------------- fire watch and AMS guard ----------------
    def start(self):
        self.link.start()
        self.fire.pick_up()
        if self.ear:
            self.ear.start()
        for work, every in ((self.watch, 1), (self.fire.refresh, 10)):
            threading.Thread(target=self.forever, args=(work, every), daemon=True).start()

    @staticmethod
    def forever(work, every):
        while True:
            try:
                work()
            except Exception as e:                          # a bug in one round must not end the watch
                print("watch: %s: %s" % (type(e).__name__, e), file=sys.stderr, flush=True)
            time.sleep(every)

    def watch(self):
        """Once a second: look at what the printer says, and act on it."""
        state = self.link.snapshot() if self.link.connected else None
        if state:
            v = bambu.view(state)
            self.fire.check(v, self.link.told)
            if not self.fire.alarm:
                for name, value in self.guard.tick(state, v):
                    try:
                        self.link.command(name, value)
                    except bambu.PrinterError as e:
                        self.fire.note("The printer didn't take it: %s" % e, "bad")
        self.beat = time.time()

    def safety(self, _=None):
        state, ear, plug = self.link.snapshot(), self.ear, self.fire.plug
        return {"watching": time.time() - self.beat < 10, "online": self.link.connected, "alarm": self.fire.alarm, "events": self.fire.events,
                "plug": {**self.fire.plug_state, "auto": plug.auto} if plug else None,
                "ear": {"hearing": ear.hearing(), "error": ear.error} if ear else None, "detector": bool(self.alarm_key), "tested": self.tested,
                "ams": self.guard.view(bambu.view(state)) if state else None}

    def alarm(self, r):
        """A smoke detector calls this. It carries its own key, which can do nothing else."""
        who = re.sub(r"[^\w .,'-]", "", str(r.arg("from") or r.body.get("from") or ""))[:40].strip() or "smoke detector"
        if r.arg("test") or r.body.get("test"):
            self.tested = time.time()
            self.fire.note("Test call from: %s. The power stayed on." % who, "ok")
            return {"ok": True, "test": True}
        self.fire.trip("Smoke alarm: %s" % who)
        return {"ok": True}

    def alarm_allowed(self, key):
        return bool(self.alarm_key) and secrets.compare_digest(key.encode(), self.alarm_key.encode())

    def act(self, r):
        do = r.body.get("do")
        if do == "clear":
            self.fire.clear()
        elif do == "leave":
            self.guard.leave()
        elif do == "cut" and self.fire.plug:
            if not self.fire.cut(retry=0):
                raise web.Error(502, "Not cut: %s. Pull the plug by hand." % (self.fire.plug_state.get("error") or "still trying"))
        elif self.config is None and do == "smoke":         # through the real ear, with a made-up alarm sound
            smoke_ear.Detector(lambda _: self.fire.trip("Smoke alarm heard by the microphone")).feed(smoke_ear.alarm_sound())
        elif self.config is None and do in ("overheat", "jam", "begin"):
            getattr(self.link, do)()
            if do == "begin":
                self.fire.alarm = None
                self.fire.refresh()
        else:
            raise web.Error(400, "unknown command")
        return self.safety()

    def status(self, _=None):
        online = self.link.connected
        out = {"demo": self.config is None, "online": online, "error": self.link.error, "camera": self.cam is not None, "fast": demo.FAST if self.config is None else 1,
               "alarm": self.fire.alarm}
        state = self.link.snapshot()
        return {**out, **bambu.view(state)} if state else out

    def command(self, r):
        name, value = r.body.get("do"), r.body.get("value")
        if name == "resume" and self.fire.alarm:
            raise web.Error(409, "The fire alarm is on. Press All clear on the Safety page first.")
        try:
            self.link.command(name, value)
        except (ValueError, TypeError):
            raise web.Error(400, "unknown command") from None
        except bambu.PrinterError as e:
            raise web.Error(502, str(e)) from None
        return self.status()

    def picture(self, _):
        if not self.cam:
            raise web.Error(404, "no camera")
        try:
            return self.cam.next(self.cam.at if time.time() - self.cam.at > 3 else 0)[0], "image/jpeg"
        except bambu.PrinterError as e:
            raise web.Error(503, str(e)) from None

    def stream(self, r):
        """A picture after a picture, for as long as the page is open."""
        first = self.picture(r)[0]
        h = r.handler
        h.close_connection = True
        h.send_response(200)
        h.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        h.common()
        h.end_headers()
        at, jpeg = self.cam.at, first
        while True:
            h.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(jpeg) + jpeg + b"\r\n")
            try:
                jpeg, at = self.cam.next(at)
            except bambu.PrinterError:
                return

    def plate(self, _):
        if self.config is None:
            return (ROOT / "demo" / "plate.png").read_bytes(), "image/png"
        state = self.link.snapshot()
        key = bambu.view(state)["job_key"]
        with self.looking:                                 # one look per print; the answer is kept, also when there is no picture
            if key not in self.plates:
                try:
                    self.plates = {key: files.plate_picture(self.config, state)}
                except (OSError, EOFError, ftplib.Error):
                    raise web.Error(503, "couldn't read the print file right now") from None
        if not self.plates[key]:
            raise web.Error(404, "no picture in the print file")
        return self.plates[key], "image/png"

    def privacy(self, _):
        c = self.config
        return {"demo": c is None, "host": c["host"] if c else "192.168.1.50", "camera_port": 6000 if isinstance(self.cam, camera.Pictures) else 322}


def alarm_key(data):
    """The key a smoke detector calls with; made once and kept."""
    f = data / "alarm_key" if data else None
    if f and f.exists():
        return f.read_text().strip()
    key = secrets.token_urlsafe(18)
    if f:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.touch(0o600)
        f.write_text(key)
    return key


def at_home(host, what):
    """Everything this app talks to has to be on your own network."""
    if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9.-]+", host):
        raise SystemExit('config.json: %s is just an address, like 192.168.1.50' % what)
    try:
        if ipaddress.ip_address(host).is_global:
            raise SystemExit("config.json: %s is an internet address. %s has to be on your own network." % (host, what[0].upper() + what[1:]))
    except ValueError:
        pass


def check_safety(c):
    """The "fire" and "ams" parts. A typing mistake here must stop the start, not switch the protection off quietly."""
    for part, known in (("fire", {"plug", "ear"}), ("ams", {"auto_resume", "backup"})):
        got = c.get(part, {})
        if not isinstance(got, dict) or set(got) - known:
            raise SystemExit('config.json: "%s" can hold %s' % (part, " and ".join('"%s"' % k for k in sorted(known))))
    if not all(isinstance(v, bool) for v in c.get("ams", {}).values()):
        raise SystemExit('config.json: the "ams" switches are true or false')
    fire = c.get("fire", {})
    if "plug" in fire:
        plug = fire["plug"]
        if not isinstance(plug, dict) or set(plug) - {"type", "host", "auto_cut"} or plug.get("type") not in fire_safety.PLUGS or not isinstance(plug.get("auto_cut", True), bool):
            raise SystemExit('config.json: the plug needs "type" (%s) and "host", and may have "auto_cut": true or false' % ", ".join(fire_safety.PLUGS))
        at_home(plug.get("host"), "the plug")
    if "ear" in fire:
        ear = fire["ear"]
        if not isinstance(ear, str) or not re.match(r"mic(:.+)?$|rtsp://[^/\s]+", ear):
            raise SystemExit('config.json: "ear" is "mic", "mic:NAME" or an rtsp:// address')
        if ear.startswith("rtsp://"):
            at_home(re.sub(r":\d+$", "", ear[7:].split("/")[0].rpartition("@")[2]), "the ear")
        smoke_ear.source(ear)


def check_config(c):
    if not isinstance(c, dict):
        raise SystemExit("config.json should look like config.example.json")
    for k in ("host", "serial", "access_code"):
        if not isinstance(c.get(k), str) or not c[k]:
            raise SystemExit('config.json needs "%s" (in quotes)' % k)
    at_home(c["host"], "the printer")
    if not re.fullmatch(r"[A-Za-z0-9]+", c["serial"]) or not re.fullmatch(r"[A-Za-z0-9]+", c["access_code"]):
        raise SystemExit("config.json: the serial number and access code are only letters and digits")
    if c.get("camera", "auto") not in ("auto", "video", "pictures", "off"):
        raise SystemExit('config.json: "camera" is auto, video, pictures or off')
    check_safety(c)
    return c


def build(config=None, data=None):
    if config is None:
        link = demo.DemoPrinter()
        app = App(link, demo.DemoCamera(link, ROOT / "demo"))
    else:
        link = bambu.Link(check_config(config))
        app = App(link, camera.choose(config), config, data)
    site = web.App("Spark Printer", ROOT / "web")
    site.printer = app
    site.route("GET", "/api/status", app.status)
    site.route("GET", "/api/privacy", app.privacy)
    site.route("GET", "/api/camera.jpg", app.picture)
    site.route("GET", "/api/camera", app.stream)
    site.route("GET", "/api/plate.png", app.plate)
    site.route("POST", "/api/command", app.command)
    site.route("GET", "/api/safety", app.safety)
    site.route("POST", "/api/safety", app.act)
    site.keyed("/api/alarm", app.alarm, app.alarm_allowed)
    return site


def main():
    if sys.version_info < (3, 9):
        raise SystemExit("Spark Printer needs Python 3.9 or newer")
    p = web.add_arguments(web.argparse.ArgumentParser(description="Local-only control for Bambu Lab printers"), 8331)
    p.add_argument("--demo", action="store_true", help="show the demo printer even if you have a config.json")
    args = p.parse_args()
    f = ROOT / "config.json"
    try:
        config = json.loads(f.read_text()) if f.exists() and not args.demo else None
    except ValueError as e:
        raise SystemExit("config.json is not valid JSON: %s" % e) from None
    data = ROOT / "data"
    site = build(config, data)
    site.printer.start()
    if config is None:
        print("Showing the demo printer. Add config.json to use your own (see README).", flush=True)
    srv = web.start(site, args, data)
    if site.printer.alarm_key:
        print("Smoke detectors can report to:\n  http://%s:%d/api/alarm?key=%s&from=Hallway\n  (add &test=1 to try it without cutting the power)" % (web.lan_address(), srv.server_address[1], site.printer.alarm_key)
              if args.lan else "Start it with --lan if a smoke detector should report to it.", flush=True)
    web.serve(srv)


if __name__ == "__main__":
    main()
