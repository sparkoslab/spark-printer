"""The riser's files: every STL is a closed solid that fits a 256 mm bed, and the checks written by riser.py are all good."""
import collections
import json
import struct
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "hardware" / "blazecut_p2s_riser"
PARTS = ("front_left", "front_right", "back_left", "back_right", "key")


class Riser(unittest.TestCase):
    def test_closed_solids(self):
        want = json.loads((HERE / "checks.json").read_text())["parts"]
        for name in PARTS:
            raw = (HERE / "stl" / (name + ".stl")).read_bytes()
            n = struct.unpack_from("<I", raw, 80)[0]
            self.assertEqual(len(raw), 84 + 50 * n, name)
            edges, volume, points = collections.Counter(), 0.0, set()
            for i in range(n):
                t = struct.unpack_from("<9f", raw, 84 + 50 * i + 12)
                a, b, c = t[:3], t[3:6], t[6:]
                edges.update(((a, b), (b, c), (c, a)))
                points.update((a, b, c))
                volume += (a[0] * (b[1] * c[2] - b[2] * c[1]) + a[1] * (b[2] * c[0] - b[0] * c[2]) + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6
            self.assertTrue(all(edges[(b, a)] == k for (a, b), k in edges.items()), name + " has a hole")
            size = [max(p[i] for p in points) - min(p[i] for p in points) for i in range(3)]
            self.assertLess(max(size), 250, name)
            self.assertAlmostEqual(volume / 1000, want[name]["cm3"], delta=.3)
            self.assertIn("ISO-10303-21", (HERE / "step" / (name + ".step")).read_text()[:20])

    def test_checks(self):
        c = json.loads((HERE / "checks.json").read_text())
        self.assertEqual(set(c["tube_overlap_mm3"].values()) | {c[k] for k in c if k.endswith("_mm3") and k != "tube_overlap_mm3"} | {c["window_blocked_mm3"]}, {0.0})
        self.assertEqual((c["wall_behind_the_gauge_solid_pct"], c["wall_behind_the_far_end_solid_pct"], c["height_in"]), (100.0, 100.0, 2.74))
        self.assertLessEqual(c["tie_spacing_mm"], 500)                      # BlazeCut's longest distance between mounts
        self.assertTrue(all(p["valid"] for p in c["parts"].values()))


if __name__ == "__main__":
    unittest.main()
