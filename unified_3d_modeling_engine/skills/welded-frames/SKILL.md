---
name: welded-frames
description: Make a welded frame (machine base, table, stand, rack, trolley) from tubes, flats, angles, I sections and plates as an exact STEP file, with every bar cut to fit, a cut list and a numbered drawing.
---

# Welded frames

A job with `"document_type": "welded_frame"` makes one frame that is welded into one piece. You give each bar by its **middle line** and say what each end is cut to; the engine works out the cuts, finds which bars are the same piece, and writes
the cut list. No Blender runs; a job with a drawing takes about a minute. Example: `jobs/examples/demo-machine-frame-r1.json`. For the steel frame of a building use the `column` and `beam` steps of an IFC job instead.

```json
{"schema_version": 1, "job_id": "stand-r1", "document_type": "welded_frame", "units": "mm", "description": "A small stand",
 "parameters": {"h": 700},
 "frame": {"name": "Stand", "number": "ST-01", "material": {"name": "S235JRH", "density_kg_m3": 7850}},
 "profiles": {"tube": {"shape": "box", "width_mm": 40, "depth_mm": 40, "wall_mm": 3}},
 "members": [
  {"name": "Post", "profile": "tube", "from_mm": [0, 0, 0], "to_mm": [0, 0, {"param": "h"}], "end": {"mitre": "Arm"}},
  {"name": "Arm", "profile": "tube", "from_mm": [0, 0, {"param": "h"}], "to_mm": [400, 0, {"param": "h"}], "start": {"mitre": "Post"}},
  {"name": "Brace", "profile": "tube", "from_mm": [0, 0, 400], "to_mm": [260, 0, {"param": "h"}], "start": {"against": "Post"}, "end": {"against": "Arm"}}],
 "plates": [{"name": "Foot", "thickness_mm": 10, "at_mm": [0, 0, 0], "faces": "z-", "along": "x+", "outline_mm": [[-75, -75], [75, -75], [75, 75], [-75, 75]], "holes": [{"at_mm": [55, 55], "diameter_mm": 11}]}],
 "outputs": {"model": "stand.step", "drawing": true}}
```

## Bars
- `from_mm` and `to_mm` are on the middle line (the middle of the box around the section). A frame 1000 wide outside, of 50 tube, has its lines 950 apart. Put sizes in `parameters` and write `{"expr": "(w-t)/2"}`.
- `start` and `end`: `"square"` (left out: this), `{"mitre": "Other"}`: both bars end in the same point and name each other, or `{"against": "Other"}`: cut to the face of the other bar. End the bar **on the other's middle line**, not on its face.
- A bar's depth points up (along y for an upright bar) until `turn_deg` turns it about itself. This matters for flats, angles, I sections and tubes that aren't square.
- Profiles: `box` and `pipe` (width, depth or diameter, wall), `rectangle` (flat and square bar), `circle`, `angle` (width, depth, wall), `i`, or a name such as `"IPE100"`. The round corners of a box are those of cold formed tube (EN 10219-2)
  unless `corner_mm` says otherwise.

## Plates
`at_mm` lies on the side that touches the frame, `faces` is the way the plate is thick, `along` the way its own x points; its y is to the left of x seen from outside, so for a plate under a frame (`z-`) y runs the other way than in the
top view. Give a gusset a corner where bar and bar meet, and move it half its thickness off the middle.

## What comes out
The STEP file with every bar by its name, `cutlist.csv` (mark, quantity, length over the long points, angle of each cut from square, mass), and the drawing, whose numbers are the marks of the cut list. The result also says how many metres of
each profile are needed, without waste.

## What is checked
Each bar and plate is looked for in the file from the job alone: metal just inside its faces, cuts and holes, none just outside. Nothing goes through anything else, all of it hangs together, and every cut end has metal behind it: read the
warning `only 60% of its end lies on ...`, it means the bar is wider than what it stands on.

## Say so to the user
Welds aren't in the job: no sizes, no symbols, no lengths. The round root inside an angle is left out, and that of an I section isn't checked. Neither strength nor distortion is worked out, so a frame that carries people or loads needs an engineer. The drawing has overall sizes only, not where each bar sits. Not possible yet:
a saddle cut on a round tube, a notch into the side of an I section or an angle, holes in bars, bent tubes, and bars in one line joined end to end with a mitre.
