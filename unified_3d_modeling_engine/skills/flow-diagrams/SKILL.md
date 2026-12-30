---
name: flow-diagrams
description: Draw process flow diagrams and block diagrams with numbered streams and a stream table, with the mass balance of every piece of equipment checked, and hold a 3D plant model against its flow diagram.
---

# Flow diagrams

A job with `"document_type": "flow_diagram"` draws a process flow diagram (`"kind": "process"`, equipment as symbols) or a block diagram (`"kind": "block"`, named boxes) on one sheet: the
streams have numbers in diamonds, and a table below gives their conditions and flows. No Blender runs; a job takes about ten seconds. It is the drawing before the P&ID: no valves, line numbers or instruments.
Example: `jobs/examples/demo-distillation-flow-r1.json`.

**The figures are the user's.** Take flows, temperatures and pressures from the user, a simulation or a balance they give you, and never make them up. What isn't known is left out and shows as a dash.

```json
{"schema_version": 1, "job_id": "water-heating-flow-r1", "document_type": "flow_diagram", "description": "Water heated with steam",
 "diagram": {"name": "Water heating", "kind": "process"},
 "equipment": [
  {"tag": "T-1", "kind": "tank", "name": "Water tank", "storage": true},
  {"tag": "P-1", "kind": "pump", "name": "Feed pump"},
  {"tag": "E-1", "kind": "exchanger", "name": "Heater"}],
 "streams": [
  {"number": "1", "name": "Cold water", "from": {"equipment": "T-1"}, "to": {"equipment": "P-1"}, "phase": "liquid", "temperature_c": 15, "pressure_barg": 0.1, "flow_kg_h": 4000},
  {"number": "2", "name": "Pumped water", "from": {"equipment": "P-1"}, "to": {"equipment": "E-1", "side": "tube"}, "phase": "liquid", "temperature_c": 15, "pressure_barg": 3, "flow_kg_h": 4000},
  {"number": "3", "name": "Hot water", "from": {"equipment": "E-1", "side": "tube"}, "to": {"sheet": "Washing"}, "phase": "liquid", "temperature_c": 60, "pressure_barg": 2.6, "flow_kg_h": 4000},
  {"number": "4", "name": "Steam", "utility": true, "from": {"sheet": "Boiler house"}, "to": {"equipment": "E-1", "side": "shell"}, "phase": "vapour", "temperature_c": 144, "pressure_barg": 3, "flow_kg_h": 355},
  {"number": "5", "name": "Condensate", "utility": true, "from": {"equipment": "E-1", "side": "shell"}, "to": {"sheet": "Boiler house"}, "phase": "liquid", "temperature_c": 144, "pressure_barg": 3, "flow_kg_h": 355}],
 "outputs": {"drawing": true}}
```

## Equipment
- `kind`: `vessel`, `column`, `drum` (lying), `tank`, `silo`, `pump`, `compressor`, `exchanger`, `filter`, or `box` for anything else. In a block diagram give only `tag`: the words in the box.
- `"storage": true`: it fills up or runs empty, so nothing has to add up there. `"reaction": true`: components change into each other, so only the total has to.
- A pump, compressor or exchanger takes three streams at most; an exchanger with `side` on all of its streams takes four.

## Streams
- In the direction of flow, in the order the process runs. `number`: up to three capitals or digits. `from` and `to` are `{"equipment": tag}` or `{"sheet": "where it comes from or goes to"}`.
- An exchanger with two flows needs `"side": "tube"` or `"shell"` on each; both sides have to add up on their own.
- Give `flow_kg_h`, or `components_kg_h` (`{"Ethanol": 850, "Water": 65}`), which adds up to the flow. kg/h only: work out moles and volumes yourself and say so.
- `"utility": true` (steam, cooling water, air) draws a thin line.
- Streams come in on the left and leave on the right. The only vapour that leaves a column, drum or vessel leaves at its top, the only liquid that leaves a column at its bottom. `"at": "top"` or `"bottom"`
  says so for any other one, one stream at each.

## Checks
- Before anything is drawn: what comes into each piece of equipment equals what leaves it, in total and per component, within `validation.balance_pct` (0.5 % by default). A job that doesn't add up is refused with
  both sums. **Don't change a figure to make it fit**: ask which one is wrong or which stream is missing.
- `not_balanced` in the warnings lists what couldn't be worked out because a flow isn't given. Tell the user.
- After it, a second program reads the finished sheet: every stream leads from and to the right symbols in the right direction, every number in the table is the job's, the balance holds with the *printed* numbers,
  and the picture, the DXF and `streams.csv` say the same.
- `"dwg": true` in `outputs` turns the DXF into DWG too, when the user has a converter installed.

## Against the 3D model
Name the diagram in the building's job, under `dependencies`, and ask for the check:

```json
"dependencies": {"flow": {"kind": "flow", "job": "demo-distillation-flow-r1"}},
"validation": {"flow_diagram": "flow"}
```

The `flow_diagram` check then wants the same equipment, of the same kinds, on both, and a line of the model for every stream, from its start to its end, each its own. Lines without a stream (drains, vents) are fine, and so are relief valves.
Copy the diagram from what the user has, not from the model. When they differ, ask which one is right. Example: `jobs/examples/demo-distillation-r2.json`. A block diagram can't be compared.

## Limits
One sheet per job, laid out for you: positions can't be set by hand, and a diagram too big for A0 is refused with advice to split it. No control loops, no heat balance, no moles or volumes. Nothing is calculated but the sums.
The symbols follow common practice and weren't compared with the text of ISO 10628.
