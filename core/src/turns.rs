//! Who of those who go toward an end has the next turn. All who have the same to go with are one team, however many rooms it stands in. Whoever is twice as near
//! goes twice as often: first the team, by its nearest, then the room she goes from. But half of a team's turns are its nearest's, or many rooms a little further
//! away would drown them. That turns were in vain is seen when who goes is found anew (choice.rs), by the prices.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

use crate::archive::{Archive, Save};
use crate::choice::{cumulative, rarely_tried};
use crate::dice::Dice;
use crate::dreams::Win;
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
    /// What costs all of them the same, whoever it is: what dreams needed from next door. It says nothing of who is nearer
    pub common: u64,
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

/// How many tries it is from there to the end, what they win first, and the room
type Stand = (u64, Option<Win>, Point);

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
        self.teams.entry(means.clone()).or_default().ways = ways;
        saves.filter(|(id, save)| !self.goes(world, *id, save, &means)).count()
    }

    /// A save made since goes at once with those who have the same. If nobody has, as when she begins to use up what she held, she is the first of a new team that
    /// goes on; whether she would win something first too is known when who goes is found anew.
    pub fn join(&mut self, world: &World, id: Id) {
        let Some(save) = world.archive.find(id) else { return };
        let Some(room) = world.room_of(&save.place) else { return };
        let means = Means::of(&self.asks, &world.archive.hoard, room, &save.visit.held);
        if self.goes_on(&means, save) && self.teams.get(&means).is_none_or(|team| team.ways[0].is_empty()) {
            let on = self.way_of_the_weaker(&means.holding, room);
            self.teams.entry(means.clone()).or_default().ways[0] = on;
        }
        self.goes(world, id, save, &means);
    }

    /// By the cheaper of her ways. Whether she has one.
    fn goes(&mut self, world: &World, id: Id, save: &Save, means: &Means) -> bool {
        let first = self.teams.get(means).and_then(|team| team.ways[1].get(&world.room_of(&save.place)?)?.last.wins);
        let cheaper = self.prices(world, means, save).into_iter().zip([None, first]).filter_map(|(tries, first)| Some((tries?, first))).min();
        let Some(((tries, first), room)) = cheaper.zip(save.place.room()) else { return false };
        let team = self.teams.get_mut(means).expect("they have a way");
        team.rooms.entry((tries, first, room)).or_default().entry(save.place.plain()).or_default().push(id);
        true
    }

    /// How many tries to go on to the end, and to win something first
    pub fn prices(&self, world: &World, means: &Means, save: &Save) -> [Option<u64>; 2] {
        let Some(Team { ways: [on, first], .. }) = self.teams.get(means) else { return [None; 2] };
        [self.price(on, world, save).filter(|_| self.goes_on(means, save)), self.price(first, world, save)]
    }

    pub fn price(&self, far: &Far, world: &World, save: &Save) -> Option<u64> {
        self.asks.price(far, world.room_of(&save.place)?, &world.archive.hoard, &save.visit.held)
    }

    pub fn goes_on(&self, means: &Means, save: &Save) -> bool {
        means.goes_on(&self.asks, save.place.room().is_some_and(|at| self.doors.contains(&at)))
    }

    /// The nearest from where she is first seen, of those who go on and hold no more: by the ways of others she may seem near and never come through.
    fn way_of_the_weaker(&self, holding: &Holding, room: u32) -> Arc<Far> {
        let weaker = self.teams.iter().filter(|(its, _)| its.holding.is_within(holding)).map(|(_, team)| &team.ways[0]);
        weaker.filter_map(|far| Some((far.get(&room)?.price(1), far))).min_by_key(|(price, _)| *price).map(|(_, far)| far.clone()).unwrap_or_default()
    }

    /// None: all are gone.
    pub fn pick(&mut self, archive: &Archive, dice: &mut Dice) -> Option<(Id, Aim)> {
        let twice_as_near_twice_as_often = |prices: &[u64], dice: &mut Dice| {
            let turns: Vec<u64> = cumulative(prices.iter().map(|price| ((1 << 40) / price.saturating_sub(self.common).max(1)).max(1)).collect()).collect();
            dice.drawn(&turns)
        };
        loop {
            let (nearest, mut teams): (Vec<u64>, Vec<_>) = self.teams.values_mut().filter_map(|team| Some((team.rooms.first_key_value()?.0.0, &mut team.rooms))).unzip();
            let least = *nearest.iter().min()?;
            let rooms = &mut teams[twice_as_near_twice_as_often(&nearest, dice)];
            let prices: Vec<u64> = rooms.keys().map(|(tries, ..)| *tries).collect();
            let from = if dice.chance(0.5) { 0 } else { twice_as_near_twice_as_often(&prices, dice) };
            let (&stand, spots) = rooms.iter_mut().nth(from)?;
            if let Some(id) = any_of(spots, archive, dice) {
                let (price, first, _) = stand;
                return Some((id, Aim { end: self.end, first, price, beyond: price - least }));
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
        Save { place: Place::Scroll { room: [0, 0], cell: [cell, 0], pushed: None }, visit: Visit { held: held.to_vec(), length: 1 }, parent: Id(0), position: [0, 0], look: Some(0), at: 0, tries: 0, ground: Id(cell as u64), before: None, came_in: None, state: Default::default() }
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
            team.rooms.entry((tries, None, [room, 0])).or_default().entry(save.place).or_default().push(Id(*id));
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
    fn half_of_a_teams_turns_are_its_nearest_ones_and_who_is_twice_as_near_has_twice_as_many_of_the_others() {
        for common in [0, 1_000_000] {
            let saves = four();
            let mut toward = toward(saves.iter().zip([100, 200, 200, 400]).map(|(save, tries)| (save, 0, save.0 as i64, tries + common)));
            toward.common = common;
            let parts = parts(&mut toward, &archive(&saves), 4000);
            assert!((1..=4).zip([13.0, 2.0, 2.0, 1.0]).all(|(id, part)| is_near(parts[&id], part / 18.0)), "{parts:?}");
        }
    }

    #[test]
    fn a_team_in_many_rooms_takes_no_turns_from_who_goes_alone_as_near() {
        let saves: Vec<(u64, Save)> = (1..100).map(|cell| (cell as u64, save(cell, [0, 0]))).collect();
        let mut toward = toward(saves.iter().map(|save| (save, u8::from(save.0 == 99), save.0 as i64, 100)));
        let part = parts(&mut toward, &archive(&saves), 4000)[&99];
        assert!(is_near(part, 0.5), "{part}");
    }

    #[test]
    fn an_aim_tells_the_price_and_how_much_nearer_the_nearest_of_all_is() {
        let saves = four();
        let (archive, mut toward) = (archive(&saves), toward(saves.iter().map(|save| (save, save.0 as u8 / 3, save.0 as i64, 10 * save.0))));
        let mut dice = Dice::new(&[1]);
        assert!((0..99).filter_map(|_| toward.pick(&archive, &mut dice)).all(|(id, aim)| (aim.price, aim.beyond) == (10 * id.0, 10 * id.0 - 10)));
    }

    #[test]
    fn every_spot_has_as_many_turns_and_on_it_who_brought_something_since_it_was_tried_more() {
        let saves = [(1, save(1, [1, 0])), (2, save(1, [0, 1])), (3, save(2, [0, 0]))];
        let after = |tries| {
            let mut archive = archive(&saves[..1]);
            (0..tries).for_each(|_| archive.tried(Id(1), None, 1));
            saves[1..].iter().for_each(|(id, save)| { archive.offer(Id(*id), save.clone()); });
            parts(&mut toward(saves.iter().map(|save| (save, 0, 0, 5))), &archive, 4000)
        };
        let (untried, tried) = (after(0), after(99));
        assert!(is_near(untried[&3], 0.5) && is_near(untried[&1], untried[&2]), "{untried:?}");
        assert!(is_near(tried[&3], 0.5) && tried[&1] < 0.2 * tried[&2], "{tried:?}");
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
