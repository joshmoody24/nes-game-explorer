//! Those of a crowd who are nearest to where it goes. Whom a try left nearer, or as near, is one of them at once: who goes is found anew but now and then
//! (choice.rs), and by that alone a crowd would come one step further each time.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;

use crate::archive::Archive;
use crate::choice::{cumulative, rarely_tried, turns_at};
use crate::dice::Dice;
use crate::goals::Goer;
use crate::lines::Id;
use crate::place::{Place, Point};
use crate::roads::Price;

#[derive(Default)]
pub struct Front {
    /// From the nearest spot; what was drawn since says only which of the spots is next
    price: u64,
    /// Where that is
    room: Option<Point>,
    spots: BTreeMap<Place, Spot>,
}

/// Who was drawn, and whether she takes her turn: else it is everybody's again, and no try.
pub struct Turn {
    pub goer: Goer,
    pub is_taken: bool,
}

impl Turn {
    pub fn of(goer: Goer, archive: &Archive, dice: &mut Dice) -> Self {
        Turn { goer, is_taken: archive.find(goer.id).is_some_and(|save| dice.chance(save.takes())) }
    }
}

struct Spot {
    /// By all tries from there that had ended when the last of its goers was added
    price: Price,
    /// Turns taken since: a spot that many try at once, or that lets nobody through, is dearer at once
    picked: u64,
    /// Some gone since
    goers: Vec<Goer>,
}

