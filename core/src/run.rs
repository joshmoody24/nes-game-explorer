//! A run: threads choose saves and play tries from them, round after round; between rounds the run learns what is worth holding, and dreams.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;
use std::fs::File;
use std::io::{stderr, stdout, BufRead, BufReader};
use std::iter::repeat_n;
use std::path::Path;
use std::sync::{Arc, Mutex, RwLock};
use std::time::{Duration, Instant};

use anyhow::{ensure, Context, Result};
use rustc_hash::FxHashSet;
use sha2::{Digest, Sha256};

use crate::archive::{Entrance, Save};
use crate::choice::Choice;
use crate::console::Console;
use crate::counts::{candidates, Held, Hoard, Kind, SURE};
use crate::diary::{self, Diary, Entry, Made};
use crate::dice::Dice;
use crate::dreams::{self, Asked, Origin};
use crate::drift;
use crate::fights;
use crate::goals::{self, Aim, Sent};
use crate::hands::{way_by, Hands, Lesson};
use crate::keep::shared;
use crate::file::{self, Began, Stored};
use crate::game::{enter, CELL, SETTLE_STEPS};
use crate::lines::Id;
use crate::lend::Thing;
use crate::listening::{listens, settled, WaitsEnd, PROBE_FRAMES};
use crate::memory::Memory;
use crate::packed::{Packed, Packer};
use crate::place::{middle, sprite_look, Place, Point, SCREEN};
use crate::play::{explore, By, Find, How, Learned, Segment, Start, Tried, FRAMES_PER_STEP};
use crate::player::Whereabouts;
use crate::pool::{Game, Player, Pool};
use crate::show::{self, Names};
use crate::supplies;
use crate::tell;
use crate::translate::Growth;
use crate::world::World;

const CLOCK_FRAMES: u32 = 1_000; // left alone longer, some games kill her: her lives would be a clock's

/// How far to go on this time.
#[derive(Clone)]
pub struct Limits {
    /// Of the run in all
    pub frames: u64,
    pub time: Duration,
    pub threads: usize,
    pub seed: i64,
    /// Live saves at most, also where memory would hold more
    pub saves: usize,
    /// Between two writings of the file: a kill loses as many at most, and those of the round it falls in
    pub chunk: u64,
}

/// A stored run whole again, as go_on begins with it, by as many threads as there are cores.
pub fn read(path: &Path, game: &Game) -> Result<(Began, World)> {
    let stored = Stored::read(path)?;
    let began = stored.began.clone();
    let pool = Pool::new(game, std::thread::available_parallelism()?.get(), &began.first)?;
    let (world, gone) = stored.played(&pool)?;
    if !gone.is_empty() {
        tell(stderr(), &format!("{} saves came out different and are left out", gone.len()));
    }
    Ok((began, world))
}

/// What a save was, and its state, played again. Nobody wrote down the place of a dead one that the run began from.
pub struct Replayed {
    /// The run's frames when it was made
    pub at: u64,
    pub place: Option<Place>,
    pub state: Packed,
}

/// Every save the run ever made, dead or alive, as far as its file and its diary know the lines; or only the living, for a big run made more than fit in memory.
pub fn replayed(path: &Path, game: &Game, only_living: bool) -> Result<(Began, BTreeMap<Id, Replayed>)> {
    let mut stored = Stored::read(path)?;
    let mut made: BTreeMap<Id, (u64, Option<Place>)> = BTreeMap::new();
    if !only_living {
        diary::recall(path, &mut stored.world.lines)?;
        made.extend(stored.world.lines.roots().map(|id| (id, (0, None))));
        // A run that was killed goes on from its file: what the diary tells of later never happened.
        made.extend(diary::saves(path)?.into_iter().filter(|(at, _)| *at <= stored.world.frames).map(|(at, made)| (made.id, (at, Some(made.place)))));
    }
    made.extend(stored.world.archive.saves().map(|(id, save)| (id, (save.at, Some(save.place)))));
    made.retain(|&id, _| stored.world.lines.leg(id).is_ok());
    stored.world.lines.keep(made.keys().copied());
    let pool = Pool::new(game, std::thread::available_parallelism()?.get(), &stored.began.first)?;
    let lines = Arc::new(std::mem::take(&mut stored.world.lines));
    let mut states = lines.states(&pool, made.keys().copied().collect())?;
    stored.world.lines = Arc::into_inner(lines).expect("what the threads were given is free once they told");
    let elsewhere = stored.led_elsewhere(&states)?;
    if !elsewhere.is_empty() {
        tell(stderr(), &format!("{} saves came out different and are left out", elsewhere.len()));
        states.retain(|id, _| !elsewhere.contains(id));
    }
    Ok((stored.began, made.into_iter().filter_map(|(id, (at, place))| Some((id, Replayed { at, place, state: states.remove(&id)? }))).collect()))
}

pub fn digest(file: &Path) -> Result<String> {
    let mut read = BufReader::new(File::open(file).with_context(|| format!("{}", file.display()))?);
    let mut digest = Sha256::new();
    while let part @ [_, ..] = read.fill_buf()? {
        digest.update(part);
        let length = part.len();
        read.consume(length);
    }
    Ok(digest.finalize().iter().map(|byte| format!("{byte:02x}")).collect())
}

/// Writes a new run's file, with the save where play begins.
pub fn begin(path: &Path, whereabouts: Whereabouts, game: &Game) -> Result<()> {
    begin_at(path, whereabouts, game, enter(&mut game.console()?)?)
}

