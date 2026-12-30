#!/usr/bin/env python3
"""Spark Printer: watch and steer a Bambu Lab printer from your own computer, with the cloud switched off.

    python3 server.py            open http://localhost:8331 (a demo printer until you add config.json)
    python3 server.py --lan      also usable from other devices on your home network, with a key

It talks to one thing: the printer named in config.json, on your own network."""
import ftplib
import ipaddress
import json
import re
import sys
import threading
import time
from pathlib import Path

from spark_printer import bambu, camera, demo, files, web

ROOT = Path(__file__).resolve().parent


class App:
    def __init__(self, link, cam, config=None):
        self.link, self.cam, self.config = link, cam, config
        self.plates, self.looking = {}, threading.Lock()

    def status(self, _=None):
        online = self.link.connected
        out = {"demo": self.config is None, "online": online, "error": self.link.error, "camera": self.cam is not None, "fast": demo.FAST if self.config is None else 1}
        state = self.link.snapshot()
        return {**out, **bambu.view(state)} if state else out

    def command(self, r):
        name, value = r.body.get("do"), r.body.get("value")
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


def check_config(c):
    if not isinstance(c, dict):
        raise SystemExit("config.json should look like config.example.json")
    for k in ("host", "serial", "access_code"):
        if not isinstance(c.get(k), str) or not c[k]:
            raise SystemExit('config.json needs "%s" (in quotes)' % k)
    if not re.fullmatch(r"[A-Za-z0-9.-]+", c["host"]):
        raise SystemExit('config.json: "host" is just the printer\'s address, like 192.168.1.50')
    if not re.fullmatch(r"[A-Za-z0-9]+", c["serial"]) or not re.fullmatch(r"[A-Za-z0-9]+", c["access_code"]):
        raise SystemExit("config.json: the serial number and access code are only letters and digits")
    if c.get("camera", "auto") not in ("auto", "video", "pictures", "off"):
        raise SystemExit('config.json: "camera" is auto, video, pictures or off')
    try:
        if ipaddress.ip_address(c["host"]).is_global:
            raise SystemExit("config.json: %s is an internet address. The printer has to be on your own network." % c["host"])
    except ValueError:
        pass
    return c


def build(config=None):
    if config is None:
        link = demo.DemoPrinter()
        app = App(link, demo.DemoCamera(link, ROOT / "demo"))
    else:
        link = bambu.Link(check_config(config))
        app = App(link, camera.choose(config), config)
    site = web.App("Spark Printer", ROOT / "web")
    site.printer = app
    site.route("GET", "/api/status", app.status)
    site.route("GET", "/api/privacy", app.privacy)
    site.route("GET", "/api/camera.jpg", app.picture)
    site.route("GET", "/api/camera", app.stream)
    site.route("GET", "/api/plate.png", app.plate)
    site.route("POST", "/api/command", app.command)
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
    site = build(config)
    site.printer.link.start()
    if config is None:
        print("Showing the demo printer. Add config.json to use your own (see README).", flush=True)
    web.serve(web.start(site, args, ROOT / "data"))


if __name__ == "__main__":
    main()
