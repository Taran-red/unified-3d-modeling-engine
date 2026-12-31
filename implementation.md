# Implementation list

What the Unified 3D Modeling Engine can't do yet, in the order to build it. This file drives the work: whoever picks it up (a person or an
AI agent) takes the top open item without needing to be told which.

## The loop

1. **Pick** the first open item under *Next*. Take up to three together when they are small and touch the same code.
2. **Show the gap**: a test or a job that fails today because of it. If nothing fails, the item is already done or badly
   described: fix the entry instead.
3. **Build it** on its own branch, with a check in the verifier that shares no code with the generator.
4. **Try to fool it**: plant faults in a copy of the result and see that the check names each one. Also try something allowed that
   looks like a fault, and see that it passes. Look at the pictures too;
   most of the bugs so far passed every check and were found by looking.
5. **Run all tests** and re-run the older jobs that use the changed code.
6. **Update this file** in the same change: move the item to *Done*, and add every limit, shortcut or bug noticed on the way
   as a new entry. Update the limits in the README, the main skill and `docs/capabilities.md` when they changed.
7. **Go on** with the next item, or stop as below.

**Stop and ask the owner** before merging or pushing, before adding a dependency, when an item needs a decision or
information only they have, or when the same item has failed twice. Never weaken a check to make a job pass.

**Order**: wrong results first, then what stops a common request, then what makes the output nicer. Small before large when
two are equal. Sizes: S (one sitting), M (a new operation with its check), L (several operations).

## Next

**What it is for** (owner, 2026-12-27): mostly large factories, warehouses, process plants and the infrastructure around them; houses are the smaller use.
So an industrial item goes before one about houses, new operations are tried on an industrial building first, and "large" means
halls of 100 m and more with thousands of parts.

**The goal** (owner, 2026-12-28): an agent with free tools (Blender, Bonsai and the open CAD kernel that is already installed) does the work that today needs paid programs for drafting, plant
design, mechanical parts and engineering diagrams. The order: the rest of the plant list with the
diagrams, then buildings and warehouses.

### Plant design

Asked for by the owner on 2026-12-28: everything an agent can do today inside a commercial plant design program, done here without one, in IFC and with a check behind each part. These come first, in this
order. All of it is written from published standards. Not possible here: changing such a program's own project files, because their format is closed.

