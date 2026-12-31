"""AMS guard: two small jobs that otherwise need a person at the printer.

1. Auto-resume. Now and then the AMS can't pull a filament back at a color change and the print pauses, although nothing is stuck. One tap on Resume makes
   the printer try again. The guard does that tap: after 30 seconds, at most twice. Only for "failed to pull back" (xx00-8004). It keeps its hands
   off when any other error is showing, when the bed has cooled, or when the fire alarm is on.
2. Backup spool. When an identical spool (same filament, same color) is loaded, it makes sure the printer's own Filament Backup is on, so a
   spool that runs out is followed by the other one."""
import re
import time

# Bambu's texts for these codes all say "failed to pull back the filament": 07xx = AMS, 18xx = AMS HT, 07FF = toolhead.
PULLBACK = re.compile(r"((07|18)0[0-7]7[0-3]0000020004|((07|18)0[0-7]|07FF)8004)")
WAIT_S = 30                        # just past the fastest resume by hand that worked every time
TRIES = 2                          # when the cause stays, every resume fails the same way; a third only wears the filament
SETTLE_S = 300                     # a resume that didn't help paused again after about 150 s
TAKE_S = 60                        # a resume that works is running again within seconds
BED_DROP = 5                       # C below target: the bed is cooling and the part may have come loose


def number(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def read(st):
    """The printer's report, cut down to what the decision needs."""
    codes, other = [], []
    for h in st.get("hms") or []:
        code, level = "%08X%08X" % (h.get("attr", 0), h.get("code", 0)), h.get("code", 0) >> 16
        if PULLBACK.fullmatch(code):
            codes.append(code)
        elif level in (1, 2):                             # 1 fatal, 2 serious; 3 and 4 are notices, like "the AMS is cooling down after drying"
            other.append(code)
    error = int(st.get("print_error") or 0) & 0xFFFFFFFF
    if error:
        code = "%08X" % error
        (codes if PULLBACK.fullmatch(code) else other).append(code)
    return {"state": st.get("gcode_state"), "codes": codes, "other": other, "bed": number(st.get("bed_temper")), "goal": number(st.get("bed_target_temper"))}


def slot(codes):
    c = next((c for c in codes if len(c) == 16 and c[:2] == "07"), None)
    return "ABCD"[int(c[2:4], 16) % 4] + str(int(c[5], 16) + 1) if c else ""


def hands_needed(r):
    """Why a resume isn't safe right now, or ''."""
    if not r["codes"]:
        return "the print is paused for another reason now"
    if r["other"]:
        return "the printer shows another error too (%s)" % ", ".join(r["other"])
    if not r["goal"] or r["bed"] is None or r["bed"] < r["goal"] - BED_DROP:
        return "the bed has cooled, so the part may have come loose"
    return ""


def backups(units):
    """Loaded spools that can take over from the one in use: same filament, same color."""
    slots = [s for u in units for s in u["slots"]]
    now = next((s for s in slots if s["active"] and s["type"] and s["color"]), None)
    return [s["name"] for s in slots if now and s is not now and s["loaded"] and (s["filament"], s["type"], s["color"]) == (now["filament"], now["type"], now["color"])]


class Guard:
    """tick() takes the printer's state and gives back what to do: [("resume", None)], [("backup", True)] or []. It never talks to the printer itself."""

    def __init__(self, auto_resume=False, backup=False, note=lambda words, tone="": None, wait=WAIT_S, settle=SETTLE_S):
        self.auto_resume, self.backup, self.note, self.wait, self.settle = auto_resume, backup, note, wait, settle
        self.job = self.armed = None
        self.rest()

    def rest(self, phase="idle"):
        self.phase, self.tries, self.at, self.ran = phase, 0, 0.0, False

    def view(self, v, now=None):
        left = max(0, round(self.wait - ((now or time.time()) - self.at))) if self.phase == "waiting" else None
        return {"auto_resume": self.auto_resume, "backup": self.backup, "phase": self.phase, "resumes_in": left, "backup_on": v.get("backup_on"), "ready": backups(v.get("ams") or [])}

    def leave(self):
        """The person wants to look at it first."""
        if self.phase == "waiting":
            self.rest("gave_up")
            self.note("Left paused, as you asked")

    def tick(self, st, v, now=None):
        now, job = now or time.time(), v["job_key"] if v["state"] in ("printing", "paused", "preparing") else None
        if job != self.job:
            self.job, self.armed = job, None
            self.rest()
        if not job:
            return []
        out = []
        if self.backup and v["state"] == "printing" and v["backup_on"] is False and self.armed != job and backups(v["ams"]):
            self.armed = job                              # once per print: if you switch it off during the print, it stays off
            self.note("Filament Backup was off. %s can take over, so it is on now." % " and ".join(backups(v["ams"])), "ok")
            out.append(("backup", True))
        return out + (self.resume(read(st), v, now) if self.auto_resume else [])

    def give_up(self, why, where):
        tried = "Resume was tapped %s and it failed again" % ("once" if self.tries == 1 else "twice") if self.tries else "Not resumed: " + why
        self.rest("gave_up")
        self.note("The AMS couldn't pull back %s. %s. Check that the spool turns freely and its tube isn't kinked, then tap Resume." % (where or "the filament", tried), "bad")
        return []

    def resume(self, r, v, now):
        running, paused, where = r["state"] == "RUNNING", r["state"] == "PAUSE", slot(r["codes"])
        failing = paused and r["codes"]
        if self.phase == "gave_up":
            if running and not r["codes"]:
                self.rest()                               # someone fixed it; ready for the next one
        elif self.phase == "waiting":
            if not paused:
                self.rest()                               # resumed or stopped by a person
            elif now - self.at >= self.wait:
                why = hands_needed(r)
                if why:
                    return self.give_up(why, where)
                self.phase, self.at, self.ran = "resumed", now, False
                self.tries += 1
                self.note("The AMS couldn't pull back %s at layer %s. Tapped Resume%s." % (where or "the filament", v["layer"], " again" if self.tries > 1 else ""), "warn")
                return [("resume", None)]
        elif self.phase == "resumed":
            self.ran = self.ran or running
            if running and now - self.at >= self.settle:
                self.note("That worked: printing again", "ok")
                self.rest()
            elif paused and (self.ran or now - self.at >= TAKE_S):       # it paused again, or never started
                if not failing:
                    self.rest()                           # for another reason, so not ours
                elif self.tries >= TRIES:
                    return self.give_up("", where)
                else:
                    self.phase, self.at = "waiting", now
        elif failing:
            self.phase, self.at = "waiting", now
        return []
