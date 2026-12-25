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
| `news.py`, `news.rs` | what a step changed in memory, and which bytes hold a value no try of this worker saw before | which console, what the bytes mean, places |
| `explorers.py`, `skills.py`, `workers.py` | how one try is played, what pieces of buttons it may press as one, and the worker processes | the archive, the facts *(tested)* |
| `finds.py` | how a try's finds enter the archive | what stops a run |
| `hoard.py`, `supplies.py` | which bytes are items, supplies or junk | choice *(tested)* |
| `learned_skills.py` | which few buttons spend a supply, and which when | tries, choice, the facts |
| `archive.py` | holds the saves, and tells its watchers who came and went | what choice does with them |
| `stand.py` | what tells apart where saves stand: the room and the last other one their line was kept in | everything else |
| `steps.py` | what was ever done from where a try began: a room reached, something picked up; how many tries began there; and how long since a room was found | what they are worth |
| `facts.py`, `journal.py`, `replay.py` | what is written down, when, and the way back from it | why a save was kept or chosen |
| `states.py`, `column.py`, `routes.py`, `shared_places.py`, `packed.py`, `replay_cache.py`, `memory_use.py` | how to hold all this in little memory, and how much it takes | the search |
| `moment.py` | what a planner may do with a game: press, read memory, change it, ask where the player is | places' layout, saves, who asks |
| `weak.py` | with `--dream`, at a chunk's start: which byte set low lets a room's saves change something for good (a boss's health), asked in throwaway copies; saves there are then kept by how low it is | the facts, the emulator's memory map |
| `goals.py` | with `--goals`, a chunk's first turn: whether the crowd plays on, a lock is asked about or a way is walked, by whom, and what of it enters the run | the facts, the emulator's memory map |
| `asking.py` | the goals' other turn: what asking (`edges.py`) costs next, and that it goes on from the run's own rows | who walks |
| `roads.py` | what the saves that got to a room pressed, and from which places it leads there | who walks them, and why *(tested)* |
| `trips.py` | how a save is taken to a room in a small world of its own | the run's archive, the facts *(tested)* |
| `plan.py` | what the run knows now: the goals and the cheapest way to each, printed or walked | how a way is walked |
| `cards.py` | from answered questions, trips and the run's own crossings: what there is to do, what it needs and costs, and the cheapest way to a goal | the emulator, the archive, files *(tested)* |
| `console.py` | which console a game is for (its file's ending), and what a console's module must answer: `nes.py` and `pocket.py`, a made-up one that shows what isn't the NES's | the games |
| `emulator.py`, `controls.py`, `looks.py` | playing the console: its core, its buttons, its screen | places, saves |
| `translated/` | playing a ROM faster: its own code, turned into machine code | what a game is; whether it is there changes no state *(tested)* |
| `marks.py` | whether a save is past a hard spot: past its mark, and still there 3 s later *(tested)*; whether a restart put it there. A run's stops and announced wins ask it too | how it got there |
| `game.py` | what the explorer asks about a game; `metroid/`, `zelda/`, `smb/` answer | a game's facts (its default game is Metroid) |
| `go_explore.py` | the order of all this within one chunk; which saves go when the run is over its cap (`Cap`) | |

After each chunk `held.py` prints what the run still holds beside the most it ever held, loudly where it is nearly gone. Like `grading.py` it only reads.

Tools stand around the core: `run.py` and `served.py` chain chunks into a run, `run_progress.py` and `playthrough.py` show how far it got; `trial.py` (`trial_fork.py`, `links.py`, `verdict.py`) asks whether one
option is better; `suite.py` (`suite_fork.py`),
`lanes.py`, `wall.py` and `ratchets.py` measure; `dreams.py` asks in throwaway copies what would open a wall, and answers with a maybe; `edges.py` asks that of every room beside unknown ground, with nothing named; `refcheck.py` says whether play is unchanged; `pretend.py` and `pretend_worlds.py` try the real keep and choice rules in
made-up games; `starts.py` and `fork.py` make something to go on from, `known_starts.py` says by name (`<game>/starts.toml`) which a test can begin from, `played.py` whether an idea was played on its saves before; `pack_facts.py` packs older facts; `write_budget.py` guards a machine's disk and memory, `one_thread.py`
its cores; `asked.py` answers questions about saves in the words of a game's own files; `grading.py` and each game's `cases.py` say how far a save got; `viewer/` shows a run.
`tiny/` is a small game of our own, for the NES and for the made-up console, that the real explorer plays from power-on to its ending in `tests/test_tiny.py`: that the whole path runs, nothing more.
They read the core. The core doesn't import them *(tested)*, but for `edges.py`, which `asking.py` asks with, `served.py` and for `grading.py`, which says when to stop and which rooms had the
latest finds. No generic file imports a game's package *(tested)*.

**Why the console runs so fast.** An NES game is a list of small instructions, and an emulator normally looks each one up, does it, and looks up the next: the looking up costs more than the doing.
`python -m translated.build` does the looking up once. It plays the game for some seconds to see which instructions are used, writes those as C++ and compiles them into one file for that ROM, in `~/explorer/translated`.
When a game is opened, the core takes that file if there is one and jumps into it; whatever isn't in it the old way still plays, instruction by instruction. The states come out the same to the byte *(tested)*, only sooner.
The file's name is a sum over the ROM, the core and the translator, so an old file is never found again after a change: the old way plays, and a line in the log says so. `run.py` makes a missing file before it starts a chunk.
The file is made from a commercial ROM, so it stays on the machine and never goes into the repo.

## The goal explorer (`--goals`, off)

Without it, all play is the crowd's: saves drawn by `choice.py`, random buttons. With it, each chunk first takes a **turn**: the run waits, asks or walks. Then the crowd plays as always.

1. **What does she know?** `steps.py` counts, as saves are kept, which rooms were reached from which. `cards.py` makes **cards** of that and of earlier questions and trips: a road, a lock, or something picked up. A card says what it needs, uses up, gives and costs.
2. **Where to?** `plan.py` looks for the cheapest way of cards to a **goal**, a room a question led to and no save has stood in, backwards from the goal. It prints the plan; what nobody has done yet is called a bet. Of several goals `goals.py` takes the one whose whole turn costs least, for all ten who would go.
3. **Is it time?** Walking and asking each have a clock: the crowd's frames since the last of its kind. One is due when its clock shows what it would cost; of two that are due, the one that waited longer. If none is due, the turn does nothing.
4. **Asking** (`asking.py`, `edges.py`, `dreams.py`): throwaway copies of saves are lent things, to see what gets them out of a room beside unknown ground. Only the answer comes back, a maybe, never a state.
5. **Walking** (`goals.py`): the way is cut into **legs**. For each leg ten **trips** set out (`trips.py`), each with one save in a small world of its own, helped by the buttons that once led there (`roads.py`). Those that arrive join the archive, after
   their buttons, pressed again from the run's own save, have given the same memory. The next leg begins from there.
6. **What if it fails?** Every answer and every trip is written to the facts, so a road that failed costs more in the next plan.

Begin reading at `goals.take_turn`. How a price is made: `cards.tried`. Who is sent: `goals.who_goes`. What asking costs: `asking.price`. The plan of a stored run: `python plan.py <facts> <run>`. What is known to be wrong or missing: IDEAS.md, "Open on the goal explorer".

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