| # | Item | What it has to do | Done when | Size |
|---|---|---|---|---|
| P2 | **Pipe specs** | Second part (specs, PN10, PN40, class 300, gaskets and bolts are done): socket welded and threaded small lines, olets, blind flanges, and short radius bends; valve lengths for PN40, which weren't in a table we could read | A DN25 socket welded line with an olet on a DN100 header is built, measured and listed | M |
| P3 | **More on P&IDs** | The first part is done (a sheet from the job's pipe runs, with instruments and signals; relief valves with their own symbol). Left: interlocks, more than three lines on a pump, placing equipment by hand, several sheets for one plant, off-page flags that name each other | A plant on two sheets has flags that match, and every tag on both is checked | M |
| P5 | **Control valves and instruments** | The first parts are done (`control` valves, `stations`, relief valves by orifice letter or own sizes, `gauges` for pressure and temperature on their pipe). Left: a control valve smaller than its line between reducers, drains and vents in a station, relief valves with another outlet class or a closed spring lever, what a relief valve has to pass (never worked out here), its set pressure on the P&ID and in the lists, level and flow instruments in the model, instruments on vessels, ranges in the instrument list, thermowells and siphons; another valve in the same place in one step | A relief valve and a pressure gauge sit on their line in the model, on the P&ID and in the lists | L |
| P6 | **More equipment from sizes** | The first part is done (`equipment`: end suction pumps, shell and tube exchangers, and machines from simple shapes; `vessel` of kind `column`). Left: vertical and in-line pumps, air coolers, plate and upright exchangers, other nozzle arrangements and two tube passes on one side, reboilers, manholes, ladders and platforms on columns | A column with its reboiler and platforms needs no STEP file | M |
| P7 | **Isometrics in full** | Done: gaskets and bolts, weld numbers and `welds.csv`, numbered cut pieces, flow arrows, gauges, the line's design data and insulation in a table. Left: how the ends of a cut piece are prepared, spools, field welds told from shop welds, messages ("continued on"), revisions; a long line on several sheets | A line of 30 m with a control valve station gives sheets that a fabricator could check pipe by pipe | L |
| P8 | **PCF files, in** | Lines go out as PCF (`outputs.pcf`). Left: reading one back in as pipe steps; gaskets, bolts, welds and gauges in it; a try in a program that reads PCF | A line goes out and comes back the same to 1 mm | M |
| P9 | **More ways to run pipe** | A fall (1:100), pipe bends of any radius, size changes along the run, lines from sketched paths, 45 degree branches | Each is one entry in a `pipe` step and measured like the rest | L |
| P10 | **Pipe supports by type** | Shoes, guides, anchors, hangers, riser clamps, on steel, tagged, and steel that is missing under a support named | Every support stands on something, and the list says which type holds what | M |
| P11 | **Steel, member by member** | Single members between any two points, trimmed, mitred and cut back to each other, plates, gratings with holes for pipes, stairs, ladders and railings on their own; every part of a structure labelled | A structure with two grated decks, two stairs and bracing, with pipes through its gratings | L |
| P12 | **Drawings of any part of the plant** | A view of a chosen box from any side, single line or double line pipe, insulation, a list of parts on the sheet with marks | A pump corner at 1:20 with its own marked list | L |
| P13 | **Changing a finished plant** | Another valve in a line, equipment moved with its pipes following, splitting and joining lines, lists edited in a spreadsheet and read back, two versions compared, only the changed sheets issued again with a revision | "Make the two gate valves ball valves" is one job that changes model, P&ID and isometric | L |
| P14 | **Weights, the rest** (`outputs.weights` is done: lines, vessels and structures, empty and full, with centres of gravity) | Weights of valves, flanges and pumps from makers' tables; bolts, gaskets, insulation, paint; per spool and per lift; loads on foundations and pipe supports taken from it; a vessel filled to a level instead of full; things without a material (floors, walls, doors) | A list against a maker's table, and a planted wrong density is seen | S |
| P15 | **Approval and read-only modes** | A setting that lets the server only read, or hold each job until the owner has said yes to that job | Both are tested over the protocol; a changed job needs a new yes | S |

Already here: clash checks, clearances, quantities, DXF of every sheet, title blocks from the job, and undo by design (a job never changes the file it was given).

### Mechanical parts and assemblies

Parts from sketches and features are done (M1). Left of it: threads as a helix, free-form surfaces, drafts, gear teeth, lettering, several radii in one rounding, sweeps of other shapes than a round bar, and
measuring an edge that an earlier rounding made.

Parts for a 3D printer are checked (`validation.print`, skill `3d-printing`). Left of it: a wall that is thin only along a line (over the tip of a pointed roof) isn't seen; clearances between the parts of an assembly
against the table in the skill; snap arms aren't calculated, only a rule of thumb is given; resin and powder printers, 3MF files, lettering; and no part has been printed to try the limits.

Part drawings are done (M2). Left of it: sizes of lofts, sweeps, arcs in a path, tapered turned shapes and slots at an angle (the sheet and the result say that they are left out); form and position tolerances with
their frames and datums; detail views, broken views and half sections; welding symbols; more than one sheet per part; dimensions that a CAD program can edit as dimensions; and hidden lines that the CAD kernel
takes for visible where shapes poke through each other by a hair (the check stops such a job; drawing the views from our own hidden lines, as buildings do, would end it).

Assemblies are done (M3): mates, bolts through hole patterns, standard screws, nuts, washers and ball bearings, clashes, threads, gaps, parts list, mass, and a sheet with sections and the items drawn apart. Left of it:
springs, seals, keys, retaining rings and gears as standard parts, and more sizes of the ones there are; names and mass inside an assembly that is used in another; threads in parts from STEP files (a warning today); whether
the parts can be put together in the order given, and turn all the way round without hitting (M6); sizes other than the overall ones, detail views, and pointers that never cross another item's lines on the sheet;
and speed: 25 items take one to two minutes with a drawing, so a few hundred would run into the time limit.

| # | Item | What it has to do | Done when | Size |
|---|---|---|---|---|
| M4 | **Welded frames and sheet metal, the rest** (bent parts: `sheet_metal`; frames with mitres, plates and a cut list: `welded_frame`; both done in their first form) | Frames: **sizes on the drawing that say where each bar sits**, saddle cuts on round tubes, notches into I sections and angles, holes and slots in bars, bent tubes, channels, splices in one line, welds with symbols, sizes and lengths, cutting plans from stock lengths with waste, flat DXF of each plate, strength of the frame (the beam solver for buildings could do it), a frame as part of an assembly tried and tested, root radii (those of angles are left out, those of I sections made but not checked). Sheet metal: hems, closed and mitred corners, cuts across a bend or open to an edge of a wall, countersinks and threads, rolled and conical parts, louvres; tool, force and bending order checks; smallest radius by metal; nesting on sheets; hole sizes on the drawing; a bent part in an assembly tried and tested; allowances compared with measured bends of real metal | The machine frame's drawing can be welded from without the model | L |
| M5 | **Changing a part from a STEP file** | Holes, pockets, bosses and fillets added to or taken from a file that has no history | A hole moved and a boss added on a supplier's part, all else the same to 0.01 mm | M |
| M6 | **Moving parts** | Hinges and slides with their range, and clashes along the way | A door and a cylinder swing through their range and a planted clash is named with its position | M |

### Diagrams and drafting

| # | Item | What it has to do | Done when | Size |
|---|---|---|---|---|
| D1 | **Flow diagrams, the rest** (process and block diagrams with stream tables are done: `document_type: "flow_diagram"`) | Several sheets that continue each other, volume and mole flows, a heat balance, main control loops, positions set by hand; lines of a model that have no stream listed | A plant on three sheets whose flows add up across them | M |
| D2 | **Electrical diagrams, the rest** (a motor control panel with its lists is done: `document_type: "electrical_diagram"`) | Frequency drives and soft starters, controller cards with their inputs and outputs, a safety relay for the emergency stop, single-phase and two-speed motors, instruments; the panel's layout; the user's own tags and wire numbers; other paper than A3; cable sizes and voltage drop worked out from a published table; the panel's motors held against a 3D model's; symbols compared with the text of IEC 60617 | A panel with a drive and a controller: every input and output on its card's sheet leads to the contact or coil that it names | L |
| D3 | **Hydraulic and pneumatic diagrams, the rest** (one circuit with up to six axes and its lists is done: `document_type: "fluid_power_diagram"`) | Variable pumps, proportional, sequence, reducing and counterbalance valves, flow dividers, vacuum, manual and pilot-operated directional valves; several sheets; the user's own tags; hose and pipe sizes, pressure loss, accumulator, cooler and air use worked out; rod buckling; coils and limit switches tied to an electrical diagram; a sequence of moves; silencers with their own symbol; symbols compared with the text of ISO 1219 | A press with a counterbalance valve whose coils and limit switches are the ones on its electrical diagram | L |
| D4 | **Drafting in 2D, the rest** (new drawings, and changes to a DXF file with everything else left as it is, are done: `document_type: "drafting"`, `query_dxf`) | Files saved by AutoCAD and other CAD programs (only library-made ones, roughened, were tried); DWG or binary DXF as a base; in a base file: dimensions copied, turned or added, leaders turned, things inside blocks edited, new blocks and hatch patterns, attributes with several lines, fields, things tilted out of the plane; hatches and dimensions that follow an outline that moves; layouts, title block and print setup in new drawings; a check that texts keep clear of each other; the unused picture block a deleted dimension leaves | A plan saved by another CAD program is opened, changed and saved with everything else the same | L |

DWG is written by the project's own engine (`engine/src/dwg.rs`, AutoCAD 2000 files) and read back by `unified_3d_modeling_engine/dwgread.py`; LibreDWG reads the same from it. 2D drafting's blocks, attributes, leaders, patterns and all kinds of linked dimensions are in since 2026-12-31, compared field by field with the published description of the format, but no other program has read those yet (`tests/test_dwg_draft.py` does it wherever LibreDWG is installed). Left there: rays, regions, 3D things, several layouts, attributes with several lines, groups, data of other programs, a dimension's own overrides, a leader tied to its words, and whether AutoCAD keeps the numbers of unnamed blocks (`*D1`). Left for all: opening one in AutoCAD itself, the white backing behind labels (AutoCAD 2000 files have none), and reading DWG files of others.

### Factories, warehouses and plants

What works for them today: the steel frame of a hall in one step, and its skin (purlins, rails, gable posts, panels, gates, windows) in another; its pads, ground beams and a foundation plan in a third; pits, trenches, bunds with the volume they hold, and saw cuts in the floor; sectional, roller and sliding doors with the room for their tracks kept free; loading docks at a door, with pit, leveller, bumpers and canopy; pipe racks with several levels and many lines laid side by side in one step; platforms, walkways and mezzanine floors with railings and caged ladders; named grid lines (A, B, C / 1, 2, 3) to place by and on every sheet; pipe runs with valves, reducers, supports, holes and isometrics; single columns and beams (HEA, HEB, IPE or any
size), level or sloping; equipment from STEP files with nozzles, clearances, names and a list; `grid` and `repeat` loops; clash checks.

| # | Item | Why | Done when | Size |
|---|---|---|---|---|
| 1 | **Conveyors from sizes** | A belt needs a STEP file today | Belt and roller conveyors along a line, level or rising, with legs and drives, named and listed | M |
| 2 | **Ducts and cable trays** | Only round pipe can be run | Rectangular and round ducts and trays with bends, tees and hangers, on plans with sizes and heights, in a list, checked like pipes | L |
| 3 | **Storage racking and aisles** | It is what a warehouse is laid out for | Rows of pallet racking from bay, level and aisle sizes, pallet places counted, aisle widths and sprinkler and door clearances checked | M |
| 4 | **Overhead cranes** | The hook's reach decides a hall's height | Runway beams on brackets, bridge and hook, and the space they sweep kept free of everything else | M |
| 5 | **Site and general arrangement plans** | A plant is several buildings, roads, yards and pipe bridges | One plan of the whole site at 1:500 or 1:1000 with coordinates; a building too long for one sheet split over several with match lines | L |
| 6 | **Models of 10,000 parts and more** | About 5,000 is the end with all drawings, and a plant has more | A 10,000 part hall with pipework is built, checked and drawn within the time limit, memory measured | L |
| 7 | **Real industrial files from other programs** | The nine real files tried so far are houses, offices and small sites | At least three plant, warehouse or steel files (Tekla, plant design tools) open, are changed and drawn. Needs files: the owner's, or their OK to download open ones | M |
| 8 | **Floors in full** | Pits, bunds and joints are named on plans, not placed by a dimension | Distances to pits, bunds and joints on the plan; joints round columns and at a slant; pits on the foundation plan; covers, sumps and falls | M |

### Other open items

| # | Item | Why | Done when | Size |
|---|---|---|---|---|
| 1 | **Other operating systems: a first real run** | The code is written for macOS and Linux and that layer is tested on Windows, but no job has been run on either | The full test suite and one job with drawings pass on a Linux machine, then on a Mac, and the README says so. Needs such a machine: ask the owner | M |

Item 1 was brought back by the owner on 2026-12-25.

Paused since 2026-12-24: small limits, taken up only when one gets in the way of real work. They wait here, in this order:

| # | Item | Why | Done when | Size |
|---|---|---|---|---|
| 1 | **Sloping pipe** | Moved to P9 on 2026-12-28 | | |
| 2 | **Supports on risers, and support numbers on drawings** | A tall riser hangs from its bends today, and the numbers are on isometrics only | A riser is held at the set spacing or the job says where it can't be; plans show the same numbers as the isometric | M |

## Later

- Real buildings from other programs (nine public files, eight of them written by Revit; ArchiCAD and Tekla files are untested): drawing sets of the detailed ones still fail their check on small
  things. Where a passage under 1 m or a crowded corner leaves no clean place, a dimension line crosses a number; an inner door there may go without its width; trees, people, cars and
  furniture of curved flat pieces get a few stray or missing lines (at most the 40 largest such parts are looked at for stray ones); lines where two bodies of one object meet are drawn.
  Such a job says which sheet and what, and delivers nothing as verified. A full set of drawings takes up to 13 minutes and several GB of memory.
- Changing such buildings: `move_wall` can't reshape a ceiling stored as loose faces (IfcFaceBasedSurfaceModel) or a wall stored as a closed mesh (IfcFacetedBrep). It says so and changes nothing.
- Steel halls (`blender/halls.py`): portal frames with one pitch and I sections; spans of equal width and height; no single slope, mansard, curved, tapered or cellular rafters; braces only in the outer walls and the roof, not along inner columns; no bolts, welds, stiffeners or end plates; in
  sections the haunch is filled as one piece with its rafter. Nothing is calculated for strength.
- The skin of a hall (`blender/cladding.py`): only on a `steel_hall` of the same job, not on one in an opened model. Purlins and rails are boxes, I sections or rectangles: no Z or C sections, one bay
  long without laps. Panels are flat plates without joints, ribs, gutters, flashings or ridge caps; the long walls end level, which leaves a gap under the roof panel of the wall's thickness times the
  slope (8 mm at 80 mm and 6 degrees). Gable posts have no base plates. No sag rods or cleats, and openings end below the top rail of their wall. A rooflight
  doesn't move the purlins under it.
- Foundations (`blender/footings.py`, `blender/foundationplan.py`): rectangular pads and straight strips only, no piles, pile caps, stepped, sloping or combined footings and no reinforcement; one pad size for all columns of a
  hall and one for its posts; ground beams along the outer walls only; no loads, ground pressure or settlement are calculated; the foundation plan is one sheet for all storeys, without sections through the footings.
- Filled shapes on drawings of other programs' files: solar panels lying on a roof are filled in like walls on the plan of the storey below it, which the check reports.
- Very large models: with all drawings about 5,000 elements fit in the 10 minutes a build may take (placing dimensions and tags on ten plans takes most of it, one plan after
  another); nothing larger has been tried, and the generated blocks are regular grids, not real projects; `run_job` shows only the first picture when a set needs several.
- Grid lines (`blender/gridplan.py`): one grid per job, square to X and Y, straight lines only (curved axes of other programs aren't drawn, and nor are slanting ones on elevations); a model's own grid can't be used
  for placing; at most 200 lines each way; bays and the names of lines are on plans, elevations and sections, not on isometrics; a column is only warned about, never moved.
- Door and window tags on plans: where two doors share a corner, the line from a tag can cross a number (seen in a 3.7 x 3.3 m room; still readable).
- Moving walls (`blender/moves.py`): curved or slanting walls and beams that meet the moved one, shed roofs across their slope, roofs that would get more or
  fewer sides, dormers and wings that the wall cuts through; footings under the wall; U-shaped courtyards (which side is outside); shapes stored as
  meshes or shared between elements; taking away a storey.
- Taking a wall out (`blender/takeout.py`): whole, straight inside walls, one step per job; not a stretch of a wall between two rooms (a wide `opening` does that, but
  leaves two room objects); rooms with different floor or ceiling heights, or a room that would run round something in its middle, are refused; a gap in the floor or
  its finish and loose wall ends are reported, not mended; property sets, zones and space boundaries of the room that goes are lost; load-bearing is only what the
  model says and what stood on the wall, never calculated.
- Changing doors and windows (`blender/changeopening.py`): straight walls only, not curved walls, roofs or slabs; to another wall it has to be removed and made anew; "in the
  middle of the room" has to be worked out by the agent; lintels, sills and shutters beside it stay behind; names and types that have the old size in them are
  reported, not changed; space boundaries aren't updated; whether a wider door's leaf now hits something is checked only for its closed leaf; strength over a wider hole is never calculated.
- Another size for framed shapes (`blender/framed.py`): not for one with an arch, a diagonal bar or a round window, not for one made of separate parts (`IfcPlate`, `IfcMember` in the
  window), not for one that stands at an angle in its wall; no bars are added when a window gets much wider; a plan symbol with an arc is left out, and said; a window that
  got its own shape keeps its type, whose shape still has the old size.
- One Blender that fails to load Bonsai no longer removes the packages that all Blenders share, but one started by hand with another set of add-ons still can; the server doesn't look
  at how much memory is free before it starts a Blender.
- Putting a wall in (`blender/splitroom.py`): one straight wall per job, along a wall of the room; no corner in it, not slanting, not up into a pitched roof; needs a room
  object, a plain one without a hole; the ends have to meet walls squarely, not a curtain wall or a column; a wall is never made around a column or pipe that stands in the
  way; a hung ceiling and the floor finish aren't cut, and the finish stays listed with the old room; zones and space boundaries aren't taken over; the door is a step of its
  own; whether an old door's leaf now hits the new wall isn't checked.
- Room sizes (`blender/roomsize.py`): a floor area instead of a width; two walls that each give half; rooms with more than one width need the wall across
  them named; choosing which wall moves is left to the agent and the user.
- Another storey (`blender/storeys.py`): on top only, not in between; a copy of the top storey, not another floor plan; one per job, not with a wall move; the stair is a
  step of its own and its height has to be given; walls that run up into the roof in one piece, flat roofs between parapets and storeys without a floor slab of
  their own are refused; pipes, equipment, railings and stairs aren't copied; a chimney or riser from below isn't made longer (a warning names what the new floor runs
  into); room numbers get the storey's name behind them, not the next number; space boundaries aren't copied.
- The roof over a bay (`blender/bayroof.py`): lean-to or flat only, not hipped at the ends; only in the step that makes the bay, not over one that is there already; it needs a wall
  above along the whole bay, in one line; no gutter, flashing or layers; the floor slab stays under it as a ceiling.
- The gable over a bay under a pitched roof (`blender/baygable.py`): the main roof's pitch and eaves height only, so a wide bay soon reaches the ridge; not the main
  roof running on down over the bay, not hipped at its end; the roof has to be one plain slab per plane (no layers, no boolean cuts); no valley gutter or rafters; only in
  the step that makes the bay; ceilings under the roof aren't cut open.
- Moving part of a wall (`blender/wallparts.py`): two parts in one job; walls that aren't plain rectangles (gables, sloping tops, cut corners); a recess under a
  pitched roof, or a bay in its gable end; end walls of another thickness or slanting ones (bay windows); room boundary objects (`IfcRelSpaceBoundary`) of other programs, which keep the
  old shape. `take`: a pipe that is taken along loses its joint to what stays; nothing is suggested for taking along beyond the warning's list.
- Reducers: halfway along a line or at an open end; eccentric ones on upright nozzles (flat side towards a wall); the curved shape real
  ones have (they are straight cones, with the right ends and length); a wall thickness for the nozzle's end (`wall_mm` is the pipe's).
- Ways round obstacles (`blender/piperoute.py`): diagonals, slanted nozzles beyond straight out, room for the wider flanges, valves and
  supports (the next run checks those), doors and walkways, moving a tee along with its line, several pipes kept side by side. A plant room with two
  blocked lines spends about 15 s more on it.
- Diagonals: 45° branches (laterals), short radius bends, 30° and 60° bends, two diagonals in a row (a rolling offset).
- Holes for pipes: sleeves, fire sealing and lintels, one opening for several pipes, curtain walls, holes round a tee's branch, holes named on
  drawings or in a list.
- Pipe supports: on sloping pipe, guides, anchors and springs, one frame for several pipes, held from columns, extra ones beside
  heavy valves, sizes from the load (today rules of thumb), positions in a list.
- Valves: a maker's STEP part as the valve; butterfly and safety valves, handwheels and positioners on control valves, a published width and height for actuators (today rules of thumb); which way a check valve opens; heights from a
  published table (today a rule of thumb, and `height_mm`); valves with other ends than flanges.
- Pipes: insulation thickness, gaskets and bolts in the list, more flange standards (PN10, PN40, class 300).
- Ramps (`blender/ramps.py`): curved ones, flared sides, kerbs and side slopes, two slopes or widths in one ramp, ramps against an existing one; whether a door swings over
  the landing; a railing across a landing's end is a `path_mm` railing of its own; ground isn't modelled, so its foot is wherever the job says; limits are one
  country's common rules, warned about, never a code check; stairs have no arrow on plans yet; the part of a ramp above a plan's cut isn't
  dashed like beams are, and dimension lines on the ramp's side go round its far end, a long way from the walls.
- Stairs and railings: spiral and winding stairs, handrails fixed to walls, more railing styles, railings on stairs that
  are already in the model.
- Roofs: wings with their own pitch or eaves height.
- Dormers and roof windows (`blender/dormers.py`): gable or shed, in one plain sloping slab (no layers); not hipped or curved ones, none across a ridge, hip or
  valley, no row of them in one step; the main roof's thickness, one window each; the rafters they cut aren't trimmed or shown, and strength is never
  calculated; no flashing, gutter or lining; whether a person can stand under one isn't checked; one can't be moved or resized afterwards (take it out and
  make it anew); a wall moved so far that the roof no longer covers one wasn't tried.
- Beams: rolled about their own line, curved, notched over a support (birdsmouth), cut to any other angle, a whole set of rafters fitted to a
  roof in one step, slopes and lengths written on elevations, pipes hung from sloping beams, rafters and braces (a support needs a level face, on a beam).
- High windows on plans: where they are along the wall (a dimension, as the lower ones have), their sill height beside them, holes above the cut without a window in
  them, windows in curtain walls and roofs (only their own outline is dashed, or nothing).
- Equipment that lies wholly above a plan's cut, such as an exchanger on piers, isn't on the plan; its pipes are, dashed.
- Beams on plans: names or section sizes beside them, a single centre line at small scales, plates and other parts of a frame above the cut,
  the edges of roofs and slabs above it. A beam right over a wall is dashed on black, where it can't be seen.
- The beams check lists the first 12 problems only, without saying that there are more.
- Steel sections by name beyond HEA, HEB and IPE (UPN, L, RHS, CHS).
- Dimensions beside slanting and curved walls: openings in walls that are neither straight nor round (one bent wall in a file from another
  tool, an ellipse), where a curve's centre lies, radii of curves without openings when there is no space (not reported), inner walls that meet a
  curve, curved edges of slabs. The arc sign stands before the number, as CAD forums report for ISO 129-1; the standard itself wasn't read.
- Loading docks: the leveller's lip, legs and moving range as geometry; dock shelters and seals, wheel guides, lights; sloping yards and saw-tooth docks; canopies dashed on plans, with
  their posts or ties; a door on a curved wall. How a lorry reaches the dock isn't checked.
- Pipe racks (`blender/racks.py`, `unified_3d_modeling_engine/racklines.py`): two rows of columns of one section, all bays with the same width and levels; no cantilevers, single posts, fireproofing, walkways or
  trays; bolts, gussets and welds aren't there. Lines lie on the steel itself: no shoes, guides, anchors, insulation, slopes or expansion loops, one `rack_lines` per level, only on racks along X or Y
  and of the same job. The free height below isn't checked, only reported. Branches are ordinary pipes that you route yourself. Neither the steel nor the pipes' stress is calculated.
- Tanks, vessels and silos (`blender/vessels.py`): one shell of one width; nozzles DN15 to DN300, square to the shell or straight up and down on the ends, PN16 or class 150, not on the point of a cone; two saddles, upright legs, no
  bracing between them; no manholes, stiffeners, insulation, ladders, coils or agitators; the head for DIN 28013 follows a published paper, not the standard itself; nothing is calculated for pressure, wind or strength.
- Pumps, exchangers and other equipment (`blender/machines.py`): plain shapes, right in nozzles, base, motor, shell and channel only; a pump's casing, bracket and guard are guesses unless `casing_mm` is given. One pump type and one
  exchanger layout; nozzles face along the machine's own axes, DN15 to DN300; bodies are solid, so nothing says what they hold or weigh; no baffles, tubes, bolts on girth flanges, or foundations. No duty is calculated.
  A P&ID can refuse a line that branches off a branch with several valves on it, or a large plant ("split it over two diagrams"); trying every layout first can take most of a minute.
  On a P&ID an exchanger takes a line on each of its four nozzles only when the `equipment` step made it: one from a STEP file has no known tube and shell side, so it takes three at most.
- Platforms (`blender/platforms.py`): rectangular decks on their own columns; none hung from a tank, wall or hall frame, round, or with holes in the deck. The deck is a plain plate. No bracing, stair in
  the same step, self-closing gates, rest landings on tall ladders (the ladder just gets longer), side exits or fall arrest rails. Low things over the deck are a warning, headroom under it is only
  reported. Sizes follow OSHA 1910.23 and 1910.29; EN ISO 14122 wasn't read. Nothing is calculated for strength.
- On elevations, pipes behind others on a rack go unnamed when less than 0.7 mm of them shows on paper.
- Industrial doors: tracks, springs and motors as parts, folding and high-speed doors, a small door in a gate, doors in curved walls, the open door on sections, sources for the sliding sizes, and a
  smaller size suggested when a beam is in the way (today the check only names it).
- Drawings: US Letter and other sheets, the user's own title block, swings for double and folding doors, lengths along pipes on plans (the isometrics have them), names for pipes in files from
  other tools (drawn already), and a way to finish a plan when a name has no room (today the job fails and asks for a larger scale).
- Heights of pipes: above the floor of the pipe's storey only (no level from a datum, no choice of the pipe's bottom, "BOP"); none for risers' ends, 45 degree
  climbs or stretches under 8 mm of paper; one without room is left out with a warning. No drafting standard was found for them, only what CAD programs offer.
