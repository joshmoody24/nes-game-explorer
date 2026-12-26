//! Goals: a win and a room where that win, lent to those who lack it, did something the run never saw (dreams::lend). Who really holds the win goes there,
//! whoever stands nearest first, until somebody who has won as much did it in play.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};

use rustc_hash::{FxHashMap, FxHashSet};

use crate::archive::Save;
use crate::counts::{Hoard, Kind};
use crate::dreams::{lacks, Lending, Mark, Win};
use crate::log::Id;
use crate::place::Point;
use crate::world::World;

pub type Wins = BTreeSet<Win>;
/// Saves with their steps to the goal and their weights
type Party = Vec<(Id, u64, u64)>;

#[derive(Clone, Debug, PartialEq)]
pub struct Goal {
    pub win: Win,
    pub room: Point,
    pub marks: Vec<Mark>,
    /// What those hold who did it
    done_by: BTreeSet<Wins>,
}

impl Goal {
    pub fn all_of(lending: &Lending) -> impl Iterator<Item = Goal> + '_ {
        lending.found.iter().map(|(win, found)| Goal { win: *win, room: lending.room, marks: found.marks.clone(), done_by: BTreeSet::new() })
    }

    /// before: the memory of the save that a try began from: doing it can use the win up, as his raised statue clears Kraid's kill. One mark is enough: where
    /// many stirred at once in a copy, they may never all stand together in play.
    pub fn see(&mut self, hoard: &Hoard, before: &[u8], now: &[u8]) {
        let did = self.marks.iter().any(|mark| !lacks(&[*mark], |byte| now[byte]) && lacks(&[*mark], |byte| before[byte]));
        if did {
            let wins = &wins(hoard, &hoard.held(before)) | &wins(hoard, &hoard.held(now));
            self.done_by.extend(wins.contains(&self.win).then_some(wins));
        }
    }

    /// One who killed Kraid alone raises his statue, and that says nothing of what is behind for one who killed Ridley too.
    fn is_open_to(&self, wins: &Wins) -> bool {
        wins.contains(&self.win) && !self.done_by.iter().any(|theirs| wins.is_subset(theirs))
    }
}

/// What a save holds that lasts, bit by bit: a win stays one when its byte is taken for a counter, and a kill that nothing vouches for yet tells its killers apart.
pub fn wins(hoard: &Hoard, held: &[u8]) -> Wins {
    those_held(&bits(hoard), held).collect()
}

/// Every win there can be, with its entry of the hoard.
fn bits(hoard: &Hoard) -> Vec<(usize, Win)> {
    let of_entry = |k: usize| (0..8).map(|bit| 1 << bit).filter(move |bit| hoard.entries[k].mask & bit != 0).map(move |bit| (k, (hoard.entries[k].byte as usize, bit)));
    [Kind::Item, Kind::Unsure].into_iter().flat_map(|kind| hoard.of(kind)).flat_map(of_entry).collect()
}

fn those_held<'a>(bits: &'a [(usize, Win)], held: &'a [u8]) -> impl Iterator<Item = Win> + 'a {
    bits.iter().filter(|(k, (_, bit))| held[*k] & bit != 0).map(|&(_, win)| win)
}

fn is_a_kill(world: &World, &(byte, bit): &Win) -> bool {
    world.archive.hoard.bosses.iter().flat_map(|boss| &boss.death).any(|&(other, bits, now)| other == byte && bits & now & bit != 0)
}

/// What some save holds and is worth lending: single items, no amounts, and the bosses' deaths.
pub fn to_lend(world: &World) -> Wins {
    let hoard = &world.archive.hoard;
    let is_item = |k: usize, &(_, bit): &Win| hoard.entries[k].kind == Kind::Item && hoard.entries[k].mask == bit;
    let is_held = |k: usize, &(_, bit): &Win| world.archive.saves().any(|(_, save)| save.visit.held[k] & bit != 0);
    bits(hoard).into_iter().filter(|(k, win)| (is_item(*k, win) || is_a_kill(world, win)) && is_held(*k, win)).map(|(_, win)| win).collect()
}

/// How many roads lie between a room and this one, for the rooms with a way.
fn steps_to(room: u32, roads: &FxHashSet<(u32, u32)>) -> FxHashMap<u32, u64> {
    let mut before: FxHashMap<u32, Vec<u32>> = FxHashMap::default();
    roads.iter().for_each(|&(from, to)| before.entry(to).or_default().push(from));
    let (mut steps, mut ring) = (FxHashMap::from_iter([(room, 0)]), vec![room]);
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

/// A save, with where it stands in the archive's order.
type Winner<'a> = (usize, Id, &'a Save);

