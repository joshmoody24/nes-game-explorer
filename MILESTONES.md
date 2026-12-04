# Milestones

The project's proven breakthroughs: ideas that measurably worked and changed what the explorer could do. Each has a
one-line claim, the evidence, and where the details are. Experiments that didn't work stay in FINDINGS.md only.

## Search

- **Hoard spendables** (Nov 25). Of two saves at a place, keep the one holding more missiles/energy. Missiles got
  carried to the first red door for the first time, and the Long Beam fell 176 s into the run. FINDINGS "hoarding
  carries missiles to the door".
- **Record places** (late Nov). A new record value of a rarely-changing byte in a room counts as a new place. It
  replaced every hand-made progress hint: Kraid beaten, Ridley beaten in 3 minutes, Mother Brain to the time bomb,
  from their rooms, with no byte named by hand. FINDINGS "Record places replace every hand-made progress hint".
- **Generic places from the scroll hardware** (late Nov). Dead reckoning on the PPU scroll plus controller-driven bytes,
  every grid size at once: the first generic places to out-explore hand-made ones on the wall benchmark (64 paired
  seeds: +0.25 walls/seed, 95% +0.02 to +0.47; +2.0 map cells/run), carried by the lava corridor and Ridley's door.
  Narrower than it sounds: worse on both shaft walls (first shaft 9 vs 13, Ridley exit 46 vs 60), helped by two learned
  inventory bytes from an unstable learner, its player byte was an arbitrary pick among ties, and its scroll convention
  a coin flip per seed (Dec 3; stale until rerun). From power-on
  it stalls at the first vertical shaft. FINDINGS "Generic places beat hand places".
- **Outheld saves get a tenth of the attention** (Dec 1). A save whose spot another save reached holding at least as
  much: +55-68% new map places (2 seeds x 40M frames). FINDINGS "Copies of the map".
- **Focused chunks** (Dec 1). Explore only the rooms with the latest finds, merge back: 1.4-3x the speed, 3-5x the
  saves in Kraid's room. FINDINGS "Attention ideas on the real archive".
- **Press START when the game idles** (Dec 2). Tries continue past game over (and pauses) instead of sitting on the
  screen: boss-killers could travel again. FINDINGS "Game over was a dead end".
- **Learned pool shares** (Dec 2). Attention pools get shares in proportion to their recent finds per try: 714 -> 841
  places, 9.4 -> 12.2 rooms (5 seeds). FINDINGS "Learned pool shares".
- **Reading the player's position right** (Dec 3). Generic places climb the first shaft as often as hand-made ones:
  5/8 vs 5/8 (10M frames), up from 0/4 that morning; but slower (median 7.7M vs 4.5M frames on passing seeds; at a
  5M cap 1/8 vs 4/8), on seeds 1-8 that were also used for tuning, and with the y convention defaulted, not measured
  (audit, Dec 3 late evening). Still to confirm on fresh seeds with frames-to-pass scoring. Two fixes, both generic: the scroll convention (does the
  player's position byte count on the screen or on the background?) is decided by which reading keeps a steady gap
  to the player's sprite, on saves where the readings disagree, instead of hit counts that flipped with the seed; and
  the player bytes are read from the start of play with near-ties broken by the same steadiness (it now finds the
  game's own 0x30E/0x30D with no hand input). Not yet from power-on: 14 rooms vs hand 16 at 20M frames (3 seeds).
  Commits f34b238, 98513f6; FINDINGS "Which axis", "With conventions fixed".

## Game progress (no hand steps)

- **Ridley beaten** by the full run (Dec 1), at 482 rooms with 7 items.
- **Kraid beaten** by the full run (Dec 2).

## Engineering

- **Saves in an append-only file** (Dec 2). At 1M saves: checkpoint 10.2 -> 1.1 GB, memory after resume 14 -> 4.8 GB,
  same speed. FINDINGS "saved states in one append-only file".
- **Profiling fixes** (Dec 1-2). The choice draw rebuilt a 1M-entry sum every pick (~5 ms), the route tree doubled every
  chunk (16 GB of a 9 GB checkpoint), checkpoints recompressed compressed states: the unit's resume went from 56 s /
  7.8 GB to 26 s / 4.1 GB. FINDINGS "Memory and speed bugs found by profiling".
