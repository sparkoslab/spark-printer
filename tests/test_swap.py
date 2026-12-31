"""Planned spool change, on a small made-up job. Bambu Studio is played by a function here."""
import json
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from spark_printer import spool_swap as s

LAYERS, GRAMS = 100, 400                                        # 4 g a layer
CFG = {"filament_settings_id": ["Bambu PLA Basic"], "filament_colour": ["#12A5A5"], "filament_self_index": ["1", "1"], "nozzle_temperature": ["220", "230"], "layer_height": "0.2",
       "different_settings_to_system": ["wall_loops", "", ""], "inherits_group": ["a", "b", "c"], "enable_prime_tower": "1", "flush_volumes_matrix": ["0"]}


def job(path, changes=(), used=None, layers=LAYERS, height="0.2", extra=""):
    settings = "; CONFIG_BLOCK_START\n; layer_height = %s\n; filament_colour = %s\n; post_process = \n; CONFIG_BLOCK_END\n" % (height, ";".join(["#12A5A5"] * (1 if used is None else len(used))))
    g = ["M83", "T0"]
    for n in range(1, layers + 1):
        g += ["; CHANGE_LAYER", "; Z_HEIGHT: %.1f" % (n * .2)] + ["T%d" % t for at, t in changes if at == n] + ["G1 X1 Y1 E10", "G1 E-.8", "G1 E.8"]
    used = used or [GRAMS]
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", "<model/>")
        z.writestr("Metadata/project_settings.config", json.dumps(CFG))
        z.writestr("Metadata/slice_info.config", '<config><plate><metadata key="index" value="1"/>%s</plate></config>' % "".join('<filament id="%d" used_g="%s"/>' % (i + 1, u) for i, u in enumerate(used)))
        z.writestr("Metadata/plate_1.gcode", settings + "\n".join(g) + "\n" + extra)
    return path


def studio(**wrong):
    """Slices like Bambu Studio would: it reads the changes from the project it was given."""
    def run(_, src, out, plate):
        with zipfile.ZipFile(src) as z:
            assert "Metadata/plate_1.gcode" not in z.namelist()
            rows = re.findall(r'top_z="([\d.]+)" type="2" extruder="(\d+)"', z.read("Metadata/custom_gcode_per_layer.xml").decode())
            cfg = json.loads(z.read("Metadata/project_settings.config"))
        changes = [(round(float(h) / .2), int(e) - 1) for h, e in rows]
        assert len(cfg["filament_colour"]) == len(changes) + 1
        ends = [n - 1 for n, _ in changes] + [LAYERS]
        job(out, **{"changes": changes, "used": [(b - a) * 4 for a, b in zip([0] + ends, ends)], **wrong})
    return run


class Swap(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.src = job(self.dir / "part.gcode.3mf")

    def test_change_while_there_is_filament_left(self):
        before = self.src.read_bytes()
        out, changes, _ = s.swap(self.src, [250, 1000], slicer=studio())
        self.assertEqual(changes, [(51, 1)])                    # 250 g minus 50 g to spare = 50 layers of 4 g
        self.assertEqual(out.name, "part_swap_L51.gcode.3mf")
        self.assertEqual(s.scan(out)["changes"], [(51, 1)])
        self.assertEqual(self.src.read_bytes(), before)
        with self.assertRaisesRegex(s.Refused, "already there"):
            s.swap(self.src, [250, 1000], slicer=studio())

    def test_three_spools(self):
        self.assertEqual(s.swap(self.src, [150, 200, 1000], slicer=studio())[1], [(26, 1), (63, 2)])

    def test_enough(self):
        self.assertEqual(s.swap(self.src, [460, 100], slicer=None)[:2], (None, []))

    def test_not_enough(self):
        for spools, words in (([200, 200], "don't hold enough"), ([55, 1000], "too little on spool 1")):
            with self.assertRaisesRegex(s.Refused, words):
                s.swap(self.src, spools, slicer=studio())

    def test_anything_else_changed(self):
        for wrong, words in (({"height": "0.3"}, "another setting"), ({"layers": 99}, "layers"), ({"changes": [(52, 1)]}, "differently"), ({"changes": []}, "differently"),
                             ({"used": [100, 100]}, "needs 200 g"), ({"used": [230, 170]}, "too low"), ({"extra": "; WIPE_TOWER_START\n"}, "prime tower")):
            with self.assertRaisesRegex(s.Refused, words, msg=str(wrong)):
                s.swap(self.src, [250, 1000], slicer=studio(**wrong))
            self.assertEqual(sorted(f.name for f in self.dir.iterdir()), ["part.gcode.3mf"])

    def test_wrong_files(self):
        two = json.dumps({**CFG, "filament_settings_id": ["a", "b"]})
        for name, drop, put, words in (("no model", "3D/3dmodel.model", {}, "no model"), ("two", "Metadata/project_settings.config", {"Metadata/project_settings.config": two}, "one filament"),
                                       ("own", "", {"Metadata/custom_gcode_per_layer.xml": "x"}, "own changes"), ("raw", "Metadata/slice_info.config", {}, "isn't a sliced")):
            f = self.dir / (name + ".3mf")
            with zipfile.ZipFile(self.src) as a, zipfile.ZipFile(f, "w") as b:
                for n in a.namelist():
                    if n != drop:
                        b.writestr(n, a.read(n))
                for n, v in put.items():
                    b.writestr(n, v)
            with self.assertRaisesRegex(s.Refused, words, msg=name):
                s.swap(f, [250, 1000], slicer=studio())

    def test_settings(self):
        c = s.more_filaments(CFG, 2)
        self.assertEqual((c["filament_colour"], c["nozzle_temperature"], c["layer_height"], c["filament_self_index"]), (["#12A5A5"] * 2, ["220", "230"] * 2, "0.2", ["1", "1", "2", "2"]))
        self.assertEqual((c["flush_volumes_matrix"], c["enable_prime_tower"], c["different_settings_to_system"], c["inherits_group"]), (["0", "140", "140", "0"], "0", ["wall_loops;enable_prime_tower", "", "", ""], ["a", "b", "b", "c"]))

    def test_command_line(self):
        with self.assertRaisesRegex(SystemExit, "Not done: .*Your file is unchanged"):
            s.main([str(self.dir / "missing.3mf"), "--has", "1", "--backup", "1"])


if __name__ == "__main__":
    unittest.main()
