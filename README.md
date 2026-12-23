# nes-game-explorer

Save-state exploration (Go-Explore style) for NES games, driven from raw RAM. A run picks a save, presses random buttons,
keeps the saves worth keeping, writes down what happened, and repeats.

**How far it gets.** A hand-assisted chain of explorations beat NES Metroid from power-on to the credits on Nov 26, with
no edited RAM. With no hand picks, one run from power-on killed Ridley and found every item (Dec 19-20), and a second run,
started from its saves, killed Kraid (Dec 21). Next are Tourian and the credits with no hand picks, and the same explorer
on other games. `MILESTONES.md` has the evidence.

## The five ideas and where they live

- **Save states:** `states.py` packs them, `routes.py` keeps the buttons that reached each, `archive.py` holds them all.
- **Places:** `places.py` has the words, `nes.py` works a place out from the scroll hardware.
- **One keep rule:** `keep.py` says which saves at a place stay. What counts as a supply or an item is learned from the run in
  `hoard.py` and checked in `supplies.py`.
- **One choice rule:** `choice.py` says which save to try next.
- **Tries:** `explorers.py` plays them in worker processes, one `emulator.py` each.

Around them:

- `go_explore.py` runs one chunk of exploring; `run.py` chains chunks into a full run (its docstring has the settings).
- `facts.py` is the append-only record of every run, `journal.py` writes it, and `replay.py` rebuilds an archive from it.
- `game.py` is what the explorer needs to know about one game. `metroid/`, `zelda/` and `smb/` supply it; generic code never
  imports a game directly.
- `grading.py` and `metroid/progress.py` say how far a run got. The search never sees them.
- `tools/lanes` runs long benches from power-on, run by run.
- `viewer/` is a web page over the facts: each run's tries on its map. Start it with `viewer/serve.sh` on the unit, then
  `ssh -N -L 8765:localhost:8765 unit` and open http://localhost:8765.

## Working on it

- `tools/capped 24G tools/dev python suite.py race "<branch> --flags" --changes aim|skill|keeping`: is a change better or worse over the hard spots of every game (`<game>/cases.py`)? Duels against main from stored starts, on the unit.
- `tools/capped 4G tools/dev python wall.py <facts> <run> --group '<who>' --goal '<where to>'`: before any race, what stops these saves? Two minutes on 4 cores of the unit: too few tries, lost buttons, the keep rule, strength, dying, or skill.
- `tools/capped 8G tools/dev python trial.py trials/<name>.toml --rehearse`: before any experiment, a small file (`trials/example.toml`; the fields are at the head of `trial.py`) and some 3 minutes that show whether the test can answer at all: the arms differ in the one thing named, the option acts, a stored win is kept and counted and look-alikes aren't, memory lasts, and enough forks would pass. It says READY or REFUSED (exit 1) and why. The stored yes and no states lie in `~/explorer/starts/<game>/known`, never here.
  Who and where are Python about a save's memory `m`: `--group 'kraid_dead(m) and energy(m) >= 200'`, `--goal 'within(m, BRINSTAR, range(14), range(32))'`, or a hard spot's own `case_at("ridley")(m)` and `case_passed("ridley")(m)`.
  A run made on a branch: add `--code <its checkout>`. A flag's keep rule or tries before racing it: `--options=--even-draw`. Read-only, on finished or paused runs.
- `ratchets.py`: numbers every change must leave alone or improve (false copies, lost buttons, CPU work), on a fixed short run of each game.
- `tools/test`: the quick tests, for while editing. `tools/test all`: all of them plus `refcheck.py`, before a push.
- `python3 write_budget.py unit joshm-thinkpad-1`: what today's jobs wrote to each machine's disk, what's left of its daily budget, how much memory the running jobs hold, and how full `~/explorer` is.
- `tools/capped 4G <command>`: every job runs in it. It starts none whose memory limit doesn't fit the machine beside the running ones'; `WAIT_FOR_MEMORY=1` waits in line instead.
- Everything goes in `~/explorer`, nothing loose in the home folder, `~/code` or `/tmp`: `runs/`, `starts/`, `work/<topic>/`, `worktrees/` (made by `tools/worktree <name>`), `scratch/`. Over its cap no job starts.
- Once a result is in `FINDINGS.md` its data goes. What nobody touched for 3 days in `scratch/` and `worktrees/` goes to `trash/` by itself, and is deleted a day later. A worktree that holds a run's files, or commits no branch has, stays.
- Never copy a live facts file by hand: a copy taken in mid-write looks fine and holds half a chunk. Use `VACUUM INTO` or sqlite's `.backup`.
- `tools/dev <command>`: runs anything in the flake's shell without `nix develop`'s wait.
- `IDEAS.md`: every live idea, where it stands, what comes next. `FINDINGS.md`: every experiment and what it showed, by date. `ACK.md`: ideas dropped or parked, waiting for Josh's OK.
- `agents/`: standing briefs for the review and audit agents.

The emulator core is QuickNES with `shim/quicknes.patch`, 1.4-5x faster: it skips the passes of a loop in which the game only
waits for an interrupt, and makes no sound. `checks/core_check.py` holds it to the stock core, byte for byte (except on
cartridges with their own sound chip, VRC6, VRC7, Namco 163 and FME-7, whose wave positions stop with the sound off). To check a
result on the stock core, run it with `tools/dev bash -c 'QUICKNES_CORE=$STOCK_QUICKNES_CORE ...'`: nothing else changes.

No ROM is included. Bring your own `roms/metroid.nes`; the Nix flake provides the emulator core (QuickNES).
