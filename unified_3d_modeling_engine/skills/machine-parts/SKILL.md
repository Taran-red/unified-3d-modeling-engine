---
name: machine-parts
description: Make a machine part (housing, bracket, shaft, flange, pipe bend, cover) from sketches and features as an exact STEP file, with every face, hole and rounded edge measured against the job, and its dimensioned workshop drawing.
---

# Machine parts from sketches and features

A job with `"document_type": "part"` makes one solid part, step by step from sketches, as a mechanical designer would. No Blender runs: the CAD
kernel in the server's own Python makes it, and a separate process opens the STEP file and measures it. Example: `jobs/examples/demo-bearing-housing-r1.json`.
Use it for a part of its own. For a building, plant or steel frame, write an IFC job; it can bring the finished part in as a STEP dependency.

Take every size from the user or a cited standard. A bearing seat, a fit or a wall that must carry a load is theirs to decide. Whether the part holds is worked out only when the job has `strength`: read `get_skill("strength-and-pressure")`.

```json
{"schema_version": 1, "job_id": "cover-r1", "document_type": "part", "units": "mm", "description": "Round cover with four screws",
 "parameters": {"seat": 80, "wide": {"expr": "seat + 24"}},
 "part": {"name": "Cover", "number": "C-1", "material": {"name": "S235", "density_kg_m3": 7850}},
 "features": [
  {"op": "extrude", "name": "Plate", "on": "xy", "from_mm": 0, "to_mm": 8, "shapes": [{"circle_mm": {"param": "wide"}}]},
  {"op": "hole", "name": "Screws", "on": "xy", "from_mm": 8, "into": "-", "ring": {"count": 4, "diameter_mm": 92}, "for": "M6", "through": true}],
 "outputs": {"model": "cover.step", "stl": true},
 "validation": {"size_mm": [104, 104, 8], "holes": {"M6": 4}}}
```

## Numbers and planes
- All sizes are mm, angles degrees. Any number may be `{"param": "seat"}` or `{"expr": "seat + 2*wall"}`. Parameters may use earlier ones.
- `on` is the sketch's plane, by the part's own axes: `xy`, `xz` or `yz`. A point `[u, v]` is along the first and then the second letter. The height is on the third axis.
- Every feature has a `name` of its own. Findings and the hole list use it.

## Shapes in a sketch
One of `circle_mm` (diameter), `rect_mm` [u, v] (with `corner_mm` radius), `slot_mm` [length over all, width], `hexagon_mm` (across the flats), `polygon_mm` (corners), or
`path_mm` (corners and arcs `{"through": [u, v], "to": [u, v]}`, closed by itself). `at_mm` is its middle, `turn_deg` turns it. Instead of `at_mm`, `ring`
{count, diameter_mm, start_deg} or `grid` {count [nu, nv], step_mm [du, dv]} repeats it. `"cut": true` takes the shape out of the others in the same sketch.

## Features, made in order
| op | What it does |
|---|---|
| `extrude` | `shapes` from `from_mm` to `to_mm` on the third axis (`to_mm` is the greater) |
| `revolve` | `shapes` round an `axis` (x, y or z) that lies in the plane, at `axis_at_mm` on the plane's other axis; `angle_deg` for less than a full turn, half to each side of the sketch |
| `loft` | From shape `start` at `from_mm` to `end` at `to_mm`, straight between them; both the same kind |
| `sweep` | A round bar of `diameter_mm` along `path_mm` (3D points) with bends of `bend_mm` (radius at the centre line); `bore_mm` makes it a tube |
| `hole` | From `from_mm` going `into` "+" or "-" at `at_mm` [[u, v], ...], `ring` or `grid`. One of `diameter_mm`, `for` (a clearance hole: "M12", `fit` close, normal or loose) or `thread` ("M6": the drill, with `thread_mm` deep). `depth_mm` or `"through": true`. Also `counterbore` {diameter_mm, depth_mm} or `countersink` {diameter_mm, angle_deg} |
| `fillet`, `chamfer` | `radius_mm` or `size_mm` on the `edges` that match, and `count`: how many they are |
| `shell` | Hollows the part out, leaving `wall_mm`; `open` lists the flat faces to leave open, e.g. `[{"z": 40}]` |
| `mirror` | Adds the part's mirror image `across` x, y or z (at `at_mm`) |

