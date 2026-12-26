"""Who may import whom (ARCHITECTURE.md), and that generic code reaches a game only through its GameProfile (game.py)."""
import ast
import re
from pathlib import Path

import pytest

GENERIC = [*Path(".").glob("*.py"), *Path("viewer").glob("*.py")]
GAMES = {folder.parent.name for folder in Path(".").glob("*/__init__.py") if "PROFILE = " in folder.read_text()}
TOOLS = {"asked", "fork", "known_starts", "lanes", "links", "pack_facts", "played", "playthrough", "refcheck", "run", "run_progress", "starts", "stored_dreams", "suite", "suite_fork", "trial", "trial_fork", "verdict", "wall", "write_budget", "checks", "viewer"}
CORE = sorted({path.stem for path in Path(".").glob("*.py")} - TOOLS)
MUST_NOT_KNOW = {
    "places": {"archive", "choice", "emulator", "explorers", "facts", "hoard", "keep"},
    "reckoning": {"archive", "choice", "explorers", "facts", "hoard", "keep", "places"},
    "listening": {"archive", "choice", "explorers", "facts", "keep", "places"},
    "game_position": {"archive", "choice", "explorers", "facts", "hoard", "keep", "places"},
    "moment": {"archive", "choice", "facts", "finds", "journal", "replay", "states"},
    "dreams": {"archive", "facts", "finds", "go_explore", "journal", "replay"},
    "asking": {"archive", "choice", "facts", "finds", "go_explore", "journal", "replay", "states"},
    "lent": {"archive", "choice", "finds", "go_explore", "journal", "replay", "states"},
    "weak": {"archive", "choice", "finds", "go_explore", "journal", "replay", "states"},
    "lines": {"archive", "choice", "emulator", "go_explore", "journal", "replay", "states", "workers"},
    "edges": {"archive", "facts", "finds", "go_explore", "journal", "replay"},
    "keep": {"archive", "choice", "emulator", "explorers", "facts", "states"},
    "history": {"archive", "choice", "emulator", "explorers", "facts", "states"},
    "choice": {"archive", "emulator", "explorers", "facts", "states"},
    "explorers": {"archive", "choice", "facts", "journal", "states"},
    "workers": {"archive", "choice", "facts", "journal", "states"},
    "hoard": {"archive", "choice", "explorers", "facts"},
    "supplies": {"archive", "choice", "facts"},
    "archive": {"facts", "journal"},
    "facts": {"archive", "choice", "emulator", "explorers", "journal", "replay"},
}


def imported(path):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            yield from (alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            yield node.module.split(".")[0]


def test_generic_code_never_imports_a_game():
    assert len(GENERIC) > 20 and "metroid" in GAMES
    assert {str(path): games for path in GENERIC if (games := GAMES & set(imported(path)))} == {}


def ways_to(targets, module):
    """The imports, inside functions too, by which module comes to each of targets: one way each."""
    ways, reached = [(module,)], {module}
    for way in ways:
        files = [file for file in (Path(f"{way[-1]}.py"), Path(way[-1]) / "__init__.py") if file.exists() and way[-1] not in targets]
        onward = sorted({name for file in files for name in imported(file)} - reached)
        reached.update(onward)
        ways += [(*way, name) for name in onward]
    return [" -> ".join(way) for way in ways if way[-1] in targets]


@pytest.mark.parametrize("module", CORE)
def test_the_core_never_reaches_a_tool(module):
    assert ways_to(TOOLS, module) == []


@pytest.mark.parametrize("module", sorted(MUST_NOT_KNOW))
def test_a_module_doesnt_import_what_it_must_not_know(module):
    assert MUST_NOT_KNOW[module] & set(imported(Path(f"{module}.py"))) == set()


@pytest.mark.parametrize("path", sorted(str(path) for folder in (".", "viewer", "tests", "checks", *GAMES) for path in Path(folder).glob("*.py")))
def test_no_name_is_defined_twice_in_a_file(path):
    """The first is lost without a word: a merge left two tests twice (Dec 23), and two different ones by one name would have hidden one."""
    names = [node.name for node in ast.parse(Path(path).read_text()).body if isinstance(node, ast.FunctionDef | ast.ClassDef)]
    assert {name for name in names if names.count(name) > 1} == set()


def test_the_page_names_every_module_and_no_file_that_is_gone():
    named = set(re.findall(r"`(\w+)\.py`", Path("ARCHITECTURE.md").read_text()))
    modules = {path.stem for path in Path(".").glob("*.py")}
    assert named - modules - {"cases"} == set()
    assert modules - named == set()
