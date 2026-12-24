"""
Metroid's hard spots for the suite (suite.py), in game order. Plain data:

    at           memory -> whether a save stands at the spot. A pass counts when its try began there, so at runs all the way up to
                 the mark (suite_fork.Lines)
    looks_past   memory -> whether one looks past it, at one moment. Never a pass by itself: only marks.py reads it (marks.stands)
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
                 that names their file beside the starts (suite.known_states; never in the repo). A spot without them, or whose mark
                 gets one wrong, can't be raced
    ends_the_game  passing it ends the game, which then no longer plays (marks.stands)
    rungs        steps on the way to it, in order: lesser scores
    seconds      what a fork may play, or {version: seconds}: about 4 times what main takes to pass; 240 where it hardly
                 ever does, so a change that passes in a minute or two isn't cut off
"""
from metroid.memory import CURRENT_MISSILES, GAME_MODE, ITEMS, PLAYING, ROOM_X, ROOM_Y, area_of, at, energy_of, in_kraid_room, kraid_dead, kraid_hp, ridley_dead, true_cell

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
dry = lambda memory: memory[ROOM_Y] < 200  # where a room has lava or acid, its surface is lower
# The far bank of the last lava starts 60 px before column 20: half of those who land there are knocked back onto its first step.
over_the_lava = lambda memory: within(memory, BRINSTAR, (11,), range(20, 23)) or within(memory, BRINSTAR, (11,), (19,)) and memory[ROOM_X] >= 192 and dry(memory)
survived = lambda memory: memory[GAME_MODE] != PLAYING or spot(memory) is not None  # a boss's death freezes the game: judged once it goes on
hurt = lambda memory, left: kraid_hp(memory) is not None and spot(memory) is not None and kraid_hp(memory) <= left
ZEBETITE_HITS, BROKEN = (0x75B, 0x763, 0x76B, 0x773, 0x77B), 8
MOTHER_BRAIN, HER_BOMB_SET, ESCAPE_CLOCK, STOPPED = 0x98, 6, 0x10B, 0xFF  # her state: 1 awake, 2 hit, 6 for a second once dead, then 0 while the clock runs
broken = lambda memory, zebetites: area_of(memory) == TOURIAN and spot(memory) is not None and memory[ZEBETITE_HITS[zebetites - 1]] >= BROKEN

