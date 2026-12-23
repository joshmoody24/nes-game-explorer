"""
Metroid's hard spots for the suite (suite.py), in game order. Plain data:

    at, passed   memory -> whether a save stands at the spot, and whether one got past it. A pass counts when its try
                 began at the spot, so at runs all the way up to passing (suite_fork.Watch.went_past)
    already_past live saves of its crowd start known to be past it, with the reason beside; any other number is refused
    from         which saves at the spot an alone start takes, when some are nearly past it (default: at)
    no_habits    its run's saves have no inherited button odds: a change of skill isn't judged on its stored starts
    group        cases that take one skill: a verdict counts them as one spot, and --developed-on takes them out together
    start        the name of the start several cases may share; source: the run it is cut from (facts file, run, frames)
                 frames None: its live saves as the file is now, which can only start alone (start: whose supply
                 verdicts they take)
    rare         versions main passes in fewer than 1 in 10 forks: they find big wins and can't show harm
    full_only    raced only in the full tier or by name
                 a fourth, (area, map y, map x): only its live saves there then, rebuilt alone (start: as above)
                 a path: one hand-made save state
    versions     crowd (the whole archive), alone (every try from its saves at the spot), power-on
    yes, no      stored states truly past it, and ones that only look so (dead a moment later, or still on this side), by the hash
                 that names their file beside the starts (trial.known_states; never in the repo): trial.py offers them to an arm's archive
    rungs        steps on the way to it, in order: a trial's lesser scores (trial.py)
    seconds      what a fork may play, or {version: seconds}: about 4 times what main takes to pass; 240 where it hardly
                 ever does, so a change that passes in a minute or two isn't cut off
"""
from metroid.memory import CURRENT_MISSILES, GAME_MODE, ITEMS, PLAYING, ROOM_X, ROOM_Y, area_of, at, energy_of, in_kraid_room, kraid_dead, ridley_dead, true_cell

BRINSTAR, NORFAIR, KRAIDS_LAIR, TOURIAN, RIDLEYS_LAIR = range(5)
BOMBS, LONG_BEAM, ICE_BEAM = 0x01, 0x04, 0x80
OR3 = "~/explorer/runs/OR3.sqlite"  # hands-off from power-on, Dec 19
F1 = "~/explorer/runs/F1.sqlite"  # hands-off from power-on, Dec 20
F4 = "~/explorer/runs/F4.sqlite"  # hands-off on from OR3's saves, Dec 21
P1 = "~/explorer/runs/P1.sqlite"  # one hands-off run from power-on with F4's rules, Dec 22
SCOUT = "~/explorer/runs/scout1.sqlite"  # a diagnostic scout on from F4's post-Kraid saves, hand-picked: alone starts only


def spot(memory):
    """(area, map y, map x) of the room Samus stands in, of a save in play and alive; None otherwise. Energy past 899 is a
    dying save's, wrapped. Not the room the game names: it changes once the screen starts to scroll there, half a wall early."""
    digits = int(memory[0x107]) << 8 | int(memory[0x106])
    return (area_of(memory), *true_cell(memory)) if memory[GAME_MODE] == PLAYING and 0 < digits < 0x9000 else None


def energy(memory):
    """With the full tanks counted: 100 each."""
    return 100 * (int(memory[0x107]) >> 4) + energy_of(memory)


def within(memory, area, rows, columns):
    here = spot(memory)
    return here is not None and here[0] == area and here[1] in rows and here[2] in columns


def where(memory):
    """(the room Samus is in, her x and y in it), for ratchets.py; None out of play."""
    room = spot(memory)
    return room and (room, int(memory[ROOM_X]), int(memory[ROOM_Y]))


holds = lambda memory, items: int(memory[at(ITEMS)]) & items == items
strong_since_kraid = lambda memory: kraid_dead(memory) and energy(memory) >= 200
armed = lambda memory: memory[at(CURRENT_MISSILES)] >= 5  # a red door takes 5 missile hits

