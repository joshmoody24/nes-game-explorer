//! What the way to a goal takes, found out: the lines of those who got furthest are read again; the last step is tried by a few with all supplies lent; and what dreams took is
//! taken away again, the same buttons pressed: does she still come through? Only answers leave this module, never a state.
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

use anyhow::{Context, Result};
use rustc_hash::FxHashMap;

use super::*;
use crate::counts::Hoard;
use crate::dice::Dice;
use crate::game::buttons;
use crate::goals::{Goal, Search, Way};
use crate::lines::Id;
use crate::listening::WaitsEnd;
use crate::packed::Packed;
use crate::place::Camera;
use crate::play::{explore, By, Learned, Start, FRAMES_PER_STEP};
use crate::player::Whereabouts;
use crate::pool::{Player, Pool};
use crate::roads::{Roads, To};
use crate::world::World;

// By feel: what a middle is told by, and when to give up
const LINES: usize = 12;
const SAVERS: usize = 30;
const ENOUGH: usize = 15;
const AT_MOST: usize = 24_000;
const A_ROUND: usize = 400;
const A_TASK: usize = 20;

/// Of each supply the amounts that anybody living holds, 0 among them. Its byte may leave some out: what is written 9, 16 is one apart.
#[derive(Clone)]
pub struct Ranks(BTreeMap<usize, Vec<u8>>);

impl Ranks {
    fn of(world: &World) -> Self {
        let hoard = &world.archive.hoard;
        let mut seen: BTreeMap<usize, BTreeSet<u8>> = hoard.supplies().map(|byte| (byte, BTreeSet::from([0]))).collect();
        world.archive.saves().for_each(|(_, save)| seen.iter_mut().for_each(|(byte, amounts)| { amounts.insert(hoard.of_byte(&save.visit.held, *byte)); }));
        Ranks(seen.into_iter().map(|(byte, amounts)| (byte, amounts.into_iter().collect())).collect())
    }

    pub fn rank(&self, byte: usize, amount: u8) -> u32 {
        self.0[&byte].partition_point(|one| *one < amount) as u32
    }

    fn amount(&self, byte: usize, rank: u32) -> u8 {
        self.0[&byte][rank as usize]
    }

    fn most(&self) -> Much {
        self.0.iter().map(|(byte, amounts)| ((*byte, 255), amounts.len() as u32 - 1)).collect()
    }

    /// Of all supplies
    pub fn held(&self, hoard: &Hoard, held: &[u8]) -> Much {
        self.0.keys().map(|&byte| ((byte, 255), self.rank(byte, hoard.of_byte(held, byte)))).collect()
    }
}

/// A saver to try with
#[derive(Clone)]
struct One {
    state: Packed,
    place: crate::place::Place,
    position: Point,
    before: Option<Point>,
    length: u64,
}

pub struct Maker<'a> {
    pub world: &'a World,
    pub pool: &'a Pool,
    pub whereabouts: Whereabouts,
    pub ranks: Ranks,
    first: Packed,
    learned: Arc<Learned>,
}

/// What was found out about one goal, for whoever asks
pub struct Made {
    pub lines: Vec<Plan>,
    /// What the last step took: of each step of a number, or of the way through
    pub last: Much,
    pub told: Vec<String>,
}

impl<'a> Maker<'a> {
    pub fn new(world: &'a World, pool: &'a Pool, whereabouts: Whereabouts, first: Packed) -> Self {
        Maker { world, pool, whereabouts, ranks: Ranks::of(world), first, learned: Arc::new(Learned { hoard: world.archive.hoard.clone(), pushed: world.pushed.clone() }) }
    }

    fn hoard(&self) -> &Hoard {
        &self.world.archive.hoard
    }

