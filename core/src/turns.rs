//! Who goes toward an end, and who of them has the next turn. Saves are grouped by their tier: missing required items first, then supply shortfall below the best held.
//! Only tiers that get strictly nearer form baskets, weighted 2x toward the best-prepared tier so fuller item-holders always get at least half the turns while closer
//! partial saves still get tried. Within a room, fresher spots and saves are preferred via rarely_tried so dead or stuck saves fade out.
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;
use std::thread::JoinHandle;

use rustc_hash::FxHashMap;

use crate::archive::{Archive, Save};
use crate::choice::{cumulative, rarely_tried};
use crate::counts::{fullness, least, shortfall, Hoard};
use crate::dice::Dice;
use crate::dreams::Win;
use crate::goals::{holding, searches, supplies, Aim, Asks, Goal, Search, Sent};
use crate::lines::Id;
use crate::place::{Place, Point};
use crate::roads::{Far, Holding, To};
use crate::world::World;

/// Who goes toward each end, and how.
pub fn who_goes(world: &World) -> Vec<Toward> {
    searches(world).into_iter().map(|(end, search)| {
        let fuller = world.rooms.get(&end).filter(|room| !search.is_last(**room)).map(|&room| Fuller::than_who_came_to(room, world, &search.asks.most));
        let mut toward = Toward { end, search: search.into(), fuller, ..Toward::default() };
        toward.send(world, world.archive.saves());
        toward
    }).collect()
}

/// Readiness tier: fewest missing required items first, then smallest supply shortfall.
type Tier = (usize, u8);

/// What she has to go with: who has the same is of one team. What dreams took changes the chance, nobody knows how much,
/// until one came through without it or many failed.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Means {
    /// The items she hasn't, of those that dreams took: of an amount too little only makes it less likely
    pub lacks: BTreeSet<Goal>,
    /// Fewest required items she lacks from any dream way to this goal
    pub missing: usize,
    /// Of what tells passages apart
    pub holding: Holding,
    /// Maximum supply shortfall across asked amounts, fight needs, and (for reached rooms or unpriced fights) all proven supplies together (counts::shortfall)
    pub shortfall: u8,
}

impl Means {
    pub fn of(asks: &Asks, hoard: &Hoard, save: &Save) -> Self {
        let held = &asks.goes_with(hoard, save);
        let lacks: BTreeSet<Goal> = asks.items.iter().filter(|item| !item.is_held(hoard, held)).copied().collect();
        let missing = asks.last.iter().flat_map(|way| way.took.keys()).map(|took| took.intersection(&lacks).count()).min().unwrap_or(lacks.len());
        let much = |byte| hoard.of_byte(held, byte);
        let the_most = asks.amounts.iter().map(|&byte| (byte, asks.most.get(&byte).copied().unwrap_or(0)));
        let used_up = asks.fights.iter().flat_map(|fight| fight.needs(&asks.most)).filter_map(|need| Some((need.wins()?.0, need.least())));
        let shortfall = the_most.chain(used_up).map(|(byte, wanted)| shortfall(u64::from(much(byte)), u64::from(wanted)));
        let shortfall = shortfall.chain(asks.shortfall_of_all(hoard, much)).max().unwrap_or(0);
        Means { holding: holding(&asks.things, hoard, held), shortfall, missing, lacks }
    }

    fn tier(&self) -> Tier {
        (self.missing, self.shortfall)
    }

    fn ways(&self, search: &Search) -> Ways {
        search.ways(&self.holding, &self.lacks)
    }
}

/// Of these supplies together, each with the most that anybody holds of it. By levels: roads tell no more.
fn fullness_of(holding: &Holding, supplies: impl Iterator<Item = (Win, u8)>) -> u64 {
    fullness(supplies.map(|(supply, most)| (least(holding.much(supply)), most)))
}

/// Who is fuller, all supplies together, than the fullest who came to a room was as she set out.
struct Fuller {
    room: u32,
    than: u64,
    /// The most that anybody holds of each supply that roads tell of
    most: BTreeMap<Win, u8>,
}

