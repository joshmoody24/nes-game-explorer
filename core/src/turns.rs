//! Who of those who go toward an end has the next turn. All who have the same to go with are one team, however many rooms it stands in. Whoever is twice as near
//! goes twice as often: first the team, by its nearest, then the room she goes from. But half of a team's turns are its nearest's, or many rooms a little further
//! away would drown them. That turns were in vain is seen when who goes is found anew (choice.rs), by the prices.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;
use std::sync::Arc;
use std::thread::JoinHandle;

use crate::archive::{Archive, Save};
use crate::choice::{cumulative, rarely_tried};
use crate::dice::Dice;
use crate::dreams::Win;
use crate::goals::{Aim, Alike, Means, Search};
use crate::lines::Id;
use crate::place::{Place, Point};
use crate::roads::Far;
use crate::world::World;

/// Who goes toward an end
#[derive(Default)]
pub struct Toward {
    pub end: Point,
    pub search: Arc<Search>,
    /// What costs all of them the same, whoever it is: what dreams needed from next door. It says nothing of who is nearer
    pub common: u64,
    /// How many more know no way
    pub lost: usize,
    teams: BTreeMap<Means, Team>,
    /// Those of teams whose ways aren't found yet
    waiting: BTreeMap<Means, Vec<Id>>,
    finding: Option<JoinHandle<Vec<(Ways, Means)>>>,
}

#[derive(Default)]
struct Team {
    ways: Ways,
    /// Of who goes on lacking nothing, and of who could win something first: by what they have (Search::alike), how far off the nearest is, or was: she may be gone since
    nearest: [BTreeMap<Vec<u8>, u64>; 2],
    wins_first: bool,
    rooms: BTreeMap<Stand, Spots>,
}

impl Team {
    fn by(ways: Ways) -> Self {
        Team { ways, ..Team::default() }
    }
}

/// From every room: on to the end, and to win first what they lack, or more of an amount
pub type Ways = [Arc<Far>; 2];

