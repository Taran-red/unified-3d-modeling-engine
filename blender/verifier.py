"""Generic verifier: a fresh Blender process reopens the saved model and checks it. Writes evidence.json.

Always checked: schema validity, every named element present, (ifc_edit) every base element kept unless removed by the
job, Bonsai loads every product that has geometry, preview renders and is not blank.
From the job's `validation` block: expect_counts, expect_props, expect_bbox_mm, step_match, clash, clearance, pid, flow_diagram, ids.
From the job itself: door_swings (every door the job gave an operation_type), drawings (outputs.drawings).
columns, beams, stairs, ramps, railings, roofs, dormers, roof_windows, slab_openings and curved_walls (every one the job made, measured with elementcheck.py, framecheck.py
and railcheck.py). step_parts (every inserted STEP part against its solid). pipes (every run: its pieces, joints, ends, route and pipes.csv, measured with pipecheck.py).
Always reported: layout (floating, in the wrong storey, outside or far away). It only fails the job when the job's
validation asks it to; otherwise its findings are warnings.
"""
import json
import math
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (Measured, Resolver, brightness, cli, load_model, meetings, our_data, partly, planned, progress, quantities_si, render_preview, render_sheet, solids_only, touching,  # noqa: E402
                    tint, write_json)  # noqa: E402

START = time.time()
folder, job = cli()
native = json.loads((folder / "native.json").read_text(encoding="utf-8"))
v = job["validation"]
checks = {}
NOT_LOADED = {"IfcOpeningElement", "IfcVirtualElement", "IfcAnnotation", "IfcSpace", "IfcGrid"}


def check(name, fn):
    progress("verify", name)
    try:
        ok, detail = fn()
        checks[name] = {"ok": bool(ok), **detail}
    except Exception as exc:
        at = traceback.extract_tb(exc.__traceback__)[-1]
        checks[name] = {"ok": False, "error": f"{type(exc).__name__}: {exc} ({Path(at.filename).name}, line {at.lineno})"}


import numpy as np  # noqa: E402
import ifcopenshell  # noqa: E402
import ifcopenshell.geom  # noqa: E402
import ifcopenshell.util.element as ue  # noqa: E402
import ifcopenshell.util.selector as sel  # noqa: E402
import ifcopenshell.validate  # noqa: E402

model_path = folder / job["outputs"]["model"]
ifc = ifcopenshell.open(str(model_path))
aliases = {}
for k, guid in native.get("aliases", {}).items():
    if guid:
        try:
            aliases[k] = ifc.by_guid(guid)
        except RuntimeError:
            pass
res = Resolver(ifc, job["parameters"], aliases)


# Measuring, not drawing: the default 0.5 rad mesh undercuts small curved parts (a D114 pipe measured 113.2 mm).
shape_mm = Measured(0.05, 0.0001)
fine = Measured(0.2, 0.0005)  # small round parts, of which there are many: the scene's own mesh is too coarse to measure


def schema_issues(f):
    lg = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, lg)
    return lg.statements


def issue_key(s):
    """Identity of a validation issue that survives a re-save: message + attribute + the entity's GlobalId (or class)."""
    inst = s.get("instance")
    who = getattr(inst, "GlobalId", None) if hasattr(inst, "is_a") else None
    if who is None:
        who = inst.is_a() if hasattr(inst, "is_a") else str(inst)
    return s.get("message"), str(s.get("attribute")), who


def c_schema():
    """New models must be clean. An edited model may carry issues its base already had (files from other tools
    often do): only issues the job introduced fail the check; the inherited ones are reported as base_issues."""
    from collections import Counter
    after = schema_issues(ifc)
    if job["document_type"] != "ifc_edit":
        return not after, {"issues": [str(s)[:300] for s in after[:8]], "issue_count": len(after)}
    before = schema_issues(ifcopenshell.open(str(folder / "inputs" / f"{job['features'][0]['dependency']}.ifc")))
    new_keys = Counter(map(issue_key, after)) - Counter(map(issue_key, before))
    new, left = [], dict(new_keys)
    for s in after:
        k = issue_key(s)
        if left.get(k, 0) > 0:
            left[k] -= 1
            new.append(s)
    return not new, {"issues": [str(s)[:300] for s in new[:8]], "issue_count": len(new),
                     "base_issue_count": len(before), "base_issues": [str(s)[:200] for s in before[:3]]}


def c_aliases():
    missing = [k for k, guid in native.get("aliases", {}).items() if guid and k not in aliases]
    return not missing, {"missing": missing}


def c_base_preserved():
    base = ifcopenshell.open(str(folder / "inputs" / f"{job['features'][0]['dependency']}.ifc"))
    before = {e.GlobalId for e in base.by_type("IfcRoot")}
    after = {e.GlobalId for e in ifc.by_type("IfcRoot")}
    gone = before - after
    # Removing a product also removes its own relationships/psets; only products count against allow_removed.
    gone_products = {g for g in gone if base.by_guid(g).is_a("IfcProduct")}
    gone_products -= set(native.get("taken_out", []))  # by remove_wall: c_taken_out says whether they had to go
    unexpected = sorted(gone_products - set(native.get("removed", [])))
    allowed = v.get("allow_removed", 0)
    return not unexpected and len(gone_products) <= allowed, {
        "base_products": sum(1 for e in base.by_type("IfcProduct")), "removed_products": len(gone_products),
        "allowed": allowed, "unexpected_missing": unexpected[:10]}


moved_ids = set()  # what a move_wall changed, as measured


def c_moves():
    """Moved walls: every corner of the opened model where it should be now (movecheck.py), changes.csv measured again, nothing
    running into a changed element that didn't before. What stood against a moved wall and stayed is a warning."""
    import movecheck as mc
    import partcheck
    import sizecheck
    base = ifcopenshell.open(str(folder / "inputs" / f"{job['features'][0]['dependency']}.ifc"))
    old, new, removed = mc.measure(base), mc.measure(ifc), set(native.get("removed", []))
    old = {g: m for g, m in old.items() if g not in removed and not (g not in new and m["host"] in removed)}
    steps, leave, roof, last = [], set(), set(), max(i for i, f in enumerate(job["features"]) if f["op"] == "move_wall")
    for i, f in enumerate(job["features"]):
        if f["op"] == "move_wall":
            steps.append({"walls": [res.element(w).GlobalId for w in f["walls"]], "storeys": f.get("storeys"),
                          "take": [g for e in f.get("take", []) for g in with_parts(base.by_guid(res.element(e).GlobalId)) if g in old]})
            if "size" in f:
                size = f["size"]
                steps[-1]["size"] = {"mm": float(res.value(size["clear_mm"])), **{k: res.element(size[k]).GlobalId for k in ("room", "wall") if k in size}}
            else:
                steps[-1]["by"] = [float(res.value(c)) for c in f["by_mm"]]
            if "part" in f:
                steps[-1]["part"] = {"room": res.element(f["part"]["room"]).GlobalId} if "room" in f["part"] else \
                    {k: float(res.value(f["part"][k + "_mm"])) for k in ("from", "to")}
            if f.get("roof", {}).get("shape") == "gable":
                steps[-1]["roof"] = {"shape": "gable", **native.get("bay_roof", {"slabs": [], "gable": None})}
                roof = {g for g in (*steps[-1]["roof"]["slabs"], steps[-1]["roof"]["gable"]) if g in new}
            elif "roof" in f:
                steps[-1]["roof"] = {**{k.split("_")[0]: float(res.value(f["roof"].get(k, 0))) for k in ("pitch_deg", "thickness_mm", "overhang_mm")},
                                     **native.get("bay_roof", {"slab": None, "cheeks": []})}
                roof = {g for g in (steps[-1]["roof"]["slab"], *steps[-1]["roof"]["cheeks"]) if g in new}
        elif i > last and f["op"] in ("place", "api"):
            leave |= {e.GlobalId for e in named_in(f) if hasattr(e, "GlobalId")}
    fresh = [g for g in native.get("new_walls", []) if g in new]
    found = mc.compare(old, new, steps, leave, fresh)
    problems = found["problems"] + mc.list_problems(mc.read_csv(folder / "changes.csv"), old, new, leave, [*fresh, *roof])
    changed = {*found["changed"], *fresh, *roof}
    took = {g for s in steps for g in s["take"]}
    moved_ids.update(ifc.by_guid(g).id() for g in changed - took if ifc.by_guid(g).is_a("IfcElement"))
    every = {**new, **old}
    was, now = meetings(base, changed, every), meetings(ifc, changed, every)
    name = lambda g: every[g]["name"]  # noqa: E731
    problems += [f"{name(a)} now runs into {name(b)}" for a, b in sorted(now["into"] - was["into"] - was["cross"])
                 if ({a, b} & roof or partcheck.newly_into((a, b), old, found["fresh"])) and mc.depth(new[a], new[b]) > mc.NEAR]
    went = {w for s in steps for w in s["walls"]} | set(found["along"]) | took
    held = {x for p in now["near"] for g, x in (p, p[::-1]) if g in found["fresh"]}  # stands against what is left of the wall, or an end wall
    left = sorted({(o, g) for a, b in was["near"] - now["near"] for g, o in ((a, b), (b, a)) if g in went and o not in changed and not (o in held and g not in took)})
    warnings = [f"{name(o)} stood against {name(g)}, which moved; it stayed where it was" for o, g in left]
    warnings += sizecheck.gaps(new, steps)
    for g in changed:
        problems += stale_quantities(ifc.by_guid(g), new[g])
    warnings += [f"{n} has quantities from another program that are from before the change" for n in native.get("old_quantities", [])]
    return not problems, {**({"sizes": found["sizes"]} if found["sizes"] else {}), **({"roofs": found["roofs"]} if found["roofs"] else {}), "moved_along": [name(g) for g in found["along"]], "changed": len(changed), **({"new_walls": len(fresh)} if fresh else {}), "changes": native.get("changes", [])[:40],
                          "problems": problems[:15], "found": len(problems), **({"warnings": warnings[:15]} if warnings else {})}


def c_new_storey():
    """The storey add_storey made, measured against the model as it was opened (storeycheck.py): height, copies, roof, list of changes,
    and nothing running into anything it didn't run into before."""
    import movecheck as mc
    import storeycheck as sc
    base = ifcopenshell.open(str(folder / "inputs" / f"{job['features'][0]['dependency']}.ifc"))
    made, removed = native["new_storey"], set(native.get("removed", []))
    old, new = sc.read(base), sc.read(ifc)
    old["shapes"] = {g: m for g, m in old["shapes"].items() if g not in removed and not (g not in new["shapes"] and m["host"] in removed)}
    after = job["features"][next(i for i, f in enumerate(job["features"]) if f["op"] == "add_storey") + 1:]
    free = {g for f in after if f["op"] in ("place", "api", "remove") for e in named_in(f) if hasattr(e, "GlobalId") and e.is_a("IfcElement") for g in with_parts(e)}
    free |= {g for g in new["shapes"] if after and g not in old["shapes"] and g not in made["pairs"].values()}
    free |= removed & set(made["pairs"].values())
    found = sc.compare(old, new, {"storey": made["storey"], "copies": made["pairs"], "left": [x["guid"] for x in made["left_out"]], "free": free})
    twins = {o: n for o, n in found.get("twins", {}).items() if new["shapes"][n]["kind"] != "opening"}
    problems = found["problems"] + (sc.unlike(ifc, twins) if not any(f["op"] in ("pset", "api") for f in after) else [])
    problems += mc.list_problems(mc.read_csv(folder / "changes.csv"), old["shapes"], new["shapes"], free, [n for n in twins.values() if n not in free])
    changed = {*twins.values(), *found["raised"]}
    moved_ids.update(ifc.by_guid(g).id() for g in changed if ifc.by_guid(g).is_a("IfcElement"))
    every = {**new["shapes"], **old["shapes"]}
    hits = sc.new_collisions((lambda m: m["into"] | m["cross"])(meetings(base, set(old["shapes"]), every)), meetings(ifc, changed, every)["into"], old, new, made["pairs"])
    stays, warnings = {x["guid"] for x in made["left_out"]}, list(found["warnings"])
    for a, b in hits:
        line = f"{every[a]['name']} now runs into {every[b]['name']}"
        (warnings if {every[a]["whole"], every[b]["whole"]} & stays or {a, b} & free else problems).append(line)
    name = new["levels"].get(made["storey"], {"name": "?", "z": 0})
    return not problems, {"storey": name["name"], "level_mm": round(name["z"]), "above_the_one_below_mm": round(found["by"]), "copied": found["copied"],
                          "raised": len([g for g in found["raised"] if every[g]["kind"] != "opening"]),
                          "not_copied": [f"{x['name']} ({x['class']}): {x['why']}" for x in made["left_out"]][:20], "changes": native.get("changes", []),
                          "problems": problems[:15], "found": len(problems), **({"warnings": warnings[:15]} if warnings else {})}


def c_taken_out():
    """Walls taken out with remove_wall, against the model as it was opened (takeoutcheck.py): what went with them, the room that is left, and
    that nothing else changed. What stood on or against a wall is a warning."""
    import movecheck as mc
    import takeoutcheck as tc
    base = ifcopenshell.open(str(folder / "inputs" / f"{job['features'][0]['dependency']}.ifc"))
    at = next(i for i, f in enumerate(job["features"]) if f["op"] == "remove_wall")
    f, after = job["features"][at], job["features"][at + 1:]
    in_base = Resolver(base, job["parameters"], {})
    walls = [in_base.element(w).GlobalId for w in f["walls"]]
    old, new = tc.read(base), tc.read(ifc)
    free = {g for x in after if x["op"] in ("place", "api") for e in named_in(x) if hasattr(e, "GlobalId") and e.is_a("IfcElement") for g in with_parts(e)}
    free |= set(native.get("removed", [])) | ({g for g in {*new["shapes"], *new["in"]} if g not in old["shapes"] and g not in old["in"]} if after else set())
    found = tc.compare(old, new, walls, mc.read_csv(folder / "changes.csv"), free)
    problems, warnings = found["problems"], found["warnings"]
    for g in found["kept"]:
        room = ifc.by_guid(g)
        problems += stale_quantities(room, new["shapes"][g])
        if "name" in f and f["name"] not in (room.Name, room.LongName):
            problems.append(f"the joined room is called {room.LongName or room.Name}, not {f['name']}")
    if "keep" in f and in_base.element(f["keep"]).GlobalId not in found["kept"]:
        problems.append("the room to keep is gone")
    warnings += [f"{n} has quantities from another program that are from before the change" for n in native.get("old_quantities", [])]
    return not problems, {"rooms": found["rooms"], "taken_out": found["gone"], "changes": native.get("changes", [])[:40],
                          "problems": problems[:15], "found": len(problems), **({"warnings": warnings[:20]} if warnings else {})}


def c_split_room():
    """The wall split_room put in and the two rooms it made, against the model as it was opened (splitcheck.py): from wall to wall, the size asked
    for, both rooms together what the old one was, the list of changes, and that nothing else changed."""
    import movecheck as mc
    import splitcheck as sc
    base = ifcopenshell.open(str(folder / "inputs" / f"{job['features'][0]['dependency']}.ifc"))
    at = next(i for i, f in enumerate(job["features"]) if f["op"] == "split_room")
    f, after, made = job["features"][at], job["features"][at + 1:], native["split_room"]
    in_base = Resolver(base, job["parameters"], {})
    old, new = sc.read(base), sc.read(ifc)
    free = {g for x in after if x["op"] in ("place", "api") for e in named_in(x) if hasattr(e, "GlobalId") and e.is_a("IfcElement") for g in with_parts(e)}
    free |= set(native.get("removed", [])) | ({g for g in {*new["shapes"], *new["in"]} if g not in old["shapes"] and g not in old["in"]} if after else set())
    free -= {made["wall"], made["room"]}
    size = in_base.value(f["size_mm"]) if "size_mm" in f else None
    found = sc.compare(old, new, {"room": in_base.element(f["room"]).GlobalId, "from": in_base.element(f["from"]).GlobalId, "wall": made["wall"], "new": made["room"], "size": size},
                       mc.read_csv(folder / "changes.csv"), free)
    problems, warnings = found["problems"], found["warnings"]
    if made["wall"] in new["shapes"] and made["room"] in new["shapes"]:
        wall, second = ifc.by_guid(made["wall"]), ifc.by_guid(made["room"])
        thick = sc.Wall(new["shapes"][made["wall"]]).thick
        want = in_base.value(f["thickness_mm"]) if "thickness_mm" in f else None
        if "like" in f:
            like = in_base.element(f["like"])
            want = sc.Wall(old["shapes"][like.GlobalId]).thick
            kinds = [getattr(ue.get_type(x), "GlobalId", None) for x in (like, wall)]
            if kinds[0] != kinds[1]:
                problems.append(f"{wall.Name} isn't of the same type as {like.Name}")
        if want is not None and abs(thick - want) > 1:
            problems.append(f"{wall.Name} is {thick:.0f} mm thick, not {want:.0f}")
        if wall.Name != f["name"]:
            problems.append(f"the new wall is called {wall.Name}, not {f['name']}")
        if f["new_room"] not in (second.Name, second.LongName):
            problems.append(f"the new room is called {second.LongName or second.Name}, not {f['new_room']}")
        if [s.Name for s in ifc.by_type("IfcSpace")].count(second.Name) > 1:
            problems.append(f"two rooms are called {second.Name}")
        for e in (wall, second, ifc.by_guid(made["kept"])):
            problems += stale_quantities(e, new["shapes"][e.GlobalId])
    warnings += [f"{n} has quantities from another program that are from before the change" for n in native.get("old_quantities", [])]
    return not problems, {"rooms": found["rooms"], "changes": native.get("changes", [])[:40],
                          "problems": problems[:15], "found": len(problems), **({"warnings": warnings[:20]} if warnings else {})}


def c_openings():
    """Doors, windows and holes changed with change_opening, against the model as it was opened (changeopeningcheck.py): place, size, hole right
    through the wall, nothing in it, stored sizes and quantities, the list of changes, and that nothing else changed."""
    import changeopeningcheck as cc
    import gatecheck as gc
    import movecheck as mc
    base = ifcopenshell.open(str(folder / "inputs" / f"{job['features'][0]['dependency']}.ifc"))
    in_base, asked = Resolver(base, job["parameters"], {}), [f for f in job["features"] if f["op"] == "change_opening"]
    after = job["features"][max(i for i, f in enumerate(job["features"]) if f["op"] == "change_opening") + 1:]
    old, new, steps = cc.read(base), cc.read(ifc), []
    for f in asked:
        e = in_base.element(f["element"])
        val = lambda k: in_base.value(f[k]) if k in f else None  # noqa: B023, E731
        steps.append({"opening": old["hole"].get(e.GlobalId, e.GlobalId), "by": [in_base.value(c) for c in f.get("by_mm", (0, 0))], "width": val("width_mm"),
                      "height": val("height_mm"), "sill": val("sill_mm"), "keep": f.get("keep", "middle")})
    free = {g for x in after if x["op"] in ("place", "api") for e in named_in(x) if hasattr(e, "GlobalId") and e.is_a("IfcElement") for g in with_parts(e)}
    free |= set(native.get("removed", [])) | ({g for g in new["shapes"] if g not in old["shapes"]} if after else set())
    found = cc.compare(old, new, steps, mc.read_csv(folder / "changes.csv"), free)
    problems, warnings = found["problems"], found["warnings"]
    holes = {s["opening"] for s in steps} | {o for m in native["changed_openings"] for o in [m["opening"]]}
    fills = {e for e, o in old["hole"].items() if o in holes} | {g for m in native["changed_openings"] for g in m["fills"]}
    changed = fills & new["shapes"].keys() & old["shapes"].keys()
    moved_ids.update(ifc.by_guid(g).id() for g in changed)
    was = (lambda m: m["into"] | m["cross"])(meetings(base, changed, old["shapes"]))
    for a, b in sorted(meetings(ifc, changed, new["shapes"])["into"] - was):
        line = f"{new['shapes'][a]['name']} now runs into {new['shapes'][b]['name']}"
        (warnings if {a, b} & free else problems).append(line)
    for g in sorted(changed):
        says, called = new["says"][g]["size"], new["shapes"][g]["name"]
        if g not in free and ifc.by_guid(g).is_a("IfcDoor"):
            problems += [f"{called}: {p}" for p in gc.changed(base.by_guid(g), ifc.by_guid(g))]
        for name, sizes in quantities_si(ifc, ifc.by_guid(g)).items():
            if name in ("Qto_WindowBaseQuantities", "Qto_DoorBaseQuantities"):
                problems += [f"{called}: its stored {k} is {sizes[k][0] * 1000:.0f}, but it is {s:.0f} mm" for k, s in zip(("Width", "Height"), says)
                             if s is not None and k in sizes and abs(sizes[k][0] * 1000 - s) > 2]
    warnings += [f"{n} has quantities from another program that are from before the change" for n in native.get("old_quantities", [])]
    warnings += [f"{n} was left out: that symbol can't be drawn at the new size" for n in native.get("lost_symbols", [])]
    return not problems, {"changed": found["changed"], "changes": native.get("changes", [])[:40],
                          "problems": problems[:15], "found": len(problems), **({"warnings": warnings[:20]} if warnings else {})}


def c_doors_and_windows():
    """Every door and window in a wall stands in its hole: moving one with `place` leaves the hole behind, and it looks right in no drawing."""
    import changeopeningcheck as cc
    bad = cc.out_of_place(ifc)
    if bad and job["document_type"] == "ifc_edit":
        base = ifcopenshell.open(str(folder / "inputs" / f"{job['features'][0]['dependency']}.ifc"))
        was = cc.out_of_place(base)
        bad = {g: x for g, x in bad.items() if g not in was}
    return not bad, {"in_their_holes": len(ifc.by_type("IfcRelFillsElement")) - len(bad), "problems": sorted(bad.values())[:15],
                     **({"hint": "move or resize a door or window with change_opening: it takes the hole along"} if bad else {})}


def with_parts(e):
    """GlobalIds of an element and of everything it is made of."""
    out, todo = [], [e]
    while todo:
        x = todo.pop()
        out.append(x.GlobalId)
        todo += [y for rel in (*getattr(x, "IsDecomposedBy", ()), *getattr(x, "IsNestedBy", ())) for y in rel.RelatedObjects]
    return out


def named_in(value):
    """The elements a job's feature refers to."""
    if isinstance(value, (str, dict)):
        try:
            return [res.element(value)]
        except ValueError:
            pass
    inside = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return [e for x in inside for e in named_in(x)]


def stale_quantities(el, m):
    """Stored sizes of a changed element that are still from before."""
    from movecheck import long_side, top_area
    q = {k: s for k, s in quantities_si(ifc, el).items() if k.startswith("Qto_")}
    out, straight = [], ("Qto_WallBaseQuantities", "Qto_BeamBaseQuantities")
    long = (long_side(m) or 0) / 1000 if any(name in q for name in straight) else 0
    for name, sizes in q.items():
        want = {"Qto_WallBaseQuantities": {"Length": long}, "Qto_BeamBaseQuantities": {"Length": long}, "Qto_SlabBaseQuantities": {"GrossArea": top_area(m)},
                "Qto_SpaceBaseQuantities": {"GrossFloorArea": top_area(m), "NetFloorArea": top_area(m)}}.get(name, {})
        if name in straight and not long:  # curved
            continue
        out += [f"{el.Name}: its stored {k} is {sizes[k][0]:.3f}, measured {w:.3f}" for k, w in want.items() if k in sizes and abs(sizes[k][0] - w) > 0.005 * w]
    return out


def c_counts():
    got = {cls: len(ifc.by_type(cls)) for cls in v["expect_counts"]}
    bad = {c: {"got": got[c], "want": n} for c, n in v["expect_counts"].items() if got[c] != n}
    return not bad, {"mismatch": bad} if bad else {"got": got}


def c_props():
    bad = []
    for item in v["expect_props"]:
        el = res.element(item["element"])
        got = ue.get_pset(el, item["pset"], item["prop"])
        if got != item["value"]:
            bad.append({"element": str(item["element"]), "pset": item["pset"], "prop": item["prop"], "got": got, "want": item["value"]})
    return not bad, {"mismatch": bad}


def c_bbox():
    rows, ok = [], True
    for item in v["expect_bbox_mm"]:
        el = res.element(item["element"])
        solids = [el] if el.Representation else ue.get_parts(el)  # a stair, roof or assembly: all its parts
        verts = np.vstack([shape_mm(p)[0] for p in solids if p.Representation])
        size = (verts.max(0) - verts.min(0)).tolist()
        want, tol = item["size"], item.get("tol", 0.5)
        a, b = (sorted(size), sorted(want)) if item.get("any_orientation", True) else (size, want)
        good = max(abs(x - y) for x, y in zip(a, b)) <= tol
        row = {"element": str(item["element"]), "ok": good, "got_mm": [round(x, 2) for x in size], "want_mm": want}
        if "min_mm" in item:
            want_min = [float(x) for x in res.value(item["min_mm"])]
            got_min = verts.min(0).tolist()
            at = max(abs(x - y) for x, y in zip(got_min, want_min)) <= tol
            good &= at
            row.update(ok=good, got_min_mm=[round(x, 2) for x in got_min], want_min_mm=want_min)
        ok &= good
        rows.append(row)
    return ok, {"rows": rows}


def against_step(el, solid, item, openings=True):
    """One inserted STEP part against its solid as the CAD kernel measured it: faces, volume, size and place in the STEP file's axes."""
    source = our_data(el, "Source")
    faceted = source.get("Geometry") == "faceted"
    surf = {}
    for fc in (x for x in ifc.traverse(el.Representation) if x.is_a("IfcAdvancedFace")):
        k = {"IfcPlane": "PLANE", "IfcCylindricalSurface": "CYLINDER", "IfcConicalSurface": "CONE",
             "IfcSphericalSurface": "SPHERE", "IfcToroidalSurface": "TORUS"}.get(fc.FaceSurface.is_a(), "BSPLINE" if "BSpline" in fc.FaceSurface.is_a() else fc.FaceSurface.is_a())
        surf[k] = surf.get(k, 0) + 1
    want_faces = {("BSPLINE" if "BSPLINE" in k or "BEZIER" in k else k): n for k, n in solid["face_types"].items()}
    verts, tri = shape_mm(el, world=False, openings=openings)
    vol = abs(np.einsum("ij,ij->i", verts[tri[:, 0]], np.cross(verts[tri[:, 1]], verts[tri[:, 2]])).sum() / 6)
    rel = abs(vol - solid["volume_mm3"]) / solid["volume_mm3"]
    size = (verts.max(0) - verts.min(0)).tolist()
    bb_err = max(abs(x - y) for x, y in zip(sorted(size), sorted(solid["bbox_mm"])))
    off = max(abs(x - y) for x, y in zip(verts.min(0).tolist(), solid["min_mm"]))  # its place in the STEP file's own axes
    # A faceted solid (IFC2X3 target, or a surface 0.8 can't write exactly) has no exact faces to compare.
    good = (faceted or surf == want_faces) and rel <= item.get("volume_rel_tol", 0.01) and max(bb_err, off) <= item.get("bbox_tol_mm", 0.5)
    return good, {"ok": good, "geometry": "faceted" if faceted else "exact",
                  "part": source.get("SourcePart"), "exact_faces": surf, "want_faces": want_faces,
                  "volume_mm3": round(vol, 1), "want_volume_mm3": round(solid["volume_mm3"], 1), "volume_rel_err": round(float(rel), 5),
                  "bbox_mm": [round(x, 2) for x in size], "want_bbox_mm": solid["bbox_mm"], "out_of_place_mm": round(off, 2)}


def solids_of(dependency):
    return json.loads((folder / "inputs" / f"{dependency}.facts.json").read_text(encoding="utf-8"))["solids"]


def c_step_match():
    rows, ok = [], True
    for item in v["step_match"]:
        top = res.element(item["element"])
        solids = solids_of(item["dependency"])
        # An IfcElementAssembly from insert_assembly: check every part against its own solid.
        targets = [top] if our_data(top, "Source") else (ue.get_parts(top) or [top])
        for el in targets:
            source = our_data(el, "Source")
            good, row = against_step(el, solids[item["solid"] if "solid" in item and len(targets) == 1 else source.get("Solid", 0)], item)
            ok &= good
            rows.append({"element": str(item["element"]) if len(targets) == 1 else el.Name, **row})
    return ok, {"rows": rows}


def c_step_parts():
    """Every STEP part the job inserted, asked for or not: all there, true to its solid, and an assembly's parts still standing together."""
    want = []
    for f in job["features"]:
        if f["op"] == "insert_step":
            want.append((f["dependency"], f.get("solid", 0)))
        elif f["op"] == "insert_assembly":
            want += [(f["dependency"], i) for i in f.get("solids", range(len(solids_of(f["dependency"]))))]
    made, problems, measured = native.get("step_parts", []), [], 0
    if [(m["dependency"], m["solid"]) for m in made] != want:
        problems.append(f"the job inserts {len(want)} STEP part(s), the worker recorded {len(made)} (or other ones)")
    may_go = any(f["op"] == "remove" for f in job["features"])
    may_move = any(f["op"] in ("place", "api") for f in job["features"])  # a job may take an assembly apart on purpose
    for m in made:
        try:
            el = ifc.by_guid(m["guid"])
        except RuntimeError:
            if not may_go:
                problems.append(f"solid {m['solid']} of {m['dependency']} is missing from the model")
            continue
        good, row = against_step(el, solids_of(m["dependency"])[m["solid"]], {}, openings=False)  # a hole cut on purpose is no fault
        measured += 1
        if not good:
            problems.append(f"{el.Name} isn't true to its STEP part: {row['out_of_place_mm']:g} mm out of place, volume {row['volume_rel_err']:.2%} off, "
                            f"size {row['bbox_mm']} for {[round(x, 2) for x in row['want_bbox_mm']]}")
            flagged.add(el.id())
        whole = ue.get_aggregate(el)
        apart = np.abs(placement_mm(el) - placement_mm(whole)).max() if whole and not may_move else 0
        if apart > 0.01:
            problems.append(f"{el.Name} stands {apart:.1f} mm from its place in {whole.Name}")
            flagged.add(el.id())
    return not problems, {"parts": measured, "problems": problems[:12], "found": len(problems)}


def write_bcf(issues):
    """clashes.bcf (BCF 2.1, as ifcclash writes it): one topic per clashing pair, with a viewpoint looking at the
    clash and both elements selected, for Bonsai, Solibri, BIMcollab and other BCF tools."""
    import numpy as np
    from bcf.v2.bcfxml import BcfXml
    bcf = BcfXml.create_new(f"unified-3d-modeling-engine {job['job_id']}")
    for c in issues:
        (ga, ca, na), (gb, cb, nb) = c["a"], c["b"]
        title = f"Clash: {ca}/{na or ga} and {cb}/{nb or gb}"
        description = (f"{c['type']} clash, depth {c['depth_mm']} mm, from the check {c['set']!r} of job "
                       f"{job['job_id']} (model {job['outputs']['model']}).")
        topic = bcf.add_topic(title, description, "unified-3d-modeling-engine")
        topic.add_viewpoint_from_point_and_guids(np.array(c["at"]), ga, gb)
    bcf.save(str(folder / "clashes.bcf"))
    return {"file": "clashes.bcf", "topics": len(issues)}


def c_clash():
    # Same approach as ifcclash 0.9: triangle-BVH tree fed by a geometry iterator.
    import multiprocessing
    rows, ok, issues = [], True, []
    for item in v["clash"]:
        a, b = list(sel.filter_elements(ifc, item["a"])), list(sel.filter_elements(ifc, item["b"]))
        if not a or not b:
            rows.append({"a": item["a"], "b": item["b"], "ok": False, "error": f"selector matched a={len(a)} b={len(b)} elements"})
            ok = False
            continue
        if all(e.id() in scene()["mesh"] for e in (*a, *b)):
            tree = scene()["tree"]  # the whole model, meshed once
        else:  # a selector that reaches openings, spaces...: a tree of just these
            tree = ifcopenshell.geom.tree(backend="opencascade.trianglebvh")
            it = ifcopenshell.geom.iterator(solids_only(ifcopenshell.geom.settings(), ifc), ifc, multiprocessing.cpu_count(), include=list({*a, *b}))
            if it.initialize():
                while True:
                    tree.add_element(it.get())
                    if not it.next():
                        break
        hits = tree.clash_intersection_many(a, b, tolerance=item.get("tolerance_mm", 1) / 1000.0, check_all=True)
        pairs, seen = [], set()
        for h in hits:
            ga, gb = h.a.get_argument(0), h.b.get_argument(0)
            if ga != gb and (ga, gb) not in seen and (gb, ga) not in seen:
                seen.add((ga, gb))
                pairs.append({"a": h.a.get_argument(2) or ga, "b": h.b.get_argument(2) or gb,
                              "type": ifcopenshell.geom.tree.get_clash_type(h.clash_type),
                              "depth_mm": round(h.distance * 1000, 1)})
                issues.append({"set": f"{item['a']} x {item['b']}", "a": (ga, h.a.is_a(), h.a.get_argument(2)),
                               "b": (gb, h.b.is_a(), h.b.get_argument(2)), "type": pairs[-1]["type"],
                               "depth_mm": pairs[-1]["depth_mm"], "at": [(x + y) / 2 for x, y in zip(h.p1, h.p2)]})
        good = len(pairs) <= item.get("max", 0)
        ok &= good
        rows.append({"a": item["a"], "b": item["b"], "ok": good, "clashes": len(pairs), "max": item.get("max", 0), "pairs": pairs[:10]})
    detail = {"rows": rows}
    if issues:
        detail["bcf"] = write_bcf(issues)
    return ok, detail


