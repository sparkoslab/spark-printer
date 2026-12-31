"""The demo printer: a made-up print that heats, runs, changes speed, pauses and finishes. It speaks the same report format as a
real printer, so the page and the reader behind it can't tell the difference. The chamber pictures are 3D renders."""
import copy
import math
import re
import threading
import time
from pathlib import Path

from .bambu import merge, command
from .camera import Camera

FAST = 10                               # the demo's clock: a 3 h 40 min print takes 22 minutes
MINUTES, LAYERS = 220, 412
PACE = {1: .6, 2: 1.0, 3: 1.24, 4: 1.55}


def tray(n, kind, name, color, left):
    return {"id": str(n), "tray_type": kind, "tray_sub_brands": name, "tray_info_idx": name, "nozzle_temp_max": "240", "tray_color": color + "FF", "remain": left, "tray_weight": "1000", "tag_uid": "DEMO00000000000%d" % (n + 1)}


START = {
    "gcode_state": "RUNNING", "subtask_name": "Twisted Planter", "gcode_file": "Twisted Planter.gcode.3mf", "task_id": "1", "total_layer_num": LAYERS, "layer_num": 0, "mc_percent": 0,
    "mc_remaining_time": MINUTES, "nozzle_temper": 220.0, "nozzle_target_temper": 220.0, "bed_temper": 55.0, "bed_target_temper": 55.0, "device": {"ctc": {"info": {"temp": 32}}},
    "spd_lvl": 2, "stg_cur": 0, "cooling_fan_speed": "15", "big_fan1_speed": "10", "big_fan2_speed": "6", "lights_report": [{"node": "chamber_light", "mode": "on"}], "nozzle_diameter": "0.4", "print_error": 0, "hms": [], "home_flag": 0,
    "ams": {"tray_now": "0", "tray_exist_bits": "f", "ams": [{"id": "0", "humidity": "4", "humidity_raw": "18", "temp": "24.5", "dry_time": 0, "tray": [
        tray(0, "PLA", "PLA Basic", "12A5A5", 64), tray(1, "PLA", "PLA Matte", "F2EFE6", 91), tray(2, "PETG", "PETG HF", "3F6FD9", 38), tray(3, "PLA", "PLA Basic", "12A5A5", 88)]}]},
}


class DemoPrinter:
    def __init__(self, done=.58):
        self.lock = threading.RLock()
        self.begin(done)

    def begin(self, done=.58):
        with self.lock:
            self.state, self.connected, self.error, self.fault = copy.deepcopy(START), True, "", False
            self.done, self.then, self.wait = done, time.time(), 0.0
            self.tick(self.then)

    @property
    def told(self):
        return self.then

    def power_off(self):
        with self.lock:
            self.tick()
            self.connected, self.error, self.fault = False, "the printer has no power", False

    def overheat(self):
        """A pretend fault: the nozzle's heater is stuck on."""
        self.fault = True

    def jam(self):
        """The real codes for "Failed to pull back the AMS A Slot 1 filament from the Toolhead"."""
        with self.lock:
            if self.state["gcode_state"] == "RUNNING":
                self.state.update(gcode_state="PAUSE", stg_cur=0, print_error=0x07008004, hms=[{"attr": 0x07007000, "code": 0x00020004}])

    def start(self):
        pass

    def close(self):
        pass

    def tick(self, now=None):
        """Move the pretend print along to `now`."""
        with self.lock:
            now = now or time.time()
            if not self.connected:
                return
            s, gone, self.then = self.state, max(0, now - self.then), now
            if s["gcode_state"] == "RUNNING":
                self.done += gone * FAST / 60 / MINUTES * PACE[s["spd_lvl"]]
                if self.done >= 1:
                    self.done = 1
                    s.update(gcode_state="FINISH", nozzle_target_temper=0, bed_target_temper=0)
                    self.wait = now + 25
            elif s["gcode_state"] == "FINISH" and now > self.wait:
                self.done = 0
                s.update(gcode_state="PREPARE", stg_cur=2, nozzle_target_temper=220.0, bed_target_temper=55.0)
                self.wait = now + 15
            elif s["gcode_state"] == "PREPARE" and now > self.wait:
                s.update(gcode_state="RUNNING", stg_cur=0)
            for k, off in (("nozzle", 0), ("bed", 2)):
                goal = s[k + "_target_temper"] or 30
                have = s[k + "_temper"] + (goal - s[k + "_temper"]) * min(1, gone / 6)
                s[k + "_temper"] = round(have + (.4 * math.sin(now / 3 + off) if abs(goal - have) < 2 else 0), 1)
            if self.fault:
                s["nozzle_temper"] = round(min(self.hot + gone * 14, 380), 1)
            self.hot = s["nozzle_temper"]
            s.update(layer_num=min(LAYERS, int(self.done * LAYERS)), mc_percent=int(self.done * 100), mc_remaining_time=math.ceil((1 - self.done) * MINUTES / PACE[s["spd_lvl"]]))

    def command(self, name, value=None):
        self.tick()
        m = command(name, value)                       # checked exactly like for a real printer
        with self.lock:
            s = self.state
            if name == "pause" and s["gcode_state"] == "RUNNING":
                s.update(gcode_state="PAUSE", stg_cur=16)
            elif name == "resume" and s["gcode_state"] == "PAUSE":
                s.update(gcode_state="RUNNING", stg_cur=0, print_error=0, hms=[])
            elif name == "backup":
                s["home_flag"] = s["home_flag"] | 1024 if value else s["home_flag"] & ~1024
            elif name == "speed":
                s["spd_lvl"] = value
            elif name == "light":
                merge(s, {"lights_report": [{"node": "chamber_light", "mode": m["system"]["led_mode"]}]})
            elif name in ("part", "aux", "chamber"):
                s[{"part": "cooling_fan_speed", "aux": "big_fan1_speed", "chamber": "big_fan2_speed"}[name]] = str(round(value * 15 / 100))

    def snapshot(self):
        self.tick()
        with self.lock:
            return copy.deepcopy(self.state)


class DemoPlug:
    """A smart plug that only exists here. Switching it off takes the demo printer's power away."""
    host, auto = "demo", True

    def __init__(self, printer):
        self.printer = printer

    def status(self):
        return {"on": self.printer.connected, "watts": 118 if self.printer.connected else 0}

    def cut(self):
        self.printer.power_off()


class DemoCamera(Camera):
    """Renders of the chamber: file number = 4 * height (0 to 39) + where the head is."""

    def __init__(self, printer, folder):
        super().__init__()
        self.printer, self.files = printer, {}
        for f in sorted(Path(folder).glob("chamber_*.jpg")):
            n = int(re.search(r"(\d+)", f.stem).group(1))
            self.files.setdefault(n // 4, {})[n % 4] = f

    def read(self):
        n = 0
        while True:
            s = self.printer.snapshot()
            height = min(self.files, key=lambda h: abs(h - self.printer.done * 39))
            poses = self.files[height]
            n += s["gcode_state"] == "RUNNING"
            yield poses[(0, 1, 2, 3, 2, 1)[n % 6] if len(poses) == 4 else min(poses)].read_bytes()
            time.sleep(.6)
