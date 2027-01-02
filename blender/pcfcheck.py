"""The checks' own reading of PCF files: is every piece of every line of the model in its file, as what it is, with its ends, corner and branch where the
solid has them and its bore as measured on it, and nothing else? No code is shared with pcf.py or isometric.py."""
import re

import numpy as np

TOL = 0.5  # mm
OUTSIDE = {15: 21.3, 20: 26.9, 25: 33.7, 32: 42.4, 40: 48.3, 50: 60.3, 65: 76.1, 80: 88.9, 100: 114.3, 125: 139.7, 150: 168.3, 200: 219.1, 250: 273.0, 300: 323.9}
WANT = {"BEND": ("ELBOW", "ELBW"), "JUNCTION": ("TEE", "TEBW"), "CONNECTOR": ("FLANGE", "FLWN"), "TRANSITION": ("REDUCER", "RCBW REBW")}
VALVE = {"ISOLATING": "VTFL VBFL", "REGULATING": "VGFL CVFL", "CHECK": "CKFL"}
WORDS = {"gate": "VTFL", "ball": "VBFL", "globe": "VGFL", "check": "CKFL", "control": "CVFL"}


def read(text):
    """(header {keyword: value}, [{"kind", keyword: [values]}], {item code: description})."""
    head, parts, codes, now = {}, [], {}, None
    lines = text.splitlines()
    cut = lines.index("MATERIALS") if "MATERIALS" in lines else len(lines)
    for row in lines[:cut]:
        key, _, value = row.strip().partition(" ")
        if not row.startswith(" "):
            if value:
                head[key], now = value, None
            else:
                now = {"kind": key}
                parts.append(now)
        elif now is not None:
            now.setdefault(key, []).append(value)
        else:
            head[key] = value
    code = None
    for row in lines[cut + 1:]:
        key, _, value = row.strip().partition(" ")
        if key == "ITEM-CODE":
            code = value
        elif key == "DESCRIPTION" and code:
            codes[code] = value
        elif row.strip() and not row.startswith(" "):  # a component after the list has begun
            parts.append({"kind": key})
    return head, parts, codes


def _point(value):
    n = [float(v) for v in value.split()]
    return np.array(n[:3]), (int(n[3]) if len(n) > 3 else None)


def _round(verts, at, way):
    """The outside of the solid where it ends at `at`, square to `way`: the widest there."""
    flat = np.abs((verts - at) @ way) < 0.2
    far = np.linalg.norm(verts[flat] - at, axis=1)
    return next((dn for dn, od in OUTSIDE.items() if len(far) and abs(far.max() - od / 2) < 0.4), None)


def _piped(el, of):
    """Is it a piece of pipe? Ducts, cable carriers and cables are flow segments too."""
    other = ("Duct", "CableCarrier", "Cable")
    return el.is_a("IfcFlowSegment") and not any(el.is_a(f"Ifc{k}Segment") or of is not None and of.is_a(f"Ifc{k}SegmentType") for k in other)


