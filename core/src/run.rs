//! A run: threads choose saves and play tries from them, round after round; between rounds the run learns what is worth holding, and dreams.
#![forbid(unsafe_code)]
use std::ops::Range;
use std::path::Path;
use std::sync::{Arc, Mutex, RwLock};
use std::time::{Duration, Instant};

use anyhow::{bail, ensure, Context, Result};
use serde::Deserialize;
use sha2::{Digest, Sha256};

use crate::choice::Choice;
use crate::console::{memory_in, Console};
use crate::counts::{candidates, learned, Held, Hoard, Kind};
use crate::dice::Dice;
use crate::dreams::{self, Dream, A_PIECE};
use crate::keep::Visit;
use crate::log::{Id, Log, Packed, Packer, Reader, Record, SaveRecord, Tried};
use crate::place::{sprite_look, Point};
use crate::play::{explore, Find, Learned, Rules, Segment, Start, FRAMES_PER_STEP};
use crate::pool::{Game, Player, Pool};
use crate::starts;
use crate::supplies;
use crate::world::{Memories, World};

const CLOCK_FRAMES: u32 = 80_000; // left alone this long, a play clock's bytes show themselves
const FAR: usize = 1 << 24; // px between starts of which nobody knows how they lie to each other
const READ_TOGETHER: usize = 4096; // records of a file, 20 KB of memory each
const DREAMS: u64 = 2; // so many frames played pay for one dreamt

