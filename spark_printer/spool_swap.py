"""Plan the spool change before the print starts, for a job that needs more filament than the spool holds.

    python3 -m spark_printer.spool_swap job.gcode.3mf --has 270 --backup 1000

The printer's own Filament Backup waits until the first spool is empty. That fails when the end of the filament is held by the spool: it can't be pulled back.
This changes spools earlier, while there is still filament wound on. It has Bambu Studio on this computer slice the same job again as two identical
filaments, with a normal filament change at the right layer, and then checks the new file against the old one. It sends nothing to the printer.
You send the new file yourself: filament 1 goes to the spool in use, filament 2 to the identical one.

Works for a sliced file from Bambu Studio that uses one filament and still has its model inside."""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

KEEP_G, KEEP_PART = 50, .04        # leave this much on a spool: the last 10 to 15 g sit on the core, and the AMS only guesses in steps of 10 g
FLUSH = "140"                      # mm3 between two identical filaments
OURS = {"enable_prime_tower", "flush_volumes_matrix", "filament_self_index", "different_settings_to_system", "inherits_group"}
STUDIO = ("/Applications/BambuStudio.app/Contents/MacOS/BambuStudio", r"C:\Program Files\Bambu Studio\bambu-studio.exe")
LISTS = set(json.loads(Path(__file__).with_name("per_filament.json").read_text()))      # the settings Bambu Studio 2.8 keeps once per filament


class Refused(Exception):
    """Why this job can't be done this way. The original file is always left alone."""


def grams_by_filament(z, plate):
    for p in ET.fromstring(z.read("Metadata/slice_info.config")).iter("plate"):
        if any(m.get("key") == "index" and m.get("value") == str(plate) for m in p.iter("metadata")):
            return {int(f.get("id")) - 1: float(f.get("used_g") or 0) for f in p.iter("filament")}
    raise Refused("plate %d isn't sliced in this file" % plate)


def scan(path, plate=1):
    """The sliced plate in numbers: grams used by the end of each layer, layer heights, filament changes, prime tower, settings."""
    with zipfile.ZipFile(path) as z:
        try:
            used, f = grams_by_filament(z, plate), z.open("Metadata/plate_%d.gcode" % plate)
        except KeyError:
            raise Refused("this isn't a sliced .gcode.3mf file") from None
        e, last, absolute, layer, tool, heights, sums = 0.0, 0.0, False, 0, None, {}, [0.0]
        changes, tower, settings, inside = [], False, {}, False
        with f:
            for line in f:
                if line[:1] == b"G" and line[1:2] in b"0123" and b" E" in line:
                    m = re.search(rb" E(-?[\d.]+)", line)
                    if m:
                        v = float(m.group(1))
                        e += v - last if absolute else v
                        last = v
                elif line[:1] == b";":
                    if line.startswith(b"; CHANGE_LAYER"):
                        sums.append(e)
                        layer += 1
                    elif line.startswith(b"; Z_HEIGHT:"):
                        heights.setdefault(layer, line.split(b":", 1)[1].strip().decode())
                    elif b"CONFIG_BLOCK_" in line:
                        inside = b"START" in line
                    elif inside and b" = " in line:
                        k, _, v = line[1:].decode(errors="replace").partition(" = ")
                        settings[k.strip()] = v.strip()
                    tower = tower or b"Prime tower" in line or b"WIPE_TOWER" in line
                elif line[:1] == b"T" and re.fullmatch(rb"T\d+\s*", line):
                    t = int(line[1:])
                    if t < 250 and t != tool:
                        if layer:
                            changes.append((layer, t))
                        tool = t
                elif line.startswith((b"M82", b"M83")):
                    absolute = line.startswith(b"M82")
                elif line.startswith(b"G92") and b"E" in line:
                    m = re.search(rb"E(-?[\d.]+)", line)
                    last = float(m.group(1)) if m else 0.0
    total, by_layer = sum(used.values()), sums[1:] + [e]               # by_layer[n - 1] = before layer n starts
    if not layer or e <= 0 or not total:
        raise Refused("no layers found in plate %d" % plate)
    return {"used": used, "grams": [g / e * total for g in by_layer], "heights": heights, "layers": layer, "changes": changes, "tower": tower, "settings": settings}