    pub fn made(&self, end: Point, search: &Search) -> Result<Made> {
        // What it takes and nobody holds yet is the goal first, where moving a number on leaves it
        let is_held = |(byte, bits): Win| self.world.archive.saves().any(|(_, save)| self.hoard().of_byte(&save.visit.held, byte) & bits != 0);
        let to_win_first = search.asks.fights.iter().filter(|way| way.last.wins.is_some_and(|win| !is_held(win))).min_by_key(|way| way.last.upto);
        let way = to_win_first.or_else(|| search.asks.last.iter().min_by_key(|way| way.last.in_dreams.map_or(u64::MAX, |dreams| dreams.tries))).context("no way there is known")?;
        let (room, _) = self.world.rooms.iter().find(|(_, room)| **room == way.last.room).context("a room without a name")?;
        let name = |way: &Way| (self.world.rooms.iter().find(|(_, room)| **room == way.last.room).map(|one| *one.0), way.last.in_dreams.map(|dreams| dreams.tries), way.moves, way.last.wins);
        let mut told = vec![format!("next door {:?}; fights {:?}; taken: {:?}", search.asks.last.iter().map(name).collect::<Vec<_>>(), search.asks.fights.iter().map(name).collect::<Vec<_>>(), name(way))];
        let last = match way.moves { Some(number) => self.steps_take(*room, number, &mut told)?, None => self.coming_through_takes(*room, way, end, search, &mut told)? };
        let lines = self.lines_into(*room, way.moves, &last, &mut told)?;
        Ok(Made { lines, last, told })
    }

    /// The savers in a room, spread by dice
    fn there(&self, room: Point, is_one: impl Fn(Id, &crate::archive::Save) -> bool) -> Vec<Id> {
        let mut all: Vec<Id> = self.world.archive.saves().filter(|(id, save)| save.place.room() == Some(room) && is_one(*id, save)).map(|(id, _)| id).collect();
        all.sort();
        Dice::new(&[41, room[0], room[1]]).shuffle(&mut all);
        all
    }

    fn ones(&self, ids: Vec<Id>) -> Result<Vec<One>> {
        let mut lines = self.world.lines.clone();
        lines.keep(ids.iter().copied());
        let states = Arc::new(lines).states(self.pool, ids.iter().copied().collect())?;
        Ok(ids.into_iter().filter_map(|id| Some((id, self.world.archive.find(id)?))).map(|(id, save)| One { state: states[&id].clone(), place: save.place, position: save.position, before: save.before, length: save.visit.length }).collect())
    }

