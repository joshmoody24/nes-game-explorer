# How the code is put together

True of the commit it sits in: whoever moves a decision changes this page with it.

## The explorer in seven sentences

1. A run keeps **save states**.
2. Every save stands at a **place**: where on the map (its rooms are one screen each), and how low a boss there is.
3. At a place a save stays unless a rival there makes it unnecessary, or the run holds more saves than its cap. One that has to go sleeps instead, if nobody there holds
   as much of all that counts.
4. The next save to play is drawn from those that stayed. Only a goal wakes a sleeper.
5. A **try** presses random buttons from it and offers what it finds.
6. What counts as an item, a supply or a boss is learned from play.
7. What the run knows is written into one file, and reading it again gives the same run. A state isn't in it: it follows from the buttons.
   A save that they no longer lead to goes, and the run plays on without it; if most go, it is another game or program, and the file is refused.

## Where each decision lives

All in `core/src/`. Each file's head says what it is for.

| file | what it decides | must not know |
|---|---|---|
| `play.rs` | how one try is played; whether she moved | which save is next, what stays |
| `listening.rs` | whether the game listens: a freeze and what was picked up in it, START, the end; whether a refill lasts | places, saves |
| `news.rs` | what a step changed in memory, and what no try saw before | what the bytes mean |
| `place.rs` | where the camera is, and what a place is called | who stays or is chosen |
| `game.rs` | how to get from power-on into play, once at a new run; the numbers every game's run goes by | which game |
| `player.rs` | which bytes hold the player's position, once at a new run | places, saves, what a button is called |
| `keep.rs`, `archive.rs` | who stays at a place, and which saves go when there are too many | how a try is played |
| `choice.rs` | which save is next; when who goes toward goals is found anew, on a copy while the others play on, and that a save made since joins them at once, in the crowd of those who hold the same as she of what counts, or if there is none, as the first of a new one, by the ways of who holds no more; that of the crowds that go for one end one whose nearest is twice as many tries away has half the turns, each turn to go on from the nearest one's room since that was found counting as a vain try; that who was tried since gives her turn only to others of her list; that who is drawn lets her turn pass the more often, the more of her last tries came to no other spot, moved no boss's health and kept no save (`Save::takes`; dreams ask it too of whom they stand a copy, and the archive when it gives up saves): nothing she presses may do anything there | how a try is played |
| `counts.rs`, `supplies.rs` | which bytes are items, which are supplies worth holding (only an item that never was one is learned at once: `world.rs`) | choice |
| `dreams.rs` | the one way of dreaming: copies of a room's saves hold everything any save holds, and of whatever happens as she plays on it is asked further. Which number wins something if what just happened to it goes on happening, up or down: a boss's health, how often a barrier was hit. What was won is gone on from like the start, so a room behind two barriers takes both gone. A name counts once it held when asked again on another save, until it surely holds too seldom. All that its wins leave is worth holding (`counts.rs`), but a byte that counts something doesn't tell who has won, unless there is no other | the run; only answers leave it, never a state |
| `lend.rs` | such a copy; which rooms nobody stood in it comes to, going on from where one left a new lasting mark, and the least with which those very buttons still come there: also what a moved-on number won before, if she doesn't come without | the run; only answers leave it, never a state |
| `goals.rs` | which such rooms are sure ends, by the dreams that took nothing but what counts today, what they take (what every such dream took, but for a kill the list of what counts has no line for: nobody can be seen to hold it), which rooms to ask next (by turns those of unsure ends, those of names in doubt, and any); who holds all it takes goes there, who lacks something where it is gained, or from next door as she is, and who lacks but some of an amount does either, and so does who holds enough if some dream took more; that filling up costs the way on from there too, as she is, so it is never cheaper than going on, and that nobody fills up where no way on is known; what counts: the items and kills that all dreams to some room took, and the amounts that any dream took to this end or to where an item for it is won; that all who hold the same of that are one crowd; what a passage cost dreams; the turns of a crowd are equal for every doubling of the way beyond its nearest | how a thing is lent |
| `front.rs` | who of a crowd stands in the room of its nearest: half of its turns, shared among the spots by what the way costs from each, one that was drawn since counting as tried in vain at once; on a spot more for who was rarely tried by now | how near a room is |
| `roads.rs` | how many tries one room lies from another, or from winning something, by what she holds of what counts (`goals.rs`): whoever held no more and came through shows that she can, whoever held no less and failed counts against her, but of who holds more than she of what is to be won nothing counts, for they have won it or are fuller; begun at what it cost dreams, whoever dreamt and whatever they took, or where none told of the passage, at what it cost everybody; that who had just come out of a room says nothing about the way there; that the first step costs who stands on a spot by what came of the tries from there too; that a try says how much it held, also none, of each thing that dreams took up to then, whatever the thing counts as that day, and that of what a try doesn't say only this is known: it was no less than none | why anybody wants to go there |
| `world.rs` | what a run knows. What it doesn't keep, nobody knows later | threads |
| `run.rs`, `pool.rs` | the order of all this, and the threads that do it | |
| `file.rs` | how a run's file is written and read, and which programs can go on with it | what the world is made of |
| `lines.rs`, `packed.rs` | what she pressed to each living save, and its state from that; how small a state is held in memory | why a save lives |
| `diary.rs` | what is told of every try and dream to people. The run never reads it | |
| `console.rs`, `translate.rs` | playing the console: its core, buttons, picture, sound; the ROM's code as machine code, which changes no state | places, saves |
| `dice.rs` | every draw that steers play, in whole numbers | what is drawn |
| `starts.rs` | the file of saves a run can begin from | where they come from |
| `show.rs`, `clip.rs` | what people see of a run; that a film of the save that beat the game goes on after it, and for how long. Nothing here steers play | |
| `compare.rs`, `verdict.rs` | which of two programs finds things sooner; when enough was seen to say so | how either plays |

**A run is told a ROM and nothing else.** A game over has no name in it: it is a wait that a button ends, and a way to a place nobody can name: that try keeps no more saves, but its end still tells what a game over undoes. `names/` holds people's
words for a game's memory, and only `show.rs` can read them: no fact about one game stands anywhere else.

**Tests** lie beside what they test, and in `core/tests/`: whole runs of `tiny/`, a small NES game of our own. A run cut off anywhere goes on as it was, one
thread and one seed play the same twice, a save's buttons lead to that save, and translated code comes to the same states as the console alone.
