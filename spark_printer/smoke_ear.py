"""The smoke ear: listens to a microphone for a smoke alarm's own signal, on this computer. No sound is kept or sent.

Smoke alarms sold for US homes (UL 217) sound the "temporal three" pattern: three half-second beeps, a pause, again and again. This listens for that
pattern at about 3,100 Hz, where most alarms beep, and wants two full rounds (about 7 seconds) before it says anything. Speech, music, the
low-battery chirp and a carbon monoxide alarm's four quick beeps don't match. An alarm with the low 520 Hz sounder is NOT heard."""
import array
import cmath
import collections
import math
import re
import shutil
import subprocess
import sys
import threading
import time

RATE, N, HOP = 16000, 512, 256                          # a 32 ms look every 16 ms
STEP, HZ = HOP / RATE, RATE / N
LOW, HIGH = math.ceil(2600 / HZ), math.ceil(3900 / HZ)  # the band the beeps are in
MID = slice(math.ceil(300 / HZ), math.ceil(7000 / HZ))
BEEP, INSIDE, BETWEEN = (.30, .80), (.65, 1.25), (1.40, 2.80)    # seconds: a beep, start to start within a round, third beep to the next round
SAME_NOTE = 80                                          # Hz
RISE, CORE, BACK, GAP = 10.0, 15.0, 8, 4                # dB jump that starts a beep, dB below its peak that ends it; frames to look back, frames noise may blank
DEAF_S = 120

