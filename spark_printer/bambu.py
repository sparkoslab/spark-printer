"""The printer's own local connection: MQTT over TLS on port 8883. Status comes in, a short list of commands goes out.

This opens one connection, to the address in config.json, and nothing else. The printer signs its own certificate, so it can't be
checked against a public list; keep the printer on a network you trust."""
import json
import re
import socket
import ssl
import struct
import sys
import threading
import time

SPEEDS = {1: "Silent", 2: "Standard", 3: "Sport", 4: "Ludicrous"}
FANS = {"part": 1, "aux": 2, "chamber": 3}
STAGES = {1: "Leveling the bed", 2: "Heating the bed", 3: "Checking vibration", 4: "Changing filament", 5: "Paused by the file", 6: "Paused: filament ran out", 7: "Heating the nozzle",
          8: "Calibrating extrusion", 9: "Scanning the bed", 10: "Checking the first layer", 11: "Checking the plate", 12: "Calibrating the lidar", 13: "Homing", 14: "Cleaning the nozzle",
          15: "Checking the nozzle temperature", 16: "Paused", 17: "Paused: front cover fell off", 18: "Calibrating the lidar", 19: "Calibrating flow", 20: "Paused: nozzle temperature problem",
          21: "Paused: bed temperature problem", 22: "Unloading filament", 23: "Paused: skipped step", 24: "Loading filament", 25: "Calibrating motor noise", 26: "Paused: AMS lost",
          27: "Paused: fan too slow", 28: "Paused: chamber temperature problem", 29: "Cooling the chamber", 32: "Paused: filament around the nozzle", 33: "Paused: cutter problem",
          34: "Paused: first layer problem", 35: "Paused: nozzle clog"}


class PrinterError(Exception):
    pass


def tls():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def merge(dst, src):
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            merge(dst[k], v)
        else:
            dst[k] = v
    return dst


# ---------------- commands ----------------
def command(name, value=None):
    """The only things this app can tell the printer to do. A person's words in, the printer's message out."""
    if name in ("pause", "resume"):
        return {"print": {"command": name}}
    if name == "speed" and value in SPEEDS:
        return {"print": {"command": "print_speed", "param": str(value)}}
    if name == "backup" and isinstance(value, bool):
        return {"print": {"command": "print_option", "auto_switch_filament": value}}
    if name == "light" and isinstance(value, bool):
        return {"system": {"command": "ledctrl", "led_node": "chamber_light", "led_mode": "on" if value else "off", "led_on_time": 500, "led_off_time": 500, "loop_times": 0, "interval_time": 0}}
    if name in FANS and isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 100:
        return {"print": {"command": "gcode_line", "param": "M106 P%d S%d\n" % (FANS[name], round(value * 2.55))}}
    raise ValueError("unknown command")


# ---------------- MQTT, just the parts the printer uses ----------------
def text(s):
    b = s.encode()
    return struct.pack(">H", len(b)) + b


def packet(kind, body):
    n, size = len(body), b""
    while True:
        n, d = n >> 7, n & 127
        size += bytes([d | 0x80 if n else d])
        if not n:
            return bytes([kind]) + size + body


def split(buf):
    """(kind, body, rest) of the first whole packet, or None while it is still arriving."""
    size = shift = 0
    for i in range(1, min(len(buf), 5)):
        size |= (buf[i] & 127) << shift
        shift += 7
        if not buf[i] & 0x80:
            end = i + 1 + size
            return (buf[0], bytes(buf[i + 1:end]), buf[end:]) if len(buf) >= end else None
    if len(buf) >= 5:
        raise PrinterError("the printer sent something that isn't MQTT")
    return None