    /// Tries from there, holding all this too, until enough of them came to something
    fn tries<R: Send + 'static>(&self, ones: &[One], lent: Lent, came: impl Fn(&mut Player, Try) -> Result<Option<R>> + Send + Sync + 'static) -> Result<(usize, Vec<R>)> {
        let (whereabouts, learned, came) = (self.whereabouts, self.learned.clone(), Arc::new(came));
        let (mut played, mut all) = (0, Vec::new());
        while played < AT_MOST && all.len() < ENOUGH && !ones.is_empty() {
            let tasks: Vec<Vec<(i64, One)>> = (played..played + A_ROUND).map(|k| (k as i64, ones[k % ones.len()].clone())).collect::<Vec<_>>().chunks(A_TASK).map(<[_]>::to_vec).collect();
            let (learned, came, lent) = (learned.clone(), came.clone(), lent.clone());
            let found = self.pool.map(tasks, move |player, task| {
                task.iter().filter_map(|(dice, one)| (|| {
                    let plain = player.packer.unpack(&one.state)?;
                    let state = lent.to(player, &plain);
                    let start = Start { place: one.place, position: one.position, before: one.before, length: one.length, state, way: Vec::new(), by: By::Random };
                    let segment = explore(&mut player.console, &whereabouts, &mut WaitsEnd::default(), &learned, &start, &mut Dice::new(&[43, *dice]))?;
                    came(player, Try { plain, position: one.position, presses: segment.presses, tried: segment.tried })
                })().transpose()).collect::<Result<Vec<R>>>()
            })?;
            played += A_ROUND;
            all.extend(found.into_iter().flatten());
        }
        Ok((played, all))
    }

    fn all_supplies(&self) -> Lent {
        Lent { ranks: self.ranks.clone(), supplies: self.ranks.most(), items: Vec::new() }
    }

    /// One step of a number, in the middle of all who made one with all supplies lent
    fn steps_take(&self, room: Point, number: Goal, told: &mut Vec<String>) -> Result<Much> {
        let Goal::Hold { what, least, .. } = number else { unreachable!("a number") };
        let k = self.hoard().0.iter().position(|one| *one == what).context("the hoard doesn't tell of it")?;
        let moved = |save: &crate::archive::Save| save.visit.held[k];
        let furthest = self.world.archive.saves().filter(|(_, save)| save.place.room() == Some(room)).map(|(_, save)| moved(save)).filter(|now| *now < least).max().unwrap_or(0);
        let ids: Vec<Id> = self.there(room, |_, save| moved(save) < least && (furthest == 0 || moved(save) > 0)).into_iter().take(SAVERS).collect();
        let (hoard, ranks) = (self.hoard().clone(), self.ranks.clone());
        let (played, hits) = self.tries(&self.ones(ids)?, self.all_supplies(), move |_, one| Ok(one.tried.landed.get(&k).filter(|held| held[k] > one.tried.began[k] && held[k] <= least).map(|landed| {
            let [had, has] = [&one.tried.began, landed].map(|held| ranks.held(&hoard, held));
            (u32::from(landed[k] - one.tried.began[k]), lacks(&had, &has))
        })))?;
        let steps: u32 = hits.iter().map(|hit| hit.0).sum();
        // In hundredths: a hit that takes 1.4 takes that
        let each: Much = self.ranks.most().into_keys().map(|thing| (thing, (100 * hits.iter().map(|hit| of(&hit.1, &thing)).sum::<u32>()).checked_div(steps).unwrap_or(0))).collect();
        told.push(format!("last step {what:?} to {least} in {room:?}: {played} tries, {steps} steps by {} of them; hundredths a step {each:?}", hits.len()));
        Ok(each.into_iter().map(|(thing, hundredths)| (thing, (hundredths * u32::from(least)).div_ceil(100))).collect())
    }

    /// Through into a room nobody stood in, by those who have just come in next door
    fn coming_through_takes(&self, room: Point, way: &Way, end: Point, search: &Search, told: &mut Vec<String>) -> Result<Much> {
        let is_first = |id: Id, save: &crate::archive::Save| save.came_in.as_ref().map_or(save.parent == Id(0), |entrance| entrance.by == id);
        let first = self.there(room, is_first);
        let probe = std::env::var("PROBE").unwrap_or_default();
        let ids = if first.is_empty() || probe.contains("anybody") { self.there(room, |_, _| true) } else { first };
        let mut items: Vec<Win> = search.asks.things.iter().chain(way.took.iter().flatten().filter_map(|goal| goal.wins()).collect::<Vec<_>>().iter()).filter(|thing| thing.1 != 255).copied().collect();
        items.sort_unstable();
        items.dedup();
        if probe.contains("bare") { items.clear() }
        let lent = Lent { items: items.clone(), ..self.all_supplies() };
        told.push(format!("lent {items:?} and {:?}", lent.supplies));
        let whereabouts = self.whereabouts;
        let (played, needs) = self.tries(&self.ones(ids.into_iter().take(SAVERS).collect())?, lent.clone(), move |player, one| {
            if !one.tried.came.contains(&end) { return Ok(None) }
            let mut replays = 0;
            let mut comes = |lent: &Lent| { replays += 1; one.comes_to(player, &whereabouts, lent, end) };
            let Some(items) = trimmed(&lent.items, |items| comes(&Lent { items: items.to_vec(), ..lent.clone() })) else { return Ok(None) };
            let mut needs = Lent { items, ..lent.clone() };
            for thing in lent.supplies.keys() {
                let fewest = least(needs.supplies[thing] + 1, |many| comes(&needs.with(*thing, many - 1))) - 1;
                needs.supplies.insert(*thing, fewest);
            }
            Ok(Some((needs.items.iter().map(|item| (*item, 1)).chain(needs.supplies).collect::<Much>(), replays)))
        })?;
        told.push(format!("into {end:?} from {room:?}: {} things lent, {played} tries, {} came, {} replays to trim; each needed {:?}", items.len(), needs.len(), needs.iter().map(|one| one.1).sum::<usize>(), needs.iter().map(|one| &one.0).collect::<Vec<_>>()));
        anyhow::ensure!(!needs.is_empty(), "nobody came through, all lent: {told:?}");
        Ok(middle_of_each(&needs.iter().map(|one| &one.0).collect::<Vec<_>>()))
    }

    /// The lines of some who stand there, or who have moved the number on, read again from where the run began
    fn lines_into(&self, room: Point, number: Option<Goal>, last: &Much, told: &mut Vec<String>) -> Result<Vec<Plan>> {
        let world = self.world;
        let has_begun = |held: &[u8]| number.is_none_or(|number| matches!(number, Goal::Hold { what, .. } if self.hoard().much(held, &what) > 0));
        let begun = self.there(room, |_, save| has_begun(&save.visit.held));
        let ids: Vec<Id> = if begun.is_empty() { self.there(room, |_, _| true) } else { begun }.into_iter().take(LINES).collect();
        let positions = |id: Id| world.archive.find(id).map(|save| save.position);
        let legs = ids.iter().map(|&id| {
            let mut legs = Vec::new();
            let mut at = id;
            while at != Id(0) { let leg = world.lines.leg(at)?; legs.push((leg.presses.clone(), positions(at))); at = leg.parent }
            legs.reverse();
            Ok(legs)
        }).collect::<Result<Vec<Vec<(Vec<u8>, Option<Point>)>>>>()?;
        let steps: usize = legs.iter().flatten().map(|leg| leg.0.len()).sum();
        let (first, whereabouts, hoard) = (self.first.clone(), self.whereabouts, self.hoard().clone());
        let read = self.pool.map(legs, move |player, legs| {
            let mut now = player.packer.unpack(&first)?;
            let scroll = Camera::new(&player.console, &now, [0, 0]).scroll;
            let mut camera = Camera::new(&player.console, &now, scroll); // where a run begins (run.rs)
            player.console.load(&now)?;
            let mut stays: Vec<(Point, Vec<u8>)> = Vec::new();
            for (presses, position) in legs {
                for &press in presses {
                    player.console.hold(buttons(press), FRAMES_PER_STEP);
                    player.console.save(&mut now)?;
                    camera.step(&player.console, &now);
                    if !camera.sure() { continue }
                    let memory = player.console.whole_memory(&now);
                    let Some(room) = whereabouts.place(camera.position, camera.scroll, &memory, &[]).room() else { continue };
                    if stays.last().is_none_or(|last| last.0 != room) { stays.push((room, hoard.held(&memory).to_vec())) }
                }
                if let Some(position) = position { camera = Camera::new(&player.console, &now, *position) }
            }
            let end = hoard.held(&player.console.whole_memory(&now)).to_vec();
            Ok((stays, end))
        })?;
        let lines: Vec<Plan> = read.iter().map(|(stays, end)| {
            let last_there: Vec<(Point, Much)> = stays.iter().enumerate().filter(|(k, (room, _))| stays[k + 1..].iter().all(|later| later.0 != *room)).map(|(_, (room, held))| (*room, self.ranks.held(self.hoard(), held))).collect();
            let done = number.map_or(0, |number| if let Goal::Hold { what, .. } = number { u32::from(self.hoard().much(end, &what)) } else { 0 });
            let least = number.map_or(1, |number| u32::from(number.least()));
            // What her steps took is in what she lost there already
            let to_go = last.iter().map(|(thing, need)| (*thing, if number.is_some() { need * (least - done.min(least)) / least } else { *need })).collect();
            backward(&last_there, &self.ranks.held(self.hoard(), end), &to_go)
        }).collect();
        told.push(format!("{} lines read again, {steps} steps, {} rooms at the end of the first: {:?}", lines.len(), lines[0].len(), read[0].0.iter().rev().take(8).map(|one| one.0).collect::<Vec<_>>()));
        Ok(lines)
    }

    /// Where so much of a supply is had for the fewest tries, with the way there and back: the room, the tries there and back, and for each unit
    pub fn cheapest(&self, room: Point, thing: Win, units: u32) -> Option<(Point, u64, u64)> {
        let number = *self.world.rooms.get(&room)?;
        let [there, back] = [false, true].map(|back| self.world.roads.from(number, back));
        let (at, road, each) = self.world.roads.yields(To::Won(thing.0, thing.1)).filter_map(|(at, each)| Some((at, there.get(&at)? + back.get(&at)?, each))).min_by_key(|(_, road, each)| road + each * u64::from(units))?;
        self.world.rooms.iter().find(|(_, its)| **its == at).map(|(at, _)| (*at, road, each))
    }
}

