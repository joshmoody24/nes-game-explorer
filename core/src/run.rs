//! A run: threads choose saves and play tries from them, round after round; between rounds the run learns what is worth holding, and dreams.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;
use std::fs::File;
use std::io::{BufRead, BufReader};
use std::path::Path;
use std::sync::{Arc, Mutex, RwLock};
use std::time::{Duration, Instant};

use anyhow::{ensure, Context, Result};
use rustc_hash::FxHashSet;
use serde::Deserialize;
use sha2::{Digest, Sha256};

use crate::archive::Save;
use crate::both;
use crate::choice::Choice;
use crate::console::Console;
use crate::counts::{candidates, Held, Hoard, Kind};
use crate::diary::{self, Diary, Entry, Made};
use crate::dice::Dice;
use crate::dreams::{self, Dream, A_PIECE};
use crate::goals::{self, Aim};
use crate::file::{self, Began, Stored};
use crate::game::enter;
use crate::lend::{self, Lending, A_LOOK};
use crate::lines::Id;
use crate::packed::{Packed, Packer};
use crate::place::{sprite_look, Place, Point};
use crate::play::{explore, Find, Learned, Rules, Segment, Start, FRAMES_PER_STEP};
use crate::pool::{Game, Player, Pool};
use crate::starts;
use crate::supplies;
use crate::world::{Beginning, Learnt, Memories, Tried, World};

const CLOCK_FRAMES: u32 = 80_000; // left alone this long, a play clock's bytes show themselves
const FAR: usize = 1 << 24; // px between starts of which nobody knows how they lie to each other
const LENT_TO: usize = 64; // of a room's saves, one a try
const DREAMS: u64 = 2; // so many frames played pay for one dreamt

/// What a run goes by all its life; its file holds them.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Settings {
    pub rules: Rules,
    /// Live saves at most, until it is given more (Limits::saves)
    pub budget: usize,
    /// Lend wins, and go where they do something new (goals.rs)
    pub goals: bool,
}

impl Settings {
    pub fn of(began: &Began) -> Result<Self> {
        serde_json::from_str(&began.settings).context("the run's settings")
    }
}

/// How far to go on this time.
#[derive(Clone)]
pub struct Limits {
    /// Of the run in all
    pub frames: u64,
    pub time: Duration,
    pub threads: usize,
    pub seed: i64,
    /// Live saves at most from now on, no fewer than it could hold; None: as many as before
    pub saves: Option<usize>,
    /// Between two writings of the file: a kill loses as many at most, and those of the round it falls in
    pub chunk: u64,
}

