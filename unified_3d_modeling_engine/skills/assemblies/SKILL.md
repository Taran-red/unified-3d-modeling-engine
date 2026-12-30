---
name: assemblies
description: Put machine parts together (drawn parts, STEP files, standard bolts, nuts, washers, ball bearings) with mates into one STEP file, with every mate, clash, thread and gap measured, a parts list, and an assembly drawing with an exploded view.
---

# Assemblies

A job with `"document_type": "assembly"` places parts by how they fit: this face against that one, this axis in line with that one. No Blender runs. The CAD kernel in the server's
own Python makes the STEP file, with each copy of a part under its own name, and a separate process opens it and measures it.
Examples: `jobs/examples/demo-bearing-unit-r1.json` (25 items), `jobs/examples/demo-drive-set-r1.json` (motor, coupling and gearbox on a base frame).
Read `get_skill("machine-parts")` first: parts drawn in the job use the same features.

Take sizes from the user, a data sheet or a cited standard. Nothing is calculated: not strength, bearing life, bolt load or tightening torque. Say so when it matters.

```json
{"schema_version": 1, "job_id": "two-plates-r1", "document_type": "assembly", "units": "mm", "description": "Two plates bolted together",
 "assembly": {"name": "Two plates", "number": "TP-1"},
 "parts": {
  "Plate": {"number": "TP-2", "material": {"name": "S235JR", "density_kg_m3": 7850}, "features": [
    {"op": "extrude", "name": "Plate", "on": "xy", "from_mm": 0, "to_mm": 10, "shapes": [{"rect_mm": [100, 60]}]},
    {"op": "hole", "name": "Holes", "on": "xy", "from_mm": 10, "into": "-", "at_mm": [[-30, 0], [30, 0]], "for": "M8", "through": true}]},
  "Screw": {"standard": "ISO 4017", "thread": "M8", "length_mm": 35},
  "Nut": {"standard": "ISO 4032", "thread": "M8"}},
 "steps": [
  {"op": "place", "name": "Lower", "of": "Plate"},
  {"op": "mate", "name": "Upper", "of": "Plate", "mates": [
    {"face": {"z": 0}, "against": {"item": "Lower", "face": {"z": 10}}},
    {"axis": {"along": "z", "at_mm": [-30, 0]}, "in_line_with": {"item": "Lower", "axis": {"along": "z", "at_mm": [-30, 0]}}},
    {"axis": {"along": "z", "at_mm": [30, 0]}, "in_line_with": {"item": "Lower", "axis": {"along": "z", "at_mm": [30, 0]}}}]},
  {"op": "bolt", "name": "Bolts", "screw": "Screw", "holes": {"item": "Upper", "along": "z", "diameter_mm": 9, "count": 2},
   "head_on": {"item": "Upper", "face": {"z": 10}}, "nut": {"part": "Nut", "item": "Lower", "face": {"z": 0}}}],
 "outputs": {"model": "two-plates.step", "drawing": true},
 "validation": {"count": {"Screw": 2, "Nut": 2}}}
```

## Parts
Each entry of `parts` is a kind of part; the steps put one or more items of it in. One of:
- `features`: drawn here, as in a part job, with `number` and `material`.
- `from`: a dependency, `"dependencies": {"motor": {"kind": "step", "job": "<a verified part job>"}}` or `{"kind": "step", "path": "..."}` for a STEP file. A part job brings its material along.
- `standard`: `ISO 4014`, `ISO 4017` (hexagon), `ISO 4762` (socket head) with `thread` M3 to M30 and `length_mm`; `ISO 4032` nut, `ISO 7089` washer with `thread`;
  or a deep groove ball bearing by its number, such as `6208`. A bearing that isn't in the list is refused, with the list.

## Steps, in order
| op | What it does |
|---|---|
| `place` | Puts an item at `at_mm`, turned by `turn_deg` {x, y, z}. The first step is one |
| `mate` | Finds the item's place from its `mates` with items before it |
| `bolt` | A screw in each round hole of that size along that axis of an item (`count` must match), its head on a face, with `washer` and `nut` {part, item, face, washer} if given. Without a nut it must reach a threaded hole. Items are called `Bolts 1`, `Bolts 2`, … |

| Mate | Meaning |
|---|---|
| `face` + `against` | The faces look at each other and touch, or stand `gap_mm` apart |
| `face` + `level_with` | The faces look the same way, in one plane or `offset_mm` further out |
| `axis` + `in_line_with` | Two middle lines in one line. `flip` turns the item round when no face says which way |
| `way` + `same_way_as` | A direction (`x+`, `z-`, …) along one of the other item: stops it from turning |

A face is given by where it is **in its own part's coordinates**: `{"z": 40}`; an axis by its direction and its other two coordinates, `{"along": "z", "at_mm": [50, 50]}`. The moved place in the
assembly doesn't matter. An item may be left free to turn about its axis (a shaft): the result lists it under `can_turn`. Left free in any other way, or mates that contradict each other, stops the job and says what is
missing or which two disagree. `turn_deg` of a mate sets the free turn.

## What is checked
The finished file is opened again; nothing is taken from the program that made it.
- `items`: every item there once under its name, and each solid the same as its part. `parts`: the parts list (`parts.csv`) equals what is in the file, with masses.
- `mates`: each measured between the real faces and holes. `clashes`: no two items in each other. A press fit is allowed with `validation.may_clash` [["Shaft", "Hub"]].
- `threads`: each screw ends in a thread or nut of its size, and far enough in. In a part from a STEP file a thread can't be told from a plain hole: that is a warning, tell the user.
- `asked`: your `validation`: `count` {"M12 nut": 8}, `gaps` [{"between": ["Shaft", "Cover"], "mm": 11}] or `at_least_mm`, `size_mm`, `mass_kg`.

Then look at `preview.png` and the drawing. `measured` has the number of items, size, mass, centre of gravity and what can turn.

## The drawing
`"drawing": true` adds one sheet (PDF, PNG, SVG, DXF): front and top view with overall sizes, all items drawn apart with numbers on them, the parts list and a title block. As an object:
```json
"drawing": {"views": ["top"], "sections": [{"name": "A", "across": "y", "at_mm": 0, "whole": ["Shaft"]}], "exploded": true, "paper": "A2", "scale": "1:2",
  "projection": "first", "title_block": {"drawn_by": "...", "revision": "A"}}
```
- A section shows how the inside fits, so ask for one through the shaft. `whole` names items that aren't cut (shafts, pins, keys); bolts, nuts and washers cut along their length never are.
- `exploded` false leaves the drawn-apart view out; then the numbers go on the views. A part that no view shows stops the job and says so: add a section.
- A section exactly along a flat face is refused: move it a little.

Checks: `drawing` (every line of every view on an edge in sight and none missing, hatching only in cut items, each number points at an item of its part, the list equals the file, items really drawn apart),
`drawing_picture` and `drawing_dxf`.
`"glb": true` and `"3mf": true` add all parts in their places, each under its own name. `"dwg": true` beside a drawing needs a converter the user has installed.

## Limits
Up to 2,000 items, but a drawing takes long with many: 25 items take about a minute and a half. Threads are plain cylinders and bearings are simplified inside. No springs, seals, keys, retaining rings, gears or
welds as standard parts: draw them or give a STEP file. An assembly used as a part of another loses the names inside it and has no mass. Whether something can really be put together in that order, or turn all the way
round without hitting, isn't checked. No detail views, no sizes on the drawing except the overall ones.
