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

#[cfg(test)]
mod tests {
    use super::*;

    const SHOTS: Win = (7, 255);
    const KEY: Win = (3, 4);

    fn shots(many: u32) -> Much {
        [(SHOTS, many)].into()
    }

    fn needs(plan: &[Checkpoint]) -> Vec<(i64, u32)> {
        plan.iter().map(|one| (one.room[0], one.need[&SHOTS])).collect()
    }

    #[test]
    fn before_a_barrier_she_needs_what_it_takes_and_what_comes_after_it() {
        let line = [([0, 0], shots(50)), ([1, 0], shots(50)), ([2, 0], shots(34))];
        assert_eq!(needs(&backward(&line, &shots(30), &shots(27))), [(0, 47), (1, 47), (2, 31)]);
    }

    #[test]
    fn what_she_finds_on_the_way_she_need_not_bring_but_it_is_no_help_further_on() {
        let line = [([0, 0], shots(5)), ([1, 0], shots(2)), ([2, 0], shots(40))];
        assert_eq!(needs(&backward(&line, &shots(40), &shots(20))), [(0, 3), (1, 0), (2, 20)]);
    }

    #[test]
    fn a_room_that_few_lines_went_through_is_no_checkpoint_and_of_the_rest_the_middle_counts() {
        let line = |needs: &[(i64, u32)]| needs.iter().map(|(x, many)| Checkpoint { room: [*x, 0], need: shots(*many) }).collect::<Plan>();
        let lines = [line(&[(9, 99), (0, 5), (2, 1)]), line(&[(0, 7), (1, 6), (2, 2)]), line(&[(0, 90), (2, 80)]), line(&[(4, 1)])];
        assert_eq!(needs(&from_room(&lines, [0, 0]).unwrap()), [(0, 7), (2, 2)]);
        assert_eq!(from_room(&lines, [8, 0]), None);
    }

    #[test]
    fn what_most_came_without_is_not_needed() {
        let with_key: Much = [(SHOTS, 5), (KEY, 1)].into();
        assert_eq!(middle_of_each(&[&shots(5), &with_key, &shots(6)])[&KEY], 0);
        assert_eq!(middle_of_each(&[&with_key, &with_key, &shots(6)])[&KEY], 1);
    }

    #[test]
    fn she_is_short_of_what_is_missing_alone() {
        let need: Much = [(SHOTS, 88), (KEY, 1)].into();
        assert_eq!(lacks(&need, &[(SHOTS, 50), (KEY, 1)].into()), shots(38));
        assert_eq!(lacks(&need, &[(SHOTS, 88)].into()), [(KEY, 1)].into());
    }

    #[test]
    fn junk_goes_in_one_go_and_of_two_things_needed_together_both_stay() {
        let things: Vec<u32> = (0..17).collect();
        let mut asked = 0;
        assert_eq!(trimmed(&things, |_| { asked += 1; true }), Some(vec![]));
        assert_eq!(asked, 1);
        let mut took = trimmed(&things, |some| some.contains(&4) && some.contains(&11)).unwrap();
        took.sort();
        assert_eq!(took, [4, 11]);
        assert_eq!(trimmed(&things, |_| false), None);
        assert_eq!([1, 5, 9].map(|enough| least(9, |many| many >= enough)), [1, 5, 9]);
    }
}
