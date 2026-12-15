"""Generic code reaches a game only through its GameProfile (game.py), so a run of another game never loads Metroid."""
import ast
from pathlib import Path

GENERIC = [*Path(".").glob("*.py"), *Path("viewer").glob("*.py")]


def imported(path):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            yield node.module


def test_generic_code_never_imports_metroid():
    assert len(GENERIC) > 20
    assert {str(p) for p in GENERIC if any(name.split(".")[0] == "metroid" for name in imported(p))} == set()