impl Fuller {
    fn than_who_came_to(room: u32, world: &World, most: &BTreeMap<usize, u8>) -> Self {
        let nobody = Fuller { room, than: 0, most: supplies(world).into_iter().map(|supply| (supply, most[&supply.0])).collect() };
        Fuller { than: world.roads.came_to(room).map(|held| nobody.fullness(held)).max().unwrap_or(0), ..nobody }
    }

    fn fullness(&self, holding: &Holding) -> u64 {
        fullness_of(holding, self.most.iter().map(|(&supply, &most)| (supply, most)))
    }

    fn is(&self, hoard: &Hoard, held: &[u8]) -> bool {
        self.fullness(&holding(&self.most.keys().copied().collect(), hoard, held)) > self.than
    }
}

/// Who goes toward an end
#[derive(Default)]
pub struct Toward {
    pub end: Point,
    pub search: Arc<Search>,
    /// Of a room that somebody stood in already, who still goes there
    fuller: Option<Fuller>,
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
    rooms: BTreeMap<Stand, Spots>,
}

impl Team {
    fn by(ways: Ways) -> Self {
        Team { ways, ..Team::default() }
    }
}

/// From every room the cheapest for who begins it; and for who is in the midst of a fight, that fight
pub type Ways = Vec<Far>;

/// How many tries it is from there to the end, by which of their ways, and the room
type Stand = (u64, usize, Point);

/// Those who hold the same, or who have the same means
type Alike<'a> = Vec<(Id, &'a Save)>;

/// Some gone since
type Spots = BTreeMap<Place, Vec<Id>>;

/// None: what comes next on this way, she does in this room.
fn next_room(world: &World, far: &Far, room: Point, end: Point) -> Option<Point> {
    match far.get(world.rooms.get(&room)?)?.to {
        Some(To::Room(next)) => world.rooms.iter().find(|(_, room)| **room == next).map(|(next, _)| *next),
        Some(_) => None,
        None => Some(end),
    }
}

/// Pick a spot weighted by its least-tried live save, then a live save on it weighted by rarely_tried. None: all are gone.
fn any_of(spots: &mut Spots, archive: &Archive, dice: &mut Dice) -> Option<Id> {
    let mut live: Vec<(Place, u64)> = Vec::new();
    spots.retain(|&spot, those| {
        let mut least = None;
        those.retain(|id| match archive.find(*id) {
            Some(save) => { least = Some(least.map_or(save.tries, |min: u64| min.min(save.tries))); true }
            None => false,
        });
        if let Some(least) = least {
            live.push((spot, rarely_tried(least)));
            true
        } else {
            false
        }
    });
    if live.is_empty() {
        return None;
    }
    let spot_weights: Vec<u64> = cumulative(live.iter().map(|&(_, weight)| weight).collect()).collect();
    let spot = live[dice.drawn(&spot_weights)].0;
    let those = spots.get(&spot)?;
    let turns: Vec<u64> = cumulative(those.iter().filter_map(|id| archive.find(*id).map(|save| rarely_tried(save.tries))).collect()).collect();
    Some(those[dice.drawn(&turns)])
}

