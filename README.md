# nes-game-explorer

A program that plays NES games by itself, knowing nothing about them. It keeps save states: a run picks one, presses random buttons, keeps what is worth
keeping, writes down what happened, and repeats. It learns from the console's memory alone what an item or a supply is, and which numbers are worth moving on.

`MILESTONES.md` says how far it got and how that is known, `FINDINGS.md` what every experiment showed (`TRIED.md` is its index: did we try this, and what came out?), `ARCHITECTURE.md` how the code is put together.
What stands in them until Dec 26 was done by the Python this program replaced; git keeps that.

## Using it

No game is included: bring your own ROMs, into `roms/`. With Nix, `nix build` makes `result/bin/explorer`; `nix develop` gives a shell in which
`cargo build --release` in `core/` does. A ROM is all that a run is told. `names/` holds people's words for what a game's memory means: only `show`
reads them.

    explorer play roms/metroid.nes m.run --threads 8 --minutes 60     begins the run m.run, or goes on with it
    explorer show roms/metroid.nes m.run --names names/metroid.toml   how far it got, its goals and what is in the way of each, and the save with the shortest way there
    explorer clip roms/metroid.nes m.run 81234 --to kraid.mp4         a video with sound of the way to a save
    explorer bytes roms/metroid.nes m.run 268                         what some bytes held in every save it made, for a program to read (a big run: with --living)
    explorer diary m.run --room 12,40                                 every try that came to a room, what was dreamt there, and whenever it was a goal

A run is one file: what it knows, and the buttons to each living save, but no states, so `play` first plays all living saves again (a minute at most). It
is written every 800 million frames, some twenty minutes, and at the end. Stop it however you like: `play` goes on from what was written last. To fork a run,
copy its file. The diary beside it, `m.run.diary`, tells every try, save and dream, and the goals after each round; the run never reads it, so delete it if you like, and then only the
living saves can be shown and filmed.

When a run beats the game it says by which save, and films the whole way from switching on to the last words, into `m.run.mp4` beside it. The film is the proof:
its buttons are pressed on a console just switched on, into which no state is ever loaded, without translated code. They stand beside it in `m.run.buttons`, a byte
a frame, with a bit for A, B, SELECT, START, up, down, left and right, the lowest first; whoever doubts needs only the game and that file:
`explorer clip roms/metroid.nes m.run.buttons`. Without that file nobody knows the way in, and the film is no proof.

`tools/whole roms/metroid.nes one` does all that and nobody has to look after it: it plays the program this checkout has committed, in `~/explorer/games/one/`,
as a systemd service that starts it again after any death until the film is there or a day is over. What was promised (commit, dice, memory, end) is written there
before the first frame. The same command again goes on with it and gives it its day anew.

The first run of a game turns the ROM's own code into machine code, which takes a minute or two on each machine and plays it several times faster. What only
later rooms play joins it by itself while a run plays on. All that goes to `~/explorer/translated`, and never into this repo.

**Dreams.** Between rounds of play, rooms whose answer could be another by now (`to_ask`) are asked with throwaway copies of their saves whose memory is changed. Only what is learnt from them stays,
never a save. A dream is play in a world of its own: some copies hold everything any save holds, she plays on and saves as in real play, and whatever happens is asked further. She got on
to a new room, by way of another new one: from then on the dreams of that room are lent only part of it, by dice, and what those who got on held far oftener than luck has it is what that takes (`loans.rs`; `explorer show`
tells the counts). Of a supply half of these loans are of the top level that any save holds.
What every save in the room holds is never taken from her: it may be what the place is made of. Where dreams look for a goal (`goals.rs`: fronts) they are more
and longer. These longer ones share up to a quarter as many frames as were played lately (short askings come on top): first the fronts whose dreams are lent by dice, then the others share what is left; among either the second gets half as many as the first, the third a third. A number moved: does it win her something if that goes on happening (`dreams.rs`; so she learns to wear
a monster down)?

**Goals.** Up to half of the tries are for something: a room that dreams got on to and nobody stood in yet, or while none is known, a number moved on in the
newest room. What the dreams needed to get there
she goes and wins first, if she lacks it. The other tries are free play (`goals.rs`).

## Working on it

- `tools/test`: clippy and the tests that each landing passes, which play whole runs of `tiny/`, our own little game. `tools/test daily`: those that take
  minutes, once a day, and before a change to dreams, supplies, films or how a win is seen lands.
- `explorer verdict`: is a change better? It reads pairs of numbers, an old and a new game of the same dice in each, and says BETTER, WORSE, SAME or TOO CLOSE, by
  how much and how sure. Ask after every pair, stop once it is clear.
- `tools/hungry <commit> <seed>...`: does she fill up before a fight she can't win otherwise? A game of tiny's that asks only that, beside main (`tiny/README.md`).
- `tools/same-play <old> <new>`: is a change that shouldn't change play really none? One thread, one seed: run file and diary, byte for byte, and the speed of both.
- `tools/breaks`: makes small breaks in the lines you changed and lists those no test notices.
- `tools/dev <command>`: runs anything in the flake's shell without `nix develop`'s wait.
- `tools/dev $(tools/built) play ...`: the program of this checkout. Each source is built once on a machine and kept; `cargo build` in a job's own checkout costs
  40 s and 1 GB each time.
- `tools/capped 4G <command>`: every job on our machines runs in it. It keeps the budgets of memory and disk in `write_budget.py`.
- `tools/job`: the queue that says which job runs where and when (`job_queue.py`); `cloud` rents machines for it (`rented.py`, `machine.sh`, `guard.py`).
  This is the last Python. Its tests aren't in `tools/test`: `nix shell --inputs-from . nixpkgs#python3Packages.pytest -c pytest tests`.
- `tools/land <answer>`: tests a reviewed branch together with main and pushes it there.
- `tools/worktree <name>`: a checkout in `~/explorer/worktrees`, with the ROMs. Everything of ours goes in `~/explorer`.
- In a new clone, once: `for hook in pre-commit pre-push; do cp tools/no-conflict-markers "$(git rev-parse --git-common-dir)/hooks/$hook"; done`. Git then
  refuses a commit or push with merge conflict markers in it.
- `IDEAS.md`: every live idea. `ACK.md`: ideas dropped or parked, waiting for Josh's OK. `agents/`: standing briefs.

The console is QuickNES with two patches (`shim/`): it skips the passes of a loop in which the game only waits, and it can play translated code. It also mends what a save forgets of the sound chip's interrupt,
and tells how the larger part of a picture scrolled where a bar stands still.