struct Try {
    plain: Vec<u8>,
    position: Point,
    presses: Vec<u8>,
    tried: crate::play::Tried,
}

impl Try {
    /// Whether the same buttons lead there, she holding this beside what is hers
    fn comes_to(&self, player: &mut Player, whereabouts: &Whereabouts, lent: &Lent, end: Point) -> bool {
        let mut now = lent.to(player, &self.plain);
        let mut camera = Camera::new(&player.console, &now, self.position);
        player.console.load(&now).expect("it was played from");
        self.presses.iter().any(|&press| {
            player.console.hold(buttons(press), FRAMES_PER_STEP);
            player.console.save(&mut now).expect("it was played from");
            camera.step(&player.console, &now);
            camera.sure() && whereabouts.place(camera.position, camera.scroll, &player.console.whole_memory(&now), &[]).room() == Some(end)
        })
    }
}

/// Of each supply just so much, and these things beside what is hers
#[derive(Clone)]
struct Lent {
    ranks: Ranks,
    supplies: Much,
    items: Vec<Win>,
}

impl Lent {
    fn with(&self, thing: Win, rank: u32) -> Lent {
        let mut other = self.clone();
        other.supplies.insert(thing, rank);
        other
    }

    fn to(&self, player: &Player, state: &[u8]) -> Vec<u8> {
        let mut state = state.to_vec();
        self.items.iter().for_each(|(byte, bits)| state[player.console.offset(*byte)] |= bits);
        self.supplies.iter().for_each(|((byte, _), rank)| state[player.console.offset(*byte)] = self.ranks.amount(*byte, *rank));
        state
    }
}