/// As if play began at first. A game whose saves don't lead back to it is refused.
pub fn begin_at(path: &Path, whereabouts: Whereabouts, game: &Game, first: Vec<u8>) -> Result<()> {
    drift::refuse(game, &first)?;
    let mut console = game.console()?;
    let (memory, scroll) = (console.whole_memory(&first), console.scroll(&first));
    let mut world = World::new(memory.clone(), &clocks(&mut console, &first)?, usize::MAX);
    let find = Find { held: Vec::new(), length: 0, position: scroll, before: None, look: sprite_look(&memory), state: Packer::new(&first)?.pack(&first)? };
    world.begin(Save::new(Id(0), whereabouts.place(scroll, scroll, &memory, &world.pushed), find), &memory);
    file::begin(path, &Began { rom: digest(&game.rom)?, whereabouts, first }, &world)
}

/// The bytes that change while nobody plays, from where play begins. Every frame is looked at: what goes round reads the same again.
fn clocks(console: &mut Console, state: &[u8]) -> Result<Vec<usize>> {
    console.load(state)?;
    let before = console.whole_memory(state);
    let mut changed = vec![false; before.len()];
    for _ in 0..CLOCK_FRAMES {
        console.hold(0, 1);
        console.whole_memory(&console.now()?).iter().zip(&before).zip(&mut changed).for_each(|((now, before), changed)| *changed |= now != before);
    }
    Ok((0..).zip(changed).filter(|(_, changed)| *changed).map(|(byte, _)| byte).collect())
}

/// What the threads share.
struct Run {
    world: World,
    diary: Diary,
    choice: Mutex<Choice>,
    /// Not in its file: they are learned again (begin_anew)
    hands: Option<Arc<Hands>>,
    lesson: Lesson,
    /// Free tries since it went on, and the saves they made: of the time when she had hands, for early on nearly every place is new; none of those in fought, or
    /// known presses would seem bad for the rooms they are known in
    free: ByHow,
    /// As that, of tries toward a goal in another room, and how many of them came to the next room on their way
    on: ByHow,
    /// Tries since it went on from where presses are known, and how many of them moved on the number these are for. Hands are among them only on free tries and on the way
    fought: ByHow,
    /// Of its file, in bytes
    size: u64,
    began: Moment,
    threads: usize,
    /// When it last said how it goes
    said: Instant,
}

/// How many tries, and what came of them, by play.rs's How
type ByHow = [[u64; 2]; 3];

struct Moment {
    clock: Instant,
    /// Processor time that all threads of the program have taken
    worked: Duration,
    frames: u64,
}

impl Moment {
    fn now(frames: u64) -> Self {
        let worked = rustix::time::clock_gettime(rustix::time::ClockId::ProcessCPUTime).try_into().expect("nobody worked less than nothing");
        Moment { clock: Instant::now(), worked, frames }
    }

    /// Not by the clock: others share the machine. Still slower while others use the same cores. More than 100% are busy while who goes is found beside the threads that play (choice.rs).
    fn speed_since(&self, began: &Moment, threads: usize) -> String {
        let worked = (self.worked - began.worked).as_secs_f64();
        let had = threads as f64 * (self.clock - began.clock).as_secs_f64();
        format!("{:.0}K a processor second, {:.0}% of {threads} threads' time busy", (self.frames - began.frames) as f64 / 1e3 / worked, 100.0 * worked / had)
    }
}

impl Run {
    fn line(&self) -> String {
        let World { archive, frames, dreamt, tries, tries_for_goals, made, pushed, .. } = &self.world;
        let items: Vec<String> = archive.hoard.items().map(|entry| format!("{}&{}", entry.byte, entry.mask)).collect();
        let mut most = vec![0; archive.hoard.0.len()];
        archive.saves().for_each(|(_, save)| most.iter_mut().zip(&*save.visit.held).for_each(|(most, &held)| *most |= held));
        let held = archive.hoard.of(Kind::Item).filter(|&k| most[k] > 0).count();
        let supplies: Vec<usize> = archive.hoard.of(Kind::Proven).map(|k| archive.hoard.0[k].byte).collect();
        let pushed: Vec<String> = pushed.iter().map(|one| format!("{},{}: {}", one.room[0], one.room[1], one.number)).collect();
        let choice = self.choice.lock().expect("a thread died");
        let goals: Vec<String> = choice.progress.iter().map(|one| show::say(one, &Names::default()).join("; ")).collect();
        let [free, on, fought] = [self.free, self.on, self.fought].map(|told| told.map(|[tries, came]| format!("{came} by {tries}")).join(", "));
        format!(
            "{:.0} s, {:.2}M frames ({}), {:.2}M dreamt, {tries} tries, {tries_for_goals} toward goals, {made} saves made, {} live saves ({} gone for want of room), {} places, {} rooms, {held} items held, items {items:?}, supplies {supplies:?}, {} numbers to push {pushed:?} on {} of the places, won {:?}, goals {goals:?}, {} of {} turns toward them since it went on, by {}, by tries at random, by hands and by known presses: {free} free ones' saves, {on} came to the next room on their way, {fought} moved a number on, {} holdings tried, {:.1} s spent on who goes, file {:.1} MB",
            self.began.clock.elapsed().as_secs_f64(),
            *frames as f64 / 1e6,
            Moment::now(*frames).speed_since(&self.began, self.threads),
            *dreamt as f64 / 1e6,
            archive.len(),
            archive.crowded_out,
            archive.places(),
            archive.played.len(),
            pushed.len(),
            archive.split_by_numbers(),
            goals::winners(&self.world),
            choice.turns[1],
            choice.turns[0],
            choice.priced_at.map_or("no prices yet".into(), |at| format!("prices {} tries old", tries - at)),
            self.world.roads.holdings(),
            choice.took.as_secs_f64(),
            self.size as f64 / 1e6
        )
    }
}

/// A save to try from.
struct Chosen {
    id: Id,
    save: Save,
    aim: Option<Aim>,
    /// As by() told
    number: Option<usize>,
}

/// What a round's threads work with.
struct Round {
    run: Arc<RwLock<Run>>,
    whereabouts: Whereabouts,
    learned: Learned,
    limits: Limits,
}

