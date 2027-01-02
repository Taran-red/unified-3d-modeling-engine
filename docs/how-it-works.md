# How it works

```
MCP client ──stdio──► MCP server (Python 3.12)
                        │ check_job: JSON Schema + loop expansion + cross-field rules + IfcOpenShell API list
                        ▼
                      Supervisor ── stages inputs (copied, SHA-256) into runs/<job_id>/partial/attempt-N/
                        │  ├─ STEP reader (same Python: build123d/OpenCASCADE + IfcOpenShell 0.8) → exact geometry + facts
                        │  ├─ Worker: headless Blender + Bonsai builds the model (IfcOpenShell 0.9)
                        │  ├─ Drawings rendered by headless Edge/Chrome (if asked)
                        │  └─ Verifier: a *fresh* headless Blender re-opens the saved files and runs every check
                        ▼
                      runs/<job_id>/verified/  (published atomically only if every check passed)
```

## Jobs instead of commands
The agent describes the whole result and how to prove it in one JSON job. That gives each run a fixed input that can
be validated before it runs, hashed and cached, replayed, and compared with the next revision. Loops (`repeat`,
`grid`) are a writing aid only: `unified_3d_modeling_engine/loops.py` expands them into ordinary features first, with a small
arithmetic parser of its own (never `eval`), and the expanded job is what gets validated, hashed, built and
verified. The worker and verifier never see a loop. A changed job must get
a new `job_id`; the same id with different content is refused, so evidence always matches the job it came from.

## The supervisor
Each job moves through `queued → preflight → running → checkpointed → verified`, or ends `failed`, `blocked`,
`retryable` or `rejected`. Inputs are pinned by SHA-256 and copied into the attempt folder. A job is tried at most
3 times; after two host faults (crash, timeout) it stops as `blocked`. Every Blender process prints heartbeat
lines, has a hard timeout, and is killed if it overruns. An unchanged job returns the cached
result; a failed job runs again only if the engine code changed since.

