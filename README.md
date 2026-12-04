# nes-game-explorer

Save-state exploration (Go-Explore style) for NES games, driven from raw RAM. It has beaten NES Metroid from power-on to
the credits without edited RAM; the current work is removing the remaining hand-made and Metroid-specific pieces so the
same method can run on other games.

- `go_explore.py`, `explorers.py`: the explorer (archive of save states, random tries, keep rules).
- `bench.py`: hard spots ("walls") from the winning route, each a start save and a success test; `compare.py` races configurations on them.
- `autochain.py`: chains short explorations without a human picking where to restart.
- `FINDINGS.md`: a dated log of every experiment and what it showed.
- `facts.py`: a run's facts as one SQLite file (saves, tries, retirements, labels, states). `viewer/`: a web page that replays a run's tries over its map (`python -m viewer.extract <run>` for an older run, then `viewer/serve.sh` on the unit and `ssh -N -L 8765:localhost:8765 unit`; open http://localhost:8765).

No ROM is included. Bring your own `roms/metroid.nes`; the Nix flake provides the emulator core (QuickNES).