impl Toward {
    /// Each to her team: all savers, as who goes is found.
    pub fn send<'a>(&mut self, world: &World, savers: impl Iterator<Item = (Id, &'a Save)>) {
        let alike = self.alike(world, savers);
        let all = self.by_means(world, alike);
        for means in all.keys().filter(|means| !self.teams.contains_key(means)).cloned().collect::<Vec<_>>() {
            let ways = means.ways(&self.search);
            self.teams.insert(means, Team::by(ways));
        }
        self.place(world, all);
    }

    /// As send, for who was made since. Only the ways for who has what nobody had are found meanwhile, for the world stands still for whoever waits here.
    pub fn join(&mut self, world: &World, newcomers: &[Id], waits: bool) {
        let alike = |toward: &Self, ids: &[Id]| toward.alike(world, ids.iter().filter_map(|&id| Some((id, world.archive.find(id)?))));
        let mut all = alike(self, newcomers);
        if let Some(found) = self.finding.take_if(|finding| waits || finding.is_finished()) {
            for (ways, means) in found.join().expect("finding ways failed") {
                let waited = self.waiting.remove(&means).expect("they wait");
                all.extend(alike(self, &waited));
                self.teams.insert(means, Team::by(ways));
            }
        }
        if !all.is_empty() {
            // Also who waited may be of yet another team: what the hoard tells of can have changed meanwhile
            let (known, new): (BTreeMap<_, _>, BTreeMap<_, _>) = self.by_means(world, all).into_iter().partition(|(means, _)| self.teams.contains_key(means));
            new.into_iter().for_each(|(means, alike)| self.waiting.entry(means).or_default().extend(alike.into_iter().map(|(id, _)| id)));
            self.place(world, known);
        }
        if self.finding.is_none() && !self.waiting.is_empty() {
            let (search, new) = (self.search.clone(), self.waiting.keys().cloned().collect::<Vec<_>>());
            self.finding = Some(std::thread::spawn(move || new.into_iter().map(|means| (means.ways(&search), means)).collect()));
        }
    }

    fn place(&mut self, world: &World, all: BTreeMap<Means, Alike>) {
        for (means, alike) in all {
            self.lost += alike.into_iter().filter(|(id, save)| !self.goes(world, *id, save, &means)).count();
        }
    }

    /// By the cheapest of her ways. Whether she has one.
    fn goes(&mut self, world: &World, id: Id, save: &Save, means: &Means) -> bool {
        let Some(team) = self.teams.get_mut(means) else { return false };
        let cheapest = (0..).zip(&team.ways).filter_map(|(way, far)| Some((self.search.price(far, world, save)?, way))).min();
        let Some(((tries, way), room)) = cheapest.zip(save.place.room()) else { return false };
        team.rooms.entry((tries, way, room)).or_default().entry(save.place.plain()).or_default().push(id);
        true
    }

    /// Who may go, those together who hold the same.
    fn alike<'a>(&self, world: &World, savers: impl Iterator<Item = (Id, &'a Save)>) -> Vec<Alike<'a>> {
        let mut by_held = FxHashMap::<_, Vec<_>>::default(); // saves are many, what they hold is mostly the same
        for (id, save) in savers {
            if world.room_of(&save.place).is_some_and(|room| self.fuller.as_ref().is_none_or(|fuller| fuller.room != room)) {
                by_held.entry((&save.visit.held, &save.gave)).or_default().push((id, save));
            }
        }
        by_held.into_iter().filter(|((held, _), _)| self.fuller.as_ref().is_none_or(|fuller| fuller.is(&world.archive.hoard, held))).map(|(_, alike)| alike).collect()
    }

    fn by_means<'a>(&self, world: &World, savers: Vec<Alike<'a>>) -> BTreeMap<Means, Alike<'a>> {
        let mut all: BTreeMap<Means, Vec<_>> = BTreeMap::new();
        savers.into_iter().for_each(|alike| all.entry(Means::of(&self.search.asks, &world.archive.hoard, alike[0].1)).or_default().extend(alike));
        all
    }

    /// Each tier that lets someone strictly nearer in than every better-prepared tier.
    fn baskets(&self) -> Vec<Tier> {
        let mut nearest: BTreeMap<Tier, u64> = BTreeMap::new();
        for (tier, tries) in self.teams.iter().filter_map(|(means, team)| Some((means.tier(), team.rooms.first_key_value()?.0.0))) {
            nearest.entry(tier).and_modify(|least| *least = tries.min(*least)).or_insert(tries);
        }
        let mut least: Option<u64> = None;
        nearest.into_iter().filter(|(_, tries)| {
            let is_nearer = least.is_none_or(|best| *tries < best);
            if is_nearer { least = Some(*tries); }
            is_nearer
        }).map(|(tier, _)| tier).collect()
    }

    /// By the unified rule: pick a basket weighted 2x toward the best-prepared tier (via fair coin flips), then nearest-first inside it, then freshest spot/save.
    pub fn pick(&mut self, world: &World, dice: &mut Dice) -> Option<(Id, Aim)> {
        loop {
            let baskets = self.baskets();
            if baskets.is_empty() { return None; }
            let tier = if baskets.len() == 1 {
                baskets[0]
            } else {
                loop {
                    if let Some(&tier) = baskets.iter().find(|_| dice.chance(0.5)) {
                        break tier;
                    }
                }
            };
            let nearer = std::iter::repeat_with(|| dice.chance(0.5)).take_while(|passes| *passes).count();
            let mut theirs: Vec<_> = self.teams.iter_mut().filter(|(means, _)| means.tier() <= tier).map(|(_, team)| (&team.ways, &mut team.rooms)).collect();
            let foremost: BTreeSet<Stand> = theirs.iter().flat_map(|(_, rooms)| rooms.keys().take(nearer + 1)).copied().collect();
            let stand = *foremost.iter().take(nearer + 1).next_back()?;
            theirs.retain(|(_, rooms)| rooms.contains_key(&stand));
            let at = dice.below(theirs.len() as u64) as usize;
            let (ways, rooms) = &mut theirs[at];
            if let Some(id) = any_of(rooms.get_mut(&stand)?, &world.archive, dice) {
                let (price, way, room) = stand;
                let first = world.rooms.get(&room).and_then(|room| ways[way].get(room)?.last.wins);
                let next = next_room(world, &ways[way], room, self.end);
                return Some((id, Aim { end: self.end, next, first, sent: Sent::Nearest { price, missing: tier.0 as u64, shortfall: tier.1.into() } }));
            }
            rooms.remove(&stand);
        }
    }

    pub fn is_empty(&self) -> bool {
        !self.is_priced()
    }

    /// Whether somebody knows a way.
    fn is_priced(&self) -> bool {
        self.teams.values().any(|team| !team.rooms.is_empty())
    }

    /// What is wished for at the end: to stand there, or a number of that room at its own end
    pub fn goal(&self) -> Goal {
        self.search.asks.last.iter().find_map(|way| way.moves).unwrap_or(Goal::Stand(self.end))
    }

    pub fn going(&self) -> usize {
        self.teams.values().flat_map(|team| team.rooms.values()).flat_map(|spots| spots.values()).map(Vec::len).sum()
    }

    /// The nearest of all, and the nearest of those who hold the most of what any way takes of supplies, all together
    pub fn foremost_and_fullest(&self) -> [Option<Goer<'_>>; 2] {
        let nearest = || self.teams.iter().filter_map(|(means, team)| {
            let (&stand, spots) = team.rooms.first_key_value()?;
            Some(Goer { id: *spots.values().flatten().next()?, stand, means })
        });
        let asks = &self.search.asks;
        let supplies: BTreeSet<usize> = asks.amounts.iter().copied().chain(asks.use_up()).collect();
        let fullness = |means: &Means| fullness_of(&means.holding, supplies.iter().filter_map(|&byte| Some(((byte, 255), *asks.most.get(&byte)?))));
        [nearest().min_by_key(|goer| goer.stand), nearest().min_by_key(|goer| (Reverse(fullness(goer.means)), goer.stand))]
    }
}

