"""Super Mario Bros' spots for the suite (metroid/cases.py says what the fields mean): cheap ones, to see a change that
only suits Metroid. S1 played with plain defaults, not the suite's settings, so its archive is another explorer's; and at a commit (76e16cf)
where tries didn't inherit button odds, so its saves have none (no_habits): a change of skill isn't judged on them."""
MODE, WORLD, STAGE, PLAYING = 0x770, 0x75F, 0x75C, 1
AREA, PAGE, MARIO_X, MARIO_Y = 0x750, 0x6D, 0x86, 0xCE
S1 = "~/explorer/runs/S1.sqlite"  # hands-off, Dec 20-21

level = lambda memory: (int(memory[WORLD]) + 1, int(memory[STAGE]) + 1) if memory[MODE] == PLAYING else (0, 0)

def where(memory):
    """(the area Mario is in, his x and y there), for ratchets.py; None out of play."""
    at = level(memory)
    return None if at == (0, 0) else ((*at, int(memory[AREA])), int(memory[PAGE]) * 256 + int(memory[MARIO_X]), int(memory[MARIO_Y]))


CASES = [
    {"name": "world-1-2", "versions": ("power-on",), "seconds": 90,
     "at": lambda m: level(m) == (1, 1),
     "looks_past": lambda m: level(m) == (1, 2),
     "yes": ("6d53e69a630c", "c1d515f1b204"), "no": ("b9c753844600", "ad1a34e2e6e2", "c01c7deada56")},  # no: 1-1's own cellar; its flagpole; dead in 1-2, and Luigi begins 1-1
    # 4 live saves are in 2-1 already, through 1-2's warp zone at 4.5M frames: a pass from them doesn't count.
    {"name": "first-castle", "already_past": 4, "no_habits": True, "start": "s1-18M", "source": (S1, 1, 18_000_000), "versions": ("crowd", "alone"), "seconds": 60,
     "at": lambda m: level(m) == (1, 4),
     "looks_past": lambda m: level(m) == (2, 1),
     "yes": ("7606c30ddae6", "98e3fb1a53a2"), "no": ("4969b3a08089", "23c862b67d59", "a9a496f90a23")},  # no: beats Bowser, still in 1-4; dies beside the axe; dead in 2-1, and Luigi begins 1-1
]
