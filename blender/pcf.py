"""Lines of pipe as PCF files (piping component files), the text format that isometric, stress and pipe shop programs read: one file for each line,
its components from start to end with their end points, bores and symbol keys, what it meets, and a list of materials.

The format belongs to its owner and its full guide is sold under licence; this writes the common keywords only. Symbol keys are the published
ones (https://help.aveva.com/AVEVA_Everything3D/1.1/ISORM/ISORM4.04.21.html and its neighbours). Not written: gaskets, bolts, welds and gauges.
The verifier reads the files back with pcfcheck.py, which shares no code with this."""
import re

import isometric

HEAD = ["ISOGEN-FILES ISOGEN.FLS", "UNITS-BORE MM", "UNITS-CO-ORDS MM", "UNITS-WEIGHT KGS", "UNITS-BOLT-DIA MM", "UNITS-BOLT-LENGTH MM"]
VALVES = {"gate": ("VALVE", "VTFL"), "globe": ("VALVE", "VGFL"), "ball": ("VALVE", "VBFL"), "check": ("VALVE", "CKFL"), "control": ("INSTRUMENT", "CVFL")}
SKEYS = {"bend": ("ELBOW", "ELBW"), "tee": ("TEE", "TEBW"), "flange": ("FLANGE", "FLWN"), "pipe": ("PIPE", None), "valve": ("VALVE", "VVFL")}


def file_name(name):
    return (re.sub(r"[^\w.-]+", "-", name).strip("-.") or "line") + ".pcf"


def _plain(s):
    """One line of plain text: the format knows no accents."""
    return " ".join(str(s).replace("ø", "dia").replace("°", " deg").encode("ascii", "replace").decode().split())


def _bores(p):
    """The nominal bore at each of a piece's ends, from its type's name."""
    dn = [int(n) for n in re.findall(r"DN(\d+)", p["what"])]
    if not dn:
        return None
    if p["kind"] == "reducer":
        big, small = max(dn[:2]), min(dn[:2])
        return [big, small] if p["big"] == 0 else [small, big]
    if p["kind"] == "tee":
        return [dn[0], dn[0], dn[1] if len(dn) > 1 else dn[0]]
    return [dn[0]] * 2


def text(line):
    """The PCF file of one line, as isometric.collect() tells it."""
    codes, body = {}, []
    at = lambda key, p, bore=None: f"    {key} {' '.join(f'{c + 0.0:.3f}' for c in p)}" + ("" if bore is None else f" {bore}")  # noqa: E731
    for p in isometric.in_order(line):
        bores = _bores(p)
        if bores is None:
            raise ValueError(f"{p['name']}: its type {p['what']!r} doesn't say its size (DN...), which a PCF file needs")
        ends = list(zip(p["ends"], bores))
        kind, skey = VALVES.get(p.get("valve"), SKEYS["valve"]) if p["kind"] == "valve" else SKEYS.get(p["kind"], (None, None))
        more = []
        if p["kind"] == "reducer":
            (a, _), (b, _) = ends
            level = "eccentric" in p["what"].lower()
            kind, skey = ("REDUCER-ECCENTRIC", "REBW") if level else ("REDUCER-CONCENTRIC", "RCBW")
            if level:  # the small end's middle is higher when the top is level
                big, small = (a, b) if p["big"] == 0 else (b, a)
                more.append(f"    FLAT-DIRECTION {'UP' if small[2] > big[2] else 'DOWN'}")
        if p.get("enters") is not None and max(abs(p["enters"] - ends[0][0])) > 0.01 and max(abs(p["enters"] - ends[1][0])) < 0.01:
            ends[:2] = ends[1::-1]
        body += [kind, *(at("END-POINT", e, b) for e, b in ends[:2])]
        if p["mid"] is not None:
            body.append(at("CENTRE-POINT", p["mid"]))
        if p["kind"] == "tee":
            body.append(at("BRANCH1-POINT", *ends[2]))
        body += [f"    SKEY {skey}"] * bool(skey) + more
        body += [f"    ITEM-CODE {codes.setdefault(p['what'], len(codes) + 1)}", f"    UCI {p['guid']}"] + ([f"    NAME {_plain(p['name'])}"] if p["kind"] == "valve" else [])
    for s in line["supports"]:
        body += ["SUPPORT", at("CO-ORDS", s["at"]), f"    NAME {_plain(s['name'])}"]
    for e in line["ends"]:
        if e["to"] == "open end":
            body += ["END-POSITION-OPEN", at("CO-ORDS", e["at"])]
        else:
            pipe = e["to"] in line.get("others", ())
            body += [f"END-CONNECTION-{'PIPELINE' if pipe else 'EQUIPMENT'}", at("CO-ORDS", e["at"]), f"    {'PIPELINE-REFERENCE' if pipe else 'CONNECTION-REFERENCE'} {_plain(e['to'])}"]
    said = [f"PIPELINE-REFERENCE {_plain(line['name'])}"] + [f"    {k} {_plain(line['data'][w])}" for k, w in (("PIPING-SPEC", "Spec"), ("ATTRIBUTE1", "Tag"), ("ATTRIBUTE2", "Fluid")) if line["data"].get(w)]
    stuff = [row for what, n in codes.items() for row in (f"ITEM-CODE {n}", f"    DESCRIPTION {_plain(what)}")]
    return "\n".join([*HEAD, *said, *body, "MATERIALS", *stuff]) + "\n"


def write(ifc, folder, lines):
    """One file for each line. Returns their names."""
    names, files = {ln["name"] for ln in lines}, []
    for ln in lines:
        name = file_name(ln["name"])
        if name.lower() in (f.lower() for f in files):
            raise ValueError(f"two lines would both be {name}: give them names that differ in letters or digits")
        (folder / name).write_text(text({**ln, "others": names - {ln["name"]}}), encoding="ascii", newline="\r\n")
        files.append(name)
    return files
