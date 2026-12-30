# How the code is put together

True of the commit it sits in: whoever moves a decision changes this page with it.

## The explorer in seven sentences

1. A run keeps **save states**.
2. Every save stands at a **place**: where on the map (its rooms are one screen each), and how far a number is moved on that wins something there.
3. At a place a save stays until another there makes it unnecessary: one with as much of all that surely counts, and more of it or a way no longer. Past the run's
   cap every place gives up saves in turn: first whom another in the room covers, the foremost too; then the oldest, the foremost last.
4. Of each place one save is the foremost, and the next to play is drawn from those. All the others wait there until a goal sends them.
5. A **try** presses random buttons from it and offers what it finds.
6. An item is what rose for good, by a step of play or by moving a number on to its end: a pickup, a door opened, or junk. That, and what counts as a supply or as worth moving on, is learned from play.
7. What the run knows is written into one file, and reading it again gives the same run. A state isn't in it: it follows from the buttons.
   A save that they no longer lead to goes, and the run plays on without it; if most go, it is another game or program, and the file is refused.

## Where each decision lives

All in `core/src/`. Each file's head says what it is for.

| file | what it decides | must not know |
|---|---|---|
| `play.rs` | how one try is played | which save is next, what stays |
| `listening.rs` | whether the game listens: a freeze, START, the end; whether a refill lasts | places, saves |
| `place.rs` | where the camera is, and what a place is called | who stays or is chosen |
| `game.rs` | how to get from power-on into play, once at a new run; the numbers every game's run goes by | which game |
| `player.rs` | which bytes hold the player's position, once at a new run | places, saves, what a button is called |
| `keep.rs`, `archive.rs` | who stays at a place, which one of them plays the ordinary turns (the others go when a goal sends them), and which saves go when there are too many | how a try is played |
| `choice.rs` | which save is next; that who goes toward goals is found anew each round, by what it learnt up to then, on a copy while the others play on by the last answer, and heard at once; that a save made since is placed among them at once, and that an end somebody reached keeps its turns until then; that every end has as many turns as any other | how a try is played |
| `counts.rs`, `supplies.rs` | which bytes are items, which are supplies worth holding: none that dreams moved on to a win, unless it is proven | choice |
| `dreams.rs` | the one way of dreaming: copies of a room's saves hold everything any save holds, and of whatever happens as she plays on it is asked further. Which number wins something if what just happened to it goes on happening, up or down (a monster's health falls, the hits on a barrier rise): it counts in that room only. What was won is gone on from like the start, so a room behind two barriers takes both gone. Each win notes where the number then stood. A name counts while it held more often, asked again on other saves, than luck explains. Which rooms a round asks: by turns the least dreamt in of those from where an end was dreamt that is not sure yet, the least dreamt in of all, and the one that has waited longest, a room also more than once, until they are expected to play what play has paid for. All that its wins leave is worth holding (`counts.rs`), but a byte that counts something doesn't tell who has won, unless there is no other | the run; only answers leave it, never a state |
| `lend.rs` | such a copy; which rooms nobody stood in it comes to, going on from where one left a new lasting mark, and the least with which those very buttons still come there: also what a moved-on number won before, if she doesn't come without | the run; only answers leave it, never a state |
| `goals.rs` | which such rooms are sure ends, what they take (what every dream there took, but for what the list of what counts has no line for: nobody can be seen to hold it), and from where dreams came to one that is not sure yet; who holds all it takes goes there, who lacks an item where it is won, or from next door as she is, and who lacks none but holds less of an amount than any dream took does either; that nobody goes to win something who has nothing more than one who has a way and is no further off: of what counts and of what the fights use up, by doublings, and of the steps made in them; that to win a thing or some of an amount costs the way there, the tries for each unit that she herself still lacks, and the way on from there as who then holds it, and that nobody fills up where no way on is known; what counts: the items that all dreams to some room took, and the amounts that any dream took to this end or to where an item for it is won; that a fight next door is won step by step, each like a unit of an amount, and costs from every room all the steps still to go; that who can't last to its last step first wins the supply that gives out; that an amount nobody holds is priced as for who holds the most of it; that all who hold the same of that are one team; what a passage cost dreams | how a thing is lent |
| `fights.rs` | which number has to be moved on next door to an end, up or down, before dreams get through: those of which most of its dreams took a thing it leaves; where it ends, as dreams saw it; how many steps of it a save still has before her (what the byte says in that room; elsewhere the most that lines often come into its room with); that who is read at its end and won nothing made none; what a step took of each supply in play, less what came back; which supply gives out before the last step, and how much would do, but for one without which steps are made about as often | what a room or a monster is; how dear a step is (`roads.rs`) |
| `turns.rs` | who of those who go toward one end is next: whoever is twice as near goes twice as often, but for what costs all of them the same, as far as dreams priced it. First the team, all who have the same to go with, by its nearest; then the room; half of a team's turns are its nearest's. On a spot more for who was rarely tried by now. A save made since is placed as all were at the round, by what was known then; the ways for who has what nobody had are found meanwhile | how near a room is |
| `roads.rs` | how many tries one room lies from another, or from winning something, by what she holds of what counts (`goals.rs`): whoever held no more and came through shows that she can, whoever held no less and failed counts against her, but of who holds more than she of what is to be won, and as much as is wanted, nothing counts, for they have won it; that of an amount each unit won is one, and of a fight each step, under the name of its number; that of such a step only tries tell in which it would have been noted, and that whoever won made all she had to go; that all units still to be won count from every room alike; begun at what it cost dreams, whoever dreamt and whatever they took, or where none told of the passage, at what it cost everybody; that who had just come out of a room says nothing about the way there; that a try says how much it held, also none, of each thing that dreams took up to then, whatever the thing counts as that day, and that of what a try doesn't say only this is known: it was no less than none | why anybody wants to go there |
| `world.rs` | what a run knows. What it doesn't keep, nobody knows later | threads |
| `run.rs`, `pool.rs` | the order of all this, and the threads that do it | |
| `file.rs` | how a run's file is written and read, and which programs can go on with it | what the world is made of |
| `lines.rs`, `packed.rs` | what she pressed to each living save, and its state from that; how small a state is held in memory | why a save lives |
| `shared.rs` | that equal lists are in memory once: what saves hold, and the things that holdings tell of | what they are lists of |
| `diary.rs` | what is told of every try and dream to people. The run never reads it | |
| `console.rs`, `translate.rs` | playing the console: its core, buttons, picture, sound; the ROM's code as machine code, which changes no state: of what was ever seen played on this machine, and made anew beside a run once playing the rest cost as much as that does | places, saves |
| `dice.rs` | every draw that steers play, in whole numbers | what is drawn |
| `starts.rs` | the file of saves a run can begin from | where they come from |
| `show.rs`, `clip.rs` | what people see of a run; that a film of the save that beat the game goes on after it, and for how long. Nothing here steers play | |
| `verdict.rs` | when enough was seen to say which of two sides is better | what was measured |

**A run is told a ROM and nothing else.** A game over has no name in it: it is a wait that a button ends, and a way to a place nobody can name: that try keeps no more saves, but its end still tells what a game over undoes. `names/` holds people's
words for a game's memory, and only `show.rs` can read them: no fact about one game stands anywhere else.

**Tests** lie beside what they test, and in `core/tests/`: whole runs of `tiny/`, a small NES game of our own. A run cut off anywhere goes on as it was, one
thread and one seed play the same twice, a save's buttons lead to that save, and translated code comes to the same states as the console alone.