def usable(grams):
    return grams - max(KEEP_G, KEEP_PART * grams)


def plan(grams, spools):
    """[(layer, spool number)]: which layer starts on which spool. grams[n - 1] = used before layer n, the last one = the whole job."""
    out, before = [], 0.0
    for i, has in enumerate(spools):
        if before + usable(has) >= grams[-1]:
            return out
        layer = next((n for n in range(1, len(grams)) if grams[n] - before > usable(has)), None)       # the first layer this spool can't finish
        if i + 1 == len(spools):
            raise Refused("the spools together don't hold enough: the job needs %d g" % math.ceil(grams[-1]))
        if layer is None or layer <= 2 or (out and layer <= out[-1][0]):
            raise Refused("there is too little on spool %d to start on it" % (i + 1))
        out.append((layer, i + 1))
        before = grams[layer - 1]
    return out


def more_filaments(cfg, n):
    """The project's settings for n copies of its one filament; everything else stays."""
    if len(cfg.get("filament_settings_id") or []) != 1:
        raise Refused("only jobs with one filament")
    c = dict(cfg)
    for k, v in cfg.items():
        if isinstance(v, list) and (k in LISTS or k == "default_filament_colour" or k.startswith("filament_") and len(v) == 1):
            c[k] = v * n
    c["filament_self_index"] = [str(i + 1) for i in range(n) for _ in cfg.get("filament_self_index") or ["1"]]
    c["flush_volumes_matrix"] = ["0" if a == b else FLUSH for a in range(n) for b in range(n)]
    c["enable_prime_tower"] = "0"
    own, parent = (list(cfg.get(k) or ["", "", ""]) for k in ("different_settings_to_system", "inherits_group"))
    if "enable_prime_tower" not in own[0].split(";"):
        own[0] = (own[0] + ";enable_prime_tower").lstrip(";")
    c["different_settings_to_system"], c["inherits_group"] = own[:1] + own[1:2] * n + own[2:], parent[:1] + parent[1:2] * n + parent[2:]
    return c


def project(src, plate, job, changes, out):
    """The same project with the filament changes in it, not sliced yet."""
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as b:
        names = a.namelist()
        if not any(n.startswith("3D/") for n in names):
            raise Refused("the file has no model inside, so it can't be sliced again")
        if "Metadata/custom_gcode_per_layer.xml" in names:
            raise Refused("the project already has its own changes at a layer")
        cfg = json.loads(a.read("Metadata/project_settings.config"))
        new = more_filaments(cfg, len(changes) + 1)
        for i in a.infolist():
            if re.match(r"Metadata/plate_\d+\.gcode", i.filename) or i.filename == "Metadata/slice_info.config":
                continue
            b.writestr(i, json.dumps(new, indent=4) if i.filename == "Metadata/project_settings.config" else a.read(i.filename))
        color = (cfg.get("filament_colour") or ["#FFFFFF"])[0]
        rows = "".join('<layer top_z="%s" type="2" extruder="%d" color="%s" extra="" gcode="tool_change"/>\n' % (job["heights"][n], s + 1, color) for n, s in changes)
        b.writestr("Metadata/custom_gcode_per_layer.xml", '<?xml version="1.0" encoding="utf-8"?>\n<custom_gcodes_per_layer>\n<plate>\n<plate_info id="%d"/>\n%s<mode value="MultiAsSingle"/>\n'
                   '</plate>\n</custom_gcodes_per_layer>\n' % (plate, rows))


