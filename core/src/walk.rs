//! Filling up for the fights to come: a try goes on from where the last one ended, unless she is simply poorer there. One in a thousand wins anything, so the wins must
//! fall on one line to add up.
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::collections::BTreeSet;

use crate::archive::Save;
use crate::counts::Kind;
use crate::lines::Id;
use crate::roads::To;
use crate::world::World;

const RARE: f64 = 0.05;

/// Whether she stands where a try that won one of these began.
fn stands_where_won<'a>(world: &'a World, supplies: &BTreeSet<usize>) -> impl Fn(&Save) -> bool + use<'a> {
    let rooms: BTreeSet<u32> = supplies.iter().flat_map(|&byte| world.roads.won_from(To::Won(byte, 255))).collect();
    move |save| world.room_of(&save.place).is_some_and(|room| rooms.contains(&room))
}

/// Whoever stands there, the fullest last: by the sum of the parts that she holds of the most anybody does. Of as full ones the least tried.
fn by_fullness(world: &World, supplies: &BTreeSet<usize>) -> Vec<Id> {
    let (hoard, is_there) = (&world.archive.hoard, stands_where_won(world, supplies));
    let most: Vec<(usize, u8)> = hoard.of(Kind::Proven).filter(|&k| supplies.contains(&hoard.0[k].byte))
        .map(|k| (k, world.archive.saves().map(|(_, save)| save.visit.held[k]).max().unwrap_or(0))).collect();
    let fullness = |save: &Save| most.iter().map(|&(k, most)| (u64::from(save.visit.held[k]) << 32) / u64::from(most.max(1))).sum::<u64>();
    let mut there: Vec<(u64, Reverse<u64>, Id)> = world.archive.saves().filter(|(_, save)| is_there(save)).map(|(id, save)| (fullness(save), Reverse(save.tries), id)).collect();
    there.sort_unstable();
    there.into_iter().map(|(.., id)| id).collect()
}

/// One for all threads: they start from the same moment, and the first who ends well moves it on.
#[derive(Default)]
pub struct Walk {
    now: Option<(Id, Save)>,
    /// Where it last won something, or began
    winner: Option<(Id, Save)>,
    /// Who it can begin at. From whom it began in vain may be about to lose what she holds: the next one's turn, until all had theirs
    beginners: Vec<Id>,
    /// Tries that ended well, and all, but for the rows after which it went back
    ended: [u64; 2],
    /// Of bad ends from the moment it stands at
    row: u32,
}

impl Walk {
    /// Where the next try starts. None: nobody stands where any of these was ever won.
    pub fn starts(&mut self, world: &World, supplies: &BTreeSet<usize>) -> Option<Id> {
        if self.now.is_none() {
            self.now = self.next_beginner(world).or_else(|| {
                self.beginners = by_fullness(world, supplies);
                self.next_beginner(world)
            });
            self.winner = self.now.clone();
        }
        self.now.as_ref().map(|(id, _)| *id)
    }

    pub fn stands(&self) -> Option<&Save> {
        self.now.as_ref().map(|(_, save)| save)
    }

    fn next_beginner(&mut self, world: &World) -> Option<(Id, Save)> {
        std::iter::from_fn(|| self.beginners.pop()).find_map(|id| Some((id, world.archive.find(id)?.clone())))
    }

    /// Whether it goes on from this end of a try; None: she didn't live. One that began at a moment that it has left moves it only if she won something.
    pub fn goes_on(&mut self, world: &World, supplies: &BTreeSet<usize>, start: Id, from: &Save, end: Option<&Save>) -> bool {
        let Some((now_id, now)) = &self.now else { return false };
        let is_poorer = |end: &Save| has_all_of(world, now, end) && !has_all_of(world, end, now);
        let is_late = *now_id != start;
        if end.is_some_and(|end| stands_where_won(world, supplies)(end) && !is_poorer(end) && !(is_late && has_all_of(world, from, end))) {
            self.ended = [self.ended[0] + 1, self.ended[1] + u64::from(self.row) + 1];
            self.row = 0;
            return true;
        }
        if !is_late {
            self.row += 1;
            let bad = 1.0 - (self.ended[0] + 1) as f64 / (self.ended[1] + 2) as f64;
            if bad.powi(self.row as i32) < RARE {
                self.goes_back();
            }
        }
        false
    }

    /// To its last winner; if it stands there already, it begins anew.
    fn goes_back(&mut self) {
        self.row = 0;
        let stood = self.now.take().map(|(id, _)| id);
        self.now = self.winner.take_if(|(id, _)| Some(*id) != stood);
        self.winner = self.now.clone();
    }

    pub fn moves(&mut self, world: &World, from: &Save, id: Id, end: Save) {
        if !has_all_of(world, from, &end) {
            self.winner = Some((id, end.clone()));
            self.beginners.clear();
        }
        self.now = Some((id, end));
    }
}

