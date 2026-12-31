"""The smoke ear, on sounds made right here."""
import array
import math
import random
import shutil
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from spark_printer import smoke_ear as ear


def heard(sound):
    out = []
    ear.Detector(out.append).feed(sound)
    return out


def tone(hz, secs, loud=.5):
    return array.array("h", (int(32767 * loud * math.sin(2 * math.pi * hz * i / ear.RATE)) for i in range(int(ear.RATE * secs))))


def quiet(secs):
    return array.array("h", bytes(2 * int(ear.RATE * secs)))


def add(a, noise):
    r = random.Random(1)
    return array.array("h", (max(-32768, min(32767, round(x + r.gauss(0, noise * 32767)))) for x in a))


class Ear(unittest.TestCase):
    def test_fft(self):
        r = random.Random(7)
        x = [r.uniform(-1, 1) for _ in range(ear.N)]
        got = ear.spectrum(x)
        for k in (0, 1, 7, 100, 255):
            z = sum(v * w * complex(math.cos(2 * math.pi * k * i / ear.N), -math.sin(2 * math.pi * k * i / ear.N)) for i, (v, w) in enumerate(zip(x, ear.WINDOW)))
            self.assertAlmostEqual(got[k], abs(z) ** 2, 6)

    def test_alarm(self):
        for name, sound in {"clean": ear.alarm_sound(), "3300 Hz": ear.alarm_sound(hz=3300), "slow": ear.alarm_sound(on=.6, off=.6, pause=1.8), "noisy room": add(ear.alarm_sound(loud=.1), .02)}.items():
            self.assertEqual(len(heard(sound)), 1, name)
        self.assertEqual(len(heard(ear.alarm_sound(rounds=6))), 3)          # it goes on, so it is reported again

    def test_everything_else(self):
        co = array.array("h")
        for _ in range(3):
            for _ in range(4):
                co += tone(3100, .1) + quiet(.1)
            co += quiet(5)
        for name, sound in {"one round": ear.alarm_sound(rounds=1), "a long tone": tone(3100, 8), "carbon monoxide": co, "low battery": (tone(3100, .05) + quiet(4)) * 3, "short beeps": ear.alarm_sound(3, on=.2, off=.2),
                            "steady beeps": ear.alarm_sound(4, pause=.5), "long beeps": ear.alarm_sound(3, on=.95, off=.25, pause=1.1),
                            "too low": ear.alarm_sound(hz=1000), "noise": add(quiet(8), .2), "silence": quiet(8)}.items():
            self.assertEqual(heard(sound), [], name)

    def test_pieces(self):
        """Sound arrives in chunks of any size; the answer is the same."""
        out, sound, i, r = [], ear.alarm_sound(), 0, random.Random(3)
        d = ear.Detector(out.append)
        while i < len(sound):
            n = r.randrange(1, 5000)
            d.feed(sound[i:i + n])
            i += n
        self.assertEqual(out, heard(sound))

    def test_fast_enough(self):
        t = time.process_time()
        heard(ear.alarm_sound(4))
        self.assertLess(time.process_time() - t, 16 * .5)                   # 16 s of sound; it needs a fraction of that

    def test_inputs(self):
        self.assertEqual(ear.source("mic", "darwin"), ["-f", "avfoundation", "-i", ":default"])
        self.assertEqual(ear.source("mic:USB Audio", "win32"), ["-f", "dshow", "-i", "audio=USB Audio"])
        self.assertEqual(ear.source("mic", "linux"), ["-f", "alsa", "-i", "default"])
        with self.assertRaises(SystemExit):
            ear.source("mic", "win32")

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not installed")
    def test_through_ffmpeg(self):
        with tempfile.TemporaryDirectory() as d:
            f = str(Path(d) / "alarm.wav")
            with wave.open(f, "wb") as w:
                w.setparams((1, 2, ear.RATE, 0, "NONE", ""))
                w.writeframes(ear.alarm_sound().tobytes())
            out = []
            e = ear.Ear("mic:x", out.append)
            e.input = ["-i", f]
            with self.assertRaisesRegex(OSError, "stopped"):
                e.listen()
            self.assertEqual(len(out), 1)
            self.assertTrue(e.hearing())
            e.input = ["-i", f + ".missing"]
            with self.assertRaisesRegex(OSError, "No such file"):
                e.listen()


if __name__ == "__main__":
    unittest.main()
