"""The real connections (status, camera, files) against a pretend printer on this computer, with real TLS."""
import io
import json
import shutil
import socket
import socketserver
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from spark_printer import bambu, camera, demo, files

CONFIG = {"host": "127.0.0.1", "serial": "01S00A000000000", "access_code": "12345678"}
PNG = b"\x89PNG\r\n\x1a\nplate"
JPEG = b"\xff\xd8 a picture \xff\xd9"


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def handle_error(self, *a):
        pass


class Mqtt(socketserver.BaseRequestHandler):
    def say(self, message):
        body = bambu.text("device/%s/report" % CONFIG["serial"]) + json.dumps(message).encode()
        data = bambu.packet(0x30, body)
        self.request.sendall(data[:7])                          # in two pieces, like a real network
        time.sleep(.01)
        self.request.sendall(data[7:])

    def handle(self):
        buf, s = b"", self.server
        while True:
            got = bambu.split(buf)
            if not got:
                part = self.request.recv(65536)
                if not part:
                    return
                buf += part
                continue
            kind, body, buf = got
            if kind == 0x10:
                ok = body.endswith(bambu.text("bblp") + bambu.text(CONFIG["access_code"]))
                self.request.sendall(bytes([0x20, 2, 0, 0 if ok else 5]))
            elif kind == 0x82:
                s.topic = body[4:-1].decode()
                self.request.sendall(b"\x90\x03\0\x01\0")
            elif kind == 0xC0:
                self.request.sendall(b"\xd0\0")
            elif kind == 0x30:
                n = struct.unpack(">H", body[:2])[0]
                message = json.loads(body[2 + n:])
                s.got.append(message)
                part, inner = next(iter(message.items()))
                if inner["command"] == "pushall":
                    self.say({"print": {"command": "push_status", **demo.DemoPrinter(.5).snapshot()}})
                    self.say({"print": {"command": "push_status", "nozzle_temper": 199.6}})
                else:
                    self.say({part: {**inner, "result": s.answer, "reason": "mqtt message verify failed" if s.answer != "success" else ""}})


class Jpegs(socketserver.BaseRequestHandler):
    def handle(self):
        hello = camera.Pictures.exactly(self.request, 80)
        if hello[16:20] == b"bblp" and hello[48:56] == CONFIG["access_code"].encode():
            while True:
                self.request.sendall(struct.pack("<IIII", len(JPEG), 0, 1, 0) + JPEG)
                time.sleep(.02)


class Ftp(socketserver.StreamRequestHandler):
    def handle(self):
        say = lambda t: self.wfile.write((t + "\r\n").encode())            # noqa: E731
        say("220 hi")
        for line in self.rfile:
            word, _, arg = line.decode().strip().partition(" ")
            self.server.log.append((word, arg) if word != "PASS" else ("PASS", ""))
            if word == "PASV":
                door = socket.create_server(("127.0.0.1", 0))
                a, b = divmod(door.getsockname()[1], 256)
                say("227 ok (127,0,0,1,%d,%d)" % (a, b))
            elif word == "RETR":
                if arg not in self.server.files:
                    door.close()
                    say("550 not here")
                    continue
                say("150 here it comes")
                line_in = self.server.tls.wrap_socket(door.accept()[0], server_side=True)
                self.server.log.append(("reused", line_in.session_reused))
                line_in.sendall(self.server.files[arg])
                line_in.close()
                door.close()
                say("226 done")
            else:
                say({"USER": "331 ?", "PASS": "230 in", "QUIT": "221 bye"}.get(word, "200 ok"))


@unittest.skipUnless(shutil.which("openssl"), "needs openssl to make a test certificate")
class Pretend(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        pem = str(Path(cls.dir.name) / "cert.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=printer", "-keyout", pem + ".key", "-out", pem], check=True, capture_output=True)
        cls.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        cls.tls.maximum_version = ssl.TLSVersion.TLSv1_2                    # what the printers speak
        cls.tls.load_cert_chain(pem, pem + ".key")

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def serve(self, handler):
        srv = Server(("127.0.0.1", 0), handler)
        srv.tls, srv.got, srv.log, srv.answer, srv.files = self.tls, [], [], "success", {}
        srv.socket = self.tls.wrap_socket(srv.socket, server_side=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv, srv.server_address[1]

    def until(self, test, secs=8):
        end = time.time() + secs
        while not test():
            self.assertLess(time.time(), end, "waited too long")
            time.sleep(.02)

    def link(self, port, **kw):
        link = bambu.Link({**CONFIG, **kw}, port)
        self.addCleanup(link.close)
        link.start()
        return link

    def test_status_and_buttons(self):
        srv, port = self.serve(Mqtt)
        link = self.link(port)
        self.until(lambda: link.snapshot().get("nozzle_temper") == 199.6)
        v = bambu.view(link.snapshot())
        self.assertEqual((v["state"], v["layers"], v["temps"]["nozzle"][0]), ("printing", 412, 200))
        self.assertEqual(srv.topic, "device/01S00A000000000/report")
        link.command("speed", 1)
        self.assertEqual(srv.got[-1]["print"]["param"], "1")
        srv.answer = "failed"
        with self.assertRaisesRegex(bambu.PrinterError, "Developer Mode"):
            link.command("pause")
        self.assertEqual([next(iter(m.values()))["command"] for m in srv.got], ["pushall", "print_speed", "pause"], "nothing is sent that nobody asked for")

    def test_wrong_code_and_nobody_home(self):
        _, port = self.serve(Mqtt)
        link = self.link(port, access_code="00000000")
        self.until(lambda: "refused the access code" in link.error)
        self.assertFalse(link.connected)
        with self.assertRaises(bambu.PrinterError):
            link.command("pause")
        with socket.create_server(("127.0.0.1", 0)) as s:
            free = s.getsockname()[1]
        link = self.link(free)
        self.until(lambda: "can't reach" in link.error)

    def test_picture_camera(self):
        _, port = self.serve(Jpegs)
        cam = camera.Pictures(CONFIG, port)
        jpeg, at = cam.next(0)
        self.assertEqual(jpeg, JPEG)
        self.assertGreater(cam.next(at)[1], at)
        cam.until = 0
        self.until(lambda: not cam.on)                                      # nobody watching: the reader goes away

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_video_camera(self):
        clip = str(Path(self.dir.name) / "clip.mp4")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180:r=8:d=2", "-pix_fmt", "yuv420p", clip], check=True)
        pictures = []
        with self.assertRaises(bambu.PrinterError):
            for jpeg in camera.Video(CONFIG, clip).read():
                pictures.append(jpeg)
        self.assertEqual(len(pictures), 16)
        self.assertTrue(all(p[:2] == b"\xff\xd8" and p[-2:] == b"\xff\xd9" for p in pictures))

    def test_plate_picture(self):
        srv, port = self.serve(Ftp)
        f = io.BytesIO()
        with zipfile.ZipFile(f, "w") as z:
            z.writestr("Metadata/plate_1.gcode", "G28")
            z.writestr("Metadata/plate_1.png", PNG)
        srv.files["/cache/Vase.3mf"] = f.getvalue()
        self.assertEqual(files.plate_picture(CONFIG, {"subtask_name": "Vase"}, port), PNG)
        self.assertIn(("reused", True), srv.log)
        self.assertLessEqual({w for w, _ in srv.log}, {"USER", "PASS", "PBSZ", "PROT", "TYPE", "PASV", "RETR", "reused"}, "only reading")
        self.assertIsNone(files.plate_picture(CONFIG, {"subtask_name": "Other"}, port))


if __name__ == "__main__":
    unittest.main()
