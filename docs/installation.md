# Installation

The short version is in the [README](../README.md#installation). This page has the details, the configuration
options and fixes for common problems. An AI agent can do the setup for you: see [AGENTS.md](../AGENTS.md).

## What gets installed where

| Piece | Where | Why |
|---|---|---|
| Blender 5.2 LTS | `C:\Program Files\Blender Foundation\Blender 5.2\` (or anywhere, with `UNIFIED_3D_BLENDER`) | Runs every build and every verification, headless |
| Bonsai 0.9 | Inside Blender (an extension) | Brings IfcOpenShell 0.9, drawings, clash and quantity tools into Blender |
| Python 3.12 environment | `<repo>\.venv` | Runs the MCP server, the job supervisor and the STEP reader |
| Results | `<repo>\runs\<job_id>\` | Each job's attempts, evidence and verified files (ignored by git) |

Nothing is installed globally by the repository itself.

## Step by step

### 1. Blender
**Other versions of Blender.** Nothing in the code insists on 5.2: `UNIFIED_3D_BLENDER` can point at any Blender. What it needs is the Bonsai extension with IfcOpenShell 0.9, and 5.2 LTS with Bonsai 0.9
is the only pair that has been tested. A newer Blender should work once Bonsai 0.9 installs on it; an older one with an older Bonsai probably won't, and Blender without Bonsai can't. `python -m unified_3d_modeling_engine env` prints
the versions it found. Blender always runs headless here (`-b`): no window opens, and Blender doesn't have to be running.

Download Blender **5.2 LTS** from <https://www.blender.org/download/> and install it with the defaults, or run
`winget install BlenderFoundation.Blender`. A portable copy works too: point `UNIFIED_3D_BLENDER` at its
`blender.exe`.

### 2. Bonsai
Open Blender → *Edit → Preferences → Get Extensions*. Allow online access if asked, search **Bonsai**, click
*Install*, and close Blender. The server enables Bonsai itself in each headless process; you don't need to keep it
enabled in your own Blender sessions.

### 3. Python environment
IfcOpenShell for STEP conversion is pinned below 0.9, which needs Python **3.12**.

With [uv](https://docs.astral.sh/uv/) (recommended):
```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```
With the Python launcher:
```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```
The download is about 400 MB (mostly the OpenCASCADE kernel); a clean install takes about a minute with uv.

### 4. Check
```powershell
.venv\Scripts\python.exe -m unified_3d_modeling_engine env
```
This starts Blender headless, enables Bonsai, and prints JSON. Look for:
- `"status": "PASS"`
- `host.blender` (5.2.x), `host.bonsai` (0.9.x), `host.ifcopenshell` (0.9.x)
- `step_sidecar` with `ifcopenshell` 0.8.x and `build123d`
- `drawings_renderer`: the path to Edge or Chrome

### 5. Connect a client
See the [README](../README.md#connecting-to-an-mcp-client) for Claude Code, Claude Desktop and other clients.

### 6. First job
```powershell
.venv\Scripts\python.exe -m unified_3d_modeling_engine run jobs\examples\demo-shell-r1.json
```
It ends with `"status": "verified"` and the paths of `demo-shell.ifc` and `preview.png` under
`runs\demo-shell-r1\verified\`. Running it again returns the cached result immediately.

## macOS and Linux

Written for, but **not yet run on a real one**: please report what you find. The steps are the same, with these differences:

| | macOS | Linux |
|---|---|---|
| Blender is looked for | on the `PATH`, then `/Applications/Blender.app/Contents/MacOS/Blender` | `blender` on the `PATH`, then `/usr/bin`, `/usr/local/bin`, `/snap/bin` |
| Browser is looked for | Chrome, Edge or Chromium in `/Applications` | `google-chrome`, `microsoft-edge` or `chromium` on the `PATH` |
| Python | `.venv/bin/python` instead of `.venv\Scripts\python.exe` | the same |

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m unified_3d_modeling_engine env
.venv/bin/python -m pytest -q tests/test_system.py tests/test_supervisor.py tests/test_render_browser.py
.venv/bin/python -m unified_3d_modeling_engine run jobs/examples/demo-shell-r1.json
```
Connect a client with the same command and `PYTHONPATH`, e.g. for Claude Code:
```sh
claude mcp add unified-3d-modeling-engine --scope user -e PYTHONPATH="$PWD" -- "$PWD/.venv/bin/python" -m unified_3d_modeling_engine.mcp_server
```
Set `UNIFIED_3D_BLENDER` when Blender 5.2 is unpacked somewhere else. Drawings are laid out for Arial: install it, or a font with the same
widths such as Liberation Sans, for text to sit where it was planned.

## Extra programs

Nothing here is needed for ordinary work. `python -m unified_3d_modeling_engine tools` lists the programs with their licence, size and address, and fetches nothing.
`tools install libredwg` fetches one (Windows), compares its size and SHA-256 with the ones in `tools.py`, and unpacks it into `tools/`.

| Program | For | Licence |
|---|---|---|
| LibreDWG | A referee for the DWG files, or a converter in place of the project's engine | GPL-3.0-or-later |
| CalculiX, Gmsh | Only to compare the project's own strength solver with, in `tests/engine/referee.py` | GPL-2.0-or-later, AGPL-3.0-or-later |

They run as programs of their own and aren't part of this project. On macOS and Linux take them from the package manager. The engine itself (strength of parts, DWG files) comes with the project for Windows; on other systems build it with `cargo build --release` in `engine/`.

## Configuration

All settings are environment variables, set in the shell or in the MCP client's `env` block.

| Variable | Default | Meaning |
|---|---|---|
| `UNIFIED_3D_BLENDER` | `C:\Program Files\Blender Foundation\Blender 5.2\blender.exe` (macOS and Linux: see above) | Blender executable |
| `UNIFIED_3D_BROWSER` | Edge, then Chrome, from the usual install folders | Browser used to render drawings to PNG/PDF |
| `UNIFIED_3D_DWG_CONVERTER` | None: the project's own engine writes DWG | ODA File Converter or LibreDWG's `dxf2dwg`, to use it instead |
| `UNIFIED_3D_TOOLS` | `tools` in the project folder | Where `tools install` puts extra programs, and where they are looked for before the PATH |
| `UNIFIED_3D_ENGINE` | The program in `engine/bin`, or one built in `engine/target/release` | The project's own engine: strength of parts, DWG files |
| `UNIFIED_3D_MODE` | `full` | `approve`: every job waits for your yes. `read_only`: the server checks jobs and reads models, and builds nothing. See below |
| `UNIFIED_3D_WARM` | `2` for the MCP server | Blender processes kept started in advance (`0` turns this off) |
| `UNIFIED_3D_WARM_IDLE` | `600` | Seconds before idle warm processes are closed |

Each warm Blender process uses about 415 MB of RAM while it waits.

### Deciding what gets built

Set `UNIFIED_3D_MODE` in the client's `env` block, then restart the client.

- `approve`: before a job is built you see what it is: its steps, the files it reads and where it writes. Clients that can put a question to you do so in their own window. With any other client the
  job waits, and you say yes in a terminal, in the project's folder: `python -m unified_3d_modeling_engine approve <job_id>`. A yes is for that very job and its input files; a changed one asks again.
- `read_only`: `check_job`, `job_status`, `query_ifc` and `query_dxf` work, `run_job` and `render_model` are refused.

This holds the server and its command line. It doesn't lock the folder: an agent that also has a terminal could start Blender or change files itself, and how a client asks you is up to the client
(some can be set to answer by themselves).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Blender not found at ...` | Set `UNIFIED_3D_BLENDER` to the full path of `blender.exe` |
| `Bonsai add-on could not be enabled` | Install Bonsai from *Get Extensions* (step 2); it must come from the official extensions platform. If it is installed, the computer probably ran out of memory: close something or run fewer jobs at once |
| Jobs fail with `No module named 'ifcopenshell'` (or `shapely`, `lxml`) | Another Blender failed while it loaded an add-on, and Blender then removed the packages that all its add-ons share. Close every Blender and start one: it puts them back from its own copies in about a minute |
| `uv venv` fails with *Missing expected target directory for Python minor version link* | Pass the interpreter's full path: `uv venv --python C:\...\python.exe .venv` (`uv python find 3.12` prints it) |
| `drawings_renderer: none` | Install Edge or Chrome, or set `UNIFIED_3D_BROWSER`. Only drawings need it |
| The client shows the server as failed | Run the client's command by hand in a terminal: it should wait silently for input (Ctrl+C to stop). An import error there means `PYTHONPATH` doesn't point at the repository |
| First job is slow (~15 s) | Normal: Blender and Bonsai start once; later jobs take ~3–10 s while the server runs |
| A job ends `blocked` with `not_started` | The PC would not start Blender, most often because too little memory is free. Close other programs and run the same job again |
| A job ends `blocked` | Blender crashed or timed out twice. The result names the stage; `runs\<job_id>\partial\attempt-N\worker.log` has the details |

## Uninstall

Remove the `unified-3d-modeling-engine` entry from your client (`claude mcp remove unified-3d-modeling-engine --scope user` for Claude Code),
then delete the repository folder. Bonsai can be removed from Blender's *Get Extensions* screen.
