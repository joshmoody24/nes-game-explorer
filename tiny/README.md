# The tiny game

A game of our own, small enough that a person beats it in about two minutes, so that tests can play whole runs of a real NES game that we may give away.

**What a pass shows:** the path runs. **What it doesn't show:** that Metroid gets beaten, or that a rule is any good. This game is tiny and we made it, so never tune the explorer on it.

`rooms.h` is the map, `pictures.s` the pictures, `world.c` the rules, `nes.h` with `start.s` the console's side, `winning_line.txt` a line of buttons that beats it. `build <file.nes>` makes the ROM with cc65, which the flake brings; no ROM is stored. The pieces: START at the title, energy and a game over, shots and their boxes, a door that takes shots, boots that cross water, a ledge that goes down only, a wall that grows back, two bosses with health, a last door that waits for both, an ending that ignores every button.

**The hungry game** (`-DHUNGRY=1`) is another one, for one question: does she fill up when she must? The last boss takes 30 shots, she can bring 13, and her
tanks hold 60. The room beside his hall has walkers that come for her: when she has stabbed all of them (A), one of the room's four boxes of shots or hearts
shows, every other time, and all is as before when she comes back. The way out is behind him. `hungry_line.txt` wins it, after ten visits to that room.
`tools/hungry <commit> <seed>...` plays it with a commit's program and with main's. Here, too: judge rules on it, don't fit them to it.

**The forgetful game** (`-DFORGETS=1`) is the first one, but for this: after a game over all is as when the game began, as in games without a password or a
battery. It asks: does she still know that boots are worth having, though she has seen them lost? `winning_line.txt` wins it too.

**The way through** (`-DTHROUGH=1`) is the first one, but for this: behind the first boss's room, a dead end otherwise, is another room. A dream asks how she gets
on from a new room to another.

**To find the piece that stops a run,** take pieces out or make them smaller: the `#ifndef`s at the head of `world.c` can be set from outside.

    tools/dev tiny/build roms/tiny.nes -DBOSSES=1 -DBOSS_HEALTH=1
    explorer play roms/tiny.nes /dev/shm/look.run --frames 20000000 --threads 4
