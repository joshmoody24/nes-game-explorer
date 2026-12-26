//! Goals: a win and a room where that win, lent to those who lack it, did something the run never saw (dreams::lend). Who really holds the win goes there,
//! whoever stands nearest first, until somebody who has won as much did it in play.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};

use rustc_hash::{FxHashMap, FxHashSet};

use crate::counts::{Hoard, Kind};
use crate::dreams::{lacks, Lending, Mark, Win};
use crate::log::Id;
use crate::place::Point;
use crate::world::World;

pub type Wins = BTreeSet<Win>;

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

    pub fn see(&mut self, memory: &[u8], wins: &Wins) {
        if wins.contains(&self.win) && !lacks(&self.marks, |byte| memory[byte]) {
            self.done_by.insert(wins.clone());
        }
    }

    /// One who killed Kraid alone raises his statue, and that says nothing of what is behind for one who killed Ridley too.
    fn is_open_to(&self, wins: &Wins) -> bool {
        wins.contains(&self.win) && !self.done_by.iter().any(|theirs| wins.is_subset(theirs))
    }
}

/// The items a save holds, bit by bit: a win stays one when its byte is taken for a counter.
pub fn wins(hoard: &Hoard, held: &[u8]) -> Wins {
    let bits = |k: usize| (0..8).map(|bit| 1 << bit).filter(move |bit| held[k] & bit != 0).map(move |bit| (hoard.0[k].byte as usize, bit));
    hoard.of(Kind::Item).flat_map(bits).collect()
}

/// How many roads lie between a room and this one, for the rooms with a way.
fn steps_to(room: Point, roads: &FxHashSet<(Point, Point)>) -> FxHashMap<Point, u64> {
    let mut before: FxHashMap<Point, Vec<Point>> = FxHashMap::default();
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

/// Who may go: for each goal's room, for each goal there and all who won the same, the saves with their weights. A turn is drawn evenly at each level: who
/// has won most mostly stands farthest, and all together got 1 turn of 250. weights: the crowd's, in the archive's order.
pub fn parties(world: &World, weights: &[u64]) -> Vec<Vec<Vec<(Id, u64)>>> {
    let World { archive, goals, bosses, roads, .. } = world;
    if goals.is_empty() {
        return Vec::new();
    }
    let telling: Wins = bosses.iter().flat_map(|boss| &boss.death).map(|&(byte, bits, _)| (byte, bits)).chain(goals.iter().map(|goal| goal.win)).collect();
    let tells = |&(byte, bit): &Win| telling.iter().any(|&(other, bits)| other == byte && bits & bit != 0);
    let ways: FxHashMap<Point, FxHashMap<Point, u64>> = goals.iter().map(|goal| (goal.room, steps_to(goal.room, roads))).collect();
    let mut rooms: BTreeMap<Point, BTreeMap<(usize, Wins), Vec<(Id, u64, u64)>>> = BTreeMap::new();
    for ((id, save), &weight) in archive.saves().zip(weights) {
        let wins: Wins = wins(&archive.hoard, &save.visit.held).into_iter().filter(tells).collect();
        for (k, goal) in goals.iter().enumerate().filter(|(_, goal)| goal.is_open_to(&wins)) {
            if let Some(&steps) = save.place.room().and_then(|room| ways[&goal.room].get(&room)) {
                rooms.entry(goal.room).or_default().entry((k, wins.clone())).or_default().push((id, steps, weight));
            }
        }
    }
    rooms.into_values().map(|parties| parties.into_values().map(nearest_first).collect()).collect()
}

/// The nearest get a share, the next nearest half of that, then a third: the nearest may stand before a wall.
fn nearest_first(party: Vec<(Id, u64, u64)>) -> Vec<(Id, u64)> {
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

    fn goal() -> Goal {
        Goal { win: KRAID, room: [1, 0], marks: vec![STATUE], done_by: BTreeSet::new() }
    }

    #[test]
    fn a_goal_stays_open_to_who_has_won_more_than_those_who_did_it() {
        let (alone, both) = (Wins::from([KRAID]), Wins::from([KRAID, RIDLEY]));
        let mut goal = goal();
        goal.see(&[1, 0], &alone);
        assert!(goal.is_open_to(&alone) && goal.is_open_to(&both) && !goal.is_open_to(&Wins::from([RIDLEY])));
        goal.see(&[128, 2], &Wins::from([RIDLEY]));
        assert!(goal.is_open_to(&alone), "somebody without the win says nothing of it");
        goal.see(&[129, 0], &alone);
        assert!(!goal.is_open_to(&alone) && goal.is_open_to(&both));
        goal.see(&[129, 2], &both);
        assert!(!goal.is_open_to(&both));
    }

    #[test]
    fn a_win_whose_byte_is_taken_for_a_counter_is_still_held() {
        let hoard = |mask| Hoard(vec![crate::counts::Entry { byte: 0, mask, kind: Kind::Item }]);
        assert!(wins(&hoard(1), &[1]).contains(&KRAID) && wins(&hoard(255), &[129]).contains(&KRAID) && !wins(&hoard(255), &[128]).contains(&KRAID));
    }

    #[test]
    fn steps_follow_the_roads_one_way() {
        let roads = FxHashSet::from_iter([([0, 0], [1, 0]), ([1, 0], [2, 0]), ([0, 0], [2, 0]), ([2, 0], [3, 0]), ([2, 0], [1, 0])]);
        assert_eq!(steps_to([2, 0], &roads), FxHashMap::from_iter([([2, 0], 0), ([1, 0], 1), ([0, 0], 1)]));
    }

    #[test]
    fn each_ring_has_its_share_however_many_stand_in_it() {
        let party = nearest_first(vec![(Id(1), 3, 5), (Id(2), 7, 100), (Id(3), 7, 300)]);
        let of = |k: usize| party[k].1 as f64;
        assert!((of(0) / (of(1) + of(2)) - 2.0).abs() < 1e-6 && (of(2) / of(1) - 3.0).abs() < 1e-6);
    }
}
