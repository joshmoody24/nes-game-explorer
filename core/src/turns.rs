//! Who of those who go toward an end has the next turn. All who have the same to go with are one team, however many rooms it stands in. The same draw says which
//! team it is, and from which room she goes: half of the turns are the nearest's, for they are soonest there, and half anybody's, for a price is but a guess. Only
//! who is nearer counts, never by how much: what is still to come once somebody has got there costs all of them the same. That turns were in vain is seen when who
//! goes is found anew (choice.rs), by the prices.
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
    teams: BTreeMap<Means, Team>,
}

#[derive(Default)]
struct Team {
    ways: Ways,
    rooms: BTreeMap<Stand, Spots>,
}

/// From every room: on to the end, and to win first what they lack, or more of an amount
type Ways = [Arc<Far>; 2];

/// How many tries it is from there to the end, whether they win something first, and the room
type Stand = (u64, bool, Point);

/// Some gone since
type Spots = BTreeMap<Place, Vec<Id>>;

/// None: nobody is there.
fn nearest_or_any(prices: &[u64], dice: &mut Dice) -> Option<usize> {
    let least = prices.iter().min()?;
    let nearest: Vec<usize> = (0..prices.len()).filter(|&at| prices[at] == *least).collect();
    let one_of = |many: usize, dice: &mut Dice| dice.below(many as u64) as usize;
    Some(if dice.chance(0.5) { nearest[one_of(nearest.len(), dice)] } else { one_of(prices.len(), dice) })
}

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
        self.teams.entry(means.clone()).or_default().ways = ways;
        saves.filter(|(id, save)| !self.goes(world, *id, save, &means)).count()
    }

    /// A save made since goes at once with those who have the same. If nobody has, as when she begins to use up what she held, she is the first of a new team that
    /// goes on; whether she would win something first too is known when who goes is found anew.
    pub fn join(&mut self, world: &World, id: Id) {
        let Some(save) = world.archive.find(id) else { return };
        let Some((room, _)) = world.where_in(&save.place) else { return };
        let means = Means::of(&self.asks, &world.archive.hoard, room, &save.visit.held);
        if self.goes_on(&means, save) && self.teams.get(&means).is_none_or(|team| team.ways[0].is_empty()) {
            let on = self.way_of_the_weaker(&means.holding, room);
            self.teams.entry(means.clone()).or_default().ways[0] = on;
        }
        self.goes(world, id, save, &means);
    }

    /// By the cheaper of her ways. Whether she has one.
    fn goes(&mut self, world: &World, id: Id, save: &Save, means: &Means) -> bool {
        let cheaper = self.prices(world, means, save).into_iter().zip([false, true]).filter_map(|(tries, fetches)| Some((tries?, fetches))).min();
        let Some(((tries, fetches), room)) = cheaper.zip(save.place.room()) else { return false };
        let team = self.teams.get_mut(means).expect("they have a way");
        team.rooms.entry((tries, fetches, room)).or_default().entry(save.place.plain()).or_default().push(id);
        true
    }

    /// How many tries to go on to the end, and to win something first
    pub fn prices(&self, world: &World, means: &Means, save: &Save) -> [Option<u64>; 2] {
        let Some(Team { ways: [on, first], .. }) = self.teams.get(means) else { return [None; 2] };
        let price = |far: &Far| self.asks.price(far, world.where_in(&save.place)?.0, &world.archive.hoard, &save.visit.held);
        [price(on).filter(|_| self.goes_on(means, save)), price(first)]
    }

    pub fn goes_on(&self, means: &Means, save: &Save) -> bool {
        means.goes_on(&self.asks, save.place.room().is_some_and(|at| self.doors.contains(&at)))
    }

    /// The nearest from where she is first seen, of those who go on and hold no more: by the ways of others she may seem near and never come through.
    fn way_of_the_weaker(&self, holding: &Holding, room: u32) -> Arc<Far> {
        let weaker = self.teams.iter().filter(|(its, _)| its.holding.is_within(holding)).map(|(_, team)| &team.ways[0]);
        weaker.filter_map(|far| Some((far.get(&room)?.price(1).tries(), far))).min_by_key(|(price, _)| *price).map(|(_, far)| far.clone()).unwrap_or_default()
    }

    /// None: all are gone.
    pub fn pick(&mut self, archive: &Archive, dice: &mut Dice) -> Option<(Id, Aim)> {
        loop {
            let (nearest, mut teams): (Vec<u64>, Vec<_>) = self.teams.iter_mut().filter_map(|(means, team)| Some((team.rooms.first_key_value()?.0.0, (means, &mut team.rooms)))).unzip();
            let (means, rooms) = &mut teams[nearest_or_any(&nearest, dice)?];
            let prices: Vec<u64> = rooms.keys().map(|(tries, ..)| *tries).collect();
            let (&stand, spots) = rooms.iter_mut().nth(nearest_or_any(&prices, dice)?)?;
            if let Some(id) = any_of(spots, archive, dice) {
                let (price, fetches, _) = stand;
                let beyond = price - nearest.iter().min()?;
                return Some((id, Aim { end: self.end, lacks: means.lacks.iter().copied().collect(), fetches, price, beyond }));
            }
            rooms.remove(&stand);
        }
    }

    pub fn is_empty(&self) -> bool {
        self.teams.values().all(|team| team.rooms.is_empty())
    }
}

