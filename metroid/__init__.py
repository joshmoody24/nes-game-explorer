"""Metroid: getting into the game and its GameProfile. Generic code reaches Metroid only through PROFILE (game.load)."""
from emulator import button_mask
from game import GameProfile
from metroid.bench import WALLS
from metroid.grading import progress, watch
from metroid.memory import GAME_MODE, GAME_OVER, PLAYING, game_over, labels
import nes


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
    playing_mode=PLAYING,
    game_over_mode=GAME_OVER,
    progress=progress,
    walls=WALLS,
    place=nes.place,
    holds=nes.holds,
    kind=nes.kind,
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
    rise_steps=3,
    choice_power=0.5,  # 0 and 1 were worse (FINDINGS "Search knob screen")
    measure_momentum=2,  # FINDINGS "--line-momentum P"
    novelty=1,
    records_kept=2,
    learn_keep_frames_per_save=250,  # 50 let the list flip-flop on gen6 (FINDINGS "Speed late in a run")
    press_short=3,
    press_long=6,
)
