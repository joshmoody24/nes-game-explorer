//! Goals, worked backward: a deed that dreams did and play never (lend.rs), what each dream took for it, who holds that and goes there, and for who doesn't,
//! where the missing thing is won. The rules are way, fetch and chance; the rest reads the run for them and shares out the turns.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};

use rustc_hash::{FxHashMap, FxHashSet};

use crate::counts::{Hoard, Kind};
use crate::dreams::Win;
use crate::lend::{self, common, Deed, Lending, Thing, A_TRY};
use crate::log::Id;
use crate::place::Point;
use crate::world::World;

pub type Wins = BTreeSet<Win>;
/// Of each byte that matters to a goal what a save holds, amounts rounded down to one that made a difference
type Holds = BTreeMap<usize, u8>;
/// The frames it is expected to cost, and the rooms to go to first
type Way = (f64, Vec<Point>);

#[derive(Clone, Debug, PartialEq)]
pub struct Goal {
    pub room: Point,
    pub deed: Deed,
    /// What each dream took that did it
    pub needs: Vec<Vec<Thing>>,
    /// The kills of those who did it in play
    done_by: BTreeSet<Wins>,
}

impl Goal {
    /// What no dream did it without. Nothing: then she needs no goal for it, only tries.
    pub fn takes(&self) -> Vec<Thing> {
        common(self.needs.iter())
    }

    /// before: the memory of the save that a try began from: doing it can use a kill up, as his raised statue clears Kraid's.
    pub fn see(&mut self, kills: &Wins, before: &[u8], now: &[u8]) {
        if matches!(self.deed, Deed::Left { byte, bit, now: then } if now[byte] & bit == then && before[byte] & bit != then) {
            self.done_by.insert(kills.iter().filter(|&&(byte, bit)| (before[byte] | now[byte]) & bit != 0).copied().collect());
        }
    }

    /// One who killed Kraid alone raises his statue, and that says nothing of what is behind for one who killed Ridley too.
    fn is_open_to(&self, kills: &Wins) -> bool {
        !self.done_by.iter().any(|theirs| kills.is_subset(theirs))
    }
}

/// Takes in what dreams did.
pub fn dreamt(goals: &mut Vec<Goal>, lending: &Lending) {
    for did in &lending.did {
        match goals.iter_mut().find(|goal| (goal.room, goal.deed) == (lending.room, did.deed)) {
            Some(goal) => goal.needs.push(did.needs.clone()),
            None => goals.push(Goal { room: lending.room, deed: did.deed, needs: vec![did.needs.clone()], done_by: BTreeSet::new() }),
        }
    }
}

/// What a byte of a save's memory held, as far as its entries tell.
fn value(hoard: &Hoard, held: &[u8], byte: usize) -> u8 {
    hoard.0.iter().zip(held).filter(|(entry, _)| entry.byte as usize == byte).fold(0, |value, (_, held)| value | held)
}

/// The bits that a boss's death sets.
pub fn kills(world: &World) -> Wins {
    let bits = |&(byte, bits, now): &(usize, u8, u8)| (0..8).map(|bit| 1 << bit).filter(move |bit| bits & now & bit != 0).map(move |bit| (byte, bit));
    let is_supply = |byte: usize| world.archive.hoard.of(Kind::Proven).any(|k| world.archive.hoard.0[k].byte as usize == byte);
    world.bosses.iter().flat_map(|boss| &boss.death).flat_map(bits).filter(|&(byte, _)| !is_supply(byte)).collect()
}

/// What to lend: every item and kill that some save holds, what a dream left, and of each proven supply the most that any holds.
pub fn to_lend(world: &World) -> Vec<Thing> {
    let hoard = &world.archive.hoard;
    let mut most = vec![0u8; hoard.0.len()];
    let mut some = vec![0u8; hoard.0.len()];
    for (_, save) in world.archive.saves() {
        most.iter_mut().zip(&mut some).zip(&save.visit.held).for_each(|((most, some), &held)| (*most, *some) = ((*most).max(held), *some | held));
    }
    let bit = |(byte, bits)| Thing { byte, bits, least: bits };
    let items = hoard.items().filter(|entry| entry.mask.count_ones() == 1).map(|entry| (entry.byte as usize, entry.mask));
    let held = items.chain(kills(world)).filter(|&(byte, bits)| value(hoard, &some, byte) & bits != 0).map(bit);
    let left = world.goals.iter().filter(|goal| !goal.takes().is_empty()).filter_map(|goal| match goal.deed {
        Deed::Left { byte, bit: bits, now } if now != 0 => Some(bit((byte, bits))),
        _ => None,
    });
    let amounts = hoard.of(Kind::Proven).filter(|&k| most[k] > 1).map(|k| Thing { byte: hoard.0[k].byte as usize, bits: 255, least: most[k] });
    held.chain(left).chain(amounts).collect::<BTreeSet<_>>().into_iter().collect()
}

