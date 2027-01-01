# How the code is put together

How a change is judged before it lands: [REVIEW.md](REVIEW.md); how the whole program is, now and then: [COMPLEXITY.md](COMPLEXITY.md).

True of the commit it sits in: whoever moves a decision changes this page with it.

## The explorer in seven sentences

1. A run keeps **save states**.
2. Every save stands at a **place**: where on the map (its rooms are one screen each), and how far a number is moved on that wins something there.
3. At a place a save stays until another there makes it unnecessary: one with as much of all that surely counts, and more of it or a way no longer. Once the memory
   is full every place gives up saves in turn: first whom another in the room covers, the foremost too; then the oldest, then the foremost;
   last of all whom nobody in any room covers.
4. Of each place one save is the foremost, and the next to play is drawn from those. All the others wait there until a goal sends them.
5. A **try** presses random buttons from it, or lets her **hands** choose them, if it is for no goal or on its way to another room, or draws from the presses that lately moved a number of the room on, unless it is to fill up; of these, each that there is gets as many tries. It offers what it finds. For a goal hands go to the next room on her way as somebody went there before, else to one random point near her after the other. Only tries at random teach: how she moves, and what moves a number on.
6. An item is what rose for good, by a step of play or by moving a number on to its end: a pickup, a door opened, or junk. That, and what counts as a supply or as worth moving on, is learned from play.
7. What the run knows is written into one file, and reading it again gives the same run. A state isn't in it: it follows from the buttons.
   A save that they no longer lead to goes, and the run plays on without it; if most go, it is another game or program, and the file is refused.

## Where each decision lives

All in `core/src/`. One line a file: its head says what it is for, and its functions how.

| file | what it decides | must not know |
|---|---|---|
| `play.rs` | how one try is played | which save is next, what stays |
| `hands.rs` | what to press to come to a point near her, learned from tries | rooms, places, goals, whose turn it is |
| `listening.rs` | whether the game listens, ended, waits for START; whether a refill lasts | how rooms are told apart (it only remembers in which ones a wait ends), saves |
| `place.rs` | where the camera is, and what a place is called | who stays or is chosen |
| `game.rs` | how a new run gets into play; the numbers every game's run goes by | which game |
| `drift.rs` | which games are refused at a new run, as they play on from a save in another way | how the run plays |
| `player.rs` | which bytes hold the player's position, once at a new run | places, saves, what a button is called |
| `keep.rs`, `archive.rs` | who stays at a place, who is its foremost, who goes when there are too many | how a try is played |
| `choice.rs` | which save is next, that every other free turn goes by room, newer ones more often, who joins those going to an end between rounds, that every end has as many turns as any other, and how many of them go by plans and fill up | how a try is played |
| `counts.rs`, `supplies.rs` | which bytes are items; which are supplies, by trying it; which say only where she is | choice |
| `dreams.rs` | which numbers win something when they go on as they went; which rooms are dreamt in: all ever more seldom, the dead ends (`roads.rs`: beside) whenever there is more to lend, and the last end reached and the last room anybody first came to (`goals.rs`: fronts) while no goal is known | the run; only answers leave it, never a state |
| `lend.rs` | which new rooms lent things lead to, and the fewest that are enough; since when there was how much to lend | the run; only answers leave it, never a state |
| `goals.rs` | what an end is: the step into a new room that somebody could make, or while none is known one that moves a number on in the last end reached; what each way there takes, by the dreams that came that way | how a thing is lent and played on with (`lend.rs` says what came of it); who goes there (`turns.rs`) |
| `fights.rs` | which number is to be moved on, step by step, which presses lately did, and what a step uses up | what a room or a monster is; how dear a step is (`roads.rs`) |
| `turns.rs` | who goes toward an end and with what, and who of them is next by the prices: the nearest, by turns of those who hold much and little | how a price is reckoned (`goals.rs`, `roads.rs`) |
| `plans.rs` | who is sent to an end by what one dream took to come there: the nearest who holds as much of it as is insisted on | how dear a way is (`roads.rs`), and how many turns go by it (`choice.rs`) |
| `progress.rs` | how far she is with each goal, as people are told: the diary, the log and `show` | who goes, and what steers play |
| `walk.rs` | where a try to fill up for fights starts, and when it goes back or begins anew | which turns fill up (`choice.rs`) |
| `roads.rs` | how many tries a room or a win lies away, by what she holds; which rooms lie beside each other | why anybody wants to go there |
| `world.rs` | what a run knows. What it doesn't keep, nobody knows later | threads |
| `run.rs`, `pool.rs` | the order of all this, and the threads that do it | |
| `memory.rs` | whether the program took all the memory it may: then some saves go | what a save is |
| `file.rs` | how a run's file is written and read, and which programs can go on with it | what the world is made of |
| `lines.rs`, `packed.rs` | what she pressed to each living save, and its state from that; how small a state is held | why a save lives |
| `shared.rs` | that equal lists are in memory once | what they are lists of |
| `diary.rs` | what is told of every try, dream and goal to people. The run never reads it | |
| `console.rs`, `translate.rs` | playing the console; the ROM's code as machine code, which changes no state | places, saves |
| `dice.rs` | every draw that steers play, in whole numbers | what is drawn |
| `show.rs`, `clip.rs` | what people see of a run. Nothing here steers play | |
| `verdict.rs` | when enough was seen to say which of two sides is better | what was measured |

**A run is told a ROM and nothing else.** A game over has no name in it: it is a wait that a button ends, and a way to a place nobody can name: that try keeps no more saves, but its end still tells what a game over undoes. `names/` holds people's
words for a game's memory, and only `show.rs` can read them: no fact about one game stands anywhere else,
but for limits in `game.rs` that were set by looking at Metroid (how long it stands still, how long its ending is) and hold for every game.

**Tests** lie beside what they test, and in `core/tests/`: whole runs of `tiny/`, a small NES game of our own. What takes minutes
(dreams of a boss and of doors, films, a win from switching on) is in `core/tests/daily/`, and only `tools/test daily` plays it. A run cut off anywhere goes on as it was, one
thread and one seed play the same twice, a save's buttons lead to that save, and translated code comes to the same states as the console alone.
