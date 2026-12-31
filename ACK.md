# Waiting for Josh's acknowledgement

Live ideas are in IDEAS.md.

Every idea dropped, parked, or pivoted away from goes here the moment it happens, with why. Claude may change direction
without asking, but each entry stays here, and is shown to Josh again, until he acknowledges it. Acknowledged entries
move to the bottom with the date.

## Refactors to acknowledge

Each moved code without changing how a run plays or what it keeps. Josh needn't approve them beforehand; they stay here until he has seen them.

- **Dec 29: goals are no switch any more, and `show` doesn't say when a thing was first held.** Both from your list A ("changes nothing in play").
  - *No longer possible:* a run without goals, `play --goals`, and "bombs at frame ..." in `show`. The diary still tells when each try and save was made.
  - *Files:* those from before need our converter (trim/s/convert.py, in the work folder); a run begun without goals goes on only with the program that began it.
- **Dec 29: the hand-picked numbers stand in the program (game.rs) and no longer in each run's file.** You asked for one place on Dec 26. The file keeps the two bytes that say where she is. 70 lines of program less.
  - *No longer possible:* two runs with other numbers side by side in one program. When we change such a number, an old run goes on by the new one; only if the list of presses or the size of a place changes is its file refused.
- **Dec 26: the known pictures that placed her are gone, and a room is one screen.** All 230 first mistakes of R2's map were theirs. FINDINGS "The map went wrong by the known pictures alone".
  - *Lost with them:* after a game over nobody says where she is until the try ends, so nothing is kept from there. It cost no saves in Metroid.
  - *New:* such a try's last memory goes to the count of what rises and falls, and nowhere else. Without it junk was named as items.
  - *Still wrong:* Mario's map. The game's own position bytes are to mend that (branch true-map).
  - *Old runs don't go on* (format 10).
- **Dec 26: a run is told a ROM and nothing else (your "get rid of those Metroid specific things").** `explorer play roms/x.nes x.run`; the game files are gone. FINDINGS "Told nothing".
  - *No longer told:* how a game over looks, her energy, the bosses' bits, the START presses through the title, which buttons go across, up and down. She presses whatever changes most until several switches each show on the picture, and finds herself by pushing bytes and watching her sprites follow. No button has a name in either.
  - *Its limit:* a menu whose cursor moves several ways (a name screen) passes for play, and she never leaves it: on a small ROM with such a screen all 484 saves stood on it. A title with a plain cursor is fine. Left to the branch any-controller, with that ROM as its test.
  - *A game over has no name any more* (you: it is a valid way): the room it puts her in counts as come to.
  - *Gone with nothing in its place:* a place by the bytes in which a game keeps its position. Only Zelda's file named such bytes, and there they held 1.4 times the ground of today's reckoning. The last commit with it is `578ba13e`.
  - *Names for people* are in `names/metroid.toml`, which only `explorer show --names` and `explorer race --names` can read. "Kraid killed at frame" now counts saves that were kept, not tries.
  - *Old runs don't go on* (format 2).
- **Dec 26: the Python is gone, the Rust program plays alone (your "fully migrating over to rust, no more python").** The last commit with Python is tagged `python-final`; a checkout of it still plays, reads and grades every old run. Beside it: `python-few-goals`, `python-count-up`, `python-learned-moves`.
  - *Gone with nothing in its place:* the page that shows a run (the viewer; `explorer show` and `clip` remain), Metroid's rooms by name, the wall looks, the made-up worlds and second console, learned moves (`--learn-skills`), goals (`--goals`), the list of named starts and which were fresh.
  - *Replaced:* the suite and trials by `explorer race`; forking a run by copying its file.
  - *Old runs don't go on in this program yet.* A new run can begin from an old one's live saves. Branch `rust-from-w1` is to bring along what W1 had learned; it lands when it has met its marks.
  - *New in how she plays, not in the Python:* a boss's name can fall (FINDINGS, "False boss names"), dreams cost at most half as many frames as play.
  - *Still Python:* `tools/capped`, `write_budget.py` and the job queue's own branch.
- **Dec 26: runs from before Dec 24 no longer open with today's code (your yes).** They stop at once with one line that names the last commit that opens them: `e0ca1d73`. Without the readers for old forms there is less to write again in Rust.
  - *Gone:* two old ways of deciding which saves to keep, the old way of finding the player, old option names. Runs play and keep the same (refA, refB, refC).
  - *Still opens:* W1 and W2, and all 30 named starts on the unit. The starts were written anew; the old files lie beside them in `~/explorer/starts/before-dec26`, to be deleted once you are content.
  - *One start isn't quite what it was:* `f1-204M`. Main could no longer open it even before this, so its crowd's counts were played back from F1's own records. The saves in it are the same, but tests from it may go otherwise than earlier ones.
  - *Lost:* no new start can be cut from the old long runs (OR3, F1, F4, P1, N1 and the like) but with `e0ca1d73`. `wall.py --code` no longer works with checkouts from before today.
- **Dec 25: dreaming the bosses weak is on main, switched off (`--dream`).** It is the form that, told nothing, dreamt and killed both of Metroid's bosses in one run from power-on (one seed, W2; FINDINGS "Both bosses dreamt and then killed").
  - *What it does:* before a chunk the run takes throwaway copies of saves in rooms it has played in a lot, sets bytes low and presses random buttons. If something then changes for good that never changed before, that byte is probably a boss's health. From then on the run keeps saves in that room by how low the byte is, so whoever hurt the boss isn't thrown out.
  - *Off by default:* without it runs play and keep the same (refA, refB). Start reading: `weak.py` (how it asks), `dreamt.py` (what the run makes of the answer).
  - *What it costs when on:* dreams take up to half as many frames as play, on top of it. Earlier runs held about 2.4 times the live saves and peaked at 5 GB where plain ones took 2.5.
  - *refC, a new fixed run:* our little game with dreams, 8M frames, always the same result. It joins refA and refB in every check, and it is what the Rust program will have to match. In it only the second boss is named, so rules for two bosses hang on the unit tests.
  - *Mended in review:* a trial of `--dream` from a run that never dreamt would have played without a single dream and said "doesn't help"; now it is refused. Use `fork.py`. And once saves are kept by a boss's health, the run can't go on without `--dream`.
  - *Left open:* IDEAS, "Open on dreaming the bosses".
- **Dec 25: first tidying: the explorer no longer reaches into its own tools, and three dead things are gone.** Runs play the same (refA, refB).
  - *Borders:* the code that asks a stored run, and needs the tools for it, sat inside `dreams.py` and `edges.py`, which every run loads. It is now `stored_dreams.py`: `python stored_dreams.py wall ...` was `python dreams.py ...`, and `rooms` was `python edges.py ...`. The test for borders now follows imports all the way.
  - *Deleted:* `ratchets.py`, which nobody ever held a change against; the last line of `wall.py`, "THE WALL: ...", which was wrong too often (its counts stay, and which link of the chain looks broken); the option `--steps-per-segment`, which no run ever changed.

- **Dec 25: a run no longer mistakes its own code for older code.** It noted its commit by git's short name, and git makes that name a letter longer when the repo grows. After a fetch a run on the thinkpad refused its own commit as "older than the code it last ran" and crashed four times. Now it notes and compares the whole name; short names noted before still count. Play is unchanged. One case was left: a run pinned to code from before this change was still refused, because today's program noted the whole name and then handed over to the old one. Now the program that plays the run notes the code.
- **Dec 25: the main process does less work for each try, so big runs go faster; and seven faults found by the night's code review are mended.** How plain runs play and what they keep is the same (refA, refB).
  - *Faster:* 8% more frames a second with 8 workers, 17% with 19 (whole F4 runs of 60 s, three turns, measured by its builder before it was merged with the translated code). It says to all workers at once what it used to say to each, and looks things up once.
  - *Trials were broken since Dec 24:* every fork of `trial` crashed at its first try, because the main process handed over one thing more than the trial's watch took. No test saw it. Now one does.
  - *A game won on a trip was thrown away* (only with `--goals`): the ending is no room she was sent to. Now it comes home and ends the run. Tried for real on the little game: the win was kept, confirmed, and the run could be resumed.
  - *Also with `--goals`:* an asking could cost next to nothing, play nothing, and be chosen again for ever; trips didn't know the looks their run knows; an asking held up to 1.7 GB of states. So results with `--goals` from before and after don't add up.
  - *For every run:* the first check for a win asks the right game (it always asked Metroid). A run killed while its game was being translated tries that once more. **New refusal:** a run has one game; name another in its settings and it stops and says so.
- **Dec 25: the goal explorer (`--goals`, still switched off) walks and asks by two clocks, and no longer wastes on the way what she is to bring.** Without `--goals` nothing changes: same play (refA, refB), and under 1% more work for the main process.
  - *Two clocks:* walking and asking each wait their own time, so asking no longer pushes every walk back.
  - *Sparing:* a trip never presses the learned button action that spends what it carries. Before, 3 to 57% of tries lost missiles on the way; now none do.
  - *What it brought:* told where a red door is, and paid three times the planned price, trips opened it in 3 of 6 seeds, against 0 of 6 without sparing. All from one start. Told nothing, she still opens nothing.
  - *What stops her now:* a road costs several times what the plan foretells. FINDINGS and IDEAS "Open on the goal explorer" have the rest.
  - *Mended in review:* starts cut on Dec 24 would have been refused, and a trip could crash the run when a learned action ended in a wait. Each has a test.
- **Dec 25: games play faster: each ROM's own code is turned into machine code, once on each machine (`translated/`).** An emulator normally looks up every small instruction before doing it; now the looking up is done beforehand. ARCHITECTURE.md, "Why the console runs so fast", tells it in a page.
  - *How much:* the bare emulator 2.5 to 5 times (Zelda near its start 1.2). A real Metroid run gains less, as the rest is our own code: 2.1 times with one worker, 1.7 with 8, 1.27 with 18. So two runs of 8 workers side by side now get more out of the unit than one of 18.
  - *Play is the same:* every state, memory and picture was held to the untouched emulator, 3.8M frames each of Metroid, Zelda and Mario, and refA and refB are unchanged.
  - *You need to do nothing:* a run makes the file by itself before a chunk (20 to 55 s for each game). It is made from a commercial ROM, so it stays in `~/explorer/translated` and never goes into the repo. Without it the old way plays.
  - *Races:* one side playing the fast way and the other not is refused; merge main into the older branch first. Trials need a new rehearsal, and races from before and after today don't add up.
- **Dec 24: the explorer can play a second console, one we made up, and everything true of the NES alone now sits in one file (`nes.py`).** The tiny game runs on both, and the tests let the real explorer beat it on both.
  - *Why:* a made-up machine with 64 bytes of memory, six buttons and no scrolling shows what we had quietly taken from the NES. `console.py` lists what a console must answer.
  - *Nothing changes for NES games:* same play (refA, refB).
  - *Mended in review:* as sent in, a frozen game with only a clock still running could have counted as beaten, and races against older commits would have crashed. A test holds each now.
- **Dec 24: the first piece of Rust (`news.rs`, 139 lines).** It answers one question after every step: which bytes of memory changed, and which hold a value this worker never saw? Everything decided from that stays in Python.
  - *Speed:* in the review the same tries on the tiny game took a tenth to a third less time (three cases, one run each). Play is the same (refA, refB).
  - *To know:* a shell opened before today lacks the library; the program then stops and says to restart it.
