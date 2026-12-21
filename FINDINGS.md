# Findings

Dated results, newest last. Each says what was measured and how to rerun it.

## 2026-11-24: emulator throughput (unit: Ryzen 9 9900X, 12 cores / 24 threads)

Measured with `python -m checks.benchmark $QUICKNES_CORE 4` (random buttons, 4 frames per action, in-game).

| setup | 1 process | best total |
|---|---|---|
| FCEUmm core, Python callbacks | 5.5K frames/s | not measured |
| QuickNES core, Python callbacks | 26K | 349K (18 processes) |
| QuickNES, callbacks answered in C (`shim/shim.c`) | 28K | 378K |
| QuickNES, C callbacks, core told video/audio are off | 56K | **752K (18 processes)** |

- Python callbacks were only ~6% of the time; the core's own per-frame pixel conversion was ~35%.
- Telling the core video is off (`RETRO_ENVIRONMENT_GET_AUDIO_VIDEO_ENABLE`) does not change game
  behavior: RAM identical at 334 checkpoints over 20K frames of random play (`python -m checks.check_video_off`).
  Only checked near the start of the game so far.
- Remaining profile: 75% 6502 CPU emulation, ~12% audio synthesis the core still does.
- Save/load state: ~1-5 us, ~21 KB per state.

## 2026-11-24: Metroid memory and progress measures

- QuickNES exposes only the 2 KB system RAM, but Metroid keeps items, missiles, tanks and the
  Kraid/Ridley statue flags in cartridge RAM ($6000-$7FFF). That RAM is in the save state's `SRAM`
  block; `Emulator.memory()` returns system + cartridge RAM (10 KB) from a save state in ~2 us.
- Verified by experiment: $001E goes 8 -> 3 when play starts; $0050 (map x) changes 3 -> 2 walking
  into the room to the left; $6878 becomes $10 (Morph Ball) when Samus touches the pedestal
  (`python -m checks.find_morph_ball`, found by random search in 53 attempts). Other addresses in `progress.py`
  are from the Data Crystal RAM map and the nmikstas disassembly, not yet verified.
- "One-way bits" is too noisy to be a headline measure: 300 random runs from one start state flag
  ~9,800 bits, because everything the game writes once after starting looks one-way. It's kept as a
  diagnostic; watch whether it shrinks as exploration revisits places. This is also an early warning
  that the toy's sticky-bit trick may not transfer directly.

## 2026-11-24: Go-Explore with hand-made places (sanity baseline)

`python go_explore.py <name> --minutes 2` (18 workers; place = area, map room, Samus's 32-pixel block in
the room, items, tanks, max missiles / 5).

- Ending segments whenever $001E != 3 silently discarded every item pickup: collecting the Morph Ball
  switches $001E to 9 (wait timer) during the fanfare. Segments now end only on game over ($001E = 4).
  With that fix: Morph Ball within 10 s, 44 rooms after 110 s (stuck at 19 rooms from 50-90 s first).
- Throughput inside Go-Explore: ~470K frames/s (vs ~750K raw emulation), so the explorer loop costs ~35%.
- "Background layouts seen" keeps rising while rooms are flat (scrolling within a room makes new
  layouts), so it can't distinguish a stall from progress; the Metroid room count can.
- Checkpoints: ~2 KB per archived place compressed.

## 2026-11-24: 30-minute hand-made-places baseline (`runs/baseline-30min`)

18 workers, 855M frames (~478K frames/s), 8,551 places.

| time | rooms | notes |
|---|---|---|
| 10 s | 10 | Morph Ball |
| 70-80 s | 46-59 | first Missile Tank (max missiles 5); Norfair (verified by screenshots) |
| 130 s | 77 | |
| 6-10 min | 93 | plateau |
| 12 min | 131 | |
| 18-26 min | 143 | plateau |
| 30 min | 151 | still only Morph Ball + 5 missiles; no Bombs, energy tanks or bosses |

- Likely the red door that needs 5 missiles (the same wall Antithesis describes in
  https://antithesis.com/blog/2025/metroid/): places count max missiles, not current missiles, so
  "saved 5 missiles at the door" and "spent them" are the same place. Not yet confirmed.
- Norfair states in the archive show EN 00-01: places ignore energy, so near-dead states are kept.

## 2026-11-24: speed levers, round 1

Races: `python race.py <name> <minutes> "<label>=<flags>" ...` (3 seeds x 6 workers each, run side by side).
2.5 minutes at 6 workers is ~50 s of whole-machine time, so these races only cover the early game.

- **Correction to the throughput table above:** `checks.benchmark` presses random buttons including
  START, so the game is often paused, which is cheap to emulate. Real in-game emulation is ~39-44K
  frames/s per process, ~480-500K across the machine, which Go-Explore already reaches (~478K).
- Worker bookkeeping is now ~3-6% of worker time (`python -m checks.profile_worker`), after reading
  place bytes through `Emulator.view()` instead of building the 10 KB memory array each step.
  Raw speed is at its ceiling; further gains must come from wasting fewer frames.
- Ending segments after 20 steps without a new place is much worse (5 vs 16 rooms in 1.5 min): 10% of
  new places need 50+ steps of effort since the previous one, 1% need 94+ (measured over a 90 s run).
- 300-step segments are slightly worse than 100 (15-17 vs 17-19 rooms, 880-970 vs 1000-1080 places,
  all 3 seeds agreeing).

## 2026-11-24: the "red door wall" was two bugs and one real problem

- **Bug: SELECT was left out of the button set** ("it just switches weapons"), so missiles could never
  be fired: all 8,558 states of the first 30-min run had the beam selected and 0 or 5 missiles. Fixed;
  the only excluded button is now START. Lesson: never prune actions with game knowledge.
- **Bug: the room count double-counted Brinstar.** The area byte reads $00 or $10 for Brinstar; 57 of
  139 "rooms" in one checkpoint were duplicates (81 real map cells). Every room count before this entry
  is inflated ~1.7x. Areas now use the low 4 bits, in both progress and hand-made places.
- **Real problem: missiles get spent before they're needed.** 30-min run with SELECT
  (`runs/baseline-select`, 895M frames, 12,261 places): reached 10 max missiles (vs 5) but no Bombs,
  tanks or bosses. Its archive shows missiles fired often but almost always to empty: (max 5, 0 left)
  3,732 states vs (5, 5) 59; (10, 0) 1,346 vs at most 5 left with max 10. A place keeps its first state,
  and "here with missiles" equals "here without", so red doors are reached empty-handed. This is the
  wall Antithesis fixed by hand ("prefer more missiles"); we need a generic way to notice resources.
- The stall rule (archive growth under 1% in 10 min) never fired: places grew 57% in the last 10 min
  while items stayed flat. New places are cheap; it measures wandering, not progress.

## 2026-11-24: keeping states by learned promise or by empowerment

- **Learned promise (`promise.py`, `python -m checks.promise_check`)**: a model from raw memory to
  "new places found per trip", trained on a 4-minute run resumed from the stuck archive. Only 231
  discoveries in 411,775 trips, so too little signal: 23% deviance explained on held-out places (95%
  on training), refilling missiles *lowered* predicted promise, and the top bytes looked like room
  and enemy data. Outcome-based promise can't learn the value of something that has never paid off.
- **Hand-given "keep the state with more missiles"** (resumed from the stuck archive, 2.5 min, 3 seeds):
  no difference from keeping the first state.
- **Empowerment (`empowerment.py`)**: replay random buttons from one save state; because emulation is
  deterministic, memory bits that differ between replays were changed by the buttons. Paired test
  (`python -m checks.empowerment_check`): the same state edited from 0 to 5 missiles scores higher in
  93% of 100 states (8 replays x 30 steps); flipping a never-varying byte changes it in 0%. Cheaper
  settings: 4 x 10 steps still 81% higher / 10% lower; 2 x 15 drops to 55% / 21%.
- **Keeping states by empowerment** (fresh 15-min run, `runs/empowerment-15min`, 4 x 10 replays per
  scored state; new places plus one sampled revisit per segment scored): exploration throughput fell
  to ~330K frames/s, yet milestones came 1.5-1.8x sooner than the keep-first 30-min run (first
  missiles 2:24 vs 4:18, Norfair 3:10 vs 4:46), and it collected the first energy tank of any run
  (14.7 min, Brinstar map 7,25, without the Long Beam). But it did not keep ammo: 95% of states with
  missile capacity are empty, the same as keep-first (93%). Likely because scores vary ~4x between
  states while ammo moves them ~6%, so unpaired comparisons ignore ammo; and random play spends
  missiles within seconds, so full-ammo revisits are rare. One run each; not yet repeated with seeds.
- The walkthrough route (Long Beam, then lava corridors with an energy tank) is an order, not a
  requirement: the energy tank area was reached without the Long Beam.

## 2026-11-24: rarity-weighted empowerment, and why "rare" isn't enough

- On 100 realistic pairs (different states for the same place from two runs, one edited to 5 missiles;
  `python -m checks.rare_control_check baseline-select empowerment-15min`), picking the armed state:
  plain empowerment total 65%, rarity-weighted "what only I can change" 70%, rarity-weighted total per
  state 70%. Paired (same state) the plain total got 93%: most of the signal is lost to differences
  between states.
- Fresh 15-min run keeping states by rarity-weighted empowerment (`runs/rare-empowerment-15min`): early
  milestones at the same pace as plain empowerment, second Missile Tank at 3:20 (earliest of any run),
  final 82 rooms, Morph Ball + 10 missiles, no Long Beam / tanks / Bombs. Ammo kept no better: states
  with missile capacity and any ammo left: keep-first 7%, empowerment 6%, rare-empowerment 7%.
- Ranking bytes by how often random replays can change them (400 states, 8 x 30): ~2,500 bytes are
  changeable in 0.5-30% of states. Current missiles ($6879, 3.5%) sits among enemy tables ($04xx-$05xx),
  room data ($6Bxx), max missiles ($687A) and tanks ($0107). Rarity alone can't single out resources,
  so adding "rare" bytes to places would explode the archive.
- Supply looks like the real limit: random play spends missiles within seconds, so full-ammo states are
  ~1-2% of states with capacity in every run, whatever the keep rule.

## 2026-11-24: vitals, safety, and the limits of short random probes

- **Resource proxy** ("my buttons change it, it holds still when I do nothing";
  `python -m checks.resource_vital_check`): cuts 2,497 sometimes-changeable bytes to 158; current
  missiles, weapon and max missiles pass, items barely miss (80% still), plus ~150 others (mostly $62xx-$63xx).
- **Generic danger** (share of random-play replays that end with buttons changing < 20 bits): agrees
  with real game over in 84% of states. It exposed that archives are mostly near death: 387 of 400
  sampled states had energy 0-9. Final archives, share of states at energy 0-2: keep-first 95%,
  empowerment 82%, rare-empowerment 69%, safety keep 66%, safety + powerful selection 71%.
- **Keeping the safest state per place** (`runs/safety-15min`): only modestly healthier by the end
  (its 5-min checkpoint looked much better, median energy 6, but that was early-archive bias).
  Supply again: healthy states rarely arrive to be kept.
- **Favoring stronger states when choosing where to explore** (`--selection powerful`,
  `runs/safety-powerful-15min`): 1.5-2.5 min behind on every milestone, 89 rooms, no healthier. A bias
  toward safe states pulls exploration away from the frontier. Failed lever.
- **Counterfactual edits with short random replays** (`python -m checks.counterfactual_check`): nearly
  blind. Editing current missiles changes empowerment by 0.4%, health by <1%; weapon 7%, items 4%. Of
  383 proxy-flagged bytes, 1% have an effect over 5%. Short random play rarely fires missiles or dies,
  so it can't reveal what only matters over longer, purposeful play.
- **Learned danger from raw memory** (`vitals.py`, `python -m checks.danger_model_check`): trained on
  4,000 states labeled by random play (lost control in 53% of replays). Held-out AUC 0.73. Raising
  health from <=5 to 29 lowered predicted danger in 100% of 2,827 states (median -0.03); editing 200
  random other bytes changed it by 0.00, none as much as healing. Deaths are common, so this signal is
  dense enough to learn "health matters" from random play; the effect is consistent but small.

## 2026-11-24: resources are worth what the player can do with them

Family tree of a 5-min keep-first run (`runs/family-5min`, 4,953 places; parents now recorded):
depth up to 174, 63% of places have no descendants. Comparing places created at similar times,
healthy places (energy 10+) have *fewer* descendants (log-descendants -0.49 vs others), near-dead places
average, places with ammo slightly fewer (-0.08). For a random-button explorer, health and ammo barely
help discovery: new territory is found by lineages that push into danger and take damage, and ammo's
one use (red doors) is almost never achieved by random play. This explains why every keep/selection rule
based on power (empowerment, rarity, safety) failed to change progress: the explorer can't use the
power. Resources gain value only for a player that can act deliberately.

## 2026-11-24: correction - health causally expands reach (the family-tree result was confounded)

`python -m checks.health_reach_check family-5min 100 30`: 100 recently discovered (frontier) states
with energy <= 9; each copied with energy edited to 29; 30 random 100-step segments from both, same
seeds. New places reached per state: 0.03 low vs 1.26 healed; healed reached more in 21% of states,
fewer in 0%. Segments ending in game over: 70% low vs 19% healed. The previous entry's "healthy places
have fewer descendants" reflected *where* healthy states are (safe, explored areas), not what health
does. Frontier states arrive nearly dead, so most exploration from the frontier dies: health supply at
the frontier is a bottleneck.

## 2026-11-24: health supply fixed, progress not; recordings for learning

- **Health bands in places + keep the healthiest** (hand-given diagnostic: energy bands 0-4 / 5-14 /
  15-29 / 30+; `runs/health-buckets-15min`): the archive became healthy (median energy 14, 72% of
  states at 10+, 1% at 0-2, vs 1 / 5% / 66% for the safety keep rule), with ~3.5x as many places
  (34,986). Progress unchanged: 97 rooms, Morph Ball, 10 missiles, one energy tank at 13.3 min, no
  Long Beam. Healthy frontier states are necessary but not sufficient: the red door still needs a
  coordinated sequence random play doesn't produce.
- **Recordings** (`go_explore --record FRACTION`, default 0.1): a 30-s run saved 4,410 segments
  (~87 steps each). `python -m checks.replay_check`: 200 of 200 sampled recordings match their
  start-state checksum and replay to identical memory twice.

## 2026-11-25: first learned player (hindsight goal reaching)

`python -m checks.policy_trips_check policy-data 4000 300` (run under `tools/capped 16G`). Data: a 5-min
run recording 20% of segments (96,590 recordings, 7.5M steps); trained on 4,000 recordings (312K steps,
~3,080 varying bytes), 5,000 updates. Test A: 164 short trips (goal 10-30 steps ahead on held-out
recordings, 2x that many steps, 25% sticky actions); places used only to judge.

- **Shortcut found and removed.** First version: loss 1.42 (3.22 = guessing), heavy use of the goal
  (swapping goals raised loss to 3.8), yet no better than random at trips (52% vs 45%; closed 53-59% of
  distance vs random's 63%). Cause: $0014 (the game's controller state) reveals the button just pressed
  100% of the time, so the model copied the goal's held button. `experience.input_echo_bytes` now drops,
  from data alone, any byte that predicts the pressed button >= 90% of the time (here exactly one).
- After the fix: loss 2.22 train / 2.44 held out (generalizes). Trips reached: learned (sampled) 60%,
  closing 75% of distance; most-likely-button 46%; random 45% (63%); exact replay of the recorded
  buttons 92% (94%). Short trips barely suffer from sticky noise when replayed.
- Memory: a data loader that indexed an npz inside a loop hit 52 GB (each slice kept a full copy).
  Fixed; runs now use `tools/capped` (systemd scope with MemoryMax).
- Timing: building data 10K steps/s (replay + 10 KB memory copy per step); training 63 updates/s on CPU
  (batch 512, ~9,240 inputs); one learned decision ~360 us vs ~80 us per emulator step.

## 2026-11-25: JAX on the AMD GPU (RX 7900 XT) via Nix

`nix/jax-rocm.nix`: AMD's `jax-rocm7-pjrt` / `jax-rocm7-plugin` 0.12.0 wheels from PyPI, autopatchelf'd
against nixpkgs' ROCm 7.2.4. The wheels also need AMD's renamed copies of libdrm, libdrm_amdgpu and
libnuma (`librocm_sysdeps_*`) whose symbols carry `AMDROCM_SYSDEPS_1.0` version labels; nixpkgs' libdrm
and numactl are rebuilt with a version script / renamed labels and renamed sonames to match. nixpkgs
packages only the CUDA plugins. Devshell sets ROCM_PATH, no preallocation, max 90% VRAM.
`python -m checks.gpu_check`: 4096^2 fp32 matmul 6.1 TFLOP/s on the GPU vs 1.9 on the CPU.

- For comparison, nixpkgs' prebuilt `torchWithRocm` (5.9 GB download) trained the same network shape
  at 767 updates/s (batch 512).
- Policy training: copying each batch from the host gave only 123 updates/s; keeping the dataset on the
  device and sampling there inside compiled `lax.scan` chunks gives 311 updates/s (vs 63 on CPU),
  including compilation. Single decisions run on the CPU (166 us jitted); on the GPU one took 806 us.
- Known plugin bugs: compiled loops of ~300+ updates segfault inside `GpuExecutable::ExecuteThunksImpl`
  (100 per call works; disabling command buffers only moves the limit), and every JAX process
  segfaults at interpreter exit (exit code 139), even after a bare `import jax`; results are unaffected.
- New bottleneck: building training data by replay, ~9,500 steps/s in one process.

## 2026-11-25: the GPU crashes were a ROCm version mismatch

AMD's `jax-rocm7` 0.11.2-0.12.1 plugins are built for ROCm 7.14.x (PyPI summary: "ROCm:7.14.0"); nixpkgs
has ROCm 7.2.4. On nixpkgs' ROCm, core dumps showed the mid-run crashes in
`rocr::core::Runtime::AsyncEventsLoop` (libhsa-runtime64) and the exit crash in an `amd::smi` destructor
during exit handlers. `nix/jax-rocm.nix` now runs the plugin on AMD's own ROCm 7.14.0 nightly wheels
(`rocm_sdk_core` + `rocm_sdk_libraries_gfx110x_all` 7.14.0a20260612 from rocm.nightlies.amd.com/v2/
gfx110X-all, ~1.4 GB; the older gfx110X-dgpu folder stopped at 7.10), which also ship AMD's real
`librocm_sysdeps_*`, so the libdrm/libnuma rebuild is gone. On the matched runtime: queued executions,
1,000-update compiled loops and interpreter exit all exit 0. Steady-state training (synthetic data,
`python -m checks.train_speed_check 512 1000`): ~460 updates/s at batch 512 vs PyTorch's 767.
Caveat: nightly wheels may disappear from AMD's index; the pinned hashes keep builds reproducible while
the files are in the store. Stable 7.13.0 exists on repo.amd.com/rocm/whl/gfx110X-all.

## 2026-11-25: JAX training at PyTorch speed

Steady-state, synthetic data shaped like the real thing (`python -m checks.train_speed_check 512 1000`),
batch 512: ~460 updates/s -> 639 after dropping the redundant goal-minus-observation input (the first
layer is linear, so it adds nothing; 9,240 -> 6,160 inputs) -> 955 with bfloat16 matrix multiplies
(float32 parameters and accumulation). PyTorch's eager fp32 reference was 767; at equal precision JAX is
~83% of it. Quality unchanged (Test A: held-out loss 2.438 vs 2.46 before; trips 58% vs 55-60%).
bfloat16 is for training only: on the CPU, where the player acts, it made a decision 415 us vs 153 us
in float32. Building training data by replay (~9,400 steps/s, one process) is now the slowest stage.

## 2026-11-25: more data alone doesn't make a better goal-reacher

Training data is now built straight into GPU memory (`experience.build(on_device=True)`; 60K recordings /
4.7M steps peak at 17.7 GB host vs being killed at a 30 GB cap before) at ~95K steps/s. Test A
(`python -m checks.policy_trips_check policy-data --train N --updates U`, ~160 trips each, +-4%):

| recordings | updates | held-out loss | trips reached (random) |
|---|---|---|---|
| 4K | 5K | 2.437 | 58% (45%) |
| 20K | 20K | 2.272 | 61% (44%) |
| 60K | 40K (batch 512) | 2.234 | 54% (41%) |
| 60K | 10K (batch 4096) | 2.295 | 57% (41%) |

Loss improves slowly with data; trip success stays ~55-60%, 13-16 points over random, far below
exact replay (92%). Hindsight from random play is capped by how poor a teacher random play is. Next:
self-improvement (GCSL-style): the player makes goal-directed trips, they're relabeled with where they
actually went, and it retrains on them.

## 2026-11-25: why copying random play caps the player

- **Self-improvement** (`python improve.py policy-data --rounds 4 --train 20000 --trips 20000`, 600 fixed
  held-out trips; random 42%, exact replay 92%): learned player 57% -> 61% -> 59% over rounds 0-2, then
  GPU out of memory in round 3 (previous round's 8.7 GB data still alive; fixed).
- **"Already matches the goal?" inputs** (one flag per byte; not linear, unlike the dropped difference
  input): round 0 rises from 57% to **65%** of trips (closing 73% -> 81% of the distance). Training 743
  updates/s (1.5x wider input).
- **Gap diagnostic** (`python -m checks.gap_accuracy_check policy-data`): predicting the pressed button is
  ~21% right at every goal distance 1..32, flat.
- **Ceiling** (`python -m checks.button_ceiling_check policy-data`): pressing each of the 25 button combos
  for one step from sample states gives only ~7.5 distinct outcomes (in the chosen bytes), so no model can
  name the pressed button more than ~30% of the time; ~33% after 4 steps. The model is at ~70% of that.
  No pipeline bug: most buttons are interchangeable at any moment, so "which button did random play
  press?" is mostly unanswerable, and imitating it yields a blurry, dithering player. Next: score actions
  by how likely they lead to the goal (contrastive goal-conditioned RL) instead of imitating random play.

## 2026-11-25: the missing piece is a distance, not search depth

Same 600 held-out trips (random 42%, exact replay 92%, imitation player 62%).
- **Contrastive critic** (`critic.py`, separate state-action and goal encoders, InfoNCE, geometric futures
  mean 16): 49%. Separate encoders can't compare state and goal byte by byte, and negatives from other
  recordings let it win by recognizing rooms.
- **Search player** (`trips._searched`; tries all 25 buttons held N steps in the emulator each step, keeps
  the best outcome; uses save states, so a teacher, not a way to play; `python -m checks.search_trips_check`):

  | distance used | hold 1 | hold 2 | hold 4 |
  |---|---|---|---|
  | memory bytes matching the goal (generic) | 58% | 58% | 60% |
  | hand-made place distance (diagnostic) | 54% | - | **83%** (closes 92%) |

  Bugs fixed on the way: the hold length set in the main process never reached worker processes (all
  runs used the default), and ties went to the first button ("press nothing"), so a coarse distance stood
  still (39% before random tie-breaking). With a good distance, greedy 16-frame lookahead nearly matches
  exact replay: the bottleneck is the distance measure. Next: learn a distance (steps apart) from
  recordings and search with it.
- **Learned distance** (`distance.py`: same inputs as the policy, classifies the step gap into buckets
  0/1/2-3/4-7/8-15/16-31/32-64/far; pairs 0-64 steps apart in a recording plus 25% from other recordings;
  20K recordings, 20K updates): search with it (hold 4) reaches **71%** of trips, closing 87% of the
  distance, vs 60% for matching bytes and 83% for the true distance. Best generic result so far.

## 2026-11-25: iteration speed (`python -m checks.stage_timing_check policy-data`)

| stage (4K recordings, 200 trips) | before | after |
|---|---|---|
| choose bytes | 6.0s | 3.3s (incl. starting the worker pool once) |
| sample 200 trips | 2.8s | 0.2s |
| build 4K recordings | 6.3s | 4.0s |
| train player / distance, 5K updates | 11.9 / 16.4s | 7.6 / 11.8s |
| 200 random / learned / search-learned trips | 2.4 / 12.5 / 13.2s | 0.1 / 0.9 / 4.5s |

Causes, each measured before fixing:
- Trip workers launched one after another (ready 0.4 s to 8.3 s): the player's 19 MB went as a startup
  argument, and each launch blocked until the previous worker had read it. Now via a /dev/shm file.
- More workers made learned trips slower (1 worker 2.1 s, 18 workers 9.0 s): one decision at a time
  reads the whole 19 MB first layer, so 18 workers saturate memory bandwidth (~34 GB/s). A 2 MB player
  scaled fine. Workers now run up to 32 trips in lockstep and decide for all in one batch.
- Every pool start re-imported the main script, and so JAX, in 18 processes (2 s vs 0.09 s without JAX),
  and every build/sample/run started a pool. Now one pool per run (`workers.py`).
- The workers' CPU-only JAX settings never applied (JAX was already imported via the main script), so all
  workers initialized the GPU. Now set in the environment workers inherit.
- Compiling training code: JAX's disk cache (flake env) saves ~4 s per model on later runs.
Unchanged behavior: random and replay players give exactly the same 42% / 92% on the 600 held-out trips.

## 2026-11-25: first distillation of search (`python distill.py policy-data --distance-train 20000 --distance-updates 20000 --trips 5000 --policy-train 20000 --policy-updates 10000`, 4m20s)

Search teacher with the learned distance: 73% of the 600 held-out trips. Players with no lookahead,
trained with hindsight goals:
- random play only (20K recordings): 60%
- random play + 5K teacher trips: 59%
- 5K teacher trips only: **64%**

A small gain from far less data (5K short trips vs 20K recordings), but the labels are still blurred:
the recorded buttons include the 25% sticky-noise repeats, and hindsight goals ignore the goal the
teacher was actually aiming for. Next: record the teacher's own choices and train on its real goal.

## 2026-11-25: what students should learn from the search teacher (`python distill.py policy-data`)

Teacher (learned distance + 4-step lookahead): 73% of the 600 held-out trips. Students, no lookahead:

| student | 5K teacher trips | 10K teacher trips |
|---|---|---|
| hindsight goals, buttons as pressed | 64% | **68%** |
| teacher's real goals, teacher's chosen button | 56% | - |
| teacher's real goals, regress all 25 button scores | - | 59% |
| same, scores minus the step's average | - | 57% |

(random-play-trained player: 60-62%.) Real-goal students memorize: 33% of the teacher's buttons right on
trained-on lessons vs 14% held out, and held-out loss worsens with training (2.84 -> 3.02). Real goals give
one goal per trip; hindsight gives many per trip. Teacher choices are also spread (no button over 9%).
More teacher trips help hindsight students: 64% -> 68% for 5K -> 10K.

## 2026-11-25: what students should learn from the search teacher (`python distill.py policy-data`)

Teacher (learned distance + 4-step lookahead): 73% of the 600 held-out trips. Students, no lookahead:

| student | 5K teacher trips | 10K teacher trips |
|---|---|---|
| hindsight goals, buttons as pressed | 64% | **68%** |
| teacher's real goals, teacher's chosen button | 56% | - |
| teacher's real goals, regress all 25 button scores | - | 59% |
| same, scores minus the step's average | - | 57% |

(random-play-trained player: 60-62%.) Real-goal students memorize: 33% of the teacher's buttons right on
trained-on lessons vs 14% held out, and held-out loss worsens with training (2.84 -> 3.02). Real goals give
one goal per trip; hindsight gives many per trip. Teacher choices are also spread (no button over 9%).
More teacher trips help hindsight students: 64% -> 68% for 5K -> 10K.

Seed noise check (hindsight students on the cached 20K-trip teacher, 600 held-out trips):

| teacher trips | 10K updates, seeds 1/2/3 | 30K updates |
|---|---|---|
| first 10K | 61 / 61 / 63% | 65% |
| all 20K | 63 / 66 / 64% | 66% |

The earlier 68% (10K trips) was a lucky draw; seeds and data move results ~3 points. Distilled students
sit at ~63-66%, a few points over random-play-trained players (60-65%) and well under the teacher (73%).
Short-trip success is not where big gains are; next is chaining trips from power-on (Test B).

## 2026-11-25: Test B, start of game to Morph Ball, no save states (`chase.py`, 100 attempts, sticky 0.25)

| setup | reached Morph Ball |
|---|---|
| archive chain as waypoints (4), any player | 0% (best learned attempt: 3/4 waypoints) |
| clean stitched route (`route.py`, 132 steps), waypoints every 10 steps, distilled student | 7% |
| same route shortened to 101 steps (coarse-to-fine waypoints) | **25%** (spacing 20: 20%) |
| + one round of practice around the route (`practice.py`) | **70%** (rounds 2-3: 62%, 67%) |

- Per-hop test on the archive chain: the learned player handles 3 of 4 hops (76-82%) but the 2nd hop's
  waypoint (an odd mid-jump spot exploration happened to save) is 0-5% for every player, even search with
  the true distance. The route, not the player, was the main bottleneck.
- Route stitching: grow a replayable path hop by hop from the best (furthest, soonest) of 200 attempts.
  Shortening re-stitches with the path's own states as waypoints, sparse first (dense waypoints make the
  player retrace detours): 132 -> 101 steps, about 6.7 s of game time. Still some dawdling.
- Practice: from 1000 random route points knocked off by 0-15 random buttons, keep the fastest of 8
  attempts to rejoin 1-3 waypoints ahead (95-100% recover); retrain (hindsight) on teacher trips + these.

## 2026-11-25: shorter route; advantage weighting

- Shortening with the practiced player, 1000 attempts per round, spacings 100..20: 101 -> **67 steps**
  (~4.5 s of game time; first 132). `python route.py policy-data --resume --player ... --attempts 1000`.
- Practice on the 67-step route (1000 knocked-off starts, 993 recovered, 450K emulator steps), then two
  players on identical data (`python practice.py policy-data --compare --player ...`), Test B, 100 attempts:
  plain hindsight **63%**, advantage-weighted (learned distance, AWR, temperature 1) **51%**. No gain; the
  distance (trained on random play) is probably too noisy per step to grade single moves.

## 2026-11-25 (night): design review; a no-learning route follower wins

Independent review (second agent) points: the learned parts only follow routes the random archive found
(system ceiling = random Go-Explore's ceiling); hand-made places are load-bearing in training (breaks the
"works on Zelda" test); a third of the code is logged failures.

- **Generic "reached" test** (`python -m checks.reached_check policy-data`): agreement with hand-made place
  equality on held-out pairs: learned distance AUC 0.75, share of matching bytes AUC 0.84. Neither is a
  drop-in replacement.
- **Automatic place bytes** (`python -m checks.slow_bytes_check policy-data`): ranking bytes by slowness, or
  by entropy / change rate, does not find map x/y (ranks ~1500-2650 of 3093): many bytes differ between
  archive states yet rarely change within a recording. Per-byte statistics: ruled out.
- **Route follower, no learning** (`route.Follower`: press the route's button at the route state with the
  most bytes equal to the current memory; `python chase.py policy-data --route ... --follower --players
  learned-greedy`): **92%** to Morph Ball from the start, vs 70% for the practiced student and **35% for
  blind replay** of the same buttons under the same sticky noise. Closed-loop nearest-neighbour lookup on raw
  RAM beats the trained network by a wide margin (cf. episodic control).

## 2026-11-25 (night): archive keeps paths; complexity review and pruning

- **Paths in the archive** (Go-Explore's original design): every place keeps the shortest replayable button
  path from the start state; workers rank candidates by path length. 1-minute run: 200/200 sampled paths
  replay to their place (`python -m checks.path_check <run>`), median 522 steps; speed unchanged (~490K
  frames/s). This replaces stitching routes from archive parent chains, which got stuck after 14-18 of 110
  waypoints toward missiles (random or learned attempts) on odd waypoints (door transitions, near-death
  lineages).
- **Random attempts can stitch** the Morph Ball route (367 steps) but cannot shorten it; the learned student
  stitched 132 and shortened to 67. Learning helps route *finding*, not route *following*.
- **Complexity review** (Hickey / Ousterhout / Grug): `trips.py` braids the trip runner, a 7-way player
  string switch and Metroid-only success tests; exploration has its own actor/pipe workers beside
  `workers.py`; "route / path / chain / waypoints" name one idea (start state + buttons); `chase.py` grew 6
  modes. Removed now: keep rules (empowerment, rare-empowerment, safety, more-missiles, more-health) and
  scores, selection modes (productive, powerful), `empowerment.py`, `vitals.py`, `promise.py`, `critic.py`,
  `improve.py` and their checks (all logged failures; in git history). Deferred until the path-follower
  results settle what survives: players as values with one interface, injected success test, one worker
  system, one path concept.

## 2026-11-25 (night): following archive paths; compounding

`runs/paths-15min` (shortest-path archive, 15 min): 87 rooms, Morph Ball, 10 max missiles, Norfair;
300/300 sampled paths replay. Shortest stored paths: Morph Ball 58 steps, missiles 2192 steps.

| follower on the archive path (100 attempts, sticky 0.25) | reached |
|---|---|
| Morph Ball (6 waypoints) | 60% (vs 92% on the 67-step stitched route) |
| missiles (220 waypoints) | 0%; median 43/220 waypoints, best 93; 20% died |
| same, follower searching only the 30 states before its waypoint | 0%; median 27/220; 4% died |

Per hop (30 attempts each, from the path's own state): most hops 87-100%, only 2 of 220 under 50%, yet
the product over all hops is ~0. Failure is spread thin: a single route followed closely compounds to zero
over long horizons (99%/hop over 220 hops = 11%; the game is ~50x longer). Shortening the 2192-step path
with the student got stuck (it never learned that territory). A player that can recover from anywhere
near the route is required, not a better route.

## 2026-11-25 (night): the exploration wall is not resources or budget

- **Resource-aware places** (hand-given diagnostic: current missiles + energy bands; `runs/resources-15min`,
  15 min): 49,448 places (6x), 77 rooms, Morph Ball, 10 max missiles; nothing new. Wall unchanged.
- **Budget?** (`python -m checks.armed_check resources-15min 3000 10`): 30,000 random segments from 3,000
  states holding 5+ missiles: **0** reached a new room, item, area or missile capacity. Not a selection
  budget problem; the explored region is saturated for random play.
- **Frontier** (`python -m checks.frontier_check`): 14 room edges face unvisited map cells; nearly every
  state there has 2-3 energy and 10 of 14 never held a missile. New territory is only reached by
  lineages that spent everything.
- **Transport** (`python -m checks.transport_check`): carrying the strongest state on a door's stored path
  to the door with the follower (best of 50 per hop, save states allowed) worked for 3 doors (5-9
  missiles, 23-36 energy at the edge): **0 of 600** random segments from there reached anything new.
  A scripted probe (switch to missiles, shoot, walk through) at one such edge didn't pass either: unclear
  whether these edges are real passages; asked a research agent for the game's layout facts.
- **Follower with remembered recoveries** (`chase.py ... --recovery-rounds 2`): 48K entries, every attempt
  stuck at waypoint 8/220 (vs median 43 without): a recovery entry near the route poisons a deterministic
  lookup. Parked: playback only matters once exploration can reach further.

## 2026-11-25 (night): the wall is distance in place x inventory, not waste

- **Long Beam red door** (map y 5, x 7; facts from the disassembly via a research agent: 5 missile hits,
  beams don't count, opens for good): room (5,8) beside it is reached 80+ times in every run, **never with
  a missile**; room (5,7) never entered.
- **Causal test** (`python -m checks.red_door_check resources-15min 300`): 20 door states x 300 random
  segments: 0% enter (5,7) as found; **0.18%** (11/6000) with 5 missiles edited in. Random play can open it
  when armed.
- **Frugal exploration** (diagnostic: SELECT combos 10x rarer, + resource places; `runs/frugal-15min`):
  80 rooms, 60,948 places, 48 states at the door, all with 0 missiles. Wasting missiles is not why.
- Conclusion: missiles come from far away (room 11,18); carrying them back means re-crossing territory that
  is only "new" because of the inventory. Exploring place x inventory with uniform random segments is
  multiplicative in items: hopeless for the whole game. Needed: composition, i.e. travel across known
  territory with what you carry. Second-agent review agreed and added: playback needs re-planning, and timed
  skills (bomb jumps, ice platforms) will need reusable action chunks.

## 2026-11-25 (night): the archive as a map (`graph.py`): travel is brittle

Locations (place minus inventory) and edges (button chunks between them) from replaying 3000 stored paths
+ 20,000 recorded segments: 3,397 locations, 17,645 edges (stored paths alone only lead outward from the
start, so there was no way back). `graph.travel` plans the shortest chain and makes each hop by known
chunks, then random retries, accepting arrival further along, banning failed hops and re-planning.
`python -m checks.travel_check resources-15min 18 300 3000`: 0 of 18 armed states reached the Long Beam
door. First version: hops taken by the first chunk that works spent everything (arrive 0 missiles, 0-3
energy). Keeping the arrival that holds the most (hand-given missiles, energy) preserved missiles but
journeys still drained energy and bounced inside Norfair rooms until the re-planning limit. Fixing hops
one by one is hill-climbing on map details; parked in favor of restarting exploration per acquisition.

## 2026-11-25 (night): exploration layers from the first missiles (`--start-state`)

Fresh exploration from a state just after the first missile pickup (room 11,18; 5 missiles, 36 energy;
`cache/start-first-missiles.state`), 15 min each:
- resource places (missiles + energy bands): 52 rooms, 54,648 places; never reached the door's row.
- plain places: **88 rooms** (most of the night), 5,156 places; door room (5,8) reached 44 times, all with
  0 missiles. Random play spends the 5 missiles on the long walk back, even when every lineage starts
  armed.
- plain places + frugal play (SELECT 10x rarer): **94 rooms** (most of the night), 7,532 places; door room
  reached 86 times, all with 0 missiles. The seed starts with missile mode off (B alone fires nothing), but
  a rare SELECT leaves missile mode on for hundreds of steps, so the walk back drains them anyway.
- Conclusion for the night: every random-exploration variant (resource places, frugal, fresh layers, map
  travel) delivers the Long Beam door empty-handed. Carrying a resource across known territory to where it
  is needed requires deliberate behavior; random play with save states does not provide it.

## 2026-11-25 (morning): hoarding carries missiles to the door

Josh's framing: hoard anything spendable, without proof it's useful (cf. RPG potions, a mathematician's
lemmas). Implemented as an archive keep rule, not behavior: `--keep-more <memory index>` ranks a place's
candidate states by the value of that byte (more is better), then path length. Exploration still presses
random buttons (spends freely); the archive just remembers the richest visit to each place. Diagnostic:
the missile byte is named by hand (index 4217); the generic version would use automatically detected
spendables.
- Layer from the first missiles, plain places, hoarding missiles (`runs/layer-keep-15min`): 94 rooms;
  **4,001 of 4,468 places hold 5 missiles; the door room has 32 states holding 5** (0 in every earlier
  variant). No entry beyond the door in 15 min.
- Opening depends on height (`python -m checks.red_door_check resources-15min 300`, per state): all 11
  successes came from 3 states high in the room (room y 52-87), ~1-2% each; 17 lower states: 0/300.
- **Long Beam!** Same setup run for 45 min (`runs/layer-keep-45min`): the Long Beam at **176 s**; then a
  stall: 97 rooms, 16,875 places, 10 max missiles, no Bombs in the remaining 42 min. Hoarding only
  missiles let energy run down everywhere (the best Long Beam state with 5+ missiles had 14 energy).
- `--keep-more` now takes several "index:scale" terms, summed (hoard missiles and energy together).
- **Finding spendables automatically** (`python -m checks.consumables_check policy-data`, 3000
  recordings): "decreases far more often than increases, in small steps" puts missiles 27th and energy
  (tens) 24th of ~10K bytes; also requiring persistence across scene changes doesn't help (the junk persists
  too); requiring rare changes (< 0.2% of steps) lifts them to **10th and 11th**. A paired test (two
  random plays from one state end different) separates missiles (4%) from most junk (0-1%) but not energy
  (1%). Next: hoard the automatic top 12, each divided by its largest observed value, and see whether the
  Long Beam still falls.

## 2026-11-25 (midday): layer 2 gets Bombs; generic hoarding needs precision

- **Layer 2** from the strongest Long Beam state with 5+ missiles (7 missiles, 14 energy;
  `cache/start-long-beam.state`), hoarding missiles + energy tens (`--keep-more 4217,263`), 30 min
  (`runs/layer2-keep-30min`): **193 rooms, Brinstar + Norfair + Kraid, Bombs, Long Beam, 1 energy tank,
  15 max missiles**. Second red door opened. Twice the rooms of any earlier run.
- **Generic hoarding, automatic top 12** (two seeds, 15 min from the first missiles): 114 / 119 rooms, an
  energy tank, **no Long Beam**. The door room's states hold 0-2 missiles (hand hoarding: 5-10): missiles
  are 1 of 12 summed terms, so the junk bytes decide what is kept. Hand hoarding of missiles alone, in turn,
  left median energy at 1-2; generic hoarding kept it at 13-21.
- Detector precision: requiring that two random 120-step plays from one state end with the byte different
  in at least 2% of states lifts **energy (tens) to 2nd and missiles to 3rd** (behind bytes 35 and 40).
  Running: generic hoarding with the automatic top 4 (35, 40, energy tens, missiles), two seeds.
- **Automatic top 4 (sum)** (`runs/hoard-top4-s1`, 15 min): 119 rooms, energy tank, median energy 64, but
  door states hold 0/2/4 missiles, never 5: the sum traded a missile for energy. A red door needs exactly 5.
- **Pareto hoarding**: each place keeps every visit no other visit beats on all hoarded bytes (equal
  holdings: shorter path wins), so nothing is traded. First version appended a new entry whenever a visit
  beat a kept one: ~50K stored, ~4.5K active over ~2K places after 5 min (3 seeds x 6 workers, `race.py`);
  now a beating visit takes over the beaten one's slot. `--stop-at-item` ends a run at a milestone.
- Fast-protocol lesson: 3 seeds x 6 workers x 5 min equals ~1.7 min of a full run: too short for the
  Long Beam (3 full-run minutes before); judge by proxies (armed visits at the door), not the rare event.
- **Pareto with place-first selection** (3 seeds x 6 workers x 8 min, vs missiles-only hoarding): Pareto
  median energy 24-33 but door visits hold **0** missiles; missiles-only: median energy 2-4, door visits
  mostly 3-4 missiles. Pareto spreads effort over healthy and armed lineages, and the healthy ones that spent
  their missiles reach the door first. A trade-off in effort, not a bug. Also: 8 min x 6 workers (~2.7
  full-run minutes) is too little budget for long-distance effects like carrying missiles back.
- **Rarity order**: measured increase rates, rarest first: energy tens 2.1e-5, byte 35 2.6e-5, byte 40
  3.4e-5, missiles 4.3e-5 per step (enemies drop missiles). "Prefer the rarest" would put energy first:
  nothing generic says missiles matter more; only the door does.
- Testing instead: **one exploration per detected spendable** (portfolio: each hoards only its own byte),
  4 x 4 workers x 25 min from the first missiles, stopping at the Long Beam.
- **Portfolio works** (`runs/portfolio/`): from the first missiles, one exploration per automatically
  detected spendable (top 4), 4 workers each, 25 min, stop at the Long Beam:
  byte 35: 103 rooms, energy tank; byte 40: 76 rooms; energy tens: 83 rooms; **missiles: Long Beam at
  941 s** (85 rooms). No resource named by hand: hoarding each candidate separately, and letting whichever
  branch opens something new win, avoids having to know which resource matters. Still hand-given: the layer
  start state, the "top 4" cutoff, and hand-made places. No NES Zelda ROM on unit (Josh to provide) so the
  Zelda rule can't be measured yet.
- **Automatic layer trigger, not solved yet** (`python -m checks.one_way_check <runs joined by +>`):
  bits that only ever go 0 -> 1 in recordings include the Morph Ball and missile-capacity bits but also
  300-500 junk bits (never seen flipping back in short recordings); the Long Beam and Bombs bits never
  appear, since sampled recordings rarely include those pickups. "Most one-way bits on" picks Bombs visits
  in layer 2 but not Long Beam visits in layer 1; "rarity-weighted one-way bits gained since the layer
  start" picks Long Beam visits in layer 1 but not Bombs visits in layer 2. Needs a better signal, e.g.
  watching every step for bits that flip on and stay on, instead of sampled recordings.

## 2026-11-25 (afternoon): Bombs reproduced; acquisitions are clusters of one-way bits

- Every-step bit watching (`progress.see_change`, bitwise on bytes, ~8% slower; saved as bit_flips.npz)
  leaves 210-300 one-way bits after a 15-20 min run, vs ~1000 after 1 min, and catches item bits that
  sampled recordings never saw.
- Layer 1 rerun (missiles-only hoarding, 15 min, `runs/layer1-watch`): 95 rooms, no Long Beam (Long Beam
  now 2 of 4 such runs). Layer 2 rerun from the Long Beam (missiles-only hoarding, 20 min,
  `runs/layer2-watch`): **Bombs again** (129 rooms, energy tank) - reproduced.
- Trigger: summing or maximizing rarity over gained one-way bits picks junk held by one or two visits.
  Real acquisitions *spread*: in layer 2 the Bombs bit (0x1078.0) is held by 14% of visits **together
  with a block at 0x1086-0x1094** (cartridge RAM where the game records taken items and opened doors),
  all exactly 14%; the energy tank bit 0x1077.0 with 0x108f-0x1090, all 55%. In layer 1 the second
  missile tank: 0x107a.1/.3 with 0x108b-0x108c, all 53% (plus noisier map/room bits). Next: define an
  event as a set of one-way bits held by exactly the same visits; each event seeds a child layer.
- **Events** (`events.py`: one-way bits the layer start lacks, grouped by exactly which visits hold them):
  layer 2 -> 10 events; **Bombs** = 6 bits (items byte + 2 bytes of the game's taken-items record, 14%),
  **energy tank** = 6 bits (tanks + record, 55%), and an 8-bit event at 14% whose first holder lacks Bombs
  (likely the red door before Bombs recorded as opened). Layer 1 -> 19 events; the second missile tank is
  the 3rd largest (capacity + record, 53%); the two larger ones are map/room-state bits (one-way only within
  the run). Plan: every event seeds a child layer from its best holder; noise events become branches that
  stall.

## 2026-11-25 (evening): the automatic climb

`climb.py`: layer 0 from power-on; spendables detected on its recordings; each layer runs one hoarding
branch per spendable side by side; each new event (events.py) seeds a child layer.
- Detector fixes, all checked offline on cached recordings: rank by control judged only where the byte is
  held (missiles 52%, energy tens 29%, junk 8-10%) instead of decrease/increase ratio; 6000 shuffled control
  starts (2000 in stored order picked junk; missiles held in only ~2% of states). Missiles now first on
  3/3 shuffles. Energy tens drops out (changes slightly too often for the "rare" gate).
- Events: cap share at 90%: from power-on the largest events are start-area bits held by 93-96% of visits;
  the two missile tanks are the real ones (22%, 29%).
- `runs/climb3` (reusing climb2/layer0): layers from both missile-tank events, 4 branches x 4 workers x 12
  min: no Long Beam (missile branch best each time: 86 and 71 rooms). Budget too small: the earlier
  portfolio's missile branch needed ~16 min at 4 workers; 75% of compute went to junk branches.
  Next: top 2 spendables, 8 workers each, 15-min layers.
- `runs/climb4` (top 2 spendables x 8 workers x 15 min, stall stop 3 min): layer 1 (second missile tank, in
  Norfair): missile branch stalled at 332 s with 28 rooms while the other branch reached 90; layer 2 (first
  tank): 83-87 rooms, no Long Beam in 12 min. Stopped. The stall rule may be too aggressive for slow starts.
- **Playback check** (`chase.py ... --route cache/journey-to-bombs.pkl --target bombs --follower`): the
  route follower on the stored 18,821-step power-on-to-Bombs path, 50 attempts: median 17 of 1,883
  waypoints (best 23, ~200 steps). The save-scummer's path is reachable but not playable as is: it needs
  shortening and re-planning (phase 2).

## 2026-11-25 (evening): surprise didn't help; "choose like a hoarder" moves the real bottleneck

- **Surprise** (`--surprise`: selection bonus for visits whose segments show a rarely-changing byte taking
  a never-seen value; whole change patterns were far too noisy: 102K new patterns in 90 s): race from the
  first missiles, 3 seeds x 6 workers x 15 min: base Long Beam 1/3 (at 619 s), surprise 0/3, 17% slower.
  Door-room proxy over the 6 runs: 4 reached the door with **0 missiles**; the bottleneck is arriving armed,
  not hitting the door, and surprise can't help before anything reacts.
- **Fast harness** (~4 min): start 400 steps before an armed door arrival from a successful run
  (`cache/start-near-door.state`: room 7,11, 4 missiles, 1 energy), many short runs in parallel, score the
  most missiles held in the door room.
- **Choose like a hoarder** (`--favor-holdings W`: selection weight x (1 + W x holdings / max holdings)),
  6 seeds x 2 workers x 3 min each side: base reached the door 6/6 but kept all 4 missiles in 1/6; favor
  (W=10) reached it 4/6 and kept all 4 missiles in **3/6**. Arrives armed far more often, spreads a bit slower.
- Armed near-door start (`cache/start-near-door-armed.state`: room 7,12, 10 missiles, 2 energy), 6 seeds x
  2 workers x 3 min each side: Long Beam 0/6 base, 0/6 favor. Door visits / armed / armed high up per seed:
  base 0/0/0, 32/18/0, 31/0/0, 42/0/0, 44/0/0, 32/32/0; favor 6/0/0, 0/0/0, 25/23/0, 0/0/0, 0/0/0, 32/16/0.
  **No armed visit ever got high in the door room**, and the door only opens from up high (all 11 earlier
  successes came from room y 52-87). The chain is: arrive armed (favor helps) -> climb high while armed
  (now the failing link) -> 5 hits (~1-2% per try).
- **Carrying to the door** (`python -m checks.carry_check cache/start-near-door-armed.state "fast3/*"`):
  map from the 12 short runs (1,801 locations, 12 high spots in the door room); graph.travel from the armed
  start keeping the arrival with the most missiles (then energy): **kept all 10 missiles over 14 hops**, but
  stuck in room (8,11) at the same hop both times (409K steps of retries): a hop that needs a precise climb,
  which neither recorded chunks nor 200 random 60-step tries make from that state. Resources survive travel
  now; skillful hops don't.

## 2026-11-25 (night): carrying an armed state to the door makes the Long Beam reliable

- **Local exploration for hard hops** (`graph._local_search`): when no recorded chunk or quick random try
  makes a hop, a small Go-Explore from the current state (locations, richest visit kept, sticky random
  segments) returns the furthest-along and richest of its first 20 arrivals. First version returned the
  first arrival: reached the door room after 38 hops but spent all missiles.
- `python -m checks.carry_check cache/start-near-door-armed.state "fast3/*"`: the armed start (10 missiles,
  room 7,12) was **delivered high in the door room (room y 87) holding 5 missiles**, after 37 hops
  (529K emulator steps of hop attempts, ~6 min, one process). 300 isolated random segments from there: 0
  openings (2 energy: short tries die).
- **Exploration from the delivered state** (`cache/carried-to-door.state`, missile hoarding, 3 seeds x 6
  workers): **Long Beam in 3/3, at 42, 70 and 124 s**. Versus 1/3 in 15 min from the missile pickup without
  carrying. Composition (carry what you hold to where it's needed, then explore) turns the chain of luck
  into a deliberate step. Still diagnostic: the target (high spots in the door room) was picked by hand.
- **Choosing carry targets without hand-picking**: "barriers" = dead-end locations (no visit there has
  descendants) only ever reached poorer than the richest state, ranked by how often exploration tried them.
  Short runs (3 min x 2 workers): 255-329 such places, tries flat (<= ~20), no signal. Long run
  (`layer-keep-45min`): 101 such places; **the door room ranks #2** (950 tries); top 5 have ~900-1000 tries
  each. Plan: after each layer, carry the richest state to the top few barriers in parallel, then explore from
  each delivered state.
- **Barrier carry, end to end** (`python -m checks.barrier_carry_check <run> 5 2`, `barriers.py`):
  on `layer-plain-15min` (no hoarding): top barriers were Norfair spots near the layer start, and carrying
  spent everything (hop arrivals were ranked furthest-first). Fixed to rank arrivals riches-first. On
  `layer-keep-15min` (missile hoarding): delivered 10 / 6 / 9 / 9 / 3 missiles to the top 5 barriers, but
  those were all low spots in Norfair rooms next to lava: "tried often, nothing beyond" also describes
  **death traps**. Barriers must be where exploration survives yet finds nothing new; needs per-visit death
  counts (not recorded yet).
- **Death traps vs barriers** (seconds, on saved states; `barriers.find` estimates deaths with probes when
  an archive lacks counts): filtering out spots where >50% of 20 random 100-step probes die removed the door
  too: door visits kept in `layer-keep-45min` have median energy 4 and die 40% of the time; with energy
  edited to 39, 0%. A death filter judges the visitor, not the place. Better: carry first (the carried state
  arrives with resources), and let real death traps fail as cheap branches.
- Ranking poor dead ends by tries (wealth = missiles, no death filter): door room **#2 of 60 in the 45-min
  layer, absent from the top 60 in a 15-min layer**: the barrier signal needs long layers (enough armed
  tries at the door).
- Barrier rankings (seconds, offline), door room's best rank among poor dead ends:
  | ranking | 15-min layer (2,472 dead ends) | 45-min layer (101) |
  |---|---|---|
  | times tried | 131 | **2** |
  | shortfall (richest - best held) x tries | **30** | 37 |
  | shortfall, then tries | 75 | 69 |
  No single ranking puts the door near the top in both; a portfolio would need the top 30-40. Paused here:
  open question is a sharper general "where are resources needed?" signal.
- **Carrying inside exploration, sampled targets** (offline): the door room gets only 1.2-1.9% of the
  sampling weight (by tries or shortfall x tries) -> ~120-200 carries for a 90% chance of one door target;
  no better than hoarding + luck. Not built.
- **"Watch the barrier as it fails"** (`python -m checks.reaction_check layer-keep-45min`, 7 s): reactions =
  steps where a rarely-changing byte takes a value unseen earlier in the data, counted per location: 1,331
  reactions at 287 locations; **door room ranks 115**. First visits to any room produce new values everywhere,
  and door hits are rare in sampled recordings. Not a sharp signal either.
  Open problem: a general signal for *where a resource is needed*.
- **Need = the counterfactual "does holding more let me get somewhere new here?"** (`python -m
  checks.need_check layer-keep-15min 4217 60 300`, **24 s**): for the top 60 poor dead ends (shortfall x
  tries), 300 random probes from a visit as found vs the same visit with the detected spendable edited up to
  the richest amount; need = extra probes reaching locations the archive never saw. **The door room ranks
  #1, #2 and #3**, the only candidates with need > 0 (3, 1, 1). Sharp where tries, shortfall, death rates and
  reactions all failed. General: it edits only the automatically detected byte and asks where having more
  of it opens new territory (in Zelda: bombable walls, locked doors).
- **End to end with no hand-picked target** (`python -m checks.barrier_carry_check layer-keep-15min 3 2
  --need`, 4.5 min): need ranking -> top 3 are the door spots; carrying from the *nearest richer* state
  (fewest planned hops among visits holding more than the target ever had; carrying from the far richest
  state failed after 8 hops) delivered 5/4/4 missiles to all three; **exploration from each got the Long
  Beam in 64, 2 and 38 s**. On an archive that never got the Long Beam by itself in 15 min.
  Loop: explore with hoarding -> need-rank dead ends (counterfactual probes) -> carry from the nearest richer
  state -> explore.
- **Second-agent review (evening)**: the design is becoming a pile (~10 mechanisms, most are Go-Explore with
  a different keep rule, pick rule or start). Unifying frame: **"cheat, then pay back"**: edit what you hold
  (spendables to max, event bits on, maybe position) in saved states; cheats that open new places become
  debts ("be at L holding >= k of R"); one goal-directed Go-Explore (hard floor on R, pull toward L) pays
  them; layers = a debt got paid (relaxed planning, applied to RAM). Biggest hidden risk for Zelda: `location`
  still comes from hand-made places. Suggested: infinite-resources ceiling test; carry as a floored
  Go-Explore (replacing graph.travel / local search); teleport and event-bit "need"; mined button chunks
  for skills.
- Ceiling test, too small (`--refill 4217:5,262:0x99,263:0x03`, a diagnostic: missiles and energy rewritten
  at every segment start; 2 seeds x 4 workers x 5 min each): base 28/32 rooms, refill 70/34 rooms, no Long
  Beam either way. Rerunning at 9 workers x 10 min from the first missiles and from the Long Beam.
- **Ceiling with free resources** (9 workers x 10 min, missiles + energy rewritten at every segment start):
  from the first missiles: **Long Beam at 154 s** (96 rooms); from the Long Beam: **Bombs at 416 s** (120
  rooms, energy tank). Without the cheat: about a coin flip per 15 min, and ~20 min. Resources are the
  binding constraint at these stages, not skill or places: carrying (paying back the cheat) is the right
  lever, and a free-resource exploration is a fast way to find what opens next and where.
- **Second door (Bombs)** via need -> carry: a 5-min hoarding layer from the Long Beam (81 rooms) never
  reached the Bombs door room (0, 5, 25) (found as the room whose visits led straight to Bombs in
  `layer2-watch`), so all top-60 candidates have need 0 and carrying has no real target. Bug fixed on the
  way: maps must replay stored paths from the run's start file (Pareto slot reuse can replace the archive's
  first slot). The wall before Bombs is reaching the room (the lava corridors drain energy); the ceiling run
  with energy refilled got Bombs in 416 s. Next: the same need/carry loop with energy as the resource, i.e.
  carry health toward where exploration keeps dying.
- **Energy need** (`need_check lb-5min 263 ... [--from-poorest]`): byte-level energy tens has no candidates
  (every dead end was once visited near full health); testing from the poorest visit at each dead end, need
  is 0 everywhere. Limit of the need probe: 100 random steps only reveal short-range needs (a door next to
  you); health pays off over long trips (surviving the lava corridors to the Bombs room). Long-range needs
  call for a different counterfactual (e.g. the free-resource ceiling run itself, "cheat then pay back").

## 2026-11-25 (late): can "careful play" be learned cheaply from recordings?

`python -m checks.careful_check layer-keep-45min+layer2-watch 6000` (~300K steps; MLP on RAM, with or without
the button pressed; held-out AUC; energy/missile bytes named by hand as labels):
| horizon | label (rate) | state only | state + button |
|---|---|---|---|
| 10 steps | damage (10.7%) | 0.912 | 0.909 |
| 10 steps | missile spending (11.0%) | 0.807 | 0.832 |
| 3 steps | damage (4.4%) | 0.935 | 0.935 |
| 3 steps | missile spending (3.8%) | 0.832 | 0.864 |
Damage is very predictable from the situation and not at all from the single button: under random play,
where you are decides whether you get hurt. Per-button steering can't make random play careful; avoiding
damage takes multi-step behavior (a value function under the agent's own policy, i.e. real RL), or using
the state-level danger prediction to choose which states to keep and explore from.
- **Danger-guided selection** (`--danger-model cache/danger-model.pkl --avoid-danger 3`; model = memory-only
  damage predictor, AUC 0.91), from the Long Beam, 3 seeds x 4 workers x 6 min each side: base 39/29/44 rooms,
  safe 31/16/16 rooms; neither reached the Bombs door room. Avoiding danger also avoids the frontier. "Do the
  right thing" beats "avoid the wrong thing" (Josh).
- **Learned state value from the family tree** (`python -m checks.value_check layer-keep-45min 4217 0 5 0,5,8
  [--per-try]`, 15-40 s): MLP from memory to log(1 + descendants): held-out correlation 0.10; counterfactual
  missiles 0 -> 5: +0.001 (higher for 99% of visits, but negligible). Target confounded by age (early visits
  have more descendants). Discoveries per try (children / times chosen): correlation 0.08, no missile effect.
  Per-visit discovery is too sparse and noisy for 17K examples; a learned "is this state good" needs a denser
  signal (e.g. per-step rewards for new places along recorded segments, learned with bootstrapping) or more
  data.

## 2026-11-25 (late): hand-mixed drives over-concentrate; drives as senses for a learned chooser

- **Drive combinations** (`tools/drives.sh`: from the Long Beam, missile hoarding, 6 min x 4 workers, 2 seeds;
  power = favor holdings 10, safety = avoid danger 3, surprise 5, mastery 5 = 4p(1-p) bonus for visits whose
  segments sometimes find new places): none 43/36 rooms; all 14/16; leave-one-out 10-19. No run reached the
  Bombs door room. Multiplying several "focus here" weights over-concentrates exploration; no single drive is
  to blame. The budget and the rooms proxy are also too weak to separate drives (Josh's question; agreed).
- **Value model, training length** (`checks/value_check.py`): descendants target: training correlation 0.25 ->
  0.41 -> 0.76 at 1K/4K/20K steps while held out 0.14 -> 0.11 -> 0.08 (memorizing noise); per-try target:
  0.05/0.16/0.24 vs 0.02/0.08/0.14 (slowly improving, low ceiling). Per-visit targets are too sparse.
- **Drives as senses** (Josh: a learned system taking drives as inputs): logistic regression from the start
  visit's drive signals to "did the segment find a new place", 266K segments from the drive runs: held-out AUC
  0.868, but **leaky** (features come from the final archive, including the predicted segments' own outcomes;
  success rate carried most weight). Next: log drive signals at selection time, then learn the chooser online.
- **Learned chooser** (`--learned-chooser W`: drive signals logged at selection time, logistic model refit every
  2000 decisions on the last 50K, selection x exp(W x standardized logit)), from the Long Beam, 2 seeds x 4
  workers x 6 min: W=0 40/35 rooms, found-rate 0.87%/0.63%; **W=1 44/36 rooms, 1.07%/0.77% (~+23%)**; W=3
  35/19, 0.69%/0.48% (over-concentrates). Clean offline check (base runs' decisions.npz, 220K decisions):
  **held-out AUC 0.949**; weights: rarely chosen +0.86, success rate +0.12, death rate -0.10, path length
  -0.06, holdings/danger/surprise ~0. The learner rediscovered Go-Explore's least-chosen rule; power doesn't
  predict *immediate* discovery because resources pay off far away. Next: train the chooser on downstream
  outcomes (did the lineage later get an acquisition / open new territory).
- **Downstream chooser** (`python -m checks.downstream_check downstream/s0 downstream/s1 --top 0.02`; two
  8-min, 9-worker runs from the first missiles with missile hoarding; 622K decisions, each logged with the
  visits it created; bug fixed on the way: logging a row *view* of the signals table kept every table alive,
  OOM at 16 GB): same logistic chooser, two labels.
  | label | rate | held-out AUC | rarely chosen | holdings | death rate | path length |
  |---|---|---|---|---|---|---|
  | found something new now | 0.60% | 0.957 | +0.81 | +0.01 | -0.11 | +0.15 |
  | created a top-2% lineage later | 0.17% | 0.751 | +0.18 | **+0.11** | -0.08 | +0.01 |
  Trained on long-range outcomes, the learner discovers that holding resources matters (11x the weight),
  without being told; trained on immediate outcomes it learns pure curiosity. Short-horizon power measures
  failed because they asked the immediate question.
- **Chooser race** (from the first missiles, missile hoarding, 2 seeds x 4 workers x 10 min): base 28/39 rooms,
  immediate chooser 72/35, downstream chooser 51/37; no Long Beam in any (budget too small for that door).
- **Multi-horizon, offline** (`python -m checks.horizons_check downstream/s0 downstream/s1`): held-out AUC for
  long-range success: immediate chooser 0.690, downstream 0.751, sum 0.729, learned mix 0.739. Combining
  horizons adds nothing; the long-range label is what matters.
- **Pooled data** (Josh: are we using it fully?): `library.py build` indexes every state any run kept:
  **809,006 states from 150 runs in 28 s** (about 12.5K hold Bombs, about 20K hold an energy tank *without* the
  Long Beam, the Long Beam is not required for the tank). Long-range chooser refit on 8 pooled decision logs
  (1.36M decisions, 4x): held-out AUC 0.751 -> **0.777**; weights: immediate label rarely chosen +0.93,
  holdings -0.03; long-range label rarely chosen +0.17, holdings **+0.09**. Pooling helps the rare-label model.
- Free-resource run from the first missiles (18 workers, 12 min, stop at Bombs): Long Beam, 82 rooms, no Bombs
  or energy tank. The earlier free-resource run from the Long Beam state got Bombs in 416 s; another from there
  did not in 10 min. Even with free resources, Bombs is luck-dependent at this budget.
- **Visuals as generic places** (`python -m checks.visual_check 3000`, 33 s): one frame place per step costs
  **8x** (11,427 -> 1,450 steps/s). Frame places from 3,000 library states (129 rooms): 11x8 / 8 shades (Go-Explore's
  setting): 2,803 places, 97% stay within one room, median 14 per room; 16x15: 2,985 places, 100%; 8x6 / 4
  shades: 399 places, 30%. Pixels carry clean room information but make almost every state its own place
  (enemies, animation, HUD, scrolling); needs masking of moving things and adaptive coarseness (as Go-Explore
  did) and occasional rather than per-step rendering. A real project, not a quick win.
  Coarseness sweep: 8x6/8 shades 10 places per room, 76% pure; 11x8/4 shades 7, 53%; 5x4/8 shades 8, 50%;
  11x8/3 shades 1, 15%. No sweet spot: Metroid reuses tiles across rooms, so coarse screenshots of different
  corridors match. Generic places need a learned representation (e.g. trained to separate states far apart in
  steps) or a better RAM-based one, not plain downscaling.
- **Learned places** (`python -m checks.embed_places_check layer-keep-45min+layer2-watch+paths-15min`: RAM encoder
  trained with temporal contrast, k-means on 3,000 library states): 130/400/1000 groups -> purity 38/51/64% at
  8/10/12 groups per room. Worse than screenshots.
- **Scene-change bytes as generic places** (`python -m checks.scene_bytes_check ...`, 31 s): bytes that change at
  >= X% of scene changes and <= Y% of other steps: (2%, 0.10%): 2,110 bytes, 15 places per room, **91% pure**;
  (5%, 0.05%): 2,048 bytes, 8 per room, **74%**; (10%, 0.02%): 2 per room, 55%. Matches screenshots (76% at 10)
  with no rendering, from RAM, game-agnostic. Metroid's map x/y bytes are excluded (they also change while
  scrolling within a room); room-layout data is picked instead. Missing: generic position within a room.
- **Position bytes found by pushing buttons** (`python -m checks.position_bytes_check 1500`, 29 s): hold RIGHT vs
  LEFT (and DOWN vs jump) for 8 steps from 1,500 library states; rank bytes by how consistently they differ.
  Metroid's x byte ranks 3rd, y byte 1st (byte 20, top on both axes, is likely the controller-input copy:
  needs filtering out). So both halves of a place (which room, where in it) can be found from RAM without
  game knowledge.
- **Do pixels speed up learning?** (`python -m checks.pixel_learning_check layer-keep-45min+layer2-watch+paths-15min
  2000`; 149K steps; held-out AUC; RAM / pixels / both):
  - MLP on 30x32 screenshots: damage soon at 32 recordings .691/.575/.697, at 1600 .863/.797/.879; new room soon
    at 32 .650/.492/.622, at 1600 .746/.703/.763.
  - Small conv net on 56x60 (`CONV=1 SHRINK=4`): damage at 1600 .862/.841/.877; new room at 1600 .743/.728/.768.
  - RAM learns faster at every size; pixels close the gap with more data and a conv; both is best only at the
    largest size (+.015-.025). No shortcut. Reason (correcting my claim): Metroid copies the room layout from ROM
    into cartridge RAM (98% of the found scene bytes are there), so RAM has the geometry.
- **Found places, live race** (`--generic-places`, 6 min x 5 workers from the first missiles): 18/18 rooms, ~18K
  places vs hand-made 39/33 rooms, ~2.7K places. Within one hand-made place the found room bytes take a median 17
  values (object-slot tables refill while scrolling). Choosing bytes by whole-set change rate, or using the
  explorer's own recordings: still 7-13 per room. Stricter scene changes merge rooms (7 bytes: 29% purity).
  No byte subset works because the hand-made "room" (map x/y) itself moves while scrolling: it's a coarse
  position, not a scene id. Next idea: place = bytes moved by holding a direction, each bucketed by how far it
  moves per few steps (multi-scale position), plus the few bytes that change only at the biggest transitions.
- **Found places, more variants** (6 min x 5 workers from the first missiles, 2 seeds; hand-made: 39/33 rooms, ~2.7K
  places; `--generic-places room|position|both`, bytes from `generic_places.py`):
  - direction-moved bytes, top one per direction and hold (too coarse offline): 16/15 rooms.
  - bytes picked by dwell (each changes at most every 16 steps of play, place every 8; hand-made is 8.5):
    drops noise bytes on its own, but live 14/17 rooms, ~17K places.
  - hybrids: found position + hand-made room 23/25 rooms (13K places: splits); found room + hand-made position
    16/7 rooms. Both halves are at fault.
  - carry pairs (`python -m checks.carry_check ...`): fine x/y wrap into 0x30c (a screen bit), not map x/y; Metroid
    moves its map position at screen transitions, not as a byte carry.
  Second-agent review: hand-made "room" is coarse position, not a room id; races with 2 seeds can't separate
  20-30% (same-setup spread 28-39); judge by milestones over more seeds. **Parked** until the Zelda stage; the
  real Metroid bottleneck is long-range (resources paying off far away).
- **Pretrained long-range chooser, live** (`--learned-chooser 1 --chooser-file cache/chooser-later.pkl`, fit by
  `checks.downstream_check ... --save` on 1.36M pooled decisions; fixed, no online refit; 4 seeds x 3 workers x
  8 min from the first missiles): rooms base 28/28/25/27 (median 27.5), chooser 27/31/25/31 (median 29); places
  base ~1.4K, chooser 1.3-2.2K. No acquisition in any run (no tank, no missile capacity, no Long Beam). Small
  edge, inside the noise; this budget is too small to show long-range payoff.
- **Parked idea (Josh): goal-reaching with inflated budgets.** When training "reach G within k steps" from
  recordings, sometimes give a k larger than the recording took, so k means "at most" and the policy doesn't
  stretch to fill it. Pair with shortest-known labels (loop cutting where a state recurs; triangle rule
  d(A,C) <= d(A,B) + d(B,C) over recordings) so it learns the best route rather than copying roundabout ones.
  For the online-agent product; the save-scummer already keeps the shortest replayable path per place.
- **Milestone race** (`tools/milestones.sh`, starts from `near_starts.py layer2-watch`: N steps before Bombs / the
  first tank, 3 seeds x 3 workers x 3 min, plain vs pretrained chooser): Bombs-500 plain 2/3 (162, 172 s),
  chooser 3/3 (106-150 s); Bombs-1000 2/3 (74, 80 s) vs 2/3 (46, 102 s); tank-500 2/3 (12, 20 s) vs 2/3 (6, 14 s);
  tank-1000 0/3 vs 0/3. Total 6/12 vs 7/12: a tie. The chooser isn't the lever. Bombs from 1,000 steps away
  in 1-3 min on 3 workers: this is a usable fast test of hard steps.
- **Autopsy of the tank wall** (`python -m checks.autopsy_check <failed run> layer2-watch tank 1000`: replays the
  known route, finds how far along it the failed archive got and what tries from there did). All 12 failed runs
  (plain, chooser, energy-hoarding) stop at the same spot: route location 31/184, (0,7,17,7,3), the step before
  room (0,7,18). Not energy: the known route ran at 1 energy throughout, and energy hoarding (`--keep-more
  4217,263`) farmed up to 31 energy and reached the spot with 11 but still stopped. Video
  (`videos/known-route-room17.mp4` vs `explorer-tries-room17.mp4`): the route holds right+jump+shoot for ~55
  steps to cross; random tries (repeat 0.9: mean hold 10 steps, 0.9^55 = 0.3%) fall to the bottom and die.
- **Long holds** (`--repeat-probability 0.99 --repeat-spread 0.09`: each try's keep probability drawn from
  0.90-0.99): crossed in 1/3 (to 111/184), with energy hoarding 1/3 (to 119/184); 2/6 vs 0/12 before. Both stall
  next in room (0,7,21). General gap: skills need holds far longer than the explorer's typical ones.
- **No damage** (`--no-damage 263,262`: a try ends like a death the moment energy drops; Josh: humans save-scum
  on any damage) from full-energy starts 1000/2000/3000 steps before the tank (energy edited to 14,
  diagnostic): 0/9 vs plain 0/9. Uninformative: normal holds never cross the room (0,7,17) jump, which comes
  first.
- **Momentum** (`--momentum 0.5`: a try starts by continuing the last button into its visit; idea from the
  second wall, where the furthest visit sits at the exit and tries head back left): with long holds 0/6
  crossed the first wall (long holds alone: 2/6). Machine was overloaded (~46 workers on 24 cores, 25% fewer
  choices); not clean, but no sign of help.
- **Long holds, fair race** (`PARALLEL=2 SEEDS=6 tools/milestones.sh holds "--repeat-probability 0.99
  --repeat-spread 0.09" cache/near-layer2-watch-tank-1000.state`, autopsy for route progress): plain 0/6 past
  route point 31; long holds 2/6 (both to 119/184). All runs tonight: 4/12 vs 0/18. Every crosser stops at 119,
  the exit of room (0,7,21).
- Climb with carry (`climb.py climb-carry --layer0 climb2/layer0 --carry 2`): layers 1-4 from layer 0 events, no
  new acquisitions; first carry step found need 0 at its targets (carried anyway: fixed, carry now skips them).
- **Fast probe** (`python -m checks.tries_check <state> <target room> [tries] [last button]`, ~8 s for 1000 tries;
  `STEPS=` sets try length): from the explorer's furthest saves at both walls, 0% of tries reach the next room and
  ~90% die, whatever the holds; from the known route's save at nearly the same spot, 26-66% reach it (momentum
  best, 66%). With no buttons, the explorer's saves lose energy and die in ~55 steps: **they are sinking in lava**.
  Places can't tell a doomed state from a safe one, and the archive keeps whichever arrived first/shortest.
- **No damage, retested with long holds** from the full-energy tank-1000 start (4 seeds, 3 workers, 3 min):
  long holds 119 / **184 (the tank)** / 31 / 31; long holds + no-damage 31 x4. Over 300 steps 97% of tries take
  some damage (tries_check), so ending tries at damage cuts nearly all long tries. Dropped as a hard rule.
  First tank from 1000 steps away.
- Guard against slow runs: `tools/capped` now kills anything over 4 min unless `LONG="reason"` (logged to
  runs/long-runs.log).
- **Doomed saves, three fixes tried** (long holds, full-energy tank-1000 start, 3 workers x 3 min; doomed = dies
  within 60 steps with no buttons, `python -m checks.doomed_check <room> <runs>`): ~40% of saves kept in room
  (0,7,17) are doomed in every archive, at a median of full energy (14), so energy hoarding can't see them
  (`--keep-more 4217,263`: 0/4 crossed, plain 0/4 in the same batch; 2/4 in an earlier batch: base rate ~25%).
  Up-front check (4 random continuations before keeping): at 30 steps it flags 0/23 doomed saves; at 90 steps it
  catches 19/23 but explorer speed drops 57K -> 4K frames/s. Retiring visits whose tries all die: the lava keeps
  supplying new doomed visits for the same places (87-95% of stored saves doomed, 3-7K places), 0/4. All removed.
  Lesson: stop hill-climbing one optional wall at a ~25% base rate with n=4.
- **Reference chain** (`chain.py`: cheat refills + long holds, stop at each acquisition, continue from the holder):
  step 0 from the Bombs save got the **Ice Beam in 20 s**, then step 1 found nothing in 12 min, 8 rooms
  (342 places, 750K segments, 169 productive). Autopsy: 0/8000 tries from the 8 pocket rooms left them, while
  saves from past runs in the same shaft leave 70-86% of the time. Refill edit and Ice Beam bit don't matter
  (swap tests). Delta-debugging the 1,836 differing bytes found **one byte, 0x49 (scroll direction): 0x00 in the
  trapped saves, 0x01 frees them (43/96)**. The chain reached the Ice Beam through a glitch (wrong scroll mode in a
  vertical shaft); the resulting saves are dead ends. (A side scare: 0x74 reads 0x00 vs 0x10 at the same map
  position, but every 0x00 position also occurs as 0x10, i.e. both are Brinstar as noted; my odd-looking pair was a
  mid-door-transition save.) Fix: pick the continuation save by reachability (quick tries; most distinct places).
- **Reference chain** (`chain.py`: cheat refills + long holds, stop at each acquisition, continue from the holder):
  step 0 from the Bombs save got the **Ice Beam in 20 s**, then step 1 found nothing in 12 min, 8 rooms
  (342 places, 750K segments, 169 productive). Autopsy: 0/8000 tries from the 8 pocket rooms left them, while
  saves from past runs in the same shaft leave 70-86% of the time. Refill edit and Ice Beam bit don't matter
  (swap tests). Delta-debugging the 1,836 differing bytes found **one byte, 0x49 (scroll direction): 0x00 in the
  trapped saves, 0x01 frees them (43/96)**. The chain reached the Ice Beam through a glitch (wrong scroll mode in a
  vertical shaft); the resulting saves are dead ends. (A side scare: 0x74 reads 0x00 vs 0x10 at the same map
  position, but every 0x00 position also occurs as 0x10, i.e. both are Brinstar as noted; my odd-looking pair was a
  mid-door-transition save.) Fix: pick the continuation save by reachability (quick tries; most distinct places).
- **Reference run** (one long cheat exploration from the Bombs save keeping its whole archive: `go_explore.py
  reference --start-state cache/start-bombs.state --refill ... --repeat-probability 0.99 --repeat-spread 0.09`,
  20 workers). Restarting fresh from each acquisition (`chain.py`) lost every healthy frontier: all Ice Beam holders
  came through the scroll glitch and backtracking to them stalled too. Keeping the archive: Norfair + Kraid area
  1.7 min, missile pack 2.7, Ice Beam 3.1, 2nd tank 6.6, Ridley area 9.5, High Jump 11.6, missiles 20 at 12.5;
  then **nothing for 52 min** (225 -> 312 rooms; 24K places; 79K frames/s). Newest rooms (montage) are deep in
  Ridley's area. Self-inflicted wall: the refill set missiles to 5, so no try can beat a boss. Resumed as
  `reference2` with missiles refilled to 99 (`--refill 4218:99,4217:99,...`).
- **Map-guided autopsy** (diagnostic: the world map is a 32x32 table in the ROM at 0x254E; RAM meanings from Data
  Crystal's Metroid RAM map). reference2 (resumed with missiles 99) gained nothing in 45 min and slowed to 28K
  frames/s at 43K places: `Archive.choose` + a full `signals()` table cost 12 ms per try; fixed (cached weights,
  one signals row): 0.2 ms. The run had seen 323/511 map cells and **never a boss** ($6987 "Kraid/Ridley present"
  = 0 in all 43K saves). `checks/frontier_check.py` (quick tries across every explored/unexplored map edge): almost
  all 0 (map neighbours are mostly walls); 2 edges open at the bottom of Ridley's area. **Short explorations started
  at frontiers** (3 min, 4 workers each, `checks/cells_check.py`) covered what the 43K-place archive missed: Ridley's
  bottom row, Kraid's top, and **Kraid's room (29,8)**.
- **Kraid**: 96 HP (enemy slot 0, $040B, mini-boss flag $040F bit 6). Plain exploration from his room: all 48 kept
  saves at full HP; best single try leaves him at 80. Boss damage is invisible to places, so it can't accumulate.
  With his HP in the place (`--place-bytes 1035:8`, diagnostic): saves in every 8-HP band down to 0-7, and **Kraid
  is beaten** (statue byte bit 0, 38 saves) within 3 min. progress.py read bit 7 (statues raised, happens later) and
  missed it; fixed to bit 0. Saved as cache/after-kraid.state. General version to build: find "enemy health" bytes
  automatically (bytes that drop when you shoot, never refill) and add them to places.
- **Ridley** (diagnostic chain): his room is (29,17), found by parsing the ROM's room data (Ridley's room pointer
  table found by scanning his bank for 40 consecutive valid rooms at 0x1618F; the method recovers Kraid's known table
  at 0x121E5; boss entries have type byte high nibble 4: Kraid 0x48 in room 0x1D at (29,8), Ridley 0x49 in room
  0x12; doors: blue from (29,18), 10-missile from (29,16)). (29,18) is a lava corridor: single tries die 96% even at
  99 energy; holding left sinks into the lava below the door. A 3-min exploration with energy refilled to 99
  (`--refill ...,262:0x99,263:0x09`) entered his room. Ridley: slot 0, 140 HP. Fight with `--place-bytes 1035:8`:
  HP bands down to 0-9 in 3 min; resumed with 1035:2: down to HP 1. From HP 1, 12% of 200-step tries start his death
  explosion (slot status 3); the statue byte then becomes **0x02** (Kraid gave 0x01), so a boss kill = statue low
  bits (progress.py fixed again). Surviving post-kill save: cache/after-ridley.state. Both bosses beaten (separately).
- **Tourian** (diagnostic chain). Elevator found by searching the ROM for item entries `04 EE` (elevator, EE =
  destination; the Data Crystal example for Brinstar->Kraid sits at 0x6449): Brinstar entry at 0x63EB puts the
  Tourian elevator at map (2,3), behind the statue room (2,4). With the boss-dead bits edited into a save *before*
  the statue room loads, the statues rise and the bridge forms (single tries reach (2,3) 0.1%; harvested one with
  `harvest.py`); a 2-min exploration from the elevator room entered Tourian ($74 = 0x13). `frontier_walk.py`
  (repeated 2-min explorations restarting at the newest cell) stalled at (7,9): **Metroids latch on and drain ~8
  energy/step** (6 full tanks gone in ~85 steps); HP 255 until frozen. With 6 tanks edited in and enemy slots 0-3
  status ($6AF4+16k, frozen = 4) and HP (bands of 32) in the place, a 3-min exploration got past them to (11,10)
  (151K places). Walk continues from there.
- Tourian walk past the Metroids reached row 11 west to (11,4): **Mother Brain's Zebetite room** (pink mesh
  barriers on pillars, Rinkas). Mother Brain status $98 / hits $99 (dies at 0x20) confirmed from the 6502disassembly
  defines; no Zebetite variables documented anywhere reachable. Two guessed counters (0x63C/0x63D, they dropped while
  firing) change everywhere: not Zebetites. Walk's "newest cell" rule also picks side branches (e.g. (12,10)).
- **Reference reaches the ending** (diagnostic chain, stitched from segments with heavy cheats and Metroid
  knowledge; NOT the method beating the game). Zebetites: no documented RAM; damage-byte finder
  (`checks/damage_bytes.py`: paired tries with/without the fire button; finds Ridley's $040B unaided, misses Kraid's
  because random shots rarely land) found only flags/turret counters there. What worked: `--place-nametable` (crc of
  the background tile layout in the place, so shot-down scenery counts) + `--stay` (tries end on leaving listed map
  cells) in the Zebetite room: through to Mother Brain in 3 min, her hits to 21; resumed 3 min: dying, gone, time
  bomb set ($98 = 6). Escape: up the shaft x=1 from (11,1) to (3,1); the game-end elevator (item 04 8F at (3,1);
  object slot $0320, last byte 0x8F, at x=128 y=131): standing on it at (128,112) and pressing UP -> $6883 = 1,
  credits ($7B) 438 steps later, "The End". cache/ending.state.
  **Walls found, in order** (each needed its own fix): long jumps (hold length), glitched dead-end saves (keep one
  archive), archive bloat/speed (cache choice weights), frontier dilution (short explorations restarted at the
  newest frontier), lava-doomed saves (energy refills), boss damage invisible (enemy HP in place), Metroids
  (enemy status/HP in place + tanks), statues/elevator (boss flags before room load), Zebetites/Mother Brain
  (scenery fingerprint in place + focus), the escape (an elevator random play never stands on long enough).
  General lesson: **every wall after Bombs was "progress the place can't see"** (HP, scenery, object state) or
  "effort spread too thin" (frontier/focus). Next: make both automatic and drop the cheats.
- **General replacement for "boss HP in the place": record places** (`--novel-values`). A save becomes a place
  ("record", room, byte, value) when a rarely-changing byte (changes on < 0.2% of steps) sets a new record low or
  high in this room, with three filters found by autopsy on Kraid (3-min runs from his room, refills on, no hint):
  every new value -> 25K places, Kraid HP 66; records only -> 12K places, 73 (2,171 bytes set a median of 4 records,
  Kraid's HP 33, all downward); one-way only (bytes with records both ways stop) -> 12K, 68; >= 6 one-way records ->
  1.5K from 49 bytes, 52 (projectile positions dominated: table at $05x7); isolated changes only (not changed the
  step before; a hit is one jump, motion is consecutive) -> 209 from 34, 71 (gate too strict now); gate 3 -> 849 from
  139 bytes, **Kraid's HP the top record byte, Kraid to 27**; resumed 3 min (resume now keeps record places) ->
  **Kraid beaten** (1 save), no hand-picked byte.
- Record places replace every hand-made progress hint: **Ridley beaten in 3 min** (start-ridley, refills, no hint);
  **Zebetites + Mother Brain**: from (11,4) with `--stay` and no nametable/MB bytes, through to her room in 3 min,
  resumed 3 min: hits to 28, statuses dying/gone/**time bomb set** (and 7 = bomb exploded: escapes not yet
  survived). Remaining crutches: refills/edited items/tanks/boss flags, `--stay` focus, manual frontier restarts,
  and the game-end elevator.
- **Focus without hints** (from the Tourian entrance, refills on, record places, no stay; 10 workers x 3.4 min):
  recency 0 -> 21 Tourian cells, through the Metroids (no enemy-slot hint) to (11,5); recency 100 (`--recency`,
  newest places weighted up) -> 5 Tourian cells, 201 rooms overall: "newest" includes Brinstar's corners. Recency
  off; record places carry most of the focus.
- **First uncheated run of the method** (`honest1`: from the Bombs save, long holds + record places + missile
  hoarding; no refills/edits/stay; 22 workers x 60 min): Kraid's area 3 min, Norfair 5, missiles 15 at 6, 2nd tank
  13, Ridley's area 40; 287 rooms, 284 map cells; **reached Kraid's room by itself** but no boss beaten. Autopsy:
  the 73 saves in Kraid's room hold energy 0-8 (mostly 3) and 0-4 missiles; Kraid's HP only to 85. The cheats had
  hidden this: **Samus arrives starving**. Energy isn't hoarded (the detector misses the split decimal bytes).
- Resumed with energy hoarded too (`honest2`, `--keep-more 4217,263`, 30 min): archive 176K places (two hoarded
  resources multiply place versions); arrivals at Kraid slightly richer (16 saves at 13 energy, 31 with 5 missiles)
  but Kraid still at 85. The one 83-energy arrival is doomed (0 energy within 10 steps): hoarding keeps it because
  the number looks good at that instant. Honest state: the method reaches Kraid with ~13 energy and <= 5 missiles.
  Next: arrive richer (farm drops / carry riches to where they're needed) and keep doomed saves out.
- **Honest Kraid fight** (healthy honest save in his room: energy 13, 0 missiles; record places; no edits). 5 workers
  x 3 min at four resource levels (real / +99 energy / +15 missiles / both, edited once): Kraid to 74 / 74 / 84 / 76:
  resources barely matter at this budget; the beam alone does damage. 20 workers, 3 + 3 min: 62, then stuck: **every
  lowest-HP save has Samus at 2 energy** (chosen 83-226 times, always dying). Keying records by holdings, and letting
  saves that match a record count: 66 and 78 (n=1 each, no better); both reverted.
- Honest Kraid, 22 workers x 12 min: Kraid to 63 (same as 6 min): more time doesn't help; a mechanism is missing.
- Honest Kraid from a full arrival (energy 199, 10/10 missiles, set once, no refills; 22 workers x 12 min): to 45,
  with Samus at 0 energy and 0 missiles in every lowest save: the fight spends everything (first save to reach each
  record kept, however much it spent). **Records now keep the richest save per level** (a save matching the record is
  offered under the same place, so the keep rule swaps in one holding more): Kraid to 34.
- **Honest Kraid kill**: from a realistic best arrival (2 full tanks = 299 energy, 15/15 missiles, set once, no
  refills; the uncheated run had 2 tanks and capacity 15 by then), record places beat Kraid within 12 min (22
  workers; 609 saves after the kill). The fight is solved; the gap is arriving full (honest arrivals: ~13 energy).
- **Farming works**: from the honest Kraid-room save (13 energy, 0 missiles), 3.4 min x 10 workers of hoarding
  (`--keep-more 4217,263`) -> richest healthy save 1 full tank + 23 (123 energy), 7 missiles; with
  `--favor-holdings 3`: 98 energy, 3 missiles (no better). Target for the kill: ~299 energy, 15 missiles.
- **First boss beaten by the method, no cheats: Kraid.** Chain, all uncheated: Bombs save -> honest exploration
  (`honest1`/`honest2`: long holds, record places, missile + energy hoarding) reached his room -> 20-min exploration
  from a healthy honest save there farmed to 2 full tanks + 99 (299 energy) and 10 missiles but fought from poorer
  branches (Kraid to 50) -> **layer from the richest healthy save** (`pickrich.py`): Kraid dead within 12 min (2,490
  saves after the kill). Loop that should repeat: explore + hoard (farm) -> layer from the richest healthy save ->
  record places win the fight. cache/after-kraid-honest.state.
- **After the honest Kraid kill** (`honest3`: 30 min x 22 workers from cache/after-kraid-honest.state, hoarding +
  record places): richest healthy saves 299 energy + 81 missiles, but **never left Kraid's lair** (52 rooms, area
  Kraid only). Kraid's exit elevator is at (18,7) (item 04 81 in Kraid's bank at 0x12282). Compared with `honest1`,
  which came down via the row 21-22 corridors and the x=1 column, this run never climbs from row 23 to row 22 (quick
  tries from (23,4), (23,7), (23,12): 0/3000) nor west from (27,3) to (27,2) (0/2000; room 0x1A: blue door left,
  red right; screenshots show (27,3) is a vertical two-screen shaft with a solid left wall where Samus lands). No High
  Jump or Ice Beam in these honest saves. Open: the honest route out of Kraid's lair.
- Why the post-Kraid run is stuck: from `honest1` saves the climb (23,7)->(22,7) works 85% (from one save) and
  (27,3)->(27,2) ~4%, i.e. the route exists; `honest3` had only 28 saves in (23,7), all on its right side, and from
  them 0%. The shaft is deadly (60-90% of 300-step tries die). Record places took 58-63% of all choices (`honest1`:
  30.8K of 56.9K places; `honest3`: 13.3K of 42.5K): `choice_group` now counts a room's record places as one place
  when choosing. 10-min check matched `honest3`'s pace (11 rooms at 10 min both); room count was still climbing at
  30 min (11 -> 27 -> 52).
- **Out of Kraid's lair** (`honest5`: 60 min from cache/after-kraid-honest.state, record places grouped per room
  when choosing): 107 rooms, back in Brinstar with Kraid dead, 3rd energy tank, missile capacity 105. Archive 201K
  places (energy x missile variants per place): next stage starts a new layer from the richest healthy save outside
  the lair.
- **Thompson selection** (`--selection thompson|thompson-room`: Beta(1 + successes, prior + failures) per save,
  prior = one success at the archive's rate, or at the room's rate pooled up from the archive's). 10 min, 3-4
  workers, from the post-Kraid Brinstar save and from the Bombs save. Rooms (places): after Kraid: classic 85/75/79
  (mean 80, 3,435 places), thompson-room 78/67/68 (mean 71, 3,079), thompson 66 (1 seed); from Bombs: classic
  63/75/38 (mean 59, 2,653), thompson-room 75/65/39 (mean 60, 2,656), thompson 37. Plain Thompson clearly worse;
  room pooling ties from Bombs and is ~11% worse after Kraid; run-to-run spread (38-75) is bigger than the effect.
  Likely reason: success ("found a new place") is rare (< 1% of tries), so sampling favors a few lucky saves while
  1/sqrt(times chosen) keeps rotating for coverage. Kept classic; option left in.
- **Current honest wall: climbing out of the Kraid-elevator shaft in Brinstar.** Both post-Kraid stages (`honest5`
  60 min, `honest6` 18 min from the richest Brinstar save) only reach the 9 Brinstar cells of the x=6 shaft from (14,6)
  down to the Kraid elevator at (18,6) (plus (18,7), (18,8), (19,7)); the rest is back in Kraid's lair. The first
  uncheated run came the other way: (14,6) is a horizontal room (blue doors both sides, Brinstar room table found at
  0x6324) with a hole in its floor into the shaft; it walked in from the left door and fell. Coming up, tries from the
  top of the shaft reach neither door (0/1200); holding left+fire slides back down to (16,6). The Norfair elevator is
  at (12,22) (replayed from `honest1`'s shortest path into Norfair). Same shape as earlier walls: easy to fall, hard
  to climb back.
- Correction: `honest1`'s shortest route to Kraid's room passes (14,8) -> (14,7) and rides the elevator down; it never
  uses the x=6 shaft. The post-Kraid stages arrive back up into that shaft (by the Kraid elevator) and never get from
  it to (14,7)/(14,8): the "climb back the way you came" picture was wrong; the shaft region's exit is unknown.
  `--climb-records` (new highest point per room in 8-px steps, as its own place): 1,218 climb places in 3.4 min from
  the shaft top, same 8 Brinstar cells as without it (no help; option left in).
- Shaft region doors (Brinstar table 0x6324): Kraid elevator room (18,7) has only a left door into the shaft (18,6);
  (15-17,6) and (19,6) have none; only the top room (14,6) has doors (left to (14,5), right to (14,7)). Extremes
  in any direction as progress (`--climb-records` now: new furthest x or y step per room): 36,853 saves in 3.4 min x 20
  workers, still x blocks 1-6 of (14,6) only, never the door edges. Screens of the highest/leftmost/rightmost saves:
  walls both sides, small platforms, a ceiling of blue blocks, no door visible. Open: whether the doors are on a part
  of the room these saves never scroll to, or the way up is through the ceiling (bombs).
- Frames from a save beside the shaft top's left wall (holding left + fire): a solid pillar, no door; the view is
  scrolled ~121 px into the top room and Samus slides down to (16,6). (13,6) has no room, so the exit isn't up through
  the ceiling: the side doors of (14,6) are above anything these saves see. The climb to the very top of the shaft is
  the wall (`--climb-records` extremes are measured in screen coordinates, which scroll, so they don't capture it).
- **atlas.py**: one screenshot per map cell from any saved run (green border = an uncheated run reached it, orange =
  only cheat runs, grey = on the ROM map, never reached). Uncheated coverage so far: Brinstar 125 cells, Kraid 100,
  Norfair 60, Ridley 12, Tourian 0. It shows the post-Kraid wall plainly: the Kraid shaft (15-18,6) hangs under the
  row-14 corridor, and the uncheated way in was a bombed hole in the corridor floor at (14,6) x~187 (frames from
  honest1). The blocks regrow, so the way back up is a one-way gap for random play. Scripted probes from the highest
  shaft saves (left/right jumps; shoot up then jump, also only under the hole) got 0 out of ~2,600.
- **Post-Kraid shaft wall solved by judging novelty against earlier runs (--familiar).** Autopsy chain: the nesmaps
  Brinstar map shows the shaft top has doors in both walls at corridor height, reached through a stack of blue
  blocks; the uncheated saves do reach a morph-ball tunnel right under them ($0300 = 3, ball), and random tries from
  there leave through a door ~0.4% of the time. But ~90% of all saves were back down the elevator in Kraid lair,
  which a fresh stage archive treats as brand-new, so the tunnel got 37 of 102,487 tries. --familiar runs a,b,...
  starts each new place times_chosen at the choices those runs spent at its location (area, cell, block). From the
  shaft top, 3.4 min x 10 workers: familiar left the shaft in 2/3 seeds (13 Brinstar cells outside it each), plain
  0/3; lair share 71-85% vs 89-92%. Splitting places by pose (--place-bytes 768) alone: no escape.
- **--familiar has the flaw Josh predicted.** After escaping the Kraid shaft, honest7 stalled climbing the column-11
  shaft toward the row-7 door at (7,11)->(7,12). Probes: climbing is easy (16-23% of 100-step tries gain >=48 px,
  4-7% gain >=160 px, at any hold length; absolute height = map row*240 + $FC + (y - $FC) mod 240); the furthest saves
  are ~95 px below the door ledge (the camera, not Samus, was in row 7). But the shaft starts with ~750 familiar tries
  per location (honest1 came down it), vs ~1,225 in Kraid lair, so the route out is marked nearly as stale as the
  basin. Per-location productive rates from earlier runs do not separate them either (0.79% shaft vs 0.82% lair),
  because a new place includes inventory. Counting earlier visits cannot tell a worn-out area from a road that has to
  be travelled again.
- **Familiar history must share permanent progress (Josh's point).** Column-11 climb from its bottom save
  (cache/col11-bottom.state), 3.4 min x 8 workers, 2 seeds: history from post-Kraid runs only put 17-21% of saves in
  Kraid lair and climbed to 1950/2079 (door ledge ~1808); mixed pre- and post-Kraid history 44-47% and 2479/2558; no
  history 60% and 2874/2789. go_explore now counts a --familiar run only if its start save has the same
  permanent_progress (items byte, Kraid and Ridley statue bits). Open: a run that slowly climbed a needed shaft
  (honest7) would mark it stale again; counting visits still cannot tell worn-out from unfinished.
- **Uncheated chain reaches Norfair and Ridley's lair.** From cache/col11-bottom.state (an honest7 save, Kraid dead),
  same-progress familiar history (honest3-6): Norfair within 3.4 min (honest8), 109 -> 153 -> 194 -> 221 rooms over
  3-minute chunks (honest8b-e), then a stall at the Norfair lava corridor (21,26)->(21,25). Autopsy: honest1 crossed it
  on 4 energy without touching lava, so it is technique, not energy; the explorer spent ~1,500 of 3.2M tries on those
  three cells (frontier diluted by ~100K places), and one-cell progress per try is ~1% or less. A fresh layer from the
  richest healthy save at (21,28) (61 energy, cache/lava-edge-farmed.state): Ridley's lair in 3.2 min (lava-layer2,
  64 rooms). The healthy saves at (21,26) itself had 1 energy (a layer from one died at once).
- **Uncheated chain enters Ridley's room (first time any run walked in; the cheat chain had used an edited save).**
  lava-layer2b/c stalled at 95 rooms next to it. Autopsy: (29,17)'s right door and (29,18)'s left door are blue
  (ROM, Ridley table 0x1618F). Probes by ROOM_X were misleading: x wraps inside multi-screen corridors, so "x = 0"
  saves were mid-corridor. Absolute x = map col*256 + $FD + (x - $FD) mod 256 found the nearest saves 36 px from the
  door but under the red-bubble ledge it sits on (nesmaps RidleyHideout.png: image col 0 = map col 14, row 0 = 23).
  A fresh 3-minute layer from the nearest healthy save (cache/ridley-door.state, 1 full tank): 534 saves in the
  room, boss present in 10. Same pattern as the lava corridor: a frontier starved inside a big archive, fixed by a
  fresh layer at the frontier.
- **Ridley fight, uncheated, in progress: 140 -> 115 HP.** Ridley starts at 140 (boss HP in saves with him present).
  Fight layers from in-room saves: 140 -> 119 over 9 min (ridley-door 1-3), 129 -> 115 in 3 min from the lowest-HP
  healthy save (79 energy, 0 missiles). Too slow and energy-limited. Missiles are the lever but scarce: best in the
  room 8; farming 3 min in the row-30 corridor raised the best healthy save from 4 to 25 missiles (394 energy, at
  (30,16), cache/ridley-farmed.state), but a layer from it reached the door corridor (29,18) only with 0 missiles and
  11 energy (ridley-carry): the trip spends what farming built. Farming right outside the door gave 1 missile, 103
  energy. Wall: arrive rich (carry riches to where they are needed). Resumed runs keep no button paths, so routes
  found inside resumed archives cannot be replayed.
- **Ridley beaten by the method, no cheats.** Fight layers from in-room saves took him 140 -> 109 HP slowly (~6 HP per
  3-min layer). Probe: standing still facing him, holding LEFT+B for 60 steps does 1 HP; pressing B every step does 6.
  Most games act once per press, so long holds fire once. Fix (general, any NES game): Emulator.run understands a
  TURBO bit (A and B pressed for the first half of the step's frames only), and controls.ACTIONS gets turbo copies of
  every action with A or B, appended last so old stored paths keep their meaning (env TURBO=1 for now). Race from the
  109-HP save, 3 min x 10 workers: turbo 109 -> 78, plain 109 -> 89 (one seed). Ratchet (ratchet.py: next layer from
  the lowest-boss-HP healthy save with >= 60 energy) with turbo: 78 -> dead within 3 min (ratchet-3, 1,984 saves
  with Ridley dead). Chain so far: Bombs -> Kraid -> Kraid shaft -> Norfair -> lava corridor -> Ridley lair ->
  Ridley's room -> Ridley, all uncheated; hand steps: choosing each layer's start save.
- **After Ridley, uncheated: out of his lair, back through Norfair (High Jump picked up on the way), into Brinstar,
  and the Ice Beam.** Every step was the same move: a 3-minute layer from the healthy save nearest the stalled
  frontier, with same-progress history. Stalls and their causes: the lair exit door behind a step of grey blocks
  (25,26); the Norfair column-30 climb; the (10,22) bricks that seal the Norfair elevator room off from the shaft above
  (the Ice Beam route comes down column 22 from the row-7 corridor, nesmaps map); the column-18 shaft doors on row 7.
  ice3 (from cache/col18-door.state): Ice Beam within 3 minutes.
- **Uncheated chain reaches Tourian.** From the Ice Beam save (0 missiles, 164 energy): honest11 a-c (3-minute
  chunks, turbo) farmed to 19-21 missiles while wandering Brinstar, stalled with the column-11 shaft topping out in
  row 3; a layer from the highest healthy column-11 save with >= 5 missiles (3 energy!) went up, left along row 2,
  through the statue room and into Tourian within 3 minutes (tourian-approach).
- **Uncheated chain through Tourian to the Zebetite room.** Missiles were the bottleneck after the statue room
  (every Tourian save had 0-6). Random play wastes some (0.8-0.9 missiles per 100-step try in a quiet room; missile
  mode on 21-33% of the time) but the main cost is the Metroids along row 7. Josh's point held: **killing Metroids
  drops lots of missiles** - a 3-minute layer from an 18-missile save in the first shaft reached 80 missiles, and a
  layer near Mother Brain went back up the column-10 shaft and farmed to 150. The orange door at (7,9) -> (7,10) is
  the 10-missile door; past it the column-10 shaft drops to row 11 and the corridor leads left to the Zebetite room
  (11,4) (nesmaps Tourian.png: image col 0 = map col 1, row 0 = row 3). pick_layer.py now picks layer starts (healthy,
  best missiles/30 + energy/300 balance) after several bad hand picks (1-5 energy).
- **Zebetites: current wall.** Mother Brain status 0 in every save. Runs stop at the room's left part; "(11,3)" saves
  were camera scroll. Missiles fire about one per 8 steps (one in flight at a time; turbo does not speed them up),
  Rinkas take ~30 energy per 24-30 steps. 120 steps of scripted fire at the first Zebetite: 11 missiles hit, 60
  energy lost, Zebetite still standing. Race, 3 min x 10 workers, background fingerprint (--place-nametable) on vs
  off: neither got past. absx() is unreliable in this room (x=1 saves are at the right door).
- **Zebetites passed and Mother Brain hit, uncheated (diagnostic --stay still in use).** Scripted probes: Samus is
  stopped by the pillar the Zebetite sits on; missiles fired from the blue platform at Zebetite height chip it
  (stripe pixels 31 -> 10), but Rinkas knock her off within ~40 steps. --place-nametable alone (3 min race): no
  progress. --place-nametable + --stay "11,4;11,3;11,2;11,1" (hand-listed cells, diagnostic only, to generalize):
  through to Mother Brain. Resources decide it: the best (11,2) arrivals had 56 missiles / 59 energy; from there
  Mother Brain's glass broke (status 2) and hits reached 6 of 32 (mb-stay6/7), ending with 12 missiles / 29 energy.
  Missiles and energy never peak in the same save; best joint stock found: 91 missiles / 149 energy at (11,8)
  (Metroid shaft drops), 108 / 179 at (11,4). Near Mother Brain every save fails the idle-health check (turrets and
  Rinkas drain), so the ratchet picker fell back to poor saves.
- **GAME BEATEN by the method, no cheats (2026-11-26).** No edited RAM in any link of the chain (only diagnostic
  probes used edits, never fed back). Mother Brain: rich arrival from farming the column-10 Metroid shaft (127
  missiles / 284 energy, stay-limited farm layer), crossing to (11,4) with 126 / 308, then ratchet layers from the
  most-hits save (pick: hits, then missiles/60 and energy/200): hits 9 -> 17 -> 24 -> 30, then a layer from a 29-hit
  save (7 missiles, 32 energy) killed her ($98 = 6, time bomb set). Escape layer (no stay): up the x=1 shaft to the
  game-end elevator, $6883 = 1 in 128 saves, credits in 4 (cache/ending-honest.state; items 0x95, statues 130/130).
  **Hand-made parts that still need generalizing:** choosing every layer's start save (pick_layer / pick_joint /
  mbr / ratchet scoring), --stay cell lists in Tourian (Zebetites, Mother Brain, the Metroid farm), the Metroid-specific
  hand-made place and energy/missile bytes, TURBO as an env flag, and the walkthrough/map knowledge I used to aim
  autopsies (never fed to the explorer).
- **autochain** (no hand-picked saves): from the post-Ridley save, back to Brinstar in 15 x 3-min chunks (138 rooms) vs 6
  chunks with hand picks. First version relayered from the best-holdings save among places added in the last chunk:
  it picked Ridley lair (wasted 3 chunks). Fixed rule: healthiest best-holdings save in the most recently discovered
  room (offline check on the stalled archive: lands at (21,29), next to the hand pick (20,30)). Remaining slowness:
  the "no new room" stall test never fires while side rooms trickle in.
- **2026-11-27, laptop (unit offline).** No general feature recovers the 20 hand-picked layer starts (best: fewest
  saves in the room ranks the pick at the 22nd percentile; newest room / most holdings do worse than random; good picks
  often had 1-14 energy). Measured usefulness doesn't work as a label either: random tries from one save (400 and 3000
  steps, incl. the hand picks) never broke a wall in 13 archives; walls fall to chains of saves, not single tries.
  Next label: ancestors of the first success in fresh runs (the stepping stones), free from stored parents.
  heuristic/ (laptop) has the scripts. Speed: shutdown 55.7 -> 1.6 s per run, history cache 70.6 -> 1.5 s,
  weights() 72 -> 27 ms at 62K visits; reproducible runs (worker seeds by index, identical fingerprints across
  machines); --max-frames budget; cleanup redone (go_explore + explorers 898 -> 604 lines).
- **Stepping stones** (ancestors of the first success, 21 fresh bench runs): chains of 6-25 saves; they got 1-17%
  (typically 2-9%) of all tries, ~1.5-2x their fair share. So >90% of tries go to saves that never lead anywhere: the
  upper bound for a better chooser. Feature AUC for "is a stone": children created 0.89, times chosen 0.62,
  found-new rate 0.61, holdings 0.51, path length 0.34 (stones are early), deaths/try 0.21 (stones die more), record
  place 0.01 (never). heuristic/stones/.
- Rejected, 3 walls x 3 seeds at a 3M-frame budget (laptop, 8 workers): --stale-steps 40 (end tries after 40 quiet
  steps): no better, worse on lava. --fertility 1 (weight by 1 + children): worse on all three (e.g. Ridley door
  0.6/1.1/0.2M -> 2.2/2.1/0.5M); children are a consequence of being a stone, so weighting by them is rich-get-richer.
- **Breadth test, simple/explainable ideas** (offline, 30.7K states / 115 rooms from 11 runs; 30 runs for frontier;
  heuristic/breadth/). Rooms (purity / ids per room): scene-change bytes refit 70% / 9.3 (best); tile bag 43-52% /
  3-5 (tiles reused across corridors, columns stream in); scene cuts + tile bag 64% / 2.1 (RAM bursts of 300+ bytes
  mark doors; the nametable is rewritten column by column, never at once); save-tree clusters 63-75% / 23-31.
  Background palette and a CHR-RAM checksum: 100% pure AREA ids, free. Not room-based: slow bytes give one knob from
  ~4 to ~360 effective ids per run. Frontier (stone AUC): descendants 0.97 (0.94 using only info known 25% into the
  run), children 0.93, found-new rate 0.74, "generations since the tile bag last changed" (fewer = higher) 0.73 and
  0.75-0.78 for the first success itself (no hindsight); zlib novelty 0.50-0.57 (stones are old hubs, not novel
  states). Note --fertility (children) already lost a live race; to race: milder descendants weight, and
  generations-since-scenery-change.
- **Learned step-distance model** (heuristic/distance/; 161K replayed states from 48 fresh bench runs; inputs: 3,430
  bytes that vary but aren't timers, value + "differs from usual"; MLP 6860-512-256-32, distance trained to log(1+steps
  apart), 156 s on CPU). Held-out distance correlation 0.94. Rooms: 92-95% purity at 5-10 places per room, but an
  untrained random encoder (90-94%) and PCA of the raw inputs (92-95%) do as well on these ~8-room runs: no gain.
  Stepping stones: every learned novelty score at or below chance (0.32-0.55); even a cheat (closeness to the actual
  first success) only 0.65 - stones' siblings are just as close. Not wired in. The frontier isn't distance/novelty.
- **One-way moves** (heuristic/oneway/; 18 successful bench runs, stones + 60 other saves each, 10 random tries of
  150 steps from each save: does any get back to the parent save's location?): one-way AUC 0.39 - stones are
  slightly MORE reversible (return rate ~0.27 vs ~0.27-0.30, varies). Hypothesis rejected. Converging picture from
  all frontier tests: stepping stones are old, central, well-connected hubs (early, many descendants, die more),
  not novel states or one-way edges.
- Memory check for the unit crash (laptop): resumes of 8K / 36K-place archives peak at 0.9 / 2.5 GB; workers stay
  ~50-63 MB; main grows ~55 KB/place. A 100K-place resume should need ~6-12 GB, far under the 40 GB cap, so memory
  is an unlikely cause.
- **Selection weights from hindsight signals, raced** (laptop, 8 workers, 3 walls x 3 seeds, 3M-frame budget; frames
  to break ridley-exit / ridley-door / lava-corridor). Control rerun on current code: 0.6/1.5/0.6M, 1.1/1.2/0.6M,
  2.5/1.3/1.4M; the first control (0.5/0.2/1.0, 0.6/1.1/0.2, fail/1.5/0.6) was lucky. Vs pooled control (6 seeds):
  --fertility 1 clearly worse; --descendants 0.5 and --scenery-recency 1 about even on exit and lava, worse on the
  door (~1.8M vs ~0.8M); --stale-steps 40 about even, worse on lava. None kept. **Noise lesson:** per wall, seeds
  spread ~+-0.5M frames, so 3 seeds only detect ~2x effects; smaller real gains need many more seeds or walls.
- **autochain, no-picking (MULTISTART) vs newest-room pick** (laptop, post-Ridley save, 6 workers each, 24 x 3-min
  chunks, ~3M frames per chunk = ~72M per arm, about ONE unit chunk; laptop is ~7x slower per worker): neither left
  Ridley's lair. Newest-room pick: 9 layers, rooms reset each layer (8-26). Multi-start (new layer = every save the
  stalled chunk found): 12 layers, rooms grow steadily to 48 - it never throws away the frontier. Structural win at
  equal compute, and it removes the hand pick. Continuing the multi-start chain with 12 workers (ac-multi2).
  Note: the stall test counts record places, hundreds per chunk, so it fires about every other chunk.
- **Multi-start chain continued** (ac-multi2, 12 workers, ~6M frames per chunk; ~156M frames total incl. ac-multi):
  rooms 48 -> 49, then flat for 6 chunks; reached (25,27), one cell short of (25,26), the grey-block step before the
  Ridley-lair exit door that also stalled the hand-run chain (which used ~144M frames to reach (25,26), then a layer at
  that frontier). So no-picking got about as far on similar compute, then stalled at the same wall. The stall test is
  noisy (record places count as discoveries), so layers restart every other chunk even while rooms are flat.
- **Laptop throttled:** Ryzen 7840HS at ~950 MHz under load (below its 1.1 GHz minimum; boost on, performance
  profile, 41-44 C, 65 W charger) => ~3K emulator frames/s per process vs ~20K per worker on the unit. Hardware/
  firmware throttle (EC/PROCHOT); fixing it could give the laptop ~4-5x compute. Needs Josh.
- **No-picking autochain leaves Ridley's lair** (ac-multi3, MULTISTART + rooms-only stall test, 12 workers): rooms flat
  at 50 for 9 chunks with a new layer every other chunk, then 55, 57, and Norfair at chunk 12. Total for the stretch
  (ac-multi + multi2 + multi3): ~234M frames, vs ~216M for the hand-guided chain (honest9/9b + ridley-exit layers).
  Same cost, zero hand picks. Continuing toward Brinstar.
- **No-picking chain, end of night** (ac-multi3 finished 30 chunks): Norfair, 90 rooms, not yet Brinstar. Rooms keep
  climbing slowly (63 -> 90 over 18 chunks, ~108M frames). Whole stretch from the post-Ridley save: ~340M laptop
  frames, zero hand picks. Next: resume it (CONTINUE_RUN=ac-multi3/c29) on the unit, where it runs ~7x faster.
- **No-picking chain plateaus in Norfair** (ac-multi4, resumed from ac-multi3/c29, 38 chunks x ~6M = ~230M frames):
  rooms flat at 90-93 the whole run; a stall fires every other chunk and each new layer (3-3.4K saves) re-finds the
  same rooms. Note "rooms" counts only the current layer's archive, so it can't grow once a layer covers the area.
  Open question for next time: is it genuinely stuck (which Norfair wall?), or is the stall-and-restart loop itself
  wasting the compute? Cheap check: map which cells the layers reach vs the known route to Brinstar, offline.
- **Why the no-picking chain stalled in Norfair** (offline check vs honest10e, which went Norfair -> Brinstar):
  the chain reached the Norfair shaft at (19,30) but never (18,30), the next cell on honest10e's route up. Its last
  chunk spent 91% of tries (15,194 of 16,738) in Ridley's lair, an area already done, because a multi-start layer
  carried every save, and only 0.7% at the shaft, from saves with 0 tanks and 0-2 missiles. Diagnostic: resume only
  its 1,409 Norfair saves -> (18,30) reached in 3 min / 5.8M frames (the chain: never, in ~230M). So the "wall" was
  wasted attention. General fix (31b78e0): a new layer keeps only saves in rooms the stalled layer discovered
  itself. Testing from the post-Ridley save (ac-front).
- **Correction: the laptop isn't throttled at rest; it has a load cliff.** 1/2/4 emulator processes: ~4.5 GHz,
  30K/59K/117K frames/s. 8 processes: all cores ~1 GHz, 47K total. Overnight's 12-worker runs got ~33K, so every
  laptop chain last night ran at about a quarter of what 4 workers would have given. Suspect a 65 W charger limit.
- **Thinkpad (joshm-thinkpad-1) online:** reproduces refA exactly; 16 workers ~172K frames/s.
- **Frontier autochain reaches Brinstar** (ac-front2, thinkpad, 15 workers): post-Ridley save -> Brinstar in 23 chunks,
  ~430M frames, zero hand picks, once "discovered" meant new to the whole chain (bc10a62). The layer-only version
  kept re-finding Ridley's lair (90% of tries there) and never left Norfair. Paused at chunk 26 for the place bench.
- **Generic places, offline (honest10e saves; 'aliased' = a place holding 2+ hand rooms, a diagnostic only):**
  screen cells alone have no sweet spot: 16x12x8 / 11x8x8 give ~1 place per save (1-4% aliased); 8x6x4 / 4x3x4
  give 560-800 / 80-115 places but 75-83% / 98% aliased. Slow RAM bytes (auto-chosen by change rate) are worse:
  hundreds of slow junk bytes make every save unique (2400-2900 cells per 3000 saves). Context (Josh's idea: a
  place is defined by its neighbours): coarse cell + previous 1/2/3 different cells cuts 8x6x4 aliasing 91% ->
  76/66/56%. Fine cells as "words" fail: 30K cells in 90K steps, each seen ~3 times, so context can't repeat.
- **--place-scheme screen:W,H,D[,N]** (c3ea262): shrunk gray picture (every 4th pixel, last frame of each step
  drawn; 0.04 ms) + N previous different cells. Hand scheme unchanged. Bench: hand vs screen:11,8,8 vs
  screen:6,4,4,2, 13 walls, 10M-frame cap, history off, seeds 1-5, on the thinkpad.
- **Place bench round 1** (seed 1, 10M-frame cap, history off): hand 4/13 (lava 0.9M, ridley-door 1.1M,
  ridley-exit 0.7M, missile-door 5.7M; the other 9 need history, --stay or >10M). screen:11,8,8 = every save new
  (290-400K places in 10M frames) -> hit the 24G cap and crashed. screen:6,4,4,2 = nothing new (358 places in the
  lava run) -> 0/13. Granularity dominates; sweeping between them.
- **Hardware scroll is readable generically:** QuickNES state block PPUR bytes 8-9 = the PPU's 15-bit temp address
  ("loopy t": coarse x/y, nametable, fine y), byte 10 = fine x. Decoded scroll matches Metroid's own $FD/$FC 73% (x)
  / 87% (y) of 3077 saves (misses likely frame timing). Basis for a human-like place: stretch between screen
  transitions + scroll travelled within it (dead reckoning), with the previous stretch as context.
- **Plain screens fail at every fixed grid** (seed 1, 4 walls hand breaks): best screen:8,6,4 broke 1/4 (ridley-exit
  2.6M vs hand 0.7M); context variants and 11x8x4 broke 0/4. Place counts swing 589 -> 14,077 between walls for one
  setting: a fixed grid is coarse in one area, fine in another.
- **Dead reckoning (scroll:B) is the first generic scheme that works** (seed 1): lava 1.4M (B=8; hand 0.9M),
  ridley-exit 1.1M (B=16; hand 0.7M), missile-door 8.9M (B=16; hand 5.7M); ridley-door never (hand 1.1M). Place
  counts stay sane (640-12K). Missing: where the player is on screen (height/aim) - next, find player-position bytes
  by contingency (which bytes respond to the controller).
- **Contingency finds the player** (`python -m checks.contingency_check runs/honest10e/checkpoint.pkl.z`): score =
  bytes whose right-minus-left (jump-minus-nothing) difference has a consistent sign across 300 saves AND grows from
  3 to 6 steps of pressing. Samus x ($30E) ranks 2nd of 2048+8192 bytes for right/left, Samus y ($30D) joint 1st for
  jump; the bytes beside them (81, 82, 6-9) look like working copies. Without the "grows" test the controller byte
  and facing flags crowd the top. Plan: probe at run start, add the top bytes per axis (in blocks) to scroll places.
- **Place bench seeds 1-3** (4 walls, 10M cap): hand 10/12, scroll:16 6/12, scroll:8 5/12 (2-5x hand frames when
  they pass; scroll:8 broke ridley-door once, 6.0M). Seed 1 had flattered scroll.
- **Camera moves from pixels alone** (`python -m checks.pixel_scroll_check runs/honest10e/checkpoint.pkl.z`): matching
  the column and row brightness profiles of consecutive frames gives the hardware scroll change exactly in 98% of
  1,387 moving steps (100% of 4,474 still ones). So dead reckoning needs no NES hardware: only "how did the view move".
- **Contingency player bytes in places** (`scroll:B,P`, 15f5f5e): the run-start probe picks Samus x/y (781/782) or
  their copies from 3 of 4 starts (lava edge picks two other bytes for the across axis). P=8 is too fine (1-3.6K
  places per 300 tries vs hand 177); benching P=16/32.
- **2M-frame cap, 5 seeds, 4 walls** (Josh: tight budgets force smarter search): hand 9/20 (lava 1, ridley-door 3,
  ridley-exit 5, missile 0); scroll:8,32 6/20 (ridley-door 5/5 at median 0.8M, beating hand); scroll:16 2/20;
  scroll:16,32 1/20; scroll:8 0/20.
- **The bench is a coin flip per wall at this size:** scroll:16,32 on ridley-door went 0/5 in that bench and 4/4
  in a rerun with byte-identical config.json (same player bytes 782,81,781/82). Failing runs wander into other
  rooms (4 rooms, 60 layouts) and spend the budget; passing ones open the door by ~0.5M. 15-worker runs aren't
  reproducible (worker timing), so seeds are independent draws. Per-wall verdicts need ~10+ seeds; only large
  totals mean anything at 5.
- **compare.py, hand vs scroll:8,32** (15 paired seeds, 1-worker runs, 2M cap): hand 2.33 walls/seed, scroll 1.07
  (A-B +1.27, 95% +0.93 to +1.60). lava 7/15 vs 0/15, ridley-door 14/15 (0.51M) vs 12/15 (0.70M), ridley-exit 14/15
  (0.61M) vs 4/15 (1.61M), missile-door 0 vs 0.
- **One worker beats fifteen per frame:** hand broke ridley-door 14/15 with 1-worker runs vs 3/5 with 15-worker runs on
  the same 2M budget. Each try sees the archive as of the previous try. Many small parallel runs > one wide run.
- **Restarts rejected (at <=2M):** expected frames per pass with restarts every c = mean(min(f,c))/P(f<=c), from the
  15 seeds per wall above: never better than one full run beyond noise (lava hand 3.5M at c=2M vs 11.1M at 0.75M;
  ridley-exit 0.91M vs 1.39M at 0.5M; ridley-door 0.67M vs 0.62M best). Time-to-pass isn't heavy-tailed; runs build on
  their own archive.
- **Round 1 add-ons, batch 1** (15 seeds, vs scroll:8,32): poke +0.07 (-0.33 to +0.47; ridley-exit median 0.97M vs
  1.61M), area 0.00, burst -0.07, fuzzy -0.40, sticky -0.47, cast -0.47, cuts -0.80 (-1.13 to -0.40), patch -0.87
  (-1.20 to -0.53). No generic scheme breaks the lava corridor (hand 7/15).
- **Round 1 was OOM-killed at its 24G group cap** after 2.5 h (one exploding run took all 15). compare.py now caps each
  run (1.5G; a killed run counts as not breaking the wall). The watcher only woke on summaries, so it sat dead an
  hour: watchers now also wake on no process / 15 min without a finished run (Josh: check work, don't wait).
- **Why hand wins the lava corridor:** not inventory (hand without items/tanks/missiles: identical 7/15), not block
  size alone (scroll:32,32 0/15, scroll:8,32 1/15). One run each: hand kept 1,077 saves over 20 map cells and went
  down the shaft at column 24 into Ridley's area; scroll:8,32 kept 6,171 saves in 5 corridor cells (~1,500 per cell
  vs ~100) and never reached column 24. Too fine again: the 4 contingency bytes multiply with the 8 px blocks.
- **Round 1 verdicts (30 paired seeds vs scroll:8,32; walls/seed):** worse = sticky -0.70, cuts -0.80, cast -0.53,
  fuzzy -0.47, patch -0.80 (all intervals below 0); no difference = area 0.00 (+-0.20); undecided = poke 0.00
  (+-0.27; ridley-exit median 0.97M vs 1.59M), burst -0.13 (-0.30 to +0.03). Every loser adds fast-changing detail
  (enemy sprites, hash bits, timer bits, local tiles) -> finer places, the same failure as the lava corridor.
- **Screen of 12 ideas** (8 paired seeds vs scroll:8,32; ridley-door + ridley-exit; walls/seed, map cells/run):
  clearly worse on both scores: afford -1.38/-2.5, reach -1.12/-2.9, oneway -0.62/-1.4, split50 -0.88/-3.3,
  split200 -0.75/-2.9 (probes pay their frames; crowding splits end too fine). Level or better on something: player1
  0.00 (ridley-door median 0.43M vs 0.98M), radius24 -0.12/+0.9 cells, radius12 0.00, groups -0.38 (best ridley-exit,
  4/8), stitch -0.38/+0.5 cells (0/8 ridley-exit). Leaning worse: edges, levels (fine 4-32 px).
- **Coarser places, laptop, 4 seeds vs hand:** scroll:16,64 player-per-axis 1 matched hand on lava (1/4 each; first
  generic lava passes) but 2/4 vs 4/4 on ridley-exit; scroll:32 without the player part -5.1 cells/run. The player
  part is essential; lava wants coarse, ridley-exit finer -> motivates every-grid-at-once spanning coarser sizes.
- **Search re-tests on hand places** (paired, ridley-door + ridley-exit): at 4 seeds all looked >= hand, at 12 seeds
  hand 23/24, fertility 20/24 (-0.25, -0.58 to 0.00), scenery recency 20/24 (-0.25, -0.67 to +0.17); descendants
  level at 4 seeds. No sign of gain; the old rejections stand in spirit (intervals still touch 0, so not "worse").
- **Ridley-exit diagnosis** (one run each, seed 2): hand kept 1,083 saves, tried (24,25) 82x and (23,25) 16x, reached
  Norfair; scroll:8,32 kept 10,423 saves (~10x), tried (24,25) 410x but (23,25) once, never left. Same failure as the
  lava corridor: generic places ~10x too fine. Next: screen-sized dead-reckoning blocks (256/128/64 px) + player
  bytes in 32 px steps, the generic mirror of hand places (screen + position on it); possible now that saves carry
  exact positions.
- **First generic scheme level with hand places** (8 paired seeds, lava + ridley-door + ridley-exit, 2M cap):
  levels-coarse = `--place-scheme scroll:8,16 --place-levels 4 --player-per-axis 1` (every grid size at once: blocks
  8-64 px, player steps 16-128, attention shared evenly across levels): 17/24 walls vs hand 18/24, -0.12 walls/seed
  (-0.62 to +0.38), 0.0 map cells/run (+-1.3). Faster at ridley-door (0.48M vs 0.66M), slower at ridley-exit (1.70M vs
  0.72M), lava 2/8 vs 3/8. radius24 matched hand on lava (3/8). It works because it never picks one grid: lava wanted
  coarse places, ridley-exit finer. Confirming with 16 seeds plus wider spans (16-256 px; 8-128 px).
- **Levels confirmation, 16 seeds:** levels-coarse 31/48 vs hand 37/48 (-0.38, -0.81 to +0.06), the gap mostly
  ridley-exit (11/16 vs 15/16, 1.70M vs 0.61M). Wider spans worse (16-256 px -0.69; 8-128 px -0.69).
- **Breadth check** (kraid-shaft, column-11, ice-beam, tourian-entry; 4 seeds): neither scheme breaks them in 2M, but
  hand reaches 22.6 more map cells/run (-30.1 to -14.4). Column-11 diagnosis: levels-coarse kept 47,109 saves (31,696 at
  its finest level) vs hand 3,020, and reached 30 map cells vs 43; its probe picked byte 516 for height, not Samus y.
- **Tuning screen** (8 seeds vs hand): lv-fixp32-wide (levels over 16-128 px blocks, player fixed at 32 px) beat hand on
  lava (4/8 vs 3/8) and reached MORE map cells (+1.1, +0.2 to +2.2): the first generic scheme to out-explore hand, but
  ridley-exit 4/8 vs 8/8. Settings with fine player height pass ridley-exit; fixed 32 px ones don't.
- **Contingency height is the weak link:** up-down scores are 0.25-0.42 everywhere (left-right 0.95), and at column 11
  junk byte 516 edges Samus y 0.27 to 0.25. New --player-y-sprite: height from the hardware sprite nearest the player's
  x. The x byte counts on the background (screen x = byte - scroll x gives a sprite within 8 px in 94% of saves vs 69%);
  go_explore detects the convention at run start. Sprite height vs Samus y: correlation 0.63.
- **Coarser level floor doesn't help** (8 seeds vs hand, +column-11): lv16-32 15/32 walls (-0.38) but -3.9 map
  cells/run (-7.4 to -0.9); lv32 11/32 (-0.88); lv32-fix 8/32 (-1.25). The finest level is meant to be finer than hand
  places; dropping it loses ground (mostly column 11).
- **Sprite height rejected** (8 seeds vs hand, 4 walls): coarse-sprite 4/32 walls (-1.75, -2.38 to -1.25), wide-sprite
  3/32, wide-sprite16 6/32; ridley-door 0-3/8 where every byte-based scheme passes. The nearest sprite flips between
  Samus, shots and enemies, so the height is noise.
- **Column-11 aliasing check:** 1,335 of 1,770 finest blocks hold 2+ map cells, but 1,150 are neighbouring cells
  (Metroid changes map cell where Samus crosses, not at camera screen edges: a referee artifact); 161 (9%) hold far-apart
  cells in one area = real path-dependent drift of about a screen. Stitching didn't fix the column-11 gap.
- **Every grid shape at once doesn't help** (8 seeds vs hand, 4 walls): union7 (7 grids from both best schemes) 14/32,
  union8 (+ a hand-like 256x32 grid) 14/32 (lava 4/8 > hand 3/8 but ridley-exit 3/8), levels-coarse 17/32, hand 18/32.
  All generic schemes reach fewer map cells than hand (-2.8 to -6.0, mostly column 11).
- **Levels tweaks** (4 seeds vs levels-coarse, ridley-exit + column-11): 2 player bytes per direction -3.8 cells/run,
  + poke bytes -4.9 cells/run. Adding detail to places keeps hurting.
- **--pixel-scroll:** dead reckoning from frame-to-frame background shifts; ~3.4x slower per frame in Python (5.6K vs
  19.3K frames/s). Testing whether better vertical tracking closes the column-11 gap.
- **Column-11 tries:** levels-coarse kept ~2,135 saves in shaft rows 19-24 but tried them only 69x (hand ~470 saves,
  522 tries); 2% of its tries were in Norfair vs hand 22%. Not a selection bug: it found Norfair only halfway through
  its archive, and per level 8-23% of its places are there. Generic is just slower to reach the elevator.
- **Pixel dead reckoning ~= hardware** (8 seeds vs hand, 4 walls): levels-pixel 17/32 walls (lava 3/8 = hand,
  ridley-door median 0.36M fastest of all), -3.6 map cells/run vs levels-coarse -4.6. Needs only the picture, so it is
  the more general choice; neither beats hand. Next: gap diagnostics (true player bytes; DR instead of map cell;
  hand without inventory).
- **Gap diagnostics** (8 seeds vs hand, 4 walls; Metroid bytes only to locate the gap): C hand without inventory =
  identical runs (inventory irrelevant here); A levels-coarse with Samus's true x/y bytes 14/32, -5.2 cells (the probe
  isn't the weak link); B hand-like grain on dead reckoning (scroll:256 + true bytes //32) 14/32 but +1.6 cells (camera
  position is no worse than the game's map cell for breadth). The gap isn't finding the player, dead reckoning or
  inventory -> likely search settings co-tuned with hand places (Josh). Knob screen: keep rule, segment length,
  choice power, record places, and a productivity weight (Josh: hill-climb saves that keep leading somewhere new).
- **Search knob screen** (8 paired seeds, lava + ridley-door + ridley-exit; walls of 24, hand / generic levels-coarse):
  defaults 18 / 17; 50-step tries 16 / **18** (= hand, cells +0.1); no record places **19** / 12; productivity weight
  18 (+0.7 cells) / 12; choice power 1: 17 / 11; one save per place 15 / 11; choice power 0: 14 / 10. Shorter tries
  flip the comparison (help generic +1, cost hand -2): finer places see novelty more often, so long random tries wander
  past it. Most knobs hurt generic more than hand: generic places are more fragile. Productivity per save is noisy with
  10x more saves; per coarse place may work better.
- **Per-place productivity** (Josh's hill-climbing idea, rate pooled per place; laptop, 4 seeds, 3 walls of 12): hand
  8, hand+pp 9 (+0.4 cells), G50 (levels-coarse, 50-step tries) 9, G50+pp 7 but +1.9 map cells/run (-0.9 to +4.8), the
  most ground covered by any scheme so far, while ridley-exit drops to 1/4. Needs more seeds.
- **Shorter tries, 16 seeds** (vs hand, 3 walls of 48): hand 37, hand without records 36, G-seg50 31 (-0.38, -0.94 to
  +0.12; lava 8/16 > hand 7/16, +0.5 cells), G-seg25 32, Gpix-seg50 32 (ridley-door 16/16). Generic now >= hand on lava
  and ridley-door and covers as much ground; ridley-exit remains (9-12/16 vs 15/16, ~2x slower).
- **Ridley-exit diagnosis with G-seg50** (2 seeds each, both pass): generic keeps 10-20x more saves (9.7K-15.5K vs
  680-760) and needs ~3x the tries at the climb cell (24,25): 303-433 vs 95-163. With equal attention per level, 3/4 of
  tries go to the fine levels' hundreds of near-duplicate places low in the shaft. New --coarse-bias b: level L's share
  of attention ~ b**L. Testing b=2, 4 (+ per-place productivity).
- **Coarse bias rejected for ridley-exit** (8 seeds vs hand): G50 7/8 exit, b2 4/8, b4 2/8, b4+pp 3/8 (walls -0.38,
  -0.88, -0.88). The fine levels do the useful work at the climb; the hypothesis that they waste tries was wrong.
  Trying a fine bias (b=0.5, 0.25).
- **Fine bias doesn't help either** (8 seeds): b=0.5 and b=0.25 both 4/8 ridley-exit. G50's 7/8 on seeds 1-8 was luck
  (9/16 over 16 seeds, 2/8 on seeds 9-16): generic's true ridley-exit rate is ~50-60% vs hand ~94%, whatever the bias.
  Stopped knob-turning. Next: a fair head-to-head from power-on (no hand-picked walls or start saves), hand vs generic
  (levels-coarse, 50-step tries), 7 workers each, 40 minutes.
- **Power-on head-to-head (40 min, 7 workers each, no hand-picked walls):** hand 82 rooms, Brinstar + Norfair, 10
  missiles; generic levels-coarse/50-step 9 rooms, never left the first corridor (row 14 cells 1-9, >100K tries per
  cell). The walls benchmark hid this. Single-run probes (10M frames): hand 15-16 rooms (with or without record
  places), s256p32 10 rooms (reaches the door cell (14,10), 809 places), levels 9. Door entry is NOT a camera jump
  (0-2 px moves), so dead reckoning doesn't alias there. New bench wall "first-shaft" (power-on -> map column 11).
- **Quirky agent's ideas** (built): --room-first (attention per screen-room, then per place), --player-world (one
  measurement per axis: dead-reckoned camera + player's on-screen offset; fixes the camera/x-byte double count),
  --compass (8 places per room keeping the save that went furthest each way). Gravity test for the height byte
  (falls steadily after releasing jump, minus no-jump): Samus y or copies top 3/4 starts, weak scores, no better than
  the jump probe; not wired in.
- **First generic scheme ahead of hand places** (8 paired seeds; first-shaft + lava + ridley-door + ridley-exit):
  world-levels = levels-coarse + 50-step tries + --player-world (one measurement per axis) 20/32 walls vs hand 18/32
  (+0.25, -0.38 to +0.88) and +1.8 map cells/run (+0.7 to +3.1, significant): lava 8/8 vs 3/8, ridley-door 8/8 at
  0.38M vs 7/8 at 0.66M, ridley-exit 4/8 vs 8/8. Room-first also +1.8 cells but 11/32 walls (explores more, finishes
  less); compass 9/32; world32 9/32 (+1.9 cells). Confirming world-levels with 16 seeds.
- **World-levels at 16 seeds:** 35/64 walls vs hand 39/64 (-0.25, -0.81 to +0.25) but +1.6 map cells/run (+0.8 to
  +2.5): the better explorer (lava 14/16 vs 7/16, ridley-door 15/16 at 0.32M vs 0.50M) and worse on both shaft walls
  (ridley-exit 6/16 vs 15/16, first-shaft 0/16 vs 2/16). Suspect: the height half of the world position (convention
  taken from x). Testing --player-y-screen.
- **Drunkard's ruler rejected** (8 seeds vs hand): ruler 5/32 walls (-1.62, -2.12 to -1.12), -2.1 cells/run; with
  room-first 6/32. A room's cell size shifts as its median moves, re-labelling its saves as new: archive churn.
- **The shaft weakness was the height convention.** Metroid's x byte counts on the background but its y byte is a
  screen y; deriving y's convention from x scrambled world height in shafts. --player-y-screen (8 seeds): ridley-exit
  7/8 at median 0.63M (hand 8/8 at 0.72M; world-levels 4/8). Now detected per byte (y_is_scrolled: does the sprite
  nearest the player's screen x line up with the raw y byte or y - scroll?): picks screen y at ridley-exit and
  power-on. Final 16-seed run on 4 walls: hand vs world-yscreen vs world-auto.
- **Generic places ahead of hand places (8 seeds, 4 walls, first batch):** world-auto (levels-coarse + 50-step tries +
  player-world, height convention detected per byte) 23/32 walls vs hand 18/32: +0.62 walls/seed (+0.00 to +1.12),
  +0.7 cells/run. lava 8/8 vs 3/8, ridley-door 8/8 at 0.38M vs 7/8 at 0.66M, ridley-exit 7/8 at 0.63M vs 8/8 at 0.72M,
  first-shaft 0 vs 0. Auto-detection reproduces the forced setting exactly. Seeds 9-16 running.
- **First-shaft blocker = the Morph Ball is thrown away.** The way into column 10 is a low tunnel rolled through in ball
  form. Hand places got the Morph Ball at save 114 and half their saves hold it (362/722; 24 ball-form saves); generic
  got it at save 1,522 and kept 17 such saves, 0 in ball form. Hand places include the items byte, so a pickup makes
  every place new; generic places don't, so saves with the item land on old places and are dropped. (The "no
  inventory" diagnostic missed this: nothing is picked up on those walls.) New --milestones: number of rarely
  changing bytes now differing from the run's start, part of the place.
- **Final comparison, 16 seeds, 4 walls:** world-auto 43/64 walls vs hand 39/64 (+0.25, -0.25 to +0.69) and +1.0 map
  cells/run (+0.2 to +1.8, significant): lava 15/16 vs 7/16, ridley-door 15/16 at 0.32M vs 0.50M, ridley-exit 13/16 at
  0.70M vs 15/16 at 0.61M, first-shaft 0/16 vs 2/16. The fully generic scheme explores significantly more and passes
  more walls (not yet significant); it loses only where an item must be kept (first shaft).
- **Milestones in the place explode it** (146-165K places; 63K even when restricted to inventory-like bytes, i.e. never
  back at start value, <=3 values). Moved into the keep rule instead (--milestone-holdings): ~11K saves in 1.5M frames,
  Morph Ball picked up. Testing on the first shaft.
- **Milestone holdings don't fix the first shaft** (2 seeds, 4M frames): Morph Ball first held at saves 3,629 / 5,481
  (hand: save 114), 9-25 saves hold it, 4-7 in ball form, no pass. The item isn't thrown away; generic exploration just
  reaches it far later. Open: why (it sits one map cell left of the start).
- **Correction:** in frames, generic reaches the Morph Ball cell at once and picks the ball up at ~0.1M frames (hand
  0.03M); save indices misled (generic makes many more saves). The gap is after pickup: hand places flood with
  ball-holding saves (items field makes every place new), generic keeps a trickle. Milestones in the place still explode
  with a 1e-4 change-rate filter (counts in the hundreds): many RAM bytes are set once during the first room's setup and
  look like inventory relative to power-on. Parked; needs a sharper definition of "new inventory".
- **32-seed verdict** (4 walls, 2M cap): world-auto 84/128 walls vs hand 78/128 (+0.19, -0.09 to +0.47; ahead, not yet
  significant) and +1.3 map cells/run (+0.7 to +2.0, significant). lava 29/32 vs 14/32, ridley-door 31 vs 31,
  ridley-exit 24 vs 29, first-shaft 0 vs 4. world-auto + milestone holdings rejected (-0.38, -0.72 to -0.03).
- **Poke-filtered milestones rejected** (16 seeds, 4 walls): 29/64 walls (-0.62, -1.06 to -0.19), lava 5/16,
  first-shaft still 0. Flooding the archive with item-holding saves costs more than it gains. All milestone variants
  (in place, in keep rule, warm-up reference, poke filter) are worse than none.
- **64-seed verdict** (4 walls, 2M cap, paired): world-auto 161/256 walls vs hand 157/256 (+0.06, -0.17 to +0.30:
  tied) and +1.2 map cells/run (+0.7 to +1.6: better). lava 51 vs 25, ridley-door 58 vs 59, ridley-exit 52 vs 60,
  first-shaft 0 vs 13. Generic places explore better and break walls equally well; the first shaft (items kept via the
  hand places' inventory field) is the deciding gap.
- **Item-pickup detection, two more generic tries:** the sound chip's registers change in 17-31 of 72 bytes every
  step (music never stops), so a pickup jingle doesn't stand out without tune recognition (parked). The player's look
  (sprite tiles within 12-24 px of the player) takes 247 values (shots and enemies nearby), ~30K places in 1.5M frames,
  3 ball-form saves: rejected.
- **First shaft at 4M frames** (16 seeds): hand 11/16 (median 2.74M), world-auto 0/16, -1.9 map cells/run (-2.4 to
  -1.6). Not a budget artifact: generic places can't get the Morph Ball through the tunnel at all. Item bits next.
- **Item bits rejected** (16 seeds, 4 walls): world-ib 31/64 (-0.31) vs world-auto 43/64; first-shaft 0/16, lava 7/16.
  Like every milestone variant: inventory signals cost lava and don't fix the first shaft. Doubting the diagnosis;
  testing hand places without inventory on the first shaft.
- **Inventory confirmed as the whole first-shaft cause** (16 seeds, 4M frames): hand 11/16, hand without inventory
  0/16 and -1.9 map cells/run: exactly the generic scheme's result. Generic places = hand places minus inventory there.
  Remaining open problem: detect an item pickup without game knowledge, precisely enough not to fire where inventory is
  constant (every RAM detector so far also fired on the lava wall and cost it ~half its passes).
- **Persistent item bits (5000-step persistence) rejected:** 4 walls at 2M: 32/64 (-0.44) vs world-auto 43/64, lava
  6/16; first shaft at 4M: 0/16 (hand 11/16), identical to world-auto (-1.9 cells). Keeping ball-holding saves isn't
  enough by itself. Item bits also run ~3x slower (82K bits unpacked per step). Coarse-only variant queued; power-on
  diagnosis with saves kept running on the laptop.
- **Coarse-only item bits are harmless** (16 seeds, 4 walls, 2M): world-ibc 42/64 vs world-auto 43/64, lava 14/16,
  +1.2 cells/run vs hand; first-shaft still 0. Item-bit identity on the coarse level only: 98 ball holders, all in
  columns 1-4. Hand places give ball holders ~half of all places (a ball twin of every place visited after pickup);
  coarse-only keys give them ~2%. Testing identity on every level.
- **Item-bit identity on every level: worse** (power-on, 4M): 18 ball holders, all in column 1; junk-bit twins of every
  place swamp the real ones. Eight generic item-pickup detectors tried (4 milestone variants, item bits x3 forms,
  sound, player look): none precise enough; Metroid RAM has many rare one-way bytes that look like inventory.
- **Learned inventory by an ability test** (Josh: learn from examples, don't assume permanence). Offline, resetting a
  candidate byte to its power-on value and comparing random-play reach from 8 ball-holding saves ranks the items byte
  4th of ~90 (6.1 of ~140 cells lost); the top 3 are Samus's own state bytes (780, 790, 776), which change often; with a
  <0.1%-of-steps change filter the items byte is first (vs 4898: 3.0, 4891: 2.0). Online version (--abilities): an
  absolute 5-cell bar adopted 6 junk bytes (113K places); a 25% bar (x2 rollout sets, <=4 values) kept places sane
  (6K) but adopted bytes 30 and 1864 (resetting them breaks the game: reach collapses), and would exclude the items byte
  (~4% effect: the Morph Ball only pays off at tunnels). Needs a moderate-loss band plus evidence accumulated across
  many saves and places.
- **Evidence-accumulating ability test** (2 power-on runs, 2.5M frames): adopted bytes 30 (75%, game control), 86,
  1094, 1110, 1112, 4891, 4930, 4939 (enemy/object state) and never the items byte; ball holders stayed in column 1.
  "Reset shrinks reach" is true of enemy and object states too. Sharper test to try: does the new value make positions
  reachable that are never reached without it (items open new ground; enemy states shift reach around)? Parked.
- **Asymmetric ability score works offline, not yet online.** Offline (8 ball-holding saves; change rates from 30 varied
  saves): positions reached only with the current value minus only with the reset value ranks the items byte first of
  15 rare bytes (mean 3.9%, best 13.3%; next 4898 1.8%/2.4%, 4891 1.2%/6.5%, rest ~0). Online (2 power-on runs): adopted
  7-12 object/enemy-state bytes at 8-30%, and neither run picked up the Morph Ball. Early in a run too many bytes look
  rare (few steps watched), and single tests at an 8% bar are noisy. Would need: rarity judged over a long window, more
  rollouts per test, and adoption only when one byte clearly stands out from the rest.
- **Strict online ability learner** (20K-step rarity window, <0.05% change rate, stand-out rule; 2 power-on runs, 4M):
  adopted 86 (both runs; 60-72% asymmetry, just under the collapse cutoff), 88, 944, 912; never the items byte; ball
  holders stayed in columns 1-2, no shaft. With these measurements an online item learner isn't reliable for Metroid.
  Parked; the offline asymmetric signal remains the best lead.
- **Breadth walls** (kraid-shaft, column-11, ice-beam, tourian-entry; 16 paired seeds, 2M): neither passes; world-auto
  -3.7 map cells/run vs hand (-7.0 to -0.5), down from -22.6 for the older generic scheme. Overall picture: generic
  places match or beat hand places where inventory doesn't change (lava, ridley door/exit), and trail where exploration
  turns on pickups (first shaft: Morph Ball; Brinstar: missile and energy pickups, which hand places split on).
  Learning inventory without game knowledge is the remaining problem.
- **Learned inventory works** (checks/learn_inventory.py over 3,000 saves of 10 generic runs: asymmetric ability test,
  resets losing >30% of ground rejected as game-breaking, keep >=5%): learned bytes 59 (one value per area) and 4216
  (the items byte), no labels. First shaft at 4M, 16 seeds: world-inv 5/16 (median 3.63M) vs world-auto 0/16 and hand
  11/16; gap vs hand -0.38 walls/seed (was -0.69), -0.8 cells/run (was -1.9). First generic passes of the first shaft.
- **Learned inventory on the 4 benchmark walls** (16 seeds, 2M): world-inv 44/64 vs hand 39/64 (+0.31, -0.19 to +0.81),
  +1.1 cells/run (+0.4 to +2.0). On lava/ridley-door/ridley-exit its runs are identical to world-auto's (inventory
  constant there: the learned bytes add a constant), so it costs nothing; first-shaft 1/16 at 2M.
- **Learned inventory, wider checks** (16-64 seeds): Brinstar walls none pass, world-inv -4.0 cells/run vs hand (no
  better than world-auto's -3.7). First shaft at 2M, 64 seeds: world-inv 1/64 vs hand 13/64 (-0.19, -0.30 to -0.09);
  the 5/16 at 4M shows it helps only with more budget. Combined 4 walls at 64 seeds: generic 162/256 vs hand 157/256,
  still a tie. Hand places also split on energy tanks and max missiles; the learner's pool had no Brinstar saves, so
  rerunning it on a pool with later-game runs.
- **Inventory learner, wider pool** (2,400 saves from 4 early + 4 Brinstar-start runs): picked 65, 800, 60 (not
  inventory) and dropped the items byte; energy tanks (4215) and max missiles (4218) not in the top 8. Reach-loss in
  60-step random rollouts can't see tanks (more health, no new ground) or missile capacity (red doors need aimed
  shots). The learner is unstable to the pool: it worked once on early-game saves only. Not a general fix yet.
- **History-based pickup test fails** (checks/pickup_history.py; subtree size of saves after a byte change vs saves
  added around the same time, 6 runs): items byte ranks 80/140, 205/209, 154/158 among rare bytes; top bytes are
  enemy/graphics state. Also: in 3 Brinstar-start generic runs at 2M, energy tanks and max missiles never changed at all,
  so no detector could learn them from these runs. The Brinstar gap is generic search not reaching pickups, not
  failing to notice them.
- **Brinstar diagnosis** (hand vs generic from after-kraid-brinstar, 2 seeds): neither picks anything up (start is
  maxed), so the Brinstar gap isn't inventory. Generic makes 7-12x more saves (17-30K vs 2.6K) with attention piled in
  one tall shaft. **Coarse grid** (scroll:16,32, levels 4; 16 paired seeds, 2M): benchmark walls 41/64 vs hand 39/64
  (+0.12, -0.31 to +0.50), +2.1 cells/run (+1.1 to +3.3; world-auto +1.0), but ridley-exit 10/16 vs 13/16; Brinstar
  walls -2.8 cells/run (-5.8 to +0.2; world-auto -3.7). Coarser helps exploration; trying coarser still and wider
  level ranges next.
- **Coarser and wider grids** (16 paired seeds, 2M): scroll:32,64 benchmark walls -0.69 walls/seed vs hand (-1.25 to
  -0.12; loses ridley-door 7/16), Brinstar -4.1 cells; levels 6 on scroll:8,16 -0.38 walls (-0.88 to +0.12), Brinstar
  -2.2 cells (-5.0 to +0.8). Coarse (16,32) stays the best size, still a tie on walls. Grid size isn't the Brinstar
  lever either. compare.py segfaulted (exit 139) twice mid-run on the thinkpad; reruns from cache finished cleanly.
- **Level recency** (--level-recency 1: each grid level's share ~ 1 + its new places among the last 500; Brinstar start,
  2 seeds): 30 and 25 map cells vs world-auto 30/26, coarse 44/27, hand 41/30. No help. (Per-room and per-place payoff
  weighting were already tried and rejected: --room-first, --place-productivity.)
- **Coarse grid + learned inventory** (scroll:16,32 levels 4, --inventory-bytes 59,4216; 16 paired seeds): benchmark
  walls 44/64 vs hand 39/64 (+0.31, -0.12 to +0.75), +2.5 cells/run (+1.5 to +3.7); first shaft at 2M 3/16 vs 2/16; at
  4M **11/16 vs hand 11/16, median 2.27M vs 2.74M** (first generic tie on the shaft); Brinstar -2.6 cells (-5.6 to
  +0.3). Best generic so far; running 64 seeds.
- **Generic places beat hand places at 64 seeds** (coarse grid + learned inventory: --place-scheme scroll:16,32
  --place-levels 4 --player-per-axis 1 --steps-per-segment 50 --player-world --inventory-bytes 59,4216; paired, 2M):
  173/256 vs hand 157/256, **+0.25 walls/seed (95% +0.02 to +0.47), +2.0 map cells/run (+1.5 to +2.6), verdict
  better**. Per wall: first-shaft 9 vs 13, lava 58 vs 25, ridley-door 60 vs 59, ridley-exit 46 vs 60. Caveats: the
  inventory bytes come from one learner run on early-game saves (it was unstable on a wider pool); Brinstar walls still
  -2.6 cells/run (16 seeds, -5.6 to +0.3); ridley-exit loses ground; the lower bound is near zero.
- **Full game, generic chain, first try (ac-gen1, thinkpad, 15 workers)**: 9 chunks / ~220M frames for 18 real rooms
  (Brinstar, Morph Ball only) while logging 300-550 "new" coarse cells per chunk; one real screen sat at 109 different
  screen-sized positions. Not dead-reckoning drift (a single 20M run: 3-7 per screen; --stitch and --pixel-scroll don't
  change that): **resumed archives dropped every save's exact position** (65K of 153K by chunk 8), so resumed tries
  restarted at their cell's corner, up to 128 px off at the coarsest level, compounding each chunk. Fixed: resume and
  autochain's layer subsets carry positions. Hand runs were unaffected (no positions).
- **Second try (ac-gen2)**: positions fixed, but layers 2-5 started from dying saves (energy 0) and the game-over
  screen: death animations make jumpy, never-seen positions, so to generic places they're "the newest room". Fix: a new
  layer starts only from saves whose own tries created saves (dying/game-over saves never do). From ac-gen2's chunk 3
  that now picks map (11,11), alive, instead of energy 0 at (7,14).
- **Third try (ac-gen3, both fixes)**: power-on -> through the first shaft -> Norfair by chunk 5 (78 rooms in that
  layer), zero hand picks, generic places. Then 18 chunks (~430M frames) wandering Norfair with the Morph Ball only:
  0 energy tanks, 0 missiles, no Long Beam/Bombs; layers shrank to 7-10 rooms. The newest-room restart rule
  dives ahead and never goes back for items. Stopped at chunk 23.
- **Fading chain** (ac-fade1 exponential 0.1/stall, then ac-fade2 power-law 1/(1+g)^2 on the same archive): power-on ->
  Norfair, 93 rooms / 1 tank / 10 missiles by chunk 11 (the restart-pick chain: 78 rooms, 0/0), then flat at 102-112
  rooms for ~25 chunks, Morph Ball only. Wall = the Long Beam red door: 914 saves beside it, none with 5 missiles; 52K
  armed saves, none above map row 9. Unarmed saves got there by falling down column 13; armed ones would have to climb
  it, and from an armed save at (13,10) no variant climbed even one row in 27M frames (plain, missiles carried at the
  coarsest level, at all levels). Current missiles get spent; capacity (max missiles, tanks) only rises: next, carry
  capacity at every level, as hand places do, so a pickup makes the map new for that lineage.
- **Carried capacity** (max missiles + tanks on every place level; ac-cap1) and **capability favoring** (--favor-capable
  0.1: a save weighs 0.1 ** (best capability rank - its own), ranks of max missiles/tanks/items values; ac-capf1),
  both with power-law fading from power-on: plateau at 111 / 97 rooms, Morph Ball only, same Long Beam wall. Next:
  the same chain with hand places, to tell whether the wall is the place scheme or the search.
- **Long Beam wall, from the first missiles at map (18,11)** (15 workers, 15 min each, door = room (8,5)): hand places
  (old settings or current) reach the door room unarmed only (44 saves, 0 armed); generic places never reach rows <= 8;
  current missiles carried in generic places (all levels / coarsest): door never reached. **Evolving button styles**
  (--style-mutation 0.3: saves inherit button odds, mutated each try) keep missiles (86-92% of saves armed) and with
  hand places carry armed saves up both shafts to (11,5), beside the door corridor; generic places with styles still
  never climb above row 10 (decoded vertical scroll tracks Metroid's own $FC 88% of steps in that shaft, so not
  obviously the cause). Item pickups freeze the game 59 steps (> 50-step tries): --long-try-share added.
- Plan: full game with hand places + fading + styles first (the goal's order), then swap in generic places.
- **Long Beam from power-on, zero hand picks** (ac-hs1: hand places + power-law fading + --style-mutation 0.3 +
  --long-try-share 0.1, 15 workers): chunk 16, ~460M frames, 121 rooms. Evolving styles cracked the red door.
- ac-hs1 continued: **Bombs at chunk 35** (~1B frames). Chunks 17-34 found 0-1 new rooms each; every one counted as
  a stall, so fading reached generation 23.
- ac-hs1: **Ice Beam and Kraid's area at chunk 54** (~1.5B frames), 154 rooms; archive 118K places, 18G in use.
- ac-hs2/3: Ridley's area (all four areas before Tourian), 346 rooms, 2 tanks, 15 max missiles, 5 items, no bosses;
  then 8 empty chunks. Every empty stall still raised the generation (58): the oldest saves weighed 1/3,500, so
  attention narrowed to the last few saves. Fixed: only stalls that found something age the archive; continuing with
  FADE_POWER=1. Also: runs/ hit its 50 GB cap (600 MB+ per chunk archive); a fading chain now deletes old chunks.
- ac-hs4 (gentler fading, ages only on productive stalls): 406 rooms by chunk 77 (time cap), same 5 items, 2 tanks,
  20 max missiles, **no bosses**. The archive reaches both boss rooms but weak (Kraid room: best 10 missiles / 40
  energy; Ridley room: 2 / 45); 40M-frame fight layers from those saves beat neither. Favoring the richest saves
  (--capable-bytes 4215,263,4217 --favor-capable 0.5, 4 workers, 20 min from the Kraid-room save) farmed 40 -> 96
  energy, no kill (the old honest kill came from ~299). Next: chain with rich-favoring + records as discoveries.
- **Ridley beaten from the chain's position**: chain archive (ac-hs8/c19) had Ridley down to 112 HP only in old,
  faded saves. A fresh 15-min layer from the lowest-HP save (rf): 112 -> 99 but at 2 energy; one ratchet round
  (lowest-HP save with >= 30 energy, 5 min x 4 workers, rc1): **Ridley dead** (7,165 saves). Picking a fight by
  records doesn't generalize: Ridley's HP byte (1035) is the shared enemy-0 HP slot, with records in hundreds of
  rooms, and the most-improved records are timers. Hand step (temporary, to automate in clean-up): ratchet layers
  in front of a boss. New chain ac-pr1 from the richest post-Ridley save (99 energy, 85 missiles); video legs kept
  in ~/keep-legs (hs8c19 -> rf -> rc1).
- **Post-Ridley chain stalled** (ac-pr1, 60 chunks, ~1.6B frames): 96 rooms in Norfair + Ridley's lair, items only
  Morph Ball + Bombs. The Ridley-killing lineage never had High Jump / Ice Beam: capability ranked the items byte by
  value, not by how many items it holds, so a save could rank "rich" while missing items. A ratchet from the 24
  High Jump fight saves had no start (none held >= 30 energy). Both chains rest on a hand step (choosing the boss
  fight and its start save), which doesn't meet the goal (no specialization shortcuts); stopped.
- **Where the time went (Nov 28-30):** about half on my bugs and dead ends (resume dropped positions, layers from
  dying saves, memory blowups from whole-path storage and archive copies, disk cap, self-killing restarts, a broken
  ratchet); the rest on walls that need a reused skill, not more coverage: carrying missiles to a door (solved
  generically by evolving button styles), building up energy and fighting a boss (not solved generically), keeping
  items while pushing on (not solved). ~430M frames/hour on the thinkpad; power-on to Ridley took ~3-4B frames.
- **Mined macros** (mine_macros.py over 462K successful tries of the chain archive; 16 two-run sequences, lift ~2x,
  e.g. turbo shoot-up then jump-shoot sideways; --macros, styles choose among buttons + macros), skill walls from
  chain saves, 16 paired seeds, 10M frames, hand places + styles + long tries: **long-beam +11.5 map cells (16/16
  seeds better)**; ridley-kill +3.3 HP (7/5; kills 3 vs 4, median 1.28M vs 7.2M frames); kraid-kill -2.0 HP (4/7).
  Macros help getting around; no clear effect on fights (they were mined mostly from travel). Next: macros mined
  only from record-setting tries (ONLY_RECORDS=1), compare now stops each (arm, wall) as soon as it's settled.
- **Record-mined macros** (ONLY_RECORDS=1: 110K tries that set a record; mostly duck-jump-shoot and turbo jump-shoot
  left), adaptive compare: **kraid-kill better (+6.8 HP/seed, 95% +3.2 to +10.4, 7/8 seeds)**, long-beam no difference
  (-0.8 cells), ridley-kill still open at 12 seeds (-3.5, kills 1 vs 2). Each macro set helps the situation it was
  mined from: travel macros travel, record macros fights. Next: both sets together.
- **Both macro sets together** (29 macros): long-beam better (+9.2 cells, 95% +5.0 to +13.0, 8 seeds); kraid-kill
  flat (+0.2): the record macros' fight gain is diluted. Ridley noisy throughout (a kill = 112 points). Josh: a
  net-good change is fine even if small things get slightly worse. Full-game stalls were fights, and styles already
  got the chains through the Long Beam door, so the full run (ac-m1, power-on, no hand steps) uses record macros
  alone; items dropped from --capable-bytes (value ranks of item flags favored lineages missing items).
- **Fight-aware records** (--room-rarity --room-rarity-rate 0.05: "rarely changing" judged per room, progress is the
  dominant direction with a 2:1 lead): Ridley's HP (byte 1035, a shared enemy slot) was invisible to records
  (globally not rare, 3-4 records in a fight); now 17-36. Paired, adaptive (5M frames, laptop): **ridley-kill better,
  +57 HP/seed (95% +42 to +73), kills 2 vs 0 over 8 seeds**; kraid-kill open (+0.5). One-seed threshold scan: 0.2%
  4 HP records, 5% 17, 20% 16, none 9 (86% of saves became junk records): rarity still filters.
- **Unit back** (network outage, never rebooted; 377K frames/s with 22 workers, ~3x the thinkpad). Roles: unit =
  full runs, thinkpad = bench, laptop = lightest (<= 2 processes while Josh works). The laptop has a load cliff: 8
  processes ran ~7x slower each. compare.py's recurring segfault: concurrent emulators scoring in threads (fixed).
- **Long Beam door, from an armed save beside it (ac-m4, 10 missiles, 99 energy), 4M frames**: simple (hand + styles
  + long tries) got the Long Beam in 7 of 18 runs (fastest 0.1M frames); the full settings (+ macros, fight records,
  kind shares, rich favoring) in 1 of 16. The full run's stall at this door is the settings, not search depth.
  Ablation running (each addition alone vs simple, scored on passes).
- **Door ablation** (each addition alone vs simple, passes from the armed door save, 4M frames): simple 5/11, +macros
  6/10, +fight records 4/10, **+rich favoring 0/8**. Favoring the saves that hold the most missiles/energy starves the
  lineages that spend missiles on the door. Dropped from the full run (ac-m6 on the unit, continued from ac-m5).
- **Richest-save bias dropped** (Josh: "sucks that I have to waste my missiles, but it's worth doing sometimes").
  The keep rule already prefers the save holding more at each place, while a save that spends ammo to reach new
  ground is new there and gets explored: spending when it pays is built in. A global "be rich" push says spending
  never pays (0/8 at the Long Beam door). A learned owned-vs-carried weighting was half built (weights came out right:
  current missiles 0.00, energy 0.00) but finding the owned bytes needed per-save memory and code out of proportion
  to a problem not yet seen; reverted. Revisit only if a boss stalls for lack of energy.

## 2026-12-01 (night): the full run meets Kraid

- **Memory.** The unit run was killed at 46G (plus Josh's Chrome); now capped at 40G. Measured on a 690K-save
  archive: resume peaked at 22 GB because every state was decompressed at once; now states stay compressed and are
  decompressed one at a time: **peak 8 GB**. States are 5 GB of the archive, styles 1 GB.
- **Where the run stood:** 289-380 rooms, 4 areas, 5 items, no boss. It had never had Kraid on screen. Its saves
  beside his room ((29,9), (29,10)) were well armed (up to 182 energy, 15 missiles) but only a chunk or two old
  (0.6% of tries). A fresh 4-min exploration from one of them reached him at once: no door wall, just new ground.
- **Kraid from the run's real arrival** (`kraid-arrival` wall: 142 energy, 10 missiles; 1e7 frames, 1 worker):
  current / `--productivity 1` / older settings (no room rarity, kind shares, superseding): 0 kills each; 8-36
  damage per seed, no difference. 3 x 5 workers x 25 min with current settings: Kraid to 70 / 73 / 87, no kill.
- Why: the fight's record line (Kraid's HP byte in his room) had 93 records, the busiest line, but records are
  2,708 saves over hundreds of mostly noise bytes and the HP line got **0.23% of tries**. New
  **`--line-momentum P`**: record saves weigh (records their line has set) ** P, so a measure that keeps moving gets
  pushed; derived from the place list, no new state. On the real arrival: P=1 -3.1, P=2 +1.0 damage/seed (noise).
- **Diagnostic** (`kraid-full`: the same arrival edited once to 299 energy, 15/15 missiles): current 10-22 damage;
  **momentum 2: +18.4 damage/seed (95% +5.9 to +31.2), best 58 of 96**; still no kill at 1e7 frames. So the fight
  needs both: attention on the moving line, and resources to spend. Momentum 2 added to the full run (it only
  reshuffles the records' half of attention).
- **Two chain deaths were the disk cap, not memory**: go_explore refuses to start when runs/ is over 50 GB, and
  autochain sent chunk stderr to /dev/null, so it looked like a kill. autochain now passes stderr through and stops
  with "never started"; old experiments moved to ~/metroid-old-runs (not deleted); the watchdog also checks disk.
- **Getting into Kraid's room is the wall, not the fight.** ~10 chunks after reaching (29,9)/(29,10), the run has no
  place in (29,8), while a fresh 4-min run from one of those saves walks in. 975K places (860K records) leave the
  door saves a sliver of attention. `--room-first` on the real archive (one 10-min chunk each, resumed from ac-m13/c01):
  397 vs 396 rooms, 4 vs 3 new map cells, neither entered (29,8): no help.
- **Throughput on a 1M-save archive** (cProfile of the main process, thinkpad, 14 workers): of 753 s, **300 s writing
  two checkpoints** (zlib level 1 recompressing states that are already compressed; workers idle meanwhile), 134 s
  resuming, 97 s recomputing choice weights every 200 choices (0.55 s each). Fixes: checkpoints stored at level 0
  (152 s -> 14 s, file 7.0 -> 7.9 GB); weights recomputed every max(200, 0.1% of the archive) choices; line momentum
  counted incrementally. Re-profile: 56.6K tries in the same 6 min (was 34.9K), checkpoints 35 s, weights off the
  top list; the main process now mostly waits on workers. Unit chunks: 33-36M frames -> 54M after the checkpoint fix
  alone (11.8K new discoveries vs ~5.5K).

## 2026-12-01/02: attention, memory and the first boss

- **Ridley beaten** by the no-hand-steps full run (ac-m29/c00), at 482 rooms with 7 items (Wave Beam and Screw Attack
  found on the way). Kraid not yet: best live fight saves around HP 50-72.
- **Attention ideas on the real archive** (40M frames per run, scored on saves each run itself created; scoring on
  all saves first made every arm look identical). Focused chunks (explore only the newest rooms, merge back) beat
  whole-archive chunks on every seed: unit archive Kraid-room saves 287/90/556 vs 74/59/53, lowest Kraid HP 78/86/66
  vs 88/90/82; thinkpad archive new map cells 9/11 vs 2/3; 1.4-3x the speed. Novelty (rare on-screen sprite tiles)
  added to focus: Kraid 79/65/46 (mean 63 vs 77). Payoff bandit over rooms/record lines: over-rewarded record lines
  and stopped exploring (map saves 6K vs 36K) - rejected. Depth (newest saves): map cells on one archive only.
- **Death as a strategy** (`--no-stop-at-game-over`, tries play through the continue; `--productivity 1` fades saves
  whose tries find nothing): Kraid damage per run 17 current / 19 nostop / 18.5 fade / 22.8 both (11-12 seeds, noise
  +-10): no harm, maybe help; adopted (removes a Metroid-specific stop).
- **Focus share**: 50% of rooms grew to nearly all rooms (map places churn everywhere); 10% of rooms put Kraid back
  in focus (69 -> 50 in one focused chunk). Rooms are ordered by their latest meaningful find (new map place, or a
  record of a measure over 2x the average measure's records). Adaptive focus (rooms of the last 10% of finds) was
  wider, not narrower (110-203K saves), 13 vs 18 new map cells for fixed 10%.
- **Memory and speed bugs found by profiling**: checkpoint recompressing compressed states (300 s of 753); weights
  recomputed every 200 choices; rng.choice rebuilding a 1M-entry cumulative sum per draw (~5 ms, most of the main
  process); route tree doubling every focus/merge cycle (111M nodes, 16 GB of a 9 GB checkpoint); each worker holding
  the whole update log; pruned places kept as full rows (3.4M of 3.56M entries); pruning keeping every record of moving
  measures (619K of 975K live). After the fixes: thinkpad ratchet 147K fps fresh, 136K on a 1M-place archive, resume
  10 s / 1.3 GB; the unit run's resume 620K saves / 56 s / 7.8 GB -> 183K / 26 s / 4.1 GB. `checks/perf_ratchet.py`
  guards speed and memory (fails at >15% worse than the machine's best).
- **Pruning lost progress twice**: recency pruning dropped Kraid's 39-52 HP fight saves; then extremes were picked over
  stateless rows. Records of moving measures now keep their lowest, highest and 2 newest live saves.
- **Pickups**: all 9 energy tanks and 21 missile packs (ROM item tables) are in rooms the run visited; saves stood in
  the item's 32-px block for 28 of 30. From such saves random 50-step tries collect some easily (92/100, 66/100) and
  most never (0-1/100: pockets, bomb blocks). Upgraded lineages exist (122 places with 3 tanks; 2,491 with 85 missiles
  after Ridley) but every Kraid arrival has 2 tanks and 15 missiles.
- **Learned permanence** (up-only, rare bytes) ranks play-time clocks and a world-state table above tanks, items and
  boss flags; real progress is too rare to learn from (1 tank pickup in 3,000 replayed tries). Parked.
- **Favoring tanks and capacity** (hand-listed diagnostic): the 85-missile lineage got 38x the attention but stayed in
  Ridley's area; Kraid-room saves fell 192 -> 5. Upgrades don't travel: nothing pulls a stronger lineage to where it
  would matter. Next problem.
- **Pickups are found, not combined** (game's collected-items list, 40K live saves of a recent unit archive): 28 of
  ~30 tanks and missile packs were collected by some save (7 of 8 tanks, 21 packs), but no save holds more than 8
  (median 4). Lineages each grab a few and never go on to the others. So a thoroughness pass (`--cell-uniform`) aims at
  the wrong problem; its frequency test was stopped.
- **Copies of the map**: 76% of (spot, holdings) places are outheld by another place at the same spot (66 holdings
  combinations, each its own copy of the map, all sharing attention). Kraid's area never saw more than 25 missile
  capacity. `--dominated-weight 0.1` (an outheld save gets 0.1 of its attention; 2 seeds x 40M frames from a recent
  unit archive): tries on outheld saves 23% -> 6-7%, new map places 1054/977 -> 1540/1641 (+55-68%), nearly all at
  their spot's top holdings; 0.01 no better (1503/1416). Adopted in the full run (ac-m34). Frontier maxima (best
  holdings, new rooms) don't move in 40M frames for any arm: too short to score on those.
- **"Settled values" don't mark one-time changes**: bytes fixed among a spot's other saves but different in one are
  mostly enemy/scratch bytes (flagged in ~400 rooms each) vs energy tanks in 155, capacity in 85, clocks rarely. With
  learned permanence also failing, statistics over RAM alone haven't found milestones.
- **Focus share sweep** (5/10/20%, thinkpad, 3 chunk pairs): 10, 16, 14 new map cells: noise; 10% kept.
- **Progress over time** (chain logs ac-m5..m33, 8B frames): rooms 124 -> 475 by 4.7B frames, then flat ~3B frames;
  last item Wave Beam at 4.65B, Ridley at 5.1B. Chart on the Tapes page.
- **Play from your best saves** (`--best-layers S`: holdings on the Pareto front, ~10 layers, share S of attention
  equally). The 85-missile lineage got 0.7% of tries (its share of saves) and never left Ridley's area (42 of 88 rooms).
  With S=0.6 its new places rose ~30x (26 -> 746 per 40M frames, 3 seeds) but its rooms went 42 -> 43: busier, not
  further. (A first score, "rooms of new 85+ places", looked like 2x travel; it counted rooms it already knew.) Not
  adopted. Softer outheld weight 0.3 vs 0.1 (seeds 5/6): equal within noise, both beat none.
- **Why the strongest lineage is stuck**: its items are Bombs + Morph Ball only (no High Jump); it lives in Ridley's
  bottom corridors (map rows 29-30), 6-9 rooms below the elevator to Norfair, and climbs no further. No save without
  High Jump has ever been in row 22 (the top); lineages with High Jump never beat Ridley. The shaft up from (26,30) is
  hard either way: 0 of 200 random 300-step tries climb it with or without High Jump (20-94% die). So whether it's
  impassable without High Jump is unproven. Energy is not the cause (its saves' energy matches
  other 2+-tank saves; it holds more missiles: median 28 vs 6).
- **Superseding records threw away Kraid's best fight, twice** (31 HP in ac-m34, 13 HP in ac-m35): `--supersede-records`
  kept the 2 *newest* records per measure while a chunk ran, so two newer, worse fight records retired the best one
  within minutes, before resume-time pruning (which keeps each moving measure's lowest and highest) ever saw it.
  (A first guess, that his HP byte is shared with other enemies so 31 wasn't new, was wrong: that byte recorded 13-96.)
  Keeping each measure's lowest and highest when superseding too fixes it. Keeping the deepest saves per room would
  not have: the lowest-HP save ranked 791st of 1,245 by path length.- **Kraid beaten** (ac-m36/c06, Dec 2 ~09:10), three chunks after records kept their extremes: his lowest live HP
  went 59 -> 69 -> 0 and stayed. Varia and room 492 followed. The killers hold Bombs, Morph Ball, Ice Beam, 2 tanks.
- **No save has beaten both bosses**: 606 Kraid-only saves (all in Kraid's area), 17K Ridley-only saves (all in
  Ridley's area, rows 27-30, with or without High Jump). Each lineage is stuck where it won.
- **Game over was a dead end**: tries play on after a game over, but the action set has no START, so 40 of 40 dead
  tries sat on the game-over screen for 600 steps. START there continues at the area's entrance with the boss kill
  kept (Ridley: the elevator room (24,25), statue byte unchanged). `--start-when-idle` presses START once exactly the
  same bytes have changed for 30 steps (game over: the same 6-7 timer bytes; play: a median 49, always shifting).
  From a Ridley-killer's save, 4 minutes: the elevator room reached (none without). Adopted (ac-m37).
- **Pruning by value, to a budget** (`--keep-saves 1000000`, replacing the age rule): never drops record extremes or
  map saves nothing outholds (203K of a 580K-save archive); past the budget drops other records, then outheld saves,
  least productive and oldest first. Adopted (ac-m38).
- **Boss-killers travel with START** (20 min, 14 thinkpad workers, full-run flags + `--start-when-idle`, from one
  save): a Ridley-killer reached 84 Ridley, 67 Norfair, 71 Kraid-area and 39 Brinstar rooms (none in Kraid's room
  yet); a Kraid-killer reached 88 Kraid-area and 25 Brinstar rooms. Before, each stayed where it won.
- **Where a chunk's tries go** (ac-m40/c02: 244K tries, 127M frames; per-try log + places only): 96% of tries find
  nothing. 52% start from record saves, which find something half as often (3% vs 6%) and yield a third as much. Of
  18,133 new saves, 83% are records; of 3,064 new map saves, 32% are already outheld. Attention is flat (top 10 of
  492 rooms: 8% of tries); half the new map saves come from rooms that got 21% of tries, 95% from rooms with 66%.
  Long tries (10%, 4x length) yield 113 new saves per M frames vs 156. Each measurable leak is worth ~1.3-2x; record
  share is being tested (`--record-share`, 0.5/0.2/0.05, scored on new non-outheld map saves and moving measures
  reaching new extremes).
- **START costs nothing in play**: 0 of 97,426 stored steps (early game); it fires only on waiting screens.
- **Kraid's door isn't a wall**: from a Ridley-killer at the door, ~10% of 300-step tries enter his room.
- **CPU budget**: with a 1M-save archive the unit used ~10 of 24 threads; the main process can't feed 18 workers
  (chunks fell from ~155M to ~130M frames). Profile (4 min, 1M saves): resume 130 s, of it ~60 s decompressing every
  state to recompute what the checkpoint already stores (place, holdings, capability, look); weights 0.58 s per
  refresh (list-to-array conversions ~0.33 s, outheld check ~0.3 s). Resume now uses the stored values (0 mismatches
  against recomputing, 419 saves): 1M-save resume 130 s -> 36 s.
- **Concentration, first look** (from the scout's 723K-save archive at Kraid's door; first save into Kraid's room,
  10 min cap): current attention 0/2 seeds, depth share 0.5 1/2 (579 s), productivity 3 1/2 (406 s). Too few seeds;
  4 more paired seeds of current vs productivity 3 running. Beating Kraid within 15 min: 0 of 2 arms.
- **Concentration, more seeds** (first save into Kraid's room within 10 min, scout archive): current 0/10, hill-climbing
  (productivity 3) 1/6, depth share 0.5 1/2, layer frontier (per save) 1/4. From the best door save, 4.5% of 100-step
  tries get in (11.5% at 300 steps), so the room is reachable; attention is what's missing.
- **Attention measured offline** (`configure_archive` + a resumed archive's weights): the scout's 79 door-room saves get
  0.04% of tries under every rule (current 2.7x their share of saves, productivity 3 the same at the start, depth
  share 1.3x, per-save frontier 3.2x). The per-save frontier spread over ~15K saves of stale weak holdings; and the
  scout's archive never saw Kraid's room, so no frontier could point at it. Sharpened: only Pareto-front holdings,
  equal share per (holdings, unexplored known neighbouring room). In the full run (ac-m41/c00) the door room holds only
  weak pre-boss lineages; the two front holdings (a Ridley-killer with High Jump, 3 tanks, 100 capacity; a Kraid-killer
  with 100 capacity) are in Kraid's area facing 42 and 23 unexplored known rooms. Scoring by new rooms reached by 90+
  capacity lineages now.
- **Do paying saves keep paying?** (scout archive, 723K saves) 62% of saves never tried. Yield per try rises with
  tries (map saves: 1.1 tried once, 1.5 at 2-3, 2.0 at 4-9, 2.4 at 10+; partly selection). No sign of diminishing
  returns. Records yield 0.8 new saves per try against 1.9 for map saves, with 40% of tries.
- **Fixed**: a save replaced by a better visit kept its old look in the novelty counts (resume shortcut exposed it).
- **Design pass (Dec 2 evening)**, each step checked by the reference fingerprint (`python refcheck.py`), resume
  round-trip and `python -m pytest tests`:
  - Deleted ~20 rejected options (payoff, best layers, thoroughness pass, descendants, scenery recency, room first,
    fertility, place productivity, multiplicative fade, worn rooms, age pruning, capability diagnostic).
  - Words: `places.py` glossary; a place's permanent part is its *kit*, the hoarded missiles/energy are *supplies*
    (both were "holdings"); a record's "line" is its *measure*.
  - Saves are values: a better visit is a new row, the beaten one retired, never overwritten. A first version left
    retired rows pointing at looks whose count hit 0, so novelty weights went NaN (a crash, and runs stuck on a few
    saves: 82 vs 177 places); fixed. Old vs new: 177 vs 189 distinct places (5 seeds).
  - One forgetting rule (`records_to_keep`) for in-chunk superseding and resume pruning, pinned by tests.
  - Attention as pools (frontier, records, map; exact shares), each try credited to its pool in the metrics:
    665 -> 714 places (5 seeds). Learned pool shares (`--learn-shares 0.05`, shares follow recent new places per
    try): 714 -> 841 places, 9.4 -> 12.2 rooms (5 seeds). In the full run's first chunk with them: frontier 136K
    tries / 20K new places, map 104K / 12K, records 50K / 2.3K.
  - `run.py`: the full run as one program (settings re-read each chunk, code pinned per run in its own worktree,
    continues in place after a crash, one copy per run, focused chunks, progress and best video each chunk, final
    video when its goal wall passes; `tools/supervise` restarts it). End-to-end test: goal "morph-ball" from
    power-on -> stopped itself and wrote videos/e2e-final.mp4, replay checked.
  - Speed: prefetch 2 +2.6% (thinkpad, 2 pairs). A chunk is ~600 s exploring + ~45 s resume + ~15 s checkpoint;
    an attention refresh is 0.06-0.2 s on 500K rows (outheld/frontier recomputes 0.5/0.2 s, only per 5% growth).
    Resume is the one big remaining overhead (~7%): the storage redesign (append-only state store) would cut it.
- **A pull under a running chain crashed it** (19:19): a focused chunk's main process had old code, its workers new
  code. Tests on the unit now run from a separate worktree; run.py pins each run's code.

## 2026-12-02: saved states in one append-only file per run (storage.py)

A checkpoint used to hold every saved state: ~10 GB at a million saves, written each chunk and loaded whole at each
resume. Now the states live in `runs/<name>/states.bin`, which is only ever appended to, and a checkpoint holds where
each state sits. At ~1M saves:

| | before (unit, live run) | after |
|---|---|---|
| checkpoint | 10.2 GB | 1.1 GB |
| main process after resume | 14 GB | 4.8 GB |
| resume | 47 s | 40 s (unit), 35 s (thinkpad) |

Speed is unchanged. The full run switched at chunk 7 (12,557 new discoveries, about the same as earlier chunks).
Freed states stay in the file until a resume finds it more than twice its live size plus 1 GB, then it copies the
live ones to a new file. run.py deletes state files that no remaining chunk refers to.

## 2026-12-02 (night): refills, and the end of the hand-made full run

- **Why the full run stalled**: no save beat both bosses. 191 Ridley-killer saves reached the room next to Kraid's
  (map 28,8) holding at most 8 missiles and little energy (capacity 110); Kraid-killers had up to 85. Some
  Ridley-killers elsewhere held 88 missiles, but those weren't the ones that travelled.
- **Random play does refill, slowly**: from the 72K Ridley-killer saves, 10 min: ~2% of new saves hold more missiles
  than their parent (median +2), ~2% more energy. Best at Kraid's door 8 -> 12 missiles.
- **`--credit-better`** (a try that beats a kept save counts as a find for productivity and learned shares), same
  start, 10 min, 2 seeds: refill rate unchanged (1.9%/1.7% vs 2.0%/1.5%), door missiles unchanged (12/12 vs 12/10);
  seed 1 entered Kraid's room (41 saves, 6 missiles), base never did. One seed: no verdict; retest in the generic setup.
- Full run stopped and deleted (Josh: remove Metroid-specific parts first, then start fresh). Kept: a labeled dataset
  (`cache/fullrun-labeled`, 336K saves + 13K parents with hand labels, a check for generic detectors, not a target),
  wall start states (`cache/walls`). New yardstick: `checks/milestones.py` (frames to each item/tank/pack/boss).

## 2026-12-03 (night): the generic setup from power-on, and the first shaft

- **Yardstick** (`checks/milestones.py`, run.py now keeps each chunk's metrics in `runs/<name>/metrics/`): hand-made
  setup from power-on, 2 seeds on the unit: 5 missiles at 45M frames, tank 1 at 57M, Bombs 413M, Long Beam 648M,
  Ice Beam 662M, tank 2 678M, 25 missiles 746M; ~190 rooms by 1.2B frames.
- **Generic from power-on stalls at 13-14 rooms** (Morph Ball only) in every variant tried, 40M-120M frames: the old
  best generic setup (scroll:16,32, levels 4, player-world, 50-step tries, learned inventory bytes), without the record
  machinery, bare, and with screen-sized rooms. Hand at 40M: 41 / 75 rooms (2 seeds).
- **Fixed: generic places had no room.** places.room_of took a grid place's first 3 fields, so records, focus and room
  order treated every fine cell (or "level, L, x") as a room. Grid places now start with ("room", screen x, screen y),
  the 256 px world screen. Right on its own terms; didn't move the 13-room wall.
- **The wall is climbing the first shaft** (column 11, row 13 -> 12). Fast test: from a hand save at row 13
  (`cache/shaft-r13.state`), 10M frames, thinkpad ~2 min. Hand places (no macros, no hand supplies) climb in 4/5 seeds,
  without the record machinery 2/2; generic 0/15 across 11 variants (grid sizes, levels, no player-world, no inventory
  bytes, no records/novelty/productivity, 100-step tries). Dead reckoning is fine there (a replayed hand climb gives a
  continuous world height); attention on the highest saves is the same share as hand (~5%).
- Generic's highest saves are mid-jump (screenshot): the top of a jump reads as new height but can't be built on.
  `--settled-saves` (offer a step only when the player's height held still): 1/4 seeds climbed (first generic climb);
  2/4 went back to explore the corridor instead. Running the same at 40M frames.
- **Shaft-climb compares** (`bench.py shaft-climb`, compare.py, 8 paired seeds, 10M frames, 1 worker; climbed / 8):
  hand places 6; hand without items/tanks 6 (identical); generic (best setup) 0, worse; generic + settled saves 2 and
  screen + settled 1 (not proven, removed); hand-shaped generic (camera screen + 32 px on-screen blocks) 0, worse;
  32 px camera cells 0; generic with the game's own on-screen bytes (0x30D/0x30E) 0-1, worse; dead-reckoning jump
  threshold 32/64/128 px 1/0/0, worse (removed). So neither kit, place shape, position bytes nor the jump threshold
  explains the gap: what's left is the camera (dead reckoning) vs the game's map-cell bytes.
- **Dead reckoning checked offline** against Metroid's truth (map row * 240 + $FC) along hand routes: per-step moves
  agree on ~99% of steps; a jump's remainder adds +1/+3 px errors (209/67 steps of ~31K), which a no-remainder rule
  cuts to 82/7, but the end-of-route camera spread per map row didn't change (row 13: ~365 px, room 240 + where the
  camera sits relative to the player's row). So the earlier "600 px drift" read was mostly that, not a bug. Open.
- **Places, Dec 3 (offline on the labeled full-run data unless said; room purity = share of saves in a place holding
  one hand-labeled room):** PCA of varying RAM bytes 45-68% at 640-6,000 places, shaft rows 12/13 merged; rarely
  changing bytes 18-43%; slow features 2-8% (they group by game progress). Learned step-distance encoder (heuristic/
  distance model, trained on 240 replayed routes of one hand run, 36-58 s on the unit's GPU; tested on the other run):
  distance correlation 0.92 (0.96 trained on near pairs only), but train loss 0.27 vs held-out 1.7 and room purity
  43% / 31% at ~3,500 places, below PCA: "steps apart" mixes where with when. Background tiles alone: 57% at 1,665
  places, shaft rows 12/13 share places (Metroid repeats rooms; Josh: a screenshot alone doesn't say where you are).
- **Equal attention per screen** (`--room-share`, shaft climb, 8 seeds, 10M frames, unit): worse than generic (0 vs 3
  climbs, -76 px/seed); removed. Note this run's generic climbed 3/8 (0/8 in the thinkpad compares): seed noise or a
  difference I haven't found.
- **Machine difference explained:** generic runs picked a different player height byte per machine for the same seed
  (556 unit, 784 thinkpad): 5 bytes tie exactly in the button test (8 of 150 probes), numpy's default sort breaks ties
  per CPU. Fixed with a stable sort (picks are now repeatable, still arbitrary among ties). Forcing each tied byte
  (shaft climb, 4 seeds, 10M): 556 1 climb, 781 (the game's real one) / 552 / 784 / 7 none; too few seeds to rank.
- **Inverse-dynamics encoder** (Josh: learn places, don't hand-build button probes): system RAM -> 32 dims, trained to
  tell from two states up to 32 steps apart how much each button was held in between (355K states in 64-step windows
  of 60 replayed routes; 227 s on the GPU). Learns it (cross-entropy 0.14 train / 0.17 held-out routes vs 0.41 for
  guessing averages). First version read the buttons straight off byte 0x14 (the game's copy of the controller); bytes
  that tell the step's buttons (information > 0.5) are now dropped. It then relies on 0x18, 0x4d, 0x309, 0x315, 0x305
  (player motion/animation state, it seems), and its places don't follow rooms: 26% purity at 3,940 places. It learns
  how the player is moving, not where they are.
- **"What's around you soon" encoder** (predict the background 8-64 steps ahead): the target is nearly "the background
  stays the same" (that guess scores 0.0019 vs the model's 0.014 after 100 steps on 10% of the data); a fixed short
  horizon can't carry what tells look-alike rooms apart. (On the unit the full run hit 30 GB in its GPU setup and the
  time cap; on the laptop the same code used 1.9 GB.) Dropped.
- **Neighbourhood refinement along routes** (Josh: "I only know where I am because of what's around me, recursively";
  Weisfeiler-Lehman / bisimulation). 120 replayed routes, a picture every 8 steps (rendering only those frames). A visit
  = consecutive samples with the same look (picture averaged to a coarse grid, 3 brightness levels); each round relabels
  a visit by (its label, the labels of the visits before and after it). 8x7 grid: round 0 3,837 places, purity 52%,
  shaft rows 12/13 merged (identical pillars); round 2 12,365 / 95%, round 3 13,242 / 98% with rows 12/13 apart (5/4
  places, none shared). 16x14 starts finer (20K places, 81%) and separates them after one round; 4x4 never fully does.
  Caveats: labels depend on the direction a route took (37 places per room at round 3, vs ~14 for PCA at 6K places),
  and purity at equal place counts still needs a fair side-by-side.
- **Context places, honest scoring** (Dec 3, per sample instead of per visit: a long uniform stretch counted once per
  visit before, which flattered context). Picture + last 3/6 looks as live places on the shaft climb (4 seeds, 10M):
  0 climbs, -210 px/seed vs hand; few places (55-216 in several seeds): climbing a shaft of identical pillars never
  changes the coarse look, so the history never grows and nothing looks new. Offline per sample (120 routes): camera
  only 73% purity at 4.8K places (rows 12/13 share 12 places); context (2-3 rounds) + camera moved since the stretch
  began 85-87% at 16-17K places, rows 12/13 still share 12-16. Distance from where a stretch began isn't consistent
  (stretches start wherever a route entered them), so it doesn't separate the shaft either.
- **Context + tracked camera** (offline, per sample): 85-88% purity at 14-17K places; context alone 25% (round 0) ->
  66-69% (2-4 rounds); camera alone 73% at 4.8K. Rows 12/13 still share 11-15 places, but that score is unfair to
  position-based places (adjacent rows always share the cells their boundary cuts through). Better check: tracked y
  minus the game's truth (map row * 240 + on-screen y) along a route: changes by more than 16 px between consecutive
  samples ~700-900 times per route, and route medians differ by 2,200 px. The camera loses its place at every room
  change (jumps are dropped), so it isn't one coordinate system across rooms: the landmark-corrected map is needed.
- **Landmark-corrected map, first tries** (offline; segments = stretches between scroll jumps, snapped onto earlier
  segments that showed the same exact 16x14 picture): snapping on any picture merges unrelated rooms (black door
  screens, repeated pillars): 50% purity, 1,404 canonical segments. Snapping only on rare pictures (seen <= 3-30 times)
  barely snaps (2-14% of segments): 86-91% purity but 330-680 places per room. Underlying problem: 64,637 segments in
  120 routes (~540 per route) - most "jumps" are the nametable bit flickering (scroll y 0 <-> 240 with no motion), not
  room loads. Next: don't count exact +-240/+-256 flips as jumps, then retry.
- **Screenshots + learned fewest-moves distance** (the general version; Josh's "states plus a distance"). Encoder:
  picture (32x28 gray) -> 32 dims; trained like quasimetric RL: pictures k samples apart on a route (k <= 8, 8k steps)
  must be within log(1 + 8k); random pairs pushed apart up to a cap. 12,000 steps in 70 s on the unit GPU. Held-out
  routes (every 10th, 54K pictures), leader-clustered: push weight 0.3 gives 1,485 places / 75% purity / 13.6 per room
  and 748 / 65% / 9.6, vs the tracked hardware camera 1,901 / 73% / 13.2 and 910 / 66% / 8.3 on the same pictures:
  pure pixels and learning match the hardware tracker at equal place counts. Push weight 0.03-0.3: more push, better.
  Distance tracks steps apart only loosely (correlation 0.59 with log steps on held-out routes).
- **Convolutions on the unit's GPU** (RX 7900 XT, ROCm 7.14 nightly, JAX plugin): the CNN encoder trained at 132 ms
  per step (1,024 pairs) where ~2 ms is about right. Matrix multiply runs at 5.8 TFLOPS fp32, a stride-1 3x3 conv
  forward at 20 TFLOPS, but stride-2 convs at 0.6 TFLOPS, the 1-channel first conv at 0.06, and every conv's weight
  gradient ~15x slower than its forward (49 ms vs 3.3 ms; MIOpen find mode FAST/NORMAL, NCHW and bf16 no help, bf16
  worse). Workaround (`fastconv.py`): fold 2x2 blocks into channels instead of striding, and compute the weight
  gradient as nine shifted copies times one matrix multiply (8 ms): 132 -> 48 ms per step. Worth a ROCm bug report /
  newer nightly; the plain MLP encoder doesn't hit any of this.
- **Learned places in the explorer** (first race, shaft climb, 4 seeds, 10M frames): learned-c1 / c2 made 57-66K /
  5-6K places, but ran at 7.6K frames/s (embedding ~140 us per step, a picture every step), so they hit compare's
  20-minute run cap before 10M frames and before writing a checkpoint: scored 0 (invalid). Run cap now settable
  (COMPARE_RUN_MINUTES). The float32 change made no speed difference (143 vs 144 us).
- **Learned places on the shaft climb** (offline-trained 512-wide encoder, grid cells 2 and 3, 4 seeds x 10M frames,
  45-min run cap): 0 climbs vs hand 3/4; no save above the start in column 11 (checked again with the climb now
  measured from the start state). They explore elsewhere (11 rooms, ~5.8K places). Like every picture-only place,
  a shaft of identical pillars looks the same at every height (offline rows 12/13 shared ~12 places), so climbing
  shows nothing new. Remembering recent pictures' places: 8.3K -> 19.7K frames/s in a 30 s smoke; ~10.5K in a 2M
  run with the full option set (fewer repeats as exploration spreads).
- **Literature check (subagent, Dec 3; abstracts mostly):** our learned fewest-moves distance is close to Time-Myopic
  Go-Explore (Höftmann et al. 2023, arXiv 2301.05635: capped learned time distance as Go-Explore's cells). No paper
  fixes "same spot, different route, pushed apart" with a loss alone: quasimetric/TD methods (QRL, HILP, TMD) join
  routes only through states that already land close. Leads: (1) cross-route positives from matching RAM after
  masking nuisance bytes, and dropping those pairs from push-apart; (2) graph shortest-path targets (route edges +
  match edges, BFS) instead of random push (SoRB/SPTM idea), maybe an IQE/MRN quasimetric head; (3) clone-structured
  HMM (CSCG, George et al. 2021) over discretized screen tokens for aliased rooms; (4) OCAtari-style position-byte
  discovery (bytes that track the sprite moving with input); (5) multi-step inverse models (AC-State) or a GRU.
- **Audit (Dec 3, ~15:30)**, first independent audit. Top points: (1) broken setups score as results (removed
  options -> argparse exit -> "0 rooms" / "crashed = 0"): add a preflight per arm and make empty results errors;
  (2) learned places trained on the hand run's routes leak knowledge past the shaft, and route-level hold-out isn't
  held out: train on the explorer's own data, hold out by run; (3) the bottleneck may be which save stands for a
  place (mid-jump), not how places split: 2x2 diagnostic (y from tracking vs the game's truth, hand cell shape vs
  grid) and a failure breakdown of one kept generic archive before more encoder work; (4) re-test settled saves
  with the tied-byte issue fixed; (5) pin code per experiment (quick.py pulls per run; mixed worker counts).
  Acting on: 1, 3, 5 now; 2 and 4 next. The auditor and code review now run on a schedule (agents/).
- **Code review (Dec 3, ~16:00)**, first scheduled-style review. Fixed now (f66b83d): (1) `has_kit` took any 8-field
  place for a hand place, so generic grid places with 2 inventory bytes got Metroid "kits": 45% marked outheld (0.1
  weight), dropped first on resume; (2) generic records were grouped per 16 px cell, not per screen (596 record
  "rooms" for 36, warm-up never reached, a 80 KB count array per cell per worker). Both affected every generic run
  and compare since the levels scheme; the shaft compares are being rerun. Also: compare.py preflight + crashes stop
  the comparison (a47dd3a). Open: resume scrambles room_order and resets times_chosen/children (question for Josh);
  no furthest.json without hand kits (run.py never marks such a chunk complete); chunk 100 name parsing; focus_subset
  reads every state and drops supplies/styles/generations; --segments/--max-frames off by one; background-layout
  count per worker hash seed; bench.py main broken; same RNG streams every chunk.
- **After the has_kit / per-cell-record fixes** (shaft climb, 8 seeds, 10M frames, thinkpad): generic still worse than
  hand, 1 vs 5 climbs (-85 px/seed, 95% -152 to -16). Equal attention per screen (`--room-share`, retested with the
  fixes, unit): 0 vs generic's 1, -29 px/seed (95% -79 to +5): no help. RAM-learned places (cells 2/3, 4 seeds, at
  full speed after the numpy-threads fix): 0 climbs. Failure breakdown (one run each, 4 workers, 10M, archives kept):
  generic reaches ~120 px up and keeps its top saves with as many tries as hand's top band (51 vs 41), but spends
  0.5% of all tries in the shaft vs hand's 3% (4x more live saves, mostly in the corridor). Running the auditor's
  2x2 (true vs tracked coordinates x hand vs grid shape).
- **numpy threads**: each process's math library started a thread per core; with 16 one-worker runs in parallel the
  learned (RAM) places crawled at 70 frames/s. One thread per process: 13.6-14.2K frames/s each with 8 in parallel.
- **The 2x2 settles it: coordinates, not grain** (shaft climb, 4 seeds, 10M frames): grid places on the game's own
  coordinates (`--true-world`: map cell * screen + on-screen position) climbed 4/4 (3.3-5.7M frames), better than
  hand places 3/4; the same grid on tracked coordinates 0/4; hand-shaped cells on tracked coordinates 1/4. So grid
  shape and attention are fine once coordinates are consistent; the tracked camera is what breaks generic places.
  Likely mechanism: positions drift by whatever the camera lost at each room load on a save's route, so one spot gets
  many coordinates (copies of the shaft), spreading attention (the breakdown's 0.5% vs 3%). Room-load-only RAM bytes
  (changed at a load, ~never otherwise) don't include the map bytes (0x4F/0x50 also change while scrolling a shaft).
- **Audit (Dec 3, evening).** The tracked arms of the 2x2 used player bytes 81 (x) and 6 (y; the lowest-index of 5
  exact ties), while the true-world arm used the game's own position, so the 2x2 varied coordinates and player bytes
  together: "the tracked camera breaks generic places" doesn't follow. Room-load drift can't explain the shaft (no
  loads while climbing; anchoring 0/4 tests nothing there); a junk y byte also explains the failure breakdown's 4x
  corridor saves. Stale (ran with has_kit active and/or an arbitrary y byte): game bytes 0x30D/0x30E "worse",
  the tied-byte forcing, 32 px camera cells, jump thresholds, settled saves, and the MILESTONES "generic places" win.
  Confirmed and fixed: `--player-bytes` skipped the scroll-convention detection (both False; for 0x30E/0x30D both
  should be "counts on the background"), so a forced-bytes arm was misconfigured; stopped that test. Acting on: the
  clean factorial (tracked + picked bytes / tracked + game bytes / camera only, 4 seeds, running); then pick y by
  sprite matching instead of breaking ties by index; then anchoring only on power-on -> first shaft. Guards to add:
  compare prints each arm's picked bytes and flags and warns on ties; fixes list the past entries they make stale.
- **Clean factorial** (shaft climb, 4 seeds, 10M; player-byte conventions now detected for forced bytes): tracked
  camera + picked bytes (81, 6) 0/4; tracked camera + the game's bytes (0x30E/0x30D, detected as background-relative)
  1/4 (+42 px/seed, 95% -2 to +119); camera only (no player part) 0/4; true coordinates (earlier) 4/4. So the junk y
  byte isn't the whole gap either. Offline, tracked height minus the game's (map row * 240 + 0x30D) along hand routes
  sits at one offset 80% of the time with a second cluster 240 px off; but the "truth" itself jumps ~280 px at row
  boundaries (map row and 0x30D don't change on the same step), so it isn't a clean reference. Confirming true vs
  tracked (game bytes) with 8 seeds.
- **Confirmed at 8 seeds:** grid places on the game's coordinates climb 8/8; on tracked coordinates with the game's
  own player bytes (conventions detected) 1/8 (-142 px/seed, 95% -163 to -101, "worse"). Not aliasing: in a kept
  tracked archive (5M frames), 12 of 27 true shaft spots have 2-3 tracked heights, and along hand routes tracked
  height with the background-relative byte sits within 16 px of the game's height inside a map row (the
  screen-relative reading: 54 px). What the game's coordinates have that tracked ones don't: the map row changes a
  step before 0x30D wraps, so crossing a row boundary makes the true height jump ~240-280 px: an instant "far new"
  place right at the crossing. Hand places get the same from the map cell. Tracked height is smooth there.
  Hypothesis: discrete room changes (a new room counter value) are what pulls the search up the shaft, not precise
  coordinates; the test scores in those same coordinates (audit point f), which favours the true-world arm too.
- **Code review (Dec 3, evening).** Fixed (see commit after 6a512c7): resume remembered retired rows before
  offering live saves, so a retired record turned its place's live save away (3 of 16,650, with their history; the
  "flaky" test was this, deterministic, not worker timing; test exact again); per-chunk seeds made every chunk re-pick
  player bytes and conventions (one archive in several coordinate systems): detection now uses a fixed seed;
  compare scored cap-killed runs with a periodic checkpoint as "didn't break" and cached crashes forever. Noted, not
  fixed: preflight speed includes startup (can wrongly refuse a slow-starting arm); --player-x-scrolled is overwritten
  by detection; focus subsets' known table is large; RESUMED_PER_SAVE duplicates _resume_into's field list;
  run_progress errors every generic chunk; one numpy thread only in go_explore.py. None of the experiment options
  changes default behaviour.
- **Which axis (shaft climb, 4 seeds):** game's x + game's y 4/4; tracked x + game's y 4/4; game's x + tracked y 1/4
  (with the game's player bytes). So the height axis is what fails when tracked. Found on the way: the scroll
  convention detection was a coin flip in the shaft (8 seeds: XY xy XY xY Xy Xy xy xY): random play barely moves the
  camera there, so both readings differ by a constant and hit counts decide on noise. Every generic run so far got a
  random convention (pbytes2 happened to get the right one, x and y background; axes2/axes3 got y "on screen").
  Fixed (f34b238): decide by which reading keeps a steady gap to the sprite, on saves where the readings disagree,
  with a margin; undecided -> x background, y follows x. Now XY on all 8 seeds from both starts. Also: compare
  preflight prints each arm's real bytes and conventions; the compare scripts stop if git pull fails (axes2 ran on
  stale code after a failed pull).
- **With conventions fixed, generic places climb the shaft (8 seeds, 10M frames):** generic (auto-picked bytes 8,6,
  conventions XY) 7/8, median ~5.5M frames; hand places 5/8; generic with forced game bytes 4/7 (one run crashed and
  stopped the compare). Tracked-y vs true-y, corrected: 3/4 vs 4/4. So the day's "tracked coordinates fail" (1/8)
  was mostly the coin-flip convention, not the camera; the junk y byte 6 isn't fatal either. Before this, picks and
  conventions came from --start-state (noise in the shaft) and differed per seed. Now read from the start of play
  with a fixed seed, near-ties broken by sprite steadiness (98513f6): picks 782,781, XY. Power-on rooms check running.
- **Confirmed with the new picker (8 seeds, shaft):** generic (782,781 picked automatically, XY) 5/8, hand 5/8,
  -6 px/seed (95% -91 to +80). The earlier 7/8 with bytes 8,6 was likely luck. From power-on (20M frames, 3 seeds,
  thinkpad): hand rooms 15/16/16, generic 13/14/15 (was 13 vs 14 before the fixes). The shaft gap is closed; the
  power-on gap (~2 rooms) remains. Added to MILESTONES.
- **Power-on gap after the fixes (20M frames, 3 seeds, rooms):** hand 14/15/15; generic 14/14/14; 64 px player cells
  13/14/13; equal attention per room 14/14/14. Kept runs (2 seeds each): generic keeps 10.5K grid places + 7.7K
  records vs hand's 0.9K places + 3.9K records; ~2K saves per corridor room vs ~350, and ~1.7K saves on black
  non-play screens (map 0,0; game modes 0/1), mostly records. The rooms generic misses are the shaft's top rooms
  (row 11-12: 0-8 saves vs ~280). Trying fewer grid levels next.
- **Grid levels from power-on (20M, 3 seeds, rooms):** 4 levels 14/14/15, 2 levels 14/15/14, 1 level 13/9/14, hand
  15/9/16. No difference beyond noise; 4 levels stays (it's what the shaft results used). Stopped chasing the ~1 room
  to hand (Josh: hand is a known good solution, not the truth; aim at 10x, not 10%).
- **Audit (Dec 3, late evening).** (a) The shaft "tie" counted the same deterministic runs three times (gen8b
  generic = gen8 generic-gamebytes = axes4 tracked-both; hand gen8 = gen8b), the verdict was "undecided" (-6 px,
  95% -91 to +80), and generic is slower where it passes (median 7.7M vs 4.5M frames; at 5M: 1/8 vs 4/8), on seeds
  1-8 reused for tuning. MILESTONES entry reworded. (b) y's convention is never measured: confirmed, "x measured, y
  default" from power-on (no vertical scroll in random play). (c) --inventory-bytes 59,4216 is hand knowledge in
  "generic" (4216 is the items byte the milestone grading uses). (d) Hand vs generic also differ in try length (100
  vs 50 steps). (e) Power-on room counts include non-play screens. Kit removal loses: pruning (generic grid saves are
  never outheld, so only records get dropped: unbounded growth in long runs) and the outheld weighting (+55-68%, late
  archives only); a generic "furthest" is missing. Done now: runs record their code version and measured-vs-default
  conventions, compare prints both (4382948). Running: power-on generic vs no inventory bytes vs game coordinates.
  Next: fresh seeds 9-32 with frames-to-pass scoring for milestone claims; measure y from saves with vertical
  scroll (the archive's own); compare warns on duplicate resolved configs; a generic outheld/pruning rule (one-way
  byte values ordered along routes); no places on non-play screens. The morning 64-seed "generic beats hand"
  milestone ran with a coin-flip convention: stale.
- **Does a save's past yield predict its future yield?** (generic power-on run, 20M frames, resumed 20M more; 18K
  saves, 73K tries before, 34K after). Barely: rank correlation of finds per try before vs after 0.05. Saves with
  >=16 tries and no finds ("used up", 168) still found 0.064 new places per try afterwards vs 0.071 overall; every
  band of past tries finds 5-9% per try. So pruning or attention by measured yield has nothing to work with while
  nearly every try "finds" something: with 16 px cells at 4 levels a new place is cheap, and the signal is flat.
  What counts as a find has to mean more before yield can steer anything.
- **1 grid level vs 4 on the shaft (8 seeds, 10M):** 1 level passed 6/8 (frames to pass 1.6, 2.0, 4.9, 6.6, 6.8,
  8.5M), 4 levels 5/8 (2.1, 6.9, 7.7, 7.8, 9.6M); +20 px/seed, undecided. With power-on (1 level 13/9/14 vs 14/14/15,
  one bad seed; hand had a 9 too) there's no sign the extra levels earn their complexity: removing them.
- **Hand places removed (Dec 3).** Generic places are the defaults (one grid level, the player's world position);
  the "hand" scheme, kits, the outheld weighting, the frontier pool, grid levels, --familiar, and the rejected
  --room-share/--anchor-rooms/--true-world/--credit-better are gone. Reference run unchanged by the deletion (508 saves
  a1edba51e2b4f3d5). Metroid's own place labels live on as metroid.map_place, for grading and the old analysis
  tools only. Missing now: a generic "furthest" save (run_progress.py and playthrough.py read furthest.json, which
  only hand places produced), and a generic pruning rule (every grid save is kept; only records are ever dropped).
  Resuming an old multi-level ("room") archive no longer restarts tries at their cell's exact position.
- **Power-on, 20M frames (seed 3 void: the thinkpad pulled the cleanup mid-test and the old flags failed; quick.py
  now pulls once per host):** generic 15/14; generic without inventory bytes 9/9; game coordinates 16/18. Two
  readings: (1) without the learned inventory bytes generic stalls at 9 rooms: an item pickup doesn't change the
  place, so nothing keeps the saves that hold it apart from the ones that don't. The inventory bytes were doing the
  work, and they are hand knowledge (audit c): the generic defaults now have none, so they inherit this stall. A
  generic "something permanent changed" signal has to replace them. (2) Game coordinates still beat tracked ones
  past the shaft (16-18 vs 14-15), so coordinates aren't fully fixed beyond the first shaft.
- **Which bytes belong in the place? Offline on a kept generic power-on archive (36K saves, 63 screens, one item).**
  Inventory rule (changes on <2% of parent->child edges, one way, never again below): the items byte ranks 19th,
  behind 16 bytes that score perfectly but are junk (sprite slots parked at 240 in all but a handful of saves).
  Future-difference rule (within a screen, does the byte's value explain how far descendants get?): items byte rank
  8453; tops are frame-to-frame bytes. Neither singles out the item: with one pickup in the whole archive there are
  only a few edges to learn from, and the junk bytes change just as rarely. Including all 16 would make 16 copies of
  each spot, mostly for junk.
- **Confirmed on fresh seeds (9-32, shaft, 10M):** generic (1 level, no inventory bytes) 16/24, median pass 4.9M,
  9/24 by 5M; hand 22/24, median 4.2M, 15/24 by 5M. Verdict "worse" (-38 px/seed, 95% -75 to -2). The 5/8 vs 5/8
  tie on seeds 1-8 didn't hold up; MILESTONES corrected. Confound remains: hand ran 100-step tries, generic 50.
- **Button tests vs the Morph Ball (offline, 60 saves with / 60 without, from a generic power-on archive; items
  byte only for grading).** After 90 idle frames to settle, the tests show the power: holding down gives a player
  16 px tall with the ball vs 32 without (median), and down-then-jump moves 0 px with the ball vs -65 px (a jump)
  without (separation 1.5). Per save it's noisy: nearest-neighbour on all 24 features tells them apart 70% of the
  time (62% without the settle step); enemies, ledges and transitions blur single tests. So the signal is there in
  the group medians but not cleanly per save: a detector should compare many saves before and after a candidate
  event (a lineage), not classify one save.
- **"Something unusual happened" as the trigger (offline: 20 replayed routes that hold the Morph Ball; each step
  scored by the rarity of the bytes it changed).** Two lineages. In one (pickup at step 203, 12 routes) the pickup
  is the 2nd or 3rd most unusual step of the route, with 5-23 steps scoring at least half as high in 1-3.6K steps:
  a cheap list of candidates to test. In the other (pickup at step 105, 7 routes) it ranks 43rd-161st and a third of
  all steps score at least half as high: something in that lineage keeps changing rare bytes (deaths or game-over
  loops, likely), so rarity alone drowns. A loose trigger works on clean routes; the input test has to carry the rest.
- **Bisecting routes for when abilities changed (offline, 10 routes ending with the Morph Ball, profile = median
  button-test results over 5 neighbouring saves, a midpoint goes with the closer end):** failed. Every search
  landed near the route's end (e.g. 1716 of 2608, 2134 of 2152) instead of the pickup (203 or 105), using 45-55
  profiles each. The tests measure where the player is (walls, ledges, ceilings shape every move) far more than what
  the player can do, so start and end differ mostly by surroundings. The earlier group comparison worked because
  random spots averaged that out. Capability tests have to be compared at the same spot, or measure the player's own
  body (sprite shape after "down") rather than moves the room constrains.
- **Button tests at the same spot (offline; 2887 of 8460 finest cells hold saves with and without the Morph Ball;
  40 of them, up to 3 saves of each kind, 7 tests of player x/y moves after 90 idle frames, wraparound handled):**
  saves of the same kind differ more (median 233 px summed) than saves of different kinds (172 px); only 11% of
  same-kind pairs give identical results. Same spot does not mean same situation: momentum, facing, animation phase
  and enemies after the idle wait change every move test, swamping the ability. Move-based tests are too noisy to
  read abilities from single states, at one spot or across a route.
- **Group-level ability measures within a screen (offline; 12 screens, 6 saves with and 6 without the Morph Ball
  each; gap = per-feature difference of group means over pooled spread, vs shuffled labels):** button tests (moves)
  gap 1.01 vs 0.40 +- 0.04 shuffled (z 15.6): clear. Random-run reach (8 runs x 60 steps, extents and cells) gap 0.73
  vs 0.51 +- 0.08 (z 2.9): weak at this size. So abilities show in groups compared within the same screen, even
  where single saves are noise; a bisection should compare groups (saves descended from point k vs not), screen by
  screen. Reach may need longer or more runs.
- **Group bisection along routes (offline; 846 tested saves over 28 screens, 30 per screen; at point k: saves whose
  route shares the first k steps vs the rest, button tests compared screen by screen, z against shuffled labels).**
  Doesn't localize the pickup. z is high (12-29) from step 1 on, well before the pickup (106 or 204), and flat
  between: (1) the split separates whole lineages, and lineages differ at the same screen for other reasons too
  (energy, missiles, what they did), so any early split looks like an "ability change"; (2) the archive's saves
  branch off a route at few points (none between steps 68 and 157 here), so a change can only be placed between
  branch points. Coarse placement would be fine (tiers are about which saves, not which step), but (1) is a false
  alarm problem: a detector needs a control (splits that cross no pickup) before it can be trusted.
- **Copies per place (power-on, 20M, 3 seeds, rooms):** default (no inventory bytes) 9/9/9; 4 copies per place
  bucketed by a memory hash 9/9/9; 16 copies 9/9/9; the learned inventory bytes 14/14/15. Random variety per spot
  doesn't keep the item lineage alive. Rejected; the option goes.
- **Why generic stalls at 9 rooms without inventory bytes (power-on, 20M, seed 1, kept run):** the Morph Ball is
  picked up, but the holders never leave its end of the corridor: 72 live saves hold it, all in map rooms x=1-3
  (11K saves without it); rooms 4-9 of the corridor have none. The way back is all places already taken by saves
  without the item and with shorter routes, and a 50-step try can't cross six rooms, so every save the holders make
  on the way is "beaten" and dropped. The item isn't lost to detection; it's lost to the keep rule (shortest route
  wins at a known place).
- **Keep-more instead of place splitting (power-on, 20M, 3 seeds, rooms):** keep-more on the items byte (a spot
  keeps every save no other beats on all counts; no place split) 13/15/15; keep-more on 17 bytes learned from a run's
  own archive by "rare, one-way, unusual value in >= 3 screens" (junk included) 14/14/14; items byte in the place
  14/15/14; none 9/9/9. The keep rule is the mechanism, and junk bytes in it don't hurt. Left: learning the bytes from
  the run itself while it is stalled (there the holders span 2 tracked screens and the >= 3 rule misses the item).
- **Hoarding bytes learned online (power-on, 20M, 3 seeds, rooms):** relearned every 1M frames from the archive
  (hoard.py: rare, one-way, unusual value in >= 2 screens; supplies recomputed, workers resynced) 14/10/13; nothing
  hoarded 9/9/9; keep-more on the items byte 13/15/14. Relearning every 60 s happened once per run on the unit (too
  late: 9/9/10). The learned list changes a lot between relearns (junk bytes come and go); kept as is unless that is
  shown to hurt (Josh). Now the default behaviour: keep_more is always the learned view.
- **Audit (Dec 3, night): learn-keep and gen1.** Confirmed and fixed (next commit): resume dropped every save's
  parent, so after a chunk boundary hoard.learn saw only the new chunk's pairs and an item picked up earlier fell off
  the list (the 9-room mechanism again), and right after resume the list was empty while resumed saves kept old
  supplies; focused chunks learned their own list and merged mismatched supplies; same-length relists read stale
  values; relearning read every save (257K -> 145K fps by 36K saves); zeroed pruned history could revive old places;
  run.py drops stdout, so relearn logs were lost; the settings' --seed overrode run.py's per-chunk seeds. Fix: the
  list only grows (hoard.grown) and is kept in the archive (checkpoint, resume, focus subsets); parents survive
  resume and focus subsets; learning reads a 10K-pair sample; pruned history gets +inf for new bytes; relearn events
  go to metrics.jsonl. gen1 stopped after c00/f00 (15 rooms, 98M frames) and relaunched on the fix without --seed.
  Also noted: the 3 power-on seeds were tuning seeds (learn-keep only shown better than nothing); grow-only lists
  reach ~90 bytes in 4M frames (junk object slots), so watch places per frame in gen1; furthest.json still missing.
- **Code review (Dec 3, night).** Confirmed and fixed: (1) supplies of different lengths at a merge: beats() zips,
  so a shorter and a longer tuple with the same prefix each "beat" the other and the save already there won: a
  focused chunk's saves holding a newly learned byte were turned away at every merge. Resume now recomputes earlier
  rows when a merged run grew the list, and stored supplies of the wrong length are recomputed (merge check: all
  9404 live rows at the list's 79 entries). (2) the in-flight check compared against row 0's length, which goes stale
  once row 0 retires: now the list's own length. (3) contingency passed x_is_scrolled's (value, measured) pair as
  a bool when picking y (no effect on Metroid, whose x is scrolled; would mislead on a game whose x is on screen).
  (4) --keep-more was ignored on a fresh run: now the list's starting point. Open: every list growth still
  decompresses every live save and resyncs workers; gen2's relearn "seconds" will show the cost. gen2 (8a4a3ce) has
  bug 1 at its merges: restarting it on the fix.
- **Only-growing hoard list: rejected.** In gen2 it reached 545 bytes by 27M frames (junk object slots pile up),
  each growth recomputed every save (up to 13 s), the run ran at 106K fps vs 163K and sat at 13 rooms; the power-on
  recheck gave 10/9/9. Back to a relearned list (201db41), keeping the resume fixes (list carried, parents restored,
  all live saves recomputed to the adopted list, in-flight finds checked by the list they used). Resume check (unit,
  8 workers, 3 at once): 10M + resumed 10M gave 10/10/10 rooms vs a single 20M run 13/10/10; lists 31-43 bytes,
  relearns 2-2.6 s. On a seed that reached 13 rooms the items byte was learned at 1M frames and kept (19 of 20
  relearns); 4929 live saves held the Morph Ball, spread over every corridor room and into the shaft (rows 14-15,
  x=11): the item problem is solved there and the run is now limited by the shaft climb. gen3 started on 201db41.
- **gen3, first chunks:** rooms 15 (c00) -> 16 (f00) -> 17 (c01), but relearning ate the run: the list changed at
  every relearn (80/84, 59/59, 49/49), each change recomputing every live save: 218 s, 288 s and 318 s of 600 s
  chunks; speed fell 138K -> 96K -> 79K fps. Worse, the items byte dropped out of 20 of 49 relearns in c01 (and 20
  of 59 in f00), and each time the holders compete with saves without the item again. So wobbling hurts (Josh's
  condition): a byte now joins after being learned 2 relearns in a row and leaves after 5 misses in a row
  (hoard.steadied; streaks kept across resume and focus subsets; test in tests/test_hoard.py). gen3 moves to it at
  its next chunk.
- **Audit (Dec 3, late night).** (a) The streaks didn't fix it: in gen3's c02 the list still changed at 26 of 58
  relearns, relearning still took 303 s of 600, and the items byte was still lost for 5M frames; replaying the
  logged lists, no leave setting keeps it. (b) Cause: learning read only pairs whose child and parent are both still
  live, and a pickup's parent is soon beaten and retired, so the pickup leaves the pool. (c) Regression: deleting grid
  levels dropped the screen from grid places, so room order, focused chunks and discoveries counted 16 px cells as
  rooms (31.5K "rooms" vs 19 real map rooms in c02). (d) gen3's metrics can't say where it stalls (no list of rooms
  held, no furthest save). (e) gen3 at ~291M frames and 19 rooms is far behind hand on rooms per frame. Acted on:
  grid places carry their screen again, with a test (36a4653); the list is now learned from a tally of every kept
  save, counted when it is added (child vs parent, rooms away from the start value), so retired parents still count
  and nothing is sampled; bytes that moved together are listed once (324 of 339 were the title-to-play switch);
  streaks removed. Probe: list 22-48 bytes with the items byte, relearn 0.1-0.24 s (was up to 13 s). Next: power-on
  check, restart the full run on it, the 50- vs 100-step shaft test, a generic furthest save.
- **Tally-learned hoarding, power-on, fresh seeds 4-6 (20M frames, rooms):** 13/14/13, no stall at 9; the run
  seeded with the items byte (then relearned the same way) 9/13/13. Steadier than the relearned-from-live-pairs
  version (14/10/13 and 10/9/9 on tuning seeds). Full run gen4 started on e77f813 (tally, rooms with screens,
  furthest save and rooms held each chunk).
- **Try length on the shaft (fresh seeds 33-40, 10M, thinkpad, current defaults):** 100-step tries 0/8, 50-step
  3/8 (median 6.6M frames), "worse" (-121 px/seed). So the hand-vs-generic gap isn't from generic's shorter tries.
  Note 3/8 is below the 16/24 seen on seeds 9-32 (before tally hoarding); with 8 seeds that may be noise, or the
  hoarded junk bytes splitting shaft saves; worth a paired check of hoarding on vs off on the shaft.
- **Hoarding on vs off on the shaft (seeds 41-48, 10M):** identical runs, 2/8 each (median 5.6M): from the shaft
  save the learned list never changes what is kept, so hoarding isn't why the shaft rate dropped to 2-3/8 from 16/24
  (seeds 9-32, before the tally and the room fix). Checking the same seeds on 201db41 (before the room fix).
  --no-hoard goes. Also fixed: workers now exit when their main process dies (~60 orphans held 30 GB on the unit).
- **Audit (Dec 4, ~01:00).** (a) The hoarding on/off shaft test tested nothing: "--no-hoard" parsed as the negation
  of a "hoard" flag (argparse BooleanOptionalAction), so both arms ran no_hoard=false; that conclusion is void.
  (b) The old-code rerun had two identical arms and used a commit that already hoards: stopped. (c) "hand ran 100-step
  tries" was wrong (fresh24's hand config says 50), so the try-length test chased nothing. (d) The furthest save
  slid back (shortest-route candidates in rooms kept "latest" by cheap records): video stuck at the Morph Ball.
  (e) Relearning cost came back as the archive grew (392 of 622 s in c03; 26 s per change). gen4 progress is real
  but slow: 34 rooms + missiles at 721M frames, 38 at 785M; the shaft took ~330M frames in the run vs ~5-6M from a
  shaft save; hand had 121 rooms at 460M. Acted on: room order now moves only on new map places, the furthest save
  takes the newest saves there, compare refuses arms that resolve to the same settings.
- **The real waste: one corridor seen as many places (offline, gen4 c04, grading labels only).** 3000 sampled live
  map saves cover 34 real map cells under a median 13 tracked screens each, up to 144 for the first corridor's room
  (0,14,3). Of the newest 500 map saves, most are in the first corridor (rooms 14,3-9) and the title screen: the
  search keeps "discovering" known rooms because the dead-reckoned position drifts between routes (each save carries
  its own position, and room changes reset it only approximately). Ordering rooms by map finds can't help while
  this lasts (it picked the corridor too). Next: anchor positions to what the room shows (nametable) at room loads,
  the anchor-rooms idea rejected earlier under the coin-flip conventions, and measure cells per real room again.
- **Room anchoring (power-on, 30M frames, one seed, tracked screens per real map cell, grading labels only):**
  plain 12-14 (median), anchored at the jump 83, anchored after the load settles (3 steps) 30.5. Worse both ways:
  the name table at a load isn't a stable fingerprint (doors, broken blocks and objects are drawn in it), and each
  door gives its own landing scroll. Reverted. The plain number is the problem to explain: within one 30M-frame run,
  with no resume, one real screen already shows up under 12-14 tracked screens, spread on both axes (in gen4 the
  corridor room spans tracked x -2..77 and y -9..0, though the corridor is flat). Next: find which step first splits a
  real spot into two tracked positions (replay pairs of routes to one spot and diff their tracked positions).
- **Why one room showed up as many places: deaths.** Replaying corridor saves' routes (grading labels): the tracked
  position jumps by hundreds to thousands of px exactly where the map reads (0,0) and then the start room: a game over,
  START, and play restarts in the start corridor, a teleport the camera can't follow, so each death left the
  corridor at a new tracked spot. Fix (8c172a9): after START out of an idle screen, the position restarts from the scroll,
  as at the run's start. Same seed and budget (power-on, 30M frames): tracked screens per real map cell, median 12-14
  -> 3 (max 19-24 -> 8); rooms 10-11 -> 17; places 12.5-14K -> 8.9K. At 20M (seeds 4-6) rooms 14/13/13, as before
  (few deaths that early). Room anchoring by name table had been worse (30-83): reverted. Full run gen5 starts on it.
- **Code review (Dec 4).** Fixed: relearning gave all pruned history infinite supplies, so no visit could ever beat a
  pruned place again; now values carry over for bytes still listed (+inf only for new ones). Resuming a checkpoint
  without a tally crashed; now it starts one. Tried and reverted: restarting a respawn's position from its settled
  landing's name table (to keep other areas' entrances off the start corridor's tracked spot) measured worse (7
  tracked screens per real cell, 13 rooms vs 3 and 17, same seed and budget). Open: respawns outside Brinstar share
  the start's tracked spot (count collisions once gen5 dies outside Brinstar); saves made inside the 60-step respawn
  window; old-format "scroll" places would be misread on resume (no format version); --keep-more is overwritten by
  the first relearn; parent state decompressed for every try (~30 us). gen5 moves to b7c48f3 (pruned-history fix).
- **Offline place-map benchmark (Dec 4; checks/places; 150 routes of gen5's archive replayed, 1.08M steps; truth =
  area, map cell, 32 px block, grading only; V-measure):** dead reckoning 32 px V 0.929 (83% purity, 3.5 places per
  spot). Archive-tree WL from pictures: purity 8-36%. Route refinement (two-sided, stretches) up to V 0.84 (background
  name tables + camera moved since the stretch began), 0.83 (5x7 pictures); the full picture splits each spot ~26
  ways before any refinement (sprites, animation). Transition-graph communities (Louvain) up to V 0.80. Loop closure
  by view overlap: no gain. Live graph places screen:W,H,D,N,Q (e352b95): shaft race running on the thinkpad.
- **Audit (Dec 4, ~02:50).** (1) gen5 stalled: 86 -> 89 rooms over ~440M frames, no Bombs or Long Beam, relearning
  again 30-50% of each chunk (the earlier audit's (e), not acted on): stopped (best video, 8.6 min, kept). Relearning
  now waits max(1M, 50 x places) frames (b2bc6ce). (2) The benchmark favours dead reckoning: its truth is the
  player's own 32 px block, which dead reckoning reconstructs, and V weighs a false merge (fatal at the frontier) like
  a false split (linear waste). Better: new-ground recall, false-novelty rate, frontier attention. (3) The graph
  variants were halfway versions (per-route paths, a tree, exact matches, no actions, no pooling): not a disproof of
  Josh's idea. The full version: places as a statistical bisimulation over transitions pooled across the archive,
  action-labelled, from sprite-free background looks, recomputed as a view. (4) The 86-room milestone mixes the
  respawn fix with the room-order and furthest-save changes. Acting on: the exploration metrics, then the full
  statistical-bisimulation prototype offline, then live.
- **Statistical bisimulation, pooled across routes (checks/places/bisim.py; gen5 c04, 150 routes, 1.16M steps;
  sprite-free background look from the name tables, 8x6 blocks of the visible tiles' most common tile).** At the map
  cell level graph places match dead reckoning: V cell 0.668-0.673 (stretch bisimulation, judged by where you go next)
  vs 0.671 (dead reckoning 32 px) and 0.701 (64 px). At the player's 32 px spot they trail: V 0.85 with the on-screen
  spot added vs 0.92; recall of new real spots 34-36% vs 57%. Step-level bisimulation (next look per action) barely
  splits (1255 looks -> 2091 states); stretch-level a little more (-> 1792-2349). 98% of steps are in looks seen in
  more than one real cell, mostly one dominant cell plus truth flicker, but generic looks (blank screens, plain
  pillars: one or two tile kinds) span up to 38 cells: the summary (most common tile per block) is too coarse there,
  and no amount of refinement splits two rooms whose next looks agree. Not a disproof: next is a finer sprite-free look
  (every visible tile, or 16x15 blocks) with longer futures (k next distinct looks). The frontier metric needs archive
  time, not replay order (every replay starts at power-on): fix before using it.
- **Finer sprite-free looks and the live race (Dec 4, early morning).** Offline on a fresh 80M-frame power-on archive
  (467K steps, 17 real cells): stretch bisimulation over a medium look (visible tiles in 2x2 blocks) beats dead
  reckoning at the room level (V cell 0.605 vs 0.556 at 32 px, 0.590 at 64 px) and trails at the player's spot (V 0.75,
  0.83 with the on-screen spot, vs 0.91; recall of new spots 56% vs 64%; false new 85% vs 66%). Adding the camera's
  move inside a stretch didn't help (V spot 0.81). Live, screen:5,7,3,N,Q places made no shaft progress at all (0 for
  11 runs, dead reckoning 4/7): the search leaves for the first corridor, whose rooms each look new, while the shaft's
  repeating pillars cycle through a few pictures, so climbing looks like going nowhere (and the camera count reset at
  each picture change; fixed to count from the last room load, 6cd1e6b, still drawn to the corridor in a 2M probe).
  The general lesson: places from pictures call visually varied areas new and repetitive ones old, the opposite of
  what a uniform shaft needs. Not exhaustively disproven: the room-level identity is real; what's missing is a
  within-room measure that isn't dead reckoning, and attention that doesn't follow visual variety.
- **Loop closure at room loads, offline (checks/places/anchor_sim.py; 100 routes of a fresh power-on archive):**
  after a camera jump settles, the sprite-free look of the screen is looked up in a table; a known look snaps the
  position back to where it was first seen. Plain dead reckoning: 929 places, 3.78 places per real spot, recall 62.7%,
  false new 67.3%. With loop closure (any look resolution): 762 places, 3.17 per spot, recall 64.1%, false new 59.2%;
  V spot 0.906 vs 0.910. ~810 snaps. A modest, real gain: a human recognises a room on entering it. Live needs one
  table shared by all workers (first sighting wins), or each worker drifts its own way.
- **Loop closure live (--loop-close, c76cc1b; power-on, 40M frames, seeds 4-7, rooms):** plain 14/14/14/14, loop
  closure 14/16/15/15. A small gain at this budget, where deaths and room loads are still few. Next to it: a
  "frontier" attention pool (grid saves next to a cell no save reached; aa53ce9), which in a 3M probe found 0.21 new
  places per try vs 0.13 for the map pool and took the largest learned share. Research leads (agent): Mappy/MappyLand
  (NES mapping by name tables, rooms stitched, look-alike rooms only suggested for merging), clone-structured
  cognitive graphs (positions in repeating stretches learned from action-labelled transitions), Go-Explore's
  self-tuning cell grain, BeBold (novelty as the jump from seen to unseen ground).
- **Frontier pool (power-on, 40M frames, seeds 4-7, rooms):** frontier pool 21/17/14/16 (median 17), frontier + loop
  closure 17/17/17/16 (median 17), plain 14/14/14/14, loop closure alone 14/16/15/15. The edge-of-the-map pool is the
  bigger lever; with loop closure it is steadier. Next: 120M frames, plain vs both, to see past the first shaft.
- **Audit (Dec 4, ~05:00).** (a) The 120M race reuses seeds 4-5 (frontier's best at 40M): biased; next races use fresh
  seeds 8+. (b) No control for "one more pool": added --placebo-pool (as many random grid saves). (c) quick.py deleted
  each run's metrics: now kept (~/quick-metrics, KB each). (d) At 40M "rooms" is nearly pass/fail on one wall
  (plain 14x4): frontier 3/4 past it, frontier+lc 4/4, plain 0/4: suggestive, thin; which extra rooms is unchecked.
  (f) The kit pool ranked ties by row order (a recency pool): fixed with average ranks. (g) Frontier: walls stay
  "frontier" forever; at full scale a per-save frontier diluted before (the deleted layer frontier gave Kraid's door
  0.05%); cell size was hard-coded: now from the scheme. (i) Loop closure can merge look-alike rooms (first sighting
  wins), unmeasured. The quick bench didn't predict the respawn fix's full-run effect (14/13/13 at 20M, 19 -> 86 rooms
  in the full run). Challenge worth testing: the stall at 89 rooms is kit and exits, not map coverage; a human's
  frontier is exits not yet taken with the best kit. Next: placebo vs frontier on fresh seeds, wrong-snap count offline.
- **120M frames from power-on (seeds 4-5, before the code-review fixes):** plain 80 and 17 rooms, frontier + loop
  closure 19 and 63. Bimodal: a run either gets up the first shaft and spreads (63-80) or stalls below it (17-19), so
  rooms at a fixed budget can't rank these. New wall shaft-from-start (power-on up the first shaft to row 10) scores
  frames to get there instead; racing plain vs frontier pool vs placebo pool on 12 fresh seeds (8-19).
- **Code review (Dec 4, early morning).** Fixed (693b494): loop closure ran before the step's move (counted it twice)
  and before the respawn override (respawns overwrote snaps), unlike the offline sim; workers kept their own losing
  anchors (now adopt the main process's); relearning on resume waited ~50 frames per place again (now at once); the
  frontier compared whole place keys incl. extras (now cells, from a reached-cells set: O(1), no 0.7 s scans); the kit
  pool took every save when all tie (now skipped). Open: `since` loses its remainder per save (graph places), the
  background look picks the wrong name table at x=0,y=240, communities.py is broken. So the live loop-closure numbers
  so far (14/16/15/15, the 120M pair) ran the buggy version.
- **Stitched screenshot map (Josh's idea; checks/places/stitch.py; same 150 routes, 467K steps):** frames registered
  into mosaics by tile numbers (sprite-free, colour-free), tiles written only where the mosaic is empty, any move over
  16 px handled as a jump placed at the nearest good fit. One piece holds almost the whole map; 251 tiny pieces are
  death and game-over screens; 2.5% of frames blank and dropped; deaths snap back onto the start. Scores, 32 px:
  stitched 851 places, V spot 0.919, V cell 0.553, 2.91 places per real spot, recall 57.5%, false new 65.6%; dead
  reckoning 951, 0.909, 0.556, 3.80, 63.5%, 65.9%. So a true map can be built from screenshots, and it makes places
  more consistent (2.91 vs 3.80 per spot), but it loses 6 points of recall and isn't better per room. Loop closure at
  room loads gets most of the consistency (3.17) far more simply, so that is what's live (--loop-close).
- **Loop-closure snaps onto another real room (anchor_sim, 100 routes):** 206-335 of ~810 snaps land on a look first
  seen in a different real map cell (full window 206, medium 224, coarse 335). Adding the room left behind to the key
  (one step of graph context) doesn't change it (218), so many of these are probably the truth's own flicker at
  room boundaries (the map cell byte changes a step off the screen), not wrong merges; unverified.
- **Power-on to the first shaft's top (shaft-from-start, 40M cap, fresh seeds 8-19, 1 worker):** plain 2/12 (24, 27M
  frames), frontier pool 3/12 (23-25M), placebo pool 4/12 (21-39M): no difference worth having either way. The 40M
  rooms gain (17 vs 14) was "one more pool" or noise, not the edge of the map. Getting up that shaft is the gate: most
  seeds don't within 40M.
- **The shaft-climb bench starts from a dying Samus.** cache/shaft-r13.state is in play mode 3, goes to 9 and then 4
  (GAME_OVER) within ~30 idle steps; jumping changes nothing first. So every "shaft climb" race measured surviving or
  respawning at the start and walking back, which is why 94% of tries went off the shaft. From a healthy save at the
  shaft's foot (cache/shaft-foot.state, from a power-on archive: column 11 row 14, still playing after 60 idle steps),
  one random try climbs >= 240 px 75% of the time (explorer's button style), 82-94% with shorter holds (keep 0.70: 94%,
  mean 498 px). Climbing the first shaft is easy; the old wall was the death. (checks/climb_tries.py)
- **Old shaft bench (dying start), fresh seeds 20-35, 10M:** frontier pool 11/16 (median 6.2M), loop closure 9/16
  (5.8M), plain 8/16 (6.9M): undecided. What it measures is respawning at the start and coming back, not climbing.
- **Audit (Dec 4, ~07:00).** The live races ran on the wrong wall (shaft-climb, which generic already passed most of
  the time) and pass counts of 2-4/12 can't rank anything; give every wall a continuous score. The 94% off-shaft share
  was a raw share (it follows the save count); then the dying-start finding above explained it. room-pool is a weaker
  retest of the rejected room-share (one pool, not all weights; now ~3 ghost screens per room instead of 12-14), and
  "new places per try" rewards pools that split sparse screens: stopped its race. The full game's real blocker is
  gen5's stall at 87-89 rooms without Bombs or Long Beam, not the shaft. Ideas: separate "which save" from "what a try
  does" (done: climb_tries), repeat the move that just worked (a child replays its parent's buttons), frontier cells
  that look passable rather than any unreached cell.
- **A power-on run, 30M frames (seed 9, 10 workers, grading labels):** 18 map cells; most saves in the first corridor
  (row 14); column 11 reached at rows 9-15 (55 saves at row 9, 32 of them still playing after 60 idle steps). So the
  first shaft is climbed by 30M here; the earlier "2-4 of 12 in 40M" was with 1 worker per run, the same frames.
- **Healthy shaft foot vs the gate (power-on runs, 30M, grading labels):** seed 10 reached column 11 rows 12-15 only;
  of its 141 saves at row 12, 32 were still playing after 60 idle steps: enemies in the shaft kill low-energy Samus,
  and deaths send lineages back to the start. Hypotheses raced from power-on to the shaft top (shaft-from-start,
  height score, 40M, 4 workers, fresh seeds 60-67): plain 4/8 (22-31M), evolving hold lengths (--evolve-holds) 3/8
  (+42 px/seed, undecided), holds + survival weighting (--survival: saves whose tries die cool) 2/8 (-78, undecided).
  Nothing separable from noise at 8 seeds.
- **Correction (audit, Dec 4 ~08:30): the shaft height measure was broken.** Height = map row * 240 + Samus's y,
  but the map row (0x4F) follows the camera's scroll: near the vertical scroll's wrap it drops a row or two within a
  couple of steps while Samus moves ~26 px. So "one try climbs >= 240 px 75-94% of the time" was this artifact: the
  audit's probe found every try back at the shaft foot once settled. The --evolve-holds motivation and the
  shaft-from-start height scores (+42/-78 px) rest on it too. Fixed (97b1a96): heights ignore saves within 16 px of
  the wrap; climb_tries scores where a try leaves Samus once settled. Deleted as no better than plain or the placebo:
  --frontier-pool, --placebo-pool, --room-pool, --survival, --evolve-holds. Kept for one test each: --kit-pool (from
  gen6's stall), --loop-close (fixed version, fresh seeds), --replay-share (race running).
- **Climbing tries, measured right (checks/climb_tries.py; healthy shaft foot; 600 tries per style; height by the
  tracked camera plus screen y, read once Samus settles):** a try ends >= 64 px higher (a ledge up) 3.8% of the time
  with the explorer's holds (keep 0.90-0.99), 4.5% with 100 steps or keep 0.97, 2.7% with keep 0.90, 0.7% with keep
  0.70; none gains 240 px; on average a try ends 20-43 px lower. So climbing is hard per try and long holds help,
  the reverse of the broken measure's story. One ledge per ~25 tries; the shaft needs many in a row.
- **Replaying the parent's try (--replay-share 0.5; power-on to the shaft top, fresh seeds 70-77, 3 workers):**
  1/8 vs plain 2/8 (-27 px/seed, undecided): no gain; deleted. gen6 meanwhile: 74 -> 90 -> 94 -> 95 rooms over its
  first four chunks, Morph Ball only: slowing toward a stall like gen5's.
- **Code review (Dec 4, morning).** Defaults unchanged (refcheck identical at HEAD and at gen6's 3c1b470; deletions
  clean). Fixed: the kit pool could come out empty when 10%+ of saves tie at the top, still get a share, and crash the
  choice (now >= and skipped when empty); evolving-hold leftovers removed. Confirmed by probe: the shaft height fix
  doesn't hold: the map row flips by one or two rows even mid-band (~22% of readings with the scroll 16-223), so the
  shaft walls' pass tests (<= row 10 / 12) and their height scores still include false gains, and shaft-foot is read
  unsettled (~300 px off). Treat every shaft-from-start and shaft-climb number as suspect; use rooms reached and full
  runs until a steady truth exists (tracked camera height, as climb_tries now uses). anchor_sim's wrong-room count
  is inflated by the same flipping row.
- **Audit (Dec 4, ~11:00).** Top points: (1) gen5/gen6 stall because hoarding lost spendables: hoard.py only took
  bytes that go up and stay, so missiles and energy were never kept ("here with missiles" = "here without"), the
  Nov 24 wall again. (2) The kit pool ranks saves on ~65 mostly-junk bytes, so at the stall it's a placebo; a pool
  per hoarded byte would be the real test. (3) Shaft heights: the map row flips mid-screen (95 jumps on a real
  climb; tracked camera: 0); retire the shaft walls as gates. Also: a resumed fork appends to the source run's
  store (two forks at once can corrupt each other silently), and gen6's speed fell from 189K to 57K frames/s.
  Acting on: (1) now; the shaft walls are retired as gates (rooms and full runs instead); forks wait on a store
  copy. Not yet: per-byte pools (after (1) is measured), the frame-rate fall.
- **gen6 at its stall (c07, 757K saves, 101 rooms by label):** all 114 saves in the Long Beam red-door room hold 0
  missiles and 0 missile capacity, while ~13% of all saves hold 5+. Confirmed: the lineages with missiles never
  reach the door. gen6 stopped at 99 rooms (8 chunks, ~500M frames); its c07/f07 are kept.
- **Learning spendables (gen6's saves, 60K parent -> child pairs):** "drops at least twice as often as it rises,
  changes on <= 10% of steps" passes 442 bytes; adding "nearly all its changes are small steps (<= 16)" leaves 20,
  among them missiles and energy (tens) and enemy-health slots (0x500 + 16k). spendables.py on random play from
  the same saves ranks missiles 3rd of 212 but misses energy. Adopted the tally rule (40e3e90): the tally now counts
  small steps. gen7 = gen6's settings with it, from power-on; the watcher stops it if 15+ rooms behind gen6.
- **Loop closure, fixed version, live (power-on, 40M frames, fresh seeds 80-87, thinkpad):** rooms median 15
  [16,15,14,14,15,16,15,15] vs plain 16 [18,15,18,16,17,15,15,14]. No gain; deleted from the explorer (the offline
  tools in checks/places keep looks.py). Of tonight's options only --kit-pool remains, for the per-byte pool test.
- **Old vs new hoard rule (power-on, 100M frames, 4 workers, seeds 1-2):** old (2bfb28d) 19, 19 rooms; new
  (4e9748d, spendables) 57, 19. gen7's 17 rooms after its first chunk was the shaft coin flip, not the rule; the rule
  stays. Neither reached missiles by 100M frames at 4 workers.
- **Fork bench (forkbench.py, 21c7eb7):** a snapshot of an archive just before a hard spot; forks resume it with an
  arm's options and are scored by frames until 5 rooms the snapshot never held (forks that don't get there count
  as "more than the budget"); arms compare by rate. First snapshot: shaft-stuck = gen7/c00 (17 rooms, stuck below
  the first shaft). One 5M-frame fork: 87 s on 4 workers.
- **Nudge and wait (Josh's idea; checks/nudge_check.py, 8 saves):** from a settled save, twin A sits still 43 steps,
  twin B presses a button 3 steps then sits still 40; the emulator is deterministic (still twins identical), so
  every difference is the nudge's doing. Left/right move the same bytes by ~11-13 with opposite signs in most saves:
  782 (Samus x, what contingency finds), 8 and 9 (copies), 81 (the camera's x). A jump changes no height byte for
  good (she lands where she was), so the vertical axis needs a nudge that leaves her elsewhere (onto a ledge, down a
  hole). Also changed for good: facing (785, +-64), byte 24 after any press (likely the random generator mixing in
  input), and in rooms whose enemies react (Ridley, a tunnel, Tourian) 150-260 bytes diverge. Two saves showed nothing
  (mid-transition). Use: confirms position bytes cheaply; a "caused by me" filter when it keeps only bytes that move
  consistently with the nudge.
- **What records chase (checks/record_bytes_check.py, gen7/c00):** record saves got 19% of all tries (34K of 184K;
  632 bytes). For the 25 bytes with the most tries, twins from record saves (one still 40 steps, one nudged then
  still): 51% of record tries went to bytes that change on their own while Samus stands still (0x6xx, 0x4xx object
  slots, 0x2c), none clearly to bytes a nudge changes, 15% to bytes that rarely change either way. So ~10% of all
  tries chase clock ticks. Candidate filter (one general rule): a record's byte must not change on its own while
  standing still; the same rule could mask screen tiles and hoard junk. Queued for a fork-bench race.
- **Places hint, offline (subagent; branch places-hint fa2a083; 150 routes, 467K steps, graphsrc archive):**
  - Why the map row "flips": the map bytes name the room at the camera's leading edge in its last direction of
    travel (rooms load ahead). Steady truth: the tracked camera within each stretch between jumps, placed by a vote of
    that stretch's map bytes. Against it plain dead reckoning has 2.48 places per real spot (not 3.80).
  - Loop closure's wrong snaps (257 of 1,111) come from the door-transition screen, which looks the same in four
    rooms. Gating fixes it: snap only when the look was seen in just one place so far AND the dead-reckoned position
    is within one screen: 1 wrong snap of 721; places per spot 2.48 -> 1.98, false new 57% -> 47%, recall 57% -> 59%.
  - Masking tiles that change under a still camera did nothing here (9 of 78 tile kinds, all door drawing; the
    archive never left early Brinstar). Not worth a live test yet.
  - Next: the gated hint on the fork bench (offline gains have not carried over live before).
- **Fork bench base rate, shaft-stuck snapshot (gen7/c00):** 0 of 10 forks got 5 new rooms in 20M frames. That
  archive is too stuck to measure anything; replaced by four pre-shaft snapshots (fresh runs to 50M frames, seeds
  11-14, 4 workers), which forks rotate across.
- **Cheap "bad" filters (subagent; scripts in checks/bad/, run as python checks/bad/<name>.py):**
  - Deaf saves (nudging left/right/jump/fire changes nothing 20 steps on, beyond 2 bytes of slack): 30% of
    gen7/c00's saves (7% of tries), 34% of gen6/c07's (16% of tries); mostly the game-over screen; 79% of gen6's deaf
    saves are records (game-over screens kept as records).
  - Doomed saves (deaf after standing still 60 steps): 24% of gen7's saves with 35% of tries; 34% of gen6's with 42%.
    From doomed saves 83-85% of 50-step tries die (57-58% of saves: every try dies); from fine saves 13-25%. Median
    energy 4-6 in both groups. But 32% of saves with Kraid hurt are doomed: weight down, never drop.
  - Together deaf + doomed take 58% of gen6's stalled tries.
  - Clutter records (byte changes 2+ times standing still after a 30-step settle, at most of 6 saves in the room):
    46% of the busiest record measures' tries; Kraid's HP (0x40B) never changes standing still and a shot in flight
    lands inside the settle window: kept.
  - Research: the twin test is the exact, cheap version of what noisy-TV fixes (inverse dynamics, AC-State)
    estimate; it works because the emulator is deterministic and reloadable.
  - Next: race "does input still do anything after 60 steps of standing still?" (deaf: don't keep; doomed: weight
    ~0.3) on the fork bench, then the clutter-record filter.
- **Fork bench, pre-shaft snapshots (four fresh runs to 50M frames, 4 workers, 15-17 rooms each; arms plain,
  copy of plain, gated loop closure, --check-saves):** 0 of 10 forks got 5 new rooms within 25M frames (snapshots
  12, 13, 14). Stopped. With the stuck gen7 snapshot that makes 0 of 20: below the shaft, getting through is rarer
  than once per ~250M fork frames, so this bench can't compare arms yet. An autopsy agent is finding what they're
  stuck on.
- **Shaft autopsy (subagent; checks/autopsy_shaft/; four pre-shaft snapshots + gen7/c00):** none is stuck at one
  wall: each is partway up the first shaft (true tops 319-1487 px by tracked camera, replayed from power-on; gen6
  left the shaft at ~1663 px). Climbing is a chain of rare small gains, broken three ways:
  - Attention: 0.3-0.8% of tries go to saves within 120 px of the top; 22-31% go to dead saves (40-47% of live saves
    are on the game-over screen or dying after 60 idle steps) and 53-61% to the long-finished first corridor.
  - Health: the top saves hold 1-8 energy (one hit kills). Energy (263) was in no learned hoard list: it changes on
    10.5-13% of steps here, just over my 10% spendable cap (tuned on gen6's 9.5%). With energy set to 30, tries from
    the top die 0-2% instead of 17-86%.
  - Rise: 0-3% of tries from the top end above the archive's best; ~450 top tries per 25M-frame fork => 0 of 20
    forks through is expected. Gen6 went through on a lineage that kept gaining energy (1 -> 6 -> 11 -> 16) from
    shaft enemies.
  - Gains are not invisible to places (a new top lands in a new 16 px cell); a healthier visit to a known cell is,
    since beats() compares path length only when nothing's hoarded. Even settled map rows are off by a room here:
    read heights, not rows. Newest saves are mostly in the corridor, so recency points the wrong way.
  - Acted on: dropped the spendable rate cap (energy now learned in all five tallies; +3-5 bytes only).
- **Audit (Dec 4, ~13:00).** Top points: (1) the bench's 0/20 doesn't fault the bench; the spot is rare (~1 shaft
  pass per 350M frames from power-on), so telling 2x apart there costs hours per arm; fork instead from rungs along
  a route known to pass, keeping the rung where plain passes ~half the time in a few M frames. (2) The hoard rule
  never listed energy live (10.5% change rate vs a 0.10 cap) and lists ~10 sprite-buffer bytes; nothing has checked
  it at the red door. (3) --check-saves judged deafness before waiting (a jingle or door scroll looks dead forever)
  and cost 1.5-4 tries per save under a frame budget. Also: the gated loop-closure rule may fade to nothing as drift
  marks looks untrusted; races launched before a base-rate check twice (guard: calibrate first); experiment options
  threaded through a 10-item task tuple. Acted on: energy cap dropped (d6ed5fd); --check-saves waits first, stops at
  the first nudge heard, checks on a save's second try; rungs added to forkbench (4 rungs on gen6's shaft route,
  steps 1900-2760), calibrating now. Not yet: the red-door fork (old vs new rule from gen6/f07), a Task dataclass.
- **Speed late in a run (subagent; py-spy on the thinkpad, gen6 metrics):** two causes. (1) Each hoard-list change
  freezes the run 35-45 s (every live save recomputed, every worker resynced), and the list flip-flopped (the same
  ~12 bytes left and rejoined), costing 25-30% of gen6's big chunks; between relearns the run held 190-260K fps.
  (2) c07's slow slide (260K -> 19K fps, workers idle) with no relearn: likely the chain pressed against its memory
  cap (a worker's copy of supplies cost ~3.6 KB per live save, ~2 GB per worker at gen6's size; the scope peaked at
  43G). Not proven; read the scope's memory.events / memory.pressure on the next big run. Merged (speed-late,
  behaviour unchanged): faster supplies (30 -> 2-7 us), worker tables 3.6 -> 1.05 KB a visit, drop-only list changes
  without reading states, fast Column reads. Changed behaviour: relearn every max(1M, 250 x places) frames, not
  50 x places (refcheck unaffected: the 1M floor rules there).
- **Code review (Dec 4, afternoon; 2bfb28d..eb561bf).** Defaults unchanged (refcheck); nothing invalidates the
  energy race (the unit's code lacks speed-late, which changes no results). Fixed: the fork store copy fired on every
  chain chunk whose store had been compacted (now only with --own-store, which forkbench passes); a crashed fork now
  raises instead of counting as not through; tallies from before small-step counts resumed into a KeyError (merged()
  fills zeros; test added); save checks count the steps they ran. Forks now log the rooms they found (a rung's
  "new" rooms could come from wandering back down into side rooms the route never entered). Open: a save can be
  checked twice under prefetch; verdicts aren't checkpointed; a worker can briefly re-trust an ambiguous look.
- **Macros are off** (default empty since the de-Metroid cleanup: they were mined from earlier runs' archives).
  Tries press held buttons with inherited, evolving odds. Candidate: mine macros inside the run from its own
  successful tries (no outside knowledge); queued for the rung bench.
- **Energy hoarded, power-on to ~100M frames (d6ed5fd/ed45750, 4 workers, seeds 3-6):** energy (263) was on the
  learned list in ~99% of relearns, yet rooms 19, 15, 16, 17: none climbed the first shaft (earlier, same setup
  without it: 19, 19, 57, 19). Healthier saves alone don't fix the shaft; the autopsy's attention (<1% of tries near
  the top) and slow rise remain. Rule kept (it is the general rule without an arbitrary cap).
- **Why rung forks never left the shaft (autopsy follow-up; checks/autopsy_shaft/{exit_route,rung_tries,jump_probe}.py):**
  gen6's exit from rung 2760 (deterministic replay): walk left, jump onto a small LEFT ledge (2770-2782), wait firing
  up ~25 steps (an enemy), running jump right onto the MIDDLE ledge (2807-2816), fire at its crawler, jump onto the
  DOOR ledge (2853-2860), run right firing: the blue door opens (2887). From the rung, tries stand on the left ledge
  0.1-0.2% of the time (died 17%, fell 46%); left -> middle 3-5%; middle -> door ledge 10%; door ledge -> through
  10-40%. The left -> middle jump depends on timing (too early hits an enemy; a ~20-step hold lands). Energy 30
  removes deaths but not the climb rates. A fresh fork's archive rewards falling (everything below is new), and
  --check-saves would mark the middle ledge "doomed" (idling there gets killed): wrong here.
  - Bench: rung 2806 (on the left ledge), event = enter the room past the door (1 new room; (0,6,11), (0,5,11)
    added as known: the map row flickers there on the door ledge). Plain: 4 of 4 within 5M (0.12, 1.0, 3.9, 4.6M).
  - Ideas: seed rung forks with the route's saves (falling not new); don't call a save doomed while it stands on
    ground no save reached; make sure tries can hold a button ~20 steps.
- **First rung race (rung 2806, event: enter the room past the door, 3M frames, 4 workers, 8 forks per arm):**
  plain 5/8 (times 0.1-2.9M), copy of plain 5/8 (x1.45, 95% 0.45-4.7), gated loop closure 5/8 (x1.29), --check-saves
  5/8 (x1.16). The bench works (plain ~50%, the copy even) but 8 forks only show ~3x effects; 2x needs ~24 per arm
  (~45 min a race on the unit). Neither option shows an effect here.
- **Rung race 2 (rung 2806, 24 forks per arm, 3M frames, 37edf34):** plain 17/24 (54 per 100M frames); --check-saves
  with "doomed only if every short future dies" 12/24 (x0.44, 95% 0.21-0.90: worse); --mine-macros (mined every
  500K frames from the fork's own successful tries) 14/24 (x0.54, 95% 0.27-1.08). The check's frames cost more than
  its judgments save near the shaft top; a fresh fork's early successes are mostly falls, so its macros learn to
  fall. Both deleted (ACK.md). The first attempt at this race ran on stale code (the unit's pull failed silently on
  untracked files); remote races now assert the expected commit.
- **Reflex check (subagent; checks/reflex/; Josh's "jump when an enemy is near" idea):** from rungs 2760/2806/2850,
  20K uniform tries each to learn tables, 4K separate tries to test them. Flat good-try button odds (no situation):
  0.7% -> 2.8%, 3.8% -> 53%, 11% -> 45% success (4x, 14x, 4x over uniform). Odds per situation (nearest sprite's
  side/distance, airborne; 26 situations) on top: +0% / +4 points (~1.08x, real: 3 of 3 checks) / +0%. The situation
  explains ~6% of good tries' button choice at 2806, ~3% at 2850, none at 2760; "jump when something is near on the
  ground" shows (1.5x). Caveats: Samus's own shots counted as sprites; "near" may stand for "at the ledge".
- **Lineage button odds do sharpen (checks/style_sharpness.py):** saves' inherited styles, 20K sampled: top action's
  share median 47% (gen6/c07), 29% (gen7/c00), 27% (pre/s13) vs 2.5% uniform; entropy 2.2 / 3.4 / 3.5 bits vs 5.3.
  So lineage odds already learn what the flat good-try table does; the reflex adds ~8% at best. Button choice isn't
  the shaft's bottleneck: timed jumps, one-hit enemies and attention (<1% of tries near the top) are. Not built.
- **Attention screen, offline (checks/attention_check.py, attention_shapes.py; seconds each):** the chance the next
  try starts within 120 px of a stuck snapshot's highest save (autopsy heights), from the real pools and merit.
  Plain: 0.49% / 2.35% / 0.36% (pre-shaft-13 / -11 / shaft-stuck). --room-yield: 0.38 / 3.83 / 0.47%. Weighting by
  route length (any power or rank): no better or worse (long routes are wanderers and deaths). Edge of the map
  (a side cell nobody reached): 0.69 / 10.7 / 0.63%; freshness of the cell (first reached late) ^4: 0.68 / 8.6 /
  0.85%; both: 0.55 / 19 / 0.59%. No simple save feature reliably singles out the climb's top; with ~180K saves and
  66 at the top, attention spread over cells gives the frontier ~1% whatever the per-save shape. Powered-on runs to
  100M with --room-yield were stopped in favour of this screen.
- **--room-yield on rung 2806 (24 forks, a21a3c6):** 14/24 vs plain 17/24 earlier (x1.10, 95% 0.54-2.25): no effect,
  as the offline screen said. Deleted.
- **--depth P (depth over breadth, Josh):** a worker whose try found a new place tries next, with chance P, from the
  newest save that try found; a try that finds nothing ends the chain. Smoke (power-on, 1 min, P 0.8): chained tries
  found 1.47 new places per try vs 0.17 for tries chosen from the archive.
- **--depth on rung 2806 (c881401, 12 forks per arm, thinkpad):** plain 8/12, depth 0.5 8/12 (x0.89), depth 0.9
  3/12 (x0.30, 95% 0.09-1.05). Suspect the bench, not the idea (Josh's prior): a rung fork is a fresh run from one
  state, so every fall below is "new" and chains follow Samus down. The fair test is the pre-shaft snapshot race
  (archives already hold everything below), running on the unit. Patience race (50/200/1000) running on the rung.
- **Audit (Dec 4, ~22:00).** Top points: (1) the first --depth was broken: a failed coin flip ended the chain (at
  P 0.9 chains lasted ~10 tries, so patience 50/200/1000 couldn't differ), records counted as new ground and became
  short-lived heads, other tries hijacked chains, a beaten head ended its chain, "better" never extended one. Its
  results (rung 2806: 0.5 ~ plain, 0.9 3/12 vs 8/12, inside noise; pre-shaft 0/8 for every arm incl. plain) say
  nothing about depth-first. (2) A race was again launched before a base-rate check (pre-shaft 0/8 for plain too).
  (3) Fair benches: the rung with the past filled in, or pre-shaft snapshots scored by a ladder (new 16 px steps
  above the snapshot's top). Acted on: chains rewritten (chains.py, tested: own map finds tried least-tried first;
  only chain tries change it; coin failures don't end it; better counts; per-chain stats in metrics); the ladder
  score (8c84c0a), calibrated first: plain climbs 0/0/3/6 steps in 10M frames. Thinkpad patience race stopped
  (invalid). Not yet: the rung with the past filled in (dead-reckoned coordinates differ between runs).
- **Viewer first look (branch viewer; checks still to do):** in pre-shaft-13 the start corridor exists twice,
  ~480 px apart vertically (two screen heights): the explorer thinks there are two entrance halls, and most tries go
  to the two copies. Busiest cells sit at door spots (x = 512, 768, 1024); one door cell holds 15,126 saves, mostly
  retired records. 26% of live saves are game-over saves. Next (after the SQLite facts work, Josh): autopsy the split
  (the first save of the second copy, the try that made it, replayed: death/respawn, door, or scroll wrap?), fix at
  the source if it's one moment, else re-test the gated --loop-close on "one corridor or two" in the viewer.
- **Depth chains vs fake novelty (8c84c0a, interim race + chainprobe):** ladder so far: plain 0,0,0,0,0,1,3,3,6,9,11
  (11 forks); depth 0.5/patience 200: 0,0,0,0,1,5; depth 1 (patience 200 or 1000): all 0 (12 forks). Depth-1 logs:
  0 chains ended, each chain ~9,800 tries holding 6,500-8,300 places (a chain keeps every map find as a head: a
  second breadth search), the archive got 9-14 tries, 2,800-5,000 "new" places per fork. A depth-1 fork kept
  (runs/chainprobe, 5M frames from pre-shaft-13): 23,794 places not in the snapshot, 20,526 of them scroll places in
  cells the snapshot never had, all in the start corridor (map row 14, cols 1-10). Corridor saves by dead-reckoned y:
  snapshot -720/-480/-240/0 (100/2278/993/3623), fork adds +240 (7608): the corridor exists as up to five copies one
  screen apart; drift comes in whole-screen jumps and manufactures endless novelty, which depth amplified (and which
  likely draws plain's tries to the corridor too). Next: find the jump's cause; Josh's retroactive "same place"
  merge (matching screens plus matching neighbouring screens, rare pass, merge = recompute the view); depth chains
  as a front (last few finds), not a pile.
- **Two tracking bugs (merge study, branch merge-study, checks/merge/; fixed in 3f8315e):** replaying the route tree
  from power-on with both fixed puts every corridor save on one camera height (6,354/6,354 in pre-shaft-13, 20,759/
  20,764 in chainprobe); before, only ~46% of live saves sat at their true position, off by whole shifts. (A) Falls
  move the camera 17-20 px a step; any move over CUT = 16 px counted as a room load and lost 16 px: all the lower
  copies. (B) The respawn window (60 steps) ended on the game-over menu (START to play took ~112 steps here), and a save
  kept on the menu carried the menu's scroll (y 433) into later tries: copies ~430 px off; depth chains, always
  following the newest find, bred them. Fixes: CUT 32; after an idle START the position follows the scroll until the
  camera's first smooth move (cap 200 steps) and nothing is kept meanwhile. Fresh 20M-frame run, seed 5: corridor saves
  off their true screen 2,678/31,921 (8.4%) old -> 282/27,613 (1.0%) new; rooms 14 vs 15. Reference run now "478
  saves 28ea9547e3dec3a6". Caveat: climb_tries' tracked height and the fork ladder used the same moved(): heights
  before this fix may be inflated by fall losses (shaft autopsy tops 319-1487 px).
  - Josh's retroactive "same place" merge tested offline: exact screen match + >= 3 agreeing neighbouring screens
    within 2 hops and none disagreeing: 0 wrong merges, but joins only 1-2 copies; the shaft repeats every 240 px so
    it needs a periodicity guard. Kept as the rare safety-net pass for later (plugs in as a per-lineage offset view).
- **Fixed-tracking snapshots (21c50da; power-on to 50M frames, 4 workers, seeds 21-24):** rooms 16, 56, 18, 17: one of
  four already past the first shaft by 50M (old tracking: 0 of 4, 15-17 rooms). Plain's ladder from the three stuck
  ones (fixed-pre-21/23/24), 10M frames: 0, 4, 8, 8, 12, 29 (mean 10.2; old snapshots: mean 2-3). Depth-first front
  race running (8 forks per arm).
- **Facts in SQLite merged (facts-db, ff51781; Josh: plain SQLite, runs as a real table):** one runs/explorer.sqlite per
  machine: runs (purpose sentence, start, parent run, experiment/arm, outcome), experiments (question, arms, result),
  saves, tries, retirements, labels, states, hoardings, anchors, tallies. go_explore writes once per chunk in one
  transaction; run.py makes one run per chain (all chunks, focus chunks included); forkbench makes a race an
  experiment and each fork a run (no saves kept). go_explore --resume <run id> rebuilds the archive from the facts
  (test: identical to a checkpoint resume). Laptop: ~0.23 GB per 100K saves, 7.6 us per state read, 1.1 s chunk write;
  a gen6-sized resume estimated ~5 min (profile before relying on it). Reference and tests write to a throwaway DB.
  Not yet: import of old runs (imports.tsv purposes to correct), states read straight from the DB (then storage.py
  goes), deleting checkpoints.py/segments.npz once their readers move.
  Final (8 forks per arm, 10M frames, ladder mean): plain 3.0 [0,0,0,0,1,3,9,11]; depth 1 patience 200 and 1000:
  0.0 (all 0; p 0.08); depth 0.5 patience 200: 0.8 [0,...,1,5] (p 0.28). Explained by the chain-as-pile design and
  fake corridor novelty above; depth stays the direction (Josh), retested once both are fixed.
- **Audit (Dec 4, ~23:50).** Top points: (1) the depth "front" (35412a7) and a findings commit had landed on the
  merge-study branch, not main (my checkout was on that branch): the running depth race tests the old pile.
  Cherry-picked onto main. (2) Depth 1's zeros: "better" visits (a shorter route, a byte up; cheap from a snapshot's
  long routes) both started and refilled chains, so each worker locked onto its first random spot; fixed: only new
  places start or refill a chain. (3) The ladder used one save's max height: a save misfiled by a screen scores 15-29
  rungs; now a gapless ladder (highest rung reached without skipping more than 3) is what races compare; also compare
  within snapshot, not pooled across snapshots/seeds/code. Also: journal.write's INSERT OR IGNORE hides row
  collisions; forks of multi-chunk pre-facts snapshots map to the wrong parent rows; the resume test is small.
  Challenge to the direction: the tracking fix alone raised plain's ladder ~2.5 -> ~9 and power-on shaft passes
  0/4 -> 1/4; the shaft wall may have been mostly fake novelty. Next: a <10-minute race, depth 1 (fixed) vs plain
  on the two fixed snapshots where plain climbs, scored gapless, compared within snapshot.
- **Depth-first works (c70f63c; --depth 1 --patience 200; chains are a front of the last 8 finds, only new places
  start or refill a chain; fixed tracking; gapless ladder, 5M-frame forks):** race 1 (snapshots fixed-pre-23/24):
  plain 8, 13, 17, 19 (mean 14.2) vs depth 23, 25, 30, 35 (mean 28.2; p 0.03), through the shaft 0/4 vs 2/4. Race 2
  (fresh seeds, fixed-pre-21/23/24): plain 0, 0, 13, 13, 15, 15 (mean 9.3) vs depth 0, 20, 26, 26, 30, 37 (mean 23.2;
  p 0.05), through 0/6 vs 2/6. Pooled: ~2.3x the climb, 4/10 vs 0/10 through, and depth never lost a within-snapshot
  pairing (one 0-0 tie on the stuck snapshot 21). Josh's prior was right; the earlier nulls were broken experiments
  (code on the wrong branch; better visits kept chains alive forever; chains as piles; fake corridor novelty).
- **Code review (Dec 4, evening; eb561bf..9c0daee).** Defaults unchanged. Risks to gen8 (running from 9c0daee): the
  facts DB lives in runs/ and counts toward its 80 GB cap (runs/ at 59 GB; gen8 should fit its 2 h; move the DB out
  later); main-process memory holds a chunk's tries until the chunk ends (~1.3 GB/h, resets per chunk); a chunk that
  crashes after its 5-minute checkpoint leaves holes in the facts (lost retirements; with focus chunks, rows the
  next chunk won't adopt); focus chunks write retirements the next chunk undoes. Fixed now (main, not gen8's copy):
  the per-new-look copy of look_ids (~7 ms at 1M looks) replaced by Archive.look_list; depth tries no longer credit
  the pools (it faded their learned shares); run.py uses facts.DATABASE (EXPLORER_FACTS); the respawn guard on keeping
  saves applies only to scroll places (picture/screen places kept nothing after a game-over START); a leftover
  merge marker in FINDINGS. Open: archive_from_facts and the viewer's summary load every try (too big for gen8-sized
  runs); fork parent_run picked by name; facts.append unused outside tests; INSERT OR IGNORE hides collisions.
- **Death traps (gen8 chunk 0, 106M frames, 17 rooms):** depth-chain tries 163K, 5.9K new places, 140K died (86%);
  archive tries died 13-15%. Every try started in the start corridor (map row 14). Chains returned to newest finds
  made just before deaths. Fix (61d791e): a place a chain's tries died at 3 times without a find leaves the front;
  a chain with no places left ends.
  Check (thinkpad, power-on, seed 3, 3 workers, 15M frames): 9c0daee (gen8's code) chain tries 44,552, died 39,278
  (88%), 0.04 new places per chain try, 9 rooms; 12de7a7 (death-trap fix) chain tries 14,555, died 2,702 (19%), 0.17
  new places per try, 14 rooms. gen8 stopped mid-chunk 1 (17 rooms); gen9 = the same run on 12de7a7 (run row "Full
  run ... drop death traps").
- **Correction: gen8 and gen9 climbed the first shaft (facts DB; the log only showed main chunks).** gen8: chunk 0 17
  rooms at 105M frames, its focused chunk 89 rooms and Norfair by 264M (I stopped it believing it stuck at 17).
  gen9: 16 rooms at 72M, focused chunk 91 rooms and Norfair by 185M (gen6: 90 at ~265M; gen5: 86 at ~270M). Every
  shaft room was first found by a depth try from the room just below it. run.py now logs focused chunks too.
- **Audit (Dec 4, ~19:30 MST).** Top points: (1) the above. (2) Chain deaths come from chain heads on game-over saves:
  gen8 c0 82% of depth tries started on a game-over save (100% died, 0 finds), f00 76%; the bench winner's depth tries
  died 76% too, so the death rate was never the signal. The death-trap fix (12de7a7) mostly switched depth off in
  gen9 c0 (2,619 chains, median 3 tries; depth 8% of tries), and went into a full run without a bench race. (3) The
  funnel score is in practice one minus the death rate (scroll places make normal ends always distinct), and WAITING
  misses most deaths (a 50-step try rarely idles 30 steps); most general threshold-free form: a place's chance of
  finding new ground, or better fix the cause: don't keep saves where inputs do nothing. Acted on: focused-chunk
  logging; the "inputs do nothing" fix is next, raced on the bench before any full run. Funnel branch parked.
- **"Inputs do nothing" saves (branch listen; power-on, seed 3, 15M frames, thinkpad):** keeping a save only where two
  different 4-step inputs leave different memory: chain deaths 4.7% (vs 18% for the death-count rule) but only 33K
  tries in the budget (the probes ate ~70%), 9 rooms. Probing only on frozen-looking steps (6683535): deaths 18%,
  58K tries, 13 rooms. Single 15M power-on runs are too noisy to judge (identical code gave 9 and 14 rooms): next
  test on the fixed snapshots with several forks. Not merged.
- **gen9 (12de7a7, depth-first + death-count rule):** chunk 1 (main + focused) 104 rooms by the run's count, 102 by
  labels, 301M frames: past gen6's 99. Stopped twice on the 80 GB runs/ cap; deleted gen8, gen5, gen7, the
  old-tracking snapshots (pre-shaft-11..14, shaft-stuck) and their runs (Josh: past data is disposable while
  iterating). Running again.
- **Storage size (gen9 at ~1.6M tries):** run folder 28 GB (pickled checkpoints and a states file holding every state
  ever, retired ones too) + explorer.sqlite 10.7 GB + its WAL 4.5 GB: the facts duplicate the old files until the
  switchover finishes (read states from the DB, stop writing checkpoints/states.bin, checkpoint the WAL per chunk).
  State compression (checks/compress_probe.py, 4,000 gen9 states, 21.0 KB raw): zlib-1 (today) 7.03 KB, zlib-9 6.62,
  zstd-19 6.36, xor against the parent + zstd-3 0.81 KB (96.4% of bytes match the parent), zstd-19 with a dictionary
  trained on half and tested on the other half 0.56 KB (12x smaller than today, each state still decodes alone).
  Plan: zstd + a per-run dictionary stored in the DB; check decode speed first.
- **Correction (Josh, Dec 4):** the Long Beam red door is high above the start, the highest point reached in that
  area; gen9 reaches it unarmed early. The "fell down column 13" note above was about getting down to the missiles.
  The wall is the climb back up while carrying them. Depth-first isn't the problem: after the pickup, the way back is
  all already-seen places (places don't count what Samus carries), so chain tries count as misses and the chain ends.
- **gen9 final (12de7a7, depth-first + death-count rule; ~2 h approved, ended on its time limit):** main chunks 0-4:
  16 / 104 / 105 / 111 / 118 rooms (game labels), Morph Ball only, red door never opened; ~520M main-chunk frames.
  Past gen6 (99) and earlier generic runs; same wall as all generic runs. A Norfair game-over copy (respawn filed at
  the run's start frame) duplicated much of Brinstar/Norfair from ~206M frames on (branch copies, "Respawn copies"),
  so later chunks partly re-explored familiar rooms. Not continued: next full run waits on the teleport fix.
- **Audit (Dec 4, ~20:50 MST).** Top points: (1) a teleport rule that snaps on every room load could glue look-alike
  rooms together for good (dead reckoning then agrees with the wrong anchor, so it's never flagged): keep the
  within-a-screen gate for ordinary room loads, snap ungated only when dead reckoning has nothing to say, keep
  nothing until an unknown landing is placed; replay-measure wrong snaps first. Acting: sent to the copies agent.
  (2) The red-door bench is built from gen9, which holds the second copy: use only saves from before the copy
  (or drop lineages through the bad landing), add one untrimmed arm, record the clean row range. Acting: sent to the
  reddoor agent. (3) The wall is the Nov 25 wall; that day's generic answer (a new layer when a learned hoard byte
  sets a record, Long Beam at 176 s) is the first candidate to race. Acting: next, after the baseline. (4) Dropped
  quietly: the listen branch was never raced; `died` reads Metroid's GAME_OVER and drives the death-count rule;
  --loop-close changed meaning on the copies branch. (5) facts-db's plan to drop checkpoints breaks bench snapshots:
  sent to the storage agent with a snapshot-resume test. (6) Guards: keep the red-door bench as a permanent wall
  run before every full run; no fix enters a full run without a race or replay check.
- **Respawn copies (gen9, facts DB; branch copies, checks/copies/):** the start corridor's second copy (-19 screens x,
  +240 px y: ~40K saves, 14.8K live, first save row 1365914 at 206M frames, chunks 2/4/5, pools map/depth/records) is
  one cause: game overs in Norfair. The respawn window set the position to the scroll, which assumes play resumes
  where the run began; Metroid resumes at the area's entrance (Norfair's elevator room), filed at (0, 0) instead of
  (4864, -240). Lineages from there rode the elevator back up: a whole second Brinstar + Norfair (Brinstar 850K of
  2.45M playing saves, 218K live; Norfair 340K vs 170K in the true frame), drawn right under the start corridor in the
  viewer. 108 + 80 corridor saves 1 px off in y are true cameras (stopped 1 px above the shaft's bottom).
  - Fix (Josh: death is a teleport; one rule, no death concept): every camera jump is a teleport; at its settle (or
    any stop: camera still SETTLE_STEPS) the screen's look is checked against its first sighting (explorers.recognise):
    within a screen snaps there, farther marks the look ambiguous for good, new is noted. After the game waits (the idle
    check's START) dead reckoning has nothing to say: the try is lost, notes nothing and keeps nothing until a known,
    trusted look places it, at any distance. No save is kept between a jump and its settle. Replaces the respawn window
    and --loop-close (snapping is now the behaviour). Anchors and ambiguous looks are in the metrics line.
  - Offline (checks/copies/teleport_sim.py, 120 gen9 routes from power-on, 1.2M playing steps; graded by map labels):
    off-frame steps, corridor / Brinstar / Norfair: gen9's rule 1.3% / 26.6% / 47.3%; snap at any distance after every
    jump 0.0% / 8.6% / 0.0% (391 of 1,419 snaps onto another room: row 7's rooms repeat every 4 screens, glued for good;
    the game-over screen glued to the corridor); within-a-screen only, no lost rule 53% / 84% / 99% (respawns never
    placed); lost rule 0.0% / 0.0% / 0.0%, 957 snaps (233 far: respawn placements), 57 onto "another room", all the
    elevator shaft whose area byte flips mid-ride (same spot); every lost stretch was placed (0 unplaced steps).
  - Live (thinkpad, 4 min, 4 workers, seed 1, from a gen9 Norfair save at (14,24), energy 5): before (062ad87) 43,071
    playing saves, 12,522 of 43,193 tries died, Norfair filed in the respawn frame and 9,556 Brinstar saves in a second
    frame 20 screens off, 37 rooms; after 57,010 saves, 13,939 of 44,052 died, 0 saves more than a screen from the start
    frame, 34 rooms; anchors 1,767 looks, 229 ambiguous. Speed (checks/copies/speed.py, 18,150 steps): 261-267 us a
    step before, 261-263 after; looks are 0.6% of the time (screen_look, a crc of the visible tiles: background()'s
    block summaries were 6%). refA unchanged (590 saves 4dc6d22437a41c84); tests pass.
- **"Richer" chain ground (branch richer; power-on, seed 3, 15M frames, thinkpad):** a find at a known place holding
  more of a hoarded byte than any visit there ever did counts as chain ground. It fired 54,613 times vs 2,834 new
  places; one chain ran 19,401 tries, 9 rooms. Requiring also the run's best of that byte (36c436e): 31,804 richer,
  longest chain 13,437, 10 rooms. Early-game hoarded bytes (energy and others) churn too much for either form. Not
  merged; parked until the red-door bench can judge a form of it where it matters.
- **Code review (Dec 4, ~22:15; 9c0daee..b3b1bed).** Confirmed with seconds-long probes (/tmp/review-probes):
  (1) focused chunks count older rooms' places as new (left-out saves aren't in `known`), which fools room_order and
  chains; (2) a look seen far apart by two workers stays trusted (adopt_anchor drops the second sighting), which can
  glue rooms for lost tries; (3) the per-chunk WAL truncate waits up to 10 min behind a reader, then silently fails;
  (4) a fork's own saves reuse its snapshot's row numbers (INSERT OR IGNORE hid it); (5) the viewer can segfault
  (one zstd decompressor shared by threads). Possible: records/room stats update while a try is lost; game-over
  screens as trusted looks; anchors growth (watch per chunk). Still Metroid knowledge in search: `died` from
  GAME_OVER (race a generic "the game waited" later). Fixing 1-5 and the lost-try stats on branch review-fixes,
  each with a test.
- **Audit (Dec 4, ~23:00 MST).** Top points: (1) the red-door inventory arm is broken by construction: resumed place
  keys lack the inventory part, so every fork place is "new" (it tests forgetting the archive); and 4218 is max
  missiles, 4217 held. Acting: sent to the reddoor agent (extend saved keys on resume, assert key widths). (2) The
  bench score mostly measures retreading: armed saves already reach row 10; score only rows above that plus the
  door mark; 4 vs 4 forks can't beat p ~0.03; Nov 25 needed far more frames. Acting: sent. (3) Seconds-long gen9
  facts checks first: door-room saves' max vs held missiles (spending vs climbing), whether anything ever went up
  column 13 past row 10 and how unarmed saves reached the door, misfiled-filter false positives, "new" places in
  covered rooms (key mismatch). Acting: sent. (4) A skill test from only the top armed saves, separating climbing
  from attention. Acting: sent. (5) ACK.md: listen/richer entries had landed under "Acknowledged"; moved, plus the
  room_order bump. Its claim that long tries were dropped is wrong: built in since 43cfdcf.
- **Red door bench (branch reddoor; Dec 4, night).** Facts from gen9 (run 44, code 12de7a7, read at ~870M frames):
  max missiles 5 from ~147.7M frames (rooms (11,18)/(11,19)); saves holding 5 missiles from ~160M; door room (5,8)
  first reached at ~153M frames, ~8.4K saves there since, none holding a missile; (5,7) never entered: the door never
  opened. Armed saves (5 missiles held) spread along row 11, to the start corridor (row 14, by game overs, which keep
  the missiles) and up column 13 to row 9 at best; none ever above row 9. gen9 has a second copy of the world from
  row 928041 (~139.8M frames, the first Norfair entry filed ~19 screens off): 2.48M of its saves descend from a
  misfiled landing (a jump of more than 2 screens against the map cell, from the parent), and both copies stall the
  same way (armed top row 10 in the clean one, 9 in the copy).
- **Does gen9's code ever treat carrying missiles as new?** No. Places are position only (inventory_bytes empty). A
  visit with more missiles at a known place is kept as a Pareto extra ("better", learned hoarding has 4217/4218 since
  ~160M), but chains refill only on "new" (chains.py), pools are credited only with new places, room_order (what focused
  chunks pick) moves only on new map places, and the kit pool is off. So carrying missiles up is invisible to every
  part that steers attention; the extra saves only get a small 1/(1+times chosen) bump for being untried.
- **Bench** (`reddoor.py snapshot`, then `forkbench.py race`): a snapshot of gen9's live saves in the trip's rooms
  (row 11 missile rooms, columns 11 and 13, the start corridor, row 5 up to the door), leaving out misfiled lineages,
  built from the facts (215,642 live saves, 42 rooms; a chunk checkpoint didn't load in 6 GB). Forks resume it, so
  the way up is already known, as in the run. Wall: Long Beam taken; mark: 5 missiles held in the door room; score:
  gapless 16 px rungs above row 11's floor among new saves holding 5 missiles (row 10 is rungs 15-29, row 9 30-44,
  the door ~90-105). `reddoor-whole` is the untrimmed variant (all 426,548 clean live saves, 108 rooms).
- **Baseline (current main = 12de7a7 explorer + bench code, depth-first default; thinkpad, 3 workers per fork):**
  trip snapshot, 4 forks x 5M frames (6 min): door 0/4, Long Beam 0/4, gapless 15, 15, 15, 18 (mean 15.8), highest
  28-29; an earlier 4 x 3M (4 min): gapless 14, 14, 30, 30, highest 28-30. Every fork stops at the row 10/9 line in
  column 13, gen9's own top: the bench reproduces the wall. Run it: `python forkbench.py race reddoor-trip <arms>
  --frames 5e6 --seeds 1-4 --workers 3 --parallel 2` (each fork ~1.4 GB; 6 workers per fork thrashed at a 9 GB cap).
  Untrimmed (`reddoor-whole`, 366,687 saves after resume pruning; ~4 GB per fork with 2 workers, so 2 forks x 3M
  frames in 4.5 min): gapless 13, 13, highest 28-29, door 0/2. Same wall.
- **Hoarding machinery on main:** learned hoarding (hoard.py, keep_more relearned in go_explore) is on and is what gen9
  runs; `--keep-more`, `--inventory-bytes` and `--kit-pool` still parse. climb.py (the Nov 25 layers) is stale: it passes
  `--record` and `--stop-after-stall`, which go_explore no longer has. Nothing makes a new hoard-byte record a new
  place or layer today.
- **Red door audit (Dec 4, ~23:30; branch reddoor-audit).** Facts on gen9: (a) all 8,358 door-room saves since 147.7M
  frames hold max missiles 0: no save that ever had missiles reached the door, so it isn't spending at the door. (b)
  Column 13 was climbed row by row all the way up (12->11 ... 2->1, thousands of parent->child steps each, unarmed),
  and so was column 11; the first save beside the door came up column 11 (rows 11 -> 4, then left along row 5). (c) The
  misfiled filter at 2 screens flagged 44 rows before the Norfair copy, all map-cell misreads (map row jumps 2-3 while
  the position moves 1 px); at 4 screens the first flagged row is 927,906 (the Norfair landing). (d) Fork keys match the
  snapshot's (in 200K frames, 14 of 1,397 fork saves at new map places), but the first snapshot held only live saves
  and their ancestors, so ~1.7K places gen9 knew (retired saves) came back "new" in 5M frames (99% of them are in gen9):
  the snapshot now copies every clean save in the trip's rooms (1.52M saves, 215,833 live; run 52 on the unit).
- **Fixes:** scores count only rungs above the snapshot's best armed rung (floor 30, the bottom of row 9); resumed places
  get the --inventory-bytes part (from the state, else hoarded supplies), and resume asserts saved and new scroll keys are
  the same length (explorers.place_width: explore()'s length; place_of_state adds a player part under player_world, so
  the run's start save is the one exception). Without it, every find with inventory bytes was "new".
- **Races on the live-saves-only snapshot (run 19; unit; 4 forks x 5M; floor 30):** main, kit, richer, inventory held
  (4217), inventory max (4218): door 0/4, Long Beam 0/4, 0 rungs above the floor in every fork (20/20). Share of tries
  starting armed within a row of the armed top: main 7-9%, kit 8-12%, richer 0.2-4%, inventory held 0.6-0.8%,
  inventory max 4-9%.
- **Skill test (fresh archive from one armed save; thinkpad; 4 forks x 1M):** from the top armed save in column 13
  (rung 30) and from the start corridor below column 11: 0 armed rungs above the start in 8/8 forks; any save climbed
  only 1-321 px. Saves that climb have spent missiles.
- **Races on the snapshot with every trip save known (run 52; unit; 4 forks x 5M each, seeds 5-8; floor rung 30):**

  | arm | door | Long Beam | rungs above floor (each) | tries starting armed within a row of the top |
  |---|---|---|---|---|
  | main (a83f80e) | 0/4 | 0/4 | 0, 0, 0, 0 | 4.6-7.3% |
  | --kit-pool | 0/4 | 0/4 | 0, 0, 0, 0 | 5.8-10.2% |
  | richer (38fa562) | 0/4 | 0/4 | 0, 0, 0, 0 | 2.4-5.2% |
  | --inventory-bytes 4217 (held) | 0/4 | 0/4 | 0, 0, 0, 0 | 1.0-1.4% |
  | --inventory-bytes 4218 (max) | 0/4 | 0/4 | 0, 0, 0, 0 | 4.5-14.6% |

  No arm got a 5-missile save above the bottom of row 9. The trimmed snapshot still leaks: each main/kit fork finds
  ~1.5K places gen9 knew but the snapshot doesn't (Norfair row 14 and Brinstar row 7, off the trip), so part of the
  attention goes there. Holding missiles as a place byte (4217) made armed tries rarer (1%): missiles change all the
  time, so unarmed variants of every place flood the archive.
- **Climbers spend their missiles (Dec 5, `python -m checks.reddoor_spend`, replays of the skill-test forks' top saves):**
  all 47 saves that climbed 16 px or more above an armed start had spent missiles first; 33 held 0 at the end, the rest
  2-4. The first missile went 5-31% of the way along most routes (73-92% in one fork), well before the climb. The 4
  steps up to each first drop: SELECT 40, B or B+direction 54, A/A+direction 94 (SELECT switches to missiles; a
  later B fires one).
- **Frugal diagnostic (branch frugal-diagnostic, never merged: --frugal 4217:5 keeps only saves still holding 5
  missiles, a hand-named byte; thinkpad, fresh archive from the two armed rungs, 1M frames per fork, 16 forks per arm):**
  main: armed gapless rungs above the start 0 in 16/16 forks (highest rung 11 once). Frugal: gapless 15, 15, 3, 3, 2
  and 0 in 11 forks (mean 2.4); highest rung 25, 15, 15, 15, 14, 13, 13 and 0 in 9; 2 of 16 climbed a full map row while
  armed. Door 0/16 for both. Keeping only unspent saves lets armed lineages climb at all; the effect is real but
  small in 1M frames. Next: a generic per-spendable frugal branch (coordinator to design).
- **Correction (audit, Dec 5 ~08:00):** "climbers spend missiles; keeping only unspent saves lets armed lineages
  climb" was confounded. In those 1M-frame skill tests main never hoarded missiles (fresh forks relearn the hoard
  list only after 1M frames), so the comparison was no hoarding vs hoarding missiles. With gen9's hoard list seeded,
  main and the hand frugal diagnostic climb about equally on the one-save rungs (col 13: 2.2 vs 5.5, p 0.57; col 11:
  8.1 vs 7.9, p 1.0). The trip-snapshot forks and gen9 after ~160M frames always hoarded missiles. The wall is
  attention again: on a known map, an armed climb is an extra save with no chain behind it (one-save rungs make every
  step up new, so they're easier by construction).
- **Audit (Dec 5, ~08:00 MST).** Top points: (1) the correction above; I had told Josh spending was the real cause.
  (2) The 5M trip bench can't show a win (armed tries are 5-14%, ~0.25-0.7M frames of effort per fork; Nov 25 needed
  tens of millions): judge arms by seconds-long proxies: armed tries near the top, share ending higher and still
  armed, and whether those get chosen again. Acting: sent. (3) Rework: spendables.py (Nov 25) already did the
  controllable test; the Nov 25 portfolio (one branch per spendable) never raced here. Acting: one detector; race the
  portfolio and "controllable-only hoard list". (4) Ideas: an acquisition starts a layer (places gain the acquired
  byte); "new kit -> retry barrier places" (generic, fits Zelda keys). (5) Recommends a full run now with what's
  merged (teleport fix, storage, review fixes have never run at scale; gen9 is a bad baseline), if Josh waives his
  condition. Asked Josh.
- **Code review (Dec 5, ~09:30; b3b1bed..75c579d).** Nothing on main found that would corrupt or slow a fresh full
  run. Checked by me: two 1-minute chunks, the second resumed from the facts: both exit 0, resumed 550 saves, 0
  duplicate try numbers. Open, all latent (only with --inventory-bytes or old/imported runs): the place-key width
  assert skips the start save by route length 0, so a resumed run whose start save has no route (imported) would
  trip it; with_inventory reads a retired save's inventory from scaled supplies ("4217:5" would mismatch); the width
  check covers live places but not known (retired) ones. A duplicate row now fails the whole chunk at its final write
  (intended: loud). Quality: the ladder gap is repeated in bench.py and forkbench.py; forkbench turns on fork mode
  with --stop-new-rooms 10**9. Not yet reviewed: branches richer-control and frugal-chains (unmerged).
- **Carry records / carry pool (branch carry-records 33487a1, flags --carry-records / --carry-pool, not merged):**
  the furthest position on either axis among saves holding the run's best of a rare controllable spendable is a
  record. In the records pool: tries from gen9's top armed saves 5-8 per 5M fork (main 0-1); in its own learned
  pool: 15-75 (~50x main). Still 0 climbs above row 9 on reddoor-trip in 4 x 5M; from just below the top, main
  needed ~3,000 top tries to climb a row in 2 of 8 forks, so 5M can't judge it. Correction: the earlier "beats main
  on rung-pretop" was noise: on a one-save archive the carry bytes come out empty, so the arm ran exactly as main.
  Next, if Josh approves: 2 x 30M forks, carry pool vs main.
- **Audit (Dec 5, ~02:50 MST).** Top points: (1) the 2 x 30M carry race was throttled on its 30G memory cap (forks in
  D state, CPU 97% idle). Acting: stopped it. (2) The red-door bench leaks (forks re-explore 83-97 rooms; some found
  the second missile tank, which moves the carry arm's "best" to 10) and several "generic idea failed" verdicts were
  contaminated by the spendable detector picking junk or nothing (haul layer, carry arms on pre-top, a richer bug),
  so those ideas weren't really tested. (3) Circling: ~12 attention tweaks in one big archive. Strongest untried:
  a real fresh layer from gen9's missile pickup (the Nov 25 portfolio answer). Acting: racing it now on the unit,
  scored against gen9's known zero (no armed save above row 9 in ~700M frames). Also checking detector stability.
  (4) gen10: pin code to a commit, restart the viewer (it held the WAL at 9.6 GB: folded), size workers so a resume
  peak (~24 GB) fits the cap. (5) ACK: portfolio race, barrier retry, died-from-GAME_OVER added.
- **Fresh layer from the missile pickup (Dec 5 night; branch detector-check 74fcefa):** a one-save archive that
  knows only the save's route (gen9's hoard lists/tally), started at an armed pickup save with 22 energy (gen9 row
  1,801,518, (11,19); bench rung-pickup2, run 300). 4 x 10M: highest armed rung above the floor 18, 18, 18, 50; fork
  s1 carried 5 missiles to y -1271 (~map row 8) at 7.8M frames: 448 px above anything gen9 reached armed in ~700M
  frames. No door (it starts ~890 px higher). The earliest pickup save (1 energy) was useless: every try died.
  Detector: held missiles is in the rare controllable set on 20/20 probe seeds but always with a junk companion
  (770 on 13/20). Next: 8 x 30M from rung-pickup2, then a generic "new layer at each acquisition" inside a run.
- **gen10 not launched:** the 10-minute hook's reviewer refused the JOSH_APPROVED marker twice (it reads the marker as
  part of the command), so the approved baseline run is waiting for Josh to start it or reword the hook.
- **Fresh layer, 8 x 12M (rung-pickup2, seeds 11-18):** highest armed rung 18 in 7 forks (row 10, gen9's level) and
  51 in one (s13, gapless 51: ~row 8, past gen9's armed best). With the earlier 4 x 10M: 2 of 12 forks break the
  row-10 ceiling within ~10M frames; none reach the door (~rung 95+). A fresh layer escapes gen9's attention trap,
  but the lineage needs far more frames than a bench gives: the next test is the in-run version over a full run.
- **Audit (Dec 5, ~04:50 MST).** Top points: (1) freeze layers (v4) would do nothing in a real run: its watched
  bytes come from the tally at startup (empty from power-on; gen10 took the missiles in chunk 0). Make it list-free:
  a byte that rises while the game is frozen and holds afterwards (ideally across a room change). Acting: sent.
  (2) The fresh layer's win may be focus (100% of tries on the armed lineage), not the layer; in gen10, chains end by
  death traps 605/685, 550/563, 350/353 and depth tries fell 44K -> 19K -> 8K. Log layer-1 try share; if low, the
  mechanism is "an acquisition starts a focused sub-search". Acting: sent. (3) The hand chain shows random play can
  carry missiles up the shafts with hand-picked heads (~340M frames), not that the door is reachable armed: the best
  save is (5,11), the door room (5,8), 3 columns west. 1 energy likely comes from picking heads by height. Tests: an
  energy-edited head; a tries_check on the 93-energy save that keeps no saves (possible bug). Acting: sent.
  (4) Method: race arms in one call, one machine; report proxies. (5) gen10 healthy: no second copy (fit 0.99994),
  WAL 4 KB, 18/60 GB RAM; 79 rooms by ~300M (gen9 91 by 185M); workers ~1/3 idle (profiling target).
- **Code review (Dec 5, ~midday; 75c579d..197eb14 + branch layers).** Main: nothing that changes gen10. Small:
  checks/doomed_saves.py only follows scroll-save routes (records skipped silently); spendables._paired changed
  meaning (climb.py only). Layers branch, before any merge: a try from a record save drops to layer 0 (records carry
  no layer), so post-pickup lineages leak back; the freeze watch list/best are fixed per process (empty in chunk 0;
  "strictly below median" empties on ties); --fresh-layers crashes on ties (max of an empty frontier); fresh-layer
  chains start at a place, not the head row; frozen() frames aren't counted (listens() counts its own): share one
  helper. frozen() restores emulator state exactly (verified over 600 steps). Sent to the red-door agent.
- **Red door passed, Long Beam taken (Dec 5; branch layers).** By hand-chaining fresh layers: each step a one-save
  archive (gen9's hoard lists and tally) from the previous step's highest save holding 5 missiles, plain main code,
  8 forks per step. Path: gen9 pickup save (row 1,801,518, 22 energy) -> 12M -> 5 steps of 6M -> chain-6 fork s1
  (facts run 431): armed in the door room (5,8) at 3.37M, Long Beam at 3.53M frames. ~45M frames along the winning
  lineage. The last wall was the climb to the column-11 shaft's top exit (not energy, not a missile spent at a door).
  The head choice was by hand and used grading ("highest save holding 5 missiles"); next: automate it generically
  (e.g. head = the newest carry record: furthest position among saves holding the run's best of a rare controllable
  spendable).
- **gen10 final (91f9696: teleport rule, facts-only storage, review fixes; gen9's settings; Josh-approved baseline):**
  main chunks 0-4: 39 / 79 / 99 / 113 / 112 rooms (focused: 50 / 96 / 108 / 111 / 97), Morph Ball only, red door
  closed; stalled for three chunks at the wall. No duplicate world (fit 0.99994). Slower to 100 rooms than gen9 (one
  seed each). Stopped after ~2 h to free the unit for the automated fresh-layer chain.
- **Audit (Dec 5, ~06:50 MST).** Top points: (1) "newest place to the chain" is unsound as the autochain head
  rule: the clock version (--fresh-layers) already lost, and open areas outproduce narrow shafts, so it chases side
  branches like "furthest" did. Best untried: head = the haul holder nearest the base archive's walls (places
  tried a lot that stopped giving new places: "new kit -> go back to where you were stuck"), plus splitting forks
  across 3-4 heads per step and a random-holder control. Acting: sent. (2) Score head rules offline on the
  existing hand-chain and ac2 forks (minutes) instead of rerunning step 0 live per variant. Acting: sent.
  (3) Autochain isn't fully generic yet: hand-picked start save, gen9's borrowed hoard tally, a haul rule that
  dies when missiles are spent at the door, and a respawn flag that may misfire on elevators. (4) run.py
  integration: the focused-chunk slot becomes a chain step triggered by an acquisition. (5) ACK: autochain v1
  rules, the START/position-jump filters, freeze layers stopped at 12M, list-free acquisitions not built.
- **Split chain took the Long Beam without hand picks (Dec 5; branch autochain, details there).** 4 direction
  heads per step; up followed the hand route (y -758 -> -1383 -> -1575 -> -1736 -> -1895 -> -2214 past the shaft
  top); 12 of 140 forks started in the door room and 11 marked the door, none took the beam; the winner came from
  the up head at (4,11), y -2294, at step 12. 1,128M frames total (16 forks x 6M per step, 12 after dropping
  down/right). Costs ~25x the hand chain; the start save and borrowed tally are still hand-chosen.
- **Audit (Dec 5, ~08:50 MST).** Top points: (1) cost: the hand chain's total was ~380-420M frames (not 45M,
  which is only its winning line), so the split chain's 1,128M is ~3x, and the hand chain used grading.
  (2) ~25% of the split's forks went to directions that never moved (heads found ~200 frames into their fork:
  right steps 3-10, down 3-5): drop a direction when its head stops moving, merge heads within a screen; remove
  persistence (didn't make the winner). Acting: sent. (3) The respawn flag fires on the Norfair elevator (fork 792:
  0 flagged saves before Norfair, 3,519 after), throwing Norfair saves out as heads; confirm and turn it off.
  Acting: sent. (4) Four axes may not carry over to Zelda; try "spread out" heads (each next head farthest in
  screens/place-graph hops from those chosen) offline on sp1's pools. (5) Design for a normal run: trigger = a
  gained byte rises while frozen and holds; start = earliest save holding it; the run's own tally; the focused-chunk
  slot runs split steps; stop on no chain-new places, never grading; video via checks/chain_route. (6) The haul
  doesn't survive spending (blocks heads past the next missile door). ACK: 11 failed offline head rules, autochain
  v2/ac5, sp1.biased rerun.
- **Split chain past the Long Beam (sp2, branch autochain 9a2a8e3):** from fork 778's Long Beam save, 5 steps,
  612M frames over 102 forks: Norfair reached at step 0 (69 new rooms), then 18, 10, 0, 0 new rooms; every
  direction dropped at step 4 (heads stopped moving). 98 rooms seen, 25 in Norfair; no new item. The wall is the
  rule itself: areas entered by elevator (Norfair, Kraid's) sit inside Brinstar's x/y range, so their saves are
  never an axis extreme. The respawn flag was checked: it fires on a real death and continue in Norfair, not on the
  elevator ride (kept). Next: heads spread out by place-graph hops (farthest-point sampling), not axis extremes.
- **Code review (Dec 5, afternoon; main 197eb14..7e14ac9, autochain 1579f74, inrun-chain a5de692).** Main's speed
  fix checked equivalent. Autochain: chained benches inherit the grading wall, so forks stop when they take the
  Long Beam and, after a Long-Beam head, at their first save (Metroid knowledge steering the chain; sp1's winner
  fork stopped at the beam, sp2 escaped by a hand "beyond" wall); rerunning advance wipes heads; haul holders drop
  saves after a fork relearns its hoard list; spread heads can pick ground earlier steps covered; forks' tallies and
  anchors are discarded each step (the chain runs on gen9's tally throughout). inrun-chain: axis extremes only, no
  respawn filter (and resume drops saves.respawned), pending acquisitions can attach to another lineage's save.
  Sent to both agents; haul/route/bench-copy logic is duplicated 3-4 times and should become one module.
- **Audit (Dec 5, ~11:35 MST).** Two bugs in gen11's code (inrun-chain f44dc1a): items are bits of one byte, so
  after the Morph Ball no later item could restart a chain; and chain patience counted places, which never run
  out, so one chain would hold the focused slot for the whole run. Josh: stop, fix, restart. Fixed on chain-v2
  (e63d488: value-based restart, room-based ending, smaller haul, per-head logging; 53 tests, refcheck unchanged);
  gen11 stopped in chunk 0, relaunched as gen12. Also: two sp4 forks reached Brinstar (5,26), next to the Bombs
  door, from spread heads, holding 0 missiles; 8 fresh 5M forks from there got no Bombs. Position drift in tall
  shafts is an explorer issue (an unplaced camera jump), not a head-rule one: open. Simpler alternative to weigh:
  a "fresh focused step" seeded from haul holders in the newest rooms.
- **Code review (Dec 5, late afternoon; chain-v2 2d42164, which gen13 runs).** Confirmed: saves.respawned is
  always 0 (written before it's set), so the respawn filter does nothing; chain steps import code from the unit's
  repo checkout, not the run's pinned code (harmless while both are 2d42164; never change that checkout during
  gen13); chain forks don't watch the goal, so an escape inside a fork wouldn't end the run or render the video;
  fork anchors never reach the run. Likely/possible: a finished chain could restart at step 0 if the tally stops
  counting its keyed byte; a crashed fork kills run.py and retries identically; idle START (30 steps) can fire
  during a pickup jingle (54-56) before the freeze is confirmed (32); fork rows pile up (~550K per step).
  Duplicated rules (now bugs per the brief): acquisition "new so far" 3 ways, run frame SQL 2x, go_explore command
  2x (forks miss --fade-power/--generation), hoard-list parsing 4x+, tally loading 2x+, two patience settings.
  gen13 keeps running (none of these crash it now); all fixed on chain-v3 for the next run.
- **Audit (Dec 5 ~14:50) and gen13 stopped.** gen13 (2d42164) reached 119 rooms with Morph Ball, missiles 5 -> 10 and
  an energy tank, then sat flat for ~900M frames. No save holding >=5 missiles ever got above map row 10; unarmed saves
  reached the door room at 115M and rows 1-3 by 750M. Biggest cause: hoard.merged took the max of each tally count
  across 16 forks, so current missiles (4217) fell to a 0.983 small share (< 0.99) and left the hoard list after
  chunk 0 for good. The haul then held only max missiles (4218), so many "holders" carried 0 missiles. Also: up
  direction ended at step 3 by the old room rule; heads near death (0-8 energy); junk acquisitions (1382=7) keyed
  chains. Fixed on chain-v3: merge adds each fork's change since its base (16 forks with share 1.0 -> 1.0); a byte
  leaving the list is logged, with a WARNING if it looks spendable or was acquired; acquisitions decided per freeze.
  Open before relaunch: 4217 still dropped in a plain chunk relearn in the pre-missile test (cause being found).
  Haul rule (my call, Josh delegated): holders keep at least the head's amount of each listed spendable.
  Parked idea from the audit: make (room, ammo at run-best) the place key, so the main explorer chases armed climbs
  without a chain.
- **Code review (Dec 5, evening; chain-v3 3d8cd3c, before relaunch).** Confirmed by reading go_explore.py:1069:
  chain forks load acquisitions for their own (empty) run id, so they relearn the hoard list without the run's
  pickups, dropping missiles from their saves and silently from the haul. Likely: an acquisition judged "not counted"
  too early stays that way forever. Possible: a stale goal.steps after a crash fakes the goal; one hung fork holds a
  step for 10 h; all forks crashing loops forever; forks fade their own head (base generation 0). Checked fine: the
  tally merge math, schema migration on the live DB, facts.discard keeps routes and covered places. Remaining
  duplicates: hoard list from tally+acquisitions (3x), supplies -> held (4x), anchors query, latest hoarding,
  forkbench's command. All sent for fixing on chain-v3 before the relaunch.
- **Audit (Dec 5 ~19:00; gen13 data, no new runs).** Room x ammo check: gen13 chunk 0 plus step-0 forks gave 107
  rooms, 29 of them reached armed (+27% cells; +5% at place level). Armed saves sat in column 13 rows 11/10 in every
  later chunk (4,288 / 863 live saves) but only 5 ever reached row 9 and none higher; the door room was never reached
  armed. The key would reward a climb only after it happens, so keep it inside the chain (held_covered already is it),
  not in the main explorer. "Run-best" amount breaks once capacity rises; use the head's amount. Blockers ranked:
  gen13's heads held 0 missiles (16 of 18 bases; fixed by chain-v3's listing); chains keyed on junk (fixed); heads
  nearly dead (92% of armed col-13 fork saves under 10 energy, but armed tries die about as often as unarmed); no
  missile-eating enemies in the shaft (5% of steps lose one). Acting on: an armed chain-step test from gen13 save
  642021 before relaunch, plus a warning when a head after step 0 holds none of an acquired ammo byte.
- **Audit (Dec 5 late; design of chain-v3 9ad981f).** A chain step uses ~30 concepts, and it braids two ideas
  together: depth-first forks from a pickup (useful for every item) and carrying ammo (only matters when a pickup
  raised a byte that goes down). Real bug: a junk new-bit pickup (slot shuffle 4233=75) still restarts the chain at
  step 0 and throws away every head. Acting on: one chain per run (a new pickup adds a head); an explicit --fork
  flag; delete spent_like (tuned to the bad-merge 0.942) and kept(); move ~35 log-only lines out of the step; rename
  the second Chain class. Cheap races first: farthest-point heads on screen position vs the 4 axes plus spread
  heads; one shared fork archive vs 16 single-head forks. Counting armed holders' new rooms in the main explorer
  alone is unlikely to work (gen13 kept 4,288 armed saves at the bottom of the shaft and never climbed); the fresh,
  small fork archive is what does the work.
- **Code review (Dec 5 night; chain-v3 aa0fe3a, one chain per run).** Confirmed by reading: a pickup that revives
  a quiet chain gets no directions (they all ended), so it gets one step of spread heads and dies; a fork's missile
  pickup merges only its capacity byte (ammo isn't gained-kind), so the haul misses it; a pickup that counts late
  never becomes a head (frames comparison). Also: unforked pickups dropped silently; the cleanup glob crashes on
  sNN.crashed; leftover children after a run.py restart. Migration on the live DB is fine. Quality: counted() writes
  during a "read-only" report; two live "spent" rules; dead hoard.spendables. Test flake likely nondeterminism (2
  workers, 3-minute limit), not isolation. All sent for fixing with the junk filter.
- **gen14 launched (Dec 5 night, chain-v3 5de98d4).** Haul = ammo: a byte seen dropping in small steps that some
  freeze raised to the same value as a permanent gained byte (missiles 4217 = 5 with capacity 4218 = 5). On gen13 this
  picks {4217} alone and cuts the acquired hoard bytes from 54 to 11, all real; 263 (energy high byte) is excluded.
  Near-missile test: 4217 stays listed, the chain carries [4217] with 1,600-1,900 holders, and directions move.
  Also in: one chain per run (pickups join as heads; a revival gets every direction), fork pickups merge their
  whole freeze, pickups tracked by chain_steps.pickups, run.py kills leftover children on start.
- **Audit (Dec 5 ~22:50; gen14 early).** The first chunk's 18 rooms was luck: every run stalls at the (8,*) shaft
  and passes it in one burst (gen14 reached 88 rooms in chunk 1). Bug, confirmed in data: the respawned flag is
  inherited down lineages, so 81% of gen14's saves are marked (97% in chunk 1), all three pickup heads among them;
  their forks' saves all inherit it and heads.holds rejects them, so the pickups get 0 holders. The filter had never
  run before (gen13's flag was always 0): the second filter in a row to go live without being measured. Design flaw:
  heads with no haul make every unarmed place "known", bringing back gen13's trap. Morph-Ball-only chain step 0 cost
  96M frames for 0 rooms. The leaving-byte warning is noise. Acting on: delete the respawned filter (the haul test
  is enough), per-haul known, a filter-share guard in the step log, the warning narrowed; then resume gen14 on the
  fixed code.
- **gen14 missile chain autopsy (Dec 6 early).** After the respawn and quiet fixes, the missile chain ran 2 steps
  (16K-74K holders per head, every direction moved, 0 chain-new rooms) and ended. Spending is not the wall: about 0.1-0.3
  missiles lost per room climbed, and every losing move pressed B, but so did 77% of the moves that lost nothing, so
  masking B would cost the beam. The real blockers: (a) held_covered counted the Morph Ball steps' unarmed rooms as
  covered for the missile chain; without them step 2 had about 4 new rooms and step 3 about 2, all on the column-11
  route to the door; (b) heads fell from 5-7 missiles to 1-2 in one step (a red door takes 5, ROM door table); (c)
  armed lineages carry little energy and die 5-6x more at the same energy. In gen14 no lineage, armed or not, ever
  climbed column 13 past row 9; the door was reached via column 11 then row 5, never armed. Fixing (a) for sure,
  with offline checks for a full-amount haul (ammo bytes only) and an energy tie-break.
- **gen14 stopped, gen15 launched fresh (Dec 6 early, chain-v3 4478bcb).** gen14 reached 119 rooms with missiles and
  an energy tank, but its missile chain had already ended under the old room count, and reviving it would have taken
  a hand-made chain_steps row (no hand steps). gen15 has every fix from the start: covered counted per haul
  (chain_reached; offline on gen14, steps 2 and 3 would have found >= 5 and >= 2 new rooms instead of 0); haul =
  ammo bytes at the head's amount (offline from gen14's heads: 3.2K-3.6K holders, heads keep 5-9 missiles, the up
  head reaches the same spot). Not wired: an energy tie-break ("energy-like" bytes were mostly junk; needs a real
  energy signal first).
- **Audit (Dec 6 early; health signal, offline on gen13/gen14).** "Low values predict that a try dies" (per-byte
  AUC) ranks the energy byte 263 first on both runs (0.87-0.88 vs 0.68-0.71 for the runner-up); "drops on damage,
  resets at respawn" also ranks it first on both runs, but with a thin margin on gen13; "near its minimum before
  death" fails. But the death label is Metroid's GAME_MODE == game over (explorers.py), which is Metroid-specific; a
  generic stand-in (a save far from its parent) catches 1% of deaths. And health isn't the climb wall: among armed
  saves at column 13 rows 9-12, the high-health third dies 0.3% of tries (low third 46%) yet none climbs above
  row 9. Energy tie-break stays parked. Open (de-Metroid): store a generic death per try (respawned_at) and
  re-score.
- **Code review (Dec 6; chain-v3 4478bcb, which gen15 runs).** Nothing crashes or stalls. Confirmed in gen15's
  data: a pickup whose save holds no missiles (the energy tank 519310) is retired forever, and a later beam or
  bombs found on a spent lineage would be too. The haul need only goes up (a 10-missile head's holders can't fire
  one; a 5-missile head can't spend 5 on a door). Also: chain_reached tags break if a second ammo byte arrives; two
  definitions of carried (an empty-haul step could tag rooms "" and poison later counts); ammo isn't sticky; a
  pickup whose forks always crash can cycle under a supervisor. "Holds the haul" is written 4 ways, and the freeze
  grouping 3 ways. All sent for fixing; gen15 switches at a step boundary.
- **Door climbers vs stalled armed saves (Dec 6, offline on gen14/gen15).** The unarmed lineages that reach the red
  door take (14,9) -> (14,10) -> (14,11) -> up column 11 -> row 5 -> (5,8). gen15 needed 83M frames from (14,10) to the
  door; gen14 needed 460M. No armed save has ever crossed (14,10) -> (14,11). Missiles are lost at (14,9) -> (14,10):
  only 25% of crossings keep >= 5, against 90-99% elsewhere, and every holder that reached column 11 had fewer than 5.
  Armed saves are 10-100x fewer at these rooms and never sit in the spots the exits are crossed from. Tries per save
  are equal (not attention); the missile toggle ($010E) is off in 97% of armed saves (not mode); energy is partly
  involved. Next: chain forks keep only saves that still hold the haul (novelty in armed space), and a bigger or
  persistent fork budget; probes from gen15's armed (14,9) saves, with the oracle-head baseline as the best case.
- **Armed-only forks (Dec 6, probes from gen15's armed (14,9) saves).** A fork that keeps only saves still holding the
  haul (go_explore --hold 4217=5) gets armed saves through the wall: of 32 forks of 500K frames, 13 reached (14,11)
  with >= 5 missiles and 12 reached the bottom of column 11, against 0 with the current forks (which crossed
  only with spent saves). One armed-only fork of 50M frames (16 workers) climbed column 11 to row 8, still holding
  5: the furthest any armed save has got. The oracle best case (label-chosen heads plus armed-only forks, 24M frames
  per step) climbed about one row per step, worse per frame than one archive that keeps growing. So continuity
  matters more than head choice. Armed-only is wired into the chain (chain-v3 2f36b62). Next race: one persistent
  armed-only archive per chain vs the per-step forks.
- **Persistent armed archive wins; gen15 stopped (Dec 6 ~03:00).** From the same armed (14,9) save at about 48M frames
  each, one armed-only archive resumed every step reached column 11 row 8; the per-step chain (armed-only forks)
  reached row 12. Resuming the archive further, with spend-to-open (a save below the need is kept if its room is
  new to the archive, and its children are held to what it holds), reached (7,11) holding 5 at 81M; only 1 of
  107K saves needed the rule. Josh approved building it (chain-v4): one archive per chain, which deletes heads and
  directions. Audit: 119 rooms is everything reachable unarmed (gen13, gen14 and gen15 all stop there, each with
  the same 4 items early), so gen15 was waiting on pickups that are only item-slot reshuffles; restart fresh. Its
  steps 2-4 ran on 4478bcb because re-passing the settings file at restart reverted my a814d81 switch; code-pin
  guards go into chain-v4.
- **gen16 armed progress (Dec 6, checks/armed_progress.py on branch checks-armed-progress).** Archive 484 after 2
  steps: armed saves in every route cell from (14,9) up column 11 to (5,11), but none at (5,10)-(5,7). Rows 10-6
  first appeared together around 128.8M, and (5,11) at 170M. Energy median 1-2 from (12,11) up, max 2 at (5,11):
  the armed climbers arrive almost dead, which likely blocks the walk left to the door. The energy probe (no rule /
  strict / gentle) is the next decision.
- **Audit (Dec 6 ~04:50; gen16 at the top of the shaft).** Still 2 archive steps; nothing at (5,10) or beyond.
  The wall at (5,11) is one hard climb inside the room: every main-run crossing to (5,10) or (4,11) starts at
  player_y -2047 to -2105, and the archive's highest save is -2001. The main run needed about 3.4M frames stuck at the
  same ledge and passed at about 0.2% per try from those heights. The archive's 613 tries there are within luck
  (expected about 1.3 passes). Not energy (main-run saves at <= 2 energy still pass 13.8%) and not the hold. Archive
  health is fine (resume 18s, 1.1 GB), but step 2 spent 50% of its tries in Norfair and 0.2% at the frontier. Acting
  on: let gen16 run 2 more steps; kill line = still nothing above -2040 after about 2,000 archive tries at (5,11).
  Judge the energy probe on the (5,10) -> door leg. Freed 8.4 GB of Dec 4 bench snapshots (runs/ 66 -> 58 GB,
  under the 80 GB cap). Open: weight the archive's tries toward its newest cells (offline replay test first); a
  disk-headroom line in the step log.
- **Code review (Dec 6; chain-v4 6335b2a, which gen16 runs).** Nothing in the code blocks spending 5 missiles in (5,8)
  and walking into (5,7): the room past the door is new to the archive, so spend-to-open keeps that save, and it
  joins the run. But: (1) saves after 1-4 hits are dropped (same room, fewer missiles), so the whole door job must fit
  in one try; (2) spend-to-open lowers a lineage's floor for good: 324K of 1.38M archive saves hold < 5, and 749 of
  the 1,947 at the door hold 4; (3) the chain ends after 2 quiet steps, and no new pickup can come (119 rooms = all
  reachable unarmed), so I raised gen16's chain_patience 2 -> 6 in its settings; (4) a changed --hold text
  discards the archive and then returns None, which would kill the chain and its door frontier. Disk: about 10 h of
  headroom (facts 63 GB, cap 80). Archive resume grows (5 GB, 98 s at 1.38M saves). Sent for fixing: disk (discard
  old runs' facts in batches), never discard-then-None, archive identity by byte set, a door-rate probe, the floor rule.
- **Disk and the spend floor (Dec 6).** Discarded gen8-gen15 facts (82M rows): the facts now use 10.8 GB of the 80 GB
  cap. Spend-to-open fired about 15.8K times on new dead-reckoned screens (long rooms and shafts), and only 3 times on
  a first visit to a map cell. So lineages dropped below 5 for good: 324K of 1.38M saves, and every 4-missile save
  at the door had lost its 5th in (5,9). Fix: a save keeps its lower count only inside the room where it spent it;
  any other known room needs the full 5 again. Probe from 2,000 near-door saves, 28M frames per arm: (5,7) reached
  at 0.54M with the rule (318 saves), never without; new cells elsewhere 63 vs 59. Going into chain-v4, with the
  haul bytes pinned on the archive's hoard list.
- **Audit (Dec 6 ~06:50; gen16 beyond the red door).** gen16 holds Morph Ball, Bombs, Long Beam, 2 tanks and missile
  capacity 15, and covers 206 rooms (Brinstar 103, Norfair 29, Kraid's area 74). But Bombs and the Long Beam sit on
  different lineages. The next wall is Kraid's door: the ROM gives Kraid's room (29,8) a red 5-missile door. The
  main run reached (29,9) in front of it, but holding 0-4 missiles; the archive (all holding 5) stopped at (29,11),
  with energy at most about 10. Kraid's room is a dead end behind a red door, so under the floor rule a killer needs
  about 15 missiles to leave. Health: main resume 7.9 GB / 161 s at 665K saves, archive 5.1 GB; anon memory grows
  about 1.5-2 GB per cycle, so it binds in about 6-8 h; disk is fine (11 GB used). Acting on: a Kraid door probe, a
  two-way join (the archive adopts main saves holding the haul), the floor resetting after acquisitions, and a
  memory guard that stops at a step boundary. Track "most items on one save" as the progress measure.
- **Audit (Dec 6 ~08:50; gen16 at Kraid's door).** The archive can never keep a save inside Kraid's room:
  spend-to-open needs a room new to the archive, and Kraid's room maps onto dead-reckoned screens the archive already
  knows from (28,8) and (29,9). So 0 archive saves in (29,8), against the about 26 expected from the main run's rate.
  Room identity has now been wrong both ways: too fine for the red door's corridor, too coarse here. The main run
  enters Kraid's room often (972 entries, 5,178 saves), but always with 0-2 missiles and Bombs+Morph only, and
  Kraid's HP byte stays at 85-96: no kill. 80% of its entries span tries (the door opened on an earlier try).
  Richest saves: 13 missiles at (29,10), 10 at (27-28,9), and they get almost no tries at the door. Most items on one
  save: Bombs+Morph+Ice; the Long Beam never joins another item. Throughput: 7-minute chunks cost 33% of main
  frames, and workers matter little (main process bound; about 10 min per cycle in resumes and merges). Set
  chunk_minutes back to 10. Next: fix "room new" for spend-to-open (e.g. "crossed a door since spending", or keep
  the spent floor until the lineage crosses a door), tested offline on the 972 entry saves; then a probe from the
  13- and 10-missile saves. A challenge test is worth a slot: the plain main run (with refills) vs the archive on
  "Kraid HP below 85". Guard: log map cells new to the archive whose screen it says it already knows.
- **Code review (Dec 6; chain-v4 6335b2a..7d85f15).** 7d85f15's streamed resume rebuilds exactly the same archive
  (every field matched 4d4a718's on a 32K-row test, at three budgets). The memory guard's stop leaves the run
  resumable, but resumes are still growing (chain 6.4 -> 8.8 GB over s10-s13; main about 12 GB), so a restart would stop
  again within a cycle. Confirmed: lineage floors vanish at resume (93 of the archive's 97 acquiring rows are
  retired, and the rebuild only walks live parents, so 4,510 live descendants lose their floors). Latent:
  new_archive copies the run's acquisitions with the run's row numbers, so floors land on unrelated archive rows.
  Possible: pruning can drop fresh seeds and adopted or acquiring saves; a changed haul would freeze the old
  archive under the full floor. Per-row memory is still several hundred bytes (Row objects, style blobs, history).
  All sent for fixing, memory first.
- **Door-crossing escape (Dec 6, chain-v4 b6fcaab; gen16 switched).** A save below its lineage's floor is kept only
  if its try crossed a door before it: a camera move of over half a screen made while the game ignores input
  (explorers.DoorWatch). It then writes a floors row, so its lineage goes on at the lower amount. This replaces
  "room new to the archive", which was wrong in both directions (too fine in the red-door corridor, too coarse at
  Kraid). Offline on the main run's Kraid entries: 4 of 8 spending entries caught (camera jump: 1), and 64% of the
  "opened it on an earlier try" lineages; about 8% of spends elsewhere let through. Probes from gen16's saves: red
  door: 543 saves past it in 28M (old rule 318), 69 new cells vs 63; Kraid: 1,387 saves in his room (397 still
  holding 5), the HP byte down to 91 from 96, no kill yet.
- **Audit (Dec 6 ~10:50; gen16 at Kraid).** The archive was essential for the red door: every armed Kraid-room entry
  the main run made descends from saves the archive handed it in steps 6 and 8. Since about step 9 it has added
  nothing (the main run is flat at 238-239 rooms, and the archive has 0 saves in Kraid's room), yet it takes about 44%
  of wall time. The main run chips at Kraid by itself (lowest real HP 80, from the beam; "HP 16/4" saves are other
  enemies in slot 0, so check slot 0's type). No save brings a full load to Kraid: 10,968 archive saves with 10+
  missiles and 150+ energy sit far from the door. The step-16 diagnosis: the archive's (29,9) saves sit east of the
  door and holding exactly 5 can't push west; the main run holds 8.9K armed saves at places the archive lacks, 147
  inside Kraid's room. Next: adopt by place (being built); a 10-minute race from the richest near-door saves (plain
  explorer vs --hold 4217=10); a "loaded frontier" focus pool as the simpler replacement for the chain at this
  wall. gen16's systemd limit stops it at 03:40 Dec 7. Facts grow about 3 GB/h, so they'd be near the 80 GB cap by
  then: trim before any relaunch.
- **Audit (Dec 6 ~13:00; gen16 after adopt-by-place).** Adoption got the archive into Kraid's room (1,475 / 2,440 /
  2,919 saves in steps 18-20) but didn't help the damage: the archive's lowest real Kraid HP is 80, the main run's
  71, and every save at HP 71-83 holds 0 missiles (often 0 energy). No kill. Correction: "HP 16" with type 0C is the
  fake Kraid at a fixed spot (y=104, x=140); real Kraid needs type 0C/0D and y > 140. The chain will likely end on
  patience at step 23 (0 rooms new to the archive for 6 steps); let it. Disk: saves are 22 of 28 GB, 75% of that
  float64 supplies that are all whole numbers 0-255, so uint8 cuts saves to about 7 GB losslessly. The facts should
  reach about 65-73 GB at the 03:40 stop. Recommendation: start fresh on the final code rather than resume gen16
  (three code versions, known-bad floors), after exporting the Kraid-room and richest near-door saves. Next: a
  seconds-long Kraid damage probe (missile vs each beam) to learn whether any hold amount can win; uint8 supplies;
  a metroid.py real-Kraid-HP function with a test; labels for seeded rows.
- **Code review (Dec 6 afternoon; chain-v4 7d85f15..124b41a).** Confirmed on gen16's archive: the door escape lets a
  save through if its try crossed any door before it, even when the spend came after the door. Each such save
  writes a lower floor for its whole lineage, so the archive slowly turns unarmed: of 54.5K floor rows for missiles,
  30.2K are below 5 and 11.7K are 0. Also: the running DoorWatch isn't the rule that was scored offline (it probes
  once per move with a 4-step probe); it counts the nametable flip (-240) as a move; its probe costs about 11% of
  archive frames; uint8 supplies are told apart by blob length (fragile); reddoor.py still reads float64 raw; a
  crash retry leaves retirements and acquisitions at reused row numbers. Nothing crashes gen16. All sent for
  fixing, the ordering of door vs spend first.
- **Kraid race and damage probe (Dec 6).** A missile takes 4 of Kraid's 96 HP, a beam hit 1, so a full 15-missile load
  gives at most 60 and a kill needs about 36+ beam hits survived in the room. The race from 90 Pareto-rich near-door
  saves, 28M frames per arm, 2 seeds: plain explorer HP 88 / 76 at 20M; --hold 4217=10 HP 83 / 85 (it hurts Kraid
  earlier, at 1-2M, but no better by 20M). Every arm walks in with 1-3 missiles, because the door takes 5. No kill.
  So no missile hold wins at Kraid: the thing to carry or select for is energy. Next test: the same race with an
  energy hold or energy-ranked seeds. gen16 stays on dad7025 until the review fixes land (124b41a's uint8 format
  is pushed but fragile).
- **Energy race (Dec 6).** The same 90-seed race near Kraid, seeds ranked by energy. Holding energy and 5 missiles
  carries energy in (one save held 9 full tanks inside) and lowers Kraid's HP a little earlier (78-84 at 20M vs 82-92
  plain). But every entry into Kraid's room has 0 missiles (the door takes them), and 20-28M frames land only 10-20
  HP of hits. No kill in any arm. Holds have done what they can here; the gap is landing many hits in one life.
  Measurement fix: real Kraid HP is read only in his room (2,29,8), because type-0C/0D enemies elsewhere read as
  "HP 190". Next: attention in the fight, i.e. depth on records (a try that lowers a dominant moving measure, such
  as Kraid's HP, gets follow-up tries from that save), checked offline and with a probe first.
- **Pre-relaunch audit (Dec 6 ~15:00).** gen16 averaged only about 115K frames/s (the unit can do 377K): main and
  chain take turns, and resumes now take about 38% of each cycle. It switched code 9 times. Plan for gen17: chain-v4
  0ba80cb pinned by SHA, gen16's final settings, no probe branches. Export Kraid-room and richest near-door saves,
  then discard gen16's facts (otherwise gen17 hits the 80 GB cap in about 4 h). Highest risk: the door rule that
  will run (776e6ef) was changed after its probe and is untested at the red door; rerun the 3-minute door probe.
  The code has never started from power-on through a first missile chain: run a near-missile smoke test. The
  chain's patience never fired in gen16 (any 1-2 new rooms or a seed reset it); proposed: quiet = fewer than 3 new
  rooms, seeds don't reset it, patience 3, replayed offline first. Kill lines: missiles by 2 h, armed at the red
  door by 3.5 h, past it by 5 h, Kraid's room by 9 h, Kraid HP below 71 within 4 h after that. Honest read: without
  a Kraid-fight fix, gen17 is a 9-13 h reproduction of the red door on final code, not a 24 h run.
- **gen17 ready (Dec 6 late afternoon; chain-v4 0db80a7).** Door probe at 2 steps each way: the 1-step probe missed
  the red door (first pass at 15.2M on seed 1, never on seed 2); 2 steps pass at 2.0M (972 saves by 28M), for about
  6% more frames per try. Patience that fires (quiet = fewer than 3 rooms new to the archive; seeds don't reset it;
  patience 3; only a new item bit or ammo byte revives the chain): on gen16's replay it never stops near the red
  door and ends at step 16. Near-missile smoke test: two chain steps on one archive, holding 5 missiles, with seeds,
  adoption and new rooms. The export of gen16's Kraid and near-door saves is scripted for after its 03:40 stop.
  Narrow record chains didn't move Kraid either (HP 85/86; the lowest-HP save got 0 tries); Kraid stops here for now.
- **Code review (Dec 6 evening; chain-v4 124b41a..0db80a7, what gen17 would run).** Nothing crashes. Two ways to waste
  gen17: a pickup that can never be seeded makes revives() fire every time quiet reaches patience, an endless
  revive loop (confirmed by probe); and the "new bit" revive test misses counter bytes (a 3rd energy tank, 3 = 1|2,
  doesn't revive). Also: a name-table flip mid-scroll resets DoorWatch; export_saves doesn't copy floors (a --hold
  resume of the export would hold everything to the full amount) and doesn't fail on an empty export. The handover
  script already writes gen17's settings without chain_patience, so the default 3 applies. Fixes going in before
  03:40; the handover script will be restarted on the new commit.
- **Audit (Dec 6 evening; a boss-health signal, offline on gen16).** Likely root cause of "the lowest-Kraid-HP save
  gets no tries": records are keyed by (dead-reckoned screen, byte), and Kraid's room shares screens with the corridor
  (28,7-9), where enemy slot 0's HP (byte 1035) holds corridor enemies at 0-2. Only 54 of 409 byte-1035 records on
  screen (5,14) are Kraid. Each worker keeps one low per key, so after a corridor enemy at 0, a Kraid hit (e.g. 92)
  never counts as a record (from code and counts; to confirm by probe). Generic boss signal: the byte is set to the
  same value on room entry and falls at least 10-20 distinct steps below it, rarely rising. With true rooms, 1035
  is the only Kraid-room measure that passes, and 23 measures pass map-wide at 20 steps. Fails: "few rooms" (slot
  HP is shared), "drops follow a fire press" (beam hits don't line up), ammo correlation. Plan: key records by
  (room, byte, value at entry); filter record chains to measures passing the boss signal; probe and race first.
- **Kraid records race (Dec 6 night, unit).** Real cause of "Kraid's damage makes no record": the per-worker record gate
  (a measure needs several records, all one way, inside one worker), not the corridor sharing screens (3 of 155 drops).
  Only 0-6% of real HP drops were byte-1035 records. Race from 2,005 exported gen16 saves (1,705 in Kraid's room), 28M
  frames, 2 seeds per arm: base (b871e0c) lowest real Kraid HP 71 and 73; open gate plus boss filter 65 and 69. That is
  within noise, and the open gate floods the archive: 730K record places per run against 46K (16x, flat over time,
  3,122 distinct bytes), with 5x the saves and more time. No kill in any arm. Conclusion: stop on Kraid records.
  Kraid so far: holds (missiles, energy), record chains (broad and narrow) and an open record gate all land within
  noise of the plain explorer; the wall is landing about 36 beam hits in one life. Not tried: a generic "survive
  longer" drive, route cleanup (shorter ancestry), or a different class of idea.
- **Audit (Dec 6 night; is Kraid winnable).** gen16's Kraid-room saves (4,557 stored states read) are much poorer than
  the honest kill's start: 1 energy tank (max 199) vs 2 (299); missile capacity 5 vs 15; items byte 0x6878 = 17
  (Bombs + Morph, no Long Beam) vs 21; highest energy 99, missiles at most 5. The Bombs and Long Beam sit on different
  lineages, so no save holds everything (the lineages that did hold capacity 15 and 2 tanks never entered Kraid's
  room). HP lost in the room doesn't track energy at arrival (the saves aren't independent lives). The honest kill
  came from search chaining many lives: random play from the honest 2-tank save takes only about 2.4 HP per life (95%
  die, median 1,245 steps). Cache still holds the honest saves (cache/kraid-honest*.state) and the seg1-4 videos.
  The 10-minute hook misreads a try count of 840 as seconds. Next: edited-resource probes from a gen16 Kraid save
  (+Long Beam, +299 energy, +15 missiles) and the explorer race from the exported saves with those edits, to see
  whether arrival resources are the whole wall. If so, the generic fix is a progress measure that values the most
  items on one save, so lineages merge their pickups.
- **Code review (Dec 6 night; chain-v4 0db80a7..b871e0c).** Nothing crashes or stalls; no probe-branch code (record-depth)
  leaked into chain-v4. One real gap: checks/export_saves.py drops floors that come from acquiring rows (it writes
  acquisitions with row NULL, which own_acquiring_rows ignores), so exported saves below a pickup lose that floor and a
  --hold resume from the export holds them to the full amount. Smaller: the revive-once rule fires more often on item
  bytes picked up in a different order (bounded, about 3 steps each); acquisitions has no (run, byte) index, so an
  unseedable revivable pickup rescans every chunk; export_saves isn't idempotent into an existing file; kraid_race and
  export_saves disagree on run names; a mutable default on ChainState.revived. Queued behind the Kraid experiments.
- **Audit (Dec 6 night; item fragmentation).** Every one of the 85,581 exported Kraid-cell saves holds 1 tank and Bombs +
  Morph (4216 = 17); none has the Long Beam, a 2nd tank or Ice, and capacity is 5 (98.5%), 10 (1.0%) or 15 (0.4%). The
  run's acquisitions show 3 incomparable item bytes (17 Bombs, 20 Long Beam, 145 Bombs + Ice line) and none ever shows
  21 or 149: no try ever merged two of them. The run's "items" metric reports the union across lineages, which hides
  this. Real bug (generic): explorers.beats compares item bytes numerically (145 > 21 > 20 > 17), so a save with only
  the Long Beam "beats" one with Bombs, and bit-flag bytes behave as counters. Proposed: one 0/1 column per bit for
  flag bytes (decided from the tally: flags only ever add bits), so lineages with different items stay incomparable.
  But the edited-resource race (Long Beam + 299 energy + 15 missiles applied to the exported saves) plateaued at
  Kraid HP 62, flat from 10M frames, no kill: arrival resources are not the whole wall. Next: run the current explorer
  from the honest kill's own save (the control); diff it against the exported saves, and against the code of the
  Dec 3-4 honest run if it fails.
- **Generality ledger (Dec 7, audit of chain-v4 b871e0c).** No Metroid RAM addresses outside metroid.py (and the grading
  files progress.py, journal.py labels): the coupling is in assumptions, not addresses. Ranked by how likely each is to
  break a Zelda run silently: (1) contingency.py AXES finds the player's height byte by pressing A ("jump"); in Zelda A is
  the sword, so the y byte is wrong and every place key is off; (2) DoorWatch / kept_holding: every Zelda screen edge is
  a locked-input full-screen scroll, so the spend-floor escape opens after any spend plus a screen change and stops
  constraining anything; (3) dead reckoning (CUT, SETTLE_STEPS, SCROLL_RANGE, recognise) assumes cumulative scroll and
  room = position // 256, but Zelda resets scroll per screen and swaps nametables; (4) hoard.ammo needs a pickup freeze that
  raises a spendable to the value of a never-dropping companion byte: Zelda keys, rupees and bombs have none, so the
  chain would silently never start; (5) hoard.kinds' SPENT_RATIO = 2 and SMALL_SHARE tuned on Metroid miss keys and
  rupees; (6) ROM path and start_game; (7) explorers.died is memory[0x1E] == 4, Metroid's game over, a different
  variable in Zelda; (8) LONG_FREEZE, IDLE_STEPS, LISTEN_STEPS tuned on Metroid's 56-step jingle, and START opens
  Zelda's subscreen; (9) REPEAT_PROBABILITY and long holds suit runs and jumps, not taps (slower, not wrong);
  (10) shaft ladder, QUIET_ROOMS and PATIENCE numbers suit long corridors. Fix ideas are one line each in the audit.
  The proposed "Zelda smoke probe" is parked: Zelda stays held out until Metroid is beaten.
- **Code review (Dec 7; the Kraid measurement code).** No new chain-v4 commits (still b871e0c). The measurement behind
  every Kraid conclusion is biased: checks/kraid_race.py reads "lowest real Kraid HP" and the statue (kill) byte only
  from saves the archive KEPT. offer() drops a visit that a kept save beats on the hoarded bytes, and a damaged-Kraid save
  that also spent missiles or energy is beaten by an unspent one at the same place, so it is retired and its state
  deleted. Arms with a hoard list (honest, edit, gen16 seeds) lose damaged saves; the empty-list arm keeps more, so
  honest 34 vs empty 19 may be measurement, and a real kill might leave no kept save with the statue byte. The same
  blind spot is in the explorer itself (Kraid's HP isn't hoarded). Also: printed frames are the requested cap, not the
  frames reached (kedit's "400M frames, 560 s" was time-capped); the table stops at 40M; "most energy inside" read junk
  (9 tanks); the run's 22 workers / 9 minutes settings aren't what's committed (16 / 30); one seed per arm is too few
  (arms with 2 seeds differ by 7-17 HP). The edited-resource arms apply the right bytes and keep them. All Kraid
  race numbers above this entry should be read with this caveat. Fix: log the lowest real Kraid HP and the statue byte
  per try, then rerun the controls.
- **Audit (Dec 7 early; the explorer's own retention of "lowest Kraid HP").** What protects it: only the record place copy
  (key ("record", room, byte, value), so an unspent save at another HP can't dominate it; records_to_keep keeps each
  measure's min and max and the 2 newest, and on resume most_valuable protects them only for "moving" measures). The map
  place copy (position only) is NOT protected: beats drops it for an unspent save with more missiles or energy, or on a
  shorter path alone (with an empty hoard the shorter path wins, and the damaged save came later). The bigger leak is
  upstream: a record is offered only if the byte is rare in the room, leads 2:1, this worker has 3 records there, and
  this worker's own low is beaten; _records is per worker and never resets, and slot 0's HP sits at 0-2 for corridor
  enemies, so a Kraid hit rarely becomes a record (0-6%). The honest kill is Nov 26 (bbdd118), not Dec 3-4: its code
  kept every record forever (RECORDS_KEPT, records_to_keep, moving_measures and record_frontier came Dec 1-2; fed10f4
  "retired Kraid at 13 HP within minutes"), used a strictly one-way gate (went_down != went_up), a hand-made room, and
  a hand --keep-more 4217,263. Smallest changes ranked: measure the leak per try first; global record extremes
  shared through the updates log; add a signed extreme of moving measures to the map compare; skip dominance for a save
  that is a record for its room. Meanwhile a per-try rerun (/tmp/m-honest-1.out, Dec 7 01:37) from the honest save
  with today's explorer killed Kraid at 6.9M frames (HP 70, 70, 11, 0 at 1, 2, 5, 10M). The earlier "34 flat" read
  kept saves only; the fix agent is explaining the difference and running the other arms.
- **Audit (Dec 7 ~04:50; Kraid kill rate, idle time, next walls).** The honest save (cache/kraid-honest-2tanks.state, 299
  energy, 15 missiles, Long Beam) with today's explorer: per-try measure, 22 workers, 90M frames: seed 1 killed Kraid at
  6.85M frames (HP 70, 70, 11, 0 at 1, 2, 5, 10M), seed 2 reached HP 28 and stayed (no kill). Kept-save arms: honest seed 1
  with 16 workers stalled at 34 over 190M; fresh archive 19; gen16 row 36946 with resource edits 62 over 400M; gen16 as
  saved 65-73. So about 1 kill in 3 from the honest save so far (n = 3), and no gen16-derived save has come near one.
  The first result doesn't replicate cleanly: ctl-honest-1 (16 workers, kept saves) and m-honest-1 (22 workers, per-try)
  are different random streams. No kill route exists yet (kraid-kill-honest-1.steps is 0 bytes: it predates the commit
  that writes it). Unit idle: about 8.8 of the 9.7 hours since gen16 stopped (19:07 to 04:50); the fix agent went idle
  twice after saying a queue was "running"; busy bursts total about 55 minutes. A watchdog script is written, not
  installed (/tmp/unit-idle-watchdog.sh: an agent writes /tmp/expect-running; cron alerts if load is under 1 for 10
  minutes). Fix: the race queue now runs from a plain shell script on the unit (/tmp/kqueue.sh), not through an agent.
  After Kraid, the ranked walls: the Kraid-shaft climb back to Brinstar (the hand route needed --familiar); the Brinstar
  column-11 shaft then Norfair; the lava corridor and Ridley's door; Ridley's fight (needed turbo fire, still an env
  flag); the lair exit; Tourian and Mother Brain (missiles, and the hand --stay cell lists). Saves for each are in cache/.
- **Code review (Dec 7 morning; branch kraid-measure 4307361).** The per-try measurement is correct and doesn't change
  behaviour (no extra RNG draws, emulator calls or ordering; a few byte reads per step, plus a 6-slot scan in Kraid's
  room); frame stamps use one main-process counter, so the "by M frames" columns are consistent across 22 workers (they
  lag by the tries in flight, equally for every arm). Bugs in checks/kraid_race.py: the log glob matches seed 1 against
  seeds 10-19 and crashes on a folder with no kraid.jsonl; "final" takes the last line of the last folder in string
  order (-c10 before -c2) instead of the minimum; a kill at frame 0 is lost to "x or inf"; a kill already set in the
  start state counts as a kill; the kill-route writer assumes the replay start state equals the oracle run's start
  (seeds exported with a tail vs None differ), and an empty .steps file isn't flagged. Possible: a stale corridor
  0C/0D enemy with y > 140 right after a room change could read as Kraid. No new chain-v4 commits. Queued for the fix agent.
- **Kraid race queue (Dec 7 05:00-05:35, per-try measurement, 22 workers, 90M frames, current explorer b871e0c).**
  Lowest real Kraid HP at 1 / 5 / 10 / 90M; kill:
  honest save (cache/kraid-honest-2tanks.state, with gen16's tally): seed 1 70 / 11 / 0 / 0, KILL at 6.85M frames;
  seed 2 72 / 44 / 28 / 28; seed 1 repeated 72 / 56 / 47 / 36; seed 3 71 / 12 / 12 / 11. Honest save, fresh archive
  (no tally): seed 1 62 / 45 / 45 / 45; seed 2 50 / 47 / 47 / 31. gen16 save row 36946 with the three resource edits
  (Long Beam, 299 energy, 15 missiles): seed 1 72 / 52 / 52 / 39; seed 2 53 / 24 / 13 / 13. So the earlier 'gen16 saves
  edited plateau at 62' was a kept-save and time-cap artifact: arrival resources were the whole gap between gen16's
  Kraid-room saves and the honest save. The remaining wall is a stall: HP falls fast over the first 5-10M frames to
  somewhere between 0 and 47, then nothing improves for the remaining 80M; 1 kill in 8 runs. The per-try
  measurement fixes are on branch kraid-measure c3e9a89; a stale corridor enemy does not read as Kraid at the door
  (13 crossings, 12 steps each). Next: protect the extreme save of each measure per room from dominance, tested on
  the honest save, 3 seeds per arm, and 3 more baseline seeds now running.
- **Audit (Dec 7 ~06:00; why the Kraid fight stalls).** Read from the finished honest-2, honest-3 and bis-0-2 databases:
  an energy wall, not a search or retention failure. Every live low-Kraid-HP save has 0 energy and no reserve tank
  (honest-3 HP 11: 0 missiles; honest-2 HP 28: 3 missiles; bis-0-2 HP 13: 13 missiles); no live save has HP <= 30 and
  energy above 59; saves with resources have Kraid at 71-96. The lowest saves are all still live at 90M frames, so
  retention (--keep-extremes) can't be the cause; tries from them die 98-100% with no gain, and they are 63 tries out of
  304k (the room holds 38k-68k saves, mostly at HP 96-71). Energy refills do happen in the room (orbs: +5 on about 2%
  of in-room edges) but never end up in a low-HP save. About 78% of tries after 10M start from now-retired saves
  (HP unknown). Unknown: whether Kraid's HP resets when you leave the room (leaving costs 5 missiles, as does entering);
  40 and 10 cases of HP rising along an ancestor chain all stayed in the room (respawn or a slot reload?). Next: an
  offline Pareto front of (Kraid HP low, energy high); a leave-and-return probe from the HP-13 save with 13
  missiles; if HP resets, the lever is avoiding damage while landing hits, i.e. a compare/selection that values the
  front. The keep-extremes race is stopped.
- **Pareto front and leave-and-return probe (Dec 7 morning, on the finished race DBs).** Pareto front of (Kraid HP low,
  energy high) over the live saves in Kraid's room: 4-10 points per DB; no save has HP <= 50 and energy >= 100 in
  honest-1, honest-2 or e-base-1; a few exist elsewhere (honest-3 HP 28 / energy 119 / 1-3 missiles; bis-0-1 HP 39 /
  159 / 0; bis-0-2 HP 45 / 139 / 15 missiles). Tries from front points lowered HP no better than random room saves (0
  vs 0-6 HP-lowering children) and died 70-84% in the honest DBs vs 5-17% for random room saves; front points got only
  about 60 tries. New fact: the "energy 0" low-HP saves are death frames, not live low-energy saves. The four bis-0-2
  saves with HP 13 / 13 missiles have Samus's status byte $0300 = 8 (dying); two are in game mode 4 (game over), two
  go there within 240 idle frames. So the explorer's lowest-HP records are the moments a life ends: they cannot be
  continued from, and Kraid's HP can't be carried between lives. A win needs about 96 HP of hits in ONE life with the
  energy it starts with; that is the fight itself (dodging while landing hits), not retention or resources. The
  leave-and-return probe could not run (no live save with enough energy and a route to the door); whether Kraid's HP
  survives leaving and re-entering is still unknown (the HP-45 / 139 / 15-missile save in bis-0-2 is the one to use).
  The keep-extremes race was dropped; its baseline seed 1 reached Kraid HP 6 at 90M (no kill).
- **Honest-save baseline, completed (Dec 7 07:20; per-try measure, 22 workers, 90M frames, b871e0c + kraid-measure).** Final
  lowest real Kraid HP over 8 runs from the honest save: kill (seed 1 at 6.85M), 6 (e-base-1), 11 (seed 3), 25
  (seed 6), 28 (seed 2), 32 (seed 4: 83M frames), 36 (seed 1 repeated), 43 (seed 5); at 10M frames: 0, 12, 12, 30, 28,
  36, 47, 56. One kill in 8 runs. The records audit (Dec 7 ~07:00) corrected stale claims in README, MILESTONES and ACK
  (the Dec 1-2 'Kraid beaten' was the old hand-made run; the generic explorer has not killed a boss in a full run).
  Next: a try-level net reward (HP gained minus energy lost per try) as a flagged branch, offline check first.
- **Life-credit race (Dec 7 09:00; honest save, 22 workers, 30M frames, per-try, branch life-credit ab488aa).** A try-level
  reward (HP gained on moving measures minus lambda x energy lost): lambda 1, seeds 1-3: lowest Kraid HP 10, 34, 42,
  no kill; lambda 0 control, seeds 1-3: 38, 45, 0 with a KILL at 7.1M frames. At 10M: lambda 1 mean 30, lambda 0 mean
  28, the 8 plain baselines mean 28. No measurable gain or loss: not worth building on. The offline signal was weak
  (mean reward under 1 HP per try) and the live results agree. Kills so far from the honest save: 2 in 14 runs. First
  renderable kill: its route is 490 steps from the honest save (about 33 seconds of game time), replays exactly
  ("replay ends at the save: True"), videos/kraid-kill-lam0-3.mp4, on the Tapes page. A win takes about 96 HP of hits in
  one life; the explorer finds one in roughly 1 run in 7-9.
- **Code review (Dec 7 midday; the Kraid probe branches kraid-measure c3e9a89, keep-extremes, life-credit).** The kill in
  videos/kraid-kill-lam0-3.mp4 is real: replayed independently from cache/kraid-honest-2tanks.state with the plain 490
  steps, no other code: Kraid HP 96, 89, 72, 70, 67, 47, 39, 19, 15, 10, 9, 3, then the statue byte $687B first sets at step
  489 with HP 0, final memory equal to the saved state; the race's seed row is byte-identical to the cache file and no
  RAM poke exists in the explore path. Confirmed bugs in life-credit: the reward counts supply spending (energy,
  missiles) as boss-HP progress (so lambda 0 rewards spending); the energy charge reads the raw 0x107 byte (a death with
  2 tanks costs 11%, hits under 10 energy are invisible); the drop is measured from the start save's byte, not the try's
  first value. So the 'no gain from life-credit' result is void until it is fixed and rerun. keep-extremes doesn't
  survive resume (archive_from_facts re-offers saves while the flag is still False, and the extremes dict isn't
  persisted) and can grow without bound; its race never ran with it. Worth keeping for chain-v4: the per-try Kraid
  measurement, kraid_lib (after fixing route_from_seed, which appends the seed row's own tail and crashes at a root
  run), and the kill-route writer with the start-state fallback.
- **Life-credit, fixed and boss-filtered (Dec 7 midday; honest save, 22 workers, 30M frames, per-try, branch life-credit).**
  Fixed reward (non-hoarded measures only, energy from metroid.total_energy, drop from the byte's value in the room):
  lambda 1 lowest Kraid HP at 30M 24, 20, 48; lambda 0 45, 30, 37; no kill; the credit log shows junk counters lead
  (bytes 1572, 44, 1954, 1463, 1099: counters that fall through the whole game), Kraid's byte 1035 tenth. Boss-filtered
  (credit only measures whose value at room entry is the same in at least half the entries, with at least 20 distinct
  values below it and rises <= 1/4 of falls): junk gone (1-2 measures per run), but 1035 leads in only 2 of 6 runs
  (per worker, 20 distinct values below entry is rarely reached); HP at 30M: lambda 1: 25, 0 (KILL at 22.0M, 588
  steps, 1035 credited), 50; lambda 0: 29, 47, 52; mean at 10M 44 (plain baselines 28). One kill in six, in an arm where
  1035 was credited, among noisy baselines: not an improvement. Decision: stop life-credit for good. Kills from the
  honest save so far: 3 in about 20 runs across arms (plain 1 in 8). chain-v4 cd4a156 now has the per-try Kraid
  measurement, kraid_lib (route_from_seed fixed) and the kill-route writer; the life-credit and keep-extremes flags
  stay out. Kill routes: videos/kraid-kill-lam0-3.mp4 (on the Tapes page); lam1-2's lineage is exported on the unit.
- **Item-rooms design (Dec 7, Josh's choice).** The explorer has no reason to fetch an item another lineage holds:
  once one lineage visits the Long Beam room, it is "explored" for every save, so a Bombs-only save gets no credit for
  going there (gen16 ended with three separate item lineages, never one with all items). Design: a room counts as
  unexplored for a save unless a save with the same ITEM SET has stood in it ("a new item makes the old map new
  again"); saves with different item sets are never compared, which also removes the number-compare bug in beats.
  Josh's correction: items can be lost (the Ice Beam and Wave Beam replace each other), so item bytes are not
  "never go down": an item byte is one that changes at pickup freezes and isn't ammo; the item set is the bytes'
  current values, so a swap is a different set. Test first: from a Bombs-only save with the Long Beam room reachable,
  frames until a save holds both, with and without, 3 seeds x 10 minutes.
- **Rethink (Dec 7, Josh): stop patching walls with oddly specific rules.** Josh: "the run gets stuck and you analyze it
  and your solution is some oddly specific rule. That's going backwards in usefulness... rethink the red door and bosses
  from first principles to find the 10x idea." First-principles view: both walls fail because a place is only WHERE you
  are: "at the door with 5 missiles" and "at the door with none" look the same, and so do "Kraid at 90 HP" and "Kraid at
  30, Samus healthy". Holds, floors, door escapes, records gates and item rooms each bolt that missing state back on for
  one wall. Josh chose to test "slow-state places" first: a place = room + the values of the game's slowest-changing
  bytes, coarsened automatically so each room keeps a bounded number of places; no bytes named; with every special rule
  OFF. item-rooms is paused (branch item-rooms 2fbea24, built, not raced). The item-rooms audit gives the risks to
  design around: "slow" alone admits the play clock ($687D/$687E = 4221/4222: 4222 was even counted as a pickup in
  gen16, a live chain-v4 bug) and the game's pickup-history list (4230 count, 4231+ entries in pickup order, which also
  records doors); so slow bytes must also be player-caused (they don't change while the player idles).
- **Audit (Dec 7 afternoon; unusual + pushable).** Top points: (1) key a pushable counter by (room, byte): Kraid's HP
  $040B is enemy slot 0 HP everywhere, so crediting the byte run-wide rewards every enemy kill (life-credit's junk);
  (2) set the success bar before the race (kills out of 8 seeds vs plain ~1/8) and charge probe frames to the budget;
  (3) exclude saves where the game ignores input (dying) from counter records, reusing the generic beaten/listen
  check; (4) replace ">= 20 hits = boss" by "the probe can't finish it" (no number), maybe dropping the look-rarity
  half; (5) the probe costs ~384K frames per save; measure, subsample seeds, keep only arms that find counters;
  (6) run the leave-and-return probe (does Kraid's HP reset?); (7) at the red door pushable names the target but not
  the requirement (carry >= 5 missiles): check offline whether "a depth-N counter drained by one unit of your ammo per
  push" implies "carry N". Challenge: the Kraid wall may be survival, not detection; compare against no-damage plus
  the dying-save filter. Acting on: 1, 2, 3, 5 (folded into the pushable race), 4 and 6 (offline check started);
  7 after the race; leaks noted (scene_load=400, QuickNES palette offset in checks/unusual_looks.py).
- **Code review (Dec 7 afternoon; chain-v4 cd4a156..8e10060, probe branches skimmed).** The game-profile move and
  changed-bytes step check out as behaviour-identical (every constant compared; beaten() true only for the two ending
  saves among 222 cache states). Findings, being verified then fixed on chain-v4: the beaten check likely runs at
  nearly every try end (~16% of frames, may cancel the +13%); a run whose nix shell predates d4d9709 loads a stale
  shim and every chunk crashes; BEATEN saves dropped by the hold filter in hold forks; a restarted run after the goal
  keeps going; MIN_CHANGES removal is a small behaviour change (diff being measured); each profile value is aliased
  twice and the ladder gap rule exists twice. Probe branches: no-damage counts every hit as a death (feeds death
  traps; confounds that race); pushable-run's split places would crash on resume and its review isn't
  seed-reproducible.
- **Audit (Dec 7 evening).** Pushable's evidence is weak (kills 4/16 vs 2/16, p=0.65; HP<=20 at 30M 10 vs 5,
  p=0.16); proving it by kills needs 50+ seeds. Recommendations: (1) check the mechanism offline on the 32 race DBs
  (Pareto front of live Kraid HP vs energy per arm, share of tries spent in junk-counter rooms); (2) replay the kill
  routes for energy used: if every kill needs >150 energy, Kraid in a full run is an arrival wall (tanks), not a
  fight wall, and item-rooms comes back ahead of pushable; (3) only then race deep vs plain at Ridley; (4) junk
  counters: maybe harmless; otherwise power-of-two value buckets instead of DEPTH=20; pushable carries ~9 tuned
  constants (debt); (5) long-lived risks: archive_from_facts also trims, fades, re-keys and re-adopts, so the
  in-memory path must reuse it and a test must check memory archive == facts rebuild at each boundary; memory growth;
  stale-code guard; explicit chain-to-main adoption. Rework found: no-damage was dropped on Nov 25 and redone today
  (grep FINDINGS/ACK before building); the leave-and-return result was only in a commit message. Acting on 1, 2 and
  the records gap (offline agent), 5 (sent to the speed-fix agent); 3 and 4 wait on 1-2.
- **Leave-and-return (Dec 7, branch pushable-checks ca45825; checks.exit_search, checks.probe_trace,
  checks.damaged_kraid_saves).** Kraid's HP resets to 96 when Samus leaves his room and comes back. The red door's hit
  count resets once the door scrolls off screen. So damage to a boss or a door can't be banked by leaving: it only
  counts within one visit (and, for Kraid, one life). Answers the open question in "Pareto front and leave-and-return
  probe" (Dec 7 morning).
- **Unusual + pushable race, rounds 1-2 (Dec 7; branch pushable-run 46e703a, full detail in that branch's FINDINGS).**
  Honest Kraid save, 22 workers, 30M frames, per-try measure, 16 seeds per arm, plain = same branch without
  --deep-counters. Kills 4 vs 2; HP <= 1 by 30M 5 vs 2; HP <= 20 at 30M 10 vs 5; HP < 20 at 10M 0 vs 4; mean final
  HP 21 vs 29. Round 2 (death check once per new place, B-only probe) cut overhead from 15.6% to 7.1% of frames.
  Kraid's HP ($040B) picked in all 16 deep runs; junk counters (other bytes, mostly other screens) in 11/16.
- **Pushable mechanism, offline (Dec 7 evening; the 32 race DBs above).** Per run, the Pareto front of (lowest Kraid
  HP, most energy = 100 x tanks + energy) over kept saves in Kraid's room (2,29,8), in play, statue set counted as HP
  0, with death frames removed from the front (Samus dying, the game ignoring input, or a game over within 24 idle
  steps). Paired by seed, deep minus plain, exact sign-flip p over 16 pairs:
  | measure | plain mean | deep mean | deep wins/losses | p |
  | lowest live HP | 36.5 | 24.2 | 10/6 | 0.12 |
  | area under front (best energy at HP <= h, mean over h = 0..96) | 102 | 120 | 11/5 | 0.05 |
  | runs with a live save at HP <= 20 (best energy there) | 2 | 8 | 7/2 | 0.04 |
  | best energy at HP <= 40 | | | 11/4 | 0.37 |
  | best energy at HP <= 60 | | | 8/8 | 0.43 |
  The deep arm reaches lower HP more often, but at a fixed HP it doesn't hold more energy: HP <= 40 with >= 100
  energy is 2 runs each arm. Tries started in Kraid's room: plain 13%, deep 55% (8-92%); 64-93% of deep tries start
  in a split room. Junk counters cost: in the 11 deep runs with them, 11-83% of tries (mean 41%) start in a room
  split only by junk; those runs end worse than the 5 clean ones: lowest live HP 33 vs 5 (permutation p=0.013), area
  104 vs 153 (p=0.001), kills 1/11 vs 3/5. Deep seeds 3 and 5 (83% and 78% of tries in junk rooms) are the worst
  deep runs (HP 66, 63). Not randomized, so junk may be a symptom, but the direction is clear. Plain's fronts are full
  of death frames (seed 7: 16 of 22 front saves), which explains part of its weaker live front. Verdict: the mechanism
  is real but small (more tries at Kraid, lower live HP), and junk counters eat a large share of it; the clean-run
  numbers (3 kills of 5) are what a junk-free filter could aim for.
- **Kraid kill energy (Dec 7 evening; the 6 race kills replayed from the honest save, all replays match their end
  save).** Energy = 100 x tanks + energy; the honest save arrives with 299 (2 tanks) and 15 missiles.
  | kill | energy at first hit | lowest in fight | at kill | damage taken | missiles fired | Kraid HP from missiles / beam |
  | plain 7 | 299 | 0 | 0, trade (Samus dying, game over) | 299 | 15 | 21 / 75 |
  | plain 15 | 239 | 18 | 18 | 281 | 15 | 24 / 72 |
  | deep 1 | 259 | 19 | 19 | 280 | 15 | 20 / 76 |
  | deep 6 | 279 | 0 | 0, trade (Samus dying) | 299 | 14 | 28 / 68 |
  | deep 10 | 132 (after taking the room's energy tank, peak 399) | 12 | 12 | 467 (refills 180) | 15 | 8 / 88 |
  | deep 14 | 259 | 179 | 179 | 120 | 1 | 0 / 96 (beam only) |
  Five of six kills spent ~280-300 energy, two of them as trades; only deep 14 (120) would survive a 1-tank arrival
  (199, like every gen16 Kraid save). Missiles do little (8-28 of 96 HP, with 14-15 fired); the beam does the
  rest at ~3 energy per HP. So in a full run Kraid is mostly an arrival wall (tanks), not only a fight wall: with one
  tank the explorer needs a deep-14-style fight, which happened once in 32 runs.
- **Long-lived explorers (Dec 7; chain-v4 e3e8694..93d7568, Josh approved, incl. the focus change).** Each chunk and
  chain step used to start a new go_explore that rebuilt its archive from the facts, a cost that grows with every row
  ever written (gen16: 223 -> 561 s per main resume, ~half of each cycle). Now the main run and the chain each keep
  one `go_explore --serve` process (served.py) holding the archive in memory; an order is the chunk's usual command
  line. Between chunks it takes saves others added (`joined`: chain seeds, chain finds joining the run) and trims and
  compacts as a resume would (`compacted`, through the resume's own functions); tests/test_serve.py holds it equal to
  a facts rebuild chunk after chunk (trim and a foreign save included). A rebuild happens only at a real restart: crash
  or failed order, a new code commit (orders carry it), changed fixed flags (e.g. a new --hold), or the owner run.py gone.
  A focused chunk is now a choice mask on the whole archive (Archive.focus) instead of a partial resume.
  Timing (unit, 440K-row snapshot, 0.75-min chunks; another agent loaded the unit, so frames/s isn't comparable):
  time outside exploring per main chunk 43.6/42.0 s -> 15.6/18.0 s (resume 27-28 s -> compaction 5.4-6.3 s); chain
  steps' archive load 4-8 s growing -> 2.5-3.1 s. kill -9 of run.py, then restart: rebuilt 136,746 saves, the same
  count the in-memory compaction had just made, and went on. Memory: about the same, plus the idle archive's process
  (~1-2 GB here); workers dominate (each holds its own copy of every live place, ~0.65 GB at 440K rows). Caveat: after
  compaction the known places match a rebuild as a set; the visit kept for one can differ after a hoard byte is dropped
  and re-added. Next: one shared copy of known places for workers, then main and chain side by side.
- **Give up, come back stronger (Dec 7; branch give-up 0ea6020 = item-rooms rebased on chain-v4 e3e8694, flag
  --item-rooms).** Josh: "I've died at Kraid too many times, I give up", then return once stronger, and "re-exploring
  the whole map after every upgrade is a good idea". Built on item-rooms (a save's item set is part of its place, so
  after a pickup the whole map is new for that lineage and death memory splits by item set). Added: (1) give up: a
  choice place where tries died 3 times (GAME.death_trap) finding nothing gets no attention from the archive (chains
  already dropped such places; before, the main archive ignored deaths); (2) the newest item set is its own pool, its
  share learned from what it finds; (3) item bytes leave out bytes that change outside a pickup: the play clock (an
  80K-frame idle probe of the start state) and item bytes a worker saw change with no picture-still freeze within 3
  steps (the pickup-history list, which also records doors); item bytes relearn at each confirmed acquisition,
  separately from the hoard list (forcing the hoard relearn there churned the list and stalled a run); (4) resuming a
  run saved without the flag keys its places as holding the start's items (no width assert). Tests: 3 new, full suite
  96 passed.
  - Which bytes defined strength: 4247/4248 (a history entry) and the play clock left the list as designed; 4230 (the
    history count) stays until the run opens a door. Final lists: 4218 (max missiles) +- 4230, 4215 (tanks) + 4230 once,
    or nothing. Junk from the first relearn on a tiny tally (31, 231, 726-767, 1114, 1581, 1651) and once later (1842,
    item-4) made 1-16 item sets per run, mostly junk; real ones were 2-3.
  - Kraid (cache/kraid-honest-full.state: in Kraid's room, 1 tank, 199 energy, 10 missiles; the room's own tank is
    ~143 steps away per the deep-10 kill route), 8 seeds per arm, 6-7 workers, compared at 34M frames: second tank
    plain 0/8 (seed 2 got it at 34.9M), give-up 1/8 (seed 2 at 6.3M); Kraid fought holding 2 tanks only in that run
    (kept saves, lowest HP 72); kills 0/8 vs 0/8; lowest Kraid HP (per try) plain 44, 54, 47, 61, 52, 42, 44, 47 (mean 49)
    vs 44, 55, 63, 64, 68, 62, 72, 66 (mean 62, worse in 7 of 8 pairs); rooms plain 13, 13, 21, 23, 12, 23, 14, 23
    (mean 18) vs 23, 12, 14, 59, 23, 10, 19, 12 (mean 22). Given-up places 700-4,300 per run.
  - Power-on, 8 seeds, 10M frames, thinkpad: rooms plain 14, 16, 9, 9, 15, 14, 14, 9 (mean 12.5) vs 15, 19, 10, 16, 15,
    10, 13, 15 (14.1); Morph Ball at 0.16-0.50M vs 0.13-0.57M (medians 0.25 vs 0.31). No regression.
  - Verdict: not adopted. Giving up pulls tries off Kraid (fight progress worse), and "stronger" almost never happens
    within 34M frames (1 tank in 16 runs), so coming back rarely triggers. The idea needs a start where upgrades come
    often, or far longer runs. One stall: item-5's first try hit 7.6 GB (8 GB cap) with a 90-byte hoard list (many
    incomparable saves per place); rerun under 12 GB finished at 6-8 GB.
- **Audit (Dec 7 late).** (1) The Long Beam -> Bombs race couldn't test recontextualization: both arms start a fresh
  archive (so plain already is the layers design), --item-rooms only reset the map at mid-run pickups, and the flag
  bundled give-up, newest-kit and the junk filter; stopped. Fairer: frames from Morph Ball to the rooms past the ball
  passage in the existing power-on runs (offline), then plain vs --item-rooms alone vs "a pickup that changes the item
  set starts a NEW chain archive" (the few-lines fix where the lapse happened; restores layers inside today's
  machinery). One flag per idea. Bench bug: bombs-and-long-beam's `& 0x05 == 0x05` parses as `& 1`. (2) Don't revive
  climb.py. (3) Pushable and item-rooms live only on branches; decide what goes on mainline before side-by-side lands.
  Test whether give-up's `changed_while_idle` filter removes pushable's junk counters (offline probe started).
  Periodic review is half-built (nothing re-checks given-up places or counters). (4) Side-by-side guards: WAL size,
  /dev/shm orphans per chunk, joint memory caps, memory-vs-rebuild test after a concurrent chain step, shared_places
  key with longer places (sent to the speed agent). Acting on 1, 3 (junk probe), 4; mainline decision goes to Josh.
- **Does "changes while idle" clean pushable's junk counters? Mostly no (Dec 7, offline).** From the 16 deep
  races' own saves (3 per counter room, /tmp/pr-deep-*.sqlite) and from start saves, no buttons for 80K frames,
  every byte checked per frame and at give-up's 1000-frame sampling (2K / 10K / 80K gave the same sets: whatever moves
  idle moves in the first few hundred frames). Kept as wanted: Kraid HP $040B and the red door counter $039F never
  change idle from kraid-honest.state, carried-to-door.state or the race start. But 1035 did change idle in 8 of 90
  live saves in Kraid's two screens (frames 3-476, likely shots in flight), so an "any save moved it" rule per room
  would drop Kraid's HP. Junk caught while Samus is alive: 105, 148 (start only), 528, 573, 617, 747; not caught:
  739 and 727 on Kraid's screen (picked in 8 of 16 races), 675, 677, 683, 687, 695, 709, 715, 731, 741, 1217. Idling in
  Kraid's room kills Samus in ~100 frames (46 of 48 saves), and the game-over clears object slots 675-747, so a probe
  that runs through death (changed_while_idle as written) does flag those, from kraid-honest.state: all of 675-747
  plus 105, 528, 573, 617, not 148 or 1217, not 1035 or $039F. That's a death side effect, not "a clock": the
  remaining junk sits still while nobody plays. Verdict: one idle filter doesn't clean pushable's junk (honest version
  removes about a quarter; the through-death version cleans 7 of 14 junk races and only by accident). Script:
  unit /tmp/idlejunk/probe.py.
- **Code review (Dec 7 night; chain-v4 8e10060..f8e4ac7, the speed work).** Review fixes hold. Bugs, being fixed
  now: (1, confirmed) shared_places keyed places with Python hash(), and hash(-1) == hash(-2), so cells left of or
  above the start collide and workers drop real finds there; any chain-v4 race since 547ddec is partly confounded
  (the recontextualization race on branch give-up predates it); (2) a relearn can delete the snapshot slow-starting
  workers are about to open (chunk crash); (3) deaths mark rooms as "waits end", so a room where tries die stops
  being checked for "beaten"; (4) the memory stop counts other runs' snapshots; (5) the in-memory archive can keep a
  different visit per place than a rebuild (test compared only the set); (6) refused orders aren't logged.
- **Recontextualization race, power-on (Dec 7; branch give-up 8f39d13).** The Long Beam -> Bombs race was stopped (a
  fresh archive is already a new map for both arms, so it couldn't test the idea): no Bombs in 8 runs at ~30M frames
  (rooms plain 42, 46, 18, 39; give-up bundle 19, 47, 19, 46). Bench fix: 'bombs-and-long-beam' read
  `& (0x05 == 0x05)`, now `(items & 0x05) == 0x05`. Flags split: --item-rooms (item set in places, junk filter),
  --give-up, --newest-kit; run.py setting chain_per_item: a pickup that changes the item set starts a NEW chain
  archive seeded from its save (no ammo needed, no adoption; the Nov 25 layers inside chain.py). seen.jsonl (grading
  only) logs when tries first saw each room and item.
  - Offline on the earlier 16 power-on runs (go_explore alone, 10M frames; rooms are counts there, not names): a room
    beyond the Morph Ball's count plain 6/8, give-up bundle 8/8; five more rooms 5/8 (4.7-8.0M) vs 6/8 (1.5-5.4M).
  - Three-way race: all arms through run.py (30 s chunks, 6 workers on the unit / 5 on the thinkpad, all arms of a
    seed on one machine), 8 seeds, scored at 10M run-total frames (chain steps count). Rooms past the ball passage:
    rooms no run saw before holding the Morph Ball ((0,10..15,11), (0,14,10)). Gehan scores, exact permutation p vs plain:
    | measure | plain | --item-rooms alone | chain_per_item layers |
    | first room past the passage | 4/8 (3.5, 8.0, 9.5, 9.6M) | 8/8, median 2.8M (1.4-4.1), p < 0.001 | 7/8, median 3.8M (1.6-8.3), p = 0.019 |
    | 3 rooms past it | 4/8 | 7/8, median 4.0M, p = 0.014 | 7/8, median 8.0M, p = 0.035 |
    | rooms by 10M | 9, 9, 9, 9, 13, 13, 13, 14 | 10, 13, 14, 14, 14, 14, 14, 16, p = 0.011 | 9, 13, 13, 14, 14, 14, 14, 15, p = 0.063 |
    | Morph Ball | 8/8, median 0.23M | 8/8, 0.14M, p = 0.57 | 8/8, 0.24M, p = 0.44 |
    | first missiles | 0/8 | 0/8 | 0/8 (10M is too short: full runs got them at ~45M) |
    Making the item set part of the place gets the run through the ball passage clearly sooner: plain keeps
    working the start corridor (four plain runs stayed at 9 rooms). Per-pickup layers help too, but less and later
    (a layer only starts at the next chain step, after a 30 s chunk). Next: a longer budget to the first missiles, and
    --item-rooms in combination with --give-up / --newest-kit (each alone, then all on).
- **Item sets by default (Dec 7; item-rooms alone, made the normal behaviour as Josh approved; branch item-sets-v3 on
  chain-v4 a4cbb29).** A save's item set is part of its place and room; give-up, newest-kit and chain_per_item stay on
  branch give-up. Tests pass on the thinkpad; refcheck changes to 404 saves 8c716ba6: the same 404 saves as d358cedb
  (fingerprinted with the item sets stripped), only the places now spelled with ("items",). Missiles race from
  power-on, 4 seeds per arm, one go_explore run each, 10 workers, 50M frames (~5 min), plain = chain-v4 6445940 plus
  the grading-only seen.jsonl (plain-seen2), new = item sets (dd3042c):
  | measure | plain | item sets |
  | first room past the ball passage | 4/4, 0.48-1.13M (median 0.79) | 4/4, 0.62-0.92M (0.81), p = 0.69 |
  | 3 rooms past it | 4/4, median 10.0M | 4/4, median 6.0M, p = 0.34 |
  | first missiles | 1/4 (seed 3 at 44.4M) | 1/4 (seed 3 at 41.0M) |
  | rooms by 50M | 17, 17, 19, 69 | 16, 19, 19, 47 |
  | places at the end | 7.8K-23K | 10.8K-27K (1.2-1.6x) |
  No measurable difference at this budget; the earlier 8/8 vs 4/8 at the passage came from 30 s run.py chunks, where
  plain kept restarting in the start corridor; as single runs, plain passes in under 1.2M frames too. Item bytes found:
  4216 (items) with the pickup history 4230-4232 (and 4218, 4233-4234 after the missiles; the history leaves only once a
  door is opened); 2-5 item sets per run, one of them junk from the first relearn (31). Distinguishing missiles needs
  far more seeds or frames (1 in 4 either way at 50M).
- **Audit (Dec 7, after the item-sets merge decision).** (1) A full run now would mostly re-reach Kraid faster
  (~2.7x frames/s, no rebuilds); nothing on mainline attacks the arrival wall except, maybe, item sets bringing more
  tanks. Pre-flight first: refcheck of the item-sets rebase must reproduce the raced commit's fingerprint (the raced
  arm predates 282b46a); memory at gen16 size with item sets and a live chain; a hard MemoryMax ~44G scope; a
  side-by-side mini run with a kill -9 mid-chunk. (2) The 8/8 vs 4/8 corridor result ran on pre-long-lived run.py
  (per-chunk rebuild + focus as partial resume); recheck on current run.py, 30 s chunks, 8 seeds. (3) Item sets'
  gain is unproven in single runs; costs: 1.2-1.6x places, a junk set from the first relearn, and "whole map new"
  when the item-byte list (not the items) changes. (4) Cheaper than a full run: from a post-Long-Beam gen16 save,
  item sets vs plain, tanks held at first Kraid entry. Core ideas on mainline: recontextualization (item sets,
  gain unproven); periodic review not built; pushable branch-only (junk unsolved); give-up only as chain death
  traps. github/main's code is 143 commits behind chain-v4. Acting on 1 (pre-flight, after the merge) and 2; 4 next.
- **Item sets on the current run.py (Dec 7 evening; item-sets-v4 3899fc1 on chain-v4 b7135f0 vs plain-seen3 ecf20df =
  b7135f0 + the grading-only seen.jsonl).** item-sets-v4: tests pass (one flaky test_resume reran clean), refcheck 404
  saves 8c716ba6 as on v3 (same saves as d358cedb, places spelled with their item set); chain.py and run.py now read
  facts places through with_items too. The 50M missiles race above ran dd3042c, which predates 282b46a (rebuild
  dedupe, no item bytes from an empty tally); neither touches a single go_explore run's choices.
  - Race: power-on, long-lived run.py (no per-chunk rebuild), 30 s chunks, 7 workers, no focused chunks, 8 seeds, one
    arm per command, 3 min wall (seeds 1-4 thinkpad, 5-8 unit, both arms of a seed on one machine), scored at 9.45M
    frames (the fewest any run reached). First room past the ball passage: item sets 8/8 (median 4.4M, 2.3-6.8M) vs
    plain 2/8 (7.0, 8.5M), Gehan p < 0.001; 3 rooms past it 8/8 vs 1/8, p < 0.001; rooms 13-14 vs 9 (one 10, one 13),
    p = 0.001; Morph Ball 8/8 both (0.19 vs 0.25M, p = 0.07); missiles 0/8 both.
  - Was the old 8/8 vs 4/8 the per-chunk rebuild plus focus? No focus: every arm ran focus_share 0 (only c chunks;
    chain steps only in the layers arm). The share of tries started from saves holding the Morph Ball, per chunk: plain
    0-25% in chunks 0-4, rising to 25-67% by chunk 5 (old race) and 0-18% throughout (this race); item sets 54-97% from
    the first chunk after the pickup. In single 50M-frame go_explore runs plain's share is 55-85% and it passes in under
    1.2M frames (no difference there). So the gap is not the old rebuild (it holds on the long-lived run.py); it is
    plain in 30 s chunks keeping its tries on pre-ball saves, which item sets fix by making the ball lineage's places
    new. Why chunking holds plain back (fresh chains and workers each chunk, relearns at chunk start) is not measured.
- **Code review (Dec 7 late night; chain-v4 f8e4ac7..02ff1d2).** Earlier fixes hold (blake2b keys, snapshot
  removal, waits_end, shmem memory stop, refused-order logging; Archive.folded matches a rebuild except bug 3). New,
  being verified then fixed before the full run: (1) compacted drops Archive.in_play, so worker-reported junk bytes
  (pickup history) re-enter the item list every chunk -> a junk item set and duplicate map per chunk; (2) places
  aren't re-spelled when the item-byte list changes (a dropped junk byte leaves a permanent separate item set);
  (3) a beside chain step tags joined rows with a stale hoarding id (rebuild folds wrong lengths silently);
  (4) killed after a beside step explores but before it merges -> its rooms are never joined; (5) with_items
  re-spells screen-scheme records (other games); (6) pre-item-set chain heads make every room look new; (7) a beside
  step that returns None triggers a full sequential chain step; (8) fd leak per chunk via atexit; (9) the chain-drop
  memory guard can't lower the peak side by side; (11) check_workers duplicates the workers default and ignores CPU
  quotas; CLOCK_FRAMES is Metroid-tuned in a generic file.
- **Graph places over the whole archive (Dec 7 night; Josh's chosen direction; branch graph-places, checks/places/
  graph_data.py, graph_dense.py, graph_hybrid.py, drift.py; thinkpad, each step under 4 min).** Data: every save of a
  run replayed from its start state (a save = its parent's state + its tail; 37K saves in 42 s, 129K in 225 s), so
  retired saves get looks too. Graph: nodes = saves (sparse) or saves plus a sample every 8 steps of each try (dense,
  so every edge is a short move); edges = a try's path; each edge tagged with the camera's direction (scroll change).
  Round-0 label = the sprite-free look (visible tiles in 2x2 blocks). Refined until the place count stops growing
  (12-36 rounds). Graded on saves against the game's map cell. Archives: item-sets race seed 1 (power-on, 8.6M
  frames, 14 cells) and cv4-test (from near-missiles, 37.5M frames, 46 cells).
  | places (cv4, 46 cells) | places | purity | per real cell | V cell |
  | dead reckoning: tracked screen | 48 | 57% | 3.9 | 0.73 |
  | look alone | 2,880 | 67% | 96 | 0.56 |
  | WL / bisimulation, dense, to the fixed point (15 rounds, 23 s) | 62,254 | 96% | 1,428 | 0.49 |
  | conflict-only refinement (split only where neighbours contradict), 30 rounds, 42 s | 49,141 | 90% | 1,204 | 0.49 |
  Same picture on the item-sets archive (14 cells): look 299 places; WL to the fixed point 15.7K (sparse 15.5K, per
  save 36.7K of 37.4K saves); conflict-only 13.0K. Directions, coarse looks, stretches as units: all 11-16K.
  - Why it can't work as stated: refinement only ever splits, and the starting split is already far finer than a
    room (the picture changes every tile of scrolling: 21-96 looks per real cell). And the fixed point is close to one
    place per save: the archive's neighbourhoods are samples (which tries happened to run near a save), not a
    property of the place, so any difference, however small, spreads one hop per round. Purity rises only because
    places shrink. "Stability" is then trivial (V 1.000 between halves, near-singletons); conflict-only: V 0.97-0.98.
  - What the looks' impurity is: of 37K saves, 9.8K sit in a cell next to their look's main cell (the window
    straddles two cells), 1.6K farther: true look-alikes, almost all in the start corridor (row 14, columns 3-10: one
    look in 6 cells). Telling those apart needs counting how far you came, which is dead reckoning.
  - Dead reckoning is already near the floor at room level: tracked screens vs real cells 12/13, 48/45, 86/79,
    78/64, 108/92 (5 archives). The 3-4 "per cell" is straddling (a tracked screen is offset from the map grid), not
    copies. So graph identity has at most ~10-20% excess rooms to fix in these runs.
  - Hybrid (dead reckoning inside a stretch of continuous camera motion, graph identity across camera jumps:
    stretches merge when many looks line up at one offset, strongest evidence first): stable (V 0.94-0.98 between
    half / three-quarter archive and full) but far worse than plain dead reckoning: cv4 2,630 places at a screen grid
    (65 per cell) vs 42 (3.5); item-sets 218 (21) vs 12 (3.0). Short stretches after a death or jump can't be placed by looks (in a repeating corridor
    the votes tie), while dead reckoning just carries the position across the jump, which is right most of the time.
  - Verdict on stage A: no stable, sensible places, so no live race (stage B not started). What would have to change
    for graph places to win: start from a label coarser than a room (or merge, not split), and compare neighbourhoods
    pooled per place rather than per save (the statistical bisimulation of Dec 4, which tied dead reckoning at room
    level). Where graph identity could still pay: long runs where dead reckoning does drift (gen9's respawn copies) -
    test there before building anything.

- **Audit (Dec 7, ~23:00 MST; before gen17).** (1) run.py's new memory stop (long-lived cc08390, `MemoryWatch.next_peak`)
  counts the start-up reading as growth, so a restart whose first cycle peaks above ~20 GB would print STOPPED, exit 0
  and look finished. Power-on starts are fine; a late restart is not. Acting: fix + unit test before gen17. (2) "Tight"
  mode frees little now that `served.stop` is gone, and a restart forgets it. Acting: check at the first restart, not
  before launch. (3) Rebuild mismatch suspects passed to the fix-rebuild agent: the test compares a live archive (never
  projected) with a rebuild projected onto the final item list; `compacted` folds in dict order, the rebuild in row
  order; `item_list` differs when `facts.tally` is None. (4) The crash test's rebuild check is skipped silently when a
  write lands between compaction and kill, and compares counts only. Acting: make the skip visible, compare rows.
  (5) Unusual-rooms race: plain and deep arms are comparable across the mid-race commits; the unusual arm's seed 1 ran
  before 4a5c87c and that fix was designed from it, so it is rerun or dropped. The race does not test a power-on run
  (there the "most unusual room so far" is an ordinary room); a short power-on probe is needed before any merge. The
  branch sits on 02ff1d2 without the item-set fixes. (6) Mainline still has no periodic review, unusual+pushable or
  give-up/come-back: gen17 tests speed + item sets only. Metroid-tuned literals on the pushable branch only
  (`DEPTH = 20`, `FIRST_ARMS = ("B",)`, palette offset in `sprite_looks`) must move before a merge.
  Results so far only in commits, recorded here: side by side 224K vs 104K frames/s on an idle unit (2.2x); a worker's
  added visits cost under 400 bytes each (was 816); peak of all processes 11.6 GB on a 440K-row archive; with no depth
  filter, missiles split Kraid's screen into many counter places (4a5c87c); `test_a_chunk_is_rebuilt_exactly` fails
  about 2 runs in 4 at 18aa052 (compaction 3,032 saves vs rebuild 3,033), fix in progress on `fix-rebuild`.
- **Unusual-room filter for pushable counters, offline + first 4 race seeds (Dec 7 night; branch unusual-rooms
  4a5c87c on chain-v4 02ff1d2, flag --unusual-rooms with --deep-counters; interim, 8 seeds planned).** Josh's idea:
  keep a deep counter only in a room whose looks are rare in the run's own archive, and drop DEPTH = 20.
  - Offline on the 16 deep race DBs (unit, /tmp/upf/rarity.py): a screen's score = its sprite looks (graphic +
    palette) that no other screen shows, from the run's own saves up to each counter's pick (200 saves per screen).
    Kraid's screen (0,0) was the top screen in 16/16 runs, at the pick and at the end. Junk in other screens: 17 of
    19 dropped at the pick, 19/19 at the end (the 2 early ones flip once more screens are seen). Not dropped: junk in
    Kraid's own screen ($02E3 = 739 in 7 runs, 675/687 in seed 5, 727 in seed 10), and Kraid's HP seen from the next
    screen (1,0) is dropped too. With 40 saves per screen Kraid's screen was top only about half the time.
  - **That offline result was partly circular.** In the 16 PLAIN race DBs (no split; /tmp/upf/plainrooms.py) Kraid's
    screen is top at 1M frames in 15/16 runs, at 2M 13/16, at 5M 6/16, at 10M 2/16, at 30M 6/16: its unique looks
    fade (82 -> 4 in seed 1) as the next screen, which also shows Kraid, and the others fill in. In the deep runs it
    stayed on top because the HP split packed it with saves. So the filter holds only if Kraid's counter is picked
    early; then it feeds itself. Three other scores were tried offline and were worse on the deep DBs: mean unique
    looks per save (Kraid top 0/16 at the pick), share-weighted looks (13/16, near ties), ignoring neighbouring
    screens (9/16; on plain DBs 1/16 at 10M). The archive here is tiny (5-10 screens of one area), a harsh test: in
    the 45 Brinstar + Kraid cache rooms Kraid's room is #1 by unique looks (20).
  - Red door: fails the room filter. Among those 45 cache rooms its room (0,5,8) is #27 with 0 unique looks; an
    odd-colour score (rooms showing the graphic / rooms showing that colouring) puts it #21, but no cache save there
    has the door on screen, so odd colour is untested. gen16's saves could not be read from the unit's facts file
    (0 rows for runs 483/484), so there was no full-run archive to check either on.
  - Build: the review gathers every kept save's sprite looks per screen; counters count only in the top screen
    (re-decided at every probe), no depth filter; hoarded bytes are never counters (without DEPTH, missiles 15 -> 13
    split Kraid's screen 16 ways in the first seed-1 run, which is set aside); while the probe queue is empty the
    top screen is probed again until it shows a counter. 105 tests pass, refcheck unchanged (404 saves).
  - Race, thinkpad, honest Kraid save, 12 workers, 30M frames (~4.5 min), every run on 4a5c87c, seeds 1-4, scored
    as the mechanism check (live = death frames removed). Lowest live Kraid HP: unusual 0, 69, 0, 33 (mean 25.5);
    plain 56, 57, 44, 33 (47.5); deep 0, 43, 5, 36 (21). Per-try lowest HP at 5 / 10 / 30M: unusual 50/17/0,
    70/70/69, 56/9/0, 76/57/33; plain 55/7/7, 57/57/49, 27/19/19, 30/12/12; deep 25/3/0, 61/61/43, 15/14/0,
    55/45/31. Kills: unusual 2 (24.0M, 12.2M), plain 0, deep 2 (10.3M, 29.8M). Front area (mean best energy at
    HP <= h): 114 / 103 / 107. Nothing here is significant at 4 seeds.
  - The unusual arm is two-faced, as the plain-DB check predicts. Seeds 1 and 3: Kraid's HP picked in his screen by
    ~2M, 86-89% of tries start in his room, kill, and the best fronts of the race (area 166 and 160; 59 energy at
    HP <= 20). Seed 2: the first probe of Kraid's screen found no counter, by 2M the screen had 1 unique look and
    screen (2,0) took over with two junk counters (an enemy's HP 16 -> 7, which DEPTH would have dropped, and 1021);
    88% of tries started there, 4% in Kraid's room, HP stuck at 69: worse than plain. Seed 4: screen (2,0) held
    the counter (the same enemy HP, 16 -> 10) until ~17M; 9% of tries in Kraid's room, HP 33. The deep arm on chain-v4 has junk counters in 4/4 runs (missiles 4217
    among them in seed 1), 4-90% of tries in junk-split rooms.

- **Rebuild mismatch fixed; gen17 launched (Dec 7, ~23:55 MST; chain-v4 9417ef7).** Two bugs. (1) A served explorer
  offered a chain step's joined saves to its old archive and then compacted; a rebuild offers them after the live saves
  and before known places, so one could keep a save the other turned away, and a retirement made in the old archive was
  lost by `compacted()`. Old bug, first seen by the new crash test (3,032 vs 3,033 saves). Fix: `compacted()` reads the
  added rows itself and handles them as a rebuild does; `go_explore.joined` is gone; `item_list` reads only the facts.
  (2) `test_a_chunk_is_rebuilt_exactly` compared an unprojected live archive with a projected rebuild (came in with
  18aa052; a test bug). New `tests/test_live_equals_rebuilt.py`: 20 seeded random sequences (chunks, pickups, list
  changes, joins, kills, restarts) on a stub game, ~6 s; fails 6/20 on 18aa052, passes on the fix. Still open (xfail
  test, 14/20 seeds): the one kept "known visit" per place depends on fold order, and a record-only room's position in
  the room order differs between a long-lived archive and a rebuild. Neither changes saves, places or counts; they can
  change choices slightly after a restart. Also fixed: run.py's memory stop no longer counts the start-up reading as
  growth; the crash test compares an archive hash and reports a skip. Suite 129 passed; refcheck unchanged
  (`404 saves 8c716ba69c62eeab`).
  gen17 runs on the unit from power-on with gen16's settings on the new code (10-minute chunks, 10 + 12 workers, chain
  step beside each chunk, item sets in every place). gen16's facts moved to `runs/explorer-gen16.sqlite`; gen17 starts
  a fresh facts file. Fail-fast: stop if memory nears 40 GB without the guard acting, if it crashes more than the
  supervisor allows, if rooms fall clearly behind gen16 at the same hour, or if it plateaus at Kraid with no more tanks
  than gen16 (1) after several chain generations.

- **Unusual rooms + deep counters race, final (Dec 8, ~00:30 MST; branch unusual-rooms 4a5c87c; thinkpad).** 8 seeds x 3
  arms, 30M frames each, all from the same Kraid save ("honest" save: 15 missiles, 99 energy, 2 tanks in play), 12
  workers. Arms: plain; deep (`--deep-counters`); unusual (`--deep-counters --unusual-rooms`: a counter counts only in
  the run's most unusual room, no depth filter). Kraid's final lowest HP per seed 1-8 (0 = kill):
  unusual 0*, 69, 0, 33, 0, 0, 29, 0; deep 0, 43, 0, 31, 19, 34, 11, 0; plain 7, 49, 19, 12, 54, 20, 23, 34.
  Kills: unusual 5/8, deep 3/8, plain 0/8. (*) Seed 1 of the unusual arm ran around the time of fix 4a5c87c, which was
  designed from it; rerun at 4a5c87c it ended at 11 HP with no kill, so the fair count is unusual 4/8 (Fisher vs plain:
  one-sided p = 0.04, two-sided 0.08). Median final HP with the rerun: unusual 5.5, deep 15, plain 21.5. Kill times
  (M frames): unusual 12.2, 23.7, 16.1, 6.5; deep 10.3, 29.8, 21.0. Reading: a real lead for unusual + pushable, not
  proof; deep alone vs plain is unclear (3/8 vs 0/8, p = 0.2). Not tested: a run from power-on, where the "most unusual
  room so far" is an ordinary room; the red door (the offline check failed there); the branch sits on 02ff1d2 without
  the item-set fixes; `DEPTH = 20`, `FIRST_ARMS = ("B",)` and the palette offset in `sprite_looks` are Metroid-tuned
  literals in generic pushable.py. Next: rebase on chain-v4, move the literals, short power-on probe.

- **Audit (Dec 8, ~01:00 MST; gen17 one hour in).** (1) gen17's memory is the two main explorer processes, not the
  workers (0.37 GB each) or the shared snapshot (0.46 GB): main after each compaction 3.7, 6.1, 6.6, 8.3 GB, growing to
  15.3 GB inside a chunk; about 12 KB per row written (2.17M rows in four chunks). Suspect, unproven: a ~3.2 KB tuple of
  floats (`supplies`) kept per row in the main process, a fix the workers already have. The pre-run figure (11.6 GB at
  440K rows) missed by about 2.5x. Acting: agent on branch `main-memory` measures bytes per row by structure, then
  fixes. (2) "Tight" mode saves nothing: a chunk alone peaked 28.9 GB, the chunk beside its step 28.3 GB, because an
  idle explorer keeps its end-of-chunk size (compaction only at the start of an order); it costs speed (204K frames/s
  alone vs 137K + 168K beside). Acting: same agent. (3) The memory stop's projection mixes "beside" and "alone" cycles
  and may print a false STOPPED (exit 0, no restart). Acting: same agent; meanwhile gen17 is watched and restarted by
  hand. (4) Item bytes in gen17 are real pickups, but count-type pickups copy the map: five sets hold 99% of saves
  (nothing, morph, +5 missiles, +10 missiles, +energy tank); 141 rooms held as 451 room-and-set pairs; 239K places vs
  gen16's 100K at the same chunk; ~38% of live saves sit in sets with strictly fewer items. With ~30 capacity pickups
  this grows in a line. Open question for Josh: should capacity counters split places? (5) Progress is normal: gen16
  rooms per chunk 19, 114, 112, 119, 119, 121, 123, then 206 after bombs (6th chunk); gen17 68, 111, 114, 116, 116. If
  no bombs by chunk 7-8, dilution from item sets is real.

- **Code review (Dec 8, ~01:40 MST; chain-v4 02ff1d2..9417ef7).** Earlier fixes hold. `compacted()`: no way found for a
  row to be offered twice or skipped; it relies on nothing merging rows between a compaction and that chunk's journal
  start, which nothing enforces (guard being added). Bugs, being fixed on branch `chain-fixes` with a failing test
  first: (A, confirmed on gen17) the chain archive never learns items the main run picks up after the archive exists:
  item list of `gen17` = 4215, 4216, 4218, 4230, 4231, 4232, 4234, 4237, 4238; of `gen17/chain` = 4215, 4216, 4218,
  4231, 4232, 4234, so chain seeds are projected onto a map without the new items; (B, likely) chain bookkeeping
  compares unprojected room spellings after a byte leaves the item list; (C, by reading) a redo after a kill in the
  merge wait leaves places in the chain archive known but with no live save; (D, possible) `discard` compares the main
  run's clock with the archive's. On branch `main-memory`: a memory STOP exits 0, which `tools/supervise` reads as
  finished (gets its own exit code); the 40/30 GB limits become fractions of the scope's cap. Tests that could pass
  without checking (silent no-op joins in the random test, non-strict xfail, conditional asserts in the crash test) are
  being tightened. Cleanups noted, not yet done: `compacted` re-implements the rebuild's room order, record counts and
  floors; `chain_workers` default written twice.

- **Unusual rooms, rebased and probed: not ready, and the Kraid result did not repeat (Dec 8, ~02:30 MST; branch
  unusual-rooms-v2 f3e70b5 on chain-v4 9417ef7; thinkpad).** Rebase: a counter's room is the room without its item set
  (`places.counter_room`); `DEPTH`, probe buttons and the sprite-look palette offsets moved to the game profile and the
  emulator. Flags off: suite 135 passed, refcheck unchanged. (1) Power-on probe, 30M frames, 2 seeds, flags on vs off:
  probes took 10.0-10.2% of frames (first entry ~2%, periodic review 5-6%, re-probe of the top room 2-3%), accepted 0
  counters, made 0 extra places; rooms at 30M 15 vs 16 and 17 vs 19, places 4-8% fewer. Every re-probe hit the same
  ordinary screen. So from power-on it is a 10% tax with nothing back, and the re-probe rule needs a cap. (2) Kraid
  smoke check on the rebased branch, 30M frames: unusual final HP 36, 53, 29, 48, 8 (0 kills in 5); plain 34, 37, 23
  (0 in 3). Kraid's screen held the counter in 0 of 5 seeds (in the old race, 6 of 8); the counter landed on a
  neighbouring screen's junk byte and its split took 46-87% of the archive's places. No rebase bug found, not ruled
  out: in short runs v2 picked Kraid's screen 2 of 3 times and the old code 0 of 2; pooled, old 6 of 10, v2 2 of 8.
  The "most unusual room" is settled in the first ~0.5M frames by whichever screen has the most unique looks when the
  first probes land, then feeds itself: a coin flip. Reading: the old race's 4/8 kills came from the seeds where the
  counter was Kraid's HP; the pushable half of the idea still looks right, the "top-1 most unusual room" detector is
  the weak half. Other holes: the "player's own" rule can drop Kraid's HP (seen from the next screen, counted as "half
  the rooms" with 4 rooms probed); the re-probe check skips hoarded bytes; restart with split places untested; more
  Metroid-tuned numbers remain in pushable.py (`SEEDS, STEPS`, `SAVES_PER_ROOM`, `REVIEW_EVERY`, `BUDGET`,
  `YOURS_ROOMS`, `STICKY`, thresholds). Not merged.

- **gen17 first leg, chain fixes, memory fix (Dec 8, ~03:00 MST; chain-v4 015a602).** gen17 on 9417ef7 stopped itself
  on memory after ~2 h 45 min (peaks 11.0, 15.2, 22.1, 28.3, 28.9, 29.7, 33.4, 32.7, 35.3, 36.3, 38.8 GB; projected
  41.3) and `tools/supervise` read the stop as finished. Rooms per chunk 68, 111, 114, 116, 116, 118, then 153 with
  bombs in chunk 6 (gen16: bombs in its 6th chunk, 206 rooms after): no clear gain or loss from item sets up to bombs;
  no boss reached. Live saves reached 831K against `--keep-saves 600000` (the cap bounds saves keeping states, not
  live saves). **Memory cause found** (branch main-memory): each packed state held the zstd compressor's worst-case
  buffer, 21 KB where the state is 0.6 KB (`sys.getsizeof` reports 0.6; tracemalloc by line showed 21,226 bytes), and
  each row kept its own supplies tuple (2.1 KB at 68 hoarded bytes; 12% of rows had supplies no other row had). Fix:
  copy the packed state out of the buffer (states.py); `hoard.shared` gives one tuple per distinct supply values, used
  by main process and workers. Real chunk at the Kraid save: main-process growth 9.4 -> 2.0-3.0 KB per row; stub test
  5,521 -> 2,098 bytes per row (new `tests/test_main_memory.py`). Estimate for a gen17-size run, not yet measured:
  peak ~15 GB (was 29). Guard: growth compared between cycles of one kind; tight is sticky per process; limits are
  0.9 and 0.68 of the scope's cap; a memory stop exits 4 and the supervisor restarts it. **Chain fixes** (branch
  chain-fixes, each with a test that failed first): a run's item list is its own plus its parent run's
  (`go_explore.items_with`); one place reader `places.read` projects for rebuild, compaction and chain bookkeeping; a
  redo after a kill merges the already-written chunk instead of exploring it again; `discard` runs only when the chunk
  was never written; a served chunk asserts nothing was added past `next_row`; a record-only room no longer takes a map
  room's slot after a byte leaves the item list (found by the tightened random test). Random test: join kinds take
  turns and must occur in >=10 of 20 seeds; the visits test expects failure only for the known causes. Merged suite 148
  passed, crash test 4 of 4 (it failed 1 of 6 on main-memory alone, cause not captured), refcheck unchanged. gen17
  resumed on 015a602 from its last complete chunk with gen16's save caps. Seen while stopping: killing run.py leaves
  its long-lived explorers running (orphans), to fix. Open: a kill in a chain's first step orphans its archive; the
  chain's "seen outside pickups" bytes don't reach the main run; gen17's existing chain archive keeps old spellings.

- **Audit (Dec 8, ~03:15 MST; gen17 resumed on 015a602).** (1) The memory fix holds at real size so far: main process
  1.96 GB after rebuilding 578,939 saves (first leg: 8.3 GB at 512K), scope peak 15.4 GB for chunk 7 beside its step
  (first leg's last cycles 36-39 GB). To watch: `compacted ... main process` was 4.00 GB one chunk after a 1.96 GB
  rebuild; if it keeps climbing a slower leak remains. (2) Game progress at chunk 7: gen17 183 rooms, bombs, 1 tank, 15
  missiles, no Long Beam; gen16 had 206 rooms, Long Beam, 2 tanks. Slightly behind; gen16 then sat at ~290 rooms from
  chunk 10 to 30, so chunks 10+ decide. Bombs came from the chain. The chain's item list now matches the main run's.
  (3) Item sets copy the map about 4x: 21,928 map places held as 96,316 place-and-set pairs (gear only would give
  33,508). Before bombs 67% of tries started from sets holding less than the best one; after bombs, non-bomb sets took
  45% of tries, 24% of new places and 0 of 16 new map cells, while bomb saves found 47 new map cells. The same
  possessions are spelled several ways: pickup-log bytes (4235-4242) join and leave the item list, and pickup order
  makes separate sets (`(4237,39),(4238,35)` 589K saves vs `(4237,78),(4238,38)` 174K with identical tanks, gear and
  missiles): 20-28 item sets for about 10 real levels. (4) Capacity pickups: the doubling rule would remove nothing so
  far (0/5/10 missiles and 0/1 tank are all doublings); a trial rule (a set that reaches no new place within N tries
  folds back) would fold 17,796 pairs that took 16-22% of tries for 48 first-reached map places. Acting: offline replay
  of gen17's facts comparing the rules. (5) Merge 015a602: no mistakes found. A stop by hand orphans the long-lived
  explorers (needs a `tools/stop`); the old explorer prints no fingerprint at idle, so a restart's rebuild can't be
  compared (one line). Two `git remote-https` processes hung for hours on the unit were killed.

- **Item-set rules, offline replay of gen17 (Dec 8, ~04:00 MST; branch item-set-rules 21c62b4,
  `checks/item_set_rules.py`, ~2 min on one core; 9.1M saves, 5.3M tries, chunks 0-17).** Now: 28,215 map places held
  as 198,164 copies, 24 item sets for 12 real possessions; 63% of tries start from a set a stronger set already beats.
  Rules (sets / map copies / tries freed / new map cells at risk of 194, an upper bound): as now 24 / 198,164 / 0 / 0;
  doubling on equal-step counters 20 / 179,786 / 3.8% / 5; doubling on any two-valued byte 15 / 151,750 / 12.5% / 37
  (it merges bombs into morph ball); possessions only (drop the pickup log) 12 / 127,159 / 18.0% / 0; possessions +
  doubling 10 / 114,645 / 20.7% / 6; possessions + trial by places, 10K or 50K tries: nothing folds; trial by places
  2K 10 / 111,273 / 21.9% / 18; trial by rooms 10K 9 / 99,920 / 31.7% / 55. The pickup log: byte 4230 rises by 2 per
  pickup and each pickup writes a 2-byte id into the next free pair after it, so the same possessions are spelled by
  slot order; some logged events change no possession byte (guess: opened red doors). Generic fix proposed: detect "a
  pointer byte plus slots filled in address order" and drop both from the item list (here leaves 4215, 4216, 4218).
  Ability vs capacity separates in the data: rooms only that level reached (not owed to a later pickup) / entries
  missed by saves without it at the same gate rooms: morph ball 122 / 342, bombs 86 / 239, missiles 5-15 5-10 / 2-4,
  tank 3 / 8. A tries-based trial is a bad idea: bombs+tank needed 60,908 of its own tries before its first new room
  and 10 missiles 54,570, so any N up to 50K folds sets that later found 18 and 37 cells. Decision: build "possessions
  only" plus strict doubling for equal-step counters as a temporary flag and test it in chunked runs; the gate
  statistic (entries missed without the item) is a candidate "surprise" signal for priority, untested.

- **"Unusual = takes far more pushing than its kind": offline check, not ready as stated (Dec 8, ~05:00 MST; branch
  depth-outlier fa05d27, `checks/depth_probe.py`, `depth_outlier.py`).** Idea: score a pushable counter by its depth
  against the same byte's depth in other rooms, so Kraid (96 HP in enemy slot 0) stands out from ordinary enemies and
  nothing is flagged in ordinary rooms; no top-1 room, no sprites. Data: probe logs of 19 flags-on runs (941 rows) plus
  one probe-only pass keeping every row. Depth must be "value at the save / step size" (inside a 150-step probe Kraid
  shows only 2-12 pushes). Byte 1035 depth by room: Kraid's screen 60-96, the next screen 96 (it also sees Kraid),
  (3,0) 4, (1,-1) 16, power-on rooms 2. Same-byte score: Kraid 15, 5.7, 16.6 and unscored in 2 of 5 runs (no baseline:
  the byte is a counter in only 2 of ~10 rooms); worst junk 6-8 (byte 1099 on (2,0), depth 16 vs 2 elsewhere, a real
  16-HP enemy). No threshold separates them (Kraid's lowest 5.7, junk's highest 8.0). Good parts: silent from power-on
  (nothing above 1.0 in either seed), and it rejects the junk that was actually accepted on (2,0)/(3,0) except byte
  1099. The all-counters score is worse (false alarm 15.6 at power-on). Missing: thin baselines (may fill in with
  hundreds of rooms, unverified); the red door counts up to 5 and a blue door never passes the counter test; hoarded
  bytes still need excluding. Passive collection (entry value, lowest value, down and up moves per room visit and byte)
  would give depth and "resets when you leave" for free; probes then only for outlier rooms. Next: the depth probe on
  gen17's facts (hundreds of rooms) to see whether baselines fill in.

- **Depth probe over gen17's rooms: baselines fill in; a "254 class" of false alarms appears (Dec 8, ~05:30 MST;
  branch depth-outlier 2c70db0, `checks/depth_sample.py`, `depth_probe_samples.py`; 267 rooms, 3 saves each, ~4 min on
  2 cores, facts read-only).** Each enemy-slot HP byte is a depleting counter in 16-34 rooms with median depth 4
  (1099: 7.5): 1035 in 34 rooms, 1051 in 25, 1067 in 25, 1083 in 27, 1099 in 32, 1115 in 16. Mid-HP enemies (depth
  10-16, all in Kraid's hideout) score at most 4.6, so a threshold between 5 and 15 flags none of them (13 at
  threshold 4). gen17 has no save in Kraid's room; depth 96 would score 24 and a damaged 60 would score 15. New
  problem: seven rooms (2.6%) hold a counter of depth 248-254 scoring 36-73, above Kraid: (3,10) byte 1067, (10,-11)
  1083, (27,6) 1051, (15,-4) and (15,-5) 1035, (8,13) 1035, (2,4) 1099. Guess, unverified: enemies whose HP starts at
  255 and loses 1 per shot (near-unkillable with the current weapon). Reading: depth against the same byte elsewhere
  separates bosses from ordinary enemies once there are hundreds of rooms; it needs an answer for the 254 class (e.g.
  rank by the share of the counter one try can push, so "too deep for now" waits until the player is stronger: give
  up, come back stronger). Not built.

- **Possessions flag built and measured (Dec 8, ~06:00 MST; branch possessions 21b0b3a on chain-v4 ac4ceb9; temporary
  `--possessions`, off by default).** Rules. Pickup log (`hoard.pickup_log`): from the run's pickup freezes only, a
  byte P is a log pointer once two pickups each raised P to v, raised every byte from P+u+1 to P+v and not P+v+1 (u =
  P's earlier value); P and its slots leave the item list for good (`log_entries = 2` in metroid.py; the looser rule
  mistook gear byte 4216 for a pointer). Counters (`hoard.counter_step`, spelled by `places.owned`, the one place for
  live, compaction, rebuild and chain): a byte whose pickup values are all multiples of the smallest s, with 2s seen,
  is spelled s x 2^floor(log2(value/s)): 5/10/15/20/40 missiles spell 5/10/10/20/40; bit flags and single-valued bytes
  split as now (bombs never merge into morph ball). On gen17's facts the online rule finds the log 4230..4248 at 63.7M
  frames (second pickup) and gives item list {4215, 4216, 4218 step 5}: 24 -> 10 item sets, 198,164 -> 114,645 map
  copies, 20.7% of tries freed, 6 of 194 new map cells at risk (15-missile sets merged into 10); log rule alone 12
  sets, 127,159 copies, 18.0%, 0 at risk. Live check from near-missiles (25M frames): flag on 3 sets and 7,809 copies
  of 4,508 map places; flag off 5 sets and 11,087 copies of 3,974. 8-seed early-game test (power-on, 30 s chunks,
  9.45M frames): first room past the passage 8/8 both (median 4.05M vs 6.17M, p = 0.13), rooms 13-15 vs 10-14 (p =
  0.27): no harm, and not a gain, since no run reached a second pickup so the rule never fired (the nominal p = 0.048
  on "3 rooms past" is seed noise between identical programs: this 8-seed test is noisy). Suite 182 passed; refcheck
  unchanged with the flag off. Unverified: a chunked run with live chain steps and the flag through two pickups and a
  restart (being run); whether freed tries become faster progress after bombs; switching it on mid-run at gen17 size.
  Also seen: `test_live_equals_rebuilt` fails at seed 89 without the flag ("supplies differs at 1 rows" after a join
  at a known place), outside the 20 seeds mainline runs; cause being checked. Decision: gen17 keeps running (20% of
  tries is not worth losing its progress, and its plateau is the informative result); the flag goes on for the next
  fresh full run once the chain test passes.

- **The depth-254 class is real enemies with 254 HP (Dec 8, ~06:20 MST; depth-outlier 2724d43, `checks/depth_look.py`;
  screenshots on the unit under /tmp/depth-outlier-data/shots).** In 5 of 7 rooms a small armoured flyer is on screen
  (read as a Ripper). The byte starts at 254, drops exactly 1 per hit (at most 13 in a 150-step probe), holds still
  when idle, and its slot looks like any live enemy's. Rules tried against the 254 class / the 10-16 HP enemies /
  Kraid (96): "starts near the byte's maximum" catches 6 of 7 but is a magic number; "share of the counter one probe
  can push" 1-5% / 19-56% / 2-14%: overlaps Kraid, a knife edge (so the "too deep for now, come back stronger" ranking
  would also put Kraid off); "never ends lower after a visit" separates nothing (all reset off screen); "the same
  depth seen in 3+ rooms is common, not unusual" rejects the 254 class (7 rooms) and the 14-16 HP enemies (9+ rooms)
  and passes Kraid (96 only on his screen and the next): the best fit, and generic: unusual = a depth no other room
  shares. Its hole: the first one or two 254-HP rooms pass until a third turns up. Kraid's numbers are from the earlier
  Kraid-save probes, not gen17. Not built; a design for Josh to weigh.

- **Audit (Dec 8, ~05:00 MST by the unit's clock; gen17 at chunk 13).** Correction first: my stamps on the last five
  entries ran about 80 minutes ahead of the unit's clock, and "gen17 ~220 rooms vs gen16 ~290" mixed two measures: 290
  was gen16's dead-reckoned `rooms held`; on that measure gen17 is 273 and rising (257, 269, 270, 273). In real map
  rooms gen17 has 221 (its chain 201) against gen16's chain 233 at step 13 and 240 at the end: slightly behind, not
  collapsed. (1) gen17 is not broken; it is at the old Kraid-door wall, arriving nearly dead (~75% sure): 472 saves at
  the door cell (2,29,9) since cycle 11 with energy 0 / 5 / 10 (min / median / max); the chain's 117 saves there hold
  2 tanks and at most 10 energy; no save in Kraid's room; tries from that row are 0.6% of the last 150K and 50-70% of
  them die. Same wall as Dec 1 and gen16. Acting: an offline diagnosis of why saves reach the door empty (below).
  (2) No save holds all the gear: gear byte values in the last 150K tries are 16, 17 (bombs), 20 (Long Beam, no
  bombs), 145 (bombs + Ice Beam, no Long Beam); the only 2-tank set has neither beam; the items line is a union over
  lineages. Sets without bombs take 36% of main tries (41% in the chain) for 21% of new places; possessions will not
  fold those. (3) The "stall" flag is noise: run.py flags any chunk that finds fewer than the one before (5 of 13
  chunks) and each bumps the generation. (4) Memory: +1.2 GB per cycle; main explorer 6.7 GB at 600K saves, chain
  explorer 5.7 GB at 150K, so it does not scale with live saves; suspects `folded`, routes, looks/anchors (72K ->
  112K). Tight mode in 3-4 cycles, stop near cycle 26; the supervisor restarts it. To do: print their lengths at idle.
  (5) Keep gen17 running; the possessions flag frees tries but the wall is arrival health. Stop gen17 if rooms are
  flat for 3 cycles. (6) Before using the doubling rule: it spells 15 missiles as 10 and the main set at Kraid's door
  is (bombs, 15 missiles): check the "6 cells at risk" are not door cells. (7) Drift: three entries designed a Kraid
  detector while no gen17 save is in his room, with thresholds picked knowing Kraid is 96 HP; nothing recent works on
  arriving healthy, which is the wall. Accepted: the detector work is parked until the arrival wall moves.

- **Kraid door wall, diagnosed offline on gen17 (Dec 8, ~06:00 MST; branch arrival-wall 3500b83, `checks/arrival/`).**
  Not a retention bug: energy byte 263 is on the hoard list for 62 of 63 lists (tanks 4215 and missiles 4217 93-97% of
  frames) and the healthiest save at each place is kept. Nothing healthy ever arrives. Route, all saves ever kept in
  run 1 (energy median / max ever; saves ever >=100; missiles max; share of tries that die): entrance (19,7) 30 / 30;
  0; 15; hub (21,7) 30 / 139; 24; 11; 4%; (21,6) 10 / 35; 0; 9; 24%; (21,4) 5 / 47; 0; 15; 60%; (26,1) 7 / 47; 0; 9;
  14%; (28,5) 7 / 39; 0; 6; 42%; (28,8) 7 / 24; 0; 7; 57%; door (29,9) 5 / 10; 0; 0 missiles; 14%. The entrance has
  only ever held 30 energy, the respawn amount: the lineages exploring the area are ones that died and respawned.
  Losses outweigh refills 19 to 1 on kept parent-to-child pairs; drain is at particular rooms ((21,6)->(21,5) loses
  43% on average, (22,8)->(22,7) 31%, (28,4)->(28,5) 29%). Healthy saves exist only on the second tank's side branch
  (2,064 live with >=100); at the hub 155 healthy saves got 72 tries in 700M frames; only 27 saves in the area ever
  held >=100 energy and >=5 missiles together. All 594 door saves in both runs hold 0 missiles, and the door needs
  them. Door probe (4 chain door saves, 600 tries of 400 steps): as is 0 enter, 99% die; +5 missiles 1; 299 energy
  alone 0; both 13; 299 energy + 15 missiles 35. Refills: of random 50-step tries from 80 live area saves 0.2% end
  with more energy, 24% with less, 28% die; nothing rewards a refill, and records on spent bytes point the wrong way:
  13,987 record saves on energy, 5,424 of them at value 0; 6,801 on missiles, 3,403 at 0. Energy's ones byte (262) is
  never on the hoard list, so about a third of refills are invisible. Counterfactual "keep the most of each spendable
  per place" is what the code already does: route cells ever holding >=100 energy: 1 of 23 (chain 0); >=200: 0; >=5
  missiles at the door: 0. Proposal being tested: for a spendable that pickups raise ("spent, and raised in a pickup
  freeze beside a gained byte" gives exactly {263, 4217} from the run's facts), a room's record is its new high, not
  its low, so farming becomes a ladder of finds and a healthier arrival counts as new. Best-case hand ladders from
  door saves: one reached 105 energy and 15 missiles in 2.8M frames (then 108 of 600 tries entered Kraid's room); one
  50 and 12; two stuck at 10-20; far from the ~280 a kill costs.

- **Code review (Dec 8, ~06:30 MST; chain-v4 9417ef7..ac4ceb9, plus branch possessions 846fb28 unmerged; by reading
  only).** Earlier fixes hold: item list own plus parent's; `places.read` in rebuild, compaction and chain; `discard`
  no longer deletes by frames; the `next_row` guard fails safe; a chunk's facts go in one transaction; `chain.parsed`'s
  cache cannot go stale; `hoard.shared` is safe (nothing compares supplies by identity). Being fixed on branch
  `review-fixes`, failing test first: (1) a restart forgets `tight` and the growth baselines, so a run stopped for
  memory restarts side by side and, if growth comes from the facts, can stop again every cycle without tripping
  MAX_RESTARTS; (2) `next_peak` reads a stale "beside" baseline as one cycle's growth after a quiet chain spell (a
  false stop); (3) `items_with` only adds: a byte the main run drops stays in the chain's list (latent: the lists
  match in gen17 today, checked); (4) `tools/stop` prints nothing and leaves the supervisor alive if its patterns
  match nothing (checked: they do match gen17's live processes) and matches by name across checkouts; (5) the
  merge-only redo deletes the step folder first, losing `goal.row` if a step beat the game and was killed in the merge
  wait; (6) `run.py discoveries` parses places without `places.read`, so after a byte leaves the item list rooms
  found again count as new. On branch possessions, sent to its agent: the gear byte can still be named a log pointer
  through a coincidence of pickup orders (taking missile capacity off the list); an env var decides how facts are
  read; the chain can learn a counter step before its parent; a 1, 2, 3 flag byte reads as a counter. Tests: the
  visits test stops a seed at its first known-cause xfail; no test covers a restart while tight.

- **Record highs for spendables: built, no effect (Dec 8, ~07:15 MST; branch arrival-wall 78041cd, temporary
  `--record-highs`, off by default).** Today a byte's record direction in a room is whichever way it jumps more there
  (meant for boss HP); energy and missiles mostly fall, so their records are lows by accident, nothing chose it.
  `hoard.given_spendables` (seen dropping in small steps and raised in a pickup freeze beside a gained byte) finds
  {263, 4217} from the run's own facts. Test, 1 seed per arm per start (not the 3 asked), 3 minutes, ~10M frames:
  from the door (10 energy, 0 missiles) best at the door 10 energy / 2 missiles both arms, Kraid's room not entered,
  energy record saves 0 with the flag on; from the hub, door not reached in either arm, best at (21,6) 30 energy both,
  missiles 11 vs 2 (one seed, may be noise), map places 9,232 vs 9,815. Why it cannot work as built: a record is
  judged against the highest value a worker saw in the room, so one healthy passer-by sets the bar and a 10-energy save
  farming to 50 is never a room high. Farming needs a per-lineage measure, not a per-room one. Energy's ones byte 262
  is correctly off the hoard list as a lone byte (its high nibble is the ones digit; it jumps by 16 and rises when
  energy falls across a ten), but it and 263 are one number (263 steps by one exactly when 262 wraps); pairing them
  generically needs co-change counts the tally doesn't keep; every ladder step in the probe was +5, and half of those
  are invisible today. Dropped as built (logged in ACK); a ladder probe on what the objective can see is running.

- **Ladder probe at Kraid's door: what the climb can see decides it; attention is the blocker (Dec 8, ~08:00 MST;
  arrival-wall e863332, `checks/arrival/ladders.py`).** Greedy hand ladders (keep a step when the objective rises) from
  6 chain route starts with 2-12 energy, 2 seeds, 1.5M frames each, 12 ladders per arm. Objective byte 263 alone
  (what the archive sees): 0 past 50 energy, best 33, 7 steps, 0 of 7 probed entered Kraid's room. Energy as one
  number (262 + 263): 3 past 50, best 87, 62 steps, 0 of 5 entered. That plus missiles (keep a step if either rises
  and neither falls): 2 past 50, best 67, 8 ladders with >=8 missiles (up to 15), 71 steps, 2 of 10 entered Kraid's
  room (96 of 600 tries arriving with 47 energy and 6 missiles; 18 of 600 with 67 and 7). None passed 100 energy.
  Gains are enemy drops: about 105 of 120 energy steps were +5, missile steps +2, mostly at (29,10), (28,9), (29,9).
  Retention is not the blocker: 3,154 of 9,310 kept energy rises were invisible to byte 263 and were kept anyway by
  landing on another place. Attention is: 445 of 1.28M tries since the door was reached (0.035%) started at the door
  cell, 381 of its 496 saves were never tried, and a ladder step costs about 500 tries from one save. Correction: the
  earlier pairing rule ("263 steps exactly when 262 wraps") was wrong; 263 usually steps with 262 unchanged (hits of
  10 or 20). Being built behind a temporary flag: depth chains may take "this try ended holding more of a given
  spendable than its own start" as ground (per lineage, so a healthy passer-by sets no bar), only where tries mostly
  die, never trading one spendable for another. Cautions: "richer chain ground" locked chains on Dec 4 (ACK), and
  chain patience (200 tries) is below a step's ~500.
- **Review fixes (Dec 8, ~08:00 MST; branch review-fixes efa95c4 on ac4ceb9).** All six confirmed with a test that
  failed first: state.json keeps `tight` and `stopped_for_memory`, and a second memory stop within one cycle of a
  restart exits 5, which the supervisor does not restart; a same-kind peak is a growth baseline only within the last
  2 cycles; `facts.outside_pickups` includes a run's parents and a served archive re-reads them each chunk;
  `tools/stop` filters by working directory and fails if the run's lock is still held; a restarted run.py no longer
  ends the run on an unmerged step's goal (the real bug behind the reviewer's "goal.row lost"); `discoveries` uses
  `places.read`. Refcheck unchanged; 160 tests passed on 2 cores; the crash test is being run on the thinkpad before
  the merge. Not changed: the "stall" flag (fires when a chunk finds fewer than the previous one; with counts of
  60-120K that is mostly noise; options: need two declines in a row, a real drop, or a running average).

- **Possessions: gate passed, near-missiles race shows no difference, review findings fixed (Dec 8, ~09:00 MST; branch
  possessions 9602d84).** Gate (chunked run.py from near-missiles, chain beside chunks, kill -9 after a compaction,
  restart; 2 seeds per arm): main run and chain agree on the item list (`4218 step 5`) where flag-off disagrees (the
  chain keeps junk 2029-2031); item sets as spelled 20 and 23, after projection 3 and 3; rebuild equals compaction in
  all 4 runs; no assert. Its "rooms lower with the flag" (29, 29 vs 34, 35) was noise: the 8-seed race from the same
  save (7 minutes each) gives map cells 29.5 vs 29.5 (median), map places 3,327 vs 3,327, second missile pack 6/8 vs
  5/8, new places per try 0.60 vs 0.59, chain rooms joined 57.5 vs 54, tries from dominated sets 50% vs 46%. No run
  reached a third pack, so doubling never fired and the race tests the log rule only. "Fewer new places = less credit"
  is not seen; one real, untested mechanism: a chain step's "new rooms" count includes item sets, so duplicate
  spellings pad it, and with patience 3 one flag-on chain would have ended at step 4. The 6 gen17 map cells the
  doubling rule puts at risk are all in Kraid's area, first reached by 15-missile saves: (x1,y20), (x1,y28), (x4,y27),
  (x8,y21), (x9,y21), (x10,y21) (Kraid's room is (x8,y29)). Review fixes: a log entry must start where an earlier
  entry ended or at the start value (the reviewer's "every value an entry" would un-detect gen17's real log, whose
  pointer jumps 14 -> 18); the choice is stored in the run's settings in the facts, not an env var; a chain uses its
  parent's counter step; the 1, 2, 3 flag limit is documented; `ItemList` is a tuple. Suite 189 passed; refcheck
  unchanged. Seed 89's failure in `test_live_equals_rebuilt` was a test artifact (its join stored supplies its state
  didn't hold), fixed; seeds 0-199 pass. Reading: the log rule is safe and removes duplicate sets; its gain is only
  measured offline (18% of tries on gen17); the doubling half is unproven and its risk sits in Kraid's area.

- **Gain ground for depth chains: built, does not lift the door (Dec 8, ~09:45 MST; branch arrival-wall 4c68314 on
  efa95c4; temporary flag, off by default).** Chains may take "this try ended holding more of a given spendable than
  its start" as ground (Pareto over given spendables, a death's continue never counts, each amount once per room),
  only in rooms deadlier than the run's average; patience 3 x the run's own tries per gain (640-1,140). Runs of 4
  minutes, 6 workers, ~21M frames, from the door-route starts: flag off (1 seed) door best 12 energy / 2 missiles, no
  entry, 18,320 map places; flag on (2 seeds) door best 12 / 6 both, no entry, highest ladder 65 energy at (22,4) and
  41 at (28,8), 63 and 47 gain grounds, 24% of tries from gains in seed 1, 15,198 and 14,916 map places (about 17%
  fewer, against one seed). From the hub, flag on: door not reached, ladder 35. Fewer seeds than asked (3 each). The
  ladders stack near the area entrance (30 -> 65), not at the door: deaths respawn tries at the entrance, so that is
  where gains accumulate, and they reach the door no more often than before. A first version that exempted whole
  chains from death traps locked (9 chains took 66% of tries, 47% deaths); it was also the only run to enter Kraid's
  room (11 energy, 0 missiles, his HP untouched). No honest generic rule for reading energy as one number was found;
  the pairing sits in metroid.py as a marked crutch (`number_low_bytes`). Dropped as a fix (ACK). What stands from the
  night's three probes: saves reach Kraid's door at ~10 energy with 0 missiles; the lineages in that area are ones
  that died and respawned at 30; hand ladders show farming can reach ~50-90 energy and entry needs missiles too;
  neither room-record highs nor per-lineage gain ground made the explorer do it at the door.

- **Where gen17's tries go, by area and health (Dec 8, ~08:30 MST unit clock; arrival-wall ae4be83,
  `checks/arrival/attention.py`; run 1 at 3.87B frames, latest 300K tries; the chain looks the same).** My guess that
  attention is pulled to Kraid's area while healthy saves elsewhere go unused is mostly contradicted. Tries by area:
  Brinstar 51.6% (111 cells, 0 new cells in the latest 300K tries, 12 since chunk 10), Kraid's area 33.3% (85 cells,
  3 and 51), Norfair 15.1% (39 cells, 0 and 10); Kraid's share matches its size. By start save: Kraid <30 energy with
  bombs 27.9% of tries (35% die), Brinstar <30 with bombs 15.8%, Brinstar <30 without 14.8%, Norfair <30 without
  11.2% (39% die). 68% of live saves hold under 30 energy; saves with >=100 are 7.35% of live saves and get 7.43% of
  tries. Healthy saves with bombs: 20,142 live, all in Brinstar beside the first tank; they get 2.8% of tries, almost
  never die and found 0 of 73 new map cells since chunk 10 (Brinstar is spent for them). Live saves with >=100 energy:
  Brinstar 72,315, Kraid's area 2,213, Norfair 0. Norfair is entered only at respawn-level energy and mostly without
  bombs (best energy with bombs 30), yet bombs saves there had the best new-cell rate on 2% of tries. Tanks: two spots
  ever (Brinstar (7,25), Kraid's area (22,9-10)); no save holds 3. Only 4 live saves hold both bombs and the Long
  Beam. Kraid's room was reached once (3,624M frames, 1 save, 10 energy). Reading: health never leaves the room it
  was gained in; every frontier (Kraid's door, Norfair) is worked by saves at respawn-level energy. Related earlier
  result: the "never take damage" arm (Dec 7) reached a median 33 rooms in Norfair against 11.5, and was dropped
  because it hurt the Kraid fight itself.

- **Audit (Dec 8, 06:54 MST by the unit's clock; gen17 at chunk 19-20, 230 rooms).** Timestamps first: the stamps on my
  entries since the 05:00 audit drifted again and are wrong by up to three hours ("~06:00" was committed 05:13,
  "~07:15" at 05:42, "~09:00" at 06:15, "~09:45" at 06:43, "~08:30" about 07:00); from here entries are stamped from
  `ssh unit date`. (1) The Kraid diagnosis is half wrong: the wall starts upstream of the door. Entrance (19,7): 14,688
  saves, max energy 30, true, but 30 is also the power-on energy and does not prove a respawn. All 3,796 saves that
  entered Kraid's area walked in from Brinstar holding median 6 energy (max 30), none made in a try that died; none of
  the 860 door saves has a death-teleport ancestor inside the area. The Brinstar cells beside the elevator, (18,6) and
  (19,6), have held up to 98 energy while the elevator cells (18,7) and (19,7) max out at 30: healthy saves sit one
  cell away and never step in. About 45% of the area's 243,800 live saves do descend from an in-area death-and-continue
  (by proxy: parent more than 4 cells away and the try died), and those hold 30 energy, more than the walk-ins.
  (2) Ending a try at death was never tried (tries play on by design, explorers.py:602 "dying can be a strategy", :565
  a continue was the only way out of Ridley's lair); the data says it would free ~44% of area tries, leave the area
  poorer, and not fix the door. (3) Untried general direction: pick starts by how often their tries die. Run-wide 54%
  of tries start with <=10 energy and 15% above 30; in Kraid's area over the last 6 chunks 61% of tries start at 0-10
  energy, die 30-49% and find 0.28-0.32 new places per try, while starts at 21-30 die 6% and find 0.35, so moving
  tries to starts that survive costs no discovery, using only `tries.died`. Acting: offline replay of that, and a
  probe of why no healthy save crosses into the elevator cell. (4) Solid from the night: door attention 0.032% (659 of
  2.06M tries; 655 of 860 door saves never tried); the possessions race is a clean 8-seed null; six review fixes with
  failing tests. Under-tested: record highs (1 seed, 3 minutes), gain ground (1 seed vs 2; "17% fewer places" is
  noise-level), the ladder probe (2 seeds). Stale: "all door saves hold 0 missiles" is now 801 of 860. Activity, not
  learning: two builds aimed at the door when the poverty comes in from Brinstar. (5) Nothing unsafe: unit peak 25.5
  GB of 42.5, 691 GB disk free, facts 18.7 GB; gen17 gained 5 rooms in chunk 19 but will not pass Kraid as is.
  Decisions for Josh: the direction (survival-weighted starts, end-at-death, or race both), and whether gen17 may be
  stopped for a plateau.

- **Why nothing healthy reaches Kraid's elevator; survival-weighted starts replayed (Dec 8, 07:02 MST unit clock;
  arrival-wall 07c20b3).** Correction to the last audit: the "98 energy" beside the elevator is 2-5 saves per cell
  with byte 263 = 0x99, a mid-change reading; the real maximum at (18,6)/(19,6) is 35. The cliff is at the top of the
  shaft, (14,6) -> (15,6). Row 14, cells (14,4)-(14,8): best energy ever 94-102 (184 further east), 1,491-4,883 saves
  with >=60 per cell, and every one of them holds Morph Ball only, no bombs. The shaft (15,6)-(18,6): best 32-37, no
  save with >=60, and every shaft save holds bombs. The elevator cells: 30. So health and bombs are in separate
  lineages. Bombs saves hold 199 beside the tank at (7,25) and fade walking west: 103 at (7,13), 48-58 down column
  11, 40 at (14,6); no bombs save with >=100 sits anywhere on row 14. Probe, 600-step tries: row 14 healthy without
  bombs 0 of 900 go down; the same saves given bombs by an edit 1 of 900; shaft top as is (14 energy) 2% enter Kraid's
  area holding 6 and 81% die; shaft top with energy set to 199: 7.4% enter holding 183. The ride down costs about 16
  energy; the poverty is all upstream, on the walk from the tank. From the code: a healthier arrival at a known place
  is kept as "better", inherits the beaten save's try count, and earns no find. Replay of "pick starts by survival"
  on 3.9M tries since chunk 10 (tries freed / new places lost / new map cells lost of 68): weight = survival so far
  35.5% / 41.1% / 31.9; drop a save after 3 deaths in its last 5 tries 2.5% / 1.8% / 1; the same by map cell 13.9% /
  19.2% / 16. Survival is a poor stand-in for energy (correlation -0.18) and weak starts find more (0.36 new places
  per try at 0-10 energy against 0.16 at 100+), so survival weighting loses more finds than it frees tries: not worth
  building. Reading: the lever is one lineage holding bombs and health at (14,6), i.e. carrying health across a long
  walk.

- **Crash-test failure explained; chain-v4 moved to 8a321ed (Dec 8, 07:31 MST unit clock).** The intermittent failure
  of tests/test_side_by_side.py (rebuild 1,999 saves vs compaction 1,995; 1 fail in 7 natural runs on review-merge)
  was the test's "quiet" check, not the invariant: it looked for writes up to the kill, not up to the rebuild. When the
  haul byte (263) drops off the hoard list for a while, the chain steps beside two chunks have nothing to do and write
  no row; after the kill run.py restarts at that empty step slot and runs it before the main explorer resumes, the
  byte is back, the step merges its saves, and the rebuild includes them (caught run: 2,459 vs 2,465, the extra rows
  4280-4285 all chain-joined). A debug rebuild at every compaction matched 70 of 71 times. Possible since 3139172 (side
  by side, Dec 7), not from the memory work; a forced trigger fails on c6675d3 too. The one mismatch was a real bug in
  chain.py (since 963fc76): a later slot's redo deleted "its killed seeds and every row after", wiping an earlier
  step's finds while the chain explorer still held them, so its next chunk crashed on a missing state and run.py
  exited. Fixed: whichever step runs first discards a killed try's seeds, with an assert if stale rows sit under other
  rows; new deterministic test in tests/test_chain_step.py that fails before the fix. The crash test's quiet now runs
  up to the rebuild, a failed comparison names the differing saves, and it fails if the restarted run.py died. Not
  verified: that the first 1,995 vs 1,999 failure was this mechanism (it fits: four joined rows); one passing run
  logged "the archive's resume crashed" (likely stopping run.py while the chain explorer starts; unconfirmed). Merged
  with the six review fixes: suite 162 passed (crash test included, no skips), refcheck unchanged. Branch possessions
  (a473c57: `--possessions` = log rule only; `--doubling` separate, off) is next to rebase and merge.

- **Audit (Dec 8, 08:58 MST unit clock; gen17 at chunk 23, 250 rooms).** (1) "Health and bombs are in separate
  lineages" holds for the main run only. Main: bombs saves hold 199 at (7,25), 103-108 at (7,12)-(7,15), 40 at
  (14,6); column 11's best ever is 79-95 (not 48-58); no bombs save with >=100 past (8,11). Chain (run 2): bombs saves
  carry 164 down column 11 and along row 14 to (14,9): 3,316 saves there with >=100 (366 live). The cliff is one cell,
  (14,9) -> (14,8), where the best bombs save drops to 42: healthy bombs parents at (14,9) got 553 tries, 0 died, 0
  kept children in (14,8), while healthy no-bombs parents kept 555 children there from 1,958 tries and bombs parents
  at 30-99 energy kept 305 from 1,403 (unexplained). "The walk costs ~150 energy" is refuted: the best lineage lost
  about 35 over 25 cells. (2) Simpler reading: too few tries. The chain's 11,000 healthy bombs saves at
  (14,9)-(14,11) got 1,960 of 5.63M tries (0.035%; 0.18 per save against 0.38 for all bombs saves in those cells); in
  main, healthy bombs saves got 39 tries at (7,11) and 7 at (8,11). (3) Code (go_explore.py at 015a602): a dominating
  arrival inherits the beaten save's tries, children, deaths and productive counts (:161, :196-206); only "new" counts
  as a find (:1544, :1554); merit falls with tries (:281). Caveats: the parent still gets a child (:200); an arrival
  holding more of one thing and less of another, and a chain-joined save (:884), start at 0 tries. (4) My proposed
  direction ("a clearly healthier arrival counts as a find") is Dec 4's "richer chain ground" again, which fired
  54,613 times against 2,834 new places and locked chains; cheaper first: give a clearly better arrival a fresh try
  count (:196, one line). (5) Acting: the decisive test, no build: from live chain saves at (14,9) with bombs and
  >=140 energy, plain against `--hold 263=16`, and a probe of what happens to their tries at the (14,8) boundary.
  (6) Chunk 21's jump (235 -> 249 rooms) is a new frontier, west Norfair, ten cells (13-16, 13-18), plus two cells in
  Kraid's area, found first by the chain with a lineage holding bombs, 5-10 energy and 0-2 missiles. Kraid's room was
  reached again (15 energy). (7) Memory: `folded` and `known` are the only history-sized structures carried over
  compaction (run 1 has 2.36M places ever, +75K per chunk: about half of the 0.2 GB per chunk); the chain explorer
  grows the same (3.59 -> 6.81 GB at 155K saves); a memory stop lands around 15:00-18:00 today at this rate. To do:
  log their lengths at compaction. Stale in earlier entries: possessions is now possessions-v2 0e607c4.

- **Code review (Dec 8, 09:21 MST unit clock; chain-v4 ac4ceb9..8a321ed and branch possessions-v2 0e607c4; by reading
  only).** The six review fixes are present and read correct. No bug found in `facts.outside_pickups` with parents
  (a keyed lookup, same set for live, compaction and rebuild), in `pickup_log` (only ever adds; the gear byte cannot
  pass the new entry rule), or in place spelling (nothing bypasses `places.owned`). The new chain.py assert has no
  healthy path that fires it; it would fire only on an archive already holding never-explored rows of the next step's
  chunk under other rows, so gen17's facts get checked before any restart on new code. Being fixed on branch
  `review-fixes-2`, failing test first: (1) a real win can be missed: a step killed after its merge commits but
  before step.json is written never reruns and `passed_goal` stays False; and a step that beat the game and was
  killed before its merge returns "nothing to do" if the haul is empty or the chain quiet at restart; (2) exit 5
  ("memory stuck") never fires when the chain is live, because the restart's light step-alone cycle makes the stuck
  check see two cycles, so a run can loop stop -> restart -> rebuild for ever under the supervisor's limit; and
  `tight` in state.json is never cleared and the operator is never told; (3) `run.kill_leftovers` still matches
  explorers by run name only, so a same-named run in another checkout loses its explorers on stop and on every run.py
  start (the stop test stubs it). On possessions-v2, sent to its agent: `facts.started_with` reads settings written
  once at first start, so adding the flag to a started run's settings.json does nothing with no warning, and a bench
  fork takes it from its parent's snapshot (both arms of a fork race would be identical). Cleanups noted: chain.py
  asks "rows of this chunk" four ways with full scans; run.py re-parses every place of the run each chunk; two tests
  skip silently under xdist or -k.

- **The health wall is attention: given tries, plain go_explore walks health into Kraid's area (Dec 8, 09:22 MST unit
  clock; arrival-wall ae290f3; thinkpad, 6 workers).** Probe from 6 live chain saves at (14,9) with bombs and 164
  energy, 600 tries of 600 steps: 20% cross into (14,8) holding a median 148 (min 84), 8% reach (14,7), 0.3% die; the
  median crossing takes 270 steps, about five ordinary 50-step tries end to end. In the chain's archive, arrivals are
  kept, not turned away: of 4,017 kept children of healthy bombs parents at (14,9)-(14,11), about half took a beaten
  save's place and half were new places; 3,618 (90%) were never tried (mean 0.2 tries; the inherited try count is not
  the cause, median 0) and they were retired after a median 24M frames (by what is not established; guess: the keep
  budget, `trimmed`). Runs from those saves, 4 minutes, ~18-20M frames, 2 seeds per arm: plain reaches the elevator
  with 79 and 95 energy, first arrival in Kraid's area at 1.6M and 2.1M frames holding 79 and 95, furthest (27,3) with
  19-23 energy, no Kraid cell with >=100; `--hold 263=16` (the archive keeps only saves holding that much) arrives
  with 102 and 73, best in the area 147 and 103, 83-106 energy at (26,1) against 19-23, furthest (28,5) and (28,8),
  27 and 2 Kraid cells with >=100. Missiles 0-2 throughout; none reached the door. Reading: no keep rule is the wall;
  the full run never spends tries on its healthy bombs saves (0.035% of the chain's tries) and retires them; a hold on
  energy carries health about four times further but does not guarantee it on arrival. The auditor's one-line idea
  (fresh try count for a better arrival) would not help: those arrivals already have ~0 tries. Two seeds per arm.

- **gen17 stopped (Dec 8, 11:37 MST unit clock) on Josh's word; audit of the energy-hold recommendation (11:39).**
  gen17 final, ~11 h and 29 chunks from power-on (first leg 9417ef7, then 015a602): 252 real map rooms (gen16: 240),
  Morph Ball, bombs, Long Beam, Ice Beam, 25 missile capacity and 1 tank on its furthest save, two tank spots found,
  no boss; Kraid's room reached twice (10 and 15 energy), west Norfair found late by the chain. `tools/stop` failed
  on its first real use (stopped nothing; `run.kill_leftovers` missing when run against the run's pinned 015a602
  checkout); stopped by PID. Audit: (1) "the chain neglects and retires its healthy bombs saves" is the base rate: 87%
  of all chain saves are never tried (healthy bombs 86%), 95.7% of a step's saves are retired (95.9%), ~60% at the
  step boundary by the keep budget (~700K new saves for `chain_keep_saves` 150000) and 30-34% beaten by a better
  arrival; healthy bombs saves are 2.7% of saves and get 2.8% of tries: attention is even, they are rare. (2) The
  missile hold leaks: 49% of chain tries start from saves with under 5 missiles; ~74% of tries go to saves under 30
  energy in chain and main. (3) Energy was left out of the haul on purpose (chain.py:7 limits it to ammo), and the
  missile rule does not carry over: `chain.carried` takes the least a pickup gave, which for 263 would be 3; the
  test's 16 was hand-picked; `kept_holding` passes any save that spent and then crossed a door. (4) My last test
  used the wrong seeds: saves with bombs, >=5 missiles and >=100 energy exist (chain 46,176 since 06:49, 5,533 live,
  3,330 inside Kraid's area at (22,9)-(22,11); main 2,586 there, 320 live); best energy with bombs and >=5 missiles
  at (28,8) is 49-54, so the open stretch is (22,x) -> (28,8) -> the door. Acting: a 3-arm test from those seeds on
  the unit, 4 seeds each: plain, `--hold 4217=5`, `--hold 263=16,4217=5`; refuted if hold-both doesn't beat plain
  in 3 of 4 seeds or most kept saves sit below the hold. (5) The auditor's general reading: a "restock trip": a small
  fresh archive seeded from the richest live saves near a poor frontier, keeping saves not much poorer than their
  parent in whatever pickups give; the hold is only its keep-rule half with a hand-set number; the trip (where from,
  where to, fresh attention) is the general part and covers missiles, Kraid health and Norfair alike.

- **chain-v4 moved to d8a456d (Dec 8, 11:43 MST unit clock): the possessions flags and one test fix.** possessions-v2
  44844ae plus a11ece7. `--possessions` (temporary, off by default) drops the game's pickup log from item sets;
  `--doubling` (separate, off, only with `--possessions`) spells step counters on a doubling scale. Both are fixed
  when a run starts and read from the run's settings in the facts (`facts.started_with`); a run without settings (a
  chain archive, a snapshot) follows its parent; a bench fork writes and uses its own; if settings.json later
  disagrees, run.py warns every cycle that the change is ignored. The test fix: `test_chain.py`'s hold test now
  walks up to the lineage's floors row (it failed 3 of 37 standalone runs when a grandchild of a save kept below the
  floor past a door landed in another room). Full suite on the unit: 229 passed, 17 xfailed; refcheck unchanged with
  the flags off. Not yet measured live: the log rule's gain past bombs (offline: 18% of tries on gen17), and doubling
  at all.

- **Hold test from armed, healthy saves in Kraid's area: refuted; the wall is getting out of the tank branch (Dec 8,
  11:51 MST unit clock; arrival-wall b27aef3; unit, 6 workers, 4 minutes, ~25M frames per run).** Seeds: 16 live chain
  saves at (22,9)-(22,11) with bombs, 6-8 missiles and 112-199 energy. Two seeds per arm (not the 4 planned: after
  two, hold-both could no longer win 3 of 4). Plain, `--hold 4217=5` and `--hold 263=16,4217=5`: in every run no
  save with >=5 missiles reached (28,8) or the door, Kraid's room was never entered, and 95-98% of kept saves sit
  below 100 energy in every arm (below 5 missiles: plain 88-92%, hold missiles 60-78%, hold both 32-59%). Best energy
  at (22,8) -> (22,7): 179 -> 99 or 179 -> 30-35 in all arms. The missile hold costs about a quarter of the map
  places (10,798 and 13,194 against 15,476 and 18,013). The energy hold does not leak through spend-then-door (no kept
  save below 100 has a parent at 100+); everything west of (22,8) holds at most 30 (guess: a death's continue lets the
  weak saves in). Probe from the 16 seeds, 800-step tries: 88% die from 112-199 energy; 3.8% reach (22,8) with no
  energy lost (179 energy, 6 missiles); 0 of 960 reach (22,7). The seed room is platforms over an acid floor with
  flying enemies: random play falls in and dies. So the open stretch is (22,9)-(22,11) -> (22,8) -> (22,7), before the
  route to the door even starts; no hold addresses it. What refills saves to 199 there was not found (121 of the 151
  such saves hold one tank). Both holds dropped (ACK).

- **The tank branch's exit: chains work there, places are fine, the cells count as new; the stop is at two spots,
  probably a missile door (Dec 8, 11:57 MST unit clock; arrival-wall d7ec858).** Corrections to the last entry: "88% of
  tries die" was for 800-step tries; in the explorer's 50-step tries healthy starts there die 0-1% (the acid kills
  slowly), so death traps are not the cause; and a place is a 16-pixel cell of dead-reckoned position, not a screen
  (healthy saves cover 211-310 distinct places per map cell). In gen17, tries started in (22,9)-(22,11): chain depth
  7,642 / map 5,587 / records 3,683, main 9,456 / 8,931 / 6,624; from saves with 100+ energy 3,148 and 7,495. Runs of
  depth tries by one worker from a 100+ start (a stand-in for chains, which are not in the facts): 8 in the chain, 23
  in main, median length 201 (patience is 200), max 583 and 707, furthest west start (22,8). Recontextualization
  works: 1,240 of 2,315 two-tank saves at (22,8) in the chain (1,309 of 2,417 in main) were new places when found.
  Healthy saves ever at (22,7): chain 0, main 222, all holding 0 missiles. Probe from the 16 seeds: 824 of 845 deaths
  are in the acid (screen y >= 192); height is not the limit (28% of tries reach the top third); a greedy westward
  ladder (2.5M frames each, at most 10 energy lost per step) gets 0 of 16 to (22,7): 13 stall at one spot (screen x 68
  of (22,9), holding 139-184) and 2 reach the far west edge of (22,8) holding 179 energy and 6 missiles and get no
  further. Guess, unverified: that edge is a missile door that costs 5 from the inside too, which fits main's 222
  healthy saves at (22,7) all holding 0 missiles; then no save leaves healthy still holding 5 missiles unless it
  carries 10 or more, and Kraid's door needs 5 again. One lineage traced: walks in from a respawn with 30 energy,
  picks up the second tank at (22,9) (299), falls to 199 within 1M frames, then gains missiles 0 -> 2 -> 4 -> 6 from
  enemy drops; the refill is the tank pickup itself.

- **chain-v4 moved to af8d105 (Dec 8, 11:59 MST unit clock): second round of review fixes.** Each confirmed with a test
  that failed first. A win is read from the facts (`facts.beaten_rows`, a save at the BEATEN place) for chunks and
  steps alike, and `chain.step` merges an explored, unmerged chunk before any "nothing to run" (a step that beat the
  game and was killed could be lost two ways); the later merge no longer counts an earlier slot's rows as its own.
  The memory-stop loop: state.json keeps the chunk of the last memory stop and "stuck" means at most one main chunk
  since then (exit 5, not restarted); a tight start prints how to clear it; a larger cap clears it; tight also ends
  by itself when the last chunk-alone peak plus the last step-alone peak stays under 0.5 of the cap for 4 cycles
  (entry stays at 0.68), one log line each way. `kill_leftovers` only touches processes whose working directory is
  this repo's runs/<name>/code (it killed a same-named run's explorers in another checkout). The stall flag fires on
  a chunk that finds nothing or on two declines in a row. gen17's facts checked: the new chain assert would not have
  fired. Full suite on the unit 238 passed, 17 xfailed; refcheck unchanged. Unverified: the extra scan of a run's
  saves per boundary was not timed at gen17 size; `tools/stop` has still never stopped a live run (its first real
  use, on gen17's pinned older code, failed).

- **The missile-door guess was wrong: leaving the tank branch is free (Dec 8, 12:32 MST unit clock; arrival-wall
  209c802).** Probe from 8 saves at the west edge of (22,8), 600 tries of 300 steps, with missiles set to 6, 3 and 0:
  26.7% reach (22,7) in every group, median 12 steps; $039F stays at 1. In the facts, leaving (22,8) -> (22,7): main
  986 pairs, 978 parents held under 5 missiles (528 held 0), missile change 0 in 907; chain 725 pairs, 720 unchanged.
  Entering (22,7) -> (22,8): parents with missiles pay (9 -> 0-1 in main; 5 -> 0 in the chain), parents with under 5
  pass free (471 of 500 pairs in main), so the door seems to stay open for a lineage once paid (guess). What stopped
  the two greedy ladders at x 4-5 is unexplained (probably the ladder's acceptance rule). Missiles inside the branch:
  saves ever with 5+ / 10+ / 15: main 3,091 / 1,037 / 135, chain 5,703 / 756 / 69; none with 10+ also held 100+
  energy; per 1,000 tries started inside, 22-27 missiles gained and 43-95 lost on kept pairs. Still open: the probe
  saves at the west edge die 48% within 300 steps, and where the energy goes between (22,8) and the hub is not
  explained. State of the diagnosis: several confident readings of this route have now been refuted in turn
  (respawn lineages, the elevator, the Brinstar walk, neglect, holds, the pit, the door); what stands is that every
  save past (22,7) toward the door holds little, and no mechanism tried has changed that.

- **A fresh archive from the healthy saves carries health most of the way to Kraid's door; missiles don't come
  along (Dec 8, 13:29 MST unit clock; arrival-wall 9e30b00; chain-v4 af8d105, flags off, 20 workers, ~9 minutes).**
  Josh watched the tank-room video (Tapes): every death is the bot stuck in acid, hard for a person to get out of
  too, and the weak lineage's run looked solid apart from its energy. gen17 has no save outside the acid room with
  bombs, >=5 missiles and >=100 energy: at (22,7) 34 live saves, all 139 energy and 0 missiles; in (22,8) 6 armed
  (179 energy, 6 missiles) at its east end and about 600 healthy with 0 missiles. Plain explorer from those 40 saves,
  2 seeds (144M and 167M frames), best energy (saves with 100+): (22,7) 139 (706) and 139 (758); hub (21,7) 139 (556)
  and 139 (487); (22,6) 139 (1,012) and 144 (1,588); (22,4) 119 (639) and 124 (1,040); (22,2) 94 (0) and 124 (234);
  column 1 (22,1) 73 and 64, (26,1) 73 and 55; (27,3) 32 and 35; (28,8) not reached and 55; the door (29,9) not
  reached and 14; Kraid's room not entered. In gen17's full run no cell past (22,7) on that route ever held more
  than 47 (row 21, the weak lineages' path). Missiles: healthy saves gained at most 4; no route save held 100+ energy
  with 5+ missiles; the armed seeds' descendants reach (22,7) only at 30-35 energy with up to 7 missiles. Tries: 3-5%
  started in the acid cells, 19-24% died. Reading: given a small fresh archive, the plain explorer walks health along
  a route the full run never carried it on (same lesson as the "fresh short layer from the frontier" results of
  November); health and missiles still travel in separate lineages; nine minutes is not enough to reach the door
  healthy. The agent's hand ladders and its row-21 route list misled twice and are not evidence.

- **Continuing the small archive walks health to Kraid's door; fresh layers do worse; missiles still don't join
  health (Dec 8, 14:11 MST unit clock; arrival-wall 6bfa5fd; from seed 2's archive at 167M frames, 10 workers per
  arm).** (A) the same archive resumed for three more legs; (B) a new archive each leg seeded from every save at a
  map place new in the previous leg (a random 2,000 when more; a "richest by spendables" rule was dropped because it
  picked 39 of 40 seeds inside the acid branch). A, after legs 1-3 (254M, 336M, 430M frames in total): furthest cells
  with 100+ energy (26,8)-(26,9) at 119; then (27,8), (27,9), (28,9) at 119-124; then (27,9) 139 and (28,9) 124; best
  energy at the door 18, 28, 53; Kraid's room entered at 236M frames (first with 9 energy), best energy inside 9, 28,
  33; lowest Kraid HP 91, 88, 87; 2,485 saves in his room by the end with at most 2 missiles; no kill. B (93-99M
  frames per layer): furthest 100+ cells (26,7)/(24,7), (27,7)/(24,5), (27,7) 104; door best 18, 13, 11; never
  entered Kraid's room. A ends at 705K live saves with 13-19% of tries from the newest tenth of places; B about 220K
  per layer with 5-6%. Missiles at A's end: healthy saves outside the tank branch hold 0-4 (10 hold 5, all at
  (24,7)); at the door 1,472 saves hold 5+ missiles and none is healthy; the 4,094 saves with both are almost all
  still inside the acid branch. Reading: from these seeds health needed about 340M frames (about half an hour of the
  unit) to stand beside the door, something gen17 did not do in 11 hours inside its 1M-save archive; restarting
  layers throws away what the archive learned; the missing piece is 5 missiles on a healthy save. A's third leg hit
  the 10-minute cap while resuming 1.2M saves and was rerun shorter.

- **Audit (Dec 8, 14:57 MST unit clock; written 14:59): the "new item set gets its own archive" reading does not
  hold.** Corrections to the last two entries. (1) "A handful of saves among a million" is wrong. After the tank
  pickup (2,065M frames, row 5666301) gen17's main run held 607,804 two-tank saves (4.5% of saves found) and gave them
  258,487 of 5,145,694 tries (5.0%): the item set got its share. 81% of those tries started below 100 energy outside
  the acid cells, because a death keeps the tanks (30-energy two-tank saves sit in 10 Kraid cells in the pickup chunk
  itself). What was starved is HEALTHY two-tank starts: 0.43% of tries (0.14% outside the acid cells), against 3.1%
  in the small archive. An item-set trigger does not pick out the healthy saves. (2) "No cell past (22,7) on that
  route ever held more than 47 in gen17" was measured on the agent's row-21 route list, not the column 7-9 path the
  small archive took: it is wrong. gen17's main run got healthy saves (119-139) to (22,7) 45M frames after the pickup
  and to (26,7) and (27,7) by 2,538-2,564M; 15,491 healthy two-tank saves stood outside the acid cells. The small
  archive's seeds were at (26,7) within 1M frames; its real gain is one step, (26,7) -> (26,8), at 216M frames, after
  664 tries from healthy saves at (26,7)/(27,7); gen17 gave those two cells 439 such tries in 3,350M frames (23x
  thinner per frame, 1.5x fewer in count). One crossing, in one archive. (3) "Health to Kraid's door" overstates it:
  the door cell's best is 53 and (28,8) 75; healthy saves reach (28,9) (124 energy, 104 saves); best inside Kraid's
  room 33. "Fresh layers do worse" is one run per arm with one seeding rule. (4) What a "new item set" rule would
  have seeded with: three saves at (22,10) with 299 energy and 0 missiles and one at (22,9) with 133, inside the acid
  room; they got 12 tries in main; only row 5666303 still has a state. (5) It is the old idea: `chain_per_item`
  (Dec 7) helped "less and later" than item sets alone; freeze-gated layers pulled 42-82% of tries and did not beat
  main; the Nov 25 portfolio spent 75% of compute on junk branches. And it does not fit: gen17 has 94 item-set
  spellings (12 with `--possessions`), a chain explorer is 5.7-6.8 GB at 150K saves, so 12 archives is 70-80 GB
  against a 48 GB cap. (6) Missiles: entering the tank branch costs them, so tank lineages start at 0; none of main's
  15,491 healthy outside saves holds 5+; the chain's missile hold likely drops healthy leavers for holding 0 (guess).
  Lead: 37% of the small archive's saves have missile capacity 20 (a pack picked up in-run). Deciding test, no build,
  after the live run: a plain small archive seeded from row 5666303 alone, 2 seeds, pass = a healthy save at (26,7)
  by 150M frames; and continue seed 1's archive to see whether the (26,8) crossing repeats.

- **The hour-long continuation of the small archive (Dec 8, 15:33 MST unit clock; Josh approved the run; arm A, 20
  workers, 50 minutes, 430M -> 923M frames).** No kill: lowest Kraid HP 82 of 96, unchanged after ~520M frames.
  Kraid's room: 7,368 saves, best energy 58, most missiles 8. Door (29,9) best energy 53; (28,8) 85. Cells holding
  100+ energy: 37, the furthest (26,8), (26,9), (25,9) at 144, (27,8) 149, (24,11) 121, (27,6) 115. Saves with 100+
  energy and 5+ missiles: 10,257, now also outside the acid room: (25,7) 1,051 and (26,7) 833 (the rest at
  (22,8)-(22,11)); the first of them descends from an armed seed at (22,8) (179 energy, 6 missiles). New ground late
  in the leg: (23-27,12), (25,10), (25,11) at 60-95 energy. The archive ended at 3.7M saves (1.4M with a state),
  820K places, with 6% of the chunk's tries from the newest tenth of places: it is no longer small. Reading: health
  and missiles did join in one lineage and reached four rooms out, but in an hour nothing healthy and armed reached
  the door, and Kraid lost 5 HP. One archive, one seed.

- **Deciding test passed: a small archive from the one in-acid save reaches (26,7) healthy, twice; the next step
  east does not repeat (Dec 8, 16:10 MST unit clock; arrival-wall 90bccbe; chain-v4 af8d105, flags off, 20 workers,
  one 8.5-minute chunk each).** Seed: gen17 main row 5666303 alone ((22,10), inside the acid room, 299 energy, 0
  missiles): what a "new item set gets its own archive" rule would have had. Pass mark fixed beforehand: a save with
  100+ energy at (26,7) by 150M frames. Seed 1 (157M frames) / seed 2 (155M): first healthy save at (22,8) 0.2M /
  0.4M; at (22,7) 6.4M / 22.7M; at (26,7) 12.2M / 50.2M; at (26,8) never / never. Best energy at (26,7) 239 / 236, at
  (27,7) 204 / 196; cells holding 100+ energy 37 / 20; tries started in the acid cells 4.6% / 4.2%, died 20.0% /
  24.3%; healthy saves with 5+ missiles 60 (all exactly 5) / 877 (up to 10), most healthy saves 0-2; best at the door
  18 / 35; best at (26,8) 10 / 30. For scale, gen17's main run first had healthy saves (119-139) at (26,7)/(27,7)
  about 475-500M frames after the pickup. Second part: plain-1 (the other 40-seed archive) continued two legs to
  275M and 397M frames holds 149 at (26,7) but never put a healthy save in (26,8), (27,8), (27,9), (28,9) or the door
  (best 27-42), while arm A had crossed by 254M: the (26,7) -> (26,8) step is not reliable at these frame counts. Its
  healthy saves hold up to 12 missiles. Reading, limited to what was tested: a small archive seeded from the first
  save of the new item set carries health out of the acid room and four rooms on in 12-50M frames, with more energy
  than gen17 ever held there; it does not by that alone reach the door healthy and armed.

- **Audit (Dec 8, 16:55 MST unit clock): the small archive's gain is more tries, not better tries; the bottleneck is
  energy on arrival.** (1) Tries from two-tank saves until the first healthy save at (26,7): gen17 main 57,211 (6,565
  from healthy saves) over 473M frames; single-1 34,176 (5,684) over 12.2M; single-2 139,963 (9,819) over 50.2M. The
  same order of tries: the gain is "the whole machine on one corner" (gen17 gave two-tank saves 8% of its tries). At
  the chain's 12 of 22 workers a side archive would get there in 1-5 minutes against gen17's ~4 chunks: about half an
  hour saved in an 11-hour run. The pass mark could not tell "own archive" from "more tries". (2) gen17's chain at the
  tank pickup: step 10 seeded stand-ins (main rows 5694953 / 5699245 / 5697084, all 6 energy, 2 missiles, in
  Brinstar); the chain archive then held 502,612 two-tank saves, 8,040 healthy (7,481 with 0 missiles), all in
  (22,8)-(22,11), which got 3,938 of 4.18M tries (0.09%); best two-tank energy at (22,7)-(27,7) 92, at the door 25. A
  side archive for the newest item set would need no missile hold, no adoption of 6-10K main saves per step, and a
  seed of only the pickup save; the hold cannot go (it passed the red door on Dec 6 and Kraid's door is red too), so
  it would be a third explorer, and gen17 was already memory-tight. (3) (26,7) -> (26,8) is two steps: the exit is
  the cell's bottom-right corner (dead-reckoned x >= 1200, y >= 2944). From the corner about 1 try in 5-22 crosses
  (A healthy 10 of 223, A weak 81 of 947, plain-1 weak 29 of 153); from elsewhere about 1 in 600-1,100, the same for
  weak and healthy; plain-1 has no healthy save at the corner (0 of 3,453 tries crossed). A's crossing: rows 739356
  -> 739419 (the corner) -> 739467, 34 + 46 steps, 119 energy throughout, no cost. Why healthy arrivals at the corner
  are not kept is not found (guess: weak saves already hold those places). (4) Likely bottleneck: a kill costs about
  280-300 energy and two tanks cap at 299; best seen today 239 at (26,7), 149 at (27,8), 53 at the door, 58 in
  Kraid's room after an hour. "Healthy = 100+" is too low a bar for the kill. (5) Corrections: in the hour-long
  entry "health and missiles did join in one lineage" is wrong: the first such save descends from a seed that
  already had 179 energy and 6 missiles; it walked out. "A had crossed by 254M" was 215.9M. Next, as 10-minute
  probes: a small archive from single-1's 200+ energy saves at (26,7)/(27,7), pass = 200+ at (28,9) or the door, 2
  seeds; and an offline query on why healthy arrivals at the corner are not kept.

- **200+ energy does not get past (26,7); healthy saves never reach its exit corner (Dec 8, 17:16 MST unit clock;
  arrival-wall 357e052; chain-v4 af8d105, flags off, 20 workers, 8.5 minutes).** Probe 1, pass mark fixed
  beforehand (a save with 200+ energy at (28,9) or the door): FAIL on both seeds. Seeds: 87 saves from single-1, all
  at (26,7), 204-239 energy, 0 missiles. Seed 1 (177M frames): best at (26,7) / (27,7) 244 / 239; one lineage
  crossed, best at (26,8) 104 (first 100+ there at 94.6M, at (27,8) 129.2M, at (28,9) 103.8M); best at (28,9) 104;
  door not reached. Seed 2 (162M): (26,8) never reached healthy; (28,9) 23, door 10. No save with 150+ ever left
  (26,7)/(27,7); healthy saves past it hold 0 missiles; Kraid's room not entered. Probe 2, the exit corner of (26,7)
  (x >= 1200, y >= 2944), kept saves: A (the archive that crossed) 713 corner saves, 77 with 100+ energy (35 as a new
  place, 42 taking a beaten save's place), 41 with a healthy parent, kept children in (26,8): 2 from healthy and 237
  from weak; plain-1 132 corner saves, none healthy, none with a healthy parent, 49 children in (26,8), all weak;
  single-2 216, none healthy, 18 children, all weak. No case found of a weak holder beating a healthy arrival
  (`beats`, explorers.py:299, applied at go_explore.py:151-161, needs the holder to hold at least as much of every
  hoarded byte). In A the 77 healthy corner saves got 52 tries, 44 never tried. Limits: turned-away offers leave no
  fact; the corner coordinates gave 0 saves in single-1, so they may not carry across archives. Reading: with two
  tanks this explorer does not carry a full or near-full stock toward Kraid; healthy lineages rarely get to the one
  spot the room is left from, and the one that did arrived with 104.

- **Code review (Dec 8, 17:21 MST unit clock; chain-v4 8a321ed..af8d105; by reading only).** Earlier fixes hold. No
  way found to read a non-win as a win, no double merge, no explorer kind missed by the working-directory match; the
  tight rule cannot flip-flop; with `--possessions` from the start the log is found at the second pickup and run
  and archive agree again at the next boundary. Being fixed on branch `review-fixes-3`, failing test first: (1) a
  tight restart can end the run for good with memory fine: its first cycle has one explorer up, so the next
  projection adds a false growth (step 16 GB, chunk, step 30 GB reads 44 over 43.2) and the stop counts as "stuck"
  (exit 5); (2) a win whose video render dies never gets a video (the restart says "already beaten" and exits 0);
  (3) a chain archive adopts a spelling flag added to settings.json after the run started and before the archive's
  first step, while the run ignores it; (4) `tools/stop` imports its own checkout's `run`, which is why its
  first real use on gen17's pinned older code failed, and its test fakes that line; (5) `facts.beaten_rows` scans
  the whole run 2-3 times per cycle with no index on place (~15M rows at gen17 size), as `discoveries` does.

- **chain-v4 moved to 801a3d5 (Dec 8, 17:53 MST unit clock): third round of review fixes.** All five confirmed with a
  failing test first. A start's first peak of each kind is no growth baseline, and only a real overrun (not a
  projection) can count as "stuck". `finish` renders the win's video from the facts and a start that finds the game
  beaten with no video renders it (tested with a stand-in renderer). `started_with` reads only a run's own
  `flags`; a run with a parent and none follows its parent. `tools/stop` runs `kill_leftovers` from the run's
  pinned code, with an end-to-end test that stops a real supervised toy run. Whole-run scans made incremental, timed
  on gen17's facts (19.1M rows): `beaten_rows` 2.7 s + 2.3 s per cycle -> 0.1 s; `discoveries` 98.7 s per chunk
  -> 9.2 s (it still reads the whole run once per start, 93.6 s, and when the item list changes). So late in gen17
  about a sixth of each 10-minute chunk went to counting discoveries. Full suite on the unit 244 passed, 17 xfailed;
  crash test 3 of 3; refcheck unchanged.

- **Audit (Dec 8, 18:59 MST unit clock): "go get stronger" and "carry energy to Kraid" are the same problem.**
  gen17 run 1 (19.1M saves, 8.57M tries) and archive A. (1) Every frontier is worked by near-dead saves, not only
  Kraid's. Last 6 chunks: 71% of tries start under 30 energy and 6.6% at 100+ (almost all in Brinstar, finding
  0.07-0.14 new places per try). Norfair: 52 cells, none ever held 100+ (best 70); west Norfair (columns 13-18) best
  28; the newest cells (21,26)-(21,28) best 3, with 70-84% of tries dying. (2) "Stop pushing on Kraid" frees nothing:
  Kraid's room got 668 of 8.57M tries; the area split in the last 6 chunks is Brinstar 48% / Kraid's area 34% /
  Norfair 18%. No new item value since chunk 22 (2.37B of 5.89B frames); cells first reached since chunk 40 (Norfair
  12, Kraid's area 7, Brinstar 0) got 2% of late tries. (3) A death-based give-up rule moves little: the Dec 7
  branch's rule (a place with 3 deaths and nothing found) would withhold 4.7% of tries; cells where over half die
  2.4%; deaths are 21% overall; the waste is weak tries that live and find little. The Dec 7 give-up test started
  from a 1-tank save inside Kraid's room and never tested coming back. (4) The fight needs about 290 energy (five of
  six kills cost 280-300, about 3 energy per Kraid HP; the honest 299-energy save killed in 1 of 8 runs at 90M
  frames, 0 of 8 at 30M); with a third tank and today's losses an arrival holds roughly 77-160: not enough either.
  (5) Gear is not the gap: of 1.15M live saves 95,597 hold bombs + Ice Beam and 11,044 bombs + Long Beam (the
  earlier "4" was stale); none holds all three; none holds 3 tanks; no Ice or 2-tank save has been in Norfair.
  (6) The nearest third tank is inside Kraid's room (an earlier kill took it and peaked at 399), and a pickup refills
  on the spot; archive A's 7,368 saves there got 7,127 tries and did not find it. Stale: "Norfair 39 cells" is 52;
  "Kraid's room reached twice" (main holds 635 saves there, best 20 energy); "200+ does not get past (26,7)" rests
  on 2 seeds of 0-missile starts. Experiments queued, pass marks fixed: E1 a small archive from A's saves in Kraid's
  room, pass = a 3-tank save there (then 4 seeds from it, pass = 1 kill); E2 a small archive from the best bombs
  saves in Norfair at (15,13) and (21,26)-(21,28), pass = 10+ new cells or any new item value. If both fail the
  problem is restated as "carry energy to any frontier".

- **E1 and E2 (Dec 8, 19:38 MST unit clock; arrival-wall 0637280; chain-v4 801a3d5, flags off, 20 workers, one
  8.5-minute chunk per seed).** E1, from 100 of archive A's saves inside Kraid's room (all 53 energy, 0 missiles, 2
  tanks, bombs, missile capacity 20); pass mark = a third tank picked up in that room: FAIL on both seeds. But seed 1
  (160M frames) found a third tank elsewhere: at 64M frames a 6-energy lineage that had left for Brinstar picked one
  up at (14,9) (the pickup cell is not confirmed: it is the first kept save's cell) and jumped to 399; the run ends
  with 201,593 three-tank saves, 6,277 of them back in Kraid's area at (25,7); best energy 399 in Brinstar and 300 in
  Kraid's area; lowest Kraid HP 51, no kill; missile capacity 20 -> 25. gen17 never took that tank in 5.9B frames.
  Seed 2 (149M): no tank, best energy 110, Kraid 76. In Kraid's room saves cover tracked x 1280-1568, y 3616-3840
  except a block at x 1344-1472, y 3776-3840 (wall or unreached, not known). E2, from 80 bombs saves in Norfair (40
  at (15,13) with 28 energy, 40 at (21,28) with 3; 0 missiles), pass mark = 10+ map cells new to gen17 or a new item
  value: FAIL (1 new cell and 0; no new item value; missile capacity 10 -> 20, which gen17 had passed). The kill test
  from the three-tank saves is running: 4 seeds, pass = 1 kill.

- **Kill test from three-tank saves: 0 kills in 4 seeds; energy now reaches the cell before the door (Dec 8, 20:16
  MST unit clock; arrival-wall fec0c06; chain-v4 801a3d5, flags off, 20 workers, 8.5 minutes per seed).** The third
  tank's pickup is confirmed at Brinstar (14,9): row 272556 of e1-1 at 64.0M frames, a try that started there with 6
  energy, 0 missiles and 2 tanks and ended with 399, on a lineage that respawned at (14,4) with 30 and walked (14,5),
  (14,6), (14,8), (14,9). Three-tank saves in Kraid's area with a state: 54,849; best energy 276 at (25,7)-(27,7),
  281 at (22,8), 300 at the entrance; the richest all hold 0 missiles. Kill test from the 100 richest (276-300
  energy, 0 missiles), pass mark 1 kill in 4: FAIL. Seeds 1, 3, 4 (149-151M frames): best at (26,7) 300, never a
  200+ save at (26,8); the same crossing as before. Seed 2 (158M): a 200+ save at (26,8) at 13.3M frames and 296
  energy at (28,9), the cell before the door, from 87.4M on; it never reached the door cell (29,9) in the 70M frames
  left. Missiles on healthy saves: at most 6 at (26,7), 2 elsewhere. No run entered Kraid's room. So with three
  tanks and its own archive a lineage keeps nearly all its energy to the last cell (296 of 300): the earlier "two
  thirds lost on the way" was about lineages nobody followed, and energy is no longer the shortfall there; what
  stops it between (28,9) and (29,9) was not checked (5 missiles for the red door is the obvious candidate).

- **From the cell before the door: Kraid's room entered with 221 energy in one seed, Kraid down to 37; the "missiles
  for the door" guess was wrong (Dec 8, 20:36 MST unit clock; arrival-wall 5e0d7fa; chain-v4 801a3d5, flags off, 20
  workers, 8.5 minutes).** Read-only first. In kill-2 nothing blocked the healthy saves at (28,9): the 12 saves with
  200+ energy there got 3 tries in 70M frames. In archive A entering costs no missiles: of 6,249 kept entries into
  the door cell (29,9) 4,114 held under 5 missiles, and of 1,322 into Kraid's room 1,288 held under 5 (680 held 0);
  the doors on that side are blue. Probe, pass mark fixed beforehand (a save with 200+ energy inside Kraid's room):
  only 2 seeds existed, both at (28,9) with 296 energy, 2 missiles, 3 tanks. Seed 1 (166M frames): room entered at
  8.8M; best energy in the room 221 (first 200+ save at 148.2M): PASS; best at the door 241; lowest Kraid HP 88 / 70
  / 37 / 37 at 25M / 50M / 100M / end, stalled for the last 60M; no kill. Seed 2 (165M): entered at 9.9M; best in
  the room 136: FAIL; door 176; Kraid 83 / 83 / 76 / 72; no kill. Drops do give healthy saves 5+ missiles (most on
  any 200+ save 6-10; 5,242 and 1,432 such saves), but those stand at (27,5)-(27,7), not in the room; the best room
  saves hold 0-2. Where 75-160 energy goes between (28,9) and the room was not checked. The pattern over today's
  probes: each small archive seeded at the furthest healthy saves advanced one stretch (acid room -> (26,7) -> (28,9)
  -> Kraid's room at 221, Kraid 96 -> 37), and inside each archive the next frontier's healthy saves then got almost
  no tries (12 saves, 3 tries in 70M frames).

- **Audit (Dec 8, 20:54 MST unit clock): corrections to the evening's three entries.** (1) "Losses were about
  lineages nobody followed" is not supported: healthy (200+) saves at (26,7) got about the same tries in every kill
  seed (2,006 / 1,818 / 1,891 / 1,901) and only kill-2 crossed; kill-1 and kill-4 hold no save at (26,8) at any
  energy. Same effort, 1 of 4 crossed: the (26,7) -> (26,8) crossing is the limit. (2) "12 saves, 3 tries in 70M
  frames" is wrong in detail: the save at (28,9) at 87.4M held 216, not 296; the ten 296 saves appeared at
  128.8-144.1M, had 14-29M frames left and got 0 tries; all 3 tries started from the two 216 saves. "Kept 296 of
  300": the seeds held 276, the lineage (21 saves) never dipped and gained 20 at (26,8); the other lineage lost 60;
  three tanks hold 399, not 300. (3) "The front gets few tries" holds in every archive, and the reason is its size,
  not neglect: furthest 200+ cell and its share of later tries: single-1 (26,7) 215 saves, 19 tries, 0.009%;
  single-2 (26,7) 539, 73, 0.023%; kill-2 (28,9) 12, 3, 0.001%; last-1 (29,9) 59, 28, 0.007%; last-1 Kraid's room
  1, 0; last-2 (28,9) 358, 101, 0.021%. Tries per healthy save at the front (0.1-0.5) match healthy saves elsewhere
  (0.3-0.8): choice is flat per save; starts under 30 energy take 41-78% of tries and 200+ starts 2-18%. (4)
  "Advanced one stretch each time" is generous: 2 of 2, then 1 of 4, then 1 of 2 (one save of 5,930 in the room,
  found at 148M of 166M and never tried); the steps are not one chain (the kill seeds came from e1-1's three-tank
  saves); "Kraid 96 -> 37" overstates (e1-1 already had 51 from 53-energy starts; last-2 ended at 72). (5) Energy
  into Kraid's room is lost wandering, not at the door: the crossing costs median 0 (p75 20); room entries last-1
  n = 1,038, median 21, 122 at 150+, 1 at 200+; last-2 n = 943, median 56, max 136; the best lineages looped back
  through (26,9)/(27,9) and (28,10)-(28,11) (301 -> 261 -> 241 -> 221); last-1's 200+ saves sit behind the start:
  (27,9) 5,223, (28,9) 425, (29,9) 59, room 1. (6) The third tank is hard, not overlooked: gen17 had 602,986 saves
  and 212,923 tries in (14,9), including 4,038 tries from 187 saves in the pickup column above y 96, with the same
  gear; e1-1 took it after 2,547 tries from that cell; e1-2 gave 5,874 tries there and missed.

- **Why the front is not followed: chains only follow NEW places, and the healthy lineage is almost never first
  (Dec 8, 20:58 MST unit clock; branch follow-front 044da8a; diagnosis on kill-2 and last-1; the fix is built behind a
  flag, not yet tested).** How a start is chosen (chain-v4 801a3d5): a worker with a chain always starts from it
  (go_explore.py:1457-1466); a chain starts only when a chainless worker's try finds a new map place, only its own
  tries refill it, records never count (chains.py:54-65, go_explore.py:1586), and "new" means the first save ever at
  that place: a healthier arrival is "better" (go_explore.py:206); the chain front is the last 8 new places,
  least-tried first, patience 200 misses, a place leaves after 3 deaths; chains are per worker and reset every
  chunk. Otherwise a pool pick (records / map, share = 0.05 floor + recent new places per try, about 50/50), then by
  merit (:281-296). Evidence from kill-2: a replay of the chains from the tries matches the recorded depth label on
  all 477,641 tries. Chains took 51% of tries; 4.7% of chain tries find a new map place. The 12 healthy saves at
  (28,9): 6 map saves, all "better" (their places were first reached by 96-136-energy saves at 19-30M frames), and 6
  records; none was ever chain ground; all were found by map-pool tries; computed pool weight 1 in 42,000-100,000
  each for the map saves (top 5-20% of merit) and 1 in 0.3-9 million for the records: about 2 expected tries, 3
  received. Healthy (200+) map saves from (26,8) to (28,9): 43 new places against 2,730 better; the better ones got
  0.3-0.9 tries each (9 chain tries in total), new-place saves 1.5-16 each, mostly chain tries. In last-1 the lineage
  that entered Kraid's room at 221 took each late step on its first or second try but waited 23M, 57M, 22M, 8M and
  23M frames for those tries (pool picks of "better" saves); its chain-followed early steps took about 0.03M frames
  each. Hypotheses: (1) chains follow only new places and the healthy lineage is rarely first: best supported; (2)
  flat pools dilute any handful: true, and it is why (1) hurts; (3) death traps or patience cut healthy chains: no;
  (4) the keep rule drops them: no (side note: junk byte 1574 on the hoard list stops healthy arrivals dominating);
  (5) worker-local chains miss finds: no. Not reconstructed: the A.sqlite corner case and gen17 directly. Proposed
  change, `--follow-kept` (temporary, off by default; refcheck unchanged): a running chain also takes as ground any
  place its own try kept a save at, once per place per chain; starting a chain is unchanged. Unlike Dec 4's "richer
  chain ground" there is no "more than ever here" bar that +5 drops re-trigger; offline it would fire on 12.3% of
  chain tries against 4.7% (2.6x, not 20x). Risks: longer-lived chains (locking) and an undirected walk (wandering);
  it adds nothing at the hard (26,7) corner. Test, pass mark fixed: continue kill-2 one 8.5-minute chunk, 20
  workers, 2 seeds per arm; pass = with the flag both seeds put a 200+ save in (29,9) or Kraid's room and without
  it neither does; guards: new map places at least 80% of the control and no chain over about 5,000 tries.

- **By-hand chain into the Kraid fight: no kill in 3 steps; 499 energy inside his room at the end (Dec 8, 21:11 MST
  unit clock; arrival-wall 4d6d464; chain-v4 801a3d5, flags off, 20 workers, one 8-minute chunk per step).** Each
  step a new small archive seeded from the Pareto front (energy, missiles, byte 1035) of the previous step's live
  saves in Kraid's room, starting from last-1. Step 1: 7 seeds (1-221 energy, 0-6 missiles), 160M frames, lowest
  Kraid HP 70 / 70 / 61 at 10M / 50M / end, best energy in the room 221. Step 2: 11 seeds (81-221, 0-12), 148M, 53
  throughout, 221. Step 3: 16 seeds (0-221, 0-16), 162M, 68 / 48 / 45, best energy in the room 499 with 4,963 saves
  at 200+ (reads as a fourth tank picked up there; the tank byte was not checked). Pass mark (a kill within 3 steps):
  FAIL. With Kraid below 50 HP the best live save holds 11 energy; tries saw him at 61, 53 and 45 but the live saves
  show 72, 63 and 45: damaged-Kraid saves are not kept alive. Each archive spends 97-99% of its tries outside the
  room (3%, 1%, 3% start in it; 5-10% of those die). The seed rule was flawed and run unchanged: byte 1035 is not
  always Kraid (it reads 4 or 16 with no Kraid on screen), and those saves took 2 of 7, 7 of 11 and 5 of 16 seed
  places, pushing real damaged-Kraid saves (HP 85-88 with 81-121 energy) off the front.

- **Code review (Dec 8, 21:19 MST unit clock; chain-v4 af8d105..801a3d5, and branch follow-front 044da8a unmerged;
  by reading only).** Earlier fixes hold; no bug found in the new `Discoveries` class or the win window. On branch
  follow-front (`--follow-kept` v1), sent back to its author before the test finishes: (1) chains likely never
  end: "kept" is any not-dominated visit (a shorter route, one junk hoarded byte higher, a save after a death's
  continue), each such place refills patience to 200, and a worker whose chain never ends never draws from the
  archive again: the Dec 4 lock, bounded per place (the first test run at 385 s has 73% of tries in the depth pool
  against kill-2's 51%, Kraid's lowest HP 95); (2) the chain does not actually follow the better save: it inherits
  the beaten save's try count and the chain's head is the least-tried live row at the place, so other lineages'
  saves there are picked first; (3) better places push new places off the front of 8 for good. On chain-v4, being
  fixed on `review-fixes-4`: a run row made with a parent and no settings (race arms, exports) silently ignores
  its explorer's own spelling flags (fail loudly instead; helpers write the arm's flags); `finish` can crash on a
  beaten row whose state a better win retired; with first peaks no longer baselines the first memory projection
  lands at cycle 3 to 6, so only a real overrun stops the run until then (to be checked against gen17's largest
  one-cycle jump); state.json's "tight" stores a reason string where a bool is meant.

- **`--follow-kept` tested on seed 1: v1 locks, v2 is safe but fails; chains follow weak lineages (Dec 8, 21:45 MST
  unit clock; branch follow-front, v1 044da8a, v2 ba03389; kill-2 continued one 8.5-minute chunk, 20 workers).**
  Pass mark (a 200+ energy save at the door (29,9) or in Kraid's room, both seeds): failed on seed 1 by every arm.
  Control: depth pool 57K of 317K tries (18%), best energy at the door 81, Kraid's room entered with 11, Kraid 92,
  272K places. v1: depth 294K of 396K (74%), door 31, Kraid 95, 282K places (the lock the code review predicted:
  any not-dominated visit refilled patience). v2 (a chain also tries from the better rows its own tries kept, once
  per place, beside its front, never refilling patience; a death always counts; saves after a continue are not
  followed): depth 127K of 412K (31%), door 23, room entered with 2, Kraid 84, 300K places. What v2's chains did
  (replay matches the depth label on all 412,239 tries): 20,194 followed rows got 59,004 tries (46% of depth tries),
  77% of them 1-2 tries; 14% of those tries advanced to another followable save, 1.4% found a new place, 85%
  missed, 15% died; 981 chains ended, 725 by death traps and 256 by patience, median length 15 tries. Followed
  heads were 76% under 30 energy and 2.3% at 200+ (460 rows, 2,340 tries, 11% advanced; at most 10 followed steps in
  a row). The 12 healthy front saves at (28,9) got 1 try under v2, 5 in the control and 2 under v1, all map-pool
  picks, never a chain head; their children went backwards (the control's 4 tries from row 645607 gave 305
  descendants at (27,8), (27,7), (26,9), (27,9), all 296-301 energy); new 200+ saves at (28,9): control 247, v2
  116, v1 15; none at the door or in the room in any arm. The known stretch from (28,9) to the room is about 50 kept
  steps and 73-105 on-lineage tries (from last-1). Reading: the diagnosis holds but is incomplete in two ways:
  pickup (chains start only on a new place, and weak saves find those, so v2 mostly follows weak better-saves) and
  direction ("advanced" counts any place the chain has not stood on, backwards included). Not built: a chainless
  try that keeps a better save also starting a chain, and chains not ending by death traps while they hold live
  followed rows; the author's own guess is that this still would not single out the healthy front, and that the
  missing piece is a signal for "the strongest save at the furthest point".

- **chain-v4 moved to f37b68c (Dec 8, 21:54 MST unit clock): fourth round of review fixes; `--follow-kept` v2 fails
  on seed 2 as well.** Each fix confirmed with a failing test first: go_explore refuses to start when its
  `--possessions` / `--doubling` differ from what the run's facts say, and the race, fork and export helpers
  write an arm's flags into its run row; `finish` takes a beaten row that still has a state; a cycle with no growth
  baseline stops the run when it peaks within 15% of the cap of the limit (gen17's largest one-cycle jump was
  12-14% of the cap), counted as a projected stop; `tight` in state.json is a bool. Full suite on the unit 247
  passed, 17 xfailed; refcheck unchanged. `--follow-kept` v2, seed 2: depth 162K of 425K tries (38%), best energy
  at the door 30, Kraid's room entered with 30, Kraid 76, 322K places: FAIL. With seed 1 that is 0 of 2; the branch
  follow-front stays unmerged, and no third version is built until "the strongest save at the furthest point" has a
  definition.

- **Three definitions of "furthest" checked offline: none picks the saves that mattered (Dec 8, 22:03 MST unit clock;
  scripts /tmp/front-work/ext.py, pick.py on the unit; read-only).** Picks among live map saves at known moments.
  (A) saves at the newest 100 / 1,000 first-reached places: kill-2 at 146M (296-energy saves at (28,9)): 99 / 1,261
  picks, 0 / 10 at 200+, none at the front; last-1 at 150M: none at 200+; single-1 at 12.5M and 20M: max 159, none
  at 200+; gen17 after the tank: max 199, no healthy two-tank leaver; gen17 at chunk 21 and the end: 133 of 135
  under 30, in Norfair. The newest places are nooks found by weak saves after a death or back in Brinstar. (B) the
  longest 100 / 1,000 routes: every pick at or below 35 energy in every archive (dawdlers). (C) the strongest saves
  (Pareto front of given spendables) in the newest 3 / 10 / 30 rooms: kill-2: 88 / 347 / 1,303 picks with 0 / 144
  (Brinstar) / 399 at 200+, none at (28,9); last-1: 0 / 0 / 1 of 1,031 (the 221 save); fight3: 0 / 5 / 224 of
  1,676, none in Kraid's room; single-1: all at or below 35; gen17: inside the acid room or at or below 30. The
  newest rooms were reached only by weak saves, so "strongest there" is 3-30 energy; the picks change completely
  between K = 3, 10 and 30. None can see Kraid's health (not a spendable). A fourth, tried unasked: (D) the 3 rooms
  whose best-ever energy was raised most recently, strongest live saves there: kill-2 5 picks, 4 at (27,8) with 296;
  last-1 3 picks including the 221 save in Kraid's room; single-1 at 12.5M 58 picks, 26 at (26,7) with 139; but
  single-1 at 20M 1,017 picks of 30-energy saves in Brinstar, fight3 nothing in the room, gen17 never the two-tank
  leavers; it degrades by K = 10 and is the per-room high that "record highs" used. Reading: "newest room" is the
  wrong half: the strong lineage's furthest point is an old room. The by-hand restarts that advanced today were
  chosen knowing where Kraid is; no rule tried here reproduces them from what the explorer records.

- **Josh's rule, one score from strength and distance, checked offline with "distance = how late the room was
  first reached": fails as a ranking, helps as a weight; the fault is the distance (Dec 8, 22:22 MST unit clock;
  /tmp/front-work/score.py on the unit; read-only).** Josh: "given some arbitrary save you can combine its strength
  and distance into a single number ... a strong save 2/3 of the way to the current frontier is better than a weak
  save at the frontier"; A, B and C were special cases at the extremes. Score = distance^a x strength^b, distance
  d1 = rank of the save's room by first reach (0 to 1), strength = energy as a share of the most ever held. Best
  rank of the saves that mattered (count in the top 100) for (a,b) = (1,1) / (1,2) / (2,2) / (0.5,4): kill-2 at
  146M (3 of 150K live map saves) 746 (0) / 235 (0) / 746 (0) / 35 (3); last-1 at 150M (183) 1 (5) / 1 (1) / 1 (5)
  / 2,538 (0); fight3 at 160M (739) 18,151 / 8,311 / 18,151 / 1,235, none in the top 100; single-1 at 12.5M (26)
  522 / 527 / 522 / 1,013; gen17 at 2,365M (42 of 645K) 736 / 922 / 736 / 14,951; gen17 at chunk 21 (500) 1,366 /
  1,888 / 1,366 / 17,904; gen17 at the end (437) 2,361 / 2,728 / 2,361 / 19,603. No weighting puts them in the top
  100 at every moment. Drawn in proportion to the score they would get 5-30x their flat share of tries (gen17
  0.05-1.4% against 0.007-0.06%; kill-2 0.02-0.07% against 0.002%), still under 1.5%. Adding missiles hurts; route
  length (d2) has almost no spread (0.6-0.9). What fills the top instead: in gen17, 245-299 energy saves inside the
  acid room beside the tank (reached late, so it scores as far); in kill-2, 240-264 energy saves that wandered back
  to Brinstar rooms that archive reached late; in last-1 and single-1, 10-30 energy saves in late-found side rooms.
  So "reached late" is not "far": side rooms, the tank room and rooms re-entered after a death all count as far.
  Next: distance as hops from the start in the run's own room graph (a death's continue is not an edge).

- **Strength x distance with "distance = hops from the start in the run's room graph": worse on gen17 (Dec 8, 22:30
  MST unit clock; /tmp/front-work/hop.py on the unit; read-only).** The graph (gen17, final): 294 of 295 rooms
  reachable, the most distant 25 hops, 1-25 rooms at each hop count. Hops: start 0; Kraid's area entrance 3; (22,7)
  3; (26,7) 4; the acid room with tank 2: 5; Kraid's room 7; (28,9) and the door 8; tank 1 in Brinstar 18; the
  newest Norfair rooms 20-24. A continue (the lineage's first respawn, or a try that died with non-neighbour rooms)
  is not an edge: 191,499 of 5.71M room-changing pairs dropped; 585,397 non-neighbour pairs stayed in (guess: some
  are undetected continues, which may be why Kraid's entrance sits only 3 hops out). Score = hops^a x energy^b, a,
  b in {0.5, 1, 2}; best rank of the saves that mattered and their share of tries if drawn by score against flat:
  gen17 at 2,365M 48,877, 0.001-0.023% vs 0.007%; chunk 21 53,325, 0.02-0.27% vs 0.06%; the end 56,899, 0.01-0.22%
  vs 0.05% (the top 100 is 191-energy saves beside tank 1 at the far end of Brinstar, and at b = 2 the acid room);
  kill-2 80 (1 in the top 100, 3 of 3 in the top 1,000), 0.007-0.028% vs 0.002%; last-1 rank 1 at one weighting;
  fight3 55 (45 in the top 100, 319 of 739 in the top 1,000), 2.7-12.5% vs 0.46%; single-1 at 12.5M 1,133.
  Step-weighted edges: the same picture. It fixes "found late counts as far" and ranks sensibly inside one area,
  but one distance from the start pulls toward the deepest area (Brinstar's far end, Norfair) and away from Kraid's
  route, which is near the start. Next: closeness to the frontier (Josh's "2/3 of the way to the current
  frontier"), with the frontier as the newest rooms, the rooms still yielding, or the unresolved rooms.

- **Strength x closeness to the frontier: works for gen17 at one setting only; Josh: don't over-index on the
  wording, test the most intelligent heuristic (Dec 8, 22:32 MST unit clock; /tmp/front-work/front.py; read-only).**
  Closeness = 1 / (1 + hops to the nearest frontier room), score = closeness x energy; best rank of the saves that
  mattered (in the top 100 / 1,000). Frontier = the newest 30 rooms: gen17 at 2,365M 1,004 (0/0), chunk 21 63
  (38/417), the end 1 (92/394), kill-2 80 (1/3), last-1 1 (5/5), fight3 2,486, single-1 756 (0/26); their share of
  tries by score about 10x flat in gen17 (0.80% and 0.58%). The newest 3 or 10 rooms point at Norfair (gen17's end:
  rank 79,475 and 533). Rooms still finding new places: 426 to 2,436 in gen17. Unresolved rooms: 2,596-2,786 in
  gen17 but rank 1 in fight3 and single-1. "Share of the way from the start to the frontier" is worse almost
  everywhere (gen17's end 4,584). The acid/tank room at 279 energy tops nearly every losing cell. So the result
  hinges on K, no frontier definition wins at every moment, and the tank room keeps winning whenever the frontier is
  a few hops further off. Next heuristic, being checked offline before any build: strength-aware novelty ("has
  anyone this strong ever tried from here?"): a save's pick weight falls with the number of tries already started
  from its room by saves at least as strong; it counts tries, not saves, and changes only who is picked.

- **Strength-aware novelty, offline: helps 3-25x, misses the 20x bar set for building it (Dec 8, 22:37 MST unit
  clock; /tmp/front-work/sn.py; read-only).** Term = 1 / sqrt(1 + tries already started from the save's room by
  saves at least as strong), multiplied into today's merit (map pool). Share of picks for the saves that mattered
  as a multiple of today's (best rank): gen17 at 2,365M 25x (5), chunk 21 3.7x (237), the end 3.0x (1,558); kill-2
  6x (586); last-1 3.1x (13); fight3 0.7x; single-1 at 12.5M / 20M 12.5x / 3.1x. Counting only strictly stronger
  starts: gen17 14x / 17x / 17x, kill-2 12x, last-1 1.2x, single-1 2.1x / 1.6x. Per place: 1.1-1.8x (does
  nothing). With missiles in the strength: weaker late in gen17 (2.1x). Absolute shares stay small (0.04-0.08% in
  kill-2, 0.14-1.6% in gen17); at most 6 of those saves reach the top 100. The top 100 is not junk and not the tank
  room: 30-200 energy saves in rooms with almost no tries at their strength. It fades as a room gathers strong
  tries: by chunk 21 the rooms at (22,7)-(27,7) had 388-564 tries from saves as strong; in fight3 Kraid's room had
  600-6,400, so the fighters lose share. Not built. Josh asked that the best heuristic be found rather than this
  one assumed: a bake-off is running of today's merit, this term, the term weighted by how deadly the room is to
  weaker saves, a bandit over (room, strength level) slots, and a fitted model on the explorer's own signals as a
  ceiling, judged on these moments and on ordinary finds per try.

- **Bake-off of five pick scorers, offline: no scorer wins both tests; a model fitted to "finds a new place" is
  best at ordinary finds and worst for the saves that mattered (Dec 8, 22:39 MST unit clock; /tmp/front-work/bake.py,
  model.py; read-only).** Scores multiply today's merit. Share of picks for the saves that mattered as a multiple
  of today's, at gen17 2,365M / chunk 21 / end, then kill-2 / last-1 / fight3 / single-1 at 12.5M, 20M; then the
  lift in new map places per try among the top 1% / 10% of held-out tries by score (gen17; small archives). S1
  strength-aware novelty (starts at least as strong, 20-energy levels): 34x / 5.0x / 4.1x; 7x / 3.8x / 0.8x /
  14.7x, 3.6x; lift 2.6 / 1.2; 1.3-5.9 / 0.9-2.2. S1 with strictly stronger starts: 6.2x / 7.5x / 7.2x; 8.6x /
  0.7x / 0.7x / 1.7x, 1.2x; 2.0 / 1.5. S2 (S1 x the room's death rate for weaker starts): 9.3x / 2.5x / 2.0x;
  0.0x / 3.3x / 0.2x / 4.3x, 1.1x; 3.4 / 1.5 (weak tries do not die in kill-2's room). S3 (a bandit over (room,
  strength level) slots): 9.1x / 0.3x / 0.3x; 0.3x / 0.6x / 0.6x / 10.4x, 1.2x; 4.7 / 2.2. S4 (logistic
  regression on the explorer's own signals, predicting a new map place): 0.6x / 0.3x / 0.5x; 0.2x / 0.4x / 0.5x /
  0.7x, 0.4x; lift 13.8 / 5.8, AUC 0.81, and it transfers between gen17 and the small archives (AUC 0.77-0.87).
  S4's weights: fewer tries from the save so far (-1.6), a newer place (-1.3), an older save (+0.9), new when kept
  (+0.5), more kept children (+0.4); energy about zero or slightly negative. Its top picks are 2-14 energy saves in
  the newest places. Off-policy limit: only 0.06% of gen17's held-out tries start with 200+ energy (0.6-14% in the
  small archives). Reading: "will this try find a new place" is answered by freshness, which today's merit already
  uses; under that target carrying strength forward has no value at all, so the fitted model is not a ceiling for
  the wall, and the wall is a question of what counts as progress, not only of who is picked. S1 is the best simple
  rule for the saves that mattered and does not starve ordinary finds; it is being built behind a flag for a live
  test (kill-2 continued, off / at-least-as-strong / strictly-stronger, 2 seeds each).

- **Audit (Dec 8, 22:52 MST unit clock): a false "game is beaten" stop; S1 is mostly "favour energy"; the
  project is not converging on the kill through pick weights.** (1) Two go_explore continuations of kill-2 stopped
  with "stopping: the game is beaten" after 371 s (the follow-kept control, off-1, 106M frames) and 452 s (v1, on-1,
  135M); both archives hold a ('beaten',) save at x 1280, y 961 with parent place ('scroll', 5, 4, ...), with Kraid
  alive and no boss dead. So the follow-kept entry compared arms of unequal length (317K vs 412K tries), the last
  code review's "no way found to read a non-win as a win" is wrong, and a full run would have stopped and called the
  game won. Acting: probe and fix on branch `false-win` (failing test first). (2) S1 (strength-aware novelty) is
  mostly "favour energy": every "save that mattered" label has an energy floor; the multiple for the labelled saves
  against equally strong saves elsewhere is 34x vs 2.9x at gen17 2,365M (42 saves), 5.0x vs 2.4x at chunk 21, 4.1x
  vs 2.5x at the end, 7.0x vs 6.0x in kill-2 (3 saves), 3.8x vs 1.7x in last-1; plain merit x energy^2 matches or
  beats it at 4 of 8 moments (6.2x, 7.5x, 7.0x, 6.1x, 3.2x, fight3 12.2x). (3) "Does not hurt ordinary
  exploration" is not supported: the lift of 1.2 comes with AUC 0.504; matched by room and time, strong starts find
  new places at 0.33x the weak rate in gen17 (698 of 755 strata), 0.50x in kill-2, 0.38x in last-1, 0.84x in
  fight3; S1 would move the under-30-energy share of picks from 68% to 46% in gen17 (expect 10-15% fewer new
  places). (4) "Strength is worth nothing for new places" is half right: per try it is worth less than nothing, but
  on a longer horizon the sign flips in 3 of 4 small archives (new map cells among descendants 1.7x in kill-2, 7.5x
  in last-1, 3.6x in fight3, 0.1x in single-1; 10-18 strata each), and strong starts die 0% of the time against
  27-50%; the model's longer-horizon targets printed nothing (too few hits), which the entry did not say. (5) Test A
  is underpowered: about 7 tries for the labelled saves against 30 with the term in one chunk; if the true chance
  per seed is 50%, the pass mark is met about 20% of the time; chain tries were 18% in the continued control, not
  half; the false-beaten stop can skew its arms. Acting: Test A stopped after its first run. (6) Established: picks
  are flat per save and the front is tiny (strong); chains never follow healthy arrivals (strong), and fixing that
  failed 0 of 2; by-hand restarts advance about half the time (medium); 499 energy in Kraid's room still stalls at
  45 HP with damaged-Kraid saves not kept and 97-99% of tries outside the room (weak to medium). Conjecture: that
  picking sooner is enough. The best evidence all week is Dec 7: 4 of 8 kills against 0 of 8 when the counter was
  Kraid's HP, so "what counts as progress" is the better lever. Acting next: from fight3's saves in Kraid's room,
  plain against Kraid's HP hand-pinned as progress (a diagnostic), 4 seeds, pass = 2+ kills against 0. (7) Stale:
  S1 "misses the 20x bar set for building it" and was built two minutes later; the chain diagnosis is descriptive,
  not shown to be the cause.

- **The false win, reproduced and fixed on branch false-win 0ca8d4a (Dec 8, 23:09 MST unit clock); not yet merged.**
  Both saved goal states replay as "beaten" under the old rule in 0.13 s. The game is in normal play with no Samus
  in the picture: a crawler keeps walking round a pillar and 22-48 bytes change every 8 steps, the directions do
  nothing for good (1-3 bytes apart over 3,000 steps), and START still pauses and unpauses. How Samus got there is
  not known (a softlock). The gate ("skip rooms where a wait was seen to end") did not help because this wait never
  ends and the rule only asked whether two direction inputs differ. Fix, general: each START press in the check is
  compared with pressing nothing from the same state; a game that takes START is still being played. The false-win
  states now return False within 96 frames; the two real ending states still pass (the window is about 100 steps
  shorter; the check costs 12,032 frames instead of 8,032). Tests: a made-up game that takes only START fails on the
  old rule; two state tests skip when the state files are absent. Agent's suite 249 passed, refcheck unchanged. A
  false ('beaten',) row can sit in any facts written by old code (the two test archives hold one each; the main
  facts file holds none); not built: re-checking a beaten row's state through the current rule before believing it.
  One run of strength-aware novelty (ge, seed 1) for the record: best energy at the door 89 (control 81), in
  Kraid's room 84 (11), Kraid 65 (92): below the 200+ pass mark; the test was stopped as underpowered.

- **chain-v4 moved to 0ca8d4a (Dec 8, 23:19 MST unit clock): the false-win fix.** The "beaten" check now compares
  each START press with pressing nothing from the same state, so a game that still takes START (a softlock with no
  Samus on screen was read as a win twice today) is not beaten; both real ending states still pass. Suite on the
  thinkpad 248 passed, 17 xfailed, 2 skipped (the two false-win state tests: the saved states exist only on the
  unit, where the fix's author ran them); refcheck unchanged. Still to do: re-check a ('beaten',) row's state through
  the current rule before believing it (old facts can hold a false one).

- **Kraid's HP counted as progress kills him in 4 of 4 seeds; plain kills in 0 of 4 (Dec 9, 00:05 MST unit clock;
  a diagnostic with his HP pinned by hand; scratch branch kraid-hp-diagnostic 02ae418 on chain-v4 f37b68c, local on
  the unit; scripts on arrival-wall 35fe808).** Pass mark fixed beforehand (2+ kills in 4 with it, 0 without): PASS.
  Arm H: inside Kraid's room a save's place also carries his real hit points, so a save with him more hurt is a new
  place (chains follow it, it is kept, the room gets attention). The reading is Metroid knowledge
  (`metroid.kraid_hp`: only in map cell (2,29,8), an enemy slot whose type byte is $0C or $0D and whose y is
  above 140, then that slot's HP byte), spliced into explorers.py behind `--kraid-hp-places` where Dec 7 spliced
  its counters. Seeds for both arms: 34 saves from fight3 on the Pareto front of (energy, missiles, lower real Kraid
  HP); the richest hold 499, 463 and 443 energy with him at 93, 87, 86; the most hurt are HP 45 and 48 holding 0 and
  11 energy. 20 workers, 8 minutes, 148-164M frames per run. Seed 1: plain lowest HP 45 / 41 / 28 at 10M / 50M /
  end, no kill, 2% of tries started in the room, best energy with his HP below 50: 261, 471 map places in the room;
  H: 10 / 0 / 0, kill at 21.8M frames, 50% of tries in the room (16% died), best energy with HP below 50 / 20: 322 /
  282, 33,067 places in the room. Seed 2: plain 45 / 45 / 27, no kill; H kill at 11.4M (303 / 279). Seed 3: plain
  44 / 44 / 44; H kill at 47.5M (403 / 203). Seed 4: plain 45 / 45 / 45; H kill at 5.4M (383 / 383). The killing
  lineages grew from the 403, 499 and 463 energy seeds, all with 0 missiles, in 552-927 steps; replay of seed 2's
  kill ends with the statue byte set and 19 energy left. Cost: about 100 times the places in the room and about half
  of all tries spent there. Reading: with energy in the room, what counts as progress is the lever in the fight;
  the saves came from by-hand restarts and the counter was pinned by hand, so this is not a result of the generic
  explorer. The general version is the Dec 7 pushable work (finding the counter without being told; its open
  problem was choosing Kraid's HP over junk counters).

- **Queued with Josh's agreement (Dec 9, 00:14 MST unit clock): alternate "get stronger" and "push".** Josh: like
  additive and multiplicative buffs, where the best play alternates by some ratio. Agreed form: switch on stalls,
  not on a fixed ratio: push while it pays (the lowest counter value reached, or the supplies held at that value,
  still improving); when pushing stalls, favour lineages that are gaining capacity or supplies; come back and push
  from the strongest save once it is clearly stronger than the one that stalled. Natural home: two more pools with
  learned shares. Open problems: a common yardstick between pools (stall detection judges each mode against its own
  recent progress), and what "prioritise strength" means when the third tank was found by a near-dead lineage
  wandering, not by strong saves. Runs after the generic pushable counter (branch pushable-v3) has its result; test
  bed: gen17's two-tank saves, where pushing alone stalls.

- **Audit (Dec 9, 00:47 MST unit clock): the 4 of 4 is real and fair; the kills are dead ends so far.** (1) Real:
  all four saved kill states read statue byte 1, Kraid HP 0, missiles 75; "killed" is the statue byte in both arms.
  Fair: the same 34 seeds, the same code plus 6 lines, 20 workers, 8 minutes, 148-156M against 152-164M frames; no
  ('beaten',) row in any of the eight archives. Not said in the entry: every killer holds 4 tanks and ends with 23,
  19, 2 and 1 energy, having spent 380-480; each kill save has only 1-9 descendants, none outside the room, with
  100M+ frames left; the "4 seeds" are 4 random seeds over one seed set (two kills grew from the same save). So the
  entry should read "from 4-tank hand saves, ending near death". To do: one 8-minute race from the four kill states
  (do they leave alive?). (2) The hand part is the room, not the Kraid filter: raw byte 1035 equals the real reading
  in 3,153 of 3,264 room saves of P1 (16 in 109, 4 in 2), so the raw byte gated to that cell would very likely have
  worked. (3) Cost: HP is used raw (up to 97 values times position); the room took 44-50% of tries; outside it,
  places 117-130K against 150-208K and map cells 78-88 against 96-109. (4) What it does not show: no unattended run
  has brought more than 2 tanks to Kraid; this fixes the fight, not the arrival. (5) The false-win fix: a hard
  freeze still counts as beaten (nothing differs, so the check returns True, and the new test asserts that); a game
  that takes START during its credits could never be beaten (Metroid's margin is thinner by ~100 steps, unmeasured);
  a ('beaten',) row written by old code is still trusted (run.py:525). To do: re-check on load and a guard that the
  picture is still or ended. (6) Alternation: against it, the Dec 7 give-up branch made the fight worse in 7 of 8
  pairs and "stronger" happened once in 16 runs; strong starts find new places at 0.33x; the third tank came from a
  near-dead lineage; likely failure: "get stronger" has no slope, so both modes look stalled and the switch flaps.
  Cheapest test before building (offline, minutes): on e1-1's facts, rank the saves of the lineage that took the
  third tank under the proposed strength rule; pass = in the top 10% of picks; below the median = do not build.

- **Code review (Dec 9, 01:16 MST unit clock; chain-v4 801a3d5..0ca8d4a; by reading only).** The earlier fixes
  hold. Being fixed on branch `review-fixes-5`, failing test first: (1) the memory guard can loop without ever
  saying "stuck": a fresh start has no baseline, so a big rebuild peaking at 75-90% of the cap stops as "would go
  over", restarts tight, peaks the same and stops again, forever (`memory_stop_status` needs a real overrun to say
  stuck). The guard has now been patched in four rounds; it is being replaced by plain thresholds on the measured
  peak as shares of the cap (tight above one, back below a lower one, stop above a higher one, stuck = a memory stop
  with no completed main chunk since the last), with no projections, baselines or first-cycle cases. (2) The
  "beaten" check: a hard freeze still counts as beaten; new rule: no button changes anything for the whole wait
  (START included) AND the game keeps moving (memory differs by more than `frozen_diff` bytes and the picture
  changed). (3) One code path for "this run is beaten": the ('beaten',) rows that still have a state and pass the
  current check when replayed, used by the boundary check and by `finish`, so an old false row is no longer
  trusted. (4) The spelling flags are asked three ways (`SPELLING`, `started_flags`, `spelling_started`): one
  function in facts.py; an old run row with {"possessions": true} and no "flags" reads as plain today; one notion of
  which facts file. (5) The arrival-wall check scripts will be refused after a merge until they write an arm's
  flags (loud, as intended).

- **chain-v4 moved to cf95702 (Dec 9, 02:03 MST unit clock): fifth round; the memory guard replaced by plain
  thresholds.** run.py +48 / -120 for the guard. At each boundary the peak measured in the last cycle is compared
  with shares of the scope's cap: above 0.64 the run turns tight (chain step after its chunk), tight ends after 4
  peaks in a row under 0.32, above 0.78 it stops cleanly (exit 4, restarted; 0.78 plus gen17's largest one-cycle
  jump of 0.14 lands on the kernel's MemoryHigh at 0.92), and a memory stop at the first main chunk after the last
  stop is stuck (exit 5, not restarted). Projections, per-kind baselines, the unprojected share and the tight cap
  are gone. "Beaten": no button changes anything for the whole wait (START included) and, left alone, the game
  ends the wait with memory more than `frozen_diff` bytes from its start and a changed picture; both ending
  states pass, both false-win states and a made-up hung game fail. `run.confirmed_wins` is the one place that
  says a run is beaten (rows that still have a state and pass the current check), used at start, at boundaries and
  by `finish`. `facts.spelling` is the one reader of the spelling flags (an old row with {"possessions": true}
  reads as on); `go_explore_command` passes the facts file run.py read; `facts.new_arm` creates a race arm's
  row with its flags. Suite on the thinkpad: 244 passed, 17 xfailed, 2 skipped after one test fix of mine (the
  ending test assumed cache/ending.state, which only the unit has); refcheck unchanged; crash test 3 of 3 on the
  unit. Unverified: `confirmed_wins` inside a live run.py; one chain test failed once on the busy unit with the
  error not captured and has passed since.

- **Generic pushable counter on the Kraid test bed: PASS, 4 kills in 4, his HP found untold (Dec 9, 02:10 MST unit
  clock; branch pushable-v3 ca09af5 off chain-v4 0ca8d4a; temporary `--pushable`; not merged).** Pass mark fixed
  beforehand: 2+ kills in 4, the counter used in his room is his HP, junk counter places under 20%. Offline first
  (103 test-bed saves + the 267 gen17 rooms probed Dec 8): the Dec 7 probe with depth >= 20 accepts Kraid's HP (byte
  1035) from 15 of 34 saves on his screen plus junk (bytes 739, 655, 1021 there, 254-HP enemies, 36 pairs in 26
  gen17 rooms); with no depth filter 135 room-byte pairs over 290 rooms; adding the depth-outlier rule leaves 18
  (Kraid's two screens, two 8-HP pairs, 14 in gen17 of which four are 254-HP rooms). Mechanism: (1) each try
  reports, per stay in a room, which bytes changed and which only fell; (2) a byte is a room's counter after 3 stays
  where it fell twice without rising and if it only fell in 90% of the stays that changed it; (3) it is unusual when
  the byte is a counter in 3+ rooms and fewer than 3 rooms show its depth class (bit length of highest start //
  smallest fall); (4) only unusual bytes get the paired probe (random play against no buttons); a confirmed byte is
  adopted unless 3 rooms hold confirmed bytes of that class; hoarded and item bytes are never counters; (5) that
  room's places then carry value // smallest fall (at most 256 levels), literal in the place text. Numbers 3, 0.9,
  3 and the probe's min seeds 3, sticky 0.9 live in pushable.py; scene_load 400, probe_seeds 20, probe_steps 150,
  probe_saves 2 in metroid.py. Test bed (the 34 fight3 seeds, 20 workers, 8 minutes, 137-142M frames): kills at
  18.5M, 13.2M, 49.6M, 33.9M frames; his HP adopted at 2.4-5.1M; 32-43% of tries in the room; 22-33K places there;
  junk 3.3%, 3.3%, 2.7%, 10.3% (4-7 other counters per run, mostly ordinary enemy HP next door, most dropped within
  1-30M frames; seed 4's 10% was a 254-HP room held from 5M to 31M); probes 2.9-3.3% of frames. Plain rerun: 0 of 2
  (lowest HP 39, 40). From power-on, 8 minutes, flag on against off: screens 15 vs 17 and 18 vs 17, places 16,722
  vs 18,138 and 18,100 vs 18,587, probe cost 0.04% and 0.64%, no counter adopted. Caveats: the first version (32%
  junk, 13% probe cost, kill at 97.5M) was changed after seeing seed 1, so the final rule is tuned on this bed;
  evidence and counters start empty every chunk (not in the facts), so chunked full runs are untested; a boss whose
  HP byte is a counter in fewer than 3 rooms can never fire; Ridley (140 HP) would share the 254 class; seed 2
  dropped Kraid's counter at 74M, after the kill, cause not checked; the seeds are mid-fight saves, not a door
  arrival. Refcheck unchanged with the flag off; suite 275 passed at 5dbaa8c with one failure of test_stop caused by
  uncommitted files in the tree.

- **After the kill the explorer walks out alive; a "prefer stronger saves" rule would not have favoured the
  lineage that found the third tank (Dec 9, 02:56 MST unit clock; two small checks; thinkpad checkout
  ~/code/explorer-kraidpost at f37b68c with checks/arrival copied in; files /tmp/kp/ there).** Check 1. The four
  kill rows (H1 87004, H2 43181, H3 163824, H4 25764) hold 23, 19, 2, 1 energy and 75 missiles with the statue byte
  set, and 2, 8, 1, 0 descendants; but richer post-kill saves exist in the room: H1 1,225 (best energy 183), H2
  2,364 (199), H3 878 (47), H4 1,363 (323, 73 missiles). (The agent's tank column reads 0 for the kill rows and 1-3
  for the others, against the audit's "4 tanks"; that reading is not trusted.) Plain go_explore from 67 of H4's
  post-kill saves, 16 workers, 8 minutes, 2 seeds (63M and 59M frames; 22 seed rows had their place spelling
  rewritten by hand so the run would start): lineages that walk cell to cell from a seed hold 323 energy at (29,9)
  and (29,10) in both seeds and 309 / 323 at (29,11), and reach new cells (29,12), (30,12), (28,12) at 45-65 in
  seed 1 and (29,12) at 233 in seed 2; 0.9-1.8% of tries started in the room died; no new tank or gear bit;
  missiles 79 -> 81. So the kill is not a dead end. Check 2 (the auditor's test before building a
  strength-priority mode; pass = the tank-finding lineage in the top 10% of picks): on e1-1 the lineage that took
  the third tank at Brinstar (14,9) (13 saves from its respawn at 20.2M to the pickup at 64.0M frames, holding 30,
  22 or 6 energy) has median percentile 12.9% under today's merit, 24.7% under merit x energy^2 and 17.6% under
  merit x energy share; the one save in the last 5M frames: 1.1%, 18.4%, 6.9%. FAIL: today's merit already ranks
  it about as high as either strength rule, and energy^2 ranks it lower. "Get stronger" cannot mean "pick stronger
  saves": the tank was found by a weak lineage doing ordinary exploration.

- **Agreed with Josh (Dec 9, 03:42 MST unit clock): the alternation design, and two long runs for the night.**
  Alternation: "get stronger" is ordinary exploration (a strength-seeking pick rule failed its check); the new parts
  are give-up and come-back. Pushing has stalled in a room when its best counter value has not improved for as many
  tries as its last improvement took, times a small factor (relative to the room's own pace); a given-up room gets
  no attention; a new item set (any pickup) brings it back (recontextualization applied to the rooms that matter).
  To build after the pushable counter survives chunk boundaries. Long runs Josh approved: (A) a full run from
  power-on (gen18) on the unit with chain-v4 plus the item-set log rule and the pushable mechanism once its chunk
  persistence passes a smoke test, else with the log rule only; (B) "what is after Kraid" on the thinkpad, a
  multi-hour plain run from the post-kill saves (3 tanks, 75 missiles).

- **Pushable counter, held-out tests with the rule frozen: fails at Kraid's door, no help elsewhere, some harm;
  counters now survive chunks (Dec 9, 05:18 MST unit clock; branch pushable-v4 f1b9af5 on chain-v4 cf95702; not
  merged).** Every arm started from a one-save run carrying a full run's tally (from a bare state energy was
  adopted as a counter within 4M frames). 20 workers; flag on / off. (a) Kraid from the Dec 7 door-arrival save, 4
  seeds, 8 minutes; marks: his HP adopted in 3+ of 4 with junk under 20%, and a lower final HP than flag-off in 3+
  of 4: FAIL both. His HP was adopted in 1 of 4 (seed 3, at 48M frames); junk 25, 11, 13, 21%; probe cost
  0.5-1.2%; final HP on / off 37 / 39, 38 / 14, 0 / 0, 0 / 14; kills 2 against 1 (seed 4's kill came at 18.9M,
  before any counter). (b) Ridley, just inside his room with 45 energy and no missiles, 2 seeds: his HP (the same
  byte 1035) confirmed at 2.5M but adopted at 79M in seed 1 (unexplained), adopted at 6.3M in seed 2; junk 63, 45%;
  kills at 2.7M, 6.7M with the flag and 8.3M, 2.1M without (the plain explorer kills Ridley from there); map cells
  after 28, 63 against 50, 102. (c) Red door (door room, 10 missiles), 4 minutes, 2 seeds: nothing adopted on the
  door's counter, 2-3 enemy counters after the door opened; Long Beam at 0.42M, 1.7M against 0.41M, 11.6M; probe
  cost 5.8%. (d) Mid-game no-harm (a gen17 save with bombs in Brinstar), 8 minutes, 2 seeds: 26 and 7 counters
  adopted, 2 held at the end, junk 2, 13%, probe cost 4.0, 4.6%, map cells 152, 169 against 214, 180. What the
  frozen rule got wrong: his HP only counts as unusual once the byte is a counter in 3 rooms, so two Kraid seeds
  never asked; the back-off is per room and a junk byte (1069) used 13-14 probes in his room first; other enemies'
  HP, the energy ones byte (262, not hoarded) and bombed blocks were adopted; a dead boss's counter and its
  neighbours keep most places, roughly halving exploration after Ridley. So the 4 of 4 on the test bed came from a
  rule tuned to mid-fight saves; it does not carry to a door arrival. Persistence, built and tested: evidence and
  probes as one blob per run, confirmed bytes as rows, the adopted list derived at each chunk start, a chain reading
  its parent's; a resume used to refuse archives holding counter places (every chain step and restart crashed):
  fixed; smoke (45 s chunks, chain beside, kill -9): a counter adopted in chunk 0 was in force in all 7 later
  chunks and 8 chain steps. Suite 272 passed, refcheck unchanged, crash test 3 of 3. Open: in the smoke the chain
  held energy as a counter where the run did not (hoard lists differ); a chain's evidence never reaches the run.
  Decision: gen18 runs without the pushable flag (item-set log rule only), as agreed for this case.

- **Audit (Dec 9, 06:51 MST unit clock; gen18 at chunk 6, the after-Kraid run at 535M frames).** (1) After Kraid,
  health does not leave an 8-cell pocket: saves with 150+ energy exist only in area 2 cells (28-30, 8-12), best 336;
  one cell on, (27,12), the best is 88; the rest of Kraid's area 125 or less; Brinstar (30 cells) at most 47.
  Healthy saves got 6,800 of 563K tries in leg 2 (1.2%) and died 3 times; weak starts took the rest and died 23%.
  The map stalled: 109 new cells by 132M frames, 7 more by 500M. "Starved" or "hard exit" cannot be told from this
  data (cheap test: one 8-minute race seeded only from the 276-energy saves at (28-30,12)). The earlier "walks out
  alive" means 3 cells. Ops: the 04:59 stop was false (the sampler over-counts), a leg was then lost to the scope's
  time limit, about 80 minutes in all. (2) gen18 is healthy and the new memory guard is not yet exercised: peaks 3.4
  -> 14.9 GB (0.09-0.40 of 36.9), about +1 GB per chunk, tight due near chunk 15 and stop near chunk 20; main
  process 3.2 GB (gen17: 12 GB at chunk 5); chunks take 11-13 minutes of wall time per 10 of search (gen17: 15-30);
  81-94M frames per chunk as in gen17; no assert or false stop; the stall flag fired at chunks 3 and 6 under the
  two-declines rule. Progress: rooms flat at 116-117 since chunk 2, Morph Ball only, discoveries falling 65K -> 43K;
  gen17 and gen16 both had bombs at chunk 6 and gen18 does not yet (it has used 656M main frames against 768M):
  worry if none by chunk 8. With --possessions item sets are 7 against gen17's 8-21 at the same chunks, with no
  visible effect on rooms. (3) Pushable at Kraid's door: the "counter in 3 rooms" gate matters most (seed 2 never
  probed his HP on his screen; junk byte 1069 there took 13-14 probes; byte 1099 one room before was adopted in 4 of
  4 seeds); a door arrival has too few rooms for any rule that counts other rooms. Suggested simpler rule, untested:
  adopt a confirmed pushable byte only if no single try has ever finished it, in a room where tries keep dying, and
  drop it once a try does (it should exclude ordinary enemy HP and bombed blocks and release dead bosses; 254-HP
  enemies remain); test offline on the held data first. Missing ceiling: the hand-pinned HP was never run from the
  door save (plain kills 1 of 4 there). (4) Alternation can be tested without detection: replay the give-up rule
  offline on the existing per-try HP series; known cost: one run reached HP 5 by 10M frames and killed at 99M, so a
  small factor gives up before that kill; it needs a counter that does not flap. (5) Stale: the "PASS" title of the
  test-bed entry should point to the held-out failure; "kills 2 against 1" at the door is noise.

- **Two offline checks before building: the simpler pushable rule and the agreed give-up rule both fail on
  recorded data (Dec 9, 07:43 MST unit clock; scripts unit:/tmp/offline-checks/).** (1) Rule R (adopt a confirmed
  pushable byte only if no single try has finished it and tries started in that room die above the run's average;
  drop it once finished), estimated from live saves (the logs keep no per-stay lowest value, so "finished" is a
  lower bound, and his HP was probed in only 1 of the 4 door seeds). Kraid door runs: R adopts his HP in at most 2
  of 4 (seed 3 at 48.0M as the frozen rule did, and drops it at the kill; seed 1 only late; seed 4 never passes the
  death-rate test, 0.062 against 0.103). On the test bed R rejects his HP in all 4 seeds, because strong saves
  there rarely die (0.05 against 0.13-0.17): the death-rate condition is wrong. Ridley: adopted at 2.5M in one
  seed (the frozen rule: 79.4M), rejected on death rate in the other. R rejects next-door byte 1099 in 3 of 4 door
  seeds (an enemy was finished first) but does not reject the energy ones byte 262 or bombed blocks (25 adoptions in
  one mid-game run); 254-HP enemies are adopted and dropped when killed 15-20M later; a dead boss is released at
  the kill when a save records it. (2) Give-up rule G (a room has stalled when its best counter value has not
  improved for as many tries started there as its last improvement took, times k), replayed on every run with a
  per-try Kraid HP series: for k = 1, 2, 4, 8 it loses 11 of 11 kills (give-up at room try 37-178, 0.01-0.1M
  frames; with a floor of 100 tries, give-up at 0.07-1.3M frames while the kills come at 5.4M-99M); the smallest k
  that keeps each kill is 59-7,742 (median ~700), or 39-488 with the floor; 12 of the 13 non-killing runs also
  improved after the give-up point. Improvements on Kraid come in bursts with long gaps, so "as long as the last
  improvement took" is far too impatient. Neither is built. The agreed alternation design needs a different stall
  test before it is worth building; "something new brings it back" was not modelled.

- **gen18 at chunk 24 is behind gen17 (206 rooms against 251, no Ice Beam); two checks say it is timing, not
  clearly the item-set rule [the 12:47 audit below: "timing" no longer holds, the lag is growing] (Dec 9, 11:08 MST unit clock; one run against one run).** (1) Frames per chunk: 80-86M in
  gen18 against 92-99M in gen17's chunks 9-18 and ~120M from chunk 21. Death share of tries is the same (0.19-0.23
  in both), all 22 workers are at ~84% CPU, and gen17's jump to 120M follows its "memory tight" switch (chain
  steps run after chunks, so the main run had the CPU to itself during a chunk); gen18 has not gone tight. The
  remaining ~12% early gap is unexplained. (2) Ice Beam: gen17's chain picked it up at Brinstar cell (9,19) at 842M
  chain frames, after bombs at 390M. gen18's chain got the Long Beam at 672M and bombs at 723M (330M later than
  gen17's) and has thousands of saves in the cells around (9,18), (9,20), (10,18) but none in (9,19) itself (gen17
  had 3,358 there against ~50,000 in each neighbour: the cell is hard to enter), with best energy 14-51 next to it.
  So gen18 is at the Ice Beam's door, later than gen17 was, and not yet in. Nothing here points at --possessions;
  nothing rules it out either. Left running.

- **Audit (Dec 9, 12:47 MST unit clock; gen18 at chunk 29, the after-Kraid run at 1.8B frames).** (1) gen18:
  "timing" no longer holds. At equal main frames (~2.73B) gen18 has 212 rooms and no Ice Beam; gen17 had 250 and
  the Ice Beam since 1.30B. The lag grows: chain frames from bombs to the door cell (9,20) were 116M in gen17 and
  1,067M in gen18; at the door gen17 got in after 336M chain frames and 1,605 tries started there, gen18 has spent
  994M and 3,445 tries without entering (9,19); its door saves are weaker (best energy 51 against 89; 17% die
  against 12%). Luck is still possible (roughly 12% if gen17's rate is typical) and it is confounded: the flag,
  the code version (015a602 against cf95702) and the seed all differ. --possessions: item sets 14-15 against
  20-25, places per room ~7% lower, no visible gain. The memory guard worked: peak 30.3 GB of 36.9, tight at chunk
  26, peaks 25.1-25.6 since, no stop; frames per chunk rose from 85M to 97-100M as predicted. (2) Suggested test
  for the flag: from one gen18 (9,20) state, 4 seeds with --possessions and 4 without, 8 minutes each, scored on
  entering (9,19); if both arms enter, the fault is picking (door saves get 0.11% of chain tries), not the flag.
  (3) Byte 4219 is KRAID_STATUE (metroid.py:16), as guessed: bit 7 first set at Brinstar (2,4) at 1,277.5M frames;
  value 128 first appears at the start cell 0.2M frames later (looks like death and restart). Risk: 128 has both
  low bits clear, so the "& 3" boss-dead checks (bench.py:17-48, near_starts.py:30) read those 43,506 saves as
  Kraid alive. (4) After Kraid the wall is still energy: cells Kraid's area 100, Brinstar 114, Norfair 52, none in
  area 3; best energy 336 / 126 / 50; tanks still 3; saves with 150+ exist only in Kraid's area and got 1,785 of
  334K tries in the last leg (0.5%, down from 1.2%) with 4 deaths, while weak starts die 13-21%. (5) The give-up
  replay was fair, and the data backs no counter-based give-up: "tries since the last improvement exceed c x
  max(5,000, room tries before it)" keeps 3 of 11 kills at c=1, 7 at c=2, 9 at c=4, 11 at c=8, and at c=8 never
  fires in a non-killing run. What predicts a kill is tries spent in his room: under 17K gave 0 of 9, over 30K gave
  11 of 16. The negative on rule R is weaker (lower-bound estimate; HP probed in 1 of 4 seeds), but "death rate is
  the wrong condition" is solid. (6) Still not run: the hand-pinned HP from the door save (4 seeds, 8 minutes); if
  it kills 1 of 4 or fewer, arrival strength is the problem and all three approaches aimed at the wrong thing.
  Acting on: the door ceiling test and the flag test, on the thinkpad once the after-Kraid run ends; the statue
  bit as a test.

- **Code review (Dec 9, 13:16 MST unit clock): chain-v4 moved to 5183145.** Scope: eb93adf (boss dead as one
  definition: `metroid.kraid_dead` / `ridley_dead` read a raised statue, bit 7, as dead too; after a death and
  restart the byte is 128 and the old "& 3" checks in ten grading scripts read 43,506 after-Kraid saves as Kraid
  alive), the state-packing thread test, and a glance at pushable-v4. Confirmed and fixed: (1) `states.unpack`
  queried one sqlite connection from several threads unguarded; a lookup came back empty or raised
  ("dictionary isn't in the database"). Only the viewer unpacks from several threads, so runs were not exposed,
  and a wrong row cannot corrupt silently (zstd rejects a mismatched dictionary). The lookup now takes the lock.
  (2) The thread test could not fail: a thread that raised just died. It now collects each thread's result; it
  fails on the old states.py and passes on the new. (3) `permanent_progress` was dead code: removed, with two
  stale comments. eb93adf itself is grading-only (confirmed by reading). Not proven: that bit 7 alone always means
  dead (it needs a typed password to set it with the boss alive; the repo has no disassembly) and that Kraid does
  not respawn at 128 (check when a machine is free: any of those saves in his room with a live HP slot). Suite on
  eb93adf: 248 passed. pushable-v4, for whenever it is revived (suspicions, not checked): counters are adopted on
  a wall-clock timer so same-seed runs differ by machine speed; a fork does not write the confirmed counters or
  evidence though its saves carry "pushed" place parts; the evidence is a pickled blob written with INSERT OR
  REPLACE (not append-only).

- **Two door tests, pass marks fixed beforehand (Dec 9, 14:29 MST unit clock; thinkpad, data /tmp/door-tests/; 12
  races of 7.7 minutes).** (1) The ceiling at Kraid's door is HIGH: with his HP pinned as progress (kraid-hp-
  diagnostic 02ae418, 16 workers) the held-out door seed (one save inside his room, 299 energy) kills in 4 of 4
  seeds at 14.5M, 4.4M, 3.3M and 9.3M frames, with 77-81% of tries started in his room. The plain arm from the same
  seed file (the unit's held-out races, 20 workers, about twice the frames) killed in 1 of 4 (at 99.4M; lowest HP
  39, 14, 0, 14) with 9-12% of tries in his room. So arrival strength is not what fails at the door: the failure is
  that nothing counts hurting him as progress, and the generic detector did not find his HP there. (2) Is
  --possessions what keeps gen18 out of the Ice Beam cell: INCONCLUSIVE. From gen18's best save at (9,20) (chain
  row 23558222: energy 51, bombs and Morph Ball, 0 missiles), 4 seeds with and 4 without, 8 workers, 26-28M frames
  each: no race entered (9,19) or got the Ice Beam, in either arm (map cells 93/67/79/62 with the flag, 62/44/65/64
  without). Each race tried from (9,20) about as often (1,600-3,700 tries) as gen18's chain has in total (3,445 of
  8,610,854 chain tries, 0.04%), and gen17 got in after 1,605. Possible confound in my pick, not checked: the save
  holds no missiles, and if that door needs them no seed could enter. No live (9,20) save in gen18 has both bombs
  and the Long Beam (gear is 17 in all 867).

- **The Ice Beam cell is behind a red door, and --possessions makes entering it much slower [overstated: the 8-seed test later the same day shows the gap is mostly noise] (Dec 9, 15:05 MST unit
  clock; thinkpad /tmp/door-tests/t1b/).** What entering (9,19) needs, from gen17's chain: the lineage spends 5
  missiles inside (9,20); not energy, gear or side (first entering lineage: 6 missiles, 0 after the door, gear 17,
  energy 113; 271 of the 311 entering saves came from (9,20)). gen17 had 685 saves with 5+ missiles at (9,20)
  before its first entry at 842M chain frames. gen18 had none from its arrival at 1,790M until 2,954M, so the first
  test's save (0 missiles) could not get in; at 3,072M it has 106 live 5+ saves at (9,20) and 120 at (9,21), the
  best (row 27381239: energy 23, exactly 5 missiles) with 0 tries started from it, and still no save in (9,19) at
  3,168M. Rerun of the flag test from that save, same settings (8 workers, 7.7 minutes, 26-28M frames), first entry
  into (9,19) with the flag / without: seed 1 20.3M / 0.59M; seed 2 22.7M / 0.12M; seed 3 2.1M / 0.12M; seed 4
  never / 1.22M. The Ice Beam was picked up in every race that entered. By the mark fixed beforehand (both arms
  enter in 3+ of 4) the flag "is not the blocker"; but entry came 17x to 190x later with the flag in the three
  seeds where it entered at all, and never in the fourth. The mark was too coarse: the flag slows this red door in
  4 of 4 seeds. Not shown: why (mechanism unknown), and whether the flag also caused gen18's 1,160M-frame drought
  of missile-holding saves at the door (flag, code and seed all differ from gen17).

- **gen18 stopped, gen19 started (Dec 9, 15:36 MST unit clock; Josh's call).** gen18 (cf95702 with --possessions)
  ended at chunk 34: 253 rooms, Morph Ball, bombs, Long Beam, no Ice Beam, no boss; facts kept at
  runs/explorer-gen18.sqlite. tools/stop took the whole run down cleanly (supervisor, run.py, both explorers, the
  chain step): its first successful real use. gen19: from power-on on chain-v4 5183145 without --possessions,
  gen18's settings otherwise.

- **Why --possessions slows the red door: partly explained (Dec 9, 15:51 MST unit clock; thinkpad
  /tmp/door-tests/why/).** Proven, about a quarter of the delay: the pickup log (4230, 4243, 4244) is the only
  thing that records "this red door is open". With the flag the log is out of the place (hoard.py:271,
  go_explore.py:1251, explorers.py:226), so a save with the door open is filed as "better", not "new"
  (go_explore.py:222), and chains follow only "new" (go_explore.py:1595-1597). With the flag the first kept
  open-door save waited 20,501 / 15,163 tries (6.6M / 4.5M frames) and then entered on its 3rd / 1st try; without
  it the opening try filed 3-36 new places and entry followed 0-230K frames later in three seeds, 0.94M in the
  fourth. Unexplained, the bigger part: time to the first door opening (with: 7.1M, 15.9M, 2.1M, never; without:
  0.12-0.36M); random tries from armed door-side saves open it ~0.5% of the time and such tries dry up after ~1M
  frames in both arms; 4 of 4 against 0 of 4 is unlikely to be chance (p~0.014) but no flag mechanism was found [the later 8-seed test: the no-flag arm also missed twice; this gap is mostly noise].
  Ruled out: picking (armed (9,20) saves got more tries with the flag by 0.6M), keeping (open saves are kept; the
  missile hold did nothing in either arm, the seed's floor row is 0), the seed (identical rows). Four 3-minute
  races seeded from an armed save right at the door: with entered at 0.01M / 0.01M, without at 0.19M / 0.12M, so
  the flag is no handicap at the door itself. This does not explain gen18's missile drought at the door (the
  with-arms kept 130-690 live armed saves in (9,20) throughout): cause unknown.

- **Two fixes for --possessions at the red door, 8 seeds x 4 arms: "log growth is new" passes its mark, but the
  8-seed data mostly shows the door itself is the slow part, in every arm (Dec 9, 17:19 MST unit clock; thinkpad
  ~/code/explorer-possfix branch possessions-log: c4b90a8 V2, 68f2930 V1, on 5183145; data
  /tmp/door-tests/possfix/).** Same seed save (5 missiles at (9,20)), 4 minutes of search (~14-15M frames), all
  arms on 68f2930. Entered (9,19) / median first door opening / median entry / Ice Beam / median item sets:
  without the flag 6 of 8 / 1.15M / 3.77M / 5 / 6; --possessions 5 of 8 / 8.19M / 10.22M / 5 / 2; V1 --lognew (a
  save whose log is longer than its try's start save's counts as new) 7 of 8 / 5.99M / 6.00M / 7 / 2; V2 --logcount
  (the number of log entries in the place) 4 of 8 / never / never / 4 / 3. Entry frames by seed (M): without
  0.52, 0.75, 6.35, 0.13, 12.37, -, -, 1.20; possessions -, 0.10, -, 6.22, 14.22, 0.02, 0.30, -; V1 6.29, 0.03,
  7.54, 0.28, 9.18, 1.93, -, 5.71; V2 0.54, 0.36, -, -, -, -, 0.25, 2.34. Against the mark fixed beforehand (7 of
  8, median within 3x of without, no more item sets): V1 passes, V2 fails. But: almost all the delay in every arm
  is the time to the first door opening (entry follows within ~0.02M), and before that opening V1 and V2 behave
  exactly like plain --possessions, so V1's pass is mostly opening-time luck. The earlier 4-seed gap (17-190x) is
  only partly reproduced: the flag is slower by medians, but the no-flag arm also missed twice and took 6.35M and
  12.37M in two more. So my "the flag slows this door in 4 of 4 seeds" was overstated; what the 8 seeds support is
  "opening a red door from the cell next to it is slow and chancy for the explorer, with or without the flag, and
  the flag may make it somewhat worse". Also seen: the opening is itself read as a change outside a pickup, so the
  log bytes leave the item list right then (which is why V2's new place does not last). V1 is 22 lines added, 6
  removed, stores nothing and rebuilds exactly; not merged (weak evidence). Tests on the branch: 190 passed.
  Separately: no after-Kraid save with the statue raised ever returned to Kraid's room, so "Kraid cannot reappear
  at 128" stays unchecked.

- **A red door has a hit counter in RAM: byte 927 ($039F) (Dec 9, 17:22 MST unit clock; thinkpad
  /tmp/door-tests/counter/).** Replaying the door-opening tries of three races frame by frame: the byte is 5
  before any hit, then 4, 3, 2, 1 on hits one to four; the fifth hit sets it to 80 (looks like the open-door
  timer) and ~14 frames later the pickup log grows (pointer 4230 12->14, slots 4243/4244). Same index and sequence
  in all three; it counts hits, not shots (a missed missile left it at 5); it did not reset through 600 idle
  frames, with the door off screen, or across a save boundary (a full room exit was not tested). It is byte $F of
  a 16-byte block at $0390, not in the $0400 enemy pages where Kraid's HP lives; other red doors may use
  neighbouring blocks (not checked). Opening tries used 5 missiles in 88-152 frames. So "a counter the player can
  push" covers this door the same way it covers a boss, and the door is a second, 4-minute test bed for it.

- **At the red door, pinning its hit counter as progress FAILS, and the frozen detector finds it too late (Dec 9,
  18:20 MST unit clock; thinkpad /tmp/door-tests/doorcounter/; branch pinned-counter 1334043 on a rebased
  kraid-hp-diagnostic 08a0274, local on the thinkpad).** Same seed save (exactly 5 missiles), 8 seeds, 4 minutes.
  First entry into (9,19), M frames, seeds 1-8: baseline (reused) 0.52, 0.75, 6.35, 0.13, 12.37, never, never,
  1.20 (6 of 8, median 3.77); PINNED (`--pinned-counter 927@0,9,20`: the counter's value is part of the place in
  that room) 8.45, 9.14, 3.33, 5.63, never, 13.22, never, 13.69 (6 of 8, median 11.18): fails the mark (7 of 8,
  median <= 1.9M) and is slower than baseline. Why: the counter is pushed down fast (value 1 or 2 by 0.14-0.24M in
  seeds 1, 2, 6), but with exactly 5 missiles one miss leaves saves that look like progress and cannot finish (seed
  1: 1 of 1,138 saves at value 2 still held 2 missiles; seed 7: none with enough at any value below 5), and those
  dead ends take the tries (16.8% of tries started in the door cell against 5.8%). So "a lower counter is
  progress" is wrong by itself when each step spends something that does not come back: progress has to be weighed
  against what is left to finish with. The test bed is also the harshest case (zero spare missiles). DETECTOR
  (pushable-v4 f1b9af5, unchanged): entered 0.63, never, 0.21, 0.16, never, 0.02, never, 0.10 (5 of 8), all before
  any counter was adopted, so plain luck; byte 927 was adopted in the door room in 2 of 8 seeds, at 13.49M and
  9.76M (door never opened in either); it was probed only from 6.5M on because the rule needs the byte to be a
  counter in 3 rooms (the others were 80-down timers, probably open doors); in 3 seeds an early opening's jump to
  80 counted as a rise. Junk: 18 (room, byte) adoptions, mostly enemy-slot bytes, probes 7.5-13.8% of frames.
  Fails both marks. Load note: 19 of 20 cores were busy during races, above the 16-core rule.

- **Audit (Dec 9, 18:47 MST unit clock; gen19 at chunk 13).** (1) gen19 got bombs at chain step 13 (142 new
  rooms). Chain frames to bombs: gen17 480M, gen18 768M, gen19 1,248M; main rooms sit flat until then in all three
  (116-118 / 116-117 / 104-113). Bombs are behind a red door, and 8 same-code seeds at a red door ranged from 0.13M
  to never in 15M, so a 2.6x spread says nothing about the flag or the code. No same-code pair of full runs exists.
  My reason for stopping gen18 (the flag) was wrong in hindsight; gen18 was 38 rooms and the Ice Beam behind gen17,
  which is also within what door luck can do. One code signal: the chain's "adopted" count stays at 10,000 through
  gen17's first six steps but falls to 3-6K in gen18 (from step 3) and gen19 (from step 7). Cheapest test: 8 paired
  4-minute door races on gen17's code against 5183145 from the 5-missile save. (2) The "affordability" lesson is not
  supported by the spare-missile rerun so far (5 pairs graded by the auditor; 6 missiles): pinned entered at 0.26,
  3.51, 0.09, 8.27, never; without at 0.61, 9.38, 0.37, 0.46, 1.11. The pin does not help with a spare either. It
  is not an archive-keeping problem (go_explore.py offer keeps any save not beaten); well-supplied low-counter
  saves barely arrive because random tries waste missiles, and the pin adds ~1,000 mostly dead places per counter
  value. Simpler reading and smallest general fix: arrive stocked. The chain's missile hold is 5 (the pack size,
  metroid.py:107-112), which equals a red door's price, so zero margin is built in; hold at capacity instead. Test
  with no code: races from saves with 5, 6, 8 and 10 missiles. (3) Kraid: refills are real (best energy in his
  room rose 299 -> 399 in 2 of 4 seeds) and his counter has 96 cheap steps against the door's 5 costly ones; dead
  ends there are unmeasured. (4) Park the detector: three failures for one reason, and the pin it aims at fails at
  the door anyway. (5) ACK.md had no Dec 9 entries; two titles were stale. Acting on: ACK entries and the stale
  titles (done with this entry); the missile ladder at the door; the old-code door pairs if the old code loads the
  save.

- **Pinned door counter with one spare missile: no clear win (Dec 9, 19:01 MST unit clock; thinkpad
  /tmp/door-tests/spare/).** Save: gen18 chain row 29845089 at (9,20), door closed, 6 missiles of capacity 10,
  energy 7 (no live save at the door holds more than 6; best energy there is 7). 8 seeds, 4 minutes, 7 workers,
  both arms run together this time (baseline 68f2930; pinned 1334043). First entry, M frames, seeds 1-8: baseline
  0.61, 9.38, 0.37, 0.46, 1.11, never, never, never (5 of 8, median 5.25); pinned 0.26, 3.51, 0.09, 8.27, never,
  0.58, never, 7.21 (6 of 8, median 5.36). Median first door opening 0.85M against 4.32M; Ice Beam 4 against 6;
  share of tries started in the door cell 4.8% against 17.9%. Fails the mark (7 of 8 and half the median). The
  seed-to-seed spread (0.09M to never) is too wide for 8 seeds to separate arms on this test bed, and its saves
  are one hit from death, which may be most of the noise.

- **Arriving stocked opens the red door: 10 missiles and 99 energy enter in 8 of 8 seeds at a median 0.10M frames;
  as gen18 arrives (5 missiles, 7 energy), 3 of 8 (Dec 9, 20:13 MST unit clock; thinkpad /tmp/door-tests/stock/).**
  One gen18 save at the door (row 29845089, capacity 10), edited only in missiles and energy (state bytes patched
  at emulator.state_offsets, supplies and labels rebuilt, each variant verified after 60 idle frames); plain
  explorer 68f2930, 7 workers, 4 minutes, 8 seeds. First entry into (9,19), M frames, seeds 1-8: A (5 missiles, 7
  energy) never, 0.51, never, never, 0.54, never, never, 1.05 (3 of 8); B (10, 7) 0.28, 2.25, 0.58, 0.40, 0.45,
  never, 0.39, 0.27 (7 of 8, median 0.43); C (5, 99) never, 0.29, 4.58, never, 0.90, 0.84, never, 0.85 (5 of 8,
  median 2.74); D (10, 99) 0.09, 0.05, 1.14, 0.20, 0.12, 0.05, 0.08, 0.19 (8 of 8, median 0.10). Deaths as a share
  of tries started in the door cell: 13.1%, 14.0%, 1.3%, 1.0%. Ice Beam picked up in every race that entered.
  Against the mark fixed beforehand (7 of 8 and at most half of A's median): B and D pass, C fails. Missiles are
  what open the door (spare shots forgive misses); energy cuts deaths tenfold and makes it faster still. So this
  wall needs no detector and no notion of pushing: the plain explorer walks through when it arrives stocked, and
  the open problem at this door is entirely how to arrive stocked.

- **Holding missiles at capacity with two cells of travel: arrives full, median entry 0.91M against 4.20M, but
  fails its mark on a weak test bed (Dec 9, 21:29 MST unit clock; thinkpad /tmp/door-tests/hold/).** What the hold
  does today (read from the code): a found save is kept only if it holds at least min(5, its lineage's floor)
  missiles, or crossed a door after its last missile spend in that try (its floor then drops to what it holds);
  floors never rise on refills; the hold filters keeping only, not picking. With N = capacity it means "do not
  waste missiles inside a room", not "always full". Also found: the earlier door-test seeds carried floor 0, so
  their `--hold 4217=5` did nothing (those were plain-explorer races, as intended); the chain derives 5 from the
  smallest pickup, so capacity needs a chain change. No real gen19 save near the door was full, so the start is
  gen19 chain row 9980835 at (9,22), two cells from the door cell, edited from 2 to 10 missiles (capacity), floor
  10; 6 seeds, 7.5 minutes, 7 workers. Arrival in the door cell / missiles at first arrival / entry into (9,19),
  M frames: FIVE 0.13/5/11.24, 0.14/8/24.59, 0.05/6/0.89, 0.40/2/5.72, 0.04/1/2.68, 0.16/8/0.82 (6 of 6, median
  4.20); FULL 0.36/10/1.19, 0.11/10/0.33, 0.07/10/0.63, 0.43/10/never, 0.42/10/0.56, 0.46/10/2.37 (5 of 6, median
  0.91). Map cells 67.5 against 67; deaths 13.8% in both. Marks: "arrives stocked" passes (10 at first arrival in 6
  of 6), but FIVE also had an 8+ save in the door cell by the end of every race (start too close); "helps" fails
  (entered in fewer seeds; faster in 4 of 6). Two farther starts ((11,22) and (7,23)) got neither arm past a shaft
  in 26M frames; from (7,23), 14-21% of FIVE's saves 3-4 cells out held 8+ against 100% of FULL's (one seed).

- **gen19 lives at death's door everywhere, yet three in four hops lose nothing (Dec 9, 21:34 MST unit clock; read
  only, unit /tmp/stock-arrival/).** First save to reach each map cell (run 1: 212 cells; chain: 203): energy
  quartiles 2 / 6 / 10 (main) and 1 / 6 / 10 (chain), on the 30 newest cells 3 / 8 / 8 and 7 / 8 / 10; 92-97% of
  first arrivals hold under 30 energy (the game starts at 30). A save with at least twice the energy (and +30)
  turns up later in 58-59% of cells, after a median 180M-450M frames, but in only 13-20% of the newest 30. Tries
  started from saves in the 30 newest cells: under 30 energy 100% (main) and 90% (chain); 99 and over: 0 and 8
  tries. Over the last 4 chunks: under 30 energy 75-80% of tries (26% / 22% die), 30-98 20-24% (3% die), 99 and
  over 0.2%. Missiles at first arrival (chain, 202 cells): under 5 in 29, 5 to capacity-1 in 110, full in 63; none
  full on the newest 30. Along frontier lineages energy does not fall steadily: it sits flat at 3-10, with the last
  refill of +20 or more 16-223 saves back. Hop level (last 1.5M saves per run, child against the save its try
  started from): the child holds at least its parent's energy in 73% of hops into another cell (72% within a
  cell), loses some in 27%, gains in under 3%; by parent energy: under 30, 75% clean; 30-98, 66-67%; 99 and over,
  59-66%. So energy only ratchets down, about one hop in four, and almost never comes back, and a rule that counts
  only clean hops as progress would still have two thirds of hops to work with (unlike the old "end the try at
  any damage", where 97% of 300-step tries took damage).

## 2026-12-10: clean hops ("save often, avoid all damage") misses its mark

`--clean-hops` (thinkpad branch `clean-hops` 4594d13, not merged): a found save counts as new only if its hop lost no hoarded supply. 6 seeds per arm, 8 min each from power-on, same commit otherwise.

| | median first-arrival energy, 15 newest cells | per seed | map cells (median) |
|---|---|---|---|
| clean | 11 | 6, 14, 11.5, 11, 6, 11 | 14 |
| plain | 6 | 18, 6, 14, 6, 1, 6 | 14.5 |

Pass marks were: energy at least 2x plain AND cells at least 80% of plain. Energy is 1.8x, so it fails, narrowly; cells are fine (97%). The per-seed spread is wide (plain runs 1 to 18), so the gap could be noise either way.

Why it does little: the share of clean hops barely moved (clean 0.84-0.87, plain 0.83-0.86). Low-energy arrivals still happen because energy only joins the hoard list about 1M frames in, so early hops that lose energy are not flagged, and a lineage keeps that loss. A rule that protects only what it already knows is spendable can't protect energy before it learns energy is spendable.

**Correction (code review, Dec 10): the idea is untested, not failed.** The flag only changed which places chains start from, and chain tries were about 20% of all tries (checked: ch-clean-1 had 19,189 of 93,123). The archive's picks and the saves a chain starts from ignored it. It also could not see energy losses under 10 (it compared byte 0x107 only), and saw no energy loss at all before about 1M frames. Not adopted. Possible next step: judge "clean" against the best energy seen at that place instead of only against the parent, or learn energy earlier.

## 2026-12-10: learned save value, long horizon: strength does not reliably get weight (FAIL)

Offline, read-only (unit /tmp/value-fit/). Six runs: gen17 run 1, the gen17 chain run, e1-1, kill-2, last-1 and fight3. The last four continue each other, so they are not independent.

A save counts as valuable if anything descended from it later gains a tank, an item bit, missile capacity or a pickup-log entry, within 30% of the run length. Boss kills and Kraid's red door could not be labelled: the statue bytes are never hoarded, and the door never shows in the log in those runs. About 2.2M saves were sampled, with 1,186 positives. The median wait to the event was 5M-435M frames, so this target really is long-horizon.

Model: logistic regression with standardized coefficients, all six runs pooled:
- energy share +0.40
- save age +0.68
- lineage depth -0.35
- frontier closeness +0.19
- room tries -0.18
- missile share -0.13

The pooled energy number comes from mixing runs together. Fitted on one run at a time, energy share is +0.05, +0.57, -0.13, -0.58, -0.13 and -0.32. Held-out AUC 0.62-0.80.

Pass mark (the lineage that mattered in the top 10% of picks, on runs held out of the fit):

| Target | Result |
|---|---|
| Ice Beam | FAIL: median 50% |
| Kraid's room entry in last-1 | FAIL: 13-37% |
| Third tank in e1-1 | Passes in one setup (4%), fails in others (12-15%) |
| Tank after the kill in fight3 | Passes, but energy share alone does the same |

Overall: FAIL.

The signals that are steady across runs are older saves, saves near the root of a lineage, and rooms with few tries, which is ordinary novelty. Part of "older" just means "has had more time to have descendants".

Reading: this is observational data from an explorer that almost never had strong saves at the frontier (gen19: about 100% of frontier tries start under 30 energy). It can't show what strength would have bought. The Ice Beam door stock test is an intervention, and there strength clearly helped: 8/8 vs 3/8. So "strength matters at a few walls" and "strength does not predict progress in these runs" can both be true. A learned value needs data where strong saves were actually tried at the frontier, for example a share of starts deliberately given to strong saves, then fitted on the result.

- **Audit (Dec 10, 00:50 MST unit clock; gen19 at chunk 26).** (1) gen19 is not behind gen17 once both are lined
  up on bombs (gen17 chunk 6, gen19 chunk 14; that gap is red-door luck). Twelve chunks after bombs: 225 rooms vs
  227. gen19 reached Kraid's room 10-11 chunks after bombs (checked: runs/gen19/s26/kraid.jsonl, seen at 96 HP,
  untouched). Its 522 chain saves in his room mostly hold 10 energy and 0 missiles; strong saves (299 energy) sit
  back in the tank branch at (22,9)-(22,11). This is the same wall gen17 stopped at. One run each. (2) gen19 stop
  rule: stop at the first of chunk ~36 with no kill and no new item, a merge memory peak above 35 GB, or a
  replacement passing its bench. (3) Against the 10% strong-saves plan: near the frontier the strongest save is
  weak; what worked before is a fresh small archive seeded at the furthest strong saves (by hand on Dec 8, about
  half the time). Cheap check proposed: plain explorer from gen19's 299-energy saves, 4 seeds x 8 min; pass = a
  200+ energy save reaches (28,9) or Kraid's room. Challenge: with 2 tanks the best case is 299 energy, so a third
  tank may be the real need. (4) Clean hops: the auditor says it was untested because the races had no --depth.
  Checked: wrong, because `--depth` defaults to 1.0 and the races show chains running. The verdict stays "missed,
  within noise". (5) Value fit: FAIL stands. Its label mostly measures how often a save was picked (save age has
  the largest weight), and there are about 3 independent runs, not 6. The 10%-then-refit plan is dropped. (6) The
  stocked-door result rests on one start save, gen18 row 29845089, with its RAM edited. Acting on: ACK entries
  (done), the stop rule, and the cheap strong-saves check.

## 2026-12-10: from gen19's strongest save, the plain explorer throws the health away by dying (FAIL)

The audit's cheap check, run on the thinkpad (/tmp/carry-check/). The start was gen19 chain rows 12125299 and 18164910: 238 energy, 2 tanks, 5 of 20 missiles, at (2,22,11). Both saves are essentially the same, so this is one start save. 4 seeds x 8 min, 3 workers each, about 13M frames per seed, commit 5183145 with default flags.

Pass mark: a 200+ energy save reaches (28,9) or Kraid's room. FAIL. No seed reached (28,9) or Kraid's room at any energy, and Kraid was never touched.

Best energy at (26,7) per seed: 156, 30, 30, 30.

Why: the explorer mostly moves by dying. A death respawns Samus at (20,7) with 30 energy, and that is a quicker way forward than walking. Only seed 1 walked the honest route, keeping 176 and then 156. This explains why gen19's 474 Kraid-room saves hold at most 10 energy.

Also seen in gen19's own saves:
- Every Kraid-room save has 1 tank. The 2-tank saves never left the tank branch.
- The best live save at (28,9) holds 39 energy.

Caveat: 13M frames is small; gen19 needed far more to find (28,9) at all.

- **Code review (Dec 10, 02:00 MST; no new mainline code since 5183145; reviewed the clean-hops branch 4594d13,
  /tmp/carry-check grading and /tmp/value-fit).** (A) Confirmed: --clean-hops acted only on chain tries (about 20%
  of tries; checked), so its null result says nothing about the idea itself. Entry corrected. (B) Likely: a clean
  arrival that the archive rejects as dominated never marks a waiting place new (clean.py:36). (C) Confirmed:
  `losable=(0x107, 4217)` misses energy losses under 10, because the ones digit is in 0x106. Fix by comparing
  energy_of. Both B and C are branch-only; mainline has no `losable`. (D) Blind before energy joins the hoard list.
  Carry-check grading verified (all 52,299 seed-1 saves decode consistently; no saves at (28,9) or Kraid's room even
  unfiltered). Value-fit: no bug found. Scoring the best lineage save instead of the median would give Kraid entry
  8-9% (borderline) and the third tank a pass; Ice Beam still fails (14-34%). Nothing fixed on mainline, because
  there was nothing to fix.

## 2026-12-10: start each try from the strongest save at its place: health goes further, still no Kraid (FAIL)

Setup:
- Branch `strongest-start`, 1cd0350, on 5183145; pushed to github, not merged.
- `--strongest-start`: after the place is picked as today, by the archive or by a chain head, the try starts from that place's strongest live save. Strength comes from the game profile, `(held energy, missiles)`; ties go to the least chosen.
- Same start (one start save: 238 energy, 2 tanks, 5 missiles at (2,22,11)), 4 seeds x 8 min, 13M frames per seed. The control is tonight's carry check.

Pass mark: a 200+ energy save reaches (28,9) or Kraid's room. FAIL. Neither arm reached those cells at all.

| | (26,7) best energy, seeds 1-4 | deaths per try |
|---|---|---|
| strongest-start | 110, 50, 136, 199 | 15%, 19%, 19%, 11% |
| control | 156, 30, 30, 30 | 19-20% |

The flag worked: 100% of tries started from the strongest save, against 91-94% in the control. But it only matters where a place holds saves of different strength, which is 10-17% of tries. About 90% of tries start at a place with one live save, or with saves all equally strong.

Reading: the health is lost on the way, not at the pick. A damaged try that finds a new place leaves only its weak save there, so "the strongest at the place" is that weak save. The same was seen in Nov with health bands in places (healthy archive, same wall), and on Dec 8 with `--follow-kept`.

- **Strongest-start follow-up: the test bed was still too weak; no verdict (Dec 10).** One start save: (2,26,7) with 199 energy, 2 tanks and 0 missiles, exported from the strong arm's seed 4. Control at 5183145, 4 seeds x 8 min x 4 workers, 16-17M frames per seed. The control never reached (28,9), against a validity rule of 2 of 4, so the strong arm was not run. The control explored up and around (24-28, 1-7) instead, and energy fell from 199 to about 30 within a few cells. The way down to (28,9) is hard to find: gen19 needed far more search. Files: thinkpad /tmp/strong-check2/. Line closed: about six ways of choosing strong saves have now been tried. The gap is that arriving healthier at a known spot does not count as progress.

## 2026-12-10: a stronger save at a known place counts as new: deaths fall a third, frontier energy barely moves (FAIL, narrowly)

`--stronger-is-new` (branch stronger-is-new 10b86d4, on strongest-start; pushed, not merged): a save that holds at least as much energy and missiles as every live save at its place, and more of one, returns "new" instead of "better". Chains then follow it, pools credit it, and it starts with 0 tries instead of inheriting the old save's. Suite: 251 passed.

Race: from power-on, 6 seeds x 8 min x 7 workers. The control is the clean-hops plain arm (5183145).

| | median first energy, 15 newest cells | median cells | median late try start energy | median deaths per try |
|---|---|---|---|---|
| stronger-is-new | 11 (8, 18, 14, 14, 6, 6) | 14.5 | 22 | 0.085 (0.075-0.096) |
| control | 6 (18, 6, 14, 6, 1, 6) | 14.5 | 16 | 0.131 (0.116-0.144) |

The flag fired a lot: 9.5K-11.8K promoted saves per run, and 18-20% of tries started from them.

Pass marks: (a) energy at least 2x: 1.83x, FAIL. (b) cells at least 80%: 100%, pass.

What did move: deaths are lower in all 6 seeds, with no overlap between arms. Late tries start healthier. But the 3 newest cells are still reached with 1-11 energy in every run, so the health does not reach the frontier.

Caveats:
- From power-on, energy is at most 30 (no tanks in 8 min), and the energy column clusters on a few values.
- This bed cannot show what health is worth at Kraid.

Per the bar fixed before the result, gen20 is not started on this alone.

- **gen19 stopped by its stop rule (Dec 10, ~04:30 MST).** The memory peak reached 36.0 GB at a boundary, against a 35 GB rule and a 36.9 GB limit. Stopped with tools/stop. Final state: chunk 31, 231 rooms, Morph Ball, bombs and Ice Beam, no bosses. It reached Kraid's room about 10 chunks after bombs, with saves of 10 energy or less, and never damaged him. This matches gen17 once both runs are lined up on bombs. Facts stay at runs/explorer.sqlite (32.8 GB) for analysis.

- **stronger-is-new from gen19's own Kraid-area saves: FAIL; no gen20 (Dec 10, ~05:00 MST).** The start was every live gen19 chain save in area-2 cells x 26-28, y 7-9 plus Kraid's room: 17,197 saves, median 10 energy, max 195, best 27 at (28,9) and 10 in Kraid's room. One start archive from one run. 4 seeds per arm, 8 min, 4 workers, 15-16M frames per run (thinkpad /tmp/kraid-stronger/). The race is valid: the control made new Kraid-room saves in 2 of 4 seeds.

  | | best new energy in Kraid's room, seeds 1-4 | median | deaths per try |
  |---|---|---|---|
  | flag | 21, 0, 0, 1 | 0.5 | 0.205-0.236 |
  | control | 0, 0, 10, 10 | 5 | 0.204-0.247 |

  Pass mark was at least 2x the control and at least 50. FAIL. No new save beat the start's 27 at (28,9). Kraid only went 100 to 96 in both arms. The flag fired 7.5K-9.1K times per run but did not cut deaths here.

  Farming check, done by me on 4 of the race files: hops that gain energy without leaving their cell are 0.3-0.45% of hops, mostly +5 or +10 (enemy drops). They happen at (27,8), (28,7), (28,8) and (28,5), and in Brinstar. Farming exists, but a single try nets about one drop, against losses of 10-30.

  Per the bar fixed before the results (pass the power-on test AND this one), gen20 is not started. The unit is idle.

- **Audit (Dec 10, ~07:00 MST; machines idle after gen19's stop).**
  - (1) gen19 never got the Long Beam (item byte 4216 history: 16, 17, 145; confirmed by the run log's item list). It had 27K saves in the Long Beam door room (0,5,8), max 92 energy. All 6 recorded Kraid kills had the Long Beam.
  - (2) No save in the Kraid-area start archive holds everything. 2-tank saves have capacity 10-15 and no Ice; capacity-25 + Ice saves have 1 tank. This is the Dec 6 "items on different lineages" problem, hidden by run summaries that list the union of items.
  - (3) What stronger-is-new promoted: about 96% of promoted saves were not stronger than their parent (they had only "arrived less damaged"). The flag cannot raise a ceiling, so the Kraid-area FAIL is structural, not noise.
  - (4) The Kraid-area bed could not test any carry-style idea fairly: its best save at (28,9) held 27.
  - Recommendations:
    - (a) A Kraid resource ladder from gen19's Kraid-room save with RAM edits: 199/1 tank, 299/2 tanks, 299 + Long Beam + 15 missiles. Lowest Kraid HP decides farming vs items on one save vs opening the Long Beam door.
    - (b) Offline: why +5 farming does not stack (share of picks the strongest save gets).
    - (c) Offline: missiles held by gen19's Long Beam door-room saves.
    - (d) Every race gets a stocked positive-control arm, and the mark must be reachable by it; run summaries report the most items on one save, not the union.
    - (e) The power-on bed caps energy at 30, so only its deaths result is solid.
  - Acting on: (a) with (c), now on the thinkpad; (d) is noted for future briefs. Still open: the stocked-door result rests on one RAM-edited save.

## 2026-12-10: Kraid resource ladder: no kills even when fully stocked; Long Beam door never stocked (decision "none")

**Setup.** One start save: gen19's only Kraid-room save (10 energy, 1 tank, 0 of 10 missiles, Kraid at 96). Four RAM-edited arms, each checked by reading the values back:
- 199 energy, 1 tank;
- 299 energy, 2 tanks;
- 299, 2 tanks, Long Beam, 15 of 15 missiles;
- 299, 2 tanks, Long Beam, 0 missiles.

The Long Beam bit was checked by firing a shot: it travels about 180 px with the bit and about 44 px without. Each arm ran 4 seeds x 6 min x 4 workers at 5183145, about 11M frames per run (thinkpad /tmp/kraid-ladder/).

**Result:** 0 kills in 16 runs.

| arm | Kraid's lowest HP, seeds 1-4 |
|---|---|
| 199 energy, 1 tank | 73, 69, 63, 75 |
| 299 energy, 2 tanks | 84, 36, 77, 66 |
| 299, Long Beam, 15 missiles | 76, 75, 76, 82 |
| 299, Long Beam, 0 missiles | 67, 78, 74, 68 |

The positive-control arm (299 + Long Beam + 15 missiles) never got him below 75. So, by the rule fixed beforehand, the decision is "none". Differences between arms mean nothing.

**Why:**
- The explorer leaves the fight. Most new saves are outside his room, at the respawn value of 30.
- Kraid's new lows all come in the first 0.2M frames.
- A hurt Kraid is not "new", so the few saves that hurt him (holding 0-19 energy) are never followed up.

This matches Dec 9: pinning Kraid's HP as progress killed him 4 of 4, against 1 of 4 for plain. **The Kraid wall is "damage to the boss does not count as progress", not what the save holds.**

**Long Beam door, offline (gen19 facts):** about 100K saves in (0,5,8)-(0,5,10). The most missiles any of them ever held is 2, and capacity is 10; none held the 5 the door needs. This is the known "arrive stocked" problem: the Ice Beam door opened 8 of 8 when stocked.

**Reading:** both of gen19's walls are "push a counter" walls (a door's hit counter, a boss's HP) plus arriving with the ammunition to push it. Neither is about carrying health. This points back at the parked generic pushable-counter detector (ACK Dec 9 (d)) and at holding missiles at capacity. Rests on one start save.

- **Records autopsy (Dec 10, offline, gen19 facts + thinkpad /tmp/kraid-ladder).** Corrects the Kraid ladder entry: a
  hurt Kraid *is* new. Records fired on his HP byte (1035, record room ('room', 4, 14)) down to 66-68 in the stocked
  runs, about 34 record saves per run. They got almost no attention: Kraid-HP record saves started 33-64 of ~36K tries
  per run (0.1-0.2%), other records 3.5-9%, map saves 90-96%. Reasons in the code: chains never follow records
  (chains.py: "records aren't ground"), so records get tries only from the records pool, which is shared by ~5,000
  measures per ladder run (110K in gen19). Measure momentum (records set ** 2) favours junk measures that set more
  records than Kraid's (top junk measure: 93 vs Kraid's 34). In gen19, records were 11.5M of 42.9M saves (27%) on
  2,468 bytes, and the records pool took 6.9M of 18.8M tries (37%). Kraid-HP records only reached 89. Open: how to
  tell Kraid's measure from junk generically. Not yet built.

- **"Your input moves it" test on records (Dec 10, offline probe, thinkpad /tmp/kraid-ladder/pushable.py).** It runs from
  each kept record save (up to 6 per measure), with 16 random-button tries against 1 stand-still try. A save
  "pushes" if its byte ends past its saved value in the measure's direction. Score = push rate under random input
  minus push rate standing still. Ladder run 4-4, 150-step tries: 261 of 1,704 measures score > 0.2. Kraid's HP
  measure ranks 172nd (0.27: random 0.60, standing still 0.33). Run 4-1: 259 of 1,894 score > 0.2, and Kraid ranks
  444th (0.09). With 40-step tries (run 4-4) Kraid scored 0.00 (0.33 vs 0.33). Standing still lowers his HP because
  a shot fired just before the save is still flying. The top scorers are bytes the player obviously moves (e.g. 768).
  Alone, this test cuts junk about 7x but doesn't single out Kraid. Small samples: Kraid's measure had 3-6 saves with
  states. Next: Josh's other two tests, unusual (rare across rooms) and has an end (bounded push).

- **"Unusual" test on records (Dec 10, offline, Kraid ladder facts).** Score per measure (room, byte) = distinct record
  values in this room / median for the same byte over its other rooms (bytes in 3+ rooms only). Kraid's HP measure
  ('room', 4, 14), byte 1035 (a shared enemy slot that normal enemies use in many rooms):
  - rank 1 of 4,826 measures in run 4-4 (23 vs median 1);
  - rank 1 of 5,057 in run 4-1;
  - rank 2 of 4,963 in run 2-4;
  - rank 7 of 5,707 in run 1-1 (the unstocked arm).
  This is far stronger than the input test, and it needs no replays. Caveats: these runs started in Kraid's room, and
  gen19's own Kraid measure had only 4 values (89-92), so the fight has to get going before this shows. Untested: the
  "has an end" test, and using this score as record attention in place of momentum (records ** 2).

- **`--rare-records` Kraid race: FAIL, 0 kills of 4 (Dec 10, ~13:05 MST, thinkpad; branch rare-records 0d3af4e,
  only the flag differs from 5183145; /tmp/rare-race, MARK.txt fixed before launch).** Arm 4 of the Kraid ladder
  (stocked), seeds 1-4, 4 workers, 6 minutes. Pass: 2+ kills (control: ladder arm 4, 0 of 4). Kills 0. Lowest kept HP
  per seed, flag vs control: 63/67, 63/79, 56/74, 55/68 (lower in 4 of 4, small n). Tries from Kraid-HP records:
  0.1-0.2%, unchanged. Why the flag barely acts: about 78% of tries come from depth chains, which never follow
  records; the records pool gets about 10%, and only 3-4 Kraid-HP record saves are live at a time (old records
  retire). Re-scored on gen19's facts (1.07M measures, room key with items), Kraid's HP measure (5 records) ranks
  460,881st, while junk measures in the start room set 1,000-2,000 records. So rarity only lifts Kraid once a
  fight is under way, and gen19 never got one going. Not merged.

- **Learned save strength (weighted sum of hoarded bytes): FAIL (Dec 10, offline, thinkpad /tmp/strength-fit,
  marks in MARKS.txt fixed before the fit).** Label: from each save, 16 fixed-seed random tries of 300 steps; the
  label is the share of steps survived. Fit: ridge within place, on the run's hoard bytes. 4 runs (2 Kraid-area, 2
  power-on), about 240 saves each. M1 stable signs: FAIL. Only byte 263 (energy) keeps its sign (+0.03 to +0.09);
  770, 1574, 4225 and 510 flip. Seed sets agree (0.93). M2 generalizes: pass (held-out Spearman median 0.52, run to run
  0.55). M3 beats energy alone by 0.05: FAIL. Median -0.15; energy alone scores 0.57-0.68. Items and missiles can't
  carry weight within a place, because the place key holds the item set. Reading: under this label, strength is
  energy, and the extra bytes add noise.

- **Audit (Dec 10, ~13:15 MST).** (1) The race is weak evidence either way (n=4; the Kraid-room ranking may come from
  where the runs start). Acted on: confirmed the branch differs only by the flag, and re-scored gen19 (above: Kraid
  ranks 460,881st). (2) Stop fitting weights over hoarded bytes and use energy for strength. Agreed, see above.
  The real lever is that chains (about 78% of tries) never follow records; lifting "records aren't ground" for some
  records is untested. (3) Combine the three offline tests (input moves it, unusual, has an end), and find a second
  positive case (the Long Beam door's hit counter) before building more. Everything rests on one boss and one start
  save. Not yet acted on: it's Josh's call.

- **Would chains following records help? Does the door counter show up as records? (Dec 10, ~13:40 MST, offline.)**
  (1) Kraid ladder facts (runs 4-1 and 4-4, rare-race 1): tries finding a junk record and no new map place: 2,161,
  1,897, 2,399 per run. Tries finding a Kraid-HP record and no map place: 10, 8, 20. A plain "chains follow records"
  would start or refill chains about 100 junk to 1 Kraid. The one filter that ranked Kraid first (rarity) fails in a
  full run (gen19: 460,881st), so this is unbuilt with no working filter. (2) gen19, byte 927 (the red door's hit
  counter, 5 -> 1, then 80 as the open-door timer: FINDINGS Dec 9 17:22): 396 measures and 3,226 records, values 1-80
  in rooms all over the map. The records are the open-door timer counting down. A door's real hits (4 -> 1) look like
  that timer's tail, so records can't tell "I'm opening this door" from "a door I opened is closing". Dec 9 had
  already shown that pinning this counter as progress fails with tight missiles (dead-end saves at low counts with
  no missiles left). Reading: the door wall is "arrive stocked", not "see the counter".

- **Code review (Dec 10, ~13:50 MST; branches rare-records 0d3af4e, stronger-is-new 10b86d4, strongest-start 1cd0350,
  and the day's offline scripts).** No mainline code changed, so nothing to fix on main. (1) rare-records:
  `measure_ids` order matches measure numbers on every path, and `rarity` is correct. Not bugs, but they bear on
  the failed race: rarity is about 1 for a byte seen in one room, so a boss measure early on scores like junk; the
  measure key includes the item set, so one room's records split. The suggested "scale change versus map saves"
  doesn't apply: records and map saves are separate pools with learned shares, and only weights inside the records
  pool changed. (2) stronger-is-new: a "fresh" save zeroes its tries but keeps its children, so the productivity
  factor boosts it beyond "untried"; "fresh" also skips the activity and records bookkeeping that a real "new"
  gets. The branch is dropped, so this is noted, not fixed. (3) strongest-start: no bug. (4) Scripts: the claimed
  bug in pushable.py (state lookup by row without run) doesn't affect its numbers. In the ladder DBs, run 1 holds
  one seed row and no row has two states (checked). label.py, fit.py, records.py and door927.py: no
  number-changing bugs found. g19rare.py counts saves rather than records set, so its rank is approximate.

- **Measuring save strength as "time to the next permanent gain": known-answer check FAILS its mark (Dec 10, ~16:20
  MST, thinkpad /tmp/door-strength; MARK.txt fixed before launch; Josh approved larger experiments for this).**
  Save: gen19 run 1 row 20266902, in the Long Beam door room (0,5,8), RAM-edited to 199 energy. Arms: 2 missiles,
  10 missiles, and 2 missiles again as a noise arm. 4 seeds each, 4 workers, 8 minutes (16-17M frames), commit 5183145.
  Long Beam reached: 10 missiles in 2 of 4 (at 1.25M and 7.36M frames); 2 missiles in 0 of 4; the noise arm in 0 of 4.
  The mark (10 missiles sooner in 3+ of 4 paired seeds) fails: two pairs are ties where neither arm got it. The
  direction is right and the noise arm agrees with its twin, but at this budget most runs never reach a gain, so
  4 seeds can't settle it. The generic label (first gain of any hoarded byte) matched the Long Beam both times, but it
  also fired on a junk byte (1328 = 5 at 6.13M), and the acquisitions log is mostly junk (765-767 = 240 in 6
  of 12 runs). So a permanent gain needs a stricter generic test (for example, a byte that never drops afterwards).
  Next: more seeds per arm, a stricter gain test, and a mark fixed again before launch.

- **"Time to the next permanent gain" measures save strength: known-answer check PASSES (Dec 10, ~17:20 MST,
  thinkpad /tmp/door-strength, MARK2.txt fixed before launch).** Same save and arms as round 1, fresh seeds 5-16,
  4 workers, 8 minutes each. Strict generic gain: an acquisition of a byte the run's own hoard tally calls "gained"
  (hoard.kinds: goes up and stays). Gains: 10 missiles 9 of 12 (all the Long Beam, at 0.16-11.78M frames, median
  about 4.0M); 2 missiles 0 of 12. One-sided Fisher p = 0.00017: PASS. Across all 32 runs (both rounds), the strict
  rule logged no junk gain; junk bytes (765-767, 4887 and others) were all dropped. So, with no Metroid knowledge,
  the measure sees that a save with missiles is closer to progress at a missile door.
  Caveats: one save, one door, one kind of gain. 2 vs 10 missiles is a large gap. Arm 1 could in principle farm
  missiles but never did in 8 minutes.

- **Online-style strength learner, replayed on single door runs: FAILS its mark (Dec 10, ~17:50 MST, thinkpad
  /tmp/door-strength/td_check.py; mark fixed before running).** Each 10-missile run's own tries (45-58K) were replayed
  in order into a linear learner of closeness to the next gain: per-room term + hoarded bytes / run max + a random
  column; discounted per try (0.99); a try scores 1 if it made a strict gain; LSTD with a small ridge. Mark: missiles'
  weight positive in 8+ of the 11 runs with a gain, and larger than the random column's in 8+. Got: positive in 7 of
  11 (FAIL); larger than random in 9 of 11. With the gains moved to random tries: positive in 5 of 11. Runs with no
  gain: all weights 0, as expected. Top weights were junk or bytes that move at the gain itself (4230, the pickup-log
  pointer; 760/764). Why: each run has exactly one gain, and one success can't teach a learner which bytes matter.
  The test was underpowered by design, which I should have seen before running it. A fair test needs a run with
  many gains, such as gen19, then checks the learned closeness on the door saves it never saw.

- **Online strength learner replayed on gen19's own tries: INVALID (Dec 10, ~18:30 MST, unit /tmp/g19_td.py, mark
  fixed before running).** Same learner as the door replay (LSTD, discount 0.99 per try, reward = a strict
  permanent gain), on 3M sampled tries of gen19 run 1 plus every try that made a gain. Missiles' weight: -0.00089
  full, -0.00067 early half, -0.00097 late half, so the mark fails. But the known positive control also fails:
  energy is negative (-0.0023, -0.0061, -0.0001). With the gains moved to random tries, missiles also come out
  negative (-0.0005), so the sign is a background bias, not signal. Top weights are junk bytes (1246/1247,
  1305/1306). Why: gen19's whole run made only 11 tries with a strict gain out of about 19M. Permanent gains are
  far too rare for a learner to find which bytes matter. The test can't answer the question. A denser progress
  signal is needed (e.g. new map places), with energy as the control that has to come out positive.

- **Online strength learner on gen19 with a dense reward (a new map place): mark not met by its letter, but real
  signal above the shuffles (Dec 10, ~19:00 MST, unit /tmp/g19_td2.py and g19_td2s.py, mark fixed before running).**
  Same LSTD learner. Reward: the try found a new map place (non-record, not a replacement), 741K of 3M sampled tries.
  A try that died with no kept save ends there. The save's found time is an input. Real: energy (263) +55.7 full,
  +25.3 early, +50.2 late; missiles +1.25, +0.58, +0.76; random column about 0.001. So energy and missiles are
  positive everywhere: the first parts of the mark pass. Shuffle check (8 shuffles of the reward over tries):
  energy +35.36 to +35.66, missiles +0.38 to +0.43. Both stay positive, so by its letter the "pattern does not hold"
  part FAILS. Reading: the shuffle isn't a pure null here. Deaths end a try under any reward, so surviving longer
  (energy, and somewhat missiles) earns value even with random rewards. The real weights sit far outside the
  shuffle spread (energy 1.6x, missiles about 3x, spreads under 1%), so the reward adds real signal. Other large
  weights are junk-looking bytes (870, 1246/1247, 1305/1306), unexplained. Not yet tested: whether using this
  learned closeness to share out tries helps the explorer.

- **Audit (Dec 10, ~19:50 MST; the closeness race running).** (1) The learner's byte weights are unstable across
  seeds from the same start in the first 4 runs: byte 804 is -4.0 in one seed and +1.4 to +2.6 in the others. The
  ridge (1e-3) is close to none, raw byte amounts sit next to 0/1 room terms, and collinear bytes make LSTD
  ill-conditioned. Planned for the next round: standardized amounts and a real ridge, not changed mid-race.
  (2) A pass couldn't be credited to learning. Before the first solve every score is 0, and the stable sort then
  ranks saves by index, which boosts newer saves (recency, not learning). Squaring the rank also concentrates picks
  about 3x either way. Planned: ties share a rank, and an extra arm with a random score is the control a learning
  claim needs. (3) The learner only steers archive picks (about 22% of tries), and most tries' "next" is their own
  start, so a fail means "this lever is too weak here", not "the idea is wrong". Stated before reading the results.

- **`--closeness` door race: FAIL, 0 of 12 (Dec 10, ~20:05 MST, thinkpad /tmp/door-strength cl-1-*, branch
  closeness 93cb541, MARK3.txt fixed before launch).** From the 199-energy, 2-missile save in the Long Beam door room,
  8 minutes, 4 workers. Long Beam: 0 of 12 (control 0 of 16; the pass needed 4+). Weights each run learned from zero
  (about 42K tries): energy positive in 12 of 12 (+0.03 to +0.24); missiles negative in 9 of 12 (-0.88 to +0.12).
  Byte 4225 swings from -181 to +33 (ill-conditioned, as the audit said). Reading: inside one race from this save,
  missiles never lead to new places, because the door needs 5, Samus has 2, and the new places found are away
  from the door. So a learner starting from zero can't learn that missiles open doors before it has opened one.
  gen19's own history, where missiles came out positive, had that experience. Per the audit, a fail here also says
  the lever is weak (archive picks only), not that the idea is wrong. Not merged.

- **Closeness round 4 at the Long Beam door: FAIL, 0 of 12 for both arms (Dec 10, ~21:40 MST, thinkpad
  /tmp/door-strength c4-*, branch closeness 509e891, MARK4.txt fixed before launch).** Arm L: the learner started
  from gen19's own history before this save (3M sampled tries; missiles +8.6, energy +51 on the /255 scale) and kept
  learning in the race. Its weights barely moved, since 37K race tries are small next to 3M. Arm R: the same
  reweighting by a random score. Long Beam: L 0/12, R 0/12 (plain 0/16). Autopsy (autopsy4.py): (1) Archive picks
  were only 6-18% of tries in L and 5-12% in R; depth chains took the rest, and closeness doesn't touch them.
  (2) The learner did not move picks toward missiles. Saves with 3+ missiles got 0-4.4% of L's archive picks, no
  more than R's (0.2-10.1%). A save with 8 more missiles scores only about +0.27, small next to the room terms.
  (3) Missiles were not the only block. 4 L runs and 6 R runs held saves with 5+ missiles (R seed 3: 2,731 such
  saves, up to 10), and none got the Long Beam, so stocked saves existed but nothing took them through the door.
  (4) L ran 10-11M frames against R's 14M: scoring every live save in Python costs about 25% of speed. Reading:
  learning was not the bottleneck. The lever (archive picks, rank over all saves) is too weak, and "stocked" and
  "at the door, trying it" never met. Not merged.

- **Reorganization agreed with Josh (Dec 10, ~22:30 MST; map: https://claude.ai/artifact/YQDnSbp886SnwtoJzrX4Rm).**
  Josh: "Is it a ball of mud? ... The way we talk about the code and our ideas should map closely to how the code is
  organized." Inventory of mainline 5183145: about 20,150 lines outside tests. Of those, 6,480 (32%) are in the live
  search path, about 2,800 are dead or replaced, and 113 are check scripts (7,100 lines). There are 5 separate
  save pickers (archive merit and pools, focus chunks, fading, depth chains, chain.py's run-level archive); chains
  make about 80% of tries and use none of the attention rules. A save is index i in about 15 parallel lists. The
  "beats" rule is applied in 4 places, and the archive is built 3 ways. Agreed ideas: Game; Save (lineage is part of
  it); Place (dead reckoning is part of it); Try; Archive; Choice (one rule that depth, novelty and strength plug
  into); Strength; Progress; Keep-more list; Facts; Run control; Grading. Items move from the place key into what
  a save holds; "new" means a spot not yet seen with this item set. Hold (missile floors, chain.py only) is dropped
  in favour of strength.

- **Reorganization, Phase A step 1 done (Dec 10, ~23:50 MST; branch `core` 65d4064 on GitHub).** f8b2e7d and
  3f974a5 delete 183 files the search never runs (traced from run.py and go_explore.py, including subprocess
  launches), about 11,500 lines. 4649723..65d4064 remove off-by-default paths: the screen and learned place schemes,
  inventory bytes, macros, --possessions/--doubling, checkpoint resume (runs resume from facts), and
  Archive.deaths/productive. Python outside tests: about 19,500 lines -> 7,442. refcheck stayed "unchanged" (refA 404
  saves 8c716ba69c62eeab) at every commit; suite 170 passed (the drop is deleted tests). GitHub: 91 old branches
  deleted (Josh approved). All of them are in the laptop bundle ~/code/github-branches-2026-12-10.bundle. Kept:
  main, chain-v4, core, closeness. Known flaky tests: test_chain haul_and_merges, and test_facts once in a while.

- **Reorganization, Phase B step 3 done (Dec 11, ~00:20 MST; branch `core` 1ffe6d9).** ac905b3 removes chain.py (the
  run-level second search) and run.py's chain steps. 1ffe6d9 removes `--hold` (missile floors, the door-after-drop
  exception, DoorWatch). Together: 2,104 lines out, 227 in. refcheck stayed unchanged after each, so no hold or
  chain code ran in a default chunk. Suite: 127 passed. A run.py smoke from power-on (4 workers, half-minute chunks)
  ran normal and focused chunks with no leftover processes. Python outside tests: 6,475 lines (from about 19,500).
  Next: one Choice module and rule (choice.py), raced against the plain move.

- **Audit (Dec 11, ~01:30 MST; the B1 race running).** (1) Give up / come back is not in `core`. Checked: it was
  never on mainline. It is parked in ACK (Dec 7 give-up, not adopted; Dec 9 the give-up rule failed offline, 11 of 11
  kills lost), so nothing was lost. B2's "new = a spot not seen with this item set" keeps the come-back trigger.
  (2) In fa3f1b5, a push front's weights count "saves at this place" over the front's rows only, while the pools
  count over all live saves, so it isn't yet one formula. Confirmed in choice.weights. To fix: the archive keeps a
  live count per place, and every draw uses it. The race's A is 747cdd5, the commit just before, on the same seeds,
  and it is graded on rooms and strict gains, not a 0/N count. (3) gen19 did use focused chunks and fading
  (focus_share 0.1, fade_power 1). Both are still in `core` with the stall count, so only chain.py's ammo step went,
  as agreed (ACK (h)). refcheck starts at col11-bottom and never reaches missiles, so later races must include a
  missile-door bed.

- **Reorganization, Phase B step 1: one Choice module and rule, PASS (Dec 11, ~02:30 MST; branch `core`;
  /tmp/b1race on the unit, MARK.txt fixed before launch).** 747cdd5 moves all picking into choice.py (pick, tried,
  weights; the depth push folded in; chains.py deleted); refcheck unchanged. fa3f1b5: a push front draws by the
  same weights as the archive, where it used to take the least-tried save. Race from power-on, 4 workers, 10 minutes,
  seeds 1-8 per arm: median rooms 15.5 (one rule) vs 15.0 (move only), strict gains 32 vs 32 (every run: Morph Ball
  plus pickup-log bytes), saves 225-282K vs 206-277K. Mark (median rooms within 1, gains at least 80%): PASS. Weak
  test: 10 minutes from power-on only reaches the Morph Ball, so it catches only a large loss. cfbe936 (audit fix):
  "saves at this place" is counted over the whole archive for every draw. A front had counted its own rows only.
  A new test fails on the old code and passes now. refcheck unchanged; suite 126 passed.

- **Code review (Dec 11, ~03:00 MST; `core` 5183145..cfbe936).** No confirmed bugs. Archive.saves_at (the per-place
  live count) is right on every path traced: offer counts only after its early exits, retire is guarded, and the
  facts and served rebuilds go through offer. Nothing live refers to anything deleted. To do after Phase B2 (an agent
  is editing the tree now):
  (1) an invariant check that saves_at equals the active saves per place, in the live-vs-rebuilt compare and after
  a retire;
  (2) run.py still has memory_stop_status (MEMORY_STOP/STUCK, checked), but its tests went with chain.py, so
  re-add one;
  (3) README names the deleted autochain.py.
  Noted, not bugs: a push front recomputes its weights on every pick (cheap, since fronts are small), and the push
  draw test only checks "drawn more often" for one seed.

- **Reorganization, Phase B step 2: items are held, not part of the place, PASS (Dec 11, ~05:30 MST; `core`
  5dc80a2..47b1a1f; unit /tmp/b2race, MARK.txt fixed before launch).**
  - A place is the spot. Item bytes are part of what a save holds. Bit-set bytes are listed bit by bit, so `beats`
    compares items as sets; counters (a rise that cleared a bit, like tanks 1->2) compare as numbers (a4eb610).
  - Recontextualization moves into novelty: "new" = a spot not yet seen with this item set (Archive.seen, rebuilt on
    resume). Records and rooms drop items.
  - d5db7e7: push fronts skip saves held out of a focused chunk, as the pools already did.
  - The 16 tests marked "expected to fail" now pass (they came from places merging when the item list changed).
  - Race from power-on, 4 workers, 10 minutes, seeds 1-8: median rooms 16.5 (held) vs 15.5 (before); strict gains
    37 vs 44 (84%); two of 8 runs per arm broke out (C: 64, 45 rooms; D: 49, 53). PASS.
  - Side effect: a byte where taking one item clears another (Metroid's Ice and Wave Beams) is treated as a counter.
  - Old gen19 facts no longer resume (their places hold items). Test saves exported from them need their places
    rewritten, or a start from a raw state.
  - Python outside tests: 6,431 lines. Review to-dos done (47b1a1f): every archive's per-place count is checked
    in the live/served/rebuilt test, and the README is fixed (the memory-stop test still existed).

- **Reorganization, Phase A step 4: grading out of the search loops (Dec 11, ~06:30 MST; `core` 5122b60..d8e8708).**
  journal.py gets save labels from the game profile (no metroid import). Kraid code in the try loop is replaced by a
  generic `GAME.watch(memory) -> {name: number}` hook: each try records each value's low and high, written to
  watch.jsonl, and kraid_race still reports HP per try and kills. grading.py takes save_furthest, the ladder and the
  rooms count (from labels); progress.py is deleted. Grading with no reader is deleted (--mark, red-door scores,
  seen.jsonl, bit_flips.npz). The profile loses progress_key, walls and frontier_rooms. refcheck unchanged; suite
  143 passed. Python outside tests: 6,247 lines (from about 19,500). Next: Strength as its own module, entering
  every pick through choice.weights.

- **Reorganization, Phase B step 4: learned strength in the one choice rule, at the Long Beam door: FAIL (Dec 11,
  ~04:00 MST; `core` ac56d32; unit /tmp/b4race, MARK.txt fixed before launch).**
  - Setup: bed = gen19's save at the Long Beam door room (199 energy, 2 missiles; the door needs 5). 4 workers,
    8 minutes, 12 seeds per arm. S = strength starting from gen19's learner (missiles +8.6, energy +49, learns on);
    R = a fixed random strength through the same within-place reweighting; P = plain.
  - Mark: S gets the Long Beam in 4+ of 12 and beats R with one-sided Fisher p < 0.05.
  - Result: S 1/12, R 1/12, P 1/12 (p = 0.76). FAIL.
  - Autopsy (read-only, /tmp/b4race/autopsy.py and within.py):
    1. **The weights never moved.** The seed carried 3.1M tries and each run added about 106K, so all 12 S runs
       ended with almost the same weights (energy 263: 48.5-49.4, missiles 8.3-8.6). "Learns on" did nothing in
       8 minutes.
    2. **Strength did not steer tries toward missiles.** Share of all tries started from a save holding 5+
       missiles: S 1.1%, R 1.7%, P 1.0% (mean of 12). Every run had such saves (max 5-11 missiles), mostly early.
    3. **Within a place it helps a little.** At places holding a 5+ missile save, the share of later tries there
       that started from one: S median 55%, R 48%, P 42%. But those places got only a few hundred to a few
       thousand of each run's ~106K tries.
  - Reading: strength reorders saves inside a place, but which place gets tried is untouched. Missile-rich saves
    sit at places the search rarely visits, so the reordering barely matters. Energy's weight is about 6x
    missiles' per byte, so inside a place strength mostly sorts by energy.
  - Not changed. Open question for Josh: should strength also decide which place to try (a save 2/3 of the way to
    the frontier holding more beats a weak one at the frontier), and should the carried learner be scaled down so
    a run's own tries can move it?

- **Audit (Dec 11, ~06:50 MST; after the B4 race).**
  1. **Correction to B4's reading:** strength *did* change which place gets tried. choice.weights multiplied by the
     rank share squared, which cuts a place's total weight to about 1/3 whenever its saves hold different supplies.
     So S and R both steered tries away from mixed places, including those with a 5+ missile save. **Fixed:** `core`
     dbd6708, `strength.reorder` keeps each place's total. The test `test_strength_never_changes_how_much_a_place_is_tried`
     fails on the old code and passes now.
  2. B4 did not test online learning: the carried 3.1M tries fixed the weights. And the reward "new map place" only
     follows missiles here after the door opens, which is circular. A fresh learner can't learn it before it succeeds.
  3. B4 was predictable offline: a within-place reorder can only move tries at places holding a rich save, about 1-2%
     of tries. Guard (adopted): every MARK.txt states a ceiling computed from an earlier run before launch.
  4. B2 had little power on gains (2 breakout runs per arm), and it skipped the missile-door bed the last audit asked
     for. Its open risk: a counter in the item set (missile capacity, tanks) that rises many times would make the whole
     map "new" again at each pickup. Offline check suggested: count item-set changes along gen19's main lineage.
  - Next, ranked: (a) read-only autopsy of the 3 runs that got the Long Beam (how they got missiles to the door);
    (b) offline: learn supply weights from differences between saves at the same place; (c) offline replay of a fresh
    learner on the P runs to see whether missiles' weight ever rises. Races only after these.
  - Acting on: 1 (done), 3 (guard), and (a) and the item-set count next (both read-only). (b), (c) and any race wait for
    Josh's answer on the ACK question.

- **Two read-only checks after the Dec 11 audit (B4 runs; unit /tmp/b4race/winners.py, itemsets.py).**
  - **How the 3 Long Beam runs got there.** The door room is map (8,5). Missiles come from the next one or two rooms
    over ((9,5), (10,5)), so the trip back is short. The slow parts are elsewhere:
    - P8 did it all in 0.14M frames: picked up 4 missiles, went back, fired them, done (luck).
    - S4 held 6 missiles one room away at 2.47M frames, then nothing happened for 20M frames until a try carried
      that save back (22.7M). The wall here is choosing to continue from the save that has the missiles.
    - R2 reached the door room with 5 missiles at 7.68M, then took 10.5M frames until the door's 5 shots landed
      (18.2M). The wall here is spending all 5 on the door instead of on enemies.
    So the wall isn't distance. It's (a) picking the missile-holding save among many others, and (b) not wasting
    missiles once at the door.
  - **Does "new = spot not seen with this item set" blow up?** Not this early: 4-10 item sets per run, mostly from
    two counter bytes (4241, 4242). Spot+item set pairs are 1.08-1.25x the number of spots (1.75x in P8, which got
    the Long Beam). Untested mid-game, where pickups are many more.

- **Stocked Long Beam door, old vs new code: no regression (Dec 11, ~11:10 MST; unit /tmp/b5race, MARK.txt fixed
  first).** Bed: gen19's door-room save with 199 energy and 10 missiles. 12 seeds per arm, 4 workers, 13M frames each,
  both on the unit. Old mainline 5183145: Long Beam in 7 of 12 (0.11, 0.12, 0.16, 0.66, 3.35, 6.70, 7.78M). Core
  ac56d32 (plain): 9 of 12 (0.24-8.84M, median 3.67M). One-sided Fisher (old better) p = 0.90: no regression. The old
  code's successes were often very fast (4 under 0.7M); core's are spread out. Dec 10's 9 of 12 for the old code was on
  the thinkpad.

- **Strength changes after Josh's answers (Dec 11; `core` 677ea1d, d2e0ca9, c55cc63).** Josh said yes to: strength
  also picks places; a carried-in learner counts less; and "a door is like a boss, so pushing it should pay back the
  missiles spent".
  - 677ea1d: the learner forgets (each older try counts 1 - 1/50K as much), so a carried-in learner gives way.
  - d2e0ca9 (its message wrongly says "Revert"): strength = room term + supplies, ranked across all saves weighed.
    A room not learned yet gets the learned rooms' mean, so the frontier isn't ranked last.
  - 7d7256a then c55cc63: reward counting new records, tried and reverted. See the replay below.
- **Offline replay of a fresh learner on B4's 12 plain runs: FAILS its mark (unit /tmp/b6replay, MARK.txt fixed
  first).** Each run's ~106K tries in order through a fresh learner (forgetting, room + supplies), two rewards.
  - Records as reward: missiles' weight is negative in 11 of 12 runs (-5.8 to +0.5). Junk records (enemies and the
    like) pay off while missiles are being spent anywhere, so the learner learns "fewer missiles is better". Reverted.
  - New map places only: missiles positive in 12 of 12 (5.3-17.4), but saves holding 5+ missiles rank in the top
    quarter in only 5 of 12 runs (median rank shares 0.27-0.97). Mark (9 of 12 on both) fails.
  - The room term swamps the supplies term. In the 8 runs with saves in the door room, the door-room saves rank about
    0.97 whether they hold 5+ missiles or fewer (both rewards). So across-place strength would mostly send tries to
    the door room, including to saves that can't open the door: the dead-end trap of Dec 9.
  - Not raced. Strength stays a flag.

- **Offline replay 2: supplies ranked within each room: FAILS (Dec 11, ~12:30 MST; unit /tmp/b6replay/MARK2.txt
  fixed first).** Same 12 plain B4 runs and fresh learner, reward = new map places. Saves ranked by supplies times the
  learned weights, among the saves in their room. Saves holding 5+ missiles: median within-room share 0.08-0.82 (>= 0.75
  in 3 of 12; the mark needed 9). In the door room they rank *below* the saves under 5 in 5 of 8 runs (P1: 0.09 vs
  0.62; P5: 0.04 vs 0.48; P6: 0.13 vs 0.52). Only P3 and P8 favor them, by 0.18 and 0.21.
  Reading: missiles' weight is positive, but energy's is larger, and stocked saves at the door often have less energy
  (they fought on the way back). One weight per byte for the whole map can't say "missiles matter at this door". That
  needs supplies weighed differently per room (sparse data), or a progress signal at the door itself (the door
  counter: see records).
- **Records history (research summary, Dec 11).** About 15 filters for real vs junk records since Nov 25. Most were
  judged by racing on one or two beds; several looked good there and failed on new starts (unusual sprite rooms 4/8
  then 0/5; distinct values ranks Kraid 1st offline and 460,881st in gen19; pushable-v3 4/4 tuned on its bed, v4
  held-out fails). The per-worker gate also lost 94-100% of Kraid's real HP drops (Dec 6). There is no labeled set of
  real vs junk records. Josh's three cues (moved by the player's input, unusual across rooms, a push that finishes)
  were never tested together, and "the push finishes" was never tested as stated.

- **Records answer key, first scores (Dec 11, ~14:00 MST; unit /tmp/recordkey, KEY.txt fixed before scoring).**
  Every record measure (room as the run keys it, byte) in 76 runs, labeled real (Kraid's HP 1035 in his room; the red
  door's 927 at hit values 1-4 in the Long Beam door room) or junk. Extracted by extract.py; gen19 still extracting.
  - **Detection mostly keeps the real events.** All 16 Kraid-ladder runs kept Kraid HP records within 0.1M frames. Of
    the 16 stocked-door runs that opened the door, 12 kept a real door record before or at the opening, 3 only after,
    1 never. (My first reading from one run, that detection drops them, was wrong.)
  - **Ranking is the problem.** Each run has 3,500-10,000 measures by its end. Rank of the real measure, by today's
    attention (records the measure has set): Kraid 1-125 (median about 25; these runs start in his room), the door
    79-4,243 (median about 850). The door's counter only has 5 values, so it can't set many records.
  - **"The push pays off" (cheap version) fails:** a measure's records lead to a new map place within 3 generations
    more often than other saves in the same room. It ranks the real measures worse than the baseline in nearly every
    run (door 125-6,401, Kraid 4-6,048). Kraid was never killed in these runs, so nothing paid off yet; a push's
    payoff can only be seen after it finishes.
  - Next: score the other cues on the same key (unusual across rooms; moved by the player's input, by replay), and
    "pushing this kind of counter paid off elsewhere" (learned across rooms).
- **Records answer key, more signs (Dec 11, ~15:00 MST; unit /tmp/recordkey, score.py; ranks at run end).**
  - Unusual across rooms, "distinct values here vs the same byte elsewhere": Kraid in the top 15 in 12 of 16 runs
    (1-150), but the door 749-5,838. The door's counter has 4 values, so it never looks unusual.
  - "Few rooms" (the byte sets records in few rooms): Kraid 870-3,474, door 13-801. Bad for both.
  - "Moves when something is spent" (a kept byte dropped on the tries that set the measure's records, more than on
    other saves in that room; best byte): alone, door 647-1,704 and Kraid 1,843-4,055. Times records: door 127-3,551
    (median about 300, against about 850 for records alone), Kraid 12-112.
  - "Paid off somewhere else" can't start by itself (Josh): the first door or boss has nothing earlier to learn from.
  - Reading: no facts-level sign puts the door near the top. One save spans a whole try, so "dropped since the parent"
    mixes the door's missiles with everything else the try did (energy lost to enemies, other counters). The door's
    signature is at the frame level: a fire press, a missile drop and a counter step within a few frames, 5 times,
    then a big change. Next: replay the record tries frame by frame (deterministic from save tails) and score that.

- **Audit (Dec 11, ~12:50 MST; b7race and the try-prediction check running).**
  1. **b7race frames confound, confirmed and fixed.** Seeds 15-18 of both arms stopped at 24-26M of 30M frames under the
     12-minute cap while my prediction job used 3-4 cores. Stopped that job; grade.py now fails on a short run; seeds
     15-18 of both arms rerun after the main race (rerun.sh). Guard: no heavy offline jobs during a race.
  2. **The hoarded score may mostly mean "deep".** Counters that only rise (4232, 4240: thousands of rises, no falls)
     are among its ~165 entries, so it may rank saves by how far down their lineage they are, with missiles about
     1/165. A win for H wouldn't show that rich saves help. Check after the race (offline): correlate the score with
     generation. If high, the follow-up needs a missiles-only arm and a pure-depth arm.
  3. **The prediction check's mark is worded wrongly.** (a) It requires save->place->room sharing (2) to beat save-only
     (1). On the 12 B4 plain runs finished, (2) loses on log loss in all 12 but wins on AUC in all 12: my sharing
     chain is overconfident (each try counts at all three levels), a bug and not evidence. (b) It compares the full
     model (3) to (2), but (3) also recalibrates. The fair comparison is (3) against the same model without supplies
     ("history"). So far: better in 10 of 12 by only 0.0002-0.007 nats, and on door-room tries in 5 of 12. Honest
     reading so far: what a save holds adds almost nothing over its try history. (c) The test can't show whether
     supplies open the door: the door opened in ~1 of 12 of these runs, and a one-try target can't credit a fetch trip.
  4. **Records answer key:** ranks need average ranks for ties (the door counter sits in big tie blocks); report every
     real measure's rank, not the best 2; rank at run end can't show attention would have caused the event.
  5. **Bookkeeping:** I overwrote the replay mark with the prediction mark (restored; the prediction mark is
     MARK-predict.txt). Guard adopted: marks are chmod 444 once written, one file per experiment.
  - Next steps it suggests: add today's choice weight as a predictor (if it ranks like "history", sampling by one-step
    chance mostly re-derives count-based novelty); add a multi-step target (a descendant within k tries finds a new
    place); then race sampling with fixed sharing, scored on new map places per M frames (more power than door yes/no).
  - Acting on: 1, 5 (done); 2, 3 and 4 after the race, offline.

- **Code review (Dec 11, ~13:40 MST; `core` cfbe936..eb3b7c4). Fixed in e3f7748**; refcheck unchanged (refA 215 saves
  9d6fd54362d6657a), suite 158 passed, the new tests fail on the old code.
  1. Strength scaled item bits by 255, but a held bit reads as its own value, so a low bit (Bombs) was a 1/255
     feature the ridge crushed (a synthetic check: bit 1 learned 0.035, bit 128 0.30 for the same effect). Now an
     amount is over its entry's mask (hoard.mask, shared with explorers.supplies).
  2. checks/rebase_seed.py left `remembered` at 0, so a carried-in learner got almost no ridge. Fixed.
  3. The learner's "last kept save" was the last place first found in the try, not the save kept latest. Fixed.
  4. strength.shares raised on empty input. Fixed (nothing called it empty yet).
  - None of these touches b7race's arms: Hoarded scales by the most held, and the learner isn't used there.
  - Not fixed, written down: (a) if an item byte's spelling changes mid-run (bits become a counter), every place
    counts as new again; needs a test and a decision. (b) grading.py imports metroid and bench.WALLS directly, so
    a second game would be graded as Metroid; should go through the game profile. (c) a passed `--stop-when` can be
    rewritten by later saves in the same try. (d) d2e0ca9's message says "Revert" but is the across-places change.

- **"Mostly favor saves with high resources" (--strength-hoarded) at the 2-missile Long Beam door: FAILS its mark, but
  carries missiles to the door (Dec 11, ~14:20 MST; unit /tmp/b7race, MARK.txt fixed first; core eb3b7c4).** 12 seeds
  per arm, 30M frames each (seeds 15-18 of both arms rerun at full frames after an offline job slowed them; grade.py
  now fails on a short run).
  - Long Beam: hoarded 1 of 12 (seed 19, 4.83M), plain 0 of 12. One-sided Fisher p = 0.5. FAIL.
  - Reported, as the mark listed: saves with 5+ missiles appeared sooner (median ~2.6M frames vs ~8.5M) and got
    more tries (median 1.6% vs 0.4%, up to 29%). **Stocked saves reached the door room in 11 of 12 hoarded runs vs 4
    of 12 plain** (plain's mostly after 27M frames), and right up to the door: within 1-15 px of the start save's
    spot (which is at the door) in 11 runs.
  - The gap is attention once there: tries from stocked saves within 64 px of the door were 0-70 per run (median
    about 9). B5's 10-missile start at the door opened it in 9 of 12, the fastest at 0.24M frames (~800 tries), so
    opening takes roughly hundreds of tries from a stocked spot at the door, not tens.
  - The score tracks depth (rank correlation with generation 0.0-0.76, median ~0.5) more than missiles (median ~0.3),
    as the audit warned. So "rich" here is partly "deep".
  - Reading: Josh's idea works for the carrying half of the door. What's missing is staying on the stocked save at the
    door long enough. That's what "sample by each save's chance of finding new" should do if the chance can be
    estimated for a fresh save; the prediction check (running) tests whether it can.

- **Try-chance prediction, round 2 (Dec 11, ~15:30 MST; unit /tmp/b6replay/predict2.py, MARK-predict2.txt fixed
  first; B4's 12 plain runs, scored on each run's second half).** Josh's direction: a save's worth is its chance of
  finding somewhere new.
  - Q3, does a learned chance rank saves better than today's choice weight? **Yes, 12 of 12.** AUC for "this try
    finds a new place": history model 0.71-0.76, today's weight 0.59-0.69. For "the save's family finds one within
    2M frames": 0.68-0.74 vs 0.50-0.62. On saves never tried before, today's weight is no better than a coin
    (0.40-0.54).
  - Q1, does sharing evidence (room -> place -> save) help on never-tried saves? By log loss, 8 of 12 (the mark
    needed 9): FAIL, narrowly. By AUC it wins 12 of 12 (0.56-0.60 vs 0.49-0.53).
  - Q2, does what a save holds help beyond its history (family target)? By log loss 8 of 12, and the average is
    wrecked by two unstable fits (P-1 +0.23, P-9 +0.07 nats; overflow warnings): FAIL. But on never-tried saves the
    supplies model ranks better in 12 of 12 (AUC +0.01 to +0.05, one-try target). Supplies matter most where there's
    no history, which is where a stocked save at the door sits.
  - Reading: the learned chance is clearly better than today's hand-made weight. The supplies fit needs regularizing
    before trusting its log loss. Never-tried saves are hard to predict for everyone (AUC ~0.6): that's where
    optimism (Josh: "assume the best") has to carry the weight.
- **Cleanup item 1 of the first-principles review (core 2511a9e and bd7763d):** deleted storage.py, checkpoints.py,
  playthrough's checkpoint replay, routes.visit_buttons, the dead chain_steps/chain_reached/floors tables, acquisitions'
  counts/ammo columns and Archive.records_total. refcheck unchanged; suite passes.
- **Cleanup items 2 and 3 of the first-principles review (core 3e23bc6, 74dbeb0).** Both archive rebuilds (facts and
  compaction) now end in one `reoffer`. Progress detection left the try loop: `Records` (per-worker record counts, was
  three module globals), `Pickups` (rises, freezes, jingles), `ItemsInPlay`, `beaten_at_end`, and one
  `keep_unless_beaten` for the twice-written rival check. refcheck unchanged after each; suite 159 passed.

- **Commit to improvements (--push-better) at the 2-missile Long Beam door: FAILS its mark, best door result on this
  bed so far (Dec 11, ~17:00 MST; unit /tmp/b8race, MARK.txt fixed first; core f76c743).** A save that got better at a
  known place starts or feeds a push, as a new place does. 12 seeds per arm, 30M frames each, all reached full frames.
  - Long Beam: push-better 3 of 12 (1.11M, 1.36M, 3.39M frames), plain 0 of 12. One-sided Fisher p = 0.11. The mark
    needed 5 and p < 0.05: FAIL. (This bed so far: plain 0/12 and 1/12, learned strength 1/12, random 1/12, hoarded 1/12.)
  - Stocked saves (5+ missiles) within 64 px of the door: in 10 of 12 push-better runs vs 4 of 12 plain. Tries from them
    0-224 per run, all from pushes (median ~50; plain 0-27). The 3 wins had 212, 95 and 52; two runs with 172 and 224
    didn't open it.
  - Reading: committing to improvements does what Josh's "favor rich saves" did for carrying (stocked saves reach the
    door) and also stays there (tens to hundreds of tries instead of ~9). Opening still takes luck after that: ~200
    tries from stocked saves at the door isn't always enough. Josh's bar is "a reasonable time", so the next test is
    time to the Long Beam over longer capped runs, not 8-minute yes/no.

- **Value from full RAM, offline harness round 1: FAILS its mark, with two confounds (Dec 11, ~19:00 MST; thinkpad
  /tmp/harness.py, /tmp/MARK.txt fixed first).** Josh's chosen design: one value per save = expected future discoveries,
  learned from full RAM (bitter lesson), optimism from a bootstrapped ensemble's disagreement.
  - Data: 8 runs where the Long Beam was taken late (b4 R-2, S-4; b5 C-7, C-12, C-15, C-16, O-5, O-13). RAM for every
    try start rebuilt by replaying stored button routes (ram_replay.py); checked byte for byte, 100-200 of 100-200
    match in every run.
  - Q1 (Spearman with future discoveries, last 20% of tries before the cut): history model 0.21-0.39; RAM weighted
    sum -0.06 to 0.28; one-hidden-layer network -0.05 to 0.30. RAM lost in all 8; the network no better than linear.
  - Q2 (rank of stocked saves at the door just before it opened): 0.27-0.84, mostly 0.3-0.5 (0.5 = no preference);
    optimism (mean + ensemble std) changed it by < 0.05. Mark needed 0.9. FAIL.
  - Confounds: (1) the target, a save family's finds within 2M frames, mostly measures how much the family was tried
    afterwards, which history sees and RAM doesn't. (2) In the 6 b5 runs every save near the door starts stocked
    (10 missiles), so Q2 can't separate them; the two 2-missile runs gave 0.51 and 0.31.
  - What holds: ensemble disagreement did not single out stocked saves at the door in any run. First evidence for
    Josh's worry that online learning alone won't find the first door.
  - Next: round 2 with a per-try target (this try finds a new place; finds per try of the family), Q2 on 2-missile
    starts only, bytes as categories. If it still fails, test priors (hoarding) in the same harness.

- **Favor-rich + commit-to-improvements together at the 2-missile Long Beam door: PASS (Dec 11, ~19:30 MST; unit
  /tmp/b9race, MARK.txt fixed first; core f76c743).** Arms: --strength-hoarded --push-better (X) vs --push-better (B),
  12 fresh seeds each, 30M frames, all reached full frames.
  - Long Beam: X 7 of 12 (0.67, 1.33, 1.46, 1.88, 2.02, 13.50, 17.54M frames); B 2 of 12 (14.64, 29.22M). One-sided
    Fisher p = 0.045 (mark: p < 0.10). PASS. Close to the 9/12 of runs that start at the door with 10 missiles.
  - Reading: the two halves add up. Favor-rich carries stocked saves to the door (b7: 11/12 runs), commit-to-improvements
    keeps trying them (b8: 50-224 tries). Crude as favor-rich is (an unweighted sum over ~165 noisy entries, partly
    depth), it was enough. I had suggested stopping this race; that would have been wrong.
  - Agrees with the value harness round 1: learning alone didn't single out stocked door saves; a hoarding-style prior
    plus commitment does. Supports Josh's "one value with priors" design.
  - Caveats: one door, one start, 12 seeds; the depth part of the score may do some of the work; untested from power-on.

- **Value from full RAM, offline harness round 2: FAILS, and the test was fair (Dec 11, ~21:00 MST; thinkpad
  /tmp/harness2.py, /tmp/MARK2.txt fixed first).** Round 1's confounds fixed: target per try (did this try keep a new
  map place), 2-missile door starts only (b4 R-2, S-4; b7 H-19; b8 B-30, B-32, B-34), bytes as categories (one weight
  per (byte, value) pair, hashed), ensembles of 8 on bootstrapped halves.
  - Q1 (held-out AUC): RAM ties or slightly beats try history in the 3 short runs (0.71-0.73 vs 0.68-0.72) and loses in
    the 3 long ones (0.52-0.62 vs 0.69-0.70): 3 of 6, mark 4. FAIL, narrowly. The 64-unit network was no better than
    the weighted sum.
  - Q2 (rank of stocked saves within 64 px of the door, just before it opened): 0.25-0.76, below 0.5 in 4 of 6;
    optimism (mean + ensemble std) changed nothing. Mark 0.9. FAIL.
  - Reading: from the run's own tries the learner is right: the door room is explored, so tries there (stocked or not)
    almost never find a new place until the first opening. A big payoff that has never happened is invisible to
    anything learned only from the run's past. Online learning can't find the first door; a prior has to (Josh's worry,
    Dec 11). Favor-rich is such a prior (it ranked stocked saves ~0.6-0.8 on similar data, b7 check), and
    commit-to-improvements supplies the patience: the record pair (7/12).
  - For the design: "one learner + priors" stands, but the prior carries first-time breakthroughs and learning refines
    afterwards. The b10 race (crude vs handcrafted vs depth favor-rich) is in effect choosing the prior.
- Result (b10race, graded 2026-12-11): **Neither** call fired. Long Beam: C (crude) 3/12, H (handcrafted) 4/12,
  D (depth placebo) 1/12. Fisher H>C p=0.50, C>H p=0.81, D>H p=0.98. Times: C 0.34-2.47M, H 1.00-2.70M, D 3.33M.
  - The record shrank: C got 7/12 in b9 but 3/12 here (same code path, new seeds). Pooled C 10/24 vs push-better
    alone 5/24 is p=0.11, so favor-rich's added value over push-better is now not significant. b9's 7/12 was partly luck.
  - Door autopsy (stocked = >=5 missiles, within 64 px of the door; tries from those, whole run): median tries C ~140,
    H ~280, D ~20 (3 D runs never had a stocked door save). Handcrafting doubles door attention but not door wins
    (H57 581 tries, H59 403, no beam). Depth favor is worse than either: it ranks long routes, not supplies.
  - So no hidden signal to explain: the crude sum isn't better than missiles+energy. The bottleneck has moved from
    "get stocked saves to the door" (solved by H: 12/12 runs, hundreds of tries) to "what a try from there does":
    hundreds of random-input tries open the door only sometimes.
- Correction (same day, offline on b10): the "bottleneck moved past the door" line above is wrong. Runs that ever
  entered the room past the door (map 7,5): C 4/12, H 6/12, D 1/12; of those 11, 8 got the beam. The door is still the
  wall. The door-try counts above were whole-run, mostly after the door had already opened. Every first entry came
  from a door-room save holding 5-10 missiles that spent them all.
- Why weights don't matter (Josh): not because the two score the same. Crude and handmade rank a run's saves almost
  unrelated (Spearman -0.24..0.48, top-10% overlap 0.00-0.45; crude barely tracks missiles). Since favor uses only rank
  order, they pick different saves, yet win about equally. Race b11 (random favor vs no favor, same seeds) tests whether
  favor-rich helps through supplies at all.
- Door tries in b10 runs that never opened it (C-49/52/56, H-52/55, D-50/55): stocked saves within 64 px of the door
  got only 4-224 tries over the whole 30M frames (vs 400-1300 in the runs that did open it, most made after opening).
  Kept saves from door-room tries rarely show 5+ missiles spent (0-7 per run), and none of those went through. So
  the misses are too few door tries from stocked saves, plus random inputs rarely spending all missiles on the door.
- Result (b11race, 2026-12-11, same seeds 49-60 as b10, all --push-better): random favor R 1/12 (0.53M), no favor P
  1/12 (13.71M). Fixed calls: favor-rich (X+C+H 14/36) beats R, p=0.047 Fisher, so **supplies matter**. Same-seed only
  (C+H 7/24) vs R: p=0.16, not shown. Added after launch, time-to-Long-Beam log-rank: X+C+H > R p=0.043, X+C+H >
  all commit-only P+B p=0.009, R > P p=0.50. Random favor = no favor: concentration alone isn't the benefit.
  - Through the door (entered map 7,5): R 4/12 but only 1 got the beam; P 1/12 (got it); favor-rich C+H 10/24 through,
    8 of those got it. Small numbers (8/10 vs 1/4, ~p 0.06), but a lead: favor-rich may help most after the door
    (keeping energy for the item room), something both weightings share.
- Past-door autopsy (b10/b11, all 15 runs that entered map 7,5): energy is not it. Deaths past the door: 0 in 13 runs
  (H-50 42, C-51 2). What differs is tries from past-door saves after entry: misses 1-48 (H-57 469), wins mostly
  80-3600. After the first visit the run almost never returns (<=0.1% of the ~105K later tries).
  - Why: with --push-better, 99.9% of all tries are push tries (pools ran 80-170 of ~110K tries per run). "Better"
    finds keep refilling pushes, so pushes never end and the breadth pool never gets a turn. Ground is tried only
    while a worker's push front is on it; when the front moves on, it's abandoned for good. So these runs are pure
    depth with no coming back (core idea "give up / come back" is missing). Push-better without favor (P) is the
    same: 1/12 here. Favor-rich changes which saves inside a front get the tries.
- **Audit (Dec 11, ~18:50 MST; after b11 and the past-door autopsy).** Top points, and what I'm doing about them:
  1. "Supplies matter" (b11) is not supported. Only the pooled 14/36 passed (p=0.047). That pool includes b9's 7/12,
     the result that started this line (winner's curse) and a different commit. Same-seed 7/24 vs R: p=0.16. Getting
     through the door: favor 10/24 vs R 4/12 (p=0.46), no difference. The gap is all after the door (8/10 vs 1/4,
     p=0.095, a split picked after looking). **Accepted:** the b11 entry above is withdrawn as a verdict. What b11 shows:
     favor-rich does not open the door better than a random reshuffle. Every MARK now names exactly one comparison,
     on fresh data only.
  2. The R placebo may bury fresh saves (fixed hash, rank share squared). **Checked offline:** it doesn't for past-door
     saves. Median favor weight is 0.21-0.28 vs 0.25 for all saves (R-49/51/54/60), so R's poor after-door showing isn't
     this. A shuffled-real-strength placebo is still the better design next time.
  3. "Push-better is the broken part" overstates it. Plain runs are already 75-95% push tries, and push-better is what
     made the door work (b8). What's missing in both is a way back after a push ends. **Accepted.**
  4. Log-rank was added after launch and run on pooled arms with mixed commits: exploratory only, not confirmation.
     Seeds aren't true pairs. **Accepted;** log-rank is the primary call from the next MARK on.
  5. Harness round 3: the "unseen pairs" comparison is circular (the group holds a never-seen value by definition).
     Groups are small or empty, and R-2 crashed. **Accepted:** add a negative control (a fresh value in an irrelevant
     byte like a timer) before any verdict.
  6. Next test (expensive): pushes refilled only by new places, plus a way back to fronts that ended; one named
     comparison; a shuffled-strength placebo. Waiting on Josh.
- **Value harness round 3 (thinkpad /tmp/MARK3.txt, harness3.py): FAIL.** Question: does ensemble disagreement point
  at saves that just got a new item (Long Beam) and went back to old rooms? Value check passed: those saves found new
  places more often in 9 of 10 scored runs, so they are worth favoring. MLP disagreement ranked them >= 0.8 in only 2
  of 8 runs with a group (C-7 0.85, C-15 0.93 on 2 saves); others 0.02-0.67. B-30 and B-32 had no group. b4 R-2 and
  S-4 died with no output (likely the 8G cap on the two largest files). They can't change the verdict (needs 8 of 12).
  "Unseen pairs" counting looked better (0.75-0.95 in 5 runs), but the audit is right that it's circular.
  Read: ensemble disagreement on hashed RAM pairs is not a usable "new in a way that matters" signal as built.

- **Audit (Dec 12, ~00:50 MST; m1race batch 1 running).** Top points, and what I'm doing about them:
  (1) Learned value replaces the hand weights instead of nudging them: value/mean spans 0.05 to ~4.5, so most saves
  sit at the floor (checked: V2's latest fit 10/50/90% = 0, 0, 0.29). Act after the race: soften (scale^a, or pull toward 1
  where unsure), compared in short forks against a shuffled-scale placebo (audit's #6, also asked for last audit).
  (2) Real bias: finds kept past the 50K window have no matching misses from that era, so old ground looks rich.
  Act after the race: keep a random sample of all old tries (or weight old finds by the real find rate), with a test that
  an exhausted region with old finds doesn't outrank a fresh one.
  (3) The target counts a room again under every new item set; the score counts distinct rooms. Check offline after the
  race what share of new places were repeats.
  (4) m1race's room score mostly records whether a seed got stuck early (~95-101 rooms for every arm that broke out); it
  can't answer "does it get farther". V can't do a full run yet: V1 hit the memory stop (checked: 6.1 GB, limit 5.9, at
  about 212M frames, so it still grades), and the value is lost on a facts resume. Needed before any long run.
  (5) The two voided launches were fair (stopped on memory/time bugs, not results); no more voids, grade as written.
  Not acting on: nothing dropped; all of the above wait for the race to finish so m1race's code stays fixed.

- **Code review (Dec 12, ~01:10 MST; `core` e3f7748..3e69891). Fixed in ca0b180.** (1) Confirmed bug: a value fit whose
  targets are all zero (a fresh Value whose first 5,000 tries find nothing: after a facts resume, in a fork, or in a
  stall) made Tweedie trees predict nan; the model was kept, every later fit failed on it, and every remembered save
  dropped out of choice. Reproduced with the reviewer's probe; now skipped with a finiteness assert, plus a test. m1race
  was not hit (checked: no nan in any V run's metrics; no V run restarted). Refcheck not rerun: it doesn't use --value.
  (2) Saves the Value never saw scale at 1, ~20x a typical remembered save, so after a resume untouched old saves win.
  Left for the post-race rework with the audit's softening and "keep the value across resumes". (3) Slot growth can
  briefly hold old + new arrays while a fit holds the old one (up to ~3x): part of the V memory work. (4) --push-better
  contradicts the Push docstring (better visits refill patience); flag is unused in m1race; note only. Quality notes
  (Pickups writes a module global, --strength-handmade silently falls back) left for the reorg.

- **Value target vs re-walks (Dec 12 ~02:00, audit point 3; m1race batch 1 facts, up to 200M frames).** "New" counts a
  (place, item set) pair, so a place seen again with a new item counts again. Sum of tries' new outcomes over distinct
  places (map + record) seen: P1 1.76, G1 1.69, V1 1.46, P2 1.17, V2 1.16, G2 1.63. So at most ~30-40% of "new" outcomes
  are repeats (the tries table doesn't split map from record, and record improvements also count), not "mostly" as the
  audit guessed. Note a map place is a scroll position (~12K per broken-out run vs ~100 rooms), so the target already
  rewards fine-grained progress; the room score is coarse. (A first try counting saves at old places gave 96-99%: wrong,
  the archive keeps many saves per place.)

- **Stuck-at-start autopsy (Dec 12 ~02:20; m1race batch 1 facts; scratchpad m1/breakout.py, shaft.py).** "Stuck at 19
  rooms" is not a missed exit: it is a slow climb of the first vertical shaft (area 0, map x=11, y 15 up to 2). Every
  run climbs it; the fast ones go 6 screens in ~10M frames (G1 y12->6 in 13-27M, G2 19-23M, V1 10-22M), the stuck
  ones take tens of millions of frames per screen (P2 y11->6 in 44-247M, V2 y11->7 in 24-159M, P1 in between). The
  stuck runs spent 75-77% of their tries starting in the start corridor (y=14, x<11), fully explored long before, vs
  25-40% for the fast ones; shaft tries 11-23% everywhere. V2 tried the frontier room (11,7) in 0.45% of its tries.
  Read: the weak spot is choice spending tries on old, finished ground while a frontier sits one screen away, and once
  a run falls into that it stays. Neither the hand weights nor the learned value (V2) pulled tries to the frontier.
  This is what pushes (depth) fix when they catch it, and what any value or prior must get right first.

- **m1race graded (Dec 12 ~03:20; MARK.txt + MARK2/3, code 3e69891). PRIMARY V > G: FAIL.** Map rooms by 200M frames:
  G 91, 94, 42, 91 (mean 80); P 96, 19, 88, 87 (72); V 88, 19, 19, and V4 stopped on memory at 163M frames with 91
  rooms (so at most 91; mean at most 54). grade.py's assert fired on V4 as MARK2 said it would; reported, not fixed up.
  No permutation needed: even V4's best case leaves V's mean far under G's. Secondary: V under P; P vs G no difference.
  Getting stuck in the first shaft (19-42 rooms) hit G 1/4, P 1/4, V 2/4. Shaft times (batch 2, shaft.py): every run
  climbs eventually; tries from the start corridor 37-69%. V is also slower per frame (V1/V4 stopped on memory; V
  made 163-274M frames in 2h vs 322-346M for G/P). Read: learned value as built at 3e69891 (lopsided scales, biased
  old finds) hurt. Fixes since (6b54373 reservoir sample, cde98c7 softened scales + median for unseen, 9868eeb shuffled
  placebo) go to m2race (V vs P vs placebo S, time to 40 rooms, log-rank).

- **m2race graded (Dec 12 ~07:20; /tmp/m2race MARK.txt, code 9868eeb, 65 min per run). PRIMARY V sooner than P: FAIL
  (log-rank z 0.07, p 0.47).** Frames to the 40th map room (M; censored runs at their last frame): V 33, 114, 119 hit;
  138, 149, 171 censored. S (placebo) 110, 110, 138, 164 hit; 157, 174 censored. P 119, 122, 132 hit; 138, 171
  censored, and P4 crashed at launch (go_explore's disk-size check stat'ed a file in V4's run folder while it was being
  moved: a race between runs sharing runs/), counted censored at 0 as MARK says. V vs S p 0.58, S vs P p 0.51. V4 is
  the one big outlier (40 rooms by 33M, 99 rooms, then stopped on memory at a 7.2 GB peak). grade.py crashed on P4's
  empty facts (corridor share None); fixed to read 0, nothing else changed.
  Stuck in the first shaft (18-19 rooms at the end): V 3/6, S 2/6, P 2/5. That rate, not the arm, decides the score.
- **Why the stuck runs stay stuck (m2race facts; scratchpad m2/where.py, frontier.py, newness.py, topsaves.py).**
  1. Nothing pays anywhere. Second half of V1: 32 new map places from the start corridor and 5 from the shaft, from
     ~280K tries. The learned value's last fits in stuck runs saw ~60 finds in 70K tries and spread [0, 0, 0.01] of the
     mean: there was no signal to learn, so it can't move tries to the frontier.
  2. The corridor holds most of the ground: ~8K live map places (scroll position x item set) of ~12K, so choice,
     which splits a place's weight over its saves, still sends it 82-89% of tries. (Its saves keep growing too, 236K
     re-saves of known places in V1's second half, but choice divides those out.)
  3. The wall is one step: shaft room y7 -> y6. Stuck V1 reached y7 at 23M and never left; runs that broke out took
     up to 60M frames at that step. Probe (checks.tries_check, 2000 tries x 400 steps from saves): V1's highest y7
     saves are doomed (energy 1: 100% die); the best y7 saves of runs that broke out (energy 10-24) still reach y6 in
     0-0.1% of single tries and die in 9-60%. From y8, V1's energy-1 save reached y7 24% of the time. Stuck runs reached
     y7 with energy 1-3; broken-out ones with 10-24.
  Read: the stall is a hard multi-try climb at y7 where most tries die, made worse when the run's saves there are near
  death. Which save to pick matters less than: keeping healthy saves at the frontier, and tries that make small
  progress inside the room. A value trained only on new map places can't help while nothing new is found. No long run
  launched: nothing earned it.

- **Audit (Dec 12, ~08:00 MST; after m2race and its autopsy).** Top points, and what I'm doing about them:
  1. The autopsy missed choice causes. (a) Fade + re-stamping: a replacing save takes the current generation, so
     corridor re-saves look new. Checked (scratchpad m2/fade.py): stuck runs had only 0-1 stalls, so fade moves the
     corridor's weight share by a few points at most (V1 48% -> 57%). Minor. (b) Focused chunks pick the rooms with
     the latest new map place, which late in a stuck run are corridor rooms (32 corridor finds vs 5 shaft in V1's 2nd
     half). Not yet measured. Note place-splitting alone gives the corridor ~50% of weight, yet it got 82-89% of tries,
     so something else multiplies it: focus is the top suspect, then times_chosen/records/value.
  2. "Value has no signal" is too strong: a spread of [0, 0, 0.01] means a few saves hold nearly all the value, and
     its ~60 finds were mostly corridor, so V may have pulled tries to the corridor (V stuck 3/6). To check: refit on
     V1's last tries offline, list rooms of the top-scaled saves.
  3. The energy story rests on V1 and a probe with no positive control; tries_check's hold styles aren't the
     explorer's. To check: poke energy up/down in a y7 save (diagnostic only) and probe from the real parent of each
     run's first y6 find.
  4. m2race ran with --depth 0 (pushes off), the setting without the known fix for this wall, and 6 seeds can't beat
     a ~40% stuck coin flip. Suggests a y7-wall bench instead: forks from a stuck archive at ~25M frames, 12 x 15 min,
     score reached y6; arms as-is / depth 1 / no fade / no focus / V vs P, and per-room weight split (one line in
     weights()) as a challenge to the value direction.
  5. Guards: pre-launch memory projection for V (V4 hit the memory stop again; value still lost on resume), dry-run
     grade.py on empty/crashed facts, autopsies loop over all runs, probes ship with a positive control.
  Acted on: stale comment at go_explore.py:178 fixed (core); fade checked (minor). Next: the offline focus/value/
  positive-control checks, then the y7-wall bench, which I'd adopt over more power-on races.

- **Audit follow-up checks (Dec 12 ~08:40; m2race facts; scratchpad m2/chunks.py, parentsave.py, refit.py).**
  1. Focus aims stuck runs at the corridor: CONFIRMED. Chunks alternate normal/focused (c00, f00, ...). V1's focused
     chunks started 91%, 93%, 98% of tries in the corridor and 0.0% in shaft y<=8; its normal chunks 76-78% and
     0.7-2.5%. P3 and S4 the same pattern (focused 62-97% corridor, 0.0% shaft top). The focus picks rooms by latest
     new map place, and in a stuck run the rare finds come from the corridor, so half the run's time never reaches the
     frontier. P1 broke out in a late chunk once focus moved (corridor 31%, then 4%).
  2. The value pulling tries to the corridor: NOT SUPPORTED at run end. Refit offline (race's value.py, 4 fits on the
     last 50K tries, a place counted new only at its first save): stuck V1/V3 had 3-4 finds, so every save sits at
     the floor scale (0.22) and value weight share = save share. So "no signal" holds for the end of stuck runs. In
     V6 (broke out) the value put 99.8% of its top 1% on new rooms past the shaft: it points at the frontier when there
     is one. (My first refit counted re-finds as new and showed a corridor tilt: wrong count, discarded.)
  3. Probe positive control: FAILED, so the probe can't judge the y7 step. From the nearest stored ancestor of each
     broken-out run's first y6 save (P1 4 saves back, S2 6, V6 15), single tries reach y6 in 0-0.1%. The climb is a
     chain of saves, so one-try odds say nothing about whether a stuck run's saves are "worse". What stands: V1's top
     y7 save at energy 1 dies in 100% of tries.
  Read: the clearest fixable cause is focus starving the frontier during a stall. Next: the y7-wall bench (forks
  from a stuck archive), with arms as-is vs no focus vs depth 1, before any more value work.

- **m3bench, the y7-wall fork bench (Dec 12, graded ~now; /tmp/m3bench MARK.txt, core a8cd135).** 36 forks from the
  stuck V1 archive (19 rooms, stuck at y7), 30M frames each, 12 seeds per arm (plain depth 0, focus, depth 1).
  Result: 0/36 through, and every fork's ladder was 0 (no fork climbed even 16 px above the snapshot's top).
  Call 1 (focus starves): no difference, p 1.0. Call 2 (pushes help): no, p 1.0. By the plan: "neither", so look at
  the tries themselves (deaths, energy), not at choice.
  Caveat: this is a floor result, not evidence that focus and pushes don't matter. 1.08B frames from this archive never
  climbed, while fresh m2race runs broke through in ~110-130M. The bench had no positive control (a snapshot that is
  known to climb), so it could not have told the arms apart. The plainest read: this archive itself is a dead end
  (its top y7 save is at energy 1 and dies on every try, see above), which fits "the wall is in the tries".
  Next: a positive-control snapshot (a broken-out run a few saves before its first y6 save) before any rerun, and look
  at energy/deaths at the y7 frontier. Focus is already removed (core db17218) at Josh's call, apart from this bench.

- **What one-number's value counts as a find (Dec 12 ~11:00, offline, m2race facts; scratchpad m2/moving.py).** The
  value now counts a new record when its measure is clearly moving (more than 2x the average measure's records, the
  pruning rule). Replayed over V1, V6 and P1's new saves in order: 49-66% of new records would count (23-25K per run),
  against ~220-260K new map saves, so records are about a tenth of the finds: not drowning the map. The rule is loose:
  the busiest counted measures include likely junk (byte 1573 in the start room, 761-1905 records). Kraid's HP byte
  would count. If m4race or km4 shows records soaking up tries, tightening this rule is the first fix.

- **km4: the one-number code still fights Kraid (Dec 12 ~11:47; thinkpad /tmp/km4 MARK.txt).** From the stocked
  Kraid save (299 energy, 2 tanks, Long Beam, 15 missiles), 8 seeds x 6 min x 4 workers per arm. Lowest real Kraid HP:
  O (9868eeb, records pool + productivity + value on map places) [36, 11, 47, 45, 62, 32, 59, 50] mean 42.8;
  L (one-number 5f5aeb1) [41, 67, 49, 40, 67, 48, 15, 35] mean 45.2. L minus O +2.5 HP, p(L worse) 0.40: NOT worse,
  so dropping the records pool didn't cost boss attention. No kills either way. Pattern (not called): L's lows kept
  falling after 10M frames in 3 of 8 seeds (to 15, 35, 40) while O's mostly stopped by 2-5M. km5 (15-min runs,
  pre-registered) tests whether that turns into a real edge.

- **Audit (Dec 12, ~12:50 MST; m4race batch 2 and km5 running, core 5f5aeb1).** Top points, and what I'm doing:
  1. Dropping the pools could bring back the record flood (records weigh records_per_measure ** 2, nothing caps
     them now, and the value also pays for moving records). CHECKED at once, offline (scratchpad m4/recshare.py):
     share of tries started from record saves per 10M frames, m4race batch 1-2 so far. L (one-number) starts 44-85%
     and falls to 23-53% late; O (old) runs 31-62% throughout. No flood in 65-minute runs. Still to do: a test
     that a synthetic junk measure can't take more than half the weight (the pools' guard, lost with them).
  2. The clearly_moving rule is loose and self-feeding (2x the run-wide average; junk byte 1573 counts), and
     GAME.dominance now means two things (2:1 direction lead in explorers.py, 2x the average count here). Next:
     tighten with controls (Kraid's HP byte must count, 1573 must not); give the find rule its own constant.
  3. m4race (6 vs 6) has ~35-40% power at a hazard ratio of 2: a non-significant result is a merge policy (Josh
     accepted a small cost), not the finding "L not worse". Will be written up that way. O vs L also differ in ~5
     things at once, so a loss couldn't name a cause.
  4. Challenge: the learned value has never beaten its shuffled placebo (m1race fail; m2race V vs S p 0.58). Before
     leaning on it further, race L against L --value-shuffled on a bench with a positive control (a broken-out run's
     snapshot a few saves before y6), not from power-on. Also: nothing now reacts to long find-less stalls (pushes
     and pools gone, the value is flat then, and it restarts empty on resume).
  5. Recurring: a third bench without a positive control (m3bench); memory stops censoring value runs (O1 at 82M).
  Acted on now: (1) offline check; no launch crashes in batch 2 (each run has its own facts file and folder).
  km5's MARK already states its one-sided direction.

- **m4race graded (Dec 12 ~13:00; /tmp/m4race MARK.txt).** Frames to 40 rooms, 6 seeds per arm, 65 min per run:
  L (one-number 86758f4): 60, 86, 117, 119M; censored 133, 157M. 4 of 6.
  O (9868eeb, m2race V settings: focus, fade, pools, productivity): 25, 73, 106M; censored 128, 144, 148M. 3 of 6
  (O1 memory-stopped at 82M after reaching).
  PRIMARY "L clearly worse" (O sooner than L): z -0.25, p 0.60: NO. Per the plan, one-number merged into core.
  As the audit said, 6 vs 6 can only catch a big loss (~35-40% power at a hazard ratio of 2), so this is a merge
  policy, not proof the two are equal. Records started 38-51% of tries in L and 41-51% in O: no flood. Stuck runs
  sit at 17-19 rooms in both arms (2 of 6 L, 3 of 6 O), the shaft wall again.
- **Record measures counted by values reached (Dec 12 ~13:00; core 84b4e25, after m4race, not raced).** The archive
  counted every non-dominated save at a record place: in m2race V6, byte 1573 in the start room had 1,910 saves at
  one value (0) and ranked first, while Kraid's HP (km4 L7) had 62 saves at 51 values. Now a measure counts record
  values it reached (records_per_measure, the records weight, the value's finds and pruning's moving_measures).
  Replayed over m2race V1/V6, the value's counted records fall from ~24K to 3-5K per run (vs ~220K map finds), led
  by enemy HP bytes 16 apart (1037, 1053, 1069, ...), the same kind as Kraid's 1035; 1573 no longer counts. A test
  holds both controls (a stuck byte with 50 saves doesn't count, a falling HP does); it fails on the old rule.

- **A wall bench with a positive control (Dec 12 ~13:05; unit /tmp/m5bench, core 84b4e25).** Rungs along m4L4's route
  to its first y6 save (forkbench rung), plain forks, 10M frames, through = 5 new rooms: 50 steps before y6 2/2,
  130 3/3, 300 1/3, 600 0/2, 1200 1/2. The bench registers passes (unlike m3bench's stuck archive, 0/36), and
  300-1200 steps back sits in the useful middle. Note: forkbench spreads seeds over the rungs named, so 2 forks per
  rung over 5 rungs needs 10 seeds (the first pilot ran only 2 forks). m5race (value vs placebo on r300/600/1200,
  pre-registered, /tmp/m5bench/MARK.txt) is running on it.

- **Code review (Dec 12, ~13:30 MST; `core` ca0b180..84b4e25). Fixed in 7092851.** (1) Confirmed bug: a rebuild
  (compacted, archive_from_facts) set record_rows to the run's whole history but recounted records_per_measure from
  the kept saves only, so every chunk boundary cut a moving measure's count to its few kept values (Kraid's HP 51 ->
  ~4, its weight ~160x lower) and the value's finds and pruning's "moving" used two different counts. Now one count:
  a measure counts a value when its place first enters record_rows; count_measures rebuilds from it. A new
  live == served == rebuilt check on the counts fails on 84b4e25 and passes now; 145 tests pass. (2) Confirmed: a
  better visit at a pruned record place could make a measure with count 0, weight 0: fixed by (1). (3) Confirmed: old
  bench.json files store "--fade-power 1" and won't fork on new code (old benches are disposable; not fixed).
  Not fixed yet, worth doing: (4) every run now depends on the value's fit-thread timing (the same seed isn't
  reproducible; refcheck likely too); (5) value slots are freed only at chunk start; (6) predicting all live saves
  after each fit runs on the main thread inside pick. Stale comments (activity, focused chunks) fixed.
  Note: tools/capped stops anything over 4 min without LONG; the unit test suite under load now takes ~6 min.
- **km5 partly failed (Dec 12 ~13:30; thinkpad /tmp/km5).** 6 of 12 runs were killed mid-exploration by my
  20-minute capped limit (too tight for 15-minute runs plus setup). The 6 that finished: L [44, 56, 67] mean 55.7,
  O [52, 35, 38] mean 41.7, p(L worse) 0.099: at the line, but not callable with half the runs missing, and the
  missing ones aren't missing at random. Rerunning the 6 killed seeds unchanged but for a 40-minute limit
  (RERUN_NOTE.txt); the call waits for all 12.

- **m5race graded (Dec 12 ~13:55; unit /tmp/m5bench MARK.txt, core 84b4e25).** Value vs shuffled placebo on rungs
  300/600/1200 steps before m4L4's first y6 save, 24 forks per arm, 20M frames. Value through 15/24 (times 2.9-19.5M),
  placebo 13/24 (5.1-19.0M); placebo's rate vs value x0.74 (95% 0.36-1.53). Call: NEITHER. The value isn't shown to
  help on this wall in a fresh fork, as the MARK warned it might not (a fresh fork fits only a few times in 20M
  frames). The bench itself worked (both arms ~55-60% through, gapless ladder always 0 on rungs: that column means
  nothing for rung benches). With the value never beating its placebo in three tests, it still has to earn its place;
  a fair next test is where it has had time to learn: forks from a snapshot that carries a trained value (needs the
  value saved with the facts, the open "value lost on resume" item).

- **The learned value survives restarts and forks (Dec 12 ~14:15; core a86dd4f).** Josh: the lack of learning in
  the value tests points at the experiments more than the idea. Correction to my earlier wording: inside a run.py run
  the value already carried from chunk to chunk (the served explorer keeps it in memory); it was lost at a process
  restart (memory stops) and in every bench fork, so every fork test so far pitted an untrained value against its
  placebo. Now value_models holds each run's latest model; a resume loads it and scores every live save at once (a
  smoke run: a 458 KB model after 10 fits; the resumed chunk scored 24,169 saves in 1 s); a loaded value keeps its
  model until it has MEMORY (50K) tries of its own. 147 tests pass. Next (m6): 6 fresh source runs, the facts copied
  after every chunk below 40 rooms, to fork value vs placebo from archives with a trained value just below the wall,
  using runs that later broke out as the positive control.

- **km5 graded (Dec 12 ~15:05; thinkpad /tmp/km5 MARK.txt, RERUN_NOTE.txt).** 15-minute Kraid runs, all 12 done after
  two reruns (the first runs died to my too-tight limits: 20-min time cap, then the 4.4 GB memory cap; 15-minute runs
  keep ~170-330K saves). Lowest Kraid HP: L (one-number) [28, 44, 56, 67, 46, 42] mean 47.2; O (old choice)
  [52, 35, 50, 42, 28, 38] mean 40.8. L minus O +6.3, p(L worse) 0.19: NEITHER. km4's "L keeps improving late"
  pattern did not become an edge with more time. Both Kraid benches lean slightly toward O (+2.5, +6.3 HP), neither
  significant: watch boss fights when the value is tested with a trained model. No kills in 28 runs.

- **m6 source runs: 6 of 6 past the shaft (Dec 12 ~15:10; /tmp/m6, core a86dd4f; NOT a pre-registered race).**
  Frames to 40 rooms: 28, 31, 34, 59, 67, 79M (all 6; 65-min runs, 6 at once, m4race settings). Against m4race
  that morning: L (86758f4, before the two record-count fixes) 4/6 at 60-119M, O (old choice) 3/6 at 25-106M.
  Record saves started ~21% of tries (m4race: ~38-51% in both arms). Likely cause: 84b4e25/7092851 count a record
  measure by values reached, so junk counters with many saves at one value no longer get records ** 2 weight, and
  the map gets the tries. Other day-to-day differences (load, seeds) aren't ruled out: to be confirmed by a
  pre-registered race (current core vs 86758f4) after m6race.

- **m6race graded: a trained value beats its placebo (Dec 12 ~17:30; unit /tmp/m6 MARK.txt, core a86dd4f).** Forks
  from each m6 source run's last archive before 40 rooms, with the value trained on that run. Pilot gate (value, 2
  forks, 25M): 5 snapshots 2/2, m6s3-c01 (17 rooms) 0/2 and dropped by the rule. Race forks only (8 per arm per
  snapshot): value 40/40 through in 300M frames, placebo (--value-shuffled: the same model's scores handed out in a
  fixed random order) 36/40 in 440M. Rate x1.63 (95% 1.04-2.54); conditional Poisson one-sided p 0.022 -> VALUE HELPS.
  Median frames to through ~5.4M vs ~9.7M. Note: the pooled script as first run also counted the 12 pilot forks
  (value only, kept by a gate on value passing): p 0.076 then; the MARK's call is on race forks, recomputed in
  scratchpad m6/race_only.py. Caveats: 2 of 5 snapshots already held 36-37 rooms (closer to through); the value
  never refit inside a fork (under MEMORY tries), so this is the trained model alone. Josh's read held: the earlier
  nulls were untrained values. MILESTONES updated.

- **m7race graded: the record-count fix gets runs out of the first shaft sooner (Dec 12 ~18:30; unit /tmp/m7race
  MARK.txt).** Pre-registered, seeds 21-26 from power-on, 65-min runs. Frames to 40 rooms: N (core a86dd4f, record
  values counted) 37, 42, 45, 55, 70M + one stuck at 17 rooms (censored 124M); B (86758f4, before the fix) 50, 58,
  100, 114, 134M + one stuck at 17 rooms (censored 128M). Log-rank z 1.33, one-sided p 0.092 -> PASS (bar 0.10, so
  thin). Medians ~50M vs ~107M. Record saves started ~20-26% of tries in N, 37-57% in B: the fix does what it was
  meant to. Each arm had one run stuck in the start corridor at 17 rooms (78-87% of tries from the corridor): a
  separate failure worth an autopsy. All other runs ended at the 65-min limit (exit 143); B26 hit a memory stop after
  it was through. MILESTONES updated.

- **m7race autopsy: the two runs stuck at 17 rooms (N22, B24) are the slow tail of the shaft wall, not a new bug
  (Dec 12 ~18:45; scratchpad stuck17*.py, run on unit /tmp/m7race).** Both reached the shaft (0,11,14) by ~16M like
  the passing runs, then climbed one shaft room per ~20-40M (passing runs: ~2-5M). Tries 20-60M frames from the
  start corridor (9 rooms, (0,1..10,14)): N22 75%, B24 84%; N21 36%, B26 55%. The corridor holds ~1,100 scroll and
  ~7,000 record places in every run and keeps minting ~800-1,300 new places per 20M frames forever (records spread
  over hundreds of bytes). Choice splits weight per place (records grouped per room) with a slow decay
  (1/sqrt(1 + times chosen)), so the region with more places gets more tries: whichever run gets an early climb wins,
  the others stay with the corridor. The value should cut corridor saves (their tries find nothing) but its lever is
  soft: scale = sqrt(value / mean) floored at 0.05 of the mean, so it cuts a save to ~0.22x at most (no cap upward:
  20x the mean gives 4.5x; corrected after the 18:50 audit). Open: does the trained value rank
  corridor saves low already (then the lever is too weak), or not (then it hasn't learned it)?

- **Audit (Dec 12, ~18:50 MST; after m6race, m7race and the stuck-17 autopsy, core a86dd4f).** Top points, and what
  I'm doing:
  1. m6race's placebo (shuffled scales, 0.22-4.5x) isn't "no value": it adds noise that may hurt on its own, and the
     pilot gate dropped the one snapshot truly at the wall. Done: log-rank stratified by snapshot over the race forks,
     z 2.87, one-sided p 0.002 (scratchpad m6/stratified.py); MILESTONES now gives the pooled-with-pilots p 0.076 too.
     Proposed: a flat-scale arm (value present, every scale 1) on the same 5 snapshots.
  2. m7race p 0.092 at 6 vs 6 is a merge decision: MILESTONES entry marked tentative. Done.
  3. The autopsy's "lever capped" was half right (no upward cap): fixed above. The likely real cause is weight per
     area (place count x records ** 2 x novelty) against a sqrt-softened value. Proposed next (cheap, offline): split
     the choice weight by region and by term for N22 vs N21 at a few chunk boundaries, and score corridor vs shaft
     saves with N22's saved value. Then fix the measured term on a slow-tail bench (snapshots from N22/B24 at ~30M,
     through = 1-2 new rooms), with per-room weight sharing raced against stronger value scaling.
  4. Guards: grade scripts filter by the MARK's seed range and run on pilot output before the race; MARKs name the
     placebo and the "off" arm separately; project memory and time before setting caps. Adopted as practice.

- **m7 weight split, measured (Dec 12 ~21:30; scratchpad weightsplit.py on unit /tmp/m7probe, a86dd4f worktree, N22's
  facts copy).** N22's final archive rebuilt with the real code, its saved value loaded, Choice.weights split by term
  (product checked against Choice.weights). 68,770 live saves, 87% in the start corridor. Share of total weight,
  corridor / shaft-and-beyond, as each term is multiplied in: one weight per place 57/43; x tried 60/40; x records **
  momentum 62/38 (one corridor measure, room 7 byte 1037 with 71 record values, weighs 5,041x); x look novelty 69/31;
  x value 70/30 (tries 20-60M were 75/25). The value doesn't help: its scale is median 0.31 in the corridor and 0.22
  (the floor) beyond it, i.e. it rates the corridor slightly HIGHER. Likely why: corridor measures like byte 1037 are
  "clearly moving", so their records count as finds and the value learns the corridor is productive (the 08:00
  audit's "clearly_moving is loose and self-feeding"). Measured causes, in order: place count (corridor majority before
  anything else), records ** 2 and novelty pushing corridor records 0.5% -> 22%, and a value trained on record finds.

- **m8race graded: none of the three weight fixes is shown (Dec 13 ~00:10; unit /tmp/m8 MARK.txt, core weight-arms
  4d3ab33).** Forks from 3 archives below the first shaft's breakout (m7N22 final, m6s3 c01, m6s1 c01), each with its
  trained value; through = 3 new rooms in 30M frames; 6 race forks per arm per snapshot. Pilot (seed 1): s1 4/4,
  n22 3/4, s3 1/4, all kept. Through: asis 10/18 (2.30 per 100M frames), mapfinds (--finds-map-only) 13/18 (3.12),
  nomomentum (--measure-momentum 0) 13/18 (3.05), roomshare 10/18 (2.12). Stratified log-rank vs asis, one-sided:
  mapfinds p 0.215, nomomentum p 0.372, roomshare p 0.767 (two-sided 0.47): Holm -> none HELPS. Per snapshot: n22 is
  easy for every arm but roomshare (asis 6/6 at 16-23M; roomshare 3/6); s3 is the real wall (asis 0/6, each other arm
  1/6); s1 asis 4/6, every other arm 6/6. Through times bunch at 14-30M against a 30M budget, so the bench separates
  little. Read: no big lever among these three; mapfinds and nomomentum lean the right way (+3 forks each, not
  significant), roomshare leans wrong on n22. The arms stay on the unmerged weight-arms branch (ACK).

- **m8 hard start autopsy: the arms barely moved the tries, so m8race was a weak test (Dec 13 ~00:30; scratchpad
  m8/climb.py and weightsplit.py on unit /tmp/m8).** At m8s3 (the real wall), every arm's forks still started 73-78%
  of tries in the start corridor (roomshare 78%) and ~1-2% from the shaft's top room (0,11,9), where tries die 25-50% of
  the time and 4-7% find any new place. Weight split of the m8s3 snapshot (55% of places in the corridor): one per
  place 55/45, x tried 62/38, x records ** 2 62/38, x look novelty 73/27 (shaft saves share looks more: novelty median
  0.07 vs 0.125 in the corridor), x value 75/25 (value again rates corridor higher: median 0.31 vs the 0.22 floor).
  Roomshare (rooms = scroll screens) gives the corridor 80%: its screens hold fewer places each. And --finds-map-only
  could not act in a fork: the loaded value was trained on record finds and stays until the fork has 50K tries of its
  own, about half a fork. So m8 says the three switches don't help as forks; it doesn't say how a value trained on map
  finds from the start behaves. -> m9race.
- **m9race launched (Dec 13 00:14; unit /tmp/m9race MARK.txt).** Full runs from power-on, m7 settings, seeds 31-36:
  M (4d3ab33 --finds-map-only) vs N (4d3ab33 plain). PRIMARY: M reaches 40 rooms sooner, one-sided log-rank p < 0.10.
- **Audit (Dec 13, ~00:50 MST; m8race, its autopsy, m9race running).** Top points, and what I'm doing:
  1. m9's grader and code: checked. grade.py reads m9 files, arms M/N, PRIMARY M vs N (dry run worked, on batch 1:
     I saw partial numbers mid-race, noted in /tmp/m9race/MARK_ADDENDUM.txt); runs log [4d3ab33] and M's command
     carries --finds-map-only. (launched.txt shows core-I's HEAD; runs pin their code through settings.)
  2. Pre-commit m9's reading by mechanism: done in MARK_ADDENDUM.txt (corridor share 20-60M, value scale corridor vs
     shaft; null with unchanged corridor share = "lever not pulled"). MARK said ~00:40, really 00:14: noted there.
  3. Confirmed in code: value._fit targets finds + 0.95 x MAX of the kept saves' predicted values; a max over many
     noisy predictions is biased up where tries keep many saves (the corridor). Next offline (after m9): refit on
     N22/m8s3 tries with map-only targets, max vs mean over kept, and score corridor vs shaft.
  4. Direction challenge (for Josh): a plain per-map-room frontier term (each room's new-map-places per try, with an
     optimism bonus; Josh's "optimism value") instead of more tuning of the byte-trained value at this wall; gate it
     offline (does (0,11,9) get >= 10% of the weight?) and race it with the never-run flat-scale arm.
  5. Guard: before a race, each arm must (a) move the weight share offline, (b) be able to act in a fork, (c) leave
     the baseline 1/4-3/4 through in the pilot. m8 failed (a) for two arms and (b) for mapfinds, knowably in advance
     (value.py's docstring says a loaded model stays for MEMORY tries). Adopted as practice; a check script later.
  Also: m8's "mapfinds and nomomentum lean right" overstated it: n22 was at the ceiling and s3 at the floor, so the
  lean came from s1 alone. Noise.
- **Code review (Dec 13, ~01:30 MST; `core` 84b4e25..a86dd4f and weight-arms 4d3ab33).** (1) Confirmed bug: a value
  loaded from the facts predicted on every core (save_raw drops nthread: trained 2, loaded 0, checked): forks and
  restarts oversubscribed the unit. Fixed on core (Booster(params=nthread)), test in the save/load test (fails
  without the fix). The chunk-start scoring comment corrected. (2) Confirmed: m8race's mapfinds arm never refit (each
  fork's fits count unchanged first to last metrics line, all 20 forks checked), so m8's mapfinds is INVALID, not a
  null; nomomentum and roomshare stand as nulls. (3) m9race valid as far as the code goes: the flag is set every
  chunk, changes only the value's finds, arm N equals a86dd4f; no m9 run restarted mid-run (no "resumed" lines).
  Even after a refit, targets bootstrap from the previous model, so a parent's record-trained values fade only
  slowly: race arms that change the value's targets start from power-on. 7092851: nothing found. Untested: a model
  through journal -> copy_run -> archive_from_facts. Quality notes on the temporary flags left for when they're
  merged or deleted after m9. refcheck: refA 819 saves a8372ed99a379394 at a86dd4f, twice, and at 810ce09 (no
  change); its REFERENCE (215 saves) had gone stale with the one-number choice, updated. Tests 147 passed.

- **m9race graded: map-only finds not shown (Dec 13 ~02:35; unit /tmp/m9race MARK.txt + MARK_ADDENDUM.txt).** Frames
  to 40 rooms: M (--finds-map-only) 33, 39, 46, 60, 123M + one censored at 125M (18 rooms); N (plain) 42, 45, 79,
  105, 130M + one censored at 148M (17 rooms). Log-rank z 0.70, one-sided p 0.241: NOT SHOWN. Medians ~53M vs ~92M,
  leaning M. Pre-committed readout, tries from the start corridor at 20-60M frames: M 56, 68, 29, 70, 19, 44% (mean
  48%); N 71, 42, 74, 62, 38, 66% (mean 59%): the lever moved some (~11 points, untested), so per the addendum this is
  a weak null, not "lever not pulled". Each arm again had one run stuck at 17-18 rooms. M33 hit a memory stop after
  it was through; all others ended at the 65-min limit. Next: the offline refit (max vs mean vs none over kept saves,
  with and without hand terms as inputs), queued on the unit.
- **Offline value refit on N22: no answer, the data was too thin (Dec 13 ~02:45; scratchpad refit.py, unit
  /tmp/m7probe/refit_n22.out).** Only saves still holding a state in the facts have memory (85K of 617K), so only
  161K of 466K tries could be used, nearly all late in the run from the start corridor: 0.0007-0.0010 map finds per
  try, 13 finds in 34K held-out tries. Every variant (kept max/mean/none x bytes / bytes + hand terms) predicted ~0
  for nearly every save (median value/mean 0.00-0.01); held-out rank correlations -0.04 to +0.08 are noise. "Times
  tried" was the top hand input when given. Says nothing either way about the max bias or hand terms as inputs. A real
  test needs tries from where finds happen, with the memory of their start and kept saves (retired saves' states
  are gone from the facts).
- **Value training data runs launched (Dec 13 ~03:05; unit /tmp/vd, core value-data a300472 = core + temporary
  --value-data).** Three 65-min runs from power-on (seeds 41-43, m7 settings) write each try's start/kept rows, finds,
  and choice's hand terms, plus each save's memory (value_data.py; refcheck unchanged, smoke test complete). Offline
  test (scratchpad refit2.py): forward in time, fit on 50K tries, score the next 10K tries' starts; AUC and top-10%
  lift for "found a new map place", corridor vs shaft+ scores; kept max/mean/none x bytes / bytes + hand terms.
- **Value training data, offline (Dec 13 ~04:20; scratchpad refit2.py on unit /tmp/vd vd41-43).** The first data runs
  were OOM-killed at 7 GB after 23-33 min (value_data buffered full memories for 20K tries, ~600 MB; fixed in 70747ee:
  the value's columns only, parts of 5K; rerun as vd51-53). Their partial data (930K tries, 3 runs) still served:
  forward in time, fit on 50K tries, score the next 10K tries' starts, 10 windows. Share of the tries that found a new
  map place falling in the top 10% of scored starts (chance 10%), and AUC:
    value on memory (today), kept max: 28%, AUC 0.725; kept mean: 28%, 0.736; no kept term: 27%, 0.706
    hand formula alone (choice without the value): 34%, AUC 0.683
    value on memory + choice's hand terms as inputs, kept max: 45%, AUC 0.772; kept mean: 46%, 0.775
  (A first run of the last rows read 11-12%: my harness scored new saves with blank hand terms while training on filled
  ones; scored as choice would at choosing time, 45%.) Read: the max-over-kept bias doesn't matter much here; giving
  the value choice's hand terms as inputs is the big gain, and beats the hand formula. Going forward in time the value
  ranks shaft+ above the corridor (median 0.19 vs 0.07 of the mean), unlike N22's record-trained model.
  -> core value-context 0e5a643: --value-context (the value reads Choice.context: times chosen, saves at the place,
  saves sharing the look, records of the measure, record or not) and --value-only (once fitted, the value alone
  weighs saves). refcheck unchanged, 150 tests pass, 5-min smoke fits 11 times with context among the top inputs.
- **m10race launched (Dec 13 ~04:35, starts when vd51-53 end ~04:45; unit /tmp/m10race MARK.txt).** 8 seeds x 3 arms
  from power-on: N plain, C --value-context, O --value-context --value-only. PRIMARY C vs N and O vs N, Holm at 0.10.
- **Value training data, full runs offline (Dec 13 ~06:10; thinkpad /tmp/vdd, vd51-53 complete: 2.14M tries, 21
  windows).** Same test as above on full data. Top-10% share of the tries that found a new map place, and AUC:
    hand formula alone: 16%, AUC 0.59
    value on memory (today), kept max: 36%, AUC 0.73
    value on memory + hand terms, kept max: 44%, 0.78; kept mean: 41%, 0.78; no kept term: 41%, 0.78
  Hand terms as inputs win in each run alone (AUC vd51 0.75->0.78, vd52 0.74->0.79, vd53 0.70->0.76). The kept term
  doesn't change the next-try score, as expected: this test only scores the next try, so it can't tell whether the
  kept (future) term helps. Speed note for m10race: arm C (value-context x hand formula) runs ~30K fps vs ~40K for N
  and O at batch 1; frames-to-40-rooms corrects for speed, but the 65-min cap gives C ~27% fewer frames before
  censoring. Cause not yet known (O runs the same value code at full speed).
- **Audit (Dec 13, ~07:00 MST; m10race batch 2 running, py-spy profile of C vs O on the thinkpad).** Top points, and
  what I'm doing:
  1. The value's future term ran on blank context in C and O: value._fit predicted kept saves with context=None (all
     nan), but trained only on rows with context, so kept saves went down branches never trained. Confirmed in code.
     m10 tests next-try worth only. -> Fixed: kept-context 0290a68 (each kept save's Choice.context when kept rides in
     the try's entry; a test where only the kept save's context tells the starts apart: 0.90 vs ~0). Full suite and
     smoke run to follow; it goes in before any merge of --value-context.
  2. The offline test favors the value over the hand formula: every vd try was picked by hand x value, which cuts the
     hand formula's spread among picked starts (its AUC fell 0.68 -> 0.59 with more data). The clean result is bytes +
     hand (0.78) over bytes alone (0.73); "the value beats the hand formula" is not shown. Arm C was never tested
     offline. -> Noted; next data run logs each pick's probability (rec. 4).
  3. The 65-min cap tilts m10 against C (~25% fewer fps). -> Done: grade.py prints a SECONDARY readout censoring every
     run at the smallest last frame, labeled as added after the mid-race peeks.
  4. O drops "divide by saves at the place": the value predicts per try, so a crowded place could hog tries.
     -> The pre-registered corridor readout will show it; if O loses, an offline place-share check on vd data next.
  5. Log each pick's probability in value_data, so offline tests can reweight and compare whole choice rules (could
     replace most 8x3 races). -> Will do with the next data run.
  Still open from 00:50: the guard-check script. (The per-room frontier term was dropped: Josh preferred fixing the
  value, Dec 13.)
- **Why m10 arm C runs slow (Dec 13 ~07:30; py-spy on the thinkpad, arms C and O seed 61, chunk 0).** The main process
  is the bottleneck in both (main thread ~90% busy; the fit thread is separate). Choice.context took ~23% of C's main
  thread, nearly all in one line: np.array(archive.look_counts) copied the whole per-look list on every pick to read one
  entry. The list grows with the run, and C holds 2-3x O's live saves (90-140K vs 20-40K), so C pays most; N never
  calls context. -> kept-context ef31af8: read only the needed entries. Checking: full tests, then old vs new arm C side
  by side for 35 min.
  Check (~08:20): kept-context ef31af8 passes the full suite (151) and runs clean as arm C for 35 min on the thinkpad.
  The thinkpad didn't reproduce the slowdown (old and new both 22M frames per 10-min chunk; it isn't oversubscribed
  like the unit), so the speedup isn't shown end to end; timed alone, one pick's context read went from 1.3 ms (50K
  looks) / 5.4 ms (200K) to ~0.001 ms.
- **m10race: the value reading choice's hand terms doesn't help; the value alone collapses into the start corridor
  (Dec 13 ~09:15; unit /tmp/m10race grade.txt, MARK.txt, MARK_ADDENDUM.txt; core 0e5a643).** 8 seeds from power-on,
  frames to the 40th map room (censored at the last frame):
    N plain:                          7 of 8 reached; [36, 37, 46, 48, 64, 96, 109, >152]M
    C --value-context (hand x value): 7 of 8; [30, 38, 48, 61, 64, 70, 75, >118]M. C vs N z 0.26, p 0.397: not shown
    O --value-context --value-only:   1 of 8; [128, >121..>148]M. O vs N z -3.21, two-sided p 0.001: clearly WORSE
  Secondary (every run censored at 101M, added after peeks): C 7 vs N 6 reached, p 0.32; O 0 vs N 6.
  Share of tries from the start corridor at 20-60M frames: O 88-98%, C median 66%, N median 55%.
  Read: dropping the hand formula's "divide by saves at the place" lets the crowded corridor take nearly every try,
  as the 07:00 audit warned: the value predicts worth per try, and a place with 1000 saves gets ~1000x the share. The
  offline gain (AUC 0.73 -> 0.78) didn't become faster exploration in C. Caveats: C and O ran with the blank kept-save
  context bug (fixed in kept-context 0290a68) and C ran ~25% slower (fixed in ef31af8), so C isn't a clean test of the
  value with hand terms. -> --value-only parked (ACK). --value-context not merged.
- **Pick-odds log built, and an offline judge of whole choice rules (Dec 13 ~10:10; pick-log 9ebc969; scratchpad
  judge.py).** --value-data now also logs each pick's odds (from choice's cumulative weights, O(1) per pick) and, per
  weighing, a uniform sample of 64 live saves with their odds, hand terms and memory. A rule's odds for any save are
  estimated as its weight / (live x its mean weight over the sample); its map finds per try as sum(finds x r) / sum(r),
  r = new odds / logged odds, with the effective number of tries as a warning. 6-min smoke run clean; live x mean
  sample odds = 0.98 (should be 1). On the smoke data, dropping the place share scores 0.017 finds per try vs 0.050
  logged, the m10 arm O failure, but on only ~53 effective tries. Still one step: it judges which saves get tried, not
  how the archive grows from them. Next: rules with the learned value refit forward in time.
- **m11race launched (Dec 13 ~10:20; unit /tmp/m11race MARK.txt, MARK_ADDENDUM.txt).** Josh's choice after m10: keep
  "divide by saves at the place" as the one rule outside the value; the value with the other hand terms as inputs
  replaces the rest (kept-context ddc0601 --value-context --value-only). Pilot gate passed (thinkpad, seed 61, 30 min):
  corridor share at 20-60M P 16% vs N 55% (m10's O was 88-98%), rooms 70 vs 45. Race: N vs P, seeds 71-78, 65 min,
  primary one-sided log-rank p < 0.10; seeds 71-76 on the unit 4 at a time, 77-78 on the thinkpad; both arms log
  pick odds (9ebc969), so the race doubles as data for the judge. Grade ~13:45.

- **Kit detection from byte change rates, offline (Dec 13 ~12:10; scratchpad slowbytes.py, openbytes.py on unit
  /tmp/m11race/vd m11N71, m11P72; Metroid's item bytes used only to grade).** Josh: a save's kit should be detected or
  learned, not hand-coded, on a spectrum from rare discrete changes to frequent ones. (1) Change rate from a try's start
  to its kept saves alone: the kit bytes rank 32-86 of 3,288; ~80 bytes that blip and snap back are rarer. (2) "Rare
  and lasting" (share of saves off the commonest value / change rate): energy tanks #1 in both runs, missile capacity
  #3 / #26, items #31 / #10; the pickup log (4230-4236) and door/object bytes sit among them. (3) "Opens new rooms":
  across the run it is confounded with progress (items x3.3, but a door byte x2.6, low energy x1.7); within the same
  start room it is too thin on 1-hour logs (71-118 rooms, 1-3 pickups): N71's top two are missile capacity and tanks,
  P72 shows nothing. Not validated; needs long-run logs with real pickups (audit: report recall at top 50 there).

- **Speed and memory, rough (Dec 13 ~12:45).** Raw emulator on one laptop core: 43.6K frames/s run only, 40.3K with
  save + memory() every step; a state is 21 KB. Race workers ~10K frames/s each (m10 N ~40K with 4 workers), so ~3/4 of
  a worker's time is our per-step code; workers not profiled since the reorganization. Main process 4.8 GB at 134K
  saves (~36 KB a save). Next: py-spy a worker.

- **Audit (Dec 13, ~13:00 MST; m11race running, kit and button probes).** (1) The 40-room metric can't show the
  regression Josh worries about (gen16-19: ~231 rooms, bombs, Long Beam, Ice Beam, Kraid's room; never re-tested on
  current code): run current core 2-3 h at gen19-like settings and compare rooms/items per hour; if far behind, bisect
  the Dec 10-12 removals (depth pushes were cut with no depth test). -> Agreed: this is the shake-down before the long
  run, after m11. (2) m11 alone shouldn't decide a merge: one pilot seed, P differs from N in several ways, corridor
  share only shows leaving the start; print the secondary and rooms at 60M, then wall benches before merging. Checked:
  thinkpad seeds 77-78 ran both arms. -> Acting. (3) Validate the judge on m11: reweight N's logs to P's rule and P's to
  N's; if they disagree it can't be trusted. -> Next offline step. (4) Kit detection is weaker than it reads (above).
  (5) Button learning: "fire right" may be a state-free habit. -> Done: added a control arm (fire right 70%, else
  random) to the Kraid button test. Also: print frames/s per worker in race headers and flag a drop below 70% of the
  last baseline (-> with the worker profile).

- **Learned buttons at Kraid, first probe: no skill shown (Dec 13 ~13:20; laptop, scratchpad kb/kraid_buttons.py,
  train.py, evalpol.py; start = the stocked Kraid save, /tmp/kraid-ladder/arm-3.sqlite; Kraid HP graded with
  metroid.kraid_hp).** Josh: learning to play is just predicting inputs along with the value. Data: a save-scum loop
  (pool of the 20 lowest-HP saves, explorer-style holds) with random buttons, 6 seeds x 10 min, 8.5M steps, lowest HP
  35-82, no kills; only ~1,000 steps followed by a hit within 15 steps. Model: XGBoost on system RAM + the action's
  button bits -> hit within 15 steps; held-out seed AUC 0.938 vs 0.916 state only; best action most often "fire right".
  Play in the loop: hits per sampled step ~15x random, but the lowest HP was no better (72/55/86 vs 52/69/68) and the
  loop is flawed: random runs reach their low in the first ~3% of tries and stall on dead-end saves. Clean test, every
  try from the same save, 300 steps, mean HP lost: random 0.88 / 0.92, model 0.93 / 0.70, fixed fire-right habit
  (audit control) 0.26 / 0.25. The model is no better than random and its picks run ~6x slower (one predict per
  resample). Reading: ~1,000 positives and a "hit soon" label mostly learn where Samus is, not what to press; the
  15x was the pool's states. Not a test of the idea at scale: needs far more hits (the explorer's own records give
  them), and a label that compares actions in the same state.

- **Worker profile (Dec 13 ~13:30; laptop, worktree 9ebc969, power-on, 4 workers, one 10-min chunk, py-spy 50 Hz raw;
  scratchpad profW.txt, profworkers.py).** 72,962 tries, 19.5M frames: ~8-9K frames/s per worker. Worker time:
  Emulator.run 54% (48% the try's own step, explorers.py:544; probes and beaten checks under 2%), our per-step Python
  ~35% (Records.step 7%, explore's own lines 6%, keep_unless_beaten/beats/supplies ~6%, numpy unique/intersect ~5%,
  Pickups/ItemsInPlay ~4%, MemoryView.take 3%), ~9% not in explore (waiting, startup). So trimming our code alone is
  worth at most ~1.6x. Open: a bare loop of the same emulator calls from power-on runs 33K frames/s per process with 4
  at once (scratchpad kb/embench.py), but inside workers the step's Emulator.run implies ~17K: a 2x gap not explained
  yet (hypotheses: CPU contention with the main process and py-spy; frames counted only for finished tries; a slower
  part of the game). Bigger levers: more workers per run (races use 4 of the unit's 24 threads) and the main process's
  ~36 KB per save.

- **Code review (Dec 13, ~13:30 MST; a86dd4f..9ebc969 on pick-log). Fixed in 0baac1f.** (1) Confirmed bug: each chunk
  makes a new Choice whose weighing count starts again, while the --value-data writer lives across chunks, so later
  chunks' weighings reused earlier numbers and the judge would join tries to the wrong weighing's sample. Now the
  writer numbers weighings itself. (2) Confirmed: the logged hand terms' times chosen counted the pick itself (+1 vs
  what the pick saw). Now taken as the pick saw them. New test fails before, passes after. (3) Confirmed: a value
  loaded from the facts keeps its own context size, so a resumed --value-context run would silently drop context.
  Now asserted at each chunk. Suite 154 passed; refcheck unchanged (819 saves a8372ed99a379394). m11race runs
  9ebc969: its logs carry (1) and (2); both can be repaired offline (weighing numbers restart when they go down
  within the part order; subtract the pick from times chosen). Suspected, not acted on: a reused weighing's odds ignore
  saves retired since (small); the uniform sample and live count skip weight-0 saves (matters for rules that weigh
  them); cached value predictions keep the context from first scoring until the next fit.

- **m11race graded: the value alone (with the place share) is not shown (Dec 13 ~13:45; unit /tmp/m11race MARK.txt,
  grade.txt; code 9ebc969).** Frames to the 40th map room, 8 seeds per arm (71-76 unit, 77-78 thinkpad, both arms
  each). N reached 6 of 8: 31, 39, 44, 64, 71, 130M; N76 (17 rooms) and N77 (19) never left the shaft. P (--value-context
  --value-only) reached 8 of 8: 37, 38, 49, 51, 53, 74, 83, 112M. PRIMARY P sooner: one-sided p 0.123 (bar 0.10): not
  shown. SECONDARY censored at 125M: 8 vs 5, p 0.123. Corridor share at 20-60M: P 25-65%, N 17-79%; the pilot's 16%
  was one seed. Reading: P never stuck but its fast runs were not faster than N's; rooms at the end similar (P 71-110,
  N 85-110 without the stuck two). Per the audit, a first-shaft race can't say which goes deeper. --value-only and
  --value-context stay temporary (ACK); next is the shake-down: both arms run 3 h to measure depth.

- **sd1 depth shake-down: both arms stall at the red door with no missiles (Dec 13, 13:33-16:38; unit /tmp/sd1
  MARK.txt; pick-log 0baac1f, seed 81, 8 workers, 3 h).** Survived: memory peak ~12 GB of 16.8, no errors, ended by
  its time limit. N: 974M frames, 3.46M tries; P: 689M, 2.45M. Rooms held: N 89 (10 min) -> 146 (75 min) -> 148 at 3 h;
  P 16 -> 106 (45 min) -> 141 (2 h) -> 141. Both: Morph Ball, 1 tank, missile capacity 5; no bombs, no bosses. Map
  rooms of live saves: N 120, P 119. Both sit at the red-door room (5,8) (N 18,072 saves, P 15,239) and none got past
  ((5,7): 0). From the value-data logs: every save logged in the door room holds 0 missiles (N 19,210, P 17,014), while
  elsewhere 5-7 missiles are common. The door needs 5. This is the wall gen16 passed with hold (missile floors) and
  armed-only chain archives, both removed Dec 10-11 (hold "in favour of strength", which was never rebuilt). The Dec 10
  strong-start note said it already: arriving at a known spot holding more does not count as progress. N spent its
  last 2 h adding 2 rooms.

- **Kit detection, better filters (Dec 13 evening; scratchpad kitscore.py -> per-byte features of 6 runs' value-data
  logs (sd1N81/P81 3 h, m11N71/N73/P72/P74 1 h), kitrules.py, kb/idle.py; Metroid's kit used only to grade: tanks,
  items, missiles, missile capacity, energy).** Josh: the kit is always a guess; find a better rule for filtering the
  noise. The run's own hoard list has 84-96 bytes, all 5 kit bytes plus ~80-90 others. Generic per-byte features, all
  computable by a run: change rate start->kept, share of saves off the commonest value, direction (one-way = |up-down|
  / changes, soft above 0.9 so a beam swap costs little), carries (same-room vs cross-room change rate, by the
  explorer's own rooms), falls in small steps, and calm (never changes with no input, from 8 states x 150 idle steps).
  Two lists, because the kit spans a spectrum: GAINED = lasting x one-way x carries finds tanks #0-16, missile capacity
  #0-7, items #2-10 in all 6 runs. SPENT = falls in small steps x carried x calm finds missiles #1-18 in 5 of 6 runs
  (#417 in a run that barely used them) and energy #39-317. Without calm the spent list was all clocks (41, 25, 1602
  change on every idle step). Merged: 3-4 of 5 kit bytes in the top 20 in 5 of 6 runs (from ~84-96 candidates).
  Remaining junk: one-way lasting bytes that look like world flags (1229, 1670, 1833, 1232-1239) and enemy-like bytes
  (83, 991, 1575, 1490). Next: the emulator as the world model (Josh asked about a learned one): edit a candidate byte in
  a save and replay the same buttons; kit changes what is reached everywhere, a world flag at one spot, junk not at all.

- **Edit-and-replay: the emulator as the world model separates kit from junk (Dec 13 evening; laptop, scratchpad
  kb/editreplay.py, kb/edit-*.txt).** Candidates: the top 40 of the merged gained/spent/calm rule on sd1N81's features,
  7 junk controls, and the kit bytes. In each of 6 cached mid-game saves (armed-13-10, door-armed, after-ice-honest,
  front-norfair-middle, after-kraid-honest, farmed-col10), the byte is set to 0, 255 and its value + 1, and the same 8
  random button plans (300 steps, explorer holds) are replayed from the original and the edited state; score = 1 -
  Jaccard of the 32-px cells reached (dead-reckoned camera + player spot). Deterministic, so any difference is caused by
  the edit. Ranking: 80 (0.34, 5/6 states), 976 (0.28, 6/6), items (0.22, 6/6), tanks (0.14, 6/6), energy (263: 0.14,
  6/6), missiles (0.009, 4/6), missile capacity (0.008, 3/6); every junk control, the world-flag-like bytes (1229, 1670,
  1833, 1232-1239) and the enemy-like bytes score ~0. "Changed reach in at least 3 of 6 saves" keeps 7 bytes, all 5 kit
  bytes plus 80 and 976 (80 is $50, which this code uses as Metroid's map x: position, which the cheap filter's rate
  should drop; 976 unknown). Missiles barely register because a 300-step random replay rarely gets to use them (they
  matter at doors); longer replays or more plans would sharpen that. Cost: ~5 min on 6 laptop cores.
  Longer replays (1,000 steps, 8 plans, 6 saves): 80 0.31, 976 0.28, items 0.19, energy 0.14, tanks 0.11, missiles
  0.026 (4/6), missile capacity 0.012 (3/6); world-flag-like 1229/1670 and junk 41/83 exactly 0. Missiles stay small
  (they matter at doors) but separate cleanly from 0.

- **rd1 red-door bench launched (Dec 13 ~19:30; unit /tmp/rd1 MARK.txt; kit-tilt 47f2b2d).** Josh approved: tilt a
  place's share toward saves holding more of the guessed kit (choice.place_shares: share = exp(3 x strength) over the
  place's total; strength = mean over kit bytes of value / largest live value; kit bytes read from the learned value's
  remembered memories; weaker saves keep some tries). From 4 armed sd1N81 saves at the foot of the climb (5 missiles,
  19-30 energy), 2 seeds each, 15 min, 4 workers: C control, G the detected kit (7 bytes incl. 80 and 976), O missiles
  only (oracle, diagnosis). Graded: past the door, armed save in the door room.

- **Audit (Dec 13, ~19:00 MST; rd1 running).** (1) rd1's kit arms all crashed at the first pick: Value.held indexed an
  empty slot_of before any save was remembered; the test had filled the value first. -> Confirmed (10 of 10 G/O logs);
  fixed in bae5d87 with a test from an empty value that fails before; 3-min laptop smoke of G clean (50K frames/s);
  G and O rerun as rd1b after C (MARK_ADDENDUM); the grader skips the crashed forks and marks forks with no tries
  invalid. (2) rd1 design: C's pass rate is unknown (read C first; if C passes 0-1 of 8 the bar is a floor); 4 neighbouring
  starts x 2 seeds is closer to 4 than 8 independent tries; 15 min may be too short to reach the door at all; G dilutes
  missiles to 1 of 7 bytes, so G < O can be dilution, not a weak guess. -> Noted; C is graded first. (3) The edit-and-
  replay cutoff ("changed reach in >= 3 of 6 saves") was chosen after seeing which bytes were kit, missiles and capacity
  pass it narrowly (3-4 of 6), and the 6 test saves were hand-picked: the detection result is optimistic until rerun
  with a cutoff fixed beforehand on other saves. -> Agreed, stated here. (4) A missile-floor arm (restore hold-like
  behaviour) would separate "tilt works" from "armed saves get through at all". -> Next if rd1b is null. (5) The 13:00
  judge validation (reweight N to P and back) is still not done.

- **Edit-and-replay, held out with the cutoff fixed beforehand (Dec 13 ~20:20-20:40; laptop, scratchpad
  kb/heldout-MARK.txt, kb/held-*.txt).** Audit 19:00 #3. Candidates from the other run (sd1P81's features), 6 saves not
  used before (front-kraid-top, kraid-honest-e99m15, after-ridley-honest, lava-edge-farmed, chain-kraid-room,
  after-kraid-brinstar), 300 steps x 8 plans, DETECTED = changes reach in >= 3 of 6 saves (written before running).
  All 5 kit bytes detected, each in 6 of 6 saves (missiles 0.097 here: saves near Kraid use them). Also detected: 6
  non-kit bytes (255 0.70, 80, 976, 4890, 773, 77; plus 262, energy's other digit). Recall 5/5, precision 5/11 (the
  hoard guess: 5 of 84-96). The extras likely include position and player state, which really do change where a replay
  goes; telling them from kit needs the cheap filter's rate (position changes all the time), not reach alone.

- **rd1 graded: no arm passed the door in 15 min; missiles-only tilt lifts armed saves (Dec 13 ~21:50; unit /tmp/rd1
  grade.txt, gradeb.txt).** PASSED and ARMED 0 in every arm (C 0/7, G 0/8, O 0/6; 3 forks invalid: the 17-min cap
  killed them before their chunk wrote facts). Highest row an armed save reached on the climb (start row 14, door row
  5): C [10,10,11,11,12,12,13]; G (7-byte guess, mean tilt) [7,10,10,11,12,12,12,13], no different; O (missiles only)
  [6,8,9,9,10,11]: O above C in 38 of 42 pairs (not the pre-registered call). Reading: the tilt does move armed saves
  up when it is aimed at missiles; averaging over 7 guessed bytes gave missiles a seventh of it (the audit's dilution
  point). Changed: strength is now the sum over kit bytes (c8ff753, test). rd2 (/tmp/rd2 MARK.txt) reruns C/G/O for
  45 min from the same 4 starts.

## Dec 13 ~22:25: rd2 invalid (memory); rerun as rd3

rd2 (45-min red-door bench, c8ff753) did not produce a result. 9 of 12 forks ran out of their 7G cap (the journal shows
OOM kills and ~7G peaks), so chunk 0 never wrote facts. 45-min runs hold ~3x rd1's saves, and 7G was sized for 15 min. The grader
was also copied from rd1 and globbed rd1 files, so it printed nothing. With the glob fixed, the 3 forks that finished:
C944339 highest armed row 11; O944339 (missiles-only tilt) **250 armed saves at the red door**, the first armed saves at the door
in any run; O998278 row 9. One pair is suggestive, not a result. rd3 reruns all 12 at 12G, 3 at a time, 65-min timeout,
with everything else the same (/tmp/rd3/MARK.txt, written before launch). Lesson: size the cap for the run's length.

## Audit (Dec 14 ~01:00) and the red-door probe

Auditor's top points, checked:
1. **rd3 invalid, and the failures follow the arm.** Kit forks keep ~2x the saves per try (G944339 0.27 live saves/try vs
   C944339 0.14), so they hit the 12G cap: G794427, G914637, O794427, O944339 died without facts, while every C fork lived
   (at 11.7-11.9 GiB, luck). "Missing, not loss" would have dropped exactly the tested forks. **Acted:** stopped rd3 at
   ~00:55. Guard for any rd4: run the heaviest arm alone first and size the cap at 1.5x its peak; grade at equal frames
   per start (G got 22% fewer frames than C in the same 45 min).
2. **The door may be the wall, not arriving armed.** **Acted: probe** (scratchpad kb/doorprobe.py, on rd2O944339's 250
   armed door-room saves, all holding exactly 5 missiles):
   - random play like the explorer's (uniform actions, 0.7 repeat, 600 steps): **0/100 tries** from 10 random door
     saves, **0/450** from 15 saves next to the door.
   - script "SELECT, face left, fire B x10, walk left": 6/15 near-door saves pass (1/15 without SELECT: the
     toggle matters; 0/15 when jumping while firing).
   So an armed save at the door *can* pass, but random buttons essentially never do: it takes SELECT pressed an odd
   number of times, then all 5 missiles hitting the door. Tilting choice toward armed saves cannot fix that.
3. Kit-tilt's sum makes G's weights up to exp(21): it picks only the strongest save in a place, so "weaker saves keep
   tries" no longer holds. Suggested instead: a coarse kit level in the place key (Go-Explore's cell idea). Not acted:
   it does not help with point 2 either.
4. Still open: missile-floor arm, judge validation. Grader: docstring says rd1, INVALID checks only "no tries".

Next: the red door is a button problem (pressing a short, exact sequence), so it's a test case for learned buttons
(predict the presses that led to finds) or for saves holding more missiles. No new run until Josh weighs in.

## Dec 14 ~01:40: the red door is a chain of small steps (door probes)

Probes on rd2O944339's armed door-room saves (scratchpad kb/doorbytes.py, doorreset.py, doorchain.py):
- **The door has a hit counter**: byte 927 goes 5,4,3,2,1 as each missile lands, then 80 when it opens.
- **It doesn't reset**: after 3 hits it stays put through 60 s of idling and walking away and back within the room.
- **Random play hits often**: 157/450 random tries from near-door saves lower it at least once (0/450 open the door).
- **Chaining works**: a mini Go-Explore keeping the save with the most missiles at each counter value, trying from
  a random kept save with random buttons, opened the door from **7 of 10** starts, after 11-286 tries (median ~50).
  The 3 failures never got below counter 3 in 400 tries (likely missiles wasted early).
- But the real explorer kept only **3** record saves of byte 927 in the door room in all of rd2O944339 (it watches
  ~154 bytes there). So the general record rule ("a number setting new values is progress") is the right tool, and
  something in how records are made or kept loses this one. Next: find where (record creation, the "clearly moving"
  filter, compaction), with a test on these saves. Kit-tilt and learned buttons are not needed for this door.

## Code review (Dec 14 ~01:15) and the records fix

Review of kit-tilt 47f2b2d..c8ff753 (choice.place_shares, Value.held):
- **Confirmed, fixed (kit-tilt ed15d69):** the tilt's exp ran in float32 and overflowed past tilt ~12.7 with
  7 bytes, so a place's saves came out nan and 0 and silently dropped out of picks. rd1-rd3 used tilt 3 (max exp(21)), so
  no result was affected. Now each place's largest is subtracted before exp.
- **Confirmed, fixed:** Value.held crashed on a loaded value that had not remembered any save (empty lookup table).
- Not fixed (bench-only flags, likely parked): a save never remembered counts as holding 0 of every kit byte, which
  matters for resumed forks without a model; no test runs the tilt through weights(); held's lock covers only half.
- Suite 159 passed, refA unchanged.

**Records bug (found from the door probes, branch records-per-try 60a9b89):** Records judged a byte's jump against its
value *the last time it changed in that room in any try*, in the same worker. Starting a try from another save (door
counter back at 5) counted as an upward jump, so the red door counter (byte 927) showed 80 down vs 52 up and failed the
one-way test; and a byte's first change set its starting extremes, so the first hit (5 to 4) was never a new low. Also
hits boss health records. Fix: compare with the value just before, in the same try (drops last_values). Test fails before.
Suite 158 passed. **refA changed: 1184 saves (was 819)**, as records now fire more, so it needs a bench before merging:
does the explorer now get through the red door, and does the extra records' noise cost elsewhere?

## Dec 14 ~03:00: dr1 red-door bench: the explorer opens the door from an armed door-room save, old code too

/tmp/dr1 on unit (MARK.txt written before launch). 4 armed (5 missiles) door-room starts from rd2O944339 x seeds 1,2;
C = c8ff753, R = 60a9b89 (records fix); 10-min chunks (~36M frames each).
- **C passed 6/8, R 7/8.** Primary call (R >= 3 more) not met. Passes are real: door counter 80, missiles 0, map (5,7).
- Frames to first pass, paired by start and seed: R first in 6 of 8 pairs (R 0.1, 18.8, 6.2, 0.1, 0.1, 0.8, -, 2.0M;
  C 0.3, 0.6, 13.6, -, 0.4, 5.3, 19.9, -). Suggestive, not the pre-registered call.
- **Correction to 405f2d9:** "random play 0/450" was my probe's plain uniform random. The explorer, with its saves and
  inherited button styles, opens the door from an armed door-room save. So the red door is not a button wall.
- So the real wall is the one sd1 showed: in a big archive the door room is reached without missiles (sd1: all 15-19K
  door-room saves held 0), or armed door saves get few tries (rd2O944339: 250 armed door saves, 1606 room tries, no pass
  in its last 23M frames). Back to getting armed saves to the door and trying them: kit-tilt arm O did that once.
- The records fix is still a real bug fix (one-way test, first hit). Whether it helps or hurts overall needs a general
  bench; next: rb1 (C vs R from the rd1 shaft starts, 30 min).

## Dec 14 ~05:30: rb1, the records fix floods the archive with junk records; not merging

/tmp/rb1 on unit (MARK written before launch): C = c8ff753 vs R = 60a9b89 from the rd1 starts, 30 min, 16G.
- Primary/secondary calls: no. PASSED C 0/4, R 0/3; highest armed row C [8,8,11,11], R [10,11,12]. R998278 was
  OOM-killed (INVALID; R's archives are bigger).
- **Hurt:** R794427 reached 18 rooms vs C's 83 (others 86 vs 89, 88 vs 86).
- Cause: R794427 kept **410K record saves vs C's 53K**, topped by low-RAM bytes (75, 106, 10, 11: timers/counters).
  The cross-try comparison was a bug, but it acted as a junk filter: values from other tries made noisy bytes look
  two-way, so they failed the one-way test. Judged within one try, a ticking timer is one-way and passes.
- So: the door counter needs per-try jumps, and junk needs another filter. Open design question for Josh (e.g. judge
  one-way-ness across tries' *starts* too, or require the record to persist / be rare across rooms). Branch
  records-per-try stays unmerged.

## Dec 14 ~06:10: we had this already; ar1 launched on the existing wall tooling

Grepping after rb1: the Dec 4-7 red-door work already had most of what Dec 13-14 rediscovered: door-room saves hold 0
missiles (Dec 4 audit), the door counter $039F = 927 (Dec 7, kept as wanted; it resets on leaving the room), an
armed door-room save passing (Dec 6 door probe), and the tooling: bench.py WALLS ("red-door": armed in (5,8);
"long-beam"), go_explore --stop-when/--max-frames, forkbench.py race (equal frame budgets, crashes are errors).
Hand-copied bench scripts caused rd2's wrong grader glob and rd2/rd3's undersized caps. From now on benches use these.
**ar1** (/tmp/ar1/MARK.txt, written before launch): C vs O (--kit 4217) vs G (7 guessed bytes), tilt 3, code ed15d69,
rd1 starts x seeds 1-2, each fork `--stop-when red-door --max-frames 60e6`, 14G, 3 at a time. Score: arrivals armed.

## Dec 14 ~06:30: leftover-state hunt (read-only agent, kit-tilt branch; lifetimes checked)

Worker processes are spawned per chunk (go_explore.py:987, closed :1110), so every worker global lives one worker x
one chunk, pooled over whatever start saves that worker happened to get. Ranked:
1. Records.room_changes (explorers.py:381): which bytes are "rare" in a room depends on the worker's random mix of
   lineages, and each chunk re-pays the 500-step warm-up in every room.
2. Records.extremes (:382): record or not depends on what other lineages in this worker reached (Kraid HP 10 on A
   hides a 12 on B); each new chunk's fresh workers re-set extremes, inflating records_per_measure (choice weight,
   clearly_moving, finds). Load-bearing like last_values: the mixed history is the junk filter.
3. Records.last_values (:380): the bug found Dec 14 (rb1: fixing it alone floods junk).
4. _seen (:220): pickup candidates judged against every value the worker saw on any lineage; can miss a real pickup.
   Load-bearing (per-try reset = many more freeze probes).
5. go_explore `pending` acquisitions (:1024): confirmed by the next kept save from *any* lineage whose byte matches; not
   saved, so dropped at chunk end.
6. Choice.cached: weights reused for max(200, 0.1% of archive) picks; a top save can take ~1,000 picks in a row at 1M.
Possible: _waits_end hides a win check per worker; per-worker anchors can snap one room to different origins;
in_play only grows (one missed probe drops an item byte for good); Value.values keeps stale contexts; --serve and
resume carry different state (test_serve checks only archive equality). Harmless: hoard/explorers caches, states
packers, Known._last, journal route_owner, per-chunk seeds. Latent: emulator.memory(b"") silently reads the last state.
Suggested direction (agent): judge records/pickups against an explicit reference (the archive's own extremes and
records per measure, sent with each task) instead of a worker's accidental history. Not acted on: design for Josh.

## Audit (Dec 14 ~06:50) and ar1 stopped

- **ar1 was a broken bench; stopped at 07:15 after 6 of 24 forks.** Under run.py, `--max-frames` caps each chunk, not
  the run, so forks kept going until the 2900 s timeout (C and O ran 180M, not 60M). This is the third hand-copied bench
  script in a row with a budget or cap bug. Graded from the facts anyway (/tmp/ar1/grade.py; kept saves only):
  no arm arrived armed at the door (5,8) within 60M (C 0/2, O 0/2, G 0/2). Past the budget, only G got there:
  at 82M and 94M, while C and O ran up to 180M and never did. Two forks per arm, so this is a hint, not a result.
  Missiles-only (O) did nothing.
- **G's 0-frame chunks were not a bug: that is --stop-when working.** G's forks wrote goal.state (the red-door wall,
  armed in (5,8)), and C's and O's never did. Once the wall was met (chunk 1, at 82M total), each new chunk met it again
  within seconds and stopped. run.py has no idea the run is done, so it keeps starting chunks. The audit's guess about
  exp(21) tilt weights doesn't apply.
- **Audit recommendations:**
  1. Benches only through forkbench race or bench.py. Add a check that `--max-frames`/`--stop-when` inside run.py
     settings either fails or means per run. (Not done: code change, for Josh.)
  2. Find the G 0-frame chunks: done, see above.
  3. Test records junk-filter rules offline over rb1's facts. A rule passes only if it keeps 927 (door counter) and
     drops the timer bytes 75/106/10/11. This gives Josh a table to pick from.
  4. Check whether the door wall is dilution. dr1 passes in a few M frames from door saves, but rd2O had 250 armed
     door saves and no pass in 23M. Compare the per-try pass chance. If it is the same, the problem is choice share,
     and a coarse kit level in the place key fits better than more tilt.
- **ar2 launched (~07:45): ar1 done right.** Each fork is one go_explore process, so the 60M budget covers the whole
  fork and --stop-when ends it. Same seeds as ar1's chunk 0, so ar1's 944339 forks count for their first 60M. The other
  18 forks are 3 starts x 2 seeds x C/O/G. The plan is in /tmp/ar2/MARK.txt on unit. Expect it to finish around 12:00.
- **ar2 result: kit tilt does not help a save arrive armed at the red door.** Within 60M frames, arrivals (a save in
  (5,8) holding >= 5 missiles): C 1/8 (at 59.6M), O 1/8 (at 49.4M), G 0/8. Both pre-registered calls fail (neither
  arm beats C by >= 3). No fork was INVALID. After 60M, ar1's 944339 forks were the only ones to keep going, and there
  only G arrived (82M, 94M). That is 2 forks with unequal budgets, so it shows nothing. So arriving armed is rare for
  every arm (2 of 24 forks in 60M), and steering choice inside a place toward saves holding more doesn't change that.
  Next candidates, not yet tested: the dilution check (audit #4), a coarse kit level in the place key, and
  rebuilding the Dec 6 missile-floor hold.
- **Audit #4 (dilution), checked offline from the facts** (scratchpad dilution2.py, also at /tmp/ar2/ on unit).
  Tries started from any save in the door room (5,8), and passes found from them:
  - dr1 (forks started armed in the door room): ~2000-3000 door tries per 60M, about 2% of all tries. Passes in
    6 of 8 forks, about 13-16 per 1000 door tries where it passed.
  - Big runs (rd2, ar1, ar2): when they reach the door room at all, they give it a similar number of tries (700-2000,
    0.2-0.6%), but almost all of those are from unarmed saves, and there were 0 passes.
  So the door room gets enough tries. What it lacks is an armed lineage there. In dr1 every door save descends from an
  armed start, and a pass comes after a chain of saves that each spent some missiles (most passes come from saves
  holding < 5). rd2O had 250 armed door saves and only 140 tries from them, against dr1's ~2500 from its armed lineage.
  It's not the choice share of the room; it's that within the room, the armed lineage gets few tries. That points to
  splitting places by kit (a coarse kit level in the place key) rather than tilt, since tilt didn't help (ar2). Not
  built: it's a design call for Josh.
- **Why kit tilt didn't help (Josh asked).** Offline from rd2O944339's facts (scratchpad mixed.py, tiltcheck.py):
  places do mix missile counts (201 of 250 armed door saves share a place with unarmed ones), so the tilt had something
  to act on. But armed door saves got about the same tries as the unarmed saves sharing their place: 0.085 vs 0.075 per
  1M frames alive (age-normalized). Cause: the tilt is linear in held/largest held. The largest was 7, and the
  unarmed door saves mostly hold 2-4, so 5 vs 4 missiles is exp(3 x 1/7) = 1.5x, before the other weight terms.
  The door needs a threshold (>= 5), and "more is a bit better" barely tells 5 from 4. Untested fixes: a much stronger
  tilt (20: 5 vs 4 = 17x); per place, give most of the share to the saves holding the most (rank, not size); or
  rebuild the Dec 6 hold (missile floors), which is a threshold by design.

## Audit (Dec 14 ~12:50; ar3 running)

1. "Count door passes": a mix-up. --stop-when red-door fires on arriving armed in (5,8), not on passing. Not acted on.
2. The pre-registered call (>= 4/8 vs C's 1/8) only catches a huge effect, and same-seed forks don't pair (4 workers
   aren't repeatable). Use a measured number too: tries per 1M frames alive for armed vs unarmed door saves
   (tiltcheck.py) on ar3's facts. This is also the positive control: if rank tilt really acts, armed saves should get
   several times more tries. Acting: running it on every ar3 fork with door saves.
3. Grader bug: a fork that stopped on arrival with its armed save not kept was marked INVALID. Fixed in
   /tmp/ar3/grade.py (goal.state counts as arriving at the fork's last frame).
4. The "too weak" explanation is from the formula (1.5x share). Measured was 1.13x in tries, and the visit penalty and
   the value's scale sit between share and tries. So rank's ~20x share may be only ~7x in tries. Firmed up by #2.
5. Rank design points for Josh: each G byte adds a full e^3, so top-in-junk-bytes can beat top-in-missiles; and it is
   top-only (5 vs 2 is equal if some save there holds 7). Docstring now says "the top", not "rank".
- **ar3 result (rank tilt, kit-rank 10be1fc): no help arriving armed.** Within 60M: O 1/8, G 2/8, against C 1/8
  (ar1/ar2). The pre-registered call (>= 4/8) fails for both arms. Across ar2 and ar3, every arm sits at 1-2 of 8. The
  door-room positive control couldn't run, because forks stop on arrival, so armed door saves never got tried. Run
  instead over all places that mix missile counts (scratchpad topcheck.py): tries per 1M frames alive, the saves
  holding their place's most missiles vs the rest:
  - controls (ar2 C): 0.93x and 1.10x
  - amount tilt (ar2 O): 1.20x
  - rank tilt (ar3 O): 1.57x and 2.03x
  - rank tilt with guessed kit (ar3 G): 1.36x
  So rank tilt does act, but only ~2x in tries, against the ~20x in share it should give. Not yet known why. Candidates:
  - the places in the facts aren't the places choice used (the place key is relearned during a run);
  - top status changes over time (a save is top until one holding more arrives);
  - the visit penalty and the value's scale even it out.
  Finding out needs choice itself to log, at pick time, the share it gave top saves vs the rest. Reconstructing
  it from facts can't separate these.

## Code review (Dec 14 ~13:15)

No bugs in code (kit-tilt ed15d69, kit-rank 10be1fc, records-per-try 60a9b89). The review found flaws in my analysis
scripts, which weaken today's numbers:
1. **topcheck/tiltcheck only see saves alive at the end (confirmed).** In ar3O944339-1 only 60K of 304K saves keep a
   state, and they started only 79K of 225K tries. It also uses each save's final top status, not its status when
   picked. A retired save's missile count isn't in the facts (`supplies` is empty), so this can't be fixed offline.
2. **topcheck grouped record saves differently from choice (confirmed; fixed).** choice_group gives all of a room's
   records one share. Regrouped, the ratios (top vs rest, tries per 1M frames alive) are: controls 0.81 and 0.86, rank O
   1.17 and 2.06, rank G 1.14. So relative to control, rank tilt gives about 1.4-2.4x, not the ~7x expected.
3. **Part of the 20x-vs-7x gap is the visit penalty (from the formula).** weight = share / (1+n)^0.5, so tries grow
   like share^(2/3): 20x share gives ~7x tries at most.
4. **dilution2 counted kept saves past the door, not tries (likely).** One passing try keeps several saves, so dr1's
   "13-16 per 1000 door tries" is too high. The big runs' 0 still stands.
Takeaway: from facts we can't tell whether rank tilt reaches its expected ~7x. Choice would have to log at pick time
the share it gives top saves vs the rest. "The tilt doesn't change arrival" holds regardless (ar2, ar3).
- **Rank tilt does carry missiles up the climb; arrival was too coarse to show it** (Dec 14 afternoon). Josh questioned
  "favoring armed saves doesn't make a path that keeps them".
  - Live log (kit-rank d136b2b, kl1 in /dev/shm): a top save gets 14x share, 8.5x weight and 6x picks vs the rest of
    its place. So the tilt reaches the picks; topcheck's ~2x was its survivorship flaw.
  - Missiles stay hoarded (4217 in 27 of 28 relearns), so armed saves are kept.
  - Children of armed saves keep their missiles 98% of the time (ar2C914637-1, live saves; survivors only). So
    spending is not the leak.
  - Highest row an armed save reached on column 11 (the door is at row 5; scratchpad climb.py, live saves) in 60M:
    C [5, 9, 9, 11, 11, 12], O [5, 6, 6, 6, 7, 8, 9, 10], G [4, 4, 6, 7, 8, 9, 9, 10]. So the tilt arms carry missiles
    several rows higher (median ~6.5-7.5 vs 10) but mostly stall a row or two short within 60M.
  The pre-registered "arrived" call missed this. Next: a longer budget or a stronger tilt; the climb metric should be
  the primary call from now on.
- **kl1 final (30M frames, start 944339, kit-rank d136b2b).** Top save vs the rest of its place, per save, over the
  whole run: O share 12x, weight 3.9x, picks 3.1x; G share 29x, weight 11x, picks 9x. Most of the loss is between
  share and weight: the visit count, and the value's scale, which the log doesn't separate. Early in the run O was at
  6x picks; it fades as top saves pile up tries. The tilt reaches the picks, but at about a quarter of its share.
  Data was in /dev/shm and is deleted.

- **uc1: Josh's UCB rule ties the old rule on the climb to the red door (Dec 14, 15:23-16:39; unit /tmp/uc1 MARK.txt;
  code ucb e48d2da).** Both arms with the missiles-only rank tilt (--kit 4217 --kit-tilt 3). O: weight = 1/sqrt(1 +
  tries) x value scale x place share. U (--ucb): weight = 90th percentile of Beta(10 p + found, 10 (1 - p) + tries -
  found) x place share; p the value's guess of the chance a try finds something (a new place, or a save holding more
  than the one it beats); a save holding more than the one it beats starts untried. rd1 starts 944339, 794427, 914637,
  998278 x seeds 1, 2; 60M frames each.
  - PRIMARY highest armed row (>= 5 missiles) on column 11, door at row 5: O [5, 6, 7, 7, 8, 8, 9, 11], U [5, 6, 7, 7,
    8, 9, 9, 9]. U better: one-sided Mann-Whitney p 0.54 (bar 0.10). FAIL: a tie.
  - SECONDARY arrivals: 0 of 8 each (ar3 O had 1 of 8).
  - Pilot (3 min): top saves got 5.5x the picks of the rest of their place under U (kl1 O: ~3x); ~20% of tries "found
    something", much of it more of a hoarded byte (24 hoarded, several junk).
  - Reading: in most forks some save climbs higher than any armed save (any-save highest row 3-7), so the tries reach
    the upper shaft but not from armed lineages. Weighting armed saves harder, whether by tilt or by UCB, doesn't change
    that. Not yet known why (next: from the highest armed save, how often does a try climb a row vs from an unarmed save
    at the same spot). Facts were in /dev/shm and are deleted.

- **Why armed saves don't climb: missiles are spent and refilled on the way, and climbers pass the door's row one
  short (Dec 14 ~17:00; unit /tmp/uc1 climbtries.py, lineage.py on ar3 arm O facts).**
  - Single tries (150 steps, held buttons) from saves at each fork's highest armed row almost never climb a row: armed
    0 of 5760, unarmed 43 of 4800 (one fork). A climb is many tries long, so per-try rates can't compare them.
  - Replaying routes (all matched their saves byte for byte): missiles (4217) swing along every climbing route, e.g.
    5 -> 0 -> 2 -> 4 -> 5 (random SELECT + B fires them; enemy drops refill them; 5 is the most seen). The highest
    saves pass the door's row (5) at column 11 holding 2-4 missiles: 944339-1 went up to row 3 with 4, then fired all 4
    there. The door takes 5, so the arrival needs a full stock at row 5, not just "armed somewhere below".
  - Reading: "keep the save with more missiles at each place" can't carry a full stock up a climb where nearly every
    route spends some; the families that climb are the ones that spent. "Highest armed row" undersold progress.

- **The red door's real wall is one missile, picked up in the corridor (Dec 14 ~17:30; unit /tmp/uc1 refill.py,
  arrivals.py, corridor.py, topup.py on ar3 facts).**
  - All 3 arrivals (ar3 G998278-1, G998278-2, O914637-2) climbed column 11 holding 2-4 missiles, passed the door's row
    to row 4, came back into the corridor (row 5, columns 9-10), and topped up to 5 there from an enemy drop before
    entering (5,8). None was full on the climb.
  - 5 of the 13 forks that never arrived had hundreds of saves in that corridor, (5,8) included, but none holding 5:
    O944339-1 had ~800 live corridor saves at 4; others sat at 0 or 2.
  - From 4-missile corridor saves, one try (300 steps) reaches 5 in 1 of 3,200 tries over 4 forks (0.03%) and fires a
    missile in 26-42%. Tries spend missiles ~1,000x more often than they pick one up.
  - Reading: "arrive armed" doesn't need missiles carried up the shaft; it needs one pickup at the door, which random
    tries almost never get and often undo. Tilting choice toward saves holding more can't fix that by itself: the save
    with 5 has to be made first. Earlier "highest armed row" results (ar3, uc1) measured the wrong thing.

- **The missile pickup at the red door: fewer SELECTs cut waste but not the wall; the hard part is making a drop
  appear (Dec 14 ~18:00; unit /tmp/uc1 selectprobe.py, longprobe.py, before.py on ar3 facts).**
  - From 56 corridor saves holding 4, tries as explorers press buttons (START left out, which earlier probes wrongly
    included), SELECT actions at weight w: w 1: reached 5 in 1 of 2240, fired one in 34%; w 0.25: 1, 19%; w 0.05:
    0, 10%; w 0: 0, 7%. 4x longer tries (1200 steps): 0 of 1120 at w 1 and w 0.05. Fewer SELECTs: idea 1 FAILS.
  - The 3 arrivals' pickups (+1 or +2, at (5,9) or (5,10)): from the route's state 5 steps before, tries pick it up in
    3-31%; 25 steps before 0-28%; 100+ steps before 0-1%. The drop is already on screen a few steps before; making
    one appear (an enemy killed that drops missiles) is what's rare.
  - Reading: the stepping stone is "a drop on screen", which holds the same supplies as the saves around it, so the
    archive has no reason to keep it apart or push it (a shorter path to the same supplies replaces it).

- **Farming checks at the red door: drops appear often; a save showing one is the stepping stone; hand steering helps
  little (Dec 14 ~19:00; unit /tmp/uc1 fromdrop.py, farm.py-farm4.py on ar3 facts; diagnostics only).**
  - Sprite tiles 20 and 36 together mark a drop: from live corridor saves showing them (1-4 missiles), 10.5% of tries
    pick up a missile (411 of 3,900; one save 100 of 100); from saves not showing them, 0.2% (6 of 3,000). A failed
    fork (O944339-1) kept 32 such saves, one at 4 missiles.
  - From 56 corridor saves at 4 missiles not showing a drop (40 tries x 300 steps each): random tries (explorers'
    buttons, no START) put a drop on screen in 16% of tries and pick up a missile in 0 of 2,240. Making drops isn't the
    hard part; getting to one before it vanishes is.
  - Hand button rules (Metroid-specific, diagnostic only), missiles rose / energy rose / fired one, of 2,240:
    aim at the nearest enemy + tap beam, 10-30% random: 10 / - / 43-63%; plus walk to a visible drop: 11-16 /
    63-101 / 43-63%; random but walk to a visible drop: 3 / 17 / 34%. At best 0.7% per try. The rule fires more
    missiles, likely because some saves start in missile mode.
  - Reading: the strongest lever found is a kept save with a drop on screen (50x), which Go-Explore can retry; the
    archive doesn't single these out (whole-screen look not rare, same supplies). A per-tile novelty ("a sprite tile
    rarely seen in this room") might. A hand steering rule gained little, so a learned button policy is unproven here,
    not disproven: the rule may simply be poor.
  - Per-tile rarity singles them out (raretile.py): ranking live corridor saves by their rarest sprite tile's count
    among those saves, drop saves rank at median 0-14% from the top in 6 forks; in 4 of 6 every drop save is in the
    rarest 5% (G914637-2: 8 of 37, O944339-1: 6 of 32).

## Audit (Dec 14 ~18:50; after the red-door probes)

Top recommendations (auditor, code and scripts read only), and what I did:
1. The probes' tries weren't the explorer's (300 steps, keep 0.9; real: 50 steps, 200 in 10%, keep 0.90-0.99), so
   absolute rates (drops in 16% of tries, firing in 26-42%) are per ~6 real tries. -> Reran fromdrop with real tries,
   per fork (fromdrop2.py): saves showing tiles 20+36 pick up a missile in 1.6-26% of tries (4 fork groups; most of it
   from a few saves, many drop saves 0), saves not showing them 1 of 4,000. The stepping-stone result holds, lumpy.
2. The steering rule mixed coordinates: 0x30D/0x30E don't match Samus's on-screen sprites (coords.py, 12 saves). ->
   Confirmed. "Hand steering gains little" is not evidence about learned steering; withdrawn as such.
3. Missile mode at save start: $010E = 1 in 1 of 12 corridor saves, exactly the one where B taps spent missiles. ->
   Confirmed; future probes split by it.
4. "Tiles 20+36 = drop" rests on 3 pickups and few distinct drop events. -> Partly addressed by (1); still open: check
   the pickup happens where the sprite was.
5. Tile rarity was ranked after the fact in a 3-cell window; online, rare tiles include explosions and missiles in
   flight. -> Open: rerank over the whole room with only what was known at each save's creation, report precision.
6. Proposal A must keep drop saves (a shorter path to the same supplies replaces them), with a hand oracle as positive
   control, a shuffled placebo, a fast mark from corridor saves, held-out starts, and the push strength fixed before.
   -> Needs Josh.
7-9. UCB bugs: a find from a save beaten mid-try went to the retired save; found is lost on compaction/resume; the
   archive-wide rate double-counted inherited tries. -> Fixed on branch ucb (Archive.heir; --ucb refuses --serve and
   --resume; rate over live saves).
10. uc1 can't support a verdict (n=8, live saves only, wrong metric, three changes at once). -> Agreed; uc1 is not
   evidence that UCB doesn't help.
Carried over: count door passes (Dec 14 12:50 #1) still not acted on.

- **Audit follow-ups: tiles 20+36 are the item; fair tile rarity fails; the learned value finds drops by itself
  (Dec 14 ~20:00; unit /tmp/uc1 pickwhere.py, fairrank.py, learnpick.py; real explorer tries throughout).**
  - The item: in 152 of 153 pickups from saves showing tiles 20+36, those sprites vanished at the pickup.
  - Tile rarity done fairly (whole fork, each save ranked by tile counts among earlier live saves of its room): the
    rarest 5% hold drop saves at 4-7% vs a 2-5% base; recall 7-13%. Drops are common game-wide. Proposal A (rare tile)
    FAILS; the corridor-window result was an artifact.
  - Learned value: boosted trees (value.py's settings) on raw memory, labels from 16 real tries per save ("did
    missiles rise"), ~2,800 saves per fork sampled over the whole game plus up to 300 drop saves. Trained on G998278-1,
    O914637-2, G914637-2; tested on O944339-1 (a held-out start): AUC 0.96 for "rose"; its top 5% rose in 25.7% of
    cases vs 1.8% base and show a drop in 54% vs 13%. Top bytes: 517 (sprite page), 4217 (missiles), 0, 1222, 149.
  - Reading: the value under --ucb, whose target counts a counter rise as a find, can in principle single out drop
    saves with no special code. Caveat: here every save got 16 labelled tries; in a run the value learns only from
    tries actually run, far sparser. And drop saves must still survive the keep rule (a shorter path to the same
    supplies replaces them).
- **lk1: keeping one save per sprite look doesn't get the explorer through the red door; it costs 2-3x the saves (Dec 14
  21:20-23:45; unit /tmp/lk1 MARK.txt, grade.py; code ucb 91c4e0f, all arms --ucb --kit 4217 --kit-tilt 3).**
  - Arms: U today's keep rule; L --kind-by look (saves holding the same at a place are copies only with the same set of
    visible sprite tiles); P --kind-by placebo (a hash of system RAM mod 8: about as many extra saves, unrelated to the
    screen). rd1 starts x seeds, 60M frames, stop at the red door armed.
  - Stopped early at 8/7/7 forks (Josh wanted speed; the power check said n=12 only shows a ~4x effect).
  - Arrivals: U 1/8 (914637-1 at 42.7M), L 0/7, P 0/7. No other fork ever kept a corridor save holding 5.
  - Cost: live saves U 29-39K, L 53-136K, P 92-121K; frames/s U ~76K, L ~51K, P ~47K; memory peak U ~5.5G, L/P ~11.7G.
  - Offline first (keeplog/keeppairs/poolsim, unit /tmp/uc1): the path rule threw out 97.7% of visits showing a drop,
    26% only for a shorter path; those thrown-out drop saves picked up 4.1% vs 0.4% for the kept one, and the value
    would have kept them (3.8%). A random pool of 4-8 kept a drop save in busy spots only 25-54%; one-per-look 100% at
    4.4x the saves. Real but small: it didn't turn into arrivals.
  - Grading note: missile drops never show as acquisitions (no freeze), so corridor pickups were read from saves rows'
    supplies (5+ missiles in row 5, columns 8-10). In ar3 and lk1 that only ever happened in forks that arrived.
  - Mishap: scp'ing a longer one.sh over the running one made three forks' bash resume mid-line after their run
    (exit 127, logs clobbered); their facts were intact and hold no corridor save with 5.
  - Reading: the kind slot (GameProfile.kind) stays as the plug-in seam; --kind-by look is dropped as a candidate.

## Audit (Dec 15 ~01:00; after lk1, sw1, ph1, qb1 running)
- (1) "Deleting kit tilt lost the climb" confounded tilt with --ucb's one-try value: every non-climbing run was --ucb
  at discount 0. Checked from the facts: highest row on column 11, ar2 C (no tilt, no --ucb, discount 0.95) 2,3,4,4,5,9;
  ph1 U (no tilt, --ucb) 5,5,6,7,7,7,8,10. Acted: ACK corrected; the --ucb value got its horizon back (fd84918).
- (2) Option A's offline check (family finds within N tries) was biased (forks stop on arrival; tilt inflated armed
  lineages; live saves only) and N would be a second definition of worth. Acted: dropped the check; adopted the audit's
  target instead: 1 - (1 - found)(1 - discount x best kept save's chance), one fit, no N.
- (3) sw1 can't give a verdict (metric changed after launch, 30M < typical arrival, cap near peak); ph1 can't separate
  push from none (neither arm reached the corridor); qb1 tests the door step, which is easy alone, while full runs fail
  on how tries are spread. Acted: climb-step bench cb1 measures the real stall; graders refuse crashed forks and are
  dry-run on known outcomes first; MARKs name same-commit, same-machine baselines.
- (4) --ucb had never won but was used by habit; push/swarm results logged below. Not yet acted: "count door passes"
  (carried since Dec 14 12:50).
- **sw1 (swarm, thinkpad, 30M frames, --ucb, no tilt): 0/8 vs 0/8, no verdict** (budget below typical arrival times;
  swarm archives smaller, 20-31K vs 23-50K live saves; same speed). Unit-tested --swarm on branch swarm 286eb55.
- **ph1 (push, unit, 60M, --ucb, no tilt): 0/8 vs 0/8; neither arm reached the corridor** (top rows U 5-10, H 6-10),
  so push had nothing to carry. Offline first (push_check.py): replays from the stronger save landed in the child's
  room 86%, holding more 45%, ~86 frames per improved child; the mechanism works, it wasn't the bottleneck. Branch push
  eba0c1f. Grader once read push's replay-frames figure as the fork's frames (fixed).
- **qb1 door-step bench: neither --swarm nor --push helps from a corridor save holding 4 (Dec 15 00:05-02:10; thinkpad
  /dev/shm/qb MARK.txt, gradeqb.py; swarm 286eb55, push eba0c1f; all --ucb, no tilt).** 8 corridor starts (from 2
  forks that never arrived) x 3 seeds, 5M frames: U 12/24 arrived; H: arrived 11/24, median frames inf; S 7/24. Paired sign tests: push
  sooner 7 / later 10 (p 0.83), swarm 6 / 9 (p 0.85). All 64 forks exited 0. Caveats (audit): seeds don't pair across
  code; times from the last progress line are coarse. Reading: from one corridor save plain search arrives about half
  the time within 5M; full runs failed there on how tries are spread, not on button pressing. Swarm dropped; push parked
  on its branch until runs reach the door.

## Code review (Dec 15 ~02:45; reorg f040e20, push eba0c1f, swarm 286eb55)
- Fixed (c6a7643, suite 139 passed, fingerprints unchanged):
  (1) Confirmed, old: a try kept ONE find per place: a later visit that neither beat nor was beaten by the earlier
  replaced it (5 missiles/30 energy lost to 4 missiles/99 energy), while the archive keeps every unbeaten save. The
  worker now keeps what keep.kept keeps.
  (2) Confirmed: --ucb's value (since fd84918 a whole-future chance) entered the Beta beside per-try counts: a
  little-tried save stayed ~3x too hopeful (0.96 vs 0.31 at a 20% rate). The value now ranks, the archive's per-try rate
  sets the level. cb1's UL arm ran fd84918, before this fix.
  (3) A fork whose loaded value is the other kind stopped on an assert; now a SystemExit naming why.
  (4) The replay now checks that its live saves are exactly those whose states the facts hold.
- Being fixed (helper, test-first): (5) superseded records retire without History remembering them, so after a relearn
  old record values come back as new; WorkerLog forgets pruned places at a relearn; History.kept pops a pruned visit
  even when not beaten. (7) "new" decided in three places (Rooms.kept, History.first_sighting, the worker).
- For push's merge (parked): replay tries counted as picks by replay.py; Replays.tries grows without bound.
- Quality: holds_more written twice (archive, push); the labels schema hard-codes Metroid's "energy".

## cb2: climb-step bench, learned value vs placebo vs default (Dec 15 ~04:00; reorg c6a7643)

Same 8 stalled climb saves (rows 7-9 on column 11), 20M frames each, seeds 1-2 on the unit and seed 3 on the
thinkpad, 24 pairs. Pre-registered in the session scratchpad (cb/MARK2.txt).

| arm | reached row <= 5 | arrived at red door |
|---|---|---|
| D2 default (no --ucb) | 6/24 | 0 |
| UL2 --ucb, learned chance value | 5/24 | 0 |
| US2 --ucb, shuffled value (placebo) | 2/24 | 0 |

- Highest row, UL2 vs placebo: unit 6-5, thinkpad 2-2. **The learned value did not beat the placebo** (primary
  test fails). With only ~4 value refits in 20M frames, this bench can't show what the value does over a long run.
- Highest row, D2 vs UL2: 11-6 for D2 (two-sided p ~0.33). No winner.
- Decision (per MARK2's rule, with no winner → the simpler arm): the power-on run pw1 uses the default settings.
  Cost: --ucb gets no long-run test in pw1.

## pw1 power-on runs and the armed-climb autopsy (Dec 15 ~03:35-06:00; reorg 93039b3, default settings)

- Launch note: one giant chunk (`--minutes 100000`) buffers every fact in memory until the chunk ends (journal.write);
  D1 reached 14 GB in 30 min. Relaunched as C1/C2 through run.py/supervise (15-minute chunks): ~4 GB between chunks.
- After 4 chunks (~1 h, ~370M frames each): C1 115 rooms (missile tank, 1 energy tank), C2 110 rooms (no missile
  tank). Both climbed column 11 to row 1 and sit in the red-door corridor with ~20K saves there, **every one holding 0
  missiles** (diagnostic, missile byte read by hand for grading only). C1's chunk 3 found 0 new places.
- Autopsy on C1 (diagnostics in the session scratchpad pw1/armedvalue.py, armedtries.py):
  - The learned value already prefers armed saves at the climb's foot: cell (12,11) armed median 0.015 vs unarmed
    0.006; (11,13) 0.012 vs 0.005. Higher up the run's other cells, no difference.
  - Tries from column 11: armed ~2,700 vs unarmed ~180,000 (1.5%). Rows 13-15: armed tries climb as often as unarmed
    (6.5% vs 6.4%) and keep their missiles (22 of 2,696 climbed but lost them).
  - Row 12 is the wall for armed saves: 0 of 306 armed tries got higher vs 1,173 of 14,770 unarmed (8%). Armed saves
    there hold median energy 6 (max 22) vs unarmed 20 (max 98), and 26% of their tries die vs 8%.
  - So: the missile trip drains energy and no lineage ever refills energy while holding missiles. The value points
    at armed saves, but those are nearly dead. The missing step is "hold both" (farm energy without spending
    missiles), not "carry missiles".
- Open question for Josh: how the generic search should come to hold several spendables at once (Pareto keep already
  keeps such saves if any try makes one; nothing steers toward making one).
- **hc1 (thinkpad, c6a7643, pre-registered):** 8 C1 saves on row 11 (cols 14-16) holding 5 missiles, 4 with energy
  51-72 (H) and 4 with 11-13 (L), plain search, 20M frames, 2 seeds. Arrivals at the red door H 0/8, L 0/8, but
  **uninformative**: from a fresh archive no fork even reached column 11 (they wandered 28-41 map cells; armed saves
  reached (11,13) in 14/16). A fresh-archive fork can't redo in 20M frames what the run's archive took ~300M to map.
  Benches for this wall need the run's own archive (resume a snapshot), not a lone start state.
- pw1 at chunk 6 (~1h45m): C1 115 rooms (missile capacity 10), C2 114 (capacity 5); 1 and 0 new discoveries in the
  last chunk: stalled below the red door, as gen9-gen15 were.
- **"Beats" never fires across lineages (C1, cell (11,14), newest hoard list).** The list has 129 entries; 34 vary
  among saves in that one cell. Healthy armed saves (5 missiles, energy >= 50) beat unarmed ones on every entry in
  **0 of 2,000** random pairs; the armed one holds less on a median of 4 entries (junk counters). So everything gated
  on keep.beats is inert for the red-door trip: holds_more credit (found_something), Attention takeover, and the
  parked --push (it replays a beaten save's tries from the save that beat it). It also keeps the Pareto front wide:
  345K live saves at chunk 3. This, not the value, is why healthy armed saves never take over the unarmed route: the
  value already ranks armed saves higher at the climb's foot (above).

## Audit (Dec 15 ~06:50; after the pw1 autopsy, A1 running)

Top recommendations, and what I did:
1. A1 (--ammo-novelty) is paid for the graded event (first armed save per cell, (5,8) included): **primary changed to
   "door opened"**, armed-at-door secondary, compared at equal frames. Done (unit MARK).
2. --ammo-novelty uses metroid.ammo_companion (a missile detector fit to one game) to decide what's news: **A1 is a
   diagnostic, never a baseline.** Done (MARK). The trade-off (a second "armed" copy of the map after the pickup) is
   now written there.
3. A failure of A1 can't separate "missiles aren't the wall" from "energy blocks too"; a stronger test resumes C1's
   stalled archive with/without the flag plus a placebo arm (random non-ammo byte), 3-4 seeds. Not done yet (needs a
   big resume; see memory "unit crash on big resume").
4. Free facts checks (done, below): energy along the armed route, and respawns.
5. Guards: every MARK gets a positive-control arm that must reach the tested regime in a dry run (cb1, ph1, sw1, hc1
   never did); graders cut at equal frames. Adopted from now on.

Facts checks on C1 (diagnostic reads of 4217):
- **Every armed save at column 11's foot came by dying**: (14,11), (13,11), (12,11) armed saves are 100% respawned
  (a continue keeps missiles, restarts at ~30 energy; ~6 at the foot). No walking armed save reaches column 11.
- The two shafts join only through a bridge at row 7 ((7,12)). Walking armed saves climb column 13 from the missile
  rooms: (11,13) median energy 16, ..., **(8,13) 284 armed saves, energy median 11, max 14; none ever at (7,13),
  (7,12) or anywhere on column 11 above row 12.** Unarmed saves fill those cells (24,699 at (7,13)), having come down.
- So the wall is climbing column 13 armed with energy left; healthy armed saves (energy up to 97 on row 11) never
  replace the drained ones on the way because keep.beats can't fire across the junk hoard list (above). Same wall
  as gen9 ("up column 13 to row 9 at best", Dec 5).
- Also C1 stopped for memory at chunk 9 (exit 5: facts on /dev/shm count toward the scope). Caps raised to 22G for
  C1 (resumed) and A1 (set in place).
- **What blocks "beats" (C1, (11,14), healthy armed vs unarmed, 2,000 pairs):** the armed save holds less on 1574 in
  72% of pairs, on the group 1232-1239 in 33%, on 1833 30%, 1867 27%, 801/802/1836 27%, and energy (263) 24% (a fair
  block). Single-entry blocks are rare (1574: 35, 1386: 17, 263: 7). So no one junk byte is the problem: a fix needs a
  general rule for which hoarded bytes "beats" compares. Tried offline and rejected: "persists across a room change"
  (parent->child pairs span whole tries; energy and missiles change across rooms as often as junk, ratios 1.5-2.0).
- pw1 at ~09:30 MST: A1 (--ammo-novelty) 620M frames, armed best climb row 13, 0 finds in its last chunk; C1 973M,
  armed best row 11, 0 finds. Neither opened the door.

## Robust keep: the refill prior and the value trim (Dec 15 ~10:00-11:20; branch robust-keep 5df0cd5)

- **Offline study (C1 facts + 10.7K replayed steps):** what separates player resources from the junk blocking
  keep.beats. Per hoarded spendable: rooms where it was topped up in small steps / rooms where saves hold it: energy
  0.74, missiles 0.84; the 15 blockers 0.00-0.16; but the timer 1574 0.79 (at parent->child level its resets look
  small) and two unknowns (769 0.74, 76 0.38) also pass. Rejected: damage lift (misses missiles), fire lift (weak),
  value across a room change (1.00 for everything), changes while idle (energy 0.42 vs enemy tables 0.47), "big
  jumps" (clean at step level, washed out at the tally's parent->child level).
- **Dropped metroid.ammo_companion** (Josh: cheating; branch no-ammo-rule 454d623). Missiles qualify unforced.
- **--refill-prior:** a spendable is hoarded only if topped up in small steps in >= 0.3 of the rooms where it's held.
- **--value-few 3:** at each chunk start, each place keeps its 3 most valued saves per holdings group (same items, same
  spendables held or not), as a recorded prune; the replay repeats it. Backstop for junk that passes the prior (1574).
- Smoke (thinkpad, 6 x 2-min chunks + a forced restart): the trim fired at every chunk start after the first fit
  (146-380 prunes) and the resume replayed it without divergence.
- **rk1 running (unit):** R1, R2 from power-on with both flags, seeds 1-2, vs C1/C2's stalls. Primary: door opened by
  1.23B frames (MARK on the unit).
- **rk1 relaunched as R3/R4 (ba8f611)** after R1/R2's first chunk showed history flags still hoarded (fix: under the
  prior, a byte that goes up and stays counts only if a pickup raised it; refilled share 0.2). Hoard lists: 6-7
  spendables (energy, missiles, 1574, 40, 769, 811, 1032) + item bits, vs ~85 before. Chunk 0: 110 and 108 rooms (C1:
  95), ~70K live saves (C1: 147K). Value trim at chunk starts: 2.3K-10K prunes.
- **First armed arrival at the red door in a hands-off run without hand help: R4, 384 saves holding 5+ missiles at
  (5,8), first at 407M frames** (armed highest climb row 4). R3 at 469M: none yet, armed best climb row 9. Baseline at
  equal-or-more frames: C1 0 by 1.23B (armed best row 11), C2 0 by ~0.8B. Door not opened yet (the primary).
- **R4 opened the red door at 475M frames** (first save at (5,7), parent at (5,8) with 21 energy; 1,461 past it by
  645M; items 1 -> 2). R3 at 695M: no armed arrival, armed best climb row 8. Route check on R4: armed saves along the
  side shaft and up column 11 hold energy up to 97-98 at every cell ((8,13): 5,065 armed, max 98; C1: 284, max 14),
  and ~60% of them replaced a save (keep.beats now fires): healthy armed saves carry the frontier, as the autopsy
  predicted. Which flag did it is open (leave-one-out next).

## What the learned value learned (Dec 15 ~13:00; R4's newest model, scratchpad pw1/dissect.py, b4221.py, clock.py)

- Ranks by total gain: energy 263 #1 (and its ones digit 262 #3: never on the hoard list), missiles 4217 #12 (C1:
  #771 before any door), item byte 4216 #785; 852 of 3,309 bytes used; the top byte carries 4% (C1: 26%). Its
  predictions barely correlate with area/map row/col/energy alone (|r| <= 0.1).
- **Byte 4221 (0x107D) is the game's play clock**: +1 every 256 frames exactly while in play (mode 3), frozen
  otherwise; 4222 is its high byte (r = -0.80 with 4221's wrap). The value uses it with r = -0.30: a lineage that got
  here in less play time is rated higher. Its own learned stand-in for "shorter path / fresher branch"; not a
  resource, no prior to extract.
- Built from this: **--monotone-prior** (branch monotone-prior 48c273c, on robust-keep): the hoard list's spendables
  and counters (not item bits) become xgboost monotone constraints, so more energy/missiles/tanks never lowers a
  save's value, from the first fit (Josh: missiles counted for little until the door first paid for them).

## Audit (Dec 15 ~13:00; rk1 done, M1 and L2 running)

Top recommendations, and what I did:
1. **"Robust keep caused the door" isn't solid:** the primary is 1 of 2 opened (R3 censored at 1160M), not 2 of 2;
   the baseline code (93039b3) still had the ammo rule; flags bundled; same seeds don't pair (15-min wall-clock chunks
   aren't reproducible); R1/R2 -> R3/R4 and 0.3 -> 0.2 were forking paths. MILESTONES corrected. Done.
2. **Offline mechanism checks** (done):
   - Refill share fixed to count only rooms where the byte is held (811 scored 1.20; commit 23c99a4, test). Sweep on
     R3/R4 tallies: resources and look-alikes 0.62-0.97, every other spent byte <= 0.14, so any share 0.2-0.5 lists
     the same bytes (the 0.3 -> 0.2 change only mattered in the first chunk). Still passes: 1574 (timer), 40, 769, and
     bytes held in 3-5 rooms (811, 775).
   - On C1's own live saves under a refill-style list (items + 263, 4217, 40, 769, 1574): healthy armed beat drained
     armed 14-20% of pairs at (11,14), (11,13), (10,13) (old list 0-1%); healthy armed beat unarmed 23-39% (0%). The
     prior alone unblocks beats partly; the look-alikes block the rest, which is what the trim backstops.
3. **n=1 can't separate M1 or L2 from R3/R4** (log-time spread ~0.64; ~8-13 runs per arm for a 2x effect). The design
   that can: forks from a shared pre-wall snapshot, 6+ per arm (refill only / trim only / trim with a shuffled value /
   monotone on-off), endpoint an armed save at (7,12) or (8,13) with energy >= 50. Planned next; M1 and L2 run on as
   demos only.
4. **Guardrails:** --monotone-prior forces "more is better" on every counter on the list, including the timer 1574 and
   unknowns 40/769 (cost, now stated). few = 3 is untested and the trim is permanent. The Metroid profile thresholds
   (small 16, small_share 0.99, spent_ratio 2, rare 0.01, min_rooms 2) were tuned to Metroid answers and steer search:
   for Josh to rule on.
5. **R4's next wall** (stalled at 121 cells after the door): Bombs behind a second red door through Norfair lava
   (FINDINGS Dec 4). Next: R4's armed+healthy saves along the lava route, from its facts.
- R4 toward Bombs (facts at ~1.17B): the Bombs door room (0,5,25) reached at 726M (2,932 saves, 438 armed, armed
  energy max 46) and (0,5,24) beyond at 920M (255 saves, 185 armed); area 1 (Norfair) 29 cells, all with armed saves.
  No Bombs yet. Slow progress, not a stall.

## Value dissection (Dec 15 ~15:00; R4's newest model; subagent, scripts in the session scratchpad va/)

- **It mostly memorizes.** Refits on 300K tries rebuilt from the facts: held-out deviance barely beats a constant
  (time split 1.125 vs 1.236; unseen map cells 1.527 vs 1.533). Rank correlation train 0.08 vs held-out 0.01-0.02.
  It still ranks somewhat: its top 10% of saves earn 2.1-2.6x the mean (a 4-input labels model: 3.5x).
- **Only energy carries held-out signal** (shuffling 263 costs +2.2% deviance); shuffling 13 of the top 30 bytes
  *improves* held-out error (RNG, frame timers, object slots: e.g. 45/46 change ~25 times per 100 frames; 784, 989,
  1601 take nearly all 256 values within a cell).
- **The clock (4221) is a splitter, not knowledge:** clock replaced by noise does as well or better held out; the
  tries' real earnings vs clock within a cell are +0.035 while the model's link is -0.20. "Stuck lineage" not
  supported; "older save from when the ground was fresh" partly (+0.48 with found time within a cell).
- **It ranks fuller saves lower:** on 3,000 real saves, raising energy lowers the value in 99% (by ~45%), missiles
  0 -> 10 in 93%; within a cell armed beats unarmed in only 43% of pairs, healthy beats drained 40%. Causes: a real
  but tiny one-try pattern (drained saves find 0.054 vs 0.045 per try, they sit near enemies and new ground) blown up
  by the model (data -0.005, model -0.13), plus an era confound: the 20K uniform PAST sample supplies 69% of the
  training window's finds (6.6% vs 1.5% find rate) from an early era when saves had low energy, no missiles, low
  clocks and respawn flags, so "looks early" gets paid for old finds.
- Suggestions: (1) keep --monotone-prior (energy's free shape is backwards); (2) drop noise-like columns by a general
  rule (change rate or within-cell cardinality), or a per-fit held-out permutation check; (3) fix the training mix
  (weight PAST down, or give "how far into the run" as an input set to now when predicting).
- Implication for rk1: the door came with a value that is weak and partly backwards. The keep-rule change (refill
  prior) is the better-supported cause; the value trim may help mainly by thinning the archive (audit), which the
  fork race (trim-only arm) can check.

## Code review (Dec 15 ~15:30; 93039b3..monotone-prior)

Fixed (commit on monotone-prior; tests 140 pass, refcheck refA 819 a8372ed99a379394 unchanged):
- B1 (confirmed): --refill-prior on a tally from before Dec 15 silently dropped energy and missiles; now refuses.
- B2 (confirmed in code): a loaded value waited MEMORY (50K) tries before refitting, so forks and resumes would
  never fit under --monotone-prior (the fork race's monotone arm would have played the unconstrained model). The
  model now records the set it was fit under; a different set refits after FIT_EVERY tries.
- B3 (confirmed): value_trim let unscored saves take places of the few, pushing out the best scored save.
- Tests that passed with the feature broken: the refill-share test (rewritten through learn), the trim test.
Noted, not fixed: B4 holdings_group splits on any plain hoard byte held or not (timer 1574 doubles groups; design);
B5 replay event order relies on Journal.__init__ logging only hoarding 0 (no failure today); quality: misleading
"hoarded only because acquired" log under the prior, three hand-synced entry classifications in hoard.py,
REFILLED_SHARE belongs with the GameProfile thresholds.

## R4 at the Bombs: the frontier is starved of tries (Dec 15 ~16:40; facts at ~1.8B frames)

- R4's frontier is the left edge of (0,5,24)/(0,5,25) (armed saves stop at x ~5,524). Armed saves there have energy
  up to 94 (median 46): resources are not the wall this time.
- Of 6.8M tries in the run, **245** started from armed saves at that edge (0.004%); 18% of them found new places and
  none died (run-wide about 1.5% of tries find anything). The rest of (5,24)/(5,25): 12K tries, 10% found new.
- Only 27 live saves remain in (5,24) (value trim, 3 per group per place); ~380K live saves elsewhere share the
  attention. Choice weight = 1/(1+tried)^p x place share x value^0.5, and the value's spread is weak (10/50/90%
  of value/mean 0.02/0.15/1.5) and not reliably pointed at the frontier (value dissection above): the frontier gets
  what any long-mined spot gets.
- Implication: the next wall is attention to the productive frontier, a choice/value problem, not a keep-rule one.
  Candidates: a save's own observed find rate (UCB, --ucb, lost cb2 when the value was a one-try chance), a stronger
  value tilt once the value is fixed (quiet inputs + era), or credit that decays with a place's mined-out-ness.

## Do the value options make the value predictive? (Dec 15 ~17:30; offline refits on R4's tries, subagent, scratchpad vc/)

- Five refit arms with value.py's own code (current / quiet / era / quiet+era / quiet+era+monotone), training sets as
  value.py builds them (50K newest + PAST sample), 13 time splits and 3 unseen-cell splits. **None makes the value
  predictive:** held-out rank correlation 0.02-0.09, top-10% lift ~2x in every arm; no arm beats a constant on more
  than 6 of 13 time splits (find rates swing 7.4% / 2.8% / 1.3% between windows).
- Era ranks slightly better (rho 0.09 vs 0.07) but predicting "as of now" breaks its scale: -43% deviance vs constant
  on unseen cells. Keep it off as built. Quiet: about neutral. Monotone: fixes energy's sign (+10 energy now +0.1%
  instead of -1.2%; +5 missiles +4-7%), no ranking gain.
- Frontier (R4's left edge of (5,24)/(5,25), 27 live saves; their tries find 20% vs 4.8% run-wide): every refit
  ranks them ~99th percentile when it has seen tries from them or their cells; with both cells' tries held out only
  the era arm still does (one fit). **R4's own production model ranked them at the 20th percentile** while the
  arm-0 refit (same inputs) ranks them 99th: an unexplained gap, likely the production training rows (tries from
  retired saves, targets built from its own rolling models, the PAST sample). Unresolved.
- Reading: the value learns "this spot has been paying off" from the spot's own tries, but doesn't generalize from
  what saves look like. That is a per-place (or per-save) observed find rate, which choice could use directly.
- **The ceiling is low: tries are mostly luck** (scratchpad vc/ceiling.py, R4's 6.8M tries in time order, scored on
  the last third, 5.1% found something). A save's own past find rate (shrunk to the run's rate): AUC 0.60, top-10%
  lift 1.65x; its place's: 0.59, 1.69x; both: 0.59, 1.72x. The RAM-only refits' lift (1.8-2.5x) is as good or better:
  the value isn't failing, the target is noisy. Track record and RAM say different things; the Dec 13 offline test
  combined them (--value-context: AUC 0.73 -> 0.78, top-10% share 36% -> 44%). Next (Josh): context as value inputs,
  recorded per try as it was when the try was made.
- **Context columns help (offline, R4; scratchpad vc/ctx.py):** memory + 5 archive columns as of each try (save's
  tries and finds so far, its place's tries and finds, saves kept at the place). Medians, time / cell splits: rho
  0.067/0.036 (memory) -> 0.111/0.081 (memory+context); AUC 0.596/0.607 -> 0.605/0.651; lift 1.80/2.10 -> 1.89/2.62.
  Context alone: the only positive time-split deviance (+6.7%). Monotone: nothing measurable on top. **Frontier with
  both cells' tries held out: memory 76th percentile (4% in top 10%) -> memory+context 90th (56%).** Live-only
  training doesn't explain the production model's 20th percentile (a refit on all tries incl. retired: 98th); the
  live run's fit history (rolling targets, caching) is the remaining suspect. Next: --value-context in value.Inputs.
- **L2 (thinkpad, --refill-prior alone, seed 2, ba8f611): missiles at the red door at 1012M, door opened at 1060M**
  (448 saves past it by 1184M). Same seed with the value trim (R4): 407M / 475M. So the refill prior alone opens the
  door; the trim may speed it (one pair). Door openings so far: old keep rule 0 of 2 (C1 1.23B, C2 ~0.8B); refill
  prior 2 of 3 (R4, L2; R3 not by 1160M).
- **R4's finds are everywhere, all the time** (scratchpad frontier_share.py, r4copy, 200M-frame windows): ~5% of tries
  find a new place in every window from 200M to 1.8B frames (7.8% in the first); ~22K places find something per
  window, and those places' next-window find rate equals everyone's (e.g. 0.045 vs 0.044 at 1.8B). The value's
  target (new places, fine-grained) is dominated by micro-novelty spread over the whole map; R4's Bombs edge (~20%)
  is 4x average but a few dozen saves among ~380K earning a steady 5%. So neither the value nor attention can single
  out the frontier from finds alone. Design question for Josh: weight finds by coarseness (new room/item >> new spot),
  or give the value a separate target for new rooms.
- R4's memory restart (13:28) and the settings change after it cost it most of 13:30-17:00 in archive replays (~4M
  saves each): restarts of big archives are expensive; K1/U1/K2 should stay under their memory stop lines.

## Audit (Dec 15 ~19:00; rk2 grid 3 running, K runs about to start)

Bugs it found, all verified and fixed (branch audit-fixes 80451ce; 155 tests; refcheck unchanged):
- A (confirmed by a 2-s check): a saved value lost Inputs.context, so every chunk start of a --value-context run fed a
  context-trained model without its context. Now every Inputs field is saved by name, with a round-trip test each.
- B: each pick summed tries/finds over every save ever kept (~2.3M in late R4); place totals are now cached per
  weights refresh. C: --find-weights has no effect under --ucb (chance target); noted in its help.
- K1/U1 were stopped before launch and K2 (thinkpad) had crashed on restart (a stale worktree): no run used the bugs.
Other points:
- **rk2 plan history** (until now only in scripts and the unit's MARK): pre-registered endpoint armed-bridge from M1 at
  143M; dry runs 1-2 failed the positive control; snapshot moved to M1 at 286M (m1late), still failing; endpoint moved
  to healthy-climb (fixed before forks ran on it; R4 417/5053 pass, C1 0/4990); grid 1 (seeds 11-15) OOM-killed after 2
  forks, grid 2 (21-24) after 2 more, grid 3 (31-34) graded alone; grids 1-2 finishers reported separately. The
  endpoint measures the keep-rule mechanism, not progress; base resumes an archive built by the robust arms; no
  value-placebo arm, so "trim through the value" vs "trim by thinning" stays open; n = 4 per arm.
- Find weights: 10 and 0.1 are a ratio chosen by eye from one run; the general form is weighting each find kind by its
  own running rarity. Its worry that item-set churn (4231-4234) makes rooms "new" at every pickup was checked: those
  bytes rose in only 1-2 of R4's 110 pickup freezes, like real items (4216: 3, 4218: 2). Not bookkeeping-on-every-pickup.
- ctx.py's "frontier 90th percentile held out" used end-of-run context that includes the held-out tries' own
  finds: it shows the value reading the track record, not generalizing. One frontier cluster.
- K comparisons should be same-machine, same code, and use a within-run measure as primary.
- Ranked next: a positive control for attention at R4's Bombs edge (fork from its 27 edge saves, tries forced there);
  place age (frames since a place was first found) as a general frontier signal; the production-value puzzle.

## Complexity review (Dec 15 ~20:30; branch prune-flags) and Josh's decisions

- Root of the recurring resume bugs: replay works where the facts store what happened (retirements, hoard lists,
  kept rows) and breaks where it must decide again what the live run decided (whether a save inherits tries, the
  value's training tries). Direction: store decisions as facts; keep rebuild code flag-free.
- Other weaknesses: options have no single home (argparse object written to at runtime, a separate worker Settings,
  settings.json re-read per chunk, policy parameters defaulting to off so a forgotten flag silently gets the old
  behavior); Value is a 12-field tangle with an order-dependent API and a model-only save; explore_chunk has no
  plain-English layer; Archive holds the run's whole world; one idea has several names (hoard list: keep_more /
  hoarded / listing / hoardings; holdings: supplies / holds / held; "kind" x3; "found" x5; "place" x3; two Records
  classes); per-refresh sums over the whole archive; the replay-equals-live test covers the archive only.
- Plan, in order: (1) one frozen Options record per run, validated and stored, no off-by-default policy parameters;
  (2) one word per idea, renamed in a behavior-free commit; (3) decisions stored as facts + tests that compare
  everything live vs rebuilt and fail when a flag is removed; (4) Value split into plain data and functions;
  (5) a readable top layer for explore_chunk and counters instead of whole-archive sums, after a speed baseline.
- **Josh's decisions:** a run's options are **fixed per run** (stored; a resume or fork with different options is
  refused; to try a change, fork or start a new run). A resumed value's **loaded model is a prior** (only the model
  is saved; it refits on the normal schedule; no special first-fit delay).

## R4's Bombs wall, seen (Dec 15 ~19:40; scratchpad edge/)

- Edge control (thinkpad, 4 x 20M frames of plain search from R4's armed edge saves, robust keep, fresh archives): none
  got past column 24 on row 5 (they wandered back over rows 6-7). Not a simple attention starvation.
- Frames from two edge saves show a Chozo statue holding an item ball on a ledge above a long horizontal tunnel; the
  saves sit at the tunnel's left end (solid rock, not a door). **All 48,472 of R4's saves in (5,24)-(5,26) are at one
  height (y = -2160): the tunnel. None ever got up to the statue's ledge.** The earlier "leftmost x" frontier and the
  missile probe looked in the wrong direction.
- Next: a diagnostic from the tunnel's right end (uncurl and jump) to see whether random play is missing a short
  specific move, and whether 16-px places register the climb out at all.

## rk2 graded (Dec 15 ~19:50; grid 3, seeds 31-34, endpoint healthy-climb from m1late, 100M budget)

| arm | reached | frames (M) |
|---|---|---|
| base (old keep rule) | 2/4 | 26, 84, >100, >100 |
| refill | 3/4 | 33, 36, 43, >100 |
| robust (refill + trim) | 3/4 | 19, 52, 56, >100 |
| mono (+ monotone) | 2/4 | 44, 65, >100, >100 |
| full (+ quiet + era + monotone) | 1/4 | 51, >100, >100, >100 |

One-sided permutation p vs base: refill 0.25, robust 0.20, mono 0.51, full 0.79; mono vs robust 0.84. **No arm
separates** (n = 4; the race can only see large effects). Grids 1-2 finishers (reported separately, all reached):
mono 13M, full 31M, refill 41M, mono 14M. Reading per the audit: a mechanism check from one archive state, not
progress. The full-run evidence stands: door openings old keep rule 0/2, refill prior 2/3.
- **Cleanup progress (Dec 15 evening; branches options -> glossary -> decisions, each refcheck-unchanged, 148-149
  tests):** (1) one frozen Policy per run, stored, a mismatched chunk refused, no off-by-default policy switches
  (26 tests had relied on them); (2) one name per idea in three behavior-free commits (hoard_list, holdings,
  copy_kind vs byte_roles, RecordSpotter, most_productive, choice groups, Segment.candidates, Value.slot_users);
  (3) decisions are facts: saves.inherits and tries.found, so replay never re-decides and no longer reads --ucb,
  and the live-vs-replay test compares every Archive field automatically; (4, first half) a loaded value model is a
  prior refitting on the usual schedule. Left: Value as data + functions, explore_chunk's readable layer with
  counters instead of whole-archive sums, flag-reach tests.
- K1/U1/K0 at ~1 h: K1 373M frames, 117 cells, armed best climb row 9; U1 305M, 106 cells, row 10; K0 (thinkpad)
  90 rooms at chunk 2. No door yet.
- K runs at ~2 h (80451ce): K1 (context + find weights, seed 1) 308 armed saves at the red door, first at 695M, door
  not yet open, armed climb row 1; U1 (context + ucb, seed 1) 559M, armed best row 8; K0 (context, thinkpad, seed 1)
  296M, row 13. Earlier armed arrivals without context: R4 407M, R3 1005M, L2 1012M: K1 is within that spread.

## Dec 15 night: look-ahead bug, 64 px reverted, supply rules, narrow value

- **Look-ahead bug (K1 dissection).** Under --value-context, kept saves were predicted without context, so the onward
  term was ~0 and the value saw one step ahead. K1, U1, K0 (all context runs) are void for value questions. Fixed
  (4df18f1): kept saves are judged on their own context; every fit logs the onward share and warns near 0.
- **64 px places stall exploration.** Same code and seed from power-on, ~85M frames: 64 px reached 15 rooms, 16 px 42.
  V1/W1 at 64 px held 16 and 9 cells after ~400M frames. The climb's small steps aren't kept. Default back to 16 px
  (c29f23f). The offline 64 px check had measured storage only.
- **Supply rules (supply-rules branch).** Josh: two kinds of supplies. Paired poke tests on R4 saves: judging by fine
  places, the "timer" 1574 looked like a supply (drift) and energy didn't (deaths respawned elsewhere); by screens with
  death as a loss, energy is clear (172 better / 0 worse, p 3e-52) and 1574, 40, 769, 811 show nothing. Missiles show
  nothing at random spend sites (they only matter at doors), but a button spends them: B raises the drop rate 0.00 ->
  0.85; no button does that for the others (START only pauses). "Rooms only entered right after spending": no use.
  Rule: hoard a spendable if a button spends it OR zeroing it costs screens/lives; junk re-judged at 2x live saves.
- **Narrow value (narrow-value branch).** R4 tries, predicting a new map place on held-out tries: hoarded bytes + place
  AUC 0.847 vs all memory 0.810; armed saves at the red door 56th vs 44th percentile (50 tries). For "found anything"
  (clock records included) memory wins 0.588 vs 0.554. Josh: light inputs first, the bitter lesson only at a wall.
- Runs: V2 (K1 flags, fixed value, 16 px) and S2 (+ supply rules) on the unit; N2 (+ narrow value) on the thinkpad.

## Audit (Dec 16 ~00:50; V2/S2 on the unit, N2 on the thinkpad)

Top points, and what I did:
- **Supply rules ratcheted junk on** (fixed, cc56242): junk was judged again but a "supply" verdict stuck, and the
  button rule had no significance test. 769 was junk 5x in S2 and "supply" in N2. Now Fisher's exact test on two
  separate samples, both verdicts judged again at 2x. On R4, 10 seeds: missiles/energy supplies 10/10, 1574/769/40
  junk 10/10. Also fixed: acquired non-item bytes skipped the rules (N2's counters 1337/1349/1350); a junk byte's
  twin could stand in for it unjudged; the poke probe leaked worker state between paired tries.
- **The 119-room plateau is the red door** (checked): R4 had 117 cells before opening it; V2 has 119, all but the
  room behind the door. The wall is still arriving armed; the value work aims at it.
- **N2 vs S2 is confounded** (machine, 4 vs 9 workers, context 3 -> 7 columns adds place to every context run, hoard
  list differs, fits per frame ~2x). V2 vs S2 is clean but n = 1. To do: a same-host narrow pair on current code, with
  a shuffled-value placebo arm.
- **Health line can be fooled** (to do): new kept saves look like untried groups, so "untried group = good" alone
  gives a high onward share. Add a shuffled-memory onward share as a placebo line.
- **Verdicts and FindRates are live-only** (to do): a restart re-judges everything. Store verdicts as facts.

## Dec 16 ~03:00: place grain curve; supply rules stable; S2 at 190 rooms

- **Grain curve** (power-on, S2 recipe on 77c74a5, 4 workers, 15 min, seed 1): 16 px 85 rooms / 20K live saves at
  39M frames; 32 px 19 / 2.6K at 55M; 64 px 18 / 2.0K at 54M. The cliff is between 16 and 32 px: a climb's small
  steps aren't kept. No efficiency win from coarser places in Metroid; save bloat is the junk filter's job. 16 px stays.
- **Supply rules after the code review** (two disjoint halves of one sample, fresh probe state per try), R4, 9 seeds
  (the 10th hit the time limit): missiles and energy supplies 9/9; 1574, 769, 40 junk 9/9.
- **Code review Dec 16** (fixed in 77c74a5): a new room counted once per kept save there; a pick refreshed only the
  chosen save's cached value though the context is the group's; the two button samples were often identical; the
  probe's state swap was per byte, not per try; --value-narrow with an empty list read all memory; a resume or fork
  at another --place-grain wasn't refused.
- **Death detection** is Metroid's game-mode byte (metroid/memory.py:82). Energy passes the supply rules mostly via
  deaths, so a missed death would count a respawn's screens as a gain. To check: whether the generic respawn flag
  catches what the mode byte does, so "died or respawned" could be the loss.
- S2: 190 rooms at chunk 8. S3 (S2 recipe, current code, seed 2) started; V2 stopped (118 flat since ~350M).

## Dec 16 ~05:50: S2 in Kraid's room, not yet a kill

- S2 entered Kraid's fight cell (2,29,10) at 1183M frames, then stopped twice for memory (347K live saves, peak 15.0
  vs 13.4 GB). Resumed 04:45 with --keep-saves 250000 and an 18G cap (S4, just started, stopped for room).
- In Kraid's cell by 1474M: 1654 saves (253 live), but **at most 5 missiles held** (654 with 4, 469 with 5) while the
  run's capacity reached 20: the lineages that took expansions aren't the ones that reached Kraid. Only 2222 tries
  started there (~1-2% of the run's tries). Half its finds are record places (1099, 1651, 262...), some likely clocks.
- Reading: the Kraid wall is the red-door wall one level deeper: arrive with more ammo and give the frontier more tries.
  Candidates (general): the value already prefers armed saves within a cell; a frontier share of attention ("place
  age", parked since the Dec 15 audit); records from clocks diluting the finds that matter.
- S3 (seed 2, current code): 122 rooms at chunk 15, not past the plateau yet. N2: 212 rooms, 3 items.
- **Kraid probes (Dec 16 ~06:30).** Random single tries never kill Kraid: 0/2000 from S2's 40 Kraid-room saves (0-5
  missiles, 500 steps) and 0/100 from the bench save (cache/kraid-honest-farmed.state: 99 energy, 10 missiles) even at
  2000 steps; a kill needs saves chaining partial damage. The explorer on current code (77c74a5, S2 recipe, 4 workers,
  15 min, 36M frames) from the bench save: no kill, but Kraid's HP is kept as records (slot byte 1035: 39 records,
  90 -> 58): fight progress is chained. Same picture as Dec 7: an energy/ammo wall (the Dec 7 kill came from a 299
  energy, 15 missile save, ~1 in 3). S2's Kraid-room saves hold 40-80 energy and <= 5 missiles. Lever: arrive richer
  (more tanks and missiles), the red-door lesson one level deeper.

## Audit (Dec 16 ~07:00; S2 in Kraid's room, S3 stuck, N2 at 218 rooms)

- **S3 was void: my supply-rule change dropped missiles** (fixed, 811a9f8 + 50b6b6c). S3 (77c74a5) judged 4217 junk,
  supply, junk and missiles left the list at ~250M: splitting one sample in halves left too few reacting sites, and
  "can't tell" read as no. Now: too few spend sites (< 15 per sample) can't tell and keeps the byte; enough sites
  where no press differs is a decided no; a supply leaves only after two junk verdicts in a row (a WARNING line on
  the first); judged again as saves made double (--keep-saves caps live saves). On S3's and R4's saves, 5 seeds each:
  missiles and energy supplies 5/5; 1574 junk 5/5; 769 and 40 junk 4-5/5 (misses keep). S3 stopped; S3b (seed 2,
  50b6b6c) started.
- **"The supply rules got S2/N2 past the plateau" is suggestive, not shown.** Clean pair S2/V2 is n = 1; N2 confounded;
  code 77c74a5+ adds place numbers to every --value-context run (S3b is not exactly S2's recipe). What the two passing
  runs share: missiles hoarded all along, junk pruned.
- **Where S2 loses ammo:** the armed lineage stops at (28,10) (max 10 missiles, 110 saves with >= 10); the cells past it
  hold <= 8, Kraid's room <= 5. Levers for the Kraid wall, cheapest first (to do): (A) ammo or energy: the bench save
  with missiles zeroed vs not, Kraid HP fall; (B) rich saves compete with poor ones in one holdings group under
  --value-few: tries and value rank by missile count at (28,10)-(27,11); (C) frontier share: finds per try by place
  age decile in S2; (D) clock records gain attention via records_per_measure: drop measures that rise with no input.
- Also noted: item sets flicker in S3 (729&255/731&255 as items; 60 -> 270 sets); kraid_near.py copies the sqlite into
  /dev/shm (move to disk); gradepw can't see missiles while they're off the list.
- **Kraid wall: not ammo, not arrival; attention (Dec 16 ~08:45).** Near Kraid in S2 no save is both armed and healthy
  (10+ missiles: energy 1; 6-9: 11-16; 1-5: 42-55; 0: 44-62), and tries per save are about even (1-2) across them.
  Bench from Kraid's room, current code (50b6b6c), 4 workers, 15 min: with 10 missiles Kraid's HP 90 -> 58 in 36M
  frames; **with missiles zeroed 92 -> 28 in 21M** (n = 1 each): beam damage chains, missiles aren't needed. S2's
  Kraid-room saves (55-62 energy, like the bench's 99) got ~3.4K tries over ~300M frames, a few M frames of fight,
  against ~20M of focused fight in the bench. Lever: the share of tries the newest places get (place age, parked
  Dec 15); offline check next.
- **Frontier and records, offline on S2's tries after 600M (Dec 16 ~09:30).** Per 1000 tries by the start place's age
  (frames since first found), youngest tenth first: new map places 30.7, 2.8, 1.6, 0.97 ... 0.2; new record places
  166, 134, 131, 100 ... 37. Young places pay ~10-100x more in map finds per try but get the share every decile gets
  by construction (the youngest 25M-frame tenth of places: 10% of tries); records are 85-99% of new places at every age,
  so "found something" (choice's credit) mostly means "set a record". Plain found per try even favoured old places
  (0.12-0.15 vs 0.08-0.10). A clock filter doesn't explain the flood: only 5 bytes change in >= 90% of idle seconds in
  >= 90% of 30 saves (24, 25, 45-47) and none sets records; the record bytes are enemy-state slots (1022, 1085, 1117,
  1101, 1069...) and the slow play clock 4221. Next (for Josh): credit map finds and records separately in choice and the
  value, or a place-age (frontier) share; either is one generic change, tested as a pair.
- **The record flood is enemy countdowns (Dec 16 ~09:45).** S2's biggest record measures are enemy-slot bytes counting
  down 250, 249, 248 ... in one room (1035, 1083, 1099, 1067 in rooms (10,-7), (10,-3), (12,-10), (4,10) ...): ~250
  records each, one per tick. Direction doesn't separate them (one-way down 10K measures, both ways 40K, 87% of
  record places). Proposal (not built, for Josh): a record counts only if the byte doesn't keep moving the same way
  with no input from the record's save (one idle second: a countdown keeps falling, a boss's HP doesn't). Generic,
  ~1 s of emulation per record. Alternatively credit map finds and records apart in choice and the value.
- **Kraid killed on the bench by the current code (Dec 16 ~11:45).** --quiet-records (ca7e2c6: a record counts only if
  the byte doesn't keep moving with no input) on the S2 recipe, from cache/kraid-nomissiles.state (bench save, 99
  energy, missiles zeroed), 4 workers: seed 1 (15 min) Kraid HP 91 -> 26 in 25M frames, no kill (without the flag 92
  -> 28 in 21M); **seed 2 killed Kraid in 206 s / 4.2M frames** (HP records 12, 8, 4, 0). The learned-value explorer
  can win the fight when its tries go there; quiet records keeps the fight's records. Not yet hands-off: Q1 (thinkpad,
  S2 recipe + quiet records, seed 1, --keep-saves 200000) started; Q2 (seed 3) starts on the unit when S2 ends.
  N2 stopped for memory (exit 5) at chunk 30, 222 rooms.

## Correction (Dec 16 ~11:30): S2 never reached Kraid's room

Cell (2,29,10), which I called Kraid's fight cell from the bench save's label, is the room east of Kraid's room.
Kraid's room is (2,29,8) (metroid/memory.py KRAID_ROOM; the bench states kraid-honest, start-kraid, after-kraid all
label (2,29,8) with Kraid type 0x0D at y ~158, 96 HP; kraid-honest-farmed (2,29,10) shows only the fake Kraid). S2 had
0 saves in (2,29,8); its nearest was the door cell (2,29,9), first at 1134M, armed (5+) from 1187M. Every "in Kraid's
room" above for S2 means "next to his door". From the S2 dissection: only 1,109 tries (0.014%) started at (2,29,9),
264 from armed saves; a 300-step try from an armed save there crosses 4.2% of the time (100 steps: 1.2%; 4 missiles:
~0%; positive control with 20 missiles: 9.8%). Tries average ~73 steps: about 2-3 crossings expected, 0 seen.
The bench kill stands: kraid_dead reads the game's own statue flag, and a 6-minute rerun from the same (2,29,10) save
with missiles zeroed entered (2,29,8) (no kill that time; multi-worker runs don't repeat exactly).
Other dissection points: records 66% of new places overall, 77-79% late; countdown-like measures ~0% of late tries
(the "countdown flood" read from record counts per measure was wrong about where tries go: no single measure takes
more than 0.2% of tries; choice is spread flat, ~225 cells at ~1% each); the end value (approximate context) barely
separates armed from unarmed (51st vs 49th percentile; 83 of 181 cells); byte 1115 (enemy HP) was once judged a
supply by the pre-fix rules; byte 125 sat undecided 17 chunks; tries/s fell 4x with live saves (cap at 250K).
- **Room share (Dec 16 ~12:40).** S2's choice weights, split by factor on its rebuilt archive (S2's code, final value):
  the door cell (2,29,9) holds 168 of 275K live saves (0.061%) and got 0.050% of the weight: no factor starved it, it
  was simply small; record places are 18% of live saves and 75% of the weight (record momentum). The earlier "35x
  suppressed" read came from a loose room mapping (withdrawn). --room-share (room-share branch, 730f9ce): every room
  with live saves weighs the same, saves split it by their usual weights. On S2's final archive: door cell 0.05% ->
  0.28%, records 75% -> 62%, Kraid's lair 36.6% -> 35.2%. Pair on the unit: Q2 (quiet records, seed 3) vs RS2 (quiet
  records + room share, seed 3). S3b stopped at 122 rooms (chunk ~20).

## Audit (Dec 16 ~13:00; Q2 vs RS2, room share, Kraid grading)

- **One run per arm will be decided at the red door, not by room share.** At ~600M frames 2 of 4 runs on this recipe had
  opened it (S2, Q1), 2 hadn't (S3b, Q2: 114 rooms at 592M). Compare Q2/RS2 only on frames after each one's first
  door-cell (2,29,9) save. Better test: snapshot Q1 at Kraid's door and fork with/without the change, 3 seeds each.
- **Room share likely helps arriving but caps the fight**: every screen gets 1/R, which cancels record momentum between
  rooms (Kraid's HP records are what momentum pushes) and leaves the value only within-room ordering. "Room" is a
  256-px screen, not a game room (the door cell's saves span 3 screens). Josh: not elegant; the scaling problem needs a
  frontier signal that doesn't grow with the archive. Kept running as one data point; direction is age as a value input.
- **The bench kill may not be the value's doing** (~3 fits in 4.2M frames): MILESTONES reworded; needs a shuffled-value
  placebo bench (3 seeds each) before claiming it.
- Grading: kraid_near.py rewritten (WAL-safe backup copy, door and room columns, docstring right); the bench wall
  "kraid-fight" starts one room east of Kraid; README says "to Kraid's room" for older runs, to re-check.

## Code review (Dec 16 ~14:00; 77c74a5..730f9ce) and two answers

- Fixed (eb94f82, both shown by the reviewer's demo tests first): a junk byte getting "can't tell" stayed junk and was
  probed again at every relearn (now kept, judged again when saves made double); the countdown test let a countdown at
  its floor or reloading stay a record, and dropped a boss hit by a shot already in flight (now a countdown changes 4+
  times in the idle second). Not fixed: Policy JSON grows with each new field, so older pinned runs can't be resumed on
  new code (known; only matters when continuing an old chain); --room-share leaves the value no say between rooms
  (Josh to confirm; direction is age as a value input instead). 166 tests, refcheck unchanged.
- **Kraid heals on re-entry**: from 128 bench saves with him hurt, 20 of 20 leave-and-return cases came back to 96
  (left at 71-79). Fight progress counts only within one visit; what sets him apart is how far one visit can push.
- **The value isn't noise because of its target** (S2, 400K tries, one-step classifiers, last 80K held out): AUC for
  new map places 0.812 (all memory, today's target), 0.858 (holdings + place), 0.875 (map target + holdings + place);
  adding place age lifts the youngest tenth's rank 53rd -> 74th percentile; Kraid's door saves rank 74th-82nd under
  every model. The live value's weak say comes from its use (all memory, square-rooted, per-save multiplied).
  Next (Josh: "fixing that and unsoftening seems like the right call"): narrow inputs + age, value at full strength.
- **Value fix launched (Dec 16 ~13:50).** value-age branch f32f0b9: place age in the context (saves made since the
  place was first found) with a younger-is-never-worse prior; --value-full (no square root); with --value-narrow. Smoke:
  age is the top input, onward share 63%; half of tried saves scored near the floor (strong focus: watch rooms vs Q at
  equal frames). Pair on the unit: Q2 (quiet records, seed 3) vs VA2 (+ value fix, seed 3); VA1 on the laptop (seed 4,
  6 workers); Q1 on the thinkpad (seed 1, furthest: a candidate snapshot at Kraid's door). RS2 stopped (room share
  superseded).
- **Where tries go and what pays, per chunk (Dec 16 ~14:30; /dev/shm/pw1/young_split.py on the unit).** Young = the
  start save within 500 saves of its place's first save. New map places per 1000 tries:
  Q2 c0: young map 9% of tries / 270, young records 11% / 9, older 80% / 8; c1: 4% / 219, 9% / 4, 87% / 4;
  c2: 3% / 150, 14% / 2, 84% / 2. VA2 c0: young map 12% / 152, young records 14% / 7, older 74% / 1.3.
  Young map places pay 30-100x the rest, and their share shrinks as the archive grows (Josh's scaling point, measured);
  young record places pay no better than old ones. Place age alone lumps both young kinds together. Candidate
  refinements: a map-or-record input for the value, and a target of new map places plus rarity-weighted records.

## Dec 16 afternoon: value targets, records, drift window, attention structure (offline on S2 unless noted)

- **Value targets** (one-step models, 400K tries, last 80K held out; inputs holdings + place + age + is-record): AUC for
  new map places / young map percentile / young record percentile / door percentile: today's any-find 0.793/39/44/74;
  map + rarity records 0.772/44/50/80; map + records from non-drifting measures 0.771/43/52/81; map only 0.828/51/43/82.
  Records swamp map finds by count (583K record places vs tens of thousands of map places), so per-level rarity can't
  balance them. Built (record-budget c8870ba, untested in a run): --record-budget, a record earns the share of its byte's
  range (of 256) it newly covers in its measure (each measure worth at most one map place).
- **No-input window** (one live save per screen, 2 s settle, game over stops a window): play clock flagged in 21% of
  rooms at 1 s, 54% at 3 s, 76% from 5 s; enemy hit-point bytes 0% to 10 s (1% at 30 s); Kraid's hit points never
  (bench save in his room). 5 s chosen (Josh guessed 3-5): --quiet-records now tests each measure once that way.
- **Kraid heals on re-entry**: 20/20 leave-and-return cases back to 96.
- **Attention fixes vs S2's final archive** (choice weights rebuilt in S2's code): Kraid's door cell 0.035-0.05% as run;
  coarse old places (one unit per screen for places older than 10K-1M saves): 0.04-0.06%; auto-focus (power on the
  weights to hit 500-20,000 effective saves): 0.016-0.054%, worse as focus rises. At S2's end the door is old (found at
  1134M, run ended 2.35B) and young places are all records: place age reads "found recently", not "frontier", and
  focus amplifies what the weights already like. Missing: a frontier signal that doesn't fade (open neighbours,
  unreached space beyond), to discuss with Josh.
- **Kraid bench baseline** (value-age f32f0b9, quiet records, 4 workers, 15 min, from beside his room, missiles
  zeroed): 0 kills in 4 seeds (25-36M frames each); with this morning's 1 of 2, about 1 in 6.
- Runs: Q2 (quiet records, seed 3) through the red door by chunk 20 (159 rooms); VA2 (value fix, seed 3) at the
  plateau, 119 rooms at chunk 8; Q1 flat at 120; VA1 stopped (laptop needed for Josh's work and offline checks).
- **Open-neighbour frontier, offline on S2:** 192 of 271 screens with live saves (71%, holding 62% of live saves) border
  a never-visited screen; most of those are rock or off-map. Kraid's door screens are flagged but so is nearly
  everything: adjacency alone is useless. A lasting frontier signal needs to learn which neighbours are reachable
  (from tries that cross or turn back): for Josh.
- **Kraid bench: kills happen early or never (Dec 16 ~18:20).** Same code (d20052a) plain vs --record-budget, 4
  workers, 15 min, from beside his room with missiles zeroed: budget seed 22 killed Kraid at 279 s / 6.1M frames
  after 3 value fits (top inputs all context, no memory bytes): too early for the budget to have steered, likely a
  fluke for it. This morning's kill also came at 4.2M frames. Every no-kill run (10 so far, 16-38M frames each) went
  on 3-6x longer without one. Two explanations to separate: the value pulls tries away from the fight as it fits, or
  the fight chain breaks (Kraid heals on leaving; damaged-Kraid saves replaced). Next: Kraid's lowest HP over time and
  his room's share of tries, from the remaining runs' kept facts. Also: the record-budget bench earlier was 0/4 and
  the plain baseline 0/4 (different commits).
- **Kraid bench over time (Dec 16 ~19:00; d20052a, plain vs --record-budget, seeds 21-24).** Kills: plain 1/4 (seed 23
  at 2.1M frames: one lineage took Kraid 51 -> 0 within 0.1M frames), budget 1/4 (seed 22 at 6.1M, after 3 fits): the
  budget makes no visible difference. In every no-kill run new lows of Kraid's HP stop within the first 1-5M frames (at
  24-42 HP) while his room keeps ~18-27% of tries for another ~10M frames, then the share collapses to 1-8% around
  14-18M (the value learning the room stopped paying). So the fight chain stalls first; attention leaves later.
  Suspect (Dec 7): an energy wall, the saves that hurt him most being nearly dead. Checking: Samus's energy against
  Kraid's HP on kept saves (2 seeds, data kept).

## Audit (Dec 16 ~19:10; q2door race, Kraid bench, d20052a)

- **The q2door race couldn't report a crossing and was too weak; stopped.** --stop-when never set through_at (fixed,
  37ecede); 2 seeds x 200M frames expects ~0.5-1 crossings per fork, so only a ~10x effect could show; every arm
  dropped Q2's 7-column value (the new code reads 8) and started with no value and the age rule, so "control" wasn't
  Q2's recipe and the value arm amplified age against an old door. --log-thin ran once on 250K saves before any value
  fit. Redesign: a finer door measure (tries from door-cell saves, armed or not, per 10M frames x a probed crossing
  chance), more seeds, shorter forks.
- **Bug fixed: drifts() had no death guard** (37ecede): a near-dead save beside Kraid could die in the 7 s wait and mark
  his hit points a clock for good in that worker. Now can't-tell, not cached. Also: probes keep their own drift cache.
- **Open bugs** (not fixed yet): log_thin re-ranks survivors each chunk (a group of 16 shrinks 5, 3, 2) and thins
  record places, which can drop the lowest-Kraid-HP lineage; Records.gain_of gives a measure's first record 0;
  replay.prior silently drops a model on a chain resume (warn in metrics).
- **Corrections to today's entries:** "every no-kill run" stalled early rests on 4 analysed runs, 3 of them with
  truncated series (the lowest-HP script crashed on 3 runs, printed 12 lows max, and the databases were deleted); plain
  24's attention fell ~3M after its last low, not ~10M; "the value learning the room stopped paying" is a guess (a
  shuffled-value placebo would separate it from scheduled events). MILESTONES' "explorer with the learned value kills
  Kraid": today's kills came at 2.1-6.1M frames, at or before ~3 fits; untested against a placebo.
- **Energy wall, one seed (ke-31, plain, no kill):** saves in Kraid's room with his HP 0-29: 4, Samus's energy median
  2 (max 13); HP 45-59: energy 8; HP 60-96: median 59-89, max 99. The deepest progress is nearly dead. Seed 32 keeps its
  database for the audit's other hypotheses (tries going to high-HP saves; progress not recorded; no missiles).
- **Energy wall, second seed (ke-32, plain, no kill):** the 8 saves with Kraid at 34-37 HP have Samus at 0 energy
  except two (19, 90); saves with him at 60-96 have median energy 79. Two of two: the progress lineage is nearly dead.
  log_thin now keeps one save per doubling age band and skips record places (0352222). The q2door control fork ran
  its full 200M frames without entering Kraid's room.
- **Correction and confirmation: total energy.** The energy numbers above read only the current 0-99 (energy_of); the
  bench save already holds 2 full tanks (299 total). Re-read with full tanks x 100 + current (ke-32): Kraid HP 80-96:
  median 259 (max 279); 60-79: 129 (max 199); 34-44: 0 (one 990 is Samus mid-death). The fight spends all ~300 energy by
  the time Kraid is near 35: the energy wall holds. Levers (general): arrive with more tanks; refill mid-fight (small
  enemies' drops; keep.beats already prefers more energy at the same Kraid HP); lose less energy per damage.
- **Refills don't help: nothing to refill from (Dec 16 ~21:30).** --record-refills (e845a86: holding more while a
  measure sits at a try's record level re-offers that record place) vs plain, same code, 4 seeds each, Kraid bench:
  plain 2/4 kills, refills 1/4; deepest saves at ~0 total energy in both. Direct check: 200 random tries from inside
  Kraid's room (cache/kraid-honest.state), 51K steps in the room: Samus's energy rose 0 times. Option 2 (refill
  mid-fight) can't work in his room; dropped as a direction (flag stays off). Across today's benches from beside his
  room (~300 energy, missiles zeroed, 15 min): 5 kills in 16 runs (~30%), and keep.beats already keeps the healthiest
  save at each Kraid HP. The blocker for a hands-off kill is reaching the room and giving it enough tries; more tanks
  (option 1) raises the odds per attempt.
- **Q2's value ranks Kraid's door saves near the bottom, though they pay 4x (Dec 16 ~23:30).** Q2's own last value
  model (code ca7e2c6) on its 260K live saves: door-cell saves (2,29,9; grading only) rank at the 10th percentile
  (armed) and 21st (unarmed). Yet Q2's 270 tries from door saves made 0.62 new places per try vs 0.16 elsewhere
  (14% vs 8% died). Pruning by value would delete every door save (at a 50% cut, 12/353 survive, 0 armed). Log-thin
  (by age) also cut armed door tries ~20x in the door race (1 seed). The value, not pruning, is the thing to fix:
  likely the fit sees ~5 door tries in a 67K-try sample, too few for a leaf. Next: offline refits on Q2's data
  (balanced weight per place group; an explicit find-rate input) scored by door percentile and held-out AUC.

## Audit (Dec 17 ~01:00; door race v2, rare_arms, Q3/Q4)

- **Door race v2 final (armed door-cell tries per 10M frames; 40M-frame forks from Q2's snapshot, e845a86):** control
  10.7, 6.7, 8.5; value (--value-narrow --value-full) 10.7, 7.7, s13 see log; prune (--log-thin) 0.5, 0.7, s13. No fork
  entered Kraid's room. **Caveats (audit):** every fork logged "saved value model not loaded" (Q2's 7-column model vs
  8-column code) and refit from scratch (11-14 fits), so no arm ran Q2's value; the scorer counts tries from the
  snapshot's door saves only, which log_thin itself deletes, so the prune arm partly scores its own pruning; 3 seeds
  only see effects over ~1.5x.
- **"89th vs 10th percentile" compared different things** (audit): rare_arms ranked the door's test tries while the
  door was young, with an age input; door_value ranked Q2's final live saves, door old, model without age. The 89th
  is mostly the age rule. Fair test: both models on the same final live saves. rare_arms' AUC gaps (0.590-0.611, placebo
  0.603) have no intervals; treat as noise until bootstrapped.
- **The door's 4x is real for both kinds of find** (one query, Q2): per try from door saves, map places 0.056 vs 0.007
  elsewhere (8x), records 0.563 vs 0.060 (9x).
- **Bug fixed:** door_value.py's door query had no run filter (rows are numbered per run); the queued after-race
  scoring of forks 6/7 was cancelled before it ran.
- **Audit's ranked next steps:** (1) done above; (2) crossing chance probe from armed door saves at ~73 vs 300 steps
  (S2: ~1%/try at 73 steps, 4.2% at 300): if try length is the door's bottleneck, a general "longer tries where finds
  per try are high" may beat fixing the value for this wall; (3) end-to-end bench from Q4's honest door arrival
  (real energy and tanks) with a shuffled-value placebo arm; (4) only then value refits, scored on the old-door
  question. Guards: one grading helper requiring a run; forkbench fails value arms whose model didn't load; an "open
  audit items" list in ACK.
- **Acting on:** the run filter (done), the door split (done), MILESTONES wording (done: the learned value's part in the
  bench kill is untested), open-audit-items list in ACK (done); next the crossing-length probe, then the Q4-door bench
  with a placebo arm. Q3 autopsy is with a subagent.
- **Door race v2 corrected (metric audit, Dec 17 ~01:30).** Value s13: 11.5 armed door tries per 10M, so value
  10.8/7.8/11.5 vs control 10.7/6.7/8.5: ~1.15x, no signal with 3 seeds. **The prune result is mostly mechanical:**
  log_thin re-simulated offline (matches the log) keeps 316 of 353 live door saves but only 7 of the 33 armed ones, since
  its group key (room, items held; go_explore.py:164) ignores missiles (a supply, not an item). Unarmed door tries are
  ~10 in every arm. Correct claim: "--log-thin deletes 80% of the armed door saves", not "pruning cuts attention 12x".
  0/9 forks entering his room is uninformative (~0.3 entries expected per fork at ~1% per armed try). Power: noise
  ~0.22 on a log scale; 2x needs ~2 seeds/arm, 1.5x ~5, 1.25x ~16; longer forks buy power cheaper (resume was 8 of 21
  min). Suggested: identical-control and shuffled-value placebo arms; a positive control; primary metric = expected
  Kraid entries per 10M (each try's start save weighted by its probed crossing chance). Forks journal no retirements.
- **Try length is not the door's bottleneck (crossing probe, Dec 17 ~02:00; thinkpad, cross_probe.py).** Q2's 33
  live armed door saves x 30 sticky random tries each, same seeds at every length: entered Kraid's room 0/990 at 73
  steps, 3/990 (0.3%) at 150, 300 and 600: the same 3 tries, crossing at ~114 steps. Crossings come early or never; a
  longer try adds nothing past ~150 steps. (Probe policy is plain sticky random, not the explorer's exact try loop.)
  At ~0.3% per armed try, a crossing needs ~300 armed door tries: ~10 per 10M frames in the race forks means ~0.1 per
  40M fork, or ~1 per 300M frames of a full run (Q4 makes ~250M/h). The door is a hard, dice-like wall: more armed
  tries at it is the lever, and the value ranking/attention question stands.
- **Why Q2's value ranks the door low: it is never paid for what the door finds (misrank review, Dec 17 ~02:00;
  read-only SQL on Q2, code ca7e2c6; reports/value-misrank-hypotheses.md).** The final fit's window (last 70K tries)
  holds 41 of Q2's 269 door tries; they found 0.49 new places per try vs 0.15 elsewhere, but all 20 of their finds were
  record places, none a map spot, and none of the 18 measures behind them is "clearly moving" (each reached 1-6 values
  in the whole run; the bar is 8.9). records.py:13-16/83-86 with choice.py:202-211 drop those records, so by the value's
  own target the door found ~0. The offline model that ranked the door high trained on tries.new_places, which counts
  every record: a different target. Killed: "door data too old" (its tries are recent), "stale or failed fits" (490
  fits, none skipped). Open, mattering only once the target counts these: 41 rows among ~3,300 bytes; play clock 4221
  as a top input (17 of 26 fits); group-tries context as the top input; armed door saves below unarmed (10th vs 21st)
  though the monotone prior forbids missiles alone doing that. Design question: bytes taking a new value right after
  reaching a new area look like a "new area" signal, and the moving-measure filter throws exactly that away.
- **Q3 vs Q4 autopsy (Dec 17 ~02:30; read-only SQL; reports/q3-vs-q4.md).** Q3 (129 rooms, none in area 2, last new
  room at 1,321M) sits on Kraid's Lair entrance: the drop from (0,14,6) to (0,15,6). Every one of Q4's 7,521 saves in
  (15,6) holds bombs; before bombs both runs tried (14,6) 11-14K times and never went down (bombs look required). Q4
  dropped through after 182 tries from bomb-holding saves in (14,6) (31M frames after bombs got there); Q3 has 1,535
  bomb-holding saves there (222 live, same spots) and 1,522 tries from them (~0.2% of its tries), zero drops. Q3 got
  bombs 353M frames later (1,085M vs 732M); it also holds long beam, Q4 later got ice beam. Most likely luck: at ~1 in
  1,000 per try, Q4 had ~17% to succeed in 182 and Q3 ~22% to miss in 1,522; a hidden state difference isn't ruled
  out (Q4 took a hit, energy 22 -> 6, on its last step there). Pattern with the Kraid door (0.3% per armed try): both
  walls are a rare action sequence at a known spot. Ideas (agent): optimism by how many *different* ways a (place,
  item set) was tried rather than raw tries; after a new item, favour button patterns that newly react; a
  luck-vs-state test replaying Q4's input tail from Q3's saves.

## Code review (Dec 17 ~03:00; 730f9ce..a214e66)

- Fold order checked against explore_chunk and right (a try's saves can't be split; cut-and-resume carries the
  pending credit; test_replayed_equals_live passes).
- **Confirmed: the cache key hashed the raw EXPLORER_GAME** (run.py sets "metroid", forkbench/offline leave it unset),
  so a chain resume and a fork race of the same code never share a file. Fix sent to cleanup-dec17 with: code hash
  limited to fold modules, partial-file cleanup, max-rowid in the check, catch-all load + fsync, gc state restored,
  warm-up in a subprocess, no per-call found dict, one read transaction.
- **Confirmed by reading: --record-budget pays a record again for every item set** (History.first_sighting keys
  (place, items); gain_of keeps the first gain). Off by default and undecided; if kept, pay once per record place.
- Still open: a measure's first record earns 0 (records.py:58); value.CONTEXT/AGE depend on choice.context's column
  order (one named column list would remove it); choice.context's `rows` are archive indices.
- **Scorecard test (Dec 17 ~03:40; Q2 facts, scorecards.py, 200K random tries + all 270 door tries, simple one-step
  model on held items + place + age, scored on Q2's final live saves).** Q2 ran --quiet-records, so its records already
  passed the drift test. today (records of measures with 9+ values only): map-spot AUC 0.900, door live saves at the
  82nd percentile; drift only (every record): 0.921, 97th; drift + byte rarity (log(rooms with records / rooms where
  the byte set records)): 0.928, 98th. Counting the dropped records helps both the door and map-spot prediction;
  rarity adds a little. Junk check: no byte dominates the rarity score (top byte 1.0%); the slow play clock 4221 still
  earns 0.7% (it slips the 5 s drift test in some rooms). **But** the same simple model ranks the door at the 82nd
  percentile even with today's scorecard, while Q2's real value put it at the 10th: the scorecard is part of the
  story, not all. The rest is in the real value (RAM inputs, the 70K-try window, context columns such as group tries).
  Storage note: the scorecard doesn't decide what is saved; 42% of Q2's live saves (110K of 260K) are already record
  saves.
- **Cleanup landed on branch cleanup-dec17 (6f6a054, Dec 17 ~05:30; not on main).** Replay cache merged; a cache file
  is written only for a frozen run (a fork-bench snapshot), once; pin_policy compares names and values (a deleted
  option passes only if it was off; a built-in one only if it was on); --record-refills and --room-share deleted;
  quiet_records, supply_rules, value_context always on; log_thin retires a save only if a kept save in its group holds
  at least as much of every hoarded byte (test: an old armed save outlives newer unarmed ones); code-review cache
  fixes. 183 tests pass; refcheck reference changed once (720 saves 1ae2d9b7e91e2c30), proven equal to the old code
  with --quiet-records on.
- **Wall scoreboard (Dec 17 ~05:40; wall_scoreboard.py, grading only; share of tries started in the wall cell x
  crossings per try, per 200M frames).** Bomb floor (0,14,6)->(0,15,6): both runs spend ~0.5-0.7% of tries in the
  cell. Q3: 0 crossings in ~27,000 tries. Q4: 0 in ~19,000 before its first crossing, then 2.4%, 4.5%, 8.1%, 5.0% per
  try. So the move is not 1 in 1,000 by nature: after the first success some saves in the cell cross easily (mid-
  sequence saves? inherited style? asked of the smarter-tries agent). **Kraid's door, Q4: 18 saves in the door cell
  since 1,385M and zero tries from them.** The share there is 0%: the value gives the door no attention at all.
- **Smarter tries, offline on S2 (Dec 17 ~06:30; reports/smarter-tries.md).** The bomb floor is an item gate, not a
  rare move: tries from the cell without bombs crossed 0 of 32,303; with bombs 8.5% (2,177/25,596), ~3% from the floor
  itself (5.7% over the 7 blocks above the weak spot, 1.1% elsewhere); S2 was below after 11 armed floor tries. Styles
  show no selection (their spread is a plain random walk; style adds nothing to place + holdings: AUC 0.8399 vs
  0.8392); winners' buttons look like the generator's; drawing tries "like winners" is worth ~1.2x. Verdict: context-
  free smarter pressing is near its ceiling; success per try is set by the start save (item set 0 vs 8.5%, exact spot
  5x, mid-sequence state 4-5x on ~100 saves). Lead: "background tiles changed while the camera stood still" marks
  mid-sequence saves (14% vs 1.3% break-through). 30% of S2's tries in the cell after the first crossing still went
  to bomb-less saves.
- **Q3 crossed the bomb floor by itself at ~1.75B frames** (now 167 rooms, 28 cells in Kraid's Lair), after ~1,500
  bomb-holding tries in the cell without a crossing. Probes from its live bomb-holding saves there (style_probe.py,
  floor_probe.py; taken around the time it crossed, so not a clean before/after): own style 28.0% vs flat odds 27.3%
  below the floor per 150-step try (Q4: 60.9% vs 60.2%): inherited style makes no difference. Styles are very
  concentrated (sd of log odds ~6.8; ~3-5 effective buttons of 40) with no measured benefit: a leave-one-out arm
  (style_mutation 0) belongs in step 3b. Tries last ~8,800-11,400 frames (~2,200+ steps), not ~73 steps as the audit
  assumed. Withdrawn: "Q3 is most likely unlucky" (at ~3% per armed floor try, 1,500 misses isn't luck; its early bomb
  saves in the cell were not at the right spot).
- **Step 1, real-value refit on Q2 (Dec 17 ~07:00; reports/value-refit.md; value.py's own inputs and fit settings,
  contexts as of each try, one-step targets, 10 seeds).** The pipeline reproduces Q2's stored model's door ranks (armed
  median 10, unarmed 21). On today's scorecard all 98 live-start door tries found 0 (mean target 0.000 vs 0.033
  elsewhere); on the rarity scorecard 0.415 vs 0.062. Door mean percentile over seeds / new-map-spot AUC: A (as
  today) 38-56 / 0.63-0.66; B (rarity scorecard) 79-90; C (narrow inputs) 72-84; **D (both) 93-98 / 0.81-0.83**; E (D
  on all live-start tries) 97-99 / 0.91-0.92 but its test tries overlap its training periods (needs a forward split);
  F (no group-tried column) and G (blend with the place's own tally) no measurable change from D. Placebo (shuffled
  targets): AUC 0.34-0.54, but its door percentile swings 23-81 (door saves have unusual contexts), so one fit's door
  rank means little; only D and E clear the whole placebo range in every seed. A refit doesn't reach Q2's 10th
  (armed median 30-50; 15-29 without the age column): the rest (onward term, find weights, window) is untested, and
  on today's scorecard the door has no signal so its rank is mostly noise. Limits: one-step targets; 122 positive test
  tries; training only on tries from saves that survived. **Next: build the rarity scorecard behind a temporary flag;
  race bundle (scorecard + narrow + full) with leave-one-out, shuffled and no-value arms.**
- **Lineage credit, offline on S2: no clear win (Dec 17 ~07:40; reports/lineage-credit.md; 14 time-split cutoffs,
  300K training tries each, same inputs for every arm).** Target by one backward pass over the facts tree (C) vs
  today's bootstrap after 10 refits (B10) vs one-step (A) vs shuffled-parents placebo. Where the saves on the way to
  Kraid's door rank among live saves: C ~85th, B10 ~85th (gap -0.4 [-8, +7]), A ~79, placebo 71. Predicting later
  return: C beats B10 in 14/14 cutoffs (rank corr 0.089 vs 0.064, rarity finds) but only ties one-step and its own
  placebo. New-map-spot AUC: no difference. "Arrive stronger": C ranks more-tanks saves higher within a cell (+11
  points vs +5 for B10, -9 for A), but S2's later returns show no payoff for stronger saves within a cell, so this
  run can't judge it. Side finding: with rarity finds, bootstrap rounds made the value worse than one-step at
  predicting later return (13/14 cutoffs). Limits: one run, overlapping cutoffs, 1-2 pivot saves per cutoff; the test
  shows what each target converges to, not how fast live credit travels. Not adopted; the "200 fits" worry is
  untested. Parked (ACK).
- **Kraid placebo bench: the value makes no difference inside the fight (Dec 17 ~08:20; thinkpad, e845a86, bench save
  with ~300 energy and no missiles, 15 min, seeds 61-66).** Real value 2 kills in 6 (seeds 64, 66); --value-shuffled
  2 in 6 (62, 64). With yesterday's benches: ~1 in 3 either way. The fight's outcome is luck plus energy at this
  horizon; closes the audit item asked twice. MILESTONES wording ("the learned value's part untested") can now read
  "no measurable part".
- **Step 2 built on branch value-fix (d7bccf3; 192 tests, refcheck unchanged).** --rarity-scorecard (value target
  counts each new record place at log(rooms with records / rooms where its byte sets records); with --find-weights it
  replaces the record kind's weight; tallies are archive watchers, rebuilt by the same offer path on replay),
  --value-off (scale 1, never fits), fit line shows record-only tries' mean target, checks/door_effort.py. Smoke fork
  from Q2's door snapshot: resumed in 17 s from the replay file (archive 707bbad314048be8 as before), fit 2 on 10,000
  tries: 1,052 record-only tries' mean target 1.70, onward share 33%.
- **Value race started (thinkpad, d7bccf3, Q2 door snapshot, 40M-frame forks, seeds 21-23, 3 at a time).** Arms:
  bundle (--rarity-scorecard --value-narrow --value-full), bundle minus each, bundle + --value-shuffled, --value-off,
  today's recipe, bundle + --log-thin. Score: checks/door_effort.py.
- **Q4 entered Kraid's room hands-off at 2,005M frames (Dec 17 ~09:30); Q3 reached his door at 1,890M.** Old recipe
  (0352222, Q2's flags), seeds 6 and 5. Q4: door first at 1,385M, then ~0.07% of tries from door-cell saves (~100 per
  100M frames), 0 crossings in ~200 tries, then 6 in 109 (5.5%) in the 2,000-2,100M window; 313 saves in his room by
  2.2B. Three of the last four hands-off runs have now reached the door (Q2, Q4, Q3) and two his room (S2, Q4).
  Both chains hit their 10 h limit ~11:00; Q4 is resumed from its facts (same code and settings) to keep fighting.
- **Value race, first forks (thinkpad, d7bccf3, seed 31, armed door tries per 10M incl. fork-made saves;
  checks/door_effort.py counts three door rooms, so numbers aren't comparable to yesterday's metric):** bundle 31.2;
  no-scorecard 16.0; no-narrow 49.5; no-full 52.5. Yesterday's forks rescored the same way: control 26.2, 15.7, 23.7;
  value 31.5, 30.5, 26.0; prune 15.7, 2.0, 3.2. One seed per new arm: no reading yet.
- **Value race, interim (Dec 17 ~11:00; thinkpad, d7bccf3, Q2 door snapshot, 40M-frame forks, seeds 31-32 so far;
  fork_finds.py, where_tries.py).** New map spots found per fork (places not in the snapshot, records excluded) /
  share of tries started in Kraid's Lair: **bundle 1,155, 1,080 / 46%, 49%**; no-scorecard 639, 872 / 21%, 36%;
  no-narrow 1,008, 902 / 35%, 44%; no-full 763, 703 / 25%, 25%; shuffled 494 / 17%; off 437 / 15%; today 503 / 19%;
  bundle + log-thin 419 / 17%. So far: the fixed value finds ~2.2x the new map spots of today's recipe and puts ~2.5x
  the tries in the frontier area; each of the three parts carries some of it; today's value is no better than none or
  than a shuffled one; the fixed log_thin erases the gain. Armed door tries per 10M do NOT show it (bundle 31.2, 25.7;
  shuffled 51.7; today 25.0; off 25.7): the bundle's Lair tries go mostly to rows 21-24, not the door cell at row 29.
  The door metric was too narrow a score for the value. One to two seeds per arm; more coming.

## Audit (Dec 17 ~12:00; value race, pruning arm, NV1 demo)

- **The race's score was swapped after the planned one came back flat** (audit): the plan named door tries / expected
  Kraid entries; on that the bundle is at baseline (door tries per 10M, all: bundle 50, 51; today 38; off 37; shuffled
  82). "New map spots" was picked afterwards. It is not circular (records are excluded; the shuffled arm has the same
  --value-full), so the honest claim is "the fixed value finds 16 px map spots ~2.5x better than a shuffled one", not
  "progress toward Kraid". The door's offline 93-98th percentile does not show live: door rooms hold 0.26% of live
  saves and get 0.26% of the bundle's tries. Likely reason: every fork's value starts from scratch (all arms log "saved
  value model not loaded"), so it sees ~13 door tries per 5,000; the offline fit saw Q2's whole history.
- **Regrade of the finished thinkpad race on scores the value isn't trained on (fork_regrade.py; all 24 forks scored,
  none through, none short; 3 seeds per arm).** New rooms per fork: bundle 6, 3, 8 (mean 5.7); no-narrow 6, 5, 5;
  no-full 4, 5, 3; no-scorecard 1, 4, 4; off 3, 4, 3; today 2, 5, 2; shuffled 3, 2, 2; bundle + log-thin 3, 3, 4.
  About 1.8x today/off on small counts with overlapping ranges: suggestive, not shown. New map spots by quarter of the
  fork: bundle 351, 375, 212, 255; today 125, 249, 179, 133; off 78, 120, 130, 128; shuffled 83, 96, 183, 119: part of
  the bundle's gain is an early harvest of the snapshot's backlog, but it stays ~2x in the last quarter. Fits per fork
  are alike (bundle 14, today 12, no-narrow 11), so "narrow helps" is not "fresher model". Pickup counts are too noisy.
- **Pruning arm: mechanical again** (audit, confirmed in the log): log_thin ran once at fork start and retired 144,231
  of 250,000 saves; its (room, item set) groups keep ~log2(n) start points per room, and a retired spot stays known so
  it can't be re-found. It shows "ten start points per room is too few", not "pruning hurts". Stays off; a fair
  version thins per place or by value and is scored by wall-clock.
- **Declared before reading them (Dec 17 ~12:30): primary score for the Q4-door race and the unit's extra Q2-door
  seeds = new rooms per fork; secondary = door tries per 10M.** Machines are not pooled without saying so.
- **Hands-off test, written down first (audit's design):** bundle power-on seeds (NV1 unit, NV2 laptop, more as slots
  free) against the old-recipe runs S2, Q2, Q3, Q4 on frames to bombs, to Kraid's Lair, to his door. Kill rule: no
  bombs by 1.2B frames stops a seed. One seed is a demo; all of 3 beating all of 4 would be p = 1/35. Code differs
  from the old runs (d7bccf3 vs 0352222); a "today" seed on d7bccf3 would cover that.
- **Acting on:** regrade (done), dropped-success check (done: none), score declared up front (done), hands-off design
  (above). Open: a live dissection of door saves' scale in a bundle run (forks keep no states: do it on NV1);
  forkbench failing value arms whose model didn't load; one grading helper that lists every fork.
- **Value race from Q2's door, all 5 seeds (thinkpad 31-33, unit 34-35; d7bccf3; 40M-frame forks; every fork scored,
  none through).** New rooms per fork (the declared primary for the unit seeds; thinkpad seeds were seen first):
  bundle 6, 3, 8 | 5, 5 (mean 5.4); no-scorecard 1, 4, 4 | 8, 7 (4.8); no-narrow 6, 5, 5 | 4, 4 (4.8); no-full
  4, 5, 3 | 6, 4 (4.4); bundle + log-thin 3, 3, 4 | 7, 3 (4.0); off 3, 4, 3 | 6, 3 (3.8); today 2, 5, 2 | 2, 5 (3.2);
  shuffled 3, 2, 2 | 3, 3 (2.6). New map spots: bundle 1155, 1080, 1346 | 949, 759 (1058); no-scorecard 639, 872,
  682 | 907, 1253 (871); no-narrow 1008, 902, ? | 1017, 669; no-full 763, 703, ? | 775, 740; today 503, 935, ? |
  524, 758; off 437, 488, ? | 741, 434; shuffled 494, 453, ? | 498, 575; thin 419, 438, ? | 1124, 1013.
  **Reading:** a value with knowledge beats the same value shuffled in every seed (rooms 5.4 vs 2.6; spots ~2x): the
  first direct evidence that what the value learns matters. Against no value or today's recipe it is ~1.4-1.7x on
  rooms with overlapping ranges: better on average, not shown. The three parts can't be ranked (the unit seeds put
  no-scorecard level with the bundle). Shuffled is below off: full-strength picking on random saves hurts. This is a
  modest gain from an old snapshot with a from-scratch value, not a 10x; the hands-off runs (NV1 unit, NV2 laptop,
  started ~12:40-13:00) test the value used from power-on.
- **Q4-door race void; rerun as a fight race (Dec 17 ~14:10).** The Q4 snapshot was taken at Q4's 10 h limit, after it
  had entered Kraid's room, so every fork passed --stop-when kraid-room within 0.1-2.5M frames (all four arms). My
  design mistake: the snapshot was no longer "at the door". Rerun from the same snapshot with --stop-when kraid-fight
  (thinkpad, d7bccf3, arms bundle / shuffled / off / today, seeds 51-53, 40M frames). Declared first: primary = forks
  that kill Kraid and frames to the kill; secondary = new rooms.
- **Hands-off runs at ~14:00:** NV1 (unit, bundle, seed 7) chunk 4: 117 rooms, 10 missiles, ~450M frames (Q3/Q4 had
  113-122 rooms at chunks 3-7: same pace so far). NV2 (laptop, seed 8) chunk 3: 83 rooms; the laptop makes ~28M
  frames per chunk (unit ~100M), so NV2 is a slow seed. Q4b (old recipe) chunk 46: 20 missiles, no kill yet.
- **Clock correction (Dec 17 10:06 MST by `date`).** The times I wrote on today's entries after ~04:00 were guesses and
  run about 4 hours fast (e.g. "Audit (Dec 17 ~12:00)" was ~08:00, "~14:10" was ~09:15). Order of entries is right.
- **Why the hands-off run doesn't kill Kraid: it arrives nearly dead (Dec 17 10:00 MST; Q4 on the unit, old recipe,
  ~3.3B frames; arrival_energy.py, kraid_total_energy.py, grading only).** Total energy (tanks x 100 + current) on
  live saves: Kraid's room 252 saves, median 14, max 27, missiles median 0 (max 8); door cell 190 saves, median 22, max
  48; antechamber max 93; (2,27,8) max 90; (2,26,5) 19% hold 100+ (max 280); Lair top (2,21,9) 24% hold 100+. Kraid's
  HP on the room's saves: 86-96 of 96, never lower. Tries started in his room: 0.2-0.4% (~700 per 200M frames) since
  2.0B. The Kraid bench kills ~1 in 3 from ~300 energy; Q4's arrivals have a tenth of that. Healthy saves exist three
  or four cells up the Lair and none arrives healthy. **The blocker is arrival strength, then share of tries in the
  room; not fight skill** (placebo bench: value 2/6 vs shuffled 2/6).
- **Fight race from Q4's snapshot, seed 61 (thinkpad, d7bccf3, 40M frames):** bundle, shuffled, off: no kill. Tries by
  area: bundle 54% in Kraid's Lair vs 38% (shuffled, off) and 43% (today); no arm's top rooms include Kraid's room.
  The first attempt (seeds 51, two forks at once) died with an empty log; rerun one at a time. A "lowest Kraid HP from
  record places" score didn't work (slot bytes are shared with other enemies and the door room).
- **Hands-off with the fixed value at 10:00 MST:** NV1 (unit) chunk 11: 119 rooms, 1 item, 10 missiles, ~1.0B frames,
  no bombs (Q4 had bombs at 732M, Q3 at 1,085M; kill rule 1.2B). Fit health fine (onward share 27%, record-only
  tries' mean target 1.76). NV2 (laptop) chunk 11: 117 rooms.
- **--stronger-finds built (branch stronger-finds 45e20ea, from value-fix; 199 tests, refcheck unchanged) and racing
  (Dec 17 ~10:50 MST, unit).** Under the flag the value's target also counts each known place where a try kept a save
  holding more than the one it beat (archive.holds_more, the test found_something already uses), once per place per
  try, as its own find kind "stronger" under --find-weights (worth = its surprise). Race from Q4's snapshot (in
  Kraid's room): bundle vs bundle + --stronger-finds, --stop-when kraid-fight, seeds 71-73, 40M frames. Declared
  score: fork-made saves with 100+ energy in Kraid's room / door rooms (arrival_strength.py; baseline in the fight
  race: 0 in every arm, best 80), then kills. **Prior evidence against (I should have grepped first):** Dec 10's
  --stronger-is-new (a stronger save counts as new for choice) lowered deaths in 6/6 seeds but missed its 2x energy
  mark (1.83x) and "the health does not reach the frontier"; its promoted saves were 96% "arrived less damaged". This
  version pays the value instead of resetting tries; +1 energy counts, so swamping is a risk the health line will show.
- **Q4b stopped by hand (10:50 MST)** to free the unit: ~3.4B frames, stuck in Kraid's room nearly dead (above).
- **Capability held by the hands-off runs (Dec 17 ~11:00 MST; acquisitions table, labels).** Q4 (3.43B frames): Morph
  0M, tank 59M, missiles 5/10 at 55/76M, Bombs 732M, 2nd tank 1,066M, missiles 15 at 1,073M, Ice Beam 1,358M, missiles
  20 at 1,471M; map cells Brinstar 107, Norfair 29, Kraid's Lair 100; last 200K tries: Lair 46%, Brinstar 44%, Norfair
  11%. Q3 (2.37B): Long Beam 407M, Bombs 1,085M, 2nd tank 1,918M, missiles 15 at 2,108M; Norfair 41 cells. NV1 (fixed
  value, 1.19B): Long Beam at 1,176M, 1 tank, missiles 10; Brinstar 92, Norfair 29; no bombs. 2-3 items and 1-2 of 8
  tanks after billions of frames, Norfair barely entered: the runs grind Kraid's Lair instead of collecting capability.
  Direction change in ACK; hypotheses and tests follow.
- **Last night's race rescored on capability (Dec 17 ~11:40 MST; capability_score.py; Q2 door snapshot, thinkpad seeds
  31-33, 24 forks of 40M frames).** Every new room in every arm was found by a try starting in Kraid's Lair (plus a few
  in Brinstar); **tries starting in Norfair found zero new rooms in all 24 forks, though Norfair got 13-30% of each
  fork's tries (~200M frames in total).** Norfair is not under-tried: something stops it. New capability per fork:
  missile capacity 15 in bundle (2 of 3 seeds), no-scorecard (1), no-narrow (1); a new item combination once (today).
  Note for graders: the acquisitions table also lists junk bytes (e.g. 604-632 = 240, 2120 = 255); only bytes 4215
  (tanks), 4216 (item bits), 4218 (missile capacity) are capability (Metroid's, grading only).
- **Soft give-up is justified by the data (Dec 17 ~12:00 MST; offline on S2 and Q4 to 1.8B; reports/soft-give-up.md).**
  The chance that the next try finds a new map spot falls 3-6x for every 10x more fruitless tries, at every grain. At
  (room, item set) grain vs the same-time average: 9.8-12.9x at streak 0, 0.35-0.48x at 100-999 dry tries, 0.08-0.16x
  at 1K-10K, 0.01-0.05x past 10K (shuffled-group control: 0.9-1.0). **50-65% of all tries start in a (room, item set)
  that has gone 1,000+ tries with no new spot; they found 1-3% of the spots, 1-2% of the new rooms and no new item
  set.** The system gives up only weakly: picks per live save fall 4-7x from fresh to very stale groups while yield
  falls 250-1,000x; the value's context counts tries and finds per 16 px place, so nothing reads "this room has been
  dry for 5,000 tries". The item-set reset matters: when bombs reached the bomb floor, (room, item set) grain gives
  those tries 1.9-2.25x, plain room grain 0.26x. All 28 first sightings of an item set came from groups with a streak
  under 600. Recontextualization paid hugely once (bombs in old rooms: 40x) and otherwise not (tanks, missile
  capacity 0.1-0.9x). Cost of weight 1/(1 + dry/c): c = 1K moves 22-27% of tries and slows 3-6 real rooms per run by
  2-8x (two Brinstar rooms needed 1.5K-7K dry tries, then gave 55-190 spots); c = 10K loses nothing, moves 5-9%; ~3K
  is the middle. Not proven: the size of the live gain; fights (a no-spot streak is blind to a boss room, where a kill
  needs many thousands of tries). Record saves take 28-53% of all tries and find 4-7% of spots. Proposed arms: the
  hand rule at c = 1K/3K/10K, a shuffled-group placebo, and the dry streak as one value context column (the value
  learns the curve and its exceptions).
- **--acquisition-finds built (branch capability d5a45ab, from stronger-finds; 206 tests, refcheck unchanged; Dec 17
  ~12:30 MST).** An acquisition = a kept save that is the run's first to hold more of some item entry of the hoard list
  in force than any save before it (History.most; Archive.acquires, rebuilt on replay; an entry that merely joins the
  list at a relearn pays nothing; a second lineage re-acquiring pays nothing). Not the acquisitions table: in Q4 that
  has 1,781 rows over 1,329 bytes, mostly junk. Under --find-weights it is its own kind, worth log(tries per
  acquisition); otherwise 4 map spots. Offline count on Q4 (1.8B frames): 15 saves would be paid: 6 on real capability
  (missile capacity x3, bombs, 2nd tank, ice beam), 9 on the game's pickup-history bytes 4230-4250 that the hoard list
  counts as items (some sit beside a real pickup; some may be doors). **Limits:** the first pickup of a byte not yet
  listed as an item is never paid (first item, first tank, first missile pack); and log surprise compresses: at one
  acquisition per ~600K tries its weight is ~13 vs 3-4.6 for a map spot, so an item is worth only ~3-4 spots.
  Soft give-up (--give-up C, --dry-context, placebo) is being built on the same branch.
- **Item-exploration autopsy: the runs hold the key and never carry it to the lock (Dec 17 ~12:45 MST; Q3, Q4, NV1 on
  the unit; reports/item-exploration-autopsy.md).** Norfair is tried a lot and walled: all three runs filled the same
  29 cells by 0.24-0.45B frames, then spent 0.85-1.2M tries there (17-30% of each run); Q4 after 0.8B: ~533K Norfair
  tries, 45 new spots, 0 new cells. **The wall is a bomb floor in Norfair cell (16,30)**: an emulator probe on the
  same saves and seeds with the bombs bit flipped gave 0 of 820 tries through without bombs, 12 of 820 (1.5% per try)
  with. Q4 got bombs at 0.73B and no bomb holder stood in any Norfair cell for the remaining 2.7B frames; Q3's bomb
  holders took 0.97B to enter Norfair and 1.2B to reach the floor, then opened 9 cells in 60M frames before the run
  ended. Brinstar's late openings are bomb gates too; in Q4, 26 Brinstar dead-end cells were never stood in by a bomb
  holder, and ice holders stood in 18 of 207 known cells. Items are picked up fast once their room is reached (13 of 17
  pickups within 35M frames, mostly under 350 tries). **Attention is per save** (tries per cell track saves per cell,
  r = 0.95, ~1 try per save), so **the best lineages are starved**: in the last 1B frames Q4's ice holders got 0.6% of
  tries, Q3's 2-tank holders (196-294 energy, 0% deaths) 0.2%; 38% of Q4's late tries and 100% of its Norfair tries
  start from morph-only saves. Strength is third: tries from saves under 30 energy die 28-34% of the time (6-15% of
  all tries wasted). Verdict: reach, caused by attention ("upgrades don't travel", as on Dec 8). One contrast: NV1 (the
  fixed value) spread Long Beam to 70 of its 121 cells within 64M frames of getting it. Suggested: tries shared by
  holdings set before by save; a (room, holdings) pair with its own try count as a value input.
- **Prior art on capability-aware exploration (Dec 17 ~13:30 MST; reports/capability-exploration-research.md; claims
  tagged read / snippet / memory there).** No published hands-off learned solve of a Metroid-like game. The fixes
  others use agree: (1) attention per bucket, never per save (Go-Explore's one save per cell, Antithesis's even spread
  over buckets, AFLFast's energy inverse to path crowding); (2) the bucket includes the kit (Go-Explore's Montezuma
  cell holds the keys; its hand weights: best-equipped cell at a spot 10, count terms 0; Antithesis's Zelda bucket
  (room, has bombs)); planning theory (IW/BFWS) states the bug: "has bombs" and "at the gate" were each new once, the
  pair must count as new, and BFWS splits on a COUNT of upgrades, not the exact set; (3) item-randomizer sphere search
  re-floods the map after each new item ("kit debt" = places known to anyone that this kit hasn't reached); (4) rested
  rotting bandits back a recent-window give-up with a reset on kit change; (5) rank-based picking (Prioritized Level
  Replay) removes the value's scale; (6) item rewards are proven for getting items, no evidence they carry an item
  back to an old gate. We already count a place as new for a new item set; our picking is per save (the outlier).
  Queued on branch capability: --bucket-share (room, item set), --outranked (a better-equipped save has stood in the
  room), with --give-up / --dry-context / --kit-share / --kit-context / --acquisition-finds / --steep-finds.
- **Laptop job folder lost (Dec 17 ~13:10 MST).** After a power-down the session's job folders were deleted: the 13
  subagent reports under reports/, OVERNIGHT_PLAN.md, scratch scripts and the local S2/Q4 copies. Their key numbers
  are in the entries above; scripts were recovered from the unit and thinkpad. Durable home from now on:
  /home/josh/metroid-work (reports/, scripts/, data/, main-wt/). S2's facts are gone.
- **Capability screening race started (Dec 17 13:05 MST; capability 3118baa; Q4 snapshot; 120M-frame forks, 8 workers,
  one fork at a time per machine, seeds 81-82).** Each arm = bundle (--rarity-scorecard --value-narrow --value-full)
  plus one switch. Unit: control, --bucket-share 1, --give-up 3000, --kit-share 1, --outranked 0.1. Thinkpad:
  control, --dry-context, --kit-context, --acquisition-finds, --acquisition-finds --steep-finds. Declared score:
  frames until a bomb holder stands in Norfair; new map cells outside Kraid's Lair; items/tanks gained; newest kit's
  share of tries (screen_score.py). Baseline from last night's bundle fork: bomb holders 70% of tries but 0.00% in
  Norfair; ice holders 0.5%. NV1 stopped (flat at 122 rooms, no bombs by ~1.5B).
- **Lock-and-key facts from the run's own data (Dec 17 ~14:30 MST; Q4 only; reports/lock-and-key.md in
  metroid-work).** Opened locks fall out cleanly: the Brinstar bomb floor is the #1 lock, keyed by bombs (0 of 26,130
  tries without vs 782 of 8,067 with; holds within the same 16 px start places). But the rule fires only after a lock
  is opened (4th crossing, 914M), so it cannot point at the unopened Norfair floor; and the list is noisy (7 of 12
  cell-grain locks on real capability; "failed 300+ tries, then opened" happens as often with no kit change). **Kit
  debt points at the unopened lock with no statistics:** rooms known to anyone that no bomb holder has stood in freeze
  at 73 of 292 (all of Norfair plus Brinstar dead ends); the Norfair floor room ranks #4-7 of ~75 by dry streak (the
  streak must count new map spots, not records). Bomb holders got 46% of post-bomb tries, 0 in Norfair, 0.9% next to a
  debt room; the room on the way to the Norfair elevator held 142 bomb-holder saves for 740M frames and got 47 tries.
  Kraid's door is starved rather than hard: 16 crossings in 581 tries (2.8%), 0.013% of all tries; all 16 from the
  missile-capacity-15 kit. Kit COUNT is not a usable key (pickup-history bits make it non-monotone). Verdict:
  lock-learning is a readable diagnostic, not the missing piece; the thing to race is a kit-debt frontier share
  (5-10% of picks over (kit, room) pairs where a holder stands one known crossing from a room no holder has stood in,
  with a soft give-up), and the same quantity as a value input.
- **Predicted shares for the screening arms, made before their results (Dec 17 ~15:00 MST; Q4's real archive, the
  real Choice.weights at 3118baa without the learned value; reports/predicted-shares.md in metroid-work).** No arm can
  start with picks on bomb holders in Norfair (none exist); the number to watch is the share to the 359 bomb holders in
  the top cell of the Norfair elevator shaft (Brinstar row 10, column 22): 0.08% today (~180 tries, ~0.5 expected
  crossings per 120M-frame fork). --kit-share 1: ice 0.53% -> 2.95%, gate 0.08% -> 0.26% (best of the four), but 50.6%
  of picks go to three old leftover kits (8.7% to 17 item-less saves in the start room): it boosts a rare OLD kit as
  much as a rare new one. --bucket-share 1: worse than baseline (bomb holders 52% -> 28%, ice 0.34%, gate 0.06%,
  record saves 87%). --give-up 3000: moves ~8 points out of dry buckets, kits and gate barely change. --outranked 0.1:
  Lair 35% -> 48% but gate share falls, and its entry COUNT ranks the ice kit (17 entries) below bomb+missile kits (23):
  29% of ice holders demoted. Only 17 live item sets (97 ever). Suggested next: kit-share 0.5 + outranked 0.1 +
  give-up 3000 (safe), kit-share 1 + outranked 0.1 (strong: ice 5.7%, gate 0.58%), after fixing outranked's ranking.
  The stand-in matched Q4's real tries within 3-6 points by area. Plan: let seed 81 finish on every arm (tests these
  predictions), then replace seed 82 with stage 2 (the pairs above and the kit-debt arms).
- **Screening race stage 1, first forks match the predictions (Dec 17 ~15:30 MST; 120M-frame forks from Q4).** Tries
  from bomb holders / ice holders / new rooms: control 67% / 0.6% / 0 (unit) and 67% / 0.6% / 2 (thinkpad);
  --bucket-share 1: 59% / 0.6% / 2; --give-up 3000: 67% / 0.7% / 1; --dry-context: 65% / 1.0% / 0. No bomb holder in
  Norfair in any. Nothing moves, as predicted.
- **Kit debt and pair freshness built; predicted shares (Dec 17 ~16:30 MST; branches kit-debt 2345da0, pair-fresh
  ffb3a4c; reports/predicted-shares-debt.md in metroid-work).** Correction: the "gate" in the earlier prediction was
  the wrong room; the bomb holders' real front toward Norfair is room (15,-3), 6 rooms west of Norfair on map row 11:
  58 bomb holders with 0.01% of picks (~25 tries per fork); no stage 1 arm changes that. --pair-fresh (a save's
  weight also falls, by the per-save tries penalty, with the tries of the least tried (item entry, room) pair it is
  of; no pool, no fraction; Josh preferred this to a reserved share): front 0.01% -> 0.08%, ice 0.53% -> 1.80%,
  Kraid's room 0.19% -> 0.33%, no concentration (41,000 effective saves). Yardstick --debt-share (not to be raced):
  F = 0.1 gives the front 0.23%, F = 0.2 0.46%; 72% of its "neighbour" links are jumps (respawns), and 228 of 267
  debt pairs are pickup-history flags. The lever is the pair term's power: at power 1 the front gets 0.66%, ice 5.8%
  (22,000 effective saves; risky right after a pickup wave: 29% on one bucket at 750M); power 2 collapses onto 177
  saves. For 80-90% of saves the least tried pair is not an item bit (mostly the tank counter): little cost now, about
  half the effect right after a pickup. Mean instead of min kills the effect. Stage 2 arms (2 x 2 plus one): control;
  --pair-fresh; --pair-fresh --value-off; --value-off; --pair-fresh --pair-power 1. Early check per arm: the
  "fresh pair" share each chunk prints (predicted ~0.1% control, 1.1% pair-fresh, 13% power 1). Not checked: whether
  something other than attention blocks room (15,-3).
- **Stage 1 final (seed 81, 120M-frame forks from Q4; all as predicted):** tries from bomb holders / ice holders, new
  rooms: control 67% / 0.6%, 0-2; --bucket-share 1: 59% / 0.6%, 2; --give-up 3000: 67% / 0.7%, 1; --kit-share 1: 60% /
  3.6%, 1; --outranked 0.1: 83% / 0.9%, 2; --dry-context 65% / 1.0%, 0; --kit-context 67% / 1.0%, 2. No bomb holder in
  Norfair in any. Dense score added: rooms first entered by a bomb holder per fork: control 3-4.
- **Stage 2, first pair-freshness fork: the newest item travels (Dec 17 ~18:00 MST; unit, pair-fresh 078148a, seed 91,
  120M frames; kit_travel.py).** Ice holders (the newest kit; stood in 12 of 292 rooms in the snapshot): control 0.6%
  of tries, **0 new rooms entered**; --pair-fresh **11.4% of tries, 43 new rooms entered**, out of upper Brinstar,
  down the start shaft, through the bomb floor and into Kraid's Lair (top start rooms (0,17,6), (2,24,7), (0,15,6),
  (0,14,6), (2,25,7), (2,21,6)). Predicted ice share was 1.8% at the fork's start; it grew as holders spread. Bombs
  (already in 219 rooms): 78% of tries vs 68%, 3 new rooms vs 4: no change, no bomb holder in Norfair. One seed. So
  the rule carries a NEW item across the map; it does not by itself push an old item's holders through the 6 rooms to
  Norfair (their pairs there are not fresh: non-holders... no: bomb holders have stood in those rooms already).
- **Progress graph for grading (Dec 17 ~19:00 MST; /home/josh/metroid-work/progress/: metroid_progress.json v2,
  progress.py, README.md; Metroid knowledge, grading only).** Josh's idea, to stop tunnel vision on one wall: a
  requirement graph of hard gates only (48 nodes: 9 item pickups, 8 tanks, 21 packs, 4 areas, 3 bosses, ending, 2
  shared gates), cells from the nmikstas disassembly's item tables, each requirement with a confidence (19 sure, 26
  likely, 3 unknown); a technique counts once its item is held (bombs = bomb jump). Door facts from the game's hit
  table: red 5 missiles, orange/purple 10; exactly two 10-missile doors: Tourian's entry and Ridley's room; Kraid's is
  red. Tourian's Metroids need Ice in hand (hard). progress.py reads the game's own unique-pickup list from saves, and
  prints done / frontier / blocked and flags anything "impossible by the graph". **Q4: 13 of 48 done; frontier 12;
  items 3/9, tanks 2/8, packs 6/21; nothing impossible in 272,813 live saves.** Longest-waiting frontier nodes: Long
  Beam 2,380M frames; 3 upper-Brinstar nodes, 3 Norfair packs and both Norfair gates (20 nodes behind them) 1,703M
  since bombs; Kraid and his room's tank 1,518M; the start-corridor ceiling tank 1,078M. From now on runs and race arms
  are scored by nodes done.
- **Stage 2, counts + pair freshness (unit, seed 91, 120M frames; --value-off --pair-fresh):** ice holders 2.5% of
  tries, 4 new rooms entered; bomb holders 60%, 2 new rooms. Against the same rule with the learned value on (11.4%,
  43 rooms) and the control (0.6%, 0 rooms): the rule alone moves the new item a little; rule + value moves it ~10x
  further. First evidence that the value adds to a count rule (it amplifies the freshness: saves the rule sends
  somewhere new find things, and the value then rates their kin highly). One seed per arm.
- **Stage 2 complete on the unit (seed 91, 120M-frame forks from Q4, pair-fresh 078148a) plus short forks on the
  thinkpad (seed 92, 40M).** Ice holders' share of tries / new rooms ice entered / new rooms bombs entered:
  control 0.6% / 0 / 4 (s92: 0.2% / 0 / 1); --value-off 0.6% / 0 / 2 (0.6% / 0 / 0); --value-off --pair-fresh 2.5% /
  4 / 2 (2.5% / 0 / 1); --pair-fresh 11.4% / 43 / 3 (9.3% / 5 / 5); **--pair-fresh --pair-power 1: 32.3% / 63 / 8**,
  the bomb holders' new rooms including Brinstar (11,19), (11,20), (11,21) and (10,22): the row leading to the Norfair
  elevator at (11,22). No bomb holder in Norfair yet in any arm; new rooms for the run as a whole 1-2 in every arm.
  Reading (two seeds agree in order): freshness at (item entry, room) grain makes a new item travel; the learned value
  multiplies it ~10x over the same rule on counts; a steeper fade multiplies it again without collapsing (87% of
  tries from bomb holders, 32% from ice holders). The predictor had the order right and the sizes low (it scored the
  fork's first moment; the share grows as holders spread). Next: hands-off from power-on with the rule, scored by the
  progress graph, against NV1 (same seed, no rule).

## Audit (Dec 17 ~22:00 MST; stage 2, pair freshness, PF1/PF2, progress graph)

- **Stage 2 is a null on every score it declared** (audit): bomb holder in Norfair: never, in any arm; run-level new
  rooms 1-2 in every arm; items/tanks gained: none (progress nodes gained per fork: 0). "New rooms entered by ice
  holders" was added in the same commit as its first result, after the bomb version of it came back flat (4, 2, 2, 3,
  8): a score swap again, the second in a day. It is mostly a manipulation check: the rule up-weights those saves, so
  they get tries and enter rooms; rooms per point of ice try share are similar in every arm (counts + rule 1.6, value
  + rule 3.8, power 1: 1.95). **What is shown: the rule does what it was built to do, and an ice kit can be carried
  ~40-60 known rooms per 120M frames. Not shown: any new map, item, tank or graph node; any movement of bomb holders
  toward Norfair.**
- **"The value multiplies the rule ~10x" is withdrawn as stated.** 43 vs 4 rooms is 4.6x more tries times ~2.4x per
  try, one long seed; the value arm differs by three flags; the process compounds; a place is new again for a new
  item set, so a from-scratch value just learns "ice bit = paid finds". Missing arm: shuffled value + rule.
- **PF1 vs NV1 is not a pair** (picks differ from the second try; commits differ; NV1 was the slowest old run to a 2nd
  item, so it is a low bar). PF1/PF2 are demonstrations. A claim needs 3 rule seeds vs 3 no-rule seeds on one commit
  and machine, declared now: frames to bombs; frames to a bomb holder past the Norfair floor; graph nodes at 0.5, 1.0,
  1.5B frames (all 3 beating all 3: p = 1/20).
- **Risks of --pair-power 1:** pickup-history bytes and opened doors are item entries, so each pickup can start a
  full-map wave (~0.5-0.8B frames per re-flood at the measured pace); 29% of picks on one bucket at 750M in the
  predictor; min over entries; and a pair with 10,000 tries weighs 1/10,000, which starves rooms that need thousands
  of tries (a boss room).
- **Progress graph caveats:** the score is a union over lineages (Q4's 13 has Ice on another lineage than its best
  save): report the best single save beside it; 30 of 48 nodes are packs and tanks, so a run can out-score another
  while further from bombs or Norfair; forks write no labels, so area nodes can't score in forks.
- **Acting on:** corridor probe from bomb-holding saves toward the Norfair elevator (running: is it attention at
  all?); the declared 3 v 3 hands-off design above (PF1, PF2 count as rule seeds 1-2 on 078148a; no-rule seeds on the
  same commit to be started as slots free); Kraid-era audit items dropped in ACK; "exploratory" label from now on for
  any score not named before the run.
- **The corridor to Norfair is blocked by weakness, not attention (Dec 17 ~23:00 MST; unit, Q4's live saves, sticky
  random tries of 1,000 steps, 180 per cell; front_probe*.py; grading only).** Share of tries that get at least one
  map cell further east along Brinstar row 11 toward the elevator at (11,22): saves WITHOUT bombs: (11,18) 36%,
  (11,19) 41%, (11,20) 32%, (11,21) 9% (4% reach Norfair), (11,22) 47% reach Norfair. Saves WITH bombs: (11,18) 0-12%,
  (11,19) 3-4%, (11,20) 0%; no bomb holder stands in (11,21) or (11,22). Same places in the cells; the difference is
  energy: bomb holders there hold a median 11-21 total energy, non-holders 71-81. **Diagnostic (hand edit, energy set
  to 99 on the same bomb-holding saves): (11,18) 27%, (11,19) 21%, (11,20) 2%.** So most of the gap is energy: the
  lineage that carries the item arrives nearly dead and dies in a corridor an ordinary save crosses a third of the
  time. Same shape as Kraid (arrivals at ~25 energy). The pair-freshness rule gave bomb holders 87% of tries and could
  not fix this. The lever now is strength: carry the item on healthy saves (--stronger-finds pays a try for leaving a
  stronger save at a known place; built Dec 17, never raced).
- **Do runs ever regain energy? Rarely: losses outweigh gains ~30 to 1 (Dec 17 ~23:40 MST; Q4, 4.36M kept saves
  against the save their try started from; energy_gain.py; energy read in tens from hoarded byte 263).** Energy fell
  in 16.9% of saves (mean -18), rose in 0.6% (mean +16), same in 82.6%: about 3.0 energy lost per kept save against
  0.1 gained. Rises without a new tank: +10: 8,100 saves; +20 to +40: 3,530; +50 to +90: none; so farming shows up
  (small drops), mostly in Kraid's Lair (2,20,7) and the start corridor (0,14,3), but never as a sustained top-up. A
  new tank (84 saves) gives a median +190: the only large refill, as Josh said. Live saves at the end: median 40
  energy, 12% at 80%+ of their capacity; bomb holders median 30, others 50. keep.beats keeps the healthier save at a
  place; nothing seeks health. (An "energy regained along the ancestry" line in the script is not trusted: tank
  counts are unknown on early saves.)
- **Stage 3 scorer (declared before stage 3 runs) on the stage-2 forks as a baseline (stage3_score.py; fork-made
  bomb-holder saves; energy in tens).** In the corridor rooms (11,18)-(11,20) / in the room of the last two cells
  (11,21)-(11,22) / in Norfair: control 19 / 0 / 0; --value-off 20 / 0 / 0; --value-off --pair-fresh 214 / 0 / 0;
  --pair-fresh 301 / 0 / 0; **--pair-fresh --pair-power 1: 4,772 / 1,421 / 0.** Median energy of those corridor saves:
  0 (under 10) in every arm; none hold 50+. So the steeper rule did carry bombs to the end of the corridor, one room
  from the elevator, in 120M frames, and they arrive with no energy left: attention fixed, strength not.
- **Stage 3: paying for "stronger" does not make carriers stronger (Dec 18 ~01:30 MST; Q4 snapshot, 120M-frame
  forks, seed 95, pair-fresh 078148a; all arms on --pair-fresh --pair-power 1; declared scores, stage3_score.py).**
  Fork-made bomb-holder saves in the corridor / in the last room before the elevator / in Norfair, and their median
  energy: baseline 1,370 / 145 / 0, energy under 10 (seed 91's baseline: 4,772 / 1,421 / 0); + --stronger-finds 286 /
  0 / 0, under 10; + --acquisition-finds 2,602 / 838 / 0, under 10. No arm has a corridor save with 50+ energy; no
  graph node gained. --stronger-finds paid 8,643 stronger-only tries a mean target of 12.5 (a map spot is ~1): it
  swamps the scorecard, pulls tries away from carrying, and energy does not rise. Rejected as built. The item reward
  fired once per 70K tries: a fork this short can't test it (power-on run PF3 queued). Baseline seeds differ 10x on
  the corridor counts (145 vs 1,421): one seed can't rank arms on that score; the energy result (under 10 everywhere)
  is the same in all five forks.
- **PF1 (hands-off, pair freshness power 1, seed 7) at 808M frames: 6 of 46 nodes (2 items, 1 tank, 2 packs), 121
  rooms, flat since ~300M.** No bombs yet (old runs: 732M, 1,085M).
- **Energy map of Q4 (Dec 18 ~02:00 MST; reports/energy-map.md in metroid-work; exact energy from the labels table).**
  Lost 2.50 vs gained 0.07 per kept save (35 to 1); gains match the game's drops (+5: 23,202; +20: 4,711; largest +40),
  seen in 195 of 234 cells; no cell has a positive mean. The 15 most damaging cells are all in Kraid's Lair. The best
  gain cells are the Norfair corridor itself, Brinstar (11,20) and (11,19); (11,18) is heavy damage, few drops. A
  ratchet (always continue from the healthiest save) would climb 10 -> 50 energy in ~500-1,000 tries there; blind
  picking never climbs. **Carriers:** all 42 bomb holders at (11,19) descend from one pickup save (735M, 70 energy)
  through one chain of 95 kept saves over 1.5B frames; it held 69 energy at (7,13) and lost 64 in its last 17 steps;
  the whole road got ~10,600 of 4.5M tries. **Tanks:** a pickup takes energy from a median 8 to 199; the refill is
  spent in ~50-100 kept steps. Open and untaken: upper Brinstar (3,27): healthy bomb holders (median 126 energy, 3,874
  tries) sat 3 cells away at (4,30) for 1.7B frames and nobody stood on its row; Kraid's room tank: 1,020 saves in the
  cell, all at 14 energy or less; ceiling tank: no ice holder within 4 cells. **Does health pay:** the cliff is below
  30: tries from 0-9 energy die 47% of the time vs 4% at 30-59 (within the same cell, epoch and bomb status; shuffled
  control 0), and 17% of ALL tries start at 0-9. Above 30 the gain is modest. New places per try do not rise with
  health, so a value trained on new places has no reason to want it.
- **First bomb holders in Norfair (Dec 18 ~02:30 MST; unit fork strongacq-s1095: power-1 pair freshness +
  --stronger-finds + --acquisition-finds, 120M frames from Q4).** A bomb-holding save first stood in a Norfair room
  108M frames into the fork; 3,209 such saves by its end (12M frames later), 9 Norfair rooms entered by bomb holders,
  0.70% of tries from bomb holders in Norfair; corridor saves' median energy 20, 11% with 50+ (under 10 and 0% in
  every other fork). No new room for the run yet (the Norfair bomb floor wasn't reached in the time left). **Not
  attributable:** the thinkpad's --stronger-finds arm (same switches but for the item reward, which fired in neither)
  put 0 bomb holders past the corridor, and two baselines differ 10x. One fork in seven on these settings got through;
  it shows the corridor is crossable under power-1 freshness, not which switch did it.
- **Guards branch (guards 277f24b, from pair-fresh; 250 tests, refcheck unchanged; Dec 18 ~03:30 MST).** (1) The
  chunk line "share of tries from room groups 1000+ tries dry" reading 0.0 under --pair-fresh is right: a group's
  streak can't exceed the tries of its least tried pair, and at power 1 such a group's weight is divided by 1,000+.
  **But the live dry streak is not the one the soft give-up case was made on:** replaying Q4's tries through the real
  Archive gives 10.9% of tries from groups 1,000+ dry (3.6-23.8% per 250M frames), against 35.7% (17.8-59.4%) if a
  streak ends only at a place new under every item set, and 50-65% in the lost offline analysis. The live streak also
  ends when an old place is reached with a new item set, and each of the 26 relists of item entries restarts groups
  at 0. So --give-up and --dry-context were raced on much shorter streaks than their case assumed: their null in
  stage 1 is not a fair test of Josh's idea. (2) Audit guards: chunk metrics and forkbench rows now say when a saved
  value model was not loaded (per-arm line in the race summary); checks/forks.py lists every fork and refuses a
  scoring set that leaves one out. (3) Pickup-history entries in --pair-fresh: a perfect filter (truth as the rule)
  is worth ~4x for bomb holders right after the pickup (10.5% -> 39% of picks at 750M) and ~1.1-1.2x later; none of
  four general criteria (packed bits; gained in 2+ rooms; lock evidence; write-once bytes) is clean, so nothing was
  built. Found on the way: history slots stand in for counter levels (a 2nd tank makes nothing fresh once history is
  dropped), and each relist resets pairs. reports/dry-share-line.md, reports/pair-entries.md in metroid-work.
- **Rule B checked offline before building: not clean as stated (Dec 18 ~04:30 MST; Q4's 4.37M kept saves;
  reports/rule-b.md).** Rule B = a try that leaves a save beating the one kept at a known place is paid by how much
  more it holds, each entry as a share of the most ever held. All entries: 962K paying events, 71% of the payment to
  pickup-history bytes, energy 2.4%. Restricted to entries seen going DOWN 100+ times before (true supplies, no
  look-ahead): junk 4%, energy 12.7%, missiles 83%; worth per try 7-9% of new places' (the flat predecessor: ~100%).
  **But 97% of that payment is for arriving with more than the save kept there, 2.4% for a gain the try itself made**:
  it pays the same ~4,600 tries per 70K that --stronger-finds paid (stage 3: energy did not rise), only less. Paying
  only what a try regained against its own start would pay 195 tries per 70K (0.4% of the scorecard). A tank's count
  and capacity never go down, so the supplies-only form doesn't pay a tank at all except through the refill (0.16 of
  a find as scaled). The "most ever held" scale is set by 61 glitched saves (byte 263 read as 0x99). It doesn't point
  at the untaken upper-Brinstar tank ((4,30) is an ordinary cell by payment). ~60% of the paid rise at a place is
  ground already paid there (40-75 incomparable saves per place each climb their own ladder). Not built.
- **--stronger-finds redefined as supplies carried (branch supplies-carried a00b83f, from guards; 259 tests, refcheck
  unchanged; Josh approved Dec 18).** A try that leaves, at a place the run already knew, a save holding more of the
  run's own judged supplies (supplies.Verdicts; energy and missiles in Metroid) than the save it replaced there is
  paid in proportion: per try, the largest over places of the sum over supplies of min((new - old) / scale, 1), times
  the kind's surprise under --find-weights. Scale = the largest amount more than 1 in 1,000 holders have held (Q4:
  energy 40 tens, where glitched saves read 153). Item bits, counters and bookkeeping bytes pay nothing. 3-minute
  power-on smoke: 167 stronger-only tries, mean target 1.57, vs 293 record-only at 2.36 (the first version, summing
  over places, gave 13.9). Known limits: an early wrong supply verdict gets paid until re-judged (one smoke run judged
  an unrelated byte a supply for a while); early scales are small. Hands-off run SC1 (unit, seed 13) started with it
  on top of power-1 pair freshness; PF3 (item reward) stopped for the slot at ~400M frames, 5 of 46 nodes.
- **Fair give-up built (branch give-up-fair fb1ecd9, from guards; 251 tests, refcheck unchanged; Dec 18 ~08:00 MST;
  reports/give-up-fair.md).** The streak --give-up and --dry-context read now ends only when a try from the (room,
  item set) group finds a place new under every item set, and survives a relist of item entries. Replaying Q4: 50.0%
  of tries started in a group 1,000+ dry (old streak: 10.9%; the original offline case: 50-65%), and those tries found
  1.4% of the new places. Predicted effect of 1 / (1 + dry/1000) on a control archive: 24-27% of picks move; picks
  from 1,000+ dry groups 76 / 53 / 69% -> 54 / 29 / 43% at 750M / 1400M / end, going to bomb holders and the Lair.
  Cost side clean on Q4: bomb-floor crossings came at streaks 0-133 and Kraid's door entries at 16-303 (no delay); 0
  of 291 new rooms delayed 2x or more; before bombs it would have removed 56% of the wasted bomb-floor tries. On top
  of --pair-fresh --pair-power 1: nearly redundant early (7% of picks move at 750M), not late (17% at 1400M, 24% at
  the end; 1.2-1.7x for the bomb front, Kraid's door and frontier rooms; shuffled placebo 0.9-1.0x). A room-only
  streak restarting on a new item entry was worse (it gives up on bomb holders with their crowded room). Suggested
  race: power-1 pair freshness with and without --give-up 1000, plus --give-up-shuffled, forked late. Not raced yet.

## Dec 17 23:30 — PF1 stopped at 1,255M (stalled at 11 of 46); its archive becomes a fork point

- PF1 (pair freshness, hands-off, seed 7): 11 nodes by 924M, none after, through 1,255M. Stopped by hand; the declared
  "nodes at 1.5B" score was NOT measured.
- Open and untaken for 390-425M frames: Brinstar ice beam, varia, second missile pack, upper tank; Norfair bubble and
  two row-15 packs, upper Norfair, lower Norfair; Lair tank, fourth pack, Kraid-room tank, Kraid.
- SC1 (same + supplies carried, seed 13) at 444M: 5 nodes, no long beam or bombs yet (PF1 had long beam at 175M).
  NR1 (no rule) at ~470M: 119 rooms, morph only.
- New test, declared before the run (unit, ~/forkpf1, code a00b83f, snapshot pf1stall = PF1 at 1,255M, seed 97, 100M
  frames, arms fresh1 vs fresh1 + --stronger-finds): (1) fork-made bomb-holder saves' median energy and share with
  50+; (2) fork-made bomb-holder saves in Norfair; (3) new rooms. Anything else is exploratory.

## Dec 17 23:50 — How close PF1 stood to each open node (scripts/near_frontier.py, all saves ever made, 1,255M)

Cells are map cells; "near" = same area, within N cells. Energy = tanks x 100 + tens x 10 of bomb holders there.
- Kraid's room (29,8): 2,884 saves inside it, all bomb holders, median energy 30. 19,063 within 1 cell (median 20).
- Lair tank (22,10): 0 in the cell; 18,572 bomb-holder saves 1 cell away, median energy 10.
- Lair fourth pack (25,10): 0 in the cell; 8,321 one cell away, median 10.
- Brinstar upper tank (3,27) and second pack (3,24): nobody within 1 cell; 26,148 / 7,723 bomb holders 2 cells away,
  healthy (median 80-90). Not a weakness problem.
- Brinstar ice beam (9,19): 1 save within 1 cell (no bombs); 24,653 bomb holders within 2 cells, median energy 10.
- Varia (2,15): no bomb holder within 2 cells (19,411 non-holders 1 cell away).
- Norfair packs (15,17)/(15,19)/(15,20): no bomb holder within 2 cells (no bomb holder in Norfair at all).
Caveat: cell distance ignores walls; "1 cell away" may be a long walk.

## Dec 18 00:30 — Supplies rule from PF1's stalled archive: took the Lair tank (one seed each, exploratory strength)

Unit, ~/forkpf1, a00b83f, snapshot pf1stall (PF1 at 1,255M, 11 nodes), 100M frames each. The race tool gave the arms
different seeds (fresh1 97, supplies 1097).
| arm | new bomb-holder saves | median energy | with 50+ | in Norfair | new rooms | gained |
|---|---|---|---|---|---|---|
| fresh1 (pair freshness only) | 98,440 | 20 | 17% | 0 | 0 | nothing |
| + --stronger-finds (supplies carried) | 110,451 | 30 | 22% | 0 | 1: Lair (22,10) | second energy tank (the Lair tank) |
- Declared scores: energy up a little (20 -> 30, 17% -> 22%), Norfair 0 v 0, rooms 1 v 0.
- Not declared, so exploratory: the supplies arm took the Lair tank, a node PF1 stood one cell from for 390M frames.
- One seed per arm; confirmation pair (seed 98, Lair tank now a declared score) started 00:32, log ~/forkpf1/race2.log.

## Audit (Dec 18 00:54 MST; Lair tank fork, 3 v 3, clocks, give-up race, merge staleness)

Top points and what I'm doing:
1. The Lair tank result is one unpaired draw per arm (forkbench seeds arm k with seed + 1000k). Acting: meanings of
   the seed-98 pair written below before it finishes; a real-vs-healed reach probe from bomb holders next to the tank
   (scripts/reach_probe.py) is running on the unit.
2. The 3 v 3 hands-off design (rule vs no rule) was dropped without a note; there is still no clean hands-off test
   of pair freshness. Acting: noted in ACK as dropped; fork tests from frozen archives replace it.
3. Clock times in FINDINGS/ACK/MARK were typed by hand and are often wrong by hours (some Dec 18 labels are Dec 17).
   Acting: from now on headings and marks use `date`; past labels stay as written (git has the real times).
4. The laptop give-up race likely can't separate its arms on rooms at one seed; read it against the offline estimate
   in reports/give-up-fair.md, and expect a null on rooms.
5. Challenge to "strength first": healthy bomb holders sat 2 cells from the Brinstar upper tank for 1.7B frames. The
   reach probe also covers that tank and varia: if healed saves don't get there either, those need a route or
   technique, not supplies.
6. ~30 branches from Dec 4-15 are unmerged and stale (biggest: autochain-heads 52 commits, long-lived 18). To be
   merged as default-off switches or deleted, with a line in ACK each. Not cheap; queued.

Seed-98 pair, decided now: supplies takes the Lair tank and fresh1 doesn't -> 2 v 0, worth a third pair with shared
seeds; both take it -> the tank story is dropped (it's reachable by plain search in 100M); neither -> the seed-97 tank
was luck, story dropped unless the probe shows healing matters; only fresh1 -> dropped.

## Reach probe (Dec 18 00:56 MST; scripts/reach_probe.py, PF1's saves, 200 random tries of 1,000 steps per start cell)

Share of tries from bomb-holding saves near a target that stand on the target cell, real energy vs energy set to 99:
- Lair tank (22,10), from the 5 neighbouring cells (median energy 10-28): 0 of 1,000 real, 1 of 1,000 healed.
- Brinstar upper tank (3,27): PF1 has no bomb holder in rows 3-4 at all; from row 5 (median ~30): 0 v 0.
- Varia (2,15): no bomb-holding saves within 2 cells to start from.
Reading: random pressing from next door almost never reaches these cells, healed or not, so this probe gives no sign
that weakness is what keeps them closed; it can't rule weakness out either (a 1,000-step random walk is a crude proxy
for the explorer's chained tries). The upper tank and varia gaps are about getting there at all, not about energy.

## Seed-98 confirmation pair (Dec 18 01:30 MST): the Lair tank story is dropped

| arm (seed) | new bomb-holder saves | median energy | with 50+ | Norfair | gained |
|---|---|---|---|---|---|
| fresh1 (98) | 91,565 | 30 | 22% | 0 | nothing |
| supplies (1098) | 113,871 | 30 | 24% | 0 | nothing |
By the meanings declared before it finished: neither took the tank, so the seed-1097 tank was luck. Across both pairs
the supplies rule moves energy a little at most (20 v 30, then 30 v 30) and puts no bomb holder in Norfair. Together
with the reach probe (healing doesn't open the Lair tank, upper tank or varia to random pressing), "arrive stronger"
is not what keeps PF1 stuck at 11 nodes.

## Code review (Dec 18 01:30 MST; a214e66..6f195c7)

Confirmed and fixed (branch review-dec18): the --give-up-shuffled placebo dealt streaks from dead room groups too
(frozen streaks, so not the real arm's spread) -> now deals only among live groups; tests/test_prefetch.py had lost its
"messages bigger than the pipe" assert -> restored, passes; tools/test all ran refcheck beside the tests where its
5-minute cap could cut it -> runs after. The laptop give-up race's placebo arm runs the old code: its "placebo =
fresh1" check is not trustworthy.
Tried and reverted: rejecting ignored option combinations (--pair-power without --pair-fresh, value-only options with
--value-off, negative C): 12 tests pass those combos on purpose; needs its own change.
Not fixed: context width in five places and stale values under the context switches (both go if the losing context
switches are deleted); supply verdicts start empty after a resume; still open from Dec 17: --record-budget pays per
item set, a first record earns 0.

## Button and weakness probes (Dec 18 02:31 MST; scripts/button_probe.py, reach_probe.py, closest_shots.py; PF1's saves)

Josh challenged "weakness doesn't matter" as cherry-picked: it was (3 spots). Now:
- Norfair corridor, 450 tries of 1,000 steps from bomb holders at (11,18)-(11,20): reaching (11,21) random 6.2% v
  refilled 14.2%; the elevator cell (11,22) 0.7% v 1.1%. Weakness matters here (as the Dec 17 probe said).
- Lair: bomb holders next to the tank and fourth pack have 2-30 energy (often 2-10); screenshots show acid floors and
  enemies. Random tries reach neither cell, refilled or not (1 of 500 with refill + bomb sequences).
- Brinstar upper tank / second pack: the saves "two cells below" stand in a corridor with a solid ceiling (screenshots
  in reports/shots/); map-cell distance was meaningless there. No mode reaches rows 3-4.
- Ice beam (9,19): 0 v 0 from 7 start cells (probe killed partway).
- Hand bomb sequences (DOWN, then B every 1-12 steps with one direction, 3-12 taps, 3% of steps): no gain anywhere.
  Caveat: not checked that the sequence actually bomb-jumps; it may be the wrong rhythm.
Reading: refills help where the way is known and costly (corridor); elsewhere random tries from the nearest saves
don't get there at all, so a wall-aware distance (the run's own walked paths) is needed before saying why.

## Bomb rhythm check (Dec 18 02:34 MST; scripts/bomb_jump_check.py, 30 bomb holders at Brinstar (5,27))

Morph, then tap B (2 frames) every G frames, 25 times: Samus rises a median 19 px (one bounce) at every gap from 5 to
24 frames, against 0 with no taps; best single save 72 px. No fixed rhythm climbs: chaining bombs needs timing that
reacts to where Samus is, not a metronome. So the button probe's bomb sequences did bounce Samus; they just can't
climb, and a fixed-rhythm "word" won't learn a bomb climb either. Not known: whether any stuck item needs one.

## Main-process speed merged (Dec 18 02:37 MST; branch perf, report reports/main-process-bottleneck.md)

Laptop, Q4 snapshot fork, 6 workers: main thread 96 -> 18 CPU-seconds per million frames; workers 44% -> 96% busy;
frames/s 10.2K -> 19.0K on a shared laptop; value fits 21-39 s -> 6-7 s and the 30-45 s stop after each fit gone.
Same picks (one-worker 3,000-try run identical; refA unchanged; full suite 275 passed). Every replay file refolds once.
Not fixed: supply probes run in the main process with workers idle (~8 min at every Q4-sized fork or resume start).

## Diagnosis of PF1's 13 open nodes (Dec 18 02:48 MST; scripts/reach_map.py on the disassembly world map, screenshots in reports/shots*, room drawings)

Per node: where the run's bomb holders got (with energy), what stands between, first-pass bin
(A = never gets to the approach with the right kit, B = gets there too weak, C = gets there and needs a move it can't make).
- Norfair: 3 packs, upper and lower Norfair (5 nodes). No bomb holder in Norfair at all; non-holders walked row 14
  and (15,21-26) right next to the packs. The corridor to the elevator: refills double the crossing rate (6% -> 14%).
  Bin B (weakness in the corridor), then A.
- Kraid and his room's tank (2): 2,884 bomb-holder saves inside his room at ~30 energy; the Dec 16 fight work showed an
  energy wall. Bin B.
- Lair fourth pack (25,10): neighbours (24,10)/(25,9) reached by bomb holders at 0-10 energy; screenshot: 1 energy over
  acid with flyers. Bin B.
- Lair tank (22,10): bomb holders on three sides at 10-19 energy; the way in is a morph-ball tunnel with breakable
  blocks through (22,9) (room drawing). Bin C and B.
- Brinstar upper tank (3,27) and second pack (3,24): their corridor (row 3) is reached only up the shaft at column 30;
  bomb holders get to (4,30) at ~14-30 energy and never to (3,30). (4,30) is an empty shaft screen with no ledges, only
  flying enemies. Bin C (a climb: bomb climb, frozen enemies or high jump; route not verified).
- Varia (2,15): non-holders stood next to it at (3,15)-(3,17); no bomb holder ever went back there. Bin A.
- Brinstar ice beam (9,19): row 9 is entered from shafts at columns 17/21; non-holders reached (8,21),(10,21); bomb
  holders never did. Bin A.
Count: B 8 (Norfair 5, Kraid 2, Lair pack), C 3 (upper tank, pack 2, Lair tank, the last also weak), A 2.
Checks running: button/refill probes from (4,30) and from the Lair tunnel and pack neighbours.

## Give-up from PF1's stalled archive (Dec 18 03:17 MST; unit, 5ac90f4, one seed per arm, unpaired)

| arm (seed) | items gained | new rooms | tries from 1,000+ dry groups | bomb-holder energy median / 50+ |
|---|---|---|---|---|
| fresh1 (99) | 0 | 1 (Brinstar 2,3) | 46% | 30 / 25% |
| + --give-up 1000 (1099) | 0 | 3 (Brinstar 17-19, 8-9) | 23% | 20 / 21% |
| placebo, live groups only (2099) | 0 | 0 | 32% | 30 / 25% |
Declared: no items in any arm; rooms 3 v 1 v 0 (one seed: not a result); give-up halves the dry share as built.
Energy (energy_gain.py on PF1): energy rose in 0.5% of saves, fell in 16.3% (its tank split is broken on PF1).
Next (started): DIAGNOSTIC fork from a copy of pf1stall with every bomb holder's energy set to 99 (heal_snapshot.py,
111,832 states), fresh1 seeds 99-100, seed 99 paired with the unhealed fresh1 s99 above. Declared: items gained;
bomb holders in Norfair; new rooms.

## Energy probes (Dec 18 03:49 MST; scripts/energy_probe.py, PF1 bomb holders, 600-step (40 s) sticky random tries)

| start | tries | energy ever rose | died within 40 s |
|---|---|---|---|
| Norfair corridor (11,18-20) | 600 | 1.8% (fire every other step: 3.2%) | 94% |
| Lair (21-25, 9-10) | 1,000 | 1.0% (fire: 1.3%) | 94% |
| Brinstar (7,20-25), (5,27), healthier | 800 | 0.8% (fire: 1.9%) | 79% |
Random pressing dies within 40 s most of the time, even from healthier Brinstar saves, and almost never picks up
energy (median rise 0 at the 90th percentile). Intuition: the explorer's tries spend energy and never earn it back;
a save's energy is set by how little damage its ancestry took, so "arrive healthy" = a lineage that avoided damage
(or took a tank). Firing more raises pickups only a little.

## Diagnosis revised (Dec 18 03:50 MST; wider reach map of upper Brinstar)

The row-3 corridor holding the upper tank (3,27) and pack 2 (3,24) runs from column 13 to column 29: its left end
joins the column-13 shaft, which non-holders climbed (rows 1-5) and walked to (3,16) before stopping (likely a bomb
wall, matching the graph's "needs bombs"). Varia (2,15) sits off the same shaft. Bomb holders reached the shaft's
foot (6,13)/(7,13) at 10-19 energy and never climbed it. So varia, the upper tank and pack 2 (3 nodes) are one
problem: weak bomb holders at the foot of a shaft that weaker-armed but healthier lineages climbed earlier. The
empty shaft at column 30 is the back way, not the route. Revised count: weakness at the approach for 11 of 13 nodes
(all but the Lair tank's morph tunnel and the Brinstar ice beam, whose bomb holders never reached its shafts).

## Healed-frontier diagnostic, seed 99 (Dec 18 03:52 MST; unit, 5ac90f4, paired with the plain fresh1 s99)

Same code, seed and options; the only difference is every stored bomb holder's energy set to 99.
| fork | bomb-holder saves in Norfair | new rooms | gained | bomb-holder energy median / 50+ |
|---|---|---|---|---|
| plain s99 | 0 | 1 | nothing | 30 / 25% |
| healed s99 | 17,633 | 18 (Norfair 11, Lair 7 incl. the tank cell (22,10) and pack 4 cell (25,10)) | the Lair energy tank | 90 / 76% |
Weakness is the main wall (Josh's view). Healthy arrivals were never made in PF1: at the corridor end (11,20)/(11,21)
the healthiest bomb holder ever had under 10 energy; Lair approaches max 30-40; the column-13 shaft foot max 40
(scripts/approach_energy.py). Seed 100 healed and the thinkpad pair (seed 101) still running.

## Night results, Dec 18 04:00-05:20 (Dec 18 05:00 MST)

- Healed seed 100 (paired design as s99): 6 new Lair rooms incl. the pack-4 cell, no Norfair. With s99 (18 rooms,
  Norfair, Lair tank): full energy at the front opens new rooms in 2 of 2 seeds; plain forks 0-3 rooms, never Norfair.
- --fresh-when-more (branch fresh-when-more 1d19b95: a healthier replacement starts untried; was --ucb only), paired s99:
  no change. Corridor best energy (11,17) 30 v 40, (11,20)-(11,21) 0 v 0; 1 new room; no Norfair. Null.
- Where the tries go: a 100M fork makes ~200K tries of ~500 frames; corridor row 11 gets ~1,000 (0.5%), almost all
  from bomb holders under 50 energy (approach_forks2.py), though 50+ saves exist one shaft up at (7,13)/(7,14).
- Small explorer from the healthiest (7,14) save (toy_explore.py, 100-step tries, 64 px places, 10K tries = 4M
  frames, all local): keeping the healthiest save per place reached (11,21) with 42 energy (seed 1) and (11,19) with 35
  (seed 3), energy rising on the way (drops picked up: 83 -> 106); keeping the first save per place never passed
  (11,18) with more than 12. (Seed 2 of each stalled before the shaft; runs stopped at 10K when their ssh closed.)
- Started: toy_whole.py, a bare Go-Explore from all of pf1stall's stored saves (healthiest-per-place v first),
  4 seeds each, 200K tries (~80M frames) — compare with the full explorer's 100M forks from the same saves.

## Healed seed 101 (thinkpad) (Dec 18 05:06 MST) and the laptop give-up race

- Healed s101: 10 new rooms (3 in Brinstar (17-19, 8-9), 7 in the Lair incl. the tank and pack-4 cells), the Lair
  tank taken. Healed tally: 3 of 3 seeds open rooms (18, 6, 10), 2 of 3 take the Lair tank, 1 reaches Norfair; plain
  forks 0-3 rooms, no tank (5 seeds). Plain s101 still running.
- Laptop give-up race from Q4 (old placebo code): no arm got through; give-up is deleted, so recorded only.
- Note: tools/capped stops any job at 4 minutes without LONG/LONG_MINUTES; the ice-beam reach probe and the first
  bare-explorer and corridor runs died that way (not from closing ssh as I first wrote). Both reruns are going.

## Corridor, small explorer at 30K tries (Dec 18 05:13 MST; toy_explore.py from the healthiest (7,14) bomb holder, 83 energy; 30K x 100 steps = 12M frames)

| keeping per place | seed 1 | seed 2 | seed 3 |
|---|---|---|---|
| healthiest | Norfair, 109 energy | Norfair, 98 | Norfair, 71 |
| first found | stops at (11,19), 4 energy | stops at (11,18), 1 | stops at (11,18), 7 |
Keeping the healthiest save per place takes a bomb holder into Norfair in 3 of 3 seeds within 12M frames, and its
energy RISES on the way (83 -> 120-133 along the corridor: enemy drops kept because a healthier save replaces the old
one). Keeping the first save never gets through. The full explorer from the same archive: 0 Norfair in 5 forks of
100M frames. So the corridor is not a skill wall; search that keeps and extends the healthiest arrivals crosses it.
Next: the bare explorer from the whole archive (running), then find which part of the full explorer loses this.

## Pair freshness blocks the corridor (Dec 18 05:44 MST; one-save bench corridor14 = PF1's healthiest (7,14) bomb holder, 83 energy; full explorer 1d19b95, 12M frames, 4 workers)

| arm | seed | rooms | Norfair rooms |
|---|---|---|---|
| explorer (fresh1: value options + --pair-fresh --pair-power 1) | 1 / 2 / 3 | 80 / 55 / 76 | 0 / 0 / 0 |
| plainvalue (value options, no pair freshness) | 1001 / 1002 / 1003 | 57 / 87 / 81 | 12 / 12 / 10 |
From one healthy save the full explorer without pair freshness reaches Norfair 3 of 3 in 12M frames, like the small
explorer; with pair freshness 0 of 3. Every PF1-stall fork tonight ran with pair freshness on. Also: freshstrong
(fresh1 + --fresh-when-more + --stronger-finds) from pf1stall s99 took the Lair tank (not declared: exploratory) but
left the corridor as it was (best (11,20)-(11,21) 0, no Norfair).
Started: pf1stall fork with pair freshness off, seed 99 (paired with fresh1 s99).

## Whole-archive results (Dec 18 05:54 MST)

- Bare explorer from all of pf1stall's stored saves (toy_whole.py: 64 px places x items, 1/sqrt(picks) per place,
  100-step tries, no value), at 100K tries (~40M frames): bomb holders in Norfair in 2 of 4 seeds keeping the
  healthiest save per place (85, 87 Norfair places) and 2 of 4 keeping the first (70, 58). Full explorer forks from
  the same archive at 100M frames: 0 of 9 (all options tried tonight).
- Full explorer with pair freshness OFF from pf1stall (s99, paired): no Norfair, no rooms; 74K of its 90K new
  bomb-holder saves are in Kraid's Lair. So at whole-archive scale the full explorer's tries sink into the Lair
  whatever pair freshness does; the bare explorer spreads them and gets through.
- Started: full explorer with --value-off from pf1stall (s99).

## Value off from pf1stall (Dec 18 05:55 MST; s99, 1d19b95, --value-off, no pair freshness)

No Norfair; 3 new rooms (Brinstar 17/19,8 and the Lair tank cell, tank not taken); 48K of 67K new bomb-holder saves
in the Lair. Neither the value nor pair freshness is what pulls tries into the Lair: picking per save is (the Lair
holds ~3x more live saves than Brinstar). Running next: --bucket-share 1 (each room group an equal share; from
2ce5039, before its deletion), with and without the value.

## More from the stalled archive, and power-on runs started (Dec 18 06:23 MST)

- --bucket-share 1 (each room group an equal share), from 2ce5039, pf1stall: with value (s99) no Norfair, took the Lair
  tank (exploratory); without value (s1099) nothing. Corridor end (11,20)-(11,21) best energy 0 in both.
- Thinkpad plain s101 (pair of healed s101): 4 rooms, nothing gained, no Norfair. Healed vs plain, 3 seeds: rooms 18/6/10
  v 1/?/4, Lair tank 2/3 v 0/3, Norfair 1/3 v 0/3.
- Bare explorer from the whole archive at 200K tries (~80M frames): Norfair with bombs 4/4 keeping the healthiest per
  place (119-156 Norfair places; corridor end energy 28-64), 3/4 keeping the first (84-91; corridor end 2). No items
  gained in either (tanks 1, missile cap 20). Full explorer from the same archive: 0 of 14 forks reached Norfair
  (pair freshness on or off, value on or off, bucket share, fresh-when-more, supplies rule).
- From one healthy save (corridor14 bench) the full explorer without pair freshness crossed 3/3: the algorithm works on
  a small young archive; at 263K saves (16 px places x item sets x records) new ground at the edge gets too small a
  share. The bare explorer has ~5,000 coarse places.
- Started (hands-off from power-on, code 1d19b95, no pair freshness, value options, 10 h): unit CG1 (--place-grain 4,
  seed 31) and CN1 (grain 1, seed 31, the pair); thinkpad CG2 (grain 4, seed 32). Declared: graph nodes at 0.25 / 0.5 /
  1.0B frames; frames to bombs; a bomb holder in Norfair; Kraid.

## Kraid fight, bare explorer (Dec 18 06:28 MST; toy_kraid.py, Q4's 30 Kraid-room places, 20K tries, laptop)

Real energy: Kraid's HP to 72-79 of 96 and stuck (2 seeds); refilled to 99: to 56-63 and stuck. No kill. The bare
explorer's coarse places (HP / 8) push the fight poorly; the full explorer's records did better on the bench (Dec 16:
killed Kraid in 4.2M frames from a 99-energy, no-missile save, 1 of 2 seeds; Dec 7: from the 299-energy honest save 1
of 3). Reading: Kraid needs a healthy arrival plus the full explorer's per-byte records. Stopped.

## Audit (Dec 18 06:49 MST; covers the night from ~01:00)

1. CG1/CG2 use --place-grain 4, which lost twice before (Dec 15: 15 v 42 rooms; Dec 16: 18 v 85) — I didn't check
   FINDINGS/ACK before launching (again). Acting: kept for now because at ~320M CG1 = CN1 (5 nodes each, same as PF1
   then); stopped if CG1 falls behind CN1 at 0.5B. From now on each MARK line names prior results for its setting.
2. CG1 v CN1 "same seed" pairs nothing once places differ; likewise healed v plain forks. Count seeds, not seed
   matches. Fair score: nodes at fixed frames (0.25/0.5/1.0B) against every earlier grain-1 power-on run (PF1, PF2,
   S2, S3, CN1); win rule declared now: CG wins if both CG1 and CG2 beat the best grain-1 run at 0.5B.
3. Bare v full explorer differ in six ways; both toy arms started from the healthiest-per-place archive, so the toy
   can't separate "coarse places" from "healthy starts". Not supported: "too small a share at 263K saves" (bucket share
   null) and "Kraid needs healthy arrival + records" (different starts). Supported: the full explorer crosses from one
   healthy save with pair freshness off (3/3 v 0/3).
4. "Weakness for 11 of 13 nodes" overreaches: healing opened Lair rooms (3/3), the Lair tank (2/3), Norfair (1/3), none
   of the column-13 trio, no Kraid kill. Shown for ~3-6 nodes. Nobody has looked at the shaft foot (6,13)/(7,13).
5. Best next test: healed pf1stall with pair freshness OFF (every healed fork had it on). Acting: running it on the
   laptop. Also: the full explorer from a cut-down archive; toy_whole with random starts; screenshots of the bare
   explorer's Norfair saves.
6. Cheap guards: capped should say it stopped a job at its cap; scoring scripts (progress.py) should be in git.
7. ~35 stale branches; fresh-when-more (null) unmerged. Acting: fresh-when-more goes into ACK as null; the stale list
   is still owed a pass.

## Power-on check at ~0.65B and next tests (Dec 18 07:24 MST)

| run | nodes at 0.5B | long beam at | now |
|---|---|---|---|
| CG1 (64 px places, seed 31) | 5 | 523M | 6 at 651M — stopped (lost the declared rule: needed to beat the best grain-1 run, 6) |
| CN1 (16 px, seed 31) | 6 | 372M | 6 at 627M — running |
| CG2 (64 px, seed 32, thinkpad) | — | — | 5 at 325M — stopped with CG1 |
| PF1 (16 px + pair freshness, earlier) | 6 | 175M | stalled at 11 |
Grain 4 loses a third time (prior: Dec 15, Dec 16).
Started: healed pf1stall with pair freshness off, seed 101 (unit; laptop runs 99-100); bare explorer from random vs
healthiest stored save per place, 4 seeds each (thinkpad, 200K tries) — separates "healthy starts" from "coarse places".

## Healed, pair freshness off, s101 (Dec 18 07:39 MST; unit)

7 new Lair rooms, the Lair tank taken, no Norfair; 185K of 259K new bomb-holder saves in the Lair. Same picture as the
healed forks with pair freshness on (rooms 18/6/10, tank 2/3, Norfair 1/3): from the whole archive, healthy saves
open the Lair and tries pile up there; pair freshness isn't what keeps them out of the corridor at this scale.

## Morning results (Dec 18 08:28 MST)

- Bare explorer from pf1stall, start archive = a RANDOM stored save per place (thinkpad, 100K tries): Norfair with
  bombs 4 of 4 (82-111 places). From the healthiest save per place: 2 of 4 at 100K (unit) / 1 of 4 so far (thinkpad),
  4 of 4 at 200K. Healthy starts are not what makes it work (answers the audit's confound): spreading picks over
  ~5,000 coarse places is.
- Healed, pair freshness off, laptop s99: 8 rooms (7 Lair), no Norfair. With s101: 2 of 2 no Norfair, Lair opened.
- Bare explorer from POWER-ON (unit, 4 seeds, 250K tries ~100M frames): morph and 5-10 missiles only, no tank, no long
  beam; the full explorer has 5 nodes by ~120M. Coarse places lose the early climbs (as grain 4 did, 3 times).
- CN1 (full explorer, 16 px, no pair freshness, seed 31) at 1.31B: 10 nodes (bombs 779M, Kraid's Lair 1,082M, two Lair
  packs). PF1 (with pair freshness) had 11 by 924M.
Reading: fine places win the early climbs; spreading picks evenly over coarse map blocks wins later, when the archive
is big. Room groups are too coarse for that (one Brinstar corridor is one room: bucket share gave it ~0.1% of picks;
the bare explorer gives its ~50 blocks ~1%). Next: keep 16 px places for keeping saves, but share picks per coarse
map block (generic: the scroll place at 4x grain), then a save within it.

## --screen-share from pf1stall (Dec 18 08:54 MST; e084240, branch screen-share)

Each screen x item set an equal share of picks: with value (s99) and without (s1099): no Norfair, no new rooms, nothing
gained; 26K and 19K of 32K and 25K new bomb-holder saves still in the Lair. Null, like --bucket-share. So spreading
picks per screen (or room) isn't what the bare explorer does differently, or the full explorer's "item set" splits the
Lair into many more pieces than the bare explorer's (which uses only the items byte). Open question for the morning.

## Where the full explorer's tries go, and the real difference from the bare explorer (Dec 18 09:03 MST)

tries_by_area.py over the pf1stall forks (~190-200K tries each): Brinstar non-holders 34-49%, Lair bomb holders
29-43%, Brinstar bomb holders 9-13%, Norfair non-holders 9-16% — nearly the same mix under every option tried
(pair freshness on/off, value on/off, bucket share, screen share, fresh-when-more). It tracks the live save counts
(Brinstar 148K in 33 item sets, Lair 79K in 7, Norfair 36K in 15; kit_split.py): each save gets ~1 try, so the weights'
multipliers barely move anything. My earlier "tries pile into the Lair" read new-save counts, not tries — wrong.
Brinstar bomb holders got ~24K tries per fork, more than the bare explorer spent near the corridor, yet never crossed.
The difference is preference for the new: in the bare explorer each of ~5,000 places has been picked ~40 times
(weight 1/sqrt(41) ~ 0.16), so a new place at the front (weight 1) is picked ~6x more; in the full explorer each of
~260K saves has ~1 try (weight ~0.7), so a new save at the front is barely preferred and its tries scatter.
Next to build: count tries per coarse block (64 px x kit) and give a block 1/sqrt(1 + its tries), shared by its saves —
the bare explorer's rule — keeping fine places for which saves are kept.

## Healed without pair freshness, all 3 seeds (Dec 18 09:13 MST)

s99 8 rooms, s100 7, s101 7 — every one the Lair's tank and pack-4 cells (s101 took the tank); Norfair 0 of 3. With
pair freshness the healed forks reached Norfair 1 of 3. Healthy saves alone don't get the full explorer into Norfair
from the whole archive. Running: --block-tries (branch block-tries dda28eb: tries counted per 4x4-place block with
one item set, the penalty shared by the block's saves — the bare explorer's rule) from pf1stall, with and without value.

## Block-tries v1 was broken; v2 running (Dec 18 09:35 MST)

--block-tries v1 (dda28eb) from pf1stall: null (no rooms, nothing gained), but 188,006 of its 188,023 tries started
from record saves: places that aren't on the scroll map each counted as a block of their own, so every untried record
save looked new. Not a test of the idea. Also learned: 40% of pf1stall's live saves are record saves (105K of 263K),
and in the ordinary forks 23-38% of tries start from them; the bare explorer has none. v2 (fc46bae: a record save's
block is its room and measure; blocks keyed per save, since record saves share one choice group per room) running
with and without value. Also: --screen-share had the same per-record-save flaw (non-scroll saves each a screen).

## Bare explorer, random v healthiest start archive, 200K tries (Dec 18 09:37 MST; thinkpad)

Norfair with bombs: random starts 4 of 4 (103-151 places), healthiest starts 4 of 4 (119-156). The start archive's
health doesn't matter for the bare explorer. Thinkpad now runs block-tries v2 seed 98 from pf1stall.

## Which records draw tries (Dec 18 09:55 MST; fresh1 s99 from pf1stall)

45,332 of 199,551 tries (23%) start from record saves, spread thin over many measures: top bytes 0x3FD 2,932,
0x3ED 1,807, 0x4C1 1,386, 0x4C0 1,255, 0x3FE 1,255, 0x0 1,139, 0x1E5 784, 0x3DD 776, 0x7A2 754, 0x42B (an enemy's
HP slot) 734. No single byte dominates; some look like scratch memory (0x0, 0x1E5 is in the stack page). Not yet
checked whether any of these records ever led to a find; parked as a question (are a quarter of tries on records
worth it?).

## Block-tries v2 from pf1stall (Dec 18 09:58 MST; fc46bae)

With value (s99) and without (s1099): no Norfair, no rooms, nothing gained; tries by area unchanged (Brinstar non-holders
41/51%, Lair bomb holders 36/22%, Brinstar bomb holders 10/11%). Null. Picking rules (per save, per screen, per block,
per room) don't separate the two explorers: the bare explorer's tries by area are probably much the same (its places
by area are in similar proportion). Next: ablate the bare explorer toward the full one, one difference at a time,
starting with 16 px places (running, 4 seeds); thinkpad runs block-tries v2 seed 98 for completeness.

## Bare explorer at 16 px places (Dec 18 10:45 MST; 4 seeds, random starts, 50K tries)

~47K start places (10x the 64 px version); Norfair with bombs already 1 of 4 at 50K tries (running to 200K). Fine
places don't stop the bare explorer, so the grain isn't the difference either. Corridor tries in the full explorer's
block-tries forks stay at a few hundred per cell, nearly all from bomb holders under 50 energy.

## Uncapped saves, and a region cut (Dec 18 11:13 MST)

- --keep-saves 2000000 (trim never prunes) from pf1stall, s99 (thinkpad): 1 new room, no Norfair. The cap isn't it.
  (Thinkpad now plays a 100M fork in 16 min after the main-process speed work.)
- Started (laptop): forks from a copy of pf1stall with every live save outside Brinstar rows 5-11, cols 12-30 retired
  (81K of 263K kept; hoard list, value and records as they were), value options, seeds 99-100. If these cross, the
  whole archive's size/spread is the problem; if not, something the run carries (value, hoard list, records) is.

## Keeping many saves per place, and one best save instead (Dec 18 11:23 MST)

- pf1stall keeps 263K live saves at 119K places: median 1 per place but 48% of saves sit at places holding 5+; where a
  place holds 2+, its best and worst saves are a median 50 energy apart (90th pct 170). In the plainvalue s99 fork only
  28% of tries from such places started from the place's healthiest save (saves_per_place.py).
- Josh: a player keeps one best save per spot, items first, then supplies — the longer an upgrade lasts, the more it
  is worth. Built as --best-per-place (branch best-per-place 6a38ceb): a place's whole share of picks goes to its save
  worth most, each hoarded byte weighed by how long a gain of it lasts in the run's own tally, (rises + falls + 1) /
  (falls + 1): an item bit that never falls outweighs a counter that rarely does, which outweighs a supply spent all
  the time. No hand numbers; the keep rule is unchanged (picks only).
- Running: laptop, v2 seeds 99-100 from pf1stall; thinkpad, the first version (3310719: best supplies within each place
  x item set) seeds 99-100.
- The region-cut test could not run: replay checks retirements against the run's own decisions and rejected the
  injected ones (replay.Diverged). The copy was restored to the plain archive (count checked).

## Midday (Dec 18 12:21 MST)

- Best-per-place v1 (3310719: best supplies within each place x item set), thinkpad s99/s100: no rooms, nothing gained,
  no Norfair. Null.
- CN1 (16 px, no pair freshness, power-on) was killed by its own memory cap at 08:38 at 1.31B frames, 10 nodes (bombs
  779M, Kraid's Lair 1,082M). I didn't see it for ~4 hours. PF1 (pair freshness) had 11 by 924M.
- Bare explorer at 16 px, 100K tries: Norfair 1 of 4 (s2, 423 places).
- Running: tiered best-per-place (25f4775), laptop seeds 99-100 and unit 101-102.

## Audit (Dec 18 12:53 MST; covers 07:24-12:21 and the share branches)

1. --best-per-place v1 and v3 had block-tries v1's bug: shares keyed by the raw place, so every record place (40% of
   saves) got a full share instead of its room's records sharing one. Their results don't count (v1 "null" withdrawn).
   Also: tanks/capacity counted as "have any" (counter entries carry '&'), and tiers were really one byte each, so a
   missile could outrank 90 energy. Acting: fixed as v4 (ecd3403): shares by the choice group place_shares uses;
   lasting holdings (bytes that never fell) first, then the rest weighed by how long gains last; counters by amount.
   Tests now cover record places. Running: unit 101-102, thinkpad 99-100.
2. Correction: "fine places don't stop the bare explorer" (10:45) was on 1 of 4 at 50K; at 100K, 16 px is still 1 of 4 v
   4 of 4 at 64 px. Grain matters for the bare explorer; block-tries only made picks coarse, not keeping.
3. Untested differences between the explorers: try mechanics (styles, long tries, a start kept every 8 steps), record
   saves, keep rule, item key, value/momentum, tries inherited by forks. Next best test: give the bare explorer the full
   explorer's try generator; if it stops crossing, the gap is in the tries, not in choice (5 choice nulls so far).
4. Guards owed: one helper for share-rule grouping + a test that record saves' total share matches the default; a
   first-chunk print of the record share of tries; capped to report memory-cap kills (CN1 died unseen 4 h) and the
   status check to flag logs that stopped growing; tries_by_area.py as the standard fork read.
5. Stale branches still owe their merge-or-delete pass; screen-share, block-tries and fresh-when-more (all null) get an
   ACK line and deletion.

## Guards from the midday audit (Dec 18 12:57 MST)

- tools/capped now says when it killed a job at its memory cap (status 137), as it already does for the time cap
  (150251d, on main; checked with a deliberate 400 MB job under a 200M cap).
- Share-rule grouping: --best-per-place v4 uses the same choice groups as place_shares, and its test checks that a
  room's record saves get the same total share as without the flag. The other share options (screen-share,
  block-tries) are null and due for deletion rather than repair.

## Best-per-place v4: smoke shows the "lasting" tier is mostly pickup history (Dec 18 13:18 MST)

v4 (ecd3403) crashed at once in all forks: counters (4218&255) have no archive.held entry. Fixed (c2103f1: a counter's
scale = the most any save holds) and smoke-tested (3M frames, unit) before relaunch. The smoke says the rule doesn't
do what it should: only 18% of tries from places with 2+ saves started from the healthiest (plain: 28%), records 42%
of tries. Cause: pf1stall's hoard list has 108 entries; ~90 never fall in the tally — the 8 tank bits (4215), 8 item
bits (4216), capacity (4218), and ~80 pickup-history bits (4230-4249). Counted one each in the "lasting" tier, a save
with more history bits (older lineages) outranks a healthier one. By the tally alone history bits look like upgrades.
Not relaunched; options for Josh.

## Code review (Dec 18 13:44 MST; main 6f195c7..21ffc73 + screen-share, block-tries, best-per-place 935b1a8)

Confirmed (by toy runs) and fixed on best-per-place (9026b04):
1. All records in a room were one group ranked by supplies, so only the healthiest record kept a share: a boss
   fight's deepest (low-energy) records were never picked. Now saves compete only within an exact place and item set.
2. Grouping by place x item set gave a place with k item sets k full shares, so the arm changed two things at once.
   Now each choice group keeps its plain total, split over its spots' winners. Tests cover both.
   => The version-D forks now finishing (935b1a8) carry both confounds; they count as exploratory only.
Also found: --block-tries silently drops --best-per-place (and is ignored under --ucb) — block-tries is null and due for
deletion; screen-share has the same record confound (also due for deletion); tools/capped can still miss a memory kill
when the kernel kills a worker and the main exits 1 (fix: read the scope's memory.events oom_kill) — owed.
Main's speed merge and the supply-probe pool traced equivalent; the pool briefly doubles processes during a relearn.
Still open from 01:30: --record-budget's first record earns 0; supply verdicts start empty after a resume.
Housekeeping: 16 old explorer-review worktrees removed.

## Where and why energy is lost (Dec 18 14:23 MST; energy_loss.py on PF1's stored saves, damage_cause.py probes, screenshots in reports/lava/)

- Where (offline, 39 s, 646K bomb-holder parent->child steps): no single hotspot; losses spread over the Lair (20-38% of
  steps in its worst cells lose energy) and Brinstar's long row-7 corridor (~25% of steps); a losing step costs 13-21.
- Why (probes from bomb holders, the game's own flags 4 SamusInLava / /bin/bash30A SamusHit, 1,040 tries of 300 steps):
  Brinstar row 7 / row 11 cells: lava 75% of energy lost (9,440 small ticks), enemies 25%; Lair hotspot cells: lava/acid
  47%, enemies 53% (types 0x09 and 0x07 most). Positive control: screenshots at the flagged moments show Samus in the
  orange lava floor under the pillars of Brinstar's corridor (7,25).
- Reading: random pressing keeps dropping off the pillars into lava floors; a human hops pillar to pillar and never
  touches it. Health at arrival is lost mostly to lava, not to fights. A healthy lineage is one whose tries never fell
  in: the explorer has to prefer and extend exactly those (what best-per-place does; running now).

## Varia path, staged (Dec 18 14:30 MST; toy_varia*.py, lineage_path.py, kit_yield.py)

Varia is in Brinstar (2,15), up the column-13 shaft, then row 3 east past a wall near (3,16).
- Bombs: PF1 830M, CN1 779M.
- Shaft climb (stage 3), bare explorer from bomb holders at the foot (7,13), 10K tries: past (6,13) in 1 of 3 at real
  energy (43), 0 of 3 at 99 — health doesn't help the climb. The one lineage that ever climbed (no bombs, 190 energy)
  took 112M -> 184M frames for the shaft, one cell per 20-35M, and reached (3,16) at 414M with 20 energy.
- The wall (stage 4), from the run's saves at (3,16), 10K tries: given bombs, past it to (3,17)-(3,19) in 2 of 3;
  without bombs 0 of 3 (all stop at (3,16)). A bomb wall, as the graph says. Varia itself not reached yet (20K running).
- Attention in PF1 after bombs: 75% of tries from bomb holders (pair freshness on); bombless tries found something 15%
  v 14% (minor finds included) — attention to bomb holders wasn't PF1's main problem. (Forks split ~50/50.)
- Best-per-place E (9026b04, unit s101/s102): 3 / 0 new rooms, nothing gained, no Norfair. Thinkpad seeds running.

## Cleanup merged; tools/capped regression fixed (Dec 18 14:49 MST)

- cleanup-choice merged to main: six dead options deleted; the find scorecard moved to finds.py; groups.py is the one
  home for "which saves belong together" keys; try counts change in two places only; tests/test_share_rules.py makes
  every Choice option pass a grouping check. Full suite 225 passed, refA unchanged.
- My 9b00872 change to tools/capped (to report the time cap) stopped it exec-ing into its job, so stopping the wrapper
  left the job running (the kill -9 test caught it). Fixed: the wrapper passes TERM/INT/HUP on and ends by the same
  signal. Today's stops of wrapped jobs may have left jobs behind; a sweep of all three machines found none now.
- Note: the real explorer already counts (place, item set) firsts as new (History.first_sighting), but its item sets
  include the ~80 pickup-history list bits, so PF1's saves split into 33 Brinstar / 7 Lair "item sets" and "new item
  set here" fires on route differences. The bare explorer keys on the items byte only. Testing next.

## Best-per-place E, all 4 seeds (Dec 18 14:52 MST; 9026b04: best judged-supplies save per exact place x item set, group totals as plain)

New rooms 3 / 0 / 0 / 2, nothing gained, no Norfair (unit s101-102, thinkpad s99-100). Null: within this archive,
sending a spot's tries to its healthiest save doesn't unstick the explorer. (Caveat: its "item set" is the same
pickup-history-diluted one; items-first still untested.)

## Bare explorer without items in its places (Dec 18 15:07 MST; toy_whole5.py NO_ITEMS, random starts, 100K tries)

Norfair with bombs 0 of 4 (v 4 of 4 with the items byte in the place); no bomb holder ever at the corridor end.
Confounded: one save per place across kits, so many corridor places start bombless. Clean follow-up running: items byte
plus the pickup-history list (0x6887-0x68FC) in the key — the real explorer's kind of item set (13,020 start places v
4,731). If it stops crossing, order-sensitive history in the item set is the culprit (Josh: comparing an array, not a set).

## Cross race: history in the item key slows crossing ~3x (Dec 18 15:39 MST; cross_race.py, bare explorer from pf1stall's saves in Brinstar rows 5-11 cols 12-30, stop at the first bomb holder in Norfair, 60K budget, 10 seeds per arm, 20 at once on the unit, 15 min)

| item key | crossed | tries to cross (crossers) | places at the end |
|---|---|---|---|
| items byte | 6/10 | 4,876-25,883, middle ~14K | ~2,900 |
| items byte + pickup-history list (the full explorer's kind) | 5/10 | 27,986-58,301, middle ~47K | ~7,600 |
History in the key triples the places and makes crossing ~3x slower, not impossible. With ~10-20K corridor tries per
100M-frame fork, the full explorer rarely gets there. Running: the key with the one-time-things count ($6886) instead,
and with the history's entries as a set.

## Item key: count and set arms, and the power-on test (Dec 18 16:06 MST)

Cross race, 10 seeds each (same design as above): items byte + one-time-things count ($6886): 6/10 crossed, middle
~38K tries, ~6,500 places; items byte + history entries as a SET: 5/10 with tries identical to the raw-bytes arm (the
saves here differ in which things they did, not their order). Only the bare gear byte is fast (~14K). So "new" should
mean new gear; door/pickup bookkeeping — as bytes, set or count — splits places and slows crossing ~3x.
A fork from pf1stall with a different item-set rule is impossible (replay.Diverged: the stored keep decisions change),
so the real test is power-on. Started (code dc71df0 = main + DIAGNOSTIC switch DIAG_NOT_ITEMS on branch
diag-gear-items, never merged): unit GA1 (seed 41, current item sets) and GB1 (seed 42, history bytes 4231-4252 dropped
from item sets); thinkpad GB2 (seed 43, dropped). No pair freshness, value options. Declared: nodes at 0.5/1.0B frames;
frames to bombs; first bomb holder in Norfair; Varia. Prior: CN1 (current) 10 nodes at 1.31B.

## Shaft diagnosis and the gear judge (Dec 18 16:41 MST)

- Varia's column-13 shaft: a stack of small floating platforms ~5 tiles apart with crawling enemies (screenshot
  reports/shaft/). Probes from bomb holders there: 94% of damage from enemies (types 0x00, 0x06), 3% lava; tries mostly
  fall back to rows 8-11. Climb race (bare explorer, shaft foot -> row 3, 64 px v 16 px blocks, 4 seeds each, thinkpad)
  running.
- Gear judge built (branch gear-judge 6cf103f, --gear-items, off by default, not merged): at each relearn, each item
  entry held by 15+ live saves is cleared in copies of 30 holders' saves; 4 same-seed probe tries each; if tries from
  2+ saves end differently, it's gear, else it's left out of item sets (still hoarded). Reuses supplies.Verdicts and its
  pool. ~12 CPU-s per bit. On 30 real Metroid saves: bombs changed play in 5, long beam 4, morph 8, tank counter 3; each
  of 40 history bits 0. Full suite 232 passed, refA unchanged.
- Thinkpad GB2 (hand gear-only) replaced by GC1 (seed 44, --gear-items, 6cf103f) so tonight compares GA1 (current) v
  GB1 (hand gear-only) v GC1 (judged gear-only).

## Overnight comparison, declared before results (Dec 18 16:58 MST)

Gear-only runs (GB1 hand, GC1 judged, plus any added seeds) pooled v current runs (GA1, CN1). Primary score: furthest
progress-graph milestone reached, compared at equal frame counts (0.5B, 1.0B), unreached = censored. Clear win: every
gear-only run ahead of every current run at 1.0B (3 v 2: chance 1 in 10). Otherwise "suggestive"; follow up with
forks from a gear-only archive. Mechanism checks: item sets and places per chunk (gear-only should be far fewer);
bomb holders' corridor tries and energy after bombs. Hourly log: scripts/overnight_check.sh.
- Added (laptop from 19:00 per Josh, 4 workers each, 6cf103f): GA2 (current, seed 45) and GC2 (--gear-items, seed 46).
  Pools: current = GA1, GA2, CN1; gear-only = GB1, GC1, GC2. Clean separation at 1.0B by chance: 1 in 20.
  Early mechanism check (chunk 2): GA1 79 item sets, 135K live saves; GB1 44 item sets, 79K live saves.

## Shaft climb race (Dec 18 17:03 MST; climb_race.py, bare explorer from bomb holders at the column-13 shaft foot, stop at row 3, 60K tries, thinkpad)

| block size | reached the top | tries | places at the end |
|---|---|---|---|
| 64 px | 0 of 4 | >60K | ~1,200 |
| 16 px | 3 of 4 | 43,874 / 52,079 / 53,126 | ~11,000 |
At 64 px a block spans more than one platform, so landing on the next platform isn't new and the climb never registers
as progress; at 16 px each platform is a new place and the climb chains (slowly). Place grain matters per terrain:
coarse for wide corridors, fine for vertical platforming. The full explorer keeps 16 px places.

## Gear judge merged (off by default); GC1 relaunched (Dec 18 18:02 MST)

- GC1's crash (shared_places "a snapshot's supplies follow one hoard list") came from a general bug the gear judge
  exposed: pruning a record already beaten and retired put a stale-width visit into pruned history; any change to the
  hoard list's entries used to rebuild history and hide it. Fix 6ed118d (pruning a retired save remembers nothing) +
  replay-test width check (7 --gear-items seeds failed before). Smoke run passed a chunk boundary.
- gear-judge merged to main (d57e356): --gear-items off by default; full suite 233 passed, refA unchanged.
- GC1 relaunched on the thinkpad at 6ed118d (~18:05); laptop GA2/GC2 start at 19:00 on 6ed118d.
- Hourly check ~18:00: GA1 8 nodes (bombs 909M, 116 item sets), GB1 9 nodes (bombs 1,119M, 55 item sets).

## Audit (Dec 18 18:51 MST; evening) and changes to the overnight comparison before results

Audit points and actions:
1. GB1 "gear-only" checked: its hoard list's history entries are 4231-4252 (all dropped by DIAG_NOT_ITEMS) and the
   count byte 4230 is a whole-byte spendable, not an item entry — GB1 is gear-only so far (a list byte past 4252 could
   still appear later). GC1's judge: long beam (4216&4) gear, history bits not gear.
2. PRIMARY SCORE CHANGED (before any post-bombs result): frames from the run's first bomb holder to its first bomb
   holder in Norfair, unreached = censored at run end, compared by rank. Nodes at 0.5B/1.0B are secondary. Hand
   (GB1) and judged (GC1, GC2) gear arms reported separately; CN1 is secondary context only (older code, known result,
   died and resumed). Without CN1: 2 current v 3 gear (full separation by chance 1 in 10).
3. Laptop runs (4 workers): measure frames/s at ~20:00; if they can't pass bombs by morning they count only at 0.5B,
   or the laptop switches to the audit's faster test (full explorer from a fresh bombs-room save, gear v current, 5+
   seeds, scored by the corridor crossing).
4. Cross race caveats: "~3x" compares crossers only (direction solid, size uncertain); the items arm also got healthier
   starts; neither overnight arm uses exactly the winning key. Owed: rerun with random starts and with GB1's/GC's keys.
5. Gear judge: verdicts live only in the running process — after a restart, a marked entry with <15 holders loses its
   mark. Owed: rebuild dropped entries from the stored hoard list on resume.
6. Guards: hourly check now built from one list of all runs (GA1, GB1, GC1, GA2, GC2) with log age; owed: launch
   scripts in git, smoke-before-launch gate, scorer in git, record-share print, capped oom_kill read, stale branches.
Hourly at ~19:00: GA1 13 nodes, GB1 14 (both past PF1's 11), GC1 6 (restarted 18:05).

## Overnight changes (Dec 18 19:33 MST)

- Laptop cut to half at Josh's ask: GC2 then GA2 stopped (GA2 at 4 workers made ~6M frames a chunk; no chance of bombs by
  morning). Both resumable from their facts.
- GB1's hoard list gained 4255&255 at its 19:00 resume: a pickup-history byte past the dropped range 4231-4252 (the leak the
  audit predicted). From then on GB1 is "gear + one history byte", not pure gear-only. Scored with that label.
- Power-on races can't be short: the thinkpad does ~110M frames per 15-min chunk, bombs come at 0.8-1.1B, so GC1 itself
  (restarted 18:05) is the thinkpad's race to the first Norfair bomb holder, around 22:00-24:00.
- Laptop half (8 at once): cross race arms the audit asked for, seeds 1-10 like the earlier arms: gear (GC1's judged
  bytes $6877/$6878/$687A), gear4255 (GB1's key since 19:00), items-random (items key with start saves not chosen by
  health). scripts/cross2.sh -> reports/cross2/results.txt. Earlier: items 6/10 (~14K tries), history 5/10 (~47K).

## Score for the overnight comparison, final (Dec 18 19:36 MST; Josh: "overall progress", one powerup is myopic)

Primary: overall progress — progress-graph nodes (progress.py, 48) reached at equal frames, read at every 0.5B both
runs have played, compared run by run (GA1 v GB1 on the unit; GC1 against GA1/GB1's curves at the same frames).
No single milestone is the score. Bombs->Norfair and bombs->Varia frames are reported as context only.
Next laptop test after cross2: a progress race (bare explorer from the stuck archive, fixed tries, score = new pickups
and areas reached), item keys compared, instead of a race to one target.

## Evening results (Dec 18 22:30 MST)

- Cross race, GC1's judged gear key (bare explorer, corridor region, 60K budget, seeds 1-10): 6/10 crossed (8,656;
  10,565; 16,131; 17,322; 27,465; 43,498), 4 >60K. Same as the items-byte arm (6/10, middle ~14K) and better than
  history (5/10, ~47K). The judge picks a key as good as the hand one. gear4255 (GB1's leaked history byte) is identical
  try for try so far: that byte doesn't vary in this archive.
- Bisection (branch bare-ward 84a1c4a, pushed; reports/bisect/PLAN.md): full explorer with defaults started fresh from
  the corridor region's saves (--start-saves, 54K live saves, ~6,300 places): 0/2 crossed in 12M frames. The bare
  explorer usually crosses from the same saves in ~6M. Whole-archive size is not the cause; the explorer's rules are.
  Running: all-on (positive control), then half A (places+keep) and half B (choice+tries).
- Overnight at ~22:30: GA1 15 nodes, GB1 15, GC1 14 (GC1 caught up after a late start on a slower machine).
- GB1 hit its 20G cap (peak 17.6 GB at the boundary). Facts moved from /dev/shm into ~/pw1disk (out of the memory
  scope, ~4 GB headroom) and relaunched (chain4.sh); GA1 follows when it stops. GB1's chunk 21 line said bosses 1 and
  missile capacity 90, but progress.py shows no Kraid kill (kraid still "available") — likely a misread measure; to look at.

## Bisection: first crossing by the full explorer (Dec 18 23:31 MST)

From the corridor region's saves (--start-saves, 12M-frame budget): ctrl (defaults) 0/2; all-on 0/1; placeskeep
(--place-grain 4 --item-places --gear-items --no-records --one-per-place) s1 no, s2 CROSSED at 2.8M frames (4,268 places).
Caveat: the bare explorer itself crosses only ~50% within 12M, so per-seed results are coin-flip noisy; cross/no-cross
alone needs ~6 seeds per arm to separate 0% from 50%. queue6: placeskeep s3-4, then split A1 (place size + item places)
v A2 (gear key + no records + one per place), seeds 1-2, ctrl s3. all-on s2-4 dropped for now: a crossing already shows
the setup can detect one. Overnight ~23:30: GA1 18 nodes, GB1 15, GC1 14.

## Bisection split 1: the culprit is in how saves are kept (Dec 19 00:13 MST)

From the corridor region's saves, 12M-frame budget, crossed = a bomb holder reaches Norfair (laptop + unit seeds):
- ctrl (defaults): 0/3.  all-on: 0/1.
- placeskeep (coarse places + item places + gear key + no records + one per place): 2/4 (2.8M, 9.4M).
- A1 (coarse 64 px places + item places only): 0/2.
- A2 (gear key + no records + one per place, 16 px places kept): 3/3 (6.4M, 8.5M, 8.9M) — better than bare's ~50%.
Coarse places don't help (and may hurt: placeskeep < A2). Running on the unit: split 2, one-per-place alone v gear key +
no records, 4 seeds each (~15 min per run there).

## Audit (Dec 19 00:52 MST) and bisection result (splits 2-3)

Results (laptop + unit pooled, 12M-frame budget from the corridor region): without --one-per-place 0/10 (ctrl 0/4, A1
0/2, gearnorec 0/4); with it 11/23 (Fisher p~0.007; both machines agree). Within one-per-place: +no-records 7/8
(A2 4/4 — laptop s1 crossed at 7.47M, correcting "3/3" above — and oneperrec 3/4), with records 2/8 (oneper 1/4,
onepergear 1/4; p~0.04). Gear key adds nothing visible; coarse places hurt (placeskeep 2/6).
Audit points and actions:
1. "Live saves predict crossing" is circular (under one-per-place live = places) and compares at unequal frames. Not
   separate evidence. Owed: offline share of tries from corridor bomb holders in the first 2M frames per arm; a placebo
   arm (one random/newest save per place + no records, 6 seeds) to separate "few saves" from "healthiest save"
   (best-per-place E was null). Score future crossing tests as frames-to-cross with censoring (log-rank), 6+ seeds.
2. Crossing one wall doesn't show better full runs. Records won the first Kraid kill and the Ridley kills; the Pareto
   keep holds missile/energy trade-offs. Before a long run: bench walls kraid-full, kraid-arrival, ridley-kill,
   shaft-climb, oneperrec v defaults, 4+ seeds, 1e7 frames; no wall clearly worse.
3. DECLARED for the power-on test: OR (GA1 flags + --one-per-place --no-records) v OC (same commit, machine, workers,
   defaults), started together, >= 2 v 2. Primary: progress nodes at each 0.5B both have played. Secondary: frames from
   first bomb holder to first Norfair bomb holder. Harm guards: Kraid's lowest HP, Kraid kill frames. Adopt only if OR
   >= OC at 0.5B and 1.0B in both pairs with no guard worse. GA1 is context only.
4. The new switches aren't in Policy (a resume could drop them); fix agent told. Guards owed: shared preflight
   script (ROM, cache, commit), kill-by-PID-file helper, a power line in experiment plans.
5. Unmerged >1 day: supply-probe, ammo-novelty, push, swarm, records-per-try, value-data, weight-arms, closeness,
   item-sets(-v2), item-default. bare-ward merges as default-off switches once its suite passes.

## Code review (Dec 19 01:17 MST; main 21ffc73..0c53379, bare-ward 84a1c4a + e78cc24)

Confirmed by reading the code, sent to the resume-fix agent (bare-ward):
1. archive.offer with --one-per-place: `beaten = here` aliases the place's index list and retire() removes from it during
   the loop, so with 2+ saves at a place only every other one is retired. Bisection arms started from imported saves
   (many per place) so their one-per-place arms kept some beaten saves; the comparison (switch on v off) still stands,
   but the arm wasn't exactly "one per place".
2. same_policy (main since d57e356): an option missing from a stored policy compares as None v its off value, so runs
   pinned before an option existed can't continue (fails loudly; no skew).
3. --item-places: place_width leaves out the item tuple (resume likely asserts); places not re-keyed on relists; it
   makes --gear-items call every entry gear.
Owed (not yet fixed): gear verdicts reset on resume (stored only in memory); --start-saves imports only states under
the source run's own id (forks/arms miss parent saves) and imported saves have no route; tools/capped: forwarded INT is
ignored by the background job (bash ignores SIGINT for & jobs) and oom_kill of a worker isn't reported; acquisitions
now include the parent run's in every chunk; --place-tries silently drops --pair-fresh; --plain-tries repeat chance
0.90 (low end), not the middle; keep.healthier sums raw spendables (junk like clocks can outweigh energy); old:
records.superseded leaves unreplaced beaten records counting against records_kept.
The prune fix 6ed118d and the cleanup merge check out.

## Harm check: one-per-place + no-records hurts both boss fights (Dec 19 01:25 MST; reports/bench-oneperrec/)

Unit, 84a1c4a, 4 seeds per arm per wall, 1e7 frames. D = standard flags, R = D + --one-per-place --no-records.
ridley-kill D 4/4 (0.5-2.0M) v R 0/4. kraid-full lowest Kraid HP D 39/31/27/43 v R 71/67/74/76. kraid-arrival D
74/65/68/62 v R 76/71/75/68. shaft-climb uninformative (Samus dies at the start; bench needs fixing). Verdict: fails
"no wall clearly worse"; the declared OR v OC full-run test is not run. Trade-off: travel walls want few saves, fights
want records. Next (Josh to choose): records kept only for measures still moving (boss-damage-like), one per place
elsewhere; or one per place with records kept. Note the bench used 84a1c4a, before the one-per-place aliasing fix.

## Kraid from GA1's saves: no kill either way; more start saves did worse (Dec 19 01:46 MST; reports/strong-kraid/)

Premise check: GA1's saves next to Kraid are not stronger than the bench's (best 299 energy, 5-17 missiles, bombs +
morph only; its 3-tank saves are in Ridley's area). 2,225 start saves (Kraid's room + 3 cells east, energy >= 200,
missiles >= 5), 4 seeds, 1e7 frames: D 0/4, Kraid lowest HP 62/69/75/76; R (one per place + no records) 0/4, 81/78/79/77.
"Exploration alone beats Kraid with more power" untested (no stronger saves exist yet). Side result: D from 2,225
starts (median 72) did far worse than from the bench's single save (median 35) — more saves, thinner tries, again.

## Lightweight groundwork merged; effort-based records built (Dec 19 02:31 MST)

- Checkpoints for live runs (light-checkpoints 730c8c9, on main): one zstd-compressed fold per run, replaced whole,
  written at a chunk's end when (replay seconds since the last checkpoint) x (this run's resume odds per chunk) > the
  last write's seconds; none for facts in /dev/shm; deleted when the run ends. Smoke: resume 0.14 s v 1.38 s, checkpoint
  10% of facts. Each chunk now prints a resources line (live saves, saves made, peak memory, facts GB per billion
  frames, last resume s, checkpoint MB). Full suite 252 passed, refA unchanged.
- --effort-records (hypo-keep 69bd0d8, Josh's idea): a new record value is kept only if the tries since its measure's
  last kept value exceed the median tries of its earlier kept gains; first two values always kept. Replaces
  --coarse-records' doubling steps, which got too coarse at the end of a fight (seed 1: Kraid 68 v D 39, no Ridley
  kill). Added to the hypothesis batch as a fourth arm. Caveat: imported --start-saves have 0 tries, so most imported
  record saves drop at import.

## Keep-rule hypothesis batch: none keeps the corridor gain without hurting a fight (Dec 19 02:55 MST; reports/hypo-batch/)

4 walls, seeds 1-4 (coarse 1-2), D = unchanged. Corridor crosses: D 0/4, coarse 0/2, earned 0/4, few 2/4, effort 0/4.
Ridley kills: D 4/4, coarse 0/2, earned 4/4, few 1/4, effort 2/4. Kraid-full median lowest HP: D 35, coarse 64,
earned 46.5, few 55.5, effort 48.5. Kraid-arrival: D 66.5, coarse 73.5, earned 66, few 76, effort 71.5. Corridor live
saves: D ~90K, few 13-18K, the rest 86-98K. Verdicts: coarse reject; earned neutral (no wall clearly worse, no gain);
few reject (only arm that crosses, loses Ridley); effort reject (Ridley 2/4; caveat: imported saves have 0 tries).
Takeaway: the corridor only moves when saves per place are cut, and the rules that cut them throw away fight saves.
Next: value-based keep with uncertainty-gated pruning (arms A/B/C, being built) — a single learned worth per save
that can weigh boss HP against health. Limit: 4 seeds only catch big effects.

## Value-keep too cautious: why (probe, Dec 19 03:19 MST; reports/vk2/)

Value-keep batch stage 1 (ecaa1d4): corridor 0/3 crossed, live 84-89K (retired 5.5-6.8K); Ridley about as D; Kraid
mixed. Stopped after stage 1. Probe (corridor 3M frames, ~170K new-save/old-save pairs per seed):
- H1 holds (main): the bar is single-try noise. Median gap 0.40-0.48 v median bar 3.9-4.3; 44-45% of pairs have a
  positive gap under the bar.
- H4 holds: 32-33% of pairs have the new save worth less, and nothing ever retires the old pile (12-13K saves at
  places no new save reached).
- H2 partial: 18-19% of pairs have no track record; few misses per group (~430 groups / 4.9K tries) keep bars wide.
- H3 doesn't hold: gap ~0 in only 4%.
What-if: bar = 2 SE of the group's signed residual would retire 14.8K (current 2.5-2.9K). Fix being built: that bar +
a sweep after each fit (each place's best retires the clear losers). Caveat: still ~48K live at 3M, not 10-15K.
Kraid: half the pairs had no value before the first fit; gaps tiny (0.0009 v bar 0.1) — fights should barely change.

## Value-keep with a standard-error bar + re-judging: Kraid safe, corridor still stuck (Dec 19 03:45 MST; reports/vk2/)

value-keep-se 82dcb97 (bar = 2 SE of a room group's signed value misses; a place's best retires clearly lower saves;
every shared place re-judged after each fit). Corridor 0/4, live 36-42K (retired 56-72K per run; old rule 4-7K; R gets
10-15K). Kraid-full median lowest HP 35.5 v D 35 (no harm). Ridley 0/4 — but D rerun on the same code and machine got
1/4, against 4/4 at 84a1c4a earlier: possible regression or a noisy bench; being checked (84a1c4a v main, 8 seeds each).
Why ~40K live: ~430 room groups and ~22K tries in 12M frames keep group bars wide; fits only every 5,000 tries. Next
idea from the builder: per-pair gap uncertainty from a small bootstrap ensemble. In parallel: a live-save cap sweep
(1K-40K) on the thinkpad and laptop to find the best count directly (Josh: push the count down; find the optimum).

## Ridley bench is noise at 4 seeds; GA1 at 23 nodes (Dec 19 04:07 MST)

ridley-kill, unchanged explorer, unit, fresh facts copies, exact bench command, seeds 1-8: 84a1c4a 3/8, main a0a85b9 3/8;
the same commit and seed flip between runs (async workers). True pass rate ~40-60%; tonight's "D 4/4" was luck. Re-read:
few 1/4 and effort 2/4 are within noise (their Ridley-based rejections don't hold); R 0/4 is weak evidence (p~0.13 at
0.4). Kraid-full stays the usable fight guard: R worse on all seeds (72 v 35); few mixed (23/49/65/62 v 31-43).
Rule from now on: Ridley needs 8+ seeds or isn't used as a guard.
GA1 (power-on, dc71df0, unit): 23 of 48 nodes at ~5.2B frames — Ridley's Lair, its energy tank, 2 missile packs, and the
energy tank in the room behind Ridley (5,160M); 5 tanks, 372 rooms. Explorer log says bosses 1 but progress.py has no
Ridley kill — to check by looking at the save.

## GA1 killed Ridley (checked by looking; Dec 19 ~04:15 MST)
GA1's chunk-34 furthest save: ridley_dead True (bench success test), missile capacity 85 = 10 + the +75 kill reward,
Ridley's Lair (4, 27,30), 4 tanks, 16 energy, 0 missiles; screenshot reports/ga1_furthest.png. progress.py doesn't
count it (its ridley node needs memory 26748 nonzero or a recorded +75 capacity jump; the facts at dc71df0 don't carry
it) — fix the scorer to read the kill flags from stored states. GB1's earlier "bosses 1 / capacity 90" fits a +75 boss
reward too (15 + 75) — likely a real kill I dismissed as a misread; check GB1's saves.

## Save-count cap sweep: count alone doesn't cross the corridor (Dec 19 04:44 MST; reports/cap-sweep/, branch cap-sweep 40977a5)

--keep-saves now caps live saves during a run (prune back to the cap at 1/16 over; order "productive": never moving
records' frontiers, then other records, then map saves with the fewest new saves per try, oldest first on ties).
Corridor 0/28 across caps 1K, 2.5K, 5K, 10K, 20K, 40K and none (4 seeds each). Kraid-full: no clear harm or gain
(caps >= 5K never bind there). Ridley 2 seeds: noise, unused. Peak memory 0.85 GB at 1-2.5K v 1.45 GB uncapped.
So the one-per-place + no-records gain (7/8) comes from WHICH saves stay (healthiest per place, no records), not how
many. Running: --keep-by value and --keep-by health (least healthy at its place first) at 2.5K/10K/40K, corridor +
kraid-full, seeds 1-4. Fits the earliest clue: the corridor is lava, energy the bottleneck.

## Which saves: health order crosses 2/12; count alone 0/28 (Dec 19 05:47 MST; reports/cap-sweep/, cap-sweep 9b746c0)

Corridor crossings, 4 seeds each, cap x order: productive 0/28 (1K-uncapped); value 0/12 (2.5K, 10K, 40K); health
(least healthy at a crowded place first) 2/12 (2.5K: 10.9M; 10K: 6.7M; both seed 4 on the unit). Weak (p~0.1) but the
only crossings. Kraid-full: no order or cap clearly worse or better (medians 39.5-52; caps >= 10K rarely bind there).
Next: decompose one-per-place + no-records on both walls (which switch crosses, which hurts Kraid) and test health
order + no-records, 6 seeds each, with Kraid-full as the fight guard (Ridley is noise).

## Decomposing one-per-place + no-records: corridor needs both; no-records hurts Kraid (Dec 19 06:39 MST; reports/cap-sweep/b2/)

6 seeds, code 9b746c0. Corridor crossed: oneperrec 4/6 (5.2-11.6M), oneper 1/6, norec 0/6, health-cap+norec 1/6.
Kraid-full lowest HP median: D 36 (15-52), oneper 38.5, norec 50.5, oneperrec 64.5, healthnorec 66. No-records arms
reach ~700 Kraid places v ~1.9K with records. So records are clutter in the corridor and the fight's progress at
Kraid. Next: --records moving (records only for measures still moving one way) + one-per-place; pass = corridor >= 3/6
and Kraid median not > 15 HP worse than 36.

## Audit (Dec 19 06:54 MST; morning) — acting on

1. The 2v2 wasn't fair: control OC1 ran main 9e87457, the test arm needs cap-sweep (which also changes --keep-saves
   from between-chunk trim to an in-run cap). OC1 stopped; both arms will start from one merge commit with the in-run
   cap behind its own default-off switch. DECLARED for the 2v2: same seeds offset, workers and caps per machine (in
   MARK); memory deaths are resumes, compare frames actually played; pass = total node lead summed over pairs or a
   strict win in at least one pair with no pair behind; Kraid lowest HP and kill frames scored from saves.
2. Maybe chasing one wall: full runs GA1/GB1/GC1 crossed the corridor with default rules; the bench starts from 54K
   imported saves, which one-per-place clears at once. Running: bomb -> Norfair-bomb-holder frames in GA1/GB1/GC1/PF1
   (offline), and the corridor bench from a small start (1 and ~100 saves), D v oneperrec, 6 seeds.
3. "Count alone doesn't cross" is confounded (the productive order prunes records last). Kraid noise is large (D
   15-52; 6v6 medians only catch ~25 HP harm): rerun D on the same commit, 8+ seeds, score HP over frames.
4. progress.py can't see boss kills — being fixed (read kill flags from stored saves) and moved into git.
5. MOVING = 2 is a typed constant (and flags noisy counters as moving). Guards owed: thread env in run.py, worktree
   prune in run.py, waitpid helper, launch-time flag parse with the pinned commit, hand-backs with N/N jobs done.
6. Branches: merge cap-sweep (switch default off); log and delete rejected hypo-keep/effort, value-keep v1, value-keep-se
   (ACK), stale list unchanged.

## Moving-records fails; 2v2 power-on test launched (Dec 19 06:58 MST)

--moving-records + one-per-place (cap-sweep 24437da), 6 seeds: corridor 1/6, Kraid median 47 (D 36): fails the
declared corridor bar. Its "moving" test (more than MOVING = 2 times the average measure's record values, a typed
constant) lets 228 of 5,262 measures through, spread over many rooms; 500-700 record saves stay in the corridor.
2v2 started 06:57, all on cap-sweep 24437da (in-run --keep-saves 250000 cap, same for both arms):
thinkpad OR1/OC1 seed 71, laptop OR2/OC2 seed 72, 4 workers and 8G each; OR = --one-per-place (simplest candidate:
corridor bench 1/6 v 0, Kraid median 38.5 v 36, fewer saves), OC = unchanged. Score as declared in the morning audit
entry. Pair 3 on the unit when it frees up. GA1 is over (memory; Ridley killed).

## The corridor is a real full-run wall; pair 3 launched (Dec 19 07:12 MST)

Frames from first bomb holder to first Norfair bomb holder: GA1 960M, GB1 1,840M, GC1 676M, PF1 never (425M after
bombs). Small-start corridor bench (12M, 6 seeds): from the single healthiest save D 0/6 v oneperrec 1/6; from 100
random bomb holders D 2/6 v oneperrec 6/6 (median ~5.4M). The oneperrec edge isn't an artifact of the 54K import.
Scorer fix (progress-boss-kills): boss nodes read the wrong index, so kills never counted; GA1 now 24/48 with Ridley
at 5,086M. Pair 3 on the unit, 24437da, seed 73, 8 workers, 16G: OR3 = --one-per-place --no-records (strong corridor
candidate; its Kraid cost comes after the corridor in a real run), OC3 = unchanged.

## Pair 3 at ~0.8B: one-per-place + no-records far ahead (Dec 19 08:54 MST)

Unit, cap-sweep 24437da, seed 73, 8 workers each, fixed scorer (metroid.progress). OR3 (--one-per-place --no-records)
at 810M: 14 of 48 nodes, 268 rooms, ~16K live saves — bombs 533M, Kraid's Lair 546M, lower Norfair 644M, Ridley's Lair
662M. OC3 (unchanged) at 875M: 5 of 48, 120 rooms, ~100K live saves — no bombs yet. For scale, GA1 (best so far)
reached lower Norfair at 2,880M and Ridley's Lair at 4,345M: OR3 got there ~4-6x sooner. One pair only; the declared
score is read at each 0.5B both have played (0.5B: OR3 ahead on nodes). Kraid harm from no-records still to watch.

## OR3 kills Ridley at 1.29B; thinkpad arm switched (Dec 19 09:51 MST)

OR3 (one-per-place + no-records) at ~1.3B: Ice Beam 1,223M, High Jump 1,284M, Ridley killed 1,285M, tank behind Ridley
1,334M; OC3 (same seed, unchanged): Long Beam 1,379M, 5 nodes. Thinkpad: OR1 (one-per-place alone) no edge over OC1
at ~0.6B (113 v 119 rooms) — stopped, facts kept; OR4 = one-per-place + no-records, same seed 71, now paired with OC1
at equal frames (replication of pair 3). Laptop OR2 (one-per-place alone) 85 v OC2 19 rooms at ~0.13B, slow machine.

## Audit (Dec 19 12:52 MST; midday) — acting on

1. The 2v2 is three hypotheses now; scored separately. H1 one-per-place alone: no edge (OR1 113 v 119 rooms at 0.6B,
   stopped; OR2 98 v 95, stopped). H2 one-per-place + no-records: pair 3 (declared 07:12) clean; OR4 v OC1 and OR5 v OC2
   (laptop, seed 72, 12:51) are replications declared before their own data. OC3's cap raise to 24G was not declared
   (favors the control). Declarations now in pairs/DECLARED (laptop), one line per change, before the change.
2. Gate for default: OR4 (and OR5) beat their controls on nodes at 0.5B and 1.0B; OR3 not worse than defaults at Kraid
   in a real run (checking lowest Kraid HP v GA1/GB1 at matched frames + screenshots); one real resume of a no-records
   run matches its archive hash (checking on a copy). Kill-Kraid can't be the gate: no default run has killed him.
3. Fight-records: benched on fresh seeds (7-12) with D at 8+ seeds; the bench harm hasn't been seen in a real run yet.
4. Report reworded: "about 4x" is one run each; the corridor segment (OR3 111M v 676M-1,840M) is the fair number; OR3
   has sat in Kraid's Lair since 546M without a kill. Merging cap-sweep to main (switches off) now.

## Why OR3 misses the remaining upgrades (Dec 19 13:09 MST; reports/or3-missing/, 31 screenshots)

At 2,986M: Varia — no save ever entered its cell; 156 live saves at the shaft top below it with bombs + High Jump, 0.19%
of tries (hidden bomb wall, no signal). Lower Norfair tank / missiles / Wave Beam — rooms never entered or 4-6 cells
away, 0% of tries (hidden walls). Kraid — 144 live saves in his room, 125 with 0 missiles, 127 under 10 energy; lowest
Kraid HP 92/96; tries normal (0.21%, 0.82% with neighbours): the kept saves are crippled. Ice Beam — first taken at
1,223M, its save retired after 7 tries: one-per-place compares item COUNT then supplies, so Ice lost to a High Jump save
with more health (same count); Ice came back at 2,660M. Screw Attack — 126 live Ice saves one cell away got 116 tries
(the one real thin-attention case). Fix in progress: retire only when the new save holds every item the old one holds
(item superset); incomparable item sets don't compete. Open: missiles v energy in the supply comparison (Kraid);
hidden walls (no signal before a breakthrough).

## Default gate: Kraid not worse in a real run; real resume matches (Dec 19 13:15 MST; reports/or3-kraid/)

Kraid's lowest HP from stored saves (96 = full): OR3 (room at 1.10B) 95/95/94/92 at 1.5/2.0/2.5/3.0B; GA1 (room at
2.03B) 95/95 at 2.5/3.0B, then 84 (5B), 45 (6B), 41 at 6.44B; GB1 (room at 1.26B) 96/96/94 at 1.5/2.0/3.0B, 66 at
3.75B. Up to 3.0B all three barely scratch him; defaults only hurt him after 3.7B. Caveat: retired saves lose states,
so lows may be undercounted. Resume: OR3's 12:57 restart resumed 7,232,661 saves with archive deeba17dd5a56f2f, the
hash it printed at the chunk-19 boundary (resuming needs ~8 GB). Rescore 13:50: OR3 35/48 at 2.99B; OC3 12/48 at 2.19B
(stopped); OR4 217 rooms at ~0.55B v OC1 123 rooms at ~1.1B.

## Code review (Dec 19 13:28 MST; main 0c53379..0a3fc3b, cap-sweep 24437da, default-change WIP)

Sent to the merge agent (fix before the default lands): (1) the --keep-by health cap ranking ignores item sets
(would prune an Ice save for a healthier High Jump save once a cap binds); (2) productive-order ties now keep the newest
(old main kept the oldest); (3) replay accepts every prune at a trim moment once one passes the over-cap check. Also:
OR3 is pinned to the pre-superset rule and must keep resuming at 24437da — OR3 results are old-rule results; don't pool
them with new-rule runs. Possible: the checkpoint's first measuring replay doubles peak memory for big imported runs;
gear verdicts on imported runs re-judge immediately; --moving-records keeps pruned records in the extremes slots.
Still unfixed from earlier: --start-saves imports only the source run's own states; --place-tries drops --pair-fresh;
--plain-tries repeat chance at the low end; keep.health sums raw spendables (junk counters can outweigh energy — the
missiles v energy question for Kraid); parent acquisitions counted every chunk; records.superseded slots.

## Tile-change signal: clean, but random play never breaks the hidden walls (Dec 19 13:43 MST; reports/tile-change/)

emulator.nametable(state) already reads the PPU nametables (mirroring not exposed; guessed). Rule: a tile on screen
before and after a step changed, Samus in the same room, game in play. 2000 random 600-frame tries per group from OR3's
bomb-holding saves: 14 events per 1K steps, every one a breakable block crumbling or growing back (no enemies, doors,
scrolling, pickups). Once per (room, tile) per run: 15,568 events -> 232 keys (Brinstar), 4,114 -> 110 (Varia wall),
12,796 -> 322 (lower Norfair); 87-92% of keys flip back (regrowth). Positive control: the Brinstar (14,6) floor broke
before the drop in 38 tries. But no try reached Varia (2,15) or any cell OR3 never entered: the signal can't flag a wall
random play never breaks. Hidden walls need tries steered to unusual actions at stuck frontiers; this signal would be
the payoff, not the cause. Also: cap-sweep merged to main (17614cb/81c0336; 2 capped-self-test failures that passed on
rerun outside capped — to recheck); the default change (one-per-place + no-records + item-superset) is in its suite.

## Where OR3's memory goes (Dec 19 13:50 MST; /home/josh/metroid-work/or3-mem)

Main process grows ~1 KB per save MADE, not per live save: replays to chunk 4/9/14 = 1.44M/3.11M/4.97M saves made
(29K/47K/56K live) -> 1.54/3.16/4.94 GB; ~7.2 GB at 7.23M. Per-save columns kept forever for retired saves: styles
(button odds) 0.9G, positions 0.8G, route tree 0.8G, state keys 0.7G, 11 number columns 0.9G, parents+paths 0.5G,
took_over 0.4G, other 0.4G; live-only parts < 0.05G; history.seen 0.06G. Writing the replay file adds ~2G briefly.
Workers and the value's data not measured (the rest of the 16G kill). Proposed fix: a retired save's data is only read
during its own chunk, so drop it at each chunk end (and at chunk changes in replay); clear took_over; shrink the route
tree (Routes.subtree); keep the row counter; facts unchanged; guard that fails on a read of a dropped row. Expected
~7G -> ~0.2G; replay file 405MB -> a few MB. Disk: facts 3.6G, saves table 2.0G; compressed per-chunk columns would
take chunks 0-18's saves rows 2.3G -> 0.28G (half is retired saves' styles nobody reads); labels (0.27G, viewer only)
and two indexes (0.27G) could go.

## New default on main; fight-records and weights results (Dec 19 14:29 MST)

DEFAULT (main f5e9302+): one save per line of item sets at a place (a save retires only saves whose items it holds all
of, or that hold all of its own, and only if healthier; incomparable item sets both stay) and no record saves; switches
and record spotting deleted; old runs replay by their pinned rule, resuming them on new code is refused. refA -> 652
171e2dd6c47a11bf. Full suite 266 passed, 1 failed: test_capped stop-signal [HUP] — flaky under load (5/5 alone, also
failed on main before this change); to fix.
--fight-records (branch fight-records 84cf9a9; records only for a measure with more record values than every other byte
in its room and its own byte elsewhere, and > 1): corridor 5/6 from 100 holders (oneperrec 6/6), 3/6 standard
(oneperrec 4/6) — fails the declared bar by one run each, different commits/seeds; Kraid median 47.5 v same-commit D 54
(D killed Kraid twice, F never). Within noise either way. Not adopted.
Weights (unit, 24437da + oneperrec, seeds 13-18), short walls: corridor from 100 holders full 4/6 (median 4.6M),
value-off 2/6, plain tries 6/6 (median 2.3M); Kraid median full 65, value-off 62 (one unverified kill), plain 72.
Value: weak evidence it helps the corridor. Styles (--plain-tries changes several things): look like dead weight or a
drag on travel. Power-on 0.3B runs pending.

## Place size under the new default: 8 px best on the corridor (Dec 19 16:22 MST; reports/place-size/, branch place-size 504c3ab)

--place-grain now takes fractions (0.5 = 8 px). One per place + no records, seeds 7-12. Corridor crossed (12M): 8 px
6/6 (median 4.1M), 16 px 4/6 (8.9M), 32 px 3/6 (10.5M); live saves 23.8K / 11.4K / 3.1K; peak memory 1.42 / 0.62 /
0.41 GB. Kraid lowest HP medians 64.5 / 68 / 65.5 (noise larger than gaps; no grain worse). Smaller places help travel at
every step (fits the old 64 px loss); cost ~2x saves and memory at 8 px. Weak evidence (6/6 v 4/6); power-on runs would
decide; deferred behind the value-rank Kraid bench.

## Memory scales with live saves, not saves made (Dec 19 evening; branch live-saves-memory; /home/josh/metroid-work/livemem)

At each chunk end (a replay: where the facts' chunk changes, and at its end) the archive forgets retired saves' per-save
data (Archive.forget_retired): every per-save column (column.Column) keeps only live saves' entries, attention.took_over is
cleared, the route tree shrinks to live saves' routes (Routes.subtree). Indices stay valid; a read of a forgotten save
raises column.Forgotten. The facts are unchanged; replayed == live holds with the forgetting (and a new check that between
chunks every per-save column holds only live saves); refA unchanged (652 171e2dd6c47a11bf). Only `active` and
`states.alive` (1 byte each) stay per save made.
The archive fingerprint (go_explore.fingerprint, logged at resumes and between chunks) now hashes live saves only
(rows, places): every logged fingerprint changes; old and new logs can't be compared.
OR3 facts copy folded on the unit (main process RSS after the fold; replay file size if written then):
before -> after: chunk 3 (0.53B frames, 1.07M saves made, 16K live) 1.10 -> 0.36 GB, 60 -> 5 MB;
chunk 9 (1.37B, 3.1M, 47K live) 2.82 -> 0.65 GB, 179 -> 18 MB; chunk 14 (2.14B, 5.0M, 56K live) 4.54 -> 0.87 GB,
287 -> 29 MB; all of it (3.9B, 9.4M, 70K live) ~9 GB before (extrapolated at ~1 KB per save made: 7 GB at 7.2M; too big to fold under the 6G cap) -> 1.07 GB, OR3's own checkpoint 603 MB -> 16 MB. Fold time about the same (105/324/528 s -> 129/362/606 s on a busy unit; OR5 4 -> 4 s).
Also forgotten at a chunk's end: looks no live save shows (1.02M looks, ~120 MB at chunk 14; renumbered, so novelty
counts are unchanged). Left per save made: `active`, `states.alive` (1 byte each) and the value's slot_of (4 bytes).
What's left at chunk 14 (0.30 GB reachable of 0.87 GB RSS): history.seen 48 MB, worker log 22 MB, the rest < 10 MB each.
Workers: ~125 MB RSS (~80 MB PSS) each, flat over 11 chunks of a small power-on run (laptop, 2 workers, 30K saves made,
main peak 0.33 GB); rebuilt each chunk, sharing the /dev/shm snapshot: they don't grow with saves made.
Learned value: NOT measured in a fold (a replay loads the model only). Its slots hold every memory byte (~3.4 KB) of each
save its remembered tries (MEMORY 50K + PAST 20K) name: OR3's last chunk held 359K slots x 3,449 bytes = ~1.2 GB (more
with the doubling capacity), vs 80K live saves; in the small run "saves held" = saves made so far. Bounded by the tries
remembered, not saves made, but the biggest part of the main process now. Not changed here (it changes what fits learn
from); --value-narrow reads only hoarded bytes, so storing only the bytes a fit reads would cut it ~30x.

## Audit (Dec 19 ~18:00 MST; evening) — acting on

1. Plain-tries power-on (s13: 9 rooms, 873 live by 0.3B) is not evidence about styles: --plain-tries also fixes repeat
   chance 0.90 and drops long tries. Possible general trap: the Morph Ball was picked up at 164K but never became an
   item byte (needs holders in 2 rooms; holders lose to healthier non-holders until it is one). ACTING: checking the
   tally; guard line (acquired bytes not yet items, with why) if real.
2. Value on/off isn't answered; 2 power-on seeds can't answer it. Weights valueoff s18 Kraid "kill" unverified. Better
   test suggested: ~20 frontier snapshots from OR3/OR4, short forks value on v off (each its own control). ACTING: the
   missing s13 scores now; the snapshot test next.
3. Place-size memory can't be measured on 12M benches. Fine sweep s13-15: 16 px 2/3, 8 px 2/3, 4 px 3/3, 2 px 0/3
   (190K+ places: search, not memory, fails). 8 px edge is weak (pooled 8/9 v 6/9, mixed commits). ACTING: offline
   full-run memory estimate per grain from OR3/OR4 positions.
4. No full run used the current default. ACTED: OR4 stopped (pair settled), NR16 v NR8 on main 102bd0e, seed 74,
   thinkpad (5G caps, 2 workers each).
5. Split --plain-tries so it removes only styles/turbo (keep repeat spread and long tries). Not yet.
Smaller: per-bench script copies carry bugs (score_mid.sh, place-size run.sh undercount) — move to tools/; each PLAN
lists every setting an arm changes; Kraid HP is a guard only (gameable by crippled saves); thinning cuts ~35-40% at
8 px so it can't make 4 px as light as 8 px — stop after one seed batch unless clearly ahead.

## Start item trap (Dec 19 ~19:00 MST; reports/weights/item_trap.py, PLAN Log)

A byte becomes an item only once saves hold it in 2+ rooms; the keep rule compares only listed bytes, so Morph Ball
holders (4216) tie with non-holders and get retired at their places; the ball never reaches 2 rooms. Pickup -> listed,
no-records runs: OR4 1.4M, OR3 13.7M, valueoff s14 20M, full s14 71M, valueoff s13 161M, full s13 417M, plain s13
never (318M); record-keeping runs 2-5M. Main has it too: NR16 stuck at 9 rooms past 13M, NR8 listed at 2.0M.
Consequence: every power-on comparison since the no-records default (weights s13/s14, the 2v2 pairs, NR16 v NR8)
partly measures when the trap let go. Weights power-on lane stopped (plain s14). NR16/NR8 to be relaunched on the fix.
Memory per grain at full-run scale (positions of every save made; 11.2 KB/live save + 0.57 GB base): OR3 16/8/4/2 px
85K/296K/932K/2.59M places -> 1.5/3.9/11.0/29.6 GB main process (+ ~1.2 GB value, ~0.1 GB/worker).
Fix (Dec 19 ~22:40, reports/item-trap/PLAN.md): item bytes need saves in 1 room, not 2; the pickup freeze is their
evidence (min_rooms=2 stays for supplies, which no freeze vouches for). Race on 0e69081 (--freeze-items vs off), NR16's
flags, 3 workers, power-on seeds 101-110 paired, 30M frames: left the 9 start rooms by 30M main 8/10, fix 10/10;
median frames to leave main 5.8M, fix 2.4M, fix sooner in all 10 pairs (log-rank p < 0.0001). Cost: saves per place
1.00 both arms, peak 1.45 v 1.3 GB (fix holds ~2.4x the places by 30M). The one-room junk raised with the ball lists
at first and leaves by a later relearn. Built in, the guard removed.

## Finer places and interior thinning: 8 px is the sweet spot (Dec 19 ~21:45 MST; reports/place-size/PLAN.md, main 14ce77e)

Corridor (100 bomb holders, 12M frames), seeds 13-18, one lane x 4 workers on the thinkpad; grain arms on 9eba401, thin
arms on 44551c1 (same code with the option off). Crossed / median frames / live saves / peak main-process GB:
16 px 3/6, 10.4M, 11.2K, 0.55; 8 px 5/6, 7.7M, 30.5K, 0.83; 4 px 4/6, 9.7M, 93K, 1.56; 2 px 0/6, never, 207K, 2.77.
Below 8 px places triple per halving and crossings fall: 2 px has too much to search in 12M frames (memory isn't what
stops it; it stays under 3 GB). With seeds 7-12 (504c3ab): 8 px 11/12 v 16 px 7/12.
--thin-interior (new, default off): after each try, retire a save whose 4 grid neighbours (on any screen) each hold a
live save holding every item it holds that it isn't ahead of in the keep order (path aside); the place stays visited.
Bug found and fixed on the way (44551c1): a thinned save came back at once by a shorter path to the same holdings (65K+
thinned for 17K fewer live saves); now it's remembered as if reached for free, so only a save holding more returns.
Results: 8 px + thin 6/6, median 5.9M, 23.1K live of 28.5K places (-20% live), peak 0.81 GB; 4 px + thin 1/6 (plain
4 px 4/6), -15% live, peak 2.65 GB (higher: more saves made in the chunk). The cut stays small because supplies vary:
a neighbour with a little less energy doesn't cover a save, and a save with a little more comes back.
Kraid guard (10M, s13-15, lowest HP): 16 px 68-72, 8 px 58/67, 8 px + thin 60-66, 4 px 51-63: no arm worse. 8 px s14's
"kill" at 1.02M (HP 94 -> 0 in one try) is unverified, likely a misread.
Verdict (declared rule): 8 px and 8 px + thin keep the corridor win at the lowest memory (0.81-0.83 GB on the bench,
a tie). 4 px and 2 px cost more and win less. Six seeds only show big effects. A one-chunk bench can't show thinning's
memory gain (retired saves' data is dropped at chunk ends); at full-run scale its ~20% fewer live saves would apply to
the 8 px estimate above (3.9 GB main process -> ~3.2 GB, extrapolated, not measured).

## Audit (Dec 20 ~00:50 MST; night) — acting on

1. Value snapshot test (Part 2) handicaps the off arm: imported saves have no tries, so the plain chooser picks ~evenly
   while the on arm keeps OR4's history via its prior; place age follows OR4's order. Also off logged 276/15
   acquisitions v on 0-1. ACTING: told the dissect helper (fair off arm, on-v-shuffled, look at acquisitions).
2. NS16/NS8/NS8T is one seed per arm: a memory/disk measurement, not a verdict. 8 px arms would hit --keep-saves 250000
   and the 5G cap first. ACTED: NS8/NS8T stopped, relaunched as NT8/NT8T (7G, --keep-saves 10M); NS16 continues.
3. Second wall in existing data: 3/10 runs per arm of the item-trap race stall at 15-18 rooms; 4 of 6 list 4230 bit by
   bit and lack 4215/4218/4233/4234. ACTING: autopsy (offline) first.
4. Grain verdict from a 10-seed early race (item-trap setup: 30M, 3 workers) instead of one long seed. ACTING (unit).
5. Value slots store every changed byte (~1.2 GB at OR3's end); store only what a fit reads. ACTING.
6. OR5/OC2 are trap-era and OC2 died at the 900-min capped limit (22:01). ACTED: OR5 stopped. Value-rank lane stopped
   (power-on arms on trap-era code).
7. Challenge (Josh's call): value v a fixed "prefer young places" weight; if they tie, the fit and ~1.2 GB don't pay yet.
Guards owed: lane scripts refuse code missing required fixes (merge-base check); a Kraid kill counts only if HP stays 0
and a screenshot is saved; watchdog reports capped/OOM deaths; one lane runner + scorer in tools/ (asked 3 times).
Thinning stays default-off unless NT8T shows a real full-scale memory gain.

## 2026-12-20: the value's memory, --value-slim (default off)

The value kept every byte that ever differed (3,482 in OR3) per remembered save: 3.5 KB a slot, 1.25 GB at 359K slots,
2.0 GB at the 572K slots OR3's c62 held at its end. Under --value-narrow a fit reads only the hoard list's bytes
(value.read gives xgboost only those; a slim value that stores nothing else fits split for split the same:
tests/test_value_inputs.py). --value-slim (needs --value-narrow) keeps per slot only the bytes some fit may read: every
byte the hoard list named since the value was loaded, as float16 so a byte can be missing.
- On OR3's facts (a copy, run 1 at 88,132 live saves, resumed as a chunk starts): 32 bytes stored, 64 B a slot v 3,482;
  0.31 GB -> 0.006 GB for the live saves, 2.0 GB -> 0.04 GB at 572K slots. Worst case, every list OR3 ever named (154
  bytes): 0.18 GB. The loaded model's values of every live save: identical.
- Not the same behaviour, so off by default: the hoard list churns (282 lists in OR3, bytes leave and come back) and a
  byte named mid-chunk has no history in older slots; they give it as missing (or the first save's value if it never
  differed), where the full store had the real values. A run under it is needed before it can be the default.
- Rerun: `python ~/metroid-work/value-slim/measure_value.py <facts copy>` (unit, from the repo, PYTHONPATH=.).

## Guards built (Dec 20 ~01:40 MST; branch guards-dec20) — the four the audits kept asking for

1. **tools/lanes + metroid.score**: one lane runner and one scorer. A bench folder holds bench.json (code, flags,
   frames, memory, minutes, score_at) and jobs.txt (`<id> <seed> [flags]`); each job is run.py under tools/supervise
   and tools/capped to a frame budget read from the facts (facts.frames_so_far), then one results line: played,
   escape frames, progress nodes / rooms / live saves at each budget, proved milestones, peak memory (incl. the
   chunks run.py moved to metrics/). Ported: reports/item-trap-lanes (10 seeds, 30M, at 9edb1e7; not launched);
   smoke reports/item-trap-lanes-smoke ran end to end on the laptop (200K frames, resumed once). Scorer matches the old
   score_poweron.py + escape.py on OR2 at 100M (nodes 5, rooms 78, escape 4,648,792, live 23,858). Not covered yet:
   wall jobs (go_explore forks from start saves); the old copies stay for the running benches.
2. **Stale-code refusal**: lanes.REQUIRED_FIXES (2dcacd1 item trap, b443b82 memory); a job whose code lacks one is
   refused with a results line (checked: item-trap's 7531657 -> REFUSED, lacks 2dcacd1). Add each behaviour fix there
   at merge time; a test checks HEAD holds every entry.
3. **Kraid kills need proof**: GameProfile.milestones (Metroid: the game's own death flags). A try proves one when it
   turns true and stays true to the try's end (the span is the rest of the try, no typed number); one that turns
   false again is logged as a BLIP, not counted. Proved ones save the first frame's state and a PNG in
   <chunk>/milestones (run.py keeps them). Not "HP stays 0": after a real kill Kraid's slot is gone (kraid_hp None).
   Data: weights valueoff s18's try read "kraid dead" [0, 1] and HP [0, 96] (96 -> 0 in one try); unknown whether
   the flag held. Probe: 500 random 600-step tries from m11-rich-full showed no flag or HP-0 reading at all.
   Not changed: --stop-when walls still pass on one kept save's flag.
4. **Silent deaths**: tools/capped appends its cap line (time cap, memory kill or machine OOM, with LONG's name) to
   REPORT_TO; tools/supervise appends its give-up lines there too. tools/lanes points it at results.txt;
   scripts/launch_power_on.sh at the pair's MARK.txt.

## Code review (Dec 20 ~01:15 MST; main 0a3fc3b..8915136)

Each claim checked cheaply before any fix (branch review-fixes-dec20).
1. WorkerLog.updates grows with every save made: confirmed, but bounded by relearns. It was rebuilt only in
   Archive.rehoard; forget_retired left it. OR3 relearned its hoard list 281 times, so the log held at most one stretch of
   saves: median 21.6K, max 1.26M saves made between relearns (OR3.sqlite, read-only). OC3's checkpoint (3.74M saves made,
   253K live): 792K entries, 483K compacted, 0.07 GB freed. OR3's 1.2 GB checkpoint couldn't be loaded under 6G (OOM), so
   its log wasn't measured directly: at OC3's ~230 B an entry, ~0.3 GB at OR3's worst stretch, not 0.5-1 GB; a run whose
   list settles would grow it with no bound. Workers start each chunk from position 0 (a new Explorers shares the whole
   log). Fix: forget_retired rebuilds it as rehoard did (Archive.restart_worker_log: live saves' visits + pruned history),
   and Explorers.send shares a new snapshot whenever the log is a new list, so a rebuild can't leave workers reading a
   stale position. Not outcome-neutral in every case: a retired save's visit no longer filters a worker's finds (as after
   any relearn already); refA (one chunk) unchanged. Test: the live-saves-only check between chunks covers the log.
2. False Diverged for --start-saves runs: confirmed. A tiny test (20 saves in one room, --log-thin, chunk 0) raised
   "row 18 was retired in chunk 0 after its saves began". Imported saves are journaled at chunk 0's first frame, so
   "the chunk's saves began" was true before its between-chunk prunes. Fix: the replay checks prunes once the chunk's
   tries begin, i.e. after the frame count its first event came at (Fold.chunk_began). --value-few has the same stamp;
   not separately tested (the made-up game has no value model in chunk 0).
3. healthiest used keep.RULE, not the archive's pinned rule: confirmed (trim passed only the hoard list). Now
   trim passes archive.keep_rule; a test checks a run pinned to one save a place ranks all its saves as rivals.
4. Column errors: confirmed. After a forget, c[20], c[-20] and every slice raised Forgotten ("the whole column read"),
   c.at([-1]) raised Forgotten. Now an index outside the column is IndexError, negative indices count from the end in
   at() too, and a slice or index array reads/writes only what it names (Forgotten only for a forgotten entry; a failed
   write changes nothing). The int read stays inlined (same speed). tests/test_column.py.
5. Python loop over every save made: confirmed, ~5 s per 2M saves on the laptop (~50 s at OR3's 20.8M, twice per resumed
   chunk). go_explore.explore_chunk and replay.Fold.finished now use np.flatnonzero(active).
6. why_not_listed v item_bytes: refuted. why_not_listed explains why hoard.learn leaves a byte out, and learn (and
   acquired) still use the game's 2-room test; a 1-room freeze byte gets item_bytes [4216], learn no, why_not_listed
   gained False, rooms 1, which is what learn does. Switching it to 1 room would make it disagree with learn. Not changed.

## Why OR3 can't kill Kraid: the keep rule erases fight progress (Dec 20 ~03:00 MST; reports/or3-kraid-wall/)

Looked at OR3 (run 1, 24437da, one per place + no records) at ~9.0B, read-only; probes and forks on the laptop from
its own Kraid-room saves, same code.
- Supplies: through chunk 60 every save ever made in Kraid's room (15,133) had 0 full tanks and <= 65 missiles. No
  save anywhere held >= 2 full tanks and >= 100 missiles before c56 (7.9B, Ridley's area); that lineage swept Norfair
  c58, Brinstar c59, Kraid's Lair c60 (71 cells in one chunk) and his room c61 (8.69B). Now 206 of 227 live room saves
  hold 3 full tanks (byte 263 = 0x30, so "EN 00" on screen; the value reads 263 and sees them), 140-142/165 missiles,
  Ice + Varia. Screenshots in shots/.
- Attention is fine: his room got 0.21% of all tries, ~0.5% since c61 (1.3-4.2K tries a chunk, ~2x its share of live
  saves).
- Tries: OR3's own log (c62-c63) has lowest 76/80, starts back at 96 in 116 of 130 tries in c63. From save 162, 7% of
  single tries hurt him (best 24 HP) and all of those end with fewer missiles or less energy. Longer tries alone fail:
  10x 0/300 (lowest 43), 40x 0/60 (lowest 56), burning 98 of 142 missiles.
- Mid-fight saves are made and then retired: replaying 787 retired c61-c63 room saves from their nearest stored
  ancestor (replay checked on 14 live controls, all exact) finds 6 with Kraid at 78-86, all at 141 missiles / 300.
  Each was retired when a Kraid-at-88-96 save reached its place: three by saves with identical supplies (the
  shorter-path tie-break), one by a save with 1 more missile. Kraid's lost HP counts for nothing, so a fight's progress
  never outlives the next arrival.
- Positive control (diagnostic only, Kraid's HP byte hand-picked, never a run input): OR3-style random tries chained
  through one healthiest save per Kraid HP value kill him 5/5 from 4 OR3 saves in 156-563 tries (statue byte + still
  playing 60 steps later + screenshots). The same chain with one healthiest save per 16 px spot (OR3's rule in
  miniature): 0/3, lowest 53-72. From weak saves (0-24 energy) even with progress kept: 0/3, they die.
- Real explorer, OR3's code, 208 strong room saves, 3M frames, 3 workers: K (OR3's flags minus --no-records) killed
  2/3 (0.21M, 1.13M frames; s3 lowest 63); R (OR3's flags) 0/2 (lowest 48, 68). Kills checked by screenshot.
Diagnosis: before 8.7B arrivals were too weak; since then the only blocker is the keep rule (no records, one
healthiest save per place) throwing fight progress away. Not choice, not try length, not the value's energy-units
blind spot. Also: OR3's --stop-when kraid-fight ends the run at Kraid's death.
Next (not built): a general way for one-way progress on a byte within a room to count in the keep order, no Kraid
bytes, no typed constants; read fight-records (84cf9a9) and moving-records (ACK) first. Separating test: K v R plus the
candidate rule from these 208 saves, 6+ seeds each, time to kill censored at 3M.

## Record machinery deleted (Dec 20 ~03:00 MST; Josh OK)

Since 95726f5 (Dec 19) no code made ("record", ...) places, so for any new run these did nothing: records.py
(Records: superseded, moving, finds, rarity), --moving-records (retire_still_records), --rarity-scorecard, the record
frontier in kept_within, the is_record terms in the productive and health trim ranks, value_trim and log_thin, the
measure-momentum choice weight (GAME.measure_momentum, records_kept), groups.choice_group (now just the place), the
"record" find kind and value health line, the replay's still-record branch, and the final metric "live record saves",
always [0, 0]. All deleted: 31 files, +244 / -639 lines (net -395), 13 record-only tests gone, the rest rebuilt on map
places (test_share_rules now checks a rule that gives each save a whole group's share; the --value-off tests moved to
test_value_off.py).

Effects checked before deleting (design guardrail 4): every removed term was constant for a run with no record
places (the dropped rank element was always True; momentum and moving counts multiplied by 1; record find counts were 0),
so choice, trim and the value's targets are unchanged; refA 652 saves 171e2dd6c47a11bf, unchanged; full suite 281 passed.

What still reads record-era facts, kept: places.room_of maps an old ("record", room, ...) place to its room, because
checks.door_effort grades old snapshots' facts (test_door_effort uses one); the viewer reads old places by SQL only.
imported (--start-saves) places each save anew from its state, so a new run can still start from an old run's saves.

Refusals: a resume of a pre-Dec-19 run that kept record saves stops at check_policy, and a fork of one stops in the
replay (replay._check_replayable: the run's policy may have kept them and its saves hold a record place), both with
replay.records_gone ("resume or fork it with its pinned commit, or start a new run from its saves"). A run pinned
with --moving-records or --rarity-scorecard on is refused naming the option. Runs pinned without records (OR3 and
later) resume and fork as before.

This doesn't touch the finding above ("Why OR3 can't kill Kraid"), which shows OR3's code with records on (K) killed
Kraid 2/3 v 0/2 without: what made record saves (RecordSpotter) was already deleted in 95726f5, and nothing here
changes behaviour. A general rule for one-way progress in the keep order would be new code; the record-era version
to read is 95726f5^ (spotter) and ec7f575^ (Records, --moving-records).

## 2026-12-20 (~04:00 MST): the 15-18 room stalls are the first shaft; 10-seed place-grain race

Reports: /home/josh/metroid-work/reports/item-trap/PLAN.md (Log, Dec 20) and reports/place-size/PLAN.md (Ten-seed
early race). Facts: unit ~/itemtrap/facts, ~/grain/facts.

- **Stall autopsy (item-trap race, offline): no second trap.** All 6 stalled runs sit in the first Brinstar shaft
  (column 11), below the door at row 7; 4 were still there at 52-57M, fix s103/s108 got through at 44/31M. The byte
  pattern is a symptom: 4230 (pickup-log pointer) goes 0 -> 2 at the Morph Ball, which clears no bit, so it lists as
  bits until a second pickup; 4215/4218/4233/4234 never changed in those runs (tally up = down = 0) and listed at the
  pickup frame when fix s103 finally got them. The keep rule never retired the frontier (the highest save ever made
  was live at every 5M step). The top saves are dead ends: 0-0.06% of random tries from them reach the next map row
  (row below: 30-68%; other runs at the same rows: 22-56%; fix s103's own tops before it got through: 0.0%). They are
  mid-jump under a platform at 1-11 energy, draw ~7-10% of tries, and found ~0 new places for 20-40M frames; a run gets
  through when a fresh lineage climbs past them. This is the Dec 3-4 first-shaft wall, slower in some seeds.
- **Place grain race (main 15078f4, NS16 flags, 3 workers, power-on, 30M, seeds 201-210, 5G cap):** rooms at 30M,
  median g16 18, g8 66, g8 + thin 49.5; g8 ahead in 8 of 10 pairs, one-sided Wilcoxon p = 0.004. Past the first shaft
  by 30M: 16 px 2/10, 8 px 8/10, 8 px + thin 8/10 (everyone left the start rooms by 3.4M). Live saves at 30M: 2.1K /
  26.5K / 15.9K. Memory, measured on all 16 px runs but only 4 of 10 8 px runs (the peak line is written at chunk end
  and 8 px passes 30M mid-chunk: a measurement flaw): 16 px median 1.15 GB, 8 px 1.5-2.6 (median 2.25, ~2x; ~1.5x
  between stuck runs), one 8 px run killed once at the 5G cap. Verdict by the declared rule: 8 px is ahead on rooms but
  over the 1.5x memory line, so the default stays 16 px pending Josh's call; thinning not adopted (-32% live saves,
  rooms -5 median). Caveat: 16 px got past the shaft in 2/10 here v 7/10 for the item-trap fix arm (same code, seeds
  101-110), so 16 px may have drawn hard seeds. First run at the 3G cap failed for 8 px (killed before a chunk ended);
  the whole race was rerun at 5G, all arms.

## Fight progress in the keep order: --fight-progress line kills Kraid 4/6 v 0/6 (Dec 20 ~04:20 MST; reports/fight-progress/)

Fix for the OR3 Kraid wall ("Why OR3 can't kill Kraid"): a room's one-way byte counts in the keep order. Branch fight-progress, merged
default off (--fight-progress line|first). No game bytes, no typed constants.
- Which byte (all from the run's own data): each try notes, per step while it stays in its start screen, which bytes
  moved 2+ times only one way and which moved both ways (explorers.Runs). Per room, the leader is the byte with the most
  one-way tries that no try ever saw go the other way or both ways (hoard.room_leader), not hoarded, not a clock. It is
  listed only once judged still: idle for the longest try (after as long again, so shots in flight land) from every
  live save in the room, it never moves (go_explore.judge_progress). Listed as a hoard entry `byte@<room` / `byte@>room`
  (rides the hoardings facts, so replay reproduces it); a save holds how far it went in that room, 0 elsewhere.
- Two simpler byte tests failed first (diagnostics only, Kraid's HP read for grading): counting a kept save's parent
  -> it ranked his HP slots 88th-217th by one-way count (timers reset per load, event-flag groups, counters); ranking
  one-way bytes by range picked nametable/sprite buffers. Offline per-step probe (scripts/per_step.py): only the missiles
  and his HP slot pass "one way in tries, never both, still while idle".
- line: a save is kept out only by a rival at least as far on progress and not less healthy; it retires only rivals no
  further. first: health = (items, progress, supplies).
- Kraid bench (208 OR3 strong room saves, 3 workers, 3M frames, seeds 1-6; kill = milestone proof + screenshot):
  line 4/6 (1.03M, 1.96M, 2.73M, 2.97M; others lowest 19, 65), R (main default) 0/6 (lowest 12-72), first 1/6
  (0.40M), references on old code: K records on 4/6 (unproved stop-when kills), FR fight-records 1/6.
  Cost: line keeps 1.2-3.0K live saves v R 0.8-1.1K (junk progress bytes in other screens split lines), peak 0.47-0.50
  GB v 0.40-0.42 (1.2x). first fails: progress ranked above supplies favours crippled saves.
Guards (corridor from 100 holders, power-on 30M x 10) running; results to follow in reports/fight-progress/PLAN.md.

## Does the learned value earn its place? (Dec 20 ~05:00 MST; reports/value-dissect/, PLAN.md has the dated log)

Part 1, offline (OR4's 4.8M tries replayed through main's Fold; a real value.Value refit on them with the run's
settings, 912 fits; each point scored on the next 100K tries). AUC for "the try found a new place", at 20/40/60/80/95%
of the run: value 0.43/0.60/0.41/0.61/0.50; placebo (another try's outcome) 0.43/0.50/0.46/0.48/0.30; youngest place
0.42/0.57/0.42/0.48/0.49; chooser without the value 0.60/0.74/0.62/0.59/0.79; simple-fit (7 counts incl. place age,
items, keep.health, same trees, one step) 0.65/0.81/0.54/0.62/0.84; fewest tries of this save 0.70/0.84/0.68/0.68/0.87;
positive control 0.96-0.99. Same order on Spearman with finds and with what the try's kept saves led to.
**The value does not beat the simple-rules baseline on held-out tries; it is near a coin flip.** It reads context
first (group tries, place age, spot), then items (4216), 4252, energy (263); no input moves its held-out ranking by more
than 0.04 rho. A depth-2 rule on place age + spendables copies it (rank agreement 0.43-0.84) and is just as weak. It
moves 35-65% of the choice probability, and its top 10% overlaps keep.health's or the chooser's by 0-23%. The best
single predictor, a save's own tries, is one the value is not given (choice.context leaves it out on purpose).
Caveat: tries were chosen with the value on, which can make a scorer look worse on its own picks.

Part 2, snapshot forks (unit, main 14ce77e; 20 blocks of OR4's and OR2's final archives by area, imported with
--start-saves; value on v --value-off v --value-shuffled, same seed per set). Cold (5M frames, 2 seeds): on beats off
on new places in 20/20 blocks (x1.55) and beats shuffled 20/20 (x1.84). The night audit pointed out the off chooser
starts with no tries history there (imported saves have none) and place age carries the source run's discovery order
that only the value reads. Amended before scoring (PLAN): warm lane, 10M frames, score only frames 5M-10M, seed 3.
**Warm verdict: on v off x1.20 median, 11 up / 9 down, p 0.35; new rooms x0.85, p 0.90. No measurable advantage once
the plain chooser has its own history.** The whole-fork win (x1.46, 20/20) comes almost all from the first half.
Acquired bytes (mostly not items): value arms fewer (whole warm forks 129 v off 819 v shuffled 616; cold 1,422 v 1,823);
item-byte acquisitions too few to judge (warm 6 v 2 v 2, cold 0 v 2 v 0).
Reading: the value learns true but shallow things (young places and places that paid recently are worth trying),
which helps a fresh archive and adds nothing a tries count doesn't already give a running one. Next idea worth a
check, not done: give the value the save's own tries as an input (it is the strongest held-out signal), or drop the
value's scale and keep a place-age term in the chooser; either needs Josh's call.

## Fight progress guards: the merged rule is slow in many-room areas; cheap judging loses Kraid (Dec 20 ~06:40 MST; reports/fight-progress/)

Verdict on --fight-progress line (main f215434, default off): NOT default on. It kills Kraid (4/6 v 0/6) but fails the
lightweight bar outside his room. Use it for Kraid-stage runs and forks.
- Cost: judging each room's leader from every live save there (idle for the longest try, twice) is 5-6x slower in
  wall time on the lava corridor (2.25M frames in ~35 min v R ~13K fps) and 2-5x in power-on runs once rooms grow
  (17K fps then 6.5K at ~6M frames v R ~33K). Bench peak memory ~1.2x, live saves ~2.6x on Kraid's bench. Corridor
  crossings for line could not be scored (each 12M run ~3 h); R crossed 4/6 (2.8-9.7M).
- Cheaper judging fails Kraid: from each try's start save only, 1/4 (200d0a0) and 1/5 (b67f4d1): the start save is
  often already retired (no judge, leader stuck) or a timer passes from one save, so his HP slot isn't listed in the
  screens Samus fights from (5-7); only screen 8 lists it. Two other cost fixes on branch fight-progress (not merged):
  ONE progress holdings slot for all rooms (the corridor listed 167 rooms in 2.3M frames, one slot each) and relisting
  progress without a full relearn (029c4b4 did 364 full relearns in 2.3M corridor frames, every one a list change).
- Power-on 30M (unit, merged code, seeds 301-303): line escaped 2.0/4.8/1.1M, rooms 19/34/18; R (same seeds)
  4.4/2.6/2.8M, rooms 17/64/19. Seeds 304-310 still running (~/fp-poweron2 on the unit).
- Next: a cheap, reliable "moves by itself" test. One option: each save's idle-moving bytes found once, in one idle
  run, at the first judge in its room (all candidates at once), forgotten with the save.

## 2026-12-20 (~06:50 MST): learned value v a fixed "prefer young places" rule: no big difference at 10 pairs

Report: /home/josh/metroid-work/reports/value-v-young/PLAN.md (rule declared before scoring; score.txt). Facts: unit
~/vy/facts. Code 3335d9b: --prefer-young (merged default off, main fe8923e): choice weight x the choice group's place
age as a rank among live saves (1 youngest, linear to ~1/n oldest; no typed scale; the same age the value reads).
Power-on, NS16's flags, 3 workers, 40M frames, seeds 301-310, all 30 runs on the unit. Arms: on (value), off
(--value-off), young (--value-off --prefer-young).

| arm | median rooms at 40M | median nodes | past the first shaft | median live saves | median peak GB | tries from the newest 10% of places |
|---|---|---|---|---|---|---|
| on | 57.5 | 2.5 | 9/10 | 6.8K | 0.9 | 0.20 |
| off | 38.5 | 2.0 | 5/10 | 4.8K | 0.75 | 0.14 |
| young | 56.0 | 3.0 | 7/10 | 6.5K | 0.7 | 0.22 |

- Primary (on v young rooms, paired): on ahead 6/10, Wilcoxon one-sided p 0.24 (young ahead p 0.78). Verdict by the
  declared rule: no big difference at 10 pairs; the value is not shown to beat a fixed age rank at 40M.
- Side reads: on v off rooms p 0.125, past the shaft 9/10 v 5/10 (Fisher 0.07); young v off p 0.22, 7/10 v 5/10.
  Everyone left the start rooms by 7M. Runs are bimodal: stuck at the first shaft (16-19 rooms) or 42-86 rooms.
- Valid: start cells usual in all 30; the young switch moved tries (newest-10% share above off's in 9/10 seeds); every on
  run fit 14-28 times, no blind fits, onward share 32-52%. The value's top input stays place age (context 7).
- Cost: the value adds ~0.15-0.2 GB peak at 40M. Not measured: later walls (Kraid, items), where its byte inputs
  could matter; ~1.2 GB slots at OR3 scale (value-slim now on main targets that).
- Reading: both the value and the age rank push tries to young places and both look better than plain off at the first
  shaft; 10 seeds can't tell them apart. Budget cut from 60M to 40M before any score (unit lanes were late).

## Audit (Dec 20 ~06:50 MST; morning) — acting on

1. F2's handover script had unquoted SQL ('F2/c00', '0f23755'): chunk 0 would hand over to a broken state.json.
   ACTING: launch helper fixes it by hand after chunk 0. Guard owed: launch runs through one tested launcher (dry run).
2. F1 memory: stop line 13.4 GB; main grows ~0.09 GB/chunk; c4-c6 peaks spiked ~4.3 GB above main (cause unknown).
   Plan: STOPPED -> supervise restarts once; STUCK -> resume at 20G cap. Owed: memory line says what a peak is made of.
3. F1 (8 px) v OR3 (16 px) at equal frames: 227 v 221 rooms at ~0.67B, both 2 items, with 6.6x the live saves and ~2x
   slower. 8 px's early first-shaft edge may not pay at full scale. ACTING: compare again at 1B and 2B.
4. Offline AUC can't settle the value: the plain chooser out-predicts it held out, yet value-off ran worst (5/10 past the
   shaft). Value v young-places: tie (6/10, p 0.24). Challenger for Josh: --prefer-young default, drop the value,
   unless it wins at a later wall (Kraid bench / more warm forks).
5. Grain, young and item-trap races all measured one wall (first Brinstar shaft). Sharper: 30+ forks per arm from
   pre-shaft saves, frames-to-cross as a survival curve.
6. F2 may not spend enough on Kraid inside its window (0.26% of imported saves; fight-progress 2-5x slower). Check fps
   and Kraid-room try share at chunk 1. Junk progress bytes (1024/1094/1099) likely counters and cause save bloat.
Also (value + tries input, offline): no better than fewest-tries, and its targets blew up (fresh saves feed on
themselves) — the Dec 15 reason for leaving tries out holds.

## Fast fight progress (Dec 20 morning; merge of fast-fight-progress, 232d233)

F2 (all 88K of OR3's saves, --fight-progress line) ran at ~570 frames/s. Measured on a copy of F2's facts (unit, the same
import chunk, 3 workers, cProfile): R 52.6K frames/s, line (main) 426. Main relearned at once at every new room leader
(54 in 447 s), judged it idling every live save in its room (213 s), and each list change rebuilt all 88K saves' supplies
and the workers' snapshot (~110 s).
- Change: a new or unjudged leader no longer relearns at once. A light relist (go_explore.relist_progress) judges only
  the rooms whose tries flagged a change, from one live save per value the leader holds there, and swaps only the
  list's progress entries (no supply rules). It runs once the main process has explored as long as the last relearn or
  relist took, judging for about that long; rooms not reached wait. A list adding only progress entries reads only
  those rooms' saves (others hold 0). No typed numbers: the wait is the measured cost.
- Speed (15-min import chunk on the copy, no profiler): R 57.3K frames/s, fix 21.0K (0.37x; main 0.008x). Peak main
  memory 3.56 v 3.09 GB, live saves 131K v 102K. (A profiled 4G run was killed for memory near its end.)
- Kraid bench (208 strong saves, 3M, seeds 1-6): 4/6 proved kills (0.70M, 2.53M, 2.58M, 2.70M; lows 20, 33), all six
  list his HP (1099@<room_8_14). Main line 4/6, R 0/6. Peak 0.40-0.51 GB (main 0.47-0.50).
- Lost variants: waiting 250 frames x places for a new leader (01691bd) 0/4 though it listed the right bytes (late in
  frames); relearning on a time budget with every-save judging (daf0889) listed late on the bench (a full relearn
  starts a process pool; every-save verdicts ~7 s in his screens).
- Offline probe (reports/fast-fight-progress/scripts): one save per value catches every timer but bytes that move only
  from a rare save that dies while idle (Kraid's 8_14: one of 207 saves dies at idle step ~197 and moves 1167 bytes;
  that save is what ruled 1040/1024/1035 out there under main). Main's every-save judge leans on such saves.
- Tests: suite 287 passed + test_forkbench snapshot (option-off arm) failed under load, passed alone (the 04:50 flake);
  refA 652 171e2dd6c47a11bf unchanged; live == replayed covers the relist.

## Why OR3 killed Ridley but not Kraid: Ridley's room allows a one-try kill (Dec 20 ~10:30 MST; reports/or3-kraid-wall/RIDLEY-V-KRAID.md)

Offline replays of OR3's route tree (5,147 saves; replayed rooms match the stored labels 5,147/5,147; the replayed kill
save shows Ridley's statue dead) and styled single-try probes (each save's inherited button odds, as OR3 pressed them).
- One try killed Ridley at 1,285M. The start save (2772833) had Ridley at 138/140, Samus at 30 energy, 10 missiles,
  and had been tried 6 times. In the try, Samus dropped to the step beside Ridley and held turbo LEFT+B for ~150 steps:
  1 HP a step, no missiles, no more damage taken. The room's lineage before that: 140, 140, 138, 138. No step-down
  through kept mid-fight saves. That lineage's style put 25-34% of its odds on that one action.
- From 2772833: 11/10,000 styled tries kill (0.11%, all long tries with repeat >= 0.97). Holding action 29 kills at
  step 170 (positive control). With even odds: 0/1,000. From 30 saves picked by their try counts: Ridley 0/6,000,
  Kraid 0/6,000 (max drop 41 v 16).
- Kraid: each of 40 actions held 800 steps from 6 strong saves (300 energy, 142 missiles): 0 kills, best 48, and Samus
  dies. Strong Kraid saves' style: 67-86% turbo jump-left, ~0% turbo fire-left.
- Hypotheses: (a) one try can kill Ridley but not Kraid: holds, because of a safe firing spot (Ridley has more HP, 140 v
  96). (b) Ridley's fight spread over more places: refuted (Kraid's room has 291 places, Ridley's 186). (c) Ridley's
  arrivals were stronger: refuted (30 energy, 10 missiles). (d) luck: partly; a rare save, about 0.7% odds on its 6 tries.
Implication: Kraid needs damage to add up across tries. Keeping progress is necessary there; longer tries and styles
alone are not enough. Cheaper idea (untested): keep progress (records or the one-way-byte keep) only in stalled rooms,
not everywhere. A crowded-places trigger would aim at nothing. Mixing fresh-style tries into stalled rooms is free but
not enough on its own.

## What the ~7 GB main process is made of (Dec 20 ~11:00 MST; /home/josh/metroid-work/membreak)

F1 (power-on, 8 px, 282K live saves, 9.9M made, 609K made per chunk) measured live on the unit (smaps, metrics) and by
folding a copy of its facts on the laptop through its last chunk, before and after forget_retired. Main process ~6.7-6.9
GB anon near a chunk's end:

| part | GB | B per live save | how measured |
|---|---|---|---|
| learned value slots (`Value.data`: 1,048,576 slots x 3,423 bytes; 935K in use) + slot_of etc. | ~3.7 | ~13,000 | one 3,423 MiB mapping in smaps; metrics "saves held" 934,711 |
| archive, reachable (before the chunk's forget; 0.66 after) | 1.15 | 4,060 | fold, deep sizes |
| &nbsp; history.seen (2M (place, item set) pairs) | 0.18-0.21 | 630 | |
| &nbsp; object columns of the chunk's saves (styles, positions, places, state keys) | ~0.35 | ~1,200 | before forget; ~0.13 after |
| &nbsp; routes, worker log, index, crowds, hoard._shared, looks | ~0.35 | ~1,200 | |
| unwritten facts (journal.rows: 609K saves ~0.52, 444K tries 0.11, retirements 0.09, labels 0.08) | ~0.80 | 2,800 | rows x sampled Python size |
| unwritten states (states.waiting, 145K live new saves x ~0.9 KB) | 0.16 | 560 | |
| unreached: interpreter + libraries, pymalloc/glibc slack, sqlite cache | ~1.3 | ~4,600 | fold RSS 2.62 GB v 1.15 reachable |

Without the value it is ~3.2 GB, ~11 KB per live save: the bench figure. The gap to ~27 KB is the value: it keeps a
slot for every save remembered since the chunk began (keep_only runs only at a chunk's start), so ~935K slots for 282K
live saves, and its array doubles (to 1M slots). Two parts scale with saves made per chunk, not live saves: the value's
slots and the unwritten facts.

F2's workers (~0.9 GB each v F1's 0.37): F2's hoard list is 528 entries wide (F1: 66; read from its /dev/shm snapshot
header): --fight-progress line adds one progress entry per room with a judged leader (~460). Every supplies tuple is then
4.3 KB (F1: 0.6 KB). A worker's anon memory climbs through each chunk (sampled each minute: 240 -> 444 MB in 6 minutes,
811 at the end), as it builds Visit tuples for the places it is told about (shared_places.Known.add) and hoard.shared
keeps up to SHARED_AT_MOST = 200K of them (0.86 GB at 4.3 KB). F1's workers grow ~3 MB a minute. Not confirmed inside a
worker (no probing of running runs).

Logging (merged): each chunk's resources line now ends with main GB, workers GB, snapshots GB and the main process's
three biggest parts (memory_use.breakdown, taken just before the workers close: array sizes and sampled rows only).

## 2026-12-20 (~11:40 MST): learned value retired (Josh: "let's retire learning value")

Why: held out, the value ranked saves at AUC ~0.43-0.61, below "fewest tries" (0.68-0.87) (6b7fb82); snapshot forks
showed it only helped when starting cold; it tied the fixed young-places rank over 10 seeds (a0d4196); a tries input
didn't help either. The young-places rank (was --prefer-young) is now simply how choice weighs saves. Branch
retire-value, code commit 52ff8f0. 109 lines added, 1,721 removed (value.py alone was 498).

What each effect of the value became (design-guardrails item 4):
- **Choice weight:** the value's scale is replaced by youngness(place age), the same place age that was the value's top
  input. Under --place-tries (the bare ward) the rank is not applied, the same as --prefer-young did before. Before
  this change the value did scale bare-ward runs unless --value-off.
- **value_trim (--value-few 3): dropped, nothing replaces it.** It kept a place's 3 most valued saves per holdings
  group. Under the Dec 19 keep rule (one save per line of item sets) no place holds more than 3 live saves: max per place
  was 1-3 in five value-on race archives (vy on-s301..305), and 1 in F2 (88K places). So the trim had nothing to prune;
  the recent logs show median 0 prunes (max 90, n=19). Live saves are still bounded by --keep-saves (Cap), and
  retired saves' data is forgotten at each chunk end. Memory only goes down: the value's per-save slots, remembered
  tries and fit thread are gone (it cost ~0.15-0.2 GB peak at 40M, ~1.2 GB of slots at OR3 scale).
- **--keep-by value: dropped** (productive, the default, and health stay).
- **"Finds" weighting (--find-weights, --acquisition-finds): dropped.** They only shaped the value's training targets.
  "Found something" (the tries.found fact, which the replay folds) is unchanged. What only they read went too:
  FindRates, Archive.acquires, History.most/room_first, finds.new_rooms.
- **--monotone-prior, --value-narrow/-full/-slim/-off/-shuffled: dropped.** Only the value read them.
  --refill-prior stays: it shapes the hoard list, not the value.
- Also gone: choice.context, Crowds' found/spot counts, groups.trim_group, hoard.more_is_better/holdings_group, the
  value_models facts table (old databases keep theirs, unread), forkbench's "value started afresh" lines,
  checks/dissect_value.py, the xgboost package, and "learned value" in memory_use's breakdown.
- Left alone: Attention.found (tries that found something per save) has no reader now. It is small; it can be
  deleted in a later cleanup.
- **Old runs:** a run pinned with the value (any pre-Dec-20 policy without --value-off) is refused with its own
  message. A run pinned with --value-off --prefer-young (with the other value options off) resumes. F1/F2 run pinned
  commits and are unaffected.

Checks:
- refA -> 818 b089bcf7407fd5c1. Bit-identical to the old main (183ce43) run with --prefer-young, both with and
  without --value-off: refA's 300 tries end before the value's first fit. This shows the deletion changed nothing
  except turning on the age rank.
- Full suite clean (246 passed), refA unchanged after merging main.
- Sanity race (unit, tools/lanes; benches ~/rv-race-new and ~/rv-race-old): new (52ff8f0) v old main 183ce43 with
  NS16's flags + --value-off --prefer-young (the Dec 20 "young" arm). Power-on, 30M frames, 3 workers, 4G, seeds
  401-406.

| seed | 401 | 402 | 403 | 404 | 405 | 406 | median |
|---|---|---|---|---|---|---|---|
| new rooms (nodes) | 63 (3) | 53 (3) | 60 (3) | 32 (1) | 19 (1) | 19 (1) | 42.5 (2) |
| old rooms (nodes) | 57 (3) | 19 (1) | 45 (2) | 61 (3) | 73 (5) | 36 (1) | 51 (2.5) |

  The paired seeds split 3-3, and past the first shaft (more than 40 rooms) was 3/6 new v 4/6 old. The runs split in
  two (stuck at the shaft with 19-36 rooms, or 45-73 rooms), as in the Dec 20 race. So: no big drop; 6 seeds can't see
  a small one. Peak memory 0.6-0.7 GB new v 0.7-0.8 GB old (the old code still loads xgboost and keeps the value object).

## Audit (Dec 20 afternoon) — acting on

1. Retiring the value may have cost the Kraid kill: line went 0/6 on the valley bench without the value v 4/6 with it;
   the retirement sanity race only measured the first shaft. ACTING: control (183ce43 v e891aec, line, 3M, s1-6).
2. Valley bench mixes commits across arms; 10M round is 3 seeds (no verdict). ACTING: one SHA per table, exact intervals.
3. Cheaper Kraid idea (no learning): in stalled rooms, prefer saves where the room's one-way byte is further along. ACTING.
4. Drop newest/tenure (13x / 4.7x saves, no signal). ACTED.
5. Faster metric: Kraid HP lost per 100K frames at 1M, checked against known kills. ACTING. 8 px: compare F1 v OR3 at
   equal frames from logs (free). Guards owed: retirement checklist per wall; reference arm rerun on the bench commit
   every round; SHA per job; tests/test_forkbench flaky under load; launch through one tested launcher.

## F2 slowdown: per-room progress entries (Dec 20 ~13:30; branch f2-speed; /home/josh/metroid-work/reports/f2/RELAUNCH.md)

F2 (b864da8, --fight-progress line) fell from 33M frames a chunk to 6M. Cause: one progress entry per room made the
hoard list ~540 wide. Each list change rewrote the workers' ~0.9 GB /dev/shm snapshot near the scope's memory cap.
Profile of a resumed chunk on a copy of F2's facts (3 workers, 6G): 523 of 774 s in shared_places.write, 86 s
rebuilding every save's supplies. Unprofiled, the resume was killed for memory at 6G within a minute. Relist judging
did not grow (~50% of main time, flat).
- Fix: one progress entry for every room ("@byte<room;..."), each save reading its own room's byte (54 entries, not 538);
  rehoard rewrites only the saves whose progress value changed; a relist writes the snapshot at once, so its wait
  counts it. Old per-room lists are refused, and folded when a new run imports their saves.
- Speed (F2-copy import, 3 workers, 10 min): b864da8 8.6K frames/s, fix 16.5K. b864da8 resuming the same state: <2K.
- Kraid bench (line, 10M, seeds 1-4, no value): 4/4 proved kills (0.48M-7.87M).
- Known bug (older than this change): a new run importing F2's saves dies at its first checkpoint (replay Diverged at
  row 38822). Relaunch F3 from OR3's saves instead.
- Suite 247 passed; refA 818 b089bcf7407fd5c1 unchanged.

## 2026-12-20: first runs on other games (The Legend of Zelda, Super Mario Bros.)

Smoke test of how far the generic explorer gets off Metroid. Profiles `zelda/` and `smb/` read nothing from RAM: no
labels, progress, walls or game-over test; every tuned number is Metroid's, borrowed (`dataclasses.replace` of
Metroid's profile); only the ROM, the start and `player_axes` differ (Zelda: UP/DOWN; SMB: A, as Metroid). Default
flags, 3 workers, 4G, unit at nice 19 beside other runs (benches in `~/code/games-wt/benches/{zelda,smb}`, job 2).

- **The start is the weak spot.** `nes.start_game` (power-on, 4 STARTs, Metroid's start without its mode check) left
  Zelda on the name screen and SMB paused. The explorer never got out by itself: 15M frames each, Zelda 13 places
  (every save on the name screen), SMB 2 places. Cause: START is never a random press, and the idle rule (exactly the
  same bytes changing step after step) never fires on a menu or pause screen, because random presses change the
  controller's own bytes. Fixed per game with button-only scripts (Zelda: A, SELECT x3, START x2; SMB: one more
  START). A generic fix is open (see ACK).
- **SMB (e67f826, 20.7M frames):** reached World 1-4 (Bowser's castle) as Super Mario, 41 screens held, 7.9K places.
  Video: `videos/smb-furthest.mp4` (4x).
- **Zelda (e67f826, ~18.8M frames):** 246 dead-reckoned screens held across the overworld, no sword (the start cave
  wasn't entered by the furthest save). Video: `videos/zelda-furthest.mp4` (4x). Player bytes found by contingency
  include Link's real x and y; on the name screen they were cursor bytes.
- Speed: Zelda's main process ran at 4-20K frames/s (vs 45-58K once settled), busy in supply-rule judging of many
  cartridge-RAM bytes (save-file data the hoard tally sees changing). Not looked into.
- `playthrough.py` defaulted to Metroid's `cache/power-on.state`: any other game's best-so-far video would replay
  from the wrong state. Now it defaults to the game's own `start_game`.

## 2026-12-20: Code review (Dec 20 afternoon)

Each finding, the check that showed it, and the fix. Each fix has a test that fails without it.
- **check_policy, wrong advice.** Any keep-rule mismatch got the "pre-superset rule (Dec 19)" message, so a run pinned
  with `--fight-progress line` and resumed without the flag was told to use its pinned commit. Check: a test pinning
  `line` then asking for no flag (and the reverse). Fix: when either rule is a `--fight-progress` rule, the refusal
  names the flag the run ran with (`go_explore.FIGHT_PROGRESS_RULES`, `as_flag`). Test: test_chain.
- **lanes, kill_leftovers.** It ran with cwd runs/<name>/code; if run.py died before making that folder, the
  FileNotFoundError replaced the job's result line with FAILED. Check: a run_job test with fake subprocesses and no
  code folder. Fix: skip kill_leftovers when the folder is missing (no run code, no workers to kill). Test: test_lanes.
- **lanes, unknown commit.** `merge-base --is-ancestor` exits 128 for a commit the repo lacks, reported as "lacks
  fixes". Fix: `lanes.unknown_commits` first; the job is refused with "unknown commit X, fetch first". Test: test_lanes.
- **--fight-progress, rooms dropped at chunk end.** `due` started empty each chunk, so a room still unjudged when a
  chunk ended was only judged again if a later try moved its leader again. Chose to carry them over rather than change
  the docstring, by deriving instead of storing: a chunk starts with `go_explore.unjudged_rooms` (every room in the
  tally where `hoard.progress_moved` holds), so nothing new is saved. Without `--fight-progress` the tally has no rooms
  and nothing changes. Test: test_fight_progress.
- **Unused names** removed: `explorers` in test_bare_ward, `Attention` in test_choice, `crashed` in test_forks.

**Flaky test_forkbench (test_a_fork_resumes_a_snapshot_of_a_run).** Reproduced 1 of 4 (4 copies side by side, own
facts files); the fork died with `Diverged: row 796 ... the run kept it replacing 795, the replay replacing -1`.
Check: on the failing facts file, replaying the source run worked and replaying the snapshot (a row-for-row copy) did
not. The only difference: `facts.copy_run` copied every table but not the runs row's policy, so the snapshot replayed
by `keep.rule_of({})`, the oldest rule (UNBEATEN), not the run's. It only fails when the source run (2 workers, not
deterministic) happens to keep a save the two rules judge differently. Positive control: copying the policy onto the
failing snapshot made it replay. Fix: copy_run copies the policy.

**F2 import (same kind of bug, other path).** `go_explore.imported` offered the source's saves into an archive built
with the default rule; the run's own rule (`--fight-progress line`) was set only after, at the chunk's start. The
replay at the checkpoint keeps by the pinned rule, so a source listing progress (where the rules differ) diverged:
F2's "row 38822 ... kept it replacing 28909, the replay replacing -1". OR3's import didn't, since its list has no
progress, so the rules agree. Fix: `go_explore.new_archive` builds the archive with the policy's keep rule and thin
grain from the start, for imports and fresh starts. Not yet checked on F2's real saves (needs the unit copy); worth an
import of F2 before F3 is relaunched from it. Test (both paths): test_chain::test_a_copy_and_an_import_keep_saves_by_the_runs_rule.

Also merged `other-games` (Zelda and SMB profiles); its FINDINGS had a stray `|||||||` conflict marker, now removed.

## Audit (Dec 20 evening) — acting on

1. F3 isn't failed by equal budget: ~375M frames x 0.5% near Kraid is ~2M Kraid frames; the bench kills at 1.6-9.9M
   (half none by 10M). ACTING: running Kraid-room frame total; arrival strength check.
2. Main fix for F3: stalled rooms get a share of tries that rises with how stalled they are (no constant). ACTING.
3. Valley: pool all 10M runs per commit (line ~4/8, stalled 2/3, R 2/9: leans to progress, p ~0.2); seeds don't pair
   (async workers). saves.reason on every kill: if kills don't go through progress saves, Kraid is budget/attention and
   --fight-progress could go (Josh's call). ACTING.
4. F3 pinned before the import keep-rule fix (418e711): replay chunk 0 on a copy to confirm. ACTING.
5. Stop 3M rounds (all arms 0/6); F1 v OR3: one run each, Ridley timing is a rare-try lottery, don't judge 8 px on it.
Guards owed: launcher refuses commits missing tagged fixes; pooled results per bench commit; confidence intervals
before "wins"/"no effect"; generic-start's START timing must come from data, not GAME.long_freeze/listen_steps.

## Kraid is a budget and attention question; the stall measure doesn't point at him (Dec 20 ~19:30 MST; ~/metroid-work/reports/kraid-attention/)

Offline, read-only on F3 (run 2, 2f7ef4c, --fight-progress line) and the valley bench facts.
- F3's Kraid spend: his screen (the one cell where saves show his HP, area 2 y29 x8) got 0.12-0.27% of tries a chunk,
  ~0.9M frames over chunks 0-20 (~5.5 h; estimate: chunk frames x his share of tries). The bench kills at 1.6-9.9M
  of such frames, half the runs none by 10M. So F3 has NOT failed at equal budget: it is below the earliest bench kill.
  At ~0.14M/h it reaches 10M in ~65 h. His saves are strong: since chunk 9 all 4 full tanks, 150+ missiles; live 128 at
  4 tanks/152 and 73 at 4/160. Lowest HP over live saves 90 (of 96).
- What carried the kills (valley 6faeb59 10M, saves.reason along the killing try's start lineage): line s1 12 of 15
  "progress", line s3 8 of 11; stalled s1 1 save ("first", an imported save), stalled s3 3 (healthier, first). R killed
  2/6 on 636e0a0 with no progress keeping. Progress saves carried line's kills, but kills happen without them.
  Older kills (fast-fight-progress, fight-progress) predate saves.reason; not replayed.
- Pooled 10M (kills/runs, exact 95%): 636e0a0 R 2/6 (0.04-0.78), line 2/5 (0.05-0.85), momentum 0/5 (0-0.52),
  newest 0/5 (0-0.52). 6faeb59 R 0/3 (0-0.71), line 2/3 (0.09-0.99), stalled 2/3 (0.09-0.99), stalled-unjudged 0/3,
  stalled-ahead 0/3 (0-0.71). Both commits: R 2/9 (0.03-0.60), line 4/8 (0.16-0.84). Kill frames: R 7.0, 9.5M; line
  3.7, 5.2, 6.7, 9.9M; stalled 1.6, 6.4M; every other run not yet by 10M. Overlapping intervals: no arm proven better.
- F3 chunk 0 (the import) replayed under 418e711 on a copy cut to chunk 0: no divergence, 112,414 live (F3's log says
  112,414). Positive control (thinvar n16-s401 cut the same way) clean. It also replays clean under the default keep
  rule, so this check can't tell which rule the import used.
- Stalled-room attention (the audit's build) NOT built: by the valley gate's own measure (tries since the room's last
  new place / tries it took to find it), over F3's tries per screen, Kraid's is 0.26 stalled, rank 304 of 484. The most
  stalled screens never found a place (8,111 tries, 0 finds). A share that rises with stalledness would move tries
  away from Kraid (static estimate 0.17% -> ~0.001%). The measure sees "no new places", and Kraid's room isn't short
  of those relative to dead-end screens.
Next (Josh's call): Kraid needs Kraid-room frames, about 10x F3's current rate, from a trigger that points at him.
--fight-progress isn't shown to be needed (R kills at 10M too), so deleting it is the lightest path once a budget fix exists.

## Kraid attention trigger (--busy-rooms): built, positive control weak, wall-clock race running (Dec 20 ~23:15 MST; branch kraid-trigger 97e4624, not merged; ~/ktrace)

Idea (Josh): a room earns more tries while its tries keep moving a byte one way without finding a new place.
- First build (76f8ae6): "busy" = a try moved a byte one way at 2+ steps (explorers.Runs, as --fight-progress counts
  them, without its judging or keep rule) that only ever went that way in its room. Dissected on a 3-min fork of OR3's
  live saves: half of all tries were busy, room median 0.6. Missiles spent, slow timers and enemy-slot HP go one way in
  many rooms; Kraid's HP is an enemy slot (ENEMY_HP + 16k), only-down in ~75 of 581 rooms. Useless as built.
- Second build (97e4624): busy = no new place, and some byte went one way at more steps than any try from any OTHER
  room ever moved it (tally["deepest"]). Weight x (1 + room's busy share / live saves' mean share): no typed scale, never
  below 1. 10-min fork probe: 3.8% of tries busy, room median 0.013; Kraid's three room keys rank 16, 38, 97 of 596,
  factor 2.1-3.4 where the average save gets ~2. So the most it can do is ~1.1-1.7x Kraid's tries, not the ~10x asked
  for (53466f8). Ceiling noted in ~/ktrace/MARK.txt before the race.
- Race (wall clock is the score): forks of OR3's live saves (slim copy of run 1, ~/ktrace/seed.sqlite), 3 workers, 8G,
  120-min cap, --stop-when kraid-full; arms R (refill-prior, keep-saves 10M), T (+ --busy-rooms), TF (+ --fight-progress
  line); 2 identical lanes, arms rotated, seeds 11-14. Results in ~/ktrace/results.txt (one JSON line per run: kill,
  wall_s, fps, Kraid hit-tries per hour, lowest HP). Interim at ~18 min: R 96 Kraid-hit tries/h, lowest HP 76, 35.0K
  fps; T 104/h, lowest 72, 32.0K fps. No difference so far.
- Not yet run: the 30M power-on side race (~/ktrace/pw.sh), waiting for memory.
- Suite: 254 passed, 1 flaky under load (test_side_by_side kill -9, passes alone); refA 818 b089bcf7407fd5c1 unchanged.

## Tree shape: deep in saves, wide in places; the current chooser is nearly flat (Dec 21 ~00:40 MST; offline, ~/metroid-work/reports/tree-shape/)

Facts only, nothing changed. Scripts: reports/tree-shape/scripts (extract.py pulls parent/place/room/tries from a facts
file; shape.py measures). "Find" = a try with new_places > 0. Depth = parent steps from power-on. OR3 and F1 chose by
the learned value; F3 (fork of OR3, 0.89B so far) runs the current chooser (tries^-0.5 x place share x looks x young rank).

| | OR3 (9.1B) | F1 (4.2B, 8 px) | F3 (0.89B) |
|---|---|---|---|
| saves that open a new place (rest: better saves at known places) | 0.4% | 1.5% | 2.1% |
| tries from the newest 10% of live saves (per chunk) | 0.37-0.47 | 0.29-0.47 | 0.21-0.34, falling |
| tries / finds from the newest 1% of saves by row | 71% / 92% | 53% / 76% | 14% / 21% |
| tries from places in the oldest half of the run's history | 74% | 47% | 99% |
| find rate: places in the newest 1% / 1-10% of history v the rest | 4.6% / 1.6% v ~2% | 14% / 8% v 7.5% | 14% / 4.4% v 0.43% |
| max depth (generations), growth per B frames early -> late | 3,275; ~1,300 -> ~0 after 7B | 1,881; ~1,500 -> 0 after 3.5B | 161 from import; 275 -> 55 |
| tries on saves with no descendants ever | 45% | 43% | 42% |
| tries on saves with >= 10 tries and no find | 29% | 10% | 12% |

- Deep or wide: deep by save recency (finds come from saves a few thousand saves old; the newest find is within ~10
  generations of the deepest save), wide by place: almost every new save is a better save at an old place, so most
  tries land on old places. Young places pay far more per try (F3: 30x) but get ~0.1-6% of tries.
- The forces, rebuilt from facts at 4 points per run (no look novelty, no inherited tries, so approximate; F3's rebuild
  0.19-0.20 on the youngest-10% places v 0.16 realized): the current chooser puts 9-19% of its mass on the newest 10%
  of live saves, about their headcount (crowd share alone: 10%). Tries penalty spread p90/p10 is only 2-4.6x (median
  tries per live save 0-2) and slightly favors new saves (0.11-0.15). The young rank ranks place age, not save age, so
  it doesn't favor the newest saves (OR3: 0.06-0.10); on the youngest 10% of places it gives 0.14-0.27, under 2-3x
  headcount (linear rank: the youngest place weighs 1, the median 0.5).
- Reading: the width comes from flat weights over a big live set, not from the tries penalty; softening the penalty
  would make it slightly wider, not deeper. A steeper young rank (power or exponential in the rank) is the lever that
  matches where finds are; item lines already make old places new for a save with a new item, so backtracking with new
  items doesn't need old places to stay attractive. Under the value, OR3/F1 were more frontier-heavy than the current
  chooser is in F3 (0.37-0.47 v 0.21-0.34 newest-10% share). Not tested: any change; a steeper rank's effect on walls.

## Audit (Dec 21 early morning) — acting on

1. refA 818 -> 127 on generic-start is unexplained; suspect the "START on a waiting screen loses the try" rule firing
   in play. Z1/S1 run on that commit: read them with care. ACTING (offline count, fix on branch).
2/3. Young-rank steepness: 30x is F3 only (OR3/F1 ~2x; F3 forks a picked-over archive). Check whether find rate falls
   with tries-at-place (then the tries penalty is the lever) or with place age (young rank). Derive steepness from live
   counts, not one fitted value. ACTING (offline).
4. A steeper young rank starves Kraid's (old) room further; log Kraid tries/hour in any steepness race.
5. --busy-rooms: drop after the ~11:00 race unless T beats R ~1.5x on Kraid hit-tries/hour.
6. m-odds race bundles several changes and shared lanes unevenly; report places per wall-hour with fps.
7. Flaky replayed==live tests under load: make serial or fix the shared state. Owed: launcher refuses commits missing
   tagged fixes.

## Levers: refA's drop is the player bytes; tries spent, not place age, predicts finds (Dec 21 ~01:15 MST; offline + refA, ~/metroid-work/reports/tree-shape/LEVERS.txt)

- refA 818 -> 127 on generic-start is not lost tries (14 of 300 tries ever lost, 2% of steps). generic-start measures
  player bytes from in_play(power-on) and gets 782,82; main gets 782,781 (Samus's y). With --player-bytes 782,781
  generic-start's refA has 878 saves (main 818). All Metroid genstart runs so far used 782,82. Not fixed: open question.
- Find rate falls 2-8x within the first ~4 tries at a place (OR3 0.18 -> 0.025, F1 0.23 -> 0.09) and per save
  (OR3 0.050 -> 0.009). With tries held fixed, young v old is 1.3-1.5x at 0-3 tries in OR3/F1 and reverses after;
  F3 8.5x at 0 tries. OR3/F1 overall young gap is ~2x, not F3's 31x: F3's gap is mostly that its young places got
  almost no tries. Lever: a steeper tries penalty, not a steeper young rank.
- Share-by-live-rate over place-age deciles: newest tenth would get 0.11-0.14 (OR3, F1: nearly flat) or 0.54-0.60
  (F3), and cuts Kraid's room ~10x in F3, where all 317 of his room's places stay in the oldest tenth (no item line
  re-youngs them). The same rule over tries-already buckets is the next thing to compute.

## Code review (Dec 21 morning; main d8efbfb.. (FINDINGS only) + generic-start, kraid-trigger, thin-variants)

Main: no code changes. generic-start: button_odds.from_facts can credit tries to another run's room (row reuse);
forks learn odds from the parent's future tries; "no saves during a flip" is on even with --undo-loops off and can
stick through long scrolls; `waiting` is true on a frozen screen (pause/jingle marks tries lost); in_play duplicated,
no runtime re-check of player bytes; dead style column. -> sent to the generic-start helper to verify and fix.
kraid-trigger: --busy-rooms ignored under --place-tries; note_busy O(bytes x rooms) per try and confounded by dwell
time (clock high bytes); busy counts stale between picks; Runs.found 5-tuple read by position. Branch likely dropped
after the wall-clock race; fix only if kept. thin-variants: stale base (183ce43, still has the value); rebase before
judging; --thin-visited can hollow regions with no reachable live save.

## 2026-12-21: which generic signal picks out the rooms that matter (offline, OR3 run 1)

Question: what makes a human focus on a room like Kraid's? Each signal scored every room (482 map cells with live
states; up to 24 sampled states each, probed idle and under 3 random-button tries of 120 frames on the laptop). Labels
and progress.json only grade. Rank 1 = most interesting.

| signal | Kraid (of 482) | Kraid at 3B frames (of 403) | items median rank |
|---|---|---|---|
| sound: rare sound-chip notes (APU periods) | **1** | **1** | 239 |
| visual: rare sprite tiles | **2** | **2** | 359 |
| one-way bytes (kraid-trigger's busy share) | **2** | **2** | 337 |
| danger: deaths per try | 4 | 51 | 199 |
| danger: saves that lost a supply | 6 | 11 | 281 |
| map: few neighbours / nothing found beyond | 33 / 46 | 28 / 36 | 167 / 218 |
| reactivity to input | 64 | 60 | 372 |
| visual: rare screen 8x8 blocks | 138 | 133 | 298 |
| controls: tries spent / random | 220 / 365 | 289 / 243 | 263 / 176 |

- Kraid is picked out by sound, sprite rarity and one-way bytes, at both times, while effort and random don't: these
  are not "most explored". Sound's top 10 is Kraid, then item-room music areas (Ice Beam room, Wave Beam room, the
  gray-brick Norfair rooms near the Wave Beam and Screw Attack).
- No signal picks out item rooms as a set: most are sampled after the pickup, when they look and play like any room.
- Ridley can't be graded: OR3 killed him, and 92 of 100 live states in his room show it empty. Kraid is the one clean
  positive control, so a rank r means a chance of about r/482.
- Background tiles, reactivity and map shape say little about bosses.
- Report, screenshots, scripts: /home/josh/metroid-work/reports/room-interest/ (table.md, ranks.csv).

## Tries-bucket share rule, offline (Dec 21)
- Rule: each live place (or save) gets tries in proportion to the live find rate of its "tries already spent there"
  bucket (0, 1, 2-3, 4-7, ...; counts up to that point). No typed numbers. At 100% of each run:
  share to places with 0-3 tries: OR3 0.15 (they are 4% of places; the run actually gives them 0.1%), F1 0.20 (8%;
  actual 2.5%), F3 0.48 (12%; actual 0.3%). Per save it barely moves anything: 0.98-0.99 v 0.70-0.80 actual, since
  ~90-95% of saves have 0-3 tries anyway.
- Frontier (newest 10% of places): OR3 0.10 v 0.03 actual, F1 0.13 v 0.07, F3 0.04 v 0.17. Kraid's room (labels
  area 2, map 29,8): OR3 0.0032 v 0.0068, F1 0.0017 v 0.0003, F3 0.0026 v 0.0016. No starving of Kraid, unlike the
  age-bucket rule.
- Reading: the runs under-spend on barely tried places by 10-100x against their own data, so a steeper, data-derived
  tries penalty per place is a real lever. It does not aim at the frontier (in F3 it would cut the frontier 4x: F3's
  newest places already had many tries), so whether it makes the tree deeper is not shown here (no depth in this
  pass; one-step view: it ignores that moving tries changes the counts). Next: a fork race of the rule.
- Scripts, tables: /home/josh/metroid-work/reports/tree-shape/tries-share/.

## Audit (Dec 21 mid-morning) — acting on

1. rrace kraid_tries/kraid_share are dead columns: the run writes no labels, so the join is always 0. Judge Kraid
   pressure on kraid_hit_tries and kills only; score.py should refuse labels == 0. ACTING (note; bench script).
2. The rarity arm shows no proof it does anything ("rarest": null everywhere); compare per frame, not per hour (X runs
   ~10% fewer fps). Positive control first. ACTING before the race is called.
3. F4 log repeats the hoarded-bytes dict each chunk (~230 KB); print on change. Not yet.
4. run.py pin_code: a dangling link (repo without cache/) killed every restart of F4 for ~2 h. FIXED (is_symlink
   check + test). The supervisor giving up silently should alert. Not yet.
5. generic-start lost race 2; don't rerun whole, probe first (see RACE2-diagnosis.md).

## F4: plain recipe from OR3 kills Kraid in about an hour of wall time (Dec 21 05:54 MST)

F4 = OR3's archive imported into main 2a1742b, 8 workers, no --fight-progress, no Kraid rule. Kraid killed at run
frame 481M (milestone png + state, runs/F4/milestones/kraid-killed-481125048.*; room empty, drops on the floor), then
again at 606M, 686M, 766M. Wall time spent running before the first kill ~64 min (import 16 + chunk 1 15 + 33 after a
2 h crash gap, see audit 4), against 14 h with no kill for F3's per-room rule and 5,917 s for ktrace R (3 workers).
Furthest after: bosses 2, missile capacity 240. Same-recipe kill times vary a lot (rrace R seed 21: none in 2 h;
seed 22 killed), so this is one run, not a rate.

## --room-rarity race: rare sights and sounds raise Kraid hits a little, kill time no better (Dec 21)

Branch room-rarity (82cb118, default off, not merged). A try notes what its middle step shows and plays (visible
sprite tiles by their pattern bytes, sounding tone channels' periods; nothing when no sprite is visible, e.g. a
game-over screen) into the tally as a per-room set. A room's rarity = mean log(rooms / rooms that saw the token)
(the room-interest study's measure, 5297fc7); a save's weight is multiplied by 1 + its room's rarity / the live mean.
2-minute smoke: Kraid rooms (5,14), (6,14), (7,14) ranked 4, 6, 44 of 527 by rarity.

Race: forks of OR3's live saves (~/ktrace/seed.sqlite), 3 workers, 2 h cap, stop at the kill, 2 lanes x 8G with
rotated arms, seeds 21-24 (~/rrace). Paired X - R with 95% t intervals (n=4):

| measure | R | R + rarity | X - R [95%] |
|---|---|---|---|
| Kraid kills | 2/4 (0.88 h, 1.55 h) | 1/4 (1.70 h) | |
| Kraid hit-tries / wall hour | 253 | 333 | +80 [+1, +159] (+32%) |
| new places / wall hour | 393 | 337 | -56 [-516, +404] |
| frames / s | 57.8K | 53.9K | -3.8K [-7.5K, -0.2K] (-7%) |

Verdict: not kept. Kraid gets about a third more hits, far from the ~2x+ that would matter, and the kills are no faster
in wall time; frames/s drops 7%. The 30M power-on guard was stopped unfinished (only needed before a merge).
Caveats (audit): the fork writes no room labels, so the score's kraid_tries/kraid_share column is dead (always 0);
and the "rarest" health line came out null in every result line (it is only in interval lines, which the score
didn't read), so nothing here shows that the rarity arm actually changed which saves got picked. Before any rerun,
check rarest in metrics.jsonl and the Kraid rooms' share of tries. Meanwhile F4 (plain, 8 workers) killed Kraid
about an hour into its run, which makes the plain recipe the bar.

## Audit (Dec 21 ~13:00) — acting on

1. fresh-line race may not separate arms: offline post-kill shares are P 0.80%, PF 1.54%, F 3.06% (done, see
   ~/metroid-work/F4 on unit). Call the race "too weak to tell" unless an arm reaches the statue room; per-lane live
   post-kill share is in each result line. ACTING when it ends.
2. CORRECTED (missiles.md): 4218 is missile CAPACITY, correctly an item; current missiles is 4217, a spendable.
   Tries do fire (3% of tries with the run's styles vs 15.6% with flat odds): inherited styles drift away from SELECT,
   and saves that spent are kept ~3x less (keep.health prefers more missiles). Idea: a floor on each button's odds.
3. Show post-kill progress (new (item set, room) pairs, area reached) in the chunk line; hoard dict only on change.
   Not yet (cheap, next code pass).
4. Ceiling test: give ~all tries to post-kill saves for 20-30 min. If they still can't leave Kraid's Lair, no share
   rule fixes it. ACTING now.
5. Replacement flood: 91% of live saves are healthier copies (2-6 finds/1000 tries vs 48 new; past gen 8 <= 1.6).
   Paired same-place check before any cap.
Stale branches (20 unmerged): sweep into ACK at the next merge.

## Code review (Dec 21 afternoon; main 15e4642, fresh-line 58f9c69/8f2b25f, room-rarity 118f812/82cb118)

No confirmed bug on main (pin_code fix and test look right). On unmerged branches, to fix only if the option is kept:
- --line-age: a hoard-list relearn that adds/drops a gear entry gives holders new line keys everywhere (whole map
  looks young) while older live saves keep old ages; first_of_line never shrinks (memory). Each gear counter step is a
  new line (design question: key lines by entry, not value?).
- --room-rarity: "rarest": null was the score reading the wrong file (metrics.jsonl has it), per the race entry; exact
  tone periods make music-sweeping rooms look rare. Branch not kept.

## 2026-12-21 afternoon: fresh-line race stopped unscored; compact forks (replay.compact)

- The fresh-line race (~/fline, arms P / F = --line-age --pair-fresh / PF = --pair-fresh, from F4 run 2, 4G per fork)
  was stopped at about 15:00 without a score. Its scorer read the `labels` table for the statue room and Tourian, but a
  fork writes no labels, and it writes its tries only at the chunk's end. P seed 11 was OOM-killed at 4G after 89 min and
  left no tries (tries 0). The two forks that finished (F and PF seed 11, 2 h each) did not reach Tourian (the run would
  have stopped there). Their post-kill share of tries was 0.91% and 1.10%. The statue room was never measurable.
- Fix for scoring (branch share-focus): the Grader writes `rooms.jsonl` as the chunk goes, with each room first seen with each set of
  GAME.milestones met and the wall time. It also counts tries by the milestones their start save had met (metrics.jsonl).
- Compact forks (main, 892d692): `python replay.py <facts> <run> <new file>` writes the run's fold (replay_cache) plus
  its live saves' rows, states and labels, and the small tables of the run and its parents. A fork replays from it by the
  same `replayed` path and folds nothing new. Only the code that compacted it can fork it (runs.compacted).
  F4 run 2: **16.7 GB -> 0.58 GB** (0.52 GB of facts + 61 MB fold). Resume took 6 s, against 44 s from the full facts with its
  fold. The archive fingerprint is the same (1913f8caefca051b), and the choice weights are bit-identical under every option
  (~/sfocus/scripts/compact_check.py). test_replayed_equals_live compacts after every step of its 20 seeds.