def c_quantities():
    rows, ok = [], True
    for item in v["expect_quantities"]:
        el = res.element(item["element"])
        got = quantities_si(ifc, el).get(item["qto"], {}).get(item["quantity"])
        tol = item.get("rel_tol", 0.005)
        good = got is not None and abs(got[0] - item["value"]) <= tol * max(abs(item["value"]), 1e-9)
        ok &= good
        rows.append({"element": str(item["element"]), "ok": good, "qto": item["qto"], "quantity": item["quantity"],
                     "got": None if got is None else round(got[0], 6), "unit": None if got is None else got[1], "want": item["value"]})
    return ok, {"rows": rows}


def c_quantities_csv():
    """quantities.csv must list every element the worker quantified and agree with the saved model."""
    import csv
    with open(folder / "quantities.csv", newline="", encoding="utf-8") as fh:
        table = list(csv.DictReader(fh))
    mismatched, elements = [], set()
    for r in table:
        elements.add(r["GlobalId"])
        got = quantities_si(ifc, ifc.by_guid(r["GlobalId"])).get(r["QuantitySet"], {}).get(r["Quantity"])
        if got is None or abs(got[0] - float(r["Value"])) > 1e-5 * max(abs(got[0]), 1.0):
            mismatched.append(f"{r['Name']} {r['QuantitySet']}.{r['Quantity']}")
    want = native.get("quantities", {}).get("elements", 0)
    return table and not mismatched and len(elements) == want, {
        "rows": len(table), "elements": len(elements), "worker_elements": want, "mismatched": mismatched[:10]}


def source_solid(el, files):
    """The STEP solid an element still is, going by its source, its shape and that nothing is cut out of it, or None. files: {sha256: dependency}."""
    said = our_data(el, "Source")
    dependency, n = files.get(said.get("SourceSha256")), said.get("Solid")
    solids = solids_of(dependency) if dependency else []
    if not isinstance(n, int) or not 0 <= n < len(solids) or getattr(el, "HasOpenings", None):
        return None
    return solids[n] if against_step(el, solids[n], {})[0] else None


def c_step_export():
    """The exported STEP file, read back by OpenCASCADE in the sidecar: one part per exported element (matched by the GlobalId in its
    name), each with the IFC element's volume, size and place as measured here; one that came from a STEP file of the job is that very solid."""
    import re
    import uuid
    import ifcopenshell.guid
    import stepexportcheck
    exported = native.get("step_export") or {}
    path, wrong = folder / "step_readback.json", folder / "step_error.json"
    notes = {"writing_error": json.loads(wrong.read_text(encoding="utf-8"))["error"]} if wrong.is_file() else {}
    if not path.is_file():
        return False, {"error": "no step_readback.json: the STEP file could not be read back", **notes}
    back = json.loads(path.read_text(encoding="utf-8"))
    by_guid = {}
    for p in back["parts"]:
        m = re.match(r"product-([0-9a-f-]{36})-body", p["label"] or "")
        if m:
            by_guid.setdefault(ifcopenshell.guid.compress(uuid.UUID(m.group(1)).hex), []).append(p)
    files = {json.loads((folder / "inputs" / f"{n}.facts.json").read_text(encoding="utf-8"))["source_sha256"]: n
             for n, d in job.get("dependencies", {}).items() if d["kind"] == "step"}
    rows, missing, worst, own = [], [], 0.0, 0
    for guid in exported.get("guids", []):
        parts = by_guid.get(guid)
        el = ifc.by_guid(guid)
        if not parts:
            missing.append(el.Name or guid)
            continue
        source = source_solid(el, files)
        row = stepexportcheck.compare(parts, *shape_mm(el), source)
        own += source is not None
        worst = max(worst, row["volume_rel_err"])
        rows.append({"element": el.Name, "ok": not row["problems"], "exact_source": source is not None, **row})
    ok = bool(rows) and not missing and all(r["ok"] for r in rows) and len(back["parts"]) == sum(len(v) for v in by_guid.values())
    return ok, {"file": back["file"], "bytes": back["bytes"], "unit": exported.get("unit"), "parts": len(back["parts"]), "elements": len(rows),
                "from_source": own, "missing": missing[:10], "max_volume_rel_err": round(worst, 5), **notes,
                "rows": [r for r in rows if not r["ok"]][:10] or rows[:5]}


def c_glb():
    """The GLB file, read from its bytes: every solid element of the finished model with its name, size and place, and nothing else."""
    import meshcheck
    meshes = scene()["mesh"]
    wanted = {e.GlobalId: (e.Name or e.is_a(), *meshes[e.id()]) for e in scene()["elements"]}
    problems, said = meshcheck.glb((folder / job["outputs"]["model"]).with_suffix(".glb"), wanted)
    return not problems and bool(wanted), {"problems": problems[:12], "found": len(problems), **said}


def c_strength():
    """strength.csv and support_loads.csv: that the forces balance the job's loads everywhere and the movements follow from them and fit together,
    on bars measured from their solids; and that no member is over its limits."""
    import strengthcheck
    problems, said = strengthcheck.check(ifc, folder, job["strength"], native["strength"], shape_mm)  # exact shapes: the coarse ones of scene() make a pipe 2 % weaker
    return not problems, {"problems": problems[:12], "found": len(problems), "most_used": said}


def c_pressure_drop():
    """pressure_drop.csv: every line with a flow, worked out again from the lengths, bores, corners and heights of its solids; and none over its limits."""
    import pressurecheck
    asked = [{"name": f["name"], "flow": f["flow"], "valves": {v["name"]: v.get("kv") for v in f.get("valves", [])}} for f in job["features"] if f["op"] == "pipe" and f.get("flow")]
    problems, said = pressurecheck.check(ifc, folder / "pressure_drop.csv", asked, lambda e: scene()["mesh"].get(e.id()) or shape_mm(e))
    return not problems, {"problems": problems[:12], "found": len(problems), "bar": said}


def c_weights():
    """weights.csv: every line, piece of equipment and structure weighed again, empty and full, with its centre of gravity."""
    import weightcheck
    asked = job["outputs"]["weights"]
    problems, left, said = weightcheck.check(ifc, folder / "weights.csv", asked if isinstance(asked, dict) else {}, lambda e: scene()["mesh"].get(e.id()) or shape_mm(e))
    return not problems, {"problems": problems[:12], "found": len(problems), **said, **({"warnings": left} if left else {})}


def c_pcf():
    """The PCF files, read from their text: every piece of the job's lines as what it is, with its ends, corners and bores where the solids have them."""
    import pcfcheck
    problems, said = pcfcheck.check(ifc, folder, lambda e: scene()["mesh"].get(e.id()) or shape_mm(e), {f["name"] for f in job["features"] if f["op"] == "pipe"})
    return not problems and said["lines"] > 0, {"problems": problems[:12], "found": len(problems), **said}


DRAWN_IN_PLAN = ("IfcWall", "IfcColumn")  # cut by every floor plan when they span the storey
FITTED = ("IfcWall", "IfcColumn", "IfcSlab", "IfcBeam", "IfcMember", "IfcPlate")  # prismatic: drawn box = model box
DRAW_TOL = 0.2  # mm of paper
SWING_TOL = 2 * DRAW_TOL  # mm of paper: the swing is placed through the fitted plan offset, so allow a little more


def placement_mm(el):
    """Element's world placement as a 4x4 matrix with its translation in mm."""
    import ifcopenshell.util.placement as up
    import ifcopenshell.util.unit as uu
    m = np.array(up.get_local_placement(el.ObjectPlacement), dtype=float)
    m[:3, 3] *= uu.calculate_unit_scale(ifc) * 1000.0
    return m


def swing_jobs():
    """(opening feature, its fill) for every door the job gave an operation_type, in job order."""
    return [(f, f["fill"]) for f in job["features"]
            if f.get("op") == "opening" and (f.get("fill") or {}).get("operation_type")]


def curve_in(wall):
    """Where a curved wall's centre is along its own Y axis (mm; its line starts at its origin along +X), None for a
    straight one."""
    import ifcopenshell.util.unit as uu
    unit_mm = uu.calculate_unit_scale(ifc) * 1000
    centres = {tuple(round(float(c) * unit_mm, 2) for c in e.Position.Location.Coordinates[:2])
               for r in (wall.Representation.Representations if wall.Representation else ()) if r.RepresentationIdentifier == "Body"
               for e in ifc.traverse(r) if e.is_a("IfcCircle")}
    return centres.pop()[1] if len(centres) == 1 and abs(next(iter(centres))[0]) < 0.1 else None


def c_door_swings():
    """Each door the job asked to swing, read from the model on its own: typed with that operation type, as wide as
    its opening, opening towards the asked side of its wall, hinged on the jamb that the operation type and side
    give (measured along the wall from its start)."""
    want, got = swing_jobs(), native.get("door_swings", [])
    problems, rows = [], []
    if len(want) != len(got):
        problems.append(f"the job has {len(want)} swing door(s), the worker recorded {len(got)}")
    for (f, fill), rec in zip(want, got):
        name = fill.get("name", f["name"])
        try:
            el = ifc.by_guid(rec["guid"])
        except RuntimeError:
            problems.append(f"door {name!r} is not in the model")
            continue
        row = {"door": name}
        if el.Name != name or not el.is_a("IfcDoor"):
            problems.append(f"{rec['guid']} is {el.is_a()}/{el.Name}, expected IfcDoor/{name}")
        ty = ue.get_type(el)
        row["type_operation"] = getattr(ty, "OperationType", None)
        if row["type_operation"] != fill["operation_type"]:
            problems.append(f"door {name!r}: its type's OperationType is {row['type_operation']}, the job asked for "
                            f"{fill['operation_type']}")
        local = shape_mm(el, world=False)[0]
        lo, hi = local.min(0), local.max(0)
        width = float(res.value(f["width_mm"]))
        row["width_mm"] = round(float(hi[0] - lo[0]), 1)
        if abs(row["width_mm"] - width) > 1:
            problems.append(f"door {name!r} is {row['width_mm']:.0f} mm wide, its opening {width:.0f} mm")
        voids = [r.RelatingOpeningElement for r in el.FillsVoids]
        hosts = [r.RelatingBuildingElement for o in voids for r in o.VoidsElements]
        if len(hosts) != 1:
            problems.append(f"door {name!r} fills {len(hosts)} wall(s), expected 1")
            rows.append(row)
            continue
        dm, hm = placement_mm(el), placement_mm(hosts[0])
        along = float(res.value(f["offset_mm"]))
        wall_x, wall_at = hm[:3, 0] / np.linalg.norm(hm[:3, 0]), hm[:3, 3]
        bend = curve_in(hosts[0])
        if bend is not None:  # a curved wall: along it at the middle of the door
            way, radius = np.sign(bend), abs(bend)
            turn = way * (along + width / 2) / radius
            wall_at = (hm @ [radius * np.sin(abs(turn)), way * radius * (1 - np.cos(turn)), 0, 1])[:3]
            wall_x = hm[:3, :3] @ [np.cos(turn), np.sin(turn), 0]
            wall_at = wall_at - wall_x * (along + width / 2)
        wall_left = np.cross([0.0, 0.0, 1.0], wall_x)
        open_dir = dm[:3, 1] / np.linalg.norm(dm[:3, 1])
        side = "left" if open_dir @ wall_left > 0.99 else "right" if open_dir @ wall_left < -0.99 else "neither"
        row["opens_to"] = side
        if side != fill.get("opens_to", "left"):
            problems.append(f"door {name!r} opens to the wall's {side} side, the job asked for {fill.get('opens_to', 'left')}")
        left = fill["operation_type"] == "SINGLE_SWING_LEFT"
        hinge_local = np.array([lo[0] if left else hi[0], 0.0, 0.0, 1.0])
        hinge_along = float((dm @ hinge_local)[:3] @ wall_x - wall_at @ wall_x)
        far = (not left) != (fill.get("opens_to", "left") == "right")  # hinge on the jamb farther from the wall's start
        expect = along + width if far else along
        row["hinge_along_wall_mm"] = round(hinge_along, 1)
        if abs(hinge_along - expect) > 1:
            problems.append(f"door {name!r}: hinge {hinge_along:.0f} mm along its wall, expected {expect:.0f} mm")
        rows.append(row)
    return not problems and bool(want), {"doors": rows, "problems": problems[:12]}


def sheet_dimensions(root, kind, storey, pieces, extents, place, solid, gray, px, scale, holes_cut=(), lines=()):
    """A sheet's dimension lines and level marks, each number read back: true to its line, both ends at a real edge of what
    the view shows, the overall sizes there, every door and window in an outside wall there, every room's clear size, storeys at their heights, nothing
    written over anything else, no line lost beside another, and visible on the rendered sheet. lines: what the view draws (paper); pieces: {wall or column: its cut's ends, mm along u and w};
    holes_cut: [(name, its wall, the same)] for a plan's openings; extents: (lowest, highest) shown; place: (u, w) mm -> paper."""
    import drawcheck as dc
    found, problems, rooms = dc.dims(root), [], None
    walls = {g: e for g, e in pieces.items() if ifc.by_guid(g).is_a("IfcWall")}
    solidly = walls or pieces
    corners = np.array([place(p) for e in solidly.values() for p in e]) if solidly else np.zeros((0, 2))
    edges, angled = {}, [d for d in found if d["angled"]]
    square, radii = [d for d in found if not d["angled"]], dc.radii(root)
    ways = dc.directions(square)
    levels = [(st.Name or "Storey", float(placement_mm(st)[2, 3])) for st in ifc.by_type("IfcBuildingStorey")]
    if kind == "plan":
        for way in ways:
            edges[way] = dc.places(way, [corners], [[place(p) for p in e] for _, _, e in holes_cut])
            if not walls:  # a grid of columns is dimensioned to its middles
                edges[way] += [float((np.array([place(p) for p in e]) @ np.array(way)).min() + (np.array([place(p) for p in e]) @ np.array(way)).max()) / 2
                               for e in pieces.values()]
            longest = max((d["mm"] or 0 for d in square if abs((d["b"] - d["a"]) @ np.array(way)) > 0.99 * np.linalg.norm(d["b"] - d["a"])), default=0)
            whole = float(np.ptp(corners @ np.array(way))) * scale
            if abs(longest - whole) > 1.5:
                problems.append(f"no overall dimension of {whole:.0f} (the longest is {longest:.0f})")
        if len(ways) != 2 and len(corners):
            problems.append(f"dimensioned in {len(ways)} directions, expected 2")
        missing = []
        for el, (lo, hi, way) in outside_openings(ifc.by_guid(storey), walls, ways, place, solid):
            ends = sorted((lo, hi))
            if not any(np.abs(np.array(sorted((float(d["a"] @ way), float(d["b"] @ way)))) - ends).max() * scale <= 1.5 for d in found
                       if abs((d["b"] - d["a"]) @ way) > 0.99 * np.linalg.norm(d["b"] - d["a"])):
                missing.append(el.Name or el.GlobalId)
        if missing:
            problems.append(f"no dimension for {', '.join(missing[:6])}")
        if walls and len(ways) == 2 and abs(np.array(ways[0]) @ np.array(ways[1])) < 1e-6:
            on = lambda e: np.array([place(p) for p in e]).reshape(-1, 2, 2)  # noqa: E731
            rooms, wrong = dc.room_problems(square, [on(e) for e in walls.values()], [on(e) for _, _, e in holes_cut], ways, scale, dc.room_labels(root))
            order = list(walls)
            problems += wrong + dc.angled_problems(angled, found, [on(e) for e in walls.values()], [(n, order.index(g), on(e)) for n, g, e in holes_cut],
                                                   ways, scale, dc.room_labels(root) + [r["box"] for r in radii])
            problems += dc.radius_problems(radii, [on(e) for e in walls.values()], dc.curved_walls_measured(found, [on(e) for e in walls.values()], scale),
                                           scale, dc.room_labels(root) + [d["box"] for d in found])
        elif angled:
            problems.append("dimensions beside slanting or curved walls can't be checked without two directions square to each other")
    else:
        up = lambda z: float(place((0, z))[1])  # noqa: E731
        tops = {round(float(solid(w)[0][:, 2].max()), 1) for w in ifc.by_type("IfcWall") if solid(w)[0] is not None}
        flat = [float(place((x, 0))[0]) for x in extents[2]] if extents[2] is not None else list(corners[:, 0])
        for way in ways:
            edges[way] = [y * way[1] for y in (*(up(z) for _, z in levels), up(extents[0]), up(extents[1]), *(up(z) for z in tops))] \
                if abs(way[1]) > 0.99 else [x * way[0] for x in flat]
        for what, axis, whole in (("height", 1, extents[1] - extents[0]), ("width", 0, np.ptp(flat) * scale if len(flat) else 0)):
            if whole and not any(d["mm"] is not None and abs(d["mm"] - whole) <= 1.5 and abs((d["b"] - d["a"])[axis]) > 1e-6 for d in found):
                problems.append(f"no overall {what} of {whole:.0f}")
        marks = dc.level_marks(root)
        for name, metres, y in marks:
            if not any(n.startswith(name.rstrip("…")) and abs(z / 1000 - metres) < 0.0006 and abs(up(z) - y) < 0.05 for n, z in levels):
                problems.append(f"the level mark {metres:+.3f} {name} fits no storey")
        if not marks and any(extents[0] <= z <= extents[1] for _, z in levels):
            problems.append("no level marks")
    problems += dc.dim_problems(found, scale, edges) + dc.hidden_dims(found, lines)
    if gray is not None and found:
        faint = [d for d in found if np.linalg.norm(d["b"] - d["a"]) > 1.5 and dc.path_ink(gray, px, d["line"]) < 0.8]
        faint += [r for r in radii if dc.line_ink(gray, px, r["tip"], r["tail"]) < 0.8]
        if faint:
            problems.append(f"{len(faint)} dimension line(s) are in the file but not visible on the rendered sheet")
    return len(found), rooms, problems


def outside_openings(storey, walls, ways, place, solid):
    """Doors and windows that a plan cuts, in straight walls along one of its directions and with nothing between them and
    the open air on one side: (element, (start, end along the wall on the paper, that direction))."""
    pieces = {g: np.array([place(p) for p in e]).reshape(-1, 2, 2) for g, e in walls.items()}
    holes, gaps = [], []  # gaps: every opening the plan cuts, which is still part of its wall when something is behind it
    for g, cutting in pieces.items():
        host = ifc.by_guid(g)
        run = placement_mm(host)[:3, 0]
        for rel in host.HasOpenings:
            hole = solid(rel.RelatedOpeningElement)[0]
            if hole is None or not (hole[:, 2].min() < plan_height[storey.GlobalId] < hole[:, 2].max()):
                continue
            spots = np.array([place(p[:2]) for p in hole])
            gaps.append((rel.RelatedOpeningElement, np.stack([spots, np.roll(spots, -1, axis=0)], 1)))
            for fill in rel.RelatedOpeningElement.HasFillings:
                el = fill.RelatedBuildingElement
                if el is None or curve_in(host) is not None:
                    continue
                along = np.array(place(run[:2])) - np.array(place((0, 0)))
                along /= np.linalg.norm(along)
                way = next((np.array(o) for o in ways if abs(np.array(o) @ along) > 0.99999), None)
                if way is None:
                    continue
                holes.append((el, rel.RelatedOpeningElement, way, np.array([-way[1], way[0]]), spots, cutting))
    out = []
    for el, own, way, across, spots, cutting in holes:
        lo, hi = float((spots @ way).min()), float((spots @ way).max())
        mine = cutting.reshape(-1, 2) @ across
        for side, face in ((1, mine.max()), (-1, mine.min())):
            clear = True
            for k in (0.1, 0.5, 0.9):
                at = lo + (hi - lo) * k
                for shape in [*pieces.values(), *(s for o, s in gaps if o != own)]:
                    a, b = shape[:, 0] @ way, shape[:, 1] @ way
                    beyond = side * (np.maximum(side * (shape[:, 0] @ across), side * (shape[:, 1] @ across)) * side - face) > 0.05
                    if np.any(beyond & (np.minimum(a, b) < at) & (np.maximum(a, b) > at)):
                        clear = False
            if clear:
                out.append((el, (lo, hi, way)))
                break
    return out


plan_height = {}  # storey GlobalId -> the height its plan cuts at, mm


def c_drawings():
    """The drawing SVGs read back on their own: views present; each cut element where its geometry says, at the
    stated scale and not mirrored; elevations the model's size; room areas as printed; PNG sheet and PDF rendered."""
    import re
    from xml.dom import minidom
    import drawings as dr
    import drawcheck as dc
    import ifcopenshell.util.placement as up
    import ifcopenshell.util.unit as uu
    spec = job["outputs"]["drawings"]
    wanted = spec.get("views", list(dr.VIEW_KINDS)) if isinstance(spec, dict) else list(dr.VIEW_KINDS)
    info = native.get("drawings") or {}
    scale = info.get("scale") or (spec.get("scale", 100) if isinstance(spec, dict) else 100)
    views = info.get("views", [])
    problems, rows = [], []
    options = spec if isinstance(spec, dict) else {}
    if options.get("scale", scale) != scale:
        problems.append(f"drawn at 1:{scale}, the job asked for 1:{options['scale']}")
    paper, paper_asked = info.get("paper"), options.get("paper", "auto")
    if paper_asked not in ("auto", paper):
        problems.append(f"drawn on {paper}, the job asked for {paper_asked}")
    unit_mm = uu.calculate_unit_scale(ifc) * 1000.0
    solids_ = {}

    def solid(el):
        if el.id() not in solids_:
            try:
                solids_[el.id()] = shape_mm(el)
            except Exception:
                solids_[el.id()] = (None, None)
        return solids_[el.id()]

    def shape(el):
        return solid(el)[0]

    def axes(group):
        m = np.array(json.loads(group.getAttribute("ifc:plane")))
        return m[:3, 0], m[:3, 1]

    drawn = [p for p in ifc.by_type("IfcProduct") if p.Representation and p.is_a() not in {*NOT_LOADED, "IfcSpatialZone", "IfcExternalSpatialElement"}]
    sheet, layout = folder / "drawings.png", folder / "sheet_layout.json"
    gray, boxes, inks = None, {}, {}
    if sheet.is_file() and layout.is_file():
        gray, boxes, inks = dc.stack(json.loads(layout.read_text(encoding="utf-8")), lambda name: brightness(folder / name))
    north = dc.model_north(ifc)  # read here from the model, not from what the drawings recorded
    swings = {}  # door GlobalId -> operation type, for the doors the job asked to swing
    for (f, fill), rec in zip(swing_jobs(), native.get("door_swings", [])):
        swings[rec["guid"]] = fill["operation_type"]
    # expected views
    if "plans" in wanted:
        storeys = [st for st in ifc.by_type("IfcBuildingStorey")
                   if any(e.Representation for e in ue.get_decomposition(st) if e.is_a("IfcElement"))]
        have = {x["storey"] for x in views if x["kind"] == "plan"}
        problems += [f"no plan for storey {st.Name!r}" for st in storeys if st.GlobalId not in have]
    if "elevations" in wanted:
        names = [x["name"] for x in views if x["kind"] == "elevation"]
        expected = [dc.compass_name(d, north)[0] + " elevation" for d in ((0, 1), (1, 0), (0, -1), (-1, 0))]
        problems += [f"no {n}" for n in expected if n not in names]
        if len(names) != len(set(names)):
            problems.append(f"elevations share a name: {sorted(names)}")
    if "sections" in wanted and not any(x["kind"] == "section" for x in views):
        problems.append("no section")

    project, pages_mm = ifc.by_type("IfcProject")[0], []

    def titled(root, view, sheet_no, scaled=True, on=None):
        said = {"project": getattr(project, "LongName", None) or project.Name, **options.get("title_block", {}),
                "sheet": f"{sheet_no} of {len(views)}", **({"scale": f"1:{scale}"} if scaled else {})}
        wrong = dc.sheet_problems(root, on or (None if paper == "fit" else paper)) + dc.title_problems(root, {k: x for k, x in said.items() if x})
        names = [t.firstChild.data for t in root.getElementsByTagName("text") if t.getAttribute("class") == "t1" and t.firstChild]
        if names != [view["name"]]:
            wrong.append(f"titled {names}, recorded as {view['name']!r}")
        if not options.get("title_block", {}).get("date") and not re.fullmatch(r"\d{4}-\d\d-\d\d", dc.title_fields(root).get("date", "")):
            wrong.append("the title block has no date")
        pages_mm.append(dc.sheet_mm(root))
        return [f"{view['name']}: {p_}" for p_ in wrong]

    def pixel(root, file):
        """A paper point of a sheet -> its pixel on the rendered picture, or None."""
        if gray is None or file not in boxes:
            return None
        vx, vy, vw, _ = (float(t) for t in root.getAttribute("viewBox").split())
        left, top, wide, _ = boxes[file]
        return lambda q: (left + (q[0] - vx) * wide / vw, top + (q[1] - vy) * wide / vw)

    sheets.update(pixel=pixel, gray=gray, views=[], plans=[], schedules=[], isometrics=[], diagrams=[], lists=[], line_lists=[], foundations=[], scale=scale, expected=options.get("schedule", "plans" in wanted))
    for sheet_no, view in enumerate(views, 1):
        doc = minidom.parse(str(folder / view["file"]))
        if view["kind"] == "schedule":  # a table: c_schedule compares it with the model
            problems += titled(doc.documentElement, view, sheet_no, scaled=False)
            sheets["schedules"].append(doc.documentElement)
            rows.append({"view": view["name"], "file": view["file"]})
            continue
        if view["kind"] == "list":  # a table: c_line_lists compares it with lines.csv and valves.csv
            problems += titled(doc.documentElement, view, sheet_no, scaled=False)
            sheets["line_lists"].append(doc.documentElement)
            rows.append({"view": view["name"], "file": view["file"]})
            continue
        if view["kind"] == "equipment":  # a table: c_equipment_names compares it with the model
            problems += titled(doc.documentElement, view, sheet_no, scaled=False)
            sheets["lists"].append(doc.documentElement)
            rows.append({"view": view["name"], "file": view["file"]})
            continue
        if view["kind"] == "foundation":  # c_foundation_plan compares it with the footings' solids
            problems += titled(doc.documentElement, view, sheet_no)
            wrong_way, arrows = dc.north_arrows(doc.documentElement, np.array([1.0, 0, 0]), np.array([0, 1.0, 0]), north)
            problems += [f"{view['name']}: {p_}" for p_ in wrong_way]
            sheets["foundations"].append({"root": doc.documentElement, "px": pixel(doc.documentElement, view["file"]), "no_mark": view.get("no_mark", []), "name": view["name"]})
            rows.append({"view": view["name"], "file": view["file"], **({"north_arrow": arrows} if arrows else {})})
            continue
        if view["kind"] == "pid":  # not to scale: c_pid compares it with the lines
            problems += titled(doc.documentElement, view, sheet_no, scaled=False, on=view.get("paper"))
            sheets["diagrams"].append({"name": view["name"], "root": doc.documentElement, "px": pixel(doc.documentElement, view["file"])})
            rows.append({"view": view["name"], "file": view["file"], "paper": view.get("paper")})
            continue
        if view["kind"] == "isometric":  # not to scale: c_isometrics compares it with its line
            named = view.get("paper")
            problems += titled(doc.documentElement, view, sheet_no, scaled=False, on=named)
            if paper_asked in ("A4", "A3", "A2", "A1", "A0") and int(named[1]) > int(paper_asked[1]):
                problems.append(f"{view['name']} is on {named}, smaller than the {paper_asked} the job asked for")
            sheets["isometrics"].append({"name": view["name"], "line": view["line"], "root": doc.documentElement, "px": pixel(doc.documentElement, view["file"])})
            rows.append({"view": view["name"], "file": view["file"], "paper": named})
            continue
        tops = [g for g in doc.documentElement.childNodes if g.nodeType == 1 and g.tagName == "g"
                and g.getAttribute("class") in ("IfcBuildingStorey", "section")]
        if len(tops) != 1:
            problems.append(f"{view['file']} holds {len(tops)} views, expected 1")
            continue
        group = tops[0]
        problems += titled(doc.documentElement, view, sheet_no)
        if view["kind"] == "plan" and group.getAttribute("ifc:guid") != view["storey"]:
            problems.append(f"{view['file']}: drawn for storey {group.getAttribute('ifc:guid')}, recorded {view['storey']}")
        u, w = axes(group)
        plane = np.array(json.loads(group.getAttribute("ifc:plane")))
        row = {"view": view["name"], "file": view["file"]}
        if view["kind"] == "plan" and plane[2, 3] * 1000 <= placement_mm(ifc.by_guid(view["storey"]))[2, 3] + 1:
            problems.append(f"{view['name']}: cut {plane[2, 3]:.2f} m up, not above its own floor: it shows another one")
        if view["kind"] == "section":
            walls = [solid(e)[0] for e in ifc.by_type("IfcWall") if e.Representation and solid(e)[0] is not None and len(solid(e)[0])]
            if walls and not dc.through(plane, np.min([v.min(0) for v in walls], 0), np.max([v.max(0) for v in walls], 0)):
                problems.append(f"{view['name']}: it is cut beside the building, not through it")
        a, b, pieces = None, None, {}
        if view["kind"] == "plan":
            plan_height[view["storey"]] = plane[2, 3] * 1000
        if view["kind"] in ("plan", "section"):
            fits = []
            for g in group.getElementsByTagName("g"):
                guid = g.getAttribute("ifc:guid")
                if not guid or not g.getAttribute("class").startswith(FITTED):
                    continue
                el = ifc.by_guid(guid)
                paths = [p.getAttribute("d") for p in g.getElementsByTagName("path")]
                pts = [q for d in paths for q in dc.path_vertices(d)]
                verts, faces = solid(el)
                part = dc.cut(verts, faces, plane[:3, 3] * 1000, plane[:3, 2], u, w) if pts and verts is not None else None
                if part is None:  # drawn, but this view's plane doesn't cut it
                    continue
                (u0, w0), (u1, w1) = part["lo"] / scale, part["hi"] / scale  # paper mm, before the view's offset
                if el.is_a("IfcWall") or el.is_a("IfcColumn"):
                    pieces[guid] = part["ends"]
                pts = np.array(pts)
                fits.append((el, pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max(), u0, u1, w0, w1))
                want, got = part["area"] / scale ** 2, dc.drawn_area(paths)
                if abs(got - want) > max(0.02 * want, 0.5):  # mm2 of paper
                    problems.append(f"{view['name']}: {el.is_a()}/{el.Name} is drawn with the wrong outline ({got:.1f} mm² of "
                                    f"paper, its cut is {want:.1f})")
            def cut_here(el):
                return solid(el)[0] is not None and dc.cut(*solid(el), plane[:3, 3] * 1000, plane[:3, 2], u, w) is not None
            if not fits and not any(cut_here(e) for c in FITTED for e in ifc.by_type(c)):
                # it runs between everything, as in a grid of columns or above a roof: compare what lies beyond it instead
                hidden = tuple(planned(ifc))
                beyond = [m for e in (*ifc.by_type("IfcElement"), *ifc.by_type("IfcSite")) if not e.is_a("IfcFeatureElement") and not any(e.is_a(c) for c in hidden)
                          for m in [solid(e)] if m[0] is not None and len(m[0])]
                flat = dc.reach(beyond, plane[:3, 3] * 1000, plane[:3, 2], u, w)
                shown = np.array([q for p_ in group.getElementsByTagName("path") for q in dc.path_vertices(p_.getAttribute("d"))])
                if flat is None or not len(shown):
                    problems.append(f"{view['name']}: nothing to check")
                else:
                    err = float(np.abs(np.ptp(shown, axis=0) * scale - (flat[1] - flat[0])).max())
                    row.update(checked=0, beyond=len(beyond), size_err_mm=round(err, 1))
                    if err > DRAW_TOL * scale:
                        problems.append(f"{view['name']}: drawn extent differs from the model by {err:.0f} mm")
                    a, b = float(shown[:, 0].min() - flat[0][0] / scale), float(shown[:, 1].max() + flat[0][1] / scale)
            elif not fits:
                problems.append(f"{view['name']}: no cut wall, column or slab to check")
            else:
                a = float(np.median([f[1] - f[5] for f in fits]))  # paper x = a + u/scale
                b = float(np.median([f[2] + f[8] for f in fits]))  # paper y = b - w/scale (y runs down the page)
                exact, outside = 0, []
                for el, x0, y0, x1, y1, u0, u1, w0, w1 in fits:
                    ex0, ex1, ey0, ey1 = a + u0, a + u1, b - w1, b - w0
                    err = max(abs(x0 - ex0), abs(x1 - ex1), abs(y0 - ey0), abs(y1 - ey1))
                    exact += err <= DRAW_TOL
                    if x0 < ex0 - DRAW_TOL or x1 > ex1 + DRAW_TOL or y0 < ey0 - DRAW_TOL or y1 > ey1 + DRAW_TOL:
                        outside.append(f"{el.is_a()}/{el.Name} off by {err * scale:.0f} mm")
                lo = np.array([[f[1], f[2]] for f in fits]).min(0)
                hi = np.array([[f[3], f[4]] for f in fits]).max(0)
                elo = np.array([[a + f[5], b - f[8]] for f in fits]).min(0)
                ehi = np.array([[a + f[6], b - f[7]] for f in fits]).max(0)
                span_err = float(np.abs(np.concatenate([lo - elo, hi - ehi])).max())
                row.update(checked=len(fits), exact=exact, span_err_mm=round(span_err * scale, 1))
                if outside:
                    problems.append(f"{view['name']}: " + "; ".join(outside[:5]))
                if span_err > DRAW_TOL:
                    problems.append(f"{view['name']}: drawn extent differs from the model by {span_err * scale:.0f} mm")
            if a is not None:
                cut_of = lambda verts, faces: dc.cut(verts, faces, plane[:3, 3] * 1000, plane[:3, 2], u, w)  # noqa: B023,E731
                on_paper = lambda c: np.array([a, b]) + c["ends"].reshape(-1, 2, 2) / scale * [1, -1]  # noqa: B023,E731
                holes = {(o.Name or o.GlobalId): c for o in ifc.by_type("IfcOpeningElement") if o.VoidsElements and o.Representation
                         for m in [shape_mm(o)] if len(m[1]) for c in [cut_of(*m)] if c is not None}
                if holes:
                    dark = dc.black_openings(doc.documentElement, group, {n: on_paper(c) for n, c in holes.items()},
                                              [on_paper(c) for m in scene()["mesh"].values() if len(m[1]) for c in [cut_of(*m)] if c is not None])
                    row["openings_cut"] = len(holes)
                    if dark:
                        problems.append(f"{view['name']}: drawn as if they were solid: " + ", ".join(dark[:8]))
            if view["kind"] == "plan":
                arrow_problems, arrows = dc.north_arrows(doc.documentElement, u, w, north)
                problems += [f"{view['name']}: {p_}" for p_ in arrow_problems]
                if arrows:
                    row["north_arrow"] = arrows
                st = ifc.by_guid(view["storey"])
                doors = [d for d in ue.get_decomposition(st) if d.GlobalId in swings]
                if doors and a is not None:
                    point, direction = dc.to_paper(u, w, scale, a, b)
                    found = []
                    for d in doors:
                        groups = [g for g in group.getElementsByTagName("g") if g.getAttribute("ifc:guid") == d.GlobalId]
                        pts = [q for g in groups for p_ in g.getElementsByTagName("path")
                               for q in dc.path_vertices(p_.getAttribute("d"))]
                        local = shape_mm(d, world=False)[0]
                        hinge, close_dir, open_dir, radius = dc.door_swing(local.min(0), local.max(0), placement_mm(d),
                                                                            swings[d.GlobalId])
                        ok, info_ = dc.swing_match(pts, point(hinge), direction(close_dir), direction(open_dir),
                                                   radius / scale, SWING_TOL)
                        ink = None
                        if gray is not None and view["file"] in boxes:
                            vx, vy, vw, _ = (float(t) for t in doc.documentElement.getAttribute("viewBox").split())
                            left, top, wide, _ = boxes[view["file"]]
                            k = wide / vw
                            ink = dc.swing_ink(gray, lambda p_: (left + (p_[0] - vx) * k, top + (p_[1] - vy) * k),
                                               point(hinge), direction(close_dir), direction(open_dir), radius / scale)
                            if ink is not None and ink < 0.7:
                                problems.append(f"{view['name']}: door {d.Name!r}: its swing is in the drawing file but "
                                                f"not visible on the rendered sheet ({ink:.0%} of it shows)")
                        found.append({"door": d.Name, "ok": ok, "visible": None if ink is None else round(ink, 2), **info_})
                        if not ok:
                            problems.append(f"{view['name']}: door {d.Name!r} has no {swings[d.GlobalId]} swing at its "
                                            f"hinge ({info_['points_on_swing']} points on it, tip "
                                            f"{'found' if info_['tip_found'] else 'missing'})")
                    row["door_swings"] = found
                elif doors:
                    problems.append(f"{view['name']}: door swings not checked: no plan position to measure from")
                z = up.get_local_placement(st.ObjectPlacement)[2][3] * unit_mm
                tagged = {g.getAttribute("ifc:guid") for g in group.getElementsByTagName("g")}
                next_up = min((t for t in (placement_mm(o)[2, 3] for o in ifc.by_type("IfcBuildingStorey")) if t > z + 1), default=1e12)
                astray = [d.Name or d.GlobalId for d in ifc.by_type("IfcDoor") if d.GlobalId in tagged and shape(d) is not None
                          and (shape(d)[:, 2].max() <= z + 1 or shape(d)[:, 2].min() >= next_up - 1)]
                if astray:
                    problems.append(f"{view['name']}: shows doors of another storey: {', '.join(astray[:8])}")
                missing = []
                for el in ue.get_decomposition(st):
                    if el.is_a() in NOT_LOADED or not el.Representation or not el.is_a().startswith(DRAWN_IN_PLAN):
                        continue
                    verts = shape(el)
                    if verts is not None and verts[:, 2].min() <= z + 500 and verts[:, 2].max() >= z + 2000 and el.GlobalId not in tagged:
                        missing.append(f"{el.is_a()}/{el.Name}")
                if missing:
                    problems.append(f"{view['name']}: not drawn: " + ", ".join(missing[:8]))
                areas = []
                for g in group.getElementsByTagName("g"):
                    if g.getAttribute("class") != "IfcSpace" or not g.getElementsByTagName("text"):
                        continue
                    label = " ".join(t.toxml() for t in g.getElementsByTagName("tspan"))
                    m = re.search(r">([\d.]+)\s*m(?:²|&#178;|<)", label)
                    verts, tri = shape_mm(ifc.by_guid(g.getAttribute("ifc:guid")))
                    at_cut = dc.cut(verts, tri, plane[:3, 3] * 1000, plane[:3, 2], u, w)  # a stairwell may be another size on each floor
                    a_, b_, c_ = verts[tri[:, 0]], verts[tri[:, 1]], verts[tri[:, 2]]
                    footprint = float(at_cut["area"] if at_cut else np.abs(np.cross(b_ - a_, c_ - a_)[:, 2]).sum() / 4) / 1e6
                    printed = float(m.group(1)) if m else None
                    good = printed is not None and abs(printed - footprint) <= 0.01 + 0.001 * footprint
                    areas.append({"space": g.getAttribute("ifc:name"), "printed_m2": printed, "model_m2": round(footprint, 3), "ok": good})
                    if not good:
                        problems.append(f"{view['name']}: space {g.getAttribute('ifc:name')} label says {printed} m², model {footprint:.2f} m²")
                if areas:
                    row["space_areas"] = areas
        else:  # elevation: no per-element groups; the whole drawing must be the model's size seen from that side
            back = np.array(json.loads(group.getAttribute("ifc:plane")))[:3, 2]  # view axis, pointing back at the camera
            # named from where its camera stands, measured against the model's own TrueNorth (+Y without one)
            face, facing = dc.compass_name(back[:2], north)
            row["camera_side_ok"] = bool(abs(back[2]) < 0.01 and view["name"] == f"{face} elevation")
            row["facing_deg"] = round(facing, 2)
            if not row["camera_side_ok"]:
                problems.append(f"{view['name']}: its camera stands on the {face.lower()} side (axis "
                                f"{back.round(2).tolist()}, bearing {facing:.0f} degrees)")
            pts = []
            for p in group.getElementsByTagName("path"):
                pts += dr.path_points(p.getAttribute("d")) or []
            allv = np.concatenate([x for x in (shape(e) for e in drawn) if x is not None])
            pts = np.array(pts)
            got = pts.max(0) - pts.min(0)
            want = np.array([np.ptp(allv @ u), np.ptp(allv @ w)]) / scale
            err = float(np.abs(got - want).max())
            row.update(paper_mm=[round(x, 1) for x in got], model_mm=[round(x * scale) for x in want], size_err_mm=round(err * scale, 1))
            if err > 2 * DRAW_TOL:
                problems.append(f"{view['name']}: drawn {got[0] * scale:.0f} x {got[1] * scale:.0f} mm, model {want[0] * scale:.0f} x {want[1] * scale:.0f} mm")
            a, b = float(pts[:, 0].min() - (allv @ u).min() / scale), float(pts[:, 1].max() + (allv @ w).min() / scale)
        if a is not None:
            sheets["views"].append({"name": view["name"], "kind": view["kind"], "group": group, "px": pixel(doc.documentElement, view["file"]), "plane": plane,
                                    "place": lambda q, a=a, b=b: np.array([a + q[0] / scale, b - q[1] / scale]),
                                    "back": lambda p_, a=a, b=b: np.stack([(p_[..., 0] - a) * scale, (b - p_[..., 1]) * scale], -1)})
        if view["kind"] == "plan" and a is not None:
            sheets["plans"].append({"name": view["name"], "storey": view["storey"], "root": doc.documentElement, "group": group,
                                    "px": pixel(doc.documentElement, view["file"]), "cut": plane[2, 3] * 1000,
                                    "place": lambda q, a=a, b=b, u=u, w=w: np.array([a + q @ u / scale, b - q @ w / scale])})
        if options.get("dimensions", True) and a is not None:
            shown = np.array([q for p_ in group.getElementsByTagName("path") for q in dc.path_vertices(p_.getAttribute("d"))])
            heights, across = ((b - shown[:, 1].max()) * scale, (b - shown[:, 1].min()) * scale), None
            if view["kind"] == "elevation":
                flat = [shape(e) @ u for e in ifc.by_type("IfcWall") if e.Representation and shape(e) is not None] or [allv @ u]
                across = (min(x.min() for x in flat), max(x.max() for x in flat))
            elif view["kind"] == "section" and not any(ifc.by_guid(g_).is_a("IfcWall") for g_ in pieces):
                across = ((shown[:, 0].min() - a) * scale, (shown[:, 0].max() - a) * scale)
            px = None
            if gray is not None and view["file"] in boxes:
                vx, vy, vw, _ = (float(t) for t in doc.documentElement.getAttribute("viewBox").split())
                left, top, wide, _ = boxes[view["file"]]
                def px(q, k=wide / vw, vx=vx, vy=vy, left=left, top=top): return left + (q[0] - vx) * k, top + (q[1] - vy) * k
            holes_cut = []
            for guid in pieces if view["kind"] == "plan" else ():
                for rel in getattr(ifc.by_guid(guid), "HasOpenings", None) or ():
                    verts, faces = solid(rel.RelatedOpeningElement)
                    part = None if verts is None else dc.cut(verts, faces, plane[:3, 3] * 1000, plane[:3, 2], u, w)
                    if part is not None:
                        inside = [r.RelatedBuildingElement for r in rel.RelatedOpeningElement.HasFillings]
                        holes_cut.append(((inside[0] if inside else rel.RelatedOpeningElement).Name or "an opening", guid, part["ends"]))
            count, rooms, wrong = sheet_dimensions(doc.documentElement, view["kind"], view["storey"], pieces, (*heights, across),
                                            lambda q, a=a, b=b: (a + q[0] / scale, b - q[1] / scale), solid, gray if px else None, px, scale, holes_cut, dc.drawn_lines(group))
            row["dimensions"] = count
            if rooms is not None:
                row["rooms"] = rooms
            problems += [f"{view['name']}: {p_}" for p_ in wrong]
        rows.append(row)

    render_err = folder / "render_error.json"
    if render_err.is_file():
        problems.append("rendering: " + json.loads(render_err.read_text(encoding="utf-8"))["error"])
    pdf = folder / "drawings.pdf"
    rendered = {}
    if gray is not None:
        rendered["pictures"] = {name: round(ink, 4) for name, ink in inks.items()}  # how much of each is dark
        problems += [f"{name} is blank" for name, ink in inks.items() if ink < 0.002]
    else:
        problems.append("no drawings.png")
    if pdf.is_file():
        pages = len(re.findall(rb"/Type\s*/Page(?![s\w])", pdf.read_bytes()))
        rendered["pdf_pages"] = pages
        if pages != len(views):
            problems.append(f"drawings.pdf has {pages} pages for {len(views)} views")
        printed = dc.pdf_pages_mm(pdf.read_bytes())
        if len(printed) == len(pages_mm) and any(abs(p_ - q) > 0.6 for a_, b_ in zip(printed, pages_mm) for p_, q in zip(a_, b_)):
            problems.append(f"drawings.pdf pages are {[tuple(round(x) for x in p_) for p_ in printed][:3]} mm, the sheets {pages_mm[:3]}")
        rendered["pdf_page_mm"] = [round(x) for x in printed[0]] if printed else None
    else:
        problems.append("no drawings.pdf")
    return not problems and bool(views), {"scale": f"1:{scale}", "paper": paper, "views": len(views), "problems": problems[:12],
                                          "rendered": rendered, "rows": rows}


