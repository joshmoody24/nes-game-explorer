//! Those of a crowd who are nearest to where it goes. Whom a try left nearer, or as near, is one of them at once: who goes is found anew but now and then
//! (choice.rs), and by that alone a crowd would come one step further each time.
#![forbid(unsafe_code)]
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
    /// The fewest any had as she was added: nobody has fewer now
    tries: u64,
    /// Those on each spot, some gone since
    spots: BTreeMap<Place, Vec<Goer>>,
}

impl Front {
    pub fn of<'a>(crowd: impl Iterator<Item = &'a Goer>) -> Self {
        let mut crowd: Vec<&Goer> = crowd.collect();
        crowd.sort_by_key(|goer| goer.price);
        let mut front = Front::default();
        crowd.into_iter().for_each(|goer| front.add(*goer));
        front
    }

    /// All of the cheapest room are as near.
    pub fn add(&mut self, goer: Goer) {
        let is_mate = |place: &Place| place.room() == goer.place.room();
        if self.is_empty() || goer.price < self.price {
            self.spots.retain(|place, _| is_mate(place));
            self.price = goer.price;
        } else if goer.price > self.price && !self.spots.keys().any(is_mate) {
            return;
        }
        self.tries = if self.is_empty() { goer.tries } else { self.tries.min(goer.tries) };
        self.spots.entry(goer.place).or_default().push(goer);
    }

    /// A spot has the turns of who was tried least on it by now, and shares them out: many saves on one are no more likely to come through. None: all are gone.
    pub fn pick(&mut self, archive: &Archive, dice: &mut Dice) -> Option<Goer> {
        let tries = |goer: &Goer| archive.find(goer.id).map(|save| save.tries);
        while !self.is_empty() {
            let spot = dice.below(self.spots.len() as u64) as usize;
            let (&place, goers) = self.spots.iter_mut().nth(spot)?;
            goers.retain(|goer| tries(goer).is_some());
            let turns: Vec<u64> = goers.iter().filter_map(tries).map(rarely_tried).collect();
            let Some(&most) = turns.iter().max() else {
                self.spots.remove(&place);
                continue;
            };
            if dice.chance(most as f64 / rarely_tried(self.tries) as f64) {
                return Some(goers[dice.drawn(&cumulative(turns).collect::<Vec<_>>())]);
            }
        }
        None
    }

    pub fn price(&self) -> u64 {
        self.price
    }

    pub fn is_at(&self, place: &Place) -> bool {
        self.spots.contains_key(place)
    }

    pub fn is_empty(&self) -> bool {
        self.spots.is_empty()
    }

    pub fn ids(&self) -> impl Iterator<Item = Id> + '_ {
        self.spots.values().flatten().map(|goer| goer.id)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::archive::Save;
    use crate::counts::{Entry, Hoard, Kind};
    use crate::keep::Visit;
    use crate::place::Point;

    fn goer(id: u64, room: i64, price: u64) -> Goer {
        Goer { id: Id(id), place: spot(room, id as i64), price, tries: 0 }
    }

    fn spot(room: i64, cell: i64) -> Place {
        let room: Point = [room, 0];
        Place::Scroll { room, cell: [cell, 0], health: None }
    }

    fn ids(front: &Front) -> Vec<u64> {
        front.ids().map(|id| id.0).collect()
    }

    #[test]
    fn nearest_are_all_of_the_cheapest_room() {
        let of = |goers: &[Goer]| ids(&Front::of(goers.iter()));
        assert_eq!(of(&[]), [0; 0]);
        assert_eq!(of(&[goer(1, 1, 9), goer(2, 2, 12), goer(3, 2, 5), goer(4, 2, 5)]), [2, 3, 4], "whatever each has to do by her own price");
        assert_eq!(of(&[goer(1, 1, 5), goer(2, 2, 5), goer(3, 3, 6)]), [1, 2], "two rooms as near");
    }

    #[test]
    fn who_comes_nearer_takes_the_turns_and_who_is_as_near_shares_them() {
        let mut front = Front::of([goer(2, 2, 12), goer(3, 2, 5)].iter());
        let mut joined = |goer| { front.add(goer); ids(&front) };
        assert_eq!(joined(goer(4, 1, 9)), [2, 3], "a room dearer than its cheapest");
        assert_eq!(joined(goer(5, 2, 20)), [2, 3, 5]);
        assert_eq!(joined(goer(6, 1, 5)), [6, 2, 3, 5]);
        assert_eq!(joined(goer(7, 2, 4)), [2, 3, 5, 7]);
        assert_eq!(joined(goer(8, 3, 3)), [8]);
        assert!(front.pick(&Archive::new(9), &mut Dice::new(&[1])).is_none());
        front.add(goer(9, 1, 9));
        assert_eq!(ids(&front), [9], "8 is gone");
    }

    #[test]
    fn who_was_rarely_tried_by_now_goes_more_often_and_those_on_one_spot_share_its_turns() {
        let (mut archive, mut dice) = (Archive::new(9), Dice::new(&[1]));
        let item = |byte| Entry { byte, mask: 1, kind: Kind::Item };
        archive.rehoard(Hoard(vec![item(0), item(1)]), Vec::new());
        let of = |id, cell, held: [u8; 2]| Save { place: spot(0, cell), visit: Visit { held: held.to_vec(), length: 1 }, parent: Id(0), position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 0, found: 0, ground: Id(id), came_in: None, state: Default::default() };
        let saves = [of(1, 1, [1, 0]), of(2, 1, [0, 1]), of(3, 2, [0, 0]), of(4, 3, [0, 0])];
        let goers: Vec<Goer> = (1..).map(Id).zip(&saves).map(|(id, save)| Goer::of(id, save, 5)).collect();
        (1..).map(Id).zip(saves).for_each(|(id, save)| assert!(archive.offer(id, save)));
        let mut front = Front::of(goers.iter());
        let mut turns = |archive: &Archive| {
            let picked: Vec<Id> = (0..9000).map(|_| front.pick(archive, &mut dice).unwrap().id).collect();
            goers.iter().map(|goer| (picked.iter().filter(|id| **id == goer.id).count() + 500) / 1000).collect::<Vec<_>>()
        };
        (0..8).for_each(|_| [3, 4].into_iter().for_each(|id| archive.tried(Id(id), None, 1)));
        assert_eq!(turns(&archive), [3, 3, 2, 2]);
        (0..8).for_each(|_| archive.tried(Id(1), None, 1));
        assert_eq!(turns(&archive), [1, 4, 2, 2], "a spot has the turns of who was tried least on it");
    }
}
