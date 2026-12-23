"""Zelda's hard spots for the suite (metroid/cases.py says what the fields mean). Z1 played with plain defaults, not the
suite's settings, so its archive is another explorer's; and at a commit (76e16cf)
where tries didn't inherit button odds, so its saves have none (no_habits): a change of skill isn't judged on them."""
import nes

MODE, LEVEL, SCREEN, SWORD, PLAYING = 0x12, 0x10, 0xEB, 0x657, 5
LINK_X, LINK_Y = 0x70, 0x84
Z1 = "~/explorer/runs/Z1.sqlite"  # hands-off through the name screen, Dec 20-21
WOODS, PAST_THE_WOODS = 0x61, 0x60  # the maze screen, which every wrong way out leads back to, and the one west of it
HILLS, PAST_THE_HILLS = 0x1B, 0x0B  # the same trick in the mountains: up leads on only at the fourth time
Z2 = "~/explorer/runs/Z2.sqlite"  # hands-off from power-on, Dec 22: its tries inherit button odds, as today's do

RUPEES, BOMBS, CAVE = 0x66D, 0x658, 0x0B
BOMB_SHOPS, NEAR_ONE = (0x44, 0x4A, 0x6F), (0x44, 0x34, 0x45, 0x3A, 0x49, 0x4A, 0x4B, 0x5A, 0x5E, 0x5F, 0x6E, 0x6F, 0x7E, 0x7F)

playing = lambda memory, level: memory[MODE] == PLAYING and memory[LEVEL] == level

def where(memory):
    """(the screen Link is on, his x and y there), for ratchets.py; None in caves, menus and between screens."""
    return ((int(memory[LEVEL]), int(memory[SCREEN])), int(memory[LINK_X]), int(memory[LINK_Y])) if memory[MODE] == PLAYING else None


CASES = [
    {"name": "name-screen", "start": "name-screen", "source": nes.start_game, "versions": ("power-on",), "seconds": 60, "rare": ("power-on",), "full_only": True,
     "at": lambda m: m[MODE] != PLAYING,
     "passed": lambda m: playing(m, 0) and m[SCREEN] == 0x77},
    # A young run (Z2 came to the woods at about 7M frames).
    {"name": "to-lost-woods", "versions": ("power-on",), "seconds": 180,
     "at": lambda m: playing(m, 0) and m[SCREEN] != WOODS,
     "passed": lambda m: playing(m, 0) and m[SCREEN] == WOODS},
    # The whole way there and through, for a change to places: a stored start keeps the map it was made on.
    {"name": "through-lost-hills", "group": "maze", "versions": ("power-on",), "seconds": 600, "rare": ("power-on",), "full_only": True,
     "at": lambda m: playing(m, 0) and m[SCREEN] == HILLS,
     "passed": lambda m: playing(m, 0) and m[SCREEN] == PAST_THE_HILLS},
    {"name": "lost-woods", "group": "maze", "no_habits": True, "start": "z1-840M", "source": (Z1, 1, 840_000_000), "versions": ("crowd", "alone"), "seconds": 90,
     "at": lambda m: playing(m, 0) and m[SCREEN] == WOODS,
     "passed": lambda m: playing(m, 0) and m[SCREEN] == PAST_THE_WOODS},
    # Up four times: every other way leads out, and nothing on the screen counts the steps. Z1 never got past it.
    {"name": "lost-hills", "group": "maze", "no_habits": True, "start": "z1-1361M", "source": (Z1, 1, 1_361_000_000), "versions": ("crowd", "alone"), "seconds": 120,
     "at": lambda m: playing(m, 0) and m[SCREEN] == HILLS,
     "passed": lambda m: playing(m, 0) and m[SCREEN] == PAST_THE_HILLS},
    # The same two mazes from Z2, for changes of skill. Aimed only: 96% of the places in its crowd are false copies.
    {"name": "lost-woods-habits", "group": "maze", "start": "z2-589M", "source": (Z2, 1, 589_453_928), "versions": ("alone",), "seconds": 90,
     "at": lambda m: playing(m, 0) and m[SCREEN] == WOODS,
     "passed": lambda m: playing(m, 0) and m[SCREEN] == PAST_THE_WOODS},
    {"name": "lost-hills-habits", "group": "maze", "start": "z2-589M", "source": (Z2, 1, 589_453_928), "versions": ("alone",), "seconds": 120,
     "at": lambda m: playing(m, 0) and m[SCREEN] == HILLS,
     "passed": lambda m: playing(m, 0) and m[SCREEN] == PAST_THE_HILLS},
    {"name": "dungeon-with-sword", "no_habits": True, "start": "z1-1361M", "source": (Z1, 1, 1_361_000_000), "versions": ("crowd", "alone"), "seconds": 90,
     "at": lambda m: playing(m, 0) and m[SCREEN] in (0x73, 0x74, 0x75) and m[SWORD] > 0,
     "passed": lambda m: m[MODE] == PLAYING and 1 <= m[LEVEL] <= 9 and m[SWORD] > 0},
    # Four bombs for 20 rupees: the one thing Z1 ever bought (12 times in 5.6B frames). For a change that keeps fewer rupees.
    {"name": "buy-bombs", "no_habits": True, "start": "z1-1361M", "source": (Z1, 1, 1_361_000_000), "versions": ("crowd", "alone"), "seconds": {"crowd": 240, "alone": 120}, "rare": ("crowd",),
     "at": lambda m: m[LEVEL] == 0 and m[SCREEN] in NEAR_ONE and m[RUPEES] >= 20 and m[BOMBS] == 0,
     "passed": lambda m: m[LEVEL] == 0 and m[SCREEN] in BOMB_SHOPS and m[MODE] == CAVE and m[BOMBS] >= 4},
]