sheets = {}  # what c_drawings read, for c_schedule


def c_schedule():
    """The door and window schedule against the model: every door and window listed once under a mark with its measured size,
    sill and storey, the sheet saying what schedule.csv says, and the same mark in a tag beside each one on the plans."""
    import drawcheck as dc
    import pipeplancheck as pk
    import schedulecheck as sd
    els = {}
    for cls, kind in (("IfcDoor", "door"), ("IfcWindow", "window")):
        for el in ifc.by_type(cls):
            if el.Representation and len(shape_mm(el, world=False)[0]):
                els[el.GlobalId] = (kind, el)
    listed_at, wanted = folder / "schedule.csv", bool(sheets["expected"] and els)
    if not wanted:
        extra = bool(sheets["schedules"] or listed_at.is_file())
        return not extra, {"doors_and_windows": len(els), "problems": ["there is a schedule, but nothing to list"] if extra else []}
    if not sheets["schedules"] or not listed_at.is_file():
        return False, {"doors_and_windows": len(els), "problems": ["no schedule sheet" if listed_at.is_file() else "no schedule.csv"]}
    import ifcopenshell.util.unit as uu
    unit_mm, own, model, corners, spans = uu.calculate_unit_scale(ifc) * 1000.0, own_ids(), {}, {}, {}
    for guid, (kind, el) in els.items():
        (lo, hi), at = (f(shape_mm(el, world=False)[0], axis=0) for f in (np.min, np.max)), placement_mm(el)
        host = next((v_.RelatingBuildingElement for r in el.FillsVoids for v_ in r.RelatingOpeningElement.VoidsElements), None)
        sizes = [(hi[0] - lo[0], hi[1] - lo[1] if host and host.is_a("IfcSlab") else hi[2] - lo[2])]  # in a roof it lies on its back
        if own is not None and el.id() not in own and el.OverallWidth and el.OverallHeight:
            sizes.insert(0, (el.OverallWidth * unit_mm, el.OverallHeight * unit_mm))  # an imported one may have casings
        st = storey_of(el) or (storey_of(host) if host else None)
        world = shape_mm(el)[0]
        spans[guid] = (world[:, 2].min(), world[:, 2].max())
        model[guid] = {"kind": kind, "sizes": sizes, "sill": spans[guid][0] - (placement_mm(st)[2, 3] if st else 0),
                       "storey": (st.Name or "Storey") if st else "-", "storey_guid": st.GlobalId if st else None,
                       "in_wall": bool(host and host.is_a("IfcWall"))}
        corners[guid] = [at[:3, :3] @ [x, y, lo[2]] + at[:3, 3] for x, y in ((lo[0], lo[1]), (hi[0], lo[1]), (hi[0], hi[1]), (lo[0], hi[1]))]
    listed = sd.read_csv(listed_at)
    double = sd.twins({g: (kind, el.Name, shape_mm(el)[0]) for g, (kind, el) in els.items()}, [g for r in listed.values() for g in r["guids"]])
    wrong_twice = [g for g in double if any(g in r["guids"] for r in listed.values())]
    warnings = [f"{len(double)} door(s) or window(s) stand in the model twice in the same place, such as {els[next(iter(double))][1].Name}: listed and tagged once"] if double else []
    model = {g: m for g, m in model.items() if g not in double or g in wrong_twice}
    problems = sd.schedule_problems(sd.printed(sheets["schedules"]), listed, model) + [f"{els[g][1].Name} is listed twice: {g} and {double[g]} are one" for g in wrong_twice]
    marks, count = {g: m for m, r in listed.items() for g in r["guids"]}, 0
    for plan in sheets["plans"] if sheets["scale"] <= 200 else ():  # no room for tags at a smaller scale
        drawn = {g.getAttribute("ifc:guid") for g in plan["group"].getElementsByTagName("g") if g.getElementsByTagName("path")}
        here = {g: (marks.get(g, "?"), np.array([plan["place"](c) for c in corners[g]])) for g, m in model.items()
                if g in drawn or m["storey_guid"] == plan["storey"] and m["in_wall"]}
        found = sd.tags(plan["root"])
        wrong, _ = sd.tag_problems(found, here, [d["box"] for d in dc.dims(plan["root"])] + dc.room_labels(plan["group"])
                                      + [t["box"] for k in ("pipe", "valve", "height", "equipment", "pit") for t in pk.labels(plan["root"], k)])
        count += len(found)
        faint = [t["mark"] for t in found if plan["px"] and sd.ring_ink(sheets["gray"], plan["px"], t) < (0.4 if t["high"] else 0.8)]
        if faint:
            wrong.append(f"the tags {', '.join(faint[:6])} are in the file but not visible on the rendered sheet")
        problems += [f"{plan['name']}: {p_}" for p_ in wrong]
    return not problems, {"doors_and_windows": len(model), "marks": len(listed), "tags": count, "sheets": len(sheets["schedules"]),
                          "problems": problems[:12], "warnings": warnings}


def c_ids():
    import ifctester.ids
    spec = ifctester.ids.open(str(folder / "inputs" / f"{v['ids']}.ids"))
    spec.validate(ifc)
    failed = [s.name for s in spec.specifications if not s.status]
    return not failed, {"specifications": len(spec.specifications), "failed": failed[:10]}


_scene = {}


def scene():
    """Every solid element once: {"tree": for clearance queries, "mesh": {id: (world verts mm, faces)}}."""
    if not _scene:
        import multiprocessing
        els = [e for e in ifc.by_type("IfcElement") if e.Representation and e.is_a() not in NOT_LOADED
               and not e.is_a("IfcFeatureElement")]
        tree, meshes = ifcopenshell.geom.tree(backend="opencascade.trianglebvh"), {}
        if els:
            it = ifcopenshell.geom.iterator(solids_only(ifcopenshell.geom.settings(), ifc), ifc, multiprocessing.cpu_count(), include=els)
            if it.initialize():
                while True:
                    sh = it.get()
                    tree.add_element(sh)
                    m = np.array(sh.transformation.matrix).reshape(4, 4).T
                    local = np.array(sh.geometry.verts).reshape(-1, 3)
                    if len(local):
                        meshes[sh.id] = ((local @ m[:3, :3].T + m[:3, 3]) * 1000, np.array(sh.geometry.faces).reshape(-1, 3))
                    if not it.next():
                        break
        _scene.update(tree=tree, mesh=meshes, elements=[e for e in els if e.id() in meshes])
    return _scene


def storey_of(el):
    c = ue.get_container(el)
    while c is not None and not c.is_a("IfcBuildingStorey"):
        c = ue.get_aggregate(c)
    return c


def own_ids():
    """Entity ids of what this job made or moved (everything, for a new model)."""
    if job["document_type"] != "ifc_edit":
        return None
    base = ifcopenshell.open(str(folder / "inputs" / f"{job['features'][0]['dependency']}.ifc"))
    before = {e.GlobalId for e in base.by_type("IfcRoot")}
    own = {e.id() for e in ifc.by_type("IfcElement") if e.GlobalId not in before}
    for f in job["features"]:
        if f["op"] == "place":
            try:
                own.add(res.element(f["element"]).id())
            except ValueError:
                pass  # placed something that a later feature removed
    return own | moved_ids


def of_kind(op):
    """The job's features of this op; "curved_wall" is a wall with through_mm."""
    return [f for f in job["features"] if f["op"] == op or (op == "curved_wall" and f["op"] == "wall" and "through_mm" in f)]


def built(op):
    """(feature, element) for every feature of this op, in job order."""
    want, got = of_kind(op), native.get("built", {}).get(op, [])
    if len(want) != len(got):
        raise ValueError(f"the job has {len(want)} {op} feature(s), the worker recorded {len(got)}")
    return [(f, ifc.by_guid(g)) for f, g in zip(want, got)]


def numbers(f, field):
    """A feature's list of parts (landings, wings) with its *_mm values worked out and named without the unit."""
    return [{k.removesuffix("_mm"): float(res.value(x)) if k.endswith("_mm") or k == "after" else x for k, x in p.items()}
            for p in f.get(field, [])]


def value(f, key, default=0.0):
    return float(res.value(f[key])) if key in f else float(default)


def frame(f, at, turn):
    """World mm -> the feature's own axes, worked out from the job: origin at `at` on its storey + base_mm."""
    x, y = (float(res.value(c)) for c in f[at])
    a = np.radians(value(f, turn))
    turned = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    origin = np.array([x, y, placement_mm(res.element(f["container"]))[2, 3] + value(f, "base_mm")])
    return lambda verts: (verts - origin) @ turned


def solids(el, local, without=()):
    """All of an element's parts (but those) as one mesh in its own axes, and their entity ids."""
    parts = [p for p in (ue.get_parts(el) or [el]) if p.id() in scene()["mesh"] and p.GlobalId not in without]
    vs, fs, n = [], [], 0
    for p in parts:
        verts, tri = scene()["mesh"][p.id()]
        vs.append(local(verts))
        fs.append(tri + n)
        n += len(verts)
    return np.vstack(vs), np.vstack(fs), {p.id() for p in parts}


def c_stairs():
    """Each stair as the job describes it: every step's and landing's height, length and width, clear headroom over every
    one of them (the stair's own upper flights count too). Hard-to-walk proportions and a top with no floor are warnings."""
    import elementcheck as ec
    rows, problems, warnings = [], [], []
    for f, el in built("stair"):
        name, height, width, going = f["name"], value(f, "height_mm"), value(f, "width_mm"), value(f, "going_mm", 280)
        turn, aside = frame(f, "start_mm", "direction_deg"), {"left": width / 2, "right": -width / 2}.get(f.get("align"), 0.0)
        def local(verts, turn=turn, aside=aside): return turn(verts) - [0, aside, 0]
        verts, tri, own = solids(el, local)
        flights = [p for p in ue.get_parts(el) if p.is_a("IfcStairFlight")]
        said = [getattr(p, "NumberOfRisers", None) or getattr(p, "NumberOfRiser", None) or 0 for p in flights]
        risers, landings = sum(said), numbers(f, "landings")
        asked = int(value(f, "risers")) if "risers" in f else int(np.ceil(height / 180 - 1e-9))
        if risers != asked:
            problems.append(f"{name}: the model says {risers} risers, expected {asked}")
        if landings:
            m = ec.stair_walk(verts, tri, asked, height, going, width, landings)
            marks = [0, *(int(p["after"]) for p in landings), asked]
            if sorted(said) != sorted(b - a for a, b in zip(marks, marks[1:])):
                problems.append(f"{name}: the model says its flights have {said} risers")
        else:
            m = ec.stair(verts, tri, asked, height, going, width)
        problems += [f"{name}: {p}" for p in m.pop("problems")]
        points, others = ec.stair_points(asked, height, going, width, landings), {}
        lo_x, hi_x = min(p["x"] for p in points) - 100, max(p["x"] for p in points) + 100
        lo_y, hi_y = min(p["y"] for p in points) - 100, max(p["y"] for p in points) + 100
        for e in scene()["elements"]:
            if e.id() not in own and not e.is_a("IfcRailing"):  # its own rails are beside the treads, not over them
                w = local(scene()["mesh"][e.id()][0])
                lo, hi = w.min(0), w.max(0)
                if hi[0] > lo_x and lo[0] < hi_x and hi[1] > lo_y and lo[1] < hi_y and hi[2] > 1:
                    others[e.Name or e.GlobalId] = (w, scene()["mesh"][e.id()][1])
        over = {**others, f"{name} itself": (verts, tri)} if landings else others
        room, least = ec.headroom_at(points, over), value(f, "min_headroom_mm", 2000)
        low = ec.too_low(room, least)
        room.pop("by_tread")
        if low:
            along = "" if landings else f" ({(low[0] - 1) * going:.0f} to {low[1] * going:.0f} mm along the stair)"
            problems.append(f"{name}: less than {least:.0f} mm of headroom over treads {low[0]} to {low[1]} of {asked - 1}"
                            f"{along}; the least is {room['min_mm']:.0f} mm, under {room['over']!r}: "
                            + ("move the landings or make the stair longer" if room["over"] == f"{name} itself" else
                               "open it there with slab_opening, or move the stair"))
        _, _, end, way = ec.stair_path(asked, going, width, landings)
        last = {}  # what is around the top, in the last flight's own axes
        for k, (w, faces) in others.items():
            q = (w[:, 0] + 1j * w[:, 1] - end) / way
            last[k] = (np.stack([q.real, q.imag, w[:, 2]], 1), faces)
        floor = ec.arrives(0.0, height, width, last)
        if floor is None:
            ends = f"{end.real:.0f} mm along" if not landings else f"{end.real:.0f} mm along and {end.imag:.0f} mm to the left of its start"
            warnings.append(f"{name}: no floor level with the top of the stair just past its end ({height:.0f} mm up, {ends})")
        warnings += [f"{name}: {w}" for w in ec.comfort(height / asked, going)]
        rows.append({"stair": name, "risers": risers, **m, **({"landings": len(landings)} if landings else {
            "length_mm": round((asked - 1) * going, 1)}), "headroom": room, "arrives_at": floor})
    return not problems, {"stairs": rows, "problems": problems[:12], **({"warnings": warnings[:12]} if warnings else {})}


def ramp_asked(f):
    """What a ramp feature asks for, as rampcheck takes it, and world mm -> the axes of its first run."""
    import rampcheck as rp
    asked = {"height": value(f, "height_mm"), "width": value(f, "width_mm"), "slope": value(f, "slope_1_in", 12), "landings": numbers(f, "landings") if "landings" in f else None,
             "thickness": value(f, "thickness_mm") if "thickness_mm" in f else None, "top": value(f, "top_landing_mm")}
    if "end_mm" in f:
        end = rp.path(**asked)[2]
        turn, off = frame(f, "end_mm", "direction_deg"), np.array([end.real, end.imag, 0])
    else:
        turn, off = frame(f, "start_mm", "direction_deg"), np.array([0, -{"left": asked["width"] / 2, "right": -asked["width"] / 2}.get(f.get("align"), 0.0), 0])
    return asked, lambda verts: turn(verts) + off


def c_grid():
    """The building's grid: the model has the lines the job asks for, each where it should be; every column near a crossing stands on it, or
    there is a warning; and every plan, elevation and section shows the model's lines that cross it, with their names and the bays between them."""
    import drawcheck as dc
    import gridcheck as gc
    import pipeplancheck as pk
    import schedulecheck as sd
    lines, problems, rows = gc.measure(ifc), [], []
    for f, el in built("grid_lines"):
        problems += gc.model_problems([n for n in lines if n["grid"] == el.GlobalId], f["x"], f["y"])
    middles = {}
    for c in ifc.by_type("IfcColumn"):
        verts = scene()["mesh"].get(c.id(), ((), ()))[0]
        if len(verts):
            middles[c.Name or c.GlobalId] = (verts.min(0) + verts.max(0))[:2] / 2
    on, off = gc.columns(middles, lines)
    for view in [{**p_, "kind": "plan"} for p_ in sheets.get("plans", ())] + [v for v in sheets.get("views", ()) if v["kind"] != "plan"]:
        sheet, scale = view["group"].parentNode, sheets["scale"]
        plane = np.array(json.loads(view["group"].getAttribute("ifc:plane")))
        o = plane[:3, 3] * 1000
        corner = view["place"](o if view["kind"] == "plan" else o @ plane[:3, :3])
        want = gc.on_paper(lines, view["kind"], plane, [[0, 0, corner[0]], [0, 0, corner[1]]], scale)
        boxes = [d["box"] for d in dc.dims(sheet)] + dc.room_labels(view["group"]) + [t["box"] for k in ("pipe", "valve", "height", "equipment", "pit") for t in pk.labels(sheet, k)]
        boxes += [(t["at"], 0.7 * t["r"], 0.7 * t["r"], np.array([1.0, 0.0])) for t in sd.tags(sheet)]
        words = [[c + way * w * i + np.array([-way[1], way[0]]) * h * j for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))] for c, w, h, way in boxes]
        wrong = gc.problems(sheet, want, scale, gc.bare(view["group"]), words)
        if view["px"]:
            wrong += [f"the name {n['name']!r} of a grid line can't be read on the rendered sheet" for n in gc.read(sheet)
                      if not 0.04 < pk.word_ink(sheets["gray"], view["px"], (np.array(n["circle"][:2]), 1.2 * len(n["name"]), 1.6, np.array([1.0, 0.0]))) < 0.7]
        rows.append({"view": view["name"], "lines": [n["name"] for n in gc.read(sheet)]})
        problems += [f"{view['name']}: {p_}" for p_ in wrong]
    return not problems, {"lines": len(lines), "columns_on_a_crossing": len(on), "rows": rows, "problems": problems[:12], "found": len(problems),
                          **({"warnings": [f"{c} stands {how}" for c, how in off.items()][:12]} if off else {})}


def hall_sizes(f):
    """What a steel_hall step asks for, as hallcheck and claddingcheck take it."""
    return {"span": value(f, "span_mm"), "spans": int(value(f, "spans", 1)), "eaves": value(f, "eaves_mm"), "pitch": value(f, "pitch_deg", 6), "plate": value(f, "base_plate_mm", 25),
            "bays": [float(res.value(b)) for b in f["bays_mm"]] if "bays_mm" in f else [value(f, "bay_mm")] * int(value(f, "bays")),
            **{k: plain_profile(f[k]) for k in ("column", "rafter", "eaves_beam", "brace")}, **({"braced": sorted(set(f["braced_bays"]))} if "braced_bays" in f else {}),
            **{k: value(f, k + "_mm") for k in ("haunch_length", "haunch_depth", "apex_haunch") if k + "_mm" in f}}


def plain_profile(p):
    return p if isinstance(p, str) else {k.removesuffix("_mm"): x if k == "shape" else float(res.value(x)) for k, x in p.items()}


def c_hall_claddings():
    """The skin of each hall as the job describes it: purlins on the rafters and rails on the columns, close enough together and held at both ends, posts
    up to the gable rafters, panels that lie on them and close the hall, and every opening framed, open and where the job wants it; no part runs into another."""
    import claddingcheck as cc
    halls = {f["as"]: (f, el) for f, el in built("steel_hall") if "as" in f}
    rows, problems = [], []
    for f, el in built("hall_cladding"):
        of, hall = halls[f["hall"][1:]]
        made, local = native["skins"][el.GlobalId], frame(of, "at_mm", "direction_deg")
        mesh = lambda e: {"name": e.Name, "class": e.is_a(), "kind": ue.get_predefined_type(e), "verts": local(scene()["mesh"][e.id()][0]), "faces": scene()["mesh"][e.id()][1]}  # noqa: E731, B023
        walls = {k: ifc.by_guid(g) for k, g in made["walls"].items()}
        fills = [r.RelatedBuildingElement for w in walls.values() for v_ in w.HasOpenings for r in v_.RelatedOpeningElement.HasFillings]
        steel, roof, under = ue.get_parts(el), ue.get_parts(ifc.by_guid(made["roof"])), [e for e in ue.get_decomposition(hall) if e.Representation]
        asked = {**hall_sizes(of), **{k: plain_profile(f[k]) for k in ("purlin", "rail", "post")}, "roof": value(f, "roof_mm"), "wall": value(f, "wall_mm"),
                 **{k: value(f, k + "_mm", d) for k, d in (("purlin_spacing", 1500), ("rail_spacing", 1800), ("post_spacing", 6000), ("base", 0), ("overhang", 0))},
                 "openings": [{"name": o["name"], "wall": o["wall"], "sill": value(o, "sill_mm"), "fill": o.get("fill", {}).get("ifc_class"),
                               **{k: value(o, k + "_mm") for k in ("offset", "width", "height")}} for o in f.get("openings", [])]}
        for light, window in built("roof_window"):
            of_ = window.FillsVoids[0].RelatingOpeningElement.VoidsElements[0].RelatingBuildingElement if window.FillsVoids else None
            if of_ in roof:
                lights = asked.setdefault("rooflights", {})
                lights[of_.Name] = lights.get(of_.Name, 0) + value(light, "width_mm") * value(light, "height_mm")
        m = cc.measure({"steel": [mesh(e) for e in steel], "roof": [mesh(e) for e in roof], "fills": [mesh(e) for e in fills], "hall": [mesh(e) for e in under],
                        "walls": {k: mesh(w) for k, w in walls.items()}}, asked)
        for field, parts in (("material", steel), ("panel_material", [*roof, *walls.values()])):
            if field in f:
                m["problems"] += [f"{e.Name} isn't of {f[field]}" for e in parts if f[field] not in [x.Name for x in ue.get_materials(e) if x]]
        every = [*steel, *roof, *walls.values(), *fills]
        m["problems"] += run_into(every, [*every, *under])
        problems += [f"{f['name']}: {p}" for p in m.pop("problems")]
        rows.append({"cladding": f["name"], **m})
    return not problems, {"claddings": rows, "problems": problems[:12], "found": len(problems), "note": "sizes only: strength was not calculated"}


def as_item(e, local=lambda v: v):
    verts, faces = scene()["mesh"][e.id()]
    return {"name": e.Name, "class": e.is_a(), "kind": ue.get_predefined_type(e), "verts": local(verts), "faces": faces}


def pad_size(p):
    return {"size": [float(res.value(c)) for c in p["size_mm"]], **{k: value(p, k + "_mm") for k in ("depth", "height") if k + "_mm" in p}} if p else None


