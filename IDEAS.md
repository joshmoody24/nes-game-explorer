# Ideas

Every live idea has one line here: whose, where it stands, what comes next. (J) = Josh's. Dropped ones go to ACK.md with the reason, and one
of Josh's isn't dropped before he has seen what was and wasn't tested. Whoever finishes a test updates its line; the auditor checks the list.
Numbers and reports are in FINDINGS.

## Being tested now (Dec 23, 14:00)

| idea | in one sentence | stands | next |
|---|---|---|---|
| Errands (J: locks, keys, a map with costs) | the nearest strong enough save goes to a room its kind never reached | small world: 3 of 3 v 0 of 3 on the run it was made on; behind the plain world on F4, one seed each | judged in whole runs (J): a coin inside one run, served against held; small worlds only check parts |
| Who is kept at a place | at Kraid's lift 55 energy and 82 missiles lose to 3 energy, for 5 missiles of room | keeping the strong ones as extras: awake they win the pretend lift 200 of 200 and cost up to 1.9x elsewhere; for errands only, 15 of 200. --proven-health won strong-toward-kraid 50 v 1 | judge every gain by its share of what she had (no extras needed), Ridley's kill beside the lift; errands that pick the room first |
| Dreaming (J) | lend a thing in a throwaway world, with even button odds so it gets used, and see which places nobody ever reached it opens | Bombs: 16 of 22 clean locks. Red doors: 16 of 16 on fresh seeds (own buttons 11, nothing lent 0); whole dreams name the doors and almost nothing else. High Jump 4 of 20 and Zelda's bombs 3 of 10: both missed their marks, though four Zelda caves nobody had saved in opened. Not shown: that a run gets further | Zelda with a map that tells a cave from the screen above it; more tries where a jump is hard; turns first, then depth; then a real run, a coin for each named room (~/metroid-work/dreams/MARKS.md 9) |
| Dreaming "more" (J) | lend energy in steps: does this place ask for more of something? | speaks up within 100 tries, but also where energy isn't the answer (mark missed); the size tells, noticed afterwards: x4 at Kraid, +30% in the lava, +7% at the bombed floor | a rule by size, own marks, walls it wasn't seen on |
| Ranked dreams (J) | a dream gives a value and how sure it is, not a yes or no, so errands can take the best per try first | every room has had its turns now and it misses its marks again, 4 starts, 2 seeds: openings mostly come above the placebo (not in F1), but 2 locks of the 3 asked are in the first five; no common unit for "opens" and "more" | errands could take the named rooms as a plain list; a value that doesn't sink because a lock opened late |
| When to dream, and about what (J) | dream only about areas that are unusual and also stuck? | tested on 8 locks: stuck 0.55, unusual 0.35, both 0.46 (0.5 = random), none passes; keeping only the unusual half would lose 3 of 8, the bombed floor looks ordinary. On new ground unusual just misses again (its first half gives 86-89%). When: at each first new item, 7-11 a run, 1.4-2.3% of its frames. NOT dropped | unusual as an order, never a filter, on items and starts it wasn't seen on |
| Actions (J) | "use item X", or any wanted change, as a learned piece of buttons | learned by itself, from power-on too: "B if missiles are on, else SELECT, B" (--learn-skills, off). It now asks what a shot damages, told nothing: as good as the hand-written rule at the red door in 44 of 45 learnings on three starts. NOT MET: energy still gets a wrong action in 5 of 100, F4 none in 4 of 15. From OR3's whole archive (longer tries on) all 12 forks pass the Bombs' door within 7M frames, the action after 0.5M in the middle, its buttons apart 1.6M: can't say, leans to the action. Away from doors it wastes 4-5x the missiles | the wrong energy action; then press it only where something has health, which would take away the waste (or let a trip call it: "fire here"). tries-last-on waits for keep-going, which may replace it |
| If it's working, keep doing it | while something is losing health, don't let go of the button; when an action has just done something, the try's clock starts again | 45 kills of Kraid replayed: nearly all are one try that taps fire beside him for ~7 s without a break; near-winners had the same energy, spot and button, but half the row (86 hits v 45). At red doors the clock that starts again gives 4-6.5x the passes a frame (single tries). About 30x fewer tries a kill in one small tuning run, not confirmed | fresh starts, then `trial`; Ridley, Mother Brain, a Zelda boss by the same rule |
| Ask a wall what it needs, by changing memory (J) | stand at a wall, change random halves of the bytes she carries in throwaway copies, shrink each try that got through to what it needed | works on bomb walls never asked before: 5 of 5, three of them Zelda's, 1-7 minutes a wall, amounts and pairs included (F1's red door: 5 missiles). Missiles, energy and keys only on walls it was built on. At P1's late front it named only false answers: the lift, a block that overwrites memory | judge new ground by the run's own map, not the game's room number; "could she bring it here?" as a step; then P1's and F4's fronts again (~/metroid-work/ask-walls/HANDOVER.md) |
| Made against still held | each chunk says what a run made and what it still has: "Ridley kills: 77 made, 3 held" | most recent wins just stopped a run from losing what it had, each found late and by hand | being built; must flag the known losses on stored runs |
| `trial`: one way to run an experiment (J: 10x at testing ideas) | a rehearsal of minutes refuses a test that couldn't answer; then rounds with an honest stop | one change at a time, with it against without it: rehearsal and rounds work | whole runs with the coin tossed inside (J); sides that differ in their start (dreams) |
| Position from the game's own bytes (J) | places come from where the game says you are | a run is given the bytes at its start and keeps them (--game-position stored); saves are never filed again; about no CPU on the same tries. Older code: Zelda 31 dungeon rooms v 8, one pair. A young run's bytes can be wrong without a sign, so no run finds its own yet | the long Zelda run (plan: ~/metroid-work/position-simple/LONG-RUN.md), then the behaviour (J: yes); a test of the bytes a run can trust, for a game nobody has played |
| --odd-tries | half the tries keep their habits, a quarter hold one button, a quarter are random | the 1.33x in normal play rests mostly on passes nobody can check. Played again: not twice as slow at the Lost Woods (20 v 16); first shaft (5 v 2) and lava (1 v 1) unknown. Aimed at Ridley about 2x slower, not shown (18 v 18 kills). At the Bombs' door from OR3's whole archive BETTER, 5 of 6 forks against 0 | stays off. POSTPONED: its next check, and main's true rates before it, as learned actions may replace it. Don't start them |
| Old ground is new for a new item: --item-age (J: debt) | a room is young for a holder nobody of its kind has been there | 12,421 strong Kraid-dead saves v 0 at the same frames, but one run each, another seed and newer code. From power-on to the first shaft no slowdown shown: 28 v 19 duels (1.9x would have shown 4 times in 5), and it moves 15% of the tries there, all by the ball. Lost Woods 23 v 31. After the shaft unknown | whether harm on the way to the first missiles is worth a test: over 20 minutes a fork, and no case for it yet |

