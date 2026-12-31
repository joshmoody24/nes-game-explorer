# Milestones

The project's proven breakthroughs: ideas that measurably worked and changed what the explorer could do. Each has a
one-line claim, the evidence, and where the details are. Experiments that didn't work stay in FINDINGS.md only.

## Search

- **Hoard spendables** (Nov 25). Of two saves at a place, keep the one holding more missiles/energy. Missiles got
  carried to the first red door for the first time, and the Long Beam fell 176 s into the run. FINDINGS "hoarding
  carries missiles to the door".
- **Record places** (late Nov). A new record value of a rarely-changing byte in a room counts as a new place. It
  replaced every hand-made progress hint: Kraid beaten, Ridley beaten in 3 minutes, Mother Brain to the time bomb,
  from their rooms (the Kraid kill of Nov 26 named its hoard bytes by hand: --keep-more 4217,263). FINDINGS "Record places replace every hand-made progress hint".
- **Generic places from the scroll hardware** (late Nov). Dead reckoning on the PPU scroll plus controller-driven bytes,
  every grid size at once: the first generic places to out-explore hand-made ones on the wall benchmark (64 paired
  seeds: +0.25 walls/seed, 95% +0.02 to +0.47; +2.0 map cells/run), carried by the lava corridor and Ridley's door.
  Narrower than it sounds: worse on both shaft walls (first shaft 9 vs 13, Ridley exit 46 vs 60), helped by two learned
  inventory bytes from an unstable learner, its player byte was an arbitrary pick among ties, and its scroll convention
  a coin flip per seed (Dec 3; stale until rerun). On Dec 3 from power-on
  it stalled at the first vertical shaft; depth-first chaining and the armed chains have since carried it past it. FINDINGS "Generic places beat hand places".
- **Outheld saves get a tenth of the attention** (Dec 1). A save whose spot another save reached holding at least as
  much: +55-68% new map places (2 seeds x 40M frames). FINDINGS "Copies of the map".
- **Focused chunks** (Dec 1). Explore only the rooms with the latest finds, merge back: 1.4-3x the speed, 3-5x the
  saves in Kraid's room. FINDINGS "Attention ideas on the real archive".
- **Press START when the game idles** (Dec 2). Tries continue past game over (and pauses) instead of sitting on the
  screen: boss-killers could travel again. FINDINGS "Game over was a dead end".
- **Learned pool shares** (Dec 2). Attention pools get shares in proportion to their recent finds per try: 714 -> 841
  places, 9.4 -> 12.2 rooms (5 seeds). FINDINGS "Learned pool shares".
- **Reading the player's position right** (Dec 3). Generic places went from 0/4 to climbing the first shaft most of
  the time, with no hand input: on fresh seeds 9-32 (10M frames) 16/24, median 4.9M frames on passes; hand places
  22/24, median 4.2M ("worse", -38 px/seed, 95% -75 to -2). Not a tie (an earlier 5/8 vs 5/8 on tuning seeds was
  luck); hand also ran 100-step tries vs generic's 50. Two generic fixes: the scroll convention decided by which
  reading keeps a steady gap to the player's sprite (y still defaulted, not measured), and player bytes read from the
  start of play with near-ties broken the same way. Commits f34b238, 98513f6; FINDINGS "Confirmed on fresh seeds".
- **Deaths no longer scramble positions** (Dec 4). After START out of a game over the tracked position restarts
  from the scroll, as at the run's start, instead of dead-reckoning a teleport. Tracked screens per real room 12-14
  -> 3 (30M frames, same seed). Full generic run from power-on: 86 rooms after ~270M frames (gen5) vs 19 rooms at
  391M and 34 at 721M for the run before the fix (gen4); hand places had 121 at 460M. FINDINGS "Why one room showed
  up as many places: deaths". Also changed between the two runs: room order moves only on new map places, and the furthest save
  comes from the newest saves (audit, Dec 4). gen5 then stalled at 87-89 rooms through ~710M frames.