# The cuts are late: from each to the real run's own pass were 36 to 800 tries at the wall (3,300 at the first shaft), but
# main needs 2.4K to 14K, so that was luck. alone says how hard a wall is given the saves the run had by then, not from
# its first arrival. The bosses are near full health in every save: Kraid 89-96 of 96, Ridley 121-140 of 140.
CASES = [
    # Young runs, where judging takes most of the time: OR3 came to the shaft at 16M frames, P1 at 7M.
    {"name": "to-first-shaft", "versions": ("power-on",), "seconds": 240,
     "at": lambda m: within(m, BRINSTAR, (14,), range(0, 11)),
     "passed": lambda m: within(m, BRINSTAR, range(11, 16), (11,))},
    {"name": "first-shaft", "start": "or3-22M", "source": (OR3, 1, 22_000_000), "versions": ("crowd", "alone"), "seconds": 90,
     "at": lambda m: within(m, BRINSTAR, range(11, 16), (11,)),
     "passed": lambda m: within(m, BRINSTAR, range(0, 11), (11,))},
    {"name": "missiles-to-door", "start": "or3-104M", "source": (OR3, 1, 104_000_000), "versions": ("crowd", "alone"), "seconds": {"crowd": 240, "alone": 90}, "rare": ("crowd",),
     "at": lambda m: within(m, BRINSTAR, range(5, 13), range(11, 15)) and armed(m),
     "passed": lambda m: within(m, BRINSTAR, (5,), range(7, 11)) and armed(m)},
    # Carrying 5 missiles twelve rooms along row 7, past what drains them, toward the Bombs' door: OR3 did it from 100M to 112M.
    {"name": "missiles-along-row-7", "start": "or3-104M", "source": (OR3, 1, 104_000_000), "versions": ("crowd", "alone"), "seconds": {"crowd": 240, "alone": 120},
     "at": lambda m: within(m, BRINSTAR, (7,), range(13, 29)) and armed(m),
     "passed": lambda m: within(m, BRINSTAR, (5, 6, 7), range(29, 32)) and armed(m)},
    {"name": "lava-corridor", "start": "or3-585M", "source": (OR3, 1, 585_000_000), "versions": ("crowd", "alone"), "seconds": {"crowd": 240, "alone": 30}, "rare": ("crowd",),
     "at": lambda m: within(m, BRINSTAR, (11,), range(14, 20)) and holds(m, BOMBS),
     "passed": lambda m: within(m, BRINSTAR, (11,), range(20, 23)) and holds(m, BOMBS)},
    # Halfway from P1's first armed save in the door's room (972M) to its pass (1,000M): 115 saves, 5 missiles each. It takes
    # SELECT, then 5 hits: the one case that needs a rarely pressed button.
    {"name": "bombs-door", "group": "red door", "start": "p1-985M", "source": (P1, 1, 985_000_000), "versions": ("crowd", "alone"), "seconds": {"crowd": 240, "alone": 120},
     "at": lambda m: within(m, BRINSTAR, (5,), (26,)) and armed(m),
     "passed": lambda m: within(m, BRINSTAR, (5,), (25,)),
     "yes": ("162e962405eb", "95f990afde30", "5a43fa54e646", "7f7408efe007"), "no": ("eed5590b54d4", "4ebbc0607c08", "bb15a3d31b7e", "def4cdd441bc")},  # no: she dies behind it
    # The other door that takes 5 missiles, halfway from P1's first armed save beside it to its pass at 964M: 15 saves.
    {"name": "beam-door", "group": "red door", "start": "p1-961M", "source": (P1, 1, 961_236_184), "versions": ("crowd", "alone"), "seconds": {"crowd": 240, "alone": 120},
     "at": lambda m: within(m, BRINSTAR, (5,), (8,)) and armed(m),
     "passed": lambda m: within(m, BRINSTAR, (5,), (7,))},
    # The Bombs' door in a third history, halfway from arrival to pass: 416 saves with 5 missiles, SELECT all but gone from
    # the habits of every one. Alone only: F1's places were 8 px wide, which today's code doesn't continue.
    {"name": "bombs-door-f1", "group": "red door", "start": "f1-204M", "source": (F1, 1, 204_840_788, (BRINSTAR, 5, 26)), "versions": ("alone",), "seconds": 120,
     "at": lambda m: within(m, BRINSTAR, (5,), (26,)) and armed(m),
     "passed": lambda m: within(m, BRINSTAR, (5,), (25,))},
    # Every kill traced comes from one safe spot (FINDINGS): it tests keeping up what works there, less fighting in general.
    # Rare aimed too, until main keeps his kills as it did with --refill-prior (FINDINGS Dec 23).
    {"name": "ridley", "start": "or3-1280M", "source": (OR3, 1, 1_280_000_000), "versions": ("crowd", "alone"), "seconds": 120, "rare": ("crowd", "alone"),
     "at": lambda m: within(m, RIDLEYS_LAIR, (29,), (16, 17)) and not ridley_dead(m),
     "passed": ridley_dead, "yes": ("85e19aafc4c2", "9f6946d9f80e"), "no": ("7d695102a934", "398a82d16a4e", "b540e963a168")},  # no: she dies with him
    {"name": "kraid", "start": "or3-1280M", "source": (F4, 2, 478_000_000, (KRAIDS_LAIR, 29, 8)), "versions": ("alone",), "seconds": 240,
     "at": lambda m: in_kraid_room(m) and spot(m) is not None and not kraid_dead(m),
     "passed": kraid_dead},
    # P1's end: 281 Ice Beam holders with 200+ energy stand in row 14 and none below, where only weak ones went, 800M frames
    # ahead of them. For a change that lets strong saves catch up with a weak front.
    {"name": "strong-toward-kraid", "start": "p1-5234M", "source": (P1, 1, 5_234_208_928), "versions": ("crowd", "alone"), "seconds": {"crowd": 300, "alone": 120}, "rare": ("crowd",),
     "at": lambda m: within(m, BRINSTAR, (14,), range(32)) and holds(m, ICE_BEAM) and energy(m) >= 200,
     "passed": lambda m: within(m, BRINSTAR, range(15, 21), range(5, 10)) and holds(m, ICE_BEAM) and energy(m) >= 200},
    # One live save has Kraid dead. The shaft is 72K tries on average even with every try on such saves (FINDINGS Dec 21).
    {"name": "lair-shaft", "group": "lair's shaft", "start": "f4-603M", "source": (F4, 2, 603_220_880), "versions": ("crowd",), "seconds": 300, "rare": ("crowd",), "full_only": True,
     "at": lambda m: kraid_dead(m) and within(m, KRAIDS_LAIR, range(27, 32), range(32)),
     "passed": lambda m: kraid_dead(m) and within(m, KRAIDS_LAIR, range(24, 27), (11, 12))},
    # OR3 climbed the Lair's shaft once, from 2,695M to 2,715M: these are its saves there part-way, in the poses they had.
    # From the shaft's foot it is 72K tries on average (FINDINGS Dec 21), from here about 13K.
    {"name": "lair-climb", "group": "lair's shaft", "start": "or3-1280M", "source": (OR3, 1, 2_706_300_000, (KRAIDS_LAIR, None, 12)), "versions": ("alone",), "seconds": 240,
     "from": lambda m: within(m, KRAIDS_LAIR, (28, 29), (12,)),
     "at": lambda m: within(m, KRAIDS_LAIR, (27, 28, 29), (12,)),
     "passed": lambda m: within(m, KRAIDS_LAIR, range(24, 27), (11, 12))},
    # The November wall: a bombed hole in the floor of (14,6) that closes again (FINDINGS "Post-Kraid shaft wall").
    {"name": "elevator-shaft", "start": "or3-1280M", "source": (SCOUT, 3, None), "versions": ("alone",), "seconds": 120,
     "from": lambda m: kraid_dead(m) and within(m, BRINSTAR, range(16, 20), range(6, 9)),
     "at": lambda m: kraid_dead(m) and (within(m, BRINSTAR, range(15, 20), range(6, 9)) or within(m, BRINSTAR, (14,), (6,))),
     "passed": lambda m: kraid_dead(m) and within(m, BRINSTAR, (14,), (5, 7, 8))},  # not column 3, where a death restarts
    {"name": "to-statues", "start": "or3-1280M", "source": (SCOUT, 3, None), "versions": ("alone",), "seconds": 120,
     "from": lambda m: kraid_dead(m) and ridley_dead(m) and within(m, BRINSTAR, range(5, 8), (11,)),
     "at": lambda m: kraid_dead(m) and ridley_dead(m) and (within(m, BRINSTAR, range(2, 8), (11,)) or within(m, BRINSTAR, (2,), range(5, 11))),
     "passed": lambda m: kraid_dead(m) and ridley_dead(m) and within(m, BRINSTAR, (2,), (3, 4))},
    {"name": "first-metroids", "start": "or3-1280M", "source": (SCOUT, 3, None), "versions": ("alone",), "seconds": 240, "rare": ("alone",), "full_only": True,
     "at": lambda m: area_of(m) == TOURIAN,  # 6 to 30 energy: it takes going back out to refill
     "passed": lambda m: within(m, TOURIAN, (7,), range(8, 11))},
    {"name": "zebetites", "source": "cache/mb-rich2.state", "versions": ("alone",), "seconds": 120, "rare": ("alone",), "full_only": True,
     "at": lambda m: area_of(m) == TOURIAN,
     "passed": lambda m: spot(m) is not None and int(m[0x98]) >= 1},
    {"name": "mother-brain", "source": "cache/mb-rich3.state", "versions": ("alone",), "seconds": 120, "rare": ("alone",), "full_only": True,
     "at": lambda m: area_of(m) == TOURIAN,
     "passed": lambda m: int(m[0x98]) == 6},
    # Out of Kraid's Lair and up through the blocks across (14,6), as strong as it takes to go on: played by trials only.
    {"name": "strong-through-the-blocks", "versions": (), "seconds": 0,
     "at": lambda m: spot(m) is not None and strong_since_kraid(m),
     "rungs": {"in Brinstar": lambda m: strong_since_kraid(m) and within(m, BRINSTAR, range(32), range(32)),
               "under the blocks": lambda m: strong_since_kraid(m) and within(m, BRINSTAR, (14,), (6,))},
     "passed": lambda m: strong_since_kraid(m) and within(m, BRINSTAR, range(0, 14), range(32)),
     "yes": ("16f5349a30ac", "7d8e4aebea4e"), "no": ("4c46095b1d38", "c185a6822713")},  # yes: true places, the energy lent; no: under the blocks
    {"name": "escape", "source": "cache/escape-honest.state", "versions": ("alone",), "seconds": 120, "rare": ("alone",), "full_only": True,
     "at": lambda m: area_of(m) == TOURIAN,
     "passed": lambda m: bool(m[at(0x6883)])},
]
