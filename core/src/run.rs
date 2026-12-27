//! A run: threads choose saves and play tries from them, round after round; between rounds the run learns what is worth holding, and dreams.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;
use std::fs::File;
use std::io::{BufRead, BufReader};
use std::ops::Range;
use std::path::Path;
use std::sync::{Arc, Mutex, RwLock};
use std::time::{Duration, Instant};

use anyhow::{ensure, Context, Result};
use rustc_hash::FxHashSet;
use serde::Deserialize;
use sha2::{Digest, Sha256};

use crate::both;
use crate::choice::Choice;
use crate::console::{memory_in, Console};
use crate::counts::{candidates, Held, Hoard, Kind};
use crate::dice::Dice;
use crate::dreams::{self, Dream, A_PIECE};
use crate::goals;
use crate::game::enter;
use crate::keep::Visit;
use crate::lend::{self, Lending, A_LOOK};
use crate::log::{Began, Id, Learnt, Log, Packed, Packer, Reader, Record, SaveRecord, Tried, FORMAT};
use crate::place::{sprite_look, Point};
use crate::play::{explore, Find, Learned, Rules, Segment, Start, FRAMES_PER_STEP};
use crate::pool::{Game, Player, Pool};
use crate::starts;
use crate::supplies;
use crate::world::{Memories, World};

const CLOCK_FRAMES: u32 = 80_000; // left alone this long, a play clock's bytes show themselves
const FAR: usize = 1 << 24; // px between starts of which nobody knows how they lie to each other
const READ_TOGETHER: usize = 4096; // records of a file, 20 KB of memory each
const LENT_TO: usize = 64; // of a room's saves, one a try
const DREAMS: u64 = 2; // so many frames played pay for one dreamt

/// What a run goes by all its life; its log holds them.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Settings {
    pub rules: Rules,
    /// Live saves at most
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
}

/// What a log tells.
pub struct Told {
    pub world: World,
    pub settings: Settings,
    pub rom: String,
    /// The state where play begins
    pub first: Vec<u8>,
    /// Where the file's whole records end
    pub whole: u64,
}

impl Told {
    /// console: any of the run's game.
    pub fn by(log: &Reader, console: &Console) -> Result<Self> {
        Self::seen_by(log, console, |_, _| ())
    }

    /// saw is given each save ever made: the frames played by then, and its memory.
    pub fn seen_by(log: &Reader, console: &Console, mut saw: impl FnMut(u64, &[u8])) -> Result<Self> {
        let began = log.began()?;
        let settings = Settings::of(&began)?;
        let Began { rom, clocks, first, .. } = began;
        let mut world = World::new(console.whole_memory(&first), &clocks, settings.budget);
        let pieces = console.memory_pieces();
        let mut waiting = Vec::new();
        let mut take = |records: &mut Vec<(Id, Record)>| {
            let memories = memories(log, &first, &pieces, records)?;
            records.drain(..).zip(memories).try_for_each(|((id, record), memories)| {
                memories.iter().for_each(|memories| saw(world.frames, &memories.now));
                world.take(id, record, memories)
            })
        };
        let whole = log.replay(|id, record| {
            waiting.push((id, record));
            if waiting.len() < READ_TOGETHER { Ok(()) } else { take(&mut waiting) }
        })?;
        take(&mut waiting)?;
        Ok(Told { world, settings, rom, first, whole })
    }
}

