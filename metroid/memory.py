"""Metroid's RAM: addresses (Data Crystal / nmikstas disassembly) and what they say."""
from signs import AllOf, AnyOf, Byte, Not

PLAYING = 3  # values of the main routine index $001E; picking up an item briefly switches to 9 (wait timer)
GAME_OVER = 4
GAME_MODE = 0x1E
AREA = 0x74  # low 4 bits name the area (0 Brinstar, 1 Norfair, 2 Kraid, 3 Tourian, 4 Ridley); Brinstar shows as $00 and $10
MAP_Y, MAP_X = 0x4F, 0x50  # the room the camera scrolls towards, not always the player's: read true_cell
SCROLL_DIRECTION, SCROLL_Y, SCROLL_X = 0x49, 0xFC, 0xFD
SCROLLING_DOWN, SCROLLING_RIGHT = 1, 3
ROOM_Y, ROOM_X = 0x30D, 0x30E
ITEMS = 0x6878
ITEM_BITS = {0x01: "bombs", 0x02: "high jump", 0x04: "long beam", 0x08: "screw attack",
             0x10: "morph ball", 0x20: "varia", 0x40: "wave beam", 0x80: "ice beam"}
ENERGY_TANKS = 0x6877
MAX_MISSILES = 0x687A
CURRENT_MISSILES = 0x6879
KRAID_STATUE, RIDLEY_STATUE = 0x687B, 0x687C
# Low bits: the boss is dead. Bit 7: his statue is raised; after a death and restart it is the only bit left.
BOSS_DEAD = 0x83


def at(address):
    """Index into Emulator.memory(), which holds cartridge RAM ($6000-) right after the 2 KB system RAM."""
    return address - 0x6000 + 0x800 if address >= 0x6000 else address


def area_of(memory):
    return int(memory[AREA]) & 0x0F


def true_cell(memory):
    """The map room (y, x) Samus stands in. With the screen across two rooms the game's own names the one it scrolls towards, so
    it changed when the scroll turned, with no move: 4 in 10 of P1's live saves stood in the other (FINDINGS Dec 22)."""
    def along(named, ahead, scroll, player):
        room, direction, scrolled, within = (int(memory[k]) for k in (named, SCROLL_DIRECTION, scroll, player))
        return room - (direction == ahead and scrolled > 0) + (within < scrolled)  # the upper or left room on screen, or the next
    return along(MAP_Y, SCROLLING_DOWN, SCROLL_Y, ROOM_Y), along(MAP_X, SCROLLING_RIGHT, SCROLL_X, ROOM_X)


def energy_of(memory):
    """Current energy, 0-99: $0107 low nibble is tens, $0106 high nibble is ones."""
    return 10 * (int(memory[0x107]) & 0x0F) + (int(memory[0x106]) >> 4)


ENEMY_SLOTS, ENEMY_Y, ENEMY_TYPE, ENEMY_HP = 6, 0x400, 0x408, 0x40B  # enemy slot k's bytes are at these + 16 k
KRAID_TYPES = (0x0C, 0x0D)
KRAID_LOWEST_Y = 140  # a type-0C enemy at a fixed y=104 (x=140) with 16 HP is a fake Kraid in his room


KRAID_ROOM = (2, 29, 8)  # (area, map y, map x)


def in_kraid_room(memory):
    return area_of(memory) == KRAID_ROOM[0] and true_cell(memory) == KRAID_ROOM[1:]  # area first: asked at every step of a try


def kraid_slot(memory):
    """(slot, hit points) of the real Kraid, or None; kraid_hp's reading with the slot."""
    if not in_kraid_room(memory):
        return None
    found = [(k, int(memory[ENEMY_HP + 16 * k])) for k in range(ENEMY_SLOTS)
             if memory[ENEMY_TYPE + 16 * k] in KRAID_TYPES and memory[ENEMY_Y + 16 * k] > KRAID_LOWEST_Y]
    return min(found, key=lambda s: s[1]) if found else None


def kraid_hp(memory):
    """Grading only: the real Kraid's hit points (96 full), or None outside his room or when no slot holds him (type
    0C/0D below y 140). Slot 0's HP read alone counts other enemies ("HP 16/4"); other rooms' type-0C/0D enemies read as
    Kraid ("HP 190")."""
    slot = kraid_slot(memory)
    return None if slot is None else slot[1]


kraid_dead = Not(Byte(at(KRAID_STATUE), 0, BOSS_DEAD))
ridley_dead = Not(Byte(at(RIDLEY_STATUE), 0, BOSS_DEAD))


MAP_BLOCK = 32  # px per side of the blocks map_place splits a room into


def map_place(memory):
    """Where a save is on Metroid's map and what it carries: (area, map y, map x, block x, block y, items, energy
    tanks, missile capacity / 5). For grading and analysis; the explorer's places are generic."""
    return (area_of(memory), *true_cell(memory), int(memory[ROOM_X]) // MAP_BLOCK,
            int(memory[ROOM_Y]) // MAP_BLOCK, int(memory[at(ITEMS)]), int(memory[at(ENERGY_TANKS)]),
            int(memory[at(MAX_MISSILES)]) // 5)


game_over = Byte(GAME_MODE, GAME_OVER)
ENERGY_ONES, ENERGY_TENS = 0x106, 0x107  # two digits a byte, the tanks above the tens
_under_900 = AnyOf((Byte(ENERGY_TENS, 0, 0x80), Byte(ENERGY_TENS, 0x80, 0xF0)))  # past it is a dying save's energy, wrapped
_some_energy = AnyOf((Not(Byte(ENERGY_TENS, 0)), Not(Byte(ENERGY_ONES, 0))))
survived = AnyOf((Not(Byte(GAME_MODE, PLAYING)), AllOf((_under_900, _some_energy))))  # a boss's death freezes the game: judged once it goes on


def labels(memory):
    return area_of(memory), *true_cell(memory), energy_of(memory), int(memory[GAME_MODE])
