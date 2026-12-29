//! Who of those who go toward an end has the next turn: half of the turns are the nearest's, half anybody's, for a price is a guess. Each turn makes the way one try
//! dearer for all who have the same as she and stand in one room with her. Only who is nearer counts, never by how much: what is still to come once somebody has got
//! there costs all of them the same.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

use crate::archive::{Archive, Save};
use crate::choice::{cumulative, rarely_tried};
use crate::dice::Dice;
use crate::goals::{Aim, Asks, Means};
use crate::lines::Id;
use crate::place::{Place, Point};
use crate::roads::{Far, Holding};
use crate::world::World;

/// Who goes toward an end
#[derive(Default)]
pub struct Toward {
    pub end: Point,
    pub asks: Asks,
    /// The rooms that dreams came to it from
    pub doors: BTreeSet<Point>,
    /// How many more know no way
    pub lost: usize,
    ways: BTreeMap<Arc<Means>, Ways>,
    groups: BTreeMap<Group, Spots>,
    /// Every group by its price: what its way costs, and a try for each turn it had since who goes was found. All were in vain, for whoever comes nearer is in another
    /// group from then on.
    row: BTreeSet<(u64, Group)>,
}

/// From every room: on to the end, and to win first what they lack, or more of an amount
type Ways = [Arc<Far>; 2];

/// Those who stand in one room, have as much left to do and the same to go with
type Group = (Point, Cost, Arc<Means>);

/// How many tries, and whether she goes to win something first
type Cost = (u64, bool);

/// Some gone since
type Spots = BTreeMap<Place, Vec<Id>>;

/// Any spot, and on it more often who was rarely tried. None: all are gone.
fn any_of(spots: &mut Spots, archive: &Archive, dice: &mut Dice) -> Option<Id> {
    let tries = |id: &Id| archive.find(*id).map(|save| save.tries);
    while !spots.is_empty() {
        let at = dice.below(spots.len() as u64) as usize;
        let (&spot, those) = spots.iter_mut().nth(at)?;
        those.retain(|id| tries(id).is_some());
        if !those.is_empty() {
            let turns: Vec<u64> = cumulative(those.iter().filter_map(tries).map(rarely_tried).collect()).collect();
            return Some(those[dice.drawn(&turns)]);
        }
        spots.remove(&spot);
    }
    None
}

impl Toward {
    pub fn new(end: Point, asks: Asks, doors: BTreeSet<Point>) -> Self {
        Toward { end, asks, doors, ..Toward::default() }
    }

