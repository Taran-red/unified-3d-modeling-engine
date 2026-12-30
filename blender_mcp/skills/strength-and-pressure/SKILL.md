---
name: strength-and-pressure
description: Work out steel columns, beams and braces under loads (stress, buckling, deflection, foundation loads) and the pressure lost in lines of pipe, and say clearly what an engineer still has to approve.
---

# Strength of steel frames and pressure drop in pipes

Both are first checks on the model a job builds. **Always tell the user that an engineer has to approve the result**, and what was left out. Loads, steel grade, flows and liquids are the user's: ask, never make them up.

## Strength

`strength` stands beside `features` in a building job, one entry per load case:

```json
"strength": [{"name": "Stores", "joints": "pinned", "yield_mpa": 355, "held_sideways": ["*joist*"], "max_deflection_ratio": 250,
              "loads": [{"on": ["PF-1 joist *"], "kn_m": [0, 0, -5]}, {"on": ["PF-1 column 1.1"], "kn": [2, 0, 0], "at_mm": 1500}]}]
```

- `on` takes names, `*` for any letters, or the name of a rack, platform or hall. Forces run along the model's x, y, z in kN and kN/m; down is negative z. A floor load in kN/m2 times the distance between joists gives kN/m.
- Members are fastened where one ends within 25 mm of another. `joints` says how: `rigid` or `pinned`. Ask. Braces are always hinged; `pinned` names more. Columns that stand on nothing are held at their feet (`feet`: `pinned`, `fixed`, `none`); `supports` adds walls and other rests.
- `held_sideways` names beams with a deck or slab fastened along their top. Any other I beam is judged as able to tip over between its joints, which often decides.
- `buckling_factor`: 1 for a braced frame; a frame that can sway needs 2 or more.
- A clad hall: `"members": ["Hall"]` and put the roof load on its rafters. Purlins and rails hang on cleats that aren't in the model, so they can't be worked out with it. Haunches are left out (the result names them); that ignores the stiffness they give.
- Bars side by side aren't fastened to each other.
- "isn't held firmly" means the frame could move or fall: pinned joints without braces do that.
- `strength.csv` has a line per member: forces, bending, stress, `Use` (1 = all of its strength), what governs, deflection. `support_loads.csv` has what the foundations carry, load factor included. The job fails when `Use` passes `max_use` (default 1) or a limit is passed; choose a bigger section, never a smaller load.

Counted: own weight, elastic bending both ways, axial force, shear, twist, buckling and tipping sideways on the most careful curve of EN 1993-1-1. **Not counted:** connections, plates and bolts, slabs, sway of the whole frame, thin walls that buckle locally, haunches, earthquakes, fatigue, fire, load combinations (give each as its own case). For steel only.

## Pressure drop

Give a pipe a `flow`, and every control valve on it its `kv`:

```json
"flow": {"m3_h": 45, "density_kg_m3": 998, "viscosity_mpa_s": 1.0, "max_drop_bar": 1.2, "max_velocity_m_s": 3}
```

- The liquid runs from the pipe's `from` end to its `to` end. A branch with a flow of its own takes from the line or adds to it; one without counts as closed, and the list says so.
- `pressure_drop.csv` has friction, fittings, valves, height and total per line. Losses in fittings and hand valves are usual textbook values, not a maker's. What is lost going in and out of equipment isn't counted. Liquids only: no gas, steam, slurry or networks that split and join again.

Examples: `jobs/examples/demo-platform-r2.json` (loads), `jobs/examples/demo-pipe-instruments-r2.json` (pressure drop, PCF, GLB).
