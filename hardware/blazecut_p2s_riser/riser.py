"""A 2.7 in riser for the Bambu Lab P2S that holds a BlazeCut T045FK fire tube under the glass lid. CadQuery 2.x, millimetres.

    python riser.py OUT_FOLDER        writes stl/, step/ and checks.json

Why a riser: inside a stock P2S there is no flat, straight path 480 mm long that the toolhead, the cable chain, the filament tube or the
bed never cross. So the tube lies corner to corner in a closed frame above the old glass line, and the glass lid sits on top of the frame.

x = right, y = back, z = up from the printer's top rim (where the glass used to sit).
The outline was measured on two risers P2S owners already print, MakerWorld 2792543 and 3099056: Bambu Lab publishes no drawing.
Their glass pockets are square at the front and round at the back, like the P2S lid. No geometry was copied from either."""
import json
import math
import re
import sys
from pathlib import Path

import cadquery as cq

# ---------------- frame ----------------
W, D, R = 389.8, 361.8, 27.0           # outline, and the radius of the back corners
RF = 4.0                               # front corners: nearly square, like the printer
POCKET_RF = 0.0                        # the glass pocket is sharp at the front
FOOT = (2.5, 14.5, 0.0, 3.0)           # inset from, inset to, z from, z to: the band that sits on the printer's rim
WEB = (2.5, 5.0)                       # the 2.5 mm wall
SEAT = 66.0                            # the glass sits here
RING = (0.0, 14.5, SEAT - 4.0, SEAT)
CHAMFER = (5.0, 14.5, SEAT - 13.5, SEAT - 4.0)     # 45 degrees under the ledge, so it prints without support
LIP = (0.0, 2.0, SEAT, SEAT + 3.5)

# ---------------- tube ----------------
LENGTH = 480.0                         # T045: 18.9 in from cap to gauge
TUBE_R, CAP_R = 9.0, 11.0              # 18 mm tube, 22 mm metal ends (BlazeCut manual UM-TSRFK-2506)
CAP_LENGTH = 28.0                      # estimated from product photos; the far shelf has 11 mm to spare
AXIS_Z = 48.5
FILAMENT_TUBE_TOP = 27.0               # a 27 mm riser already clears the filament tube, says its maker
SHELF_Z = 33.0                         # nothing hangs into the printer below this
cx, cy = W / 2 - R, D / 2 - R          # centres of the back corner arcs; the tube runs front left to back right through them
HALF = math.hypot(cx, cy)
AX = (cx / HALF, cy / HALF)
SKIN = 2.0                             # the gauge end stops against 2 mm of plastic; the dial shows through a window
BORE_R, TROUGH_R = 13.0, 11.4          # the bore takes a dial up to 26 mm across
WINDOW_R = 9.5                         # smaller than the 22 mm metal end, so the tube always stops in the same place
S_GAUGE = -(HALF + math.sqrt((R - WEB[0]) ** 2 - BORE_R ** 2) - SKIN)       # s = distance along the tube, 0 = middle of the printer
S_FAR_WALL = HALF + math.sqrt((R - WEB[1]) ** 2 - TROUGH_R ** 2) - 2.0
S_OUT = HALF + R + 40
GAUGE_SHELF, FAR_SHELF, GAUGE_WALL = -205.0, 190.0, -240.0
TIES = (-222.0, 210.0)                 # two cable ties, both on the metal ends
TIE = (5.4, 2.2)                       # slot for a 4.8 x 1.2 mm tie
TIE_GROOVE = 1.6                       # the tie lies in a groove under the shelf


def outline(inset, front="round"):
    """round = 27 mm family on all corners (every inside surface). square = front corners on the 4 mm family (outside surfaces)."""
    back = max(R - inset, 0.5)
    s = cq.Sketch().rect(W - 2 * inset, D - 2 * inset)
    if front == "round":
        return s.vertices().fillet(back)
    r = max(RF - inset, 0.0) if front == "square" else float(front)
    s = s.vertices(">Y").fillet(back)
    return s.reset().vertices("<Y").fillet(r) if r > 0 else s


def slab(inset, z0, z1, front="round"):
    return cq.Workplane("XY").workplane(offset=z0).placeSketch(outline(inset, front)).extrude(z1 - z0)


def ring(a, b, z0, z1, outside="square", inside="round"):
    return slab(a, z0, z1, outside).cut(slab(b, z0 - 1, z1 + 1, inside))


