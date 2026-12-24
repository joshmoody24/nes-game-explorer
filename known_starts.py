"""
Where a test can begin: every start by name, where it comes from (<game>/starts.toml) and where its file lies. A hard spot (<game>/cases.py) is a
question; its start is the saves it is asked from.

    python known_starts.py    every start: whether its file is here, can be made here (suite.py starts), or neither

The files aren't in the repo. A start is one of
    run, id, frames     the whole archive of a run (its number in a facts file) as it stood at a frame count
    run, id, saves_at   only its live saves at a hard spot (the case's from, or its at): of the moment frames and the room {area, row, column},
                        any left out being any, or without frames as the file is now. verdicts_of: the start whose supply verdicts they take
    state               a save state made by hand, by its path in the repo's folder (in cache/, which isn't committed)
    entered             module.function that presses the way into the game from power-on
    copy_of             the saves of another start with things put into their memory by hand: edited says what, by which script did it. Nothing
                        here can make it again
Whether a start is fresh for an idea: played.py.
"""
import dataclasses
import functools
import tomllib
from pathlib import Path

import write_budget

HERE = Path(__file__).resolve().parent
FOLDER = write_budget.HOME / "starts"
HELD = FOLDER / "held"  # which saves each start played held (suite_fork.held_by)


class Refused(SystemExit):
    """What was asked can't be played or believed as it is."""


@dataclasses.dataclass(frozen=True)
class Start:
    game: str
    name: str
    run: str = ""
    id: int = 1
    frames: int | None = None
    saves_at: str = ""
    room: dict = dataclasses.field(default_factory=dict)
    verdicts_of: str = ""
    state: str = ""
    entered: str = ""
    copy_of: str = ""
    edited: str = ""
    by: str = ""

    @property
    def is_whole(self):
        """Whether it is a run's whole archive, which each code can also make for itself."""
        return bool(self.run and not self.saves_at)

    @property
    def file(self):
        return FOLDER / self.game / f"{self.name}{'.state' if self.state or self.entered else '.sqlite'}"

    @property
    def source(self):
        """The file it is made from; None: it is made from nothing but the game."""
        return Path(self.run).expanduser() if self.run else HERE / self.state if self.state else None


@functools.cache
def of_game(game):
    """{name: Start} of a game's list."""
    return {name: Start(game, name, **told) for name, told in tomllib.loads((HERE / game / "starts.toml").read_text()).items()}


def named(game, name):
    if name not in of_game(game):
        raise Refused(f"{game}/starts.toml has no start {name}; it has {', '.join(of_game(game))}")
    return of_game(game)[name]


def located(text, game):
    """The file of a start as a trial or a note names it: a name in the list, a path, or a run in a facts file (<file>:<run>)."""
    file, _, run = text.rpartition(":")
    path = Path(file if run.isdigit() else text if "/" in text else named(game, text).file).expanduser().resolve()  # forks run elsewhere
    return f"{path}:{run}" if run.isdigit() else str(path)


def listed_as(path):
    """"entered" for the file of a start pressed in from power-on, "state" for one made by hand: neither holds a save of any run. "" for all others."""
    kinds = ("entered" if start.entered else "state" for list_ in HERE.glob("*/starts.toml") for start in of_game(list_.parent.name).values()
             if (start.entered or start.state) and start.file.resolve() == Path(path).resolve())
    return next(kinds, "")


def whereabouts(start):
    if start.file.exists():
        return "here"
    if start.copy_of:
        return f"LOST to this machine: {start.by} made it by hand from {start.copy_of}"
    return "can be made here" if start.source is None or start.source.exists() else f"LOST to this machine: neither it nor {start.source}"


if __name__ == "__main__":
    for list_ in sorted(HERE.glob("*/starts.toml")):
        for start in of_game(list_.parent.name).values():
            print(f"{start.game} {start.name}: {whereabouts(start)}")