    /// Those who have the same to go with. How many of them know no way.
    pub fn add<'a>(&mut self, world: &World, means: Means, ways: Ways, saves: impl Iterator<Item = (Id, &'a Save)>) -> usize {
        let means = Arc::new(means);
        self.ways.insert(means.clone(), ways);
        saves.filter(|(id, save)| !self.goes(world, *id, save, &means)).count()
    }

    /// A save made since goes at once with those who have the same. If nobody has, as when she begins to use up what she held, she is the first of a new group that
    /// goes on; whether she would win something first too is known when who goes is found anew.
    pub fn join(&mut self, world: &World, id: Id) {
        let Some(save) = world.archive.find(id) else { return };
        let Some((room, _)) = world.where_in(&save.place) else { return };
        let means = Arc::new(Means::of(&self.asks, &world.archive.hoard, room, &save.visit.held));
        if self.goes_on(&means, save) && self.ways.get(&means).is_none_or(|[on, _]| on.is_empty()) {
            let on = self.way_of_the_weaker(&means.holding, room);
            self.ways.entry(means.clone()).or_default()[0] = on;
        }
        self.goes(world, id, save, &means);
    }

    /// By the cheaper of her ways. Whether she has one.
    fn goes(&mut self, world: &World, id: Id, save: &Save, means: &Arc<Means>) -> bool {
        let cheaper = self.prices(world, means, save).into_iter().zip([false, true]).filter_map(|(tries, fetches)| Some((tries?, fetches))).min();
        let Some((room, cost)) = save.place.room().zip(cheaper) else { return false };
        self.put((room, cost, means.clone()), save.place.plain(), id);
        true
    }

    fn put(&mut self, group: Group, spot: Place, id: Id) {
        let spots = self.groups.entry(group.clone()).or_insert_with(|| {
            self.row.insert((group.1.0, group));
            Spots::new()
        });
        spots.entry(spot).or_default().push(id);
    }

    /// How many tries to go on to the end, and to win something first
    pub fn prices(&self, world: &World, means: &Means, save: &Save) -> [Option<u64>; 2] {
        let Some([on, first]) = self.ways.get(means) else { return [None; 2] };
        let price = |far: &Far| self.asks.price(far, world.where_in(&save.place)?.0, &world.archive.hoard, &save.visit.held);
        [price(on).filter(|_| self.goes_on(means, save)), price(first)]
    }

    pub fn goes_on(&self, means: &Means, save: &Save) -> bool {
        means.goes_on(&self.asks, save.place.room().is_some_and(|at| self.doors.contains(&at)))
    }

    /// The nearest from where she is first seen, of those who go on and hold no more: by the ways of others she may seem near and never come through.
    fn way_of_the_weaker(&self, holding: &Holding, room: u32) -> Arc<Far> {
        let weaker = self.ways.iter().filter(|(its, _)| its.holding.is_within(holding)).map(|(_, [on, _])| on);
        weaker.filter_map(|far| Some((far.get(&room)?.price(1).tries(), far))).min_by_key(|(price, _)| *price).map(|(_, far)| far.clone()).unwrap_or_default()
    }

    /// None: all are gone.
    pub fn pick(&mut self, archive: &Archive, dice: &mut Dice) -> Option<(Id, Aim)> {
        loop {
            let nearest = self.row.first()?.0;
            let turn = if dice.chance(0.5) { 0 } else { dice.below(self.row.len() as u64) as usize };
            let (price, group) = self.row.iter().nth(turn)?.clone();
            self.row.remove(&(price, group.clone()));
            if let Some(id) = any_of(self.groups.get_mut(&group)?, archive, dice) {
                let (_, (tries, fetches), means) = &group;
                let aim = Aim { end: self.end, lacks: means.lacks.iter().copied().collect(), fetches: *fetches, price: *tries, beyond: price - nearest };
                self.row.insert((price + 1, group));
                return Some((id, aim));
            }
            self.groups.remove(&group);
        }
    }

    pub fn is_empty(&self) -> bool {
        self.row.is_empty()
    }
}

