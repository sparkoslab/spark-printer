# Spark Printer

Watch and steer a Bambu Lab printer from your own computer, with the cloud switched off. No account, no app store, nothing to install besides Python.

![Spark Printer](docs/desktop.jpg)

## Try it in three commands

No printer needed. A demo printer runs a made-up print, ten times faster than life.

```bash
git clone https://github.com/sparkoslab/spark-printer
cd spark-printer
python3 server.py
```

Open <http://localhost:8331>. Python 3.9 or newer is all it needs. If that port is taken, add `--port 18331`.

## What it does

- Live camera, straight from the printer
- Layer, percent, time left and when it will be done
- Nozzle, bed and chamber temperatures
- Every AMS spool: color, material and how much is left
- The picture of the plate, taken out of the print file
- Pause, resume, four speeds, three fans and the light
- A page called **Keep it private**: six steps, with ready-made firewall rules, that keep print files, camera and status inside your home

![Keep it private](docs/private.jpg)

## Use your own printer

1. On the printer's screen turn on **LAN Only**, then **Developer Mode**. The app's own guide shows where they are on each model.
2. Copy `config.example.json` to `config.json` and fill in the printer's address, serial number and access code. All three are on the printer's screen.
3. Start `python3 server.py` again. To go back to the demo printer, add `--demo`.

X1, P2S and H2 printers send video, so this computer also needs [ffmpeg](https://ffmpeg.org/). P1 and A1 printers don't need it.

To open it on your phone, start it with `python3 server.py --lan`. It prints an address with a key in it. Never open it to the internet.

## What it can't do

- It doesn't slice, send, start or cancel prints. Use your slicer and the printer's screen for that.
- The six buttons and sliders are the only commands it knows. There is no way to send raw G-code through it.
- A spool without a Bambu chip shows no amount, because the printer doesn't know it either.
- The time left is the printer's own number.

## How far it is tested

We use a bigger version of this at home with a P2S. This public version is a clean rewrite. It was checked against a pretend printer (status, buttons, camera, files, wrong code, lost connection) and against reports recorded from a P2S. It has not yet run a live printer of any model. If yours does something odd, open an issue, and leave your serial number and access code out of it.

The printer signs its own certificate, so the app can't prove it is talking to your printer and not to something pretending to be it. While the video camera is on, the access code is visible in this computer's process list. Run it on a computer and network you trust.

```bash
python3 -m unittest discover tests
```

The browser tests also need `pip install playwright` and `playwright install chromium`; without them they are skipped.

MIT. The camera pictures in the demo are 3D renders. Not made by or connected with Bambu Lab.
