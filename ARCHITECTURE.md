# How the code is put together

True of the commit it sits in: whoever moves a decision changes this page with it. `tests/test_boundary.py` holds the lines marked *(tested)*.

## The explorer in seven sentences

1. A run keeps **save states**.
2. Every save stands at a **place**.
3. At a place a save stays unless a rival there makes it unnecessary.
4. The next save to play is drawn from those that stayed.
5. A **try** presses random buttons from it and offers what it finds.
6. What counts as an item or a supply is learned from play.
7. What happened is written down as facts, and replaying them gives the same archive.

## Where each decision lives

| module | what it decides | must not know |
|---|---|---|
| `places.py`, `nes.py` | what a place is called, from position and memory | who is kept or chosen |
| `reckoning.py` | where the camera is in the world, and when that isn't sure | places, saves |
| `keep.py`, `history.py` | who stays at a place; what pruned saves still turn away | tries, the emulator, files *(tested)* |
| `choice.py` | which save is next | how a try is played *(tested)* |
| `explorers.py`, `workers.py` | how one try is played, and the worker processes | the archive, the facts *(tested)* |
| `finds.py` | how a try's finds enter the archive | what stops a run |
| `hoard.py`, `supplies.py` | which bytes are items, supplies or junk | choice *(tested)* |
| `archive.py` | holds the saves, and tells its watchers who came and went | what choice does with them |
| `facts.py`, `journal.py`, `replay.py` | what is written down, when, and the way back from it | why a save was kept or chosen |
| `states.py`, `column.py`, `routes.py`, `shared_places.py`, `packed.py` | how to hold all this in little memory | the search |
| `game.py` | what the explorer asks about a game; `metroid/`, `zelda/`, `smb/` answer | the games by name *(tested)* |
| `go_explore.py` | the order of all this within one chunk | |

Tools stand around the core: `run.py` and `served.py` chain chunks into a run; `suite.py`, `lanes.py`, `wall.py` and `ratchets.py` measure;
`starts.py` and `fork.py` make something to go on from; `grading.py` and each game's `cases.py` say how far a save got; `viewer/` shows a run.
They read the core. The core doesn't import them *(tested)*, but for `grading.py` (when to stop) and `served.py`.

## Words

- **place**: the small cell where saves compete. **room**: a 256 px square of the explorer's own map (`places.room_of`). **map cell**: the room as the
  game numbers it, for graders only.
- **item set**: the items a save holds. **supply**: what play spends and refills. **proven**: the judge (`supplies.Evidence`) is sure of a supply.
- **strong**, always in one proven supply: a save is at least as strong as another in X if it holds all its items and as much of X.
- **new**: the first save at its place with its item set. **sure**: the try knows where it is, so a find may be kept.
- **wall**: what stops a group of saves. **case**: a known hard spot, with its test for having passed it.
