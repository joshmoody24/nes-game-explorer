//! A run: threads choose saves and play tries from them, round after round; between rounds the run learns what is worth holding, and dreams.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;
use std::fs::File;
use std::io::{BufRead, BufReader};
use std::path::Path;
use std::sync::{Arc, Mutex, RwLock};
use std::time::{Duration, Instant};

use anyhow::{ensure, Context, Result};
use rustc_hash::{FxHashMap, FxHashSet};
use serde::Deserialize;
use sha2::{Digest, Sha256};

use crate::archive::Save;
use crate::choice::Choice;
use crate::console::Console;
use crate::counts::{candidates, Held, Hoard, Kind};
use crate::diary::{self, Diary, Entry, Made};
use crate::dice::Dice;
use crate::dreams::{self, Dream, A_PIECE};
use crate::goals::{self, Aim};
use crate::file::{self, Began, Stored};
use crate::game::enter;
use crate::lend;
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
    /// Between two writings of the file: a kill loses as many at most, and those of the round it falls in
    pub chunk: u64,
}

/// A stored run whole again, by as many threads as there are cores.
pub fn read(path: &Path, game: &Game) -> Result<(Began, World)> {
    let stored = Stored::read(path)?;
    let began = stored.began.clone();
    let pool = Pool::new(game, std::thread::available_parallelism()?.get(), &began.first)?;
    let world = stored.played(&pool, &Arc::new(Settings::of(&began)?.rules))?;
    Ok((began, world))
}