/// Tries by what anybody held, one road with another
impl Roads {
    /// From each room the tries for a unit of this, where it was won more than by luck
    pub fn yields(&self, thing: To) -> impl Iterator<Item = (u32, u64)> + '_ {
        self.counted().filter_map(move |(room, tries, came)| came.iter().find(|(to, _)| *to == thing).filter(|(_, times)| *times >= crate::dreams::NO_LUCK as u64).map(|(_, times)| (room, tries.div_ceil(*times))))
    }

    /// The tries from this room to each, or from each to it
    pub fn from(&self, room: u32, back: bool) -> FxHashMap<u32, u64> {
        let mut next: BTreeMap<u32, Vec<(u32, u64)>> = BTreeMap::new();
        for (from, tries, came) in self.counted() {
            for (to, times) in came { if let To::Room(to) = to { let [one, other] = if back { [to, from] } else { [from, to] }; next.entry(one).or_default().push((other, tries.div_ceil(times.max(1)))) } }
        }
        let mut far: FxHashMap<u32, u64> = FxHashMap::default();
        let mut open = BTreeSet::from([(0, room)]);
        while let Some((tries, at)) = open.pop_first() {
            if far.contains_key(&at) { continue }
            far.insert(at, tries);
            open.extend(next.get(&at).into_iter().flatten().map(|(to, more)| (tries + more, *to)));
        }
        far
    }
}