def check(ifc, folder, mesh, only=None):
    """mesh(element) -> (corners in mm, triangles). only: the names of the lines to look for (default: all). Returns (problems, what was found)."""
    import ifcopenshell.util.element as ue
    import ifcopenshell.util.placement as up
    import ifcopenshell.util.unit as uu
    k, problems, count, seen = uu.calculate_unit_scale(ifc) * 1000, [], 0, 0
    files = {}
    for f in sorted(folder.glob("*.pcf")):
        head, parts, codes = read(f.read_text(encoding="ascii", errors="replace"))
        files.setdefault(head.get("PIPELINE-REFERENCE"), []).append((f.name, head, parts, codes))
    for system in ifc.by_type("IfcSystem"):
        els = [e for r in system.IsGroupedBy for e in r.RelatedObjects if e.is_a("IfcElement") and e.Representation]
        if not any(_piped(e, ue.get_type(e)) for e in els):
            continue
        if only is not None and system.Name not in only:
            continue
        name = " ".join(system.Name.encode("ascii", "replace").decode().split())
        here = files.pop(name, [])
        if len(here) != 1:
            problems.append(f"{name}: there {'is no file' if not here else 'are several files'} for it")
            continue
        (file, head, parts, codes), = here
        seen += 1
        say = lambda what: problems.append(f"{file}: {what}")  # noqa: E731, B023
        if head.get("UNITS-BORE") != "MM" or head.get("UNITS-CO-ORDS") != "MM":
            say("it isn't in millimetres")
        given = {}
        for p in parts:
            if "UCI" in p:
                given.setdefault(p["UCI"][0], []).append(p)
            elif not re.match(r"END-|SUPPORT$", p["kind"]):
                say(f"a {p['kind']} says of no piece of the model that it is that")
        for guid in set(given) - {e.GlobalId for e in els}:
            say(f"{given[guid][0]['kind']} {guid} isn't a piece of this line")
        spots = []
        for e in els:
            rows, called = given.get(e.GlobalId, []), e.Name or e.GlobalId
            if len(rows) != 1:
                say(f"{called} is in it {len(rows)} times")
                continue
            row, kind = rows[0], (ue.get_predefined_type(e) or "")
            count += 1
            made_of = ue.get_type(e)
            words = ((made_of.Name if made_of else "") or "").lower()
            valve = made_of is not None and made_of.is_a("IfcValveType") or e.is_a("IfcValve")
            want, skeys = ("VALVE INSTRUMENT", next((v for w, v in WORDS.items() if re.search(rf"\b{w}\b", words)), VALVE.get(kind, ""))) if valve else WANT.get(kind, ("PIPE", ""))
            if not any(row["kind"].startswith(w) for w in want.split()) or (skeys and row.get("SKEY", [""])[0] not in skeys.split()):
                say(f"{called} is a {row['kind']} {row.get('SKEY', [''])[0]} in it, not a {want} {skeys}")
            ports = [p for r in e.IsNestedBy for p in r.RelatedObjects if p.is_a("IfcDistributionPort")] if hasattr(e, "IsNestedBy") else []
            ports = ports or [r.RelatingPort for r in getattr(e, "HasPorts", ())]
            places = [up.get_local_placement(p.ObjectPlacement) for p in ports]
            there = [(m[:3, 3] * k, m[:3, 2]) for m in places]
            said = [_point(v) for key in ("END-POINT", "BRANCH1-POINT") for v in row.get(key, [])]
            left = list(there)
            verts = np.asarray(mesh(e)[0], float)
            for at, bore in said:
                hit = next((i for i, (q, _) in enumerate(left) if np.linalg.norm(q - at) < TOL), None)
                if hit is None:
                    say(f"{called} has no end at {', '.join(f'{c:.1f}' for c in at)}")
                    continue
                q, way = left.pop(hit)
                spots.append((at, bore, called))
                real = _round(verts, q, way) if not valve else None
                if real is not None and real != bore:
                    say(f"{called} is DN{real} at an end where it says {bore}")
                if real is None and kind != "CONNECTOR" and not valve:
                    say(f"the size of {called} at an end couldn't be measured")
            if left:
                say(f"{called}: {len(left)} of its ends aren't in it")
            if kind == "BEND" and len(there) == 2:
                (a, u), (b, v) = there
                s = np.linalg.lstsq(np.stack([u, -v], 1), b - a, rcond=None)[0]
                if "CENTRE-POINT" not in row or np.linalg.norm(_point(row["CENTRE-POINT"][0])[0] - (a + s[0] * u)) > TOL:
                    say(f"the corner of {called} isn't where its two ends meet")
            if kind == "JUNCTION" and len(there) == 3:
                far = max(((a, b) for i, (a, _) in enumerate(there) for b, _ in there[:i]), key=lambda q: np.linalg.norm(q[0] - q[1]))
                branch = next(q for q, _ in there if all(np.linalg.norm(q - f) > TOL for f in far))
                if "CENTRE-POINT" not in row or np.linalg.norm(_point(row["CENTRE-POINT"][0])[0] - sum(far) / 2) > TOL:
                    say(f"the middle of {called} isn't where it is in the model")
                if np.linalg.norm(_point(row.get("BRANCH1-POINT", ["0 0 0"])[0])[0] - branch) > TOL:
                    say(f"the branch of {called} isn't where it is in the model")
            if "FLAT-DIRECTION" in row:
                top = [verts[np.abs((verts - q) @ w) < 0.2][:, 2] for q, w in there]
                level = "UP" if abs(top[0].max() - top[1].max()) < 1 else "DOWN" if abs(top[0].min() - top[1].min()) < 1 else None
                if row["FLAT-DIRECTION"][0] != level:
                    say(f"{called} is level at its {'top' if level == 'UP' else 'bottom'}, which isn't what it says")
            elif row["kind"] == "REDUCER-ECCENTRIC":
                say(f"{called} doesn't say which side is level")
            if codes.get(row.get("ITEM-CODE", [""])[0]) is None:
                say(f"{called} has no description among the materials")
            elif made_of is not None and " ".join((made_of.Name or "").replace("_", " ").split()).lower() not in codes[row["ITEM-CODE"][0]].lower():
                say(f"{called} is described as {codes[row['ITEM-CODE'][0]]!r}")
        for i, (at, bore, called) in enumerate(spots):
            for at2, bore2, called2 in spots[:i]:
                if np.linalg.norm(at - at2) < TOL and bore != bore2:
                    say(f"{called} and {called2} meet with bores {bore} and {bore2}")
    problems += [f"{f[0]}: there is no line {name!r} in the model" for name, here in files.items() for f in here]
    return problems, {"lines": seen, "components": count}