/// How many roads lie between a room and the nearest of these, for the rooms with a way.
fn steps_to(rooms: &[u32], roads: &FxHashSet<(u32, u32)>) -> FxHashMap<u32, u64> {
    let mut before: FxHashMap<u32, Vec<u32>> = FxHashMap::default();
    roads.iter().for_each(|&(from, to)| before.entry(to).or_default().push(from));
    let (mut steps, mut ring) = (rooms.iter().map(|&room| (room, 0)).collect::<FxHashMap<_, _>>(), rooms.to_vec());
    for step in 1.. {
        let next = ring.iter().flat_map(|here| before.get(here).into_iter().flatten()).copied();
        ring = next.collect::<BTreeSet<_>>().into_iter().filter(|there| !steps.contains_key(there)).collect();
        steps.extend(ring.iter().map(|&there| (there, step)));
        if ring.is_empty() {
            break;
        }
    }
    steps
}

struct Known<'a> {
    world: &'a World,
    tries: FxHashMap<Point, u32>,
}

impl Known<'_> {
    /// Dreams that did it with no more than this, of all asked there. So many count as few as they may well stand for, so one alone counts nothing.
    fn chance(&self, goal: &Goal, holds: &Holds) -> f64 {
        let times = goal.needs.iter().filter(|needs| needs.iter().all(|thing| has(holds, thing))).count() as f64;
        (times - times.sqrt()) / f64::from(self.tries[&goal.room].max(1))
    }

    /// The cheapest way for who holds this to do it: go as she is, or first fetch what one of the dreams took. She plays again from where she stands, so what
    /// she fetches is paid for once, a try as often as it takes. on_the_way: the deeds this one is for.
    fn way(&self, goal: &Goal, holds: &Holds, on_the_way: &[Deed]) -> Option<Way> {
        std::iter::once(&Vec::new()).chain(&goal.needs).filter_map(|needs| {
            let lacked = needs.iter().filter(|thing| !has(holds, thing));
            let fetched = lacked.clone().map(|thing| self.fetch(thing, holds, &[on_the_way, &[goal.deed]].concat())).collect::<Option<Vec<Way>>>()?;
            let effort: f64 = fetched.iter().map(|(price, _)| price).sum();
            let mut then = holds.clone();
            lacked.for_each(|thing| { let value = then.entry(thing.byte).or_default(); *value = if thing.is_amount() { thing.least } else { *value | thing.bits }; });
            let price = effort + A_TRY as f64 / self.chance(goal, &then);
            Some((price, fetched.into_iter().next().map_or_else(|| vec![goal.room], |(_, rooms)| rooms))).filter(|(price, _)| price.is_finite())
        }).min_by(|(a, _), (b, _)| a.total_cmp(b))
    }

    /// The same for something to hold: a deed that gives it, or where saves gained it, for the frames that this took until now.
    fn fetch(&self, thing: &Thing, holds: &Holds, on_the_way: &[Deed]) -> Option<Way> {
        let deeds = self.world.goals.iter().filter(|goal| goal.deed.gives(thing) && !on_the_way.contains(&goal.deed));
        let by_deed = deeds.filter_map(|goal| self.way(goal, holds, on_the_way)).min_by(|(a, _), (b, _)| a.total_cmp(b));
        by_deed.or_else(|| {
            let (rooms, times): (Vec<Point>, Vec<u64>) = self.world.gained_in(thing).into_iter().unzip();
            let played: u64 = rooms.iter().filter_map(|room| self.world.archive.played.get(room)).sum();
            let missing = if thing.is_amount() { thing.least - holds.get(&thing.byte).copied().unwrap_or(0) } else { 1 };
            (!rooms.is_empty()).then(|| (f64::from(missing) * (played + A_TRY) as f64 / (times.iter().sum::<u64>() + 1) as f64, rooms))
        })
    }
}

fn has(holds: &Holds, thing: &Thing) -> bool {
    holds.get(&thing.byte).is_some_and(|&value| thing.is_in(value))
}

