//! Those of a crowd who are nearest to where it goes. Whom a try left nearer, or as near, is one of them at once: who goes is found anew but now and then
//! (choice.rs), and by that alone a crowd would come one step further each time.
#![forbid(unsafe_code)]
use std::cmp::Ordering;
use std::collections::BTreeMap;

use crate::archive::Archive;
use crate::choice::{cumulative, rarely_tried};
use crate::dice::Dice;
use crate::goals::Goer;
use crate::lines::Id;
use crate::place::Place;

#[derive(Default)]
pub struct Front {
    /// Of the nearest room
    price: u64,
    goers: Vec<Goer>,
}

impl Front {
    pub fn of<'a>(crowd: impl Iterator<Item = &'a Goer>) -> Self {
        let mut crowd: Vec<&Goer> = crowd.collect();
        crowd.sort_by_key(|goer| goer.price);
        let mut front = Front::default();
        crowd.into_iter().for_each(|goer| front.add(*goer));
        front
    }

    pub fn ids(&self) -> impl Iterator<Item = Id> + '_ {
        self.goers.iter().map(|goer| goer.id)
    }

    pub fn is_empty(&self) -> bool {
        self.goers.is_empty()
    }

    /// A save made since. Those she bettered go at once: they would take her spot's turns until each is drawn.
    pub fn join(&mut self, goer: Goer, archive: &Archive) {
        self.goers.retain(|other| other.place != goer.place || archive.find(other.id).is_some());
        self.add(goer);
    }

    /// The nearest room counts first, then the steps inside it.
    fn add(&mut self, goer: Goer) {
        let is_mate = |other: &Goer| other.place.room() == goer.place.room();
        let mate = self.goers.iter().find(|other| is_mate(other));
        let nearer = match mate {
            Some(mate) => goer.steps.cmp(&mate.steps),
            None if self.is_empty() => Ordering::Less,
            None => goer.price.cmp(&self.price),
        };
        let has_mate = mate.is_some();
        if nearer == Ordering::Greater {
            return;
        }
        if nearer == Ordering::Less {
            self.goers.retain(|other| has_mate && !is_mate(other));
        }
        self.price = if has_mate { self.price.min(goer.price) } else { goer.price };
        self.goers.push(goer);
    }

    pub fn leave(&mut self, id: Id) {
        self.goers.retain(|goer| goer.id != id);
    }

    /// A spot has the turns of who was tried least on it, and shares them out: many saves on one are no more likely to come through.
    pub fn pick(&self, dice: &mut Dice) -> Goer {
        let mut spots: BTreeMap<Place, (u64, u64)> = BTreeMap::new();
        for goer in &self.goers {
            let (most, sum) = spots.entry(goer.place).or_default();
            (*most, *sum) = ((*most).max(rarely_tried(goer.tries)), *sum + rarely_tried(goer.tries));
        }
        let weight = |goer: &Goer| { let (most, sum) = spots[&goer.place]; (rarely_tried(goer.tries) * most / sum).max(1) };
        self.goers[dice.drawn(&cumulative(self.goers.iter().map(weight).collect()).collect::<Vec<_>>())]
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::place::Point;

    fn goer(id: u64, room: i64, price: u64, steps: u32) -> Goer {
        Goer { id: Id(id), place: spot(room, id as i64), price, tries: 0, steps }
    }

    fn spot(room: i64, cell: i64) -> Place {
        let room: Point = [room, 0];
        Place::Scroll { room, cell: [cell, 0], health: None }
    }

    fn ids(front: &Front) -> Vec<u64> {
        front.goers.iter().map(|goer| goer.id.0).collect()
    }

    const UNKNOWN: u32 = u32::MAX;

    #[test]
    fn nearest_is_the_cheapest_room_and_in_it_the_fewest_steps() {
        let of = |goers: &[Goer]| ids(&Front::of(goers.iter()));
        assert_eq!(of(&[]), [0; 0]);
        assert_eq!(of(&[goer(1, 1, 9, 1), goer(2, 2, 5, 3), goer(3, 2, 5, 2), goer(4, 2, 5, UNKNOWN)]), [3]);
        assert_eq!(of(&[goer(1, 1, 9, 1), goer(2, 2, 12, 2), goer(3, 2, 5, 3)]), [2], "the dearer save of the nearest room stands better");
        assert_eq!(of(&[goer(1, 1, 5, 1), goer(2, 2, 5, 3), goer(3, 2, 5, 4)]), [1, 2], "two rooms as near");
    }

    #[test]
    fn who_comes_nearer_takes_the_turns_and_who_is_as_near_shares_them() {
        let mut front = Front::of([goer(2, 2, 12, 2), goer(3, 2, 5, 3)].iter());
        let mut joined = |goer| { front.add(goer); ids(&front) };
        assert_eq!(joined(goer(4, 1, 9, 1)), [2], "a room dearer than its cheapest");
        assert_eq!(joined(goer(5, 2, 5, 2)), [2, 5]);
        assert_eq!(joined(goer(6, 2, 5, 3)), [2, 5]);
        assert_eq!(joined(goer(7, 2, 20, 1)), [7]);
        assert_eq!(joined(goer(8, 1, 5, 9)), [7, 8]);
        assert_eq!(joined(goer(9, 3, 4, UNKNOWN)), [9]);
        assert_eq!(joined(goer(10, 2, 5, 0)), [9]);
        front.leave(Id(9));
        assert!(front.is_empty());
    }

    /// Of 9000 turns, in thousands.
    fn turns(goers: &[Goer]) -> Vec<u64> {
        let (front, mut dice) = (Front::of(goers.iter()), Dice::new(&[1]));
        let picked: Vec<Id> = (0..9000).map(|_| front.pick(&mut dice).id).collect();
        goers.iter().map(|goer| (picked.iter().filter(|id| **id == goer.id).count() as u64 + 500) / 1000).collect()
    }

    #[test]
    fn who_was_rarely_tried_goes_more_often_and_those_on_one_spot_share_its_turns() {
        let goer = |id, cell, tries| Goer { id: Id(id), place: spot(0, cell), price: 5, tries, steps: 2 };
        assert_eq!(turns(&[goer(1, 1, 0), goer(2, 1, 0), goer(3, 2, 8), goer(4, 3, 8)]), [3, 3, 2, 2]);
    }
}