impl Round {
    fn is_over(&self, run: &Run) -> bool {
        run.world.learns_next() || is_done(run, &self.limits)
    }

    fn start(&self, player: &mut Player) -> Result<Option<(Chosen, Start)>> {
        let run = self.run.read().expect("a thread died");
        if self.is_over(&run) {
            return Ok(None);
        }
        let mut choice = run.choice.lock().expect("a thread died");
        let (id, aim) = choice.pick(&run.world, &mut player.dice);
        let save = if fills_up(&aim) { choice.walk.stands().expect("it starts there") } else { run.world.save(id)? }.clone();
        drop(choice);
        let (by, number) = by(&run.world, run.hands.clone(), &save, &aim, &mut player.dice);
        let next = aim.as_ref().and_then(|aim| aim.next).filter(|_| by.how() == How::Hands);
        let way_in = next.and_then(|next| run.world.way_into(next, save.place.room()?, &mut player.dice)).map(|(entrance, cell)| (entrance.clone(), cell));
        drop(run);
        let way = next.map(|next| self.way(player, &save, next, way_in)).transpose()?.unwrap_or_default();
        let state = player.packer.unpack(&save.state)?;
        let start = Start { place: save.place, position: save.position, before: save.before, length: save.visit.length, state, by, way };
        Ok(Some((Chosen { id, save, aim, number }, start)))
    }

    /// To the next room as somebody came there, who stands in that cell now: first to where the try began that led in, unless she is nearer already. Where nobody
    /// did, to the room's middle.
    fn way(&self, player: &mut Player, her: &Save, next: Point, way_in: Option<(Entrance, Point)>) -> Result<Vec<Point>> {
        let (Some((entrance, cell)), Place::Scroll { cell: hers, .. }) = (way_in, her.place) else { return Ok(vec![middle(next, SCREEN)]) };
        let state = player.packer.unpack(&entrance.state)?;
        let began = self.whereabouts.stands(entrance.position, player.console.scroll(&state), &player.console.whole_memory(&state));
        let [here, there] = [hers, cell].map(|cell| middle(cell, [CELL; 2]));
        Ok(way_by(began, here, there))
    }

    fn play(&self, player: &mut Player) -> Result<()> {
        let mut waits_end = WaitsEnd::default();
        while let Some((chosen, start)) = self.start(player)? {
            let segment = explore(&mut player.console, &self.whereabouts, &mut waits_end, &self.learned, &start, &mut player.dice, |_, _, _| ())?;
            self.take(player, chosen, &start, segment)?;
        }
        Ok(())
    }

    /// Where a try ended, by what of it lasts, if she lives on; and the frames that asking took.
    fn settles(&self, player: &mut Player, parent: Id, (place, find): (Place, Find)) -> Result<(Option<Save>, u64)> {
        let held = lasting(&mut player.console, &self.learned.hoard, &find.state)?;
        let later = player.console.now()?;
        let lives = listens(&mut player.console, &later)?;
        let find = Find { held, ..find }.with(|state| player.packer.pack(&state))?;
        Ok((lives.then(|| Save::new(parent, place, find)), u64::from(SETTLE_STEPS * FRAMES_PER_STEP) + PROBE_FRAMES))
    }

    /// Whether the archive wants a save is asked before the work of packing, and again when nobody else can add.
    fn take(&self, player: &mut Player, Chosen { id, save: from, aim, number }: Chosen, start: &Start, segment: Segment) -> Result<()> {
        let Segment { finds, presses, moves, tried, end } = segment;
        let (how, moved_on) = (start.by.how(), number.map(|k| tried.landed.contains_key(&k)));
        let (end, asked) = end.filter(|_| fills_up(&aim)).map(|end| self.settles(player, id, end)).transpose()?.unwrap_or_default();
        let (frames, came) = (tried.frames + asked, tried.came.clone());
        let mut wanted: Vec<(Place, Find<Vec<u8>>)> = {
            let archive = &self.run.read().expect("a thread died").world.archive;
            let finds = finds.into_iter().flat_map(|(place, finds)| finds.into_iter().map(move |find| (place, find)));
            finds.filter(|(place, find)| archive.wants(place, &find.visit())).collect()
        };
        // As they were made, for an id tells who is older.
        wanted.sort_by_key(|(_, find)| find.length);
        let packed = wanted.into_iter().map(|(place, find)| {
            let now = player.console.whole_memory(&find.state);
            Ok((Save::new(id, place, find.with(|state| player.packer.pack(&state))?), now))
        }).collect::<Result<Vec<_>>>()?;
        let mut run = self.run.write().expect("a thread died");
        let Run { world, choice, diary, .. } = &mut *run;
        let choice = choice.get_mut().expect("a thread died");
        if std::mem::take(&mut choice.has_news) {
            diary.note(Entry::Goals(choice.progress.clone()))?;
        }
        let supplies = choice.supplies();
        let goes_on = fills_up(&aim) && choice.walk.goes_on(world, &supplies, id, &from, end.as_ref());
        // Before its saves: one that replaces the start takes over the start's tries, this one among them.
        let won = world.tried(Tried { start: id, held: from.visit.held.to_vec(), gave: from.gave.clone(), for_a_goal: aim.is_some(), frames, ..tried });
        let mut saves = Vec::new();
        for (save, now) in packed {
            let (place, steps) = (save.place, (save.visit.length - start.length) as usize);
            if let Some(id) = world.found(&from, presses[..steps].to_vec(), save, &now) {
                choice.found(id);
                saves.push(Made { id, place, steps });
            }
        }
        if let Some(end) = end.filter(|_| goes_on) {
            let (id, end) = world.line_goes_on(&from, presses.clone(), end);
            saves.push(Made { id, place: end.place, steps: presses.len() });
            choice.walk.moves(world, &from, id, end);
        }
        let count = |told: &mut ByHow, came| told[how as usize].iter_mut().zip([1, came]).for_each(|(sum, more)| *sum += more);
        match (moved_on, &aim) {
            (Some(moved_on), _) => count(&mut run.fought, moved_on.into()),
            (None, _) if run.hands.is_none() => {}
            (None, None) => count(&mut run.free, saves.len() as u64),
            (None, Some(Aim { next: Some(next), .. })) => count(&mut run.on, came.contains(next).into()),
            (None, Some(_)) => {}
        }
        let lesson = if start.by.teaches() { run.lesson.add(&presses, &moves) } else { None };
        let steps = saves.iter().map(|save| save.steps).max().unwrap_or(0);
        run.diary.note(Entry::Tried { start: id, aim, how, frames, came, presses: presses[..steps].to_vec(), saves, won })?;
        if run.said.elapsed() > Duration::from_secs(60) {
            run.said = Instant::now();
            tell(stdout(), &run.line());
        }
        drop(run);
        if let Some(hands) = lesson.and_then(Hands::of) {
            self.run.write().expect("a thread died").hands = Some(Arc::new(hands));
        }
        Ok(())
    }
}