def run_into(parts, others):
    """Which of the parts are in one of the others by more than 1 mm, said in words."""
    import framecheck as fc
    pairs = {tuple(sorted((h.a.id(), h.b.id()))) for h in scene()["tree"].clash_intersection_many(parts, others, tolerance=0.001, check_all=True)}
    deep = lambda a, b: not fc.only_touch(*(scene()["mesh"][i][0] for i in (a, b)), [placement_mm(ifc.by_id(i))[:3, :3] for i in (a, b)])  # noqa: E731
    return [f"{ifc.by_id(a).Name} runs into {ifc.by_id(b).Name}" for a, b in sorted(pairs) if a != b and deep(a, b)]


def dug_into(parts):
    """What the job's footings, pits or bunds run into, among everything the job made: a slab they should lie under, a pit, a pipe, another footing."""
    own = own_ids()
    return run_into(parts, [e for e in scene()["elements"] if own is None or e.id() in own])


def c_footings():
    """Each pad, strip and ground beam where the job wants it and as large, and none in anything else that the job made."""
    import footcheck as fk
    rows, problems, made = [], [], built("footing")
    for f, el in made:
        want = {"depth": value(f, "depth_mm"), "top": placement_mm(res.element(f["container"]))[2, 3] + value(f, "top_mm"), "pedestal": pad_size(f.get("pedestal"))}
        if "at_mm" in f:
            want.update(at=[float(res.value(c)) for c in f["at_mm"]], size=pad_size(f)["size"], direction=value(f, "direction_deg"))
        else:
            a, b = (np.array([float(res.value(c)) for c in f[k]]) for k in ("start_mm", "end_mm"))
            want.update(at=(a + b) / 2, size=[float(np.linalg.norm(b - a)), value(f, "width_mm")], direction=float(np.degrees(np.arctan2(*(b - a)[::-1]))))
        problems += [f"{f['name']}: {p}" for p in fk.block(as_item(el), want)]
        if "material" in f and f["material"] not in [m.Name for m in ue.get_materials(el) if m]:
            problems.append(f"{f['name']} isn't of {f['material']}")
        rows.append({"footing": f["name"], "kind": ue.get_predefined_type(el), "top_mm": round(want["top"], 1)})
    problems += dug_into([el for _, el in made])
    return not problems, {"footings": rows[:40], "problems": problems[:12], "found": len(problems), "note": "sizes only: neither the ground nor strength was calculated"}


def _pit_floor(f):
    """The floor slab a pit or bund belongs to (as_item, or None) and the level it starts from."""
    if "floor" not in f:
        return None, None, placement_mm(res.element(f["container"]))[2, 3] + value(f, "top_mm")
    el = res.element(f["floor"])
    return el, as_item(el), float(scene()["mesh"][el.id()][0][:, 2].max())


def c_pits():
    """Each pit and trench clear inside, as deep and as thick as the job wants, closed all round, level with its floor, and nothing else made by the job in it."""
    import pitcheck as pc
    rows, problems, all_parts = [], [], []
    for f, whole in built("pit"):
        parts = ue.get_parts(whole)
        _, floor, top = _pit_floor(f)
        want = {"depth": value(f, "depth_mm"), "wall": value(f, "wall_mm", 200), "base": value(f, "base_mm", 200), "top": top}
        if "at_mm" in f:
            want.update(at=[float(res.value(c)) for c in f["at_mm"]], size=pad_size(f)["size"], direction=value(f, "direction_deg"))
        else:
            a, b = (np.array([float(res.value(c)) for c in f[k]]) for k in ("start_mm", "end_mm"))
            want.update(at=(a + b) / 2, size=[float(np.linalg.norm(b - a)), value(f, "width_mm")], direction=float(np.degrees(np.arctan2(*(b - a)[::-1]))))
        problems += [f"{f['name']}: {p}" for p in pc.pit([as_item(p) for p in parts], floor, want)]
        problems += _not_of(f, parts)
        all_parts += parts
        rows.append({"pit": f["name"], "clear_mm": [round(s, 1) for s in want["size"]], "depth_mm": want["depth"], "volume_m3": round(want["size"][0] * want["size"][1] * want["depth"] / 1e9, 2)})
    problems += dug_into(all_parts)
    return not problems, {"pits": rows[:40], "problems": problems[:12], "found": len(problems), "note": "sizes only: neither the ground, ground water nor strength was calculated"}


def c_bunds():
    """Each bund closed all round, as high and thick as the job wants, and what it holds with everything that stands in it."""
    import pitcheck as pc
    rows, problems = [], []
    for f, whole in built("bund"):
        parts = ue.get_parts(whole)
        slab, floor, top = _pit_floor(f)
        mine = {p.id() for p in parts} | ({slab.id()} if slab else set())
        want = {"at": [float(res.value(c)) for c in f["at_mm"]], "size": pad_size(f)["size"], "direction": value(f, "direction_deg"), "height": value(f, "height_mm"), "wall": value(f, "wall_mm", 200),
                "top": top, "holds": value(f, "holds_m3") if "holds_m3" in f else None}
        found, m = pc.bund([as_item(p) for p in parts], floor, [as_item(e) for e in scene()["elements"] if e.id() not in mine], want)
        problems += [f"{f['name']}: {p}" for p in found] + _not_of(f, parts) + dug_into(parts)
        rows.append({"bund": f["name"], **m, "stands_in_it": m["stands_in_it"][:12], **({"has_to_hold_m3": want["holds"]} if want["holds"] else {})})
    return not problems, {"bunds": rows[:40], "problems": problems[:12], "found": len(problems)}


def c_docks():
    """Each loading dock in the middle of its door at the floor's edge: its pit open to the yard, leveller, bumpers and canopy of the sizes the job wants, and nothing in them."""
    import dockcheck as dc
    rows, problems = [], []
    n = lambda f, k, default: float(res.value(f.get(k, default)))  # noqa: E731
    for f, whole in built("loading_dock"):
        door, floor, parts = res.element(f["door"]), res.element(f["floor"]), ue.get_parts(whole)
        wall = door.FillsVoids[0].RelatingOpeningElement.VoidsElements[0].RelatingBuildingElement
        pads, roof = f.get("bumpers", True), f.get("canopy")
        want = {"width": value(f, "width_mm", 2000), "length": value(f, "length_mm", 2500), "deep": value(f, "pit_depth_mm", 600), "wall": value(f, "wall_mm", 200), "base": value(f, "base_mm", 200),
                "yard": value(f, "yard_mm"), "bumper": None, "canopy": None}
        if pads:
            want["bumper"] = {"size": [float(res.value(v)) for v in pads["size_mm"]], "out": n(pads, "out_mm", 0)} if isinstance(pads, dict) else {"size": [250, 500], "out": 100}
        if roof:
            want["canopy"] = {"out": n(roof, "out_mm", 0), "clear": n(roof, "clear_mm", 0), "thick": n(roof, "thickness_mm", 150)}
        slab, leaf = as_item(floor), as_item(door)
        where = dc.where(leaf, slab, placement_mm(wall)[:3, :3], want["width"] / 2 + want["wall"])
        found = dc.dock([{**as_item(p), "sort": dc.sort(p)} for p in parts if p.id() in scene()["mesh"]], slab, as_item(wall), where, want)
        if abs(leaf["verts"][:, 2].min() - slab["verts"][:, 2].max()) > 5:
            found.append("its door isn't level with the floor")
        if roof and want["canopy"]["clear"] - want["yard"] < np.ptp(leaf["verts"][:, 2]) - 1:
            found.append("its canopy hangs lower than the top of its door")
        if f"Floor {want['yard']:g} mm above the yard" not in (whole.Description or ""):
            found.append("its description doesn't say how far the floor lies above the yard")
        problems += [f"{f['name']}: {p}" for p in found] + _not_of(f, [p for p in parts if dc.sort(p) in ("IfcWall", "IfcSlab")]) + dug_into(parts)
        rows.append({"dock": f["name"], "door": door.Name, "above_yard_mm": want["yard"], "leveller_reaches_mm": round(0.125 * want["length"]), "parts": len(parts)})
    return not problems, {"docks": rows[:40], "problems": problems[:12], "found": len(problems)}


def gates():
    """Every door of this job that doesn't swing: (step, its opening's name, what the job asks, the door, a frame at its opening's start - x along the
    wall, y from the face its tracks are on into the room, z up -, its wall)."""
    import framecheck as fc
    made = {(g["step"], g["opening"]): ifc.by_guid(g["guid"]) for g in native.get("gates", [])}
    halls, out = {f["as"]: f for f in of_kind("steel_hall") if "as" in f}, []
    asks = lambda o: {"kind": o["fill"]["kind"], "width": value(o, "width_mm"), "height": value(o, "height_mm"),  # noqa: E731
                      **({"slides_to": o["fill"]["slides_to"]} if "slides_to" in o["fill"] else {}),
                      **{k: value(o["fill"], n) for k, n in (("lift", "lift_mm"), ("headroom", "headroom_mm"), ("side", "side_room_mm"), ("depth", "room_depth_mm")) if n in o["fill"]}}
    for f in of_kind("opening"):
        if "kind" in (f.get("fill") or {}):
            wall = res.element(f["host"])
            t, right = placement_mm(wall).copy(), f["fill"].get("opens_to") == "right"
            y = ((scene()["mesh"][wall.id()][0] - t[:3, 3]) @ t[:3, :3])[:, 1]
            t[:3, 3] = t[:3, 3] + t[:3, 0] * value(f, "offset_mm") + t[:3, 1] * (y.min() if right else y.max()) + t[:3, 2] * value(f, "sill_mm")
            t[:3, 1] *= -1 if right else 1
            out.append((f["name"], f["name"], asks(f), made.get((f["name"], f["name"])), t, wall))
    for f, el in built("hall_cladding"):
        local = frame(halls[f["hall"][1:]], "at_mm", "direction_deg")
        turn, back = local(np.eye(3)) - local(np.zeros((1, 3))), local(np.zeros((1, 3)))[0]
        rail = plain_profile(f["rail"])
        deep = rail["depth"] if isinstance(rail, dict) else fc.PUBLISHED[rail][0]
        for o in f.get("openings", []):
            if "kind" not in (o.get("fill") or {}):
                continue
            wall = ifc.by_guid(native["skins"][el.GlobalId]["walls"][o["wall"]])
            v, along = local(scene()["mesh"][wall.id()][0]), 0 if o["wall"] in ("first_line", "last_line") else 1
            into, first = 1 - along, o["wall"] in ("first_line", "start")
            t, at = np.eye(4), np.zeros(3)
            at[along], at[into], at[2] = value(o, "offset_mm"), (v[:, into].max() + deep) if first else (v[:, into].min() - deep), value(o, "sill_mm")
            t[:3, 0], t[:3, 1], t[:3, 3] = turn @ np.eye(3)[along], turn @ np.eye(3)[into] * (1 if first else -1), turn @ (at - back)
            out.append((f["name"], o["name"], asks(o), made.get((f["name"], o["name"])), t, wall))
    return out


def c_gates():
    """Sectional, roller and sliding doors: the kind the job asks for, the leaf in its opening, the room its tracks need as its Clearance shape, and
    nothing in that room: no steel, pipe, wall or other door's tracks. Doors of an opened model whose room is taken get a warning."""
    import gatecheck as gc
    words = {"sectional": "Sectional door", "roller": "ROLLINGUP"}
    rows, problems, warnings, rooms = [], [], [], []
    inside = lambda t, v: (v - t[:3, 3]) @ t[:3, :3]  # noqa: E731
    taken = lambda t, boxes, but: sorted(ifc.by_id(i).Name or ifc.by_id(i).is_a() for i, (v, tri) in scene()["mesh"].items() if i not in but and gc.blocked(boxes, inside(t, v), tri))  # noqa: E731
    said = lambda names: ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "") + (" stands" if len(names) == 1 else " stand")  # noqa: E731
    for step, name, asks, door, t, wall in gates():
        if door is None or door.id() not in scene()["mesh"]:
            problems.append(f"{name}: there is no door")
            continue
        of = ue.get_type(door)
        leaf = inside(t, scene()["mesh"][door.id()][0])
        want = np.array([[0, asks["width"]], [0, asks["height"]]])
        if np.abs(np.array([[leaf[:, k].min(), leaf[:, k].max()] for k in (0, 2)]) - want).max() > 1 or leaf[:, 1].max() > 1:
            problems.append(f"{name}: its leaf doesn't fill its opening")
        slides = {"start": "LEFT", "end": "RIGHT"} if np.cross(t[:3, 0], t[:3, 1])[2] > 0 else {"start": "RIGHT", "end": "LEFT"}
        op = words.get(asks["kind"]) or ("DOUBLE_DOOR_SLIDING" if asks["slides_to"] == "both" else "SLIDING_TO_" + slides[asks["slides_to"]])
        if of is None or op not in (of.OperationType, of.Name):
            problems.append(f"{name}: its type doesn't say that it is a {asks['kind']} door" + (f" that slides to the {asks['slides_to']}" if "slides_to" in asks else ""))
        boxes = gc.room(ifc, door, t)
        problems += [f"{name}: {p}" for p in gc.differs(boxes, asks)]
        need = [(b[::2], b[1::2]) for b in gc.wanted(asks)]
        names = taken(t, need, {door.id(), wall.id()})
        if names:
            problems.append(f"{name}: {said(names)} in the room its {'leaf and track' if asks['kind'] == 'sliding' else 'tracks'} need: {_room(asks)}")
        for other, of_other, t2, _ in rooms:
            if any(gc.blocked(need, inside(t, box @ t2[:3, :3].T + t2[:3, 3]), gc.SIDES) for box in (gc.corners(*b) for b in of_other)):
                problems.append(f"{name}: needs the same room as {other}")
        rooms.append((name, need, t, door.id()))
        rows.append({"door": name, "kind": asks["kind"], "width_mm": asks["width"], "height_mm": asks["height"], "room": _room(asks)})
    mine = {r[3] for r in rooms}
    for door in (d for d in ifc.by_type("IfcDoor") if d.id() not in mine and d.id() in scene()["mesh"]):
        t = placement_mm(door)
        boxes = gc.room(ifc, door, t)
        host = [r.RelatingOpeningElement.VoidsElements[0].RelatingBuildingElement.id() for r in door.FillsVoids if r.RelatingOpeningElement.VoidsElements]
        names = taken(t, boxes, {door.id(), *host}) if boxes else []
        if names:
            warnings.append(f"{door.Name}: {said(names)} in the room it needs free")
    return not problems, {"doors": rows, "problems": problems[:12], "found": len(problems), **({"warnings": warnings[:12]} if warnings else {}),
                          "note": "the room is a usual size unless the job gives the maker's own"}


def _room(asks):
    import gatecheck as gc
    b = np.array(gc.wanted(asks), float)
    return f"{b[:, 5].max() - asks['height']:.0f} mm above, {-b[:, 0].min():.0f} and {b[:, 1].max() - asks['width']:.0f} mm beside and {b[:, 3].max():.0f} mm deep"


def c_gate_symbols():
    """On every plan that cuts such a door: a dashed outline where it opens to, and nowhere else; and a note that says so."""
    import gatecheck as gc
    import jointcheck as jc
    problems, rows = [], []
    for view in [v for v in sheets["views"] if v["kind"] == "plan"]:
        found, cut = gc.symbols(view["group"]), json.loads(view["group"].getAttribute("ifc:plane"))[2][3] * 1000
        due = 0
        for _, name, asks, door, t, _ in gates():
            if door is None or storey_of(door).GlobalId != view["group"].getAttribute("ifc:guid") or not t[2, 3] < cut < t[2, 3] + asks["height"]:
                continue
            due += 1
            corners = [[t[:3, :3] @ [x, y, 0] + t[:3, 3] for x, y in ((r[0], r[2]), (r[1], r[2]), (r[1], r[3]), (r[0], r[3]))] for r in gc.open_at(asks)]
            if gc.symbol_off(found.get(door.GlobalId, []), corners, view["place"]):
                problems.append(f"{view['name']}: {name} isn't dashed where it opens to")
        if due and "Dashed at doors: where they open to" not in jc.notes(view["group"].parentNode):
            problems.append(f"{view['name']}: no note says what is dashed at doors")
        rows.append({"view": view["name"], "doors": due})
    return not problems, {"rows": rows, "problems": problems[:12], "found": len(problems)}


def c_floor_joints():
    """Each saw cut of the job in its slab: where it should be, as wide and as deep, all the way across, and no other."""
    import jointcheck as jc
    rows, problems, warnings, by_slab = [], [], [], {}
    for f, el in built("floor_joints"):
        slab = as_item(res.element(f["floor"]))
        lo, hi = slab["verts"].min(0), slab["verts"].max(0)
        depth, wide = value(f, "depth_mm", max(25, round((hi[2] - lo[2]) / 4))), value(f, "width_mm", 5)
        if "largest_bay_mm" in f:
            counts = [int(np.ceil((hi[k] - lo[k]) / value(f, "largest_bay_mm") - 1e-6)) for k in (0, 1)]
            cuts = [list(np.linspace(lo[k], hi[k], n + 1)[1:-1]) for k, n in enumerate(counts)]
        else:
            cuts = [sorted(float(res.value(c)) for c in f.get(k, [])) for k in ("x_mm", "y_mm")]
        want = {"x": cuts[0], "y": cuts[1], "depth": depth, "width": wide}
        by_slab.setdefault(res.element(f["floor"]).id(), []).append(f["name"])
        problems += [f"{f['name']}: {p}" for p in jc.problems(slab, want)]
        if el.Description != f"saw cuts {wide:g} wide, {depth:g} deep":
            problems.append(f"{f['name']}: the drawings would say {el.Description!r}")
        bays = [np.diff([lo[k], *cuts[k], hi[k]]) for k in (0, 1)]
        worst = max(bays[0].max() / bays[1].min(), bays[1].max() / bays[0].min())
        if worst > 1.5:
            warnings.append(f"{f['name']}: a bay is {worst:.1f} times as long as it is wide; more than 1.5 makes cracks beside the joints likely")
        rows.append({"joints": f["name"], "across_x": len(cuts[0]), "across_y": len(cuts[1]), "largest_bay_mm": [round(float(b.max())) for b in bays], "depth_mm": depth, "width_mm": wide})
    problems += [f"{' and '.join(names)} cut the same slab: put them in one step" for names in by_slab.values() if len(names) > 1]
    return not problems, {"floors": rows[:40], "problems": problems[:12], "found": len(problems), **({"warnings": warnings[:12]} if warnings else {}),
                          "note": "whether the bays are small enough for the concrete was not calculated"}


def c_joint_lines():
    """The saw cuts on the plan of their storey: a line along each wherever its floor shows, and a note that says what these lines are."""
    import jointcheck as jc
    import pipeplancheck as pk
    runs, problems, rows = pipe_runs()[0] if pipe_lines() else {}, [], []
    for view in [v for v in sheets["views"] if v["kind"] == "plan"]:
        sheet, missing, count = view["group"].parentNode, 0, 0
        for f, el in built("floor_joints"):
            slab = res.element(f["floor"])
            if storey_of(slab).GlobalId != view["group"].getAttribute("ifc:guid"):
                continue
            verts, tri = scene()["mesh"][slab.id()][0], view_sight(view, runs)[1].get(slab.id(), np.zeros((0, 3, 2)))
            lo, hi = verts.min(0), verts.max(0)
            n = [int(np.ceil((hi[k] - lo[k]) / value(f, "largest_bay_mm") - 1e-6)) for k in (0, 1)] if "largest_bay_mm" in f else None
            cuts = [np.linspace(lo[k], hi[k], n[k] + 1)[1:-1] for k in (0, 1)] if n else [[float(res.value(c)) for c in f.get(k, [])] for k in ("x_mm", "y_mm")]
            ends = [(np.array([c, lo[1], hi[2]]), np.array([c, hi[1], hi[2]])) for c in cuts[0]] + [(np.array([lo[0], c, hi[2]]), np.array([hi[0], c, hi[2]])) for c in cuts[1]]
            shows = lambda q: np.all([pk._covered(q + d, tri, np.zeros((len(tri), 3)), -1, 1) for d in np.array([(0.3, 0.3), (-0.3, 0.3), (0.3, -0.3), (-0.3, -0.3)])], axis=0)  # noqa: B023,E731
            missing += len(jc.lines_missing(sheet, ends, view["place"], shows))
            count += len(ends)
            said = f"saw cuts {value(f, 'width_mm', 5):g} wide, {value(f, 'depth_mm', max(25, round((hi[2] - lo[2]) / 4))):g} deep"
            if said not in jc.notes(sheet):
                problems.append(f"{view['name']}: no note says {said!r}")
        if missing:
            problems.append(f"{view['name']}: {missing} of {count} floor joints aren't drawn all the way")
        rows.append({"view": view["name"], "joints": count})
    return not problems, {"rows": rows, "problems": problems[:12], "found": len(problems)}


def _not_of(f, parts):
    return [f"{p.Name} isn't of {f['material']}" for p in parts if "material" in f and f["material"] not in [m.Name for m in ue.get_materials(p) if m]]


def c_hall_foundations():
    """The foundations of each hall as the job describes them: a pad under every column and gable post, with nothing but a slab between them, ground
    beams that close the gaps under the walls, and none in anything else that the job made."""
    import footcheck as fk
    import framecheck as fc
    halls, skins = ({f["as"]: (f, el) for f, el in built(op) if "as" in f} for op in ("steel_hall", "hall_cladding"))
    rows, problems = [], []
    for f, el in built("hall_foundations"):
        of, hall = halls[f["hall"][1:]]
        local, size, parts = frame(of, "at_mm", "direction_deg"), hall_sizes(of), ue.get_parts(el)
        column = fc.expected(size["column"])[:2]
        stand, out = [e for e in ue.get_decomposition(hall) if e.is_a("IfcColumn") or e.is_a("IfcPlate")], 0.0
        if "cladding" in f:
            skin, steel = skins[f["cladding"][1:]]
            stand += [e for e in ue.get_parts(steel) if e.is_a("IfcColumn")]
            out = fc.expected(plain_profile(skin["rail"]))[1] + value(skin, "wall_mm")
        beam = f.get("ground_beam")
        asked = {**{k: size[k] for k in ("span", "spans", "bays")}, "column": column, "pad": pad_size(f["pad"]), "post_pad": pad_size(f.get("post_pad", f["pad"])), "pedestal": pad_size(f.get("pedestal")),
                 "top": value(f, "top_mm"), "beam": {k: value(beam, k + "_mm") for k in ("width", "depth", "top")} if beam else None, "outer": [column[1] / 2 + out, column[0] / 2 + out]}
        slabs = [as_item(e, local) for e in scene()["elements"] if e.is_a("IfcSlab") and ue.get_predefined_type(e) != "ROOF"]
        m = fk.hall([as_item(e, local) for e in parts], [as_item(e, local) for e in stand], slabs, asked)
        said = m.pop("problems") + dug_into(parts)
        if "material" in f:
            said += [f"{e.Name} isn't of {f['material']}" for e in parts if f["material"] not in [x.Name for x in ue.get_materials(e) if x]]
        problems += [f"{f['name']}: {p}" for p in said]
        rows.append({"foundations": f["name"], **m})
    return not problems, {"halls": rows, "problems": problems[:12], "found": len(problems), "note": "sizes only: neither the ground nor strength was calculated"}


def c_steel_halls():
    """Each steel hall as the job describes it: every column, rafter, haunch, base plate, eaves beam and brace where the job's sizes put it, nothing
    missing, nothing extra, and no two of them running into each other. Its clear width and height are told; strength isn't looked at."""
    import hallcheck as hc
    rows, problems = [], []
    for f, el in built("steel_hall"):
        asked = hall_sizes(f)
        local, parts = frame(f, "at_mm", "direction_deg"), [e for e in ue.get_decomposition(el) if e.Representation]
        shapes = [scene()["mesh"][e.id()] for e in parts]
        m = hc.measure([{"name": e.Name, "class": e.is_a(), "kind": ue.get_predefined_type(e), "verts": local(v_), "faces": t_} for e, (v_, t_) in zip(parts, shapes)], asked)
        if "material" in f:
            m["problems"] += [f"{e.Name} isn't of {f['material']}" for e in parts if f["material"] not in [x.Name for x in ue.get_materials(e) if x]]
        m["problems"] += run_into(parts, parts)
        problems += [f"{f['name']}: {p}" for p in m.pop("problems")]
        rows.append({"hall": f["name"], **m})
    return not problems, {"halls": rows, "problems": problems[:12], "found": len(problems), "note": "sizes only: strength and stability were not calculated"}


def rack_sizes(f):
    """What a pipe_rack step asks for, as rackcheck takes it."""
    return {"width": value(f, "width_mm"), "levels": [float(res.value(z)) for z in f["levels_mm"]], "between": int(value(f, "beams_between", 1)), "plate": value(f, "base_plate_mm", 25),
            "bays": [float(res.value(b)) for b in f["bays_mm"]] if "bays_mm" in f else [value(f, "bay_mm")] * int(value(f, "bays")),
            **{k: plain_profile(f[k]) for k in ("column", "beam", "stringer", "brace")}, **({"braced": sorted(set(f["braced_bays"]))} if "braced_bays" in f else {})}


def c_vessels():
    """Each tank, vessel or silo as the job describes it: its width, wall and ends, what it stands on, what it holds, every nozzle open, of its size and in its
    place, and nothing running into it."""
    import vesselcheck as vk
    rows, problems = [], []
    piped = {e.id() for _, run in built("pipe") for rel in run.IsGroupedBy for e in rel.RelatedObjects}  # the pipe check measures those against everything
    for f, el in built("vessel"):
        s = f.get("support")
        kind = next((k for k in ("legs", "skirt", "saddles") if s and k in s), None)
        verts, tri = fine(el)
        m = vk.measure(frame(f, "at_mm", "direction_deg")(verts), tri, {
            "diameter": value(f, "diameter_mm"), "shell": value(f, "shell_mm"), "wall": value(f, "wall_mm"), "bottom": f["bottom"], "top": f["top"], "cone": value(f, "cone_deg", 60),
            "outlet": value(f, "outlet_mm"), "top_cone": value(f, "top_cone_deg", 15), "lying": kind == "saddles", "holds": value(f, "holds_m3"),
            "support": {"kind": kind, "count": s.get("legs"), "height": value(s, "height_mm")} if s else None,
            "nozzles": [{"name": n["name"], "size": n["size"], "on": n["on"], "at": value(n, "at_mm"), "angle": value(n, "angle_deg"), "off": value(n, "off_mm"), "out": value(n, "out_mm", 200),
                         "flange": n.get("flange") or f.get("flange", "PN16")} for n in f.get("nozzles", [])]})
        if "material" in f and f["material"] not in [x.Name for x in ue.get_materials(el) if x]:
            m["problems"].append(f"it isn't of {f['material']}")
        m["problems"] += run_into([el], [ifc.by_id(i) for i in scene()["mesh"] if i != el.id() and i not in piped])
        problems += [f"{f['name']}: {p}" for p in m.pop("problems")]
        rows.append({"vessel": f["name"], **m})
    return not problems, {"vessels": rows, "problems": problems[:12], "found": len(problems), "note": "sizes only: pressure and strength were not calculated"}


def c_equipment_shapes():
    """Each pump, exchanger or machine as the job describes it: metal where its sizes say so and none beside it, every nozzle open, of its size and in its place,
    and nothing running into it."""
    import machinecheck as mk
    rows, problems = [], []
    piped = {e.id() for _, run in built("pipe") for rel in run.IsGroupedBy for e in rel.RelatedObjects}  # the pipe check measures those against everything
    for f, el in built("equipment"):
        verts, tri = fine(el)
        m = mk.measure(frame(f, "at_mm", "direction_deg")(verts), tri, mk.asked(lambda v: value({"v": v}, "v"), f))
        if "material" in f and f["material"] not in [x.Name for x in ue.get_materials(el) if x]:
            m["problems"].append(f"it isn't of {f['material']}")
        m["problems"] += run_into([el], [ifc.by_id(i) for i in scene()["mesh"] if i != el.id() and i not in piped])
        m["problems"] += [] if ifc.schema == "IFC2X3" else mk.class_problems(f, el.is_a(), ue.get_predefined_type(el))
        problems += [f"{f['name']}: {p}" for p in m.pop("problems")]
        rows.append({"equipment": f["name"], **m})
    return not problems, {"equipment": rows, "problems": problems[:12], "found": len(problems), "note": "sizes only: pressure, flow and strength were not calculated"}


def c_platforms():
    """Each platform or walkway as the job describes it: its steel, its deck, a railing of the right height all round except at its openings, ladders with even
    rungs, the right width and reach and a cage where they are high, nothing running into anything, and nothing standing where people climb."""
    import gatecheck as gc
    import platformcheck as pk
    rows, problems, warnings = [], [], []
    for f, el in built("platform"):
        local, parts = frame(f, "at_mm", "direction_deg"), [e for e in ue.get_decomposition(el) if e.Representation]
        base = value(f, "base_mm")
        asked = {"length": value(f, "length_mm"), "width": value(f, "width_mm"), "top": value(f, "top_mm") - base, "deck": value(f, "deck_mm", 30), "bay": value(f, "bay_mm", 4000), "span": value(f, "span_mm", 6000),
                 "joists": value(f, "joists_mm", 1000), "plate": value(f, "base_plate_mm", 20), "railing": value(f, "railing_mm", 1100), **{k: plain_profile(f[k]) for k in ("column", "beam", "joist")},
                 "ladders": [{**q, "at": value(q, "at_mm")} for q in f.get("ladders", [])], "openings": [{**q, "at": value(q, "at_mm"), "width": value(q, "width_mm")} for q in f.get("openings", [])]}
        shapes = [scene()["mesh"][e.id()] for e in parts]
        m = pk.whole([{"name": e.Name, "class": e.is_a(), "verts": local(v_), "faces": t_} for e, (v_, t_) in zip(parts, shapes)], asked)
        if "material" in f:
            m["problems"] += [f"{e.Name} isn't of {f['material']}" for e in parts if f["material"] not in [x.Name for x in ue.get_materials(e) if x]]
        m["problems"] += run_into(parts, parts)
        mine = {e.id() for e in parts}
        for q, (low, high) in zip(asked["ladders"], pk.climbing(asked)):
            names = sorted(ifc.by_id(i).Name or ifc.by_id(i).is_a() for i, (v_, t_) in scene()["mesh"].items() if i not in mine and gc.blocked([(low, high)], local(v_), t_))
            if names:
                m["problems"].append(f"{', '.join(names[:3])} in the way of whoever climbs the ladder at {q['at']:.0f} mm of the {q['side']} side")
        low = sorted(ifc.by_id(i).Name or ifc.by_id(i).is_a() for i in pk.hanging({i: (local(v_), t_) for i, (v_, t_) in scene()["mesh"].items() if i not in mine}, asked))
        warnings += [f"{f['name']}: {n} hangs less than 2 m above its deck" for n in low]
        problems += [f"{f['name']}: {p}" for p in m.pop("problems")]
        rows.append({"platform": f["name"], **m})
    return not problems, {"platforms": rows, "problems": problems[:12], "found": len(problems), **({"warnings": warnings[:12]} if warnings else {}),
                          "note": "sizes only: strength and stability were not calculated"}


def c_racking():
    """Pallet racking as the job describes it: every frame, pair of beams and spacer, the published room round every pallet, aisles as wide as asked, the number of places the
    model itself has room for, and nothing else in a pallet's place, an aisle, a tunnel or the room above the loads."""
    import gatecheck as gc
    import rackingcheck as rk
    rows, problems = [], []
    for f, el in built("pallet_racking"):
        local, parts = frame(f, "at_mm", "direction_deg"), [e for e in ue.get_decomposition(el) if e.Representation]
        want = {"rows": f["rows"], "bays": round(value(f, "bays")), "bay": value(f, "bay_mm"), "aisle": value(f, "aisle_mm"), "levels": [float(res.value(z)) for z in f["levels_mm"]],
                "pallet": tuple(value(f["pallet"], k) for k in ("width_mm", "depth_mm", "height_mm")), "truck": f.get("truck", "reach"), "floor": f.get("floor", True),
                "per_bay": round(value(f, "per_bay")) or None, "frame_depth": value(f, "frame_depth_mm", 1100), "back_gap": value(f, "back_gap_mm", 200), "beam": value(f, "beam_mm", 120),
                "above": value(f, "above_mm", 500), "clear_above": value(f, "clear_above_mm", 500), "tunnels": [{"bay": round(value(t, "bay")), "height": value(t, "height_mm")} for t in f.get("tunnels", [])]}
        shapes = [scene()["mesh"][e.id()] for e in parts]
        m = rk.measure([{"name": e.Name, "class": e.is_a(), "verts": local(v_), "faces": t_} for e, (v_, t_) in zip(parts, shapes)], want)
        said, free, mine = m.pop("problems"), m.pop("free"), {e.id() for e in parts}
        if f"{m['places']} pallet places" not in (el.Description or ""):
            said.append(f"it says {el.Description!r}, there is room for {m['places']} pallets")
        if "lift_mm" in f and want["levels"][-1] > value(f, "lift_mm") - 200 + 0.5:
            said.append(f"its top level is {want['levels'][-1]:.0f} mm up, a truck that lifts {value(f, 'lift_mm'):.0f} serves {value(f, 'lift_mm') - 200:.0f}")
        if "material" in f:
            said += [f"{e.Name} isn't of {f['material']}" for e in parts if f["material"] not in [x.Name for x in ue.get_materials(e) if x]]
        said += run_into(parts, parts)
        low, high = np.array([a for _, a, _ in free], float), np.array([b for _, _, b in free], float)
        where = {"load": "stands where a pallet goes", "aisle": "stands in an aisle", "tunnel": "stands in a tunnel", "above": f"is less than {want['clear_above']:.0f} mm above the highest loads"}
        for i, (v_, t_) in scene()["mesh"].items():
            if i in mine or not len(v_):
                continue
            v_ = local(v_)
            near = np.flatnonzero(((v_.min(0) < high - 1) & (v_.max(0) > low + 1)).all(1))
            for kind in where:
                if any(free[n][0] == kind and gc.blocked([free[n][1:]], v_, t_) for n in near):
                    said.append(f"{ifc.by_id(i).Name or ifc.by_id(i).is_a()} {where[kind]}")
        problems += [f"{f['name']}: {p}" for p in said]
        rows.append({"racking": f["name"], **m})
    return not problems, {"racking": rows, "problems": problems[:12], "found": len(problems),
                          "note": "sizes and published clearances only: strength, floor load and sprinklers were not calculated; the aisle is the job's, check it with the truck's maker"}