WINDOW = [.5 - .5 * math.cos(2 * math.pi * i / (N - 1)) for i in range(N)]
HALF = N // 2
ORDER = [int(format(i, "08b")[::-1], 2) for i in range(HALF)]
TURNS = [[cmath.exp(-2j * math.pi * k / size) for k in range(size // 2)] for size in (2 << s for s in range(8))]
LAST = [cmath.exp(-2j * math.pi * k / N) for k in range(HALF)]


def spectrum(x):
    """Power per frequency of 512 samples (a plain FFT, so there is nothing to install)."""
    a = [complex(x[2 * i] * WINDOW[2 * i], x[2 * i + 1] * WINDOW[2 * i + 1]) for i in ORDER]
    half = 1
    for turns in TURNS:
        for k, w in enumerate(turns):
            for i in range(k, HALF, 2 * half):
                t = w * a[i + half]
                a[i + half] = a[i] - t
                a[i] += t
        half *= 2
    out = []
    for k in range(HALF):
        p, q = a[k], a[-k].conjugate()
        z = (p + q) / 2 - .5j * LAST[k] * (p - q)
        out.append(z.real * z.real + z.imag * z.imag)
    return out


class Detector:
    """Feed it sound; it calls heard(info) after two full rounds of the pattern."""

    def __init__(self, heard):
        self.heard, self.rest = heard, array.array("h")
        self.t, self.floor, self.levels = 0.0, 1e-3, []
        self.hits, self.core, self.beeps = 0, None, []

    def feed(self, samples):
        self.rest.extend(samples)
        i = 0
        while i + N <= len(self.rest):
            self.look([s / 32768 for s in self.rest[i:i + N]])
            i += HOP
        del self.rest[:i]

    def look(self, x):
        s = spectrum(x)
        k = max(range(LOW, HIGH), key=s.__getitem__)
        peak = sum(s[max(k - 1, LOW):min(k + 2, HIGH)])
        mid = sorted(s[MID])
        ref = (mid[len(mid) // 2] + mid[(len(mid) - 1) // 2]) / 2 * 3 + 1e-12
        # a beep is one narrow note far above everything else; speech, music and noise are spread out
        beep = peak / ref > 60 and peak / (sum(s[3:]) + 1e-12) > .08 and peak > 12 * self.floor
        if not beep:
            self.floor = .995 * self.floor + .005 * max(peak, 1e-9)
        self.t += STEP
        level = 10 * math.log10(peak + 1e-15)
        self.follow(beep, level, k * HZ)
        self.levels = (self.levels + [level])[-BACK:]

    def follow(self, beep, level, note):
        """A beep starts with a jump in level and lasts while it stays near its peak. The echo of a room only fades, so it can't blur the timing."""
        c = self.core
        if c is None:
            self.hits = self.hits + 1 if beep else 0
            if self.hits >= 2 and level - min(self.levels[:-1] or [-150.0]) >= RISE:
                self.core = {"start": self.t - 2 * STEP, "max": max(level, self.levels[-1]), "notes": [note], "miss": 0}
            return
        if beep and level >= c["max"] - CORE:
            c.update(max=max(c["max"], level), miss=0)
            c["notes"].append(note)
            return
        c["miss"] += 1
        if c["miss"] <= GAP:
            return
        self.core, self.hits = None, 0
        length = self.t - c["miss"] * STEP - c["start"]
        if length < .1:
            return                                          # a click
        good = BEEP[0] <= length <= BEEP[1]
        self.beeps = (self.beeps + [(c["start"], sorted(c["notes"])[len(c["notes"]) // 2] if good else None)])[-6:]
        starts, notes = zip(*self.beeps)
        if len(notes) == 6 and None not in notes and max(notes) - min(notes) <= SAME_NOTE:
            gaps = [b - a for a, b in zip(starts, starts[1:])]
            if all(lo <= g <= hi for g, (lo, hi) in zip(gaps, (INSIDE, INSIDE, BETWEEN, INSIDE, INSIDE))):
                self.beeps = []                             # the next two rounds count again
                self.heard({"hz": round(sum(notes) / 6), "at": round(self.t, 1)})


def alarm_sound(rounds=2, hz=3100, on=.5, off=.5, pause=1.5, loud=.5):
    """The pattern itself, for the tests and the demo."""
    out = array.array("h")
    for _ in range(rounds):
        for beep in range(3):
            out.extend(int(32767 * loud * math.sin(2 * math.pi * hz * i / RATE)) for i in range(int(RATE * on)))
            out.extend([0] * int(RATE * (off if beep < 2 else pause)))
    return out


def source(name, system=sys.platform):
    """config.json's "ear" as ffmpeg input: "mic", "mic:NAME", or the rtsp:// address of a camera or microphone at home."""
    if name.startswith("rtsp://"):
        return ["-rtsp_transport", "tcp", "-i", name]
    mic = name.partition(":")[2]
    if system == "darwin":
        return ["-f", "avfoundation", "-i", ":" + (mic or "default")]
    if system.startswith("win"):
        if not mic:
            raise SystemExit('config.json: on Windows "ear" needs the microphone\'s name, like "mic:Microphone (USB Audio)"')
        return ["-f", "dshow", "-i", "audio=" + mic]
    return ["-f", "alsa", "-i", mic or "default"]


class Ear:
    def __init__(self, name, heard):
        self.input, self.error = source(name), ""
        self.detector = Detector(heard)
        self.sound = 0.0                                    # when real sound last came in
        self.bytes = 0.0

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()
        threading.Thread(target=self.unstick, daemon=True).start()

    def hearing(self):
        return time.time() - self.sound < DEAF_S

    def run(self):
        wait = 2
        while True:
            t = time.time()
            try:
                self.listen()
            except Exception as e:                          # whatever goes wrong, it must go on listening
                self.error = str(e) if isinstance(e, OSError) else "%s: %s" % (type(e).__name__, e)
            wait = 2 if time.time() - t > 60 else min(wait * 2, 60)
            time.sleep(wait)

    def listen(self):
        if not shutil.which("ffmpeg"):
            raise OSError("ffmpeg is not installed")
        cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", *self.input, "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
            self.process, self.bytes = p, time.time()
            tail = collections.deque(maxlen=3)
            threading.Thread(target=tail.extend, args=(p.stderr,), daemon=True).start()
            left = b""
            try:
                while True:
                    data = p.stdout.read1(16384)
                    if not data:
                        break
                    self.bytes = time.time()
                    data = left + data
                    cut = len(data) & ~1
                    samples, left = array.array("h", data[:cut]), data[cut:]
                    if sys.byteorder == "big":
                        samples.byteswap()
                    if any(abs(s) > 1 for s in samples):    # pure silence is a muted or blocked microphone, not a quiet room
                        self.sound, self.error = time.time(), ""
                    self.detector.feed(samples)
            finally:
                p.kill()
            words = re.sub(r"rtsp://\S+", "the camera", b" ".join(tail).decode(errors="replace")).strip()
        raise OSError("the microphone stopped" + (": " + words[-160:] if words else ""))

    def unstick(self):
        """A stream that hangs without ending is ended here, so run() opens it again."""
        while True:
            time.sleep(10)
            p = getattr(self, "process", None)
            if p and p.poll() is None and time.time() - self.bytes > 30:
                p.kill()
