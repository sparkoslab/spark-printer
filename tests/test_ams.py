"""AMS guard: the printer's reports go in, decisions come out. The two replays follow what really happened on a P2S."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from spark_printer import ams_guard, demo
from spark_printer.bambu import command, view


def hms(code):
    return {"attr": int(code[:8], 16), "code": int(code[8:], 16)}


def state(gcode="RUNNING", error=0, codes=(), **kw):
    st = demo.DemoPrinter().snapshot()
    st.update({"gcode_state": gcode, "print_error": error, "hms": [hms(c) for c in codes], "bed_temper": 55.0, "home_flag": 1024, **kw})
    return st


OK, JAM = state(), state("PAUSE", 0x07008004, ["0700710000020004"])


def run(seq, step=5, **kw):
    """seq = [(until second, state)]. Returns what was sent when, and the guard."""
    notes, sent, t = [], [], 0
    g = ams_guard.Guard(True, True, lambda w, tone="": notes.append(w), **kw)
    for end, st in seq:
        while t < end:
            sent += [(t, *a) for a in g.tick(st, view(st), now=1000.0 + t)]
            t += step
    g.notes = notes
    return sent, g


class Resume(unittest.TestCase):
    def test_false_jam(self):
        """One hiccup: one resume after 30 s, and it holds."""
        sent, g = run([(10, OK), (45, JAM), (400, OK)])
        self.assertEqual(sent, [(40, "resume", None)])
        self.assertEqual(g.notes, ["The AMS couldn't pull back A2 at layer 238. Tapped Resume.", "That worked: printing again"])
        self.assertEqual(command(*sent[0][1:]), {"print": {"command": "resume"}})

    def test_real_jam(self):
        """The end of the filament is held by the spool: every resume fails the same way. Two tries, then it asks for a person, once."""
        sent, g = run([(5, OK), (40, JAM), (190, OK), (225, JAM), (375, OK), (3000, JAM)])
        self.assertEqual([s[1] for s in sent], ["resume", "resume"])
        self.assertEqual(sum("tap Resume" in n for n in g.notes), 1)
        self.assertEqual(g.phase, "gave_up")

    def test_resume_never_takes(self):
        self.assertEqual(len(run([(5, OK), (2000, JAM)])[0]), 2)

    def test_two_hiccups(self):
        self.assertEqual(len(run([(5, OK), (40, JAM), (400, OK), (440, JAM), (900, OK)])[0]), 2)

    def test_needs_hands(self):
        """Run-out, clog, tangle, a pause by hand, a cooled bed, or a second error: never touched."""
        for name, st in {"run-out": state("PAUSE", 0x07008011, ["0700210000020001"]), "clog": state("PAUSE", 0, ["0300090000020001"]), "tangle": state("PAUSE", 0, ["0700110000020002"]), "by hand": state("PAUSE"),
                         "cold bed": state("PAUSE", 0x07008004, bed_temper=38.0), "bed off": state("PAUSE", 0x07008004, bed_target_temper=0),
                         "another error": state("PAUSE", 0x07008004, ["0700710000020004", "0300090000020001"]), "no bed reading": state("PAUSE", 0x07008004, bed_temper=None)}.items():
            self.assertEqual(run([(5, OK), (500, st)])[0], [], name)

    def test_a_notice_does_not_stop_it(self):
        self.assertEqual(len(run([(5, OK), (45, state("PAUSE", 0x07008004, ["0700560000030001"])), (400, OK)])[0]), 1)

    def test_person_was_faster(self):
        self.assertEqual(run([(5, OK), (20, JAM), (400, OK)])[0], [])
        self.assertEqual(run([(5, OK), (20, JAM), (400, state("FAILED"))])[0], [])

    def test_leave_it(self):
        g = ams_guard.Guard(True)
        g.tick(JAM, view(JAM), now=1000)
        self.assertEqual(g.view(view(JAM), now=1010)["resumes_in"], 20)
        g.leave()
        self.assertEqual([g.tick(JAM, view(JAM), now=1000 + t) for t in range(5, 300, 5)], [[]] * 59)

    def test_off_means_off(self):
        g = ams_guard.Guard()
        st = {**JAM, "home_flag": 0}
        self.assertEqual([g.tick(st, view(st), now=1000 + t) for t in range(0, 300, 5)], [[]] * 60)

    def test_all_the_codes(self):
        for c in ("07008004", "07038004", "18008004", "07FF8004", "0700700000020004", "0703730000020004", "1800700000020004"):
            self.assertTrue(ams_guard.PULLBACK.fullmatch(c), c)
        for c in ("07008011", "07018005", "0700710000020001", "0700740000020004", "03008004", "0700800400000000"):
            self.assertFalse(ams_guard.PULLBACK.fullmatch(c), c)


class Backup(unittest.TestCase):
    def test_turns_filament_backup_on_once(self):
        off = state(home_flag=0)
        self.assertEqual(ams_guard.backups(view(off)["ams"]), ["A4"])
        sent, g = run([(100, off)])
        self.assertEqual(sent, [(0, "backup", True)])                      # switched off again by hand: it stays off
        self.assertEqual(command("backup", True), {"print": {"command": "print_option", "auto_switch_filament": True}})

    def test_no_twin_no_change(self):
        for change in ({"tray_color": "000000FF"}, {"tray_info_idx": "other"}, {"tray_type": ""}):
            st = state(home_flag=0)
            st["ams"]["ams"][0]["tray"][3].update(change)
            self.assertEqual(run([(50, st)])[0], [], change)

    def test_unknown_or_on(self):
        self.assertEqual(run([(50, OK)])[0], [])
        st = state()
        del st["home_flag"]
        self.assertEqual(run([(50, st)])[0], [])


if __name__ == "__main__":
    unittest.main()
