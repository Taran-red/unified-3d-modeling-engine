# Using the Unified 3D Modeling Engine

## The loop

```
you ask → agent reads the main skill → writes a job → check_job → run_job → reads the result → fixes (new job_id) → reports
```

1. **Ask in plain words.** Give sizes, names and files. The agent is told not to guess dimensions: anything
   missing comes back as a short *To confirm* list.
2. **The agent writes a job**: a JSON file with `parameters`, `features` (what to build or change), `outputs`
   (model, quantities, drawings, STEP) and `validation` (what must be true).
3. **`check_job`** expands any loops (`repeat`, `grid`), then rejects malformed jobs before Blender starts: unknown
   fields, aliases used before they're defined, undeclared parameters, and IfcOpenShell calls that don't exist in
   the installed version.
4. **`run_job`** builds in a headless Blender, then a fresh Blender process re-opens the saved model and runs the
   checks. The result is `verified`, `failed` (with the failed checks and their numbers), `blocked` (Blender
   crashed or timed out twice), or `rejected` (the job itself is invalid).
5. **The agent looks at the pictures** that `run_job` returns (`preview_sheet.png`, `preview_focus.png`,
   `drawings.png`) and at its `warnings`, because a model can pass
   its checks and still look wrong, and reports what it saw.
6. **Fixes go under a new job_id** (`-r2`, `-r3`). Resubmitting the same job returns the same result from cache.

## What a job looks like

```json
{
  "schema_version": 1,
  "job_id": "demo-shell-r1",
  "document_type": "ifc_new",
  "units": "mm",
  "parameters": {"length": 6000, "width": 4000, "height": 3000, "wall_t": 200},
  "dependencies": {},
  "features": [
    {"op": "new_project", "name": "Demo", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "ground"}]},
    {"op": "wall", "name": "W-South", "container": "$ground", "start_mm": [0, 0], "end_mm": [{"param": "length"}, 0],
     "height_mm": {"param": "height"}, "thickness_mm": {"param": "wall_t"}, "align": "left", "as": "w_south"}
  ],
  "outputs": {"model": "demo-shell.ifc", "quantities": true},
  "validation": {
    "expect_counts": {"IfcWall": 1},
    "expect_bbox_mm": [{"element": "$w_south", "size": [6000, 200, 3000]}]
  }
}
```

The full format (every operation, value form and check) is in the main skill,
[unified_3d_modeling_engine/skills/unified-3d-modeling-engine/SKILL.md](../unified_3d_modeling_engine/skills/unified-3d-modeling-engine/SKILL.md), and the JSON Schema in
[schemas/job.schema.json](../schemas/job.schema.json). Working jobs to copy from:
[jobs/examples/](../jobs/examples) (built from scratch) and [jobs/samples/](../jobs/samples) (working on the
files in [samples/](../samples)).

### Operations
- `new_project` / `open_model`: start a new IFC file, or copy an existing one to edit.
- `wall`, `slab`, `opening` (with a door or window; a door can get a single swing that plans draw): one-step
  building elements. `new_project.true_north_deg` sets the model's TrueNorth, which names elevations and turns the
  north arrow on plans.
- A `wall` with `through_mm` is curved: an arc from its start through that point to its end. Openings work on it too.
- `column`, `beam`: `profile` is a steel section by name (`"HEA200"`, `"IPE 300"`; HEA, HEB and IPE) or an own shape, e.g.
  `{"shape": "rectangle", "width_mm": 300, "depth_mm": 500}` (also `circle`, `i`, `box`, `pipe`). A column stands at `at_mm` and is
  `height_mm` tall; a beam runs from `start_mm` to `end_mm` with its top at `top_mm` above the storey. `material` is
  optional. Members of one section and material share a type. See `jobs/examples/demo-frame-r1.json`.
- A `beam` with `end_top_mm` slopes to that height at its end. `"kind": "rafter"` or `"brace"` makes it an `IfcMember` of that kind.
  `cut` is how its ends are cut: `square` to it, or `plumb` (upright), so that two rafters meet at a ridge; rafters are cut plumb
  unless you say otherwise. See `jobs/examples/demo-frame-r2.json`.
- `move_wall`: change a finished building, e.g. "make the living room 1 m wider". The walls that end at the moved wall, the floors, the roof,
  the rooms and its doors and windows follow; so do the walls in line on other storeys when it is an outside wall. `changes.csv` lists everything that
  changed with its place, size and area before and after. A column inside the wall goes along and a level beam that ends on it gets longer. Pipes, equipment
  and columns beside the wall stay, and the result names what stood against it, unless `take` lists them: `"take": [{"guid": "..."}]` moves
  them by the same distance, each with its parts.
  See `jobs/samples/office-wider-r1.json`.
- `move_wall` with `size` instead of `by_mm` moves the wall until the room is as wide as asked: `"size": {"clear_mm": 4500, "room": {"guid": "..."}}`,
  or `"wall"` with the wall across the room when the model has no room objects or the room has more than one width. The size is measured square to the
  wall, between inner faces, and `sizes` in the result gives it as measured in the finished model. See `jobs/samples/office-room-size-r1.json`.
- `move_wall` with `part` moves only a stretch of one wall, as a bay or a recess: `"part": {"room": {"guid": "..."}}` is the stretch along a room,
  `"part": {"from_mm": 2000, "to_mm": 5000}` is from one place to another in the model's X (its Y for a wall that runs along Y), end walls included.
  The wall is cut, an end wall as thick as the wall closes each side, and rooms and floors get the same bay. It has to be the job's last `move_wall`.
  See `jobs/samples/office-deeper-room-r1.json`.
- `move_wall` with `part` and `roof` puts a roof over a bay that stands out under another storey: `"roof": {"pitch_deg": 15, "thickness_mm": 180,
  "overhang_mm": 200}`, with `"storeys": "this"`. It is a lean-to against the wall above (flat with `pitch_deg` 0), with a triangular side wall on each
  end wall. When it would cover a window above, the job says the steepest pitch that fits. See `jobs/samples/office-bay-roof-r1.json`.
- Under the low side of a pitched roof, the bay gets a gable instead: `"roof": {"shape": "gable"}`. Pitch, thickness, overhang and eaves height are the main
  roof's; its slab is cut along two valleys, and a wall closes the gable. The bay can be as wide as the gable stays below the ridge, and the refusal says how
  wide that is. See `jobs/samples/cottage-bay-r1.json`.
- `add_storey` puts another storey on top of a finished building: `{"op": "add_storey", "name": "Second"}`. The top storey's walls, floors, columns, beams and
  rooms are copied up with their windows and inner doors, and the roof goes up. How high follows from the building: the new walls stand over the old ones as
  those stand over the storey below. Stairs, furniture, equipment and doors that lead outside aren't copied, and `not_copied` in the result lists them. A
  stairwell in the floor is copied; add the stair with `stair`. See `jobs/samples/office-new-storey-r1.json`.
- `remove_wall` takes inside walls out of a finished building, with their doors, openings and the finishes on them: `"walls": [{"guid": "..."}]`. The rooms on
  both sides become one; `keep` says which room object stays (otherwise the biggest) and `name` what it is called. Furniture listed in a room that goes is
  listed in the one that stays. An outside wall is refused. For a wide opening instead of the whole wall use `opening` without `fill`.
  See `jobs/samples/office-open-plan-r1.json`.
- `split_room` puts an inside wall into a finished building and makes two rooms of one: `room`, the wall `from` which `size_mm` is measured (the new room lies there,
  that wide between the walls; without `size_mm` both are as wide), the wall's `name` and the `new_room`'s. The wall is a copy of `like`, or of the longest inside
  wall on the storey, or a plain one with `thickness_mm`. It starts at its west end (its south end when it runs north), so its door is an `opening` with
  `"host": "$wall"` and an offset from there. The check says how many doors and windows each room has and warns when nothing leads into one.
  See `jobs/samples/office-meeting-room-r1.json`.
- `change_opening` changes a door, a window or a bare opening of a finished building, with its hole: `by_mm` `[x, y]` along the wall, `sill_mm` above the bottom of
  the wall, `width_mm` and `height_mm`, any of them in one step, and one step for each door or window. When the width changes its middle stays, or with `keep` the side at
  that end of the wall (`"west"`). The hole in another leaf of the wall right behind it follows. Frames, bars and handles keep
  their size, the glass and the leaf between them grow or shrink in proportion, and a door's handle stays at its height; when several windows share one shape, only the one
  asked for changes. A shape with an arch, a diagonal bar or separate parts can only be moved. See `jobs/samples/office-larger-window-r1.json` and, for framed ones,
  `jobs/samples/office-framed-window-r1.json`.
- `slab_opening`, `stair`, `roof`: a hole through a slab (a stairwell); a stair, straight or with `landings` that go straight
  on, turn a quarter or turn back; and a gable, hip or shed roof, optionally with the gable walls, and with `wings` for L,
  T, U and cross plans. See `jobs/examples/demo-cottage-r1.json` and `jobs/examples/demo-corner-house-r1.json`.
- `dormer`: puts a dormer into a sloping roof of this job or of a finished building: the hole, a front wall with a window, two side walls and a roof of
  its own that runs into the main one. `host` is the roof, `at_mm` `[x, y]` the middle of its front on plan. `width_mm`, `window_width_mm` and
  `window_height_mm` set its size; `shape` is `gable` (two slopes, the default) or `shed` (one flatter slope). When it would run into the ridge, a hip, the
  eaves or another dormer, the job stops and says why.
- `roof_window`: a window that lies in the slope, with its hole: `host`, `at_mm` (its middle on plan), `width_mm`, and `height_mm` measured up the slope.
- `ramp`: straight sloping runs with level landings between them. `end_mm` is the middle of its last edge at the top, e.g. the middle
  of a door on the wall's outer face, and the foot follows from it (or give the foot, `start_mm`). `height_mm`, `width_mm` and
  `slope_1_in` (12) set how long it gets; `base_mm` is its foot above the storey, negative where the ground is lower. `landings` turn
  it a quarter or half way; left out, straight ones come in wherever a run would rise more than 760 mm. `top_landing_mm` puts a level
  landing at the top. It is solid down to its foot, or a slab with `thickness_mm`. Plans show an arrow up each run with its slope ("UP 1:12").
  See `jobs/samples/office-ramp-r1.json` and, folded back on itself, `jobs/samples/cottage-ramp-r1.json`.
