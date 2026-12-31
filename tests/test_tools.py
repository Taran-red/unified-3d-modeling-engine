"""The extra programs (LibreDWG, CalculiX, Gmsh): fetched only when asked, checked before they are unpacked, and found by themselves."""
import hashlib
import io
import zipfile

import pytest

from unified_3d_modeling_engine import __main__ as cli
from unified_3d_modeling_engine import dwg, host, tools


def _zip(names):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n in names:
            z.writestr(n, "x")
    return b.getvalue()


@pytest.fixture
def shop(tmp_path, monkeypatch):
    """A made-up program in place of the real ones, and a folder of its own."""
    data = _zip(["pack/thing.exe", "pack/thing.dll"])
    entry = {"version": "1.0", "url": "https://example.org/thing.zip", "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
             "licence": "GPL-3.0", "page": "https://example.org", "for": "tests", "programs": {"thing": "pack/thing.exe"}, "elsewhere": ["thing"]}
    monkeypatch.setattr(tools, "TOOLS", {"thing": entry})
    monkeypatch.setenv("UNIFIED_3D_TOOLS", str(tmp_path / "tools"))
    return data, tmp_path / "tools"


def test_it_is_fetched_checked_unpacked_and_found(shop):
    data, folder = shop
    asked = []
    assert tools.program("thing", "thing", which=lambda n: None) is None
    tools.install(["thing"], fetch=lambda url: asked.append(url) or data, platform="win32")
    assert asked == ["https://example.org/thing.zip"]
    assert tools.program("thing", "thing", which=lambda n: None) == str(folder / "thing-1.0" / "pack" / "thing.exe")
    tools.install(["thing"], fetch=lambda url: pytest.fail("it is there already"), platform="win32")


@pytest.mark.parametrize("spoil", [lambda d: d[:-1], lambda d: d + b"x", lambda d: _zip(["pack/thing.exe"])])
def test_another_file_than_the_known_one_is_not_unpacked(shop, spoil):
    data, folder = shop
    with pytest.raises(OSError, match="isn't the file"):
        tools.install(["thing"], fetch=lambda url: spoil(data), platform="win32")
    assert tools.program("thing", "thing", which=lambda n: None) is None and not list(folder.glob("*"))


@pytest.mark.parametrize("bad", ["../out.exe", "/out.exe", "C:/out.exe", "pack/../../out.exe", "pack\\..\\..\\out.exe"])
def test_nothing_is_written_outside_its_folder(shop, bad):
    _, folder = shop
    data = _zip(["pack/thing.exe", bad])
    tools.TOOLS["thing"].update(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
    with pytest.raises(OSError, match="outside"):
        tools.install(["thing"], fetch=lambda url: data, platform="win32")
    assert not list(folder.parent.rglob("out.exe")) and not list(folder.glob("*"))


def test_other_systems_use_their_own_packages(shop):
    with pytest.raises(OSError, match="package manager"):
        tools.install(["thing"], fetch=lambda url: pytest.fail("no download"), platform="linux")
    assert tools.program("thing", "thing", which=lambda n: f"/usr/bin/{n}") == "/usr/bin/thing"


def test_an_unknown_name_is_refused(shop):
    with pytest.raises(OSError, match="thing"):
        tools.install(["nothing"], fetch=lambda url: b"", platform="win32")


def test_the_real_list_is_complete():
    assert set(tools.TOOLS) == {"libredwg", "calculix", "gmsh"}
    for t in tools.TOOLS.values():
        assert t["url"].startswith("https://") and len(t["sha256"]) == 64 and t["bytes"] > 1e6 and "GPL" in t["licence"] and t["for"] and t["programs"]


def test_the_command_line_lists_and_installs(shop, capsys, monkeypatch):
    data, folder = shop
    monkeypatch.setattr(tools, "_fetch", lambda url: data)
    monkeypatch.setattr(tools.system, "HERE", "win32")
    assert cli.main(["tools"]) == 0
    said = capsys.readouterr().out
    assert "GPL-3.0" in said and "https://example.org/thing.zip" in said and not folder.exists(), "listing fetches nothing"
    assert cli.main(["tools", "install", "thing"]) == 0 and (folder / "thing-1.0" / "pack" / "thing.exe").is_file()


def test_the_environment_says_which_are_there(monkeypatch, tmp_path):
    monkeypatch.setenv("UNIFIED_3D_TOOLS", str(tmp_path))
    monkeypatch.setattr(host, "probe", lambda: {"status": "PASS"})
    monkeypatch.setattr(tools.shutil, "which", lambda n: None)
    told = host.environment()["extra_programs"]
    assert "tools install" in told["libredwg"] and set(told) == {"libredwg", "calculix", "gmsh"}


def test_dwg_uses_the_one_that_was_installed(tmp_path, monkeypatch):
    monkeypatch.setenv("UNIFIED_3D_TOOLS", str(tmp_path))
    folder = tmp_path / f"libredwg-{tools.TOOLS['libredwg']['version']}"
    folder.mkdir()
    for n in ("dxf2dwg.exe", "dwg2dxf.exe"):
        (folder / n).touch()

    def missing():
        raise ValueError("not built")
    got = dwg.find({}, lambda n: None, [], missing)
    assert got == {"kind": "libredwg", "to_dwg": [str(folder / "dxf2dwg.exe")], "to_dxf": [str(folder / "dwg2dxf.exe")]}