- **Dec 7: recontextualization restored, the item set is part of the place (`--item-rooms`, branch give-up
  8f39d13).** From power-on, 8 seeds per arm, 10M frames: first room past the Morph Ball passage 8/8 (median 2.8M)
  vs plain 4/8 (p < 0.001); rooms by 10M median 14 vs 11 (p = 0.011). The per-pickup chain layer version also helps
  (7/8, p = 0.019) but later. Josh's day-one idea ("a new upgrade makes the whole map new"), which had quietly lapsed
  when one shared chain archive replaced layers. FINDINGS "Recontextualization race, power-on". **Caveat (same night):** that race used run.py with 30 s
  chunks, where 4 plain runs stayed stuck in the start corridor; as single 50M-frame go_explore runs (4 seeds) plain
  passes the ball passage as fast (median 0.8M both) and missiles came 1/4 vs 1/4. So the gain is real in the chunked
  setup but not yet shown in single runs (FINDINGS "Item sets by default"). Rechecked on the current long-lived run.py (30 s
  chunks, 8 seeds): 8/8 past the passage vs plain 2/8, rooms 13-14 vs 9 (p < 0.001); plain spends only 0-18% of its
  tries on Morph Ball saves there. Merged as the default (chain-v4 02ff1d2). FINDINGS "Item sets on the current run.py".
- **A higher item counter is more items** (Dec 23, commit 2976748). A place's save with more missile room or another tank now wins; items were only counted, so it tied and junk bytes decided. Main killed Ridley
  and threw the save away: 77 kills made and 3 kept in stored races. In the race this rule won 18 v 0 there and kept 18 of 18 kills, main none of 28. No harm shown at five other spots in two hours, but one half as
  fast would have been missed about every second time; Kraid even with main, 7 v 15 against --refill-prior. FINDINGS "A higher item counter is more items".

## Game progress

Hand-made setup (hand places, mined macros, named hoard bytes):
- **Nov 26:** Metroid beaten to the credits by a hand-assisted chain of explorations (hand-picked layer starts, hand
  `--stay` lists, TURBO env flag), no edited RAM. Kraid was killed from an honest arrival (299 energy, 15 missiles,
  2 tanks) in about 12 minutes by record places.
- **Dec 1-2:** the old hand-made full run beat Ridley (482 rooms, 7 items) and then Kraid (HP 59 -> 69 -> 0, three
  chunks after records kept their extremes). It was stopped and deleted on Dec 2 night so the Metroid-specific parts
  could be removed.

- **Dec 30:** Metroid's ending reached in 2 of 4 games by the Rust explorer, unbroken from switching on, no edited RAM in the line; the start before the last hall cut by hand, the change from filling to fighting made by hand. FINDINGS "Metroid reaches its ending". The same day once by one program without that change by hand (9621), from the same cut start.

Generic explorer, no hand picks (gen16, Dec 6): power-on to the red door, then the Bombs, Long Beam and Ice Beam, 241
rooms, into Kraid's room; no boss killed. From the honest Kraid save the current explorer kills Kraid in about 1 of
8 runs (per-try measurement); see FINDINGS.

## Engineering

- **Saves in an append-only file** (Dec 2). At 1M saves: checkpoint 10.2 -> 1.1 GB, memory after resume 14 -> 4.8 GB,
  same speed. FINDINGS "saved states in one append-only file".
- **Profiling fixes** (Dec 1-2). The choice draw rebuilt a 1M-entry sum every pick (~5 ms), the route tree doubled every
  chunk (16 GB of a 9 GB checkpoint), checkpoints recompressed compressed states: the unit's resume went from 56 s /
  7.8 GB to 26 s / 4.1 GB. FINDINGS "Memory and speed bugs found by profiling".