`mode` of extrude, revolve, loft and sweep: `add` (as written when left out), `cut`, or `common` (keep only what both have). The first feature adds.

**Choosing edges.** `edges` takes what is true of them all: `along` "z" (straight edges in that direction), `at` {"z": 15} (lying wholly at that height), `circle_mm` (round edges of
that diameter), `within_mm` [[x, y, z], [x, y, z]] (inside that box). `count` guards against taking one edge too many: when it is wrong, the message says how many there are.
Round edges late, after the features that make or cut them.

## What is checked
The finished file is compared with the job by maths of its own, not by the program that made it.
- `solid`: one sound, closed solid. `faces`: points just inside and outside every face of the file must be solid and empty in the job too.
- `features`: points either side of every surface the job describes, feature by feature. A hole 0.1 mm too wide or a missing pocket is named.
- `edges`: each rounded or cut-off edge is one the job asks for and has its size. `not_measured` names edges that an earlier rounding or cut had made: their size wasn't measured, so say so. `holes`: every hole has its diameter, place and direction.
- `asked`: your `validation`: `size_mm`, `volume_mm3` (to 0.1 %), `mass_kg` (to 0.5 %, needs `density_kg_m3`), `holes` {"M12": 4, "M6 thread": 4, "62": 1}.
  Put in the figures the user gave, not ones read off the result.
- `stl`: with `"stl": true` the file for a printer is read back: closed, the right way out, the solid's size. `print` (in `validation`): can a 3D printer make it? Read `get_skill("3d-printing")`.
- `"glb": true` and `"3mf": true` add the part for a web browser and as 3MF for a printer; both are read back and measured against the solid. `"dwg": true` beside a drawing adds it as DWG.

Then look at `preview.png` (front right, back left, front, above). `measured` in the result has size, volume, area, mass and centre of gravity; `holes.csv` lists every hole.

## The drawing
`"drawing": true` in `outputs` adds a dimensioned sheet: `drawings.pdf`, `drawings.png`, `drawing-part.svg` and `drawing-part.dxf` (real size, layers by kind of line).
The sizes come from the features, so give each feature the numbers you want to read on the sheet. Instead of `true`, an object with any of:
```json
"drawing": {"views": ["front", "top"], "sections": [{"name": "A", "across": "y", "at_mm": 0}], "projection": "first", "paper": "A3", "scale": "1:1",
  "general_tolerance": "ISO 2768-m", "finish": "Ra 3.2", "edges": "Break sharp edges", "title_block": {"drawn_by": "...", "revision": "A"},
  "tolerances": [{"of": "Seat", "fit": "H7", "ra_um": 1.6}, {"of": "Plate", "size": "z", "plus_mm": 0.1, "minus_mm": 0.1}]}
```
- `views`: front, back, left, right, top, bottom. One view and a section often say it all: a turned part needs its section along the axis.
- `tolerances`: `of` names a feature, `size` says which of its sizes (x, y, z, diameter, hole, radius, chamfer) when it has several. They are the user's to decide: never make up a fit.
- `paper` and `scale` are chosen when left out. `hidden` draws dashed edges (on by itself when there is no section), `picture` false leaves out the small 3D view.
- A size that no chosen view can show stops the job and says which view or section to add. A section that runs exactly along a flat face is refused: move it a little.

Checks: `drawing` (every line lies on an edge in sight and every edge in sight has its line, hatching only in cut material, every number measured on the solid, every place, round shape, hole and
rounding given once and none twice, nothing overlaps), `drawing_picture` and `drawing_dxf` (what is in the SVG is in them). When the sheet can't give all sizes of a feature
(a loft, a sweep, a path with arcs, corners that later features cut) it says so in words, and the result has it under `warnings`: tell the user.

## Limits
Drawings have one sheet per part, no detail views, no form and position tolerances (flatness, true position) and no welding symbols.
Threads are data and a drilled hole, not a modelled helix. No free-form surfaces, drafts, ribs as a step of their own (extrude them), gear teeth or text. Fillets have one radius
along an edge. A loft is straight and between like shapes. Sweeps are round bars and tubes. One part per job; to put parts together, read `get_skill("assemblies")`.