#[cfg(test)]
impl Toward {
    fn stands(&self) -> impl Iterator<Item = (&Means, Stand, Id)> + '_ {
        self.teams.iter().flat_map(|(means, team)| team.rooms.iter().flat_map(move |(stand, spots)| spots.values().flatten().map(move |id| (means, *stand, *id))))
    }

    pub fn who_goes(&self) -> impl Iterator<Item = (Id, &Means)> + '_ {
        self.stands().map(|(means, _, id)| (id, means))
    }

    pub fn ways_of(&self, means: &Means) -> &Ways {
        &self.teams[means].ways
    }

    pub fn nearest(&self) -> Vec<u64> {
        let least = self.stands().map(|(_, (tries, ..), _)| tries).min();
        let mut ids: Vec<u64> = self.stands().filter(|(_, (tries, ..), _)| Some(*tries) == least).map(|(.., id)| id.0).collect();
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

    fn means(team: u8) -> Means {
        Means { holding: Holding::new([((0, 255), team)]), lacks: BTreeSet::new(), short: None }
    }

    /// Of each saver her team, her room, and how far she has to go from there
    fn toward<'a>(savers: impl IntoIterator<Item = (&'a (u64, Save), u8, i64, u64)>) -> Toward {
        let mut toward = Toward::default();
        savers.into_iter().for_each(|((id, save), team, room, tries)| {
            let team = toward.teams.entry(means(team)).or_default();
            team.rooms.entry((tries, false, [room, 0])).or_default().entry(save.place).or_default().push(Id(*id));
        });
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
    fn of_a_teams_turns_half_are_the_nearest_ones_and_half_anybodys_whatever_is_to_come_after() {
        for after in [0, 1_000_000] {
            let saves = four();
            let mut toward = toward(saves.iter().zip([5000, 9000, 9001, 20_000]).map(|(save, tries)| (save, 0, save.0 as i64, tries + after)));
            let parts = parts(&mut toward, &archive(&saves), 4000);
            assert!(is_near(parts[&1], 5.0 / 8.0) && [2, 3, 4].iter().all(|id| is_near(parts[id], 1.0 / 8.0)), "{parts:?}");
        }
    }

    #[test]
    fn a_team_in_many_rooms_takes_no_turns_from_who_goes_alone() {
        let saves: Vec<(u64, Save)> = (1..100).map(|cell| (cell as u64, save(cell, [0, 0]))).collect();
        let mut toward = toward(saves.iter().map(|save| (save, u8::from(save.0 == 99), save.0 as i64, 100 + save.0)));
        let parts = parts(&mut toward, &archive(&saves), 4000);
        assert!(is_near(parts[&1], 3.0 / 4.0 * 1.0 / 2.0) && is_near(parts[&99], 1.0 / 4.0), "{} {}", parts[&1], parts[&99]);
    }

    #[test]
    fn who_are_as_near_as_the_nearest_share_her_turns() {
        let saves = four();
        let mut toward = toward(saves.iter().zip([(0, 5), (1, 5), (1, 5), (2, 6)]).map(|(save, (team, tries))| (save, team, save.0 as i64, tries)));
        let parts = parts(&mut toward, &archive(&saves), 4000);
        assert!(is_near(parts[&1], 5.0 / 12.0) && is_near(parts[&2], 5.0 / 24.0) && is_near(parts[&3], 5.0 / 24.0) && is_near(parts[&4], 1.0 / 6.0), "{parts:?}");
    }

    #[test]
    fn an_aim_tells_the_price_and_how_much_nearer_the_nearest_of_all_is() {
        let saves = four();
        let (archive, mut toward) = (archive(&saves), toward(saves.iter().map(|save| (save, save.0 as u8 / 3, save.0 as i64, 10 * save.0))));
        let mut dice = Dice::new(&[1]);
        assert!((0..99).filter_map(|_| toward.pick(&archive, &mut dice)).all(|(id, aim)| (aim.price, aim.beyond) == (10 * id.0, 10 * id.0 - 10)));
    }

    #[test]
    fn every_spot_has_as_many_turns_and_on_it_who_was_rarely_tried_more() {
        let saves = [(1, save(1, [1, 0])), (2, save(1, [0, 1])), (3, save(2, [0, 0]))];
        let (mut archive, mut toward) = (archive(&saves), toward(saves.iter().map(|save| (save, 0, 0, 5))));
        let before = parts(&mut toward, &archive, 4000);
        assert!(is_near(before[&3], 0.5) && is_near(before[&1], before[&2]), "{before:?}");
        (0..99).for_each(|_| archive.tried(Id(1), None, 1));
        let after = parts(&mut toward, &archive, 4000);
        assert!(is_near(after[&3], 0.5) && after[&1] < 0.2 * after[&2], "{after:?}");
    }

    #[test]
    fn once_all_are_gone_nobody_goes() {
        let saves = four();
        let mut toward = toward(saves.iter().map(|save| (save, 0, save.0 as i64, 10 * save.0)));
        assert_eq!(parts(&mut toward, &archive(&saves[3..]), 9).into_keys().collect::<Vec<_>>(), [4]);
        assert!(toward.pick(&archive(&[]), &mut Dice::new(&[1])).is_none());
        assert!(toward.is_empty());
    }
}