def c_conveyors():
    """Every belt and roller conveyor as the job describes it, found again in its mesh: frames, belt or rollers, legs, motor; and nothing in it or where its loads go."""
    import conveyorcheck as cc
    import gatecheck as gc
    rows, problems = [], []
    for f, el in built("conveyor"):
        a, b = (np.array([float(res.value(c)) for c in f[k]]) for k in ("start_mm", "end_mm"))
        way, load = (b - a) / np.linalg.norm(b - a), tuple(value(f["load"], k) for k in ("length_mm", "width_mm", "height_mm"))
        origin = np.array([*a, placement_mm(res.element(f["container"]))[2, 3] + value(f, "base_mm")])
        local = lambda v: (v - origin) @ np.array([[way[0], -way[1], 0], [way[1], way[0], 0], [0, 0, 1]])  # noqa: B023,E731
        top = value(f, "top_mm")
        want = {"kind": f["kind"], "length": float(np.linalg.norm(b - a)), "tops": (top, value(f, "end_top_mm", top)), "width": value(f, "width_mm"), "load": load, "surface": f.get("surface", "smooth"),
                "support": value(f, "support_mm", 2500), "roller": value(f, "roller_mm", 50), "drive": f.get("drive", "end")}
        verts, tri = fine(el)
        m = cc.measure(local(verts), tri, want)
        said = m.pop("problems")
        if "pitch_mm" in f and m["pitch_mm"] and m["pitch_mm"] > value(f, "pitch_mm") + 1:
            said.append(f"its rollers are {m['pitch_mm']:.0f} mm apart, {value(f, 'pitch_mm'):.0f} at most were asked for")
        if (el.ObjectType or "").split()[:1] != [f["kind"].capitalize()]:
            said.append(f"it calls itself {el.ObjectType!r}")
        if "material" in f and f["material"] not in [x.Name for x in ue.get_materials(el) if x]:
            said.append(f"it isn't of {f['material']}")
        said += run_into([el], [ifc.by_id(i) for i in scene()["mesh"] if i != el.id()])
        rise = np.arctan2(want["tops"][1] - top, want["length"])
        c, s = np.cos(rise), np.sin(rise)
        box = ([0, -want["width"] / 2, 0], [want["length"] / c, want["width"] / 2, load[2]])
        for i, (v_, t_) in scene()["mesh"].items():
            if i != el.id() and len(v_) and gc.blocked([box], (local(v_) - [0, 0, top]) @ np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]]), t_):
                said.append(f"{ifc.by_id(i).Name or ifc.by_id(i).is_a()} is in the way of its loads, {load[2]:.0f} mm high")
        problems += [f"{f['name']}: {p}" for p in said]
        rows.append({"conveyor": f["name"], **m})
    return not problems, {"conveyors": rows, "problems": problems[:12], "found": len(problems), "note": "sizes only: drive power, belt pull, speed and strength were not calculated"}


def c_cranes():
    """Every overhead crane as the job describes it, found again in its mesh; its runway held at every support; and nothing where the bridge goes."""
    import cranecheck as kc
    import framing
    import gatecheck as gc
    rows, problems = [], []
    for f, el in built("overhead_crane"):
        a, b = (np.array([float(res.value(c)) for c in f[k]]) for k in ("start_mm", "end_mm"))
        way, origin = (b - a) / np.linalg.norm(b - a), np.array([*a, placement_mm(res.element(f["container"]))[2, 3]])
        local = lambda v: (v - origin) @ np.array([[way[0], -way[1], 0], [way[1], way[0], 0], [0, 0, 1]])  # noqa: B023,E731
        size = framing.section(f["runway"] if isinstance(f["runway"], str) else {k.removesuffix("_mm"): v_ if k == "shape" else float(res.value(v_)) for k, v_ in f["runway"].items()})
        many = lambda k: [float(res.value(x)) for x in f[k]] if k in f else None  # noqa: B023,E731
        want = {"length": float(np.linalg.norm(b - a)), "span": value(f, "span_mm"), "rail_top": value(f, "rail_top_mm"), "girders": int(f.get("girders", 1)), "supports": many("supports_mm"),
                "approach": many("approach_mm") or (1000, 1000), "girder": many("girder_mm"), "depth": size["depth"], "width": size["width"], "stop": 150.0,
                "face": value(f["bracket"], "face_mm") if "bracket" in f else None, **{k: value(f, k + "_mm") if k + "_mm" in f else None for k in ("hook_top", "hook_at", "at", "wheelbase")}}
        line = [e for e in ifc.by_type("IfcElementAssembly") if e.Name == f"{f['name']} runway" and e.ObjectType == "Crane runway"]
        mine = [p for e in line for r in e.IsDecomposedBy for p in r.RelatedObjects]
        sort = lambda e: "rail" if e.ObjectType == "Crane rail" else "stop" if e.ObjectType == "Crane stop" else "bracket" if " bracket " in e.Name else "beam"  # noqa: E731
        parts = {k: [(local(fine(e)[0]), fine(e)[1]) for e in mine if sort(e) == k] for k in ("beam", "rail", "stop", "bracket")}
        own = {el.id(), *(e.id() for e in mine)}
        others = {i: (local(v_), t_) for i, (v_, t_) in scene()["mesh"].items() if i not in own and len(v_)}
        verts, tri = fine(el)
        m = kc.bridge(local(verts), tri, want)
        says = f"Overhead crane, {value(f, 'capacity_t'):g} t" if "capacity_t" in f else "Overhead crane"
        said = ([] if el.ObjectType == says else [f"it says {el.ObjectType!r}, expected {says!r}"]) + m["problems"] + kc.runway(parts, [(ifc.by_id(i).Name, mesh) for i, mesh in others.items()], want)
        for i, (v_, t_) in others.items():
            if gc.blocked([m["free"]], v_, t_):
                e, (lo, hi) = ifc.by_id(i), m["free"]
                said.append(f"{e.Name or e.is_a()} is where the crane goes: {hi[2] - lo[2]:.0f} mm from the rails up, {lo[1]:.0f} to {hi[1]:.0f} mm across, have to stay free")
        said += run_into([el, *mine], [ifc.by_id(i) for i in others])
        x0, y0, x1, y1 = m["hook"]
        under = sorted(ifc.by_id(i).Name or "" for i, (v_, t_) in others.items() if gc.blocked([((x0, y0, m["hook_top"]), (x1, y1, want["rail_top"]))], v_, t_))
        problems += [f"{f['name']}: {p}" for p in said]
        rows.append({"crane": f["name"], "hook_lifts_to_mm": round(m["hook_top"]), "hook_reaches_mm": [round(x1 - x0), round(y1 - y0)], "top_mm": round(m["top"]),
                     **({"higher_than_the_hook": under[:8]} if under else {})})
    return not problems, {"cranes": rows, "problems": problems[:12], "found": len(problems), "note": "sizes only: strength, deflection and wheel loads were not calculated"}


def c_cable_trays():
    return c_ducts("cable_tray")


def duct_wanted(f):
    """One duct or cable tray of the job in numbers, world mm, as ductcheck.py takes it."""
    tray, floor = f["op"] == "cable_tray", placement_mm(res.element(f["container"]))[2, 3]
    wide = value(f, "diameter_mm") if "diameter_mm" in f else value(f, "width_mm")
    return {"kind": "tray" if tray else "round duct" if "diameter_mm" in f else "duct", "points": [np.array([float(res.value(c)) for c in p]) + [0, 0, floor] for p in f["path_mm"]],
            "width": wide, "height": wide if "diameter_mm" in f else value(f, "height_mm", 100), "radius": value(f, "radius_mm", 300 if tray else 150), "sheet": 1.5 if tray else value(f, "sheet_mm", 1),
            "rungs": value(f, "rungs_mm", 300), "spacing": value(f, "support_mm", 1500 if tray else 2500), "hang_from": value(f, "hang_from_mm") + floor if "hang_from_mm" in f else None}


