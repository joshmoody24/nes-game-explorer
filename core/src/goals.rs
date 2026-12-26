//! Goals, worked backward: a deed that dreams did and play never (lend.rs), what each dream took for it, who holds that and goes there, and for who doesn't,
//! where the missing thing is won. The rules are way, fetch and chance; the rest reads the run for them and shares out the turns.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};

use rustc_hash::{FxHashMap, FxHashSet};

use crate::counts::{Hoard, Kind};
use crate::dreams::Win;
use crate::lend::{self, surely, Deed, Lending, Thing, A_TRY};
use crate::log::Id;
use crate::place::Point;
use crate::world::World;

pub type Wins = BTreeSet<Win>;
/// Of each byte that matters to a goal what a save holds, amounts rounded down to one that made a difference
type Holds = BTreeMap<usize, u8>;
/// The frames it is expected to cost, and the rooms to go to first
type Way = (f64, Vec<Point>);
/// Saves with where they stand and their weights
type Group = Vec<(Id, Point, u64)>;
/// Saves with their steps to go and their weights
type Party = Vec<(Id, u64, u64)>;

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
    /// Nothing: then she needs no goal for it, only tries.
    pub fn takes(&self) -> Vec<Thing> {
        lend::takes(&self.needs.iter().collect::<Vec<_>>())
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

/// Each goal as the run tells of it: its room, what the dreams that did it took, and how many they were.
pub fn told(world: &World) -> Vec<String> {
    let thing = |thing: Thing| if thing.is_amount() { format!("{} from {}", thing.byte, thing.least) } else { format!("{}&{}", thing.byte, thing.bits) };
    let took = |goal: &Goal| goal.takes().into_iter().map(thing).collect::<Vec<_>>().join(" ");
    let goals = world.goals.iter().filter(|goal| !goal.takes().is_empty());
    goals.map(|goal| format!("{:?} at {},{} takes {}, by {} dreams", goal.deed, goal.room[0], goal.room[1], took(goal), goal.needs.len())).collect()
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
    /// Dreams that did it with no more than this, of all asked there.
    fn chance(&self, goal: &Goal, holds: &Holds) -> f64 {
        let times = goal.needs.iter().filter(|needs| needs.iter().all(|thing| has(holds, thing))).count();
        surely(times) / f64::from(self.tries[&goal.room].max(1))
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
    let mut groups: FxHashMap<Vec<u8>, Group> = FxHashMap::default();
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
    let mut toward: BTreeMap<Point, Vec<(f64, Party)>> = BTreeMap::new();
    for goal in goals {
        let ways: Vec<(Holds, &Group, Way)> = groups.iter().filter_map(|(values, saves)| {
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
            let party: Party = saves.iter().filter_map(|&(id, room, weight)| Some((id, *steps.get(world.rooms.get(&room)?)?, weight))).collect();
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
fn nearest_first(party: Party, turns: f64) -> Vec<(Id, u64)> {
    let mut rings: BTreeMap<u64, u64> = BTreeMap::new();
    party.iter().for_each(|&(_, steps, weight)| *rings.entry(steps).or_default() += weight);
    let share: BTreeMap<u64, f64> = rings.into_iter().zip(1..).map(|((steps, sum), ring)| (steps, turns * (1u64 << 40) as f64 / (sum as f64 * f64::from(ring)))).collect();
    party.into_iter().map(|(id, steps, weight)| (id, ((weight as f64 * share[&steps]) as u64).max(1))).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::archive::Save;
    use crate::counts::Entry;
    use crate::dreams::Boss;
    use crate::keep::Visit;
    use crate::lend::Did;
    use crate::place::Place;

    const KRAID: Thing = Thing { byte: 0, bits: 1, least: 1 };
    const RIDLEY: Thing = Thing { byte: 1, bits: 2, least: 2 };
    const RAISED: Thing = Thing { byte: 0, bits: 128, least: 128 };
    const HIS_ROOM: Point = [2, 0];
    const STATUES: Point = [1, 0];
    const BEHIND: Deed = Deed::Came([9, 9]);

    fn missiles(least: u8) -> Thing {
        Thing { byte: 2, bits: 255, least }
    }

    /// Kraid can be beaten in HIS_ROOM; the saves stand in [0, 0], from where roads lead there and to the statues. dreams: at the statues, of so many tries.
    fn world(saves: &[[u8; 3]], dreams: &[(Deed, Vec<Thing>)], tries: u32) -> World {
        let mut world = World::new(vec![0; 3], &[], 100);
        let entry = |byte, mask, kind| Entry { byte, mask, kind };
        let hoard = vec![entry(0, 1, Kind::Item), entry(0, 128, Kind::Item), entry(1, 2, Kind::Unsure), entry(2, 255, Kind::Proven)];
        world.archive.rehoard(Hoard(hoard), Vec::new());
        world.bosses = vec![Boss { room: HIS_ROOM, health: 9, death: vec![(0, 1, 1)] }, Boss { room: [7, 7], health: 9, death: vec![(1, 2, 2)] }];
        world.rooms = FxHashMap::from_iter([([0, 0], 0), (STATUES, 1), (HIS_ROOM, 2)]);
        world.roads = FxHashSet::from_iter([(0, 1), (0, 2)]);
        for (id, memory) in (1..).zip(saves) {
            let place = Place::Scroll { room: [0, 0], cell: [id as i64, 0], health: None };
            let visit = Visit { held: world.archive.hoard.held(memory), length: 1 };
            world.archive.offer(Id(id), Save { place, visit, parent: Id(0), position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 0, found: 0, ground: Id(id) });
        }
        let did = dreams.iter().map(|(deed, needs)| Did { deed: *deed, needs: needs.clone() }).collect();
        let lending = Lending { room: STATUES, played: 0, tries, did, frames: 0 };
        dreamt(&mut world.goals, &lending);
        world.lendings = vec![lending];
        world
    }

    fn both_kills(times: usize) -> Vec<(Deed, Vec<Thing>)> {
        vec![(BEHIND, vec![KRAID, RIDLEY]); times]
    }

    fn way(world: &World, holds: &[(usize, u8)]) -> Option<Way> {
        let goal = world.goals.iter().find(|goal| goal.deed == BEHIND)?;
        Known { world, tries: lend::tries(&world.lendings) }.way(goal, &holds.iter().copied().collect(), &[])
    }

    fn goes(world: &World, holds: &[(usize, u8)]) -> Option<Vec<Point>> {
        way(world, holds).map(|(_, rooms)| rooms)
    }

    #[test]
    fn who_holds_all_goes_there_and_who_lacks_a_kill_where_it_is_won() {
        let world = world(&[], &both_kills(2), 100);
        assert_eq!(goes(&world, &[(0, 1), (1, 2)]), Some(vec![STATUES]));
        assert_eq!(goes(&world, &[(1, 2)]), Some(vec![HIS_ROOM]));
        assert_eq!(goes(&world, &[(0, 1)]), Some(vec![[7, 7]]));
        assert!(way(&world, &[]).unwrap().0 > way(&world, &[(0, 1)]).unwrap().0);
    }

    #[test]
    fn what_only_a_deed_gives_is_a_goal_of_its_own() {
        let raise = Deed::Left { byte: 0, bit: 128, now: 128 };
        let world = world(&[], &[(BEHIND, vec![RAISED]), (BEHIND, vec![RAISED]), (raise, vec![KRAID]), (raise, vec![KRAID])], 100);
        assert_eq!([goes(&world, &[]), goes(&world, &[(0, 1)]), goes(&world, &[(0, 128)])], [Some(vec![HIS_ROOM]), Some(vec![STATUES]), Some(vec![STATUES])]);
        assert!(way(&world, &[]).unwrap().0 > way(&world, &[(0, 1)]).unwrap().0 && way(&world, &[(0, 1)]).unwrap().0 > way(&world, &[(0, 128)]).unwrap().0);
    }

    #[test]
    fn she_fetches_as_much_as_pays_and_the_least_is_a_fact() {
        let dreams: Vec<_> = [&[10; 14][..], &[11; 12], &[27; 3]].concat().into_iter().map(|least| (BEHIND, vec![missiles(least)])).collect();
        let mut world = world(&[], &dreams, 20_000);
        assert_eq!(world.goals[0].takes(), [missiles(10)]);
        assert_eq!(goes(&world, &[(2, 9)]), None, "nobody knows where missiles are");
        let price_of_one = |world: &mut World, frames| {
            world.archive.played = FxHashMap::from_iter([(HIS_ROOM, frames)]);
            world.gained = FxHashMap::from_iter([((2, 255), BTreeMap::from([(HIS_ROOM, 99)]))]);
        };
        price_of_one(&mut world, 100_000); // some 1,000 frames each
        assert_eq!([9, 10, 27].map(|held| goes(&world, &[(2, held)]).unwrap()), [vec![HIS_ROOM], vec![HIS_ROOM], vec![STATUES]]);
        price_of_one(&mut world, 1_000_000_000); // some 5M each: more than all the tries that one more saves
        assert_eq!([9, 10].map(|held| goes(&world, &[(2, held)]).unwrap()), [vec![HIS_ROOM], vec![STATUES]]);
    }

    #[test]
    fn one_dream_alone_or_one_that_did_without_makes_no_goal() {
        let ids = |world: &World| parties(world, &[1; 3]).concat().len();
        let saves = [[1, 2, 0], [0, 2, 0], [0, 0, 0]];
        assert_eq!(ids(&world(&saves, &both_kills(1), 100)), 0);
        assert!(ids(&world(&saves, &both_kills(2), 100)) > 0);
        assert_eq!(ids(&world(&saves, &[(BEHIND, vec![KRAID]), (BEHIND, vec![]), (BEHIND, vec![])], 100)), 0);
    }

    #[test]
    fn who_holds_less_than_another_stays_and_a_room_somebody_came_to_is_no_goal() {
        let mut world = world(&[[0, 0, 0], [0, 2, 0], [1, 0, 0]], &both_kills(2), 100);
        world.rooms.insert([7, 7], 3);
        world.roads.insert((0, 3));
        let ids = |world: &World| parties(world, &[1; 3]).concat().into_iter().map(|(id, _)| id.0).collect::<BTreeSet<_>>();
        assert_eq!(ids(&world), BTreeSet::from([2, 3]));
        world.rooms.insert([9, 9], 4);
        assert!(ids(&world).is_empty());
    }

    #[test]
    fn a_mark_made_in_play_stays_a_goal_for_who_has_killed_more() {
        let raise = Deed::Left { byte: 0, bit: 128, now: 128 };
        let mut goal = Goal { room: STATUES, deed: raise, needs: Vec::new(), done_by: BTreeSet::new() };
        let kills = Wins::from([(0, 1), (1, 2)]);
        let (alone, both) = (Wins::from([(0, 1)]), kills.clone());
        goal.see(&kills, &[128, 2], &[128, 2]);
        assert!(goal.is_open_to(&alone) && goal.is_open_to(&both), "it was so before");
        goal.see(&kills, &[1, 0], &[130, 0]); // the raised statue clears the kill
        assert!(!goal.is_open_to(&alone) && goal.is_open_to(&both));
        goal.see(&kills, &[1, 2], &[130, 2]);
        assert!(!goal.is_open_to(&both));
    }

    #[test]
    fn a_kill_is_held_whatever_its_byte_is_taken_for() {
        let hoard = |mask, kind| Hoard(vec![Entry { byte: 0, mask, kind }]);
        assert_eq!([value(&hoard(1, Kind::Unsure), &[1], 0), value(&hoard(255, Kind::Supply), &[129], 0), value(&hoard(1, Kind::Item), &[1], 1)], [1, 129, 0]);
    }

    #[test]
    fn steps_follow_the_roads_one_way() {
        let roads = FxHashSet::from_iter([(0, 1), (1, 2), (0, 2), (2, 3), (2, 1)]);
        assert_eq!(steps_to(&[2], &roads), FxHashMap::from_iter([(2, 0), (1, 1), (0, 1)]));
        assert_eq!(steps_to(&[1, 3], &roads), FxHashMap::from_iter([(1, 0), (3, 0), (2, 1), (0, 1)]));
    }

    #[test]
    fn each_ring_has_its_share_however_many_stand_in_it() {
        let party = nearest_first(vec![(Id(1), 3, 5), (Id(2), 7, 100), (Id(3), 7, 300)], 1.0);
        let of = |k: usize| party[k].1 as f64;
        assert!((of(0) / (of(1) + of(2)) - 2.0).abs() < 1e-6 && (of(2) / of(1) - 3.0).abs() < 1e-6);
    }
}
