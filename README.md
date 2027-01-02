# Unified 3D Modeling Engine

**Unified 3D Modeling Engine** (`unified-3d-modeling-engine`; called *Blender MCP* until December 2026) is an MCP server that lets an AI agent
(Claude, or any MCP client) build, edit and check **IFC building models**, bring **STEP CAD parts** into them,
and make **machine parts** from sketches and **assemblies** of them as exact STEP files, **bent sheet metal parts** with their flat pattern for the laser, **welded frames** with their cut list, and draw **flow diagrams**, the **electrical diagrams** of motor control panels and **hydraulic and pneumatic circuits**, and **2D DXF drawings**, new ones or changes to a file you have, using headless **Blender + Bonsai** and an open CAD kernel.

The agent doesn't drive Blender step by step. It writes a *job*: a JSON description of what to build and how to
prove it. The server then:

1. checks the job before anything runs, including every IfcOpenShell call's name and arguments;
2. builds it in a headless Blender process;
3. **verifies the result in a separate, fresh Blender process** against the checks the job declared;
4. returns evidence: pass or fail per check, measured numbers, preview images, and the files.

It also ships **skills**: a main skill on how to write, run and fix jobs, one for machine parts, one for sheet metal, one for welded frames, one for assemblies, one for flow diagrams, one for electrical diagrams, one for hydraulics and pneumatics, one for 2D drafting, and 13 IFC reference skills (profiles,
materials, geometry, MEP, relationships...). The server serves them over MCP, so every client gets them, including
clients that can't read files from disk.

