"""Metroid-specific knowledge: getting into the game, and RAM addresses (Data Crystal / nmikstas disassembly)."""

from emulator import button_mask
from game import GameProfile

PLAYING = 3  # values of the main routine index $001E; picking up an item briefly switches to 9 (wait timer)
GAME_OVER = 4
GAME_MODE = 0x1E
AREA = 0x74  # low 4 bits name the area (0 Brinstar, 1 Norfair, 2 Kraid, 3 Tourian, 4 Ridley); Brinstar shows as $00 and $10
MAP_Y, MAP_X = 0x4F, 0x50
ROOM_Y, ROOM_X = 0x30D, 0x30E
ITEMS = 0x6878
ENERGY_TANKS = 0x6877
MAX_MISSILES = 0x687A
CURRENT_MISSILES = 0x6879
KRAID_STATUE, RIDLEY_STATUE = 0x687B, 0x687C


def at(address):
    """Index into Emulator.memory(), which holds cartridge RAM ($6000-) right after the 2 KB system RAM."""
    return address - 0x6000 + 0x800 if address >= 0x6000 else address


def start_game(emulator):
    """From power-on, presses START through the title screens and returns the save state once play begins."""
    emulator.run(frames=3000)
    for _ in range(4):
        emulator.run(button_mask("START"), frames=5)
        emulator.run(frames=120)
    for _ in range(600):
        if emulator.ram[GAME_MODE] == PLAYING:
            return emulator.save()
        emulator.run()
    raise RuntimeError(f"Game never reached play mode; $001E = {emulator.ram[GAME_MODE]}")


def area_of(memory):
    return int(memory[AREA]) & 0x0F


def energy_of(memory):
    """Current energy, 0-99: $0107 low nibble is tens, $0106 high nibble is ones."""
    return 10 * (int(memory[0x107]) & 0x0F) + (int(memory[0x106]) >> 4)


ENEMY_SLOTS, ENEMY_Y, ENEMY_TYPE, ENEMY_HP = 6, 0x400, 0x408, 0x40B  # enemy slot k's bytes are at these + 16 k
KRAID_TYPES = (0x0C, 0x0D)
KRAID_LOWEST_Y = 140  # a type-0C enemy at a fixed y=104 (x=140) with 16 HP is a fake Kraid in his room


KRAID_ROOM = (2, 29, 8)  # (area, map y, map x)


def in_kraid_room(memory):
    return (area_of(memory), int(memory[MAP_Y]), int(memory[MAP_X])) == KRAID_ROOM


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


def permanent_progress(memory):
    """What can't be lost: items held and bosses beaten."""
    return int(memory[at(ITEMS)]), int(memory[at(KRAID_STATUE)]) & 3, int(memory[at(RIDLEY_STATUE)]) & 3


def progress_key(memory):
    """How far along a save is, for reports and videos (higher is further): bosses beaten, items, energy tanks, missile
    capacity."""
    bosses = bool(memory[at(KRAID_STATUE)] & 3) + bool(memory[at(RIDLEY_STATUE)] & 3)
    return bosses, bin(int(memory[at(ITEMS)])).count("1"), int(memory[at(ENERGY_TANKS)]), int(memory[at(MAX_MISSILES)])


MAP_BLOCK = 32  # px per side of the blocks map_place splits a room into


def map_place(memory):
    """Metroid's own idea of where a save is and what it carries: (area, map y, map x, block x, block y, items, energy
    tanks, missile capacity / 5). For grading and analysis; the explorer's places are generic."""
    return (area_of(memory), int(memory[MAP_Y]), int(memory[MAP_X]), int(memory[ROOM_X]) // MAP_BLOCK,
            int(memory[ROOM_Y]) // MAP_BLOCK, int(memory[at(ITEMS)]), int(memory[at(ENERGY_TANKS)]),
            int(memory[at(MAX_MISSILES)]) // 5)


def game_over(ram):
    return ram[GAME_MODE] == GAME_OVER


def _walls():
    import bench  # bench's walls are Metroid's and import this module
    return bench.WALLS


PROFILE = GameProfile(
    rom="roms/metroid.nes",
    start_game=start_game,
    game_over=game_over,
    progress_key=progress_key,
    walls=_walls,
)
