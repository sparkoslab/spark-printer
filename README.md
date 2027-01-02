# Spark Printer

[![CI](https://github.com/sparkoslab/spark-printer/actions/workflows/ci.yml/badge.svg)](https://github.com/sparkoslab/spark-printer/actions/workflows/ci.yml) [![License: free for personal use](https://img.shields.io/badge/license-PolyForm_Noncommercial_1.0.0-blue)](LICENSE) [![Commercial use: paid license](https://img.shields.io/badge/commercial_use-paid_license-orange)](COMMERCIAL_LICENSE.md)

Watch, steer and guard a Bambu Lab printer from your own computer, with the cloud switched off.

No account and no app store. It talks only to addresses on your own network. The demo needs Python and nothing else.

**[Try it in your browser](https://sparkoslab.github.io/demo/printer/)**, nothing to install: a made-up printer. Pause it, jam it, set off a pretend smoke alarm.

![Spark Printer](docs/desktop.jpg)

## Try it in three commands

No printer needed. A demo printer runs a made-up print, ten times faster than life.

```bash
git clone https://github.com/sparkoslab/spark-printer
cd spark-printer
python3 server.py
```

Open <http://localhost:8331>. Python 3.9 or newer and git are all it needs. On Windows, type `py` where it says `python3`. If that port is taken, add `--port 18331`.

> **Tested on Windows and Linux by GitHub's machines** on January 2, 2027, with Python 3.9 and 3.15 ([the run](https://github.com/sparkoslab/spark-printer/actions/runs/53331546750)): the commands above word for word, the page, Ctrl-C and the app's own tests, except those that need a browser, an extra package or another system. It happens again after every change. On macOS so far only on our own Mac, with Python 3.9 and 3.14.
>
> **Tried:** the demo, on a Mac (Python 3.9) and in a bare Linux container (Python 3.14), clicked through in Chromium and in WebKit, the engine Safari uses. **Not proven yet:** a live printer of any model, a real smart plug, a real smoke alarm, a real phone, a person at a real Windows computer.

## What it does

- Live camera, straight from the printer
- Layer, percent, time left and when it will be done
- Nozzle, bed and chamber temperatures
- Every AMS spool: color, material and how much is left
- The picture of the plate, taken out of the print file
- Pause, resume, four speeds, three fans and the light
- **Fire watch:** cuts the printer's power through a smart plug when a smoke alarm sounds or the temperatures go wrong
- **AMS guard:** taps Resume after a false AMS jam, and keeps an identical spool ready to take over
- A page called **Keep it private**: six steps, with ready-made firewall rules, that keep print files, camera and status inside your home

![Keep it private](docs/private.jpg)

## Fire watch

![Safety](docs/safety.jpg)

In the demo, open **Safety** and press **Sound a smoke alarm**. For your own printer, add the parts you have to `config.json`:

```json
"fire": {
  "plug": {"type": "shelly", "host": "the plug's address"},
  "ear": "mic"
}
```

| Part | What it is |
|---|---|
| `plug` | The smart plug the printer is plugged into. `shelly` (Plus, Pro, Gen3 and newer), `shelly1` (first generation) or `tasmota`. No password on the plug, and rated for the watts on your printer's label. Add `"auto_cut": false` if it should only cut when you press the button. |
| `ear` | A microphone that listens for a smoke alarm's three-beep signal. `"mic"`, `"mic:NAME"`, or the `rtsp://` address of a camera at home. Needs ffmpeg. No sound is kept or sent. |
| Your own detector | Any smoke detector or home system that can call a web address. Start with `--lan`: it prints the address to call. |

It cuts the power when:

- a smoke alarm is heard for two full rounds, about 7 seconds, or a detector calls
- the nozzle passes 608°F, the bed 248°F or the chamber 158°F (higher if the printer was told to go higher)
- the nozzle is 45°F hotter than it was told, hotter than its filament allows, and still climbing for 30 seconds
- a heater climbs for a minute although it is off

Then it asks the plug whether it is really off. If not, it keeps trying for two minutes and says so on the page.

**Try it before you trust it.** Call the detector's address with `&test=1`, press **Cut the power** once with nothing printing, and press the test button on your smoke alarm. That last one does cut the power.

**What it can't do:** put out a fire, call anyone or send a message to your phone. It needs this computer, your network and the plug to work. An alarm that uses the low 520 Hz sound isn't heard. It is not a certified safety device, so keep a real smoke alarm in the room.

**The part that puts a fire out** is a tube that needs no power at all: [a printed 2.7 in riser for the P2S](docs/BLAZECUT_FIRE_SAFETY.md) holds a BlazeCut T045FK under the glass lid. STL, STEP and the source are in [`hardware/blazecut_p2s_riser`](hardware/blazecut_p2s_riser).

![The riser](docs/riser.jpg)

## AMS guard

```json
"ams": {"auto_resume": true, "backup": true}
```

- **`auto_resume`**: sometimes the AMS can't pull a filament back (error 0700-8004) although nothing is stuck, and the print waits for a tap on Resume. This taps it after 30 seconds, twice at most. Not when another error is showing, the bed has cooled, or the fire alarm is on.
- **`backup`**: if an identical spool is loaded, it makes sure the printer's own Filament Backup is switched on.

A spool can also jam at its very end, where Filament Backup can't help. For a job that needs more than one spool, plan the change before you print:

```bash
python3 -m spark_printer.spool_swap job.gcode.3mf --has 270 --backup 1000
```

It has Bambu Studio on your computer slice the job again with a change to the second spool while the first still has 50 g on it, then checks that nothing else changed. For files sliced in Bambu Studio with one filament. It doesn't send anything to the printer.

Printer stopped with a longer code? [Look up 75 Bambu Lab fault codes in plain words](https://sparkoslab.github.io/guides/bambu-lab-fault-codes/).

## Use your own printer

1. On the printer's screen turn on **LAN Only**, then **Developer Mode**. The app's own guide shows where they are on each model.
2. Copy `config.example.json` to `config.json` and fill in the printer's address, serial number and access code. All three are on the printer's screen.
3. Start `python3 server.py` again. To go back to the demo printer, add `--demo`.

X1, P2S and H2 printers send video, so this computer also needs [ffmpeg](https://ffmpeg.org/). P1 and A1 printers don't need it.

To open it on your phone, start it with `python3 server.py --lan`. It prints an address with a key in it. Never open it to the internet.

## What it can't do

- It doesn't slice, send, start or cancel prints. Use your slicer and the printer's screen for that.
- Pause, resume, speed, fans, light and Filament Backup are the only commands it knows. There is no way to send raw G-code through it.
- A spool without a Bambu chip shows no amount, because the printer doesn't know it either.
- The time left is the printer's own number.

## How far it is tested

We use a bigger version of this at home with a P2S. This public version is a clean rewrite. It has not yet run a live printer of any model, a real plug or a live microphone.

| | At home | This version |
|---|---|---|
| Status, buttons, camera | Every day | Pretend printer, and reports recorded from a P2S |
| Fire watch | Running; has never had a real fire | Pretend plugs, made-up runaways and alarms |
| Smoke ear | Recognizes a recording of our real alarm's test button | The same answer as ours on 28 recordings: that alarm at several volumes with fan noise mixed in, made-up sounds, and 20 minutes of a normal room without a false alarm. Both miss an alarm that is drowned out by noise |
| Auto-resume | Running; no false jam has come up since | Replays of what happened on a P2S |
| Planned spool change | One real 12-hour print | The same layer and grams as that print, sliced with Bambu Studio 2.7 |
| Riser | Printed and installed on one P2S; never set off | The same parts |

The printer signs its own certificate, so the app can't prove it is talking to your printer and not to something pretending to be it. While the video camera is on, the access code is visible in this computer's process list, and so is a password in the `ear` address. Run it on a computer and network you trust.

```bash
python3 -m unittest discover tests
python3 tools/web_demo/build.py out/     # rebuild the browser demo (needs Pillow)
```

The browser tests also need `pip install playwright` and `playwright install chromium`; without them they are skipped. `tests/test_web_demo.py` asks the browser demo and the real server the same questions and compares the answers. It needs Node and Pillow.

## Part of Spark OS

It works alone, and with the other [Spark OS Lab](https://sparkoslab.github.io) apps: `spark-os install printer`.

| | |
|---|---|
| **Start here** | [Spark OS](https://github.com/sparkoslab/spark-os): one command and one page for everything below |
| **Home** | [Home](https://github.com/sparkoslab/spark-home) lights, plugs, climate · [Cams](https://github.com/sparkoslab/spark-security-cams) every camera on one page · [Eye](https://github.com/sparkoslab/sparks-eye) weather, earthquakes and aircraft on one map · [VPN](https://github.com/sparkoslab/spark-vpn) a private way into your home |
| **AI** | [Voice](https://github.com/sparkoslab/spark-voice) talk to your own model · [Cortex](https://github.com/sparkoslab/spark-cortex) one memory for every model · [Room](https://github.com/sparkoslab/spark-room) agents that settle objections before they act · [Switch](https://github.com/sparkoslab/spark-switch) one address for all your models |
| **Every day** | [Orders](https://github.com/sparkoslab/spark-orders) deliveries from your own mailbox · [GPS](https://github.com/sparkoslab/spark-gps) maps and directions that work offline · [Auto](https://github.com/sparkoslab/spark-auto) your car in 3D · [Stream](https://github.com/sparkoslab/spark-stream) your own films and music · [Remote](https://github.com/sparkoslab/spark-remote) your phone as a trackpad |
| **3D printing** | [Printer](https://github.com/sparkoslab/spark-printer) watch and steer a Bambu Lab printer · [Glow](https://github.com/sparkoslab/spark-gridfinity-glow) drawers that light up · [Labels](https://github.com/sparkoslab/spark-labels) two-color drawer labels · [AMS Stacker](https://github.com/sparkoslab/spark-ams-stacker) two AMS units over a P2S |
| **Build it** | [Glass Orb V1](https://github.com/sparkoslab/spark-orb-v1) a glass orb for your desk · [Dual Rack](https://github.com/sparkoslab/spark-dual-rack) a tower for two small AI computers |

Found it useful? A star helps other people find it. Something broken? [Open an issue](https://github.com/sparkoslab/spark-printer/issues), and leave your serial number and access code out of it.

**Want more zero-support workshop prints and tracking sheets?** See our [homelab & desk 3D print packs](https://sparkoslab.github.io/prints/), the printable [3D Print Log Book](https://sparkoslab.github.io/kits/#log-book), and all [Spark OS Lab Field Guides & Kits](https://sparkoslab.github.io/kits/).

## License

**Free for personal use**: your home, your home lab, learning and hobby projects, under the [PolyForm Noncommercial License 1.0.0](LICENSE). **If you use it to make money, you need a paid license**: [what counts, and how to get one](COMMERCIAL_LICENSE.md) ([sparkoslab.github.io/licensing](https://sparkoslab.github.io/licensing/)).

Everything up to commit [`6473ed4`](https://github.com/sparkoslab/spark-printer/tree/6473ed4) came out under MIT, and those copies stay MIT.

The camera pictures in the demo are 3D renders. Not made by or connected with Bambu Lab.