- Names on elevations and sections: a line glimpsed through a gap (2.5 mm of paper or less) has none; a straight pipe open
  at both ends, seen on its end with another line right behind it, fails the check, because the dot of its name lies in the bore; windows count as solid, so a pipe behind a pane has no name (the drawing engine doesn't show it either); a line shown in
  two places is named once.
- Names of equipment (`blender/equipnames.py`): what the job inserts only, unless `"equipment": true`; nothing without a name, under 3 mm of paper, or mostly
  hidden; pipes, dimensions and heights have their place first, so in a crowded view a name is left out with a warning. The list has no weights,
  makers, duties or connections, gives sizes along the model's axes (a turned pump measures larger than it is) and places from the model's
  origin, not from a wall or a grid. No standard for either was read; checklists for plant rooms ask for names on the layout and in a list.
- Strength of machine parts (the project's own solver, `engine/`): compared with finely divided CalculiX models of ten random parts, its highest stress was from 6 % too low to 9 % too high; the material is linear and the movement small; one set of loads at a time, all acting together; a force is spread evenly over whole faces (a pin's hole is pushed all round, not only where the pin bears); `slide` also holds against lifting off; no contact, bolt preload, buckling, fatigue, heat, vibration or stress in welds; the stress right next to held faces is left out of the peak and only reported; at a sharp inner edge there is no result, so round it; along the edges of a loaded face the stress can be some 5 % off; only places that already show 70 % of the highest stress on the first grid are looked at closer (six at most), so a very small notch elsewhere can be missed; assemblies aren't worked out. The program is built for Windows; on macOS and Linux it has to be built with Rust (`cargo build --release` in `engine/`), which nobody has tried.
- Strength of steel: sway of the whole frame (second order) and its critical load, connections, base plates and bolts, haunches, local buckling of thin walls, slabs working with beams, load combinations made from cases, wind and
  snow from a code, purlins and rails (their cleats aren't modelled, so nothing holds them), a beam that rests on another in the middle of both (only ends are joined), sections other than those `column` and `beam` make, concrete. Tipping sideways is judged for the same bending all along, which is careful.
  Machine parts under load need a mesher and a finite element program: ask the owner before adding one.
- Pressure drop: gas, steam and slurry, networks that split and join, pumps' curves, the loss into and out of equipment, makers' own values for fittings and hand valves.
- DXF files: a layer per kind for what is seen beyond the cut and on elevations too (all on *Outlines* now: the drawing engine joins those lines without saying whose they are),
  real dimension objects that follow what they measure, blocks for doors, valves and the title
  block, the user's own layer names, and a look at one in AutoCAD itself (none on this PC: they were read back by ezdxf and by the verifier's own reader, and drawn by ezdxf). The check
  doesn't notice a missing line that has another within 0.3 mm of paper, and a wrong layer only when two kinds end up on the same one.
- Isometrics: a title block of the user's own, long lines split over several sheets (one that doesn't fit A0 gets none, with a
  warning), spools, shop and field welds, a weld between a branch and its tee on the main line's sheet (it is on the branch's), gauges drawn as what they are (a ring and a note now), a check valve's direction, wall and floor crossings, sizes that follow the sheet (small lines leave much
  of an A3 empty). They are drawn from two of the four corners; a line with a valve hidden by its own pipe from both gets no sheet, with a warning.
  Lines from other tools' files only when their pieces are joined through ports: tried on none yet. ISO 6412 wasn't read; the conventions come from
  published guides ([wermac](https://wermac.org/documents/isometric.html), [Projectmaterials](https://blog.projectmaterials.com/epc-projects/engineering/piping-isometrics)).
- STEP exports (`blender/stepparts.py`, `sidecar/place_step.py`): a part goes out exact only when its STEP file is one of the job's dependencies and
  nothing is cut out of it; a changed part, or a faceted part of another program's model, still leaves as triangles. The same part used many times is
  written out in full each time. Parts are named by their id in the model, without colours or the assembly's tree. A model in US survey feet
  exports in mm once an exact part is in it.
- STEP parts with cones or rounded edges come in as triangles (10,000 for the plant room's tank, 18,000 with its top edge rounded). Turning
  their surfaces into splines keeps them exact and was tried: Blender's engine hadn't finished one tank after 50 s, against 2 to 4 s for triangles.
- Equipment on drawings (`blender/equipment.py`): parts of no special kind (`IfcBuildingElementProxy`) count as equipment, so a concrete block
  filed as one isn't filled; round faces of other parts made of flat strips (a column from a STEP file) still show every strip; no hatching by
  material. The check looks for stray lines on the 40 largest parts made of flat faces and warns when there are more.
- Schedule marks (D1, W1) written into the model.
- Presentation renders (`blender/present.py`): finer materials (now one plain colour per material or class, or the model's own surface colour; a window
  without colours of its own is one dark pane, frame included), textures, trees and people, a terrain, rooms from inside, before and after from the same spot, a time of day. The
  ground lies under the lowest part, so a basement stands above it. A house, a warehouse and a distillation plant were tried; models of thousands of parts weren't.
- Conditions (if/else) inside a job.

## Not planned

Left out on purpose. Don't start these unless the owner asks.

- Approving a structure or a pipe system. The owner asked for first checks on 2026-12-30 (`strength`, `flow`); the approval stays an engineer's.
- Sun studies, and a live view in an open Blender window.
- Automatic tests on GitHub, a one-command installer.

## Done

Newest first. Older work is in [docs/capabilities.md](docs/capabilities.md).

| Date | Item | What the round taught |
|---|---|---|
| 2026-12-31 | Welded frames (M4): `document_type: "welded_frame"` | Every check passed while the drawing and the cut list numbered the pieces differently: the stored job has its names in alphabetical order. Only looking at the sheet showed it; now the two are compared. Random frames found a bar that leaves a tube at its round corner and touches nothing; it is refused now. The face a bar is cut to is the one its middle line comes out of, not the one that looks most its way |
| 2026-12-31 | Bent sheet metal (M4, first half): `document_type: "sheet_metal"` | All 15 faults designed for the drawing were found; of 242 random changes on other parts 106 weren't: missing dashed lines, headings, ruled lines, arrows, and three ways to crash the check. Two good sheets failed because a bend's number stood nearer to another bend, which was the drawing's fault. **The part drawing's check has the same gap: it looks whether each dashed line is an edge, not whether each hidden edge has its line** (`_every_edge` in `sidecar/bentcheck.py` does). The rule for title blocks also refused anything lower than the block, even far beside it |
| 2026-12-31 | 2D drafting as DWG by the project's own engine | A writer and a reader from the same memory agree on the same mistakes: only the published description could settle the layouts (all were right). Reading 588 unseen drawings back thing by thing found nothing; one bit changed in 4,704 copies was noticed each time |
| 2026-12-31 | Drafting in 2D (D4): `document_type: "drafting"`, `query_dxf` | The designed tests all passed while the check still refused good work: it failed on any change to a thing copied earlier in the same job, which only the example showed. Random chains of changes then found three more faults in the check, and one that its own repair had just made: attributes with a wrong value passed. Fresh random seeds found it; running the failed test again would not have |
| 2026-12-31 | Hydraulic and pneumatic diagrams (D3): `document_type: "fluid_power_diagram"` | The designed faults were all found at once; random ones on other circuits weren't: a tag that stood 14 mm off, a shut-off valve without its lever, an arrow without its shaft, and two that crashed the check itself. Taking away every single line, symbol and word in turn is now a test. A mirrored spring still passes, since it means the same |
| 2026-12-30 | Electrical diagrams (D2): `document_type: "electrical_diagram"` | Reading the sheets back found what looking hadn't: the main switch's and the earth link's terminal numbers stood at the wrong ends. A random panel found two names over each other, and random faults found a damaged sheet on which the check itself crashed, and table headings that only the first column was checked for. The arc of a delayed contact was drawn the wrong way round until it was looked up The sheets also come as DWG with a converter installed; that was tested with a stand-in, not with a real converter |
| 2026-12-30 | A print check for machine parts, truer pictures, and a new name: Unified 3D Modeling Engine | Looking at a picture of the plant found what no check had: the column was missing from it, and from every preview of a vessel. Blender's add-on had loaded a tenth of its surface and said nothing. `bonsai_loads` now compares what is shown with the model. In the last run that check failed on two real buildings, and it was right: walls came and went from one load to the next, because the add-on kept whichever shape of a wall arrived last. One thread seemed to cure it, but only because those files list the axis first |
| 2026-12-30 | Flow diagrams (D1): `document_type: "flow_diagram"`, `validation.flow_diagram` | Every number was right and the sheet still read wrong: a column's vapour left from its side. No check says that; looking did. The real distillation example had no line for its product, which only showed when the flows had to add up. And a word is only seen on black by its edge, so the check has to look a little round it. On the real plant a stream moved to the wrong pump went unnoticed, because two streams could count the same pipe: each needs one of its own |
| 2026-12-30 | Relief valves, gauges and transmitters on their pipe (P5, second part), with an instrument list | A relief valve whose type in the model was wrong passed every check until that fault was planted: what a part is called and what it is are two checks |
| 2026-12-30 | Fuller isometrics (P7, first part): weld numbers and `welds.csv`, cut pieces, flow arrows, gaskets and bolts, gauges, line data | Which way a tee is entered came out wrong at first: the port of a branch that flows in also says "in". 30 random lines found what the designed ones hadn't: a gauge at half a millimetre was refused, because the check compared words and not numbers. So a fix or a new check is also tried on random cases that it wasn't made with |
| 2026-12-30 | A silo's name on plans | The drawing code and the check measured "near" in two ways, so a name could pass one and fail the other. The first test for it passed without the fix, because it used round numbers and not the real silo's |
| 2026-12-29 | Control valves and stations (P5, first part): kind `control`, `stations` | The first real station failed four checks, all for reasons no test had shown. A bypass comes back to the line it left, and the diagram had no room for such a line. The check of the picture looked for a line where a valve covers it. A name like FV-201-1 is longer than HV-1, so its middle stood too far from its valve. And a bypass in front of its own line had its name under that line's valve. Of 131 random plants with bypasses 126 were drawn without a fault, the other 5 refused with a reason |
| 2026-12-29 | Faster drawings of plants, and exchangers with all four lines on a P&ID | The same work was done again for every view, plan and scale: outlines of pipes, edges of parts, what lies in front. Kept once, it is done once. A profile has to run to its end: the first one stopped early and blamed the wrong step |
| 2026-12-29 | Pumps, exchangers and equipment from sizes (P6, first part): `equipment` | One check fits every shape: metal just inside each surface that was asked for, none just outside. The first real unit found a fault elsewhere: a pipe took the foot of a column's skirt for a second nozzle |
| 2026-12-29 | Assemblies (M3): `document_type: "assembly"` | The two hand-made examples were right while random ones found eight faults, in the drawing and in the check: nuts hidden under plates, threads drawn over their screws, a chord taken for its curve, a hidden line shown by the CAD kernel, and then a good line lost by the repair of that one. Every repair needs its own random run |
| 2026-12-29 | Dimensioned part drawings (M2): `outputs.drawing` | The sheets of three hand-made parts were right long before the random ones were. On fresh random parts about half the sheets were right at first, 54 of 62 at the end and 57 after the last fixes; the check stopped the others. The checker was wrong about as often as the drawing: it couldn't see the bottom of a steep groove, which any real part may have. When a check and a drawing disagree, measure the place before changing either |
| 2026-12-28 | Machine parts from sketches and features (M1): `document_type: "part"` | The hand-made tests passed, then 100 random parts found about ten faults in the check, and jobs that should have been refused: a wall felt for in too few directions, a corner where two roundings meet, a spline whose curvature can't be read at its joints, a kernel that answers wrong beside a spline face. Random parts and planted wrong numbers come first from now on |
| 2026-12-28 | P&ID against the 3D model (P4): `validation.pid` | Eight planted differences were each named. The first real sheet showed what no check looked for: a line of the symbol list ran over the frame. It is checked now |
| 2026-12-28 | Outlines of equipment on drawings up to 8 times faster | Joining 25,000 triangles took seconds for each view; only the lines without a triangle on both sides can be on the edge. The quick way failed on the first real vessel: slivers a few thousandths of a mm wide. Try such things on a real model before calling them done |
| 2026-12-28 | P&ID sheets (first part of P3): `drawings.pid` | Drawing the symbols was easy, finding room for them wasn't: 1 in 20 random small plants was refused until lines with instruments kept their distance from others. Random plants, laid out and read back by the checker, found what hand-made tests didn't |
| 2026-12-28 | Pipe specs (first part of P2): `pipe_specs`, PN10, PN40 and class 300, gaskets and bolts in `pipes.csv` | PN10, PN16 and PN40 flanges have the same face in small sizes, so a face alone can't say which it is: the job has to name it, and only the length of the neck tells PN40 from the others |
| 2026-12-28 | Line data, line numbers, line list and valve list (P1) | The first list gave only the long line numbers, while plans say P-1: a reader couldn't go from one to the other. Lists now show both |
| 2026-12-28 | Tanks, vessels and silos from sizes (`vessel`) | The check said that two pipe supports touched no floor, though they stood exactly on it: the geometry library overlooks a small plate in the middle of one large triangle. Contact is now also measured directly |
| 2026-12-27 | Platforms, walkways and mezzanine floors (`platform`) with railings and caged ladders | The first plan passed every check and showed an empty rectangle: nothing said what it was or how high. A drawing can be right and still tell its reader nothing, so look at it and ask what they would want to know |
| 2026-12-27 | Pipe racks (`pipe_rack`) and many lines in one step (`rack_lines`) | Names were tried one place at a time: with nine lines side by side that took 21 s a sheet, now half a second with the same answers. Seen from the side, pipes on a rack hide each other down to thin strips; the check refused names whose pipe a reader couldn't tell, and was right. Now a pipe is named only where enough of it shows to point at. The check had its own blind spot: it saw a thin pipe on its end as a ring with nothing in it |
| 2026-12-27 | Loading docks (`loading_dock`): pit open to the yard, leveller, bumpers, canopy | The check was right that a canopy hung too low and said it was off "into the building": a list of three directions was read from its second entry. A planted fault has to be read for what it says, not only for whether it fails |
| 2026-12-27 | Sectional, roller and sliding doors, with the room for their tracks kept free and dashed on plans | The room is stored as a second shape of the door, and the geometry engine hands every such shape out as if it were solid. Without telling it otherwise, each door would have been measured as deep as its tracks reach |
| 2026-12-27 | Pits, trenches, bunds and floor joints (`pit`, `bund`, `floor_joints`), named on plans | A pit drawn with a black lid showed that every window and stairwell had been a solid black block on plans and sections since the round on real buildings that day: the new drawing engine was given the holes as if they were solids. No check compared black with concrete, and the pictures had been looked at for other things. Now one does. Look at a whole sheet after changing the engine, not only at what the change was for |
| 2026-12-27 | Foundations (`footing`, `hall_foundations`) with a foundation plan, marks and `footings.csv` | Every number on the first sheet was right and the check still failed it: it counted dark spots, and a bold mark on a small picture is nearly all dark. Measured on two halls, a mark on white and one on black are far apart in shade and close together in dark spots. A limit taken over from thin print needs measuring again for bold |
| 2026-12-27 | The skin of a hall (`hall_cladding`): purlins, rails, posts, panels, openings | A rail 900 mm too low passed, because the check looked only at how far apart rails were, not whether each was held. A fault planted on purpose found it. Parts that only touch, on a hall turned 30 degrees, were reported as running into each other |
| 2026-12-27 | Real buildings from other programs: nine public files drawn, and changed where they allow it | Everything until then had been tried on models this project made itself. Other programs name every object's type, store a curtain wall's doors twice, lean their windows, keep walls without a body and trees as crossed pictures; each broke a drawing or, more often, a check. The drawing engine's own hidden lines never finished on the large ones, so what is visible is now worked out here |
| 2026-12-27 | Steel hall in one step (`steel_hall`): portal frames, haunches, base plates, eaves beams, braces | The steel was right on the first full run and the job still failed: two checks were wrong about it. One took a haunch that touches its rafter for a hole in it, one measured a grid line's name in a box its digits fill. A new kind of building tests the checks as much as the builder |
| 2026-12-27 | Grid lines (`grid_lines`): names in the model and on every sheet, points like "B/4" in jobs | The first plan gave every bay twice, once between the grid lines and once between the columns: right, checked, and hard to read. Two correct things that say the same need one of them to step back, and only the picture shows it |
| 2026-12-26 | Very large models: office blocks of 920 and 4,360 elements timed stage by stage (`samples/make_large_ifc.py`) | Tags and room dimensions compared everything with everything: on 920 elements they took 135 s, now 18 s, with every answer the same as before. Only the largest building showed that 17 large sheets on one picture fade below what can be read, that reading the picture took 6.5 GB, and that a PC short of memory ended a job with a bare error |
| 2026-12-26 | Everything that differs between Windows, macOS and Linux behind one module (`unified_3d_modeling_engine/system.py`) | Written and tested on Windows only: the other systems' branches are tried with their paths and signals stood in for, which can't show how Blender, Bonsai or the browser really behave there |
| 2026-12-26 | Dormers and roof windows in a sloping roof (`dormer`, `roof_window`) | Every check passed a dormer whose overhang ended in an upright notch above the main roof; the picture showed it. Trying two older steps on the finished roof found more than the step's own tests: moving a wall wrote the roof's area on plan instead of along its slope, and a new storey lifted a roof window's hole twice, because a set comes in any order |
| 2026-12-26 | Smaller, exact STEP exports: a part from one of the job's STEP files leaves as that very solid (the skid: 31.8 MB to 0.17 MB, all 8 parts exact) | The old check compared each part's volume and size but never its place, so a part metres away would have passed. A check that says "compared with the model" needs a list of what it compares |
| 2026-12-25 | Ramps in one step (`ramp`), with landings, turns, railings and an arrow with the slope on plans | A run 7 m long in front of a house moved the engine's section out of the house, and every check passed the drawing: only a picture of it showed the front wall from outside. Whatever makes a model bigger needs a look at all its sheets, not only at its own. Where the arrow check and the arrows drew the same line (a run just at the cut), each needed its own margin |
| 2026-12-25 | Another size for framed windows and doors | A handle in one pane pulled the middle bar out of the middle: panes have to share the growth first, handles go along in their pane. The check measured only how thick the bars were and would have passed that, so it compares the panes now. The test run found more: the computer ran out of memory, one Blender failed to load Bonsai, and Blender then removed the packages under every other job. Five jobs failed for it, none for its own reason |
| 2026-12-25 | Changing a door or window (`change_opening`) | `place` on a window moved it into solid wall, 500 mm beside its hole, and every check passed. Now each job is checked for doors and windows that don't stand in their hole |
| 2026-12-25 | Presentation renders of a verified model, in the background (`render_model`) | No graphics card was needed: on a quarter of a laptop's processor a cottage took 14 s as a draft and 39 s at 1600 x 900. The tests start no Blender, so they cost little; two real pictures were enough, and the first showed what no test would: a camera too high for any sky, and pale colours |
| 2026-12-25 | Putting a wall in (`split_room`) | A plain `wall` across a room passed every check and left one room running through it. A test had been given the attribute that real files lack, so it hid that a copied IFC2X3 room was invalid; the first real job showed it, and `add_storey` had the same fault |
| 2026-12-25 | Taking a wall out (`remove_wall`) | Removing a wall with the plain `remove` passed every check and still left two rooms with nothing between them: a check only finds what it looks for. The library's own delete also drops furniture out of the model when its room goes. And in the flat the wall by the living room was also the wall of the bathroom |
| 2026-12-25 | A bay under a pitched roof (`roof: {"shape": "gable"}`) | I expected a bay at the corner of a hipped roof to be impossible and wrote the refusal; with one pitch the valley falls exactly on the hip, so the roof is right, and the check had to learn to look at the neighbouring slab. A house that stands at an angle showed that stored wall lengths were measured along the model's axes: longer slanting walls had been skipped all along, short ones were called wrong |
| 2026-12-25 | Another storey on a finished building (`add_storey`) | The height can't be a number the job asks for: it follows from how the walls below meet the floor, and two programs do that differently. The old stairwell fits the new stair only when both storeys are equally high; the headroom check found that, not me. A door onto a terrace in an inner corner has floor and a wall in front of it and still leads outside: only what the walls close in is inside |
| 2026-12-25 | A lean-to or flat roof over a bay (`roof`) | The office refused a move that had nothing wrong with it: its upper walls stand straight on the lower ones, and "touches" was taken for "meets at an angle". Our own examples all have a floor in between, so none of them could show it. And the layout check found the new roof in the wrong storey before anyone looked |
| 2026-12-25 | Asking for a room size instead of a distance (`size`): from the room's own faces, or between two walls | A planted fault in the wrong unit, 0.015 mm instead of 15, was reported as a collision: the search for collisions counts shapes that only share a face with rounding between them, whatever tolerance it is given. Depth is now measured on its own. And a real model's room ended 100 mm before its wall, so "5 m wide" can be true of the room and not of the space: say both |
| 2026-12-25 | Moving part of a wall, as a bay or a recess (`part`), and taking along what stands against it (`take`) | All 28 tests passed and the first real office failed twice. Its walls name their author, as IFC2X3 files must, and copying a wall copied the author and the program too. And its walls run up through the floor above, so each new piece of wall "ran into" that floor as the whole wall always had: a check for new collisions has to know which old wall a new piece comes from. Try the sample from another program before calling anything done |
| 2026-12-24 | Moving a wall of a finished building (`move_wall`): walls that end at it, floors, roof, rooms, doors and windows follow; `changes.csv` lists everything before and after (check `moves`) | The check works out every corner from the old model alone, so it could be written before the first real run. 25 tests passed and the first real cottage failed on a correct model: the test house had all its walls running through at the corners, and real ones stand between. Build test houses both ways. A post beside the wall then showed that nobody had decided what beams and columns do: say it for each kind of element, and test it. A moved wall also made a hall's door dimension land 0.25 mm beside another line, an old fault no example had shown. Running each job from its own copy of the project, three at a time, took 39 s instead of 100 |
| 2026-12-24 | Names of tanks, pumps and other inserted equipment on plans, elevations and sections, with a list (`equipment_names`) | A name measured against the box round a thing can hang in the air beside a thing that isn't a box: measure to the shape. The harmless change found that, not the six planted faults. A check that measures from the middle of a word fails long words that stand right beside their thing |
| 2026-12-24 | High windows on plans: dashed in a light gap across their wall (`high_windows`) | Dashes on a black wall can't be seen, so the wall itself has to open. The check slices the finished wall at the cut and at the window's height instead of trusting the opening. Another check would then have called a wall that is mostly high windows unfilled: ask of each new mark which older checks look at the same spot |
| 2026-12-24 | Heights of level pipe on plans, elevations and sections (`pipe_heights`) | A number on a drawing needs its zero: the note says from which floor. One height per level stretch, not per piece, keeps the sheet readable; the generator joins pieces through their ports, the check by measuring where their open ends meet. Tests that compare a whole note word for word break with every new note |
| 2026-12-24 | Every drawing sheet also as DXF for CAD: real size, named layers, text as text, title block on a layout (check `dxf`) | The first check passed with a valve missing from a plan: it looked for dark spots, and thin lines are only grey on the picture. It also missed two kinds on one layer, because cut walls are outlined twice. Plant faults on a real job and look at each one that isn't reported. One noisy sheet had filled the report and hidden three others: keep a few faults per sheet. The library (`ezdxf`) was already installed with build123d |
| 2026-12-24 | Names of lines and valves on elevations and sections, of valves on plans (check `pipe_views`) | The first plant room failed: seen from above, the middle of a valve on a riser is its open bore, so the line from its name ended on nothing. Looking then found a name written on its own pipe and two across a wall's edge, which no check minds. The tests also showed that a job asking for elevations only got plans as well. The oldest plant room then failed too: a pipe glimpsed through the gap round another got a name, and a dot on a pipe's very edge lay on the pipe behind it |
| 2026-12-24 | Beams, rafters and braces above a plan's cut dashed on it (check `beam_plans`) | A test that expected nothing upstairs found an old fault: an empty floor got a plan cut at height 0, showing the floor below. It now gets none. Ask of every drawing what it shows where there is nothing to show |
| 2026-12-24 | Equipment as outlines on plans and sections, round faces without lines between their flat strips (check `equipment`) | The list had the cause wrong: the tank was black because cut parts are filled like walls, not because of its strips. Look at the drawing before trusting the list. The new check first looked 4 m to the side on sections and said nothing about the tank, which hid behind its own cut; only its other half, on the walls, gave that away. A check needs an example in which its subject can be seen. A second example (the office skid) then found strip lines kept because of an edge hidden behind them |
| 2026-12-24 | Piping isometrics: a sheet per line with lengths, heights, ends, supports, numbered parts and bill of materials (`isometrics`) | 36 tests passed and the first real plant room still found three faults: pumps are assemblies without a shape of their own, a valve on a 45° pipe is hidden by it from the usual corner, and the browser that prints the PDF sometimes never exits. Then looking at the sheets found a fourth: eccentric reducers had no length, and the check had been told to accept that. An exception written into a check needs a reason a reader of the drawing would accept. The older plant rooms then failed on a sheet that was fine: small slanting print blurs to more grey than the check allowed, so it now measures how light the print is |
| 2026-12-24 | Speed with finely curved STEP parts: on the plant room with a rounded tank, drawings take 30% less time (37 to 26 s) and the checks 17% less (56 to 46 s), with the same drawings and the same evidence | The entry was wrong: a rounded tank took no longer than a chamfered one, because the chamfered one came in as triangles too, against what its own script said. Measure before believing the list. The time went elsewhere: into finding a place for two dimensions among 11,000 lines, and into measuring the same parts again for each check. The first speed test passed on the old code: lines spread evenly let it stop early, a real part bunches them. Single runs promised twice as much: this PC's speed varies by a third, so run old and new code in turn |
| 2026-12-24 | Dimensions for openings in slanting and curved walls; round a curve a thin line that follows it, slim arrows, arc signs and the radius | Outlines made by hand passed while real walls got nothing: a mesh puts points in the middle of straight sides and up to 0.3 mm off a circle. Build test outlines the way meshes come. An older example, run again, found the second of these. A planted fault crashed the check instead of failing it: a crash says nothing about what is wrong |
| 2026-12-24 | Sloping beams: `end_top_mm`, `kind` (rafter, brace) and `cut` (square, plumb) | A slope needs a decision a level beam doesn't: how its ends are cut. Square ends would have made rafters run into each other at the ridge. Two planted faults were hidden because the list of problems stops at 12: plant a few at a time |
| 2026-12-23 | A run that hits something, or crosses space kept free, fails with `via` moves that go round it (`ways_round`) | The goal was first "piped without any `via`"; a line without moves fails for other reasons, so it became "what is suggested works when pasted in". The first suggestion missed everything and still failed, because no support could stand under it: try a suggestion the way the job will use it. Also fixed: quantities crashed on a column or beam without a material |
| 2026-12-23 | Pipe supports: posts, hung clamps and wall brackets, spacing from a [published table](https://www.engineeringtoolbox.com/piping-support-d_362.html) | A name used without its import passed every unit test, because none of them runs the verifier itself: only a real job does. The first plant room put a post in a pump's service space, and `clearance` caught it: what is placed automatically has to respect what the job keeps free |
| 2026-12-23 | 45° bends: a `diagonal` move, measured for angle and corner | Diagonals already worked through `at_mm`, but only with worked-out points, and a slip gave a 37.6° bend nobody sells without a word. Try the gap before building: it was smaller than, and different from, what the list said. The first real job then failed on a correct pipe: the check of the moves had only been tried on made-up ends, never on the move before the diagonal. Run a new check on a real model in the suite too |
| 2026-12-23 | Holes for pipes: `hole_margin_mm` cuts a round, centred hole through each wall or floor a run crosses | Only on request, because cutting structure silently would be wrong. A test file had been skipped as a whole in Blender's Python, with no failure: compare the number of tests with the last round's |
| 2026-12-23 | Valves in a run: gate, globe, ball and check, with standard lengths, by name in `pipes.csv` | A test of the connection points found an older fault: flanges at the end of a straight had theirs numbered backwards, up to 52 mm apart, and no check looked. The check of the plans found hair-thin spikes in the outlines of round parts. Butterfly, safety and control valves were left for later |
| 2026-12-23 | Reducers on nozzles, concentric and eccentric, smaller or larger than the pipe | Every check passed while the eccentric ones came out black on the drawings: 96 flat strips each, every edge drawn. IFC4's tapered solid is smooth. Lengths came from a published table before the first line of code |
| 2026-12-23 | Pipes on plans: dashed above the cut, each line's name and size beside it (`pipe_plans`) | The check found cracks left in the outlines that the picture didn't show, and first took 27 s of its own: time a new check too. Three of its tests passed without the code they were for: take the code out once to see them fail |
| 2026-12-23 | Every inserted STEP part is checked against its source, also when the job doesn't ask (`step_parts`) | Two parts moved in a finished model passed every check before this. A new check also needs a try with something done on purpose: its first version failed a hole cut into a part |
| 2026-12-23 | Bend radii compared with a published table, and kept by a test | All 14 were right |
| 2026-12-23 | Pipe runs, clearance zones and the pipe list | Found on the way: STEP parts losing their place in an assembly, and drawings that never finished |