## Agreed or promising, nobody on it yet

| idea | why | first step |
|---|---|---|
| One record of what helps, where, how sure (J: yes to the direction, Dec 23) | the map decides instead of being printed at the end: who is kept, where errands go, what is dreamt about; learned only from fair tests, never from kept saves; unsure means keep both | why: junk in the health sum lost better saves in 4-10% of contests, and a count over kept saves made P3 forget missiles | Dec 23, ~/metroid-work/record/HANDOVER.md. Trips (one card, the ten nearest saves that hold enough) won 193 of 200 pretend lifts, the crowd 6, trips for random saves 5; the cards were handed over as the truth. At Kraid's real lift the same form fails, 0 of 3 above (14,6); mended (every save presses its old buttons, tries never go back) 3 of 3 in 1,869-3,282 tries, without old buttons 1 of 3 at 44,359. Then stuck in Norfair with little energy; one start save behind all wins (~/metroid-work/trips). Next: energy the presses really cost, ten presses a spot, a second history, ten at random. The take-away test (remove each held thing from a winning line) missed its mark on P4: 2 of 8 known locks, 0 of 6,092 harmless bytes. Parked until asking walls has answered its six new walls; whichever fills cards better goes on. If take-away: ask further back along the line, where the floor was bombed; OR3 is kept unread for that |
| A readable map of the game (J: a core goal) | which room, with which thing, opens which ground, how sure: an output for people, and what errands plan over | first table printed from dreams: 33 sure edges in 5 runs of 2 games; all 31 of Metroid's were later walked by real play with the thing (~/metroid-work/dreams/out/map.md, short form in FINDINGS) | add what real play has shown as edges of the same kind, and energy; let errands read it |
| The whole graph: needs that chain (J) | errands plan one hop; "get High Jump, then the lock" takes two | after dreams give needs: plan over them, Kraid-then-Ridley as the known case |
| A small world that opens and closes by itself (J: incubator) | a plain one failed at P1's edge and worked at F4's (one seed); one that knows the map the other way round | only if errands fail in the crowd |
| One place that says what a byte is (J: the 54 "supplies") | lists of 4-7 real bytes for 58-130; sees Zelda's sword | second opinion for "what is a supply", three yeses instead of one |
| Energy's low digit | 14 to 19 energy counts as no gain | the table's test for two bytes that are one number |
| Finds turned away leave a note (J: pay attention later) | what's refused is lost for good | first values only, about 1 try in 100 |
| Readable core, one adapter per game (J) | pretend games play the real rules already | when errands settle: write the core in the words of its one-sentence rules |
| From both bosses to Tourian | saves with both dead stand in Norfair, 30 energy | F4's strong ones first |
| Progress markers as a third kind of state (J) | Zelda's maze counter: 8 of 8 forks out v 1 of 5 when it counts | find markers without being told; the Lost Woods stops every Zelda run |
| Saves about to die | they get 24-38% of the attention and earn a third | its own question, its own marks |
| SMB plays two-player (run S1; the suite's power-on spot is one-player) | nobody holds controller 2; 14% of its attention | press both controllers, or keep SELECT off the title |
| Look at pictures on a timer | three false "through the floor" in one day | looks/looks.sh every few hours |
| Give up, come back stronger; alternate breadth and depth (J) | errands say where; nothing says when to stop pushing | read the old test again with errands in hand |
| Next run from power-on | the only proof that counts | --item-age, the keep rule; not --odd-tries, which is postponed; errands once they pass |

## Found again (sweep of every message and note, Dec 23; ideas/forgotten.md has sources)

| idea | what happened to it | why now |
|---|---|---|
| A burst of tries for a rare find (J, Nov 25, Dec 21) | tried after all: as --newest-half (Dec 21-22), it gave a fresh Kraid kill 28-50% of tries v 0, and the Lair's shaft (72,000 tries) stopped it. Counted now: 4 of 22 newcomers waited over 100M frames for 1,000 tries, at most 4-6% of a run; at (14,6) --item-age cures it (327M frames to 7M) | not played: marks missed. Reopen once a boss kill's saves get out of the Lair in thousands of tries |
| Unusual and pushable draws attention (J, Dec 7) | its halves were tested apart, never together | runs reach the bosses now: give a room where something can be hurt a floor of attention |
| A value on trial gets a few tries until it's settled; review old verdicts now and then (J, Dec 7) | never tried | Zelda's sword must be carried to be listed, and listed to be carried |
| No start scripts: let START be learned (J, Dec 20) | forgotten | Zelda and SMB still begin by a script; pressing at even odds now and then, as --odd-tries does, could bring a rare press back |
| Hidden walls, combing a room (J) | waited for Zelda runs | dreams with bombs, and actions, can do it |
| Pick the button style by what pays, per game or stretch (J, Dec 20) | never tried | --odd-tries is one fixed mix; doors, bosses and mazes want different ones |
| Explain a run with readable models (J, Dec 22) | nothing is dissected since the learned value went | ask it which saves led somewhere, and why |
| Does Ridley fall without High Jump? | open since the needs map | minutes, offline |
| Restarted saves starve on an empty screen (--blank-looks) | parked until such a save shows up again; it did, at (14,3) | after the keep rule |
| Smaller: places below 8 px or of changing size (J); doubting look-alike rooms gradually (J); small variations around an efficient unlock (J); one score board over many games (J) | never tried | when places or games are the question |

## Waiting for something else

- **Prove a supply by lending it** (J: dreaming): fails as a general second question (Zelda and Mario: 8 of 16 real cases kept, 7 of 22 junk stopped). Left: ask only the bytes a button spends whether their last one is missed, on
  junk it hasn't seen; and mend the judge's "less of it", which sets missiles to 0 and gets 255. The higher bar (branch honest-supplies) missed its marks and won't do this alone: what still passes answers yes for real (FINDINGS "A bar that grows"). Its recorded judgings are kept to test on.
- **What a supply is worth against another** (J: learned value): measure it by lending, 30 energy against 30 missiles. Waits for a clean list of supplies.
- **A trained player for short trips** (J): the one thing it did better was shortening a route, 367 steps to 67. Waits until trips are the cost.
- **Worth = work saved; lean saves; space saves by difficulty** (J, Dec 21). Waits for the keep rule.
- **Surprise: learn what causes what** (J). Actions are its first small piece.
- **Fit the run's own settings at a stall, and go on** (J: outer loop).
- **One stitched pixel map** (J): if a game hides its position. **Graph places** (J): if dead reckoning drifts in a long run.
- **A model of byte roles learned on many toy games** (J), for new games. **The three held-out games** stay shut until the rules are settled.
- **Habits:** a fresh start at a new item; a steady pull back to even; one draw for how long to hold a button.
- **From the dice** (ideas/sparks.md): mules (join two champions' bytes to see what a boss needs), buried alive (the same buttons from two saves), launch pads.
- **Resting near a front:** if energy's low digit counts.
- **Storage and speed:** columnar archive, sum tree for choice, SPRT for races.
- **Show it:** a video of both bosses falling, for the tapes page.
