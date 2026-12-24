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

playing = lambda memory, level: memory[MODE] == PLAYING and memory[LEVEL] == level

def where(memory):
    """(the screen Link is on, his x and y there), for ratchets.py; None in caves, menus and between screens."""
    return ((int(memory[LEVEL]), int(memory[SCREEN])), int(memory[LINK_X]), int(memory[LINK_Y])) if memory[MODE] == PLAYING else None


# The mazes' stored states, once for each start. no: Link dies there within 3 s.
PAST_WOODS = {"yes": ("76c2f488cd32", "dbe3bd5aa20a"), "no": ("4f4a829b1fbb", "9ac047ba07bb")}
PAST_HILLS = {"yes": ("4331c6485558", "c5803ca55de8"), "no": ("237405a55168", "5aa7ec525ffd")}

CASES = [
    {"name": "name-screen", "start": "name-screen", "source": nes.start_game, "versions": ("power-on",), "seconds": 60, "rare": ("power-on",), "full_only": True,
     "at": lambda m: m[MODE] != PLAYING,
     "looks_past": lambda m: playing(m, 0) and m[SCREEN] == 0x77,
     "yes": ("bac3605149e3", "2c935ac5e7f5"), "no": ("0c9018f41fb8", "9dd200f238d3")},  # no: still naming
    # A young run (Z2 came to the woods at about 7M frames).
    {"name": "to-lost-woods", "versions": ("power-on",), "seconds": 180,
     "at": lambda m: playing(m, 0) and m[SCREEN] != WOODS,
     "looks_past": lambda m: playing(m, 0) and m[SCREEN] == WOODS,
     "yes": ("f093b504311d", "5c0ed9afb3d7"), "no": ("bf0914bcec5e", "cddee3d65b54", "0a651ef01d01")},  # no: Link dies there; the menu after a death there
    # Ordinary play, no wall: Z2 stood in its first dungeon at 2.9M frames.
    {"name": "to-first-dungeon", "versions": ("power-on",), "seconds": 240,
     "at": lambda m: playing(m, 0),
     "looks_past": lambda m: m[MODE] == PLAYING and 1 <= m[LEVEL] <= 9,
     "yes": ("76751fa79c5f", "5b99b74b16a1", "64280f420277"), "no": ("6d63bb3e3e9a", "8801a1fb13ab", "5a2d7af42f03")},  # no: Link dies there
    # The whole way there and through, for a change to places: a stored start keeps the map it was made on.
    {"name": "through-lost-hills", "group": "maze", "versions": ("power-on",), "seconds": 600, "rare": ("power-on",), "full_only": True,
     "at": lambda m: playing(m, 0) and m[SCREEN] == HILLS,
     "rungs": {"in the hills": lambda m: playing(m, 0) and m[SCREEN] == HILLS},
     "looks_past": lambda m: playing(m, 0) and m[SCREEN] == PAST_THE_HILLS} | PAST_HILLS,
    {"name": "lost-woods", "group": "maze", "no_habits": True, "start": "z1-840M", "source": (Z1, 1, 840_000_000), "versions": ("crowd", "alone"), "seconds": 90,
     "at": lambda m: playing(m, 0) and m[SCREEN] == WOODS,
     "looks_past": lambda m: playing(m, 0) and m[SCREEN] == PAST_THE_WOODS} | PAST_WOODS,
    # Up four times: every other way leads out, and nothing on the screen counts the steps. Z1 never got past it.
    {"name": "lost-hills", "group": "maze", "no_habits": True, "start": "z1-1361M", "source": (Z1, 1, 1_361_000_000), "versions": ("crowd", "alone"), "seconds": 120,
     "at": lambda m: playing(m, 0) and m[SCREEN] == HILLS,
     "looks_past": lambda m: playing(m, 0) and m[SCREEN] == PAST_THE_HILLS} | PAST_HILLS,
    # The same two mazes from Z2, for changes of skill. Aimed only: 96% of the places in its crowd are false copies.
    {"name": "lost-woods-habits", "group": "maze", "start": "z2-589M", "source": (Z2, 1, 589_453_928), "versions": ("alone",), "seconds": 90,
     "at": lambda m: playing(m, 0) and m[SCREEN] == WOODS,
     "looks_past": lambda m: playing(m, 0) and m[SCREEN] == PAST_THE_WOODS} | PAST_WOODS,
    {"name": "lost-hills-habits", "group": "maze", "start": "z2-589M", "source": (Z2, 1, 589_453_928), "versions": ("alone",), "seconds": 120,
     "at": lambda m: playing(m, 0) and m[SCREEN] == HILLS,
     "looks_past": lambda m: playing(m, 0) and m[SCREEN] == PAST_THE_HILLS} | PAST_HILLS,
    {"name": "dungeon-with-sword", "no_habits": True, "start": "z1-1361M", "source": (Z1, 1, 1_361_000_000), "versions": ("crowd", "alone"), "seconds": 90,
     "at": lambda m: playing(m, 0) and m[SCREEN] in (0x73, 0x74, 0x75) and m[SWORD] > 0,
     "looks_past": lambda m: m[MODE] == PLAYING and 1 <= m[LEVEL] <= 9 and m[SWORD] > 0,
     "yes": ("69adbf23b7b8", "1102c49da43b"), "no": ("a3685e72d600", "877e43eadfad", "d95700842b5b")},  # no: inside without a sword; dies inside
]
