//! Is she full enough? A plan is a list of checkpoints on the way to a goal, each a room and how much she should come in with, worked out backward from the goal. What the stretches
//! took is found out in made.rs. What a room or a thing is, nobody here knows.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};

use crate::dreams::Win;
use crate::place::Point;

pub mod made;

/// So much of each thing; what isn't named is none. An amount is a rank (made.rs, Ranks)
pub type Much = BTreeMap<Win, u32>;

#[derive(Clone, Debug, PartialEq)]
pub struct Checkpoint {
    pub room: Point,
    pub need: Much,
}

/// First to last
pub type Plan = Vec<Checkpoint>;

/// What this one line shows: before each stretch she needs what she needs after it and what she lost on it. held: as she came into each room for the last time; last: what
/// is needed where the line ends.
pub fn backward(line: &[(Point, Much)], end: &Much, last: &Much) -> Plan {
    let mut after = end;
    let mut plan: Plan = line.iter().rev().scan(last.clone(), |need, (room, before)| {
        *need = need.iter().map(|(thing, need)| (*thing, (need + of(before, thing)).saturating_sub(of(after, thing)))).collect();
        after = before;
        Some(Checkpoint { room: *room, need: need.clone() })
    }).collect();
    plan.reverse();
    plan
}

/// From this room on, the rooms that half of the lines through it went through, and in each the middle of what they needed there. None: no line came through.
pub fn from_room(lines: &[Plan], room: Point) -> Option<Plan> {
    let on: Vec<&[Checkpoint]> = lines.iter().filter_map(|line| Some(&line[line.iter().position(|one| one.room == room)?..])).collect();
    let rooms: BTreeSet<Point> = on.iter().flat_map(|line| line.iter().map(|one| one.room)).collect();
    let mut plan: Vec<(usize, Checkpoint)> = rooms.into_iter().filter_map(|room| {
        let (to_go, needs): (Vec<usize>, Vec<&Much>) = on.iter().filter_map(|line| line.iter().position(|one| one.room == room).map(|at| (line.len() - at, &line[at].need))).unzip();
        (2 * needs.len() >= on.len()).then(|| (middle(to_go), Checkpoint { room, need: middle_of_each(&needs) }))
    }).collect();
    plan.sort_by_key(|(to_go, _)| std::cmp::Reverse(*to_go));
    (!on.is_empty()).then(|| plan.into_iter().map(|(_, one)| one).collect())
}

/// What more than half of them don't need isn't needed.
pub fn middle_of_each(needs: &[&Much]) -> Much {
    let things: BTreeSet<Win> = needs.iter().flat_map(|need| need.keys().copied()).collect();
    things.into_iter().map(|thing| (thing, middle(needs.iter().map(|need| of(need, &thing)).collect()))).collect()
}

/// The lower one of two in the middle
pub fn middle<T: Ord + Copy>(mut those: Vec<T>) -> T {
    those.sort_unstable();
    those[(those.len() - 1) / 2]
}

/// What she is short of
pub fn lacks(need: &Much, held: &Much) -> Much {
    need.iter().map(|(thing, need)| (*thing, need.saturating_sub(of(held, thing)))).filter(|(_, lacks)| *lacks > 0).collect()
}

fn of(much: &Much, thing: &Win) -> u32 {
    much.get(thing).copied().unwrap_or(0)
}

/// The fewest of these that are enough, one after the other left out only if it still is without. None: not even all.
pub fn trimmed<T: Clone>(things: &[T], mut is_enough: impl FnMut(&[T]) -> bool) -> Option<Vec<T>> {
    if is_enough(&[]) { return Some(Vec::new()) }
    if !is_enough(things) { return None }
    let (mut took, mut rest) = (Vec::new(), things.to_vec());
    while !is_enough(&took) {
        // With took and rest it is, always: so the last of the shortest beginning of rest that is enough beside took is needed
        rest.truncate(least(rest.len() as u32, |many| is_enough(&[&took[..], &rest[..many as usize]].concat())) as usize);
        took.extend(rest.pop());
    }
    Some(took)
}

/// By halves: how much is enough, where so much is known to be and none not to
pub fn least(enough: u32, mut is_enough: impl FnMut(u32) -> bool) -> u32 {
    let (mut works, mut fails) = (enough, 0);
    while works - fails > 1 {
        let half = fails + (works - fails) / 2;
        *if is_enough(half) { &mut works } else { &mut fails } = half;
    }
    works
}