#[cfg(test)]
impl Toward {
    pub fn who_goes(&self) -> impl Iterator<Item = (Id, &Means)> + '_ {
        self.groups.iter().flat_map(|((.., means), spots)| spots.values().flatten().map(move |id| (*id, &**means)))
    }

    pub fn ways_of(&self, means: &Means) -> &Ways {
        &self.ways[means]
    }

    /// As who goes was found, whatever turns they had since
    pub fn nearest(&self) -> Vec<u64> {
        let least = self.groups.keys().map(|(_, (tries, _), _)| *tries).min();
        let mut ids: Vec<u64> = self.groups.iter().filter(|((_, (tries, _), _), _)| Some(*tries) == least).flat_map(|(_, spots)| spots.values().flatten()).map(|id| id.0).collect();
        ids.sort_unstable();
        ids
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::counts::{Entry, Hoard, Kind};
    use crate::keep::Visit;

    fn save(cell: i64, held: [u8; 2]) -> Save {
        Save { place: Place::Scroll { room: [0, 0], cell: [cell, 0], pushed: None }, visit: Visit { held: held.to_vec(), length: 1 }, parent: Id(0), position: [0, 0], look: 0, at: 0, tries: 0, found: 0, ground: Id(cell as u64), before: None, came_in: None, state: Default::default() }
    }

    fn archive(saves: &[(u64, Save)]) -> Archive {
        let mut archive = Archive::new(9);
        let item = |byte| Entry { byte, mask: 1, kind: Kind::Item };
        archive.rehoard(Hoard(vec![item(0), item(1)]), Vec::new());
        saves.iter().for_each(|(id, save)| assert!(archive.offer(Id(*id), save.clone())));
        archive
    }

    /// Of each saver the room, and how far she has to go from there
    fn toward<'a>(savers: impl IntoIterator<Item = (&'a (u64, Save), i64, u64)>) -> Toward {
        let means = Arc::new(Means { holding: Holding::default(), lacks: BTreeSet::new(), short: None });
        let mut toward = Toward::default();
        savers.into_iter().for_each(|((id, save), room, tries)| toward.put(([room, 0], (tries, false), means.clone()), save.place, Id(*id)));
        toward
    }

    /// Each one's part of so many turns
    fn parts(toward: &mut Toward, archive: &Archive, turns: usize) -> BTreeMap<u64, f64> {
        let (mut dice, mut parts) = (Dice::new(&[1]), BTreeMap::new());
        (0..turns).for_each(|_| *parts.entry(toward.pick(archive, &mut dice).unwrap().0.0).or_default() += 1.0 / turns as f64);
        parts
    }

    fn is_near(part: f64, right: f64) -> bool {
        (part - right).abs() < 0.03
    }

    fn four() -> Vec<(u64, Save)> {
        (1..5).map(|cell| (cell as u64, save(cell, [0, 0]))).collect()
    }

    #[test]
    fn half_of_the_turns_are_the_nearest_ones_and_half_anybodys_whatever_is_to_come_after() {
        for after in [0, 1_000_000] {
            let saves = four();
            let mut toward = toward(saves.iter().zip([5000, 9000, 9001, 20_000]).map(|(save, tries)| (save, save.0 as i64, tries + after)));
            let parts = parts(&mut toward, &archive(&saves), 4000);
            assert!(is_near(parts[&1], 5.0 / 8.0) && [2, 3, 4].iter().all(|id| is_near(parts[id], 1.0 / 8.0)), "{parts:?}");
        }
    }

    #[test]
    fn who_failed_as_often_as_another_is_further_away_shares_the_nearests_turns_with_her() {
        let saves = four();
        let (archive, mut toward) = (archive(&saves), toward(saves.iter().zip([10, 500, 1_000_000, 1_000_000]).map(|(save, tries)| (save, save.0 as i64, tries))));
        parts(&mut toward, &archive, 2000);
        let (_, aim) = toward.pick(&archive, &mut Dice::new(&[1])).unwrap();
        assert!([10, 500].contains(&aim.price) || aim.beyond > 900_000, "what her way was reckoned to cost: {aim:?}");
        let later = parts(&mut toward, &archive, 4000);
        assert!([1, 2].iter().all(|id| is_near(later[id], 3.0 / 8.0)) && [3, 4].iter().all(|id| is_near(later[id], 1.0 / 8.0)), "{later:?}");
        toward.put(([5, 0], (9, false), toward.row.first().unwrap().1.2.clone()), saves[3].1.place, Id(4));
        assert!(is_near(parts(&mut toward, &archive, 1000)[&4], 0.5 + 2.0 / 10.0), "who has come nearer goes on at once");
    }

    #[test]
    fn every_spot_has_as_many_turns_and_on_it_who_was_rarely_tried_more() {
        let saves = [(1, save(1, [1, 0])), (2, save(1, [0, 1])), (3, save(2, [0, 0]))];
        let (mut archive, mut toward) = (archive(&saves), toward(saves.iter().map(|save| (save, 0, 5))));
        let before = parts(&mut toward, &archive, 4000);
        assert!(is_near(before[&3], 0.5) && is_near(before[&1], before[&2]), "{before:?}");
        (0..99).for_each(|_| archive.tried(Id(1), None, 1));
        let after = parts(&mut toward, &archive, 4000);
        assert!(is_near(after[&3], 0.5) && after[&1] < 0.2 * after[&2], "{after:?}");
    }

    #[test]
    fn once_all_are_gone_nobody_goes() {
        let saves = four();
        let mut toward = toward(saves.iter().map(|save| (save, save.0 as i64, 10 * save.0)));
        assert_eq!(parts(&mut toward, &archive(&saves[3..]), 9).into_keys().collect::<Vec<_>>(), [4]);
        assert!(toward.pick(&archive(&[]), &mut Dice::new(&[1])).is_none());
        assert!(toward.is_empty());
    }
}