/// Turns toward each goal's room, for the saves that go: the cheaper their way the more, the nearest first. Who holds less than others who go, amounts aside,
/// stays. weights: the crowd's, in the archive's order.
pub fn parties(world: &World, weights: &[u64]) -> Vec<Vec<(Id, u64)>> {
    let open = |goal: &&Goal| !matches!(goal.deed, Deed::Came(room) if world.rooms.contains_key(&room)) && !goal.takes().is_empty();
    let goals: Vec<&Goal> = world.goals.iter().filter(open).collect();
    if goals.is_empty() {
        return Vec::new();
    }
    let (hoard, kills, known) = (&world.archive.hoard, kills(world), Known { world, tries: lend::tries(&world.lendings) });
    let mut matters: BTreeMap<usize, (u8, BTreeSet<u8>)> = BTreeMap::new();
    kills.iter().for_each(|&(byte, bit)| matters.entry(byte).or_default().0 |= bit);
    for thing in world.goals.iter().flat_map(|goal| goal.needs.iter().flatten()) {
        let (bits, amounts) = matters.entry(thing.byte).or_default();
        if thing.is_amount() { amounts.insert(thing.least); } else { *bits |= thing.bits; }
    }
    let of_byte: Vec<Vec<usize>> = matters.keys().map(|&byte| (0..hoard.0.len()).filter(|&k| hoard.0[k].byte as usize == byte).collect()).collect();
    let mut groups: FxHashMap<Vec<u8>, Vec<(Id, Point, u64)>> = FxHashMap::default();
    for ((id, save), &weight) in world.archive.saves().zip(weights) {
        let Some(room) = save.place.room() else { continue };
        let holds = matters.values().zip(&of_byte).map(|((bits, amounts), entries)| {
            let value = entries.iter().fold(0, |value, &k| value | save.visit.held[k]);
            if amounts.is_empty() { value & bits } else { amounts.range(..=value).next_back().copied().unwrap_or(0) }
        }).collect();
        groups.entry(holds).or_default().push((id, room, weight));
    }
    let groups: BTreeMap<Vec<u8>, _> = groups.into_iter().collect();
    let mut steps: BTreeMap<Vec<Point>, FxHashMap<u32, u64>> = BTreeMap::new();
    let mut toward: BTreeMap<Point, Vec<(f64, Vec<(Id, u64, u64)>)>> = BTreeMap::new();
    for goal in goals {
        let ways: Vec<(Holds, &Vec<(Id, Point, u64)>, Way)> = groups.iter().filter_map(|(values, saves)| {
            let holds: Holds = matters.keys().copied().zip(values.iter().copied()).collect();
            let won = kills.iter().filter(|(byte, bit)| holds.get(byte).is_some_and(|value| value & bit != 0)).copied().collect();
            let way = goal.is_open_to(&won).then(|| known.way(goal, &holds, &[]))??;
            Some((holds, saves, way))
        }).collect();
        let less = |a: &Holds, b: &Holds| { let bits = || matters.iter().filter(|(_, (_, amounts))| amounts.is_empty()).map(|(byte, _)| (a[byte], b[byte])); bits().all(|(a, b)| a & b == a) && bits().any(|(a, b)| a != b) };
        for (holds, saves, (price, rooms)) in &ways {
            if ways.iter().any(|(others, ..)| less(holds, others)) {
                continue;
            }
            let steps = steps.entry(rooms.clone()).or_insert_with(|| steps_to(&rooms.iter().filter_map(|room| world.rooms.get(room)).copied().collect::<Vec<_>>(), &world.roads));
            let party: Vec<_> = saves.iter().filter_map(|&(id, room, weight)| Some((id, *steps.get(world.rooms.get(&room)?)?, weight))).collect();
            if !party.is_empty() {
                toward.entry(goal.room).or_default().push((*price, party));
            }
        }
    }
    toward.into_values().map(|parties| {
        let cheapest = parties.iter().map(|(price, _)| *price).fold(f64::INFINITY, f64::min);
        parties.into_iter().flat_map(|(price, party)| nearest_first(party, cheapest / price)).collect()
    }).collect()
}

/// The nearest get a share, the next nearest half of that, then a third: the nearest may stand before a wall.
fn nearest_first(party: Vec<(Id, u64, u64)>, turns: f64) -> Vec<(Id, u64)> {
    let mut rings: BTreeMap<u64, u64> = BTreeMap::new();
    party.iter().for_each(|&(_, steps, weight)| *rings.entry(steps).or_default() += weight);
    let share: BTreeMap<u64, f64> = rings.into_iter().zip(1..).map(|((steps, sum), ring)| (steps, turns * (1u64 << 40) as f64 / (sum as f64 * f64::from(ring)))).collect();
    party.into_iter().map(|(id, steps, weight)| (id, ((weight as f64 * share[&steps]) as u64).max(1))).collect()
}