impl Front {
    pub fn of<'a>(crowd: impl Iterator<Item = &'a Goer>) -> Self {
        let mut crowd: Vec<&Goer> = crowd.collect();
        crowd.sort_by_key(|goer| goer.price.tries());
        let mut front = Front::default();
        crowd.into_iter().for_each(|goer| front.add(*goer));
        front
    }

    /// All of the nearest one's room come along.
    pub fn add(&mut self, goer: Goer) {
        let is_mate = |place: &Place| place.room() == goer.place.room();
        let price = goer.price.tries();
        if self.is_empty() || price < self.price {
            self.spots.retain(|place, _| is_mate(place));
        } else if price > self.price && !self.spots.keys().any(is_mate) {
            return;
        }
        let spot = self.spots.entry(goer.place).or_insert(Spot { price: goer.price, picked: 0, goers: Vec::new() });
        (spot.price, spot.picked) = (goer.price, 0);
        spot.goers.push(goer);
        self.reckon();
    }

    fn reckon(&mut self) {
        (self.price, self.room) = self.spots.iter().map(|(place, spot)| (spot.price.tries(), place.room())).min().unwrap_or_default();
    }

    /// Twice as dear a spot, half as often; and whoever is on it shares its turns: many saves on one are no more likely to come through. None: all are gone.
    pub fn pick(&mut self, archive: &Archive, dice: &mut Dice) -> Option<Turn> {
        let tries = |goer: &Goer| archive.find(goer.id).map(|save| save.tries);
        while !self.is_empty() {
            let turns: Vec<u64> = cumulative(self.spots.values().map(|spot| turns_at(spot.price.after(spot.picked))).collect()).collect();
            let (&place, Spot { picked, goers, .. }) = self.spots.iter_mut().nth(dice.drawn(&turns))?;
            goers.retain(|goer| tries(goer).is_some());
            let turns: Vec<u64> = cumulative(goers.iter().filter_map(tries).map(rarely_tried).collect()).collect();
            if !goers.is_empty() {
                let turn = Turn::of(goers[dice.drawn(&turns)], archive, dice);
                *picked += u64::from(turn.is_taken);
                return Some(turn);
            }
            self.spots.remove(&place);
            self.reckon();
        }
        None
    }

    pub fn price(&self) -> u64 {
        self.price
    }

    #[cfg(test)]
    pub fn goer(&self, id: Id) -> Option<Goer> {
        self.spots.values().flat_map(|spot| &spot.goers).find(|goer| goer.id == id).copied()
    }

    pub fn room(&self) -> Option<Point> {
        self.room
    }

    pub fn is_empty(&self) -> bool {
        self.spots.is_empty()
    }

    pub fn ids(&self) -> impl Iterator<Item = Id> + '_ {
        self.spots.values().flat_map(|spot| &spot.goers).map(|goer| goer.id)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::archive::Save;
    use crate::counts::{Entry, Hoard, Kind};
    use crate::keep::Visit;

    fn goer(id: u64, room: i64, price: u64) -> Goer {
        Goer { id: Id(id), place: spot(room, id as i64), price: price.into(), tries: 0 }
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
    fn a_spot_has_turns_by_its_price_and_those_on_it_share_them() {
        let (mut archive, mut dice) = (Archive::new(9), Dice::new(&[1]));
        let item = |byte| Entry { byte, mask: 1, kind: Kind::Item };
        archive.rehoard(Hoard(vec![item(0), item(1)]), Vec::new());
        let of = |id, cell, held: [u8; 2]| Save { place: spot(0, cell), visit: Visit { held: held.to_vec(), length: 1 }, parent: Id(0), position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 0, stayed: 0, found: 0, ground: Id(id), before: None, came_in: None, state: Default::default() };
        let saves = [of(1, 1, [1, 0]), of(2, 1, [0, 1]), of(3, 2, [0, 0]), of(4, 3, [0, 0])];
        let goers: Vec<Goer> = (1..).map(Id).zip(&saves).map(|(id, save)| Goer::of(id, save, (1 << 30).into())).collect();
        (1..).map(Id).zip(saves).for_each(|(id, save)| assert!(archive.offer(id, save)));
        let mut front = Front::of(goers.iter());
        let mut turns = |front: &mut Front, archive: &Archive| {
            let picked: Vec<Id> = (0..9000).map(|_| front.pick(archive, &mut dice).unwrap().goer.id).collect();
            goers.iter().map(|goer| (picked.iter().filter(|id| **id == goer.id).count() + 500) / 1000).collect::<Vec<_>>()
        };
        assert_eq!(turns(&mut front, &archive), [2, 2, 3, 3], "each of two on one spot has half of its turns");
        (0..8).for_each(|_| archive.tried(Id(1), None, 1, false));
        assert_eq!(turns(&mut front, &archive), [1, 2, 3, 3], "who was rarely tried by now more");
        front.add(Goer { price: (1 << 31).into(), ..goers[3] });
        assert_eq!(turns(&mut front, &archive), [1, 3, 4, 2], "twice as dear, half as often");
    }

    #[test]
    fn a_room_whose_spots_all_grew_dear_gives_way_to_another() {
        let mut front = Front::of([goer(1, 1, 5)].iter());
        front.add(goer(2, 2, 20));
        assert_eq!(ids(&front), [1]);
        front.add(goer(1, 1, 30));
        assert_eq!(front.price(), 30);
        front.add(goer(2, 2, 20));
        assert_eq!(ids(&front), [2]);
    }

    #[test]
    fn a_spot_drawn_often_grows_dear_at_once() {
        let mut archive = Archive::new(9);
        let save = |cell| Save { place: spot(0, cell), visit: Visit { held: Vec::new(), length: 1 }, parent: Id(0), position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 0, stayed: 0, found: 0, ground: Id(cell as u64), before: None, came_in: None, state: Default::default() };
        let mut add = |front: &mut Front, id: u64| {
            assert!(archive.offer(Id(id), save(id as i64)));
            front.add(Goer::of(Id(id), &save(id as i64), 1.into()));
        };
        let mut front = Front::default();
        add(&mut front, 1);
        add(&mut front, 2);
        let mut dice = Dice::new(&[1]);
        let mut of_the_first = |front: &mut Front| (0..1000).filter(|_| front.pick(&archive, &mut dice).unwrap().goer.id == Id(1)).count();
        front.add(Goer::of(Id(2), &save(2), 100.into()));
        let first = of_the_first(&mut front);
        assert!((400..650).contains(&first), "{first}: a hundred times cheaper, but for the first draws alone");
        assert_eq!(front.price(), 1, "whoever goes from elsewhere has no more turns for it");
        front.add(Goer::of(Id(1), &save(1), 700.into()));
        assert_eq!(front.spots[&spot(0, 1)].price.after(front.spots[&spot(0, 1)].picked), 700, "a new save's price has all tries in it that ended");
        (0..99).for_each(|_| archive.tried(Id(1), None, 1, true));
        let taken: Vec<bool> = (0..999).filter_map(|_| front.pick(&archive, &mut dice)).filter(|turn| turn.goer.id == Id(1)).map(|turn| turn.is_taken).collect();
        assert_eq!(front.spots[&spot(0, 1)].picked, taken.iter().filter(|taken| **taken).count() as u64, "a turn let pass is no try");
        assert!(taken.contains(&false));
    }
}