fn has_all_of(world: &World, one: &Save, other: &Save) -> bool {
    world.archive.hoard.covers(&one.visit.held, &other.visit.held, &[Kind::Proven])
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::counts::{Entry, Hoard};
    use crate::keep::Visit;
    use crate::place::Place;
    use crate::roads::{Holding, Stand};

    fn supplies() -> BTreeSet<usize> {
        BTreeSet::from([0, 1])
    }

    /// Two supplies, both won in room 0 alone. A third byte is proven too, but no fight uses it up.
    fn world() -> World {
        let mut world = World::new(vec![0; 3], &[], 100);
        world.archive.rehoard(Hoard((0..3).map(|byte| Entry { byte, mask: 255, kind: Kind::Proven }).collect()), Vec::new());
        world.rooms.extend([([0, 0], 0), ([1, 0], 1)]);
        world.roads.things = [(0, 255), (1, 255)].into();
        world.roads.ended(Stand { room: 0, before: None }, &Holding::default(), &[To::Won(0, 255), To::Won(1, 255)]);
        world
    }

    fn save(room: i64, cell: i64, [energy, shots]: [u8; 2]) -> Save {
        let place = Place::Scroll { room: [room, 0], cell: [cell, 0], pushed: None };
        Save { place, visit: Visit { held: [energy, shots, 0].into(), length: 1 }, parent: Id(0), position: [0, 0], look: Some(0), at: 0, tries: 0, ground: Id(0), before: None, came_in: None, state: Default::default() }
    }

    fn walk_at(id: u64, start: &Save) -> Walk {
        Walk { now: Some((Id(id), start.clone())), winner: Some((Id(id), start.clone())), ..Walk::default() }
    }

    #[test]
    fn it_goes_on_from_all_but_the_simply_poorer_where_wins_began_and_from_a_late_end_only_if_that_won() {
        let (world, start) = (world(), save(0, 0, [10, 47]));
        let mut walk = walk_at(1, &start);
        let mut goes_on = |from: u64, end: Option<Save>| walk.goes_on(&world, &supplies(), Id(from), &start, end.as_ref());
        assert_eq!([[9, 47], [10, 46], [10, 47], [13, 20]].map(|held| goes_on(1, Some(save(0, 1, held)))), [false, false, true, true]);
        assert!(!goes_on(1, None) && !goes_on(1, Some(save(1, 0, [13, 47]))), "nobody ever won anything from room 1");
        assert_eq!([[10, 47], [13, 20], [9, 47]].map(|held| goes_on(7, Some(save(0, 1, held)))), [false, true, false]);
    }

    #[test]
    fn after_a_rare_row_of_bad_ends_it_is_back_at_its_last_winner_and_if_it_stood_there_begins_anew() {
        let (world, start) = (world(), save(0, 0, [10, 47]));
        let mut walk = walk_at(1, &start);
        walk.moves(&world, &start, Id(2), save(0, 1, [13, 40]));
        walk.moves(&world, &save(0, 1, [13, 40]), Id(3), save(0, 2, [13, 40]));
        let mut stands = |from: u64| { walk.goes_on(&world, &supplies(), Id(from), &start, None); walk.now.as_ref().map(|(id, _)| id.0) };
        assert_eq!([3, 3, 3, 3].map(&mut stands), [Some(3); 4]);
        assert_eq!(stands(1), Some(3), "of a late one nobody asks how it ended");
        assert_eq!(stands(3), Some(2), "five in a row at even odds");
        assert_eq!([2, 2, 2, 2, 2].map(&mut stands), [Some(2), Some(2), Some(2), Some(2), None], "a row that was given up makes the next no longer");
    }

    #[test]
    fn it_begins_at_the_fullest_who_stand_where_wins_began_the_least_tried_first_and_each_once() {
        let mut world = world();
        let offer = |world: &mut World, id, one| assert!(world.archive.offer(Id(id), one));
        for (id, one) in (1..).zip([save(0, 1, [10, 40]), save(0, 2, [10, 40]), save(0, 3, [9, 40]), save(1, 1, [20, 40]), save(0, 4, [15, 1])]) {
            offer(&mut world, id, one);
        }
        world.archive.tried(Id(1), None, 0);
        let mut walk = Walk::default();
        let begins = |world: &World, walk: &mut Walk| { walk.now = None; walk.starts(world, &supplies()).map(|id| id.0) };
        assert_eq!([0; 3].map(|_| begins(&world, &mut walk)), [Some(2), Some(1), Some(3)], "10/20 + 40/40, twice, and 9/20 + 40/40");
        world.archive.lose(&[Id(5)]);
        assert_eq!(begins(&world, &mut walk), Some(2), "all had their turn, but for who is gone");
        offer(&mut world, 6, save(0, 5, [30, 30]));
        assert_eq!(begins(&world, &mut walk), Some(1));
        walk.moves(&world, &save(0, 0, [10, 30]), Id(7), save(0, 6, [30, 30]));
        assert_eq!(begins(&world, &mut walk), Some(6), "after a win who is fullest is asked anew");
        assert_eq!(Walk::default().starts(&World::new(Vec::new(), &[], 9), &supplies()), None);
    }
}