- **Dec 24: new runs find the player by a push (your yes).** Buttons make a short list of bytes, then each is pushed a little in throwaway copies, and the one the others follow is the player. New Zelda and Mario runs start with other bytes than before, Metroid's are the same; older runs go on with their own, so for those the old way of looking stays in the code. The mend height-ties is dropped.
- **Dec 24: a tiny NES game of our own is on main (`tiny/`), and the tests let the real explorer beat it from power-on to its ending.** Twelve rooms, two bosses, boots, a door that takes shots. The pictures and the code are ours and no ROM is stored; it is built when needed.
  - *See it:* `/home/josh/metroid-work/little-game/little-game.mp4` (3.5 minutes) and `map.png` beside it.
  - *Play it by hand:* in the repo, `tools/dev python -m tiny.build /tmp/tiny.nes`, then `nix run nixpkgs#fceux -- /tmp/tiny.nes`. Press START; the arrows walk, B shoots (which keys those are stands in its menu, Options, Gamepad Config; from memory: Enter and D). Easier bosses: add `BOSS_HEALTH=1` to the first command.
  - *When it runs:* the everyday quick tests play it without bosses (seconds). The full tests play the whole game, once plain and once with `--goals`, and kill the program once on the way. So nothing lands any more without a game being beaten.
  - *What it doesn't show:* that Metroid gets beaten. In the tests a boss falls to 1 or 2 shots; with the game's own 5 and 6 the explorer never won. No save keeps a wounded boss (FINDINGS "The tiny game").
  - *Mended on the way:* a run could stop as "won" with nobody dead, when she stood where only DOWN did anything. Now each direction, A and B are pressed alone before a win counts. That changes when a run stops, not how it plays (refA, refB), and costs a thousandth of a second each time a win is about to be called.
- **Dec 24: the goal explorer is on main, switched off.** With `--goals` a run stops now and then to ask: which room do I know of that nobody has stood in, what does the way there need, and who can walk it?
  Then it walks that way in small steps, or lends things to throwaway copies to find out what a lock needs. In between, the crowd plays as always.
  - *Switch it on:* add `--goals` to a run. Nothing changes without it: same play (refA, refB), same speed, and older files open.
  - *What you see:* the log prints the plan: each GOAL, the road, the lock and what it needs, the price in frames, and how many steps are bets nobody has done. A line NEXT says whether it plays on, asks or walks, and why.
    `python plan.py <facts> <run>` prints the plan of a stored run that was played by this code.
  - *Start reading:* ARCHITECTURE.md, "The goal explorer"; then `goals.take_turn`.
  - *Knows little yet:* whether it beats plain play in the long run isn't known; your test on a big, late archive decides. What a lock needs is a maybe and can be wrong. What we know to be wrong stands in one list: IDEAS.md, "Open on the goal explorer".
  - *Beside it:* runs with `--learn-skills` (off too) roll their dice a little differently than before.
- **Dec 24: an old run that noted no options is judged as it was played.** wall.py gave such a Zelda run today's default place names (the game's own position); now it doesn't. Runs play the same. `placed_as` in suite_fork.py; that file is in the suite's hash, so races and trials from before and after don't add up.
- **Dec 24: the "what did we once hold" report sorts each thing once** instead of once for every group (held.py): same rows, 0.26 s to 0.04 s on 200,000 made saves.
- **Dec 24: the same report reads each save's kills once** instead of at every chunk's end (held.Kills). Same rows.
- **Dec 24: Zelda's dungeon doors are no longer written down as deaths.** 42 wrong marks in 4,800 tries near doors, now none; Metroid's 779 all stay. This changes what new Zelda runs record, not how they play; older Zelda runs keep their wrong marks. FINDINGS "Code review (Dec 24, afternoon)".
- **Dec 24: a run now writes down when a save came after a death in its own try** (`respawned` = 2; before, every save after any death on its line said 1). A second death looked like a road back home, and the planner being built believed it. How a run plays is the same (refA, refB). Older files still open, but can't say it for their old saves.
- **Dec 24: she can be asked what a lock needs, in throwaway copies (`dreams.py`), also with nothing named (`edges.py`).** Copies of real saves are lent things and press random buttons; what got them through is cut down to the least that will do and tried again on fresh buttons.
  - *Not only moved:* it is new, two tools beside the explorer. No run uses them yet, how a run plays is the same (refA, refB), and nothing lent can get into a save.
  - *Knows little yet:* **it often answers "nobody got out" or "can't say" where there is a lock.** One junk thing that harms her when she has much of it hides every lock, and so does a little luck at the door. What it does name is a "maybe" and can be wrong; the row says for each thing whether any real save could have shown it wrong.
  - *Held back:* a cure exists, 12 lines, but it also gave some wrong answers. Real play decides whether it's needed (IDEAS).
- **Dec 24: after each chunk a run says what it is losing (`held.py`).** How many live saves hold each thing, beside the most that ever did; "NEARLY GONE" where under a tenth is left. Before, such losses were found late and by hand.
  - *Not only moved:* it is new. It only prints and writes its table into the run's result (up to 0.45 MB); how a run plays is the same (refA, refB). It adds up to 7 s a chunk on the biggest run.
  - *Doesn't watch:* single rooms, three items held together, amounts of energy or missiles that lie between two doublings.
- **Dec 24: one moment of a game is a value now (`moment.py`).** A planner can press a button, read the memory, lend something and ask where she stands, and always come back to the moment before.
  - *Simpler:* the plans and dreams being built need to know nothing else about a game. What follows the camera is chosen in one place, `game_position.followed`, for real tries and for these moments.
  - *Safe:* a moment with something lent refuses to give out its save, so nothing lent can get into a run. How a run plays is the same (refA, refB). Nothing on main uses it yet; `dreams.py` will.
- **Dec 24: one list of the saves that tests begin from, and code that says whether a start is fresh.** Where a test's saves came from stood in three places. Now it stands in `<game>/starts.toml`, read by `known_starts.py`. Each race and trial also writes down which saves it began from.
  - *Simpler:* `python known_starts.py` says which starts a machine has; `python played.py <idea> <game> <start>` says whether the idea was played on those saves before. Before this, 17 of 39 written claims of "fresh" were wrong.
  - *Not only moved:* it never says "fresh" without a record, so for older races it often says "nobody can tell". Races played before this change and after it can't be added up. How a run plays is the same (refA, refB).
- **Dec 23: one piece of code says what a try presses next.** Playing a try juggled its line's habits, even odds, one held button and START in the same lines; now `drawn_try` in `explorers.py` chooses the way of pressing and hands over one press at a time.
  - *Simpler:* the loop that plays a try only asks for the next press, and puts START in its place when the game waits. A new way of pressing goes in one spot.
  - *Beside it:* a test refuses any option of how a try plays that a run doesn't write down. One branch had such an option.
- **Dec 23: "does the game listen to the buttons" has a file of its own, `listening.py`.** Freezes, item jingles, when to press START and whether the game is beaten sat inside `explorers.py`, between the lines that play a try.
  - *Simpler:* `explorers.py` is about 210 lines shorter and only plays tries. What a worker remembers between tries was two hidden variables; now it is one value handed to each try, so you can see what a try depends on.
  - *Not only moved:* `wall.py` (the tool that asks what stops a group) shares that memory within ten tries, not a whole process, so its counts can differ slightly from older looks. It also says which file is missing when an older checkout can't be played by it.
- **Dec 23: one check for "is she really past it", used everywhere.** `marks.py` (past the mark, and still there 3 s later) judged only experiments; now it is part of the explorer, and `--stop-when`, the MILESTONE lines and the furthest save ask it too.
  - *Simpler:* a boss who dies with her, or a jump's top, can't stop a run or be announced any more, because there is no second, laxer check. Questions in a game's own words (`wall.py`, the suite) moved to a file of their own, `asked.py`.
  - *Not only moved:* what a run plays and keeps is the same (refA, refB). When `--stop-when` stops, what is announced and which save is shown as the furthest did change, on purpose.
- **Dec 23: choosing a save counts its neighbours when it needs them.** How many saves share a place or a look was kept beside the archive and updated at every save that came or went; now `choice.py` counts it among the saves it weighs.
  - *Simpler:* two running counts are gone, and with them the way they could drift from what they count.
  - *The price:* about 22 ms more per 1,000 choices at a million saves (timed on the laptop), under 1% of the time by estimate.

## Not yet acknowledged

