#!/usr/bin/env python3
"""Builds the demo that runs in a browser with no server: https://sparkoslab.github.io/demo/printer/

  python3 tools/web_demo/build.py OUT_FOLDER      (needs Pillow)

It is never edited by hand. The page is this repo's own web/ folder with the changes listed in PATCH below, its numbers come from spark_printer/,
and demo.js stands in for the server. If the app changes so much that a patch no longer fits, the build stops and says so.
"""
import html
import json
import shutil
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
import server  # noqa: E402
from spark_printer import ams_guard, bambu, demo, fire_safety  # noqa: E402

REPO, SITE, URL = "https://github.com/sparkoslab/spark-printer", "https://sparkoslab.github.io/", "https://sparkoslab.github.io/demo/printer/"
SAY = "Made-up printer, running only in your browser. Nothing real is connected."
TITLE = "Try Spark Printer in Your Browser: a Bambu Lab Demo"
ABOUT = "Pause a made-up print, change its speed, fans and light, and set off a pretend smoke alarm. Nothing to install, no account, nothing connected."
HOST = "PRINTER-ADDRESS"                                   # the real server's demo gives an example address here, which could pass for a real one


def facts():
    """Everything demo.js needs to know, read from the code it stands in for."""
    st = demo.DemoPrinter().state
    v, s = bambu.view(demo.START), demo.START
    printer = {"state": s["gcode_state"], "stage": s["stg_cur"], "nozzle": s["nozzle_temper"], "nozzleGoal": s["nozzle_target_temper"], "bed": s["bed_temper"], "bedGoal": s["bed_target_temper"],
               "speed": s["spd_lvl"], "light": v["light"], "backup": v["backup_on"], "jammed": False, "fans": v["fans"]}
    guard, d = server.build().printer.guard, demo.DemoPrinter()
    d.jam()
    jam, pictures = ams_guard.read(d.state), {}
    for f in sorted((ROOT / "demo").glob("chamber_*.jpg")):
        n = int(f.stem[-3:])
        pictures.setdefault(n // 4, []).append(n % 4)
    assert st["ams"] == s["ams"] and not jam["other"], "the demo printer has changed: look at demo.js"
    fire = {k: getattr(fire_safety, k) for k in ("NOZZLE_MAX", "BED_MAX", "CHAMBER_MAX", "MAX_HOLD_S", "OVER_TARGET", "SUSTAIN_S", "HOT_WHEN_OFF", "SAME_ALARM_S")}
    return {"FAST": demo.FAST, "MINUTES": demo.MINUTES, "LAYERS": demo.LAYERS, "PACE": demo.PACE, "STAGES": bambu.STAGES, "done": .58, "printer": printer, "view": v, "FIRE": fire, "HOST": HOST,
            "GUARD": {"wait": guard.wait, "settle": guard.settle, "TRIES": ams_guard.TRIES, "TAKE_S": ams_guard.TAKE_S, "BED_DROP": ams_guard.BED_DROP},
            "JAM": bambu.error_code(d.state["print_error"]), "slot": ams_guard.slot(jam["codes"]), "ready": ams_guard.backups(v["ams"]), "pictures": pictures}


# ---------- what is different from the app ----------
TABS = """const TABS = ['now', 'safety', 'private'];
function tab(t) {
  for (const x of $('#tabs').children) x.setAttribute('aria-selected', x.dataset.tab === t);
  for (const x of TABS) $('#' + x).hidden = x !== t;
  if (t === 'safety') safety(); if (t === 'private') guide().catch(x => toast(x.message)); watch(); scrollTo(0, 0);
}
const here = () => TABS.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'now';      /* each tab has its own address, so Back and a refresh work */
$('#tabs').onclick = e => { const b = e.target.closest('button'); if (!b || b.dataset.tab === here()) return; history.pushState(null, '', '#' + b.dataset.tab); tab(b.dataset.tab); };
addEventListener('popstate', () => tab(here()));
"""
CAMERA = """function watch() {
  const want = !document.hidden && s.camera && s.online && !$('#now').hidden;
  if (want === watching) return;
  watching = want;
  if (!want) pic.removeAttribute('src');
  DEMO.camera(want && pic, () => { $('#nopic').hidden = false; set($('#nopic'), "The pictures didn't load. Check your connection."); });
  pic.hidden = !want;
}
pic.onload = () => { $('#nopic').hidden = true; };
"""
PATCH = {   # file -> (old text, new text, how many times) or (first words, last words, new text): everything from the first up to the last
    "app.js": [
        ("await fetch(path,", "await DEMO.ask(path,", 1), ("'api/plate.png?' + Date.now()", "'plate.webp'", 1), ("function watch() {", "document.addEventListener('visibilitychange'", CAMERA), ("$('#tabs').onclick = e =>", "async function load() {", TABS + "\n"),
        ("load(); setInterval(", "load().then(() => tab(here())); setInterval(", 1),
        # nobody may take the pretend alarm for a real one
        ("'FIRE ALARM · Spark Printer' : 'Spark Printer'", "'Pretend alarm · Spark Printer demo' : %s" % json.dumps(TITLE), 1),
        ("'. Go and look, and call the fire department if there is a fire.'", "'. This is pretend: there is no fire. With a real printer: go and look, and call the fire department if there is a fire.'", 1),
        ("'Listening on the demo\\'s microphone.'", "'A pretend microphone. This page can\\'t hear anything.'", 1), ("'. Trying again.'", "'. Start over is on the Safety page.'", 1),
        # the guide is about the installed app, so it says so
        ("This page works the same afterwards.", "The installed app works the same afterwards.", 1), ("refuses the buttons here.", "refuses the app's buttons.", 1), ("This page then gets the picture", "The app then gets the picture", 1),
        ("<li>This page still shows the printer.</li>", "<li>The app still shows the printer.</li>", 1), ("<h3>What this app talks to</h3>", "<h3>What the installed app talks to</h3>", 1),
        ("The page itself is not allowed to load anything from anywhere else.", "This demo talks to none of them.", 1)],
    "index.html": [
        ("<head>\n", "</head>", "HEAD"), ("<body>\n", '<body>\n<div class="demobar" role="note">%s</div>\n' % SAY, 1), ('<section id="alarm"', 'NOSCRIPT<section id="alarm"', 1),
        ("this computer switches off the printer's smart plug.</p>", "the installed app switches off the printer's smart plug.</p>\n      <p class=\"dim honest\">Never tested on a live fire. This version has also not yet watched a real printer or switched a real plug. It is not a certified safety device: keep a real smoke alarm in the room.</p>", 1),
        ('<img src="riser.jpg"', '<img src="riser.webp" width="1800" height="1240" loading="lazy"', 1), ("Our printed frame holds it under the P2S's glass lid.", "Our printed frame holds it under the P2S's glass lid. Ours has never had to go off.", 1),
        ("<code>hardware/blazecut_p2s_riser</code>", '<a href="%s/tree/main/hardware/blazecut_p2s_riser" target="_blank" rel="noopener">hardware/blazecut_p2s_riser</a>' % REPO, 1), ("<code>docs/BLAZECUT_FIRE_SAFETY.md</code>", '<a href="%s/blob/main/docs/BLAZECUT_FIRE_SAFETY.md" target="_blank" rel="noopener">docs/BLAZECUT_FIRE_SAFETY.md</a>' % REPO, 1),
        ('<h1 class="grow">Printer</h1>', '<h1 class="grow">Spark Printer</h1>', 1), ('<div id="toast"', 'AFTER<div id="toast"', 1)],
}
AFTER = f"""<footer class="after">
  <section><h2>What you are looking at</h2><p>The real app's page on a pretend printer, ten times faster than life. Refresh to start the print over.</p><p>There is no Stop button because the app has none. It watches, pauses and resumes; you stop a print on the printer.</p></section>
  <section><h2>What is not proven yet</h2><p>This version has not run a live printer of any model, a real smart plug or a real smoke alarm. We use a bigger version at home with a P2S.</p></section>
  <section><h2>Use it with your own printer</h2><p>Free, and it talks only to addresses on your own network. It needs a Mac or Linux computer with Python. If you like it, a star on GitHub helps other people find it.</p><a class="btn primary" href="{REPO}#try-it-in-three-commands" target="_blank" rel="noopener">How to install it</a></section>
  <p class="small">This page stores nothing and sends nothing. The camera pictures are 3D renders. Not made by or connected with Bambu Lab. <a href="/">Spark OS Lab</a> · <a href="LICENSE.txt">MIT License</a></p>
</footer>
"""
NOSCRIPT = '<noscript><p class="glass">The demo needs JavaScript. <a href="%s">The app\'s page on GitHub</a> has pictures of every screen.</p></noscript>\n' % REPO


def patched(name):
    s = (ROOT / "web" / name).read_text(encoding="utf-8")
    for a, b, c in PATCH[name]:
        if isinstance(c, int):
            assert s.count(a) == c, "%s has changed. Expected %d of: %s" % (name, c, a[:90])
            s = s.replace(a, b)
        else:
            i = s.find(a)
            j = s.find(b, i)
            assert s.count(a) == 1 and j > i, "%s has changed. Can't find: %s ... %s" % (name, a[:60], b[:60])
            s = s[:i] + c + s[j:]
    return s


def head(first):
    org, site = {"@type": "Organization", "@id": SITE + "#org", "name": "Spark OS Lab", "url": SITE}, {"@type": "WebSite", "@id": SITE + "#website", "name": "Spark OS Lab", "url": SITE, "publisher": {"@id": SITE + "#org"}}
    app = {"@type": "WebApplication", "@id": URL + "#app", "url": URL, "name": "Spark Printer browser demo", "description": ABOUT, "image": URL + "card.jpg", "applicationCategory": "UtilitiesApplication", "operatingSystem": "Any",
           "browserRequirements": "Needs JavaScript.", "isAccessibleForFree": True, "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}, "sameAs": REPO, "publisher": {"@id": SITE + "#org"}, "isPartOf": {"@id": SITE + "#website"}}
    m = lambda kind, rows: "\n".join('<meta %s="%s" content="%s">' % (kind, k, html.escape(v)) for k, v in rows.items())
    alt = "Spark Printer in a browser: a pretend printer making a twisted planter"
    return "\n".join(["<head>", '<meta charset="utf-8">', '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">',
                      # the browser itself holds the page to its promise: pictures, style and script from its own address, and no connection to anything
                      '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'self\'; style-src \'self\' \'unsafe-inline\'; img-src \'self\' data:; connect-src \'none\'; base-uri \'none\'; form-action \'none\'">',
                      "<title>%s</title>" % TITLE, m("name", {"description": ABOUT, "theme-color": "#171203", "referrer": "no-referrer"}), '<link rel="canonical" href="%s">' % URL,
                      m("property", {"og:type": "website", "og:site_name": "Spark OS Lab", "og:url": URL, "og:title": TITLE, "og:description": ABOUT, "og:image": URL + "card.jpg", "og:image:type": "image/jpeg", "og:image:width": "1200", "og:image:height": "630", "og:image:alt": alt}),
                      m("name", {"twitter:card": "summary_large_image", "twitter:site": "@sparkoslab", "twitter:title": TITLE, "twitter:description": ABOUT, "twitter:image": URL + "card.jpg", "twitter:image:alt": alt}),
                      '<link rel="icon" href="icon.svg">', '<link rel="stylesheet" href="style.css">', '<link rel="preload" as="image" href="%s">' % first,
                      '<script type="application/ld+json">\n%s\n</script>' % json.dumps({"@context": "https://schema.org", "@graph": [org, site, app]}, ensure_ascii=False, indent=1), ""])


def build(out):
    out = Path(out)
    if out.exists():
        assert not any(out.iterdir()) or (out / "chamber").is_dir(), "%s has other files in it" % out
        shutil.rmtree(out)
    (out / "chamber").mkdir(parents=True)
    d = facts()
    webp = lambda src, dst, q: Image.open(ROOT / src).save(out / dst, quality=q, method=6)
    for h, poses in d["pictures"].items():
        for k in poses:
            webp("demo/chamber_%03d.jpg" % (h * 4 + k), "chamber/%d.webp" % (h * 4 + k), 60)
    webp("demo/plate.png", "plate.webp", 80)
    webp("web/riser.jpg", "riser.webp", 70)
    shutil.copyfile(ROOT / "web/icon.svg", out / "icon.svg")
    shutil.copyfile(ROOT / "LICENSE", out / "LICENSE.txt")                                # .txt, or a browser downloads it instead of showing it
    shutil.copyfile(HERE / "card.jpg", out / "card.jpg")
    note = "/* Made by tools/web_demo/build.py in %s. Don't edit this copy. MIT License. */\n" % REPO
    app = "const DEMO_DATA = %s;\n%s%s" % (json.dumps(d, ensure_ascii=False, separators=(",", ":")), (HERE / "demo.js").read_text(encoding="utf-8"), patched("app.js"))
    for word in ("localStorage", "sessionStorage", "indexedDB", "document.cookie", "sendBeacon", "XMLHttpRequest", "WebSocket", "fetch(", "getUserMedia", "192.168."):
        assert word not in app, "the demo must not contain " + word
    (out / "app.js").write_text(note + app, encoding="utf-8")
    (out / "style.css").write_text(note + "".join(f.read_text(encoding="utf-8") for f in (ROOT / "web/glass.css", ROOT / "web/printer.css", HERE / "demo.css")), encoding="utf-8")
    near = min(d["pictures"], key=lambda h: abs(h - d["done"] * 39))
    page = patched("index.html").replace("HEAD</head>", head("chamber/%d.webp" % (near * 4)) + "</head>", 1).replace("NOSCRIPT", NOSCRIPT, 1).replace("AFTER", AFTER, 1)
    (out / "index.html").write_text(page, encoding="utf-8")
    return out


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    o = build(sys.argv[1])
    print("built %s: %d files, %d KB" % (o, sum(f.is_file() for f in o.rglob("*")), sum(f.stat().st_size for f in o.rglob("*") if f.is_file()) // 1024))