/// The saves that hold a goal's win, by the wins of goals and the kills they hold.
fn winners(world: &World) -> Vec<(Wins, Vec<Winner<'_>>)> {
    let is_a_goals = |win: &Win| world.goals.iter().any(|goal| goal.win == *win);
    let bits = bits(&world.archive.hoard).into_iter().filter(|(_, win)| is_a_goals(win) || is_a_kill(world, win));
    let (of_goals, telling): (Vec<_>, Vec<_>) = bits.partition(|(_, win)| is_a_goals(win));
    let all = [of_goals.as_slice(), &telling].concat();
    // This runs over every save while all threads wait, so a set is made once for all who hold the same.
    let (mut groups, mut of, mut holds) = (Vec::<(Wins, Vec<Winner>)>::new(), FxHashMap::<Vec<bool>, usize>::default(), Vec::new());
    for (at, (id, save)) in world.archive.saves().enumerate() {
        let held = &save.visit.held;
        if those_held(&of_goals, held).next().is_none() {
            continue;
        }
        holds.clear();
        holds.extend(all.iter().map(|(k, (_, bit))| held[*k] & bit != 0));
        let group = of.get(&holds).copied().unwrap_or_else(|| {
            of.insert(holds.clone(), groups.len());
            groups.push((those_held(&all, held).collect(), Vec::new()));
            groups.len() - 1
        });
        groups[group].1.push((at, id, save));
    }
    groups
}

/// Each goal as the run tells of it: its room, its win, and how many saves it is still open to.
pub fn told(world: &World) -> Vec<String> {
    let winners = winners(world);
    let open = |goal: &Goal| winners.iter().filter(|(wins, _)| goal.is_open_to(wins)).map(|(_, saves)| saves.len()).sum::<usize>();
    world.goals.iter().map(|goal| format!("{},{} by {}&{} for {}", goal.room[0], goal.room[1], goal.win.0, goal.win.1, open(goal))).collect()
}

/// Who may go: for each goal's room, for each goal there and all who won the same, the saves with their weights. A turn is drawn evenly at each level: who
/// has won most mostly stands farthest, and all together got 1 turn of 250. weights: the crowd's, in the archive's order.
pub fn parties(world: &World, weights: &[u64]) -> Vec<Vec<Vec<(Id, u64)>>> {
    let World { goals, roads, rooms: numbers, .. } = world;
    if goals.is_empty() {
        return Vec::new();
    }
    let ways: FxHashMap<Point, FxHashMap<u32, u64>> = goals.iter().filter_map(|goal| Some((goal.room, steps_to(*numbers.get(&goal.room)?, roads)))).collect();
    let (winners, mut rooms) = (winners(world), BTreeMap::<Point, Vec<Vec<(Id, u64)>>>::new());
    for goal in goals {
        let Some(ways) = ways.get(&goal.room) else { continue };
        for (_, saves) in winners.iter().filter(|(wins, _)| goal.is_open_to(wins)) {
            let steps = |save: &Save| ways.get(numbers.get(&save.place.room()?)?).copied();
            let party: Party = saves.iter().filter_map(|&(at, id, save)| Some((id, steps(save)?, weights[at]))).collect();
            if !party.is_empty() {
                rooms.entry(goal.room).or_default().push(nearest_first(party));
            }
        }
    }
    rooms.into_values().collect()
}

