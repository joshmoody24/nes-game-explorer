"""
Metroid's hard spots for the suite (suite.py), in game order. Plain data:

    at, passed   memory -> whether a save stands at the spot, and whether one got past it
    start        the name of the start several cases may share; source: the run it is cut from (facts file, run, frames)
    versions     crowd (the whole archive), alone (only its saves at the spot), power-on
    seconds      what a fork may play
"""
from metroid.memory import CURRENT_MISSILES, GAME_MODE, ITEMS, MAP_X, MAP_Y, PLAYING, area_of, at

BRINSTAR, NORFAIR, KRAIDS_LAIR, TOURIAN, RIDLEYS_LAIR = range(5)
BOMBS, LONG_BEAM = 0x01, 0x04
OR3 = "~/pairs/OR3.sqlite"  # hands-off from power-on, Dec 19


def spot(memory):
    """(area, map y, map x) of a save in play and alive; None otherwise. Energy past 899 is a dying save's, wrapped."""
    digits = int(memory[0x107]) << 8 | int(memory[0x106])
    return (area_of(memory), int(memory[MAP_Y]), int(memory[MAP_X])) if memory[GAME_MODE] == PLAYING and 0 < digits < 0x9000 else None


def within(memory, area, rows, columns):
    here = spot(memory)
    return here is not None and here[0] == area and here[1] in rows and here[2] in columns


holds = lambda memory, items: int(memory[at(ITEMS)]) & items == items
armed = lambda memory: memory[at(CURRENT_MISSILES)] >= 5  # a red door takes 5 missile hits

CASES = [
    {"name": "first-shaft", "start": "or3-17M", "source": (OR3, 1, 17_000_000), "versions": ("crowd", "alone"), "seconds": 90,
     "at": lambda m: within(m, BRINSTAR, range(12, 16), (11,)),
     "passed": lambda m: within(m, BRINSTAR, range(0, 11), (11,))},
    {"name": "missiles-to-door", "start": "or3-101M", "source": (OR3, 1, 101_000_000), "versions": ("crowd", "alone"), "seconds": 90,
     "at": lambda m: within(m, BRINSTAR, range(5, 13), range(11, 15)) and armed(m),
     "passed": lambda m: within(m, BRINSTAR, (5,), range(7, 9)) and armed(m)},
    {"name": "lava-corridor", "start": "or3-585M", "source": (OR3, 1, 585_000_000), "versions": ("crowd", "alone"), "seconds": 90,
     "at": lambda m: within(m, BRINSTAR, (11,), range(14, 20)) and holds(m, BOMBS),
     "passed": lambda m: within(m, BRINSTAR, (11,), range(20, 23)) and holds(m, BOMBS)},
]
