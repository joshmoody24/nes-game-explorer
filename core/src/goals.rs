//! Goals, worked backward from an end: a room that dreams came to and nobody stood in (lend.rs). Who holds all it takes goes there; who lacks something goes
//! where that was won. Who lacks more than another stays.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};

use rustc_hash::{FxHashMap, FxHashSet};

use crate::counts::{Hoard, Kind};
use crate::dreams::{Win, A_PIECE};
use crate::lend::{takes, Lending, Thing, A_LOOK};
use crate::log::Id;
use crate::place::Point;
use crate::world::World;

/// Saves with their steps to go and their weights
/// Who goes, how many roads she has left, how much she holds, and her turns in the crowd.
type Party = Vec<(Id, u64, f64, u64)>;

/// The dreams that came to a room.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Dreamt {
    /// Where the saves stood
    from: BTreeSet<Point>,
    /// What each took
    took: Vec<Vec<Thing>>,
}

impl Dreamt {
    /// Three dreams: the fewest of which one may be wrong and most are still right.
    pub fn is_sure(&self) -> bool {
        surely(self.took.len()) >= 1.0
    }

    pub fn takes(&self) -> Vec<Thing> {
        takes(&self.took)
    }
}

pub type Ends = BTreeMap<Point, Dreamt>;

/// So many count as few as they may well stand for: one alone as none.
fn surely(times: usize) -> f64 {
    times as f64 - (times as f64).sqrt()
}

pub fn dreamt(ends: &mut Ends, lending: &Lending) {
    for end in &lending.ends {
        let dreamt = ends.entry(end.room).or_default();
        dreamt.from.insert(lending.room);
        dreamt.took.push(end.took.clone());
    }
}

fn open_ends(world: &World) -> impl Iterator<Item = (Point, &Dreamt)> {
    world.ends.iter().filter(|(room, _)| !world.rooms.contains_key(*room)).map(|(room, dreamt)| (*room, dreamt))
}

/// Of which it is known what they take: dreams that come there again tell nothing new.
pub fn sure_ends(world: &World) -> impl Iterator<Item = (Point, &Dreamt)> {
    open_ends(world).filter(|(_, dreamt)| dreamt.is_sure())
}

/// Each end as the run tells of it.
pub fn told(world: &World) -> Vec<String> {
    let thing = |thing: &Thing| if thing.is_amount() { format!("{} from {}", thing.byte, thing.least) } else { format!("{}&{}", thing.byte, thing.bits) };
    open_ends(world).map(|(room, dreamt)| {
        format!("{},{} takes {}, by {} dreams", room[0], room[1], dreamt.takes().iter().map(thing).collect::<Vec<_>>().join(" "), dreamt.took.len())
    }).collect()
}

/// What a byte of a save's memory held, as far as its entries tell.
fn value(hoard: &Hoard, held: &[u8], byte: usize) -> u8 {
    hoard.0.iter().zip(held).filter(|(entry, _)| entry.byte as usize == byte).fold(0, |value, (_, held)| value | held)
}

/// The bits that a boss's death sets.
pub fn kills(world: &World) -> BTreeSet<Win> {
    let bits = |&(byte, bits, now): &(usize, u8, u8)| (0..8).map(|bit| 1 << bit).filter(move |bit| bits & now & bit != 0).map(move |bit| (byte, bit));
    let is_supply = |byte: usize| world.archive.hoard.of(Kind::Proven).any(|k| world.archive.hoard.0[k].byte as usize == byte);
    world.bosses.iter().flat_map(|boss| &boss.death).flat_map(bits).filter(|&(byte, _)| !is_supply(byte)).collect()
}

/// What to lend: every item and kill that some save holds, and of each proven supply the most that any holds.
pub fn to_lend(world: &World) -> Vec<Thing> {
    let hoard = &world.archive.hoard;
    let mut most = vec![0u8; hoard.0.len()];
    let mut some = vec![0u8; hoard.0.len()];
    for (_, save) in world.archive.saves() {
        most.iter_mut().zip(&mut some).zip(&save.visit.held).for_each(|((most, some), &held)| (*most, *some) = ((*most).max(held), *some | held));
    }
    let items = hoard.items().filter(|entry| entry.mask.count_ones() == 1).map(|entry| (entry.byte as usize, entry.mask));
    let bits = items.chain(kills(world)).filter(|&(byte, bits)| value(hoard, &some, byte) & bits != 0).map(|(byte, bits)| Thing { byte, bits, least: bits });
    let amounts = hoard.of(Kind::Proven).filter(|&k| most[k] > 1).map(|k| Thing { byte: hoard.0[k].byte as usize, bits: 255, least: most[k] });
    bits.chain(amounts).collect::<BTreeSet<_>>().into_iter().collect()
}

