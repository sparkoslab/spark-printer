# A fire tube in the Bambu Lab P2S

A [BlazeCut](https://www.blazecut.com) T045FK is a sealed plastic tube filled with a fire-fighting liquid. At about 268°F (131°C) it bursts at the hottest spot and sprays there. It needs no power, no wire and no app. This frame, 2.7 in tall, holds it above the print, under the P2S's own glass lid.

![The frame, the tube and the glass lid](riser.jpg)

> **Read this first.** We are not fire engineers and nobody has certified this. We printed the frame and installed it on our own P2S. **We have never set one off**, so nobody knows how well it stops a real fire in this printer. BlazeCut itself says the tube does not put out every fire. Keep a smoke alarm in the room and an extinguisher near the door, and don't leave a print running that you wouldn't leave without the tube.

## Two layers

| | What it does | What it needs |
|---|---|---|
| **1. The tube** | Sprays the fire | Nothing |
| **2. Fire watch** in Spark Printer | Switches the printer's power off when a smoke alarm sounds or the temperatures go wrong | This app running, a smart plug, your network |

Layer 2 also helps layer 1. BlazeCut wants a closed space without strong air flow, and a printer without power has no fans running.

## Why a frame

In a stock P2S there is no flat, straight 18.9 in path that the toolhead, the cable chain, the filament tube or the bed never cross, and the tube may only lie flat. So it goes corner to corner in a closed frame above the old glass line.

| | |
|---|---|
| Height | 2.74 in (69.5 mm) |
| Lowest part of the frame over the chamber | 1.30 in above where the glass used to sit |
| Tube to glass | 0.26 in. The lid never presses on the tube |
| Ties | 2, 17.0 in apart. BlazeCut allows 20 in |
| Tube overlap with the frame, checked for tubes 18.5 to 19.2 in long | none |

**How much it protects:** BlazeCut's table gives 2.8 ft³ (0.08 m³) for the 11 in tube and 6.4 ft³ (0.18 m³) for the 20.9 in one. The 18.9 in T045 isn't in the table we have. Measure your printer's inside with the frame on, and ask BlazeCut if you want to be sure.

## Print it

Files are in [`hardware/blazecut_p2s_riser`](../hardware/blazecut_p2s_riser): STL to print, STEP to change, and `riser.py`, which makes both.

| Piece | How many | Supports |
|---|---|---|
| `front_left` (round window for the gauge) | 1 | Tree, under the shelf and in the gauge pocket |
| `back_right` (the other shelf) | 1 | Tree, under the shelf |
| `front_right`, `back_left` | 1 each | None |
| `key` | 4 | None |

- 0.20 mm layers, pieces the way they come in the file. Two corners fit on one plate. All together about 500 g and 14 hours.
- **Ours is PLA.** If you print ABS or ASA the chamber gets warm enough to soften PLA. Use PETG or ASA for the frame then.
- For the P2S only. Other printers have another rim.

## Install it

Wear eye protection. The tube is always under pressure: don't cut, drill, kink or drop it, and never unscrew its ends.

1. Let the printer cool, switch it off and lift the glass lid off.
2. Break the support away under the two shelves, out of the gauge pocket, and out of the shallow groove under each shelf. A cable tie has to go through that groove.
3. Set the four corners on the ledge where the glass sat. The **window goes front left**, the **other shelf back right**. The square corners are at the front, the round ones at the back. The frame must sit flat and not rock.
4. Drop a key into each of the four bow-tie slots.
5. Hold the tube with the **gauge toward the front left**. Slide the gauge end into its pocket until it stops, then lower the other end onto the back right shelf. That end has 0.4 in to spare on purpose.
6. Put one of BlazeCut's own ties around the metal end at each shelf: down one slot, through the groove, up the other. Snug, not crushing. Never use bare steel ties or clamps: they pass heat into the tube and can set it off.
7. Read the gauge through the window. The needle should be in the green.
8. **Before the first print, power on and move the head slowly to all four corners and the bed all the way up.** Nothing may touch the frame, the ties or the tube, and the white filament tube must not catch. We took its height from another riser's maker (it clears 27 mm there) and did not measure it.
9. Put the glass lid on top, inside the raised edge. Put BlazeCut's warning sticker on the outside.

Don't put an AMS or anything else on the lid while the frame is in.

## Look after it

- Read the gauge once a month, with the printer at its usual temperature. The pressure goes up and down with the heat, and that's normal. BlazeCut asks for a look every one to three months.
- The tube is made for up to 194°F (90°C) around it. BlazeCut gives five years of warranty.
- It works once. A tube that lost its pressure has to be replaced.

## If it goes off

1. Get everybody out and call the fire department if there is fire or smoke. Don't open the printer to look: that lets air in.
2. Cut the power at the plug or the breaker, not at the printer.
3. Air the room well. In a fire the liquid breaks down into toxic, acidic gases, so don't breathe them.
4. Don't use the printer again before it has been cleaned and checked.

## Where the numbers come from

- Tube: BlazeCut's manual UM-TSRFK-2506 for the T Series R with FK-5-1-12.
- Outline: Bambu Lab publishes no drawing, so we measured two risers that P2S owners already print, [2792543](https://makerworld.com/models/2792543) and [3099056](https://makerworld.com/models/3099056) on MakerWorld. They agree within 0.03 in at the front and sides and 0.13 in at the back. No geometry was copied.
- Our own checks: `checks.json`, written by `riser.py`.

Not made by or connected with BlazeCut or Bambu Lab.