/// A stored run whole again, as go_on begins with it, by as many threads as there are cores.
pub fn read(path: &Path, game: &Game) -> Result<(Began, World)> {
    let stored = Stored::read(path)?;
    let began = stored.began.clone();
    let pool = Pool::new(game, std::thread::available_parallelism()?.get(), &began.first)?;
    let (world, gone) = stored.played(&pool, &Arc::new(Settings::of(&began)?.rules))?;
    if !gone.is_empty() {
        eprintln!("{} saves came out different and are left out", gone.len());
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
    made.extend(stored.world.archive.with_sleepers().map(|(id, save)| (id, (save.at, Some(save.place)))));
    made.retain(|&id, _| stored.world.lines.leg(id).is_ok());
    stored.world.lines.keep(made.keys().copied());
    let pool = Pool::new(game, std::thread::available_parallelism()?.get(), &stored.began.first)?;
    let lines = Arc::new(std::mem::take(&mut stored.world.lines));
    let mut states = lines.states(&pool, &Arc::new(Settings::of(&stored.began)?.rules), made.keys().copied().collect())?;
    stored.world.lines = Arc::into_inner(lines).expect("what the threads were given is free once they told");
    let elsewhere = stored.led_elsewhere(&states)?;
    if !elsewhere.is_empty() {
        eprintln!("{} living saves came out different and are left out", elsewhere.len());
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

/// Writes a new run's file: settings as JSON, and the saves it begins from, starts' or the one where play begins; and says how many.
pub fn begin(path: &Path, settings: &str, game: &Game, starts: Option<&Path>) -> Result<usize> {
    let Settings { rules, budget, .. } = serde_json::from_str(settings).context("the settings")?;
    let mut console = game.console()?;
    let first = enter(&mut console)?;
    let clocks = clocks(&mut console, &starts.map_or_else(|| Ok(first.clone()), starts::first)?)?;
    let mut packer = Packer::new(&first)?;
    let from = starts.map(digest).transpose()?;
    let (learnt, starts): (Option<Learnt>, Box<dyn Iterator<Item = Result<starts::Start>>>) = match starts {
        None => (None, Box::new(std::iter::once(Ok(starts::Start { name: "power-on".into(), state: first.clone(), position: None, held: Vec::new(), length: 0 })))),
        Some(file) => {
            let (learnt, starts) = starts::read(file)?;
            (learnt, Box::new(starts))
        }
    };
    let mut world = World::new(console.whole_memory(&first), &clocks, budget);
    if let Some(learnt) = learnt {
        ensure!(learnt.tally.is_of(console.whole_memory(&first).len()), "what the starts' run had learnt is of another game's memory");
        world.learnt(learnt);
    }
    let mut begun = 0;
    for start in starts {
        let start = start?;
        ensure!(start.state.len() == first.len(), "{}: not a state of this game and core", start.name);
        let (memory, scroll) = (console.whole_memory(&start.state), console.scroll(&start.state));
        let position = start.position.unwrap_or([(begun * FAR) as i64 + scroll[0], scroll[1]]);
        let find = Find {
            held: lasting(&mut console, &rules, &world.archive.hoard, &start.state)?, length: start.length, position, look: sprite_look(&memory),
            state: packer.pack(&start.state)?,
        };
        let place = rules.whereabouts.place(position, scroll, &memory, &world.bosses);
        world.begin(start.presses(&rules.presses)?, Save::new(Id(0), place, find, vec![0; rules.presses.len() - 1]), &memory);
        begun += 1;
    }
    world.forget_the_dead();
    file::begin(path, &Began { rom: digest(&game.rom)?, settings: settings.into(), from, first }, &world)?;
    Ok(begun)
}

/// The bytes that change while nobody plays.
fn clocks(console: &mut Console, state: &[u8]) -> Result<Vec<u32>> {
    console.load(state)?;
    let before = console.whole_memory(state);
    let mut changed = vec![false; before.len()];
    for _ in 0..CLOCK_FRAMES / 1000 {
        console.hold(0, 1000);
        console.whole_memory(&console.now()?).iter().zip(&before).zip(&mut changed).for_each(|((now, before), changed)| *changed |= now != before);
    }
    Ok((0..).zip(changed).filter(|(_, changed)| *changed).map(|(byte, _)| byte).collect())
}

/// What the threads share.
struct Run {
    world: World,
    diary: Diary,
    choice: Mutex<Choice>,
    /// Of its file, in bytes
    size: u64,
    began: Instant,
    /// Frames when it began, and when it last said how it goes
    at_first: u64,
    said: Instant,
}

impl Run {
    fn line(&self) -> String {
        let World { archive, frames, dreamt, tries, tries_for_goals, made, bosses, .. } = &self.world;
        let items: Vec<String> = archive.hoard.items().map(|entry| format!("{}&{}", entry.byte, entry.mask)).collect();
        let some_hold = |saves: &mut dyn Iterator<Item = (Id, &Save)>| {
            let mut most = vec![0; archive.hoard.0.len()];
            saves.for_each(|(_, save)| most.iter_mut().zip(&save.visit.held).for_each(|(most, &held)| *most |= held));
            archive.hoard.of(Kind::Item).filter(|&k| most[k] > 0).count()
        };
        let (held, held_awake) = (some_hold(&mut archive.with_sleepers()), some_hold(&mut archive.saves()));
        let supplies: Vec<u32> = archive.hoard.of(Kind::Proven).map(|k| archive.hoard.0[k].byte).collect();
        let bosses: Vec<String> = bosses.iter().map(|boss| format!("{},{}: {}", boss.room[0], boss.room[1], boss.health)).collect();
        let choice = self.choice.lock().expect("a thread died");
        let goals = goals::told(&self.world, &choice.lost);
        let [lent, numbers, both] = spent(&self.world).map(|frames| frames as f64 / 1e6);
        format!(
            "{:.0} s, {:.2}M frames ({:.0}K a second), {:.2}M dreamt ({lent:.2} lending, {numbers:.2} numbers, {both:.2} both), {tries} tries, {tries_for_goals} toward goals, {made} saves made, {} live awake, {} asleep, {} places, {} rooms, {held} items held, {held_awake} of them by who is awake, items {items:?}, supplies {supplies:?}, {} unsure, {} bosses named {bosses:?} on {} of the places, goals {goals:?}, {:.1} s spent on who goes, file {:.1} MB",
            self.began.elapsed().as_secs_f64(),
            *frames as f64 / 1e6,
            (frames - self.at_first) as f64 / 1e3 / self.began.elapsed().as_secs_f64(),
            *dreamt as f64 / 1e6,
            archive.len(),
            archive.asleep(),
            archive.places(),
            archive.played.len(),
            archive.hoard.of(Kind::Unsure).count(),
            bosses.len(),
            archive.split_by_bosses(),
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
}

/// What a round's threads work with.
struct Round {
    run: Arc<RwLock<Run>>,
    rules: Arc<Rules>,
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
        let (id, aim) = run.choice.lock().expect("a thread died").pick(&run.world, &mut player.dice);
        let save = run.world.save(id)?.clone();
        drop(run);
        let state = player.packer.unpack(&save.state)?;
        let start = Start { place: save.place, position: save.position, style: Some(save.style.clone()), length: save.visit.length, state };
        Ok(Some((Chosen { id, save, aim }, start)))
    }

    fn play(&self, player: &mut Player) -> Result<()> {
        player.experience.new_round();
        while let Some((chosen, start)) = self.start(player)? {
            let segment = explore(&mut player.console, &self.rules, &mut player.experience, &self.learned, &start, &mut player.dice)?;
            self.take(player, chosen, &start, segment)?;
        }
        Ok(())
    }

    /// Whether the archive wants a save is asked before the work of packing, and again when nobody else can add.
    fn take(&self, player: &mut Player, Chosen { id, save: from, aim }: Chosen, start: &Start, segment: Segment) -> Result<()> {
        let Segment { finds, frames, style, way, acquired, in_play, came, won, presses } = segment;
        let mut wanted: Vec<(Place, Find<Vec<u8>>)> = {
            let archive = &self.run.read().expect("a thread died").world.archive;
            let finds = finds.into_iter().flat_map(|(place, finds)| finds.into_iter().map(move |find| (place, find)));
            finds.filter(|(place, find)| archive.wants(place, &find.visit())).collect()
        };
        // As they were made: once a find replaced the start, the start has no more merit of those after it.
        wanted.sort_by_key(|(_, find)| find.length);
        let mut memories = Memories { before: if wanted.is_empty() { Vec::new() } else { player.console.whole_memory(&start.state) }, now: Vec::new() };
        let packed = wanted.into_iter().map(|(place, find)| {
            let now = player.console.whole_memory(&find.state);
            Ok((Save::new(id, place, find.with(|state| player.packer.pack(&state))?, style.clone()), now))
        }).collect::<Result<Vec<_>>>()?;
        let mut run = self.run.write().expect("a thread died");
        // Before its saves: one that replaces the start takes over the start's tries, this one among them.
        run.world.tried(Tried { start: id, held: from.visit.held.clone(), for_a_goal: aim.is_some(), frames, acquired, in_play, came: came.clone(), won });
        let mut saves = Vec::new();
        for (save, now) in packed {
            if run.world.archive.wants(&save.place, &save.visit) {
                memories.now = now;
                let (place, steps) = (save.place, (save.visit.length - start.length) as usize);
                let made = run.world.found(&from, presses[..steps].to_vec(), save, &memories);
                if let Some(id) = made {
                    run.choice.get_mut().expect("a thread died").found(id);
                }
                saves.extend(made.map(|id| Made { id, place, steps }));
            }
        }
        let steps = saves.iter().map(|save| save.steps).max().unwrap_or(0);
        run.diary.note(Entry::Tried { start: id, way, aim, frames, came, presses: presses[..steps].to_vec(), saves })?;
        if run.said.elapsed() > Duration::from_secs(60) {
            run.said = Instant::now();
            println!("{}", run.line());
        }
        Ok(())
    }
}

fn is_done(run: &Run, limits: &Limits) -> bool {
    run.world.frames >= limits.frames || run.world.beaten.is_some() || run.began.elapsed() >= limits.time
}

/// Plays the run in path until it is beaten or past its limits, from where its file was last written.
pub fn go_on(path: &Path, game: &Game, limits: &Limits) -> Result<World> {
    let resumed = Instant::now();
    let (mut file, mut stored) = file::Held::open(path)?;
    if let Some(saves) = limits.saves {
        stored.world.archive.give_room(saves)?;
    }
    let Settings { rules, goals, .. } = Settings::of(&stored.began)?;
    ensure!(stored.began.rom == digest(&game.rom)?, "{} is a run of another ROM", path.display());
    let rules = Arc::new(rules);
    let pool = Pool::new(game, limits.threads, &stored.began.first)?;
    let (world, gone) = stored.played(&pool, &rules)?;
    println!("{} live saves played again in {:.1} s, {} came out different and went", world.archive.with_sleepers().count() + gone.len(), resumed.elapsed().as_secs_f64(), gone.len());
    let at_first = world.frames;
    if !gone.is_empty() {
        let some: Vec<u64> = gone.iter().take(10).map(|id| id.0).collect();
        println!("among them {some:?}; the file with them: {:?}", file.set_aside(at_first));
    }
    let run = Arc::new(RwLock::new(Run { world, diary: Diary::open(path, at_first)?, choice: Mutex::new(Choice::new(limits.threads)), size: file.size, began: Instant::now(), at_first, said: Instant::now() }));
    let mut dice = begin_anew(&pool, limits.seed, at_first)?;
    let mut written = at_first;
    loop {
        let round = {
            let run_now = run.read().expect("a thread died");
            run_now.choice.lock().expect("a thread died").new_round(&run_now.world);
            let learned = Learned { hoard: run_now.world.archive.hoard.clone(), bosses: run_now.world.bosses.clone() };
            Round { run: run.clone(), rules: rules.clone(), learned, limits: limits.clone() }
        };
        pool.each(move |player| round.play(player))?;
        if is_done(&run.read().expect("a thread died"), limits) {
            break;
        }
        learn(&pool, &rules, &run, &mut dice)?;
        dream(&pool, &rules, goals, &run, &mut dice)?;
        let frames = run.read().expect("a thread died").world.frames;
        if frames - written >= limits.chunk {
            write(&mut file, &run)?;
            written = frames;
            run.read().expect("a thread died").choice.lock().expect("a thread died").begin_anew();
            dice = begin_anew(&pool, limits.seed, frames)?;
        }
    }
    write(&mut file, &run)?;
    println!("{}", run.read().expect("a thread died").line());
    let run = Arc::into_inner(run).expect("what the threads were given is free once they told").into_inner();
    Ok(run.expect("a thread died").world)
}

/// New dice for all, by the seed and how far the run is.
fn begin_anew(pool: &Pool, seed: i64, frames: u64) -> Result<Dice> {
    pool.begin_anew([seed, frames as i64])?;
    Ok(Dice::new(&[seed, -1, frames as i64]))
}

/// No try may be at play.
fn write(file: &mut file::Held, run: &RwLock<Run>) -> Result<()> {
    let mut run = run.write().expect("a thread died");
    let frames = run.world.frames;
    if let Err(error) = run.diary.end_block(frames) {
        println!("the diary can't be written and won't tell of this stretch, the run goes on: {error:#}");
    }
    run.world.forget_the_dead();
    file.write(&run.world)?;
    run.size = file.size;
    Ok(())
}

/// Learns anew what is worth holding, and reads from every save how much of it that has.
fn learn(pool: &Pool, rules: &Arc<Rules>, run: &Arc<RwLock<Run>>, dice: &mut Dice) -> Result<()> {
    let (hoard, evidence, old) = {
        let run = run.read().expect("a thread died");
        let World { tally, pickups, archive, evidence, made, .. } = &run.world;
        let bosses = run.world.standing_bosses();
        let asked = candidates(tally, pickups, &bosses, &evidence.proven());
        let mut evidence = evidence.clone();
        for (byte, answers) in supplies::ask(pool, rules, &run.world, &evidence.due(&asked, *made), dice)? {
            evidence.add(byte, &answers, *made);
        }
        (run.world.worth_holding(&evidence), evidence, archive.hoard.clone())
    };
    let anew = (hoard != old).then(|| held_anew(pool, rules, run, &old, &hoard).map(|held| (hoard, held))).transpose()?;
    run.write().expect("a thread died").world.judged(evidence, anew);
    Ok(())
}

/// What state holds of hoard; of a proven supply only what lasts counts: a dying save can hold any amount for a moment.
fn lasting(console: &mut Console, rules: &Rules, hoard: &Hoard, state: &[u8]) -> Result<Held> {
    let mut held = hoard.held(&console.whole_memory(state));
    if hoard.of(Kind::Proven).next().is_some() {
        console.load(state)?;
        console.hold(0, rules.patience.settle_steps * FRAMES_PER_STEP);
        let settled = hoard.held(&console.whole_memory(&console.now()?));
        hoard.of(Kind::Proven).for_each(|k| held[k] = held[k].min(settled[k]));
    }
    Ok(held)
}

/// What each of the archive's compared saves holds of hoard. What it holds of old's entries is known, but not of a supply only now proven (lasting).
/// Nobody knows what else a pruned save held: it counts as nothing, so who comes there with it is news.
fn held_anew(pool: &Pool, rules: &Arc<Rules>, run: &RwLock<Run>, old: &Hoard, hoard: &Hoard) -> Result<Vec<Held>> {
    let compared: Vec<(Option<Packed>, Held)> = {
        let archive = &run.read().expect("a thread died").world.archive;
        archive.compared().into_iter().map(|(id, visit)| (archive.find(id).map(|save| save.state.clone()), visit.held.clone())).collect()
    };
    let known: Vec<Option<usize>> = hoard.0.iter().map(|entry| {
        old.position(entry.byte, entry.mask).filter(|&k| entry.kind != Kind::Proven || old.0[k].kind == Kind::Proven)
    }).collect();
    let (hoard, rules) = (hoard.clone(), rules.clone());
    let only_now_proven = known.iter().zip(&hoard.0).any(|(known, entry)| known.is_none() && entry.kind == Kind::Proven);
    let all_known = known.iter().all(Option::is_some);
    pool.map(compared, move |player, (state, held)| {
        let read = match state {
            Some(state) if !all_known => {
                let state = player.packer.unpack(state)?;
                if only_now_proven { lasting(&mut player.console, &rules, &hoard, &state)? } else { hoard.held(&player.console.whole_memory(&state)) }
            }
            _ => vec![0; hoard.0.len()],
        };
        Ok(known.iter().enumerate().map(|(k, known)| known.map_or_else(|| read[k], |was| held[was])).collect())
    })
}

/// Frames that play has paid for and no dream has spent.
fn to_dream(world: &World) -> u64 {
    ((world.frames - world.dreamt) / DREAMS).saturating_sub(world.dreamt)
}

/// Some of the saves in each room, by dice.
fn by_room(world: &World, dice: &mut Dice) -> BTreeMap<Point, Vec<Id>> {
    let mut rooms: BTreeMap<Point, Vec<Id>> = BTreeMap::new();
    world.archive.saves().for_each(|(id, save)| if let Some(room) = save.place.room() { rooms.entry(room).or_default().push(id) });
    for saves in rooms.values_mut() {
        dice.shuffle(saves);
        saves.truncate(LENT_TO);
    }
    rooms
}

/// What a room is asked in throwaway copies.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Question {
    /// What she would do that the run never saw if she held more (lend.rs); looks: only a few tries
    Lent { looks: bool },
    /// What would change for good if some number's move went on (dreams.rs)
    Number,
    /// The two in one (both.rs)
    Both,
}

/// Frames spent by each question, in the order of Question.
fn spent(world: &World) -> [u64; 3] {
    let dreams = |both| world.dreams.iter().filter(|dream| dream.both == both).map(|dream| dream.frames).sum();
    [world.lendings.iter().map(|lending| lending.frames).sum(), dreams(false), dreams(true)]
}

/// Which rooms to ask what for so many frames. The question on which the fewest frames were spent is next, so that in the end the run itself tells which finds
/// most; each has its own rule for the room. Without goals nobody could go where lending leads.
fn to_ask(world: &World, goals: bool, rooms: &[Point], frames: u64, dice: &mut Dice) -> Vec<(Point, Question)> {
    let [spent_lending, spent_on_numbers, spent_both] = spent(world);
    let dreams = |both, spent| {
        let next = dreams::least_dreamt(rooms.to_vec(), world.dreams.iter().filter(|dream| dream.both == both), &world.archive.played);
        let asked = next.into_iter().map(|room| (room, if both { Question::Both } else { Question::Number }, A_PIECE)).collect::<Vec<_>>();
        (spent, asked.into_iter().peekable())
    };
    let lent = |spent| {
        let next = goals::to_ask(world, rooms, frames).into_iter();
        let asked = next.map(|(room, looks)| (room, Question::Lent { looks }, if looks { A_LOOK } else { A_PIECE })).collect::<Vec<_>>();
        (spent, asked.into_iter().peekable())
    };
    let mut arms = if goals { vec![lent(spent_lending), dreams(false, spent_on_numbers), dreams(true, spent_both)] } else { vec![dreams(false, spent_on_numbers)] };
    let (mut asked, mut left) = (Vec::new(), frames);
    loop {
        dice.shuffle(&mut arms); // who is first of those with as many
        let waiting = arms.iter_mut().filter_map(|(spent, next)| next.peek().is_some().then_some((spent, next)));
        let Some((spent, next)) = waiting.min_by_key(|(spent, _)| **spent) else { return asked };
        let Some((room, question, price)) = next.next_if(|(_, _, price)| *price <= left) else { return asked };
        (*spent, left) = (*spent + price, left - price);
        asked.push((room, question));
    }
}

enum Answer {
    Lent(Lending),
    Dreamt(Dream),
}

/// Asks as many rooms as play has paid for.
fn dream(pool: &Pool, rules: &Arc<Rules>, goals: bool, run: &Arc<RwLock<Run>>, dice: &mut Dice) -> Result<()> {
    let (tasks, lasting, things, stood_in) = {
        let world = &run.read().expect("a thread died").world;
        let saves = by_room(world, dice);
        let rooms: Vec<Point> = saves.keys().copied().collect();
        let asked = to_ask(world, goals, &rooms, to_dream(world), dice);
        let tasks: Vec<(Point, Question, Vec<Beginning>, i64)> = asked.into_iter().map(|(room, question)| {
            // Every other one by the door: a boss they have killed is there again only for who comes in
            let by_the_door = |k: usize| k % 2 == 1 && !matches!(question, Question::Lent { .. });
            let origins = saves[&room].iter().enumerate().map(|(k, &id)| if by_the_door(k) { world.comes_in(id) } else { world.stands(id) }).collect::<Result<_>>()?;
            Ok((room, question, origins, dice.throw() as i64))
        }).collect::<Result<_>>()?;
        let stood_in: FxHashSet<Point> = rooms.into_iter().chain(world.rooms.keys().copied()).collect();
        (tasks, world.tally.lasting(), goals::to_lend(world), stood_in)
    };
    if tasks.is_empty() {
        return Ok(());
    }
    let (rules, shared) = (rules.clone(), run.clone());
    let answers = pool.map(tasks, move |player, &(room, question, ref saves, seed)| {
        let origins = saves.iter().map(|save| player.origin(&rules, save)).collect::<Result<_>>()?;
        let asked = dreams::Asked { room, origins };
        let world = &shared.read().expect("a thread died").world;
        let learned = dreams::Learned { known: &world.known, lasting: &lasting, things: &things, bosses: &world.bosses };
        let console = &mut player.console;
        Ok(match question {
            Question::Lent { looks } => Answer::Lent(lend::lend(console, &rules, &world.known, &stood_in, &things, &goals::doubted(world, room, &things), &asked, looks, A_PIECE, seed)),
            Question::Number => Answer::Dreamt(dreams::ask(console, &rules, learned, &asked, A_PIECE, seed)),
            Question::Both => Answer::Dreamt(both::ask(console, &rules, learned, &stood_in, &asked, A_PIECE, seed)),
        })
    })?;
    let (mut lendings, mut dreams) = (Vec::new(), Vec::new());
    for answer in answers {
        match answer {
            Answer::Lent(lending) => lendings.push(lending),
            Answer::Dreamt(dream) => dreams.push(dream),
        }
    }
    let mut run = run.write().expect("a thread died");
    if !lendings.is_empty() {
        run.world.lent(lendings.clone());
        run.diary.note(Entry::Lent(lendings))?;
    }
    if dreams.is_empty() {
        return Ok(());
    }
    run.world.dreamt(dreams.clone());
    run.diary.note(Entry::Dreamt(dreams))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// What is asked for so many frames, by who was asked before, in a world of two rooms where nothing was ever left.
    fn asked(goals: bool, dreams: &[(Point, bool, u64)], frames: u64, seed: i64) -> Vec<(Point, Question)> {
        let mut world = World::new(Vec::new(), &[], 1);
        world.dreams = dreams.iter().map(|&(room, both, frames)| Dream { room, both, frames, ..Dream::default() }).collect();
        world.archive.played.extend([([0, 0], 2), ([1, 0], 1)]);
        to_ask(&world, goals, &[[0, 0], [1, 0]], frames, &mut Dice::new(&[seed]))
    }

    #[test]
    fn who_had_the_fewest_frames_asks_next_and_ties_fall_by_dice() {
        let first: Vec<Question> = (0..20).map(|seed| asked(true, &[], A_PIECE, seed)[0].1).collect();
        assert!([Question::Lent { looks: true }, Question::Number, Question::Both].iter().all(|question| first.contains(question)), "{first:?}");
        let behind = |both: bool| asked(true, &[([0, 0], !both, 9 * A_PIECE), ([1, 0], both, 1)], A_PIECE + 2 * A_LOOK, 1);
        for (both, question) in [(true, Question::Both), (false, Question::Number)] {
            assert_eq!(behind(both), [([0, 0], Question::Lent { looks: true }), ([0, 0], question), ([1, 0], Question::Lent { looks: true })]);
        }
    }

    #[test]
    fn each_question_has_its_own_turn_of_the_rooms_and_none_costs_more_than_is_paid() {
        assert!(asked(false, &[], A_PIECE - 1, 1).is_empty());
        assert_eq!(asked(false, &[([0, 0], false, 5), ([1, 0], true, 5)], 9 * A_PIECE, 1), [([1, 0], Question::Number), ([0, 0], Question::Number)], "without goals only this one");
    }

    #[test]
    fn two_frames_played_pay_for_one_dreamt() {
        let mut world = World::new(Vec::new(), &[], 1);
        let mut left = |played, dreamt| {
            (world.frames, world.dreamt) = (played + dreamt, dreamt);
            to_dream(&world)
        };
        assert_eq!([left(300, 0), left(300, 100), left(300, 150), left(300, 200)], [150, 50, 0, 0]);
    }
}
