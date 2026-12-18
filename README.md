# nes-game-explorer

Save-state exploration (Go-Explore style) for NES games, driven from raw RAM. A hand-assisted chain of
explorations beat NES Metroid from power-on to the credits on Nov 26 with no edited RAM. The generic explorer, with
no hand picks, has gone from power-on through the red door and the Long Beam to Kraid's room, and has not yet killed
a boss in a full unattended run; the current work is the Kraid fight and removing the remaining hand-made and
Metroid-specific pieces so the same method can run on other games.

- `go_explore.py`, `explorers.py`: the explorer (archive of save states, random tries, keep rules).
- `choice.py`: which save to try next (one rule: attention weights).
- `game.py`: what the explorer needs from one game (a GameProfile); generic code never imports a game directly.
- `grading.py`: how far a run got by the game's own measures (rooms, the furthest save, a fork's ladder), read from the
  facts and kept saves, never by the search; `checks/kraid_race.py` grades Kraid fights from tries' `watch.jsonl`.
- `metroid/`: everything Metroid: its profile (`__init__.py`), RAM (`memory.py`), grading measures (`grading.py`), and
  hard spots ("walls") from the winning route, each a start save and a success test (`bench.py`).
- `tools/test`: the quick tests on parallel workers, for while editing; `tools/test all` adds the tests that play real chunks and `refcheck.py`, for before a push (`tools/dev <command>` runs anything in the flake's shell without `nix develop`'s wait).
- `FINDINGS.md`: a dated log of every experiment and what it showed.
- `viewer/`: a web page over the facts (`facts.py`): experiments and runs, newest first, and each run's tries replayed on its map. Start it with `viewer/serve.sh` on the unit, then `ssh -N -L 8765:localhost:8765 unit` and open http://localhost:8765.

No ROM is included. Bring your own `roms/metroid.nes`; the Nix flake provides the emulator core (QuickNES).
