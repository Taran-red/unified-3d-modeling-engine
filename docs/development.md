# Development

## Layout

| Path | What |
|---|---|
| `unified_3d_modeling_engine/mcp_server.py` | MCP tools and the server's start-up instructions |
| `unified_3d_modeling_engine/__main__.py` | Command line: `env`, `check`, `run`, `status`, `tools` |
| `unified_3d_modeling_engine/schema.py` | Job validation beyond the JSON Schema |
| `unified_3d_modeling_engine/loops.py` | `repeat`/`grid` expansion and the safe expression parser (runs before validation and hashing) |
| `unified_3d_modeling_engine/supervisor.py`, `state.py` | Job states, staging, attempts, publishing |
| `unified_3d_modeling_engine/warm.py` | Blender processes started in advance |
| `unified_3d_modeling_engine/host.py` | Finding and probing Blender, Bonsai and the STEP reader |
| `unified_3d_modeling_engine/render.py` | Drawings to PNG/PDF through headless Edge/Chrome |
| `unified_3d_modeling_engine/renders.py`, `blender/present.py` | Presentation renders: the background process and its folder (`runs/<job_id>/renders/`), and the scene Blender renders. The tests start no Blender: after a change, make one `draft` by hand |
| `unified_3d_modeling_engine/dxf.py` | Drawings to DXF, with `ezdxf` (installed by build123d) and `shapely` (by IfcOpenShell) |
| `unified_3d_modeling_engine/dwg.py` | DXF to DWG by the engine (`engine/src/dwg.rs`), or by an installed converter |
| `unified_3d_modeling_engine/drawview.py`, `modelview.py`, `viewpages.py` | What the viewers show of a drawing and of a 3D file, and their pages: `viewer_drawing.html`, `viewer_model.html`, and `viewer_chat.js`, which both use inside a chat. The tests read no pixels: after a change to a page, open one and click through it |
| `unified_3d_modeling_engine/dwgread.py` | Reads those DWG files back for the verifier; shares no code with the engine |
| `blender/frames.py`, `blender/strength.py` | Steel frames under loads: the solver in plain numbers, and the members taken from the model. `blender/strengthcheck.py` proves the answer |
| `engine/` | The project's own solver for the strength of parts, in Rust without other libraries: a grid of quadratic cells over the exact surface, integrated only where there is material (the finite cell method), then again in small windows with finer cells around the highest places, whose cut sides move as the coarser answer says. `engine/bin/windows-x64/` has it built. After a change: `cargo test --release` and `python engine/build.py`, which builds it and notes which source it came from |
| `sidecar/partstrength.py`, `sidecar/partstrengthcheck.py` | A part's loads and supports for the engine, what it found, and the proof of the answer |
| `tests/engine/referee.py` | Random parts solved by the engine and by Gmsh with CalculiX, for development |
| `unified_3d_modeling_engine/tools.py` | Fetching LibreDWG, CalculiX and Gmsh when asked, checked by size and SHA-256 |
| `unified_3d_modeling_engine/consent.py` | `UNIFIED_3D_MODE`: building only after the owner's yes, or not at all |
| `blender/weights.py`, `blender/weightcheck.py` | Weights and centres of gravity, and their separate check (contents from the open ends of pipe pieces and from the body a vessel is hollowed with) |
| `blender/pressure.py`, `blender/pcf.py`, `blender/glb.py` | Pressure drop, PCF and GLB, each with its own checker (`pressurecheck.py`, `pcfcheck.py`, `meshcheck.py`) |
| `unified_3d_modeling_engine/skill_index.py` | Skill catalogue, served text, API checks |
| `unified_3d_modeling_engine/skills/` | The skills (`unified-3d-modeling-engine` is the main one) |
| `unified_3d_modeling_engine/data/ifcopenshell-api.json` | Every `ifcopenshell.api` function and argument in the supported Blender |
| `blender/` | Scripts that run inside Blender: `worker.py`, `verifier.py`, `elements.py`, `shapes.py` (stair, roof and curved wall geometry), `railings.py` (railing geometry), `ramps.py` (ramp geometry), `rampplan.py` (arrows up ramps on plans), `dormers.py` (dormer and roof window geometry) and `dormerparts.py` (writing them as IFC), `framing.py` (column and beam sections), `cladding.py` (the skin of a hall), `pits.py` (pits, trenches and bunds), `pitplan.py` (their names on plans), `docks.py` (loading docks), `racks.py` (pipe racks and where lines lie on them), `platforms.py` (platforms, their railings and ladders), `linelist.py` (line numbers, tags and lists), `listsheets.py` (the lists as sheets), `vessels.py` (tanks, vessels and silos) and `vesselwork.py` (writing them as IFC), `machines.py` and `machinework.py` (pumps, exchangers and equipment from simple shapes), `pipespans.py` (how far a pipe may span), `gates.py` (the room sectional, roller and sliding doors need), `gateplan.py` (where they open to, on plans), `joints.py` (where a floor's saw cuts go), `footings.py` (what stands under a hall) and `foundationplan.py` (the foundation plan and its list), `piping.py` (pipe sizes, routes and pieces) `pipesupport.py` (where supports go), `piperoute.py` (a way round what a run hits) and `pipework.py` (writing them as IFC), `pipeplan.py` (pipes above the cut, and where names go), `pipeviews.py` (which pipes an elevation or section shows), `isometric.py` (piping isometrics), `moves.py` (moving a wall of a finished building, and the list of changes), `wallparts.py` (moving part of a wall), `roomsize.py` (how far, for a size asked for), `bayroof.py` (the roof over a bay), `baygable.py` (a gable over a bay under a pitched roof), `storeys.py` (another storey on top), `takeout.py` (taking a wall out), `splitroom.py` (putting one in), `changeopening.py` (moving and resizing doors and windows), `framed.py` (stretching a framed shape), `equipment.py` (tanks, pumps and round parts on drawings), `gridplan.py` (grid lines on drawings), `beamplan.py` (beams above a plan's cut), `highwindows.py` (windows above it), `drawings.py`, `vessels.py` and `vesselwork.py` (tanks, vessels and silos), `linelist.py` and `listsheets.py` (line and valve lists), `pid.py` (laying out and drawing a P&ID), `pidmodel.py` (what goes on it, from the pipe runs), `schedule.py` (door and window schedule and tags), `dimensions.py` (what to dimension, and drawing it), `angled.py` (rows beside slanting and curved walls, radii), `rooms.py` (rooms from the cut walls, their clear sizes and the doors between them), `paper.py` (sheet sizes and scales), `standby.py`, `probe.py`, `api_manifest.py` |
| `blender/engine.py`, `blender/seen.py` | What a view cuts, from IfcOpenShell's SVG serializer, and what can be seen beyond the cut: our own hidden lines, worked out from meshes, because the serializer's took hours or crashed on detailed furniture and equipment |
| `blender/drawcheck.py` | The verifier's own drawing geometry (compass names, north arrow, door swing arcs, true cuts, dimensions, rooms, sheets, title block), kept apart from `drawings.py` and `dimensions.py` so the check doesn't repeat the generator's mistakes |
| `blender/elementcheck.py`, `blender/dormercheck.py`, `blender/railcheck.py`, `blender/framecheck.py`, `blender/hallcheck.py`, `blender/claddingcheck.py`, `blender/footcheck.py`, `blender/foundationcheck.py`, `blender/pitcheck.py`, `blender/jointcheck.py`, `blender/gridcheck.py`, `blender/stepexportcheck.py`, `blender/pipecheck.py`, `blender/pipeplancheck.py`, `blender/isocheck.py`, `blender/schedulecheck.py`, `blender/dxfcheck.py`, `blender/movecheck.py`, `blender/partcheck.py`, `blender/sizecheck.py`, `blender/bayroofcheck.py`, `blender/baygablecheck.py`, `blender/storeycheck.py`, `blender/takeoutcheck.py`, `blender/splitcheck.py`, `blender/changeopeningcheck.py`, `blender/rampcheck.py`, `blender/layoutcheck.py` | The verifier's own measuring of stairs, ramps, roofs, dormers and curved walls, of railings, of columns and beams, of pipe runs and clearances, its reading of the schedule and tags and of the DXF files, of where everything belongs after a wall has moved, and the layout check. Plain numpy; they share no code with the files that build these |
| `unified_3d_modeling_engine/gridlines.py` | Names of grid lines, and "B/4" turned into coordinates before a job is checked |
| `unified_3d_modeling_engine/system.py` | What differs between Windows, macOS and Linux: paths, locks, links, crashes and processes. Nothing else may call a system's own functions |
| `sidecar/` | STEP reading, placing exact parts in exports, and checking (runs in the server's Python). Part jobs: `make_part.py` makes, `check_part.py` measures with the maths in `partpoints.py`, `partpicture.py` draws the preview; `partsizes.py`, `partviews.py` and `partsheet.py` make the dimensioned drawing and `drawingcheck.py` checks it (reading the rendered picture needs Pillow, which comes with build123d). Assembly jobs: `make_assembly.py` puts the items where `mates.py` says, with standard parts from `standardsolids.py`; `asmsheet.py` draws the sheet; `check_assembly.py` and `asmdrawingcheck.py` check the file and the sheet, `sheetcheck.py` the picture and DXF of either kind of sheet |
| `schemas/job.schema.json` | The job format |
| `jobs/examples/`, `jobs/samples/` | Jobs used as tests and examples |
| `samples/` | Sample IFC and STEP files, and the scripts that generate them |
| `tests/` | pytest suite |

## Tests

```powershell
.venv\Scripts\python.exe -m pytest -q
```
The suite (about 3,900 tests, and 1,870 that also run in or need Blender's Python) needs no Blender for most tests: supervisor states run against fake workers, and warm
processes against a fake standby. `tests/test_mcp_stdio.py` starts the real server over stdio and calls tools,
including one that loads IfcOpenShell, as MCP clients do. `tests/test_drawings_ifc.py` draws real models and measures
them with the verifier's code, `tests/test_real_files_ifc.py` repeats, on small models, what went wrong with real files from other programs, and `tests/test_elements_ifc.py` and `tests/test_shapes_ifc.py` do the same for stairs, roofs, curved walls and slab openings (`tests/test_measured_ifc.py` tests the measuring itself). All
three need IfcOpenShell 0.9 (the version Bonsai ships) and are skipped on 0.8. Run them in Blender's own Python with
pytest on its path (`pip install --target <folder> pytest`), e.g. `blender -b --factory-startup --python-exit-code 1
--python <script that adds that folder to sys.path and calls pytest.main(["tests/test_drawings_ifc.py", "tests/test_elements_ifc.py", "tests/test_shapes_ifc.py", "tests/test_measured_ifc.py"])>`.

End-to-end checks with Blender: run the example jobs, e.g.
```powershell
foreach ($j in Get-ChildItem jobs\examples\demo-*.json) { .venv\Scripts\python.exe -m unified_3d_modeling_engine run $j.FullName }
```
`demo-bracket-r1` is expected to fail (it demonstrates a clash), and so is `office-skid-r1` (a storey name with a space and no quotes, put right in `-r2`); the others end `verified`. Change the `job_id` (or
delete `runs\<job_id>`) to force a re-run.

## After a Blender or Bonsai update
Regenerate the API list so `check_job` and the skill notes match the new IfcOpenShell:
```powershell
& "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe" -b --factory-startup --python-exit-code 1 --python blender\api_manifest.py -- unified_3d_modeling_engine\data\ifcopenshell-api.json
.venv\Scripts\python.exe -m pytest -q
```

## Adding a skill
Create `unified_3d_modeling_engine/skills/<name>/SKILL.md` with front matter (`name`, `description`) and optional
`references/*.md`. It appears in `get_skill()` at once. Skills whose name isn't `unified-3d-modeling-engine` are treated as API
references: their Python code blocks are checked against the API list when served.

## Adding a job operation or check
Operations live in `blender/worker.py` (and `blender/elements.py` for building elements), checks in
`blender/verifier.py`. Add the fields to `schemas/job.schema.json`, any cross-field rule to `unified_3d_modeling_engine/schema.py`,
an example job under `jobs/examples/`, and document the operation in the main skill so agents can use it.

## What to build next
[implementation.md](../implementation.md) lists the open limits in order and the loop for working through them. Every change
updates it: finished items move to *Done*, and new limits are added.

## Contributing
Issues and pull requests are welcome. Please include a job that demonstrates the change (and, for a new check, a job
that should fail it), and run the test suite. By contributing you agree that your contribution is licensed under the
MIT License.
