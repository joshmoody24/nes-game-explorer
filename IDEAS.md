# Ideas

Every live idea has one line here: whose, where it stands, what comes next. (J) = Josh's. Dropped ones go to ACK.md with the reason, and one
of Josh's isn't dropped before he has seen what was and wasn't tested. Whoever finishes a test updates its line; the auditor checks the list.
Numbers and reports are in FINDINGS.

## Being tested now (Dec 23, 14:00)

| idea | in one sentence | stands | next |
|---|---|---|---|
| Errands (J: locks, keys, a map with costs) | the nearest strong enough save goes to a room its kind never reached | small world: 3 of 3 v 0 of 3 on the run it was made on; behind the plain world on F4, one seed each | judged in whole runs (J): a coin inside one run, served against held; small worlds only check parts |
| Keep whoever nobody matches (--keep-unmatched) | a place keeps a save if, in some proven supply, nobody there with all its items has as much: 380 energy lost Kraid's lift to 30 for 5 missiles of room | rehearsed, in both arms of errands' crowd test; twice the live saves; slower in the pretend game with two bosses (287 v 160 tries) | its own race, bosses first; is there a cheaper rule that keeps the strong ones at the lift? |
| One question for keeping (--keep-unmatched) | a save stays if nobody with its items ever had as much of a proven supply there | takes the place of --proven-health, which won strong-toward-kraid 67 v 4 and harmed no spot raced, but can't mend Kraid's lift; both keep P4's Ridley kill at 168 of 168 places | costs about 2x live saves. Race it as ~/metroid-work/proven-health/HANDOVER.md says: it must beat main and not lose to --proven-health at strong-toward-kraid; then a cheaper form |
| Dreaming (J) | lend an item in a throwaway world and see which places nobody ever reached it opens | by marks written first it finds openings: turns by room open 16 of 22 clean Bombs locks, one world 8, nothing lent 0-1 new cell; also on P4, which nothing was tuned on. It sees less far behind them. Missiles: one red door, once, at the wrong block size. Not shown: that a run gets further | whole runs, a coin for each named room (~/metroid-work/dreams/MARKS.md 9); needs errands on main. Smaller: turns first, then depth from the named rooms; missiles by turns |
| Dreaming "more" (J) | lend energy in steps: does this place ask for more of something? | speaks up within 100 tries, but also where energy isn't the answer (mark missed); the size tells, noticed afterwards: x4 at Kraid, +30% in the lava, +7% at the bombed floor | a rule by size, own marks, walls it wasn't seen on |
| Ranked dreams (J) | a dream gives a value and how sure it is, not a yes or no, so errands can take the best per try first | every room has had its turns now and it misses its marks again, 4 starts, 2 seeds: openings mostly come above the placebo (not in F1), but 2 locks of the 3 asked are in the first five; no common unit for "opens" and "more" | errands could take the named rooms as a plain list; a value that doesn't sink because a lock opened late |
| When to dream, and about what (J) | dream only about areas that are unusual and also stuck? | tested on 8 locks: stuck 0.55, unusual 0.35, both 0.46 (0.5 = random), none passes; keeping only the unusual half would lose 3 of 8, the bombed floor looks ordinary. On new ground unusual just misses again (its first half gives 86-89%). When: at each first new item, 7-11 a run, 1.4-2.3% of its frames. NOT dropped | unusual as an order, never a filter, on items and starts it wasn't seen on |
| Actions (J) | "use item X", or any wanted change, as a learned piece of buttons | untested; marks and scripts written (dreams/act_*.py) | through trial: the red door, the blocks of (14,6) |
| `trial`: one way to run an experiment (J: 10x at testing ideas) | a rehearsal of minutes refuses a test that couldn't answer; then rounds with an honest stop | one change at a time, with it against without it: rehearsal and rounds work | whole runs with the coin tossed inside (J); sides that differ in their start (dreams) |
| Position from the game's own bytes (J) | places come from where the game says you are | Zelda 31 dungeon rooms v 8; dying saves mended (1.1% of live); paused after 5 of 8 pairs; costs 19-23% more CPU, mark 5% | find where the time goes; 3 pairs, a 300M run, then the behaviour (J: yes) |
| --odd-tries | half the tries keep their habits, a quarter hold one button, a quarter are random | the 1.33x in normal play rests mostly on passes nobody can check. Played again: not twice as slow at the Lost Woods (20 v 16); first shaft (5 v 2) and lava (1 v 1) unknown. Aimed at Ridley about 2x slower, not shown (18 v 18 kills) | stays off. POSTPONED: its next check, and main's true rates before it, as learned actions may replace it. Don't start them |
| Old ground is new for a new item: --item-age (J: debt) | a room is young for a holder nobody of its kind has been there | 12,421 strong Kraid-dead saves v 0 at the same frames, one run each | the fork's end (21:50); then power-on, off against on |

## Agreed or promising, nobody on it yet

| idea | why | first step |
|---|---|---|
| A readable map of the game (J: a core goal) | which room, with which thing, opens which ground, how sure: an output for people, and what errands plan over | dreams name openings with the Bombs; missiles don't show the red doors yet, and that's a fault of ours to find, not of the idea | why do dreams miss red doors, link by link; then a first table from dreams and real play |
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
| A burst of tries for a rare find (J, Nov 25, Dec 21) | never tried | the cheapest aim idea left: no map needed; F4's saves with both bosses dead led alone for 9M frames |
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
