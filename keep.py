"""The keep rule: which saves at one place are worth keeping, judged by their visits alone."""
from typing import NamedTuple


class Visit(NamedTuple):
    """What the keep rule compares about a save."""
    holds: tuple  # what it holds of each hoarded byte (GAME.holds)
    path_length: int
    kind: int  # saves holding the same are copies only when of the same kind (GAME.kind)


def beats(a, b):
    """Whether visit a makes visit b unnecessary: a holds at least as much of everything, and either more of something
    or the same, of the same kind, with a path no longer."""
    return all(x >= y for x, y in zip(a.holds, b.holds)) and (a.holds != b.holds or (a.kind == b.kind and a.path_length <= b.path_length))


def kept(visits, visit):
    """The visits kept at a place when visit joins those: the ones it doesn't beat, and it."""
    return [old for old in visits if not beats(visit, old)] + [visit]


class Kept(NamedTuple):
    """What the archive tells its watchers when it keeps a save."""
    index: int  # the save's position in the archive
    place: tuple
    visit: Visit
    parent: int  # the save whose try found it (-1: none)
    replaces: int  # the beaten save it takes the place of, in attention too (-1: none)
    holds_more: bool  # it holds more than the save it replaces (not just a shorter path)
    look: int  # what its screen shows (nes.sprite_look), or None
    beaten: tuple  # the saves it beat (retired just before it was kept)
    holds_more_than: tuple  # those of them it holds more than


class Watcher:
    """Something that follows the archive's saves as they are kept and retired (Archive's watchers)."""

    def kept(self, save):
        pass

    def retired(self, i):
        pass