## Fresh-process verification
The worker never grades itself. The verifier is a separate Blender process that opens only the published files and
measures them: element counts and properties, bounding boxes, exact face types and volumes against the STEP source,
clashes (triangle BVH), IDS requirements, quantities, the exported STEP file (read back by OpenCASCADE), the drawings
(SVGs parsed and compared with the model's geometry at the stated scale; elevation names and the north arrow worked
out again from the model's TrueNorth; each swing door's arc looked for at its own hinge; every dimension's number, ends
and visibility checked, and that it doesn't run hidden along another line; beside a curved wall the length round its face, the arc sign, and a radius whose line points at the centre; the rooms found again from the cut walls, each arm measured both ways, and the doors between them placed; the paper's size, in the PDF
too, with nothing outside the frame or over the title block), by `blender/drawcheck.py`,
which shares no code with the drawing generator), the DXF of each sheet (its raw codes read without a DXF library, then places, sizes, words and layers compared with the sheet, and with how it looks
when rendered: nothing missing and nothing hidden drawn, in `blender/dxfcheck.py`), swing doors in the model (operation type, host wall, side and
hinge), the door and window schedule (sheet, CSV and tags against the doors and windows as measured, in
`blender/schedulecheck.py`), the building's grid (each line in the model where the job wants it, on every plan, elevation and section it crosses, with its name and the right bays, and which columns stand
on a crossing, in `blender/gridcheck.py`), columns and beams, level or sloping (place, slope, length, end cuts and cross-section against its own table of published sections, in
`blender/framecheck.py`), steel halls (every part measured from its own solid: where the frames stand, that rafters, haunches, plates, eaves beams and braces meet, clear width and height, weight, in `blender/hallcheck.py`), their skin (purlins, rails, posts, panels and openings: held at both ends, spaced as asked, closed, in `blender/claddingcheck.py`), footings (place, size, what stands on them, in `blender/footcheck.py`) and the foundation plan with its list (against the footings' own solids, in `blender/foundationcheck.py`), pits, trenches and bunds (clear size, depth, walls and base, no gap at the floor, the volume held with what stands in it, in `blender/pitcheck.py`), loading docks (each found from its door and the floor's edge, pit open to the yard, leveller level with the floor, bumpers and canopy, in `blender/dockcheck.py`), pipe racks (every part of the steel, and that each line lies on the beams, clear of its neighbours' flanges and with no span too long, in `blender/rackcheck.py`), the line and valve lists (every cell against the job and the measured model, and the sheets against the lists, in `blender/linelistcheck.py`), tanks, vessels and silos (width, wall, both ends, volume, feet and every nozzle, by sending lines through the finished solid, in `blender/vesselcheck.py`), pumps, exchangers and other equipment from sizes (metal inside every surface that was asked for and none just outside it, and every nozzle, in `blender/machinecheck.py`), platforms (steel, deck, railings and their openings, every ladder's rungs, width, reach and cage, and nothing where people climb, in `blender/platformcheck.py`), pallet racking (rows, aisles, tunnels and pallet places counted from the parts themselves, the published clearances, and nothing where pallets or trucks go, in `blender/rackingcheck.py`), conveyors (slope, frames, belt or rollers, legs and motor found again in the shape, and the room of the loads free, in `blender/conveyorcheck.py`), overhead cranes (rails, wheels, girders and hook found again in the shape, runway beams held at every support, and nothing in the room that the bridge sweeps, in `blender/cranecheck.py`), ducts and cable trays (each piece against the asked route and size, hangers that reach what they hang from, nothing inside them, `ducts.csv` and their names and heights on plans, in `blender/ductcheck.py`), sectional, roller and sliding doors (type, leaf and the room for their tracks, with nothing in it, in `blender/gatecheck.py`), saw cuts in floors (every one at its place, as wide and as deep, and no other, in `blender/jointcheck.py`), moved walls (from the opened model alone it works out where every corner of the building has to be after the move, and compares
that with the finished model, both ways: roofs by their pitch, eaves, outline and joints; nothing may run into a changed element that didn't before, and `changes.csv` is
measured again; in `blender/movecheck.py`, and for a part of a wall, with its end walls and the bay in rooms and floors, in `blender/partcheck.py`; a room size asked for is measured with sight lines through the finished model, in `blender/sizecheck.py`; the roof over a bay is measured in `blender/bayroofcheck.py`, a gable that runs into a pitched roof in `blender/baygablecheck.py`, from the old roof's own planes), a new storey (its height worked out again from the walls and floors below, a twin for every wall, floor, room, window and inner door, and the roof that much higher, in `blender/storeycheck.py`), a wall taken out (which rooms could be seen on each side of it in the old model, and that they are one room now with nothing else changed, in `blender/takeoutcheck.py`), a wall put in (it ends at walls on both sides, clear width, and both rooms with the ground under it are the old one, in `blender/splitcheck.py`), a door or window changed (it and its hole where the job says, right through the wall and clear of everything, opening the same way, in `blender/changeopeningcheck.py`; the same file looks in every job for doors and windows that don't stand in their hole), pipe runs (each piece's open ends, sizes, bends, reducers, valves, wall holes and supports, how they meet each other and the equipment's nozzles, and
the pipe list, in `blender/pipecheck.py`; on plans, the dashed outlines of pipes and beams above the cut and the names of pipes and valves and the heights of level pipe (measured again from the pipes' own open ends), on elevations and sections compared with a picture the verifier paints itself of what is in front, where a strip too thin to point at needs no name, in `blender/pipeplancheck.py`; on plans, windows above the cut, each with a gap where its wall is solid at the cut and open at the window's height, in `blender/highcheck.py`; on plans, elevations and sections, what is cut of equipment left unfilled and round faces without lines between their flat strips, in `blender/equipmentcheck.py`; the names of equipment against what that picture shows of it, and the equipment list against the measured model, in `blender/equipnamecheck.py`; on isometrics, every joint, direction, length, height, end, support and quantity against the measured solids, and nothing covered or invisible, in `blender/isocheck.py`; P&IDs, read back from the sheet by the shapes and words on it and compared with the lines as measured, in `blender/pidcheck.py`; a run that hits something fails here, and the way round that comes with it is the worker's suggestion (`blender/piperoute.py`), which only counts once a next run has passed), ramps (their surface sampled all over, what the top leads to, and the arrows on the plans, in `blender/rampcheck.py`), dormers and roof windows (one layer of roof everywhere, closed sides, the window's place and a hole no larger than needed, in `blender/dormercheck.py`), stairs, railings, roofs and curved walls (rays through the finished mesh, in `blender/elementcheck.py` and
`blender/railcheck.py`, which share no code with the geometry generators `blender/shapes.py` and `blender/railings.py`), the layout (what touches what, and where each part sits relative to its storey
and the building), schema validity, and whether Bonsai can load every element. It also renders previews and fails if they are
blank. A P&ID sheet is read back by the shapes of its symbols and compared with the pipes, valves and branches
as measured in the model, and a diagram given in `validation.pid` is compared with the same measurements, line by line, in `blender/pidcheck.py`. Findings that may be intended (a floating part, a steep stair) are warnings: the job still passes, `run_job` lists
them, and layout findings are red in the previews.

## Machine parts
A job with `document_type: "part"` never starts Blender. `sidecar/make_part.py` makes the solid with the open CAD kernel in the server's own Python and writes STEP and STL. A second process,
`sidecar/check_part.py`, opens only the STEP file and the job. It works out by itself, with plain numpy (`sidecar/partpoints.py`), whether any point in space should be solid, and asks the file the same at points
just inside and outside every face and every feature. Holes are looked for by axis and size, a rounding by the curvature of the face where its middle should be, a cut-off edge by its depth. Where the two disagree at a
few points only, both are asked again in a slower and surer way, because the kernel's own quick answer is now and then wrong beside a spline face. Size, volume, mass and centre come from the file.
The STL is read back too (`sidecar/printcheck.py`): it has to be closed and the size and volume of the solid. For a part to be printed, rays through its triangles measure every wall and gap.

The drawing is made from the same solid: `sidecar/partviews.py` asks the CAD kernel for the lines of each view and cuts the sections, `sidecar/partsizes.py` picks the sizes (from the features, plus what
only the solid shows, each place tied once) and `sidecar/partsheet.py` sets them out on the paper. `sidecar/drawingcheck.py` shares no code with them. It reads the sheet back in millimetres of the part, sends
rays from every edge towards the eye to know what is in sight, measures every number between the arrows it belongs to, and counts for each axis whether every face and middle is tied exactly once.

## Assemblies
`sidecar/make_assembly.py` makes or reads each part once, works out where every item goes from its mates (`sidecar/mates.py`) and writes one STEP file in which each copy has its own name. `sidecar/check_assembly.py` opens only
that file and the job, finds the faces and holes the mates speak of on the solids themselves, measures them, and intersects every two items whose boxes meet. `sidecar/asmsheet.py` draws the sheet: the kernel's hidden lines go wrong where
items lie face to face, so lost lines are looked for with rays and put back. For the view with the items apart, each one moves away from what it sits on until it is clear and can be seen. `sidecar/asmdrawingcheck.py` reads the
sheet back with the same rules as a part's drawing, and also asks what every number points at.

## Flow diagrams
`unified_3d_modeling_engine/flowjob.py` adds up the job's own figures before anything is drawn. `sidecar/flowsheet.py` lays the sheet out with the P&ID's layout (`blender/pid.py`) and sets the table under it. `sidecar/flowcheck.py` reads the finished
sheet: it knows equipment by the shape of its symbol, follows every line to what it touches, takes the direction from the arrow, finds each number's row and column by its place on the paper, and adds up the
printed numbers. For a model, `pidcheck.against_flow` follows the measured pipes and gives every stream a route of its own.

## Electrical diagrams
`unified_3d_modeling_engine/elecjob.py` refuses ratings, cables and interlocks that can't work. `sidecar/elecnet.py` works out every device, contact, wire, terminal and cable core, and `sidecar/elecsheet.py` draws them.
`sidecar/elecdrawing.py` reads the finished sheets without either: it knows a symbol by its lines, joins wires only where they end on each other or cross at a dot, takes tags and pin numbers from the words beside them, and follows a wire number
from sheet to sheet. `sidecar/eleccheck.py` then puts that circuit under power, presses its buttons, trips its relays and runs its timers, and looks at which phases reach which motor. The lists are compared with the drawing, both ways.

## Welded frames
`unified_3d_modeling_engine/framejob.py` works out the plane of every cut, refuses joints a straight cut can't make, and finds which bars are the same piece, turned or end for end but never mirrored. `sidecar/make_frame.py` makes each piece once and
places its copies. `sidecar/check_frame.py` finds the cuts in its own way from the job, asks the solids for metal just inside and outside every face, compares volumes (for named steel sections with a second table), looks for clashes and loose
bars, and measures the cut list on the finished pieces.

## Bent sheet metal
`unified_3d_modeling_engine/sheetjob.py` works out where each wall ends beside its neighbours, the notches and the allowance of each bend, and refuses parts that can't be bent from one sheet. `sidecar/make_sheet.py` builds the bent solid and the
flat pattern from that; `sidecar/bentsheet.py` draws the sheet. `sidecar/check_sheet.py` has its own folding: it carries points from the flat sheet to the bent part and back, looks for metal just inside every face, cut and bend and for none just
outside, measures the round faces, and compares every line of the DXF with the unfolded part. `sidecar/bentcheck.py` reads the drawing back by its lines alone: outlines, bend lines, sizes, the table by its ruled cells, and every edge of the views.

## Hydraulic and pneumatic diagrams
`unified_3d_modeling_engine/fluidjob.py` refuses circuits that can't work. `sidecar/fluidnet.py` works out the components, what each valve joins in each position, and every line; `sidecar/fluidsheet.py` draws them on the sheets of the electrical
diagrams. `sidecar/fluiddrawing.py` reads them back without either, down to which ports the lines in each box of a valve join. `sidecar/fluidcheck.py` then operates what was read: it follows the pressure from the pump and the way back to
the tank through each valve position, with check valves that open one way, or by their pilot line. The forces and speeds in the list are worked out a second time.

## Drafting in 2D
`sidecar/draftnew.py` writes a new DXF with `ezdxf`; `sidecar/draftcheck.py` reads its raw codes without that library. A change to an existing file goes the other way round: `sidecar/dxfedit.py` edits the file's own group codes in place, so
that nothing passes through a library that would write it anew, and `draftcheck.py` makes the same changes with `ezdxf`, compares what both drawings show, then compares the two files code by code: only the records and codes that the job
touches may differ. `sidecar/draftpicture.py` draws the pages, and `sidecar/check_draft.py` follows every line on them. `unified_3d_modeling_engine/dxfquery.py` answers `query_dxf` with the same choice of things that a change uses.

## Lines beyond the cut
IfcOpenShell's drawing engine cuts the model (walls, slabs and rooms on a plan or section). What is seen beyond the cut, which is nearly all of
an elevation, is worked out by `blender/seen.py` from meshes: every edge is a line on paper, every face hides the stretch of it that runs behind
that face, and what no face hides is drawn. Edges between the strips of a round face are left out, and where two bodies of one object run into
each other (a couch's arm into its seat) the line in which they meet is added. The engine's own method uses exact solids, and on real files with
detailed furniture and door handles it ran for hours or crashed.

## Warm Blender
Starting Blender and enabling Bonsai takes 6–12 s; the actual work in a job is usually 1–3 s. The server therefore
keeps two Blender processes started in advance, Bonsai enabled, each waiting to run exactly *one* script and exit. Every
step is still a fresh process; only the start-up happens earlier. Idle processes are closed after 10 minutes, and they
exit by themselves if the server goes away. `UNIFIED_3D_WARM=0` turns this off.

## Skills and the API check
Skills live in `unified_3d_modeling_engine/skills/<name>/SKILL.md` (+ `references/`) and are served by `get_skill`, so the agent gets
them through MCP whatever client it runs in. The server's start-up instructions tell the agent to read the main skill
before its first job and the matching reference skill before an `api` feature.

`unified_3d_modeling_engine/data/ifcopenshell-api.json` lists every `ifcopenshell.api` function and argument in the installed
Blender (written by `blender/api_manifest.py`). It is used twice:
- when a reference skill is served, its Python code blocks are parsed and every call that doesn't exist (or uses
  an argument that doesn't) is listed in a note on top, with the replacement where known;
- `check_job` checks every `api` feature: unknown names (with close matches), unknown or missing arguments, and
  lengths written in the wrong unit form. A run that fails inside an API call names the skills to read.

## Two IfcOpenShell versions
Blender's Bonsai ships IfcOpenShell 0.9, which removed the function that turns an OpenCASCADE solid into IFC geometry.
STEP files are therefore read in the server's own Python environment (IfcOpenShell 0.8 + build123d), which writes
exact `IfcAdvancedBrep` geometry plus measured facts; the Blender worker copies it into the model. Faceted geometry is
used where exact isn't possible (always in IFC2X3, and for surfaces such as tori).

A STEP export doesn't have to live with those triangles. The worker lists the parts that are still like their STEP solid and writes the rest; then
`sidecar/place_step.py` adds the solids themselves from the job's own STEP files, moved to their places. The verifier works out for itself which parts
had to be exact, and compares every part's volume, size, place and middle with the model (`blender/stepexportcheck.py`).

## Windows stdio detail
On Windows, while the MCP reader thread waits on stdin, a DLL loading for the first time (numpy, OpenCASCADE) can
block on the same handle until the client sends another line, which it never does while it waits for the reply. The
server reads MCP from a duplicate of stdin and points standard input at `NUL` before it starts
(`mcp_server.detach_stdin`).
