"""Every name an engine file uses is defined or imported there. Blender's files only run inside a job, so a forgotten import would otherwise show up minutes into one."""
import ast
import builtins

import pytest

from unified_3d_modeling_engine.state import ROOT

FILES = sorted(p for folder in ("blender", "sidecar", "unified_3d_modeling_engine", "samples") for p in (ROOT / folder).glob("*.py"))
GIVEN = {*dir(builtins), "__file__", "__name__", "__doc__", "__spec__", "__path__"}


def unknown(source):
    """Names that are read somewhere and bound nowhere in the file."""
    tree, bound, read = ast.parse(source), set(), {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            if isinstance(n.ctx, ast.Load):
                read.setdefault(n.id, n.lineno)
            else:
                bound.add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(n.name)
        elif isinstance(n, ast.arg):
            bound.add(n.arg)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            bound |= {(a.asname or a.name).split(".")[0] for a in n.names}
        elif isinstance(n, ast.ExceptHandler) and n.name:
            bound.add(n.name)
        elif isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name:
            bound.add(n.name)
    return [f"line {line}: {name}" for name, line in read.items() if name not in bound | GIVEN]


@pytest.mark.parametrize("file", FILES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_every_name_is_known(file):
    source = file.read_text(encoding="utf-8")
    assert "import *" not in source
    assert unknown(source) == []


def test_a_forgotten_import_is_found():
    assert unknown("from a import b\ndef f(x):\n    return b(x) + c(x)\n") == ["line 3: c"]