- `railing`: posts, a top rail and upright balusters. `{"on": "$stair", "side": "left"}` follows one side of a stair or ramp made
  earlier in the job, round its landings too (`leave_top_landing_open` stops it below a ramp's top landing, for a door on that side); `{"container": "$upper", "path_mm": [[x, y], ...]}` stands on a floor, e.g.
  round a stairwell (`closed` joins the ends). `height_mm` is 1000 and `gap_mm` 100 unless given. See
  `jobs/examples/demo-corner-house-r2.json`.
- `pipe`: a run of steel pipe from one end to the other, with long radius bends, tees and flanges. An end is a nozzle of a piece
  of equipment (`{"on": "$pump", "facing": "-x"}`, found from its geometry; `facing` and `near_mm` are in the equipment's own
  axes), a branch from an earlier pipe (`{"on": "$p101", "near_mm": [x, y, z], "facing": "+y"}`, which cuts a tee into it), or an
  open end (`{"at_mm": [x, y, z], "facing": "+x"}`). `via` lists moves in order: `{"z_mm": 2600}`, `{"x_mm": 5200}` or
  `{"at_mm": [x, y, z]}`; what is left out is filled in along the axes. See `jobs/examples/demo-plant-room-r1.json`.
  On a nozzle of another size than the pipe, `"reducer": "concentric"`, `"eccentric_flat_top"` or `"eccentric_flat_bottom"` joins
  the two; `jobs/examples/demo-plant-room-r2.json` has a DN150 suction line on DN100 nozzles.
  `{"y_mm": 1500, "diagonal": true}` slides over to y = 1500 at 45° while the pipe keeps going ahead, with a 45° bend at each end;
  see `jobs/examples/demo-plant-room-r5.json`. Bends of other angles (from `at_mm` points) are built, but the result warns that they
  must be cut from a standard one.
  `"valves": [{"name": "V-101", "kind": "gate", "near_mm": [x, y, z]}]` bolts valves (`gate`, `globe`, `ball`, `check`, `control`) into the
  straights nearest to those points. Their length is the standard one for the kind unless you give `length_mm`; give `height_mm`
  from the maker's sheet, because the default is a rough guess. `stem` turns the handle (`"+y"`). `pipes.csv` lists each by name.
  See `jobs/examples/demo-plant-room-r3.json`.
  A `control` valve has the [standard length](https://www.emerson.com/is/content/emerson/en/final-control/flow-controls/documents/d100022x012-bulletin-et-eat-and-etr-sliding-stem-control-valves-fisher.pdf)
  of a sliding stem globe valve and a round actuator on its stem; give `actuator_mm` (its width) and `height_mm` from the maker's sheet, as the defaults are rough guesses.
  `"stations": [{"name": "FV-101", "near_mm": [x, y, z], "along": "+x", "bypass": "+y"}]` puts in a whole **control station**: the control valve
  between two block valves (`FV-101-1`, `FV-101-2`) and a bypass with a globe valve (`FV-101-3`) round all three. `along` is the way the pipe runs there, `bypass`
  the side the bypass goes to. `bypass_size`, `bypass_mm` (how far off), `gap_mm` (pipe between the parts), `blocks`, `block_kind` and `bypass_valve` change the rest.
  It needs about 2 m of straight pipe in DN80. The parts have the line's size, without reducers. See `jobs/examples/demo-control-station-r1.json`.
  `"gauges": [{"name": "PI-101", "kind": "pressure_gauge", "near_mm": [x, y, z], "facing": "+z"}]` stands **gauges and transmitters** on the pipe, each one element with a coupling,
  a stem, a case and, for pressure, a root valve. Kinds: `pressure_gauge`, `thermometer`, `pressure_transmitter`, `temperature_transmitter`. The name is its tag; `facing` is the way it stands
  out, square to the pipe; `case_mm` (100), `reach_mm` (pipe middle to case middle) and `front` (the way the dial looks) change the rest. The sizes are plain rules of thumb: give the maker's where
  space is tight. They show on the P&ID in their place along the line and can start or end a signal. See `jobs/examples/demo-pipe-instruments-r1.json`.
  `"hole_margin_mm": 25` cuts a round hole, 25 mm clear all round the pipe, through each wall, floor, roof or covering it crosses.
  Without it nothing is cut and the result warns. See `jobs/examples/demo-plant-room-r4.json`.
  `"supports": {}` holds the run up with posts on the floor, clamps hung from a slab, roof or beam, or brackets on a wall, whichever
  is shortest at each place; `"from": "floor"`, `"above"` or `"wall"` keeps to one kind. `spacing_mm` is the most pipe between two
  supports (risers not counted, and half of it to an open end); without it, a [published table](https://www.engineeringtoolbox.com/piping-support-d_362.html)
  for steel pipe with water is used, such as 4.25 m for DN100. See `jobs/examples/demo-plant-room-r6.json`.
  When a run hits something, or crosses space `validation.clearance` keeps free, the failed check comes with a way round to paste
  into the pipe: `P-104: a way round: "via": [{"z_mm": 2600}, {"y_mm": 2340}]`. It keeps 50 mm clear of everything (25 mm at bends), goes
  through a wall only when it has to, and looks for a line your supports fit on. It says so when a valve or a branch needs another
  `near_mm`, or when it finds no way. Nothing is changed for you, and the next run checks the new line like any other. Doors and
  walkways it doesn't know: keep them free with `clearance`. See `jobs/examples/demo-plant-room-r7.json`.
- `insert_step`, `insert_assembly`: STEP parts and assemblies, with source properties.
- `place`, `pset`, `remove`: position, properties, deletion (deletions must be counted in `validation`).
- `api`: any single `ifcopenshell.api` call, for everything else. Read the matching reference skill first
  (`get_skill()` lists them).
- `repeat`, `grid`: loops. The features inside are written once and made for every iteration (`grid` is a
  repeat over X and Y points, for column grids). They are expanded into ordinary features before the job is
  checked, hashed and built, so `check_job` tells you how many features the job really has.

### Grid lines
```json
{"op": "grid_lines", "name": "Main grid", "container": "$ground", "x": {"count": 6, "spacing_mm": 6000}, "y": {"at_mm": [0, 9000, 18000]}},
{"op": "column", "name": "C-B4", "container": "$ground", "at_mm": {"grid": "B/4"}, "height_mm": 6000, "profile": "HEB300"}
```
- Lines across X are numbered (1, 2, 3...), lines across Y lettered (A, B, C..., without I and O). `"names": [...]` in `x` or `y` gives your own.
- `{"grid": "B/4"}` goes wherever a point goes, with `"offset_mm": [dx, dy]` for a point beside the crossing and `"z_mm"` where three numbers are asked for.
- The grid is written into the model as an `IfcGrid`, and drawn with its names and bay sizes on plans, elevations and sections (layer `Grid` in the DXF files). Grids
  that other programs put into a model are drawn too, as far as their lines are straight.
- The check finds every line in the model and on each sheet, and names columns that stand near a crossing but not on it.
- See `jobs/examples/demo-warehouse-r1.json`.

### Steel halls
```json
{"op": "steel_hall", "name": "Hall", "container": "$ground", "at_mm": {"grid": "A/1"}, "span_mm": 24000, "spans": 2,
 "bay_mm": 6000, "bays": 8, "eaves_mm": 8000, "pitch_deg": 6, "column": "HEA400", "rafter": "IPE450",
 "eaves_beam": "HEA160", "brace": {"shape": "pipe", "diameter_mm": 114.3, "wall_mm": 5}, "material": "S355"}
```
- One step makes the frame of a warehouse or factory hall: portal frames (columns, rafters, haunches at the eaves and the ridge, base plates), eaves beams, and braces in the
  outer walls and the roof. `spans` puts several side by side, sharing the columns between them.
- `at_mm` is the middle of the first column. The hall runs along +X, or along `direction_deg`, and its span lies to the left of that. `span_mm` and `bay_mm` are between the middles of
  columns and frames; `bays_mm` gives bays of different lengths. `eaves_mm` is the top of the steel at the outer edge of the columns.
- What is left out follows common proportions: haunches a tenth of the span long, 25 mm base plates, braces in the first and the last bay (`braced_bays`).
- Every part has a name ("Hall column 3.2" is frame 3, line 2), a type with its section, and its place in an assembly: one per frame, in one for the hall.
- The check measures the finished steel again: every part's place, size and joints, and the hall's clear width, clear height, ridge and weight.
- **Sizes only: no strength or stability is calculated.** An engineer has to choose the sections.
- See `jobs/examples/demo-hall-r1.json`.

### The skin of a hall
```json
{"op": "hall_cladding", "name": "Skin", "hall": "$hall", "post": "IPE300", "roof_mm": 100, "wall_mm": 80,
 "purlin": {"shape": "box", "width_mm": 80, "depth_mm": 200, "wall_mm": 4}, "rail": {"shape": "box", "width_mm": 80, "depth_mm": 160, "wall_mm": 4},
 "openings": [{"name": "Gate 1", "wall": "first_line", "offset_mm": 7000, "width_mm": 4000, "height_mm": 4500, "fill": {"ifc_class": "IfcDoor", "kind": "sectional"}}]}
```
- One step closes a `steel_hall` of the same job, named by its alias: purlins on the rafters, rails outside the columns, posts in both gables, roof panels (an `IfcRoof` with a slab
  per slope) and four `IfcWall`s of flat panels.
- `openings` puts gates, doors and windows in. `wall` is `first_line` (the long wall through the hall's `at_mm`), `last_line` (the one across the span), `start` or `end` (the
  gables). `offset_mm` counts from the middle of the first frame, or of the first line of columns in a gable. Rails stop at an opening and frame it. A door in front of a column, a gable post or a brace
  is refused, with the place that is in the way.
- `purlin_spacing_mm` (1500), `rail_spacing_mm` (1800) and `post_spacing_mm` (6000) are the most there may be between two. `base_mm` lets the wall panels start on a plinth, `overhang_mm` lets the roof stand out.
- Rooflights: `roof_window` with `"host": {"query": "IfcRoof, Name=\"Skin roof\""}`. They are cut into the panel; purlins under them stay.
- Purlins, rails and posts are left out of the dashed lines on floor plans, which they would cover.
- The check measures the finished skin again: every purlin, rail and post lies where it should and is held at both ends, none is further from the next than asked, the panels
  lie on them and close the hall, every opening is framed, clear and in its place, and nothing runs into anything else. It gives the areas of roof and walls and the weight of the steel.
- **Sizes only: no strength is calculated.**
- See `jobs/examples/demo-clad-hall-r1.json`.

### Industrial doors
```json
{"op": "opening", "name": "Gate", "host": "$wall", "offset_mm": 4000, "width_mm": 4000, "height_mm": 4500, "fill": {"ifc_class": "IfcDoor", "kind": "sectional", "lift_mm": 800, "opens_to": "left"}}
{"op": "opening", "name": "Fire door", "host": "$wall", "offset_mm": 12000, "width_mm": 3000, "height_mm": 3000, "fill": {"ifc_class": "IfcDoor", "kind": "sliding", "slides_to": "end"}}
```
- `kind` is `sectional`, `roller` or `sliding`, in any straight wall with `opening`, or in the skin of a hall with `hall_cladding`.
- Such a door needs room for its tracks, springs or coil. That room is written into the model as the door's `Clearance` shape, and the `gates` check fails when a beam, a pipe, a wall
  or another door's tracks are in it. In a model from another program, the same gives a warning.

| | Above the opening (`headroom_mm`) | On each side (`side_room_mm`) | Into the room (`room_depth_mm`) |
|---|---|---|---|
| Sectional | 410 above the lift; straight up: its height + 230 | 100 | its height less the lift, + 500; straight up: 500 |
| Roller | 500 | 125 | 500 |
| Sliding | 300 | 100 past the open leaf | 250 |

- These are usual sizes to start with, not a maker's. Sources for sectional doors: [Garaga](https://www.garaga.com/professionals/architects/industrial/technical/headroom) and
  [Rolflex](https://www.rolflex.com/en/overheaddoors-knowledge/how-much-space-do-you-need-to-install-a-sectional-door/); for roller doors:
  [Garage Doors Online](https://garagedoorsonline.co.uk/gliderolrollerdoormeasuringguide). The sliding sizes are this project's own. Give the chosen maker's sizes in the job.
- `lift_mm` (sectional) is how far the leaf goes straight up before it turns in under the ceiling. The door's height or more means straight up all the way.
- `opens_to` is the side of the wall the tracks are on, looking from its start to its end. In a hall they are inside. `slides_to` (sliding) is `start`, `end` or `both` (two leaves).
- Plans show dashed where the door opens to, and a note says so. The schedule calls it a sectional, roller or sliding door.
- `change_opening` moves or resizes such a door, and the room it needs follows.

### Loading docks
```json
{"op": "loading_dock", "name": "Dock 1", "door": {"query": "IfcDoor, Name=\"Gate 1\""}, "floor": "$floor", "dock_wall": "$dockwall", "yard_mm": 1200, "canopy": {"out_mm": 3000, "clear_mm": 4700}}
```
- It goes in the middle of the door, on the outside: a pit in the floor's edge that is open to the yard, a leveller in it, two bumpers and, if asked for, a canopy. The floor has to
  reach the outside of the door's wall, and the door's bottom has to be level with it.
- `yard_mm` is how far the yard lies below the floor. A common height is [1200 to 1300 mm](https://en.wikipedia.org/wiki/Loading_dock); it has to suit the lorries that come.
- Defaults: a pit 2000 wide, 2500 long and 600 deep with 200 mm walls and base, and bumpers 250 x 500 mm that stand out 100. The leveller's size is common in makers' lists
  ([one example](https://isodoor.com.tr/en/dock-levellers/)); the bumpers and the 15 mm gap round the leveller are this project's own. Give the chosen maker's sizes in the job.
- The report says how far the leveller reaches up and down: an eighth of its length, for the 12.5 % that EN 1398 allows in use (312 mm for 2500).
- `dock_wall` is the wall under the floor's edge; it gets a hole for the pit. Put the yard slab in the site (`"container": {"query": "IfcSite"}`), since it lies below the storey.
- A canopy's `clear_mm` counts from the yard. One that would hang lower than the top of its door is refused.
- The `loading_docks` check measures each dock from its own solids and says what runs into it. Plans name each dock with its height above the yard.
- Example: `jobs/examples/demo-loading-docks-r1.json`.

### Pipe racks, and many lines at once
```json
{"op": "pipe_rack", "name": "Rack", "container": "$grade", "at_mm": {"grid": "A/1"}, "width_mm": 6000, "bay_mm": 6000, "bays": 6, "levels_mm": [4800, 6300],
 "column": "HEB240", "beam": "HEA240", "stringer": "HEA160", "brace": {"shape": "pipe", "diameter_mm": 88.9, "wall_mm": 4}, "as": "rack"},
{"op": "rack_lines", "rack": "$rack", "level": 1, "lines": [{"name": "P-101", "size": "DN200", "as": "p101"}, {"name": "P-102", "size": "DN150"}, {"name": "P-105", "size": "DN50", "from_mm": 11500}]}
```
- `pipe_rack` makes frames of two columns with a beam at every level, stringers along it, beams between the frames, base plates and braces. `at_mm` is the middle of its
  first column; it runs to +X unless `direction_deg` says otherwise, and its width lies to the left of that. `levels_mm` are the tops of the beams. [Usual sizes](https://www.whatispiping.com/rack-piping)
  are frames 6 m apart, 6, 8 or 10 m wide, up to four levels. **No strength is calculated**: the sections come from you.
- `rack_lines` lays lines side by side on one level: one step per level, in the order given from the row of columns at `at_mm`. Put big pipes near the columns. They keep
  half of one's flange, half the other pipe and 25 mm between them (`flange` says whose flanges, PN16 unless given), or `spacing_mm` from middle to middle.
- Lines run from end to end and 500 mm past it (`beyond_mm`), or from `from_mm` to `to_mm` along the rack. Each is an ordinary `pipe`: it can have `valves`, a branch can start
  `on` it by its `as`, and it gets its row in the pipe list and its isometric.
- A pipe that would span too far for its size is refused, and the message says to add `beams_between`. The table is for steel pipe full of water; `most_span_mm` is for a calculated span.
- The `pipe_racks` check measures every part of the steel, and `rack_lines` whether each line lies on the beams, keeps its distance and spans no more than allowed. Leave the
  free height under the lowest beam that what passes below needs.
- Example: `jobs/examples/demo-pipe-rack-r1.json`.

### Line numbers, line list and valve list
```json
{"op": "pipe", "name": "P-1", "size": "DN100", ..., "data": {"service": "CW", "spec": "A1", "fluid": "Cooling water", "design_bar": 10, "design_c": 60,
 "operating_bar": 3, "operating_c": 25, "insulation": {"kind": "H", "thickness_mm": 50}}}
"outputs": {..., "lists": {"line_tag": "{size}-{service}-{number:4}-{spec}", "first_number": 1001}}
```
- `data` says what a line carries and is made for; only `service` is needed. A line without a `number` gets the next free one of its service, from 101 unless `first_number` says otherwise, and never one
  that is taken. Its tag, such as `DN100-CW-101-A1-H50`, follows `line_tag`; what a line doesn't have is left out. Two lines with one number or one tag are refused before the run.
- `lines.csv` lists every line of the job: tag, size, data, where it starts and ends, metres of pipe and valves; `valves.csv` lists every valve with its line and place. With `gauges` on a pipe there is an
  `instruments.csv` too: tag, kind, line and place of each. Drawings get them as sheets.
  The data also goes into the model, on the line's system (`Unified3D_Line`). Lines of a `rack_lines` step take `data` in the same way.
- The `line_lists` check compares every cell with the job and with the lengths, ends, valves and tags measured in the finished model, and the sheets with the lists.
- The data is written down as given: nothing here works out a wall thickness, a pressure class or an insulation from it.

### Pipe specs, gaskets and bolts
```json
"pipe_specs": {"B4": {"flange": "PN40", "sizes": ["DN50", "DN80", "DN100"], "wall_mm": {"DN80": 5.6}, "material": "P265GH", "valves": ["globe"],
                      "nozzle_flanges": ["CLASS300"], "gasket": {"material": "graphite", "thickness_mm": 2}}}
```
- A top part of the job, next to `features`. A pipe whose `data.spec` names one gets its wall, material, flanges and gasket from it. `check_job` refuses what isn't in the spec: another size, wall, material,
  kind of valve or flange, or a spec that isn't there. `nozzle_flanges` allows others at the ends, to fit equipment. Leave out what the spec doesn't fix. Without `pipe_specs`, `data.spec` is only a word.
- **Flanges**: `PN10`, `PN16`, `PN40`, `CLASS150`, `CLASS300`, weld neck, DN15 to DN300. `flange` on a pipe is the line's own; an end or a valve can say its own. PN10, PN16 and PN40 have the same face in
  small sizes, so without `flange` such a nozzle gets PN16. PN40 valves need `length_mm`, from the maker's sheet.
- **Gaskets and bolts**: `pipes.csv` counts one gasket and one set of bolts for every joint of two flanges, with size and length: `Bolt M16 x 65`, or `Stud bolt 5/8 in x 90 with 2 nuts` for the classes.
  Lengths are for two such flanges and a 3 mm gasket; makers' tables differ by some mm, so have them confirmed before ordering. Gaskets aren't modelled: flanges are drawn face to face.
- The `pipes` check measures every flange (face, bolts, length) and compares wall, material, flanges and valves with the spec, and counts the joints itself. See `jobs/examples/demo-pipe-specs-r1.json`.

### Tanks, vessels and silos
```json
{"op": "vessel", "name": "V-2", "kind": "vessel", "container": "$grade", "at_mm": [22000, 4000], "diameter_mm": 1800, "shell_mm": 3000, "wall_mm": 8,
 "bottom": "dished", "top": "dished", "support": {"legs": 4, "height_mm": 1200}, "holds_m3": 8,
 "nozzles": [{"name": "N1", "size": "DN80", "on": "shell", "at_mm": 2200, "angle_deg": 180}, {"name": "N2", "size": "DN80", "on": "bottom"}], "as": "v2"}
```
- One step makes one `IfcTank` from its sizes, without a STEP file: the shell, two ends, flanged nozzles, and what it stands on. `kind` is `tank`, `vessel` (a pressure vessel), `silo` or `column`.
- **Ends**: `flat`, `cone` (`cone_deg` for the bottom, 60 unless given, with an `outlet_mm`; `top_cone_deg`, 15), `dished` (a [DIN 28011](https://www.juenger.com/en/kloepperboeden/) head: crown radius the
  diameter, knuckle a tenth of it), `elliptical` (DIN 28013: 0.8 and 0.154 of the diameter); the top can also be `open`. `shell_mm` is the straight part between them.
- **Support**: `{"legs": 4, "height_mm": 900}`, `{"skirt": true, "height_mm": 2500}` (from its foot to where the shell starts), or `{"saddles": true, "height_mm": 1500}` for a lying vessel (to its middle line);
  without one it stands flat on the floor.
- **Nozzles**: on the `shell`, `at_mm` above where it starts and `angle_deg` round it (0 = the way `direction_deg` points, 90 = to the left of that; of a lying vessel 90 is up), or on the `top` or `bottom`, `off_mm`
  from the middle. They end `out_mm` (200) out in a PN16 flange, or what `flange` says for the vessel or the nozzle. A `pipe` starts from or ends at one like at any other equipment: `"from": {"on": "$v2", "facing": "-x"}`.
- `holds_m3` is the least it has to hold, brim full; `check_job` says so before the run when the sizes give less.
- It is named on plans and elevations and listed with the equipment. The `vessels` check sends lines through the finished solid: width, wall, the shape of both ends, what it holds, its feet, and that every nozzle is
  open, in place and has the right flange.
- **Sizes only**: pressure, wind and strength are not calculated, and there are no manholes, stiffeners, insulation or welds.

### Pumps, heat exchangers, relief valves and other equipment
```json
{"op": "equipment", "name": "P-101", "container": "$grade", "at_mm": [6500, 7500], "as": "p101",
 "pump": {"suction": "DN100", "discharge": "DN80", "shaft_mm": 400, "suction_face_mm": 250, "discharge_face_mm": 350, "base_mm": [1400, 550, 120], "motor_mm": [320, 480]}}
{"op": "equipment", "name": "E-101", "container": "$grade", "at_mm": [3000, 5000], "as": "e101",
 "exchanger": {"shell_mm": 600, "length_mm": 3000, "centre_mm": 1100, "channel_mm": 500, "shell_in": "DN150", "shell_out": "DN100", "tube_in": "DN100", "tube_out": "DN100", "face_mm": 550}}
{"op": "equipment", "name": "F-101", "container": "$grade", "at_mm": [9000, 5000], "kind": "filter",
 "shapes": [{"cylinder_mm": [700, 1200], "at_mm": [0, 0, 0]}, {"cone_mm": [700, 300, 250], "at_mm": [0, 0, 1200]}],
 "nozzles": [{"name": "In", "size": "DN80", "at_mm": [-600, 0, 900], "facing": "-x"}]}
{"op": "equipment", "name": "PSV-301", "container": "$grade", "at_mm": [0, 0], "base_mm": 4300, "relief": {"orifice": "H", "set_barg": 10}, "as": "psv"}
```
- One step makes one piece of equipment from the sizes on its data sheet, without a STEP file. Give exactly one of `pump`, `exchanger`, `relief` or `shapes`.
- **Pump**: a horizontal end suction pump on a base with its motor. `at_mm` is under the middle of the discharge, which faces up; the suction faces against `direction_deg` and the motor stands along it. The nozzles, the
  shaft's height, the base and the motor are as given; casing, bearing bracket and coupling guard are plain shapes of a likely size (give `casing_mm` when you know it).
- **Exchanger**: shell and tube, lying on two saddles. `at_mm` is under its tubesheet; the shell runs along `direction_deg`, the channel the other way. `face_mm` is from the middle line to every nozzle's face: Shell in on top at
  the far end, Shell out below near the tubesheet, Tube in below and Tube out on top of the channel.
- **Relief valve**: a flanged angle valve standing on its inlet. `at_mm` and `base_mm` are the middle of the inlet's face, the outlet faces along `direction_deg`. `orifice` is the API 526 letter (D to P) and gives all sizes, from a
  maker's published table, for a `CLASS150` or `CLASS300` inlet (`inlet_flange`) and a `CLASS150` outlet; for any other valve give `inlet`, `outlet`, `centre_mm`, `outlet_mm` and `height_mm` instead, and its flanges. The nozzle
  it stands on needs the same flange. Bonnet and cap are plain shapes, and heights are the table's approximate ones. `set_barg` is written into the model. **The orifice and the set pressure are the engineer's**: nothing here
  works out what has to be relieved. Pipes go to it with `"facing": "-z"` and from it with `"+x"`, in its own axes. Example: `jobs/examples/demo-relief-valve-r1.json`.
- **Shapes**: any other machine from boxes, cylinders and cones that touch each other, with nozzles at any point that face along an axis. `kind` says what it is: `compressor`, `filter` or `machine`.
- A tall column is a `vessel` of `kind: "column"` on a skirt. Its bottom nozzle would sit inside the skirt, so take the bottoms from the shell, low down.
- Pipes start from and end at the nozzles as at any other equipment, with `facing` and `near_mm` in the equipment's own axes. It is named on the drawings, listed, and drawn with its own symbol on a P&ID.
- The `equipment_shapes` check looks for metal in the finished solid where the sizes say there is some and beside it where there should be none, and measures every nozzle. **Sizes only**: no flow, heat, pressure or strength is
  calculated. Example: `jobs/examples/demo-distillation-r2.json`.
- Example: `jobs/examples/demo-tank-farm-r1.json`.

### Platforms, walkways and mezzanine floors
```json
{"op": "platform", "name": "PF-1", "container": "$deck", "at_mm": [0, 0], "length_mm": 8000, "width_mm": 4000, "base_mm": -3600, "top_mm": 0,
 "column": "HEB140", "beam": "IPE160", "joist": "IPE120", "ladders": [{"side": "left", "at_mm": 6000}],
 "openings": [{"side": "start", "at_mm": 800, "width_mm": 1000}], "as": "pf1"}
```
- One step makes columns with base plates, beams, joists, the deck, a railing all round (1100 mm unless `railing_mm` says otherwise, with a knee rail and a 100 mm toe plate), and ladders. `at_mm` is
  the deck's corner at its start, on its right side; it runs to +X unless `direction_deg` says otherwise. `top_mm` is the deck's surface and `base_mm` the underside of the base plates, both from the
  storey. Give the platform a storey of its own at deck level, as in the example, and it gets its own plan, with its name, size and level.
- **Ladders** go on any side, at `at_mm` along it (`left` and `right` from the start, `start` and `end` from the right side). The railing is left open there, rungs are evenly spaced, the stiles go
  1100 mm above the deck, and a ladder that climbs more than 3 m gets a cage from 2.3 m up unless `cage` is false. The sizes stay within the US rules for [ladders](https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.23)
  and [guardrails](https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.29); where a cage is required, or not enough, differs by country, so ask which rules apply.
- **Stairs** are an ordinary `stair` with its `railing`s; leave the platform's railing out at its top with `openings`. Do the same where a walkway joins a platform.
- **A mezzanine floor** is a wide platform: `span_mm` is the most between rows of columns (6000 unless given), `bay_mm` between columns along it, `joists_mm` between joists.
- The `platforms` check measures all of it from the finished file, and fails when anything stands where people climb a ladder. Something that hangs less than 2 m over the deck is a warning.
- **Sizes only**: nobody has calculated whether the steel, deck or railing holds, or is braced enough. The sections come from you.
- Examples: `jobs/examples/demo-platform-r1.json`, and `demo-platform-r2.json` worked out under loads.

### Pallet racking
```json
{"op": "pallet_racking", "name": "RK-1", "container": "$ground", "at_mm": [34100, 6500], "direction_deg": 90, "rows": ["single", "double", "double", "single"], "bays": 6, "bay_mm": 2700,
 "aisle_mm": 2900, "levels_mm": [1700, 3400, 5100], "pallet": {"width_mm": 800, "depth_mm": 1200, "height_mm": 1450}, "truck": "reach", "lift_mm": 5500, "tunnels": [{"bay": 4, "height_mm": 3000}]}
```
- One step makes the frames with their bracing and foot plates, the pairs of beams, and the spacers of double rows. `at_mm` is the outer corner of the first frame; the rows run along `direction_deg` and
  the next ones lie to the left of it, with an aisle between each two. `levels_mm` are the tops of the beams; pallets stand on the floor too unless `floor` is false.
- **How many pallets** fit is worked out from the sizes, written on the plan beside the racking's name, and counted again by the check in the finished file.
- **Room round a pallet** depends on the `truck` (`counterbalance`, `reach`, `turret_man_up`, `turret_man_down`) and on the height, by the
  [published clearances of EN 15620](https://www.mecalux.com/warehouse-manual/warehouse-design/forklift-aisle-width). A level that leaves too little is refused with the height that would do. With `lift_mm`
  the top level has to lie 200 mm lower than the truck lifts.
- **The aisle** is measured between the pallets, which stand 50 mm out of the frames. It is refused when it is less than the load and 600 mm (turret trucks aside). What a truck really needs is in its
  maker's data, and that is nearly always more.
- **What has to stay free** is every pallet place, the aisles, the tunnels (`tunnels`: a bay to drive through across all rows) and `clear_above_mm` over the highest loads (500 unless given). A column, pipe or
  beam in any of them fails the `pallet_racking` check by name. Sprinklers often need more room above, and sprinklers in the racking aren't laid out: ask the fire engineer.
- **Sizes only**: beams, uprights and the floor under them aren't calculated. The racking's maker does that, and gives the load signs.
- Example: `jobs/examples/demo-racking-r1.json`.

### Conveyors
```json
{"op": "conveyor", "name": "CV-1", "container": "$ground", "kind": "belt", "start_mm": [1000, 2000], "end_mm": [7000, 2000], "top_mm": 750, "end_top_mm": 2300, "width_mm": 500,
 "load": {"length_mm": 400, "width_mm": 400, "height_mm": 500}, "drive": "start", "material": "S235"}
```
- One step makes a straight `belt` or `roller` conveyor: side frames, belt round its drums or rollers, legs on foot plates, and a motor under its `start` or `end` (`drive`; `none` leaves it out). `start_mm` and
  `end_mm` are the middles of its ends on plan, `top_mm` and `end_top_mm` what the loads stand on there. Two in line need a gap of some 60 mm between them, more where one of them climbs.
- **`load`** is the smallest load's length, the widest one's width and the highest one's height. [Three rollers have to be under every load](https://www.interroll.com/fileadmin/products/product_data/Rollers_Technical_Information_Planning/Foerderrollen_Planungsgrundlagen_EN.pdf),
  so the rollers stand a third of its length apart at most (`pitch_mm` for closer ones).
- **How steep**: [16 degrees on a smooth belt](https://www.engineeringtoolbox.com/conveyor-slopes-d_1559.html), [30 on a rough one and 45 with cleats](https://www.cisco-eagle.com/category/3368/incline-conveyor-guide)
  (`surface`). Rollers only go level or fall, by 5 degrees at most. What the goods really allow is a matter of a trial or the belt's maker.
- On plans, what runs above the cut is dashed as one outline, and the note on the sheet says so. Every conveyor has its name on the drawings and its line in the equipment list.
- The `conveyors` check finds frames, rollers or belt, legs and motor again in the finished shape, and names whatever stands in the room of the loads, `height_mm` above the whole length.
- **Sizes only**: drive power, belt pull, speed and strength aren't calculated, and guards, side guides and emergency stops aren't drawn.
- Example: `jobs/examples/demo-conveyors-r1.json`.

### Overhead cranes

```json
{"op": "overhead_crane", "name": "CR-1", "container": "$ground", "start_mm": [0, 10000], "end_mm": [36000, 10000], "span_mm": 18710, "rail_top_mm": 6000, "runway": "HEB300",
 "supports_mm": [0, 6000, 12000, 18000, 24000, 30000, 36000], "bracket": {"profile": "HEB200", "face_mm": 450}, "capacity_t": 5, "approach_mm": [1000, 1200], "hook_top_mm": 5000}
```

- One step makes the runway (beams, rails, stops and brackets) and the bridge on it: one girder with the hoist under it, or two (`girders`) with the hoist on top. `start_mm` and `end_mm` are the line in the
  middle between the rails; `supports_mm` says where the runway beams are held, from the start: the hall's frames.
- With `bracket`, every support gets one on the column behind it, `face_mm` from the middle of the rail. Without, columns of your own have to stand under the beams there.
- **Kept free**: everything between the stops from the rails up to the highest part of the crane and [3 inches over it, and 2 inches beside it](https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.179) (76.2 and 50.8 mm). The `overhead_cranes` check names what is
  in there, wherever the bridge is drawn. Other countries and your crane's maker ask for their own clearances: leave more where they do.
- The check also finds rails, wheels, girders and hook again in the finished shape, makes sure that something holds the beams at every support, and reports how high the hook lifts
  (`hook_lifts_to_mm`), how far it gets along and across (`hook_reaches_mm`), and what is too high to lift a load over (`higher_than_the_hook`).
- Take the sizes from the maker's data sheet: `girder_mm`, `wheelbase_mm`, `approach_mm` and `hook_top_mm` are rough when left out. `capacity_t` is only written on it. In `weights.csv` the bridge has no weight until
  the job gives one.
- On plans, a bridge above the cut is dashed, and so are its runway beams. Drawings name it, and the equipment list has it.
- Example: `jobs/examples/demo-crane-hall-r1.json`.

### Ducts and cable trays
```json
{"op": "duct", "name": "SA-1", "container": "$ground", "path_mm": [[1000, 2000, 3800], [12000, 2000, 3800], [12000, 8500, 3800]], "width_mm": 600, "height_mm": 300, "hang_from_mm": 4500},
{"op": "duct", "name": "EA-1", "container": "$ground", "path_mm": [[1000, 5000, 3900], [8000, 5000, 3900], [8000, 5000, 2000]], "diameter_mm": 315, "hang_from_mm": 4500},
{"op": "cable_tray", "name": "CT-1", "container": "$ground", "path_mm": [[1000, 7000, 3500], [10000, 7000, 3500], [10000, 9000, 3500]], "width_mm": 300, "hang_from_mm": 4500}
```
- `path_mm` is the middle of the section, corner by corner, with heights above the storey's floor. Each corner becomes a bend, in any direction on plan, or up and down.
- A duct is rectangular (`width_mm`, `height_mm`) or round (`diameter_mm`) with walls of `sheet_mm`; a cable tray is a ladder: two side rails of `height_mm` and rungs every `rungs_mm`.
- **`hang_from_mm`** is the underside of the slab or beam above: level stretches then get hangers up to there, `support_mm` apart. Without it there are none. Risers get none either.
- The sizes you leave out (sheet 1 mm, hangers every 2.5 m and 1.5 m, bends of 150 and 300 mm radius) are ours, not from a standard. Give the project's own.
- On plans what runs above the cut is dashed, a ladder as one band, with its name and size (`SA-1 600 x 300`) and the height of its underside above the floor: `BOD 3650` for a duct, `BOT 3450` for a tray.
- `ducts.csv` lists metres with the cut lengths, bends and hangers of every run.
- The `ducts` and `cable_trays` checks measure every piece again in the finished shape and name whatever stands inside a run or in its hangers, a thing that fits wholly inside a duct too.
- **Sizes only**: air flow, pressure loss, noise, cable fill and strength aren't calculated. No branches, reducers, dampers, grilles or insulation yet, and holes in walls aren't cut by themselves.
- Example: `jobs/examples/demo-services-r1.json`.

### Foundations
```json
{"op": "footing", "name": "Press base", "container": "$ground", "at_mm": [12000, 9000], "size_mm": [3000, 2000], "depth_mm": 800, "top_mm": -20, "material": "C30/37"}
{"op": "footing", "name": "Wall footing", "container": "$ground", "start_mm": [0, 0], "end_mm": [9000, 0], "width_mm": 600, "depth_mm": 300, "top_mm": -800}
{"op": "hall_foundations", "name": "Foundations", "hall": "$hall", "cladding": "$skin", "pad": {"size_mm": [1800, 2400], "depth_mm": 600},
 "post_pad": {"size_mm": [1200, 1500], "depth_mm": 500}, "top_mm": -200, "ground_beam": {"width_mm": 300, "depth_mm": 500, "top_mm": -200}}
```
- `footing` makes one pad (`at_mm` is its middle, `size_mm`, `direction_deg`, and a `pedestal` with `size_mm` and `height_mm` if wanted) or one strip (`start_mm`, `end_mm`, `width_mm`;
  `"kind": "ground_beam"` for a ground beam). `top_mm` is the top of the pad or strip, measured from its storey.
- `hall_foundations` puts a pad under every column of a `steel_hall`, a `post_pad` under every gable post when `cladding` names the hall's skin, and ground beams between them along the outer walls.
- With plans drawn, the footings a job makes get a **foundation plan**: outlines, pedestals, the columns that stand on them, grid lines, dimensions to their middles, and a mark for each size (F1 a pad,
  SF1 a strip, GB1 a ground beam) with a list of sizes, tops, quantities and concrete, also in `footings.csv`. In `outputs.drawings`, `"foundations": true` shows every footing in the model, `false` leaves the plan out.
- The checks measure every footing again from its solid: place, size, top, that each column and post stands on its pad, that ground beams reach from pad to pad, and that
  nothing else is dug into them. The plan and its list are compared with those solids too.
- **Sizes only**: no load, ground pressure, reinforcement or settlement is calculated.

### Pits, trenches, bunds and floor joints
```json
{"op": "pit", "name": "Pump pit", "floor": "$floor", "at_mm": [14000, 6800], "size_mm": [3000, 2000], "depth_mm": 1500, "wall_mm": 250, "base_mm": 300, "material": "C30/37"}
{"op": "pit", "name": "Drain trench", "floor": "$floor", "start_mm": [1500, 2500], "end_mm": [16500, 2500], "width_mm": 400, "depth_mm": 600}
{"op": "bund", "name": "Tank bund", "floor": "$floor", "at_mm": [4500, 7200], "size_mm": [7000, 4000], "height_mm": 600, "wall_mm": 150, "holds_m3": 10}
{"op": "floor_joints", "name": "Floor joints", "floor": "$floor", "largest_bay_mm": 6000}
```
- `pit` cuts the floor slab and gives the hole its own walls and base: by its middle (`at_mm`, `size_mm`, `direction_deg`) or, as a trench, along a line (`start_mm`, `end_mm`, `width_mm`). Sizes are
  clear inside, `depth_mm` is from the top of the floor. Outside a floor slab, name a `container` and `top_mm` instead of `floor`.
- `bund` stands low walls round a clear inside. With `holds_m3` the job fails when it holds less than that up to its rim; what stands in it, tanks for example, is taken off, measured from its own solid.
- `floor_joints` saws joints into the top of a floor: evenly with no bay longer than `largest_bay_mm`, or at `x_mm` and `y_mm`, 5 mm wide and a quarter of the slab deep unless told otherwise. One step
  per floor. Bays more than 1.5 times as long as wide get a warning.
- Plans name them with depth, height and volume ("Pump pit, 1500 deep"), show the joints as thin lines and say in a note what those are.
- The checks measure all of it from the finished solids: clear sizes, depth, wall and base thickness, no gap at the floor, the volume held, every joint's place, width and depth and that there is no other.
- **Sizes only**: no ground, ground water, uplift, reinforcement or crack width is calculated, nor whether the bays suit the concrete.
- See `jobs/examples/demo-tank-hall-r1.json`.

### Machine parts

A job with `"document_type": "part"` makes one mechanical part from sketches and features (extrude, revolve, loft, sweep, holes, fillets, chamfers, shell, mirror) as an
exact STEP file, plus an STL for 3D printing and a list of holes. Its parameters drive the sizes: change `seat` from 80 to 90 and the housing follows. The finished file is
measured against the job by separate maths: every face, every hole and every rounded edge.

[`jobs/examples/demo-bearing-housing-r1.json`](../jobs/examples/demo-bearing-housing-r1.json) is a flanged bearing housing. How to write such a job, with all its
features and checks, is in the [machine-parts skill](../unified_3d_modeling_engine/skills/machine-parts/SKILL.md). A finished part can go into a building or plant as a dependency:
`{"kind": "step", "job": "demo-bearing-housing-r1"}`.

For a part that will be 3D printed, add `"print": {"material": "PETG", "bed_mm": [220, 220, 250], "supports": false}` to `validation`. The STL is then read back and measured: walls and gaps
against the nozzle, small and lying holes, what would hang in the air and which way up is best, and the bed. [`jobs/examples/demo-sensor-bracket-r1.json`](../jobs/examples/demo-sensor-bracket-r1.json)
is an example, and the [3d-printing skill](../unified_3d_modeling_engine/skills/3d-printing/SKILL.md) has the clearances, insert holes and shapes to start from. How the layers hold together isn't calculated.

With `"drawing": true` in its outputs, a part also gets a dimensioned drawing: views in first or third angle, sections with hatching, centre lines, hole notes, fits, plus-minus tolerances,
surface finish and a title block, as PDF, PNG, SVG and DXF. A second program reads the finished sheet and compares every line and number with the solid; a size that is missing, given twice or
wrong fails the job. The skill lists the options.

### Assemblies

A job with `"document_type": "assembly"` puts parts together. A part is drawn in the job, comes from an earlier part job or a STEP file, or is a standard one named by its number (`ISO 4017` with `M12` and a length, `6208`).
Its place follows from mates: this face against that one, this axis in line with that one. A `bolt` step puts a screw, with washers and nut if asked, in every hole of a pattern. The result is one STEP file with every item under
its own name, a parts list (`parts.csv`) and, with `"drawing": true`, a sheet with views, sections, the items drawn apart with numbers, and the parts list, as PDF, PNG, SVG and DXF.

The finished file is measured again: every item and its shape, every mate, clashes, how far each screw is in its thread, and the gaps, size or mass you ask for in `validation`.

[`jobs/examples/demo-bearing-unit-r1.json`](../jobs/examples/demo-bearing-unit-r1.json) is a shaft in a bearing housing on a base plate,
[`jobs/examples/demo-drive-set-r1.json`](../jobs/examples/demo-drive-set-r1.json) a motor, a coupling and a gearbox on a base frame. The [assemblies skill](../unified_3d_modeling_engine/skills/assemblies/SKILL.md) has the format and the limits.

### Flow diagrams

A job with `"document_type": "flow_diagram"` draws a process flow diagram or a block diagram: equipment, numbered streams and a table with their phase, temperature, pressure and flows, on one sheet as PDF, PNG, SVG and DXF, and the table
as `streams.csv`. What flows into each piece of equipment has to flow out of it, in total and per component, or the job is refused with both sums. The finished sheet is read back: where every stream starts and ends, every
number in the table, and the balance once more with the printed numbers. No Blender is needed.

A building's job can name the diagram (`"dependencies": {"flow": {"kind": "flow", "job": "demo-distillation-flow-r1"}}` with `"validation": {"flow_diagram": "flow"}`): both must have the same equipment, and every stream a line of pipe
from its start to its end. Examples: [`demo-distillation-flow-r1.json`](../jobs/examples/demo-distillation-flow-r1.json) and the plant [`demo-distillation-r2.json`](../jobs/examples/demo-distillation-r2.json). The
[flow diagrams skill](../unified_3d_modeling_engine/skills/flow-diagrams/SKILL.md) has the format and the limits.

### Electrical diagrams

A job with `"document_type": "electrical_diagram"` draws a motor control panel: what feeds it, its control voltage, and a feeder for each motor or outgoing circuit with its ratings. The result is a set of A3 sheets (single line diagram, power
circuits, control circuits, lists) as PDF, PNG, SVG and DXF, and `wires.csv`, `terminals.csv`, `cables.csv` and `parts.csv`. The engine works out contacts, wire numbers, terminals and cable cores; the ratings are yours, and one that can't
carry its motor's current is refused. The finished sheets are read back by their lines, the panel is operated as drawn, and every wire has to be on the list and the other way round. No Blender is needed.

Nothing is calculated (cable sizes, short-circuit currents, selectivity), and a qualified electrician has to check a panel before it is built. Example: [`demo-motor-panel-r1.json`](../jobs/examples/demo-motor-panel-r1.json). The
[electrical diagrams skill](../unified_3d_modeling_engine/skills/electrical-diagrams/SKILL.md) has the format and the limits.

### Welded frames

A job with `"document_type": "welded_frame"` makes a frame from bars and plates. Each bar has a profile and a middle line, and each end is `square`, mitred with another bar, or cut against its face. The result is a STEP file with every bar by its
name, `cutlist.csv` and, with `"drawing": true`, a drawing whose numbers are the marks of the cut list. No Blender is needed. Example: [`demo-machine-frame-r1.json`](../jobs/examples/demo-machine-frame-r1.json). The
[welded frames skill](../unified_3d_modeling_engine/skills/welded-frames/SKILL.md) has the format and the limits.

### Bent sheet metal

A job with `"document_type": "sheet_metal"` makes one part from one sheet: a first panel, and walls that stand on its edges or on each other. All sizes are outside sizes. The result is the part as STEP, its flat pattern as DXF in true size
(layers `CUT`, `BEND UP`, `BEND DOWN`), `bends.csv`, and with `"drawing": true` a sheet with the flat pattern, numbered bends, a bend table and views of the bent part. No Blender is needed.

Bend allowances follow DIN 6935, or `k_factor` when the workshop has one for its metal and tools. Make a trial bend before cutting many. Example: [`demo-control-box-r1.json`](../jobs/examples/demo-control-box-r1.json). The
[sheet metal skill](../unified_3d_modeling_engine/skills/sheet-metal/SKILL.md) has the format and the limits.

### Hydraulic and pneumatic diagrams

A job with `"document_type": "fluid_power_diagram"` draws the circuit of up to six cylinders or motors run by oil or compressed air: the supply, a directional valve for each axis, and the check valves, throttles and limit switches you ask
for. The result is A3 sheets as PDF, PNG, SVG and DXF, `components.csv`, and `axes.csv` with each axis's force and speed without losses. The finished sheet is read back by its lines and operated coil by coil. No Blender is needed.

A qualified person has to check a circuit before it is built. Examples: [`demo-press-hydraulics-r1.json`](../jobs/examples/demo-press-hydraulics-r1.json),
[`demo-pick-and-place-air-r1.json`](../jobs/examples/demo-pick-and-place-air-r1.json). The
[hydraulics and pneumatics skill](../unified_3d_modeling_engine/skills/hydraulics-and-pneumatics/SKILL.md) has the format and the limits.

### Drafting in 2D

A job with `"document_type": "drafting"` writes a DXF drawing: lines, polylines, circles, arcs, texts, hatches, dimensions and blocks with attributes, on layers with colours, line types and weights. With a `base` it changes a copy of a DXF
file you have: `move`, `copy`, `rotate`, `delete`, `change_layer`, `replace_text`, `set_attribute`, `rename_layer`, and new things. Ask the agent to look into the file with `query_dxf` first. The result comes with pictures (PDF, PNG, SVG), and
a change with `changes.csv` and a page that shows it in red and green. No Blender is needed.

Try the first change on a copy and open it in your CAD program: files saved by AutoCAD haven't been tested yet. Examples: [`demo-shop-plan-r1.json`](../jobs/examples/demo-shop-plan-r1.json),
[`demo-shop-change-r1.json`](../jobs/examples/demo-shop-change-r1.json). The [drafting skill](../unified_3d_modeling_engine/skills/drafting/SKILL.md) has the format and the limits.

### Looking at files

Ask the agent to show you a file, by its path or from a job: "show me plant.ifc", "open the drawing of that job". `view_drawing` takes DWG and DXF, `view_model` takes IFC, STEP, GLB, 3MF, STL and PCF. No CAD program is needed,
and the file is only read.

- In apps that support [MCP Apps](https://github.com/modelcontextprotocol/ext-apps) the viewer appears inside the chat. Everywhere else you get a page, one HTML file that needs no internet, which opens in a preview pane or any browser.
  `save_page_as` puts it where you want it, for example to send it to somebody.
- **Drawings:** drag to move, scroll to zoom, choose a sheet, switch layers, find a text, and measure from corner to corner (`M`). `F` shows everything again.
- **3D files:** drag to turn, right-drag or Shift-drag to move, scroll to zoom. Click a part for its name and size, then hide it or show only it. **Parts** lists everything by class, **Cut** opens the model along an axis, **Measure** works
  between corners.
- The viewer says what it can't draw ("Not shown"). Its limits: a cut shows hollow shells, not filled sections; round surfaces are made of flat pieces, so a size across one can be a little small; pictures on surfaces and inside drawings aren't
  shown; a PCF has no wall thickness or true shapes, so its pieces are drawn simply from their points and bores. DWG files of other programs may need a converter; DXF doesn't.
- A building of 5,000 elements took about 20 seconds to open, a 13 MB IFC file of another program about 40. The most the viewer takes is 3 million triangles.

### Loops
```json
{"op": "grid", "x": {"count": 5, "spacing_mm": 6000}, "y": {"count": 3, "spacing_mm": 4000}, "features": [
  {"op": "column", "name": "C-{letter(j)}{i+1}", "container": "$ground", "at_mm": [{"expr": "x"}, {"expr": "y"}],
   "height_mm": 3000, "profile": "HEA200", "as": "col_{i}_{j}"}
]}
```
- `repeat` takes `"for": {"i": [0, 5], "j": [0, 3]}`: ranges run like Python's `range` (`[0, 5]` is 0 to 4,
  `[0, 10, 2]` is 0, 2, 4, 6, 8), the first variable outermost. `{"in": [...]}` gives the values directly.
- `grid` takes `x` (and optionally `y`) as `{"count", "spacing_mm", "start_mm"}` or `{"at_mm": [...]}`, and gives
  the body `i`, `j`, `x` and `y` (mm).
- In the body, `{"expr": "i*6000"}` is replaced by its number and `{...}` in any text by its value
  (`"col_{i}_{j}"`, `"C-{letter(j)}{i+1}"`). Expressions are plain arithmetic (`+ - * / // %`, parentheses,
  `min max abs round floor ceil sqrt pick letter`, and `sin cos tan` in degrees for parts in a circle) on loop variables, `let` names and the job's parameters, read by a
  small parser of their own, never run as code.
- Aliases made in a loop must differ per iteration (`col_{i}_{j}`); later features and checks use the expanded
  names (`$col_4_2`).
- A job can have at most 5,000 features after expansion. `check_job` returns `features_after_expansion`, and
  `show_expanded: true` returns the expanded features. A problem in a feature made by a loop names the iteration:
  `features/8 (grid, i=4, j=2) → features/0/name`.
- The published `job.json` in `runs/<job_id>/verified/` is the expanded job. Writing the same features out by hand
  gives the same job hash.

### Values
Job numbers are millimetres. Any `*_mm` value can be a number, `{"param": "name"}`, `{"neg": ...}` or
`{"sum": [...]}`, so related parts move together when a parameter changes. Inside a loop, any value can also be
`{"expr": "..."}`. Arguments to `api` calls are in SI
metres, written `{"mm": 3000}`. Raw IFC attributes (the `attributes` of `edit_*` calls) are in the model's own
unit, written `{"model_mm": 200}`.

### Checks (`validation`)
`expect_counts`, `expect_props`, `expect_bbox_mm` (size, and `min_mm` for position), `expect_quantities`,
`step_match` (inserted STEP solids against their source: size, volume, faces and position), `clash`, `clearance`, `pid` (an existing P&ID written out), `flow_diagram` (a flow diagram job, see above), `ids` (an IDS file), `layout`, `allow_removed`. Always
checked too: schema validity (edits are judged only on errors they add), every alias present, every original element
kept (edits), every inserted STEP part true to its source in shape, size and position, Bonsai loads every element, previews render and aren't blank. Outputs get their own checks:
quantities, STEP export (read back; every part's volume, size and place compared, and parts from the job's own STEP files must be those exact solids), drawings (read back and measured).

Columns, beams, stairs, ramps, railings, roofs, curved walls and slab openings are measured in the finished model:
- **Columns and beams**: the line they stand or lie on, slope, length, end cuts, which way they are turned, size across, and the area of the
  cross-section (for named sections, against the published tables). `rests_on` in the evidence names what holds each beam end,
  and `free_ends` lists those that rest on nothing. This is geometry, not a structural design.
- **Ramps**: the slope, width and thickness of every run, the height and size of every landing, headroom, and what the top leads to: the
  floor level with it and the door there. Warnings, not failures: a slope over 1 in 12, a run that rises more than 760 mm, a width under 915 mm
  between the railings, short landings, a rise over 150 mm without railings on both sides, no floor or door at the top, a wall without a door in front of it, or only part of the door in
  front of it. These come from the [US guide to accessible ramps](https://www.access-board.gov/ada/guides/chapter-4-ramps-and-curb-ramps/); other countries differ, some are stricter.
  A plan whose arrow is missing, points down or gives the wrong slope fails.
- **Stairs**: number and height of the steps, length, width, landings, and at least 2,000 mm of headroom over every tread (change it
  with `min_headroom_mm`). A steep or shallow step, or no floor at the top, is a warning. These are common rules of
  thumb, not a building code check.
- **Railings**: the rail's height all along it, no gap wider than asked, and every post and baluster standing on a step or a
  floor. The default sizes are rules of thumb too: check the local building code.
- **Dormers and roof windows**: one layer of roof everywhere, the dormer's own slopes over it and the main one round it, walls that close it on three sides, the
  window's size and place, and a hole no larger than it has to be. Something that still runs through the hole, such as a rafter, is a warning. Whether the
  rafters next to it can carry the roof isn't checked: an engineer has to look at that.
- **Curved walls**: both radii, the ends, the height, and each opening's place.
- **Pipes**: every piece's size, bend radius and angle, every joint, both ends on their nozzles (bolt holes in line) or where the
  job left them open, every move followed, nothing run into, and `pipes.csv` equal to the measured pieces. Going through a
  wall, floor or roof is a warning: cut an opening for it. Fit and connection only: no pressure, flow or strength.
- **Roofs**: the whole plan covered, wings included, pitch, thickness and overhang. Anything sticking into the roof is a warning.

`clearance` keeps space free beside equipment: `[{"around": "$pump", "sides": ["+y", "-y"], "distance_mm": 800}]`. The zone is as
wide as that side of its bounding box and reaches from the floor to `height_mm` (2000). `ignore` is a selector for what
may be there.

The **layout check** looks at every part the job made or moved: does it touch something, stand on its own storey, and lie
near the building? By default it only warns (`warnings` in the result, and the part is red in the previews).
`"layout": {}` makes any finding fail the job; `{"max": 1, "ignore": "IfcLightFixture"}` allows some.

## Outputs

### Drawings
`"drawings": true` draws plans, elevations and sections at 1:100. The long form chooses:

```json
"drawings": {
  "views": ["plans", "sections"],
  "paper": "A3",
  "scale": 50,
  "dimensions": true,
  "schedule": true,
  "isometrics": true,
  "pid": true,
  "title_block": {"client": "Example client", "revision": "A", "status": "Preliminary", "drawn_by": "TR"}
}
```

- **Paper**: one size for the whole set. `"auto"` (the default) takes the smallest of A4, A3, A2, A1 and A0 that holds every
  view at the scale. Name a size and leave `scale` out, and the finest usual scale that fits is chosen (1:50, 1:100, ...).
  Give both and they are kept; if the drawings don't fit, the job fails and says which size or scale would. `"fit"` cuts
  each sheet to its drawing. Print `drawings.pdf` at 100 % ("actual size") to keep the scale.
- **DXF for CAD**: every sheet also comes as `drawing-*.dxf`, to work on in AutoCAD and other CAD programs. Plans, elevations and
  sections are drawn at real size in millimetres in model space, a plan at the model's own x and y, so that several plans lie over each other. The
  title block and notes are on a layout that shows the drawing at the sheet's scale. Isometrics and the schedule are drawn in the size
  of their paper. What a plan or section cuts, the dimensions, names, tags and the title block have a layer for each kind; everything seen beyond the cut,
  and nearly all of an elevation, is on one layer, *Outlines*. Lines keep their weights, and words
  are text you can edit; circles and arcs are true ones. Dimensions are lines and text, not linked to what they measure.
- **DWG**: `"dwg": true` in `outputs` adds each drawing as `drawing-*.dwg`, a file of AutoCAD 2000. The project's own engine writes it, so nothing has to be
  installed. A separate reader reads every DWG back, and it is compared with its sheet like the DXF. Labels have no white backing in a DWG.
  For 2D drafting the comparison is thing by thing, in every block too, and covers layers and dimension styles. Groups, data of other programs, a dimension's
  own overrides and the tie between a leader and its words stay only in the DXF. Rays, regions, 3D things and a second layout with things on it can't be
  written: an installed converter takes over where there is one, and otherwise the job says what it was.
- **GLB**: `"glb": true` writes the model for web browsers and 3D viewers, with names and colours. Parts and assemblies have it too, and `"3mf": true` for 3D printing.
- **PCF**: `"pcf": true` writes a file per line of pipe for isometric and fabrication programs: pipe, bends, tees, reducers, flanges and valves with their places, sizes and material. No gaskets, bolts, welds or
  gauges. The files were read back by a separate reader, but not opened in another piping program.
- **Strength of steel**: `strength` beside `features` works out columns, beams and braces under loads: `strength.csv` and `support_loads.csv`. The check proves the answer without solving again: the forces balance
  at every joint, and every bar bends as its forces bend it. **A first check: an engineer has to approve it.** What is counted and what isn't: skill `strength-and-pressure`.
- **Strength of a machine part**: `strength` in a part job names the held faces, the loads and the material. The solver is part of this project (`engine/`, Rust), so nothing has to be installed on Windows.
  You get the highest stress and where it is, the safety against yield, the movement, the support forces and a picture in colours. The check cuts the part with planes and adds up the stress on them.
  **A first check: an engineer has to approve it.** Example: `jobs/examples/demo-pump-bracket-r1.json`.
- **Pressure drop**: a `flow` on a pipe gives `pressure_drop.csv`: friction, fittings, valves and height for liquids, worked out again by the check from the measured solids.
- **Weights**: `"weights": true` writes `weights.csv`: what every line of pipe, vessel and structure (per material) weighs, empty and full of water, with its centre of gravity, and a total. Metal is measured on
  the solids. Valves, pumps, exchangers and gauges are only outlines, so give theirs: `"weights": {"contents_kg_m3": 850, "materials": {"Sandwich panel": 120}, "items": {"HV-1": 34, "P-201": {"empty_kg": 310, "full_kg": 325}}}`.
  What nobody gave is named in the `Not_weighed` column and in a warning, and isn't in the sums. Known by name: steels like S355 and P265GH, 1.43xx and 1.44xx stainless, concrete like C30/37 (2500 kg/m3 with its bars).
  Pipes without a material count as steel and say so. Bolts, gaskets, insulation, paint and what is in valves aren't counted. The check finds groups, contents and centres again in its own way.
- **Dimensions** (on unless `false`): openings, set-backs, walls and overall sizes around each plan, every room's
  clear sizes inside it (both arms of an L-shaped room), and the width and place of doors between rooms; storey levels, heights and
  the overall width on elevations and sections. Sections are cut through the building's walls, also when something long, like a ramp, stands outside. In millimetres; levels in metres. Outside dimensions run to the outer faces
  of the walls and room sizes between the inner ones, so a 4,500 mm wide wing with 250 mm walls has a 4,000 mm room; a note on
  each plan says so.
  Beside a slanting wall the numbers run along its face. A curved wall gets a thin line that follows it, with slim arrows, an arc sign
  before each number and the wall's radius on a line that points at its centre. Those lengths are measured round the face beside them,
  so a 1000 mm window reads a little more there (1006 at a radius of 2750); its straight width is in the schedule.
- **Schedule** (made whenever plans are drawn, unless `false`): doors and windows of the same size and kind get one mark (D1, W1),
  listed with sizes, sill heights, storeys and quantities on a last sheet and in `schedule.csv`. The mark stands beside each one
  on the plans: a circle for doors, a hexagon for windows, dashed for a window above the plan's cut. Plans at scales smaller
  than 1:200 have no room for tags. The model itself isn't changed.
- **High windows**: a window (or a door) that starts above a plan's cut (1.2 m over the floor) is dashed in a light gap across its wall, and a note on
  the plan says so. Its position isn't dimensioned; its sill height is in the schedule.
- **Beams**, rafters and braces above a plan's cut and below the next floor are dashed, and a note on the plan says so. They aren't named. A
  floor with nothing of its own gets no plan.
- **Pipes** on plans: a pipe above the plan's cut (1.2 m over the floor) and below the next floor is dashed, and every line made
  by the `pipe` operation has its name and size beside it ("P-103 DN100"), or at the end of a thin line with a dot on the pipe
  where there is no room. Valves have their names too. Not at scales smaller than 1:200. When a name fits nowhere the job fails: draw at a
  larger scale.
- **Pipes** on elevations and sections: every line and valve that can be seen there has its name, once; what a wall or a tank hides has none.
  Of pipes side by side on a rack, seen from the side, only those that show at least 0.7 mm of their width on paper are named (thinner pipes when nearly all of them shows);
  the plan and the view along the rack name them all.
- **Heights of pipes** on plans, elevations and sections: every stretch of a line that stays level has "CL 2600" beside it, the height of
  the pipe's centre line in mm above the floor of the storey it is on; a note on the sheet says so. A stretch ends where the line climbs. Stretches
  shorter than 8 mm on paper have none, and one without room is left out with a warning. For the bottom of the pipe, take off half its outside diameter.
- **Names of equipment** on plans, elevations and sections, for the STEP parts and assemblies the job inserts (`"equipment": true` for all
  equipment in the model, `false` for none): in the outline where it fits, else beside it, where it can be seen. An assembly has one name. One
  without room is left out with a warning; none at scales smaller than 1:200. An **equipment list** on a sheet of its own and in `equipment.csv` gives
  each one's kind, size along the model's x, y and z, the x and y of its middle, the height of its base above its floor, and its storey.
- **Piping isometrics** (made for the lines the job's `pipe` features make, unless `false`; `true` draws every line of pipe in the
  model whose pieces are joined through ports): one sheet per line with every length to the middle of bends and tees and to flange
  faces, heights (`EL`), what each end joins, supports, gauges, a north arrow, arrows with the flow (from `from` to `to`), and numbered parts with a bill of materials, gaskets and bolts included.
  Every pipe is a cut piece with its own number along the line (`1.2` is the second piece of part 1) and its length. Welds are numbered along the line too
  (`W1`, `W2`, …) and listed in `welds.csv` with their size, the two pieces they join and where they are; the weld of a branch is on the branch's sheet. When
  numbers don't fit, the sheet and a warning say so and `welds.csv` leaves the line out. A line with `data` has it in a table on the sheet.
  They are **not to scale**: long pipes are drawn short and short ones long so that everything can be read, and the numbers count.
  Sheets are A3, or the paper you name, and larger when a line needs it. A line too long for one A0 sheet gets none, with a warning.
  Look at the north arrow: a line whose valve would hide behind its own pipe is drawn from the next corner.
- **P&ID** (`"pid": true`; none by default): a piping and instrumentation diagram of the lines the job's `pipe` features make, on a sheet of its own.
  Equipment, line numbers, the way of flow (from `from` to `to`), and the valves, branches and reducers in the order they have in the model come from the
  model itself. What a model doesn't say you add:

  ```json
  "pid": {
    "equipment": {"P-1": "pump", "V-1": {"kind": "drum", "name": "Buffer vessel"}},
    "open_ends": {"P-4": "Storage, sheet 2"},
    "control_valves": ["HV-1"],
    "instruments": [{"tag": "LT-101", "on": "V-1"}, {"tag": "LIC-101", "place": "dcs"}, {"tag": "PI-101", "line": "P-1", "after": "HV-1"}],
    "signals": [{"from": "LT-101", "to": "LIC-101"}, {"from": "LIC-101", "to": "HV-1", "kind": "pneumatic"}]
  }
  ```

  `equipment` says how things are drawn: `vessel`, `column`, `drum` (lying), `silo`, `tank`, `pump`, `compressor`, `exchanger`, `filter` or `box`. What the `vessel` feature
  made has its symbol already, a valve of the kind `control` is drawn as one without being listed in `control_valves`, and so has what the `equipment` step made; STEP parts are boxes until you say what they are. An exchanger from the
  `equipment` step takes all four of its lines: the tube side's left and right, the shell side's above and below. An instrument is on a `line` (at its start, or `after` a valve or
  branch), `on` equipment, or only wired; `place` is `field`, `panel` or `dcs`. The layout is found for you and can't be set by hand. A diagram with too
  much on it for one A0 sheet is refused with advice to split it. It isn't to scale and says nothing about where things stand.
- **A P&ID that exists already** is compared with the model when you write it out in `validation.pid`:

  ```json
  "pid": {"equipment": ["T-1", "V-1"], "lines": [
    {"line": "P-1", "size": "DN100", "from": "T-1", "to": "V-1", "has": [{"tag": "HV-1", "kind": "gate"}, "P-2", "reducer"]}]}
  ```

  Every difference is named: equipment, lines and valves on one and not on the other, sizes, ends, direction of flow, kinds of valves, and the order along
  the line. `has` lists valves by tag, branches by the other line's name (a bypass twice: where it leaves and where it comes back), and `"reducer"`, from `from` to `to`; an end without equipment is `"open end"`. What you
  leave out (`equipment`, `size`, `has`) isn't compared. Copy it from the diagram, not from the job: a copy of the job agrees with itself and proves nothing.
- **Equipment** (tanks, pumps, pipework, furniture and parts of no special kind) is drawn as an outline where a view cuts it; walls, slabs,
  columns and beams are filled.
- **Title block**: the project's name, the drawing's title, scale, sheet number and date are filled in. `project`, `client`,
  `date`, `revision`, `status`, `drawn_by` and `checked_by` are yours to give; a field you leave out isn't shown.

### Files
Everything is published to `runs/<job_id>/verified/`:

| File | When |
|---|---|
| `<model>.ifc` | Always |
| `preview_sheet.png` | Always: four views on one sheet, one of them from above with the lowest storey cut open |
| `preview.png`, `preview_focus.png` | Always (whole model; the job's own elements) |
| `evidence.json` | Always: every check with its numbers |
| `quantities.csv` | `outputs.quantities` |
| `<name>.step` | `outputs.step` |
| `drawing-*.svg`, `drawings.png` (many large sheets go on in `drawings-2.png`, ...), `drawings.pdf`, `drawing-*.dxf` | `outputs.drawings` |
| `drawing-*.dwg` | `outputs.dwg` |
| `<model>.glb`, `<model>.3mf` | `outputs.glb`; `outputs.3mf` (parts and assemblies) |
| `<line>.pcf` | `outputs.pcf` |
| `weights.csv` | `outputs.weights` |
| `strength.csv`, `support_loads.csv` | The job has `strength` cases |
| `strength.csv`, `strength.json`, `preview_strength.png` | A part job has `strength` |
| `pressure_drop.csv` | A pipe has a `flow` |
| `pipes.csv` | The job has pipe runs: pipe per line with cut lengths, bends, tees, flanges, gaskets, bolts |
| `ducts.csv` | The job has ducts or cable trays: metres per run with cut lengths, bends, hangers |
| `schedule.csv` | With drawings, when the model has doors or windows |
| `footings.csv` | With a foundation plan: mark, sizes, top, quantity and concrete of the footings |
| `clashes.bcf` | Any clash found (open it in a BIM tool) |
| `worker.log`, `verify.log` | Always |

Your input files are copied into the job folder with their SHA-256 and never written to.

## Command line

The same operations without an AI client, for scripts and CI:

```powershell
.venv\Scripts\python.exe -m unified_3d_modeling_engine env
.venv\Scripts\python.exe -m unified_3d_modeling_engine check jobs\examples\demo-house-r2.json
.venv\Scripts\python.exe -m unified_3d_modeling_engine run jobs\examples\demo-house-r2.json
.venv\Scripts\python.exe -m unified_3d_modeling_engine status demo-house-r2
```

## Tips for good results
- Give the agent real dimensions and say which existing elements to touch; ask it to list what it assumed.
- Ask for the checks you care about ("prove the window is in the east wall at 900 mm sill").
- For work on existing files, ask the agent to `query_ifc` first so it uses the model's real names.
- Ask for drawings or the preview when you want to see the result; the agent should describe what it saw.
- For a picture to show a client, ask for a render of a finished job (`render_model`). It is made in the background on a quarter of the
  processor, so it works without a graphics card and you can go on with other work. The files are in `runs/<job_id>/renders/`.
- When a clash involves an existing element, ask for the BCF file instead of letting the agent move things.