/// How a try from there goes; and the number, by its place in the hoard, that she may move on by known presses, whether or not she does.
fn by(world: &World, hands: Option<Arc<Hands>>, save: &Save, aim: &Option<Aim>, dice: &mut Dice) -> (By, Option<usize>) {
    let hands = hands.filter(|_| aim.as_ref().is_none_or(|aim| aim.next.is_some()));
    let room = save.place.room().filter(|_| !fills_up(aim));
    let mut lists: Vec<_> = room.into_iter().flat_map(|room| fights::known(world, room, &save.visit.held)).collect();
    let list = (!lists.is_empty()).then(|| lists.swap_remove(dice.below(lists.len() as u64) as usize));
    // As many turns for each that she has: which comes further nobody knows, and the run tells (Run::free, on and fought)
    let mut ways: Vec<By> = [hands.map(By::Hands), list.map(|(_, presses)| By::Known(presses.iter().copied().collect()))].into_iter().flatten().chain([By::Random]).collect();
    (ways.swap_remove(dice.below(ways.len() as u64) as usize), list.map(|(k, _)| k))
}

fn fills_up(aim: &Option<Aim>) -> bool {
    aim.as_ref().is_some_and(|aim| aim.sent == Sent::FillsUp)
}

fn is_done(run: &Run, limits: &Limits) -> bool {
    run.world.frames >= limits.frames || run.world.beaten.is_some() || run.began.clock.elapsed() >= limits.time
}

/// Plays the run in path until it is beaten or past its limits, from where its file was last written.
pub fn go_on(path: &Path, game: &Game, limits: &Limits) -> Result<World> {
    let resumed = Instant::now();
    let mut memory = Memory::new()?;
    let (mut file, mut stored) = file::Held::open(path)?;
    stored.world.archive.budget = limits.saves;
    ensure!(stored.began.rom == digest(&game.rom)?, "{} is a run of another ROM", path.display());
    let program = format!("{} {}", digest(Path::new("/proc/self/exe"))?, digest(&game.core)?);
    let programs = &mut stored.world.programs;
    programs.retain(|(since, _)| *since < stored.world.frames); // the others opened it and played nothing
    if programs.last().is_none_or(|(_, last)| *last != program) {
        programs.push((stored.world.frames, program));
    }
    let whereabouts = stored.began.whereabouts;
    let pool = Pool::new(game, limits.threads, &stored.began.first)?;
    // TODO by Jan 14, 2027: a file from a machine with more memory can be too big for this one, and nobody has to go before all are played again.
    let (world, gone) = stored.played(&pool)?;
    tell(stdout(), &format!("{} live saves played again in {:.1} s, {} came out different and went", world.archive.len() + gone.len(), resumed.elapsed().as_secs_f64(), gone.len()));
    let at_first = world.frames;
    if !gone.is_empty() {
        let some: Vec<u64> = gone.iter().take(10).map(|id| id.0).collect();
        tell(stdout(), &format!("among them {some:?}; the file with them: {}", file.set_aside(at_first)?.display()));
    }
    let run = Arc::new(RwLock::new(Run { world, diary: Diary::open(path, at_first)?, choice: Mutex::new(Choice::new(limits.threads)), hands: None, lesson: Lesson::default(), free: Default::default(), on: Default::default(), fought: Default::default(), size: file.size, began: Moment::now(at_first), threads: limits.threads, said: Instant::now() }));
    let mut dice = begin_anew(&pool, &run, limits.seed, at_first)?;
    let mut written = at_first;
    let mut translated = game.pieces.as_ref().map(|file| Growth::of(&game.core, &game.rom, file)).transpose()?;
    loop {
        if memory.is_full()? {
            let room = run.write().expect("a thread died").world.archive.shrink();
            tell(stdout(), &format!("memory is full, {:.1} GB may be taken: room for {room} saves from now on", memory.allowed as f64 / 1e9));
        }
        let round = {
            let run_now = run.read().expect("a thread died");
            run_now.choice.lock().expect("a thread died").new_round(&run_now.world);
            let learned = Learned { hoard: run_now.world.archive.hoard.clone(), pushed: run_now.world.pushed.clone() };
            Round { run: run.clone(), whereabouts, learned, limits: limits.clone() }
        };
        pool.each(move |player| round.play(player))?;
        if is_done(&run.read().expect("a thread died"), limits) {
            break;
        }
        learn(&pool, whereabouts, &run, &mut dice)?;
        {
            let world = &mut run.write().expect("a thread died").world;
            let things = goals::to_lend(world);
            world.lent.see(&things, world.played()); // once a round: what its dreams make lendable is new after them, or who was asked before that would miss it
        }
        while !is_done(&run.read().expect("a thread died"), limits) && dream(&pool, whereabouts, &run, &mut dice)? {}
        if let Some(Err(error)) = translated.as_mut().map(|translated| translate_on(&pool, game, translated)) {
            tell(stdout(), &format!("code that is played by now stays untranslated, the run goes on: {error:#}"));
            translated = None;
        }
        let frames = run.read().expect("a thread died").world.frames;
        if frames - written >= limits.chunk {
            match write(&mut file, &run) {
                Ok(()) => {
                    written = frames;
                    dice = begin_anew(&pool, &run, limits.seed, frames)?;
                }
                Err(error) => tell(stdout(), &format!("the run goes on, and its file is tried again after the next round: {error:#}")),
            }
        }
    }
    write(&mut file, &run)?;
    tell(stdout(), &run.read().expect("a thread died").line());
    let run = Arc::into_inner(run).expect("what the threads were given is free once they told").into_inner();
    Ok(run.expect("a thread died").world)
}

