# The tiny game

A game of our own, small enough that a person beats it in about two minutes, so that a test can let the real `go_explore.py` play a whole game from power-on to its ending.

**What a pass shows:** the path runs from start to end: supplies and items learned, chunks resumed, the ending seen, the winning buttons written down. **What it doesn't show:** that Metroid gets beaten, or that a rule is any good. This game is tiny and we made it, so never tune the explorer on it.

**On two consoles.** `--console pocket` plays it on a made-up machine that is nothing like an NES (`shim/pocket.h`): 64 bytes of memory, six buttons, a small picture, no scroll, no sprites to read. The rules and the rooms are the same source, and one line of buttons beats both. It is there to show what in the explorer is only true of the NES, and it plays faster.

`rooms.txt` is the map, `pictures.txt` the pictures, `world.c` the rules, `nes.h` with `start.s` and `pocket.h` each console's side, `winning_line.txt` a line of buttons that beats it. `build.py` makes the ROMs, with cc65 and the C compiler, which the flake brings; no ROM is stored. The pieces: START at the title, energy and a game over, shots and their boxes, a door that takes shots, boots that cross water, a ledge that goes down only, a wall that grows back, two bosses with health, a last door that waits for both, an ending that ignores every button.

**When its test fails,** find the piece: `KNOBS` in `build.py` takes pieces out or makes them smaller.

    tools/dev python -m tiny.play /dev/shm/look --knob BOSSES=1 BOSS_HEALTH=1 -- --goals

It says whether the run won and what the game itself holds after the winning buttons (`dead`: 1 for the first boss, 2 for the second). A win with a boss alive is a false win. Don't change the game until the explorer passes: what it trips over here is the finding.
