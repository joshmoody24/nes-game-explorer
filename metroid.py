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


def kraid_dead(memory):
    return bool(memory[at(KRAID_STATUE)] & BOSS_DEAD)


def ridley_dead(memory):
    return bool(memory[at(RIDLEY_STATUE)] & BOSS_DEAD)


def progress_key(memory):
    """How far along a save is, for reports and videos (higher is further): bosses beaten, items, energy tanks, missile
    capacity."""
    bosses = kraid_dead(memory) + ridley_dead(memory)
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


def watch(memory):
    """Kraid's fight, for checks.kraid_race: his hit points and whether he is dead, in his room."""
    if not in_kraid_room(memory):
        return {}
    hp = kraid_hp(memory)
    return {"kraid dead": int(kraid_dead(memory))} | ({} if hp is None else {"kraid hp": hp})


def labels(memory):
    return area_of(memory), int(memory[MAP_Y]), int(memory[MAP_X]), energy_of(memory), int(memory[GAME_MODE])


def room(memory):
    """(area, map y, map x) in play, else None: the game's own map, for grading."""
    return labels(memory)[:3] if memory[GAME_MODE] == PLAYING else None


def ammo_companion(freeze, byte, permanent):
    """A pickup that gives room for 5 fills it: the ammo byte is raised to the same value as a gained byte of the same
    freeze (missiles: 4217 = 5 with capacity 4218 = 5). On gen13's acquisitions and a near-missile test run only 4217
    passes. Seen dropping alone kept 44 bytes (timers, screen bytes); with a gained byte in any freeze 4 (junk riding the
    Morph Ball's 18-byte freeze); a freeze-size cap failed when the missile freeze itself had 22 bytes; no change-rate cap
    kept 4217 without 24 junk bytes."""
    return any(permanent[int(x)] and w == freeze[byte] for x, w in freeze.items() if x != byte)

PROFILE = GameProfile(
    rom="roms/metroid.nes",
    start_game=start_game,
    game_over=game_over,
    watch=watch,
    labels=labels,
    # At 16, falls (17-20 px a step) counted as jumps and lost 16 px each, filing the start corridor at up to four heights (FINDINGS "Two tracking bugs")
    cut=32,
    settle_steps=3,  # Metroid's room loads
    idle_steps=30,  # a Metroid game over idled at once
    clock_frames=80_000,  # the play clock's low byte ($687D) ticks every 256 frames: this long, it wraps and the byte above it changes
    quiet_changes=24,  # Metroid's freezes vs play
    frozen_diff=4,  # Metroid's freezes
    frozen_steps=4,
    # An item's jingle freezes Metroid ~56 steps and ends by itself; a game over waits for START however long; other freezes
    # that raise bytes (a door's, a map's state) last 6-12 steps
    listen_every=8,
    listen_steps=128,
    long_freeze=32,
    repeat_probability=0.99,  # FINDINGS "Long holds" (Metroid's shafts and long jumps)
    repeat_spread=0.09,
    style_mutation=0.3,  # FINDINGS "Evolving button styles"
    long_try_share=0.1,  # pauses (an item jingle, a door) can outlast a normal try
    long_try_factor=4,
    player_axes={"across": (button_mask("RIGHT"), button_mask("LEFT")), "up and down": (button_mask("A"), 0)},  # A jumps: Metroid's up
    rare=0.01,  # Metroid's items, tanks, capacity
    one_way=0.9,
    spent_ratio=2,  # missiles and energy
    small=16,  # Metroid's energy and missile steps
    small_share=0.99,  # of gen6's 442 bytes passing the rest, 20 pass this
    min_rooms=2,  # 3 missed the Morph Ball in a run stalled before it, whose holders span 2 rooms
    ammo_companion=ammo_companion,
    # One entry isn't enough: the items byte 4216 sits 14 bytes before the log's pointer 4230, so a pickup that leaves it
    # at 14 + the pointer looks like an entry behind it (16 -> 18 would, were the High Jump Boots the second pickup).
    # Worst normal wait for input measured 272 steps (elevators, doors, boss deaths); the ending ignores it 1,504+ (demetroid probe 7cf9553)
    beaten_steps=1000,
    start_every=8,
    room_rare_rate=0.05,  # FINDINGS "Fight-aware records"
    room_warmup_steps=500,
    dominance=2,  # a boss that heals still counts
    progress_records=3,  # junk bytes stop sooner
    # Hand-picked resources (Josh, Dec 11: does a handcrafted favor-rich beat the plain sum?): missiles ($6879) most,
    # then energy tanks and the hundreds of energy ($0107) and max missiles ($687A).
    rich_weights={4217: 1.0, 263: 0.5, 4218: 0.5},
    rise_steps=3,
    choice_power=0.5,  # 0 and 1 were worse (FINDINGS "Search knob screen")
    measure_momentum=2,  # FINDINGS "--line-momentum P"
    novelty=1,
    productivity=1,  # FINDINGS "Death as a strategy"
    share_floor=0.05,  # FINDINGS "Learned pool shares"
    records_kept=2,
    learn_keep_frames_per_save=250,  # 50 let the list flip-flop on gen6 (FINDINGS "Speed late in a run")
    push_front=8,
    death_trap=3,
    press_short=3,
    press_long=6,
)