/// Has the threads go on with newly translated code, if there is any: what they play stays the same.
fn translate_on(pool: &Pool, game: &Game, translated: &mut Growth) -> Result<()> {
    if let Some(file) = translated.after(pool.each(|player| player.console.interpreted())?)? {
        let game = Game { pieces: Some(file), ..game.clone() };
        pool.each(move |player| {
            player.console = game.console()?;
            Ok(())
        })?;
    }
    Ok(())
}

/// As a program begins that has just read the file: new dice for all, by the seed and how far the run is, and hands that have learned nothing.
fn begin_anew(pool: &Pool, run: &RwLock<Run>, seed: i64, frames: u64) -> Result<Dice> {
    pool.begin_anew([seed, frames as i64])?;
    let mut run = run.write().expect("a thread died");
    (run.hands, run.lesson) = (None, Lesson::default());
    Ok(Dice::new(&[seed, -1, frames as i64]))
}

/// No try may be at play.
fn write(file: &mut file::Held, run: &RwLock<Run>) -> Result<()> {
    let mut run = run.write().expect("a thread died");
    let frames = run.world.frames;
    if let Err(error) = run.diary.end_block(frames) {
        tell(stdout(), &format!("the diary can't be written; what it lacks goes with the run's next file, and is lost if this was the last: {error:#}"));
    }
    run.world.forget_the_dead();
    file.write(&run.world)?;
    run.size = file.size;
    Ok(())
}

/// Learns anew what is worth holding, and reads from every save how much of it that has.
fn learn(pool: &Pool, whereabouts: Whereabouts, run: &Arc<RwLock<Run>>, dice: &mut Dice) -> Result<()> {
    let (hoard, evidence, old) = {
        let run = run.read().expect("a thread died");
        let World { tally, archive, evidence, made, .. } = &run.world;
        let asked = candidates(tally, &run.world.pushed, &evidence.ask_again());
        let mut evidence = evidence.clone();
        for (byte, answers, by_room) in supplies::ask(pool, whereabouts, &run.world, &evidence.due(&asked, *made), dice)? {
            evidence.add(byte, &answers, by_room, *made);
        }
        let hoard = run.world.worth_holding(&evidence);
        (hoard, evidence, archive.hoard.clone())
    };
    let left = old.0.iter().enumerate().filter(|(_, entry)| SURE.contains(&entry.kind) && hoard.0.iter().all(|its| its.byte != entry.byte));
    for (k, entry) in left {
        let holders = run.read().expect("a thread died").world.archive.saves().filter(|(_, save)| save.visit.held[k] > 0).count();
        tell(stdout(), &format!("{}&{} is no longer worth holding: {holders} saves held it", entry.byte, entry.mask));
    }
    let anew = (hoard != old).then(|| held_anew(pool, run, &old, &hoard).map(|held| (hoard, held))).transpose()?;
    run.write().expect("a thread died").world.judged(evidence, anew);
    Ok(())
}

/// What state holds of hoard; of a proven supply only what lasts counts: a dying save can hold any amount for a moment.
fn lasting(console: &mut Console, hoard: &Hoard, state: &[u8]) -> Result<Held> {
    let mut held = hoard.held(&console.whole_memory(state));
    if hoard.of(Kind::Proven).next().is_some() {
        let settled = settled(console, state, hoard)?;
        hoard.of(Kind::Proven).for_each(|k| held[k] = held[k].min(settled[k]));
    }
    Ok(held)
}

/// What each of the archive's saves holds of hoard. What it holds of old's entries is known, but not of a supply only now proven (lasting).
fn held_anew(pool: &Pool, run: &RwLock<Run>, old: &Hoard, hoard: &Hoard) -> Result<Vec<Arc<[u8]>>> {
    let saves: Vec<(Packed, Arc<[u8]>)> = run.read().expect("a thread died").world.archive.saves().map(|(_, save)| (save.state.clone(), save.visit.held.clone())).collect();
    let known: Vec<Option<usize>> = hoard.0.iter().map(|entry| old.told_by(entry)).collect();
    let hoard = hoard.clone();
    let only_now_proven = known.iter().zip(&hoard.0).any(|(known, entry)| known.is_none() && entry.kind == Kind::Proven);
    let all_known = known.iter().all(Option::is_some);
    pool.map(saves, move |player, (state, held)| {
        let read = if all_known { vec![0; hoard.0.len()] } else {
            let state = player.packer.unpack(state)?;
            if only_now_proven { lasting(&mut player.console, &hoard, &state)? } else { hoard.held(&player.console.whole_memory(&state)) }
        };
        Ok(shared(known.iter().enumerate().map(|(k, known)| known.map_or_else(|| read[k], |was| held[was])).collect()))
    })
}

/// The saves in each room.
fn by_room(world: &World) -> BTreeMap<Point, Vec<Id>> {
    let mut rooms: BTreeMap<Point, Vec<Id>> = BTreeMap::new();
    world.archive.saves().for_each(|(id, save)| if let Some(room) = save.place.room() { rooms.entry(room).or_default().push(id) });
    rooms
}