/// The states of these saves, dead or alive, played again from what the run's file and its diary know of their lines.
pub fn rebuilt(path: &Path, game: &Game, saves: &[Id]) -> Result<FxHashMap<Id, Packed>> {
    let Stored { began, world, .. } = Stored::read(path)?;
    let mut lines = world.lines;
    diary::recall(path, &mut lines)?;
    saves.iter().try_for_each(|&id| lines.leg(id).map(drop))?;
    lines.keep(saves.iter().copied());
    let pool = Pool::new(game, std::thread::available_parallelism()?.get(), &began.first)?;
    Arc::new(lines).states(&pool, &Arc::new(Settings::of(&began)?.rules), saves.iter().copied().collect())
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
        let held = archive.hoard.of(Kind::Item).filter(|&k| archive.saves().any(|(_, save)| save.visit.held[k] > 0)).count();
        let supplies: Vec<u32> = archive.hoard.of(Kind::Proven).map(|k| archive.hoard.0[k].byte).collect();
        let bosses: Vec<String> = bosses.iter().map(|boss| format!("{},{}:{}", boss.room[0], boss.room[1], boss.health)).collect();
        let goals = goals::told(&self.world);
        format!(
            "{:.0} s, {:.2}M frames ({:.0}K a second), {:.2}M dreamt, {tries} tries, {tries_for_goals} toward goals, {made} saves made, {} live, {} places, {} rooms, {held} items held, items {items:?}, supplies {supplies:?}, {} unsure, {} bosses named {bosses:?} on {} of the places, goals {goals:?}, file {:.1} MB",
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
    choice: Mutex<Choice>,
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
        let (id, aim) = self.choice.lock().expect("a thread died").pick(&run.world, &mut player.dice);
        let save = run.world.save(id)?.clone();
        drop(run);
        let state = player.packer.unpack(&save.state)?;
        let start = Start { place: save.place, position: save.position, style: Some(save.style.clone()), length: save.visit.length, state };
        Ok(Some((Chosen { id, save, aim }, start)))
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

    /// Whether the archive wants a save is asked before the work of packing, and again when nobody else can add.
    fn take(&self, player: &mut Player, Chosen { id, save: from, aim }: Chosen, start: &Start, segment: Segment) -> Result<()> {
        let Segment { finds, frames, style, way, acquired, in_play, came, presses } = segment;
        let wanted: Vec<(Place, Find<Vec<u8>>)> = {
            let archive = &self.run.read().expect("a thread died").world.archive;
            let finds = finds.into_iter().flat_map(|(place, finds)| finds.into_iter().map(move |find| (place, find)));
            finds.filter(|(place, find)| archive.wants(place, &find.visit())).collect()
        };
        let mut memories = Memories { before: if wanted.is_empty() { Vec::new() } else { player.console.whole_memory(&start.state) }, now: Vec::new() };
        let packed = wanted.into_iter().map(|(place, find)| {
            let now = player.console.whole_memory(&find.state);
            Ok((Save::new(id, place, find.with(|state| player.packer.pack(&state))?, style.clone()), now))
        }).collect::<Result<Vec<_>>>()?;
        let mut run = self.run.write().expect("a thread died");
        // Before its saves: one that replaces the start takes over the start's tries, this one among them.
        run.world.tried(Tried { start: id, held: from.visit.held.clone(), for_a_goal: aim.is_some(), frames, acquired, in_play, came: came.clone() });
        let mut saves = Vec::new();
        for (save, now) in packed {
            if run.world.archive.wants(&save.place, &save.visit) {
                memories.now = now;
                let (place, steps) = (save.place, (save.visit.length - start.length) as usize);
                let made = run.world.found(&from, presses[..steps].to_vec(), save, &memories);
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
    let (mut file, stored) = file::Held::open(path)?;
    let Settings { rules, goals, .. } = Settings::of(&stored.began)?;
    ensure!(stored.began.rom == digest(&game.rom)?, "{} is a run of another ROM", path.display());
    let rules = Arc::new(rules);
    let pool = Pool::new(game, limits.threads, &stored.began.first)?;
    let world = stored.played(&pool, &rules)?;
    println!("{} live saves played again in {:.1} s", world.archive.with_sleepers().count(), resumed.elapsed().as_secs_f64());
    let at_first = world.frames;
    let run = Arc::new(RwLock::new(Run { world, diary: Diary::open(path, at_first)?, size: file.size, began: Instant::now(), at_first, said: Instant::now() }));
    let mut dice = begin_anew(&pool, limits.seed, at_first)?;
    let mut written = at_first;
    loop {
        let round = {
            let run_now = run.read().expect("a thread died");
            let learned = Learned { hoard: run_now.world.archive.hoard.clone(), bosses: run_now.world.bosses.clone() };
            Round { run: run.clone(), choice: Mutex::default(), rules: rules.clone(), learned, limits: limits.clone() }
        };
        pool.each(move |player| round.play(player))?;
        if is_done(&run.read().expect("a thread died"), limits) {
            break;
        }
        learn(&pool, &rules, &run, &mut dice)?;
        if goals {
            lend(&pool, &rules, &run, &mut dice)?;
        }
        dream(&pool, &rules, &run, &mut dice)?;
        let frames = run.read().expect("a thread died").world.frames;
        if frames - written >= limits.chunk {
            write(&mut file, &run)?;
            written = frames;
            // As who goes on from here does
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
    run.diary.end_block(frames)?;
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

/// Of those, what lending may spend: its half of all that dreams were ever paid, less what it has spent.
fn to_lend(world: &World) -> u64 {
    let lent: u64 = world.lendings.iter().map(|lending| lending.frames).sum();
    ((world.dreamt + to_dream(world)) / 2).saturating_sub(lent)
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

/// Asks what somebody would do that the run never saw if she held more (goals.rs).
fn lend(pool: &Pool, rules: &Arc<Rules>, run: &Arc<RwLock<Run>>, dice: &mut Dice) -> Result<()> {
    let (tasks, things, known, stood_in) = {
        let world = &run.read().expect("a thread died").world;
        let things = goals::to_lend(world);
        let saves = by_room(world, dice);
        let tasks: Vec<_> = goals::to_ask(world, to_lend(world)).into_iter().filter_map(|(room, looks)| {
            let saves = saves.get(&room)?.iter().map(|&id| world.stands(id)).collect::<Result<Vec<_>>>();
            Some(saves.map(|saves| (room, looks, goals::doubted(world, room, &things), saves, dice.throw() as i64)))
        }).collect::<Result<_>>()?;
        let stood_in = world.archive.saves().filter_map(|(_, save)| save.place.room());
        (tasks, things, world.known.clone(), stood_in.chain(world.rooms.keys().copied()).collect::<FxHashSet<Point>>())
    };
    if tasks.is_empty() {
        return Ok(());
    }
    let rules = rules.clone();
    let lendings = pool.map(tasks, move |player, (room, looks, doubted, saves, seed)| {
        let origins = saves.iter().map(|save| player.origin(&rules, save)).collect::<Result<_>>()?;
        let asked = dreams::Asked { room: *room, origins };
        Ok(lend::lend(&mut player.console, &rules, &known, &stood_in, &things, doubted, &asked, *looks, A_PIECE, *seed))
    })?;
    let mut run = run.write().expect("a thread died");
    println!("{} rooms lent things in {:.1}M frames", lendings.len(), lendings.iter().map(|lending| lending.frames).sum::<u64>() as f64 / 1e6);
    run.world.lent(lendings.clone());
    run.diary.note(Entry::Lent(lendings))
}

/// Asks as many rooms as play has paid for what would change for good if some byte were low (dreams.rs).
fn dream(pool: &Pool, rules: &Arc<Rules>, run: &Arc<RwLock<Run>>, dice: &mut Dice) -> Result<()> {
    let (asked, lasting, things): (Vec<(Point, Vec<Beginning>, i64)>, _, _) = {
        let world = &run.read().expect("a thread died").world;
        let mut saves = by_room(world, dice);
        let rooms = dreams::least_dreamt(saves.keys().copied().collect(), &world.dreams, &world.archive.played);
        let pieces = to_dream(world) / A_PIECE;
        let asked = rooms.into_iter().take(pieces as usize).map(|room| {
            // Every other one by the door: a boss they have killed is there again only for who comes in
            let saves = saves.remove(&room).expect("a room of theirs").into_iter().enumerate();
            let origins = saves.map(|(k, id)| if k % 2 == 0 { world.stands(id) } else { world.comes_in(id) }).collect::<Result<_>>()?;
            Ok((room, origins, dice.throw() as i64))
        }).collect::<Result<_>>()?;
        (asked, world.tally.lasting(), goals::to_lend(world))
    };
    if asked.is_empty() {
        return Ok(());
    }
    let (rules, shared) = (rules.clone(), run.clone());
    let dreams: Vec<Dream> = pool.map(asked, move |player, (room, saves, seed)| {
        let origins = saves.iter().map(|save| player.origin(&rules, save)).collect::<Result<_>>()?;
        let world = &shared.read().expect("a thread died").world;
        let learned = dreams::Learned { known: &world.known, lasting: &lasting, things: &things, bosses: &world.bosses };
        Ok(dreams::ask(&mut player.console, &rules, learned, &dreams::Asked { room: *room, origins }, A_PIECE, *seed))
    })?;
    let mut run = run.write().expect("a thread died");
    run.world.dreamt(dreams.clone());
    run.diary.note(Entry::Dreamt(dreams))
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