/// The nearest get a share, the next nearest half of that, then a third: the nearest may stand before a wall.
fn nearest_first(party: Party) -> Vec<(Id, u64)> {
    let mut rings: BTreeMap<u64, u64> = BTreeMap::new();
    party.iter().for_each(|&(_, steps, weight)| *rings.entry(steps).or_default() += weight);
    let share: BTreeMap<u64, f64> = rings.into_iter().zip(1..).map(|((steps, sum), ring)| (steps, (1u64 << 40) as f64 / (sum as f64 * f64::from(ring)))).collect();
    party.into_iter().map(|(id, steps, weight)| (id, ((weight as f64 * share[&steps]) as u64).max(1))).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    const KRAID: Win = (0, 1);
    const RIDLEY: Win = (1, 2);
    const STATUE: Mark = (0, 128, 128);

    fn of(entries: Vec<crate::counts::Entry>) -> Hoard {
        Hoard { entries, bosses: Vec::new() }
    }

    fn goal() -> Goal {
        Goal { win: KRAID, room: [1, 0], marks: vec![STATUE], done_by: BTreeSet::new() }
    }

    #[test]
    fn a_goal_stays_open_to_who_has_won_more_than_those_who_did_it() {
        let hoard = of([(0, 1), (0, 2), (0, 128), (1, 2)].map(|(byte, mask)| crate::counts::Entry { byte, mask, kind: Kind::Item }).to_vec());
        let (alone, both) = (Wins::from([KRAID]), Wins::from([KRAID, RIDLEY]));
        let mut goal = goal();
        goal.see(&hoard, &[1, 0], &[1, 0]);
        assert!(goal.is_open_to(&alone) && goal.is_open_to(&both) && !goal.is_open_to(&Wins::from([RIDLEY])));
        goal.see(&hoard, &[0, 2], &[128, 2]);
        assert!(goal.is_open_to(&alone), "somebody without the win says nothing of it");
        goal.see(&hoard, &[1, 0], &[130, 0]); // the raised statue clears the kill
        assert!(!goal.is_open_to(&alone) && goal.is_open_to(&both));
        goal.see(&hoard, &[1, 2], &[130, 2]);
        assert!(!goal.is_open_to(&both));
    }

    #[test]
    fn a_win_whose_byte_is_taken_for_a_counter_is_still_held() {
        let of = |kind, mask| of(vec![crate::counts::Entry { byte: 0, mask, kind }]);
        let hoard = |mask| of(Kind::Item, mask);
        assert!(wins(&of(Kind::Unsure, 1), &[1]).contains(&KRAID) && wins(&of(Kind::Supply, 1), &[1]).is_empty());
        assert!(wins(&hoard(1), &[1]).contains(&KRAID) && wins(&hoard(255), &[129]).contains(&KRAID) && !wins(&hoard(255), &[128]).contains(&KRAID));
    }

    #[test]
    fn who_killed_more_goes_as_a_party_of_their_own_though_nothing_vouches_for_the_kill() {
        use crate::{dreams::Boss, keep::Visit, place::Place};
        let mut world = World::new(vec![0; 2], &[], 100);
        let entry = |byte, mask, kind| crate::counts::Entry { byte, mask, kind };
        let entries = vec![entry(0, 1, Kind::Item), entry(1, 2, Kind::Unsure), entry(1, 4, Kind::Unsure)];
        world.archive.rehoard(Hoard { entries, bosses: vec![Boss { room: [9, 9], health: 1, death: vec![(1, 2, 2)] }] }, Vec::new());
        world.goals = vec![goal()];
        for (id, held) in (1..).zip([[1, 0, 0], [1, 0, 4], [1, 2, 0], [0, 2, 0]]) {
            let place = Place::Scroll { room: [0, 0], cell: [id as i64, 0] };
            world.archive.offer(Id(id), Save { place, visit: Visit { held: held.to_vec(), left: Vec::new(), length: 1 }, parent: Id(0), position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 0, found: 0, ground: Id(id) });
        }
        assert!(parties(&world, &[1; 4]).is_empty(), "nobody knows a way");
        world.rooms = FxHashMap::from_iter([([0, 0], 0), ([1, 0], 1)]);
        world.roads.insert((0, 1));
        let ids = |world: &World| parties(world, &[1; 4]).concat().into_iter().map(|party| party.into_iter().map(|(id, _)| id.0).collect::<Vec<_>>()).collect::<Vec<_>>();
        assert_eq!(ids(&world), [vec![1, 2], vec![3]]);
        assert_eq!(told(&world), ["1,0 by 0&1 for 3"]);
        let hoard = world.archive.hoard.clone();
        world.goals[0].see(&hoard, &[1, 0], &[129, 0]);
        assert_eq!(ids(&world), [vec![3]]);
        assert_eq!(told(&world), ["1,0 by 0&1 for 1"]);
        assert_eq!(to_lend(&world), Wins::from([KRAID, RIDLEY]));
    }

    #[test]
    fn of_a_partys_saves_at_one_spot_the_least_tried_goes() {
        use crate::choice::weights;
        use crate::{keep::Visit, place::Place};
        let mut world = World::new(vec![0; 3], &[], 100);
        let entry = |byte, kind| crate::counts::Entry { byte, mask: 255, kind };
        world.archive.rehoard(of(vec![entry(0, Kind::Item), entry(1, Kind::Unsure), entry(2, Kind::Supply)]), Vec::new());
        world.goals = vec![goal()];
        world.rooms = FxHashMap::from_iter([([1, 0], 0)]);
        // Two at one spot, one of them spent a shot on a door; one elsewhere
        for (id, cell, held) in [(1, 0, [1, 0, 9]), (2, 0, [1, 1, 8]), (3, 1, [1, 0, 9])] {
            let place = Place::Scroll { room: [1, 0], cell: [cell, 0] };
            let visit = Visit { held: held.to_vec(), left: Vec::new(), length: 1 };
            assert!(world.archive.offer(Id(id), Save { place, visit, parent: Id(0), position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 0, found: 0, ground: Id(id) }));
        }
        world.archive.tried(Id(1), 0);
        let party = parties(&world, &weights(&world.archive)).concat().concat();
        assert!(party[0].1 * 1000 < party[1].1 && party[0].1 * 1000 < party[2].1);
    }

    #[test]
    fn steps_follow_the_roads_one_way() {
        let roads = FxHashSet::from_iter([(0, 1), (1, 2), (0, 2), (2, 3), (2, 1)]);
        assert_eq!(steps_to(2, &roads), FxHashMap::from_iter([(2, 0), (1, 1), (0, 1)]));
    }

    #[test]
    fn each_ring_has_its_share_however_many_stand_in_it() {
        let party = nearest_first(vec![(Id(1), 3, 5), (Id(2), 7, 100), (Id(3), 7, 300)]);
        let of = |k: usize| party[k].1 as f64;
        assert!((of(0) / (of(1) + of(2)) - 2.0).abs() < 1e-6 && (of(2) / of(1) - 3.0).abs() < 1e-6);
    }
}
