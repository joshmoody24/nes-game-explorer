"""The keep rule: which saves at one place are worth keeping, judged by their visits alone."""
from typing import NamedTuple


class Visit(NamedTuple):
    """What the keep rule compares about a save."""
    holds: tuple  # what it holds of each hoarded byte (explorers.supplies)
    path_length: int
    kind: int  # saves holding the same are copies only when of the same kind (explorers.kind)


def beats(a, b):
    """Whether visit a makes visit b unnecessary: a holds at least as much of everything, and either more of something
    or the same, of the same kind, with a path no longer."""
    return all(x >= y for x, y in zip(a.holds, b.holds)) and (a.holds != b.holds or (a.kind == b.kind and a.path_length <= b.path_length))


def kept(visits, visit):
    """The visits kept at a place when visit joins those: the ones it doesn't beat, and it."""
    return [old for old in visits if not beats(visit, old)] + [visit]