/// Which rooms to lend in for so many frames, and whether only to look. Looks at all rooms and whole pieces have had equal frames in the end; of the pieces
/// every other one is for a room from which an end was dreamt that isn't sure yet, the rest for rooms where dreams left a mark. Of each kind those asked least
/// first, then those played longest.
pub fn to_ask(world: &World, frames: u64) -> Vec<(Point, bool)> {
    let (mut pieces, mut looks): (FxHashMap<Point, usize>, FxHashMap<Point, usize>) = Default::default();
    world.lendings.iter().for_each(|lending| *if lending.looked { &mut looks } else { &mut pieces }.entry(lending.room).or_default() += 1);
    let least_asked = |rooms: BTreeSet<Point>, asked: &FxHashMap<Point, usize>| {
        let mut rooms: Vec<Point> = rooms.into_iter().collect();
        rooms.sort_by_key(|room| (asked.get(room).copied(), std::cmp::Reverse(world.archive.played.get(room))));
        rooms
    };
    let unsure = least_asked(open_ends(world).filter(|(_, dreamt)| !dreamt.is_sure()).flat_map(|(_, dreamt)| &dreamt.from).copied().collect(), &pieces);
    let marked = least_asked(world.lendings.iter().filter(|lending| lending.left).map(|lending| lending.room).collect(), &pieces);
    let mut to_look = least_asked(world.archive.played.keys().copied().collect(), &looks).into_iter();
    let (mut unsure, mut marked) = (unsure.iter().cycle(), marked.iter().cycle());
    let spent = |looked: bool| world.lendings.iter().filter(|lending| lending.looked == looked).map(|lending| lending.frames).sum::<u64>();
    let (mut looking, mut in_pieces, mut left) = (spent(true), spent(false), frames);
    let mut asked = Vec::new();
    while left > 0 {
        let turns = if asked.len() % 2 == 0 { [&mut unsure, &mut marked] } else { [&mut marked, &mut unsure] };
        let next = if in_pieces > looking { None } else { turns.into_iter().find_map(Iterator::next) };
        let (room, price) = match next {
            Some(room) => { in_pieces += A_PIECE; ((*room, false), A_PIECE) }
            None => { let Some(room) = to_look.next() else { break }; looking += A_LOOK; ((room, true), A_LOOK) }
        };
        asked.push(room);
        left = left.saturating_sub(price);
    }
    asked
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

/// The rooms to go to for who lacks these for an end.
fn next_rooms(world: &World, end: &Dreamt, lacked: &BTreeSet<Thing>) -> BTreeSet<Point> {
    if lacked.is_empty() { end.from.clone() } else { lacked.iter().flat_map(|thing| world.gained_in(thing).into_keys()).collect() }
}

/// Turns toward each end, for the saves that go: who lacks nothing it takes, and who lacks something as long as nobody who lacks less is as strong. weights: the
/// crowd's, in the archive's order.
pub fn parties(world: &World, weights: &[u64]) -> Vec<Vec<(Id, u64)>> {
    let hoard = &world.archive.hoard;
    let supplies = hoard.of(Kind::Proven).map(|k| (k, f64::from(world.archive.saves().map(|(_, save)| save.visit.held[k]).max().unwrap_or(0).max(1)))).collect::<Vec<_>>();
    let strength = |held: &[u8]| supplies.iter().map(|&(k, most)| f64::from(held[k]) / most).sum::<f64>();
    sure_ends(world).map(|(_, end)| {
        let takes = end.takes();
        let mut groups: BTreeMap<BTreeSet<Thing>, Vec<(Id, u32, f64, u64)>> = BTreeMap::new();
        for ((id, save), &weight) in world.archive.saves().zip(weights) {
            let Some(&room) = save.place.room().and_then(|room| world.rooms.get(&room)) else { continue };
            let lacked = takes.iter().filter(|thing| !thing.is_in(value(hoard, &save.visit.held, thing.byte))).copied().collect();
            groups.entry(lacked).or_default().push((id, room, strength(&save.visit.held), weight));
        }
        let strongest = |saves: &Vec<(Id, u32, f64, u64)>| saves.iter().map(|&(_, _, strength, _)| strength).fold(0.0, f64::max);
        let strongest: Vec<(&BTreeSet<Thing>, f64)> = groups.iter().map(|(lacked, saves)| (lacked, strongest(saves))).collect();
        groups.iter().flat_map(|(lacked, saves)| {
            let who_lack_less = strongest.iter().filter(|(less, _)| less.len() < lacked.len() && less.is_subset(lacked)).map(|&(_, strongest)| strongest).max_by(f64::total_cmp);
            let rooms: Vec<u32> = next_rooms(world, end, lacked).iter().filter_map(|room| world.rooms.get(room)).copied().collect();
            let steps = steps_to(&rooms, &world.roads);
            let goers = saves.iter().filter(|&&(_, _, strength, _)| who_lack_less.is_none_or(|theirs| strength > theirs));
            nearest_first(goers.filter_map(|&(id, room, strength, weight)| Some((id, *steps.get(&room)?, strength, weight))).collect())
        }).collect()
    }).filter(|party: &Vec<_>| !party.is_empty()).collect()
}

/// A share for those of a distance whom nobody nearer equals in strength, half of that where one nearer distance has somebody as strong, then a third:
/// the nearest may have come there too weak to get on.
fn nearest_first(party: Party) -> Vec<(Id, u64)> {
    let mut strongest: BTreeMap<u64, f64> = BTreeMap::new();
    party.iter().for_each(|&(_, steps, strength, _)| { let best = strongest.entry(steps).or_default(); *best = best.max(strength); });
    let ring = |steps: u64, strength: f64| (steps, 1 + strongest.range(..steps).filter(|(_, &best)| best >= strength).count());
    let turns: Vec<(Id, (u64, usize), f64)> = party.iter().map(|&(id, steps, strength, weight)| (id, ring(steps, strength), weight as f64 * strength + 1.0)).collect();
    let mut sums: BTreeMap<(u64, usize), f64> = BTreeMap::new();
    turns.iter().for_each(|&(_, ring, turns)| *sums.entry(ring).or_default() += turns);
    turns.into_iter().map(|(id, ring, turns)| (id, (((1u64 << 40) as f64 * turns / sums[&ring] / ring.1 as f64) as u64).max(1))).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::archive::Save;
    use crate::counts::Entry;
    use crate::dreams::Boss;
    use crate::keep::Visit;
    use crate::lend::End;
    use crate::place::Place;

    const HIS: Thing = Thing { byte: 0, bits: 1, least: 1 };
    const HERS: Thing = Thing { byte: 1, bits: 2, least: 2 };
    const START: Point = [0, 0];
    const HIS_ROOM: Point = [2, 0];
    const HER_ROOM: Point = [7, 7];
    const STATUES: Point = [1, 0];
    const BEHIND: Point = [9, 9];

    /// His kill is won in HIS_ROOM, hers in HER_ROOM; roads lead there and to the statues from START, where the saves stand, by number from 1.
    fn world(saves: &[[u8; 3]]) -> World {
        let mut world = World::new(vec![0; 3], &[], 100);
        let entry = |byte, mask, kind| Entry { byte, mask, kind };
        let hoard = vec![entry(0, 1, Kind::Item), entry(0, 128, Kind::Item), entry(1, 2, Kind::Unsure), entry(2, 255, Kind::Proven)];
        world.archive.rehoard(Hoard(hoard), Vec::new());
        world.bosses = vec![Boss { room: HIS_ROOM, health: 9, death: vec![(0, 1, 1)] }, Boss { room: HER_ROOM, health: 9, death: vec![(1, 2, 2)] }];
        world.rooms = FxHashMap::from_iter([(START, 0), (STATUES, 1), (HIS_ROOM, 2), (HER_ROOM, 3)]);
        world.roads = FxHashSet::from_iter([(0, 1), (0, 2), (0, 3)]);
        for (id, memory) in (1..).zip(saves) {
            let place = Place::Scroll { room: START, cell: [id as i64, 0], health: None };
            let visit = Visit { held: world.archive.hoard.held(memory), length: 1 };
            world.archive.offer(Id(id), Save { place, visit, parent: Id(0), position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 0, found: 0, ground: Id(id) });
        }
        world
    }

    fn dream(world: &mut World, took: &[Thing], times: usize) {
        for _ in 0..times {
            let lending = Lending { room: STATUES, looked: false, left: true, ends: vec![End { room: BEHIND, took: took.to_vec() }], frames: 0 };
            dreamt(&mut world.ends, &lending);
            world.lendings.push(lending);
        }
    }

    fn goers(world: &World) -> BTreeSet<u64> {
        parties(world, &[1; 9]).concat().into_iter().map(|(id, _)| id.0).collect()
    }

    #[test]
    fn who_holds_all_goes_there_and_who_lacks_a_kill_where_it_is_won() {
        let mut world = world(&[]);
        dream(&mut world, &[HIS, HERS], 3);
        let rooms = |lacked: &[Thing]| next_rooms(&world, &world.ends[&BEHIND], &lacked.iter().copied().collect()).into_iter().collect::<Vec<_>>();
        assert_eq!([rooms(&[]), rooms(&[HIS]), rooms(&[HERS]), rooms(&[HIS, HERS])], [vec![STATUES], vec![HIS_ROOM], vec![HER_ROOM], vec![HIS_ROOM, HER_ROOM]]);
    }

    #[test]
    fn who_lacks_more_than_another_as_strong_stays() {
        let goers_of = |saves: &[[u8; 3]]| {
            let mut world = world(saves);
            dream(&mut world, &[HIS, HERS], 3);
            goers(&world)
        };
        assert_eq!(goers_of(&[[1, 0, 0], [0, 2, 0], [0, 0, 0]]), BTreeSet::from([1, 2]));
        assert_eq!(goers_of(&[[1, 0, 0], [0, 2, 0], [1, 2, 0]]), BTreeSet::from([3]), "one holds all: a second needn't fetch");
        assert_eq!(goers_of(&[[0, 0, 0]]), BTreeSet::from([1]));
        assert_eq!(goers_of(&[[1, 0, 5], [0, 0, 5], [0, 0, 9]]), BTreeSet::from([1, 3]), "who lacks most may be the one who can win it");
    }

    #[test]
    fn two_dreams_are_not_sure_and_a_room_somebody_stood_in_is_no_end() {
        let mut world = world(&[[1, 0, 0]]);
        dream(&mut world, &[HIS], 2);
        assert!(goers(&world).is_empty());
        dream(&mut world, &[HIS], 1);
        assert_eq!(goers(&world).len(), 1);
        world.rooms.insert(BEHIND, 4);
        assert!(goers(&world).is_empty() && told(&world).is_empty());
    }

    #[test]
    fn among_equals_the_stronger_go_more() {
        let mut world = world(&[[1, 2, 10], [1, 2, 40]]);
        dream(&mut world, &[HIS, HERS], 3);
        let party = parties(&world, &[100; 2]).concat();
        assert!((party[1].1 as f64 / party[0].1 as f64 - 4.0).abs() < 1e-6);
    }

    #[test]
    fn looks_and_pieces_get_equal_frames_and_unsure_ends_every_other_piece() {
        let mut world = world(&[]);
        world.archive.played = FxHashMap::from_iter([(START, 5), (HIS_ROOM, 9), (HER_ROOM, 1)]);
        assert!(to_ask(&world, 0).is_empty());
        assert_eq!(to_ask(&world, 2 * A_LOOK), [(HIS_ROOM, true), (START, true)]);
        let lending = |room, looked, left, frames| Lending { room, looked, left, ends: Vec::new(), frames };
        world.lendings.push(lending(HIS_ROOM, true, false, A_LOOK));
        world.lendings.push(lending(START, true, true, A_LOOK));
        assert_eq!(to_ask(&world, 1), [(START, false)], "dear as it is, a piece is due");
        world.lendings.push(lending(START, false, true, A_PIECE));
        assert_eq!(to_ask(&world, 1), [(HER_ROOM, true)]);
        world.lendings.push(lending(HER_ROOM, true, false, 4 * A_PIECE));
        dream(&mut world, &[HIS], 1);
        assert_eq!(to_ask(&world, 2 * A_PIECE), [(STATUES, false), (START, false)]);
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
    fn each_distance_has_its_share_and_who_is_weaker_than_somebody_nearer_waits() {
        let party = nearest_first(vec![(Id(1), 3, 2.0, 5), (Id(2), 7, 1.0, 100), (Id(3), 7, 1.0, 300), (Id(4), 7, 3.0, 1), (Id(5), 9, 2.0, 1)]);
        let share = |ids: &[usize]| ids.iter().map(|k| party[*k].1 as f64).sum::<f64>() / party[0].1 as f64;
        let near = |a: f64, b: f64| (a - b).abs() < 1e-6;
        assert!(near(share(&[1, 2]), 0.5) && near(share(&[3]), 1.0) && near(share(&[4]), 1.0 / 3.0));
    }
}
