//! Filling up for the fights to come: a try goes on from where the last one ended, unless she is simply poorer there. One in a thousand wins anything, so the wins must
//! fall on one line to add up.
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::collections::{BTreeMap, BTreeSet, BinaryHeap};

use crate::archive::Save;
use crate::counts::Kind;
use crate::lines::Id;
use crate::roads::To;
use crate::world::World;

const RARE: f64 = 0.05;

/// The rooms where tries that won one of these began
fn won_in(world: &World, supplies: &BTreeSet<usize>) -> BTreeSet<u32> {
    supplies.iter().flat_map(|&byte| world.roads.won_from(To::Won(byte, 255))).collect()
}

fn stands_in(world: &World, rooms: &BTreeSet<u32>, save: &Save) -> bool {
    world.room_of(&save.place).is_some_and(|room| rooms.contains(&room))
}

/// The higher the sooner: how full she is, by the sum of the parts that she holds of the most anybody does; of as full ones the least tried, then the oldest.
type Rank = (u64, Reverse<u64>, Reverse<Id>);

/// Who stands where wins began. Reading all saves takes long while everybody waits, so later only those made since are read. Good for one round: after it saves may
/// hold something else (Choice::new_round).
#[derive(Default)]
struct Candidates {
    rooms: BTreeSet<u32>,
    /// Of each supply, the most anybody holds
    most: BTreeMap<usize, u8>,
    /// By their ranks when they were last looked at. Nobody's rank rises, for tries and the most anybody holds only grow.
    ranked: BinaryHeap<Rank>,
    /// The newest save that was read
    read: Id,
}

impl Candidates {
    fn catch_up(&mut self, world: &World, supplies: &BTreeSet<usize>) {
        let archive = &world.archive;
        let rooms = won_in(world, supplies);
        let most: BTreeMap<usize, u8> = archive.hoard.of(Kind::Proven).filter(|&k| supplies.contains(&archive.hoard.0[k].byte)).map(|k| (k, 0)).collect();
        if rooms != self.rooms || !most.keys().eq(self.most.keys()) {
            *self = Candidates { rooms, most, ..Candidates::default() };
        }
        for (_, save) in archive.since(self.read) {
            self.most.iter_mut().for_each(|(&k, most)| *most = save.visit.held[k].max(*most));
        }
        let news: Vec<Rank> = archive.since(self.read).filter(|(_, save)| stands_in(world, &self.rooms, save)).map(|(id, save)| self.rank(id, save)).collect();
        self.ranked.extend(news);
        self.read = archive.newest();
    }

    /// To the unit, for she is to go on filling up
    fn rank(&self, id: Id, save: &Save) -> Rank {
        let full = |(&k, &most): (&usize, &u8)| (u64::from(save.visit.held[k]) << 32) / u64::from(most.max(1));
        (self.most.iter().map(full).sum(), Reverse(save.tries), Reverse(id))
    }

    /// Whoever is gone or left out is forgotten.
    fn first(&mut self, world: &World, but_for: &BTreeSet<Id>) -> Option<Id> {
        while let Some(old) = self.ranked.pop() {
            let Reverse(id) = old.2;
            let Some(save) = world.archive.find(id).filter(|_| !but_for.contains(&id)) else { continue };
            let now = self.rank(id, save);
            self.ranked.push(now);
            if now == old {
                return Some(id);
            }
        }
        None
    }
}

/// One for all threads: they start from the same moment, and the first who ends well moves it on.
#[derive(Default)]
pub struct Walk {
    now: Option<(Id, Save)>,
    candidates: Candidates,
    /// Where it last won something, or began
    winner: Option<(Id, Save)>,
    /// Where it gave up: she may be about to lose what she holds. Nobody begins there again before all others had their turn
    in_vain: BTreeSet<Id>,
    /// Tries that ended well, and all, but for the rows after which it went back
    ended: [u64; 2],
    /// Of bad ends from the moment it stands at
    row: u32,
}

impl Walk {
    /// Where the next try starts. None: nobody stands where any of these was ever won.
    pub fn starts(&mut self, world: &World, supplies: &BTreeSet<usize>) -> Option<Id> {
        if self.now.is_none() {
            self.candidates.catch_up(world, supplies);
            let id = self.candidates.first(world, &self.in_vain).or_else(|| {
                if std::mem::take(&mut self.in_vain).is_empty() {
                    return None;
                }
                self.candidates = Candidates::default();
                self.candidates.catch_up(world, supplies);
                self.candidates.first(world, &self.in_vain)
            })?;
            self.now = Some((id, world.archive.find(id)?.clone()));
            self.winner = self.now.clone();
        }
        self.now.as_ref().map(|(id, _)| *id)
    }