def loft(low, high, z0, z1):
    return cq.Workplane("XY").workplane(offset=z0).placeSketch(low, high.moved(cq.Location(cq.Vector(0, 0, z1 - z0)))).loft()


def rod(r, s0, s1, z=AXIS_Z):
    s0, s1 = min(s0, s1), max(s0, s1)
    return cq.Workplane("XY").add(cq.Solid.makeCylinder(r, s1 - s0, cq.Vector(AX[0] * s0, AX[1] * s0, z), cq.Vector(AX[0], AX[1], 0)))


TURN = math.degrees(math.atan2(AX[1], AX[0]))


def side(s, below):
    """Everything on one side of the plane at s along the tube."""
    big, off = 2000.0, s - 1000.0 if below else s + 1000.0
    return cq.Workplane("XY").box(big, big, big).rotate((0, 0, 0), (0, 0, 1), TURN).translate((AX[0] * off, AX[1] * off, 0))


def bowtie(shrink, h):
    k = shrink
    pts = [(-7 + k, -4.5 + k), (0, -2.75 + k), (7 - k, -4.5 + k), (7 - k, 4.5 - k), (0, 2.75 - k), (-7 + k, 4.5 - k)]
    return cq.Workplane("XY").polyline(pts).close().extrude(h)


def tube(length=LENGTH):
    end = S_GAUGE + length
    return rod(TUBE_R, S_GAUGE, end).union(rod(CAP_R, S_GAUGE, S_GAUGE + 40.0)).union(rod(CAP_R, end - CAP_LENGTH, end))


def build():
    f = (ring(*FOOT).union(ring(*WEB, 0.0, SEAT)).union(ring(*RING))
         .union(slab(WEB[0], CHAMFER[2], CHAMFER[3], "square").cut(loft(outline(CHAMFER[0]), outline(CHAMFER[1]), CHAMFER[2], CHAMFER[3])))
         .union(ring(*LIP, "square", POCKET_RF)))
    f = f.union(loft(outline(WEB[0], "square"), outline(0.0, "square"), RING[2] - WEB[0], RING[2]).cut(slab(WEB[1], 0, 200)))     # 45 degree flare outside

    # the two shelves: a closed pocket for the gauge, open half pipes inboard of it and at the far end
    f = f.union(slab(WEB[0], SHELF_Z, SEAT - 1, "square").intersect(side(GAUGE_WALL, True)))
    f = f.union(slab(WEB[0], SHELF_Z, AXIS_Z, "square").intersect(side(GAUGE_SHELF, True)))
    f = f.union(slab(WEB[0], SHELF_Z, AXIS_Z).intersect(side(FAR_SHELF, False)))
    f = f.cut(rod(TROUGH_R, GAUGE_SHELF + 1, GAUGE_WALL + 0.5)).cut(rod(BORE_R, S_GAUGE, GAUGE_WALL + 0.5))
    f = f.cut(rod(WINDOW_R, -S_OUT, S_GAUGE + 0.01)).cut(rod(CAP_R, -S_OUT, S_GAUGE - SKIN))
    f = f.cut(rod(TROUGH_R, FAR_SHELF - 1, S_FAR_WALL))
    band = cq.Workplane("XY").box(2000, 2000, AXIS_Z + 1 - SHELF_Z + 0.02, centered=(True, True, False)).translate((0, 0, SHELF_Z - 0.01))
    for s in TIES:
        at = (AX[0] * s, AX[1] * s)
        for way in (-1, 1):
            o = way * (TROUGH_R + 2.5 + TIE[1] / 2)
            slot = cq.Workplane("XY").box(*TIE, 80).rotate((0, 0, 0), (0, 0, 1), TURN).translate((at[0] - AX[1] * o, at[1] + AX[0] * o, AXIS_Z))
            f = f.cut(slot.intersect(band))
        f = f.cut(cq.Workplane("XY").box(TIE[0], 2 * (TROUGH_R + 2.5 + TIE[1]), TIE_GROOVE + 0.01, centered=(True, True, False))
                  .rotate((0, 0, 0), (0, 0, 1), TURN).translate((*at, SHELF_Z - 0.01)))

    # four corners, held together by bow-tie keys that drop in from the top
    for x, y, turn in ((0, -D / 2 + 8.5, 0), (0, D / 2 - 8.5, 0), (-W / 2 + 8.5, 0, 90), (W / 2 - 8.5, 0, 90)):
        put = lambda s, z=0: s.rotate((0, 0, 0), (0, 0, 1), turn).translate((x, y, z))                             # noqa: E731
        f = f.union(put(cq.Workplane("XY").box(24.0, 12.0, SEAT - 4.0, centered=(True, True, False))).intersect(slab(WEB[0], 0, SEAT, "square")))
        f = f.cut(put(bowtie(0.0, SEAT + 0.02), -0.01))
    key = bowtie(0.22, SEAT - 0.4).faces("<Z").chamfer(0.6)
    corner = {"front_left": (-1, -1), "front_right": (1, -1), "back_left": (-1, 1), "back_right": (1, 1)}
    parts = {k: f.intersect(cq.Workplane("XY").box(W, D, 200, centered=False).translate((0 if a > 0 else -W, 0 if b > 0 else -D, -50))) for k, (a, b) in corner.items()}
    return f, {**parts, "key": key}