class Link:
    def __init__(self, config, port=8883):
        self.host, self.port, self.serial, self.code = config["host"], port, config["serial"], config["access_code"]
        self.state, self.lock = {}, threading.RLock()
        self.sock, self.connected, self.error, self.heard = None, False, "", 0.0
        self.told = 0.0                                                     # when the printer last reported its state
        self.seq, self.replies, self.answered = int(time.time()) % 100000, {}, threading.Condition()
        self.closing = threading.Event()

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()

    def close(self):
        self.closing.set()

    def run(self):
        while not self.closing.is_set():
            try:
                self.talk()
            except (OSError, PrinterError) as e:
                self.error = str(e) if isinstance(e, PrinterError) else "can't reach the printer at %s (%s)" % (self.host, e)
            except Exception as e:
                self.error = "%s: %s" % (type(e).__name__, e)
                print("printer link:", self.error, file=sys.stderr, flush=True)
            self.connected = False
            self.closing.wait(5)

    def talk(self):
        with tls().wrap_socket(socket.create_connection((self.host, self.port), timeout=10)) as s:
            flags = text("MQTT") + bytes([4, 0xC2]) + struct.pack(">H", 30)
            s.sendall(packet(0x10, flags + text("spark-printer-%d" % (time.time_ns() % 1000000)) + text("bblp") + text(self.code)))
            self.sock, buf, asked = s, b"", time.time()
            self.heard = time.time()
            while not self.closing.is_set():
                got = split(buf)
                if got:
                    kind, body, buf = got
                    self.heard = time.time()
                    self.take(kind >> 4, body)
                    continue
                if time.time() - asked > 15:
                    asked = time.time()
                    self.send(packet(0xC0, b""))
                if time.time() - self.heard > 45:
                    raise PrinterError("the printer stopped answering")
                s.settimeout(1)
                try:
                    data = s.recv(65536)
                except (TimeoutError, socket.timeout):
                    continue
                if not data:
                    raise PrinterError("the printer closed the connection" if self.connected else "the printer closed the connection before the login was done")
                buf += data

    def take(self, kind, body):
        if kind == 2:                                                       # answer to our login
            if len(body) < 2 or body[1]:
                raise PrinterError("the printer refused the access code")
            self.connected, self.error = True, ""
            self.send(packet(0x82, b"\0\1" + text("device/%s/report" % self.serial) + b"\0"))
            self.publish({"pushing": {"command": "pushall", "version": 1, "push_target": 1}})      # once: the full picture. After that it only sends changes.
        elif kind == 3:
            n = struct.unpack(">H", body[:2])[0]
            try:
                message = json.loads(body[2 + n:])
            except ValueError:
                return
            if isinstance(message, dict):
                self.report(message)

    def report(self, message):
        p = message.get("print")
        if isinstance(p, dict) and p.get("command") == "push_status":
            with self.lock:
                merge(self.state, p)
                self.told = time.time()
            return
        for v in message.values():
            if isinstance(v, dict) and "sequence_id" in v:
                with self.answered:
                    self.replies[str(v["sequence_id"])] = v
                    while len(self.replies) > 50:
                        self.replies.pop(next(iter(self.replies)))
                    self.answered.notify_all()

    def send(self, data):
        with self.lock:
            self.sock.sendall(data)

    def publish(self, message):
        if not self.connected:
            raise PrinterError("the printer is not connected")
        with self.lock:
            self.seq += 1
            seq = str(self.seq)
        body = {k: {"sequence_id": seq, **v} for k, v in message.items()}
        self.send(packet(0x30, text("device/%s/request" % self.serial) + json.dumps(body).encode()))
        return seq

    def command(self, name, value=None, wait=4):
        try:
            seq = self.publish(command(name, value))
        except OSError as e:
            raise PrinterError("the connection broke: %s" % e) from None
        with self.answered:
            self.answered.wait_for(lambda: seq in self.replies, wait)
            r = self.replies.pop(seq, None)
        if r and str(r.get("result", "success")).lower() not in ("success", ""):
            raise PrinterError("The printer said no (%s). Newer firmware only takes commands with Developer Mode on: see Keep it private." % (r.get("reason") or r.get("err_code") or r["result"]))

    def snapshot(self):
        with self.lock:
            return json.loads(json.dumps(self.state))


# ---------------- the printer's report, in words a page can show ----------------
def number(v, digits=0):
    try:
        return round(float(v), digits) if digits else round(float(v))
    except (TypeError, ValueError):
        return None


def whole(v, base=10):
    try:
        return int(str(v), base)
    except (TypeError, ValueError):
        return 0


def color(c):
    return "#" + c[:6].lower() if re.fullmatch(r"[0-9A-Fa-f]{6,8}", c or "") else None


