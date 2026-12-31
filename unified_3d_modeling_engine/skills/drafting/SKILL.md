---
name: drafting
description: Draw a 2D DXF drawing from a job (layers, blocks with attributes, texts, hatches, dimensions), or change a DXF file that somebody else made while everything else in it stays as it is, with a list and a picture of what changed.
---

# Drafting in 2D

A job with `"document_type": "drafting"` writes one DXF file. Without a `base` it draws a new drawing; with one it changes a copy of that file. No Blender runs; a job takes about ten seconds.
Examples: `jobs/examples/demo-shop-plan-r1.json` (a workshop's floor plan), `jobs/examples/demo-shop-change-r1.json` (a change to it).

For the plans, sections or part drawings of a 3D model, don't draft them by hand: the model's own job makes them, also as DXF. Drafting is for drawings that have no model, and for files the user already has.

## Change a file
1. `query_dxf(path=...)`: its units aren't said there, so ask if they matter; its layers, blocks with their attributes, texts and extent are. Read names from it; never guess them.
2. `query_dxf(path=..., select={...})` with the choice you mean to use. Look at what it found, and make the choice narrower until it is what the user means.
3. Write the job with that `select`, and the count as `expect`. If the file holds another number, nothing is changed and the job says what it found.

```json
{"schema_version": 1, "job_id": "hall-3-move-r1", "document_type": "drafting", "description": "Hall 3: the lathe 1.2 m to the east, a second mill, revision B",
 "dependencies": {"plan": {"kind": "dxf", "path": "C:/drawings/hall-3.dxf"}}, "base": "plan",
 "layers": [{"name": "Revision B", "color": 6, "lineweight_mm": 0.35}],
 "features": [
  {"id": "lathe", "op": "move", "select": {"block": "Lathe", "window": [3000, 12000, 9000, 16000]}, "by": [1200, 0], "expect": 1},
  {"id": "mill", "op": "copy", "select": {"handle": "2F4"}, "by": [5700, 0], "expect": 1},
  {"id": "mill-tag", "op": "set_attribute", "select": {"block": "Mill", "window": [30000, 13000, 31000, 14000]}, "tag": "TAG", "value": "M-203", "expect": 1},
  {"id": "note", "op": "replace_text", "select": {"text": "*as delivered*"}, "find": "as delivered", "replace": "as moved", "expect": 1},
  {"id": "rev", "op": "set_attribute", "select": {"block": "Title", "space": "paper"}, "tag": "REV", "value": "B", "expect": 1},
  {"id": "bench", "op": "polyline", "layer": "Revision B", "points": [[10000, 1200], [14000, 1200], [14000, 2000], [10000, 2000]], "closed": true}],
 "outputs": {"model": "hall-3-b.dxf"}}
```

- Changes: `move` and `copy` (`by`, and `times` for a row), `rotate` (`about`, `angle_deg`, anticlockwise), `delete`, `change_layer`, `replace_text`, `set_attribute`, `rename_layer` (`from`, `to`). They run one after another, so a
  later one can choose what an earlier one made.
- `select` takes `layer`, `type` (`LINE`, `INSERT`, `TEXT`...), `block`, `text` (`*` stands for anything), `handle`, `window` ([x0, y0, x1, y1]; the whole thing has to be in it, a block, text or dimension by the point it is placed by) and
  `space` (`model` or `paper`). A thing has to fit all that is given.
- The user's file is never written to: the result is a new file. It comes with `changes.csv` and a picture of the changes: red as it was, green as it is now, grey for the rest. Show it to the user.
- Lines, polylines, circles, arcs, texts, solid areas and blocks that the file has can be added too.

## Draw a new one
- `units` (`mm`, `cm`, `m`, `in`, `ft`), `layers` (`name`, `color` 1 to 255, `linetype`, `lineweight_mm`), `blocks`, `features`. Draw at full size: 1 unit is 1 mm in the building.
- `line`, `polyline` (a point `[x, y, bulge]` bends the piece after it; bulge = tan of a quarter of its angle, 1 is a half circle), `circle`, `arc`, `text` (`height` in the drawing's units: 2.5 mm on paper at 1:100 is 250), `hatch`, `dimension`, `insert`.
- **Draw areas (`hatch`) first**: things lie on one another in the order they are written.
- Put what comes more than once in a block, and what differs between them (a tag, a door number) in its `attributes`. What a block has on layer 0 takes the layer it is inserted on.
- `dimension`: `from`, `to`, a point `line_at` the dimension line goes through, `direction` (`horizontal`, `vertical`, `aligned`), `text_height`, `decimals` (0 when left out). The number is measured, never typed. Keep 2.5 or more text
  heights between two dimension lines.
- `pattern`: `ANSI31` (slanting lines) and others; `scale` 1 has them as close as on paper at 1:1, so take about the drawing's scale (50 for 1:50).

`"dwg": true` in `outputs` writes a DWG too (AutoCAD 2000 format, which later versions open), with nothing to install. Lines, curves, blocks with attributes, patterns, leaders and linked
dimensions stay what they are. A DWG can't hold everything: groups, other programs' data, a dimension's own overrides and the tie between a leader and its words
stay only in the DXF. Rays, regions, 3D things and a second layout with things on it stop the DWG with a message that names them; leave `dwg` out then.

## Checks
- New drawing: a reader of its own, without a DXF library, goes through the file's codes and compares every layer, thing, block, attribute, and each arrow, line and number of a dimension with the job.
- Changed drawing: the same changes are made a second time with other tools and compared; then the text of the two files, line by line: whatever nobody asked for has to be as it was.
- The pictures are looked at along every line, in the changes for their colour too, and `changes.csv` is compared with the two files.

## Limits
- Files made by AutoCAD or other CAD programs haven't been tried yet, only files made by a DXF library and roughened to look like them. Say so to the user, and have them open the result in their program.
- Reads and writes text DXF, R12 and later. No DWG or binary DXF as a base: have the user save it as DXF.
- In a base file: dimensions can be moved or deleted, not copied, turned or added. Leaders can't be turned. Hatches and dimensions don't follow an outline that moves: choose them with it. What is inside a block can't be edited, only the
  block's attributes. Attributes with several lines, fields, 3D things and things tilted out of the plane are refused. No new blocks or hatch patterns.
- Nothing checks that texts keep clear of each other: look at the picture. No layouts, title block or print setup are made in a new drawing.
