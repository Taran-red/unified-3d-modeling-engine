---
name: hydraulics-and-pneumatics
description: Draw the circuit diagram of cylinders and motors run by oil or compressed air (standard symbols, valve positions, pilot lines) with its parts list and what each axis can push, checked by operating the circuit as drawn.
---

# Hydraulics and pneumatics

A job with `"document_type": "fluid_power_diagram"` draws one hydraulic or pneumatic circuit on an A3 sheet: the supply, a directional valve for each cylinder or motor, throttles, check valves and limit switches, then a
list of components and a table of the force and speed of each axis. You say what each axis moves and how its valve behaves; the engine works out ports, lines and coils. No Blender runs; a job takes about ten seconds.
Examples: `jobs/examples/demo-press-hydraulics-r1.json` (oil), `jobs/examples/demo-pick-and-place-air-r1.json` (air).

**Sizes and pressures are the user's.** Ask for bores, strokes, pressures and loads that aren't known. If the user wants typical values to start with, say in your answer that they are typical. Oil under pressure and
raised loads can kill: a qualified person has to check a circuit before it is built. Say so.

```json
{"schema_version": 1, "job_id": "lift-table-r1", "document_type": "fluid_power_diagram", "description": "A lifting table with a clamp", "medium": "hydraulic",
 "circuit": {"tag": "HPU-2", "name": "Lifting table"},
 "supply": {"tank_l": 60, "pump_lpm": 12, "motor_kw": 3, "relief_bar": 140, "filter_um": 10},
 "axes": [
  {"name": "Table", "kind": "double", "bore_mm": 63, "rod_mm": 36, "stroke_mm": 500, "valve": "4/3", "centre": "float", "hold": true, "throttle": ["retract"], "switches": ["retracted", "extended"], "load_kn": {"extend": 30}},
  {"name": "Clamp", "kind": "single", "bore_mm": 32, "rod_mm": 18, "stroke_mm": 40, "valve": "3/2"}],
 "outputs": {"drawing": true}}
```

`"dwg": true` in `outputs` turns every sheet's DXF into DWG too, when the user has a converter installed.

## Supply
- `hydraulic`: `tank_l`, `pump_lpm` (a pump with a fixed flow), `motor_kw`, `relief_bar`, `filter_um` (in the return line); if there are any, `cooler` and `accumulator_l` (it gets a shut-off valve and a drain).
- `pneumatic`: `from`, `pressure_bar`, `set_bar` (the regulator), `filter_um`; `lubricator` if there is one. A shut-off valve that lets the air out of the circuit is always there.

## Axes, up to six
- `kind`: `double` (acting), `single` (pushed out by pressure, back by its spring), `motor` (turns both ways: for it `extend` means forward and `retract` back).
- `valve`: `3/2` for a single-acting cylinder; oil `4/2` or `4/3`; air `5/2` or `5/3`. Coil nM1 extends, nM2 retracts.
- A valve with two positions has a spring that brings it back; `"coils": 2` leaves it where the last coil put it, so a gripper keeps its grip when the power fails.
- A valve with three needs `centre`, what it joins at rest: `closed` (nothing), `float` (both sides emptied), `tandem` (pump to tank, axis shut in), `open` (everything to the tank). Tandem and open let the pump idle, and
  only a circuit with one axis can have them.
- `hold`: pilot-operated check valves keep a load up. Needs `centre: float`, or their pilot lines stay under pressure. A closed centre alone leaks: a load that hangs needs `hold`.
- `throttle`: the moves to slow. It throttles what flows out, which also holds back a pulling load.
- `load_kn`: give it when it is known; a job whose pressure can't move it is refused.

## Checks
- Before drawing: a valve that doesn't fit the medium or the cylinder, a load that is too heavy, a pump motor that is too small, a centre that takes the pressure from the other axes. `warnings` says when a throttle can raise
  a rod side above the relief valve's pressure, and when the pump never idles: pass both on to the user.
- After it, a second program reads the sheet by its lines and words alone. It knows each symbol by its shape, follows every line, then switches each coil on and looks at where pressure gets to and what empties into the tank:
  whether every axis moves both ways, is slowed when it should be, and holds or floats at rest. The lists are compared with the drawing, and forces and speeds are worked out again.

## Limits
- Forces and speeds are without friction and pressure loss; hoses, pipe sizes, cooler, accumulator and air use aren't calculated. No buckling check on rods.
- One pump with a fixed flow. No variable pumps, proportional or servo valves, pressure reducing, sequence or counterbalance valves, flow dividers, logic elements, vacuum, or axes that wait for one another: the electrical control
  isn't drawn, and coils and limit switches aren't tied to an electrical diagram.
- One circuit for each job on one A3 sheet, tags by the engine's own scheme (circuit number, letter, number). No safety function is rated.
- The symbols follow the common ISO 1219 style, and were drawn from public descriptions, not compared with the standard's text. Exhausts are drawn as open triangles; that they have silencers is said in the list.