/// What a run goes by all its life; its log holds them.
#[derive(Deserialize)]
pub struct Settings {
    pub rules: Rules,
    /// (buttons, frames) from power-on to where play begins
    pub start: Vec<(u16, u32)>,
    /// Live saves at most
    pub budget: usize,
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
        let Record::Began { rom, settings, clocks, first } = log.record(Id(0)).context("the file holds no run")? else { bail!("the file's first record isn't a run's") };
        let settings: Settings = serde_json::from_str(&settings).context("the run's settings")?;
        let mut world = World::new(console.whole_memory(&first), &clocks, settings.budget);
        let pieces = console.memory_pieces();
        let mut waiting = Vec::new();
        let mut take = |records: &mut Vec<(Id, Record)>| {
            let memories = memories(log, &first, &pieces, records)?;
            records.drain(..).zip(memories).try_for_each(|((id, record), memories)| world.take(id, record, memories))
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

fn digest(rom: &Path) -> Result<String> {
    Ok(Sha256::digest(std::fs::read(rom).with_context(|| format!("{}", rom.display()))?).iter().map(|byte| format!("{byte:02x}")).collect())
}

/// Writes a new run's first records: settings as JSON, and the save where play begins.
pub fn begin(path: &Path, settings: &str, game: &Game, starts: Option<&Path>) -> Result<usize> {
    let Settings { rules, start, .. } = serde_json::from_str(settings).context("the settings")?;
    let mut console = game.console()?;
    start.iter().for_each(|&(buttons, frames)| console.hold(buttons, frames));
    let first = console.now()?;
    let clocks = clocks(&mut console, &first)?;
    let mut packer = Packer::new(&first)?;
    let unfinished = path.with_extension("begun");
    // A begin killed at its very end leaves this as a second name of the run it began: emptied, it would take that run along.
    if unfinished.exists() {
        std::fs::remove_file(&unfinished)?;
    }
    let (mut log, reader) = Log::open(&unfinished, |reader| Ok((0, reader.clone())))?;
    let mut save = |state: &[u8], position: Option<Point>, presses: Vec<u8>| -> Result<Record> {
        let (memory, scroll) = (console.whole_memory(state), console.scroll(state));
        let position = position.unwrap_or(scroll);
        Ok(Record::Save(SaveRecord {
            parent: Id(0),
            length: presses.len() as u64,
            presses,
            place: rules.whereabouts.place(position, scroll, &memory, &[]),
            position,
            look: sprite_look(&memory),
            held: Held::new(),
            style: vec![0; rules.presses.len() - 1],
            state: packer.pack(&reader, None, state)?,
        }))
    };
    // Under its own name only once it is whole: a run begun by half would be gone on with.
    log.append(&Record::Began { rom: digest(&game.rom)?, settings: settings.into(), clocks, first: first.clone() })?;
    let mut begun = 1;
    match starts {
        None => { log.append(&save(&first, None, Vec::new())?)?; }
        Some(file) => for (k, start) in starts::read(file)?.enumerate() {
            let start = start?;
            ensure!(start.state.len() == first.len(), "{}: not a state of this game and core", start.name);
            let [x, y] = console.scroll(&start.state);
            log.append(&save(&start.state, Some(start.position.unwrap_or([(k * FAR) as i64 + x, y])), start.presses(&rules.presses)?)?)?;
            log.flush()?;
            begun = k + 1;
        }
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
        let World { archive, frames, dreamt, tries, made, reached, bosses, .. } = &self.world;
        let items: Vec<String> = archive.hoard.items().map(|entry| format!("{}&{}", entry.byte, entry.mask)).collect();
        let held = archive.hoard.of(Kind::Item).filter(|&k| archive.saves().any(|(_, save)| save.visit.held[k] > 0)).count();
        let supplies: Vec<u32> = archive.hoard.of(Kind::Proven).map(|k| archive.hoard.0[k].byte).collect();
        let bosses: Vec<String> = bosses.iter().map(|boss| format!("{},{}:{}", boss.room[0], boss.room[1], boss.health)).collect();
        format!(
            "{:.0} s, {:.2}M frames ({:.0}K a second), {:.2}M dreamt, {tries} tries, {made} saves made, {} live, {} places, {} rooms, {held} items held, items {items:?}, supplies {supplies:?}, {} unsure, {} bosses named {bosses:?} on {} of the places, reached {reached:?}, log {:.1} MB",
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
    fn start(&self, player: &mut Player) -> Result<Option<(Id, Start)>> {
        let run = self.run.read().expect("a thread died");
        if self.is_over(&run) {
            return Ok(None);
        }
        let id = self.choice.lock().expect("a thread died").pick(&run.world.archive, &mut player.dice);
        let save = run.world.save(id)?;
        let mut start = Start { place: save.place, position: save.position, style: Some(save.style.clone()), length: save.visit.length, state: Vec::new() };
        let anchors = &run.world.anchors[player.anchors..];
        player.experience.anchors.extend(anchors.iter().copied());
        player.anchors += anchors.len();
        drop(run);
        start.state = player.state(&self.log, id)?;
        Ok(Some((id, start)))
    }

    fn play(&self, player: &mut Player) -> Result<()> {
        player.experience.new_round();
        while let Some((id, start)) = self.start(player)? {
            let known = |place: &_| self.run.read().expect("a thread died").world.archive.visits(place);
            let segment = explore(&mut player.console, &self.rules, known, &mut player.experience, &self.learned, &start, &mut player.dice)?;
            self.take(player, id, &start, segment)?;
        }
        Ok(())
    }

    /// The file gets only what the archive keeps: asked before the work of packing, and again when nobody else can add.
    fn take(&self, player: &mut Player, start_id: Id, start: &Start, segment: Segment) -> Result<()> {
        let Segment { finds, frames, died, style, anchors, acquired, in_play, reached, came, presses } = segment;
        let wanted: Vec<(SaveRecord, Vec<u8>)> = {
            let archive = &self.run.read().expect("a thread died").world.archive;
            finds.into_iter().flat_map(|(place, finds)| finds.into_iter().map(move |find| (place, find))).filter_map(|(place, Find { held, length, position, look, state })| {
                let visit = Visit { held, length };
                archive.wants(&place, &visit).then(|| {
                    let presses = presses[..(length - start.length) as usize].to_vec();
                    (SaveRecord { parent: start_id, presses, length, place, position, look, held: visit.held, style: style.clone(), state: Packed::default() }, state)
                })
            }).collect()
        };
        let key = if wanted.is_empty() { None } else { self.log.key(start_id)? };
        let before = if wanted.is_empty() { Vec::new() } else { player.console.whole_memory(&start.state) };
        let packed = wanted.into_iter().map(|(record, state)| {
            Ok((SaveRecord { state: player.packer.pack(&self.log, key, &state)?, ..record }, player.console.whole_memory(&state)))
        }).collect::<Result<Vec<_>>>()?;
        let mut run = self.run.write().expect("a thread died");
        for (record, now) in packed {
            if run.world.archive.wants(&record.place, &Visit { held: record.held.clone(), length: record.length }) {
                run.take(Record::Save(record), Some(Memories { before: before.clone(), now }))?;
            }
        }
        let (new_rooms, came) = run.world.numbered(came);
        run.note(Record::Tried(Tried { start: start_id, frames, died, anchors, acquired, in_play, reached, new_rooms, came }))?;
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
    println!("{} saves read in {:.1} s", world.made, resumed.elapsed().as_secs_f64());
    let pool = Pool::new(game, limits.threads, &first, [limits.seed, world.frames as i64])?;
    let mut dice = Dice::new(&[limits.seed, -1, world.frames as i64]);
    let rules = Arc::new(settings.rules);
    let at_first = world.frames;
    let run = Arc::new(RwLock::new(Run { world, log: written, began: Instant::now(), at_first, said: Instant::now() }));
    loop {
        let round = {
            let run_now = run.read().expect("a thread died");
            let learned = Learned { hoard: run_now.world.archive.hoard.clone(), bosses: run_now.world.bosses.clone(), reached: run_now.world.reached.keys().cloned().collect() };
            Round { run: run.clone(), choice: Mutex::default(), rules: rules.clone(), learned, log: log.clone(), limits: limits.clone() }
        };
        pool.each(move |player| round.play(player))?;
        if is_done(&run.read().expect("a thread died"), limits) {
            break;
        }
        learn(&pool, &rules, &log, &run, &mut dice)?;
        dream(&pool, &rules, &log, &run, &mut dice)?;
    }
    println!("{}", run.read().expect("a thread died").line());
    drop(pool);
    let run = run.read().expect("a thread died");
    Ok(run.world.clone())
}

/// Learns anew what is worth holding, and reads from every save how much of it that has.
fn learn(pool: &Pool, rules: &Arc<Rules>, log: &Reader, run: &Arc<RwLock<Run>>, dice: &mut Dice) -> Result<()> {
    let (hoard, evidence, old) = {
        let run = run.read().expect("a thread died");
        let World { tally, pickups, archive, evidence, made, .. } = &run.world;
        let bosses = run.world.standing_bosses();
        let asked = candidates(tally, pickups, &bosses);
        let mut evidence = evidence.clone();
        for (byte, answers) in supplies::ask(pool, rules, log, archive, &evidence.due(&asked, *made), dice)? {
            evidence.add(byte, &answers, *made);
        }
        (learned(tally, pickups, &bosses, &evidence.proven(), &evidence.junk()), evidence, archive.hoard.clone())
    };
    let held = (hoard != old).then(|| held_anew(pool, rules, log, run, &old, &hoard)).transpose()?;
    run.write().expect("a thread died").note(Record::Hoard { hoard, held, evidence })
}

/// What each of the archive's compared saves holds of hoard. What it holds of old's entries is known, but of a supply only now proven only what lasts counts:
/// a dying save can hold any amount for a moment.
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
            let mut read = hoard.held(&player.console.whole_memory(&state));
            if only_now_proven {
                player.console.load(&state)?;
                player.console.hold(0, rules.patience.settle_steps * FRAMES_PER_STEP);
                let settled = hoard.held(&player.console.whole_memory(&player.console.now()?));
                hoard.of(Kind::Proven).for_each(|k| read[k] = read[k].min(settled[k]));
            }
            read
        };
        Ok(known.iter().enumerate().map(|(k, known)| known.map_or_else(|| read[k], |was| held[was])).collect())
    })
}

static BUSY: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

/// Frames that play has paid for and no dream has spent.
fn to_dream(world: &World) -> u64 {
    ((world.frames - world.dreamt) / DREAMS).saturating_sub(world.dreamt)
}

/// Asks the rooms that are due what would change for good if some byte were low (dreams.rs).
fn dream(pool: &Pool, rules: &Arc<Rules>, log: &Reader, run: &Arc<RwLock<Run>>, dice: &mut Dice) -> Result<()> {
    let (threads, began) = (pool.len(), Instant::now());
    let told;
    let asked: Vec<(Point, u64, Vec<Id>, i64)> = {
        let world = &run.read().expect("a thread died").world;
        let pieces = to_dream(world) / A_PIECE;
        told = (pieces, dreams::due(&world.dreams, &world.archive.played).len());
        if std::env::var_os("SAVE_UP").is_some() && pieces < threads as u64 {
            return Ok(());
        }
        dreams::due(&world.dreams, &world.archive.played).into_iter().take(pieces as usize).map(|room| {
            let saves: Vec<Id> = world.archive.saves().filter(|(_, save)| save.place.room() == Some(room)).map(|(id, _)| id).collect();
            (room, world.archive.played[&room], saves, dice.throw() as i64)
        }).filter(|(_, _, saves, _)| !saves.is_empty()).collect()
    };
    if asked.is_empty() {
        return Ok(());
    }
    let count = asked.len();
    let (log, rules, shared) = (log.clone(), rules.clone(), run.clone());
    let known = {
        let world = &run.read().expect("a thread died").world;
        let most_of = |k: usize| world.archive.saves().map(|(_, save)| save.visit.held[k]).max().unwrap_or(0);
        let most: Vec<(usize, u8)> = [Kind::Supply, Kind::Proven].into_iter().flat_map(|kind| world.archive.hoard.of(kind)).map(|k| (world.archive.hoard.0[k].byte as usize, most_of(k))).collect();
        (world.tally.lasting(), most)
    };
    let dreams: Vec<Dream> = pool.map(asked, move |player, (room, played, saves, seed)| {
        let began = Instant::now();
        let states = saves.iter().map(|&id| player.state(&log, id)).collect::<Result<_>>()?;
        let run = shared.read().expect("a thread died");
        let known = dreams::Learned { known: &run.world.known, lasting: &known.0, most: &known.1 };
        let dream = dreams::ask(&mut player.console, &rules, known, &dreams::Asked { room: *room, played: *played, states }, A_PIECE, *seed);
        BUSY.fetch_add(began.elapsed().as_millis() as u64, std::sync::atomic::Ordering::Relaxed);
        Ok(dream)
    })?;
    eprintln!("DREAM pieces {} due {} asked {count} wall_ms {} busy_ms {} dreamt {}", told.0, told.1, began.elapsed().as_millis(), BUSY.swap(0, std::sync::atomic::Ordering::Relaxed), dreams.iter().map(|d| d.frames).sum::<u64>());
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