/// How many tries it is from there to the end, what they win first, and the room
pub type Stand = (u64, Option<Win>, Point);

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
    pub fn new(end: Point, search: Search) -> Self {
        Toward { end, common: search.common(), search: search.into(), ..Toward::default() }
    }

    /// Each to her team: all savers, as who goes is found. Whoever has nothing more than one who has a way and is no further off needn't win anything first; of a team all
    /// do, or nobody.
    pub fn send<'a>(&mut self, world: &World, savers: impl Iterator<Item = (Id, &'a Save)>) {
        let all = self.search.alike(world, savers);
        for means in all.keys().filter(|means| !self.teams.contains_key(means)).cloned().collect::<Vec<_>>() {
            let ways = self.search.ways(&means);
            self.teams.insert(means, Team::by(ways));
        }
        self.place(world, all);
    }

    /// As send, for who was made since. Only the ways for who has what nobody had are found meanwhile, for the world stands still for whoever waits here.
    pub fn join(&mut self, world: &World, newcomers: &[Id], waits: bool) {
        let mut ids = newcomers.to_vec();
        if let Some(found) = self.finding.take_if(|finding| waits || finding.is_finished()) {
            for (ways, means) in found.join().expect("finding ways failed") {
                ids.extend(self.waiting.remove(&means).expect("they wait"));
                self.teams.insert(means, Team::by(ways));
            }
        }
        if !ids.is_empty() {
            // Also who waited may be of yet another team: what the hoard tells of can have changed meanwhile
            let all = self.search.alike(world, ids.into_iter().filter_map(|id| Some((id, world.archive.find(id)?))));
            let (known, new): (BTreeMap<_, _>, BTreeMap<_, _>) = all.into_iter().partition(|(means, _)| self.teams.contains_key(means));
            new.into_iter().for_each(|(means, alike)| self.waiting.entry(means).or_default().extend(alike.into_values().flatten().map(|(id, _)| id)));
            self.place(world, known);
        }
        if self.finding.is_none() && !self.waiting.is_empty() {
            let (search, new) = (self.search.clone(), self.waiting.keys().cloned().collect::<Vec<_>>());
            self.finding = Some(std::thread::spawn(move || new.into_iter().map(|means| (search.ways(&means), means)).collect()));
        }
    }

    fn place(&mut self, world: &World, all: BTreeMap<Means, Alike>) {
        for (means, alike) in &all {
            let Team { ways, nearest, .. } = self.teams.get_mut(means).expect("she has a team");
            for (nearest, far) in nearest.iter_mut().zip(ways).skip(usize::from(!means.lacks.is_empty())) {
                let prices = alike.iter().filter_map(|(have, those)| Some((have, those.iter().filter_map(|(_, save)| self.search.price(far, world, save)).min()?)));
                prices.for_each(|(have, price)| { nearest.entry(have.clone()).and_modify(|least| *least = price.min(*least)).or_insert(price); });
            }
        }
        for (means, alike) in all {
            let wins_first = self.wins_first(&means);
            self.teams.get_mut(&means).expect("she has a team").wins_first = wins_first;
            let stay = alike.into_values().flatten().filter(|(id, save)| !self.goes(world, *id, save, &means)).count();
            self.lost += if wins_first { stay } else { 0 };
        }
    }

    fn wins_first(&self, means: &Means) -> bool {
        let is_behind = |(hers, from_her): (&Vec<u8>, &u64)| {
            let mut all = self.teams.values().flat_map(|team| &team.nearest).flatten();
            all.any(|(its, from_it)| from_it <= from_her && its != hers && its.iter().zip(hers).all(|(its, hers)| its >= hers))
        };
        let [_, win_first] = &self.teams[means].nearest;
        win_first.is_empty() || !win_first.iter().all(is_behind)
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
        let Some(Team { ways: [on, first], wins_first, .. }) = self.teams.get(means) else { return [None; 2] };
        let price = |far, goes: bool| goes.then(|| self.search.price(far, world, save)).flatten();
        [price(on, self.search.goes_on(world, means, save)), price(first, *wins_first)]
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
                return Some((id, Aim { end: self.end, first, price, beyond: price - least, fills_up: false }));
            }
            rooms.remove(&stand);
        }
    }

    pub fn is_empty(&self) -> bool {
        self.teams.values().all(|team| team.rooms.is_empty())
    }
}

#[cfg(test)]
use crate::{counts::Hoard, goals::Asks};

#[cfg(test)]
impl Toward {
    fn stands(&self) -> impl Iterator<Item = (&Means, Stand, Id)> + '_ {
        self.teams.iter().flat_map(|(means, team)| team.rooms.iter().flat_map(move |(stand, spots)| spots.values().flatten().map(move |id| (means, *stand, *id))))
    }

    pub fn who_goes(&self) -> impl Iterator<Item = (Id, &Means)> + '_ {
        self.stands().map(|(means, _, id)| (id, means))
    }

    pub fn stand_of(&self, id: Id) -> Option<(Means, Stand)> {
        self.stands().find(|(.., its)| *its == id).map(|(means, stand, _)| (means.clone(), stand))
    }

    /// To an end that asks nothing
    pub fn by(ways: Ways) -> Self {
        let means = Means::of(&Asks::default(), &Hoard::default(), 0, &[]);
        Toward { teams: [(means, Team::by(ways))].into(), ..Toward::default() }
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
    use std::collections::BTreeSet;

    use super::*;
    use crate::counts::{Entry, Kind};
    use crate::keep::Visit;
    use crate::roads::Holding;

    fn save(cell: i64, held: [u8; 2]) -> Save {
        Save { place: Place::Scroll { room: [0, 0], cell: [cell, 0], pushed: None }, visit: Visit { held: held.into(), length: 1 }, parent: Id(0), position: [0, 0], look: Some(0), at: 0, tries: 0, ground: Id(cell as u64), before: None, came_in: None, state: Default::default() }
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
