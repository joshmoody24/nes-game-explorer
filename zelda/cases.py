"""Zelda's hard spots for the suite (metroid/cases.py says what the fields mean). Z1 played with plain defaults, not the
suite's settings, so its archive is another explorer's; and at a commit (76e16cf)
where tries didn't inherit button odds, so its saves have none (no_habits): a change of skill isn't judged on them."""
import nes

MODE, LEVEL, SCREEN, SWORD, PLAYING = 0x12, 0x10, 0xEB, 0x657, 5
LINK_X, LINK_Y = 0x70, 0x84
Z1 = "~/games/Z1.sqlite"  # hands-off through the name screen, Dec 20-21
WOODS, PAST_THE_WOODS = 0x61, 0x60  # the maze screen, which every wrong way out leads back to, and the one west of it
HILLS, PAST_THE_HILLS = 0x1B, 0x0B  # the same trick in the mountains: up leads on only at the fourth time
# With it, healthier saves replace those a step from the woods' exit (FINDINGS, Dec 22: Lost Woods).
HURTS = ("--refill-prior",)
Z2 = "~/games/Z2.sqlite"  # hands-off from power-on, Dec 22: its tries inherit button odds, as today's do

playing = lambda memory, level: memory[MODE] == PLAYING and memory[LEVEL] == level

def where(memory):
    """(the screen Link is on, his x and y there), for ratchets.py; None in caves, menus and between screens."""
    return ((int(memory[LEVEL]), int(memory[SCREEN])), int(memory[LINK_X]), int(memory[LINK_Y])) if memory[MODE] == PLAYING else None


CASES = [
    {"name": "name-screen", "start": "name-screen", "source": nes.start_game, "versions": ("power-on",), "seconds": 60, "rare": ("power-on",), "full_only": True,
     "at": lambda m: m[MODE] != PLAYING,
     "passed": lambda m: playing(m, 0) and m[SCREEN] == 0x77},
    # A young run (Z2 came to the woods at about 7M frames).
    {"name": "to-lost-woods", "without": HURTS, "versions": ("power-on",), "seconds": 180,
     "at": lambda m: playing(m, 0) and m[SCREEN] != WOODS,
     "passed": lambda m: playing(m, 0) and m[SCREEN] == WOODS},
    # The whole way there and through, for a change to places: a stored start keeps the map it was made on.
    {"name": "through-lost-hills", "without": HURTS, "versions": ("power-on",), "seconds": 600, "rare": ("power-on",), "full_only": True,
     "at": lambda m: playing(m, 0) and m[SCREEN] == HILLS,
     "passed": lambda m: playing(m, 0) and m[SCREEN] == PAST_THE_HILLS},
    {"name": "lost-woods", "no_habits": True, "without": HURTS, "start": "z1-840M", "source": (Z1, 1, 840_000_000), "versions": ("crowd", "alone"), "seconds": 90,
     "at": lambda m: playing(m, 0) and m[SCREEN] == WOODS,
     "passed": lambda m: playing(m, 0) and m[SCREEN] == PAST_THE_WOODS},
    # Up four times: every other way leads out, and nothing on the screen counts the steps. Z1 never got past it.
    {"name": "lost-hills", "no_habits": True, "without": HURTS, "start": "z1-1361M", "source": (Z1, 1, 1_361_000_000), "versions": ("crowd", "alone"), "seconds": 120,
     "at": lambda m: playing(m, 0) and m[SCREEN] == HILLS,
     "passed": lambda m: playing(m, 0) and m[SCREEN] == PAST_THE_HILLS},
    # The same two mazes from Z2, for changes of skill. Aimed only: 96% of the places in its crowd are false copies.
    {"name": "lost-woods-habits", "without": HURTS, "start": "z2-589M", "source": (Z2, 1, 589_453_928), "versions": ("alone",), "seconds": 90,
     "at": lambda m: playing(m, 0) and m[SCREEN] == WOODS,
     "passed": lambda m: playing(m, 0) and m[SCREEN] == PAST_THE_WOODS},
    {"name": "lost-hills-habits", "without": HURTS, "start": "z2-589M", "source": (Z2, 1, 589_453_928), "versions": ("alone",), "seconds": 120,
     "at": lambda m: playing(m, 0) and m[SCREEN] == HILLS,
     "passed": lambda m: playing(m, 0) and m[SCREEN] == PAST_THE_HILLS},
    {"name": "dungeon-with-sword", "no_habits": True, "without": HURTS, "start": "z1-1361M", "source": (Z1, 1, 1_361_000_000), "versions": ("crowd", "alone"), "seconds": 90,
     "at": lambda m: playing(m, 0) and m[SCREEN] in (0x73, 0x74, 0x75) and m[SWORD] > 0,
     "passed": lambda m: m[MODE] == PLAYING and 1 <= m[LEVEL] <= 9 and m[SWORD] > 0},
]
