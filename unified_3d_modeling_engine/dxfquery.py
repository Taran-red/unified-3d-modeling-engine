"""Looks into a DXF drawing: its layers, blocks and texts, the things a drafting job's `select` would choose, and what differs between two versions."""
import json
import sys
from collections import Counter
from pathlib import Path

import jsonschema

ROOT = Path(__file__).resolve().parent.parent
TEXTS, NAMES, CHANGES = 40, 200, 200  # the most of each in one answer


def _tools():
    if str(ROOT / "sidecar") not in sys.path:
        sys.path.append(str(ROOT / "sidecar"))
    import dxfedit
    return dxfedit


def _num(v):
    v = round(float(v), 3)
    return int(v) if v == int(v) else v


def _select(select):
    rule = json.loads((ROOT / "schemas" / "drafting.schema.json").read_text(encoding="utf-8"))["$defs"]["move"]["properties"]["select"]
    for e in jsonschema.Draft202012Validator(rule).iter_errors(select):
        raise ValueError(f"select: {e.message[:200]}")


def _says(x, d, r):
    return x._plain(d.say(r.find(1))) if r.kind in ("TEXT", "ATTRIB") else x._shown(x._long(d, r))


def _thing(x, d, t, space):
    r = t[0]
    out = {"type": r.kind, "layer": d.layer_of(r), "handle": h.value.strip().decode("ascii", "replace") if (h := r.find(5)) else None, "space": space}
    spots = x._spots(d, t) or []
    if r.kind == "INSERT":
        out["block"] = d.say(r.find(2)).strip()
        out["at"] = [_num(v) for v in spots[0][:2]] if spots else None
        out["rotate_deg"] = _num(r.number(50))
        tags = {d.say(a.find(2)).strip(): _says(x, d, a) for a in t[1:] if a.kind == "ATTRIB" and a.find(2) and a.find(1)}
        if tags:
            out["attributes"] = tags
    elif r.kind in ("TEXT", "MTEXT"):
        out["says"] = _says(x, d, r)
        out["at"] = [_num(v) for v in spots[0][:2]] if spots else None
    elif spots:
        out["box"] = [_num(f(p[k] for p in spots)) for f in (min, max) for k in (0, 1)]
    return out


def look(path, select=None, limit=50, compare_with=None):
    x, path = _tools(), Path(path)
    if select is not None:
        _select(select)
    data = path.read_bytes()
    d = x.Drawing(data)
    out = {"file": str(path), "dxf_version": d.version}
    if compare_with is not None:
        import draftpicture
        import make_draft
        old = Path(compare_with).read_bytes()
        named = x.Drawing(old).handles and d.handles
        found = draftpicture.differences(make_draft._open(old, "the older file"), make_draft._open(data, "the file"), named)
        rows = []
        for what, where, a, b in found[:CHANGES]:
            e = b if b is not None else a
            row = {"change": what, "type": e.dxftype(), "layer": e.dxf.layer, "handle": e.dxf.handle if named else None, "space": "model" if where == "Model" else where}
            rows.append(row | {k: s for k, t in (("said", a), ("says", b)) if t is not None and (s := draftpicture.says(t))})
        return out | {"compared_with": str(compare_with), "changed": len(found), "returned": len(rows), "changes": rows}
    if select is not None:
        hits = x.choose(d, select)
        most = max(1, min(limit, 500))
        return out | {"matched": len(hits), "returned": min(most, len(hits)), "found": [_thing(x, d, t, select.get("space", "model")) for t in hits[:most]]}
    spaces, layers, used, texts = [], Counter(), Counter(), []
    for space in ("model", "paper"):
        things = [t for t in d.drawn(space) if t[0].kind != "VIEWPORT"]
        if not things:
            continue
        spots = [p for t in things for p in x._spots(d, t) or ()]
        spaces.append({"space": space, "things": dict(Counter(t[0].kind for t in things)), "box": [_num(f(p[k] for p in spots)) for f in (min, max) for k in (0, 1)] if spots else None})
        layers.update(d.layer_of(t[0]).lower() for t in things)
        used.update(d.say(t[0].find(2)).strip().lower() for t in things if t[0].kind == "INSERT")
        texts += [{k: v for k, v in _thing(x, d, t, space).items() if k in ("says", "layer", "handle", "at", "space")} for t in things if t[0].kind in ("TEXT", "MTEXT")]
    names = {}
    for r in d.table("LAYER"):
        name, colour = d.say(r.find(2)).strip(), int(r.number(62, 7))
        names[name] = {"things": layers[name.lower()], "color": abs(colour), **({"off": True} if colour < 0 else {}), **({"frozen": True} if int(r.number(70)) & 1 else {}), **({"locked": True} if int(r.number(70)) & 4 else {})}
    blocks = {}
    for name in _blocks(x, d):
        tags = [d.say(r.find(2)).strip() for r in d.block(name) or () if r.kind == "ATTDEF" and r.find(2)]
        blocks[name] = {"used": used[name.lower()], **({"attributes": tags} if tags else {})}
    cut = {k: len(v) for k, v, most in (("texts", texts, TEXTS), ("layers", names, NAMES), ("blocks", blocks, NAMES)) if len(v) > most}
    return out | {"spaces": spaces, "layers": dict(list(names.items())[:NAMES]), "blocks": dict(list(blocks.items())[:NAMES]), "texts": texts[:TEXTS], **({"more_than_shown": cut} if cut else {})}


def _blocks(x, d):
    names = (d.say(r.find(2)).strip() for r in d.sections.get("BLOCKS", []) if r.kind == "BLOCK" and r.find(2))
    return [n for n in names if not n.startswith("*") and not n.lower().startswith("$")]
