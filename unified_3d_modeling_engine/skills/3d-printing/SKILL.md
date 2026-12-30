---
name: 3d-printing
description: Design a machine part so that a filament 3D printer can make it and it fits what it goes on (clearances, screws into plastic, heat-set inserts, nut pockets, bearing seats, snap arms, holes without supports), with every wall, gap, hole, overhang and the bed measured on the finished STL.
---

# Parts for a 3D printer

A printed part is a `machine-parts` job (read `get_skill("machine-parts")` first) with an STL and a print check. Example: `jobs/examples/demo-sensor-bracket-r1.json`.

```json
"outputs": {"model": "bracket.step", "stl": true},
"validation": {"print": {"material": "PETG", "nozzle_mm": 0.4, "bed_mm": [220, 220, 250], "up": "z", "supports": false}}
```
`"print": true` means PLA, a 0.4 mm nozzle, z up, supports allowed, bed not checked. Ask the user for the printer's bed, the material and whether supports are fine; ask for the
**measured** size of anything that goes into the part (bearing, magnet, sensor): real parts often differ from their name.

## What is measured
- `stl` (whenever there is an STL): the file is closed, the right way out, one body, the size and volume of the solid, and round holes lose at most 0.02 mm to straight pieces.
- `print`: fails for a wall under 2 nozzle widths (TPU 1.5), a gap under 0.2 mm (PETG 0.25, TPU 0.4), a hole under 1 mm, a part larger than the bed, and for anything that needs
  supports when `supports` is false. It warns for weak walls, holes under 3 mm (they come out small), lying holes from 5 mm (their top sags), a support on a face with a fit, and
  a tall thin part. `supports_mm2` is the area that hangs in the air, `best_up` the way up with least of it.
- Pass the warnings on. Not checked: strength, warping, how the layers hold together, slicer settings, the time it takes. Strength is weakest across the layers (roughly half to two thirds).

The numbers below are starting points for a 0.4 mm nozzle, 0.2 mm layers and a tuned printer, collected from published guides and trials. **The user's own trials come first.** For a fit
that matters, offer a small test piece: only the joint, in steps of 0.05 mm, printed the same way up.

## Clearance, per side (a hole is wider by twice this)
| Joint | PLA |
|---|---|
| Press fit, pin into hole | -0.05 to 0 |
| Snug, for placing | 0.10 to 0.15 |
| Comes apart by hand | 0.15 to 0.20 |
| Slides, or turns on a pin put in later | 0.20 to 0.30 |
| Drop-in lid | 0.30 to 0.50 |
| Printed in place, moving: sideways / upwards | 0.30 / two layers (0.4) |

PETG: 0.05 more. TPU: 0.10 to 0.15 more, no press fits. Unknown printer: 0.25 to 0.50. Say in the reply whether a number is per side or on the diameter.

## Screws, nuts, bearings (diameters in mm)
| | M2 | M2.5 | M3 | M4 | M5 | M6 |
|---|---|---|---|---|---|---|
| Way through (ISO 273 medium; add 0.1 to 0.2) | 2.4 | 2.9 | 3.4 | 4.5 | 5.5 | 6.6 |
| Screw cut into plastic, upright hole (PLA) | 1.85 | 2.3 | 2.7 | 3.55 | - | - |
| Heat-set insert, hole (common straight type) | 3.2 | - | 4.0 | 5.7 | 6.5 | - |
| ... insert length; make the hole 1 mm deeper | 3.0 | - | 5.7 | 8.1 | 9.5 | - |
| Nut pocket across the flats: nut + 0.2 to 0.3 | 4.0 | 5.0 | 5.5 | 7.0 | 8.0 | 10.0 |

- Ask which insert: other families need other holes. Wall round an insert at least 1.6 mm, round a screw in plastic 1.2 to 1.6 mm. Screw at least two diameters deep.
- Threads: from M8 up they can be printed, below use an insert, a nut or a tap. `thread` in a job is data and the drill's hole.
- Bearing pressed in by hand: measured diameter + 0.15 to 0.30. Magnet: measured + 0.2 (PETG 0.3), depth + 0.05.

## Shape
- Put the largest flat face on the bed. Faces up to 45 degrees from upright carry themselves: use a chamfer, not a rounding, on edges that look down.
- A lying hole gets a pointed roof: the circle, and a triangle cut from its two 45-degree points (0.707 r to each side, 0.707 r up) to a tip 1.414 r above the middle.
- Walls in whole lines: 0.9, 1.35, 1.8 mm. A foot narrower than a tenth of the height wobbles. Chamfer the edges on the bed 0.4 to 0.6 mm, except on feet under 3 mm wide.
- Keep fits and seats upright and off supports. Lay an arm that bends so that it bends within a layer, never across the layers.

## Snap arm
For an arm of length L, root thickness t and hook depth y: stretch = 1.5 y t / L2 for one thickness, y t / (1.09 L2) when it tapers to half. Keep it under, for a snap used once / often:
PLA 2 % / 1.2 %, PETG 3 % / 1.8 %; half of that when it bends across the layers. So L = sqrt(y t / (1.09 x stretch)): y 0.8, t 1.8 to 0.9, PLA used often gives 10.5 mm.
Arm at least 5 mm wide, tip at least 0.9 mm, L at least 5 t, root rounded with 0.6 t, 30 degrees on the way in, 45 on the way out (90 never lets go), 0.3 mm free at its sides.
PLA under constant load creeps, and softens from about 50 C: use PETG for what stays bent. This is a rule of thumb, not a strength calculation: say so and suggest a trial print.
