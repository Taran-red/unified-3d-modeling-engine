"""Named grid lines: {"op": "grid_lines", ...} and points such as {"grid": "B/4"}, turned into plain numbers before a job is checked.

Lines across X are numbered 1, 2, 3, lines across Y lettered A, B, C without I and O, which look like 1 and 0. A job can name them itself.
The worker and the verifier only see {"names": [...], "at_mm": [...]} for each direction, and coordinates."""

LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"
CLOSEST = 1.0  # mm between two lines


class GridError(ValueError):
    pass


def letters(n):
    """0 -> A, 8 -> J, 23 -> Z, 24 -> AA."""
    out, n = "", n + 1
    while n:
        n, r = divmod(n - 1, len(LETTERS))
        out = LETTERS[r] + out
    return out


def lines(feature, axis, places):
    """{"names", "at_mm"} of one direction, from the places of its lines."""
    names = feature[axis].get("names") or [letters(i) if axis == "y" else str(i + 1) for i in range(len(places))]
    if len(names) != len(places):
        raise GridError(f"{axis}: {len(names)} names for {len(places)} lines")
    for a, b in zip(places, places[1:]):
        if b <= a - CLOSEST:
            raise GridError(f"{axis}: its lines must be in order, but {b:g} comes after {a:g}")
        if b < a + CLOSEST:
            raise GridError(f"{axis}: two lines at {a:g} mm: they must be apart")
    if any("/" in n or not n.strip() for n in names):
        raise GridError(f"{axis}: a line's name can't be empty or have a '/' in it")
    return {"names": [n.strip() for n in names], "at_mm": places}


def known(x, y):
    """{name in capitals: (0 for a line across X or 1, its place)}."""
    out = {}
    for k, axis in enumerate((x, y)):
        for name, at in zip(axis["names"], axis["at_mm"]):
            if name.upper() in out:
                raise GridError(f"two lines are called '{name}': every name may be used once, not twice")
            out[name.upper()] = (k, at)
    return out


def add(a, b):
    return a + b if isinstance(b, (int, float)) else {"sum": [a, b]}


def point(value, named):
    """The coordinates of {"grid": "B/4", "offset_mm": [dx, dy], "z_mm": z}."""
    said = value["grid"]
    if named is None:
        raise GridError(f"'{said}' needs grid lines: put a grid_lines feature in the job")
    parts = [p.strip() for p in str(said).split("/")]
    found = {}
    for p in parts if len(parts) == 2 and all(parts) else ():
        if p.upper() not in named:
            raise GridError(f"there is no grid line '{p}' (there are {', '.join(named)})")
        k, at = named[p.upper()]
        found[k] = at
    if len(found) != 2:
        raise GridError(f"'{said}' is no crossing of two grid lines: write one of each direction, such as \"B/4\"")
    off = value.get("offset_mm", [0, 0])
    return [add(found[0], off[0]), add(found[1], off[1]), *([value["z_mm"]] if "z_mm" in value else [])]


def is_point(value):
    return isinstance(value, dict) and "grid" in value and set(value) <= {"grid", "offset_mm", "z_mm"}


def resolve(value, named):
    if is_point(value):
        return point(value, named)
    if isinstance(value, dict):
        return {k: resolve(v, named) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, named) for v in value]
    return value