def volume(a, b):
    s = a.intersect(b).solids()
    return round(sum(x.Volume() for x in s.vals()), 3) if s.size() else 0.0


def solid(f, probe):
    return round(100 * volume(f, probe) / probe.val().Volume(), 1)


def check(f, parts):
    glass = (cq.Workplane("XY").workplane(offset=SEAT + 0.01).placeSketch(cq.Sketch().rect(385.4, 357.5).vertices(">Y").fillet(25.0)).extrude(3.4))
    low = cq.Workplane("XY").box(2000, 2000, AXIS_Z - SHELF_Z, centered=(True, True, False)).translate((0, 0, SHELF_Z))
    return {
        "tube_overlap_mm3": {str(n): volume(f, tube(n)) for n in (470.0, 477.5, 480.0, 488.0)},
        "room_past_the_far_end_mm": round(S_FAR_WALL - (S_GAUGE + LENGTH), 1),
        "riser_over_the_chamber_below_the_shelves_mm3": volume(f, slab(14.51, -1, SHELF_Z - 0.01)),
        "tube_below_the_shelves_mm3": volume(tube(), slab(-50, -100, SHELF_Z)),
        "gap_over_the_27mm_filament_tube_claim_mm": SHELF_Z - FILAMENT_TUBE_TOP,
        "metal_end_to_glass_mm": SEAT - (AXIS_Z + CAP_R), "glass_overlap_mm3": volume(f, glass), "tie_spacing_mm": TIES[1] - TIES[0],
        "window_blocked_mm3": volume(f, rod(WINDOW_R - 0.01, -S_OUT, S_GAUGE - 0.01)),
        "wall_behind_the_gauge_solid_pct": solid(f, rod(BORE_R + 0.01, S_GAUGE - 1.9, S_GAUGE).cut(rod(BORE_R - 1, S_GAUGE - 3, S_GAUGE + 1))),
        "wall_behind_the_far_end_solid_pct": solid(f, rod(TROUGH_R + 0.01, S_FAR_WALL, S_FAR_WALL + 1.9).cut(rod(TROUGH_R - 1, S_FAR_WALL - 1, S_FAR_WALL + 3)).intersect(low)),
        "height_mm": LIP[3], "height_in": round(LIP[3] / 25.4, 2),
        "parts": {k: {"valid": v.val().isValid(), "cm3": round(v.val().Volume() / 1000, 1),
                      "size_mm": [round(x, 1) for x in (v.val().BoundingBox().xlen, v.val().BoundingBox().ylen, v.val().BoundingBox().zlen)]} for k, v in parts.items()}}


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    frame, pieces = build()
    for d in ("stl", "step"):
        (out / d).mkdir(parents=True, exist_ok=True)
    for name, p in pieces.items():
        cq.exporters.export(p, str(out / "stl" / (name + ".stl")), tolerance=0.02 if name == "key" else 0.05, angularTolerance=0.1)
        cq.exporters.export(p, str(out / "step" / (name + ".step")))
        f = out / "step" / (name + ".step")                                 # no build date or machine name inside: the same script gives the same file
        head, sep, body = f.read_text().partition("ENDSEC;")
        f.write_text(re.sub(r"FILE_NAME\(.*?\);", "FILE_NAME('%s','',(''),(''),'','','');" % name, head, flags=re.S) + sep + body)
    result = check(frame, pieces)
    (out / "checks.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1))