def c_duct_list():
    """ducts.csv against the pieces in the model."""
    import csv

    import ductcheck as dk
    runs = {}
    for f, system in [*built("duct"), *built("cable_tray")]:
        runs[f["name"]] = {"want": duct_wanted(f), "pieces": [fine(e) for r in system.IsGroupedBy for e in r.RelatedObjects],
                           "hangers": sum(1 for e in ifc.by_type("IfcDiscreteAccessory") if (e.Name or "").startswith(f["name"] + " hanger "))}
    with open(folder / "ducts.csv", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    problems = dk.list_problems(rows, runs)
    return not problems, {"rows": len(rows), "problems": problems[:12], "found": len(problems)}


def duct_runs():
    """{a system's guid: what ductcheck.on_plan() takes} of every duct and cable tray in the model; "want" is None for those that this job didn't make."""
    asked, runs = {s.GlobalId: f for f, s in [*built("duct"), *built("cable_tray")]}, {}
    for s in ifc.by_type("IfcSystem"):
        els = [e for r in s.IsGroupedBy for e in r.RelatedObjects if e.is_a("IfcElement") and e.Representation]
        kinds = [next((k for k in ("IfcDuct", "IfcCableCarrier") if e.is_a().startswith(k) or (of := ue.get_type(e)) is not None and of.is_a().startswith(k)), None) for e in els]
        if any(kinds):
            runs[s.GlobalId] = {"name": " ".join((s.Name or "").split()), "meshes": [fine(e) for e, k in zip(els, kinds) if k], "tray": "IfcCableCarrier" in kinds,
                                "want": duct_wanted(asked[s.GlobalId]) if s.GlobalId in asked else None}
    return runs


def c_duct_plans():
    """Ducts and cable trays on the plans: dashed above the cut where they are and nowhere else, each with its name, its size and the height of its underside,
    visible on the rendered sheet and clear of other words."""
    import drawcheck as dc
    import ductcheck as dk
    import pipeplancheck as pk
    import schedulecheck as sd
    runs, problems, rows = duct_runs(), [], []
    levels = sorted(placement_mm(st)[2, 3] for st in ifc.by_type("IfcBuildingStorey"))
    for plan in sheets["plans"]:
        floor = placement_mm(ifc.by_guid(plan["storey"]))[2, 3]
        top = min((z for z in levels if z > floor + 1), default=np.inf)
        root, dims = plan["root"], dc.dims(plan["root"])
        kept = next((v.get("no_height", []) for v in native["drawings"]["views"] if v["name"] == plan["name"]), [])
        words = [d["box"] for d in dims] + dc.room_labels(plan["group"]) + [(t["at"], t["r"], t["r"], np.array([1.0, 0.0])) for t in sd.tags(root)]
        words += [t["box"] for k in ("pipe", "valve", "height", "equipment", "pit") for t in pk.labels(root, k)]
        wrong = dk.on_plan(root, runs, plan["cut"], floor, top, plan["place"], words, [piece for d in dims for piece in zip(d["line"], d["line"][1:])], kept, sheets["scale"] <= 200)
        found = pk.labels(root, "duct") + pk.labels(root, "underside")
        drawn = {**pk.beams(root, "overduct", "line"), **pk.beams(root, "overtray", "line")}
        if plan["px"]:
            wrong += [f"{runs[g]['name']}: its dashed outline is in the file but not visible on the rendered sheet" for g, r in drawn.items()
                      if g in runs and pk.ink(sheets["gray"], plan["px"], pk.along(r)[0]) < 0.4]
            wrong += [f"the label {t['text']!r} can't be read on the rendered sheet" for t in found if not 0.04 < pk.word_ink(sheets["gray"], plan["px"], t["box"]) < 0.7]
        rows.append({"view": plan["name"], "dashed": len(drawn), "labels": [t["text"] for t in found]})
        problems += [f"{plan['name']}: {p_}" for p_ in wrong]
    return not problems, {"rows": rows, "problems": problems[:12], "found": len(problems)}


def c_ducts(op="duct"):
    """Every duct (or cable ladder) as the job describes it, cut across again and again along its way: its size and sheet, no gaps, rungs and hangers; and nothing in it."""
    import re

    import ductcheck as dk
    rows, problems = [], []
    for f, system in built(op):
        tray, want = op == "cable_tray", duct_wanted(f)
        els = [e for r in system.IsGroupedBy for e in r.RelatedObjects]
        hung = [e for e in ifc.by_type("IfcDiscreteAccessory") if re.fullmatch(re.escape(f["name"]) + r" hanger \d+", e.Name or "")]
        m = dk.measure([fine(e) for e in els], [fine(e) for e in hung], want)
        said = m.pop("problems")
        kind = "IfcCableCarrier" if tray else "IfcDuct"
        odd = [e.Name for e in els if not (e.is_a(kind + "Segment") or e.is_a(kind + "Fitting") or (of := ue.get_type(e)) is not None and of.is_a().startswith(kind))]
        said += [f"{name} isn't a {'cable carrier' if tray else 'duct'} piece" for name in odd]
        if "material" in f and any(f["material"] not in [x.Name for x in ue.get_materials(e) if x] for e in els):
            said.append(f"it isn't of {f['material']}")
        mine = {e.id() for e in [*els, *hung]}
        said += run_into(hung, [ifc.by_id(i) for i in scene()["mesh"] if i not in mine])
        for i, (verts, faces) in scene()["mesh"].items():
            at = dk.inside(verts, faces, want) if i not in mine else None
            if at is not None:
                said.append(f"{ifc.by_id(i).Name or ifc.by_id(i).is_a()} is in it, {at:.0f} mm along")
        for e in els:
            stored = quantities_si(ifc, e).get(f"Qto_{e.is_a()[3:]}BaseQuantities", {}).get("Length")
            if stored and abs(stored[0] * 1000 - dk.length(fine(e), want)) > 2:
                said.append(f"{e.Name} is {dk.length(fine(e), want):.0f} mm long, its quantities say {stored[0] * 1000:.0f}")
        problems += [f"{f['name']}: {p}" for p in said]
        rows.append({"run": f["name"], **m})
    return not problems, {"runs": rows, "problems": problems[:12], "found": len(problems), "note": "sizes only: air flow, pressure loss, cable fill and strength were not calculated"}


def c_pipe_racks():
    """Each pipe rack as the job describes it: every column, base plate, beam, stringer and brace where the job's sizes put it, nothing missing, nothing extra,
    and no two running into each other. What is free under its lowest beam is told; strength isn't looked at."""
    import rackcheck as rc
    rows, problems = [], []
    for f, el in built("pipe_rack"):
        local, parts = frame(f, "at_mm", "direction_deg"), [e for e in ue.get_decomposition(el) if e.Representation]
        shapes = [scene()["mesh"][e.id()] for e in parts]
        m = rc.measure([{"name": e.Name, "class": e.is_a(), "kind": ue.get_predefined_type(e), "verts": local(v_), "faces": t_} for e, (v_, t_) in zip(parts, shapes)], rack_sizes(f))
        if "material" in f:
            m["problems"] += [f"{e.Name} isn't of {f['material']}" for e in parts if f["material"] not in [x.Name for x in ue.get_materials(e) if x]]
        m["problems"] += run_into(parts, parts)
        problems += [f"{f['name']}: {p}" for p in m.pop("problems")]
        rows.append({"rack": f["name"], **m})
    return not problems, {"racks": rows, "problems": problems[:12], "found": len(problems), "note": "sizes only: strength and stability were not calculated"}


def c_rack_lines():
    """The lines of every rack_lines step, measured on the rack: each rests on the beams of its level, in the order asked, from where to where, clear of the columns,
    with room between its flanges and the next pipe, and spans no more than such a pipe takes."""
    import rackcheck as rc
    racks, runs = {f["as"]: (f, el) for f, el in built("pipe_rack") if "as" in f}, {f["name"]: s for f, s in built("pipe")}
    rows, problems = [], []
    for f in of_kind("rack_lines"):
        rack, el = racks[str(f["rack"])[1:]]
        local, sizes = frame(rack, "at_mm", "direction_deg"), rack_sizes(rack)
        of = lambda kind: [local(scene()["mesh"][e.id()][0]) for e in ue.get_decomposition(el) if e.is_a(kind)]  # noqa: E731, B023
        beyond, length = value(f, "beyond_mm", 500), sum(sizes["bays"])
        asked = {"level": sizes["levels"][f["level"] - 1], "flange": f.get("flange", "PN16"),
                 "lines": [{"name": x["name"], "size": x["size"], "from": value(x, "from_mm", -beyond), "to": value(x, "to_mm", length + beyond)} for x in f["lines"]],
                 **{k: value(f, s) for k, s in (("first", "first_mm"), ("spacing", "spacing_mm"), ("most", "most_span_mm")) if s in f}}
        pipes = {}
        for x in f["lines"]:
            straight = [e for rel in (runs[x["name"]].IsGroupedBy if x["name"] in runs else ()) for e in rel.RelatedObjects if e.is_a("IfcFlowSegment")]
            if straight:
                pipes[x["name"]] = np.concatenate([local(fine(e)[0]) for e in straight])
        m = rc.lines(of("IfcColumn"), of("IfcBeam"), pipes, asked)
        problems += [f"{rack['name']} level {f['level']}: {p}" for p in m["problems"]]
        rows.append({"rack": rack["name"], "level": f["level"], "lines": m["lines"]})
    return not problems, {"levels": rows, "problems": problems[:12], "found": len(problems)}


def c_ramps():
    """Each ramp as the job describes it: the slope, width and thickness of every run, every landing's height and size, and clear
    headroom over all of it. A ramp that is hard with a wheelchair, or whose top meets no floor or only part of its door, is a warning."""
    import elementcheck as ec
    import rampcheck as rp
    rows, problems, warnings = [], [], []
    rails = {}
    for f, el in built("railing"):
        if "on" in f:
            rails.setdefault(res.element(f["on"]).GlobalId, set()).add(f["side"])
    for f, el in built("ramp"):
        name, (asked, local) = f["name"], ramp_asked(f)
        verts, tri, own = solids(el, local)
        m = rp.walk(verts, tri, **asked)
        parts = ue.get_parts(el)
        if sum(p.is_a("IfcRampFlight") for p in parts) != m["runs"] or sum(p.is_a("IfcSlab") and p.PredefinedType == "LANDING" for p in parts) != m["landings"]:
            m["problems"].append(f"the model doesn't hold {m['runs']} run(s) and {m['landings']} landing(s)")
        problems += [f"{name}: {p}" for p in m.pop("problems")]
        for p in (p for p in parts if p.is_a("IfcRampFlight") and job["outputs"].get("quantities") is True):
            stored = quantities_si(ifc, p).get("Qto_RampFlightBaseQuantities", {})
            for k, x in rp.sizes(*scene()["mesh"][p.id()]).items():
                if k not in stored or abs(stored[k][0] - x) > 0.002 * x:
                    problems.append(f"{p.Name}: its {k} is {stored[k][0]:.3f} in the model, {x:.3f} measured" if k in stored else f"{p.Name}: the model doesn't say its {k}")
        points, others, doors, ifc_walls = rp.points(**asked), {}, {}, {}
        lo, hi = (np.array([g(p[k] for p in points) for k in "xy"]) for g in (min, max))
        for e in scene()["elements"]:
            if e.id() in own or e.is_a("IfcRailing") or e.is_a("IfcSpace"):
                continue
            w = local(scene()["mesh"][e.id()][0])
            if np.all(w.max(0)[:2] > lo - 900) and np.all(w.min(0)[:2] < hi + 900):
                called = f"{e.Name or e.is_a()} ({e.GlobalId})" if (e.Name or e.is_a()) in {**others, **doors} else e.Name or e.is_a()
                (doors if e.is_a("IfcDoor") else others)[called] = (w, scene()["mesh"][e.id()][1])
                ifc_walls[called] = e.is_a("IfcWall")
        room, least = ec.headroom_at(points, {**{k: x for k, x in others.items() if x[0][:, 2].max() > 1}, f"{name} itself": (verts, tri)}), value(f, "min_headroom_mm", 2000)
        low = ec.too_low(room, least)
        room.pop("by_tread")
        if low:
            problems.append(f"{name}: less than {least:.0f} mm of headroom over {rp.part(low[0], m['runs'])}" + (f" to {rp.part(low[1], m['runs'])}" if low[1] != low[0] else "")
                            + (f"; {rp.part(room.pop('tread'), m['runs'])} runs into {room['over']!r}: move the ramp" if room["min_mm"] == 0 else
                               f"; the least is {room['min_mm']:.0f} mm, under {room['over']!r}"))
        room.pop("tread", None)
        to = rp.arrival(others, doors, **asked)
        if to["floor"] is None and to["door"] is None:
            warnings.append(f"{name}: no floor or door level with its top within 600 mm of it ({asked['height']:.0f} mm up)")
        elif to["floor"] is None:
            warnings.append(f"{name}: no floor behind {to['door']} is level with its top ({asked['height']:.0f} mm up)")
        closed = None if to["door"] else rp.blocked({k: x for k, x in others.items() if ifc_walls.get(k)}, **asked)
        if closed:
            warnings.append(f"{name}: it ends at {closed}, which has no door there")
        if to["door"] and to["in_front_mm"] < to["of_mm"] - 5:
            warnings.append(f"{name}: only {to['in_front_mm']} of the {to['of_mm']} mm of {to['door']} are in front of its top")
        warnings += [f"{name}: {w}" for w in rp.hard_going(**asked, rails=len(rails.get(el.GlobalId, ())))]
        rows.append({"ramp": name, **m, "headroom": room, "leads_to": to})
    return not problems, {"ramps": rows, "problems": problems[:12], **({"warnings": warnings[:12]} if warnings else {})}


def c_ramp_plans():
    """Ramps on the plans: every run on its own storey's plan has an arrow straight up its slope that says how steep it is, visibly."""
    import pipeplancheck as pk
    import rampcheck as rp
    runs = [e for e in [*ifc.by_type("IfcRampFlight"), *(r for r in ifc.by_type("IfcRamp") if r.Representation)] if e.id() in scene()["mesh"]]
    problems, rows = [], []
    for plan in sheets["plans"]:
        mine = {e.GlobalId: (e.Name or e.is_a(), scene()["mesh"][e.id()]) for e in runs if getattr(storey_of(e), "GlobalId", None) == plan["storey"] and sloping(scene()["mesh"][e.id()])}
        found = rp.arrows(plan["root"])
        wrong = rp.arrow_problems(found, mine, plan["place"], plan["cut"])
        if plan["px"]:
            wrong += [f"{mine[g][0]}: its arrow is in the file but not visible on the rendered sheet" for g, a in found.items() if g in mine
                      and pk.ink(sheets["gray"], plan["px"], [a["line"][0] + (a["line"][1] - a["line"][0]) * t for t in (*np.linspace(0.02, 0.2, 9), *np.linspace(0.8, 0.98, 9))]) < 0.6]
        rows.append({"view": plan["name"], "arrows": len(found)})
        problems += [f"{plan['name']}: {p_}" for p_ in wrong]
    return not problems, {"rows": rows, "problems": problems[:12], "found": len(problems)}


def dug_or_bunded():
    return [e for e in ifc.by_type("IfcElementAssembly") if e.ObjectType in ("Pit", "Trench", "Bund", "Loading dock", "Platform", "Pallet racking") and storey_of(e) and any(p.is_a("IfcWall") or p.ObjectType in ("Deck", "Rack frame") for p in ue.get_parts(e))]


def c_pit_names():
    """Pits, trenches, bunds, docks and platforms on the plans: each has its name once on its own storey's plan, with its measured depth, height or size, in or beside it and readable."""
    import drawcheck as dc
    import pipeplancheck as pk
    import pitcheck as pc
    import schedulecheck as sd
    problems, rows, warnings = [], [], []
    recorded = {v["name"]: v.get("no_pit", []) for v in native["drawings"]["views"]}
    for plan in sheets["plans"]:
        mine = [e for e in dug_or_bunded() if storey_of(e).GlobalId == plan["storey"]]
        want = pc.plan_names([{"guid": e.GlobalId, "name": e.Name, "kind": e.ObjectType, "says": e.Description, "way": placement_mm(e)[:2, 0],
                               "parts": [as_item(p) for p in ue.get_parts(e) if p.is_a("IfcWall") or p.ObjectType in ("Deck", "Rack frame") or p.is_a("IfcSlab") and p.ObjectType != "Dock canopy"]} for e in mine], plan["place"])
        for g, w in want.items():
            if sheets["scale"] > 200:
                w["wanted"] = False
            elif g in recorded.get(plan["name"], []):
                w["wanted"] = False
                warnings.append(f"{plan['name']}: no room for {w['text']!r}")
        found, dims = pk.labels(plan["root"], "pit"), dc.dims(plan["root"])
        words = [d["box"] for d in dims] + dc.room_labels(plan["group"]) + [t["box"] for k in ("pipe", "valve", "height", "equipment") for t in pk.labels(plan["root"], k)]
        words += [(t["at"], t["r"], t["r"], np.array([1.0, 0.0])) for t in sd.tags(plan["root"])]
        wrong = pk.label_problems(found, want, None, None, None, words, [piece for d in dims for piece in zip(d["line"], d["line"][1:])], from_words=True)
        if plan["px"]:
            wrong += [f"{t['text']!r} can't be read on the rendered sheet" for t in found if not 0.04 < pk.word_ink(sheets["gray"], plan["px"], t["box"]) < 0.7]
        rows.append({"view": plan["name"], "names": [t["text"] for t in found]})
        problems += [f"{plan['name']}: {p_}" for p_ in wrong]
    return not problems, {"rows": rows, "problems": problems[:12], "found": len(problems), **({"warnings": warnings[:12]} if warnings else {})}


def sloping(mesh):
    """Does the top of this climb like a ramp's (between 1 in 125 and 1 in 3)?"""
    t = mesh[0][mesh[1]]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    tilt = np.hypot(n[:, 0], n[:, 1]) / np.maximum(n[:, 2], 1e-9)
    return bool(np.any((n[:, 2] > 1) & (tilt > 0.0081) & (tilt < 0.299)))


def c_columns():
    """Each column as the job describes it: where it stands, its height, its section and which way it is turned."""
    return members("column", lambda f: (frame(f, "at_mm", "rotation_z_deg"), value(f, "height_mm"), None))


def c_beams():
    """Each beam as the job describes it: its line, the height of its top, its section, and what its ends rest on (told, not
    judged: a cantilever's end is free)."""
    def where(f):
        a, b = (np.array([*(float(res.value(c)) for c in f[k]), 0.0]) for k in ("start_mm", "end_mm"))
        floor = placement_mm(res.element(f["container"]))[2, 3]
        a[2], b[2] = floor + value(f, "top_mm"), floor + value(f, "end_top_mm" if "end_top_mm" in f else "top_mm")
        flat, long = float(np.hypot(*(b - a)[:2])), float(np.linalg.norm(b - a))
        along = (b - a) / long
        left = np.array([-along[1], along[0], 0.0]) * long / flat
        up = np.cross(along, left)
        plumb = f.get("cut", "plumb" if f.get("kind") == "rafter" else "square") == "plumb"
        lean = float(b[2] - a[2]) / flat if plumb else 0.0
        return (lambda verts: (verts - a) @ np.stack([left, up, along], 1)), long, {
            "start": a, "along": along, "length": long, "lean": lean, "down": lambda deep: np.array([0, 0, -deep * long / flat]) if plumb else -up * deep}
    return members("beam", where)


def members(op, where):
    import framecheck as fc
    rows, problems, loose = [], [], []
    made = built(op)
    boxes = {i: (m[0].min(0), m[0].max(0)) for i, m in scene()["mesh"].items()} if op == "beam" else {}
    for f, el in made:
        verts, tri = scene()["mesh"][el.id()]
        said = f["profile"] if isinstance(f["profile"], str) else {k.removesuffix("_mm"): x if k == "shape" else float(res.value(x))
                                                                    for k, x in f["profile"].items()}
        local, long, line = where(f)
        depth = fc.expected(said)[1]
        m = fc.member(local(verts) + ([0, depth / 2, 0] if line else [0, 0, 0]), tri, said, long, line["lean"] if line else 0.0)
        kind = f.get("kind", op).upper()
        if not el.is_a({"RAFTER": "IfcMember", "BRACE": "IfcMember"}.get(kind, f"Ifc{op.capitalize()}")) or ue.get_predefined_type(el) != kind:
            m["problems"].append(f"is {el.is_a()} {ue.get_predefined_type(el)}, not a {kind.lower()}")
        if "material" in f and f["material"] not in [x.Name for x in ue.get_materials(el) if x]:
            m["problems"].append(f"isn't of {f['material']}")
        if job["outputs"].get("quantities"):
            stored = quantities_si(ifc, el).get(f"Qto_{el.is_a()[3:]}BaseQuantities", {}).get("Length")
            if stored and abs(stored[0] * 1000 - m["length_mm"]) > 1:
                m["problems"].append(f"its length is stored as {stored[0]:.3f} m, measured {m['length_mm'] / 1000:.3f} m")
        if line:
            lo, hi = (g(axis=0) for g in (verts.min, verts.max))
            near = {i: scene()["mesh"][i] for i, (a, b) in boxes.items()
                    if i != el.id() and np.all(a <= hi + 20) and np.all(b >= lo - 20)}
            held = [ifc.by_id(i).Name or ifc.by_id(i).is_a() if i is not None else None
                    for i in fc.ends({**line, "down": line["down"](depth), "width": fc.expected(said)[0], "depth": depth}, near)]
            m["rests_on"] = held
            loose += [f"{f['name']} ({end})" for end, h in zip(("start", "end"), held) if h is None]
        problems += [f"{f['name']} {p}" for p in m.pop("problems")]
        rows.append({op: f["name"], "profile": f["profile"], **m})
    return not problems, {f"{op}s": rows[:60], "checked": len(made), "problems": problems[:12], **({"free_ends": loose[:20]} if loose else {})}


def c_railings():
    """Each railing as the job describes it: its rail's height all along it, no wide gap, and every post and baluster
    standing on a step or a floor."""
    import railcheck as rl
    rows, problems = [], []
    stairs, ramps = ({el.GlobalId: f for f, el in built(k)} for k in ("stair", "ramp"))
    for f, el in built("railing"):
        verts, tri = scene()["mesh"][el.id()]
        rail, gap = value(f, "height_mm", 1000), value(f, "gap_mm", 100)
        if "on" in f and res.element(f["on"]).GlobalId in ramps:
            import rampcheck as rp
            asked, local = ramp_asked(ramps[res.element(f["on"]).GlobalId])
            m = rp.railing(local(verts), tri, f["side"], rail, gap, f.get("leave_top_landing_open", False), **asked)
        elif "on" in f:
            s = stairs[res.element(f["on"]).GlobalId]
            height, width = value(s, "height_mm"), value(s, "width_mm")
            risers = int(value(s, "risers")) if "risers" in s else int(np.ceil(height / 180 - 1e-9))
            aside = {"left": width / 2, "right": -width / 2}.get(s.get("align"), 0.0)
            m = rl.on_stair(frame(s, "start_mm", "direction_deg")(verts) - [0, aside, 0], tri, risers, height, value(s, "going_mm", 280),
                            width, numbers(s, "landings"), f["side"], rail, gap)
        else:
            floor = placement_mm(res.element(f["container"]))[2, 3] + value(f, "base_mm")
            path = [[float(res.value(c)) for c in p] for p in f["path_mm"]]
            m = rl.along_path(verts - [0, 0, floor], tri, path, f.get("closed", False), rail, gap)
            bare = rl.unsupported(verts, tri, {e.id(): scene()["mesh"][e.id()] for e in scene()["elements"] if e.id() != el.id()})
            if bare:
                m["problems"].append(f"{len(bare)} of its posts and balusters stand on nothing, the first at ({bare[0][0]}, {bare[0][1]}): "
                                     "move path_mm onto the floor, 50 mm or more from its edge")
        if job["outputs"].get("quantities"):
            stored = quantities_si(ifc, el).get("Qto_RailingBaseQuantities", {}).get("Length")
            if stored is None and job["outputs"]["quantities"] is True:
                m["problems"].append("its length is missing from the quantities")
            elif stored and abs(stored[0] * 1000 - m["length_mm"]) > 0.02 * m["length_mm"] + 5:
                m["problems"].append(f"its length is stored as {stored[0]:.3f} m, measured {m['length_mm'] / 1000:.3f} m")
        problems += [f"{f['name']}: {p}" for p in m.pop("problems")]
        rows.append({"railing": f["name"], **m})
    return not problems, {"railings": rows, "problems": problems[:12]}


def c_roofs():
    """Each roof as the job describes it: one slab thickness over every point of the building, at the asked pitch,
    thickness and overhang. Anything that sticks through it is a warning."""
    import elementcheck as ec
    import shapely
    rows, problems, warnings = [], [], []
    rings, of_dormers = dormer_rings(), dormer_parts()
    for f, el in built("roof"):
        local = frame(f, "corner_mm", "rotation_z_deg")
        verts, tri, own = solids(el, local, without=of_dormers)
        changed = shapely.union_all([shapely.Polygon(local(np.array([[*p, 0.0] for p in ring]))[:, :2]).buffer(8) for _, ring in rings]) if rings else None  # measured there by c_dormers
        length, width = (float(res.value(c)) for c in f["size_mm"])
        m = ec.roof(verts, tri, f["shape"], length, width, value(f, "pitch_deg"), value(f, "thickness_mm"),
                    value(f, "overhang_mm"), ridge=f.get("ridge"), low_side=f.get("low_side"), wings=numbers(f, "wings"),
                    skip=(lambda x, y: changed.contains(shapely.Point(x, y))) if rings else None)  # noqa: B023
        problems += [f"{f['name']}: {p}" for p in m.pop("problems")]
        mine, rest = [e for e in scene()["elements"] if e.id() in own], [e for e in scene()["elements"] if e.id() not in own and e.GlobalId not in of_dormers]
        hits = scene()["tree"].clash_intersection_many(mine, rest, tolerance=0.001, check_all=True) if rest else []
        through = sorted({ifc.by_id(i).Name or str(i) for h in hits for i in (h.a.id(), h.b.id()) if i not in own})
        if through:
            warnings.append(f"{f['name']}: these stick into the roof: {', '.join(through[:8])}")
        if job["outputs"].get("quantities"):  # sizes along the slope, as the mesh has them
            for p in (p for p in ue.get_parts(el) if p.GlobalId not in of_dormers):
                qto = {k: q[0] for k, q in quantities_si(ifc, p).get("Qto_SlabBaseQuantities", {}).items()}
                if not qto:
                    continue  # outputs.quantities selected other elements
                pv, pt = scene()["mesh"][p.id()]
                n = np.cross(pv[pt[:, 1]] - pv[pt[:, 0]], pv[pt[:, 2]] - pv[pt[:, 0]]) / 2e6
                size = np.linalg.norm(n, axis=1)
                top = n[:, 2] > 0.01 * np.maximum(size, 1e-12)
                faces = n / np.maximum(size, 1e-12)[:, None]
                top &= np.abs(faces @ faces[np.argmax(size)]) > 0.999  # the low edge of a hole cut square through it faces up too
                want = {"NetArea": float(size[top].sum())}
                if want["NetArea"] and not p.HasOpenings:
                    want["GrossArea"] = want["NetArea"]
                    want["Depth"] = value(f, "thickness_mm") / 1000
                    want["Perimeter"] = ec.rim(pv, pt[top]) / 1000
                    if f["shape"] != "hip" and not f.get("wings"):  # a rectangle
                        want["Length"] = want["GrossArea"] / max(qto.get("Width", 0), 1e-9)
                bad = {k: (round(qto.get(k, 0), 3), round(w, 3)) for k, w in want.items() if abs(qto.get(k, 0) - w) > 0.005 * w}
                if bad:
                    problems.append(f"{p.Name}: quantities don't fit its sloping surface (stored, measured): {bad}")
        rows.append({"roof": f["name"], "planes": len(own), **m})
    return not problems, {"roofs": rows, "problems": problems[:12], **({"warnings": warnings[:12]} if warnings else {})}


def slab_under(host, at):
    """The host's sloping slab (or the host itself) that lies over this point on plan."""
    import dormercheck as dk
    import elementcheck as ec
    for p in ue.get_parts(host) or [host]:
        mesh = fine(p, openings=False)
        if p.is_a("IfcSlab") and len(mesh[1]) and len(ec.vertical_hits(*mesh, at[0] + 0.11, at[1] + 0.13)) >= 2 and dk.sloping(*mesh):
            return p
    raise ValueError(f"no sloping slab of {host.Name} at {at}")


def dormer_asked(f):
    """A dormer feature as dormercheck takes it."""
    return {"at": [float(res.value(c)) for c in f["at_mm"]], "shape": f.get("shape", "gable"), "width": value(f, "width_mm"), "glass": (value(f, "window_width_mm"), value(f, "window_height_mm")),
            "sill": value(f, "sill_mm", 150), "head": value(f, "head_mm", 100), "wall": value(f, "wall_mm", 150), "overhang": value(f, "overhang_mm", 150),
            "pitch": value(f, "pitch_deg") if "pitch_deg" in f else None}


def dormer_rings():
    """[(the slab it is in, its outline on plan in world mm)] of every dormer and roof window the job asks for."""
    import dormercheck as dk
    out = []
    for op in ("dormer", "roof_window"):
        for f, _ in built(op):
            at = [float(res.value(c)) for c in f["at_mm"]]
            slab = slab_under(res.element(f["host"]), at)
            mesh = fine(slab, openings=False)
            out.append((slab, dk.footprint(mesh, **dormer_asked(f)) if op == "dormer" else dk.window_footprint(mesh, at, value(f, "width_mm"), value(f, "height_mm"))))
    return out


def dormer_parts():
    """{GlobalId: what it is} of everything the job's dormers are made of."""
    return {g: k for d in native.get("dormers", {}).values() if "roofs" in d for k, v_ in d.items() if k not in ("slab", "hole") for g in (v_ if isinstance(v_, list) else [v_])} | {
        el.GlobalId: "front" for _, el in built("dormer")}


def c_dormers():
    """Each dormer as the job describes it: one layer of roof everywhere, its own slopes over it and the main one round it, walls that close it against
    both, its window where it belongs. What still runs through its hole (rafters, a wall below) is a warning."""
    import dormercheck as dk
    rows, problems, warnings = [], [], []
    slopes = {e.GlobalId: fine(e) for e in ifc.by_type("IfcSlab") if e.id() in scene()["mesh"] and dk.sloping(*scene()["mesh"][e.id()])}
    mine = set(dormer_parts())
    for f, front in built("dormer"):
        asked, made, name = dormer_asked(f), native["dormers"][front.GlobalId], f["name"]
        slab = slab_under(res.element(f["host"]), asked["at"])
        whole = fine(slab, openings=False)
        row, wrong = dk.dormer(whole, slopes, {"front": fine(front), "left": fine(ifc.by_guid(made["left"])), "right": fine(ifc.by_guid(made["right"]))},
                               fine(ifc.by_guid(made["window"])), **asked)
        problems += [f"{name}: {p}" for p in wrong]
        rest = {(e.Name or e.is_a()): fine(e) for e in scene()["elements"] if e.GlobalId not in mine and e != slab and not e.is_a("IfcSpace")}
        cut = dk.crossing(whole, asked["at"], rest, dk.footprint(whole, **{**asked, "overhang": 0}), asked["sill"] + asked["glass"][1])
        warnings += [f"{name}: {', '.join(cut[:6])} still run{'s' if len(cut) == 1 else ''} through it"] if cut else []
        rows.append({"dormer": name, "in": slab.Name, **row})
    warnings += [f"{n} has quantities from another program that are from before the hole" for n in native.get("old_quantities", [])]
    return not problems, {"dormers": rows, "problems": problems[:12], **({"warnings": warnings[:12]} if warnings else {})}


def c_roof_windows():
    """Each roof window lies in its slope, where and as large as asked, in a hole of its own size."""
    import dormercheck as dk
    rows, problems, warnings = [], [], []
    for f, el in built("roof_window"):
        at, size, name = [float(res.value(c)) for c in f["at_mm"]], (value(f, "width_mm"), value(f, "height_mm")), f["name"]
        slab = slab_under(res.element(f["host"]), at)
        whole = fine(slab, openings=False)
        row, wrong = dk.roof_window(fine(slab), fine(el), at, *size)
        problems += [f"{name}: {p}" for p in wrong]
        rest = {(e.Name or e.is_a()): fine(e) for e in scene()["elements"] if e not in (slab, el) and not e.is_a("IfcSpace")}
        cut = dk.crossing(whole, at, rest, dk.window_footprint(whole, at, *size))
        warnings += [f"{name}: {', '.join(cut[:6])} still run{'s' if len(cut) == 1 else ''} through its hole"] if cut else []
        rows.append({"roof_window": name, "in": slab.Name, **row})
    return not problems, {"roof_windows": rows, "problems": problems[:12], **({"warnings": warnings[:12]} if warnings else {})}


def c_curved_walls():
    """Each curved wall as the job describes it: both faces' radii, where it starts and stops, its height, and open exactly
    where the job's openings go; its quantities along the curve."""
    import elementcheck as ec
    rows, problems = [], []
    for f, el in built("curved_wall"):
        verts, tri = scene()["mesh"][el.id()]
        verts = verts - [0, 0, placement_mm(res.element(f["container"]))[2, 3] + value(f, "base_mm")]
        line = [[float(res.value(c)) for c in f[k]] for k in ("start_mm", "through_mm", "end_mm")]
        size = (value(f, "thickness_mm"), value(f, "height_mm"), f.get("align", "center"))
        m = ec.curved_wall(verts, *line, *size)
        holes = [{"name": o["name"], "offset": value(o, "offset_mm"), "width": value(o, "width_mm"), "sill": value(o, "sill_mm"),
                  "height": value(o, "height_mm")} for o in job["features"] if o["op"] == "opening" and res.element(o["host"]) == el]
        found = m.pop("problems") + ec.curved_openings(verts, tri, *line, *size, holes)
        qto = {k: q[0] for k, q in quantities_si(ifc, el).get("Qto_WallBaseQuantities", {}).items()} if job["outputs"].get("quantities") else {}
        want = {"Length": m["length_mm"] / 1000, "Width": size[0] / 1000, "Height": size[1] / 1000}
        want["GrossVolume"], want["GrossSideArea"] = want["Length"] * want["Width"] * want["Height"], want["Length"] * want["Height"]
        bad = {k: (round(qto[k], 3), round(w, 3)) for k, w in want.items() if k in qto and abs(qto[k] - w) > 0.005 * w}
        if bad:
            found.append(f"quantities don't follow its curve (stored, measured): {bad}")
        problems += [f"{f['name']}: {p}" for p in found]
        rows.append({"wall": f["name"], **m, "openings": len(holes)})
    return not problems, {"curved_walls": rows, "problems": problems[:12]}


def c_slab_openings():
    """Each slab opening goes right through: nothing of its host left anywhere inside the outline."""
    import elementcheck as ec
    rows, problems = [], []
    for f, el in built("slab_opening"):
        mesh = scene()["mesh"][res.element(f["host"]).id()]
        ring = np.array([[float(res.value(c)) for c in p] for p in f["outline_mm"]])
        lo, hi, tested, blocked = ring.min(0), ring.max(0), 0, 0
        for i in range(12):
            for j in range(12):
                x, y = lo + (hi - lo) * [(i + 0.43) / 12, (j + 0.57) / 12]
                a, b = ring, np.roll(ring, -1, axis=0)
                span = (a[:, 1] > y) != (b[:, 1] > y)
                cross = a[span, 0] + (y - a[span, 1]) * (b[span, 0] - a[span, 0]) / (b[span, 1] - a[span, 1])
                if np.sum(cross > x) % 2:
                    tested += 1
                    blocked += len(ec.vertical_hits(*mesh, x, y)) > 0
        rows.append({"opening": f["name"], "points": tested, "blocked": blocked})
        if blocked or not tested:
            problems.append(f"{f['name']}: {blocked} of {tested} points inside it are still solid")
    return not problems, {"openings": rows, "problems": problems[:12]}


def pipe_lines():
    """Every line of pipe in the model, with its valves: {its system's GlobalId, "" without one: [elements]}."""
    lines = {}
    for el in ifc.by_type("IfcElement"):
        of = ue.get_type(el)
        if el.Representation and any(el.is_a(f"Ifc{k}") or of is not None and of.is_a(f"Ifc{k}Type") for k in ("PipeSegment", "PipeFitting", "Valve")):
            system = next((r.RelatingGroup.GlobalId for r in el.HasAssignments if r.is_a("IfcRelAssignsToGroup") and r.RelatingGroup.is_a("IfcSystem")), "")
            lines.setdefault(system, []).append(el)
    return lines


def c_equipment():
    """Tanks, pumps, pipework and furniture on plans, elevations and sections: what a view cuts of them isn't filled while walls, slabs,
    columns and beams are, and round faces made of flat strips have their outlines and corners and no lines between the strips."""
    import re

    import equipmentcheck as ec
    import highcheck as hc
    kinds, filled = ("IfcDistributionElement", "IfcFurnishingElement", "IfcTransportElement", "IfcBuildingElementProxy"), ("IfcWall", "IfcSlab", "IfcColumn", "IfcBeam")
    in_stair = {e.id() for st in [*ifc.by_type("IfcStair"), *ifc.by_type("IfcRamp")] for e in ue.get_decomposition(st)}
    els = {e.id(): e for e in scene()["elements"]}
    machines = [i for i, e in els.items() if any(e.is_a(k) for k in kinds)]
    names = {i: f"{e.Name or e.is_a()} ({e.GlobalId})" for i, e in els.items()}

    def flat_faces(e):
        items = [i for r in e.Representation.Representations if r.RepresentationIdentifier == "Body" for i in r.Items]
        items += [i for m in items if m.is_a("IfcMappedItem") for i in m.MappingSource.MappedRepresentation.Items]
        return any(re.search("Faceted|FaceSet|SurfaceModel", i.is_a()) for i in items)
    size = lambda i: float(np.ptp(scene()["mesh"][i][0], axis=0).max())  # noqa: E731
    round_ones = sorted((i for i in machines if flat_faces(els[i])), key=lambda i: -size(i))
    problems, rows = [], []
    for view in sheets["views"]:
        turn = view["plane"][:3, :3]
        depth = np.array([0.0, 0.0, view["plane"][:3, 3] @ turn[:, 2] * 1000])  # across and up are the model's own, as the drawing is placed by them
        parts = {names[i]: (v @ turn - depth, f) for i, (v, f) in scene()["mesh"].items() if i in names}
        filled_ones = 0
        gaps = [r for d in hc.read(view["group"]).values() for r in d["gap"]] if view["kind"] == "plan" else []  # c_high_windows judges these
        for i, e in els.items() if view["kind"] != "elevation" and view["px"] else ():
            wall = any(e.is_a(k) for k in filled) and i not in in_stair
            if not wall and i not in machines:
                continue
            spots = ec.material(*parts[names[i]], sheets["scale"], 12)
            if wall and gaps and len(spots):
                on = np.array([view["place"](q) for q in spots], float)[:, :2]
                spots = spots[~np.any([hc.inside(on, np.stack([r[:-1], r[1:]], 1)) for r in gaps], axis=0)]
            if len(spots) < 4:
                continue
            filled_ones += 1
            dark = float(np.mean([sheets["gray"][min(max(int(round(y)), 0), sheets["gray"].shape[0] - 1), min(max(int(round(x)), 0), sheets["gray"].shape[1] - 1)] < 0.7
                                  for x, y in (view["px"](view["place"](q)) for q in spots)]))
            if wall and dark < 0.5:
                problems.append(f"{view['name']}: {e.Name} is cut but not filled")
            if not wall and dark > 0.4 and ec.dark_share(sheets["gray"], view["px"], [np.asarray(view["place"](q), float)[:2] for q in spots]) > 0.4:
                problems.append(f"{view['name']}: {e.Name} is filled in like a wall")
        pieces = [p_ for g in view["group"].getElementsByTagName("g") if g.getAttribute("class") == "projection" for q in g.getElementsByTagName("path")
                  for run in q.getAttribute("d").split("M")[1:] for v in [[tuple(map(float, c.split(","))) for c in re.findall(r"[-\d.e]+,[-\d.e]+", run)]] for p_ in zip(v, v[1:])]
        lines = view["back"](np.array(pieces, float).reshape(-1, 2, 2))
        for i in round_ones[:40]:
            problems += [f"{view['name']}: {p_}" for p_ in ec.line_problems(names[i], parts, lines, sheets["scale"])]
        rows.append({"view": view["name"], "cut_parts": filled_ones})
    extra = {"warnings": [f"only the 40 largest of {len(round_ones)} parts made of flat faces were looked at for stray lines"]} if len(round_ones) > 40 else {}
    return not problems, {"parts": len(machines), "of_flat_faces": len(round_ones), "views": rows, "problems": problems[:12], "found": len(problems), **extra}


def loose_members():
    """The beams, rafters and braces that aren't part of a curtain wall, a railing, a stair or the like."""
    def whole(e):
        while (e := next((r.RelatingObject for r in e.Decomposes), None)) is not None:
            yield e
    return [e for e in scene()["elements"] if (e.is_a("IfcBeam") or e.is_a("IfcMember")) and not
            any(w.is_a(k) for w in whole(e) for k in ("IfcCurtainWall", "IfcRailing", "IfcStair", "IfcRamp", "IfcDoor", "IfcWindow"))
            and ue.get_predefined_type(e) != "PURLIN" and not any(w.ObjectType == "Hall cladding" for w in whole(e))]  # those would cover a floor plan with lines


def c_beam_plans():
    """Beams, rafters and braces on the plans: between a plan's cut and the next floor each is dashed where it is and nowhere else, visibly."""
    import pipeplancheck as pk
    members = {e.GlobalId: (e.Name or e.is_a(), fine(e)) for e in loose_members()}
    levels = sorted(placement_mm(st)[2, 3] for st in ifc.by_type("IfcBuildingStorey"))
    problems, rows = [], []
    for plan in sheets["plans"]:
        floor = placement_mm(ifc.by_guid(plan["storey"]))[2, 3]
        top = min((z for z in levels if z > floor + 1), default=np.inf)
        drawn = pk.beams(plan["root"])
        wrong = [f"{name} {p_}" for g, (name, mesh) in members.items() if len(mesh[1]) for p_ in pk.outline_problems(drawn.get(g), [mesh], plan["cut"], top, plan["place"], cap=None)]
        wrong += ["a dashed outline belongs to no beam" for g in drawn if g not in members]
        if plan["px"]:
            wrong += [f"{members[g][0]}: its dashed outline is in the file but not visible on the rendered sheet" for g, r in drawn.items()
                      if g in members and pk.ink(sheets["gray"], plan["px"], pk.along(r)[0]) < 0.4]
        rows.append({"view": plan["name"], "dashed": len(drawn)})
        problems += [f"{plan['name']}: {p_}" for p_ in wrong]
    return not problems, {"beams": len(members), "rows": rows, "problems": problems[:12], "found": len(problems)}


def conveyors_made():
    """The conveyors that a job made from their sizes, this one or an earlier one."""
    return [e for e in scene()["elements"] if e.is_a("IfcTransportElement") and (e.ObjectType or "") in ("Belt conveyor", "Roller conveyor")]


def c_conveyor_plans():
    """Conveyors above a plan's cut: each is dashed there as one shape, where it is and nowhere else, visibly."""
    import conveyorcheck as cc
    import pipeplancheck as pk
    mine = {e.GlobalId: (e.Name or e.is_a(), fine(e)) for e in conveyors_made()}
    levels = sorted(placement_mm(st)[2, 3] for st in ifc.by_type("IfcBuildingStorey"))
    problems, rows = [], []
    for plan in sheets["plans"]:
        floor = placement_mm(ifc.by_guid(plan["storey"]))[2, 3]
        top = min((z for z in levels if z > floor + 1), default=np.inf)
        drawn = pk.beams(plan["root"], "overconveyor", "conveyor")
        wrong = [f"{name} {p_}" for g, (name, mesh) in mine.items() for p_ in pk.outline_problems(drawn.get(g), cc.above(*mesh, plan["cut"], top), plan["cut"], top, plan["place"], cap=None)]
        wrong += ["a dashed outline belongs to no conveyor" for g in drawn if g not in mine]
        if plan["px"]:
            wrong += [f"{mine[g][0]}: its dashed outline is in the file but not visible on the rendered sheet" for g, r in drawn.items() if g in mine and pk.ink(sheets["gray"], plan["px"], pk.along(r)[0]) < 0.4]
        rows.append({"view": plan["name"], "dashed": len(drawn)})
        problems += [f"{plan['name']}: {p_}" for p_ in wrong]
    return not problems, {"conveyors": len(mine), "rows": rows, "problems": problems[:12], "found": len(problems)}


def cranes_made():
    """The bridges of overhead cranes that a job made from their sizes, this one or an earlier one."""
    return [e for e in scene()["elements"] if e.is_a("IfcTransportElement") and (e.ObjectType or "").split(",")[0] == "Overhead crane"]


def c_crane_plans():
    """Cranes above a plan's cut: the bridge is dashed there where it stands and nowhere else, visibly."""
    import pipeplancheck as pk
    mine = {e.GlobalId: (e.Name or e.is_a(), fine(e)) for e in cranes_made()}
    levels = sorted(placement_mm(st)[2, 3] for st in ifc.by_type("IfcBuildingStorey"))
    problems, rows = [], []
    for plan in sheets["plans"]:
        floor = placement_mm(ifc.by_guid(plan["storey"]))[2, 3]
        top = min((z for z in levels if z > floor + 1), default=np.inf)
        drawn = pk.beams(plan["root"], "overcrane", "crane")
        wrong = [f"{name} {p_}" for g, (name, mesh) in mine.items() for p_ in pk.outline_problems(drawn.get(g), [mesh], plan["cut"], top, plan["place"], cap=None)]
        wrong += ["a dashed outline belongs to no crane" for g in drawn if g not in mine]
        if plan["px"]:
            wrong += [f"{mine[g][0]}: its dashed outline is in the file but not visible on the rendered sheet" for g, r in drawn.items() if g in mine and pk.ink(sheets["gray"], plan["px"], pk.along(r)[0]) < 0.4]
        rows.append({"view": plan["name"], "dashed": len(drawn)})
        problems += [f"{plan['name']}: {p_}" for p_ in wrong]
    return not problems, {"cranes": len(mine), "rows": rows, "problems": problems[:12], "found": len(problems)}


def c_high_windows():
    """Windows and doors above a plan's cut: each has a gap of its own size through its wall and is dashed in it, visibly, and nothing else is."""
    import highcheck as hc
    openings = {}
    for el in (e for k in ("IfcWindow", "IfcDoor") for e in ifc.by_type(k) if e.Representation):
        host = next((v_.RelatingBuildingElement for r in el.FillsVoids for v_ in r.RelatingOpeningElement.VoidsElements), None)
        mesh = fine(el)
        if len(mesh[1]):
            openings[el.GlobalId] = {"name": el.Name or el.is_a(), "window": mesh, "wall": fine(host) if host and host.Representation else None}
    levels = sorted(placement_mm(st)[2, 3] for st in ifc.by_type("IfcBuildingStorey"))
    problems, rows = [], []
    for plan in sheets["plans"]:
        floor = placement_mm(ifc.by_guid(plan["storey"]))[2, 3]
        top = min((z for z in levels if z > floor + 1), default=np.inf)
        drawn = hc.read(plan["root"])
        wrong = hc.problems(drawn, openings, plan["cut"], top, plan["place"])
        if plan["px"]:
            wrong += [f"{openings[g]['name']}: {w}" for g, d in drawn.items() if g in openings for w in hc.unseen(d, sheets["gray"], plan["px"])]
        rows.append({"view": plan["name"], "dashed": len(drawn)})
        problems += [f"{plan['name']}: {p_}" for p_ in wrong]
    return not problems, {"doors_and_windows": len(openings), "rows": rows, "problems": problems[:12], "found": len(problems)}


def pipe_runs():
    """What the names of pipes and valves should say: ({a line's guid: {"text", "els", "meshes", "wanted"}}, {a valve's guid: the same})."""
    import pipecheck as pc
    asked, runs, valves = {s.GlobalId: f["size"] for f, s in built("pipe")}, {}, {}
    for guid, els in pipe_lines().items():
        across = [m["od"] for e in els if e.is_a("IfcPipeSegment") or e.is_a("IfcFlowSegment") for m in pc.mouths(*fine(e))[:1]][:1]
        size = asked.get(guid) or next((f"DN{dn}" for dn, (od, _) in pc.PIPES.items() if across and abs(od - across[0]) < 0.5), "?")
        name = " ".join((ifc.by_guid(guid).Name or "").split())[:34] if guid else "pipes without a system"
        wanted = guid in asked and sheets["scale"] <= 200
        runs[guid] = {"text": f"{name} {size}", "els": els, "meshes": [m for m in map(fine, els) if len(m[1])], "wanted": wanted}
        valves.update({e.GlobalId: {"text": " ".join((e.Name or "").split())[:40], "els": [e], "meshes": [fine(e)], "wanted": wanted}
                       for e in els if e.is_a("IfcValve") or (of := ue.get_type(e)) is not None and of.is_a("IfcValveType")})
    return runs, valves


def mixed_up(pipes, valves):
    """Names of pipes and names of valves on one sheet that are drawn over each other."""
    import pipeplancheck as pk
    return [f"the labels {t['text']!r} and {o['text']!r} are drawn over each other" for t in pipes for o in valves if pk.meet(t["box"], o["box"])]


def c_dwg():
    """The DWG of every sheet, turned back into DXF by the converter and compared like the DXF itself."""
    return c_dxf("dwg", folder / "dwg_readback")


def c_dxf(kind="dxf", where=None):
    """The DXF of every sheet: read back on its own and compared with the sheet it was made from and with how that looks."""
    from xml.dom import minidom

    import dxfcheck as dk
    problems, rows, error = [], [], folder / f"{kind}_error.json"
    if error.is_file():
        problems.append(f"writing the {kind.upper()} files failed: " + json.loads(error.read_text(encoding="utf-8"))["error"])
    placed = {v["name"]: v for v in sheets["views"]}
    if sheets["foundations"]:
        import foundationcheck as fo
        placed.update({s["name"]: {"place": fo.placing(s["root"])[0]} for s in sheets["foundations"]})
    for view in native["drawings"]["views"]:
        file = (where or folder) / Path(view["file"]).with_suffix(".dxf").name
        if not file.is_file() or not (folder / file.with_suffix(f".{kind}").name).is_file():
            problems.append(f"{view['name']} has no {kind.upper()}")
            continue
        root, flat = minidom.parse(str(folder / view["file"])).documentElement, view["kind"] in ("schedule", "isometric", "equipment", "list", "pid")
        if not flat and view["name"] not in placed:
            problems.append(f"{view['name']}: its place in the model isn't known, so its DXF can't be checked")
            continue
        read = dk.read(file)
        problems += [f"{view['name']}: {p_}" for p_ in dk.problems(root, read, None if flat else placed[view["name"]]["place"], 1.0 if flat else sheets["scale"],
                                                                   sheets["gray"], sheets["pixel"](root, view["file"]))]
        rows.append({"file": file.name, "entities": len(read["entities"]), "layers": sorted({e["layer"] for e in read["entities"]} - {"Viewport", "VIEWPORTS"})})
    return not problems, {"rows": rows, "problems": problems[:40], "found": len(problems)}


def c_pipe_views():
    """Pipes on elevations and sections: every line and every valve the job made that shows there has its name once, beside a part of it that
    can be seen; what is hidden has none; all of it readable on the rendered sheet and clear of other words."""
    import drawcheck as dc
    import pipeplancheck as pk
    runs, valves = pipe_runs()
    problems, rows = [], []
    for view in sheets["views"] if runs else ():
        if view["kind"] == "plan":
            continue
        hi = 0.0 if view["kind"] == "section" else np.inf
        (parts, seen), wrong, row = view_sight(view, runs), [], {"view": view["name"]}
        sheet = view["group"].parentNode
        dims, found = dc.dims(sheet), {k: pk.labels(sheet, k) for k in ("pipe", "valve")}
        words, lines = [d["box"] for d in dims] + dc.room_labels(view["group"]), [piece for d in dims for piece in zip(d["line"], d["line"][1:])]
        for kind, all_ in (("pipe", runs), ("valve", valves)):
            shown = {}
            for g, r in all_.items():
                tri = [seen[e.id()] for e in r["els"] if e.id() in seen]
                tri = np.concatenate(tri) if tri else None
                wanted = r["wanted"] and tri is not None and np.ptp(tri.reshape(-1, 2), axis=0).max() >= 3
                if wanted and kind == "pipe":  # only a strip of it between other pipes can't be pointed at
                    wanted = pk.told_apart([seen.get(e.id()) for e in r["els"]], [parts[e.id()] for e in r["els"]], view["place"], hi) >= 3
                if wanted and kind == "valve":  # a corner of a valve behind a wall may go without
                    alone = pk.sight({i: parts[i] for i in [r["els"][0].id()]}, view["place"], hi)
                    wanted = pk.area(tri) > 0.5 * sum(map(pk.area, alone.values()))
                shown[g] = {"text": r["text"], "seen": tri, "wanted": wanted}
            wrong += pk.label_problems(found[kind], shown, None, None, None, words, lines)
            row[f"{kind}s"] = [t["text"] for t in found[kind]]
        wrong += mixed_up(found["pipe"], found["valve"])
        if view["px"]:
            wrong += [f"the label {t['text']!r} can't be read on the rendered sheet" for k in found for t in found[k]
                      if not 0.04 < pk.word_ink(sheets["gray"], view["px"], t["box"]) < 0.7]
        rows.append(row)
        problems += [f"{view['name']}: {p_}" for p_ in wrong]
    return not problems, {"rows": rows, "problems": problems[:12], "found": len(problems)}


def view_sight(view, runs):
    """What a view shows of every part, painted once for the checks that ask."""
    import pipecheck as pc
    import pipeplancheck as pk
    if "seen" not in view:
        shapes = {e.id(): scene()["mesh"][e.id()] for e in scene()["elements"]}
        lids = scene().setdefault("closed_pipes", {})  # the same for every view
        for e in [e for r in runs.values() for e in r["els"] if e.id() not in lids]:
            lids[e.id()] = pk.closed_mouths(fine(e), pc.mouths(*fine(e)))
        shapes.update(lids)
        turn, at = view["plane"][:3, :3], view["plane"][:3, 3] * 1000
        depth = np.array([0.0, 0.0, at @ turn[:, 2]])
        view["parts"] = {i: (v @ turn - depth, f) for i, (v, f) in shapes.items()}
        view["seen"] = pk.sight(view["parts"], view["place"], np.inf if view["kind"] == "elevation" else 0.0)
    return view["parts"], view["seen"]


def c_pipe_heights():
    """The heights of pipes: on plans, elevations and sections every stretch of a line that stays at one height and shows there has the height
    of its centre above its floor beside it once, equal to the measured one, readable and clear of other words, and nothing else has one."""
    import drawcheck as dc
    import pipecheck as pc
    import pipeplancheck as pk
    import schedulecheck as sd
    runs, _ = pipe_runs()
    levels, stretches = sorted(placement_mm(st)[2, 3] for st in ifc.by_type("IfcBuildingStorey")) or [0.0], []
    for guid, r in runs.items():
        meshes = {e.id(): fine(e) for e in r["els"]}
        pieces = {e.id(): (pc.mouths(*meshes[e.id()]), e.is_a("IfcPipeSegment") or (of := ue.get_type(e)) is not None and of.is_a("IfcPipeSegmentType")) for e in r["els"]}
        for z, keys in pk.levels(pieces) if r["wanted"] else ():
            stretches.append({"line": guid, "name": r["text"], "z": z, "keys": keys, "meshes": [meshes[k] for k in keys],
                              "above": z - max((f for f in levels if f <= z + 1), default=levels[0])})
    problems, warnings, rows = [], [], []
    for view in [{**p_, "kind": "plan"} for p_ in sheets["plans"]] + [v for v in sheets["views"] if v["kind"] != "plan"]:
        sheet, kept = view["group"].parentNode, next((v.get("no_height", []) for v in native["drawings"]["views"] if v["name"] == view["name"]), [])
        found, dims = pk.labels(sheet, "height"), dc.dims(sheet)
        words = [d["box"] for d in dims] + dc.room_labels(view["group"]) + [t["box"] for k in ("pipe", "valve") for t in pk.labels(sheet, k)]
        words += [(t["at"], t["r"], t["r"], np.array([1.0, 0.0])) for t in sd.tags(sheet)]
        lines, want, floor, top = [piece for d in dims for piece in zip(d["line"], d["line"][1:])], {}, None, None
        if view["kind"] == "plan":
            floor = placement_mm(ifc.by_guid(view["storey"]))[2, 3]
            top = min((z for z in levels if z > floor + 1), default=np.inf)
        for n, s in enumerate(stretches):
            if view["kind"] == "plan":
                if not floor - 1 <= s["z"] < top:
                    continue
                shape = {"meshes": s["meshes"]}
                paper = np.array([view["place"](q) for v, _ in s["meshes"] for q in v])
            else:
                parts, seen = view_sight(view, runs)
                tri = [seen[k] for k in s["keys"] if k in seen]
                shape = {"seen": np.concatenate(tri) if tri else None}
                paper = np.concatenate(tri).reshape(-1, 2) if tri else np.zeros((1, 2))
            half = abs(s["above"] % 1 - 0.5) < 0.1  # half a millimetre may be written either way
            said = next((t["text"] for t in found if half and t["text"] in (f"CL {int(np.floor(s['above']))}", f"CL {int(np.ceil(s['above']))}")), f"CL {round(s['above'])}")
            long = np.ptp(paper, axis=0).max() >= 10  # mm of paper; the drawing gives one from 8
            if long and view["kind"] != "plan":
                long = pk.told_apart([seen.get(k) for k in s["keys"]], [parts[k] for k in s["keys"]], view["place"], np.inf if view["kind"] == "elevation" else 0.0) >= 10
            left_out = [s["line"], said] in kept
            if long and left_out:
                warnings.append(f"{view['name']}: no room for the height of {s['name']} ({said})")
            want[n] = {"text": said, "wanted": long and not left_out, **shape}
        wrong = pk.label_problems(found, want, floor, top, view["place"], words, lines)
        if view["px"]:
            wrong += [f"the height {t['text']!r} can't be read on the rendered sheet" for t in found if not 0.04 < pk.word_ink(sheets["gray"], view["px"], t["box"]) < 0.7]
        rows.append({"view": view["name"], "heights": [t["text"] for t in found]})
        problems += [f"{view['name']}: {p_}" for p_ in wrong]
    return not problems, {"stretches": len(stretches), "rows": rows, "problems": problems[:12], "found": len(problems), **({"warnings": warnings[:12]} if warnings else {})}


def c_pipe_plans():
    """Pipes on the plans: between a plan's cut and the next floor each line is dashed where its pipes are, and nowhere else; each run the
    job made has its name and size beside it on its storey, and each valve its name; all of it visible on the rendered sheet and clear of other words."""
    import drawcheck as dc
    import pipeplancheck as pk
    import schedulecheck as sd
    (runs, valves), problems, warnings, rows = pipe_runs(), [], [], []
    levels = sorted(placement_mm(st)[2, 3] for st in ifc.by_type("IfcBuildingStorey"))
    for plan in sheets["plans"]:
        floor = placement_mm(ifc.by_guid(plan["storey"]))[2, 3]
        top = min((z for z in levels if z > floor + 1), default=np.inf)
        outlines, found = pk.read(plan["root"])
        wrong = [f"{runs[g]['text']} {p_}" for g in runs for p_ in pk.outline_problems(outlines.get(g), runs[g]["meshes"], plan["cut"], top, plan["place"])]
        wrong += ["a dashed outline belongs to no pipe" for g in outlines if g not in runs]
        dims = dc.dims(plan["root"])
        words = [d["box"] for d in dims] + dc.room_labels(plan["group"]) + [(t["at"], t["r"], t["r"], np.array([1.0, 0.0])) for t in sd.tags(plan["root"])]
        lines, on_valves = [piece for d in dims for piece in zip(d["line"], d["line"][1:])], pk.labels(plan["root"], "valve")
        wrong += pk.label_problems(found, runs, floor, top, plan["place"], words, lines) + mixed_up(found, on_valves)
        wrong += pk.label_problems(on_valves, valves, floor, top, plan["place"], words, lines)
        warnings += [f"{plan['name']}: the pipe {t!r} points at is hidden by something" for t in
                     pk.pointing_at_nothing(found, runs, floor, top, plan["place"], dc.drawn_lines(plan["group"]))]
        if plan["px"]:
            wrong += [f"{runs[g]['text']}: its dashed outline is in the file but not visible on the rendered sheet" for g, r in outlines.items()
                      if g in runs and pk.ink(sheets["gray"], plan["px"], pk.along(r)[0]) < 0.4]
            wrong += [f"the label {t['text']!r} can't be read on the rendered sheet" for t in found + on_valves
                      if not 0.04 < pk.word_ink(sheets["gray"], plan["px"], t["box"]) < 0.7]
        rows.append({"view": plan["name"], "dashed": len(outlines), "labels": [t["text"] for t in found], "valves": [t["text"] for t in on_valves]})
        problems += [f"{plan['name']}: {p_}" for p_ in wrong]
    return not problems, {"rows": rows, "problems": problems[:12], "found": len(problems), **({"warnings": warnings[:12]} if warnings else {})}


def machines():
    """The tanks, pumps and other equipment that the drawings should name and list: {guid: {"name", "els"}}."""
    spec = job["outputs"]["drawings"]
    asked = spec.get("equipment") if isinstance(spec, dict) else None
    kinds, out = ("IfcDistributionElement", "IfcFurnishingElement", "IfcTransportElement", "IfcBuildingElementProxy"), {}
    if asked is False:
        return out
    put = [f for f in job["features"] if f["op"] in ("insert_step", "insert_assembly", "conveyor", "overhead_crane", "vessel", "equipment")]
    if len(put) != len(native.get("placed", [])):
        raise ValueError(f"the job puts in {len(put)} thing(s), the worker recorded {len(native.get('placed', []))}")

    def pipework(e):
        piped = any(rel.is_a("IfcRelAssignsToGroup") and rel.RelatingGroup.is_a("IfcSystem") for rel in e.HasAssignments)
        return e.is_a("IfcFlowSegment") or e.is_a("IfcFlowFitting") or e.is_a("IfcFlowController") and piped
    for e in ifc.by_type("IfcElement"):
        if e.Decomposes or not asked and e.GlobalId not in native.get("placed", []):
            continue
        els = [p for rel in e.IsDecomposedBy for p in rel.RelatedObjects] if e.is_a("IfcElementAssembly") else [e]
        els = [p for p in els if p.is_a("IfcElement") and p.Representation and p.id() in scene()["mesh"]]
        if any(any(p.is_a(k) for k in kinds) and not pipework(p) for p in els):
            out[e.GlobalId] = {"name": " ".join((e.Name or "").split()), "els": els, "whole": e.is_a("IfcElementAssembly")}
    return out


def c_equipment_names():
    """Tanks, pumps and other equipment the job placed: each has its name once in every view where it shows, in or beside a part that can be
    seen, readable and clear of other words, and what is hidden has none; and each is once in the equipment list, with its measured size and place."""
    import drawcheck as dc
    import equipnamecheck as nc
    import pipeplancheck as pk
    import schedulecheck as sd
    mine, problems, warnings, rows = machines(), [], [], []
    runs = pipe_runs()[0] if pipe_lines() else {}
    recorded = {v["name"]: v.get("no_name", []) for v in native["drawings"]["views"]}
    for view in sheets["views"]:
        (parts, seen), sheet, hi = view_sight(view, runs), view["group"].parentNode, np.inf if view["kind"] == "elevation" else 0.0
        found, dims, cuts, want = pk.labels(sheet, "equipment"), dc.dims(sheet), {}, {}
        if hi == 0:
            cuts = {i: nc.cut_outline(v, f, view["place"]) for i, (v, f) in parts.items() if len(v) and v[:, 2].max() > 0 > v[:, 2].min()}
        floor = placement_mm(ifc.by_guid(view["group"].getAttribute("ifc:guid")))[2, 3] if view["kind"] == "plan" else -np.inf
        for g, m in mine.items():
            ids = [e.id() for e in m["els"]]
            tri = [nc.uncovered(seen[i], [cuts[k] for k in ids if k in cuts], [c for k, c in cuts.items() if k not in ids]) for i in ids if i in seen]
            tri = np.concatenate(tri) if tri and sum(map(len, tri)) else None
            wanted = bool(m["name"]) and sheets["scale"] <= 200 and tri is not None and np.ptp(tri.reshape(-1, 2), axis=0).max() >= 3.5
            wanted = wanted and max(scene()["mesh"][i][0][:, 2].max() for i in ids) > floor + 2
            if wanted:  # a corner of something behind a wall may go without
                alone = pk.sight({i: parts[i] for i in ids}, view["place"], hi)
                wanted = pk.area(tri) > 0.5 * sum(map(pk.area, alone.values()))
            if wanted and g in recorded.get(view["name"], []):
                wanted = False
                warnings.append(f"{view['name']}: no room for the name of {m['name']}")
            want[g] = {"text": m["name"][:40], "seen": tri, "wanted": wanted}
        words = [d["box"] for d in dims] + dc.room_labels(view["group"]) + [t["box"] for k in ("pipe", "valve", "height", "pit") for t in pk.labels(sheet, k)]
        words += [(t["at"], t["r"], t["r"], np.array([1.0, 0.0])) for t in sd.tags(sheet)]
        wrong = pk.label_problems(found, want, None, None, None, words, [piece for d in dims for piece in zip(d["line"], d["line"][1:])], from_words=True)
        if view["px"]:
            wrong += [f"the name {t['text']!r} can't be read on the rendered sheet" for t in found if not 0.04 < pk.word_ink(sheets["gray"], view["px"], t["box"]) < 0.7]
        rows.append({"view": view["name"], "names": [t["text"] for t in found]})
        problems += [f"{view['name']}: {p_}" for p_ in wrong]
    real = {}
    for g, m in mine.items():
        verts, st = np.concatenate([scene()["mesh"][e.id()][0] for e in m["els"]]), ue.get_container(ifc.by_guid(g), ifc_class="IfcBuildingStorey")
        lo, top = verts.min(0), verts.max(0)
        real[g] = {"name": m["name"] or "-", "size": tuple(top - lo), "x": (lo[0] + top[0]) / 2, "y": (lo[1] + top[1]) / 2, "parts": len(m["els"]) if m["whole"] else None,
                   "base": lo[2] - (placement_mm(st)[2, 3] if st else 0.0), "storey": (st.Name or "Storey") if st else "-"}
    if (folder / "equipment.csv").is_file():
        listed, twice = nc.read_csv(folder / "equipment.csv")
        problems += nc.problems(nc.printed(sheets["lists"]), listed, twice, real)
    elif real and sheets["views"]:
        problems.append("there is no equipment.csv")
    return not problems, {"equipment": len(mine), "rows": rows, "problems": problems[:12], "found": len(problems), **({"warnings": warnings[:12]} if warnings else {})}


def c_foundation_plan():
    """The foundation plan and its list say what the footings' solids say: every outline, pedestal, column, mark, size, top, quantity and dimension;
    and all of it can be seen on the rendered sheet."""
    import foundationcheck as fo
    import gridcheck as gc
    spec = job["outputs"]["drawings"] if isinstance(job["outputs"]["drawings"], dict) else {}
    asked = spec.get("foundations", None if "plans" in spec.get("views", ["plans"]) else False)
    made = {el.GlobalId for _, el in built("footing")} | {p.GlobalId for _, whole in built("hall_foundations") for p in ue.get_parts(whole)}
    here = [e for e in ifc.by_type("IfcFooting") if e.id() in scene()["mesh"] and len(scene()["mesh"][e.id()][0]) and (asked or asked is None and e.GlobalId in made)]
    if not sheets["foundations"]:
        return not here, {"footings": len(here), "problems": ["there is no foundation plan"] if here else []}
    real = {e.GlobalId: {"kind": ue.get_predefined_type(e), "name": e.Name, "verts": scene()["mesh"][e.id()][0], "faces": scene()["mesh"][e.id()][1]} for e in here}
    spans = [(r["verts"].min(0), r["verts"].max(0), r) for r in real.values()]
    columns = {}
    for c in ifc.by_type("IfcColumn"):
        verts = scene()["mesh"].get(c.id(), ((), ()))[0]
        if not len(verts):
            continue
        middle, low = (verts.min(0) + verts.max(0))[:2] / 2, verts[:, 2].min()
        under = [r for lo, hi, r in spans if (middle > lo[:2]).all() and (middle < hi[:2]).all() and -1 < low - hi[2] < 300]
        if any(fo.over(r["verts"], r["faces"], middle) for r in under):
            columns[c.GlobalId] = [verts[verts[:, 2] < low + 1][:, :2]]
    sheet, listed = sheets["foundations"][0], folder / "footings.csv"
    if not listed.is_file():
        return False, {"footings": len(real), "problems": ["there is no footings.csv"]}
    rows = fo.read_csv(listed)
    problems = fo.problems(sheet["root"], rows, real, columns, gc.measure(ifc), sheets["scale"], sheet["no_mark"])
    if sheet["px"]:
        problems += fo.unseen(sheet["root"], sheets["gray"], sheet["px"])
    warnings = [f"no room for the mark of {real[g]['name'] if g in real else g}: draw at a larger scale" for g in sheet["no_mark"]]
    return not problems, {"footings": len(real), "marks": {r["mark"]: r["quantity"] for r in rows}, "columns": len(columns), "concrete_m3": round(sum(r["concrete"] for r in rows), 2),
                          "problems": problems[:12], "found": len(problems), **({"warnings": warnings[:12]} if warnings else {})}


def weld_rows():
    """welds.csv by line: {name: [its rows]}."""
    import csv
    out = {}
    if (folder / "welds.csv").is_file():
        with open(folder / "welds.csv", newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                out.setdefault(r["Line"], []).append(r)
    return out


def said_of(guid, name, line):
    """What an isometric says of its line besides the shape of its pieces. For a line this job made: which way it flows, its gauges, gaskets and
    bolts, and its data, as the job asks and the other checks measured them. For another job's line: what the model says."""
    import csv
    import ifcopenshell.util.system as us
    rows = {k: [] for k in ("lines.csv", "pipes.csv")}
    for k in rows:
        if name and (folder / k).is_file():
            with open(folder / k, newline="", encoding="utf-8") as fh:
                rows[k] = [r for r in csv.DictReader(fh) if r["Line"] == name]
    said = rows["lines.csv"][0] if rows["lines.csv"] else our_data(ifc.by_guid(guid), "Line") if not name else {}
    pair = lambda k: ", ".join(f"{float(said[f'{k}_{u}']):g} {s}" for u, s in (("bar", "bar"), ("C", "\u00b0C")) if said.get(f"{k}_{u}"))  # noqa: E731
    data = {"Tag": said.get("Tag"), "Fluid": said.get("Fluid"), "Spec": said.get("Spec"), "Design": pair("Design"), "Operating": pair("Operating"), "Insulation": said.get("Insulation")}
    if name:
        flow, stands = LINES["order"].get(name, {}).get("enters", {}), LINES["stands"].get(name, [])
    else:
        flow, stands = {}, []
        for g in line["pieces"]:
            ports = us.get_ports(ifc.by_guid(g))
            if any(p.FlowDirection == "SOURCE" for p in ports):
                flow.update({g: placement_mm(p)[:3, 3] for p in ports if p.FlowDirection == "SINK"})
        pipes = [p["ends"] for p in line["pieces"].values() if p["kind"] == "pipe"]
        for e in scene()["elements"]:
            if our_data(e, "Instrument").get("Line") == ifc.by_guid(guid).Name:
                at = placement_mm(e)[:3, 3]
                on = [a + np.clip((at - a) @ (b - a) / ((b - a) @ (b - a)), 0, 1) * (b - a) for a, b in pipes]
                stands.append({"name": e.Name, "at": min(on, key=lambda q: np.linalg.norm(q - at))})  # noqa: B023
    return {"flow": flow, "gauges": stands, "data": {k: " ".join(str(x).split()) for k, x in data.items() if x},
            "extra": [(f"{r['Item']} {r['Size']}", r["Quantity"]) for r in rows["pipes.csv"] if r["Item"].startswith(("Gasket", "Bolt"))]}


def c_isometrics():
    """Each line of pipe has its isometric, and the sheet says what the line's solids say: every piece joined to the right ones and running
    the right way, every length, height, end, support and quantity; nothing covered, and all of it visible on the rendered picture."""
    import drawcheck as dc
    import isocheck as ic
    import pipeplancheck as pk
    lines, problems, rows = pipe_lines(), [], []
    drawn, left = {}, (native.get("drawings") or {}).get("isometrics_left_out", {})
    for s in sheets["isometrics"]:
        drawn.setdefault(s["line"], []).append(s)
    asked = (job["outputs"]["drawings"] if isinstance(job["outputs"]["drawings"], dict) else {}).get("isometrics")
    wanted = {s.GlobalId for _, s in built("pipe")} if asked is None else {g for g in lines if g} if asked else set()
    others = [e for e in scene()["elements"] if not e.is_a("IfcDiscreteAccessory")]
    north = dc.model_north(ifc)
    box = lambda e: (fine(e)[0].min(0), fine(e)[0].max(0))  # noqa: E731
    rough = {i: (m.min(0) - 10, m.max(0) + 10) for i, (m, _) in scene()["mesh"].items() if len(m)}
    valves = {v_["name"]: v_["kind"] for f in of_kind("pipe") for v_ in f.get("valves", [])}
    told, mine_of, unnumbered = weld_rows(), {s.GlobalId: f["name"] for f, s in built("pipe")}, []
    for guid in wanted | set(drawn):
        name = " ".join((ifc.by_guid(guid).Name or "Pipe").split())
        if guid not in drawn:
            if name not in left:
                problems.append(f"{name} has no isometric")
            continue
        if len(drawn[guid]) > 1 or drawn[guid][0]["name"] != f"{name} isometric":
            problems.append(f"{name} has {len(drawn[guid])} isometrics, the first called {drawn[guid][0]['name']!r}")
        sheet, els = drawn[guid][0], lines.get(guid, [])
        mine = {e.id() for e in els}
        near = lambda at: [e for e in others if e.id() not in mine and e.id() in rough and (at > rough[e.id()][0]).all() and (at < rough[e.id()][1]).all()]  # noqa: B023,E731
        held = [e for e in ifc.by_type("IfcDiscreteAccessory") if (e.Name or "").startswith(f"{ifc.by_guid(guid).Name} support ")]
        line = ic.measure(els, held, {n: k for n, k in valves.items() if n in {e.Name for e in els}}, fine, lambda m: ic.whose(m, near(m["at"]), fine, box))  # noqa: B023
        line.update(said_of(guid, mine_of.get(guid), line))
        w, h = dc.sheet_mm(sheet["root"])
        inside, block = dc.frame_and_block(sheet["root"])
        read, listed = ic.read(sheet["root"]), told.pop(name, [])
        wrong = ic.weld_list_problems(read, line, listed)
        if any(n["weld"] for n in line["nodes"]) and not read["weld_numbers"]:
            unnumbered.append(name)
        wrong += ic.problems(sheet["root"], line, inside, block, (0.0, 1.0) if north is None else north)
        if sheet["px"]:
            wrong += ic.unseen(sheet["root"], lambda pts: pk.ink(sheets["gray"], sheet["px"], pts), lambda b: pk.word_ink(sheets["gray"], sheet["px"], b),  # noqa: B023
                               lambda b: ic.shade(sheets["gray"], sheet["px"], b))  # noqa: B023
        rows.append({"line": name, "pieces": len(line["pieces"]), "supports": len(line["supports"]), "ends": [e["to"] for e in line["ends"]], "sheet_mm": [round(w), round(h)]})
        problems += [f"{name} isometric: {p}" for p in wrong]
    problems += [f"welds.csv lists welds of {n}, which has no isometric" for n in told]
    warnings = [f"{n} has no isometric: {why}" for n, why in left.items()] + [f"{n} isometric: there was no room for weld numbers, so welds.csv leaves the line out" for n in unnumbered]
    return not problems, {"rows": rows, "problems": problems[:12], "found": len(problems), **({"warnings": warnings[:12]} if warnings else {})}


def c_pipes():
    """Every pipe run as the job describes it: its pieces are open, true to size and meet; each end sits on its nozzle, in its tee or
    where the job left it open; the moves are followed; it runs into nothing; ports, lengths and pipes.csv say the same. Going through
    a wall, floor or roof is a warning, or a fault when the job asked for holes: those are measured too. Supports
    touch their pipe and what holds them, run into nothing, and are no further apart than asked."""
    import ifcopenshell.util.system as us
    import pipecheck as pc
    rows, problems, warnings, runs, measured, loose_ends = [], [], [], {}, {}, []

    made = built("pipe")
    begins, tee_of, narrows = {}, {}, {}  # where each run starts; which run a tee branches to; the sizes a reducer joins
    arcs, props = {}, set()  # arcs: each bend's length along its middle; props: the supports
    open_at, styles, faces, valves = {}, {}, {}, {}  # styles: of the reducers; faces: the flanges' standards; valves: their meshes
    sizes = {s.id(): (f["size"], value(f, "wall_mm") if "wall_mm" in f else None) for f, s in made}
    for f, system in made:
        od, wall = pc.expected(f["size"], value(f, "wall_mm") if "wall_mm" in f else None)
        m = {"pipes": [], "bends": [], "tees": 0, "flanges": 0, "flange_sizes": [], "reducers": [], "valves": []}
        els = [e for rel in system.IsGroupedBy for e in rel.RelatedObjects if e.is_a("IfcElement")]
        for el in els:
            mesh, kind = fine(el), ue.get_predefined_type(el)
            open_at[el.id()] = pc.mouths(*mesh)
            if (of := ue.get_type(el)) is not None and of.is_a("IfcValveType"):  # measured below, once it is known what it is bolted to
                valves[el.id()] = mesh
                continue
            if kind == "BEND":
                got = pc.bend(*mesh, od, wall)
                m["bends"].append(got["angle"])
                arcs[el.id()] = math.radians(got["angle"]) * got["radius_mm"]
                want = pc.BENDS[int("".join(c for c in f["size"] if c.isdigit()))]
                if not got["problems"] and abs(got["radius_mm"] - want) > 1:
                    got["problems"].append(f"bends at {got['radius_mm']:g} mm, expected {want}")
            elif kind == "JUNCTION":
                got = pc.tee(open_at[el.id()], od, wall)
                m["tees"] += 1
            elif kind == "TRANSITION":
                got = pc.reducer(*mesh, {int(f["size"].upper().replace("DN", "")): wall})
                styles[el.id()], narrows[el.id()] = got["style"], got["sizes"]
                m["reducers"].append(f"{str(got['style']).split('_')[0]} {' x '.join(got['sizes'])}")
                if not got["problems"] and f["size"].upper() not in got["sizes"]:
                    got["problems"].append(f"joins {' and '.join(got['sizes'])}, but the pipe is {f['size']}")
            elif kind == "CONNECTOR":  # next to a reducer it has the nozzle's size; joints() shows it fits what it is welded to
                neck = next((x["od"] for x in open_at[el.id()] if not x["bolts"]), od)
                dn = min(pc.PIPES, key=lambda d: abs(pc.PIPES[d][0] - neck)) if any("reducer" in f[w] for w in ("from", "to")) else None
                size = f"DN{dn}" if dn else f["size"]
                named = [f.get("flange"), *(f[w].get("flange") for w in ("from", "to")), *(v.get("flange") for v in f.get("valves", []))]
                got = pc.flange(*mesh, *((od, wall) if size.upper() == f["size"].upper() else pc.expected(size)), size, [n for n in named if n] if f.get("flange") else None)
                m["flanges"] += 1
                m["flange_sizes"].append(size)
                faces[el.id()] = got["standard"]
            else:
                got = pc.straight(*mesh, od, wall)
                m["pipes"].append(got["length_mm"])
                if job["outputs"].get("quantities"):
                    stored = quantities_si(ifc, el).get("Qto_PipeSegmentBaseQuantities", {}).get("Length")
                    if stored and abs(stored[0] * 1000 - got["length_mm"]) > 1:
                        got["problems"].append(f"its length is stored as {stored[0]:.3f} m, measured {got['length_mm'] / 1000:.3f} m")
            if "material" in f and f["material"] not in [x.Name for x in ue.get_materials(el) if x]:
                got["problems"].append(f"isn't of {f['material']}")
            problems += [f"{el.Name} {p}" for p in got["problems"]]
        runs[system.id()] = {e.id() for e in els}
        measured[f["name"]] = m
    pairs, loose = pc.joints(open_at)
    joined = {frozenset(p) for p in pairs}
    for a, b in pairs:  # what meets is connected in the model's own terms too
        linked = {us.get_port_element(q) for p in us.get_ports(ifc.by_id(a)) for q in [us.get_connected_port(p)] if q}
        if ifc.by_id(b) not in linked:
            problems.append(f"{ifc.by_id(a).Name} and {ifc.by_id(b).Name} meet but their ports aren't connected")
        far = [np.linalg.norm(placement_mm(p)[:3, 3] - placement_mm(q)[:3, 3]) for p in us.get_ports(ifc.by_id(a)) for q in [us.get_connected_port(p)]
               if q and us.get_port_element(q) == ifc.by_id(b)]
        if far and max(far) > pc.MEET:
            problems.append(f"{ifc.by_id(a).Name} and {ifc.by_id(b).Name} are connected through ports {max(far):.0f} mm apart")
    for f, system in made:
        mine, floor = runs[system.id()], placement_mm(res.element(f["container"]))[2, 3]
        ends, held, on_nozzles = [m for i, m in loose if i in mine], [], []
        for which in ("from", "to"):
            e = f[which]
            say = f"{f['name']} ({which})"
            if "on" not in e:
                begins[f["name"], which] = np.array([float(res.value(c)) for c in e["at_mm"]]) + [0, 0, floor]
                at, way = np.array([float(res.value(c)) for c in e["at_mm"]]) + [0, 0, floor], np.eye(3)["xyz".index(e["facing"][1])] * (1 if e["facing"][0] == "+" else -1)
                hit = [m for m in ends if np.linalg.norm(m["at"] - at) <= 1 and m["facing"] @ way > 0.9999]
                if not hit:
                    problems.append(f"{say}: isn't open at {[round(float(c)) for c in at]} facing {e['facing']}")
                held.append({which: "open end"})
            elif (target := res.element(e["on"])).id() in runs:
                main = runs[target.id()]
                joint = [(b if a in mine else a, a if a in mine else b) for a, b in map(tuple, joined) if len({a, b} & mine) == 1 and len({a, b} & main) == 1]
                near = np.array([float(res.value(c)) for c in e["near_mm"]]) + [0, 0, floor]
                way = np.eye(3)["xyz".index(e["facing"][1])] * (1 if e["facing"][0] == "+" else -1)
                hit = False
                for t, _ in joint:
                    if ue.get_predefined_type(ifc.by_id(t)) == "JUNCTION" and len(open_at[t]) == 3:
                        got = pc.tee(open_at[t], *pc.expected(*sizes[target.id()]))
                        if got["way"] is not None and got["branch"]["facing"] @ way > 0.999 and abs((got["branch"]["at"] - near) @ got["way"]) <= 1:
                            hit = True
                            begins[f["name"], which], tee_of[t], LINES["tee_ends"][t] = got["branch"]["at"], f["name"], which
                if not hit:
                    problems.append(f"{say}: isn't joined to a tee in {target.Name} at that place")
                held.append({which: f"tee in {target.Name}"})
                continue
            else:
                parts = [p for p in [target, *ue.get_decomposition(target)] if getattr(p, "Representation", None)]
                nozzles = [m for p in parts for m in pc.mouths(*fine(p))]
                tried = sorted(((pc.meets(m, nozzles), k) for k, m in enumerate(ends)), key=lambda r: (len(r[0]["problems"]), r[0].get("gap_mm", 1e9), r[1]))
                got = tried[0][0] if tried else {"problems": ["the run has no open end left"]}
                problems += [f"{say}: {p}" for p in got["problems"][:2]]
                held.append({which: target.Name, **{k: x for k, x in got.items() if k != "problems"}})
                hit = [ends[tried[0][1]]] if tried and not got["problems"] else []
                begins.update({(f["name"], which): h["at"] for h in hit})
            if "reducer" in e and hit:  # it is the piece at the nozzle, or the one behind the flange there
                last = next(i for i, m in loose if m is hit[0])
                near = [styles[i] for i in mine if i in styles and (i == last or frozenset((i, last)) in joined)]
                if e["reducer"] not in near:
                    problems.append(f"{say}: has {'a reducer that is ' + str(near[0]) if near else 'no reducer'} there, expected {e['reducer']}")
                held[-1]["reducer"] = near[0] if near else None
            on_nozzles += hit if "on" in e else []
            ends = [m for m in ends if not any(m is h for h in hit)]
        for m in ends:
            loose_ends.append(f"{f['name']} is open at {[round(float(c)) for c in m['at']]}, where nothing joins it")
        mesh_of = {ifc.by_id(i).Name: i for i in mine if i in valves}
        standards = {faces[i] for i, _ in loose if i in mine and faces.get(i)} or {"PN16"}
        od, wall = pc.expected(*sizes[system.id()])
        for v in f.get("valves", []):
            el = mesh_of.pop(v["name"], None)
            if el is None:
                problems.append(f"{f['name']} has no valve {v['name']}")
                continue
            alike = [n for m in open_at[el][:1] if m["bolts"] for n in pc.standards_of(int(f["size"].upper()[2:]), m["od"], m["bolts"])]
            want = {"kind": v["kind"], "standard": v.get("flange") or f.get("flange") or next((n for n in alike if n in standards), min(standards)),
                    **{k: value(v, f"{k}_mm") for k in ("length", "height", "actuator") if f"{k}_mm" in v}}
            along = open_at[el][0]["facing"] if open_at[el] else np.eye(3)[0]
            if "stem" in v:
                want["stem"] = np.eye(3)["xyz".index(v["stem"][1])] * (1 if v["stem"][0] == "+" else -1)
            else:
                up = np.eye(3)[2 if abs(along[2]) < 0.9 else 0]
                want["stem"] = (up - (up @ along) * along) / np.linalg.norm(up - (up @ along) * along)
            got = pc.valve(*valves[el], od, wall, f["size"], want)
            if ue.get_predefined_type(ifc.by_id(el)) != pc.USES[v["kind"]]:
                got["problems"].append(f"is a {ue.get_predefined_type(ifc.by_id(el))} valve in the model, expected {pc.USES[v['kind']]}")
            if sum(el in p for p in joined) != 2:
                got["problems"].append(f"is bolted to {sum(el in p for p in joined)} flanges, expected 2")
            near = np.array([float(res.value(c)) for c in v["near_mm"]]) + [0, 0, floor]
            if got["way"] is not None:
                off = abs((got["at"] - near) @ got["way"])
                if off > 1:
                    got["problems"].append(f"sits {off:.0f} mm along the pipe from where the job puts it")
                nearest = min((pc.away(near, [m["at"] for m in open_at[i]]) for i in mine if len(open_at[i]) == 2 and i not in styles and i not in faces
                               and i not in valves and ue.get_predefined_type(ifc.by_id(i)) != "BEND"), default=np.inf)
                if np.linalg.norm(got["at"] - near) > nearest + 1:
                    got["problems"].append("isn't on the straight nearest to where the job puts it")
            problems += [f"{v['name']} {p}" for p in got["problems"]]
            LINES["valves"][v["name"]] = {"at": [*(got["at"] - [0, 0, floor])] if got["at"] is not None else None, "long": got["length_mm"], "flange": got["standard"]}
            measured[f["name"]]["valves"].append(f"{v['name']} {v['kind']} {got['standard']} {got['length_mm']:g} mm {f['size'].upper()}")
        problems += [f"{f['name']} has a valve {n} the job doesn't ask for" for n in mesh_of]
        m, ends_at = measured[f["name"]], {i: [x["at"] for x in open_at[i] if x["bolts"]] for i in mine}
        bolted = [i for i in mine if i in faces and (any(i in p and any(x["bolts"] for o in (p - {i}) & mine for x in open_at[o] if min((np.linalg.norm(x["at"] - a) for a in ends_at[i]), default=9e9) <= pc.MEET) for p in joined)
                                                     or any(h is x for h in on_nozzles for x in [y for j, y in loose if j == i] if x["bolts"]))]
        m["bolted"] = [(faces[i], next((f"DN{d}" for x in open_at[i] if not x["bolts"] for d in pc.PIPES if abs(pc.PIPES[d][0] - x["od"]) < 1), f["size"].upper())) for i in bolted]
        warnings += [f"{f['name']} is bolted to {ifc.by_id(group_of).Name}: pipes.csv has no gasket and bolts for that joint" for group_of in
                     sorted({s for s, ids in runs.items() if ids is not mine for p in joined if len(p & mine) == 1 and len(p & ids) == 1 and all(i in faces for i in p)
                             and all(any(min((np.linalg.norm(x["at"] - y["at"]) for j in p - {i} for y in open_at[j] if y["bolts"]), default=9e9) <= pc.MEET for x in open_at[i] if x["bolts"]) for i in p)})]
        spec = job.get("pipe_specs", {}).get(f.get("data", {}).get("spec"))
        if spec:
            problems += [f"{f['name']} {x}" for x in pc.spec_problems(f["data"]["spec"], spec, {
                "size": f["size"], "wall": wall, "standards": sorted({faces[i] for i in mine if faces.get(i)}), "valves": [(v["name"], v["kind"], LINES["valves"].get(v["name"], {}).get("flange")) for v in f.get("valves", [])],
                "materials": sorted({x.Name for i in mine for x in ue.get_materials(ifc.by_id(i)) if x})})]
        moves = [{k.removesuffix("_mm"): [float(res.value(c)) + (floor if i == 2 else 0) for i, c in enumerate(x)] if k == "at_mm"
                  else x if k == "diagonal" else float(res.value(x)) + (floor if k == "z_mm" else 0) for k, x in m.items()} for m in f.get("via", [])]
        asked = sum("reducer" in f[w] for w in ("from", "to"))
        if asked != sum(i in styles for i in mine):
            problems.append(f"{f['name']} has {sum(i in styles for i in mine)} reducers, expected {asked}")
        missed = pc.moves_missed([m for i in mine for m in open_at[i]], moves, pc.BENDS[int(f["size"].upper().replace("DN", ""))])
        problems += [f"{f['name']} doesn't follow its move {x}" for x in missed]
        m = measured[f["name"]]
        warnings += [f"{f['name']} has a bend of {a} degrees: no standard fitting has that, so it must be cut from a 90 degree one" for a in pc.odd_bends(m["bends"])]
        way = pc.way_along({i: ("bend" if i in arcs else "other", [x["at"] for x in open_at[i]], arcs.get(i)) for i in mine}, list(map(tuple, joined)))["order"]
        if way and (f["name"], "from") in begins and np.linalg.norm(way[-1][3] - begins[f["name"], "from"]) < np.linalg.norm(way[0][2] - begins[f["name"], "from"]):
            way = pc.turned(way)
        kinds = {v["name"]: v["kind"] for v in f.get("valves", [])}
        sides = {}  # of an exchanger from the job: its channel, with the tubes' nozzles, lies on the -x side of its own axes
        for w, p in (("from", way[0][2]), ("to", way[-1][3])) if way else ():
            on = next((el for q, el in built("equipment") if "exchanger" in q and "on" in f[w] and el == res.element(f[w]["on"])), None)
            if on:
                own = placement_mm(on)
                sides[w] = "tube" if float((np.asarray(p) - own[:3, 3]) @ own[:3, 0]) < 0 else "shell"
        LINES["order"][f["name"]] = {"enters": {ifc.by_id(i).GlobalId: a for i, _, a, *_ in way}, "ids": [i for i, *_ in way], "tees": tee_of, "ends": [("open", None) if "on" not in f[w] else ("line" if res.element(f[w]["on"]).id() in runs else "equipment", res.element(f[w]["on"]).Name, sides.get(w)) for w in ("from", "to")],
                                     "pieces": {**{i: ("reducer", narrows[i]) for i in mine if i in narrows}, **{i: (kinds.get(ifc.by_id(i).Name), ifc.by_id(i).Name) for i in mine if i in valves}}}
        problems += gauges_on(f, floor, od, [(i, a, [x["at"] for x in open_at[i]]) for i, _, a, *_ in way if len(open_at[i]) == 2 and not any(i in d for d in (arcs, styles, faces, valves))], props)
        LINES["lines"][f["name"]] = {"pipe_mm": sum(m["pipes"]), "ends": [next(iter(h.values())).removeprefix("tee in ") for h in held],
                                    "tag": our_data(system, "Line").get("Tag")}
        rows.append({"pipe": f["name"], "size": f["size"], "pipe_m": round(sum(m["pipes"]) / 1000, 3), "bends": len(m["bends"]), "tees": m["tees"],
                     "flanges": m["flanges"], **{k: m[k] for k in ("reducers", "valves") if m[k]}, "ends": held})
    for f, _ in made:  # its line, end to end, as the finished model has it
        on = LINES["order"][f["name"]] if f.get("stations") else {"ids": []}
        order = [("tee", tee_of[i]) if i in tee_of else on["pieces"][i] for i in on["ids"] if i in tee_of or i in on["pieces"]]
        for s in f.get("stations", []):
            blocks = s.get("blocks") or [f"{s['name']}-1", f"{s['name']}-2"]
            problems += [f"{f['name']}: {p}" for p in pc.station_problems(order, {"name": s["name"], "blocks": blocks, "bypass": f"{s['name']} bypass"})]
    every = set().union(*runs.values())
    group = {i: s for s, ids in runs.items() for i in ids}
    links = {i: {i} for i in every}
    for a, b in map(tuple, joined):  # what hangs together
        whole = links[a] | links[b]
        for i in whole:
            links[i] = whole
    for s, ids in runs.items():
        if ids and len({frozenset(links[i]) for i in ids}) > 1:
            problems.append(f"{ifc.by_id(s).Name} is in {len({frozenset(links[i]) for i in ids})} separate pieces")
    margins = {s.GlobalId: (f, s, value(f, "hole_margin_mm")) for f, s in made if "hole_margin_mm" in f}
    for f, s, margin in margins.values():
        straights = [[x["at"] for x in open_at[i]] for i in runs[s.id()] if len(open_at[i]) == 2 and ifc.by_id(i).is_a("IfcFlowSegment")]
        cut = [(rel.RelatingBuildingElement, rel.RelatedOpeningElement) for rel in ifc.by_type("IfcRelVoidsElement")
               if rel.RelatedOpeningElement.Name == f"Hole for {f['name']}"]
        next(r for r in rows if r["pipe"] == f["name"])["holes"] = sorted(host.Name or host.is_a() for host, _ in cut)
        for host, op in cut:
            problems += [f"{f['name']}: its hole in {host.Name or host.is_a()} {x}" for x in
                         pc.hole(shape_mm(op)[0], straights, pc.expected(f["size"], value(f, "wall_mm") if "wall_mm" in f else None)[0], margin)]
    others = [e for e in scene()["elements"]]
    for f, s in made:
        els = [e for e in others if e.is_a("IfcDiscreteAccessory") and (e.Name or "").startswith(f"{f['name']} support ")]
        props |= {e.id() for e in els}
        if "supports" not in f:
            problems += [f"{e.Name} isn't asked for" for e in els]
            continue
        mine, name = runs[s.id()], f["name"]
        od, dn = pc.expected(*sizes[s.id()])[0], int(f["size"].upper().replace("DN", ""))
        spacing = value(f["supports"], "spacing_mm") if "spacing_mm" in f["supports"] else pc.SPANS[dn]
        if spacing > pc.SPANS[dn]:
            warnings.append(f"{name}: supports up to {spacing:g} mm apart, more than the usual {pc.SPANS[dn]} mm for steel pipe of this size with water")
        straights = [i for i in mine if len(open_at[i]) == 2 and ifc.by_id(i).is_a("IfcFlowSegment")]
        way = pc.way_along({i: ("bend" if i in arcs else "other", [x["at"] for x in open_at[i]], arcs.get(i)) for i in mine}, list(map(tuple, joined)))
        near = touching(scene()["tree"], els, others, 2)
        into = scene()["tree"].clash_intersection_many(els, others, tolerance=0.001, check_all=True) if els else []
        spots, found = [], []
        for e in els:
            got = pc.support(*fine(e), [[x["at"] for x in open_at[i]] for i in straights], od)
            problems += [f"{e.Name} {p}" for p in got["problems"]]
            pipe = straights[got["on"]] if got["on"] is not None else None
            meets = lambda hits: {h.b.id() if h.a.id() == e.id() else h.a.id() for h in hits if e.id() in (h.a.id(), h.b.id())} - {e.id(), pipe}  # noqa: B023,E731
            touched = [ifc.by_id(i) for i in meets(near) | meets(into)]
            if not any(t.is_a(c) for t in touched for c in ("IfcSlab", "IfcRoof", "IfcBeam", "IfcFooting", "IfcWall")):
                own = scene()["mesh"][e.id()][0]
                touched += [t for t in others if any(t.is_a(c) for c in ("IfcSlab", "IfcRoof", "IfcFooting", "IfcWall")) and (scene()["mesh"][t.id()][0].min(0) <= own.max(0) + 2).all()
                            and (scene()["mesh"][t.id()][0].max(0) >= own.min(0) - 2).all() and pc.rests(own, *scene()["mesh"][t.id()])]
            kinds = {"above"} if got["over"] else {"floor", "wall"}
            holds = {"above": ("IfcSlab", "IfcRoof", "IfcBeam"), "floor": ("IfcSlab", "IfcFooting", "IfcBeam"), "wall": ("IfcWall",)}
            kind = next((k for k in ("above", "floor", "wall") if k in kinds and any(t.is_a(c) for t in touched for c in holds[k])), None)
            if kind is None:
                problems.append(f"{e.Name} touches no floor, wall, roof or beam that could hold it")
            elif f["supports"].get("from", kind) != kind:
                problems.append(f"{e.Name} is held from {kind}, expected {f['supports']['from']}")
            found.append(kind)
            problems += [f"{e.Name} runs into {ifc.by_id(i).Name or ifc.by_id(i).is_a()}" for i in meets(into)]
            if got["problems"] or kind is None or meets(into):
                flagged.add(e.id())
            if pipe is not None:
                spots.append(pc.station(way, pipe, got["at"]))
        held = ["on" in f["from"], "on" in f["to"]]
        if held[0] != held[1]:  # which end of the way is the open one?
            e = f["to" if held[0] else "from"]
            free = np.array([float(res.value(c)) for c in e["at_mm"]]) + [0, 0, placement_mm(res.element(f["container"]))[2, 3]]
            held = [np.linalg.norm(way["order"][0][2] - free) > 1, np.linalg.norm(way["order"][-1][3] - free) > 1]
        problems += [f"{name}: {p}" for p in pc.far_apart(spots, way["long"], held, spacing)]
        measured[name]["supports"] = [k or "held by nothing" for k in found]
        next(r for r in rows if r["pipe"] == name)["supports"] = measured[name]["supports"]
    hits = scene()["tree"].clash_intersection_many([ifc.by_id(i) for i in every], others, tolerance=0.001, check_all=True) if every else []
    seen = set()
    for h in hits:
        a, b = h.a.id(), h.b.id()
        a, b = (a, b) if a in every else (b, a)
        if a == b or b in props or frozenset((a, b)) in joined or frozenset((a, b)) in seen:
            continue
        seen.add(frozenset((a, b)))
        name, other = ifc.by_id(group[a]).Name, ifc.by_id(b)
        if b not in every and any(other.is_a(c) for c in ("IfcWall", "IfcSlab", "IfcRoof", "IfcCovering", "IfcCurtainWall")):
            say = f"{name} goes through {other.Name or other.is_a()}: "
            if ifc.by_id(group[a]).GlobalId in margins:  # the job asked for its holes to be cut
                problems += [say + "no hole is cut there, or it is too small"] if say + "no hole is cut there, or it is too small" not in problems else []
            else:
                warnings += [say + "it needs an opening there"] if say + "it needs an opening there" not in warnings else []
        else:
            problems.append(f"{ifc.by_id(a).Name} runs into {other.Name or other.is_a()} ({h.distance * 1000:.0f} mm)")
            flagged.add(a)
    problems = ways_round(problems) + problems
    problems += pc.list_problems(pc.read_list(folder / "pipes.csv"), measured)
    problems += loose_ends  # last: mostly what follows from the faults above
    return not problems, {"pipes": rows, "joints": len(pairs), "problems": problems[:12], "found": len(problems), **({"warnings": warnings[:12]} if warnings else {})}


LINES = {"lines": {}, "valves": {}, "order": {}, "tee_ends": {}, "gauges": {}, "along": {}, "stands": {}}  # what c_pipes measured of each line and valve, for the lists and the P&ID


def gauges_on(f, floor, od, straights, props):
    """The gauges the job puts on one line: each one there once, of the right kind, on the outside of the straight nearest to where it was asked, with its parts, and
    in nothing else. straights: [(a pipe's id, where the line enters it, its two ends)]; props: what may touch a pipe, gets them. Says what is wrong."""
    import gaugecheck
    kinds = {"pressure_gauge": ("IfcFlowInstrument", "PRESSUREGAUGE"), "thermometer": ("IfcFlowInstrument", "THERMOMETER"), "pressure_transmitter": ("IfcSensor", "PRESSURESENSOR"),
             "temperature_transmitter": ("IfcSensor", "TEMPERATURESENSOR")}
    out, axis = [], lambda say: np.eye(3)["xyz".index(say[1])] * (1 if say[0] == "+" else -1)
    for g in f.get("gauges", []):
        found = [e for e in scene()["elements"] if e.Name == g["name"] and our_data(e, "Instrument")]
        if len(found) != 1:
            out.append(f"{f['name']} has {len(found) or 'no'} instrument{'s' if len(found) > 1 else ''} {g['name']}")
            continue
        el, near = found[0], np.array([float(res.value(c)) for c in g["near_mm"]]) + [0, 0, floor]
        if ifc.schema != "IFC2X3" and (el.is_a(), el.PredefinedType) != kinds[g["kind"]]:
            out.append(f"{g['name']} is {el.is_a()} {el.PredefinedType}, expected {' '.join(kinds[g['kind']])}")
        spots = []
        for i, begins, (a, b) in straights:
            a, b = (a, b) if np.linalg.norm(a - begins) <= np.linalg.norm(b - begins) else (b, a)
            long = np.linalg.norm(b - a)
            at = a + (b - a) / long * np.clip((near - a) @ (b - a) / long, 0, long)
            spots.append((float(np.linalg.norm(at - near)), i, float(np.linalg.norm(at - a)), at, (b - a) / long))
        if not spots:
            out.append(f"{g['name']} has no straight pipe to stand on")
            continue
        _, i, along, at, way = min(spots, key=lambda s: s[0])
        got = gaugecheck.measure(*fine(el), g["kind"], od, at, way, axis(g["facing"]), front=axis(g["front"]) if "front" in g else None, **{k: value(g, f"{k}_mm") for k in ("case", "reach") if f"{k}_mm" in g})
        out += [f"{g['name']} {p}" for p in got["problems"]]
        LINES["along"].setdefault(i, []).append((along, g["name"]))
        LINES["stands"].setdefault(f["name"], []).append({"name": g["name"], "at": at})
        LINES["gauges"][g["name"]] = [*(at + axis(g["facing"]) * got["reach_mm"] - [0, 0, floor])]
        props.add(el.id())
        others = [e for e in scene()["elements"] if e != el]
        hits = scene()["tree"].clash_intersection_many([el], others, tolerance=0.001, check_all=True)
        into = {(h.b if h.a.id() == el.id() else h.a).id() for h in hits} - {i}
        out += [f"{g['name']} runs into {ifc.by_id(j).Name or ifc.by_id(j).is_a()}" for j in sorted(into)]
    asked = {g["name"] for q, _ in built("pipe") for g in q.get("gauges", [])}
    mine = [e.Name for e in scene()["elements"] if our_data(e, "Instrument").get("Line") == f["name"]]
    return out + [f"{f['name']} has an instrument {n} the job doesn't ask for" for n in mine if n not in asked]


def pid_lines(gauges=True):
    """The job's lines as c_pipes measured them, for pidcheck; None and a message when one couldn't be followed."""
    lines = []
    for f, _ in built("pipe"):
        o = LINES["order"].get(f["name"])
        if o is None or f["name"] not in LINES["lines"]:
            return None, f"{f['name']} couldn't be followed from end to end: see the pipes check"
        pieces = [q for i in o["ids"] for q in (("tee", o["tees"][i], LINES["tee_ends"][i]) if i in o["tees"] else o["pieces"].get(i), *(("gauge", n) for _, n in sorted(LINES["along"].get(i, [])) if gauges))]
        lines.append({"name": f["name"], "size": f["size"], "tag": LINES["lines"][f["name"]]["tag"], "ends": o["ends"], "pieces": [p for p in pieces if p]})
    return lines, None


def c_pid_match():
    """The diagram the job gives in validation.pid against the finished model: equipment, lines, sizes, ends, direction, and what is on each line, in order."""
    import pidcheck
    lines, wrong = pid_lines(gauges=False)  # a diagram written into the job doesn't say its instruments
    if wrong:
        return False, {"problems": [wrong]}
    met = [name for ln in lines for kind, name, *_ in ln["ends"] if kind == "equipment"]
    problems = pidcheck.differences(lines, job["validation"]["pid"], list(dict.fromkeys([*met, *(el.Name for op in ("vessel", "equipment") for _, el in built(op))])))
    return not problems, {"lines": len(lines), "problems": problems[:40], "found": len(problems)}


def model_kinds():
    """{equipment the job made: its kind, as diagrams name it}."""
    kinds = {el.Name: "silo" if f.get("kind") == "silo" else "drum" if "saddles" in f.get("support", {}) else f.get("kind", "tank") for f, el in built("vessel")}
    kinds |= {el.Name: next((k for k in ("pump", "exchanger", "relief") if k in f), {"machine": "box"}.get(f.get("kind", "machine"), f.get("kind"))) for f, el in built("equipment")}
    return kinds


def c_flow_diagram():
    """The flow diagram that this plant was designed from: the same equipment, and lines that lead where its streams go."""
    import pidcheck
    lines, wrong = pid_lines()
    if wrong:
        return False, {"problems": [wrong]}
    name = job["validation"]["flow_diagram"]
    flow = json.loads((folder / "inputs" / f"{name}.json").read_text(encoding="utf-8"))
    kinds = {n: "box" for ln in lines for kind, n, *_ in ln["ends"] if kind == "equipment"} | model_kinds()
    problems = pidcheck.against_flow(lines, flow, kinds)
    return not problems, {"flow_diagram": flow["job_id"], "streams": len(flow["streams"]), "problems": problems[:40], "found": len(problems)}


def c_pid():
    """The P&ID says what the finished model says: equipment, each line's number, ends and direction, and its valves, branches and reducers in the order
    their solids have along it; with the instruments and signals the job adds. Its symbols are told by their shapes, and all of it shows on the picture."""
    import pidcheck
    import pipeplancheck as pk
    if len(sheets["diagrams"]) != 1:
        return False, {"problems": [f"{len(sheets['diagrams'])} P&ID sheets, expected 1"]}
    sheet, (lines, wrong) = sheets["diagrams"][0], pid_lines()
    if wrong:
        return False, {"problems": [wrong]}
    kinds = model_kinds()
    want = pidcheck.from_model(lines, job["outputs"]["drawings"]["pid"], kinds)
    problems = pidcheck.problems(sheet["root"], want)
    if sheet["px"]:
        problems += pidcheck.unseen(sheet["root"], lambda pts: pk.ink(sheets["gray"], sheet["px"], pts),
                                    lambda b: pk.word_ink(sheets["gray"], sheet["px"], (np.array(b[0]), b[1], b[2], np.array(b[3]))))
    return not problems, {"equipment": [e["tag"] for e in want["equipment"]], "lines": {ln["name"]: [p.get("tag") or p.get("line") for p in ln["parts"]] for ln in want["lines"]},
                          "instruments": [i["tag"] for i in want["instruments"]], "problems": problems[:12], "found": len(problems)}


def c_line_lists():
    """lines.csv and valves.csv, cell by cell: the job's data, and the lengths, ends, valves and tags measured in the finished model."""
    import linelistcheck as lc
    asked = [{"name": f["name"], "size": f["size"], "data": f.get("data", {}), "valves": f.get("valves", [])} for f, _ in built("pipe")]
    lines, valves = (lc.read(folder / n) for n in ("lines.csv", "valves.csv"))
    problems = lc.problems(asked, lines, valves, LINES["lines"], {k: v for k, v in LINES["valves"].items() if v["at"] is not None}, job["outputs"].get("lists", {}).get("first_number", 101))
    gauges = [{"name": g["name"], "kind": g["kind"], "line": f["name"], "case": value(g, "case_mm") if "case_mm" in g else 100.0} for f, _ in built("pipe") for g in f.get("gauges", [])]
    instruments = lc.read(folder / "instruments.csv") if (folder / "instruments.csv").is_file() else []
    problems += lc.instrument_problems(gauges, instruments, LINES["gauges"], {n: s["tag"] for n, s in LINES["lines"].items()})
    if sheets:
        problems += lc.sheet_problems(sheets["line_lists"], lines, valves, instruments)
    return not problems, {"lines": len(lines), "valves": len(valves), **({"instruments": len(instruments)} if gauges else {}), "tags": [r["Tag"] for r in lines if r["Tag"]][:40], "problems": problems[:12], "found": len(problems)}


def ways_round(problems):
    """What the worker suggests for the runs these problems are about: untested here, the next run of the job is measured like any other."""
    return [f"{name}: {say}" for name, say in native.get("ways_round", {}).items() if any(p.startswith(f"{name} ") for p in problems)]


def c_clearance():
    """The free space the job asks for beside equipment: nothing in the way, other than what `ignore` names."""
    import pipecheck as pc
    rows, ok = [], True
    for item in v["clearance"]:
        el = res.element(item["around"])
        parts = [p for p in [el, *ue.get_decomposition(el)] if p.id() in scene()["mesh"]]
        if not parts:
            raise ValueError(f"{item['around']} has no geometry to keep space around")
        m = placement_mm(el)
        if abs(m[2, 2] - 1) > 1e-6:
            raise ValueError(f"{el.Name}: space can only be kept beside something that stands upright")
        own = lambda verts: (verts - m[:3, 3]) @ m[:3, :3]  # noqa: E731
        verts = np.vstack([own(scene()["mesh"][p.id()][0]) for p in parts])
        st = storey_of(el)
        floor = (placement_mm(st)[2, 3] if st else 0) - m[2, 3]
        skip = {p.id() for p in parts} | ({e.id() for e in sel.filter_elements(ifc, item["ignore"])} if "ignore" in item else set())
        for zone in pc.zones(verts.min(0), verts.max(0), item["sides"], item["distance_mm"], floor, item.get("height_mm", 2000)):
            there = []
            for e in scene()["elements"]:
                if e.id() not in skip:
                    far = pc.reaches(own(scene()["mesh"][e.id()][0]), scene()["mesh"][e.id()][1], zone["lo"], zone["hi"])
                    if far:
                        there.append((far, e.Name or e.is_a()))
                        flagged.add(e.id())
            ok &= not there
            rows.append({"around": el.Name, "side": zone["side"], "distance_mm": item["distance_mm"], "ok": not there,
                         **({"in_the_way": [f"{n} ({s:.0f} mm of it)" for s, n in sorted(there, reverse=True)[:8]]} if there else {})})
    ways = ways_round([t for r in rows for t in r.get("in_the_way", [])])
    return ok, {"zones": rows, **({"problems": ways} if ways else {})}


flagged = set()  # entity ids the layout check points at: red in the previews


def c_layout():
    """Floating, wrong storey, outside the building, far away (layoutcheck.py), for what this job made or moved."""
    from layoutcheck import TOUCH_MM, findings
    want = v.get("layout")
    s = scene()
    skip = {e.id() for e in sel.filter_elements(ifc, want["ignore"])} if want is not None and want.get("ignore") else set()
    storeys = {st.id(): float(placement_mm(st)[2, 3]) for st in ifc.by_type("IfcBuildingStorey")}
    items = []
    for el in s["elements"]:
        verts = s["mesh"][el.id()][0]
        st, whole = storey_of(el), ue.get_aggregate(el)
        items.append({"id": el.id(), "name": el.Name or el.GlobalId, "class": el.is_a(), "lo": verts.min(0), "hi": verts.max(0),
                      "storey": st.id() if st else None,
                      "group": whole.id() if whole is not None and whole.is_a("IfcElement") else None})
    contacts = []
    if len(items) > 1:
        every, tree = s["elements"], s["tree"]
        near = touching(tree, every, every, TOUCH_MM)
        into = tree.clash_intersection_many(every, every, tolerance=0.0, check_all=True)  # clearance skips these
        contacts = list({(h.a.id(), h.b.id()) for h in (*near, *into) if h.a.id() != h.b.id()})
    for rel in ifc.by_type("IfcRelFillsElement"):  # a door or window is held by the wall its opening is in
        hosts = [r.RelatingBuildingElement.id() for r in rel.RelatingOpeningElement.VoidsElements]
        contacts += [(rel.RelatedBuildingElement.id(), h) for h in hosts]
    own = own_ids()
    only = ({it["id"] for it in items} if own is None else own) - skip
    found = findings(items, contacts, storeys, only)
    flagged.update(f.pop("id") for f in found)
    return want is None or len(found) <= want.get("max", 0), {  # {} asks for none at all
        "elements": len(items), "warnings" if want is None else "findings": found[:20], "found": len(found)}


def c_bonsai_and_preview():
    import bpy
    t = time.time()
    loaded = load_model(model_path)
    need = [p for p in ifc.by_type("IfcProduct") if p.Representation and p.is_a() not in NOT_LOADED]
    missing = [f"{p.is_a()}/{p.Name}" for p in need if p.id() not in loaded]
    detail = {"products_with_geometry": len(need), "loaded": len(need) - len(missing), "missing": missing[:10],
              "seconds": round(time.time() - t, 1)}
    short = []
    for p in need:
        real, o = scene()["mesh"].get(p.id()), loaded.get(p.id())
        if real is None or o is None or o.type != "MESH" or getattr(p, "HasOpenings", None):  # Bonsai may leave many holes uncut: no fault of the shape
            continue
        o.data.calc_loop_triangles()
        at, tri = np.empty(3 * len(o.data.vertices)), np.empty(3 * len(o.data.loop_triangles), np.int64)
        o.data.vertices.foreach_get("co", at)
        o.data.loop_triangles.foreach_get("vertices", tri)
        turn = np.array(o.matrix_world)
        said = partly(((at.reshape(-1, 3) @ turn[:3, :3].T + turn[:3, 3]) * 1000, tri.reshape(-1, 3)), (np.asarray(real[0]), np.asarray(real[1])))
        if said:
            short.append(f"{p.is_a()}/{p.Name}: Blender shows {said}")
    checks["bonsai_loads"] = {"ok": not missing and not short, **detail, **({"shown_in_part": short[:10], "shown_in_part_count": len(short)} if short else {})}
    previews = {}
    if job["outputs"].get("preview", True):
        shown = [loaded[p.id()] for p in need if p.id() in loaded]
        tint({loaded[p.id()]: f"{p.is_a()} {getattr(p, 'PredefinedType', None) or ''}" for p in need if p.id() in loaded}, {loaded[i] for i in flagged if i in loaded})
        ok, why = render_preview(folder / "preview.png", shown)
        previews["preview.png"] = {"ok": ok, "detail": why, "frames": "whole model"}
        named = [e for k, e in aliases.items() if k not in ("project", "site", "building", "body") and e.is_a("IfcProduct")]
        named += [p for e in aliases.values() if e.is_a("IfcSystem") for r in e.IsGroupedBy for p in r.RelatedObjects]  # a pipe run's pieces
        named += [p for e in named if not getattr(e, "Representation", None) for p in (ue.get_parts(e) or [])]  # assemblies: their parts
        focus_ids = {e.id() for e in named if getattr(e, "Representation", None)}
        focus = [loaded[i] for i in focus_ids if i in loaded]
        if focus and len(focus) < len(shown):
            ok2, why2 = render_preview(folder / "preview_focus.png", focus, isolate=True)
            previews["preview_focus.png"] = {"ok": ok2, "detail": why2, "frames": "elements this job named, others hidden"}
        if shown:
            floors = [placement_mm(st)[2, 3] / 1000 for st in ifc.by_type("IfcBuildingStorey")]
            ok3, why3 = render_sheet(folder / "preview_sheet.png", shown, min(floors, default=None))
            previews["preview_sheet.png"] = {"ok": ok3, "detail": why3, "frames": "whole model from four sides"}
        checks["preview"] = {"ok": all(p["ok"] for p in previews.values()), "files": previews}


try:
    check("schema_valid", c_schema)
    check("aliases_present", c_aliases)
    if job["document_type"] == "ifc_edit":
        check("base_preserved", c_base_preserved)
    if any(f["op"] == "move_wall" for f in job["features"]):
        check("moves", c_moves)
    if any(f["op"] == "add_storey" for f in job["features"]):
        check("new_storey", c_new_storey)
    if any(f["op"] == "remove_wall" for f in job["features"]):
        check("taken_out", c_taken_out)
    if any(f["op"] == "split_room" for f in job["features"]):
        check("split_room", c_split_room)
    if any(f["op"] == "change_opening" for f in job["features"]):
        check("openings", c_openings)
    if ifc.by_type("IfcRelFillsElement"):
        check("doors_and_windows", c_doors_and_windows)
    for key, fn in (("expect_counts", c_counts), ("expect_props", c_props), ("expect_bbox_mm", c_bbox),
                    ("step_match", c_step_match), ("expect_quantities", c_quantities), ("clash", c_clash), ("clearance", c_clearance), ("ids", c_ids)):
        if key in v:
            check(key, fn)
    if any(f["op"] in ("insert_step", "insert_assembly") for f in job["features"]):
        check("step_parts", c_step_parts)
    if job["outputs"].get("quantities"):
        check("quantities_csv", c_quantities_csv)
    if job["outputs"].get("step"):
        check("step_export", c_step_export)
    if job["outputs"].get("glb"):
        check("glb", c_glb)
    if job.get("strength"):
        check("strength", c_strength)
    if job["outputs"].get("pcf"):
        check("pcf", c_pcf)
    if job["outputs"].get("weights"):
        check("weights", c_weights)
    if any(f.get("flow") for f in job["features"] if f["op"] == "pipe"):
        check("pressure_drop", c_pressure_drop)
    if swing_jobs() or native.get("door_swings"):
        check("door_swings", c_door_swings)
    if native.get("gates") or gates() or any(c.ContextIdentifier == "Clearance" for c in ifc.by_type("IfcGeometricRepresentationSubContext")):
        check("gates", c_gates)
    for op, name, fn in (("steel_hall", "steel_halls", c_steel_halls), ("pipe_rack", "pipe_racks", c_pipe_racks), ("platform", "platforms", c_platforms), ("pallet_racking", "pallet_racking", c_racking), ("conveyor", "conveyors", c_conveyors), ("overhead_crane", "overhead_cranes", c_cranes), ("duct", "ducts", c_ducts), ("cable_tray", "cable_trays", c_cable_trays), ("vessel", "vessels", c_vessels), ("equipment", "equipment_shapes", c_equipment_shapes), ("rack_lines", "rack_lines", c_rack_lines), ("hall_cladding", "hall_claddings", c_hall_claddings), ("hall_foundations", "hall_foundations", c_hall_foundations), ("footing", "footings", c_footings), ("pit", "pits", c_pits), ("bund", "bunds", c_bunds), ("loading_dock", "loading_docks", c_docks), ("floor_joints", "floor_joints", c_floor_joints), ("column", "columns", c_columns), ("beam", "beams", c_beams), ("stair", "stairs", c_stairs), ("ramp", "ramps", c_ramps), ("railing", "railings", c_railings), ("roof", "roofs", c_roofs), ("dormer", "dormers", c_dormers), ("roof_window", "roof_windows", c_roof_windows), ("slab_opening", "slab_openings", c_slab_openings),
                         ("curved_wall", "curved_walls", c_curved_walls), ("pipe", "pipes", c_pipes)):
        if native.get("built", {}).get(op) or of_kind(op):
            check(name, fn)
    if of_kind("duct") or of_kind("cable_tray"):
        check("duct_list", c_duct_list)
    if job["outputs"].get("drawings"):
        check("drawings", c_drawings)
        if sheets:
            check("schedule", c_schedule)
            check("dxf", c_dxf)
            if job["outputs"].get("dwg"):
                check("dwg", c_dwg)
        if sheets and (sheets["foundations"] or ifc.by_type("IfcFooting")):
            check("foundation_plan", c_foundation_plan)
        if sheets.get("views") and any(e.is_a(k) for e in scene()["elements"] for k in ("IfcDistributionElement", "IfcFurnishingElement", "IfcTransportElement", "IfcBuildingElementProxy")):
            check("equipment", c_equipment)
        if sheets and (machines() or sheets["lists"]):
            check("equipment_names", c_equipment_names)
        if sheets.get("plans") and loose_members():
            check("beam_plans", c_beam_plans)
        if sheets.get("plans") and conveyors_made():
            check("conveyor_plans", c_conveyor_plans)
        if sheets.get("plans") and cranes_made():
            check("crane_plans", c_crane_plans)
        if sheets.get("plans") and (ifc.by_type("IfcRampFlight") or ifc.by_type("IfcRamp")):
            check("ramp_plans", c_ramp_plans)
        if sheets.get("plans") and dug_or_bunded():
            check("pit_names", c_pit_names)
        if sheets.get("plans") and native.get("gates"):
            check("gate_symbols", c_gate_symbols)
        if sheets.get("plans") and native.get("built", {}).get("floor_joints"):
            check("joint_lines", c_joint_lines)
        if sheets.get("plans") and (ifc.by_type("IfcWindow") or ifc.by_type("IfcDoor")):
            check("high_windows", c_high_windows)
        if sheets.get("plans") and pipe_lines():
            check("pipe_plans", c_pipe_plans)
        if sheets.get("plans") and duct_runs():
            check("duct_plans", c_duct_plans)
        if any(v["kind"] != "plan" for v in sheets.get("views", ())) and pipe_lines():
            check("pipe_views", c_pipe_views)
        if sheets.get("views") and pipe_lines():
            check("pipe_heights", c_pipe_heights)
        if "isometrics" in sheets and (sheets["isometrics"] or of_kind("pipe") or (native.get("drawings") or {}).get("isometrics_left_out")):
            check("isometrics", c_isometrics)
        if "diagrams" in sheets and isinstance(job["outputs"]["drawings"], dict) and (job["outputs"]["drawings"].get("pid") not in (None, False) or sheets["diagrams"]):
            check("pid", c_pid)
    if (job.get("validation") or {}).get("pid"):
        check("pid_match", c_pid_match)
    if (job.get("validation") or {}).get("flow_diagram"):
        check("flow_diagram", c_flow_diagram)
    if of_kind("pipe") and (job["outputs"].get("lists") is not None or any(f.get("data") is not None or f.get("gauges") for f in of_kind("pipe"))):
        check("line_lists", c_line_lists)
    if of_kind("grid_lines") or sheets.get("views") and ifc.by_type("IfcGrid"):
        check("grid", c_grid)
    check("layout", c_layout)
    progress("verify", "bonsai_and_preview")
    try:
        c_bonsai_and_preview()
    except Exception as exc:
        checks.setdefault("bonsai_loads", {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
    failed = [k for k, c in checks.items() if not c["ok"]]
    write_json(folder / "evidence.json", {"status": "PASS" if not failed else "FAIL", "failed": failed, "checks": checks,
                                          "seconds": round(time.time() - START, 2)})
    progress("done", "PASS" if not failed else "FAIL " + ",".join(failed))
except Exception:
    write_json(folder / "evidence.json", {"status": "ERROR", "failed": ["verifier"], "checks": checks,
                                          "error": traceback.format_exc()[-1500:]})
    raise SystemExit(1)