pub struct Goer<'a> {
    pub id: Id,
    pub stand: Stand,
    pub means: &'a Means,
}

/// How many tries it is for her, what she wins first, and her room
#[cfg(test)]
type Hers = (u64, Option<Win>, Point);

#[cfg(test)]
impl Toward {
    fn stands(&self) -> impl Iterator<Item = (&Means, Stand, Id)> + '_ {
        self.teams.iter().flat_map(|(means, team)| team.rooms.iter().flat_map(move |(stand, spots)| spots.values().flatten().map(move |id| (means, *stand, *id))))
    }

    pub fn each(&self) -> impl Iterator<Item = (Id, &Means)> + '_ {
        self.stands().map(|(means, _, id)| (id, means))
    }

    pub fn stand_of(&self, world: &World, id: Id) -> Option<(Means, Hers)> {
        let (means, (tries, way, room), _) = self.stands().find(|(.., its)| *its == id)?;
        let first = self.teams[means].ways[way].get(&world.rooms[&room]).and_then(|step| step.last.wins);
        Some((means.clone(), (tries, first, room)))
    }

    /// To an end that asks nothing
    pub fn by(ways: Ways) -> Self {
        let means = Means::of(&Asks::default(), &Hoard::default(), &Save::there(Place::Beaten, Vec::new()));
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
    use crate::roads::Holding;

    fn save(cell: i64, held: [u8; 2]) -> Save {
        Save { ground: Id(cell as u64), ..Save::there(Place::Scroll { room: [0, 0], cell: [cell, 0], pushed: None }, held.into()) }
    }

    fn world(saves: &[(u64, Save)]) -> World {
        let mut world = World::new(Vec::new(), &[], 0);
        world.archive = Archive::new(9);
        let item = |byte| Entry { byte, mask: 1, kind: Kind::Item };
        world.archive.rehoard(Hoard(vec![item(0), item(1)]), Vec::new());
        saves.iter().for_each(|(id, save)| assert!(world.archive.offer(Id(*id), save.clone())));
        world
    }

    fn means(team: u8) -> Means {
        Means { holding: Holding::new([((0, 255), team)]), lacks: BTreeSet::new(), missing: 0, shortfall: team }
    }

    /// Of each saver her team, her room, and how far she has to go from there
    fn toward<'a>(savers: impl IntoIterator<Item = (&'a (u64, Save), u8, i64, u64)>) -> Toward {
        let mut toward = Toward::default();
        savers.into_iter().for_each(|((id, save), team, room, tries)| {
            let team = toward.teams.entry(means(team)).or_insert_with(|| Team::by(vec![Far::default()]));
            team.rooms.entry((tries, 0, [room, 0])).or_default().entry(save.place).or_default().push(Id(*id));
        });
        toward
    }

    /// Each one's part of so many turns
    fn parts(toward: &mut Toward, world: &World, turns: usize) -> BTreeMap<u64, f64> {
        let (mut dice, mut parts) = (Dice::new(&[1]), BTreeMap::new());
        (0..turns).for_each(|_| *parts.entry(toward.pick(world, &mut dice).unwrap().0.0).or_default() += 1.0 / turns as f64);
        parts
    }

    fn is_near(part: f64, right: f64) -> bool {
        (part - right).abs() < 0.03
    }

    fn four() -> Vec<(u64, Save)> {
        (1..5).map(|cell| (cell as u64, save(cell, [0, 0]))).collect()
    }

    #[test]
    fn half_of_the_turns_are_the_nearest_ones_and_half_of_the_others_the_next_ones() {
        let saves = four();
        let parts = parts(&mut toward(saves.iter().map(|save| (save, 0, save.0 as i64, 100 * save.0))), &world(&saves), 4000);
        assert!((1..=4).zip([0.5, 0.25, 0.125, 0.125]).all(|(id, part)| is_near(parts[&id], part)), "{parts:?}");
    }

    /// The first holds as much as anybody, the second half as much, and so on. Fuller baskets get 2x the weight of the next poorer one.
    #[test]
    fn who_holds_half_as_much_has_a_basket_of_her_own_only_if_she_is_nearer() {
        let saves = four();
        let baskets = |tries: [u64; 4]| {
            let mut toward = toward(saves.iter().zip(tries).map(|(save, tries)| (save, save.0 as u8 - 1, 0, tries)));
            (toward.baskets(), parts(&mut toward, &world(&saves), 4000))
        };
        let (each, parts) = baskets([400, 300, 200, 100]);
        assert_eq!(each, [(0, 0), (0, 1), (0, 2), (0, 3)]);
        assert!(parts[&1] > 0.50 && parts[&1] > parts[&2] && parts[&2] > parts[&3] && parts[&3] > parts[&4], "{parts:?}");
        assert_eq!([baskets([100, 200, 300, 400]).0, baskets([200, 300, 200, 100]).0], [vec![(0, 0)], vec![(0, 0), (0, 3)]]);
    }

    #[test]
    fn however_many_poor_ones_are_in_front_the_full_ones_keep_their_part() {
        let saves: Vec<(u64, Save)> = (1..100).map(|cell| (cell as u64, save(cell, [0, 0]))).collect();
        let mut toward = toward(saves.iter().map(|save| (save, if save.0 == 99 { 0 } else { 5 }, save.0 as i64, save.0)));
        let part = parts(&mut toward, &world(&saves), 4000)[&99];
        assert!(part > 0.60, "{part}");
    }

    #[test]
    fn heavily_tried_dead_spots_fade_out_against_fresh_spots() {
        let saves = [(1, save(1, [0, 0])), (2, save(2, [0, 0]))];
        let mut world = world(&saves);
        (0..10_000).for_each(|_| world.archive.tried(Id(1), None, 1));
        let mut toward = toward(saves.iter().map(|save| (save, 0, 0, 5)));
        let turns = parts(&mut toward, &world, 4000);
        assert!(turns.get(&1).copied().unwrap_or(0.0) < 0.05 && turns[&2] > 0.95, "{turns:?}");
    }

    #[test]
    fn item_holders_outweigh_closer_savers_missing_required_items() {
        let saves = [(1, save(1, [1, 0])), (2, save(2, [0, 0]))];
        let world = world(&saves);
        let mut toward = Toward::default();
        let with_item = Means { holding: Holding::default(), lacks: BTreeSet::new(), missing: 0, shortfall: 0 };
        let without_item = Means { holding: Holding::default(), lacks: BTreeSet::new(), missing: 1, shortfall: 0 };
        for (means, (id, save), price) in [(with_item, &saves[0], 100), (without_item, &saves[1], 10)] {
            let team = toward.teams.entry(means).or_insert_with(|| Team::by(vec![Far::default()]));
            team.rooms.entry((price, 0, [0, 0])).or_default().entry(save.place).or_default().push(Id(*id));
        }
        let turns = parts(&mut toward, &world, 4000);
        assert!(turns[&1] > 0.60, "{turns:?}");
    }

    #[test]
    fn missing_256_items_does_not_wrap_and_many_baskets_keep_half_share() {
        let hoard = Hoard((0..32).flat_map(|byte| (0..8).map(move |bit| Entry { byte, mask: 1 << bit, kind: Kind::Item })).collect());
        let items: BTreeSet<Goal> = hoard.0.iter().map(|&what| Goal::Hold { what, least: 1, only_in: None, from: None }).collect();
        let asks = Asks { items, ..Asks::default() };
        let empty = Save::there(Place::Scroll { room: [0, 0], cell: [0, 0], pushed: None }, vec![0; 256]);
        let mut one_held = vec![0; 256];
        one_held[0] = 1;
        let has_one = Save::there(Place::Scroll { room: [0, 0], cell: [1, 0], pushed: None }, one_held);
        assert_eq!((Means::of(&asks, &hoard, &has_one).missing, Means::of(&asks, &hoard, &empty).missing), (255, 256));

        let build = |n: usize| {
            let saves: Vec<(u64, Save)> = (1..=n).map(|k| (k as u64, save(k as i64, [0, 0]))).collect();
            let world = world(&saves);
            let mut toward = Toward::default();
            for (k, (id, save)) in saves.iter().enumerate() {
                let means = Means { holding: Holding::default(), lacks: BTreeSet::new(), missing: k, shortfall: 0 };
                let team = toward.teams.entry(means).or_insert_with(|| Team::by(vec![Far::default()]));
                team.rooms.entry(((100 - k) as u64, 0, [0, 0])).or_default().entry(save.place).or_default().push(Id(*id));
            }
            (world, toward)
        };
        let (world3, mut toward3) = build(3);
        let p3 = parts(&mut toward3, &world3, 4000);
        // Basket k includes all teams with tier <= k, so save 1 gets 4/7 + (2/7)/2 + (1/7)/4 = 3/4, save 2 gets 5/28, save 3 gets 1/14.
        assert!(is_near(p3[&1], 0.75) && is_near(p3[&2], 5.0 / 28.0) && is_near(p3[&3], 1.0 / 14.0), "{p3:?}");
        let (world35, mut toward35) = build(35);
        assert_eq!(toward35.baskets().len(), 35);
        assert!(is_near(parts(&mut toward35, &world35, 4000)[&1], 2.0 / 3.0));
    }

    #[test]
    fn an_aim_tells_the_price_and_how_little_was_enough() {
        let saves = four();
        let (world, mut toward) = (world(&saves), toward(saves.iter().map(|save| (save, 5 - save.0 as u8, save.0 as i64, 10 * save.0))));
        let mut dice = Dice::new(&[1]);
        assert!((0..99).filter_map(|_| toward.pick(&world, &mut dice)).all(|(id, aim)| matches!(aim.sent, Sent::Nearest { price, missing: 0, shortfall } if price == 10 * id.0 && shortfall >= 5 - id.0)));
    }

    #[test]
    fn every_spot_has_as_many_turns_and_on_it_who_brought_something_since_it_was_tried_more() {
        let saves = [(1, save(1, [1, 0])), (2, save(1, [0, 1])), (3, save(2, [0, 0]))];
        let after = |tries| {
            let mut world = world(&saves[..1]);
            (0..tries).for_each(|_| world.archive.tried(Id(1), None, 1));
            saves[1..].iter().for_each(|(id, save)| { world.archive.offer(Id(*id), save.clone()); });
            parts(&mut toward(saves.iter().map(|save| (save, 0, 0, 5))), &world, 4000)
        };
        let (untried, tried) = (after(0), after(99));
        assert!(is_near(untried[&3], 0.5) && is_near(untried[&1], untried[&2]), "{untried:?}");
        assert!(is_near(tried[&3], 0.5) && tried[&1] < 0.2 * tried[&2], "{tried:?}");
    }

    #[test]
    fn the_fullest_holds_the_most_of_the_supplies_asked_for_whatever_would_do_for_a_fight() {
        let mut toward = toward(four()[..3].iter().zip([6, 8, 8]).map(|(save, level)| (save, level, 0, 10 * save.0)));
        let ids = |toward: &Toward| toward.foremost_and_fullest().map(|goer| goer.unwrap().id.0);
        assert_eq!(ids(&toward), [1, 1], "nothing is asked for");
        Arc::get_mut(&mut toward.search).unwrap().asks = Asks { amounts: [0].into(), most: [(0, 250)].into(), ..Asks::default() };
        assert_eq!(ids(&toward), [1, 2]);
    }

    #[test]
    fn once_all_are_gone_nobody_goes() {
        let saves = four();
        let mut toward = toward(saves.iter().map(|save| (save, 0, save.0 as i64, 10 * save.0)));
        assert_eq!(parts(&mut toward, &world(&saves[3..]), 9).into_keys().collect::<Vec<_>>(), [4]);
        assert!(toward.pick(&world(&[]), &mut Dice::new(&[1])).is_none());
        assert!(toward.is_empty());
    }

    #[test]
    fn she_holds_as_much_as_half_the_most_if_she_does_so_of_each_amount() {
        let hoard = Hoard([2, 3].map(|byte| Entry { byte, mask: 255, kind: Kind::Proven }).to_vec());
        let asks = Asks { amounts: [2, 3].into(), most: [(2, 40), (3, 200)].into(), ..Asks::default() };
        let shortfalls = |held: [u8; 2]| Means::of(&asks, &hoard, &save(0, held)).shortfall;
        assert_eq!([[40, 200], [40, 100], [20, 200], [40, 50], [40, 0]].map(shortfalls), [0, 2, 2, 4, 10]);
        assert!(shortfalls([40, 200]) < shortfalls([40, 160]) && shortfalls([40, 160]) < shortfalls([40, 100]));
    }
}
