---
name: sheet-metal
description: Make a bent sheet metal part (bracket, tray, cover, box) as an exact STEP file with its flat pattern as DXF for the laser or punch, the bend list and a drawing, checked by folding the flat pattern into the part.
---

# Bent sheet metal

A job with `"document_type": "sheet_metal"` makes one part cut from one sheet and bent. You give the first panel and the walls that stand on its edges; the engine works out where walls end beside each other, the notches at the bends, how much
metal each bend takes, and the flat pattern. No Blender runs; a job takes 15 to 40 seconds. Example: `jobs/examples/demo-control-box-r1.json`.

**Ask for what the workshop decides:** the inside radius its tool makes (often about the thickness for mild steel) and, if it has one for this metal, its K factor (`k_factor`). Without one the bends are worked out by DIN 6935, which is meant for
steel; for aluminium, stainless or tight fits say that a trial bend has to come first.

```json
{"schema_version": 1, "job_id": "sensor-bracket-r1", "document_type": "sheet_metal", "units": "mm", "description": "A bracket for a sensor, with a stiffening lip",
 "part": {"name": "Sensor bracket", "number": "SB-10", "material": {"name": "S235JR", "density_kg_m3": 7850}},
 "sheet": {"thickness_mm": 2, "bend_mm": 2},
 "panels": [
  {"name": "Foot", "rect_mm": [80, 50], "cuts": [{"circle_mm": 9, "grid": {"count": [2, 1], "step_mm": [50, 0], "at_mm": [40, 22]}}]},
  {"name": "Back", "on": "Foot", "edge": "top", "length_mm": 70, "cuts": [{"slot_mm": [24, 12], "at_mm": [40, 45], "turn_deg": 90}]},
  {"name": "Lip", "on": "Back", "edge": "left", "length_mm": 14, "turn": "up"}],
 "outputs": {"model": "sensor-bracket.step", "drawing": true},
 "validation": {"size_mm": [80, 50, 70]}}
```

## Panels
- All sizes are **outside** sizes, over the bends, as one measures the finished part. The first panel lies flat with its corner at 0, 0: `rect_mm` [width, height], or `outline_mm` with its corners. The bent part sits with that panel's lower
  side at z = 0.
- A wall: `on` (the panel it stands on, named earlier), `edge`, `length_mm` from the outside corner to its free edge, `angle_deg` how far it is bent from flat (90 when left out, 5 to 135), `turn` `up` or `down`, `bend_mm` for a radius of its own.
- `edge`: `left`, `right`, `top`, `bottom` of a rectangle; for `outline_mm` the number of the side (1 runs from the first corner to the second). On a wall `top` is its free edge, `left` and `right` its ends.
- `from_mm`, `to_mm`: only a part of the edge, in the parent's own coordinate along it. Left out, the wall takes all there is. Two walls on one edge need them.
- **Coordinates on a wall**: u is the parent's coordinate along the edge, so a hole at u = 40 lies opposite one at 40 in the parent; v runs from the outside corner (0) to the free edge (`length_mm`). For a numbered edge u starts at its first corner.
- `turn` is always seen from the upper side of the flat sheet: a lip that goes on turning the same way is `up` on an `up` wall, a Z needs `down`.
- `cuts` go through the sheet: `circle_mm`, `rect_mm` (with `corner_mm`), `slot_mm`, `hexagon_mm`, `polygon_mm`, `path_mm`, each at `at_mm`, or at the places of a `ring` or `grid`. They have to lie inside the flat metal, clear of bends, edges and each other; a cut that opens to an edge belongs in `outline_mm`.

## What the engine does by itself
- Where two walls meet at a corner, both end at the other's bend: the corner stays open by the bend's setback. It isn't closed or welded.
- A wall that ends before its edge does gets a notch, as wide as the thickness (`relief_mm`), that reaches as far again past the bend.
- Refused: a wall shorter than its bend, walls that meet when bent, panels that lie over each other on the flat sheet, cuts in a bend.

## Results
`<model>.step`; `<model>-flat.dxf` in mm at true size, with the closed outlines on `CUT` and the middle of each bend on `BEND UP` or `BEND DOWN`; `bends.csv`; with `drawing` a sheet with the flat pattern, its sizes, numbered bends and the bend table
beside the views of the bent part. `outputs` also takes `glb`, `3mf` and `dwg`. `measured` gives `size_mm`, `flat_mm`, `cut_length_mm`, `mass_kg`.

## Checks
A second program folds the sheet by its own reckoning and looks for metal on both sides of every face, edge, cut and bend of the STEP file; measures each bend's radius, axis and angle; compares every line of the flat pattern with the unfolded part; and
reads the bend list and the drawing back. `warnings` names holes nearer to a bend than 2.5 thicknesses and the radius, and walls shorter than 4 thicknesses, as they may not come out as drawn. Pass them on.

## Limits
- One sheet of one thickness, straight bends of 5 to 135°. No hems, rolled or conical parts, louvres, embossing, threads or countersinks, closed or mitred corners, and no bend across a cut.
- Nothing says whether the machine can make it: tool sizes, bending order, bending force, the smallest radius for the metal and the grain's direction are the workshop's to judge.
- Holes aren't given sizes on the drawing, as they are cut from the DXF. The part isn't nested on a sheet, and can't be a base for a later job.