- **Depth-first search climbs the first shaft** (Dec 4, Josh's idea). A worker whose try finds a new place keeps trying
  from its newest finds (a front of 8), giving up only after 200 tries in a row find nothing new. From snapshots stuck
  below the first shaft, 5M-frame forks climbed ~2.3x higher than plain and got through the shaft in 4/10 forks vs 0/10
  (--depth 1 --patience 200, c70f63c). Needed first: the two position-tracking fixes (falls, respawn), which removed
  the fake corridor copies that fed chains endless false novelty.

- **Dec 5: red door opened and Long Beam taken by chaining fresh layers** (hand-picked heads by grading; ~45M frames
  along the lineage from gen9's missile pickup). Not yet generic: the head choice must be automated. FINDINGS
  "Red door passed".
- **Dec 5: red door and Long Beam with no hand-picked chain starts** (branch autochain dd010b2). From gen9's
  missile-pickup save, a "split" chain of fresh layers: each step starts 4 heads at the armed (holding at least the
  start's haul) saves furthest up/down/left/right, 4 forks each x 6M; directions whose forks find the fewest
  chain-new places two steps running are dropped; productive heads persist one step. Long Beam at step 12 (fork run
  778), 1,128M frames from the pickup save (~3x the hand chain's total ~400M; 25x its winning line alone). Video: 16.2 min of game time from power-on.
  Remaining non-generic parts: the start save (pickup, 22 energy) and gen9's hoard tally were picked/borrowed.
- **Dec 6: first armed climb of the red-door route.** An armed-only fork (keeps only saves that still hold 5
  missiles) climbed from (14,9) through (14,11) and up column 11 to row 8 holding 5 missiles, in 50M frames. No
  earlier run got an armed save past (14,10).
- **Dec 6: an armed save reached the top of the red-door shaft inside a full run.** gen16 (chain-v4, one armed-only
  archive per chain) climbed column 11 to row 5 holding 5 missiles within 2 chain steps (192M archive frames):
  (5,11) at 170M. The door room (5,8) is 3 rooms to the left. Energy at the top is nearly gone (median 2).
- **Dec 6: an armed save reached the red door room inside a full run.** gen16's armed archive (holding >= 5
  missiles) crossed the (5,11) ledge and walked row 5 to the door room (5,8) at 222.5M archive frames, in chain step 3:
  1,947 saves at (5,8). Nothing past the door (5,7) yet. Earlier runs only ever reached (5,8) unarmed.
- **Dec 6: first armed pass of the red door by the generic explorer (probe).** From 2,000 of gen16's archive saves
  around the door, an armed-only archive with the "full floor outside the room you spent in" rule got into (5,7),
  past the red door, in 0.54M frames (318 saves). The same archive without the rule never did in 28M.
- **Dec 6: gen16 passed the red door in a full generic run (no hand steps).** Chain step 5 (archive 484, chain-v4
  018c21c, before the floor fix) reached (5,7) at 453.3M archive frames (1,014 saves) and (5,6) beyond (107), and the
  archive picked up the Long Beam (4216 = 20) in the same step. Bombs (4216 = 17) came in step 4.
- **Dec 12: the learned value beat its placebo for the first time (m6race, pre-registered).** Forks from 5 runs'
  last archives before they broke out of the first shaft, each carrying the value trained on its own run (core
  a86dd4f, value saved with the facts): trained value 40/40 through, the same model with its scores shuffled 36/40;
  rate x1.63 (95% 1.04-2.54), one-sided p 0.022; median ~5.4M vs ~9.7M frames. The script as first written also pooled the pilot forks: p 0.076; log-rank stratified by snapshot (audit): p 0.002. Placebo, not a flat no-value arm. Three earlier tests had pitted an
  untrained value (lost at every fork) against its placebo.
- **(Tentative: one 6 vs 6 race at p 0.092.) Dec 12: counting a record measure by the values it reaches got runs out of the first shaft about twice as fast
  (m7race, pre-registered).** Core a86dd4f against 86758f4, 6 seeds each from power-on: 5/6 each past 40 rooms,
  medians ~50M vs ~107M frames, log-rank one-sided p 0.092 (bar 0.10). Junk counters stopped taking ~40-50% of tries.
- **Dec 15: a run opened the red door with no hand rules at all (rk1 R4, pre-registered; one run so far).** Robust
  keep ba8f611 (`--refill-prior --value-few 3`), from power-on, hands-off, no game bytes named anywhere that steers
  (the Metroid ammo rule deleted the same day). R4 brought missiles to the door at 407M frames and opened it at 475M
  ((5,7), 1,414 saves; (5,6) at 481M). Baseline: C1 0 by 1.23B frames, C2 0 by ~0.8B,
  both stalled below the door (code 93039b3, which still had metroid.ammo_companion; correction from the 13:00 audit); gen16 (Dec 6) needed chain-v4's armed side archive. Why: with junk off the
  hoard list, healthy armed saves beat drained ones up the side shaft ((8,13) armed energy max 98 vs C1's 14). R3
  (seed 1) brought missiles at 1005M but hadn't opened it when stopped at 1160M: the primary is 1 of 2 (vs 0 of 2),
  Fisher one-sided p = 0.5; armed arrival 2 of 2 (p = 0.17). Not yet known which flag did it.

- **Dec 16 ~01:30: S2 reaches Kraid's Lair hands-off, with the learned bootstrapped value** (it got to Kraid's door
  (2,29,9), never into his room (2,29,8): correction Dec 16 ~11:30). Power-on run, code c29f23f
  (fixed look-ahead, measured find weights, 16 px) with --supply-rules (pre-audit version). Armed at the red door
  from 462M frames; past R4's Bombs-edge wall (5,24)/(5,25) at ~610M; elevator to area 2 at ~660M; 168 map cells and a
  2nd item by 747M. V2, the same run without supply rules, still at 118 cells at 754M. n = 1 per arm.

- **Dec 16 ~09:50: the explorer kills Kraid on the bench (the learned value has no measurable part: Dec 17 placebo 2/6 vs 2/6)** (start one room east of his,
  through his door, no missiles, no hand steps; whether the value itself mattered is untested: ~3 fits in 4.2M frames, no
  shuffled-value placebo yet): current code + --quiet-records, seed 2, 206 s / 4.2M frames. Seed 1 reached HP 26 in 15
  min. Started one room east of his, (2,29,10). Hands-off from power-on not yet (S2 sat at his door with thin attention); Q1/Q2 test it with quiet records.

## Dec 19 ~04:00 MST — Ridley killed in a hands-off run from power-on (GA1)
GA1 (unit, code dc71df0, seed 41, GA1 flags, no hand steps, one chained run from power-on, ~5.2B frames): its furthest
save (runs/GA1/c34/furthest.state) reads ridley_dead True (the same test the ridley-kill bench passes on) and missile
capacity 85 = 10 + Ridley's +75 reward; it stands in Ridley's Lair (area 4, map 27,30) with 4 tanks, 16 energy, 0
missiles. Also: Ridley's Lair energy tank, the tank behind Ridley, 372 rooms, 23 progress nodes. Kraid not killed yet.
progress.py misses the kill (its "ridley" node reads a capacity jump the facts didn't record) — scorer to fix.

## Dec 19 ~09:50 MST — Ridley killed at 1.29B frames from power-on, ~4x faster than GA1 (OR3)
OR3 (unit, cap-sweep 24437da, seed 73, 8 workers, --one-per-place --no-records, hands-off): bombs 533M, Kraid's Lair
546M, lower Norfair 644M, Ridley's Lair 662M, Ice Beam 1,223M, High Jump 1,284M, Ridley dead 1,285M (scored by
metroid.progress from kill flags), tank behind Ridley 1,334M. Its same-seed control OC3 had only Long Beam (1,379M).
GA1 (previous best) killed Ridley at ~5.1B. Kept ~16K live saves v the control's ~100K.

- Dec 20 (found ~01:30 MST): OR3 (hands-off power-on, one-per-place + no-records, pinned 24437da) holds all 9 items by
  5.4B frames: Varia 4,096M, Wave Beam 5,201M, Screw Attack 5,413M (behind the hidden walls earlier thought never
  broken); 42/48 progress nodes; 165 missile capacity. Ridley dead at 1,285M. Only Kraid (available since 546M) stands
  before Tourian; no new node since ~5.4B.
- Dec 21 05:54 MST: F4 (OR3's archive, plain main 2a1742b, no Kraid rule) kills Kraid at run frame 481M, ~64 min of
  wall time running, 8 workers. Both required mid-bosses now dead hands-off; Tourian next.
- Dec 22 ~06:38 MST: P1 kills Ridley from power-on without the learned value, at 2,212M frames (5.1 h of exploring): the first boss
  from power-on since the value was retired (Dec 20). Main 7badcec, F4's switches (--refill-prior --keep-saves 10000000), 16 px, seed 79,
  10 workers, thinkpad, no hand steps but the profile's START presses through the title. Shown by his kill flag ($02), +75 missile
  capacity and a screenshot of his empty room. One run. OR3 did it at 1,285M, F1 at 3,445M, GA1 at 5,086M, all three with the value.
- Dec 22 ~09:32 MST: P1, the same run, takes the Ice Beam (Brinstar) at 3,445M frames, 7.8 h of exploring: the first
  with today's code, not the first ever (gen16 had it Dec 6). 796 live saves held it half an hour later. One run; OR3 took it at 1,223M and GA1 at 1,179M, both with the
  learned value, F1 never.
- **Dec 22 21:34 MST: P1 kills KRAID from power-on, at 6,540M frames** (chunk 63, ~16 h of exploring; 31.1 minutes of play on the winning line). **What is first here: one unbroken run, one archive, one
  code and one set of options, goes from power-on to Kraid's death.** Before it: F4 killed him (Dec 21), but as a second run on other code, from OR3's imported archive (~9.6B frames in all, OR3 with the learned
  value since retired); and the hand-made run of Dec 1-2 (hand places, named bytes) killed both bosses from power-on. P1 has neither.
  - Shown by: his flag ($01) held 88 steps to the try's end, his health 0, his empty room on screen, 104 live saves with him dead at the chunk's end, and the whole route played again from power-on (27,962 steps)
    ending in the stored save. (metroid-work/kraid/p1-kill/)
  - Close: she had **10 energy left**, one hit from death. Ball, Bombs, Ice Beam, 2 tanks. She stood and held fire: his last 84 health went in under 100 steps, one hit of 20 on her.
  - Hands-off: main 7badcec, F4's switches, seed 79, never changed; no save picked, no option chosen for a wall. What people did: the profile presses START through the title; P1 was stopped at 4,914M (Dec 22 12:35)
    as stalled, and resumed at 16:13 from the same archive because its Ice Beam holders had been found near the way to him; its workers went 10, 3, 4, 10 and its cores changed. That choice to resume, and the cores,
    are people's; the way through his door and the fight are the run's.
  - **Not both bosses in one save:** this line has Ridley alive. P1's Ridley-killers (2,212M) are another line. Tourian needs both. One run.
- **Dec 24 08:36 MST: the goal loop runs once from end to end in real Metroid.** In a fork of P1 at 583M frames `--goals` picks a place behind a red door, plans the way, sends ten saves a turn, raises the price after each failure,
  and at its 11th turn opens the door, 359M frames after the fork; the crowd plays on behind it (56 live saves). Killed once in a turn and resumed: archive and plan the same. Rival, the same ten savers with no plan: 0 of 12 at the door, against 5 and 8 of 12 by plan.
  - **Handed to her:** what the red doors need (rows of an earlier dream) and the buttons for firing a missile. So it shows walking by plan, not finding the plan.
  - One run, one seed. P1 by itself took 381M from there, one seed too: nothing about faster yet. She arrived with 2 energy. (metroid-work/first-goals-run/, branch goals-run a54fd79, not on main)
- **Dec 24, evening: she finds both bosses by herself, in dreams, and the one place on the map where their deaths matter.** One blind search over OR3's rooms at 1,280M (99M frames), told nothing about bosses: exactly Kraid's and Ridley's rooms come out, and both kills point at the statues before Tourian. By Josh's idea (dream him weak, see what flips).
  - Not yet: a real fight won by it. Not fresh: the method was built on this run; which bytes make her strong is from the answer key. (metroid-work/boss-alone)
  - **Repeated the same evening on N1 at 4,088M, a run nothing was built on:** same frozen script, 100M frames, exactly the two bosses, both pointing at the statues.
- **Dec 24, late evening: Kraid dies in real fights won by a dream.** She found his room and his health byte by herself (blind search over N1's map), and with that byte counted in his room she killed him at full health from N1's own weak saves in 3 of 3 fresh seeds (11.6M to 22.9M frames), walking out alive each time; today's rules and a placebo byte 0 of 3.
  - A first set at 10M frames had killed him in 2 of 3 and walked out in 1.
  - Not hands-off yet: search and fight were started by a person, the tries were kept to his room, and which bytes make her strong in the dream came from the answer key. (metroid-work/real-kill, kraid-6.mp4)
  - **The same night Ridley: 3 of 3 seeds** (12.6M to 30.4M frames), the same rule with nothing changed, today's rules and placebo 0 of 3. (ridley-2.mp4)
- **Dec 25, after midnight: free to go anywhere, one run kills BOTH bosses in minutes, in two lines of saves.** From all of N1 (4,088M frames, no kill in it) with the two rows her dream had found: Kraid dead at 64M frames, Ridley at 95M, about 240 kills of each by 236M; today's rules none in 238M. Both lines live on; one Ridley-killer stands at 499 energy.
  - One run, one seed. No save has both yet, nobody has reached the other boss. The dream search was run beside it by a person. (metroid-work/after-kill, branch real-kill)
- **Dec 25, 03:18: a whole game with real bosses beaten from power-on, told nothing, by dreams.** Our own little NES game, bosses at 5 and 6 shots: 7 of 7 fresh seeds (25M to 44M frames), plain play 0 of 7. She finds each boss's health in a dream, wears him down, counts what a win leaves as an item, and walks back to the last door that needs both.
  - A tiny game of ours, not Metroid; the form that won isn't fit for a long Metroid run yet and is being rebuilt. (metroid-work/boss-goal)
- **Dec 25, before dawn: every wall from the statues to Metroid's ending has fallen once to today's few rules, each in a piece of its own.** Into Tourian, through its 10-missile door, past the Metroids, all five Zebetites, Mother Brain dead (2 of 3 seeds), the escape and the ending seen.
  - Not one line, not hands-off: hand-picked starts, the hit bytes of Zebetites and Mother Brain typed in, 300 energy lent before her. (metroid-work/tourian)
- **Dec 25, 06:17: one save has killed both Kraid and Ridley, on a helped run from N1 on.** 47 minutes of game time, replayed from power-on to the same memory. She killed Kraid, died, walked with 30 energy through Brinstar and Norfair into Ridley's Lair, shot open a red door, filled up at a tank and killed Ridley.
  - Helped by us: which bytes are the bosses' health and which ones a kill leaves (found by a blind search, given to the run), 53 to 86% of the tries for killers, --odd-tries switched on for the last red door. One history, no plain run beside it. (metroid-work/after-kill)
- **Dec 25, 08:34: Tourian reached on the same helped run, both bosses really dead; her own dream named the statues.** She dreamt each boss dead in 449 spots; only the statues' room played differently, so killers went there, nearest first, on the run's own map. 62.9 minutes of game time, replayed from power-on.
  - One seed. By hand still: which bytes are the healths and the kills, a quarter of all tries for those with both kills, --odd-tries. She arrives weak (30 energy, no Ice). (metroid-work/after-kill)
- **Dec 25, morning: both Metroid bosses found and killed by a run that was told nothing.** From N1's archive (no boss ever dead): she dreamt which byte in which room is worth wearing down, and then did it for real: Ridley after 292M frames, Kraid after 557M, in 45 minutes. Until now the health bytes were handed to the run.
  - Repeated by 11:31: 3 of 3 seeds killed both (Kraid 164M to 557M, Ridley 235M to 581M); the one run without dreams beside them killed neither in 1,272M. In different saves, and from N1, not from power-on. No byte or room was given, but the dream's settings were tuned in these very boss rooms, and it was mended against N1 the day before: not unseen ground. (metroid-work/dream-mend)
- **Dec 25, 14:21: from power-on, she dreams Kraid's health by herself and kills him, on 2 runs of 2.** No boss, room, door, item or byte is given. She names it at about 1,850M frames and has him dead at 1,900M and 2,027M (dreams counted); six earlier runs without dreams killed him once, at 6,540M. (Those had other lengths and older code. Counted by frames played, W1's first boss came neither sooner nor later than theirs: 1,707M against 1,285M to 5,086M.) Ridley fell in one run by plain play.
  - Settings and four switches were chosen on Metroid, the dream's in these very boss rooms; the list is in metroid-work/whole-run/MARKS.md. No run without dreams beside them. Both still play.
- **Dec 25, 19:15: from power-on, one save has killed both Kraid and Ridley.** No boss, room, door, item or byte given, nobody steered; Kraid by the health she had dreamt, Ridley by plain play. 9.9 billion frames (dreams counted), replayed from power-on to the same memory. In the second run (W2) both healths were dreamt before the kills, in different saves; both replay from power-on (Ridley's: 31.0 minutes of game, 8 energy).
  - One seed. Settings and four switches were chosen on Metroid (list: metroid-work/whole-run/MARKS.md). She has 1 energy left and no Ice. Main had stopped the run as stuck and started it again nine minutes later from the same place, nothing changed.
- **Dec 26, 07:12: the explorer is a Rust program; the Python is gone from main** (tag `python-final`). One program plays, reports, makes clips, races and translates ROMs; 5,866 lines of Rust, tests included, where 32,167 lines went. Told nothing, it plays the little game to its ending in 3 of 3 seeds (19 to 54 s), and in Metroid it sees as much as Python did after 20M frames when neither dreams. 720K to 880K frames a second in its first whole run, Python's whole runs 356K to 388K.
  - Not shown yet: a Metroid boss killed by it. Not carried over: goals (being built), learned moves, the viewer. Python left: tools/capped and write_budget.py, 568 lines. (metroid-work/rust, rust-gap, rust-run)
- **Dec 26, 06:30: small goals lead saves with both bosses dead to both statues, and some into Tourian.** She lent Kraid's kill to saves without it, room by room, in throwaway copies, and found by herself that it matters at the statues; who had really killed both went there. 4,747 saves with both statues raised on a fresh seed; without goals none, with goals at two wrong rooms none. Eight lines of another seed play back.
  - Begun from one copy of the power-on run W1, after both kills; the answers, dreamt beforehand by the same code, were put in by hand. All winners go back to one save of that copy, already the nearest to the way out. They arrive with about 3 energy, no missiles and no Ice, so Tourian's first door stays shut. (metroid-work/few-goals)
- **Dec 26, 09:27: the Rust program has killed Ridley, from power-on, told no boss, room, door or byte.** At 3,480M frames (dreams counted), an hour and a half of play; the save's buttons lead from power-on to the same memory, byte for byte. With 16 energy, no missiles, beam and bombs. Python's two runs had him at 2,311M and 5,247M.
  - By plain play: her dreams named him only after he was dead. One seed (R2, 2601); the other run (R1) was stopped at 2,100M without a boss. Kraid isn't dead yet, where Python had him by 1,900M and 2,027M. Settings chosen on Metroid as before, --odd-tries on. The run paused twenty minutes while its file moved to another machine. (metroid-work/rust-run)
- **Dec 26, 11:40: the Rust program has dreamt Kraid's health by itself and killed him, from power-on.** Same run as Ridley's (R2, seed 2601): his health named in his own room at 7,956M frames, dead at 8,088M (dreams counted). About 100 energy and 84 missiles left; the buttons lead from power-on to the same memory. Told no boss, room, door or byte. So both bosses are dead in one Rust run, in different saves: 1,810 saves with Kraid dead by 11:45, none with both.
  - Later than Python, which had him by 1,900M and 2,027M: he was named late, and fell 132M frames after. One seed. Settings chosen on Metroid as before, --odd-tries on. (metroid-work/rust-run)
- **Dec 27, 04:13: one save has killed both Kraid and Ridley, from power-on, in the Rust program with goals, told nothing about the game.** Seed 2603, at 25.0 billion frames (dreams counted), six hours of play. She had dreamt that the statues open for whoever has both kills; 554 of the last 662 tries on the winning
  line were for a goal, 551 of them "to the statues, but Kraid's kill is missing". 17,324 saves held both kills at 36.9B.
  - **The program was mended seven times on the way, on what this very run showed,** each time going on from its file (once from an earlier copy, 1.2B frames given up). Nothing in the run itself was changed by hand. So it shows that this program can do it, not that it does so by itself on a new game.
  - Goals had almost no part in the first kill of each boss (Ridley 7.2B, Kraid 12.5B). Kraid's lair, his room and his death all came later than the marks written before play. One seed, --odd-tries on. (metroid-work/night)
- **Dec 27, 05:21: the same run is in Tourian,** at 29.9B, through the acid under the statues. **These are other saves: they have killed neither boss** and hold no missiles, and its first door takes missiles. No save has both kills and stands in Tourian. No new room from about 31B to 36.9B. (metroid-work/night/tourian)