    pub fn stands(&self) -> Option<&Save> {
        self.now.as_ref().map(|(_, save)| save)
    }

    /// Whether it goes on from this end of a try; None: she didn't live. One that began at a moment that it has left moves it only if she won something.
    pub fn goes_on(&mut self, world: &World, supplies: &BTreeSet<usize>, start: Id, from: &Save, end: Option<&Save>) -> bool {
        let Some((now_id, now)) = &self.now else { return false };
        let is_poorer = |end: &Save| has_all_of(world, now, end) && !has_all_of(world, end, now);
        let is_late = *now_id != start;
        if end.is_some_and(|end| stands_in(world, &won_in(world, supplies), end) && !is_poorer(end) && !(is_late && has_all_of(world, from, end))) {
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
        if self.now.is_none() {
            self.in_vain.extend(stood);
        }
    }

    pub fn moves(&mut self, world: &World, from: &Save, id: Id, end: Save) {
        if !has_all_of(world, from, &end) {
            self.winner = Some((id, end.clone()));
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
        Save::there(place, vec![energy, shots, 0])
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
    fn it_begins_at_the_fullest_of_now_who_stand_where_wins_began_the_least_tried_first_and_where_it_gave_up_last() {
        let mut world = world();
        let offer = |world: &mut World, id, one| assert!(world.archive.offer(Id(id), one));
        for (id, one) in (1..).zip([save(0, 1, [10, 40]), save(0, 2, [10, 40]), save(0, 3, [10, 40]), save(0, 4, [9, 40]), save(1, 1, [20, 40])]) {
            offer(&mut world, id, one);
        }
        world.archive.tried(Id(1), None, 0);
        let mut walk = Walk::default();
        let begins = |world: &World, walk: &mut Walk| walk.starts(world, &supplies()).map(|id| id.0);
        let gives_up = |walk: &mut Walk| while walk.now.is_some() { walk.goes_back() };
        assert_eq!([0; 2].map(|_| { gives_up(&mut walk); begins(&world, &mut walk) }), [Some(2), Some(3)], "of as full ones the least tried, then the oldest");
        walk.moves(&world, &save(0, 3, [10, 40]), Id(6), save(0, 5, [11, 40]));
        offer(&mut world, 6, save(0, 5, [11, 40]));
        offer(&mut world, 7, save(0, 6, [10, 40]));
        assert_eq!([0; 4].map(|_| { gives_up(&mut walk); begins(&world, &mut walk) }), [Some(3), Some(7), Some(1), Some(4)], "not again where it won and gave up, nor at 2; who was made since comes at once");
        offer(&mut world, 8, save(0, 7, [30, 30]));
        assert_eq!([0; 2].map(|_| { gives_up(&mut walk); begins(&world, &mut walk) }), [Some(8); 2], "30/30 + 30/40 is more than 11/30 + 40/40, and then all had their turn");
        assert_eq!(Walk::default().starts(&World::new(Vec::new(), &[], 9), &supplies()), None);
    }

    #[test]
    fn who_begins_is_whoever_would_if_all_saves_were_read_anew() {
        let mut world = world();
        let mut walk = Walk::default();
        let mut begins = |world: &World| {
            walk.now = None;
            let id = walk.starts(world, &supplies()).map(|id| id.0);
            assert_eq!(id, Walk::default().starts(world, &supplies()).map(|id| id.0));
            id
        };
        assert_eq!(begins(&world), None);
        for (id, one) in (1..).zip([save(0, 1, [10, 40]), save(0, 2, [20, 10]), save(1, 1, [15, 41])]) {
            assert!(world.archive.offer(Id(id), one));
        }
        assert_eq!(begins(&world), Some(1), "10/20 + 40/41 is more than 20/20 + 10/41");
        assert!(world.archive.offer(Id(4), save(1, 2, [5, 200])));
        assert_eq!(begins(&world), Some(2), "of the shots nobody there holds much any more");
        world.roads.ended(Stand { room: 1, before: None }, &Holding::default(), &[To::Won(1, 255)]);
        assert_eq!(begins(&world), Some(4), "from there somebody won too by now");
        assert!(world.archive.offer(Id(5), save(1, 2, [6, 200])) && world.archive.find(Id(4)).is_none());
        assert_eq!(begins(&world), Some(5));
        assert!(world.archive.offer(Id(6), save(1, 3, [6, 200])));
        assert_eq!(begins(&world), Some(5), "of equals the older");
        world.archive.tried(Id(5), None, 0);
        assert_eq!(begins(&world), Some(6), "tried less by now");
    }
}
