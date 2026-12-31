---
name: electrical-diagrams
description: Draw the electrical diagrams of a motor control panel (single line, power and control circuits with standard symbols, wire numbers and references) with its wire, terminal, cable and parts lists, checked by operating the circuits as drawn.
---

# Electrical diagrams

A job with `"document_type": "electrical_diagram"` draws one motor control panel on A3 sheets: a single line diagram, the power circuits, the control circuits, and lists of wires, terminals, cables and parts.
You say what the panel feeds and with which ratings; the engine works out the contacts, wire numbers, terminals and cable cores. No Blender runs; a job takes about twenty seconds.
Example: `jobs/examples/demo-motor-panel-r1.json`.

**The ratings are the user's.** Take motor currents from the motor's plate, and breakers, contactors, overload relays and cable sizes from the user or their electrician. Never make them up. When something isn't known, ask;
if the user wants typical values to start with, say in your answer that they are typical and not calculated. A qualified electrician has to check a panel before it is built: say so.

```json
{"schema_version": 1, "job_id": "wash-panel-r1", "document_type": "electrical_diagram", "description": "A pump and a conveyor",
 "panel": {"tag": "MCC-2", "name": "Washing line"},
 "supply": {"from": "Main switchboard", "voltage_v": 400, "frequency_hz": 50, "main_switch_a": 40, "cable": {"cores": 4, "mm2": 10, "length_m": 45}},
 "control": {"source": "power_supply", "voltage_v": 24, "breaker_a": 4, "fuse_a": 6, "size": "120 W"},
 "feeders": [
  {"tag": "P-1", "name": "Wash pump", "kind": "direct", "power_kw": 5.5, "current_a": 11, "breaker_a": 16, "contactor_a": 12, "overload_a": [9, 13], "cable": {"cores": 4, "mm2": 2.5, "length_m": 20},
   "interlocks": [{"tag": "LS-1", "name": "Low level"}], "control_cable": {"cores": 3, "mm2": 1.5}, "lamps": ["running", "tripped"]},
  {"tag": "CV-1", "name": "Belt", "kind": "direct", "power_kw": 1.5, "current_a": 3.4, "breaker_a": 6, "contactor_a": 9, "overload_a": [2.5, 4], "cable": {"cores": 4, "mm2": 1.5, "length_m": 25},
   "interlocks": [{"feeder": "P-1", "when": "running"}]}],
 "outputs": {"drawing": true}}
```

`"dwg": true` in `outputs` turns every sheet's DXF into DWG too, when the user has a converter installed.

## Supply and control
- `supply`: three phases and a protective conductor; `"neutral": true` when the supply has one. Its cable's `cores` count the protective one.
- `control` is needed as soon as a feeder has a starter. `source`: `transformer` (from two phases), `power_supply` (DC), or `phase` (L1 and neutral as they come: needs the neutral, no `fuse_a`).
- An emergency stop button takes the control voltage off every starter. `"emergency_stop": false` leaves it out; only do that when the user says so.

## Feeders
- `kind`: `direct` (on line), `reversing`, `star_delta`, or `outgoing` (a cable behind a breaker, no starter; `"phase": "L2"` for one phase and neutral).
- A starter needs `power_kw`, `current_a`, `breaker_a`, `contactor_a` and `overload_a` (the relay's range). In a star-delta starter the contactors and the relay carry the current of one winding, the motor's divided by 1.73, and the
  motor's cable needs seven cores (`"cores": 4, "runs": 2`). `changeover_s`: seconds in star.
- `start`: left out, start and stop buttons, and the starter holds itself in. `{"tag": "PLC-DO1", "name": "Run command"}`: runs while that contact is closed.
- `"buttons": "field"`: the buttons stand by the motor and get terminals and cable cores.
- `interlocks`: a contact outside (`{"tag": "LS-1", "name": "Low level"}`, closed until it is actuated, so a broken wire stops the motor; `"contact": "no"` for the opposite), or another motor
  (`{"feeder": "P-1", "when": "running"}` or `"stopped"`).
- `control_cable`: for what stands outside the panel, two cores for each contact.
- `lamps`: `running`, `tripped`.

## Checks
- Before drawing: a current that can't belong to the motor's power, a breaker or contactor smaller than the current, a relay that can't be set to it, too few cores, and interlocks that wait for each other are refused.
  The warnings say when all motors together take more than the main switch carries.
- After it, a second program reads the sheets by their lines and words alone. It knows each symbol by its shape, follows every wire, and then operates the panel: presses each button, trips each relay, runs the timers, presses
  the emergency stop, and looks at which phases reach which motor and whether anything is ever short-circuited. Every wire on the drawing is on the list and the other way round, and so are terminals, cables and parts.
- Don't change a rating to get past a check: ask.

## Limits
- Nothing is calculated: no cable sizing, voltage drop, short-circuit currents or selectivity between breakers. The emergency stop is a plain contact, not a safety circuit with a safety relay and a performance level.
- No frequency drives, soft starters, two-speed or single-phase motors, PLC cards, measuring instruments, panel layouts or wiring in the field beyond the cables.
- One panel for each job, A3 only, tags and wire numbers by the engine's own scheme. The motors aren't compared with a 3D model's.
- The symbols follow the common IEC style, and were drawn from public descriptions, not compared with the standard's text.
