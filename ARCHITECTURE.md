# How the code is put together

True of the commit it sits in: whoever moves a decision changes this page with it. `tests/test_boundary.py` holds the lines marked *(tested)*.

## The explorer in seven sentences

1. A run keeps **save states**.
2. Every save stands at a **place**.
3. At a place a save stays unless a rival there makes it unnecessary, or the run holds more saves than its cap.
4. The next save to play is drawn from those that stayed.
5. A **try** presses random buttons from it and offers what it finds.
6. What counts as an item or a supply is learned from play.
7. What happened is written down as facts, and replaying them gives the same archive.

## Where each decision lives

| module | what it decides | must not know |
|---|---|---|
| `places.py`, `nes.py` | what a place is called, from position and memory | who is kept or chosen |
| `contingency.py` | which bytes hold the player's position, at a new run's start: buttons make a short list, a push picks from it | places, saves |
| `reckoning.py` | where the camera is in the world, and when that isn't sure | places, saves |
| `game_position.py` | the same from the bytes in which the game keeps it, for a run that is given them (`--game-position`) and for every new run of a game whose long runs by them held up (`own_position` in its profile: Zelda) | places, saves |
| `keep.py`, `history.py` | who stays at a place; what pruned saves still turn away | tries, the emulator, files *(tested)* |
| `choice.py` | which save is next | how a try is played *(tested)* |
| `listening.py` | whether the game listens to the buttons: a freeze and what was picked up in it, when START is due, the end; whether a rise of a supply lasts, and so what a save holds of a proven one | places, saves |
| `news.py`, `core/src/news.rs` | what a step changed in memory, and which bytes hold a value no try of this worker saw before | which console, what the bytes mean, places |
| `signs.py`, `core/src/sign.rs` | how a game's profile says that a game is over or a boss dead, as a table both languages ask | which game |
| `core/src/`: `run.rs` | the whole explorer in Rust, one process: rounds of tries by all threads, between them learning what is worth holding, and dreams. To work on it: `nix develop .#rust` | which game, what a record does |
| `core/src/`: `world.rs`, `log.rs` | all a run knows, folded from one append-only file: a live run and one that goes on take in each record by the same function; a save's id is its place in the file | threads, consoles |
| `core/src/starts.rs` | how saves and what their run had learnt go from one run to another, as one file | what a run makes of them |
| `core/src/`: `archive.rs`, `keep.rs`, `choice.rs`, `counts.rs`, `supplies.rs` | the same ideas as in Python, written anew: not held to it save for save | files, threads |
| `core/src/dreams.rs` | in throwaway copies, which byte of a room set low lets somebody change something for good (`ask`); what the run makes of it: bosses, a save's level, whom a full archive spares | the archive, what the bytes mean, threads |
| `core/src/`: `play.rs`, `listening.rs`, `place.rs`, `dice.rs`, `console.rs`, `pool.rs`, `tape.rs` | a try, the console (held to Python's by `checks/rust_check.py`), and the threads that each own one | the archive, the file |
| `explorers.py`, `skills.py`, `workers.py` | how one try is played, what pieces of buttons it may press as one, and the worker processes | the archive, the facts *(tested)* |
| `dice.py` | every draw that steers play: whole numbers, the same in Python and Rust | what is drawn |
| `habits.py` | how readily a line's tries press each button, how a save stores that, and the whole-number weights to draw by | tries, saves |
| `finds.py` | how a try's finds enter the archive | what stops a run |
| `hoard.py`, `supplies.py` | which bytes are items, supplies or junk | choice *(tested)* |
| `learned_skills.py` | which few buttons spend a supply, and which when | tries, choice, the facts |
| `archive.py` | holds the saves, and tells its watchers who came and went | what choice does with them |
| `steps.py` | what saves still had when they came into another room, and so what is that room's own (a door's hits left) | who asks |
| `facts.py`, `journal.py`, `replay.py` | what is written down, when, and the way back from it | why a save was kept or chosen |
| `states.py`, `column.py`, `routes.py`, `shared_places.py`, `packed.py`, `replay_cache.py`, `memory_use.py` | how to hold all this in little memory, and how much it takes | the search |
| `moment.py` | what a planner may do with a game: press, read memory, change it, ask where the player is | places' layout, saves, who asks |
| `dreams.py`, `edges.py` | what a goal needs, asked in throwaway copies of saves, and that of every room beside unknown ground with nothing named; the answer is a maybe | the facts, `go_explore.py` *(tested)* |
| `weak.py` | with `--dream`, at a chunk's start: which byte set low lets a room's saves change something for good, asked in throwaway copies | the facts, the emulator's memory map |
| `dreamt.py` | what the run makes of those dreams: its bosses (a room, the byte that is their health, what their death leaves), the places that also say how low that health is, the saves furthest along with them | how a dream is asked |
| `console.py` | which console a game is for (its file's ending), and what a console's module must answer: `nes.py` and `pocket.py`, a made-up one that shows what isn't the NES's | the games |
| `emulator.py`, `controls.py`, `looks.py` | playing the console: its core, its buttons, its screen | places, saves |
| `translated/` | playing a ROM faster: its own code, turned into machine code | what a game is; whether it is there changes no state *(tested)* |
| `marks.py` | whether a save is past a hard spot: past its mark, and still there 3 s later *(tested)*; whether a restart put it there. A run's stops and announced wins ask it too | how it got there |
| `game.py` | what the explorer asks about a game; `metroid/`, `zelda/`, `smb/` answer | a game's facts (its default game is Metroid) |
| `go_explore.py` | the order of all this within one chunk; which saves go when the run is over its cap (`Cap`) | |

After each chunk `held.py` prints what the run still holds beside the most it ever held, loudly where it is nearly gone. Like `grading.py` it only reads.

Tools stand around the core: `run.py` and `served.py` chain chunks into a run, `run_progress.py` and `playthrough.py` show how far it got; `trial.py` (`trial_fork.py`, `links.py`, `verdict.py`) asks whether one
option is better; `suite.py` (`suite_fork.py`),
`lanes.py` and `wall.py` measure; `stored_dreams.py` asks a stored run what `dreams.py` and `edges.py` ask inside one; `refcheck.py` says whether play is unchanged, plain and with dreams; `pretend.py` and `pretend_worlds.py` try the real keep and choice rules in
made-up games; `starts.py` and `fork.py` make something to go on from, `known_starts.py` says by name (`<game>/starts.toml`) which a test can begin from, `played.py` whether an idea was played on its saves before; `pack_facts.py` packs older facts; `write_budget.py` guards a machine's disk and memory, `one_thread.py`
its cores; `asked.py` answers questions about saves in the words of a game's own files; `grading.py` and each game's `cases.py` say how far a save got; `viewer/` shows a run.
`tiny/` is a small game of our own, for the NES and for the made-up console, that the real explorer plays from power-on to its ending in `tests/test_tiny.py`: that the whole path runs, nothing more.
They read the core. The core never reaches them, not through another file or from inside a function either *(tested)*, but for `served.py` and for `grading.py`, which says when to stop and which rooms had the
latest finds. No generic file imports a game's package *(tested)*.

**Why the console runs so fast.** An NES game is a list of small instructions, and an emulator normally looks each one up, does it, and looks up the next: the looking up costs more than the doing.
`python -m translated.build` does the looking up once. It plays the game for some seconds to see which instructions are used, writes those as C++ and compiles them into one file for that ROM, in `~/explorer/translated`.
When a game is opened, the core takes that file if there is one and jumps into it; whatever isn't in it the old way still plays, instruction by instruction. The states come out the same to the byte *(tested)*, only sooner.
The file's name is a sum over the ROM, the core and the translator, so an old file is never found again after a change: the old way plays, and a line in the log says so. `run.py` makes a missing file before it starts a chunk.
The file is made from a commercial ROM, so it stays on the machine and never goes into the repo.

## Words

- **save**: a game state plus the buttons that reached it from the start.
- **place**: where a save is, not what it holds: the small cell where saves compete.
- **room**: a 256 px square of the explorer's own map (`places.room_of`). In `grading.py`, `suite_fork.py`, `wall.py` and the games' folders "room" still means the **map
  cell**: the room as the game numbers it.
- **holdings**: what a save holds of every hoarded byte. The facts and older docstrings call this *supplies*.
- **item**: something picked up and kept; a save's **item set** is the items it holds. **supply**: what play spends and refills. **proven**: the judge
  (`supplies.Evidence`) is sure of a supply.
- **new**: the first save at its place with its item set: a new item makes the whole map new again.
- **sure**: the try knows where it is, so a find may be kept.
- **wall**: what stops a group of saves. **case**: a known hard spot. Its **mark** (`looks_past`) says who looks past it at one moment; a **pass** is a save
  that still stands there 3 s later, and is stored.