> **Status:** works and is tested on Windows 11 with Blender 5.2 LTS and Bonsai 0.9. macOS and Linux are
> written for but untested (see [docs/installation.md](docs/installation.md#macos-and-linux)).

**Contents:** [Quick start](#quick-start) · [Why jobs](#why-jobs-instead-of-commands) ·
[What it has built](#what-it-has-built) · [Where it stops](#where-it-works-and-where-it-stops) ·
[Install](#installation) · [Connect](#connecting-to-an-mcp-client) · [Use](#using-it) ·
[Job format](#the-job-format-in-brief) · [Tools and skills](#tools) · [Settings](#settings) ·
[Safety](#safety) · [Docs](#documentation)

---

## Quick start

On Windows 10 or 11, with [Blender 5.2 LTS](https://www.blender.org/download/), the Bonsai extension and
[uv](https://docs.astral.sh/uv/) installed:

```powershell
git clone https://github.com/Taran-red/unified-3d-modeling-engine.git
cd unified-3d-modeling-engine
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.venv\Scripts\python.exe -m unified_3d_modeling_engine env          # should report "status": "PASS"
claude mcp add unified-3d-modeling-engine --scope user -e "PYTHONPATH=$PWD" -- "$PWD\.venv\Scripts\python.exe" -m unified_3d_modeling_engine.mcp_server
```

Then ask your agent: *"Call blender_environment and tell me the status."* The full steps, other clients and
troubleshooting are below and in [docs/installation.md](docs/installation.md).

## Why jobs instead of commands

Most Blender MCP servers forward code or commands to a running Blender window and report what the script printed.
That is flexible, but the agent can't tell a model that *looks* finished from one that is *right*, and a mistake in
step 3 of 20 surfaces only at the end, if ever. The Unified 3D Modeling Engine is built around proving the result:

| | Typical Blender MCP | Unified 3D Modeling Engine |
|---|---|---|
| What the agent sends | Python or commands, one at a time | A whole job: parameters, features (with loops for repeated elements), outputs, and the checks that prove it |
| Before running | Nothing | Schema check, cross-field rules, and every IfcOpenShell call checked against the installed version, with suggestions |
| Who says it worked | The script's output | A **fresh Blender process** re-opens the saved file and measures it |
| Checks available | None built in | Element counts, properties, sizes and positions, exact STEP geometry match, clashes, IDS, quantities, drawings read back, stairs and roofs measured, floating or misplaced parts, schema validity, "nothing else was deleted" |
| Failure | A traceback | Which check failed, with the numbers (e.g. "min corner 60 mm off"), and the skills to read |
| Re-running | Starts over | Same job = cached result; a changed job gets a new id; attempts and host faults are bounded |
| Your files | Often edited in place | Inputs are copied and hashed; results are published atomically to `runs/<job_id>/verified/` |
| Knowledge | Whatever the model remembers (often old API names) | Skills served by the server, each checked against the installed IfcOpenShell and annotated where they differ |
| Code execution | Usually any Python | No free-form Python: only checked `ifcopenshell.api` calls and a small, safe expression language |
| Speed | Depends on the open session | Blender started in advance: about 3 to 10 s per job after the first (about 15 s) |

The checks also catch the agent's own mistakes. Real examples from testing: a part flipped the wrong way (same size,
wrong corner), a profile 1000 times too small because of a unit mix-up, a selector with an unquoted name, and an
elevation labelled with the wrong compass direction.

## What it has built

Every item is a job that ran and passed verification (details in [docs/capabilities.md](docs/capabilities.md)):

- A **house shell from 4 parameters**: 4 walls, 2 slabs, a door and 2 windows. Net wall area after the door is
  checked to the m² (24.0 gross, 21.9 net).
- A **two-storey cottage** with a stair, its stairwell, a gable roof and gable walls. The checker measures the finished
  mesh: 17 risers of 176.5 mm, 2,094 mm of headroom, the roof's pitch, thickness and cover. The same house without
  the stairwell fails, naming the treads that are too low.
- An **L-shaped two-storey house** with a roof that turns the corner, a stair with a quarter-turn landing, and a curved
  hall wall with a door in it. Its 8 drawings are dimensioned, each number read back against the model. The second
  version has **railings** up both sides of the stair and round the stairwell: every post and baluster is checked to
  stand on a step or the floor, with no gap over 100 mm.
- A **six-room flat** drawn on A3: asked only for the paper size, it chose 1:50, and measured every room both ways
  and every inner door from its nearest corner.
- **Editing a model made by another tool** (IFC2X3, metres, with 5 schema errors of its own): adding a window,
  tagging elements, taking 143 quantities. The edit is judged only on the errors *it* adds, and every original
  element must survive.
- A **bearing housing made from sketches**: flange, boss, bearing seat, bolt holes, tapped holes, a rounded root and a chamfer, driven by parameters, out as an exact STEP
  file and an STL. Points on both sides of every face are compared with the job by separate maths, so a hole 0.1 mm off is named.
- A **sensor bracket for a 3D printer**: the finished STL is measured for thin walls, narrow gaps, holes that are too small, anything hanging in the air and the printer's bed, and each problem names its feature.
- An **8-part pump skid from a STEP assembly**: parts matched to their STEP solids by volume and size (within
  0.05 %), inch and mm units converted, a flange rotated onto a nozzle and proven to sit on it.
- **Plans, elevations and sections** (SVG, PNG and PDF, at scale). The checker reads them back: every cut wall sits
  where the model puts it (0 mm off), printed room areas equal the modelled footprints, and every dimension matches
  what it measures. Every fault planted in deliberately tampered drawing sets was found.
- **Clash detection** with a BCF file for BIM tools, and **STEP export** read back by a separate CAD kernel
  (0.0 % volume error).
- A **steel frame** of 9 columns and 16 beams (HEA 200, IPE 300, IPE 200) from one step per member and three loops. The
  checker measures each one's place, length and cross-section against the published section tables, and says what
  every beam end rests on. A second one has a **pitched top**: rafters that meet at the ridge, and diagonal braces. Plans show the
  members above their cut dashed. Windows above the cut are dashed in their walls.
- The frame of a **warehouse**, 30 x 18 m, on a named grid: columns and beams are placed at "B/4" instead of by coordinates, and the lines, their names and the bay
  sizes are on every plan, elevation and section. The checker finds each column on its crossing, or says how far off it is.
- The steel of a **hall in one step**: two spans of 24 m, 48 m long, 8 m to the eaves, as 188 parts with haunches, base plates, eaves beams and braces, from span, bays,
  eaves height, pitch and four sections. The checker measures it again (23.61 m clear width, 7.33 m clear height, 71.4 t). It has no strength calculation.
- A **closed warehouse with its foundations**, 36 x 24 m, in three steps: the frame; its skin (120 purlins, 154 rails, gable posts, roof and wall panels, a sectional and a
  roller gate, doors and windows with their framing, two rooflights); and 20 pads with 20 ground beams. Its foundation plan marks every footing (F1, F2, GB1) and lists sizes, tops and concrete (54.4 m³). The checker
  measures it all again: 913 m² of roof, 848 m² of walls, every column on its pad, nothing running into anything else, and the room above and behind both gates free for their tracks.
- A warehouse with **three loading docks**, its floor 1200 mm above the yard: at each sectional gate a leveller in a pit that is open to the yard, bumpers and a canopy, and a dock wall
  with a hole for each pit. The checker finds each dock from its door and the floor's edge, measures every part and says how far the leveller reaches (312 mm up or down).
- A **tank farm** without a single STEP file: two 45 m³ tanks in a bund that holds 50 m³ with them in it, a lying vessel, an upright one on legs and a silo on a skirt, each from its sizes in one step, with
  flanged nozzles that three pipes join. The checker measures every shell, end and nozzle again from the finished solids, and what each holds.
- A small **distillation unit** without a STEP file: column, condenser, reflux drum and two pumps from the sizes on their data sheets, nine pipes and their valves, and the P&ID read back from the model. The
  checker looks for metal where each size says there is some, and for none beside it, and measures every nozzle. Its **flow diagram** is a job of its own, with ten streams and their table: the checker adds up what flows into
  and out of every machine from the printed numbers, and follows each stream along the pipes of the 3D model.
- The **electrical diagrams of a motor control panel**: a pump, a reversing conveyor, a star-delta blower and a pump started by a controller, from their ratings. Nine A3 sheets (single line, power, control, lists), which the
  checker reads by their lines alone and then operates: every button, trip, timer and the emergency stop, looking at which phases reach which motor.
- The **body of a control box** from its panels: a STEP file, the flat pattern as DXF with cut and bend layers, a bend list, and a drawing with numbered bends. A second program folds the sheet by its own reckoning and looks for metal on
  both sides of every face, hole and bend, then compares each line of the flat pattern with the unfolded part.
- The **hydraulic circuit of a press** and the **pneumatic circuit of a pick-and-place unit**, from bores, pressures and what each valve should do at rest. The checker reads the symbols and lines, switches each coil on and follows
  the pressure: every axis has to move both ways, be slowed where it was asked, and hold its load when the valve is in the middle.
- The **floor plan of a machine shop** as a DXF drawing with layers, blocks and dimensions, then **a change to it**: machines moved, turned, copied and renumbered, a bench added. The result comes with a list and a picture of the changes
  (red as it was, green as it is now), and everything nobody asked for is the same in the file, line by line.
- A **flow control station** from one field of a pipe: control valve with its actuator, two block valves and a bypass with a globe valve, on the P&ID with its transmitter and controller. The checker follows the
  finished line from end to end and wants tee, block valve, control valve, block valve, tee, in that order.
- A **pump line with its instruments on the pipe**: pressure gauge, thermometer and pressure transmitter, each with its coupling and, for pressure, a root valve. The same three are on the P&ID in their
  place along the line, and in the instrument list. The checker measures each one from its mesh and looks for it on the straight where the job wants it.
- An **air receiver with its relief valve**, built from the valve's API 526 orifice letter and shown on the P&ID as an angle valve with its spring. The checker measures both flanges and their distances from a second copy of
  the maker's table.
- A **crane hall**: a 20 m wide steel hall with a 5 t overhead crane on brackets at its columns, in one step. The checker keeps the room free that the crane needs along the whole hall, and says how high and how far
  its hook gets.
- A **packing line** of belt and roller conveyors, each from its sizes in one step: rising, falling, and through a wall. The checker finds the rollers, legs and motors again in the finished shape and keeps the
  way of the loads free
- A **workshop's services**: ducts, round and rectangular, and a cable ladder from their corner points, with bends, hangers, a cutting list, and their sizes and heights on the plan. The checker measures each piece
  again and finds a crate that stands wholly inside a duct
- A **racked warehouse**, 24 x 36 m, with twelve rows of pallet racking and a tunnel through them from one step: 792 pallet places, counted again from the finished model. The checker keeps the aisles, the
  tunnel, every pallet place and the 500 mm above the top loads free, and names whatever stands in them
- An **equipment platform** 3.6 m up with a stair, a walkway and two caged ladders: steel, deck, railings, toe plates and ladders come from one step for each of the two decks. The checker
  measures every rung, rail and joist again and makes sure that nothing stands where people climb. A mezzanine floor is the same step with more rows of columns.
- A 36 m **pipe rack** with two levels of steel and nine lines side by side, laid in two steps; two branches rise over the side and drop to the ground.
  Every line gets its isometric, and the plan names each with its height
- A **tank hall**, 18 x 12 m: a bund round two tanks, a pump pit, a drain trench and saw cuts in the floor. The checker works out what the bund holds with the tanks standing in it
  (15.4 m³ where the job asked for 10), finds every pit as deep and every joint as wide as asked, and compares the names on the plan with the concrete.
- A **plant room**: a tank and two pumps from STEP files joined by five pipe runs in DN100 and DN50, with bends, tees and
  flanges, 800 mm kept free on three sides of each pump, and a pipe list with cut lengths. The checker finds each nozzle
  in the equipment's own geometry again and measures the joint: 0 mm off, bolt holes in line. On the plan, pipes under the
  ceiling are dashed; plans, elevations and sections have the name and size of every line, the name of every valve and the height of every level stretch of pipe,
  and of the tank and the pumps, which are also in an equipment list with their sizes and places.
- A **P&ID drawn from the 3D model**: equipment, line numbers, valves, branches and reducers in the order they have in the model, with the instruments and
  control loops you add. The checker reads the finished sheet by its shapes and words and compares every connection with the measured pipes.
- **Piping isometrics**: a sheet for each line of pipe with its lengths, heights, ends, supports, gauges, numbered parts, welds and
  cut pieces, arrows with the flow, a bill of materials with gaskets and bolts, and the line's design data, compared by the checker with the measured solids. The welds are also in `welds.csv`.
- **Changes to finished buildings**: a wall moved with everything that hangs on it, two rooms joined, one split, a window made larger, a storey
  put on top. Each comes with a list of what changed, and the checker proves that nothing else did. Also two dormers and a roof window cut into a cottage's roof.
- A generated **ten-storey office block** of 4,360 elements, with 17 dimensioned sheets and its quantities, in 9 to 10 minutes.
- **Door and window schedules**: numbered types with sizes, sills and quantities on their own sheet and in a CSV, and the
  same number in a tag beside every door and window on the plans.

## Where it works, and where it stops

**Reliable (one-step operations, verified many times):** new IFC projects with storeys; straight walls with
alignment; slabs from any outline; openings with doors and windows (also in other tools' walls); STEP parts and
assemblies (exact geometry in IFC4, faceted otherwise); placement by parameters and rotations; property sets;
quantities; clash checks; drawings (named by the model's TrueNorth, with a north arrow and door swings on plans, dimensions
and a title block, also as DXF for CAD); STEP export; edits to existing IFC2X3 and IFC4 files; `repeat` and `grid` loops.

**Newest, tested on four buildings:** changing a finished building by moving a wall ("make the living room 1 m wider"): the walls that end at it,
floors, roof, rooms, doors and windows follow, with a list of every size before and after, and a check that nothing else changed. A part of a wall
moves too, as a bay or a recess ("make only this room 1 m deeper", "set the front door back"), and named equipment or furniture can go along. A bay under another
storey can get its own lean-to or flat roof against the wall above, in the same step, and a bay under a pitched roof a gable of its own that runs into it. Ask for a
distance or for the size you want ("make the living room 4.5 m wide"): the job works out the move, and the check measures the finished room.
**Taking out a wall** ("knock these two rooms into one"): the inside wall goes with its doors, the rooms beside it become one with the right area, and
the result names what stood on or against the wall.
**Putting in a wall** ("make a meeting room out of part of this office"): it runs from wall to wall and is a copy of an inside wall that is there, the room
becomes two with the right areas, and furniture belongs to the room it stands in. A wall that would end on a window or run through a column is refused with the sizes that fit.
**Changing a door or window** ("move this window 500 mm", "make the door 1 m wide"): it goes along its wall, up or down, or gets another size, always together with
its hole. What is in the way is named, with how far or how wide it can go. A door or window that any job leaves beside its hole now fails the checks.
**Another storey** ("put a floor on top") is one step too: the top storey's walls, floor, columns and rooms are copied up with their windows and inner
doors, and the roof goes up with them.

**New, tested on one plant room:** steel pipe runs (DN15 to DN300) between equipment, with long radius bends, tees, reducers
at the nozzles, flanged valves (gate, globe, ball, check, control), control stations with a bypass in one step, round holes through the walls and floors they cross, and PN10, PN16, PN40, class 150 or class 300 flanges; clearance zones beside equipment; the pipe list. They check **fit and connection only**.

**New: machine parts** from sketches and features (extrude, revolve, sweep, loft, holes, rounded and cut-off edges, shells, mirrors), driven by parameters, out as an exact STEP file
and STL. The check knows the job's own maths and measures the finished file with it: about a hundred random parts were made and checked, and 105 of 106 numbers changed on purpose were noticed.
Each can come with its **dimensioned workshop drawing** (views, sections, hole notes, fits, title block; PDF, SVG and DXF), read back and measured on the solid: of 62 fresh random parts 57 got a right sheet and the check stopped the other five.

**New: assemblies.** Machine parts, STEP files, standard bolts, nuts, washers and ball bearings are put together by how they fit (faces touching, axes in line, bolts through a hole pattern) into one STEP file. A second
program measures every mate in that file, looks for clashes, and checks that every screw sits far enough in its thread or nut. The sheet has views, sections, the items drawn apart with numbers, and a parts list; it is
read back and compared with the file. Tried on two examples (a bearing unit with 25 items; a motor, coupling and gearbox on a base frame with 22) and on about 100 random ones.

**New: loads, pressure drop and more file types.** A job can work out its steel frame under loads (stress, buckling, deflection, foundation loads) and the pressure lost in its lines of pipe. The checker doesn't trust the solver: it
proves that all forces balance and that the bars bend the way those forces bend them. `outputs.weights` lists what every pipe line, vessel and structure weighs, empty and full, with its centre of gravity. Models also come as GLB for a web browser, pipe lines as PCF, parts and assemblies as 3MF, and drawings as DWG, written by the project's own engine.
First checks only: an engineer has to approve the result.

**New: flow diagrams.** Process flow diagrams and block diagrams with numbered streams and a stream table, as PDF, PNG, SVG and DXF. A diagram whose flows don't add up is refused. A second program reads the finished sheet back,
and a plant model can be held against its diagram. About 350 random plants came out right, and 707 faults planted on 80 more were all found; against 1,500 random models a missing line or a stream moved to other equipment was named every time.

**New: electrical diagrams.** The single line, power and control diagrams of a motor control panel (direct, reversing and star-delta starters, interlocks, lamps, emergency stop) with standard symbols, wire numbers and references between sheets,
and its wire, terminal, cable and parts lists. Ratings that can't carry a motor's current are refused. A second program recognises every symbol by its shape, follows every wire and operates the panel as drawn; it was tried on about 150
random panels, which all read right, and on 470 random faults, of which the few it missed led to fixes. Nothing is calculated, and a qualified electrician has to check a panel before it is built.

**New: 2D drafting.** Draw a DXF from a job, or change one that somebody else made: move, copy, turn, delete, change layers, words and block attributes, add things. The file's own text is edited in place, so what isn't touched stays as it was.
Every change says how many things it must find, and with another number nothing is changed. A second program makes the same changes with other tools and compares. On random chains of changes that weren't used while building it, no wrong
result got through in the last round; earlier rounds found faults in the check itself, which are now tests.

**New: welded frames.** Give the middle line of each bar and what its ends are cut to. The result is a STEP file, a cut list with lengths and angles, and a numbered drawing. All 16 faults designed for its check were found. Of 351 random small
changes to frames nobody had looked at, 24 weren't reported: 23 of them leave the frame as it was, and one was the root radius of an I section, which isn't checked.

**New: bent sheet metal.** Panels and the walls on their edges give a STEP file, the flat pattern as DXF, a bend list and a drawing. The bends are worked out by DIN 6935 or with the K factor of your workshop, and compared with a published
example; a trial bend still has to confirm them for your metal and tools. Its check found every fault it was designed for, but missed almost half of 242 random changes to drawings of other parts. After the repairs the misses in 277 further
changes were small shifts of short dashed lines or of words in their cell, dashed lines that lie under another line, and a few lines under a third of a millimetre long.

**New: hydraulic and pneumatic diagrams.** One circuit with up to six cylinders or motors: supply, directional valves with their positions, pilot-operated check valves, throttles, limit switches, a parts list, and each axis's force and
speed. A load that the pressure can't move is refused. It was tried on over 300 random circuits, which all read right, and on about 2,000 random faults on others: the faults it missed led to fixes, and what it still doesn't see in the last
round changes nothing in the meaning (a spring drawn mirrored, a tag on the other side of its symbol). Losses aren't calculated, and a qualified person has to check a circuit before it is built.

**Newer, tested on fewer models:** columns, beams, rafters and braces, level or sloping (steel sections by name, or your own rectangle, round, I, box or pipe); door and window schedules with tags on the plans; stairs (straight, or with landings and quarter or half turns), ramps (e.g. a wheelchair ramp to a door, with landings and turns, and an arrow with the slope on the plans), railings on them and along floor edges, slab openings, curved walls,
and gable, hip and shed roofs, with wings for L, T, U and cross plans, dormers and roof windows in them (IFC4 and IFC2X3, millimetre and metre models); the layout check for parts that float, sit on the wrong
storey or lie outside the building. The stair limits (headroom, riser, going) and the railing defaults (1,000 mm high, 100 mm gaps) are common rules of thumb, **not a building
code check**.

**Works with care (low-level `api` features plus reference skills):** anything `ifcopenshell.api` can do in one call
per step: other profiles, materials and material sets, element types, MEP systems,
relationships, classifications. The agent writes one feature per call. The server checks names and arguments
before running, and verification proves the result, but each new kind of element needs its own checks. Proven so
far: a typed steel column.

**Not supported (yet):**
- Ramps have straight runs of one slope and width: no curved ramps, flared sides, kerbs or side slopes. The limits it warns about are one country's common rules, **not your
  building code**. Whether a door swings over the ramp's landing isn't checked. Beams are straight, and a sloping one can't be rolled about
  its own line or notched over a support. No spiral or winding stairs.
  Dormers have a gable or shed roof as thick as the main one, and the rafters they cut aren't trimmed or checked for strength. Railings come in one style (square posts, a top rail, upright balusters), go on stairs and ramps made in the same
  job or along straight-sided paths on a level floor, and have no wall-mounted handrails. A roof's wings share its pitch and eaves height.
- Moving walls: straight upright walls, moved square to themselves. A size is a clear width, not a floor area. Part of a wall moves only when the wall is a plain rectangle, one part per job. Under
  a pitched roof a bay needs a gable of its own, on the roof's low side and lower than its ridge; a recess there, or a bay in a gable end, is refused. A bay gets its roof only in the step that makes it. A curved or slanting wall that meets the
  moved one, a sloping or slanting beam that ends on it, a shed roof across its slope, and a roof that would need more or fewer sides are refused. Foundations,
  pipes, equipment and furniture stay where they are unless the job names them; what stood against the wall is listed. Sizes stored by other programs under their own names aren't updated, and the result says so.
- Taking out walls: whole, straight inside walls. Rooms with different floor or ceiling heights can't be joined. Whether the wall carried anything is not
  checked, only what stood on it and whether the model calls it load-bearing.
- Putting in walls: one straight wall per job, square to a wall of the room, with a level top (not up into a pitched roof). The model needs room objects.
- Doors and windows: in straight walls only. A framed window or a panelled door from another program keeps its frame, bars and handles when it gets another size; one with
  an arch, a diagonal bar or separate parts can only be moved.
- Another storey: on top only, a copy of the top storey, one per job. The stair up to it is a step of its own. Walls that run up into the roof in one piece, a flat
  roof between parapets and a top storey without a floor slab are refused. Whether the walls and foundations below carry another storey is not checked.
- Structural design: steel columns, beams and braces can be worked out under given loads, as a first check that an engineer has to approve. Connections, plates, slabs, foundations, haunches,
  sway of the whole frame, earthquakes, fatigue and load combinations are not. A beam end that rests on nothing is mentioned, not judged. Steel by
  name is HEA, HEB and IPE; other series need their sizes.
- Pipe design: pressure drop for liquids only, one line at a time with its branches; no gas or steam, no stress or insulation, and no slope, gaskets or bolts. A run
  goes where the job sends it. When it runs into something the check fails and suggests `via` moves that go round, square to the axes only;
  it knows nothing of doors and walkways, and changes nothing by itself.
  Bends are 90° or 45°; tees leave square only. A reducer goes on a nozzle; a line can't change size halfway or at an open end. Valves
  have the standard length and flanges but a simplified shape, and their height is a rough guess unless you give it; they don't show
  which way a check valve opens. A control station has valves of the line's size: no smaller control valve between reducers, no drains. Holes for pipes are round, one per pipe, and take plain straight pipe only: no sleeves, fire sealing or lintels. Supports are
  simple posts, hung clamps and wall brackets at a set spacing, on level pipe only: their strength isn't calculated, risers get none, and there are no
  guides, anchors or shared frames. Plans, elevations and sections name every line and valve they show and give the heights of level pipe, but no lengths (the isometrics
  have them). Pipes from another tool's file are drawn, but not named.
- Drawings come as DXF for CAD. DWG files are of the AutoCAD 2000 kind; they were read back by this project's own reader and by LibreDWG, but not yet opened in AutoCAD itself, and labels have no white backing in them. DWG files of others can't be read in. In a DXF the dimensions are lines and numbers, not CAD's own linked dimensions;
  there are no blocks, and what is seen beyond the cut (nearly all of an elevation) is on one layer. The files were read back by two separate readers and drawn by one of them, but not opened in AutoCAD itself.
- Machine parts: drawings give all sizes of extruded shapes, turned shapes, holes, rounded and cut-off edges; for lofts, sweeps, arcs in a path and corners that later cuts leave, the sheet says that sizes are left out. No detail views, no form and position tolerances. On a few odd parts, where shapes poke through each other, the CAD kernel draws a hidden line as visible: the check then stops the job. Threads are written down, not cut as a helix. No free-form surfaces, drafts, gear teeth or lettering;
  a rounding has one radius, a loft is straight between two shapes, a sweep is a round bar. How deep an edge is cut that an earlier rounding made can't be measured, and the result says so. Under the rim
  of a shell that opens through a slanting face the wall may be thicker than asked for. Strength of a part (`strength` in the job) is a first check that an engineer has to approve: compared with finely divided CalculiX models of ten random parts, its highest stress was from 6 % too low to 9 % too high; the material is linear and the movement small; one set of loads at a time, all acting together; a force is spread evenly over whole faces (a pin's hole is pushed all round, not only where the pin bears); `slide` also holds against lifting off; no contact, bolt preload, buckling, fatigue, heat, vibration or stress in welds; the stress right next to held faces is left out of the peak and only reported; at a sharp inner edge there is no result, so round it; along the edges of a loaded face the stress can be some 5 % off; only places that already show 70 % of the highest stress on the first grid are looked at closer (six at most), so a very small notch elsewhere can be missed; assemblies aren't worked out.
- Assemblies: a limited list of standard parts (ISO 4014, 4017, 4762, 4032 and 7089 from M3 to M30, and common deep groove ball bearings), with threads as plain cylinders and bearings simplified inside; no springs, seals, keys, retaining rings or
  gears. Nothing is calculated (strength, bearing life, bolt load), and whether the parts can be put together in that order or turn all the way round without hitting isn't checked. In a STEP file from elsewhere a thread can't
  be told from a plain hole: that gives a warning. An assembly used inside another loses its inner names and has no mass. The sheet has overall sizes only, no detail views, and takes one to two minutes for 25 items.
- Flow diagrams: one sheet per job, mass flows in kg/h only, no heat balance and no control loops; nothing is calculated but the sums. Held against a model, lines without a stream aren't mentioned, and the order of branches along a
  line isn't compared.
- Electrical diagrams: one motor control panel per job, A3 only. Cables, voltage drop, short-circuit currents and selectivity aren't calculated, and the emergency stop is a plain contact, not a rated safety circuit. No frequency drives, soft
  starters, two-speed or single-phase motors, controller cards or panel layouts. Tags and wire numbers follow the engine's own scheme, the symbols weren't compared with the text of IEC 60617, and the motors aren't compared with a 3D model's.
- Welded frames: no welds in the job (sizes, symbols, lengths), no strength, no saddle cuts on round tubes, no notches into I sections or angles, no holes in bars, no bent tubes. The drawing has overall sizes only, not where each bar sits.
- Sheet metal: one sheet of one thickness with straight bends of 5 to 135°. No hems, rolled parts, louvres, countersinks, closed corners or cuts across a bend, and no nesting. Tools, bending order, force and the smallest radius for the metal
  aren't checked, and holes have no sizes on the drawing, as they are cut from the DXF.
- Hydraulic and pneumatic diagrams: one circuit per job with up to six axes on one A3 sheet, one pump with a fixed flow. No proportional, sequence or counterbalance valves, no variable pumps, no vacuum. Forces and speeds are without losses; pipes,
  hoses, cooler and accumulator aren't sized, and the coils aren't tied to an electrical diagram. The symbols weren't compared with the text of ISO 1219.
- 2D drafting reads and writes text DXF from R12 on, no DWG as a base. It was tried on files made by a DXF library and roughened, not yet on files saved by AutoCAD or another CAD program. In a file that is changed, dimensions can be moved or
  deleted but not copied, turned or added, what is inside a block can't be edited, and hatches and dimensions don't follow an outline that moves. Nothing checks that texts keep clear of each other.
  As DWG it leaves out groups, data of other programs, a dimension's own overrides and the tie between a leader and its words, and refuses rays, regions, 3D things and a second layout with things on it.
  The DWG's leaders, blocks, dimensions and patterns were written after the published description of the format and read back by this project's own reader only, not by another program yet.
- P&IDs show the lines a job makes, one sheet per diagram; their layout can't be set by hand, a pump takes three lines at most, a relief valve's set
  pressure isn't shown, and interlocks have no symbols yet. The symbols follow common practice; they weren't compared with the text of ISO 10628-2 or ANSI/ISA-5.1.
- Isometrics aren't to scale. A line that doesn't fit one A0 sheet, or that can't be drawn clearly, gets none (a warning says so). They have no spools, revisions or continuation over several sheets yet, and no welds of branches: those are on the branch's own sheet.
  A check valve's direction isn't shown.
- Conditions inside a job (if/else). Loops are supported up to **5,000 features after expansion**. Largest run so
  far: an 800-column grid (4,808 features), about 9 s of build and checks.
- General Blender work (your own materials and textures, interior renders, animation, sculpting; `render_model` gives plain pictures from outside). This is an
  IFC/BIM tool.
- Watching the model being built live in an open Blender window.
- Your own title-block template, or paper other than A4 to A0 (US Letter, for example). Spaces too
  small on paper for a readable number get no dimension, and neither do openings in walls that are neither straight nor round. The schedule's columns and marks (D1, W1) are fixed, and the marks aren't written into the model.
- Weights: valves, pumps, exchangers and gauges are only outlines in the model, so their weight has to come from you; what has none is named, never guessed. Bolts, gaskets, insulation and paint
  aren't counted, and pipes without a material count as steel.
- PCF files are written, not read back in as pipes, and none was opened in another piping program. They have no gaskets, bolts, welds or gauges.
- Strength without being asked: steel halls, beams, foundations, floors and pits have the sizes you give them, and unless the job has a `strength` case nobody has calculated whether they hold. The skin of a hall
  has flat panels and box or I sections: no Z or C purlins, gutters or flashings.
- Floors: joints run along X and Y only, with none round columns, and pits have square corners, a level base and no covers, sumps or ladders. Plans name pits and bunds but don't give the distance to
  them or to the joints, and the foundation plan leaves them out.
- Loading docks: a leveller is a plain plate that lies level, without its lip, legs or hydraulics. No dock shelters, wheel guides, lights, or sloping yards, and a dock's canopy isn't
  on the plan. The leveller's reach is worked out from its length only.
- Pipe racks: lines lie straight on the steel, without shoes, guides, anchors or insulation, and only on racks along X or Y. No expansion loops, no trays, and all racks have two rows of columns.
- Line data (service, pressure, temperature, insulation) is written down as given: no wall or pressure class is worked out from it. The instrument list has the gauges and transmitters that stand on pipes, without ranges; level and flow instruments are on the P&ID only.
- Pipe specs: butt welded pipe with weld neck flanges only (no socket welds, threads or olets yet). Gaskets are counted, not modelled, and bolt lengths should be confirmed before ordering.
- Tanks, vessels and silos: sizes only, no pressure or strength calculation; no manholes, stiffeners, insulation, coils or agitators; nozzles up to DN300 that point straight out.
- Pumps, exchangers and other equipment from sizes are plain shapes: right in their nozzles, base, motor and outside sizes, not in how they look. End suction pumps and shell and tube exchangers with one arrangement of
  nozzles have their own step; everything else is put together from boxes, cylinders and cones.
- Conveyors: straight belts and rollers on legs; no curves, lifts or troughed belts, and no drive power or strength worked out.
- Overhead cranes: a straight runway with one bridge; rough sizes until you give the maker's, and no strength, deflection or wheel loads worked out.
- Ducts and cable trays: straight runs and bends with hangers; no branches, reducers, dampers or grilles, and no air flow or cable fill worked out.
- Pallet racking: straight blocks with all rows alike, and no strength, floor load or sprinklers worked out. Aisle widths and tunnels aren't marked on the plan, and the room to turn at the ends of the rows isn't checked.
- Platforms: rectangular decks only, and a deck is a plain plate, not a grating with its bars. No bracing, gates at ladders, rest landings on tall ladders, or decks round a tank.
  Railings and ladders keep to US rules (OSHA 1910); other countries' rules weren't checked.
- Door swings for double or folding doors (single-swing, sectional, roller and sliding doors are drawn).
- The tracks, springs and motors of industrial doors as parts: the room they need is in the model and is kept free, with usual sizes until you give the maker's.
- Detailed buildings from other programs: nine public files, eight of them made with Revit, were tried. The simpler ones pass every check; on the crowded ones
  a few dimensions cross each other or trees and furniture get stray lines, and the job then fails its drawings check and says where. ArchiCAD and Tekla files are untested.
- Very large models: the largest tested is a generated ten-storey office block of 4,360 elements. One change to it takes about 2 minutes,
  with a full set of dimensioned drawings about 9 to 10. A build and its checks may each take 10 minutes at most, so with all drawings
  about 5,000 elements is the end; without drawings larger models should work, but none has been tried. Keep several GB of memory free.
- STEP export: a part with rounded edges that was changed after it came in (a hole cut in it), or whose STEP file isn't one of the job's, still goes
  out as triangles where the model has no exact shape for it: the sample pump skid is 32 MB that way, against 0.2 MB as exact solids.
- macOS and Linux: the code is written for them (`unified_3d_modeling_engine/system.py`) and that part has tests, but no job has been run on either yet.
  Text on drawings is laid out for Arial and could sit differently where Arial isn't installed.

## Requirements

- Windows 10 or 11; macOS and Linux should work but are untested
- [Blender 5.2 LTS](https://www.blender.org/download/)
- The **Bonsai** extension (installed from Blender's *Get Extensions*)
- Python **3.12** (the easiest way is [uv](https://docs.astral.sh/uv/))
- Microsoft Edge or Google Chrome (only for rendering drawings to PNG and PDF; Edge ships with Windows; Chromium also works on macOS and Linux)
- About 2 GB of disk space and 1 GB of free RAM while jobs run (4 GB for models of thousands of elements with all their drawings)

## Installation

### For people

1. **Install Blender 5.2 LTS** to its default folder (`C:\Program Files\Blender Foundation\Blender 5.2\`).
2. **Install Bonsai**: open Blender, then *Edit → Preferences → Get Extensions*, allow online access, search
   **Bonsai** and click *Install*. Close Blender.
3. **Get the code**:
   ```powershell
   git clone https://github.com/Taran-red/unified-3d-modeling-engine.git
   cd unified-3d-modeling-engine
   ```
4. **Create the Python environment** (Python 3.12):
   ```powershell
   uv venv --python 3.12 .venv
   uv pip install --python .venv\Scripts\python.exe -r requirements.txt
   ```
   Without uv: `py -3.12 -m venv .venv`, then `.venv\Scripts\python.exe -m pip install -r requirements.txt`.
5. **Check the setup**. This starts Blender headless, enables Bonsai and reports versions:
   ```powershell
   .venv\Scripts\python.exe -m unified_3d_modeling_engine env
   ```
   `"status": "PASS"` means ready. If Blender is somewhere else, set `UNIFIED_3D_BLENDER` to its `blender.exe`.
6. **Connect your AI client** (next section).

### With an AI agent

Open the cloned folder in an AI coding agent (Claude Code, Cursor, Codex...) and paste:

> Set up this repository by following AGENTS.md: check the prerequisites, create the Python environment, run the
> environment check, connect the MCP server to my client, and verify it with a test job. Ask me before installing
> anything system-wide or changing my client's configuration.

[AGENTS.md](AGENTS.md) holds the exact steps, checks and rules an agent needs.

## Connecting to an MCP client

The server runs over stdio: `<repo>\.venv\Scripts\python.exe -m unified_3d_modeling_engine.mcp_server`, with `PYTHONPATH` set to
the repository folder. Replace `C:\path\to\unified-3d-modeling-engine` below with your clone's full path.

**Claude Code** (once, for all your projects):
```powershell
claude mcp add unified-3d-modeling-engine --scope user -e PYTHONPATH=C:\path\to\unified-3d-modeling-engine -- C:\path\to\unified-3d-modeling-engine\.venv\Scripts\python.exe -m unified_3d_modeling_engine.mcp_server
```
Or copy [`.mcp.json.example`](.mcp.json.example) to `.mcp.json` in the repository and fix the paths: it then works
for Claude Code opened in this folder.

**Claude Desktop**: *Settings → Developer → Edit Config*, add this to `claude_desktop_config.json`, then fully quit
and restart Claude Desktop:
```json
{
  "mcpServers": {
    "unified-3d-modeling-engine": {
      "command": "C:\\path\\to\\unified-3d-modeling-engine\\.venv\\Scripts\\python.exe",
      "args": ["-m", "unified_3d_modeling_engine.mcp_server"],
      "env": {"PYTHONPATH": "C:\\path\\to\\unified-3d-modeling-engine"}
    }
  }
}
```

**Other MCP clients** (Cursor, VS Code, Codex...): use the same command, arguments and `PYTHONPATH`.

**Set up under the old name?** It goes on working: `python -m blender_mcp.mcp_server` starts the same server, `BLENDER_MCP_*` settings count
unless the `UNIFIED_3D_*` one is set too, and models made before the change are read as before. To move over, change `blender_mcp` to
`unified_3d_modeling_engine` and the server's name in your client's settings.

**To check it's connected**, ask the agent: *"Call blender_environment and tell me the status."* It should report
`PASS` with the Blender, Bonsai and IfcOpenShell versions.

## Using it

Ask for what you want in plain words. The agent reads the main skill and writes the job:

> Build a 6 × 4 m single-storey shell: 200 mm walls, 3 m high, a 250 mm ground slab, a door in the south wall.
> Then give me the plans and the wall areas.

> Open `C:\projects\office.ifc` and add a 1.2 × 1.5 m window to the east wall of Level 1, 900 mm sill. Don't change
> anything else.

> Put these two pumps and the tank in the plant room, connect them with DN100 pipe, keep 800 mm clear for maintenance, and
> give me the drawings and a pipe list.

> Put the pump skid from `skid.step` on the ground floor at (4000, 2500) and check it doesn't clash with anything.

The agent calls `check_job`, then `run_job`, looks at the preview and reports which checks passed, with the path
of the verified model. Results go to `runs/<job_id>/verified/`; your input files are never changed. You can also run
a job yourself: `.venv\Scripts\python.exe -m unified_3d_modeling_engine run jobs\examples\demo-house-r1.json`.

More in [docs/usage.md](docs/usage.md).

## The job format in brief

A job is one JSON file: parameters, the features that build the model, the outputs to write, and the checks that
prove it. Lengths in a job are millimetres. This one (it passes `check_job`) makes a 5 × 4 m room with a door:

```json
{
  "schema_version": 1,
  "job_id": "readme-room-r1",
  "document_type": "ifc_new",
  "units": "mm",
  "description": "A 5 x 4 m room: floor slab, four 200 mm walls, one door.",
  "parameters": {"len": 5000, "wid": 4000, "ht": 2800, "t": 200},
  "dependencies": {},
  "features": [
    {"op": "new_project", "name": "Room", "storeys": [{"name": "Ground", "elevation_mm": 0, "as": "ground"}]},
    {"op": "slab", "name": "Floor", "container": "$ground", "depth_mm": 200,
     "outline_mm": [[0, 0], [{"param": "len"}, 0], [{"param": "len"}, {"param": "wid"}], [0, {"param": "wid"}]]},
    {"op": "wall", "name": "W-South", "container": "$ground", "align": "left", "as": "south",
     "start_mm": [0, 0], "end_mm": [{"param": "len"}, 0], "height_mm": {"param": "ht"}, "thickness_mm": {"param": "t"}},
    {"op": "wall", "name": "W-East", "container": "$ground", "align": "left",
     "start_mm": [{"param": "len"}, {"param": "t"}], "end_mm": [{"param": "len"}, {"sum": [{"param": "wid"}, {"neg": {"param": "t"}}]}],
     "height_mm": {"param": "ht"}, "thickness_mm": {"param": "t"}},
    {"op": "wall", "name": "W-North", "container": "$ground", "align": "left",
     "start_mm": [{"param": "len"}, {"param": "wid"}], "end_mm": [0, {"param": "wid"}], "height_mm": {"param": "ht"}, "thickness_mm": {"param": "t"}},
    {"op": "wall", "name": "W-West", "container": "$ground", "align": "left",
     "start_mm": [0, {"sum": [{"param": "wid"}, {"neg": {"param": "t"}}]}], "end_mm": [0, {"param": "t"}],
     "height_mm": {"param": "ht"}, "thickness_mm": {"param": "t"}},
    {"op": "opening", "name": "D1", "host": "$south", "offset_mm": 800, "width_mm": 900, "height_mm": 2100,
     "fill": {"ifc_class": "IfcDoor", "name": "Door"}}
  ],
  "outputs": {"model": "readme-room.ifc", "preview": true},
  "validation": {
    "expect_counts": {"IfcWall": 4, "IfcSlab": 1, "IfcDoor": 1},
    "expect_bbox_mm": [{"element": "$south", "size": [5000, 200, 2800], "min_mm": [0, 0, 0], "any_orientation": false}],
    "clash": [{"a": "IfcSlab", "b": "IfcWall", "max": 0}]
  }
}
```

| Part | What you can use |
|---|---|
| Features (`op`) | `new_project`, `open_model`, `wall`, `slab`, `opening`, `slab_opening`, `column`, `beam`, `stair`, `ramp`, `railing`, `roof`, `dormer`, `roof_window`, `pipe`, `move_wall`, `remove_wall`, `split_room`, `change_opening`, `add_storey`, `insert_step`, `insert_assembly`, `place`, `pset`, `remove`, `api` (any checked `ifcopenshell.api` call), and the loops `repeat` and `grid` |
| Outputs | `model` (the IFC file), `preview` (images), `step` (STEP export, read back), `glb` (3D for a web browser), `pcf` (a file per line of pipe), `weights` (per line, vessel and structure, empty and full, with centres of gravity), `quantities` (in the model and as CSV), `drawings` (plans, elevations and sections as SVG, PNG, PDF and DXF for CAD, and DWG; on A4 to A0 sheets with dimensions, a title block and a door and window schedule; an isometric per line of pipe; elevations named by TrueNorth, a north arrow and door swings on plans) |
| Checks (`validation`) | `expect_counts`, `expect_props`, `expect_bbox_mm`, `expect_quantities`, `step_match`, `clash`, `clearance`, `pid`, `flow_diagram`, `ids`, `layout`, `allow_removed`; schema validity and "Bonsai loads every element" always run; swing doors, stairs, ramps, roofs, dormers, roof windows, curved walls, slab openings and pipe runs the job makes are measured in the model |

The complete format, with every field, unit rule and the run, read, fix loop, is in the main skill:
[unified_3d_modeling_engine/skills/unified-3d-modeling-engine/SKILL.md](unified_3d_modeling_engine/skills/unified-3d-modeling-engine/SKILL.md). The schema is
[schemas/job.schema.json](schemas/job.schema.json), and worked examples are in [jobs/examples/](jobs/examples).

### Tools

| Tool | What it does |
|---|---|
| `get_skill` | Lists the skills, or returns one (`get_skill("unified-3d-modeling-engine")` is the main skill) |
| `blender_environment` | Preflight: Blender, Bonsai, IfcOpenShell and STEP support, warm Blender processes, drawing renderer |
| `check_job` | Validates a job without running it (and says how many features its loops expand to); a wrong field name gets the likely right one |
| `run_job` | Runs a job: build, verify in a fresh process, publish. Returns the pictures too: a sheet of four views, the job's own elements, and any drawings |
| `job_status` | State and evidence of an earlier job |
| `render_model` | A presentation picture of a verified model with sun, sky and shadows. Renders in the background at low priority, without a graphics card; call it again for the picture |
| `query_ifc` | Reads an IFC file: elements by selector, with their properties |
| `query_dxf` | Looks into a DXF drawing: layers, blocks, texts, the things a choice finds, or what differs from an older version |
| `view_drawing` | Shows a DWG or DXF drawing in a viewer: zoom, sheets, layers, text search, measuring |
| `view_model` | Shows an IFC, STEP, GLB, 3MF, STL or PCF file in a 3D viewer: turn, hide parts, cut open, measure |

### Skills

| Skill | Covers |
|---|---|
| `unified-3d-modeling-engine` | The main skill: job format, units, operations, checks, the run, read, fix loop, reporting |
| `strength-and-pressure` | Steel frames and machine parts under loads, and pressure drop in pipes: the job, what is counted, what an engineer still has to approve |
| `machine-parts` | Parts from sketches and features: the job, the check, how to get rounded edges and shells right |
| `3d-printing` | Parts for a filament 3D printer: clearances, inserts, screws, snap arms, holes without supports, and the print check |
| `sheet-metal` | Bent parts: panels and walls, the flat pattern, bend allowances, what the workshop has to say |
| `welded-frames` | Frames of tubes, profiles and plates: how bars are cut to each other, cut list, what isn't worked out |
| `assemblies` | Parts put together: mates, bolts, bearings, the parts list, the assembly drawing |
| `flow-diagrams` | Process flow diagrams and block diagrams: streams, the stream table, what has to add up |
| `electrical-diagrams` | A motor control panel: starters, interlocks, control voltage, the lists, and what has to come from the user |
| `hydraulics-and-pneumatics` | A circuit run by oil or air: valves and their centre positions, holding and slowing a load, the lists |
| `drafting` | 2D DXF drawings: new ones with layers, blocks and dimensions, and changes to a file somebody else made |
| `ifc-api` | The `ifcopenshell.api` modules and calling conventions |
| `ifc-concepts` | IFC data model: spatial structure, placements, representations, relationships |
| `ifc-elements` | IFC classes and how to traverse them |
| `ifc-utilities` | Selectors and `ifcopenshell.util` helpers |
| `ifc-creation` | Creating projects, storeys and elements |
| `ifc-geometry` | Representations and geometry |
| `ifc-profiles` | Profiles for columns, beams and members |
| `ifc-materials` | Materials, layer sets and profile sets |
| `ifc-relationships` | Types, aggregation, containment, voids and fillings |
| `ifc-mep` | Distribution systems, ports, MEP elements |
| `ifc-validation` | Schema validation and IDS |
| `ifc-schema-errors` | IFC2X3 vs IFC4 vs IFC4X3 differences |
| `ifc-error-patterns` | Common IfcOpenShell errors and fixes |

The reference skills' examples are Python for IfcOpenShell 0.8. When one is served, it comes with a note on writing
its examples as job features, and a list of any calls in it that don't exist in your installed version.

## Settings

Set these in your MCP client's `env` block (or the shell) when you need them:

| Variable | Default | What it does |
|---|---|---|
| `UNIFIED_3D_BLENDER` | `C:\Program Files\Blender Foundation\Blender 5.2\blender.exe` | The Blender executable used for every build and check |
| `UNIFIED_3D_MODE` | `full` | `approve`: each job waits for your yes; `read_only`: nothing is built ([how](docs/installation.md#deciding-what-gets-built)) |
| `UNIFIED_3D_BROWSER` | Edge, then Chrome, from the usual install folders | The browser that renders drawings to PNG and PDF |
| `UNIFIED_3D_WARM` | `2` for the MCP server | Blender processes kept started in advance (`0` turns this off) |
| `UNIFIED_3D_WARM_IDLE` | `600` | Seconds before idle warm processes are closed |

## Safety

- Everything runs on your computer. The server starts Blender (and, for drawings, a headless browser with a
  throwaway profile) as local processes and talks to your client over stdio only.
- Jobs can't run free-form Python. An `api` feature can only call an `ifcopenshell.api` function that exists in the
  installed version, with checked arguments, and loop expressions use a small parser of their own, never `eval`.
- Your input files are copied and hashed before a job runs and are never written to. Results appear in
  `runs/<job_id>/verified/` only if every check passed.

## Documentation

- [docs/installation.md](docs/installation.md): detailed setup, configuration and troubleshooting
- [docs/usage.md](docs/usage.md): workflow, writing jobs, outputs, reading results
- [docs/capabilities.md](docs/capabilities.md): every verified test job, and what the checks caught
- [docs/how-it-works.md](docs/how-it-works.md): architecture, verification, warm Blender, skills
- [docs/development.md](docs/development.md): tests, project layout, regenerating the API list, contributing
- [implementation.md](implementation.md): what is built next, and how the work goes on
- [AGENTS.md](AGENTS.md): setup steps for AI agents

## Contributing

Issues and pull requests are welcome. Please include a job that demonstrates the change (and, for a new check, a
job that should fail it), and run the test suite. See [docs/development.md](docs/development.md).

## License

[MIT](LICENSE). Third-party components and their licences: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
Blender, Bonsai and IfcOpenShell are separate projects under their own licences (GPL/LGPL) and are not included.