def active_slot(st):
    """Which spool feeds the nozzle: AMS number * 4 + slot, or None. Newer printers say it per extruder, older ones in tray_now."""
    info = ((st.get("device") or {}).get("extruder") or {}).get("info") or []
    if info and isinstance(info[0], dict) and "snow" in info[0]:
        unit, slot = divmod(whole(info[0]["snow"]), 256)
        return unit * 4 + slot if unit < 4 and slot < 4 else None
    n = whole((st.get("ams") or {}).get("tray_now", 255))
    return n if 0 <= n < 16 else None


def spools(st):
    out, ams, now = [], st.get("ams") or {}, active_slot(st)
    there = whole(ams.get("tray_exist_bits") or 0, 16)
    for u in ams.get("ams") or []:
        unit, slots = whole(u.get("id")), []
        for t in u.get("tray") or []:
            n = unit * 4 + whole(t.get("id"))
            known, chip = bool(t.get("tray_type")), bool((t.get("tag_uid") or "").strip("0"))
            left, weight = whole(t.get("remain", -1)), whole(t.get("tray_weight"))
            slots.append({"name": "ABCD"[unit % 4] + str(whole(t.get("id")) + 1), "loaded": known or bool(there >> n & 1), "type": t.get("tray_type") or "",
                          "label": t.get("tray_sub_brands") or t.get("tray_type") or "", "filament": t.get("tray_info_idx") or "", "max_temp": whole(t.get("nozzle_temp_max")) or None, "color": color(t.get("tray_color")) if known else None,
                          "left": left if chip and 0 <= left <= 100 else None, "grams": round(weight * left / 100) if chip and weight and left >= 0 else None, "active": n == now})
        level, pct = whole(u.get("humidity")), number(u.get("humidity_raw"))
        out.append({"name": "AMS " + "ABCD"[unit % 4], "slots": slots, "temp": number(u.get("temp"), 1), "humidity": pct if pct else None,
                    "air": "" if not level else "dry" if level >= 4 else "okay" if level == 3 else "damp", "drying": whole(u.get("dry_time"))})
    return out


def error_code(n):
    n = whole(n)
    return "%04X-%04X" % (n >> 16, n & 0xFFFF) if n else ""


def view(st):
    lights = {x.get("node"): x.get("mode") for x in st.get("lights_report") or [] if isinstance(x, dict)}
    fan = lambda k: round(whole(st[k]) / 15 * 100) if st.get(k) not in (None, "") else None              # noqa: E731  (the printer counts in 15 steps)
    room = ((st.get("device") or {}).get("ctc") or {}).get("info", {}).get("temp")
    room = room if room is not None else (st.get("info") or {}).get("temp", st.get("chamber_temper"))
    state = {"RUNNING": "printing", "PAUSE": "paused", "PREPARE": "preparing", "SLICING": "preparing", "FINISH": "finished", "FAILED": "failed", "IDLE": "idle"}.get(st.get("gcode_state"), "unknown")
    stage = whole(st.get("stg_cur"))
    busy = state in ("printing", "paused", "preparing")
    return {"state": state, "stage": STAGES.get(stage, "") if busy else "", "job": st.get("subtask_name") or re.sub(r"\.(gcode|3mf)+$", "", (st.get("gcode_file") or "").rsplit("/", 1)[-1]),
            "percent": whole(st.get("mc_percent")), "minutes": whole(st.get("mc_remaining_time")) if busy else None, "layer": whole(st.get("layer_num")), "layers": whole(st.get("total_layer_num")),
            "temps": {"nozzle": [number(st.get("nozzle_temper")), number(st.get("nozzle_target_temper"))], "bed": [number(st.get("bed_temper")), number(st.get("bed_target_temper"))],
                      "chamber": [whole(room) & 0xFFFF if number(room) and number(room) > 5 else None, None]},           # printers without a chamber sensor report 5
            "speed": whole(st.get("spd_lvl")), "light": lights.get("chamber_light") == "on" if "chamber_light" in lights else None,
            "fans": {"part": fan("cooling_fan_speed"), "aux": fan("big_fan1_speed"), "chamber": fan("big_fan2_speed")}, "ams": spools(st),
            "backup_on": bool(whole(st["home_flag"]) >> 10 & 1) if "home_flag" in st else None, "nozzle_size": str(st.get("nozzle_diameter") or ""), "problem": error_code(st.get("print_error")),
            "job_key": "%s|%s|%s" % (st.get("task_id"), st.get("subtask_name"), st.get("gcode_file"))}
