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
"""
import dataclasses
import functools
import tomllib
from pathlib import Path

import write_budget

HERE = Path(__file__).resolve().parent
FOLDER = write_budget.HOME / "starts"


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
    file = HERE / game / "starts.toml"
    return {name: Start(game, name, **told) for name, told in tomllib.loads(file.read_text()).items()} if file.exists() else {}


def named(game, name):
    if name not in of_game(game):
        raise SystemExit(f"{game}/starts.toml has no start {name}; it has {', '.join(of_game(game)) or 'none'}")
    return of_game(game)[name]


def whereabouts(start):
    if start.file.exists():
        return "here"
    return "can be made here" if start.source is None or start.source.exists() else f"LOST to this machine: neither it nor {start.source}"


if __name__ == "__main__":
    for list_ in sorted(HERE.glob("*/starts.toml")):
        for start in of_game(list_.parent.name).values():
            print(f"{start.game} {start.name}: {whereabouts(start)}")