# The cuts are late: from each to the real run's own pass were 36 to 800 tries at the wall (3,300 at the first shaft), but
# main needs 2.4K to 14K, so that was luck. alone says how hard a wall is given the saves the run had by then, not from
# its first arrival. The bosses are near full health in every save: Kraid 89-96 of 96, Ridley 121-140 of 140.
CASES = [
    # Young runs, where judging takes most of the time: OR3 came to the shaft at 16M frames, P1 at 7M.
    {"name": "to-first-shaft", "versions": ("power-on",), "seconds": 240,
     "at": lambda m: within(m, BRINSTAR, (14,), range(0, 11)),
     "looks_past": lambda m: within(m, BRINSTAR, range(11, 16), (11,)),
     "rungs": {"halfway": lambda m: within(m, BRINSTAR, (14,), range(6, 12))},
     "yes": ("efe38395fb08", "24f098aab343"), "no": ("6e93c1b38f8e", "08455124bef9", "6f90458edcd5")},  # no: back out through its door; dies there
    {"name": "first-shaft", "start": "or3-22M", "source": (OR3, 1, 22_000_000), "versions": ("crowd", "alone"), "seconds": 90,
     "at": lambda m: within(m, BRINSTAR, range(11, 16), (11,)),
     "looks_past": lambda m: within(m, BRINSTAR, range(0, 11), (11,)),
     "rungs": {f"row {row}": lambda m, row=row: within(m, BRINSTAR, range(0, row + 1), (11,)) for row in (13, 12, 11)},
     "yes": ("fa02d0fd3fd4", "e18b57bd651e"), "no": ("20d3d0e87c88", "78afd5d77701", "0dbe80f5aad2")},  # no: the top of a jump from the platform below
    # Ordinary play, no wall: P1 spreading through open ground, each a few million frames after it got in. For harm a change does between the hard spots.
    {"name": "along-row-7", "start": "p1-181M", "source": (P1, 1, 181_500_000), "versions": ("crowd",), "seconds": 240,
     "at": lambda m: within(m, BRINSTAR, range(5, 14), range(11, 23)),
     "looks_past": lambda m: within(m, BRINSTAR, (5, 6, 7), range(24, 32)) and dry(m),
     "yes": ("6d9739d3e752", "99a15d244e0e", "a0a93cf4065d"), "no": ("1d636e3111f7", "8d98db866481", "c3c9fad231ad")},  # no: falls into the lava
    {"name": "into-norfair", "start": "p1-180M", "source": (P1, 1, 180_000_000), "versions": ("crowd",), "seconds": 240,
     "at": lambda m: within(m, NORFAIR, range(12, 16), range(18, 25)) or within(m, BRINSTAR, (10, 11, 12), range(19, 23)),
     "looks_past": lambda m: within(m, NORFAIR, (14, 15), range(25, 32)) and dry(m),
     "yes": ("b0f392e86eb1", "9977df622a78", "fee98b0ba2cc"), "no": ("1c3e95e10dde", "6917a3975c11", "0c9081dc9170")},  # no: falls into the lava
    {"name": "across-row-2", "start": "p1-379M", "source": (P1, 1, 378_800_000), "versions": ("crowd",), "seconds": 240,
     "at": lambda m: within(m, BRINSTAR, range(1, 5), range(7, 14)),
     "looks_past": lambda m: within(m, BRINSTAR, (2,), range(3, 6))},
    {"name": "missiles-to-door", "start": "or3-104M", "source": (OR3, 1, 104_000_000), "versions": ("crowd", "alone"), "seconds": {"crowd": 240, "alone": 90}, "rare": ("crowd",),
     "at": lambda m: within(m, BRINSTAR, range(5, 13), range(11, 15)) and armed(m),
     "looks_past": lambda m: within(m, BRINSTAR, (5,), range(7, 11)) and armed(m),
     "rungs": {f"row {row}": lambda m, row=row: within(m, BRINSTAR, range(5, row + 1), (11,)) and armed(m) for row in (10, 8, 6)},
     "yes": ("530321c6fdab", "65f1a5caeff9", "d4d5718ebcad"), "no": ("b7bb73600f46", "d4c46c3ff3fb", "04d1ffdccd2d")},  # no: dies there; has 2 missiles left
    # Carrying 5 missiles twelve rooms along row 7, past what drains them, toward the Bombs' door: OR3 did it from 100M to 112M.
    {"name": "missiles-along-row-7", "start": "or3-104M", "source": (OR3, 1, 104_000_000), "versions": ("crowd", "alone"), "seconds": {"crowd": 240, "alone": 120},
     "at": lambda m: within(m, BRINSTAR, (7,), range(13, 29)) and armed(m),
     "looks_past": lambda m: within(m, BRINSTAR, (5, 6, 7), range(29, 32)) and armed(m) and dry(m),
     "rungs": {f"column {column}": lambda m, column=column: within(m, BRINSTAR, (7,), range(column, 32)) and armed(m) for column in (17, 21, 25)},
     "yes": ("5dfacf62fc55", "78700b2d529e", "29fab8362b77"), "no": ("4a809f1eedf2", "66cb0e7a0918")},  # no: in the lava that column 29 starts with
    {"name": "lava-corridor", "start": "or3-585M", "source": (OR3, 1, 585_000_000), "versions": ("crowd", "alone"), "seconds": {"crowd": 240, "alone": 30}, "rare": ("crowd",),
     "at": lambda m: within(m, BRINSTAR, (11,), range(14, 20)) and holds(m, BOMBS) and not over_the_lava(m),
     "looks_past": lambda m: over_the_lava(m) and holds(m, BOMBS),
     "rungs": {f"column {column}": lambda m, column=column: within(m, BRINSTAR, (11,), range(column, 20)) and holds(m, BOMBS) for column in (17, 18, 19)},
     "yes": ("aebc88c718b2", "c112db253b4e", "9224759a2624", "275be16c182b"), "no": ("7efed2ce29cf", "cf78ad264cf7", "fe3a2db37539", "d44f2d10558b")},  # no: knocked back into the lava; dies; on the last island
    # Halfway from P1's first armed save in the door's room (972M) to its pass (1,000M): 115 saves, 5 missiles each. It takes
    # SELECT, then 5 hits: the one case that needs a rarely pressed button.
    {"name": "bombs-door", "group": "red door", "start": "p1-985M", "source": (P1, 1, 985_000_000), "versions": ("crowd", "alone"), "seconds": {"crowd": 240, "alone": 120},
     "at": lambda m: within(m, BRINSTAR, (5,), (26,)) and armed(m),
     "looks_past": lambda m: within(m, BRINSTAR, (5,), (25,)),
     "yes": ("162e962405eb", "95f990afde30", "5a43fa54e646", "7f7408efe007"), "no": ("eed5590b54d4", "4ebbc0607c08", "bb15a3d31b7e", "def4cdd441bc")},  # no: she dies behind it
    # The other door that takes 5 missiles, halfway from P1's first armed save beside it to its pass at 964M: 15 saves.
    {"name": "beam-door", "group": "red door", "start": "p1-961M", "source": (P1, 1, 961_236_184), "versions": ("crowd", "alone"), "seconds": {"crowd": 240, "alone": 120},
     "at": lambda m: within(m, BRINSTAR, (5,), (8,)) and armed(m),
     "looks_past": lambda m: within(m, BRINSTAR, (5,), (7,)),
     "yes": ("a549cfed55e4", "62e6da3ebe32"), "no": ("61f998f64bcf", "149d6a637fc1")},  # no: she dies behind it
    # The Bombs' door in a third history, halfway from arrival to pass: 416 saves with 5 missiles, SELECT all but gone from
    # the habits of every one. Alone only: F1's places were 8 px wide, which today's code doesn't continue.
    {"name": "bombs-door-f1", "group": "red door", "start": "f1-204M", "source": (F1, 1, 204_840_788, (BRINSTAR, 5, 26)), "versions": ("alone",), "seconds": 120,
     "at": lambda m: within(m, BRINSTAR, (5,), (26,)) and armed(m),
     "looks_past": lambda m: within(m, BRINSTAR, (5,), (25,)),
     "yes": ("c1b21963e21a", "5a44e80c5a4d"), "no": ("52444294ef6b", "bb15a3d31b7e")},  # no: she dies behind it
    # Every kill traced comes from one safe spot (FINDINGS): it tests keeping up what works there, less fighting in general.
    # Rare aimed too, until main keeps his kills as it did with --refill-prior (FINDINGS Dec 23).
    {"name": "ridley", "start": "or3-1280M", "source": (OR3, 1, 1_280_000_000), "versions": ("crowd", "alone"), "seconds": 120, "rare": ("crowd", "alone"),
     "at": lambda m: within(m, RIDLEYS_LAIR, (29,), (16, 17)) and not ridley_dead(m),
     "looks_past": lambda m: ridley_dead(m) and survived(m), "yes": ("85e19aafc4c2", "9f6946d9f80e"), "no": ("7d695102a934", "398a82d16a4e", "b540e963a168")},  # no: she dies with him
    {"name": "kraid", "start": "or3-1280M", "source": (F4, 2, 478_000_000, (KRAIDS_LAIR, 29, 8)), "versions": ("alone",), "seconds": 240,
     "at": lambda m: in_kraid_room(m) and spot(m) is not None and not kraid_dead(m),
     "looks_past": lambda m: kraid_dead(m) and survived(m),
     "rungs": {"a third of him gone": lambda m: hurt(m, 64), "two thirds": lambda m: hurt(m, 32)},
     "yes": ("d42771b3330d", "4a58647834f1", "c2d30ce14aee"), "no": ("f19794cb0892", "47914f300fc5", "a1cfa671f69b")},  # no: dies beside him; he lives; he is dead and she dies
    # P1's end: 281 Ice Beam holders with 200+ energy stand in row 14 and none below, where only weak ones went, 800M frames
    # ahead of them. For a change that lets strong saves catch up with a weak front.
    {"name": "strong-toward-kraid", "start": "p1-5234M", "source": (P1, 1, 5_234_208_928), "versions": ("crowd", "alone"), "seconds": {"crowd": 300, "alone": 120}, "rare": ("crowd",),
     "at": lambda m: within(m, BRINSTAR, (14,), range(32)) and holds(m, ICE_BEAM) and energy(m) >= 200,
     "looks_past": lambda m: within(m, BRINSTAR, range(15, 21), range(5, 10)) and holds(m, ICE_BEAM) and energy(m) >= 200,
     "yes": ("bf2d8471856d", "e1ab798432b1"), "no": ("e0d2035b7a4c", "6caf185c85b5")},  # no: weak a moment later; still above the blocks
    # One live save has Kraid dead. The shaft is 72K tries on average even with every try on such saves (FINDINGS Dec 21).
    {"name": "lair-shaft", "group": "lair's shaft", "start": "f4-603M", "source": (F4, 2, 603_220_880), "versions": ("crowd",), "seconds": 300, "rare": ("crowd",), "full_only": True,
     "at": lambda m: kraid_dead(m) and within(m, KRAIDS_LAIR, range(27, 32), range(32)),
     "looks_past": lambda m: kraid_dead(m) and within(m, KRAIDS_LAIR, range(24, 27), (11, 12)),
     "rungs": {f"row {row}": lambda m, row=row: kraid_dead(m) and within(m, KRAIDS_LAIR, range(24, row + 1), (11, 12)) for row in (29, 28, 27)},
     "yes": ("3591116f782b", "af8e51e2681f", "0f17117002b7"), "no": ("074ae0bbb7c6", "a74f57311f0d")},  # no: falls back below
    # OR3 climbed the Lair's shaft once, from 2,695M to 2,715M: these are its saves there part-way, in the poses they had.
    # From the shaft's foot it is 72K tries on average (FINDINGS Dec 21), from here about 13K.
    {"name": "lair-climb", "group": "lair's shaft", "start": "or3-1280M", "source": (OR3, 1, 2_706_300_000, (KRAIDS_LAIR, None, 12)), "versions": ("alone",), "seconds": 240,
     "from": lambda m: within(m, KRAIDS_LAIR, (28, 29), (12,)),
     "at": lambda m: within(m, KRAIDS_LAIR, (27, 28, 29), (12,)),
     "looks_past": lambda m: within(m, KRAIDS_LAIR, range(24, 27), (11, 12)),
     "rungs": {f"row {row}": lambda m, row=row: within(m, KRAIDS_LAIR, range(24, row + 1), (11, 12)) for row in (28, 27)},
     "yes": ("4a8b6661b8a4", "25986bbeba7e"), "no": ("a74f57311f0d", "8ced25f6b75f")},  # no: falls back below; dies
    # The November wall: a bombed hole in the floor of (14,6) that closes again (FINDINGS "Post-Kraid shaft wall").
    {"name": "elevator-shaft", "start": "or3-1280M", "source": (SCOUT, 3, None), "versions": ("alone",), "seconds": 120,
     "from": lambda m: kraid_dead(m) and within(m, BRINSTAR, range(16, 20), range(6, 9)),
     "at": lambda m: kraid_dead(m) and (within(m, BRINSTAR, range(15, 20), range(6, 9)) or within(m, BRINSTAR, (14,), (6,))),
     "looks_past": lambda m: kraid_dead(m) and within(m, BRINSTAR, (14,), (5, 7, 8)),  # not column 3, where a death restarts
     "rungs": {"under the floor": lambda m: kraid_dead(m) and within(m, BRINSTAR, (14,), (6,))},
     "yes": ("98068a5b2319", "7b1f551740a7"), "no": ("802e63ebfc42", "0dbca485419f", "ce6880b67fb6")},  # no: in the same room under the floor; restarted in column 3
    {"name": "to-statues", "start": "or3-1280M", "source": (SCOUT, 3, None), "versions": ("alone",), "seconds": 120,
     "from": lambda m: kraid_dead(m) and ridley_dead(m) and within(m, BRINSTAR, range(5, 8), (11,)),
     "at": lambda m: kraid_dead(m) and ridley_dead(m) and (within(m, BRINSTAR, range(2, 8), (11,)) or within(m, BRINSTAR, (2,), range(5, 11))),
     "looks_past": lambda m: kraid_dead(m) and ridley_dead(m) and within(m, BRINSTAR, (2,), (3, 4)),
     "rungs": {"in row 2": lambda m: kraid_dead(m) and ridley_dead(m) and within(m, BRINSTAR, (2,), range(3, 12))},
     "yes": ("0dec665a9544", "fe895c3cffb9"), "no": ("4dc8667b9150", "fc41403a64db", "294d19e4d545")},  # no: back out through the door; dies there
    {"name": "first-metroids", "start": "or3-1280M", "source": (SCOUT, 3, None), "versions": ("alone",), "seconds": 240, "rare": ("alone",), "full_only": True,
     "at": lambda m: area_of(m) == TOURIAN,  # 6 to 30 energy: it takes going back out to refill
     "looks_past": lambda m: within(m, TOURIAN, (7,), range(8, 11)) and dry(m),
     "yes": ("d3ff9da2cf24", "234b89bd1bbd"), "no": ("539c28d0bef5", "769efb2c2cff", "a42c6f486d4e")},  # no: falls into the acid behind the last pipe; dies
    {"name": "zebetites", "source": "cache/mb-rich2.state", "versions": ("alone",), "seconds": 120, "rare": ("alone",), "full_only": True,
     "at": lambda m: area_of(m) == TOURIAN,
     "looks_past": lambda m: broken(m, 5) and m[MOTHER_BRAIN] >= 1,
     "rungs": {"one broken": lambda m: broken(m, 1), "three": lambda m: broken(m, 3)},
     "yes": ("1e07ce50af83", "e745e8864b32"), "no": ("19a65e218cce", "b00bbb5f5ba4")},  # no: Mother Brain is awake but two stand; dies
    {"name": "mother-brain", "source": "cache/mb-rich3.state", "versions": ("alone",), "seconds": 120, "rare": ("alone",), "full_only": True,
     "at": lambda m: area_of(m) == TOURIAN,
     "looks_past": lambda m: spot(m) is not None and area_of(m) == TOURIAN and (m[MOTHER_BRAIN] == HER_BOMB_SET or m[ESCAPE_CLOCK] != STOPPED),
     "yes": ("fc169889b40f", "34c9756dc063"), "no": ("1e07ce50af83", "968c129c79c3")},  # no: she hits her, and lives; and dies
    # Out of Kraid's Lair and up through the blocks across (14,6), as strong as it takes to go on: graded, not raced.
    {"name": "strong-through-the-blocks", "versions": (), "seconds": 0,
     "at": lambda m: spot(m) is not None and strong_since_kraid(m),
     "rungs": {"in Brinstar": lambda m: strong_since_kraid(m) and within(m, BRINSTAR, range(32), range(32)),
               "under the blocks": lambda m: strong_since_kraid(m) and within(m, BRINSTAR, (14,), (6,))},
     "looks_past": lambda m: strong_since_kraid(m) and within(m, BRINSTAR, range(0, 14), range(32)),
     "yes": ("24a394a91b39", "780e8d0f7f98", "6349c8ffe0fd"), "no": ("4c46095b1d38", "c185a6822713", "36eab59613d9", "72dbd3a19f8f")},  # no: under the blocks; through them, but falls back to row 14. The last yes stands in for errands' SE-12 save 30170, whose file is gone
    # A pass can be missed: go_explore stops at a save of the beaten game before it asks whether it passed (not seen to happen).
    {"name": "escape", "source": "cache/escape-honest.state", "versions": ("alone",), "seconds": 120, "rare": ("alone",), "full_only": True,
     "at": lambda m: area_of(m) == TOURIAN,
     "looks_past": lambda m: bool(m[at(0x6883)]), "ends_the_game": True,
     "yes": ("15e1df857008", "27c57843d328"), "no": ("fc169889b40f", "e4d8a95aed47")},  # no: the clock runs; near the shaft's top
]
