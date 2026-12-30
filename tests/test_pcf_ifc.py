"""Lines of pipe as PCF files, written by blender/pcf.py and read back against the solids by blender/pcfcheck.py: designed lines, random ones,
and files with a fault put in. Needs IfcOpenShell 0.9 like test_elements_ifc.py; skipped otherwise."""
import re

import numpy as np
import pytest

from test_isorandom_ifc import line  # noqa: I001  (also puts blender/ on the path, and skips without IfcOpenShell 0.9)
from test_pipework_ifc import Plant, fine

import isometric  # noqa: E402
import pcf  # noqa: E402
import pcfcheck  # noqa: E402
import pipework  # noqa: E402


def written(p, folder):
    pipework.finish(p.ifc)
    return pcf.write(p.ifc, folder, isometric.collect(p.ifc)[0])


def found(p, folder):
    return pcfcheck.check(p.ifc, folder, fine)


def random_plant(seed):
    rng = np.random.default_rng(seed)
    p = Plant()
    f = line(rng)[0]
    p.pipe("p", **f, **({"material": "P235GH"} if seed % 2 else {}))
    return p


def branched():
    p = Plant()
    p.equipment("tank", (0, 0, 1000), od=219.1, bore=206.5)
    p.pipe("a", **{"from": {"on": "$tank", "facing": "+x", "reducer": "eccentric_flat_top"}, "via": [{"x_mm": 5000}, {"z_mm": 3000}], "to": {"at_mm": [5000, 3000, 3000], "facing": "+y"}, "flange": "PN16",
                   "valves": [{"name": "HV-1", "kind": "gate", "near_mm": [3000, 0, 1000]}]})
    p.pipe("b", **{"size": "DN50", "from": {"on": "$a", "near_mm": [1800, 0, 1052.4], "facing": "+y"}, "to": {"at_mm": [1800, 2500, 1052.4], "facing": "+y"}})
    return p


@pytest.mark.parametrize("seed", range(700, 716))
def test_random_lines_come_back_as_their_solids_are(tmp_path, seed):
    p = random_plant(seed)
    assert len(written(p, tmp_path)) == 1
    problems, said = found(p, tmp_path)
    assert problems == [] and said["lines"] == 1 and said["components"] > 2


def test_a_reducer_a_branch_and_equipment_come_back(tmp_path):
    p = branched()
    files = written(p, tmp_path)
    problems, said = found(p, tmp_path)
    assert problems == [] and files == ["A.pcf", "B.pcf"]
    a, b = ((tmp_path / f).read_text(encoding="utf-8") for f in files)
    for word in ("REDUCER-ECCENTRIC", "FLAT-DIRECTION UP", "TEE", "BRANCH1-POINT", "SKEY VTFL", "SKEY FLWN", "END-CONNECTION-EQUIPMENT", "SKEY ELBW", "NAME HV-1"):
        assert word in a, word
    assert "END-CONNECTION-PIPELINE" in b and "PIPELINE-REFERENCE A" in b


FAULTS = {"moved": lambda t: re.sub(r"(END-POINT +)(-?[\d.]+)", lambda m: f"{m[1]}{float(m[2]) + 2:.3f}", t, count=1),
          "bore": lambda t: re.sub(r"(END-POINT .*) (\d+)\n", lambda m: f"{m[1]} 25\n", t, count=1),
          "every_bore": lambda t: re.sub(r"(POINT .*) (\d+)\n", lambda m: f"{m[1]} 125\n", t),
          "lost": lambda t: re.sub(r"\nPIPE\n(    .*\n)+", "\n", t, count=1),
          "twice": lambda t: t.replace("\nMATERIALS\n", re.search(r"\nPIPE\n(    .*\n)+", t)[0] + "MATERIALS\n"),
          "among_the_materials": lambda t: t + re.search(r"\nPIPE\n(    .*\n)+", t)[0].lstrip("\n"),
          "kind": lambda t: t.replace("\nPIPE\n", "\nFLANGE\n", 1),
          "inches": lambda t: t.replace("UNITS-CO-ORDS MM", "UNITS-CO-ORDS INCH"),
          "name": lambda t: re.sub(r"PIPELINE-REFERENCE .*", "PIPELINE-REFERENCE other", t, count=1),
          "material": lambda t: re.sub(r"\nMATERIALS\n[\s\S]*", "\n", t),
          "valve": lambda t: t.replace("SKEY VBFL", "SKEY VTFL").replace("SKEY ELBW", "SKEY TEBW"),
          "corner": lambda t: re.sub(r"(CENTRE-POINT +)(-?[\d.]+)", lambda m: f"{m[1]}{float(m[2]) + 3:.3f}", t, count=1)}


@pytest.mark.parametrize("fault", FAULTS)
def test_faults_in_the_file_are_found(tmp_path, fault):
    for seed in (801, 802):
        p = random_plant(seed)
        written(p, tmp_path)
        f = tmp_path / "P.pcf"
        good = f.read_text(encoding="utf-8")
        f.write_text(FAULTS[fault](good), encoding="utf-8")
        assert f.read_text(encoding="utf-8") != good and found(p, tmp_path)[0], (fault, seed)


def test_a_missing_file_is_found(tmp_path):
    p = random_plant(803)
    written(p, tmp_path)
    (tmp_path / "P.pcf").unlink()
    assert "P" in found(p, tmp_path)[0][0]
