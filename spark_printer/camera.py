"""The printer's own camera, read straight from the printer and passed on to the page as a moving JPEG. Nothing is saved.

Two kinds: X1, P2S and H2 printers send video (RTSPS, port 322; ffmpeg turns it into pictures), P1 and A1 printers send pictures
(port 6000). One reader feeds every open page, and it stops when nobody is watching."""
import shutil
import socket
import struct
import subprocess
import threading
import time

from .bambu import PrinterError, tls


class Camera:
    """read() yields JPEG pictures; everything else is shared."""

    def __init__(self):
        self.frame, self.at, self.error, self.until, self.on = None, 0.0, "", 0.0, False
        self.cv = threading.Condition()

    def read(self):
        raise NotImplementedError

    def watching(self):
        return time.time() < self.until

    def next(self, after, wait=12):
        """The first picture newer than `after`, as (jpeg, time)."""
        with self.cv:
            self.until = time.time() + 20
            if not self.on:
                self.on = True
                threading.Thread(target=self.work, daemon=True).start()
            if self.cv.wait_for(lambda: self.at > after, wait):
                return self.frame, self.at
        raise PrinterError(self.error or "no picture yet")

    def work(self):
        while True:
            try:
                for jpeg in self.read():
                    with self.cv:
                        self.frame, self.at, self.error = jpeg, time.time(), ""
                        self.cv.notify_all()
                    if not self.watching():
                        break
            except (OSError, PrinterError) as e:
                self.error = "camera: %s" % e
            with self.cv:
                if not self.watching():
                    self.on = False
                    return
            time.sleep(2)


class Pictures(Camera):
    def __init__(self, config, port=6000):
        super().__init__()
        self.host, self.port, self.code = config["host"], port, config["access_code"]

    def read(self):
        with tls().wrap_socket(socket.create_connection((self.host, self.port), timeout=10)) as s:
            s.sendall(struct.pack("<IIII", 0x40, 0x3000, 0, 0) + b"bblp".ljust(32, b"\0") + self.code.encode().ljust(32, b"\0"))
            while True:
                size = struct.unpack("<I", self.exactly(s, 16)[:4])[0]
                if not 0 < size < 10_000_000:
                    raise PrinterError("not a picture; is the access code right?")
                jpeg = self.exactly(s, size)
                if jpeg[:2] == b"\xff\xd8":
                    yield jpeg

    @staticmethod
    def exactly(s, n):
        out = b""
        while len(out) < n:
            part = s.recv(n - len(out))
            if not part:
                raise PrinterError("the printer closed the camera connection")
            out += part
        return out


class Video(Camera):
    def __init__(self, config, url=None):
        super().__init__()
        self.url = url or "rtsps://bblp:%s@%s:322/streaming/live/1" % (config["access_code"], config["host"])
        self.secret = config["access_code"]

    def read(self):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise PrinterError("this printer's camera needs ffmpeg installed on this computer")
        safe = ["-rtsp_transport", "tcp", "-timeout", "8000000"] if self.url.startswith("rtsp") else []
        p = subprocess.Popen([ffmpeg, "-nostdin", "-loglevel", "error", *safe, "-i", self.url, "-an", "-vf", "fps=8,scale=1280:-2", "-q:v", "6", "-f", "image2pipe", "-c:v", "mjpeg", "-"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            buf = b""
            while True:
                part = p.stdout.read1(65536)
                if not part:
                    why = p.stderr.read().decode(errors="replace").strip().splitlines()
                    raise PrinterError((why[-1] if why else "the video stopped").replace(self.secret, "****")[:200])
                buf += part
                while (end := buf.find(b"\xff\xd9")) >= 0:
                    start = buf.find(b"\xff\xd8")
                    if 0 <= start < end:
                        yield buf[start:end + 2]
                    buf = buf[end + 2:]
        finally:
            p.kill()
            p.wait()
            p.stdout.close()
            p.stderr.close()


def choose(config):
    """By the serial number's first letters, unless config.json says which. None = no camera."""
    kind = config.get("camera", "auto")
    if kind == "auto":
        kind = "pictures" if config["serial"][:3].upper() in ("01S", "01P", "030", "039") else "video"          # P1P, P1S, A1 mini, A1
    return {"pictures": Pictures, "video": Video}[kind](config) if kind != "off" else None