/// Whose copies a dream begins with. Every other one by the door: what they have killed is there again only for who comes in.
fn origins(world: &World, saves: &[Id]) -> Result<Vec<Origin<Packed>>> {
    (0..dreams::ORIGINS).map(|k| if k % 2 == 1 { world.comes_in(saves[k % saves.len()]) } else { world.stands(saves[k / 2 % saves.len()]) }).collect()
}

/// The rooms whose turn it is, the fronts as often as they may be, and as often the ways to goals, with less. A room asked twice begins elsewhere the second time.
/// Something new to lend has the dead ends asked again, not all rooms: nearly all that was new opened nothing, and what did, mostly from there.
fn askings(world: &World, mut saves: BTreeMap<Point, Vec<Id>>, to_lend: &[Thing], dice: &mut Dice) -> Result<Vec<Asked<Packed>>> {
    let may_count = world.may_count();
    let names = dreams::names(&world.dreams, &may_count, |byte| world.tally.counts(byte));
    let rooms: Vec<Point> = saves.keys().copied().collect();
    let beside = world.roads.beside();
    let is_hall = |room| world.rooms.get(&room).and_then(|its| beside.get(its)).is_some_and(|others| others.len() > 1);
    let more_to_lend_since = |room| if is_hall(room) { 0 } else { world.lent.since() };
    let due = dreams::to_ask(&rooms, &world.dreams, |dream, end| world.is_way(end).then(|| world.door(dream, end)), &may_count, more_to_lend_since, world.played());
    let played_in = |room: &Point| world.archive.played.get(room).copied().unwrap_or(0);
    let of_fronts = goals::fronts(world, &rooms).into_iter().flat_map(|room| {
        let (times, frames) = dreams::more_of(room, &world.dreams, played_in(&room));
        repeat_n((room, frames, None), times)
    });
    let of_goals = goals::come_to(world, to_lend).into_iter().filter(|(room, _)| saves.contains_key(room)).flat_map(|(room, coming)| {
        let (times, frames) = dreams::more_with_less(room, &coming, &world.dreams, played_in(&room));
        repeat_n((room, frames, Some(coming)), times)
    });
    let all: Vec<(Point, u64, Option<dreams::Coming>)> = due.into_iter().map(|room| (room, dreams::SHORTEST, None)).chain(of_fronts).chain(of_goals).collect();
    all.into_iter().map(|(room, frames, with_less)| {
        let from = saves.get_mut(&room).expect("a room with saves");
        dice.shuffle(from);
        Ok(Asked { room, origins: origins(world, from)?, names: names.get(&room).cloned().unwrap_or_default(), at: world.played(), frames, with_less, seed: dice.throw() as i64 })
    }).collect()
}

