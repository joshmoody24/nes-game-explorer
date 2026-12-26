# The tiny game

A game of our own, small enough that a person beats it in about two minutes, so that tests can play whole runs of a real NES game that we may give away.

**What a pass shows:** the path runs. **What it doesn't show:** that Metroid gets beaten, or that a rule is any good. This game is tiny and we made it, so never tune the explorer on it.

`rooms.h` is the map, `pictures.s` the pictures, `world.c` the rules, `nes.h` with `start.s` the console's side, `winning_line.txt` a line of buttons that beats it. `build <file.nes>` makes the ROM with cc65, which the flake brings; no ROM is stored. The pieces: START at the title, energy and a game over, shots and their boxes, a door that takes shots, boots that cross water, a ledge that goes down only, a wall that grows back, two bosses with health, a last door that waits for both, an ending that ignores every button.

**To find the piece that stops a run,** take pieces out or make them smaller: the `#ifndef`s at the head of `world.c` can be set from outside.

    tools/dev tiny/build roms/tiny.nes -DBOSSES=1 -DBOSS_HEALTH=1
    explorer play games/tiny.toml /dev/shm/look.run --frames 20000000 --threads 4
