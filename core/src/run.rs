//! A run: threads choose saves and play tries from them, round after round; between rounds the run learns what is worth holding, and dreams.
#![forbid(unsafe_code)]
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

use crate::choice::Choice;
use crate::console::{memory_in, Console};
use crate::counts::{candidates, Held, Hoard, Kind};
use crate::dice::Dice;
use crate::dreams::{self, Dream, A_PIECE};
use crate::goals;
use crate::game::enter;
use crate::keep::Visit;
use crate::lend;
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
        format!(
            "{:.0} s, {:.2}M frames ({:.0}K a second), {:.2}M dreamt, {tries} tries, {tries_for_goals} toward goals, {made} saves made, {} live, {} places, {} rooms, {held} items held, items {items:?}, supplies {supplies:?}, {} unsure, {} bosses named {bosses:?} on {} of the places, goals {goals:?}, log {:.1} MB",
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

    /// The file gets only what the archive keeps: asked before the work of packing, and again when nobody else can add.
    fn take(&self, player: &mut Player, chosen: Chosen, start: &Start, segment: Segment) -> Result<()> {
        let Segment { finds, frames, style, acquired, in_play, came, presses } = segment;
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
        if settings.goals {
            lend(&pool, &rules, &log, &run, &mut dice)?;
        }
        dream(&pool, &rules, &log, &run, &mut dice)?;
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

/// Of those, what lending may spend: all of it while no room is due for the other dreams, else its half of all that dreams were ever paid, less what it has spent.
fn to_lend(world: &World) -> u64 {
    let lent: u64 = world.lendings.iter().map(|lending| lending.frames).sum();
    if due(world).is_empty() { to_dream(world) } else { ((world.dreamt + to_dream(world)) / 2).saturating_sub(lent) }
}

/// The rooms to ask what some byte set low would change (dreams.rs).
fn due(world: &World) -> Vec<Point> {
    dreams::due(world.dreams.iter().map(|dream| (dream.room, dream.played, dream.frames)), A_PIECE, &world.archive.played)
}

fn in_room(world: &World, room: Point) -> Vec<Id> {
    world.archive.saves().filter(|(_, save)| save.place.room() == Some(room)).map(|(id, _)| id).collect()
}

/// Asks what somebody would do that the run never saw if she held more (goals.rs).
fn lend(pool: &Pool, rules: &Arc<Rules>, log: &Reader, run: &Arc<RwLock<Run>>, dice: &mut Dice) -> Result<()> {
    let (tasks, things, known, stood_in) = {
        let world = &run.read().expect("a thread died").world;
        let things = goals::to_lend(world);
        let tasks: Vec<_> = goals::to_ask(world, to_lend(world)).into_iter().map(|(room, looks)| {
            let mut saves = in_room(world, room);
            dice.shuffle(&mut saves);
            saves.truncate(LENT_TO);
            let saves: Vec<(Id, Point)> = saves.into_iter().map(|id| (id, world.archive.get(id).expect("in the room").position)).collect();
            (room, looks, goals::doubted(world, room, &things), saves, dice.throw() as i64)
        }).filter(|(_, _, _, saves, _)| !saves.is_empty()).collect();
        let stood_in = world.archive.saves().filter_map(|(_, save)| save.place.room());
        (tasks, things, world.known.clone(), stood_in.chain(world.rooms.keys().copied()).collect::<FxHashSet<Point>>())
    };
    if tasks.is_empty() {
        return Ok(());
    }
    let (log, rules) = (log.clone(), rules.clone());
    let lendings = pool.map(tasks, move |player, (room, looks, doubted, saves, seed)| {
        let states = saves.iter().map(|&(id, _)| player.state(&log, id)).collect::<Result<_>>()?;
        let positions: Vec<Point> = saves.iter().map(|&(_, position)| position).collect();
        let asked = dreams::Asked { room: *room, played: 0, states };
        Ok(lend::lend(&mut player.console, &rules, &known, &stood_in, &things, doubted, &asked, &positions, *looks, A_PIECE, *seed))
    })?;
    let mut run = run.write().expect("a thread died");
    println!("{} rooms lent things in {:.1}M frames", lendings.len(), lendings.iter().map(|lending| lending.frames).sum::<u64>() as f64 / 1e6);
    run.note(Record::Lent(lendings))
}

/// Asks the rooms that are due what would change for good if some byte were low (dreams.rs).
fn dream(pool: &Pool, rules: &Arc<Rules>, log: &Reader, run: &Arc<RwLock<Run>>, dice: &mut Dice) -> Result<()> {
    let asked: Vec<(Point, u64, Vec<Id>, i64)> = {
        let world = &run.read().expect("a thread died").world;
        let left = to_dream(world) / A_PIECE;
        due(world).into_iter().take(left as usize).map(|room| {
            (room, world.archive.played[&room], in_room(world, room), dice.throw() as i64)
        }).filter(|(_, _, saves, _)| !saves.is_empty()).collect()
    };
    if asked.is_empty() {
        return Ok(());
    }
    let (log, rules, shared) = (log.clone(), rules.clone(), run.clone());
    let known = {
        let world = &run.read().expect("a thread died").world;
        let most_of = |k: usize| world.archive.saves().map(|(_, save)| save.visit.held[k]).max().unwrap_or(0);
        let most: Vec<(usize, u8)> = [Kind::Supply, Kind::Proven].into_iter().flat_map(|kind| world.archive.hoard.of(kind)).map(|k| (world.archive.hoard.0[k].byte as usize, most_of(k))).collect();
        (world.tally.lasting(), most)
    };
    let dreams: Vec<Dream> = pool.map(asked, move |player, (room, played, saves, seed)| {
        let states = saves.iter().map(|&id| player.state(&log, id)).collect::<Result<_>>()?;
        let run = shared.read().expect("a thread died");
        let known = dreams::Learned { known: &run.world.known, lasting: &known.0, most: &known.1 };
        Ok(dreams::ask(&mut player.console, &rules, known, &dreams::Asked { room: *room, played: *played, states }, A_PIECE, *seed))
    })?;
    run.write().expect("a thread died").note(Record::Dreamt(dreams))
}

#[cfg(test)]
mod tests {
    use super::*;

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