/// Asks them; false: nothing was played.
fn dream(pool: &Pool, whereabouts: Whereabouts, run: &Arc<RwLock<Run>>, dice: &mut Dice) -> Result<bool> {
    let (tasks, never_changed, lasting, things, stood_in, play) = {
        let world = &run.read().expect("a thread died").world;
        let saves = by_room(world);
        let stood_in: FxHashSet<Point> = saves.keys().chain(world.rooms.keys()).copied().collect();
        let things = goals::to_lend(world);
        (askings(world, saves, &things, dice)?, world.tally.never_changed(), world.tally.lasting(), things, stood_in, Learned { hoard: world.archive.hoard.clone(), pushed: world.pushed.clone() })
    };
    if tasks.is_empty() {
        return Ok(false);
    }
    let dreams = pool.map(tasks, move |player, asked| {
        let asked = asked.with_states(|state| player.packer.unpack(state))?;
        let learned = dreams::Learned { never_changed: &never_changed, lasting: &lasting, things: &things, rooms: &stood_in, play: &play };
        dreams::ask(&mut player.console, &mut player.packer, &whereabouts, learned, &asked)
    })?;
    let mut run = run.write().expect("a thread died");
    run.world.dreamt(dreams.clone());
    let played = dreams.iter().any(|dream| dream.frames > 0);
    run.diary.note(Entry::Dreamt(dreams))?;
    Ok(played)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::archive::Entrance;
    use crate::counts::{Entry, Hoard, Kind, Tally};
    use crate::dreams::{Dream, Found, Less, Move, Pushed};
    use crate::fights::Costs;
    use crate::lend::End;
    use crate::roads::{Gave, Holding, Roads, Stand};
    use std::collections::BTreeSet;

    #[test]
    fn threads_go_on_with_what_was_translated_meanwhile() {
        let [core, rom] = ["QUICKNES_CORE", "TINY_ROM"].map(|name| std::path::PathBuf::from(std::env::var_os(name).expect("run in the flake's shell")));
        let folder = tempfile::tempdir_in("/dev/shm").unwrap();
        let game = Game { core, rom, pieces: None };
        let first = game.console().unwrap().now().unwrap();
        let pool = Pool::new(&game, 2, &first).unwrap();
        let interpreted = || -> u64 {
            let first = first.clone();
            let played = pool.each(move |player| {
                player.console.load(&first)?;
                player.console.hold(0, 200);
                player.console.interpreted()
            });
            played.unwrap().iter().flat_map(|one| one.times.values()).map(|&times| u64::from(times)).sum()
        };
        let at_first = interpreted();
        let mut translated = Growth::of(&game.core, &game.rom, &folder.path().join("none.so")).unwrap();
        pool.each(|player| { player.console.hold(0, 200); Ok(()) }).unwrap();
        let changed = (0..6000).any(|_| {
            std::thread::sleep(Duration::from_millis(10));
            translate_on(&pool, &game, &mut translated).unwrap();
            interpreted() < at_first / 2
        });
        assert!(changed);
    }

    /// Six saves in each room, each at a position of its own.
    fn world(rooms: &[Point]) -> World {
        let mut world = World::new(vec![0; 4], &[], 100);
        for (&room, k) in rooms.iter().flat_map(|room| (0..6).map(move |k| (room, k))) {
            let place = Place::Scroll { room, cell: [k, 0], pushed: None };
            let find = Find { held: Vec::new(), length: 1, position: [k, 0], before: None, look: 0, state: Packed::default() };
            world.begin(Save::new(Id(0), place, find), &[0; 4]);
            let door = Entrance { by: Id(k as u64 + 1), position: [10 + k, 0], state: Packed::default() };
            world.archive.all_mut().last().unwrap().1.came_in = Some(door);
        }
        world
    }

    #[test]
    fn known_presses_random_ones_and_hands_get_as_many_tries_wherever_each_is_of_use() {
        let mut world = world(&[[0, 0]]);
        world.pushed = vec![Pushed { room: [0, 0], number: Move::down(0), leaves: vec![(1, 1, 1)], signs: Vec::new(), at: Some(0), from: None }];
        let number = fights::line(&world.pushed[0]).unwrap().0;
        world.archive.rehoard(Hoard(vec![number]), vec![[0].into(); world.archive.len()]);
        world.costs.insert(([0, 0], number), Costs { made_by: [7; 40].into(), ..Costs::default() });
        let mut lesson = Lesson::default();
        let lesson = std::iter::repeat_with(|| lesson.add(&[0; 200], &[Some([1, 0]); 200])).flatten().next().unwrap();
        let hands = Some(Arc::new(Hands::of(lesson).unwrap()));
        let mut dice = Dice::new(&[1]);
        let mut shares = |held: u8, aim: Option<Aim>| {
            let mut save = world.archive.saves().next().unwrap().1.clone();
            save.visit.held = [held].into();
            let mut tries = [0; 3];
            for _ in 0..3000 {
                let (by, number) = by(&world, hands.clone(), &save, &aim, &mut dice);
                assert_eq!(number, (held < 255 && !fills_up(&aim)).then_some(0));
                assert!(!matches!(&by, By::Known(presses) if *presses != [7; 40]));
                tries[by.how() as usize] += 1;
            }
            tries.map(|tries| (tries as f64 / 500.0).round() as u64)
        };
        let aim = |next, sent| Some(Aim { end: [0, 0], next, first: None, sent });
        let to = |next| aim(next, Sent::NextDoor);
        assert_eq!([shares(9, None), shares(9, to(Some([1, 0])))], [[2, 2, 2]; 2]);
        assert_eq!(shares(9, to(None)), [3, 0, 3], "hands don't fight");
        assert_eq!(shares(255, None), [3, 3, 0], "the number is at its end");
        assert_eq!(shares(9, aim(None, Sent::FillsUp)), [6, 0, 0]);
    }

    #[test]
    fn a_room_asked_twice_begins_elsewhere() {
        let (world, mut dice) = (world(&[[0, 0]]), Dice::new(&[1]));
        let orders: BTreeSet<Vec<Point>> = (0..3).map(|_| askings(&world, by_room(&world), &[], &mut dice).unwrap()[0].origins.iter().map(|origin| origin.position).collect()).collect();
        assert_eq!(orders.len(), 3);
    }

    #[test]
    fn the_moment_something_new_is_held_the_dead_ends_are_dreamt_in_again_and_all_other_rooms_wait() {
        let [start, hall, shut_door] = [[0, 0], [1, 0], [2, 0]];
        let mut world = world(&[start, hall, shut_door]);
        world.rooms = [start, hall, shut_door].into_iter().zip(0..).collect();
        for (room, before) in [(1, 0), (2, 1)] {
            world.roads.ended(Stand { room, before: Some(before) }, &Holding::default(), &Gave::new(), &[]);
        }
        world.dreams = [1, 100].iter().flat_map(|&asked_at| [start, hall, shut_door].map(|room| Dream { room, asked_at, ..Dream::default() })).collect();
        (world.frames, world.dreamt) = (1102, 1000);
        world.lent.see(&[], 101);
        assert!(asked_now(&world).is_empty());
        world.lent.see(&[Thing { byte: 1, bits: 1, least: 1 }], 101);
        assert_eq!(asked_now(&world), [start, shut_door], "though no dream ever took it");
        world.roads = Roads::default();
        assert_eq!(asked_now(&world), [start, hall, shut_door], "nobody has left any yet");
    }

    #[test]
    fn a_number_that_can_be_no_fight_is_no_reason_to_dream_in_its_room_again_and_nobody_asks_for_it_by_name() {
        let (clock, health) = (0, 2);
        let asked = |byte| {
            let mut world = world(&[[0, 0]]);
            world.tally = Tally::new(vec![0; 4], &[clock]);
            let found = Found { number: Move::down(byte), marks: vec![(1, 1, 1)], wins: 9, tries: 9, at: None, before: None, began: None };
            world.dreams = [(1, vec![]), (100, vec![found])].map(|(asked_at, found)| Dream { room: [0, 0], asked_at, found, ..Dream::default() }).to_vec();
            world.frames = 101;
            let is_due = !asked_now(&world).is_empty();
            world.frames = 1000;
            let names = askings(&world, by_room(&world), &[], &mut Dice::new(&[1])).unwrap().remove(0).names;
            (is_due, names.into_keys().collect::<Vec<_>>())
        };
        assert_eq!([asked(clock), asked(health)], [(false, vec![]), (true, vec![Move::down(health)])]);
    }

    const TOLD: Point = [4, -3];
    const FRONT: Point = [3, -3];
    const BEHIND: Point = [2, -3];

    fn came(from: Point, to: Point) -> Dream {
        Dream { room: from, asked_at: 129, frames: dreams::SHORTEST, ends: vec![End { room: to, took: Vec::new(), at: 1, through: vec![from] }], ..Dream::default() }
    }

    /// Dec 31, 2026: dreams had told of a room, saves came there, and walked on into the next, of which no dream had. That was asked seven times in vain and not due again for
    /// 1.5 billion frames, while one asking in fifteen shows the way on.
    fn at_the_wall() -> World {
        let mut world = world(&[[7, -3], TOLD, FRONT]);
        world.rooms = [[7, -3], TOLD, FRONT].into_iter().zip(0..).collect();
        let in_vain = [TOLD, FRONT].iter().flat_map(|&room| (1..=7).map(move |k| Dream { room, asked_at: 1 << k, frames: dreams::SHORTEST, ..Dream::default() }));
        world.dreams = repeat_n(came([7, -3], TOLD), 5).chain(in_vain).collect();
        (world.frames, world.archive.played) = (129, [([7, -3], 999), (TOLD, 999), (FRONT, 30)].map(|(room, dreams)| (room, dreams * dreams::SHORTEST)).into_iter().collect());
        world
    }

    fn askings_now(world: &World) -> Vec<Asked<Packed>> {
        askings(world, by_room(world), &[], &mut Dice::new(&[1])).unwrap()
    }

    fn asked_now(world: &World) -> Vec<Point> {
        askings_now(world).iter().map(|asked| asked.room).collect()
    }

    #[test]
    fn while_no_new_room_is_a_goal_ever_more_and_longer_dreams_go_where_she_is_stuck_until_they_took_as_much_as_play_from_there() {
        let mut world = at_the_wall();
        world.archive.played.insert(TOLD, 10 * dreams::SHORTEST);
        let mut lists = Vec::new();
        while let asked @ [_, ..] = &askings_now(&world)[..] {
            lists.push([TOLD, FRONT].map(|room| asked.iter().filter(|asked| asked.room == room).map(|asked| asked.frames / 1000).collect::<Vec<_>>()));
            world.dreams.extend(asked.iter().map(|asked| Dream { room: asked.room, asked_at: 129, frames: asked.frames, ..Dream::default() }));
        }
        assert_eq!(lists, [[vec![59], vec![59, 59]], [vec![], vec![78, 78, 78]], [vec![], vec![106]]]);
    }

    #[test]
    fn where_dreams_came_to_a_goal_they_ask_for_half_of_the_fewest_items_or_of_any_amount_until_that_came_to_nothing_often() {
        let mut world = at_the_wall();
        world.tally.see(&[0, 255, 255, 0]);
        world.archive.hoard = Hoard(vec![Entry { byte: 1, mask: 255, kind: Kind::Item }, Entry { byte: 2, mask: 255, kind: Kind::Proven }]);
        let all: Vec<Thing> = [1, 2, 4].map(|bits| Thing { byte: 1, bits, least: bits }).into_iter().chain([Thing { byte: 2, bits: 255, least: 200 }]).collect();
        let way = |took: &[Thing], at| Dream { ends: vec![End { room: BEHIND, took: took.to_vec(), at, through: vec![FRONT] }], tries: Some(16), ..came(FRONT, BEHIND) };
        let [shots, few] = [30, 100].map(|least| Thing { least, ..all[3] });
        world.dreams.extend([way(&all[..2], 9), way(&[all[1], shots], 1), way(&[all[2], shots], 3), way(&[all[0], all[2]], 1)]);
        let asks = |world: &World| -> Vec<(Vec<Thing>, u64)> {
            let asked = askings(world, by_room(world), &all, &mut Dice::new(&[1])).unwrap().into_iter().map(|asked| (asked.room, asked.with_less.unwrap()));
            asked.map(|(room, coming)| { assert_eq!((room, coming.end), (FRONT, BEHIND)); (coming.took, coming.tries) }).collect()
        };
        assert_eq!(asks(&world), vec![(vec![all[2], all[3]], 4); 6]);
        let in_vain = Dream { less: Some(Less { end: BEHIND, lent: vec![all[3]] }), tries: Some(99), ends: Vec::new(), ..came(FRONT, BEHIND) };
        let with_less = Dream { less: Some(Less { end: BEHIND, lent: vec![all[2], few] }), ..way(&[all[2], few], 5) };
        world.dreams.extend([in_vain.clone(), with_less.clone(), in_vain.clone(), way(&[all[2], all[3]], 1)]);
        assert_eq!(asks(&world), vec![(vec![all[2], few], 3); 5]);
        world.dreams.extend(vec![in_vain; 5]);
        assert_eq!(asks(&world), []);
    }

    #[test]
    fn once_a_new_room_is_a_goal_the_last_one_reached_waits_like_any_other() {
        let mut world = at_the_wall();
        world.dreams.extend(vec![came(FRONT, BEHIND); 2]);
        assert!(asked_now(&world).len() > 1, "two may be luck");
        world.dreams.push(came(FRONT, BEHIND));
        assert!(asked_now(&world).is_empty());
        world.rooms.insert(BEHIND, 3);
        assert!(asked_now(&world).contains(&FRONT), "somebody was there and nobody lives there");
    }

    #[test]
    fn dreams_stand_where_any_save_is_and_come_in_by_any_door() {
        let world = world(&[[0, 0]]);
        let begun = |ids: &[u64]| -> Vec<i64> { origins(&world, &ids.iter().map(|&id| Id(id)).collect::<Vec<_>>()).unwrap().iter().map(|origin| origin.position[0]).collect() };
        let all = begun(&[1, 2, 3, 4, 5, 6]);
        assert_eq!(all.len(), dreams::ORIGINS);
        assert!((0..6).all(|at| all.contains(&at)), "{all:?}");
        assert!(all.iter().skip(1).step_by(2).all(|at| [11, 13, 15].contains(at)), "{all:?}");
        assert_eq!(begun(&[4])[..3], [3, 13, 3]);
    }
}