- **Dec 29: nobody sleeps any more; one rule says who is kept, and one save a place plays** (FINDINGS "One rule for who is kept"). Until now one rule kept some saves awake, and a second put to sleep who had to go but held something nobody there did. Now a save goes only if another at her place has as much of everything that counts, and more of it or a way no longer. Of each place one save, the foremost, gets the ordinary turns; all the others wait until a goal sends them.
  - *Is that sleeping under another name?* In part: who isn't the foremost still plays only for a goal. But there is one list of saves, one rule for who stays and one way to make room. Who is foremost is read off who stands there, and is never written down.
  - *It takes out* 151 lines net.
  - *Played:* two stored games: 332 rooms against main's 315 in the long one, as many in the short one. In our little game, on twelve seeds nobody had played, it wins 12 of 12 as main does, but takes 1.21 times the frames in the middle (29.5M against 24.3M). A first exam on six seeds was missed (one game lost); its cause is mended on main since. In Metroid from switching on, 300M frames, twelve games a side, it finds as many rooms as main (main's by the middle game 0.96 and 0.98 of its own). On the big game: it is as fast (1.01 times main's processor time) and takes some 4% less memory. When room has to be made there, it loses one of the 8,234 best savers without anybody as good at her spot, main seven.
  - *Not known:* whether a long game gets further. A save with fewer things and more shots than the foremost can wait for ever at a wall no goal leads through.
  - *Dropped on the way:* everybody at a place takes turns alike (our little game took twice as long); half of the turns to the strongest (1.8 times); keeping whoever has the most and the least of an unknown number (nobody needed it); taking out the test that presses buttons to see whether an amount matters (twice as long, so it stays).
  - *Known weak side:* where only a dead save plays the living wait behind her for a goal. That is so at 35,714 of leg 11's 190,922 places; before at 9,904. The dead don't get more turns by it (6.9% of the ordinary ones in the last seven rooms, before 7.4%). 
  - *Another:* a run needs room for more saves than there are places, or she forgets whole rooms. The big game has room for 15 times as many. The status line said both numbers until Dec 31; now a run says it when its memory is full.
  - *Files:* format 35; older ones aren't read. The big game's file must be converted by a small script (its sleepers go to the other saves); changing only its number would lose every sleeper without a word.
- **Dec 29, on main now: what is worth holding is learnt from every try, not only from the saves that were kept** (FINDINGS "Learn from every try"). Who killed a monster had spent shots for it, somebody there had more shots, so she was turned away, and the kill was never learnt. In our little game, on 24 seeds nobody had played, the kill is now learnt soon in all 24 games, on main in 10; games are beaten at 25.4M and 27.4M frames in the middle, main at 30.0M and 30.4M. In Metroid it makes no difference to the rooms: six games from switching on, 77 to 95 rooms at 300M frames, main 85 to 99.
  - *A mark was missed:* on the first twelve seeds energy wasn't on the list at the end in two games where main had it. Twelve more seeds, with that as a mark: one game each.
  - *Found on the way:* a byte of the processor's own notes on where to go back to (its stack) could pass as something worth having. Then dreams ran wild. On main so in 3 of 60 looks. It isn't asked about any more. A processor may be assumed, so that is no fact of one game.
  - *A fault it brought, mended the same evening* (FINDINGS "What is proven stays on the list"): in long Metroid games energy fell off the list of what is worth holding, in 3 of 6 games of 300M frames. My test had looked only at the end of its own six games, where it was back. The cause was a condition that a supply is lost in small steps; it is gone, and in six new games energy never left the list.
  - *Files:* format 34, older ones aren't read; the big game's file needs only its number changed.
- **Dec 29, on main now: one rule for who gets a turn toward a goal** (FINDINGS "Who gets a turn toward a goal is drawn in two steps"). Twice as near goes twice as often: first the team that holds the same, then the room. It takes the place of four rules; the program is 155 lines shorter. Over four starts it's no worse than before (0.88 by the middle one; under 1 is better): sooner past two old walls (three games a side or fewer), alike at the newest one, and no worse in ten fresh games.
  - *Changed on purpose:* who lacks only energy or missiles stays home too, if another has all she has and is no further off. Before she could always go and fetch.
  - *Not better:* strong savers still don't get past the barriers, and goals still fall silent once the last sure room is reached.
  - *Not raced:* the last mend, prices compared exactly and no longer by doublings.
- **Dec 29, on main now: a room may be dreamt in many times a round, and dreams no longer give a turn to the rooms whose names were asked again least.** One that has waited longest has a turn, so names are asked again anyway. FINDINGS "A round's list of rooms to dream in may name a room more than once".
  - *Tried and out:* batches of as many rooms as threads, and each free thread asking at once. Both left threads idle.
- **Dec 29, on main now: who goes toward a goal is found anew each round** (FINDINGS "Who goes toward a goal is found anew each round"). Before, only after a hundredth more tries: on the big game 300 million frames went by without it, so what dreams found out about the barriers meanwhile wasn't used at all. Program and its tests are 28 lines shorter. It costs 2 to 3 of 100 of the computing there. Whether she gets further with it isn't shown yet.
- **Dec 29, on main now: each hit on something that has to be worn down is a step of its own, and who can't last goes to fetch first** (FINDINGS "Each hit is a step"). On a copy of leg 11 the savers nearest the end now get 30 of 100 turns toward goals, before 1. That was reckoned, and play says otherwise so far: in the first game from the big game's file (100M frames) goal turns past the first barrier were 1.3 of 100, before 0.3. A hit nobody has made yet is priced at tries from before anybody looked for it; the 3,000 tries added by hand had hidden that. Mended since, see the next line.
- **Dec 29, on main now: a try from before anybody looked for a hit doesn't count against it, and all hits still to go count, from wherever she stands** (FINDINGS "A try from before anybody looked says nothing"). In two games of 400M frames from the big game's file 11.5 and 9.5 of 100 goal turns began past the first barrier, and in both a goal turn broke the second barrier in the last hall, after 97M and 124M frames; nothing lent, nobody picked by hand. The one game without the mend got no further than four hits on that barrier in 400M frames, with 4.3 of 100. Two games against one: likely the mend, not shown. Then goals fell silent, as no dream has named a room beyond the next two barriers. Files of format 31 are refused (it is 32); the big game's file needs only its number changed.
  - *It adds, against "nothing in without something out":* 329 lines of program, half of them the new `fights.rs`. A hit wasn't counted anywhere before, so there was little to take out for it. Of that, 155 lines went with the draw in two steps (next line).
  - *Dropped on the way:* a shorter way of pricing a room (68 lines fewer). It threw savers with no missiles in with those who hold 40, and at the statues the winner's group lost three quarters of its turns.
  - *Typed by hand:* a supply counts as not needed if savers without any make a hit at least half as often as savers who have some. The half isn't from play.
  - *Files:* format 31; older ones aren't read.
- **Dec 29, on main now: its program grows by 2,609 lines, as goals come in, and is 478 lines smaller than what was played lately.** You haven't seen goals on main yet. What comes in, all of it played on branches since Dec 26:
  - *Goals* (no switch since Dec 29): up to half of the tries go toward a room that dreams came to and nobody stood in, and first for what that takes. `goals.rs`, `choice.rs`, `front.rs`, and `roads.rs` for what a way costs.
  - *One way of dreaming* (`dreams.rs`, `lend.rs`): a copy holds everything any save holds, and whatever happens is asked further. The two askers, for bosses and for rooms, are one now.
  - *Sleepers:* a save that has to go, but holds something nobody there does, sleeps; a goal may wake it.
  - *A small file:* a run keeps the buttons to each save, not the states, and plays all saves again when it goes on. Beside it a diary for us, `explorer diary`, that the run never reads (`file.rs`, `lines.rs`, `packed.rs`, `diary.rs`).
  - *A film:* a run that beats the game films the whole way by itself.
  - *What it won:* the first save with both bosses dead (MILESTONES, Dec 27). *What wasn't shown:* that goals beat main's old program on fresh games: about as soon, more squares at the end, in three games (FINDINGS "The night's program on fresh games").

- **Dec 29, taken out: `explorer compare` and `tools/compare`,** which raced two versions of the program against each other (353 lines of program; the last commit with them is 44065b90). It made three comparisons ever, the
  last on Dec 27; every race since asked something it couldn't. `explorer verdict` stays: it says from pairs of numbers which side is better and when that is sure.
- **Dec 29, taken out: the commands `explorer translate` and `explorer player`.** `play` does both by itself when a game is new: turn its code into machine code, and find the bytes that say where she is.
- **Dec 28, taken out: learned button habits** (8a3eb330; the last commit with them is 5174cdff). A line of saves no longer passes on which buttons it liked. Half of all tries hold one button to the end, the others press at even odds. With them went the option `--odd-tries`, its line in IDEAS.md and its open check.
  - *What it cost in 48 games:* from the middle of a game nothing to be seen (1.06, 90% range 0.97 to 1.15). From power-on the middle time to 25 rooms was 72M frames against 48M with them, but 1 of 12 games stuck against 2 of 12.
  - *Not known:* harm over more than 200M frames; how it is with goals, for 11 of the 24 middle games had no goal tries. FINDINGS "Three deletions in 48 games".
- **Dec 28, taken out: fewer turns for a save whose last tries all came to nothing** (0337ef72; the last commit with it is 8a3eb330). Such a save is often dead or dying, and now gets as many turns as any other.
  - *What it cost in 48 games:* perhaps a little (0.92, 90% range 0.85 to 1.01; the mark was 0.80).
  - *Not judged where it was built for:* goals that pull at stuck saves. There goal tries from lost saves had fallen from 22% to 14% by it (FINDINGS "Saves whose buttons do nothing any more get fewer turns"), and nearly half of the middle games had no goal tries.
  - *Since then, with goals at work* (Dec 29): 0.95 from one start (4 games against 4); in four fresh games no worse without it: 349 and 300 true squares at 2.4 billion frames against 119 and 301, and only without it were bosses dead by then. Two seeds. How many tries now go to dead saves wasn't counted.
- **Dec 29, taken out on your word: "what changes while the game holds still for a moment is an item"** (d8fed95c; the last commit with it is 91c3ee7d). An item is now what rose for good. The biggest of the three: 292 lines of program.
  - *Gone with it:* items in doubt; the second save kept at a place for a door she had opened (a door's mark is an item now, so its holder stays anyway); learning a new item the moment somebody holds it.
  - *What it cost:* nothing seen, but by the marks "can't say": four games from the middle 1.04 (0.76 to 1.41), of three fresh pairs better in two and a little worse in one (212 rooms against 99, 184 against 121, 227 against 248), our little game 12 of 12.
  - *Known price:* 2.7 to 4.9 times as many items on her list, doors and junk among them, so a goal may ask for a door's mark. In Super Mario Bros. it found the world number in one short game of two and nothing else that matters (the old rule found nothing), with 4 and 19 numbers that mean nothing; she got about as far. And one loss takes a number off the list for good: in a game whose game over empties the bag, everything in it. FINDINGS "Out for good".
- **Dec 29, taken out: reading files of formats 22 to 26.** This program reads and writes format 28. Files of starts with what their run had learnt, written before Dec 28's evening, are refused too. An older run goes on with the program that wrote it, or after a conversion; a stored game of 0.6 billion frames was converted so and came out the same, save for save. The big game's file was converted too, but its saves weren't played again yet: that needs more memory than the 11 GB it had, and it is paused anyway.
- **Dec 29, on your word: no boss in the program any more** (on main; the last program with it is b399cee1). What is left is a number that wins something when what moved it goes on: a monster's health, the hits on a door or a barrier. It counts while luck can't explain how often the win came back.
  - *What had to stay, whatever it is called:* in that number's room the saves at each of its values stand side by side and don't push each other out. Without that Kraid fell 0 times of 8 (FINDINGS, Dec 26).
  - *Gone with it:* one 16th of all places in a full run, kept for the saves that had worn a boss down most.
  - *What it costs once:* when the big game goes on with this program, 299,743 of its 2,257,465 awake saves go for good after the first dreams. They were told apart only by numbers that no longer count, 33 of 81.
  - *What it costs later:* 6 true doors of 35 in the big game don't count for now, and some may stay so: four were hardly ever asked again. A weak true number counts later than before, and may fall out again; then the saves at its values are merged, which can't be undone.
  - *Looked at, not much, as you said:* Kraid from saves beside him falls in 8 of 8 games (7 of 8 before), our little game is beaten in 6 of 6. No long game was played with it.
- **Dec 29, for you to know, nothing changed: numbers in the general code that were fitted to Metroid,** by their own comments. A game that behaves otherwise may be played badly by them. The audit asked for the list:
  - *How long a dream lasts:* 350 steps (`lend.rs`), for most ways behind Metroid's statues took more than 200.
  - *How often a number's win may fail when asked again:* out since Dec 29. It was 1 time in 20; now it counts while luck doesn't explain how often it came back (`dreams.rs`, is_luck). How near is "at the same place", 2 rooms and half the askings, is by feel and was looked at only in Kraid's and Ridley's rooms.
  - *Whether the game listens* (`game.rs`, `listening.rs`): a room has loaded after 3 steps; a game over idles for 30; it stands still if at most 24 bytes change in a step; it ignores her if two inputs leave at most 4 bytes apart; it is beaten once it ignores her for 1,000 steps.
  - *How she presses* (`game.rs`): a button stays held with odds of 0.99 (shafts and long jumps); one try in ten is four times as long (an item's jingle, a door); SELECT is among the buttons because of the red doors.
  - *Not from Metroid alone:* what an answer says about whether a number is a supply (`supplies.rs`) was measured on Metroid, Zelda and Mario. *Without a source in the code:* what "rose for good" means (`counts.rs`: in at most 1% of the steps, 9 times in 10 upward, in 2 rooms). *New with this landing:* what moves in the first 1,000 frames with nothing pressed is a clock (`run.rs`); looked at in Metroid, Mario and our little game.

- **Dec 24, changed how Zelda is played, on your standing yes: a new Zelda run now knows where it is from the game's own bytes**, without being asked. The long test passed all four marks you were shown: 1.4 times the ground, 30-42 dungeon rooms against 7-12, and a ninth of the saves.
  - *What stays:* old Zelda runs go on as they were, also when forked or when a new run takes their saves. Metroid and Mario play as before. `--game-position ""` plays Zelda the old way.
  - *Known weak spot:* a reader of the code remembers that dungeons 7 and 8 share the byte that tells dungeons apart with 1 to 6. If so, their rooms can be mixed up with those of the others. Nobody has checked that in play yet.

- **Dec 24 ~01:03, dropped by its own mark: the rival design (one story, a carrier that collects what others found).** Runs waited for things on different lines in 12% of frames; a third was asked. Kept from it: bringing strength to a known hard room. (~/metroid-work/rival-tiers)

- **Dec 24 00:55, paused with Josh's yes:** new Metroid experiments on trips and keep rules, until the four-tier planner runs in the pretend game. Holds only if the pretend game shows faults much faster than Metroid does. The crowd stays underneath as the one that finds new ground. (~/metroid-work/four-tiers/FOUR-TIERS.md)

- **Dec 24 00:05, dropped: trips as the pretend games played them** (only a save nearer than any before presses old buttons; ordinary tries go anywhere). 0 of 3 above the floor of (14,6) in 100,000 tries: 83% of the ordinary tries looked at ran back into Kraid's Lair. A mended form goes on instead (FINDINGS, last entry).

- **Dec 23 22:40, parked: the take-away test as the way to fill cards.** On P4 it showed 2 of 8 known locks (mark: 8 in 10) and called no harmless byte needed. It asks too late, after the floor is bombed or the door shot. Comes back if asking walls fails on its six new walls. (~/metroid-work/record/HANDOVER.md)

- **Dec 23: `--proven-stays` is to be deleted once `--supplies-stay` has held up in a long run.** The new option does its job more simply: a supply proven while it was on the hoard list stays there, and only listed bytes are asked about, about 75 a judging in Metroid instead of 280.
  Both are off by default. Price: a run that noted `--proven-stays` (P4) can then only go on with its pinned commit. FINDINGS "--supplies-stay".
- **Dec 23: a higher bar for proving supplies parked, not merged** (branch honest-supplies, c1ca026: 1,000 to 1 times the number of bytes asked). It nearly clears grown Metroid of false supplies, but it missed its marks: with --proven-stays 21 -> 11
  in Metroid, 22 -> 13 in Mario, and a few real supplies come later or not at all. 1004 and 1020 pass it: firing really lowers them. It comes back if the next kind of proof needs it. Ordinary runs don't change with it. FINDINGS "A bar that grows with the bytes asked".
- **Dec 23: "work songs" dropped (tries that loop a made-up tune of random buttons; branch work-songs, never merged).** Good on P1's doors and at Kraid, but it missed both marks on a second history (F1's door 3 of 6 forks, p 0.023 against a mark of 0.01; Kraid x0.6).
  The looping wasn't what helped. What was left without it, --odd-tries (hold one random button, or press at even odds), does better and is still open: it held up in normal play from whole archives, where --even-draw failed (FINDINGS "--odd-tries holds up"). **Since Dec 23 evening postponed:** most of those passes can't be checked, a second check ruled out twice as slow at one spot of three, and learned actions may replace it (FINDINGS "The suite counted passes that weren't"). FINDINGS "Work songs dropped".
- **Dec 23: two ideas for spending tries where they matter dropped, each by its own test; dreaming is NOT dropped.** *Resting near a front*: middle gain 10 energy, mark 150. *Dreaming* (your idea): alive, being tested as a hint for where new
  ground lies, not as a complete list of locks: lent the Bombs, a small world stood on 12-46 map cells nobody had seen in each of three runs; P1 and F1 meet the mark, OR3 misses it narrowly (FINDINGS "Dreams, second look"). Later that day, taking turns by room and with a proven placebo, it met its marks on four starts (FINDINGS "Dreams, taking turns by room"); the ranked list missed its marks and isn't dropped either. *Clearing the list*: no more rooms than ordinary tries from the first Ice Beam holders, and no tries at all for the strong saves at two fronts. Each left a lead: resting
  comes back if the judge learns a supply's low digit, clearing if a rule also asks how strong the traveller is. FINDINGS "Resting near a front, dreaming in pairs, clearing the list".
- **Dec 23: --blank-looks parked, not merged** (branch empty-look, 196897c, default off: a save showing no sprite is as common as its background's colours, not as every blank screen). Blank saves weigh 12,000 times less than they
  should, but in P1 the restarted Kraid save stays starved by its old ground whatever its look. It comes back if --item-age becomes the way runs are played, or if a run with it again keeps a restarted save that gets no tries: first score it
  with --item-age on a run it wasn't tuned on. Also open, not started: SMB runs end up in two-player mode, where a death costs 174 s of Luigi standing still. FINDINGS "Blank screens cost a save 12,000-fold".
- **Dec 22: two cures for lost button habits parked, neither tested.** *A fresh start at a new item ("gain")*: the floor of (14,6) it was meant for is first an attention problem (P1's Ice holders got 46 tries there), and the
  debt test is on that. *A steady pull of every line's odds back towards even*, one rule in place of the even draw: marks written, no try played. Either comes back if lines at a wall still lack a button once they get
  tries. How to run them: ~/metroid-work/attention/pull/HANDOVER.md.
- **Dec 22: two habit ideas dropped.** *Lending only within a room (--lend-near)*: in Kraid's room it kept 0.59 of the winning habit, under its 0.75 mark, where --lend-once kept it all.
  *Borrowing only once a line's tries stop finding anything*: on paper the bosses' rooms look deader than the walls we are stuck at, so the rule would do the opposite of what we want.
  FINDINGS "Borrowing washes out the habit that kills Kraid".
- **Dec 22: two cures for lost buttons dropped or put off, --even-draw kept.** *Even odds for a quarter of the tries* dropped: less help at P1's Bombs' door
  (12 v 16 of 6,000 tries), and 0.85x borrowing's passes per frame at four walls. *Even odds after gaining something new* put off, not refuted: the best at the
  door (35 of 6,000), but the odds drift again and it needs a rule for what counts as new. FINDINGS "Lines stop pressing SELECT by drift".
- **Dec 22: short presses that lean one way dropped** (--loose-presses: half the tries change buttons every few steps and favour one direction). Offline it reached rare places 2-3x as often in Metroid,
  Zelda and SMB; live it added nothing on top of --borrow-habits (1.02x) and spends 2-4x the missiles. Never merged; patch in ~/metroid-work/discovery/loose-presses.patch. Several saves per place and
  learned room choice are closed by the same work. FINDINGS "Discovery lab".
- **Dec 22: travelling known ground parked** (playing the buttons an earlier save used from the same spot). Past the Lair shaft it was
  1.9x faster to 20 known rooms, under its 3x rule, and no better than random stored buttons. On open ground it did work (3.1x, and 1.8x
  over random stored buttons), but offline on OR3 and F1 those easy crossings take under 2% of a run's tries. Never built into the
  explorer. Comes back if better aim makes walking a large share of the tries. FINDINGS Dec 21-22 "Travelling known ground", "Travel on easy ground".
- **Dec 20: Zelda and SMB starts are button scripts** (zelda/, smb/ start_game). The explorer can't get through a name
  screen or a pause by itself: START is never random, and the idle rule never fires while presses change controller
  bytes. Open: a generic fix (e.g. let START be a rare random press, or ignore bytes that track the controller when
  judging idle). See FINDINGS "first runs on other games".
- **Dec 20: learned value retired, Josh decision** ("let's retire learning value"). The young-places rank (was
  --prefer-young) is now how choice weighs saves. Gone with it: value.py, value_trim/--value-few, --keep-by value,
  --monotone-prior, --value-narrow/-full/-slim/-off/-shuffled, --find-weights, --acquisition-finds, the value_models
  facts, xgboost. Runs pinned with the value are refused (F1, F2 run pinned commits). FINDINGS "learned value retired".
  It comes back only if a learned value wins a race at a real wall.
- **Dec 12: focused chunks removed (core db17218), at Josh's call.** Focus (every other chunk, choose only in the 10% of
  rooms with the latest finds) did the learned value's job as a hand rule that overrode it half the time; in m2race
  stalls it sent 91-98% of tries to the start corridor and none to the frontier. It once beat whole-archive chunks
  (Dec 4, with pushes on); that edge is given up for one picker. Chunks now number 0, 1, 2, ... The m3bench wall test
  still measures it (launched before the removal, pinned to a8cd135).
- **Dec 7 night: graph places (WL / bisimulation over the whole archive) not raced live.** Offline on two archives
  (14 and 46 real cells), refinement to the fixed point gives 12-62K places (one per few saves), every variant
  (sparse/dense graph, directions, conflict-only splits, coarse looks); refinement can only split, and the look is
  already 21-96 places per real cell. The hybrid (dead reckoning inside a stretch, look line-ups across jumps) is
  stable but 7-19x more places than dead reckoning, which is already ~1.1 tracked screens per real cell. Not abandoned:
  the next honest test is a long run where dead reckoning drifts. FINDINGS "Graph places over the whole archive".
- **Dec 7: give-up + item-rooms not adopted** (branch give-up 0ea6020): with 8 seeds per arm from a 1-tank Kraid save,
  Kraid's lowest HP got worse (mean 62 vs 49), one extra early tank (1/8 vs 0/8 by 34M frames), no kills either arm;
  no power-on regression. Kept on the branch; FINDINGS "Give up, come back stronger".

- **(Dec 6-7) Dropped or parked on the Kraid wall and its tooling.** Missile `--hold` arm (hurt Kraid sooner, no better by 20M),
  energy-hold arm (no kill), the open record gate plus boss filter (16x record flood, within noise), narrow record
  chains (the lowest-HP save got 0 tries), the edited-resource races read from kept saves (the '62 flat' was a
  measurement artifact), the keep-extremes retention race (dropped: the lowest saves were still live; they are death
  frames), the per-bit item column for explorers.beats (a real bug: item bytes compare as numbers, 145 > 21 > 20 > 17;
  proposed, not built), the Zelda smoke probe (parked: Zelda stays held out), gen16 stopped early and gen17 cancelled
  (Josh chose small experiments), the try-directions probe branch (d0229c7), and the generic fixes from the Dec 7
  generality ledger (player-height axis, door rule, ammo test, died byte, room estimate: none acted on). The
  leave-and-return probe for Kraid's HP never ran.
- **(Dec 5, misfiled) Parked: room x ammo places** sits under Acknowledged but is dated after Josh's last "Ok to all": treat it as unseen.

- **Dec 5 morning: single-head chain rules dropped** (branch autochain, checks/head_rules.py): 11 grading-free
  rules scored offline against the hand chain (newest-to-chain 2/6 best; furthest, furthest-from-starts, random,
  nearest a gen9 wall, base latest/deepest/rarest place 0-1/6) and ac5's live newest-carry-record chain (wandered
  to row 14). Replaced by the four-direction split. sp1.biased (unfair tally) rerun kept for the record only.

- **Dec 5 midday: autochain head rules dropped** (branch autochain): "furthest holder of the run's best haul"
  and "furthest from every earlier start" chased the second missile tank (east/down); respawn filters by START
  presses or position jumps also removed item jingles and doors. Freeze-gated in-run layers (branch layers) stopped
  at 12M: they pull 42-82% of tries to the post-pickup layer but didn't beat main. List-free acquisition signal
  (frozen rise that holds after a room change): tried offline, inconclusive, not built. Temporary race flags
  --layers, --fresh-layers, --freeze-layers stay on branch layers only (parked, not merged).

- **Dec 5 morning: in-run layer variants dropped or parked** (branch layers): v1-v3 (acquisition from hoard-list
  rarity cuts) fired on junk bytes 9-73 times per fork; fresh layers on a clock (every 1.5M frames from the newest
  Pareto-frontier save) gained nothing; the learned-by-consequence signal was suggestive for max missiles but noisy;
  the energy-Pareto chain head was untestable (its forks kept 1-2 saves). Kept going: freeze-gated layers (v4),
  being made list-free.

- **Dec 5 night: not raced before gen10, despite ACK saying "before the next full run":** the listen branch
  ("keep saves only where inputs do something") and the room_order "better visit" bump. Also never acted on:
  `died` reads Metroid's GAME_OVER (flagged in 3 audits; drives the death-trap rule, which helps on the bench), and
  the audit's "new kit -> retry barrier places" idea. The Nov 25 portfolio (fresh layer per acquisition) was
  recommended Dec 5 ~08:00 and not raced until Dec 5 night.

- **Dec 5: red-door arms dropped, none beat main** (branch richer-control a90fb6b, frugal-chains 26b3bc7; details in
  FINDINGS there). Kit pool; places counting missiles (held, max); "richer" chain ground (old, and controllable-only);
  frugal chains (4 versions); hoard list = controllable spendables only; haul pool; haul layer (a place bit for
  holding the run's best of a rare controllable byte); death-trap rule off (chains 200-758 tries but 71% of their
  tries died, reached the top a third as often). Kept: the controllable-spendable detector, the red-door bench tools
  and proxy. Also corrected: "climbers spend missiles" was confounded (main hadn't hoarded missiles in those tests).

- **Dec 10 (late): dropped in the reorganization.** (g) `--hold` / missile floors and door-crossing exceptions
  (chain.py only): strength is to do this generically. (h) chain.py's run-level second archive: one Choice rule
  instead. (i) Items as part of the place key: items become part of what a save holds; novelty is judged per spot
  and item set. (j) Dead clusters (learned-player, composition, Nov 26 one-offs) and off-by-default paths ("screen"
  and "learned" places, inventory bytes, macros, --possessions, --doubling, checkpoint resume), to be deleted.

- **Dec 10 (afternoon): dropped.** (e) `--rare-records` (branch rare-records 0d3af4e) failed its race (0 of 4
  kills); not merged. (f) A learned weighted sum of hoarded bytes as save strength: it failed its stability and
  "beats energy" marks; energy alone is the better strength score for now.

- **Dec 10: dropped, with numbers in FINDINGS (Dec 10 entries).** (a) `--clean-hops` (a save is new only if its
  hop lost nothing; thinkpad branch clean-hops 4594d13) is not adopted. The code review found it only touched chain tries (about
  20%), so the clean-hop idea itself is untested, not disproved. (b) The learned save-value model is dropped as a way to set pick weights: strength's weight
  flips sign between runs, and the label mostly measures how often a save was picked. (c) The "give 10% of tries to
  strong saves near the frontier" plan is dropped before building: near gen19's frontier the strongest save holds
  about 10 energy. (d) `--strongest-start` (branch strongest-start 1cd0350) failed its pass mark: it carried
  more health to (26,7) in 3 of 4 seeds, but never reached (28,9) or Kraid. Not merged.

## Acknowledged

**Dec 23, ~17:00: Josh has seen these.**

- **Dec 23: "where am I" is one object** (6f3654c, 5cd564d).
  - *Moved:* dead reckoning, from explorers.py to reckoning.py.
  - *Interface:* made from a save, its position and the known looks; `step(state)` after each step, `lose()` when the game waited; then read `position`, `scroll` and `sure`.
  - *Simpler:* `explore()` went from 137 lines to 111, with about ten loose variables fewer. Position from the game's own bytes becomes a second object of the same shape.
  - *Unchanged:* refA and refB; 600 tries from OR3's saves found the same to the byte; no slower (18.62 against 18.68 microseconds a frame). Two fresh reviewers replayed 44,000 made-up tries against the old code.
- **Dec 23: one way in for a try's finds** (76c38c3, 9781817).
  - *Moved:* from the middle of `explore_chunk()` to `finds.take_in`.
  - *Interface:* the archive and a finished try in, the saves it kept out; each is also handed on at once, while it is the newest.
  - *Simpler:* `explore_chunk()` went from 169 lines to 149. A trial can plant a known win by the same way real finds take, so its check can't drift from the real thing.
  - *Unchanged:* refA and refB; live equals replayed.
- **Dec 23: who stays at a place is asked in one function** (7fcaa1a).
  - *Moved:* the check "does anybody here beat it?" from archive.py and wall.py into `keep.contest`.
  - *Interface:* a save and those at its place in; whether it is kept out, and whom it retires, out.
  - *Simpler:* a new keep rule is written in keep.py and nowhere else.
  - *Unchanged:* refA and refB; a reviewer compared 200,000 random contests.
- **Dec 23: six options nobody ever gave are gone** (4f72597): --hoard-list, --player-bytes, --player-y-screen, --player-x-scrolled, --player-per-axis, --player-world. The run finds these by itself. *Unchanged:* refA and refB.
- **Dec 23: ARCHITECTURE.md** says in seven sentences how the explorer works, which file decides what, and what our words mean. tests/test_boundary.py fails when a file imports what it must not know.
- **Dec 23: five more options deleted** (Josh said yes; the default explorer plays as before). d4c30aa is the last commit on main that has them. A run that had one of them on goes on with its pinned code;
  today's refuses it by name.
  - *--refill-prior*: a supply was hoarded only if topped up in many rooms where it's held. Last race even at Kraid, 17 v 17; --proven-stays asks the question better.
  - *--gear-items*: item entries whose clearing changed no try left the item sets. "Adds nothing visible"; its judge and its probe tries went too.
  - *--borrow-habits*: half the tries pressed buttons by another save's odds. No clear gain, and it washed out the habit that kills Kraid.
  - *--even-draw*: one draw a try at even odds. --odd-tries does better in normal play.
  - *--plain-tries*: no habits, no turbo, one length: four changes in one switch, for one experiment of Dec 18.
- Dec 20: deleted record machinery, Josh OK (~02:00 MST: "yes you can delete it"). Nothing had made record saves since
  95726f5 (Dec 19); records.py, --moving-records, --rarity-scorecard, measure momentum and the record find kind went with
  it. Pre-Dec-19 runs that kept record saves now resume or fork only by their pinned commit. FINDINGS "Record machinery deleted".
- Dec 5 (Josh: "Ok to all"):
  - **--room-yield deleted** (a room's saves weigh by new saves per try started there, to write off the finished
    corridor). Offline it barely moved attention near the climb's top (0.49 -> 0.38%, 2.35 -> 3.83%, 0.36 -> 0.47%); on
    rung 2806 14/24 vs 17/24. Route length, map edge and cell freshness weightings were screened offline too, none
    reliable (never built). Replaced by depth-first chaining (--depth).

  - **Dec 4: "keep a save only where inputs do something" (branch listen) not raced yet.** Single 15M runs were too
    noisy; parked behind the teleport fix and the red-door bench. Will race on fixed snapshots before the next full run.
  - **Dec 4: "richer" chain ground parked (branch richer).** Counting "carrying more than ever here" as new ground for
    depth chains fired ~20x as often as real new places (energy ups and downs) and locked chains; a tighter form
    (the run's best) still ~11x. Will revisit on the red-door bench.
  - **Dec 4 ~23:00: room_order "better visit" bump left as is.** A better visit at a known place (or a pruned place
    coming back) moves its room to the newest end of room_order, though the comment says it isn't new; focused chunks
    may keep revisited rooms looking busy. Not changed because it changes behaviour; to race with the next changes.
- Dec 4 (Josh: "OK"): depth-first (--depth 1, patience 200) is the default; full run from power-on approved.
- Dec 4 (Josh: "I okay both of those"):
  - **--check-saves deleted** (deaf saves get no tries, doomed ones fewer; final rule: doomed only if every short future
    dies). On rung 2806: 12/24 vs plain 17/24 (x0.44). Its frames cost more than it saved near the shaft top. Untested:
    big archives full of game-over screens (where it took 58% of gen6's stalled tries); it would come back with a check
    that costs far less, or as an offline cleanup of game-over records.
  - **Reflex table (button odds per situation around Samus) not built.** Offline it added ~8% success at one ledge and
    nothing at two others; lineage odds already sharpen to 27-47% on the top button (2.5% uniform).
- Dec 4 (Josh: "macros need to be learned on proven things not failed things"): **--mine-macros deleted** (macros mined inside the run from its own successful tries). On rung 2806: 14/24 vs 17/24
  (x0.54, could be noise down to x1.08). A fresh fork's successes are mostly falls. Could return mined only from tries
  that climbed (new height), or with the reflex table.
- Dec 4 afternoon, all of the following (Josh: "all fine"):
  ### Places
  - **Pure graph places (neighbourhood/bisimulation) not used live.** Offline they tell rooms apart best but split
    spots worse; live they got 0 of 11 up the shaft (drawn to anything that looked different). Not abandoned: the
    live version now is "dead reckoning first, screenshot as a hint".
  - **Stitched screenshot map kept offline only.** Fewer duplicate places, but not better per room.
  - **Loop closure: deleted, then brought back gated** (`--loop-close`: snap only within a screen of a look's first
    sighting; a look seen farther away is never trusted). Ungated live: 15 rooms vs plain 16. Gated version untested
    live; the audit warns drift may make it fade to nothing over a long run.
  - **Masking tiles that change on their own: not tested live.** It changed nothing offline (that archive never left
    early Brinstar).
  - **Older deletions (Dec 2-3):** hand places, kits, grid levels, place add-ons (sprite cast, area fingerprint, etc.:
    each worse or no help), place shapes (radius, split, groups, compass, ruler, pixel scroll, sprite height, player
    look), forward encoder, scroll-cut experiment, settled-saves experiment, copies per place.

  ### Choosing saves (attention)
  - **Deleted, no better than plain or the random-pool control:** frontier pool, random-pool control, room pool,
    survival weighting.
  - **Kit pool kept but untested;** likely replaced by one pool per hoarded thing (not built yet).
  - **Older deletions (Dec 2-3):** attention knobs, diagnostic stops, --stay focus, scenery fingerprint,
    --stale-steps, online inventory detectors (milestones, item bits, ability test, carried holdings).

  ### Button presses
  - **Macros are off** (since the de-Metroid cleanup): they were mined from earlier runs' archives, i.e. outside
    knowledge. Candidate replacement: mine them inside the run from its own successful tries.
  - **Deleted:** evolving hold lengths (its motivation was a broken measurement), replaying the parent's try (1/8 vs
    2/8 plain).

  ### Hoarding
  - **Hoard list streaks removed** (a byte had to persist 2 relearns to join, 5 to leave); replaced by learning from a
    tally of every kept save. --no-hoard option removed.
  - **New spendable rule** (drops far more than it rises, small steps) with **no rate cap** (a 10% cap I'd tuned on
    gen6 kept energy out of every stuck run). Energy alone did not get runs up the shaft (19/15/16/17 rooms).

  ### Measuring
  - **Shaft walls retired as pass/fail gates** (shaft-climb, shaft-from-start): the old start save was a dying Samus,
    and the map row byte flips; all shaft numbers from Dec 3-4 before the fix are suspect.
  - **Quick 40M-frame room races replaced by the fork bench** for decisions; pre-shaft archive snapshots were too stuck
    (0/20), now trying rungs along gen6's route (0/16 so far, under autopsy).
  - **Full runs stopped:** gen5 (stalled at 86-89 rooms), gen6 (99 rooms, stalled at the missile door), gen7 (17
    rooms at chunk 0, the shaft coin flip).
- Dec 4: relearn the hoard list every 250 frames per place (was 50).
- Dec 4: no bespoke height heuristic from nudges (Josh's call).
- **(Dec 5) Parked: "room x ammo" places.** Audit idea: count a room as new when a save holding a listed spendable at
  its run-best amount first reaches it, so the main explorer itself chases armed climbs (no chain). Parked behind the
  chain-v3 relaunch; first cheap check = how many (room, >=5 missiles) cells gen13 chunk 0 + forks would have found.
- **Dec 7: slow-state places dropped at the offline check (not built into a run).** Room + slow-changing,
  player-caused bytes, bounded per room: about 760 bytes count as slow, and about 200 irrelevant persistent ones
  (object/block tables at $0500-$05C8, cartridge RAM) outrank missiles (186th), Kraid HP (260th) and energy, so
  bounding squeezes the resources to one bin; places explain only 0.33-0.56 of them. Code kept on branch slow-state
  (2a89d9c, 17682fa untested). Next: picture places (offline check), since the status bar shows the resources.
- **Dec 7: picture places dropped at the offline check.** A general rule finds the status bar exactly (pixels that
  stay put while the camera scrolls), but Kraid's HP is never drawn, so pictures explain only 0.03-0.10 of it once
  places are bounded per room; missiles survive only at 200 places per room and flip between runs (0.02 vs 0.55)
  at 100. Code: branch picture-places 4ccee8c. Leftover idea: read the status strip's tiles by identity (helps
  missiles, not Kraid).
- **Dec 7: "learn what matters" dropped at the offline check.** Per-room shallow trees predicting "descendants reach
  a new room" from RAM picked position/enemy-slot bytes (sometimes the clock), never Kraid HP; lost to the per-room
  base rate on the honest half-split test. Room progress can't reward beating Kraid (no new room), and at a red door
  it can only learn after something passes. The red door (5,7) wasn't testable (no DB with a tree on both sides).
  Branch learn-matters c3b66aa.
- **Dec 7: "no wasted damage" dropped before building (Josh: too specific, and it needs the hard-coded energy
  bytes).** It was: a hit ends the try unless the try pushed a deep counter. Results it was based on: hit-ends-try
  gave 25/26/40/55 rooms from Norfair vs plain 11.5 (death-traps-off control: 11 on all 8 seeds), but at Kraid it
  was far worse (0 kills, mean final HP 72 vs 29; 84% of tries in his room take a hit). Death traps stay (removing
  them lost rooms on every start). Branches no-damage, no-damage-kraid, no-death-trap kept for reference.
- **Lapse found Dec 7: recontextualization ("a new upgrade makes the whole map new") quietly weakened.** It was
  built Nov 25 as layers (climb.py: each acquisition starts a fresh exploration layer; layer 2 got Bombs and Kraid).
  When depth chains replaced layers, all pickups fed ONE shared chain archive as seeds, so a stronger save reaching a
  known room wasn't new there; this was never flagged. Being restored now (strength as part of the place, on the
  item-rooms branch).
- **Dec 7: forgotten ideas, surfaced for Josh (none built or decided).** (1) Graph-refinement places (WL /
  bisimulation over the archive graph), Josh's chosen direction on Dec 4 ("don't pivot unless exhaustively
  disproven"): only short offline probes ran, then it lapsed without being flagged. (2) Periodic review: relearns
  exist, but nothing re-checks given-up places, counters or item bytes. (3) Unusual + pushable: branch pushable-run,
  blocked on junk counters; the unusual-room filter was never tried against them. (4) The listen branch (game stops
  listening = dying), flagged since Dec 5, never raced. (5) Pure pixels / stitched world map places. (6) The
  milestone benchmark (frames from power-on to each milestone). (7) Sequential stopping for races; dissecting
  learned parts into rules.
- **Dec 7: parked with Josh's agreement, to try later: the general version of dead reckoning (one stitched map).**
  Paste every screen onto one canvas where it fits; a place is where the current screen fits. Walking is overlap
  with the last screen (no NES scroll read); after a door or death, find where the screen fits, and stay unsure
  while it fits in several spots. Replaces the jump threshold, settle wait, trusted looks and lost flag with one
  question. Not now: dead reckoning already tracks rooms well (48 for 45 real) and bosses/tanks are the bottleneck.
  Raise it at a second game or when a long run shows real drift; start with an offline test.

- **Dec 8: dropped as built: "record highs for spendables" (`--record-highs`, branch arrival-wall).** It never fired on
  energy: records are judged per room against the highest value seen there, so a weak save refilling is never a room
  high. The need behind it stands (nothing makes the explorer stock up where its tries mostly die); see FINDINGS
  "Kraid door wall, diagnosed" and "Record highs for spendables". Also parked the same night: the Kraid detector
  designs (unusual rooms v2, depth outlier), until a run reaches Kraid's room again.

- **Dec 8: dropped as a fix: "gain ground" for depth chains (branch arrival-wall 4c68314).** It works mechanically
  (chains ladder up on refills) but the ladders grow at the area entrance, where deaths respawn tries, and the door
  is no better (12 energy; no entry). The arrival wall at Kraid's door is still open; next direction is Josh's call
  (see the morning summary, Dec 8).

- **Dec 8: dropped: holding energy (alone or with missiles) in the chain as the answer to the Kraid health wall.** A
  pre-stated test refuted it: from armed, healthy saves inside Kraid's area no arm carried anything toward the door
  and 95-98% of kept saves sat below the hold. The healthy saves are stuck in the tank branch (acid room: 88% of
  tries die, 0 of 960 reach (22,7)). Also set aside until that exit is understood: the "restock trip" build.

- **Dec 9: dropped or parked, all with numbers in FINDINGS (Dec 9 entries).** (a) The --possessions item-set flag
  is not in gen19 and not the default: no gain shown in gen18, and at a red door it is at best no better. Its two
  repairs (branch possessions-log on the thinkpad: V1 "log growth is new" 68f2930, V2 "log count" c4b90a8) are
  unmerged: V1 passed its mark on weak evidence, V2 failed. (b) The give-up rule agreed for alternation ("stalled
  when no improvement for as long as the last improvement took, times k") is dropped: replayed on recorded Kraid
  fights it loses 11 of 11 kills for k up to 8, and a patient version that keeps the kills never fires. Alternation
  has no stall test now. (c) Rule R for the pushable detector (confirmed counter, never finished in one try, in a
  room where tries die) is dropped: the death-rate condition rejects Kraid on the test bed. (d) The generic pushable
  detector (pushable-v3/v4) is parked after three held-out failures (Kraid's door, the red door; it needs a counter
  in 3 rooms, adopts junk, arrives late). (e) Pinning a red door's hit counter as progress (branch pinned-counter,
  thinkpad) failed: slower than baseline with 5 missiles, no better with 6. Pinning Kraid's HP still works (4 of 4,
  twice) and stays a diagnostic only. (f) gen18 was stopped on my wrong reading that the flag caused its lag.

- **Dec 11: `--strength` not adopted (stays a flag on `core`).** At the Long Beam door it tied the random control and
  plain (1/12 each). Its carried weights never moved, and it only reorders saves inside a place, so it can't send the
  search to places that hold missiles. See FINDINGS "Phase B step 4". Waiting on your call about letting strength pick
  places too.

- **Dec 11: records as strength's reward is dropped (7d7256a, reverted in c55cc63).** Replayed offline, it taught the
  learner that fewer missiles is better (11 of 12 runs), because junk records pay while missiles are spent anywhere.
  Your door-as-boss idea needs a cleaner "I'm pushing something" signal than today's records.
- Dec 12: strength (strength.py, its 5 flags, the learners table, metroid rich_weights) and fade (--fade-power,
  --generation, run.py's stall count, the saves' generation column) removed (core 025024b), at Josh's call. Old run
  settings or bench.json with fade_power / --fade-power / --strength flags won't start on new code. Next to fold into
  the value: the map/records pool bandit, the productivity term, pushes.
- Dec 12: depth pushes removed (core 1b18535: Push, --depth, --patience, --push-better, push_front, death_trap), at
  Josh's call to cut legacy systems. Every m2race arm already ran --depth 0, so today's runs choose exactly as before.
  This goes against the standing depth-first prior: from here, depth must come from the learned value (it already
  put 99.8% of its top saves past the shaft in V6). Old settings with --depth flags won't start on new code.
- Dec 12: the map/records pool split and the productivity term removed, the value always on and counting moving
  records (core 86758f4, merged after m4race: not clearly worse, 4/6 vs 3/6 reached 40 rooms; km4 Kraid tie). Also
  84b4e25 (record measures counted by values reached), unit-tested and replayed offline, not raced. --value is gone:
  old settings passing it won't start.

- **Dec 13: weight-arms branch parked (m8race null).** --finds-map-only, --measure-momentum 0 and --room-share didn't
  beat current choice on forks from 3 stuck-at-shaft archives (FINDINGS "m8race"). Core is unchanged; the flags live
  only on branch weight-arms. Leaning right but unproven: map-only finds and no records ** 2 (13/18 vs 10/18 each).
- **Dec 13: --value-only parked, --value-context not merged (m10race).** The value alone (hand terms only as its
  inputs) was clearly worse: 1 of 8 runs reached 40 rooms vs 7 of 8, with ~90% of tries from the start corridor. The
  value reading hand terms beside the hand formula (--value-context) tied plain. Both flags live only on branches
  value-context and kept-context (which also has two fixes: kept saves' context, and a per-pick slowdown). Core is
  unchanged. "Move the hand terms into the value" isn't dropped, but the value can't replace "divide by saves at the
  place" as it is: it scores a try, not a place.
- **Dec 13: m11race, the learned value alone (--value-context --value-only, place share kept) not shown sooner than
  the hand formula (p 0.123; 8/8 vs 6/8 out of the first shaft).** Not merged; flags stay temporary. Both arms go
  into the 3-hour depth shake-down instead of another first-shaft race.
- **Dec 14: five settled options deleted on branch reorg (216ad8b; Josh's call during the codebase review).**
  --value-context and --value-only (m10: tied / clearly worse; m11: not shown), --kit and --kit-tilt (ar2, ar3: no
  more arrivals at the red door; note "rank tilt does carry missiles up the climb" stood, and the running lk1 race still
  uses --kit-tilt 3 in every arm), --value-data (collection done). --value-shuffled stays as a permanent placebo tool.
  If any idea comes back, it starts from the old branches, not from flags.
- **Dec 14: --kind-by look dropped as a candidate (lk1: 0/7 arrivals vs 1/8, 2-3x the saves, a third slower, 2x the
  memory).** The kind slot in the game profile stays (default: all alike). The flag stays on reorg until the flag
  cleanup (step 3) removes it with --ucb's verdict.
- **Dec 15 correction: deleting --kit-tilt lost the climb.** On reorg (no tilt), ph1's forks topped out at map row 7-9
  and never reached the red-door corridor (row 5); tilted forks (ar3, lk1) reached rows 3-5. The tilt worked on the
  climb but named the missile byte by hand (--kit 4217) in every bench since Dec 13: a hand Metroid fact that should
  have stayed a one-off diagnostic. Direction (Josh): the learned value should learn hoarding itself (a prior is fine);
  the value's one-try-ahead target under --ucb (discount 0, my choice, unflagged) can't see it and gets its horizon back.
- **Dec 15 ~01:20 correction of the correction: the tilt was not the climb; UCB's one-try value is the stall.** Highest
  row reached on column 11 (door corridor row 5): ar2 C (no tilt, no --ucb, value discount 0.95) 2,3,4,4,5,9; ph1 U
  (no tilt, --ucb, discount 0) 5,5,6,7,7,7,8,10. The audit (Dec 15 ~01:00) flagged the confound. The ~01:00 entry above
  blamed deleting the tilt; that was wrong. --kit stays deleted (a hand byte).
- **Dec 15: --swarm dropped (qb1: 7/24 vs 12/24 from corridor starts); --push parked on branch push (qb1 tie 11-12/24;
  ph1 runs never reached the corridor).** Push may help carry refills once runs reach the door; retest then.

- **Dec 15 (~10:00): dropped metroid.ammo_companion and --ammo-novelty (branch no-ammo-rule 's head; ammo-novelty
  a82a6b1 parked).** Josh: the companion rule ("ammo filled in a pickup freeze to the same value as a gained byte") is
  too specific and cheating, and sees only the first missile pickup (enemy drops refill with no freeze). A1 (which
  rested on it) stopped; it had stalled anyway (armed best climb row 13). Missiles still make the hoard list unforced.

- **Dec 15 (~20:00): dropped --value-era and --quiet-inputs (branch prune-flags).** Era: held-out deviance -43% on
  unseen cells (its "as of now" prediction breaks the value's scale) and the full arm with it went 0/3 in rk2's grid 3;
  quiet inputs: about neutral held out. Josh: prune the trivial flags.
- **Dec 15 night: 64 px default reverted to 16 px** (your call, undone on evidence). From power-on, same code and
  seed, ~85M frames: 64 px 15 rooms vs 16 px 42; V1/W1 stuck in the first corridor at 64 px. --place-grain stays
  for experiments. Also stopped: V1, W1 (64 px), K1, U1, K0 (void: look-ahead bug).
- **Dec 16 ~21:30: --record-refills dropped as a direction** (Josh picked option 2, refill mid-fight). Built and benched
  (plain 2/4 kills vs refills 1/4), and 200 random tries in Kraid's room never raised Samus's energy: there is nothing
  to refill from there. Options 1 (more tanks) and 3 (less damage, partly already in keep.beats) remain.

## Open audit items (re-show until done or dropped)
- Shuffled-value placebo on the Kraid bench (asked in 2 audits).
- Crossing chance vs try length from armed door saves (Dec 17 audit).
- Q4 honest-arrival door+fight bench (Dec 17 audit).
- forkbench: fail value arms whose saved model didn't load; grading helper that requires a run.
- replay.prior's dropped-model message into metrics.
- **Approved but never canonized (found Dec 17 ~04:00):** --value-narrow (Josh: "yeah do that") and --value-full
  ("softening noise is literally just masking a problem") were built as off-by-default flags; Q2/Q3/Q4 ran without
  both. --keep-saves 250000 is still a hardcoded keep count Josh rejected; fixed log_thin is to replace it. Dec 13
  "move choice's hand terms into the value" not started. Plan: narrow + full into the real-value refit test, then
  always on; fixed log_thin replaces --keep-saves; hand terms after the value passes a placebo. Guard: a check listing
  every remaining option with its ACK status.
- **Dec 17 ~07:40: parked after offline tests.** (1) Smarter button pressing (drawing tries like past winners): ~1.2x
  at best; inherited styles show no benefit. (2) Lineage credit (value target by one backward pass): no clear win over
  today's bootstrap on S2. Both reports in reports/. Still open from them: "background tiles changed while the camera
  stood still" as a find (marks mid-sequence saves), and whether the bootstrap's onward term hurts under the rarity
  scorecard (one-step predicted later return better in 13/14 cutoffs).
- **Dec 17 10:50 MST: Q4 (old recipe, hands-off, in Kraid's room since 2.0B) stopped by hand at ~3.4B frames.** Its
  saves in his room hold at most 27 energy and never got Kraid below 86 HP; the slot went to the --stronger-finds
  race. Its facts are kept at unit:/dev/shm/pw1/Q4.sqlite and ~/forkq4/bench.sqlite.
- **Dec 17 ~11:15 MST: direction change (Josh): capability first.** Collect items and tanks (true items and resource
  upgrades) before grinding Kraid. Stopped as not serving it: the fight race from Q4's Kraid-room snapshot (7 of 12
  forks done, 0 kills in any arm) and NV2 (laptop, slow seed, 117 rooms at chunk 15). Kept: NV1 (unit, fixed value
  from power-on) as the same-code control for the item reward, though it missed its "bombs by 1.2B" rule (it has Long
  Beam, not bombs); the --stronger-finds race (half done) to its end. Parked: more Kraid-arrival work.
- **Dec 17 11:45 MST: the --stronger-finds race (unit) died at 11:31, OOM-killed at its 18G cap** (two forks of Q4's
  4.4M-save archive at once, ~9G each; the same mistake killed the thinkpad fight race). No fork finished, no result.
  Not rerun alone: --stronger-finds becomes one arm of the capability screening race. Early reading from its fit
  lines only: with the flag, energy (263) and missiles (4217) became top value inputs; stronger-only tries were many
  (~3,000 per fit) with mean target 13.3 vs 3.9 for record-only tries (swamping risk).
- **Dec 17 ~22:00 MST: open audit items closed.** Dropped as overtaken by capability-first: the Kraid shuffled-value
  bench (done: 2/6 vs 2/6), crossing chance vs try length (done), the Q4 honest-arrival fight bench (stopped: 0 kills
  in 7 forks). Still open: forkbench failing value arms whose saved model didn't load; one grading helper that lists
  every fork; replay.prior's dropped-model message in metrics. New: any score not named before a run is labelled
  "exploratory" in FINDINGS (two score swaps on Dec 17).
- **Dec 17 ~24:00 MST: PF2 stopped by hand at ~450M frames** (hands-off, pair freshness, seed 9; 5 of 46 nodes). A
  second seed of a demonstration; its unit slot runs strength arms (stage 3b: power-1 pair freshness +
  --acquisition-finds, and + --stronger-finds too). PF1 continues.
- **Parked, not forgotten (Josh, Dec 18): the game's pickup-history bytes count as item entries.** They dilute
  --pair-fresh (each pickup or opened door makes its holder fresh map-wide; a perfect filter is worth ~4x for a new
  item's holders right after the pickup). Not pure junk: they are what makes a 2nd tank or missile pack count as
  something new. Proper fix: count how much of each thing a save holds (levels), then ignore the bookkeeping; needs a
  general way to recognise it (four criteria tried, none clean: reports/pair-entries.md). Revisit after the strength
  question.
- **Open for Josh (Dec 18): --give-up was raced on the wrong streak.** The live dry streak resets on an old place
  reached with a new item set and on every relist of item entries (11% of Q4's tries from groups 1,000+ dry) while
  its offline case counted streaks with no new map place at all (36-60%). Fixing the definition changes what the
  switch means; then re-screen offline.
- **Noted for later (Josh, Dec 18): pickup worth should be learned, not rarity.** Today a find's worth is its kind's
  surprise (and, for carried supplies, the amount as a share of the most held): dynamic but a stand-in for usefulness.
  The learned form exists in principle (a try is paid a share of the value of the best save it leaves), but the value
  has no evidence that health pays (finds per try don't rise with energy; a dying try keeps its pay). Plan: the
  explicit supplies rule (--stronger-finds, amount-sized, Josh approved Dec 18) as a starter; once healthy lineages
  visibly find more, test switching it off in a mature run: if the value keeps favouring healthy saves, delete the
  rule. Sooner option: weight each supply by how strongly the value's predictions depend on it, re-measured per fit.
- **Dec 18 ~06:30 MST: PF3 stopped by hand** (hands-off, pair freshness + --acquisition-finds, ~400M frames, 5 of 46
  nodes) to give its unit slot to SC1 (supplies carried). The item/tank reward is still untested from power-on.

- 3 v 3 hands-off test of pair freshness (rule vs no rule, 3 seeds each, nodes at 0.5/1.0/1.5B) was DROPPED, not
  finished: PF2 stopped ~450M, PF3 changed arm, SC1 adds the supplies rule, PF1 stopped at 1,255M. NR1 (no rule) still
  runs alone. Replaced by fork tests from frozen archives (pf1stall). Re-show until acknowledged.
- Dec 18: deleted --bucket-share, --kit-share, --outranked, --dry-context, --kit-context, --give-up(-shuffled) (all null). If give-up is revived, its scale comes from the run's own dry spells (how long spells that ended in a find lasted), not a typed C.
- Dec 18: --fresh-when-more (branch fresh-when-more 1d19b95) tested null from pf1stall; not merged; the CG1/CN1/CG2
  power-on runs pin that commit with the option off. Delete the branch after those runs.
- Dec 18: CG1/CG2 use --place-grain 4, which lost twice before (Dec 15, Dec 16); I relaunched it without checking.
  Kept while CG1 keeps pace with CN1; win rule: both CG runs beat the best grain-1 run at 0.5B frames.
- Dec 18 (audit): ~35 stale branches (autochain-heads 52, long-lived 18, merge-study 16 ...) still owe a merge-or-delete
  pass with a line here each.
- Dec 18: deleted branches screen-share, block-tries, fresh-when-more (all null; screen-share and block-tries v1 also had
  the record-grouping bug, block-tries v2 tested clean and null). If revived: share rules must use the choice groups
  place_shares uses (one helper) and keep record saves' total share unchanged unless that's the point.
- Dec 18: deleted --ucb, --debt-share, --debt-context, --stronger-finds, --steep-finds, --record-budget and the kit
  report lines (cleanup-choice: choice.py 549 -> 293 lines, finds.py and groups.py split out, share-rule registry
  test). Kept: --pair-fresh (to be decided after items-first best-save), --acquisition-finds (power-on test owed).

## Dec 19 ~08:30 MST — dropped tonight (show Josh until acknowledged)
- --coarse-records (doubling steps), --earned-records, --few-per-place, --effort-records (Josh's idea; Ridley results were
  noise, but no corridor gain) — none kept the corridor gain without a fight loss. Tag archive/hypo-keep.
- --value-keep (two versions: per-try-noise bar; standard-error bar + re-judging) — too cautious, corridor never crossed
  (~40K live at best). Tags archive/value-keep, archive/value-keep-se. Idea parked: per-pair gap uncertainty (ensemble).
- --moving-records (records only for "moving" measures, MOVING = 2 typed) — corridor 1/6. Lives on cap-sweep, not merged.
- Corridor-bench approach for ranking keep rules: kept, but Ridley bench needs 8+ seeds to be a guard.
- Merged branches deleted on github: bare-ward, light-checkpoints, review-fixes-dec19, progress-boss-kills, process-guards-dec19.

## Dec 19 ~17:00 MST — parked (show Josh until acknowledged)
- Finding secret passages (hidden breakable walls: Varia, lower Norfair walls). The tile-change signal works but random
  play never breaks these walls, so a reward alone can't find them. Parked because what Metroid misses there is optional;
  it comes back for Zelda (bombable walls everywhere). Lead: if interior thinning works, edge saves sit against walls —
  spend some tries there on unusual actions, with tile changes as the payoff.
- Dec 20 correction: "random play never breaks the hidden walls" was wrong at full-run scale — OR3 got Varia (4.1B) and
  Screw Attack (5.4B) behind them. They are slow, not unreachable; the secret-passage item stays parked.
- Dec 20: dropped the secret-wall probe (Josh: not worth doing) — OR3 broke the Varia and Screw Attack walls on its own.

## Dec 21: complexity review, what was deleted, and a verdict on every branch (show Josh until acknowledged)

Review: /home/josh/metroid-work/reports/complexity-dec21.md. Each deletion leaves the default explorer unchanged (refA the same).

- **Deleted --fight-progress** (Josh, Dec 21, after seeing both sides: "Yeah let's delete it"). It let a save that had hurt a boss stay
  beside a healthier one.
  - For it: with the learned value (since retired), 4 of 6 Kraid kills v 0 of 6 without, at 3M frames, and 4 of 6 again in a faster
    version (FINDINGS "Fight progress in the keep order", "Fast fight progress").
  - Against it: with today's chooser, 0 of 6 at 3M frames, and 4 of 8 v 2 of 9 at 10M, "no arm proven better" (FINDINGS audit Dec 20
    afternoon, "Kraid is a budget and attention question"). F4 killed Kraid without it.
  - Its cost: about a third of the speed on a big archive (21.0K v 57.3K frames/s), and its bugs: an entry per room that stalled F2 at
    ~500 frames/s, timers listed instead of Kraid's health, rooms forgotten at a chunk's end, an import kept by the wrong rule.
  - Tag fight-progress-last is the last main commit with it. The suite can duel that tag against main. A win there would bring back the
    idea, not necessarily this code.
  - F2 and F3 used it: this code refuses to resume, fork or import them, and says to use the commit they ran on.
- **Deleted --log-thin.** It deleted 80% of the armed door saves, and the fixed version erased the value race's gain (FINDINGS Dec
  17). This ends the Dec 17 plan above that it would replace --keep-saves; one save per line of item sets does that job now.
- **Deleted --item-places.** 0 of 2 at the lava corridor, and a resume broke on it (FINDINGS Dec 19).
- **Deleted as unused:** checks/kraid_race.py (go_explore refuses the way it resumes), kraid_lib.py, rebase_seed.py, and jax and ROCm.

**Branches not merged. None of these is deleted.** (Dec 22: the rejected and parked ones now are, each kept as a tag archive/<branch>.)

Live (6):
- lean, suite: started today (storage format; central benchmark suite).
- keep-at-rest: judged next by the central suite (FINDINGS "newest-half smoke" entry; guard stopped at 3 of 10 pairs).
- newest-half: contains keep-at-rest; one smoke seed, not raced (FINDINGS "--newest-half: built").
- --proven-health (branch proven-health-2, raced at ed62602; proven-health-cases has it on the main of Dec 23 with two new suite cases): WON strong-toward-kraid 67-4, no bad spot, not merged: --keep-unmatched, which keeps P4's Ridley kill as well and also mends Kraid's lift, is to take its place. If that one fails its race, this is ready (FINDINGS "--proven-health", Dec 23).
- settled-health: raced even (34-33). Folded into --proven-first (branch proven-health), not merged; the old branch needn't be.
- --proven-first: PARKED, never raced. Fails two of its own bars offline, and its branch calls the old judge, since deleted. The dying-save fix (settled-health) is parked with it: right, but even in play (FINDINGS "The keep rule: junk").
- --extra-saves (keeping a second save per supply): DROPPED. Lost its race 34-49, and 2-5 on another run's row 7 (FINDINGS "--extra-saves: DROPPED"). Branch extra-saves (f304320) stays unmerged for reading.
- vouched-stays: keeps the statue flags on the item list (FINDINGS "DIAGNOSTIC scout"); tested, not raced.

No verdict yet (2):
- share-focus: --findrate, --drop-outdated and --line-age. One round, "no arm is rejected" (FINDINGS "Share race, round 1 only").
  Also has two useful grading logs (rooms.jsonl, tries by milestone) worth merging alone.
- thin-variants: --thin-visited passed its declared rule at 8 px, in a batch the suite's reanalysis doesn't trust (FINDINGS "Two
  finished races nobody wrote up"). Worth more only if 8 px wins; place size is undecided.

Rejected (13):
- kraid-trigger (--busy-rooms): 0 of 2 kills v 1 of 1 plain, 1.2x the hits against a bar of 1.5x (same entry).
- room-rarity: "Verdict: not kept" (FINDINGS "--room-rarity race").
- generic-start: lost race 2 to main (its own last commit; audit Dec 21 mid-morning).
- genstart-noloop: an arm of that race, marked "never merge".
- valley: temporary arms; momentum and newest 0 of 5 each, stalled 2 of 3, none separable (FINDINGS "Kraid is a budget ...").
- fight-records: missed its bar, "not adopted" (FINDINGS "New default on main").
- best-per-place: null on 4 seeds (FINDINGS "Best-per-place E").
- records-per-try: hurt one seed badly (18 rooms v 83); record saves are deleted now (FINDINGS "Record machinery deleted").
- swarm: 7/24 v 12/24 (this file, Dec 15).
- ammo-novelty: too tied to one game (this file, Dec 15).
- weight-arms: null (this file, Dec 13).
- value-rank: Kraid tie, 63 v 63.5 HP (reports/value-rank/PLAN.md), and its learned value is retired.
- closeness: unfinished, built on depth chains, which were removed Dec 12 (this file).

Parked (1):
- push: tied 11-12/24; "may help carry refills once runs reach the door" (this file, Dec 15).

Superseded, their useful part is on main (7):
- lost-look-responds: contained in generic-start.
- fresh-line: contained in share-focus.
- fight-progress: replaced by fast-fight-progress; the option is deleted.
- item-trap-fix: built in as a37a9df.
- place-size: --place-grain fractions merged as 702f3ef.
- supply-probe: grew into supplies.py.
- value-data: collected data for the retired value (this file, Dec 14).

Diagnostic (1):
- diag-gear-items: names a byte range by hand, marked "never merge".

**Merged branches deleted from github (66, Josh's OK, Dec 21).** Each was checked to be inside main right before it was deleted. The name
and its last commit; `git branch <name> <commit>` brings one back:

  audit-fixes 80451ce42, cap-sweep 24437dafb, capability 3118baaf8, chain-v4 518314593, cleanup-choice 88bca2f39,
  cleanup-dec17 6f6a054de, compact-fork 892d6923e, core 2ba1c83f1, decisions 9c445c45b, delete-records-dec20
  237c78a27, drop-fight-progress 5afbbc9ef, f2-speed 2f7ef4c1d, fast-fight-progress 232d2339c, fast-tests bf2687f69,
  find-weights 6f963b34b, gear-judge 6ed118d0c, give-up-fair fb1ecd958, glossary 78f85407c, guards 277f24bab,
  guards-dec20 657204bee, item-trap-builtin 4d769e391, item-trap-guard 10353a1a0, kept-context ddc06011a, kit-debt
  2345da027, kit-rank d136b2bb8, kit-tilt ed15d69e5, live-saves-memory 138aeb6fc, log-thin 03522226c, main-edit
  7798a2260, measured 74ef9f2b9, monotone-prior fcdc0ede9, narrow-value 50b6b6c21, no-ammo-rule 454d62331,
  one-per-place-default a30d34775, options 2037d8c96, other-games 9ab4f0740, pair-fresh 078148a83, perf 9c6860dff,
  pick-log 0baac1fd6, place-thin 44551c1a1, prefer-young fe8923ec2, prune-flags 88cb3b33b, quiet-records ca7e2c6e8,
  record-budget c8870baed, record-refills e845a86e5, reorg 93039b306, replay-snapshot a214e66e1, retire-value
  e891aecdf, review-dec18 5ac90f4f4, review-dec20 d8efbfbf4, review-fixes-dec20 cb2e1c694, robust-keep ba8f61160,
  room-share eb94f8268, stronger-finds 45e20ea3b, supplies-carried a754a4973, supply-probe-startup 2f16ed52f,
  supply-rules c29f23fed, tidy e97eea700, ucb 91c4e0fc2, value-age f32f0b957, value-context 0e5a64380, value-context2
  b1683ec69, value-fix d7bccf39d, value-inputs 91fea8b61, value-model afeacdc59, value-slim b9dd4a0d8

**Josh's decisions on the review (Dec 21):**
- --refill-prior becomes the default if the suite shows it helps or does no clear harm, Zelda and SMB included.
- --pair-fresh (with --pair-power), --gear-items, --item-age, --place-tries, --plain-tries, --thin-interior and --keep-by: the suite decides each, then
  keep or delete.
- Split go_explore.py and explorers.py, and name the hoard list's parts after his three kinds (items, markers, supplies): yes, after the
  speed and storage work lands.
- Runs from before Dec 19 can no longer be resumed, forked or replayed by new code (done Dec 22): one message says to use the commit they
  ran on. Their facts stay readable by SQL and the viewer, and --start-saves still imports their saves. OR3's rule (one healthiest save per
  place) stays. OR3 and F1 were replayed whole on this code; F1 gave its recorded fingerprint.
- Rejected, superseded and live branches stay, and so do all tags. (Dec 22, changed: 119 merged, rejected or parked branches are deleted and kept as
  tags; `git branch <name> archive/<name>` brings one back.)

**Dropped Dec 22 (aim):** --unfinished-rooms, "others got further in this room than I have". It helps an item set walking ground others know, and has
nothing to say at 32 of 62 walls. Also dropped: ranking rooms by map edges, dead ends, few tries, work to reach, recent finds, and turns for item sets
(FINDINGS "Aim: no room rule gets near 10x").

**Dropped Dec 22 (aim):** --half-young, half the tries by young saves and half by today's rule: missed its written marks (FINDINGS "Young saves live").

**Closed Dec 22: aim by choice rule.** No room rule, item-set rule or mix of rules came near 10x; the hindsight ceiling is under 3x (FINDINGS "Aim by rule
closed"). Young saves stays with the suite as a modest candidate.

**Dropped Dec 22 (aim):** --young-saves, both powers. Quick suite races against main: 6-11 and 11-8 on the cases that decide, 8-6 and 9-10 on the other Metroid
walls. Ties, so no full race (the rule was set before). It also halved the share at the front of the first shaft. Branch `aim` kept.

**Dropped Dec 22 (aim):** the what-if probe (edit up supplies, see which stuck room opens) as a way to pick rooms: 0 of 8 held-out walls. Parked, not dropped: using it only to list doors that need a supply the saves there lack, which worked at
P1's Bombs door (FINDINGS "What-if probe").

**Dropped Dec 22 (aim):** room rarity (rare sprites, tiles, sounds, or what changes when buttons are pressed) as a way to find the right stuck room: 0 of 8 held-out walls. It does pick out boss rooms (Kraid, Ridley). Branch `room-rarity` kept. This
closes "find the right stuck room" for now (FINDINGS "Rare on screen").

**Dropped Dec 22 (item sets):** fewer changes starting a new item set (list changes don't, real gear only, first-time things only, must earn it, inherit the parent's tries). Best held-out 1.08x against a mark of 2x, and 1.03-1.11x
even in hindsight. Nothing built. Leftover, not a speed-up: relearning the item list renames whole lines, which look like new item sets (FINDINGS "Fewer item sets").

**Dec 22 (right map), not merged, all off by default:** `--mend-map` (branch zelda-places): cures Zelda's false copies at 60M frames but is **not safe over long runs** (an earlier version's map fell apart after 350M; the
cause, Zelda's warp stairs, is unhandled). `--near-snaps` (branch near-snaps): cures Kraid's Lair being mapped twice, with no gain and no loss over five seeds. For Josh: main still maps Kraid's Lair twice; making
--near-snaps the default would buy a right map, not speed. refA is unchanged with it off; the full tests haven't been run on it, and on by default it needs a new reference (FINDINGS "A tidier map isn't faster by itself").

**Parked Dec 22 (right map):** `--map-layers` (branch map-layers) fails its marks, but held 1.2-1.3x main's true ground in four runs of four, noticed afterwards. Handed to the position agent; needs fresh seeds.
A map that heals (doubt the far sighting, not the look; move the try when several known looks agree) is described in the report, unbuilt.

**Dropped Dec 22 (right map):** placing every known screen by its picture and one learned byte, without dead reckoning (54-83% false in Metroid). **Never run:** `--fade-tries`, `--swap-equals` (branch right-map-reach): built to
explain a loss that five seeds didn't confirm.

**Not built in, Dec 22 (borrowed habits):** `--borrow-habits`, `--even-draw` and the mended version `--lend-once --lend-even` (branch lend-even-main, 2da34cc). The mended one is better on average over 17 spots and
opens red doors 26 v 1, but loses at Ridley (about 0.7x) and went 7 v 16 from Metroid's power-on, which failed the rule set beforehand by one duel. The first two stay on main, off by default, while P2 runs with them;
their deletion is decided Dec 23. Come back to it if a run stalls at a red door (FINDINGS "Verdict on --lend-even").

**Dropped Dec 23 (aim):** calls for help (on a coin flip, start from the nearest stronger save back along the picked save's line). 3x better in a pretend world, but on P1's real archive it sends 0.002-0.019% of tries to the strong saves at (15,6),
where 0.3% was the mark: the nearest stronger save stands right beside the front. Never built into the explorer (FINDINGS "Calls for help on real archives").

**Deleted Dec 23 (Josh: yes):** `--pair-fresh`, `--pair-power`, `--thin-interior`, `--place-tries` and `--keep-by`, never raced in the suite. The code as it was: c8a1477.

**Dropped Dec 23 (errands), two side ideas:** turns over kinds (item sets) first, which doesn't bring tries to the Ice front (0-0.18% where 0.3% was the mark) and costs the Kraid front two thirds; and "a byte that rises only together with a commoner one is junk", which removes no kind and would drop both boss flags.
**Parked:** refilling energy as an errand of its own; "rest near the front" was that, and failed. Errands themselves are alive: they passed their first test (FINDINGS "Errands get strong Kraid-dead saves out").

**Held Dec 23 (errands on F4):** after one valid seed an arm (errands 0 of 1, plain small world 1 of 1), for the new test tools. It goes on through `trial`, once a small world no longer asks the supply judge again. Not dropped. The placebo waits until errands pass there. FINDINGS "Errands on a second history (F4)".

**To confirm, Dec 25 (Josh): goals steer by a share of the tries, trips go.** A goal gets up to a third of the crowd's tries, from saves that hold what it needs, nearest first (branch goal-list). First looks lean its way; the old form stays on main until the new one has done its job in a long run. **Lost with trips: "goal, then backward".** If nobody holds what a goal needs, she only waits; getting it doesn't become a goal. Smallest form to bring it back: "hold it" becomes a goal of its own. Not built.

**Dropped Dec 25 (main):** playing a try's quiet steps in Rust. 1.06x on whole Metroid runs for a lot of code; kept as branch whole-try 7f65cc81 (FINDINGS).

**Dropped Dec 25 (main): the dreams' rebuild (branch dream-sure).** Many changes at once, 0 of 5 in the little game. Started over from the form that won 7 of 7, one mend at a time (branch dream-mend).

**Parked Dec 25 (main): finding counters that go up by "what adds up".** All four marks missed: it names something in 18 of 20 ordinary rooms and misses the Zebetites and Mother Brain. Come back once she fires missiles by a learned action there, or to give dreams an order to ask in (FINDINGS).

**Settled Dec 25: a default that went in on a condition that wasn't met.** Since Dec 23 (83388742) a place keeps the save whose item counter stands higher (say, more missile room) when items are otherwise the same. Josh said yes "if its harm check is clean". It kept 18 of 18 Ridley kills where the old rule kept 0 of 28, and showed no harm at five other spots; but at Kraid it won 7 of 22 against another rule (9 of 19 against main), which missed its mark, and Josh wasn't told. **Josh, Dec 25, 13:01, knowing this: "It's a good rule." It stays.**

**Seen in the audit, Dec 25:** 737a423d (Dec 24) a game doesn't count as beaten while any one button still does something.

**Josh, Dec 25, midday:** trips go, a goal gets its share of the tries: yes ("the idea is interesting enough to me to revisit if we learn as we go that the new way isn't sufficient"). Support for very old runs goes once the useful starts are converted: yes. The whole in Rust, after simplifying: yes, whatever the speed-up, for safety checks and correctness. Free play, goals and dreaming a third each: yes. Seen: Zelda's position from the game's own bytes, ROMs as machine code, the first Rust, and the ideas dropped on Dec 23 to 25 (quiet steps in Rust, the dreams' rebuild, counters that add up, work songs, resting near a front).

**Dropped Dec 25, 15:50 (Josh's yes): the trip planner is out of main (8e0ec869).** Gone: the option `--goals`, seven files (goals, asking, cards, plan, roads, trips, stand) and all that lived only for them. 2,832 lines fewer: 1,304 of the program, 1,528 of tests; 29,158 are left. Without `--goals` she plays as before: refA and refB unchanged. **What no longer works:** going on with a run that was played with `--goals` (one line says so and names 9e510fdd, the last commit that can); forks, starts and new runs from such a run while live saves stand where its trips put them; printing a stored run's plan. **What still works:** reading those runs in the viewer and the tools, and asking a stored run what a wall needs (`stored_dreams.py`). Asking no longer goes on from an earlier asking of the same room: only the goals did that.
