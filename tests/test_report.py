import io
import ipaddress
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server
from spark_printer import bambu, camera, demo, files


class Commands(unittest.TestCase):
    def test_words_to_messages(self):
        self.assertEqual(bambu.command("pause"), {"print": {"command": "pause"}})
        self.assertEqual(bambu.command("speed", 3)["print"]["param"], "3")
        self.assertEqual(bambu.command("light", False)["system"]["led_mode"], "off")
        self.assertEqual(bambu.command("aux", 100)["print"]["param"], "M106 P2 S255\n")
        self.assertEqual(bambu.command("part", 0)["print"]["param"], "M106 P1 S0\n")

    def test_nothing_else_gets_through(self):
        for name, value in (("stop", None), ("gcode_line", "G28"), ("speed", 5), ("speed", "1"), ("part", 101), ("part", -1), ("part", "50\nM104 S300"), ("part", True), ("part", 5.5),
                            ("light", "on"), ("light", 1), (None, None), ("print", {})):
            with self.assertRaises((ValueError, TypeError), msg="%r %r" % (name, value)):
                bambu.command(name, value)


class Report(unittest.TestCase):
    def test_empty_and_odd(self):
        self.assertEqual(bambu.view({})["state"], "unknown")
        bambu.view({"gcode_state": "NEW", "ams": {"ams": [{"id": "x", "tray": [{"id": None, "remain": "?"}]}]}, "device": {"extruder": {"info": [{"snow": "?"}]}}, "lights_report": ["?"], "stg_cur": None})

    def test_values(self):
        v = bambu.view(demo.DemoPrinter(.5).snapshot())
        self.assertEqual((v["state"], v["layer"], v["layers"], v["percent"], v["fans"]), ("printing", 206, 412, 50, {"part": 100, "aux": 67, "chamber": 40}))
        self.assertEqual([(s["name"], s["left"], s["active"]) for s in v["ams"][0]["slots"]], [("A1", 64, True), ("A2", 91, False), ("A3", 38, False), ("A4", 88, False)])

    def test_active_spool(self):
        self.assertEqual(bambu.active_slot({"ams": {"tray_now": "5"}}), 5)
        self.assertEqual(bambu.active_slot({"ams": {"tray_now": "1"}, "device": {"extruder": {"info": [{"snow": 257}]}}}), 5)      # AMS B, second slot
        self.assertIsNone(bambu.active_slot({"ams": {"tray_now": "255"}}))
        self.assertIsNone(bambu.active_slot({"ams": {"tray_now": "1"}, "device": {"extruder": {"info": [{"snow": 65535}]}}}))

    def test_no_guessing(self):
        """A spool without a chip has no amount; a printer without a chamber sensor has no chamber temperature."""
        st = demo.DemoPrinter().snapshot()
        st["ams"]["ams"][0]["tray"][1]["tag_uid"] = "0000000000000000"
        st["ams"]["ams"][0]["tray"][2] = {"id": "2"}
        st["device"], st["chamber_temper"] = {}, 5
        v = bambu.view(st)
        self.assertEqual((v["ams"][0]["slots"][1]["left"], v["ams"][0]["slots"][2]["loaded"], v["ams"][0]["slots"][2]["label"], v["temps"]["chamber"][0]), (None, True, "", None))

    def test_changes_are_merged(self):
        self.assertEqual(bambu.merge({"a": {"b": 1, "c": [1, 2]}, "d": 1}, {"a": {"c": [3]}}), {"a": {"b": 1, "c": [3]}, "d": 1})

    def test_mqtt_pieces(self):
        for n in (0, 1, 127, 128, 16383, 16384, 300000):
            p = bambu.packet(0x30, b"x" * n)
            self.assertEqual(bambu.split(p + b"rest"), (0x30, b"x" * n, b"rest"))
            for cut in {0, 1, len(p) // 2, len(p) - 1}:
                self.assertIsNone(bambu.split(p[:cut]))


class Demo(unittest.TestCase):
    def test_a_whole_print(self):
        p = demo.DemoPrinter(.99)
        t, seen = p.then, []
        for _ in range(4000):
            t += 1
            p.tick(t)
            if not seen or seen[-1] != p.state["gcode_state"]:
                seen.append(p.state["gcode_state"])
        self.assertEqual(seen[:5], ["RUNNING", "FINISH", "PREPARE", "RUNNING", "FINISH"])

    def test_camera_has_every_height(self):
        c = demo.DemoCamera(None, server.ROOT / "demo")
        self.assertTrue(min(c.files) == 0 and max(c.files) == 39 and max(b - a for a, b in zip(sorted(c.files), sorted(c.files)[1:])) <= 2)


class Files(unittest.TestCase):
    def test_names(self):
        self.assertEqual(files.candidates({"subtask_name": "Vase"}), ["/Vase.gcode.3mf", "/cache/Vase.gcode.3mf", "/Vase.3mf", "/cache/Vase.3mf"])
        self.assertEqual(files.candidates({"subtask_name": "a/../b\r\nDELE x", "gcode_file": ""}), [])

    def test_picture(self):
        png = b"\x89PNG\r\n\x1a\n123"
        f = io.BytesIO()
        with zipfile.ZipFile(f, "w") as z:
            z.writestr("Metadata/plate_2.gcode", "G28")
            z.writestr("Metadata/plate_2.png", png)
            z.writestr("Metadata/plate_3.png", b"not a picture")
        self.assertEqual(files.picture_in(f), png)
        self.assertIsNone(files.picture_in(f, 3))
        self.assertIsNone(files.picture_in(f, 9))


class Config(unittest.TestCase):
    GOOD = {"host": "192.168.1.50", "serial": "01S00A000000000", "access_code": "12345678"}

    def test_check(self):
        server.check_config(self.GOOD)
        for bad in ({"host": str(ipaddress.ip_address(2 ** 27))}, {"host": "192.168.1.50 -x"}, {"serial": ""}, {"access_code": 12345678}, {"access_code": "a@b"}, {"camera": "maybe"}):
            with self.assertRaises(SystemExit, msg=bad):
                server.check_config({**self.GOOD, **bad})

    def test_camera_kind(self):
        self.assertIsInstance(camera.choose(self.GOOD), camera.Pictures)
        self.assertIsInstance(camera.choose({**self.GOOD, "serial": "00M00A000000000"}), camera.Video)
        self.assertIsNone(camera.choose({**self.GOOD, "camera": "off"}))


if __name__ == "__main__":
    unittest.main()
