# nes-game-explorer

Save-state exploration (Go-Explore style) for NES games, driven from raw RAM. It has beaten NES Metroid from power-on to
the credits without edited RAM; the current work is removing the remaining hand-made and Metroid-specific pieces so the
same method can run on other games.

- `go_explore.py`, `explorers.py`: the explorer (archive of save states, random tries, keep rules).
- `choice.py`: which save to try next (one rule: attention weights, depth pushes, focus).
- `grading.py`: how far a run got by Metroid's own measures (rooms, the furthest save, a fork's ladder), read from the
  facts and kept saves, never by the search; `checks/kraid_race.py` grades Kraid fights from tries' `watch.jsonl`.
- `bench.py`: hard spots ("walls") from the winning route, each a start save and a success test.
- `FINDINGS.md`: a dated log of every experiment and what it showed.
- `viewer/`: a web page over the facts (`facts.py`): experiments and runs, newest first, and each run's tries replayed on its map. Start it with `viewer/serve.sh` on the unit, then `ssh -N -L 8765:localhost:8765 unit` and open http://localhost:8765.

No ROM is included. Bring your own `roms/metroid.nes`; the Nix flake provides the emulator core (QuickNES).