/// Of each record that is a save's, unpacked by as many threads as there are cores: that is most of the work of reading a file.
fn memories(log: &Reader, first: &[u8], pieces: &[Range<usize>; 2], records: &[(Id, Record)]) -> Result<Vec<Option<Memories>>> {
    let of_some = |records: &[(Id, Record)]| {
        let mut packer = Packer::new(first)?;
        // A try's finds come one after another, so the start's memory is wanted again.
        let mut before = (Id(0), Vec::new());
        records.iter().map(|(_, record)| {
            let Record::Save(save) = record else { return Ok(None) };
            if save.parent != before.0 {
                let memory = if save.parent == Id(0) { Vec::new() } else { memory_in(pieces, &packer.unpack(log, &log.save(save.parent)?.state)?) };
                before = (save.parent, memory);
            }
            Ok(Some(Memories { before: before.1.clone(), now: memory_in(pieces, &packer.unpack(log, &save.state)?) }))
        }).collect::<Result<Vec<_>>>()
    };
    let threads = std::thread::available_parallelism()?.get();
    std::thread::scope(|scope| {
        let parts: Vec<_> = records.chunks(records.len().div_ceil(threads).max(1)).map(|part| scope.spawn(move || of_some(part))).collect();
        parts.into_iter().map(|part| part.join().expect("a thread died")).collect::<Result<Vec<_>>>()
    }).map(|parts| parts.into_iter().flatten().collect())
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

/// Writes a new run's first records: settings as JSON, and the saves it begins from, starts' or the one where play begins; and says how many.
pub fn begin(path: &Path, settings: &str, game: &Game, starts: Option<&Path>) -> Result<usize> {
    let Settings { rules, budget, .. } = serde_json::from_str(settings).context("the settings")?;
    let mut console = game.console()?;
    let first = enter(&mut console)?;
    let clocks = clocks(&mut console, &starts.map_or_else(|| Ok(first.clone()), starts::first)?)?;
    let mut packer = Packer::new(&first)?;
    let unfinished = path.with_extension("begun");
    // A begin killed at its very end leaves this as a second name of the run it began: emptied, it would take that run along.
    if unfinished.exists() {
        std::fs::remove_file(&unfinished)?;
    }
    let (mut log, reader) = Log::open(&unfinished, |reader| Ok((0, reader.clone())))?;
    let from = starts.map(digest).transpose()?;
    let (learnt, starts): (Option<Learnt>, Box<dyn Iterator<Item = Result<starts::Start>>>) = match starts {
        None => (None, Box::new(std::iter::once(Ok(starts::Start { name: "power-on".into(), state: first.clone(), position: None, held: Vec::new(), length: 0 })))),
        Some(file) => {
            let (learnt, starts) = starts::read(file)?;
            (learnt, Box::new(starts))
        }
    };
    // Under its own name only once it is whole: a run begun by half would be gone on with.
    let mut world = World::new(console.whole_memory(&first), &clocks, budget);
    let began = Began { format: FORMAT, rom: digest(&game.rom)?, settings: settings.into(), from, clocks, first: first.clone() };
    log.append(&Record::Began(began))?;
    if let Some(learnt) = learnt {
        ensure!(learnt.tally.is_of(console.whole_memory(&first).len()), "what the starts' run had learnt is of another game's memory");
        let learnt = Record::Learnt(learnt);
        world.take(log.append(&learnt)?, learnt, None)?;
    }
    let mut begun = 0;
    for start in starts {
        let start = start?;
        ensure!(start.state.len() == first.len(), "{}: not a state of this game and core", start.name);
        let (memory, scroll) = (console.whole_memory(&start.state), console.scroll(&start.state));
        let position = start.position.unwrap_or([(begun * FAR) as i64 + scroll[0], scroll[1]]);
        log.append(&Record::Save(SaveRecord {
            parent: Id(0),
            presses: start.presses(&rules.presses)?,
            length: start.length,
            place: rules.whereabouts.place(position, scroll, &memory, &world.bosses),
            position,
            look: sprite_look(&memory),
            held: lasting(&mut console, &rules, &world.archive.hoard, &start.state)?,
            style: vec![0; rules.presses.len() - 1],
            state: packer.pack(&reader, None, &start.state)?,
        }))?;
        log.flush()?;
        begun += 1;
    }
    log.flush()?;
    std::fs::hard_link(&unfinished, path).with_context(|| format!("{} is there already", path.display()))?;
    std::fs::remove_file(unfinished)?;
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
    log: Log,
    began: Instant,
    /// Frames when it began, and when it last said how it goes
    at_first: u64,
    said: Instant,
}

impl Run {
    fn take(&mut self, record: Record, memories: Option<Memories>) -> Result<()> {
        let id = self.log.append(&record)?;
        self.world.take(id, record, memories)
    }

    /// A record of no save.
    fn note(&mut self, record: Record) -> Result<()> {
        self.take(record, None)?;
        self.log.flush()
    }

    fn line(&self) -> String {
        let World { archive, frames, dreamt, tries, tries_for_goals, made, bosses, .. } = &self.world;
        let items: Vec<String> = archive.hoard.items().map(|entry| format!("{}&{}", entry.byte, entry.mask)).collect();
        let held = archive.hoard.of(Kind::Item).filter(|&k| archive.saves().any(|(_, save)| save.visit.held[k] > 0)).count();
        let supplies: Vec<u32> = archive.hoard.of(Kind::Proven).map(|k| archive.hoard.0[k].byte).collect();
        let bosses: Vec<String> = bosses.iter().map(|boss| format!("{},{}:{}", boss.room[0], boss.room[1], boss.health)).collect();
        let goals = goals::told(&self.world);
        let [lent, low, both] = spent(&self.world).map(|frames| frames as f64 / 1e6);
        format!(
            "{:.0} s, {:.2}M frames ({:.0}K a second), {:.2}M dreamt ({lent:.2} lending, {low:.2} low, {both:.2} both), {tries} tries, {tries_for_goals} toward goals, {made} saves made, {} live, {} places, {} rooms, {held} items held, items {items:?}, supplies {supplies:?}, {} unsure, {} bosses named {bosses:?} on {} of the places, goals {goals:?}, log {:.1} MB",
            self.began.elapsed().as_secs_f64(),
            *frames as f64 / 1e6,
            (frames - self.at_first) as f64 / 1e3 / self.began.elapsed().as_secs_f64(),
            *dreamt as f64 / 1e6,
            archive.len(),
            archive.places(),
            archive.played.len(),
            archive.hoard.of(Kind::Unsure).count(),
            bosses.len(),
            archive.split_by_bosses(),
            self.log.size() as f64 / 1e6
        )
    }
}

/// A save to try from.
struct Chosen {
    id: Id,
    held: Held,
    for_a_goal: bool,
}

/// What a round's threads work with.
struct Round {
    run: Arc<RwLock<Run>>,
    choice: Mutex<Choice>,
    rules: Arc<Rules>,
    learned: Learned,
    log: Reader,
    limits: Limits,
}

impl Round {
    fn is_over(&self, run: &Run) -> bool {
        run.world.learns_next() || is_done(run, &self.limits)
    }

    /// Choice and archive under one lock at a time: the choice is made, then the save is read from the file.
    fn start(&self, player: &mut Player) -> Result<Option<(Chosen, Start)>> {
        let run = self.run.read().expect("a thread died");
        if self.is_over(&run) {
            return Ok(None);
        }
        let (id, for_a_goal) = self.choice.lock().expect("a thread died").pick(&run.world, &mut player.dice);
        let save = run.world.save(id)?;
        let chosen = Chosen { id, held: save.visit.held.clone(), for_a_goal };
        let mut start = Start { place: save.place, position: save.position, style: Some(save.style.clone()), length: save.visit.length, state: Vec::new() };
        drop(run);
        start.state = player.state(&self.log, id)?;
        Ok(Some((chosen, start)))
    }

    fn play(&self, player: &mut Player) -> Result<()> {
        player.experience.new_round();
        while let Some((chosen, start)) = self.start(player)? {
            let known = |place: &_| self.run.read().expect("a thread died").world.archive.visits(place);
            let segment = explore(&mut player.console, &self.rules, known, &mut player.experience, &self.learned, &start, &mut player.dice)?;
            self.take(player, chosen, &start, segment)?;
        }
        Ok(())
    }

    /// The file gets only what the archive keeps, and the end of who got lost: asked before the work of packing, and again when nobody else can add.
    fn take(&self, player: &mut Player, chosen: Chosen, start: &Start, segment: Segment) -> Result<()> {
        let Segment { finds, frames, style, way: _, acquired, in_play, came, presses } = segment;
        let wanted: Vec<(SaveRecord, Vec<u8>)> = {
            let archive = &self.run.read().expect("a thread died").world.archive;
            finds.into_iter().flat_map(|(place, finds)| finds.into_iter().map(move |find| (place, find))).filter_map(|(place, Find { held, length, position, look, state })| {
                let visit = Visit { held, length };
                archive.wants(&place, &visit).then(|| {
                    let presses = presses[..(length - start.length) as usize].to_vec();
                    (SaveRecord { parent: chosen.id, presses, length, place, position, look, held: visit.held, style: style.clone(), state: Packed::default() }, state)
                })
            }).collect()
        };
        let key = if wanted.is_empty() { None } else { self.log.key(chosen.id)? };
        let before = if wanted.is_empty() { Vec::new() } else { player.console.whole_memory(&start.state) };
        let packed = wanted.into_iter().map(|(record, state)| {
            Ok((SaveRecord { state: player.packer.pack(&self.log, key, &state)?, ..record }, player.console.whole_memory(&state)))
        }).collect::<Result<Vec<_>>>()?;
        let mut run = self.run.write().expect("a thread died");
        // Before its saves: one that replaces the start takes over the start's tries, this one among them.
        let (new_rooms, came) = run.world.numbered(came);
        run.take(Record::Tried(Tried { start: chosen.id, held: chosen.held, for_a_goal: chosen.for_a_goal, frames, acquired, in_play, new_rooms, came }), None)?;
        for (record, now) in packed {
            if run.world.archive.wants(&record.place, &Visit { held: record.held.clone(), length: record.length }) {
                run.take(Record::Save(record), Some(Memories { before: before.clone(), now }))?;
            }
        }
        run.log.flush()?;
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

/// Plays the run in path until it is beaten or past its limits, from where its file ends.
pub fn go_on(path: &Path, game: &Game, limits: &Limits) -> Result<World> {
    let resumed = Instant::now();
    let (written, (log, Told { world, settings, first, .. })) = Log::open(path, |log| {
        let told = Told::by(log, &game.console()?)?;
        ensure!(told.rom == digest(&game.rom)?, "{} is a run of another ROM", path.display());
        Ok((told.whole, (log.clone(), told)))
    })?;
    println!("{} live saves read in {:.1} s", world.archive.len(), resumed.elapsed().as_secs_f64());
    let pool = Pool::new(game, limits.threads, &first, [limits.seed, world.frames as i64])?;
    let mut dice = Dice::new(&[limits.seed, -1, world.frames as i64]);
    let rules = Arc::new(settings.rules);
    let at_first = world.frames;
    let run = Arc::new(RwLock::new(Run { world, log: written, began: Instant::now(), at_first, said: Instant::now() }));
    loop {
        let round = {
            let run_now = run.read().expect("a thread died");
            let learned = Learned { hoard: run_now.world.archive.hoard.clone(), bosses: run_now.world.bosses.clone() };
            Round { run: run.clone(), choice: Mutex::default(), rules: rules.clone(), learned, log: log.clone(), limits: limits.clone() }
        };
        pool.each(move |player| round.play(player))?;
        if is_done(&run.read().expect("a thread died"), limits) {
            break;
        }
        learn(&pool, &rules, &log, &run, &mut dice)?;
        dream(&pool, &rules, settings.goals, &log, &run, &mut dice)?;
    }
    println!("{}", run.read().expect("a thread died").line());
    let run = Arc::into_inner(run).expect("what the threads were given is free once they told").into_inner();
    Ok(run.expect("a thread died").world)
}

/// Learns anew what is worth holding, and reads from every save how much of it that has.
fn learn(pool: &Pool, rules: &Arc<Rules>, log: &Reader, run: &Arc<RwLock<Run>>, dice: &mut Dice) -> Result<()> {
    let (hoard, evidence, old) = {
        let run = run.read().expect("a thread died");
        let World { tally, pickups, archive, evidence, made, .. } = &run.world;
        let bosses = run.world.standing_bosses();
        let asked = candidates(tally, pickups, &bosses, &evidence.proven());
        let mut evidence = evidence.clone();
        for (byte, answers) in supplies::ask(pool, rules, log, archive, &evidence.due(&asked, *made), dice)? {
            evidence.add(byte, &answers, *made);
        }
        (run.world.worth_holding(&evidence), evidence, archive.hoard.clone())
    };
    let held = (hoard != old).then(|| held_anew(pool, rules, log, run, &old, &hoard)).transpose()?;
    run.write().expect("a thread died").note(Record::Hoard { hoard, held, evidence })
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
fn held_anew(pool: &Pool, rules: &Arc<Rules>, log: &Reader, run: &RwLock<Run>, old: &Hoard, hoard: &Hoard) -> Result<Vec<Held>> {
    let compared: Vec<(Id, Held)> = run.read().expect("a thread died").world.archive.compared().into_iter().map(|(id, visit)| (id, visit.held.clone())).collect();
    let known: Vec<Option<usize>> = hoard.0.iter().map(|entry| {
        old.position(entry.byte, entry.mask).filter(|&k| entry.kind != Kind::Proven || old.0[k].kind == Kind::Proven)
    }).collect();
    let (hoard, log, rules) = (hoard.clone(), log.clone(), rules.clone());
    let only_now_proven = known.iter().zip(&hoard.0).any(|(known, entry)| known.is_none() && entry.kind == Kind::Proven);
    let all_known = known.iter().all(Option::is_some);
    pool.map(compared, move |player, (id, held)| {
        let read = if all_known { Vec::new() } else {
            let state = player.state(&log, *id)?;
            if only_now_proven { lasting(&mut player.console, &rules, &hoard, &state)? } else { hoard.held(&player.console.whole_memory(&state)) }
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
    /// What would change for good if some number were low (dreams.rs)
    Low,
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
    let [spent_lending, spent_low, spent_both] = spent(world);
    let dreams = |both, spent| {
        let next = dreams::least_dreamt(rooms.to_vec(), world.dreams.iter().filter(|dream| dream.both == both), &world.archive.played);
        let asked = next.into_iter().map(|room| (room, if both { Question::Both } else { Question::Low }, A_PIECE)).collect::<Vec<_>>();
        (spent, asked.into_iter().peekable())
    };
    let lent = |spent| {
        let next = goals::to_ask(world, frames).into_iter().filter(|(room, _)| rooms.contains(room));
        let asked = next.map(|(room, looks)| (room, Question::Lent { looks }, if looks { A_LOOK } else { A_PIECE })).collect::<Vec<_>>();
        (spent, asked.into_iter().peekable())
    };
    let mut arms = if goals { vec![lent(spent_lending), dreams(false, spent_low), dreams(true, spent_both)] } else { vec![dreams(false, spent_low)] };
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
fn dream(pool: &Pool, rules: &Arc<Rules>, goals: bool, log: &Reader, run: &Arc<RwLock<Run>>, dice: &mut Dice) -> Result<()> {
    let (tasks, lasting, things, stood_in) = {
        let world = &run.read().expect("a thread died").world;
        let saves = by_room(world, dice);
        let rooms: Vec<Point> = saves.keys().copied().collect();
        let asked = to_ask(world, goals, &rooms, to_dream(world), dice);
        let tasks: Vec<(Point, Question, Vec<Id>, i64)> = asked.into_iter().map(|(room, question)| (room, question, saves[&room].clone(), dice.throw() as i64)).collect();
        let stood_in: FxHashSet<Point> = rooms.into_iter().chain(world.rooms.keys().copied()).collect();
        (tasks, world.tally.lasting(), goals::to_lend(world), stood_in)
    };
    if tasks.is_empty() {
        return Ok(());
    }
    let (log, rules, shared) = (log.clone(), rules.clone(), run.clone());
    let answers = pool.map(tasks, move |player, &(room, question, ref saves, seed)| {
        // Every other one by the door: a boss they have killed is there again only for who comes in
        let by_the_door = |k: usize| k % 2 == 1 && !matches!(question, Question::Lent { .. });
        let origins = saves.iter().enumerate().map(|(k, &id)| if by_the_door(k) { player.comes_in(&log, &rules, id) } else { player.stands(&log, id) }).collect::<Result<_>>()?;
        let asked = dreams::Asked { room, origins };
        let world = &shared.read().expect("a thread died").world;
        let learned = dreams::Learned { known: &world.known, lasting: &lasting, things: &things, bosses: &world.bosses };
        let console = &mut player.console;
        Ok(match question {
            Question::Lent { looks } => Answer::Lent(lend::lend(console, &rules, &world.known, &stood_in, &things, &goals::doubted(world, room, &things), &asked, looks, A_PIECE, seed)),
            Question::Low => Answer::Dreamt(dreams::ask(console, &rules, learned, &asked, A_PIECE, seed)),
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
        run.note(Record::Lent(lendings))?;
    }
    if dreams.is_empty() { Ok(()) } else { run.note(Record::Dreamt(dreams)) }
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
        assert!([Question::Lent { looks: true }, Question::Low, Question::Both].iter().all(|question| first.contains(question)), "{first:?}");
        let behind = |both: bool| asked(true, &[([0, 0], !both, 9 * A_PIECE), ([1, 0], both, 1)], A_PIECE + 2 * A_LOOK, 1);
        for (both, question) in [(true, Question::Both), (false, Question::Low)] {
            assert_eq!(behind(both), [([0, 0], Question::Lent { looks: true }), ([0, 0], question), ([1, 0], Question::Lent { looks: true })]);
        }
    }

    #[test]
    fn each_question_has_its_own_turn_of_the_rooms_and_none_costs_more_than_is_paid() {
        assert!(asked(false, &[], A_PIECE - 1, 1).is_empty());
        assert_eq!(asked(false, &[([0, 0], false, 5), ([1, 0], true, 5)], 9 * A_PIECE, 1), [([1, 0], Question::Low), ([0, 0], Question::Low)], "without goals only this one");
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