def compare(old, new, changes, spools):
    """The new file must be the old job plus exactly the planned changes."""
    n = len(changes) + 1
    if not old["settings"] or not new["settings"]:
        raise Refused("a file has no settings block to compare")
    for k, v in old["settings"].items():
        w = new["settings"].get(k)
        if k not in OURS and w not in (v, ",".join([v] * n), ";".join([v] * n)) and not (v == '""' and w == ";" * (n - 1)):
            raise Refused("Bambu Studio changed another setting too: %s" % k)
    if new["layers"] != old["layers"]:
        raise Refused("the new file has %d layers, the old one %d" % (new["layers"], old["layers"]))
    if new["tower"]:
        raise Refused("Bambu Studio added a prime tower")
    if new["changes"] != changes:
        raise Refused("the filament changes came out differently: %s, planned %s" % (new["changes"], changes))
    a, b = sum(old["used"].values()), sum(new["used"].values())
    if abs(a - b) > .01 * a + 5:
        raise Refused("the new file needs %d g, the old one %d g" % (b, a))
    for i, has in enumerate(spools[:n]):
        if new["used"].get(i, 0) > has - KEEP_G + 1:
            raise Refused("spool %d would run too low" % (i + 1))


def slice_it(studio, src, out, plate):
    r = subprocess.run([studio, "--slice", str(plate), "--export-3mf", str(out), str(src)], cwd=out.parent, capture_output=True, text=True, timeout=1800)
    if r.returncode or not out.exists():
        raise Refused("Bambu Studio couldn't slice it. It has to be the version that made this file, or a newer one. It said: %s" % (" ".join((r.stderr or r.stdout).split())[-300:] or "nothing"))


def swap(src, spools, plate=1, studio=None, folder=None, slicer=slice_it):
    """Returns (new file, changes, old job), or (None, [], job) when the first spool is enough."""
    src = Path(src)
    job = scan(src, plate)
    changes = plan(job["grams"], spools)
    if not changes:
        return None, [], job
    studio = studio or next((s for s in STUDIO if os.path.exists(s)), None) or shutil.which("bambu-studio")
    if not studio and slicer is slice_it:
        raise Refused("this needs Bambu Studio on this computer (or tell where it is with --studio)")
    out = Path(folder or src.parent) / ("%s_swap_%s.gcode.3mf" % (re.sub(r"(\.gcode)?\.3mf$", "", src.name), "_".join("L%d" % n for n, _ in changes)))
    if out.exists():
        raise Refused("%s is already there" % out.name)
    with tempfile.TemporaryDirectory() as tmp:
        ready, new = Path(tmp) / "in.3mf", Path(tmp) / "out.3mf"
        project(src, plate, job, changes, ready)
        slicer(studio, ready, new, plate)
        compare(job, scan(new, plate), changes, spools)
        shutil.copyfile(new, out)
    return out, changes, job


def main(argv=None):
    p = argparse.ArgumentParser(prog="python3 -m spark_printer.spool_swap", description="Plan a spool change into a sliced job that needs more than one spool")
    p.add_argument("file")
    p.add_argument("--has", type=float, required=True, help="grams on the spool in use")
    p.add_argument("--backup", type=float, action="append", required=True, help="grams on the identical spool (repeat for more spools)")
    p.add_argument("--plate", type=int, default=1)
    p.add_argument("--studio", help="where Bambu Studio is")
    a = p.parse_args(argv)
    try:
        out, changes, job = swap(a.file, [a.has, *a.backup], a.plate, a.studio)
    except (Refused, OSError, zipfile.BadZipFile, subprocess.TimeoutExpired) as e:
        sys.exit("Not done: %s. Your file is unchanged." % str(e).rstrip("."))
    need = math.ceil(job["grams"][-1])
    if not out:
        return print("The first spool is enough: the job needs %d g." % need)
    print("The job needs %d g. It changes to %s." % (need, ", then ".join("filament %d at layer %d" % (s + 1, n) for n, s in changes)))
    print("New file: %s\nSend it from Bambu Studio: filament 1 to the spool in use, the next one to the identical spool." % out)


if __name__ == "__main__":
    main()
