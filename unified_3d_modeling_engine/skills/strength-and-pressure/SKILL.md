---
name: strength-and-pressure
description: Whether a steel frame or a machine part holds its loads (stress, buckling, movement, support forces), and the pressure drop in pipes. What goes in the job, what is counted, what an engineer still has to approve.
---

# Strength of steel frames and machine parts, and pressure drop in pipes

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

Examples: `jobs/examples/demo-platform-r2.json` (loads), `jobs/examples/demo-pipe-instruments-r2.json` (pressure drop, weights, PCF, GLB).

## Strength of a machine part

`strength` stands beside `features` in a part job. The project's own solver works out stress and movement of the exact solid; nothing has to be installed. Example: `jobs/examples/demo-pump-bracket-r1.json`.

```json
"strength": {"material": {"e_mpa": 210000, "poisson": 0.3, "yield_mpa": 235},
  "held": [{"faces": {"hole": "Bolts"}}, {"faces": {"z": 0}, "how": "slide"}],
  "loads": [{"name": "Pump", "faces": {"hole": "Pin"}, "force_n": [400, 0, -1500]}, {"name": "Oil", "faces": {"circle_mm": 40}, "pressure_mpa": 12}],
  "own_weight": true, "safety": 1.5, "most_move_mm": 0.5}
```

- `faces`: `{"z": 0}` the flat faces at that height, `{"hole": "Pin"}` the walls of that hole feature (every place of it), `{"circle_mm": 40}` the round faces of that diameter. Counterbores and countersinks have faces of their own.
- `held`: `fixed` can't move, `slide` can move along its face. The part has to be held in every direction. `force_n` is the whole force, spread over the faces; `pressure_mpa` pushes on them.
- Loads, material and the safety needed come from the user or a cited standard. Never guess a load without saying so.
- The result has the highest stress (von Mises) and where it is, safety against yield, the largest movement and what each support gives: `strength.csv`, and `preview_strength.png` in colours (blue none, red the peak). It takes 20 to 90 seconds.
- `strength` fails when the safety is below `safety` (1.5 when left out) or it moves more than `most_move_mm`. It also fails when the highest stress is at a sharp inner edge, where stress has no limit: round the edge as it will really be made.
- `peaks_mpa` is the peak at each closer look; the last two agree when it has settled. If it never settles, the job fails and says where.
- `strength_answer` proves the result with sums of its own: the supports balance the loads, the stress over planes cut through the part carries what lies beyond them, movement fits stress by the material's law, and nothing pulls on a surface that nothing touches.
- `next_to_held_mpa` is the stress within `clear_mm` of a held face. It isn't judged, because a perfectly stiff support doesn't exist: if it is much higher than the peak, tell the user.
- **A first check: an engineer has to approve it.** Limits: the highest stress can be 10 % off; the material is linear and the movement small; one set of loads at a time, all acting together; a force is spread evenly over whole faces (a pin's hole is pushed all round, not only where the pin bears); `slide` also holds against lifting off; no contact, bolt preload, buckling, fatigue, heat, vibration or stress in welds; the stress right next to held faces is left out of the peak and only reported; at a sharp inner edge there is no result, so round it; along the edges of a loaded face the stress can be some 5 % off; only places that already show 70 % of the highest stress on the first grid are looked at closer (six at most), so a very small notch elsewhere can be missed; assemblies aren't worked out.
