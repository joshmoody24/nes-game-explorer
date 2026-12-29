//! Goals, worked backward from an end: a room that dreams came to and nobody stood in (lend.rs). Who holds all it takes goes there; who lacks something goes
//! where that was won. Who lacks more items than another stays, unless she stands next door.
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use crate::archive::Save;
use crate::counts::{least, level, Entry, Hoard, Kind};
use crate::dreams::{in_doubt, least_dreamt, Dream, Win};
use crate::lend::{self, Thing};
use crate::lines::Id;
use crate::place::{Place, Point};
use crate::roads::{self, Compared, Far, Holding, LastStep, LastSteps, Passages, Price, Step, To, Ways};
use crate::world::World;

/// What she has to go with: who has the same is of one crowd. Each goes beside the others, by its price: what dreams took changes the chance, nobody knows how much,
/// until one came through without it or many failed.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Means {
    pub lacks: BTreeSet<Thing>,
    /// Of what tells passages apart
    pub holding: Holding,
}

impl Means {
    pub fn of(takes: &[Thing], things: &BTreeSet<(usize, u8)>, hoard: &Hoard, held: &[u8]) -> Self {
        Means { lacks: lacks(takes, &holds(takes, hoard, held)), holding: holding(things, hoard, held) }
    }

    pub fn lacks_no_item(&self) -> bool {
        self.lacks.iter().all(Thing::is_amount)
    }

    /// Of an amount too little only makes it less likely; without an item it is worth a try from next door.
    pub fn goes_on(&self, is_next_door: bool) -> bool {
        is_next_door || self.lacks_no_item()
    }
}

/// The dreams that came to a room.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Dreamt {
    /// Where the saves stood
    from: BTreeSet<Point>,
    /// What each took
    took: Vec<Vec<Thing>>,
}

impl Dreamt {
    /// Three dreams: what fewer have in common may be luck.
    pub fn is_sure(&self) -> bool {
        surely(self.took.len()) >= 1.0
    }

    /// Without those that took what counts no more: dreams are lent what counts at the time, and what doesn't today nobody can hold or win. And without a kill's
    /// bits that the hoard doesn't tell of: they were never lent, only won on the way, and nobody can be seen to hold them.
    fn of_today(&self, today: &BTreeSet<Win>, hoard: &Hoard) -> Dreamt {
        let took = self.took.iter().filter(|took| took.iter().all(|thing| counts(today, (thing.byte, thing.bits))));
        Dreamt { took: took.map(|took| took.iter().filter(|thing| tells(hoard, thing)).copied().collect()).collect(), from: self.from.clone() }
    }

    /// Who lacks what only some took goes on as she is.
    pub fn takes(&self) -> Vec<Thing> {
        lend::takes(&self.took)
    }

    /// Of each amount, the least that any of them took of each level, for finer than that nobody knows whether more helps: which is worth fetching, the prices tell.
    fn amounts(&self) -> Vec<Thing> {
        let most_first: BTreeSet<Reverse<Thing>> = self.took.iter().flatten().filter(|thing| thing.is_amount()).map(|thing| Reverse(*thing)).collect();
        most_first.into_iter().map(|Reverse(thing)| ((thing.byte, level(thing.least)), thing)).collect::<BTreeMap<_, _>>().into_values().collect()
    }
}

/// How much she holds of each of these things, but no more than it asks.
pub fn holds(takes: &[Thing], hoard: &Hoard, held: &[u8]) -> Vec<u8> {
    takes.iter().map(|thing| (value(hoard, held, thing.byte) & thing.bits).min(thing.least)).collect()
}

/// What is missing in what she holds of them.
pub fn lacks(takes: &[Thing], holds: &[u8]) -> BTreeSet<Thing> {
    takes.iter().zip(holds).filter(|(thing, holds)| **holds < thing.least).map(|(thing, _)| *thing).collect()
}

pub type Ends = BTreeMap<Point, Dreamt>;

/// So many count as few as they may well stand for: one alone as none.
fn surely(times: usize) -> f64 {
    times as f64 - (times as f64).sqrt()
}

/// Every room that these dreams came to.
fn ends_of(dreams: &[Dream]) -> Ends {
    let mut ends = Ends::new();
    for (from, end) in dreams.iter().flat_map(|dream| dream.ends.iter().map(|end| (dream.room, end))) {
        let dreamt = ends.entry(end.room).or_default();
        dreamt.from.insert(from);
        dreamt.took.push(end.took.clone());
    }
    ends
}

/// Of today's dreams alone.
fn ends(world: &World) -> impl Iterator<Item = (Point, Dreamt)> + '_ {
    let hoard = &world.archive.hoard;
    let today = what_counts(world, hoard);
    ends_of(&world.dreams).into_iter().map(move |(room, dreamt)| (room, dreamt.of_today(&today, hoard)))
}

/// All that some of them took
pub fn taken(dreams: &[Dream]) -> BTreeSet<Win> {
    dreams.iter().flat_map(|dream| &dream.ends).flat_map(|end| &end.took).map(|thing| (thing.byte, thing.bits)).collect()
}

fn open_ends(world: &World) -> impl Iterator<Item = (Point, Dreamt)> + '_ {
    ends(world).filter(|(room, _)| !world.rooms.contains_key(room))
}

/// Of which it is known what they take: dreams that come there again tell nothing new.
pub fn sure_ends(world: &World) -> impl Iterator<Item = (Point, Dreamt)> + '_ {
    open_ends(world).filter(|(_, dreamt)| dreamt.is_sure())
}

/// Each end as the run tells of it. lost: of the sure ones, how many knew no way when that was last found.
pub fn told(world: &World, lost: &BTreeMap<Point, usize>) -> Vec<String> {
    let thing = |thing: &Thing| if thing.is_amount() { format!("{} from {}", thing.byte, thing.least) } else { format!("{}&{}", thing.byte, thing.bits) };
    open_ends(world).map(|(room, dreamt)| {
        let lost = lost.get(&room).unwrap_or(&0);
        format!("{},{} takes {}, by {} dreams; {lost} know no way", room[0], room[1], dreamt.takes().iter().map(thing).collect::<Vec<_>>().join(" "), dreamt.took.len())
    }).collect()
}

/// What a byte of a save's memory held, as far as its entries tell.
fn value(hoard: &Hoard, held: &[u8], byte: usize) -> u8 {
    hoard.0.iter().zip(held).filter(|(entry, _)| entry.byte as usize == byte).fold(0, |value, (_, held)| value | held)
}

/// Whether it shows who holds it.
fn tells(hoard: &Hoard, thing: &Thing) -> bool {
    hoard.0.iter().filter(|entry| entry.byte as usize == thing.byte).fold(0, |bits, entry| bits | entry.mask) & thing.bits == thing.bits
}

/// The bits that a boss's death sets, but for this hoard's proven supplies.
fn kills(world: &World, hoard: &Hoard) -> BTreeSet<Win> {
    let supplies: Vec<usize> = hoard.of(Kind::Proven).map(|k| hoard.0[k].byte as usize).collect();
    world.bosses.iter().flat_map(|boss| &boss.death).flat_map(lend::things).map(|thing| (thing.byte, thing.bits)).filter(|(byte, _)| !supplies.contains(byte)).collect()
}

/// Of what some dream took to a room nobody had stood in, what counts by today's hoard and no more by the next. A supply that is only in doubt again isn't gone: some waver.
pub fn needed_and_gone(world: &World, next: &Hoard) -> Vec<String> {
    let hoards = [&world.archive.hoard, next];
    let [today, tomorrow] = hoards.map(|hoard| what_counts(world, hoard));
    let is_in_doubt = |(byte, bits): Win| hoards.map(|hoard| hoard.position(byte as u32, bits).map(|k| hoard.0[k].kind)) == [Some(Kind::Proven), Some(Kind::Supply)];
    world.roads.things.iter().filter(|&&win| counts(&today, win) && !counts(&tomorrow, win) && !is_in_doubt(win)).map(|(byte, bits)| format!("{byte}&{bits}")).collect()
}

fn counts(what_counts: &BTreeSet<Win>, (byte, bits): Win) -> bool {
    what_counts.range((byte, 0)..=(byte, 255)).any(|(_, all)| all & bits == bits)
}

/// The kills, and this hoard's items and proven supplies.
fn what_counts(world: &World, hoard: &Hoard) -> BTreeSet<Win> {
    let entries = hoard.items().chain(hoard.of(Kind::Proven).map(|k| hoard.0[k]));
    entries.map(|entry| (entry.byte as usize, entry.mask)).chain(kills(world, hoard)).collect()
}

/// How much is held of each of these things, whatever its byte is taken for, an amount by its level. Of a byte that the hoard doesn't tell of, nothing is said.
pub fn holding(things: &BTreeSet<Win>, hoard: &Hoard, held: &[u8]) -> Holding {
    let mut told: BTreeMap<usize, (u8, u8)> = BTreeMap::new();
    for (entry, held) in hoard.0.iter().zip(held).filter(|(entry, _)| things.range((entry.byte as usize, 0)..=(entry.byte as usize, 255)).next().is_some()) {
        let (mask, value) = told.entry(entry.byte as usize).or_default();
        (*mask, *value) = (*mask | entry.mask, *value | held);
    }
    Holding::new(things.iter().filter_map(|&(byte, bits)| {
        let (mask, value) = *told.get(&byte)?;
        (mask & bits == bits).then(|| ((byte, bits), if bits == 255 { level(value) } else { value & bits }))
    }))
}

/// What is won when an entry rises from held to most: each unit of an amount, and each bit of the rest, or that some dream took.
pub fn won<'a>(entry: &Entry, held: u8, most: u8, things: &'a BTreeSet<Win>) -> impl Iterator<Item = To> + 'a {
    let (byte, is_amount) = (entry.byte as usize, entry.is_amount());
    let bits = (0..8).map(|bit| 1 << bit).filter(move |bit| most & !held & bit != 0 && (!is_amount || things.contains(&(byte, *bit))));
    std::iter::repeat_n(255, if is_amount { usize::from(most - held) } else { 0 }).chain(bits).map(move |bits| To::Won(byte, bits))
}

/// What to lend: every item and kill that some save holds, and of each proven supply the most that any holds.
pub fn to_lend(world: &World) -> Vec<Thing> {
    let hoard = &world.archive.hoard;
    let mut most = vec![0u8; hoard.0.len()];
    let mut some = vec![0u8; hoard.0.len()];
    for (_, save) in world.archive.saves() {
        most.iter_mut().zip(&mut some).zip(&save.visit.held).for_each(|((most, some), &held)| (*most, *some) = ((*most).max(held), *some | held));
    }
    let items = hoard.items().filter(|entry| entry.mask.count_ones() == 1).map(|entry| (entry.byte as usize, entry.mask));
    let bits = items.chain(kills(world, hoard)).filter(|&(byte, bits)| value(hoard, &some, byte) & bits != 0).map(|(byte, bits)| Thing { byte, bits, least: bits });
    let amounts = hoard.of(Kind::Proven).filter(|&k| most[k] > 1).map(|k| Thing { byte: hoard.0[k].byte as usize, bits: 255, least: most[k] });
    bits.chain(amounts).collect::<BTreeSet<_>>().into_iter().collect()
}

/// Which so many rooms to dream in next, by turns: where an end was dreamt that isn't sure yet, for else it would wait for three rounds of all rooms at least; where
/// a name is in doubt; and any. Of all the least dreamt in first. awake: the rooms where somebody could begin.
pub fn to_ask(world: &World, awake: &[Point], times: usize) -> Vec<Point> {
    let all = least_dreamt(awake.to_vec(), &world.dreams, &world.archive.played);
    let unsure: BTreeSet<Point> = open_ends(world).filter(|(_, dreamt)| !dreamt.is_sure()).flat_map(|(_, dreamt)| dreamt.from).collect();
    let unsure = all.iter().copied().filter(|room| unsure.contains(room)).collect();
    let in_doubt = in_doubt(&world.dreams).into_iter().filter(|room| awake.contains(room)).collect();
    let mut turns: Vec<(usize, usize, Point)> = [unsure, in_doubt, all].iter().enumerate().flat_map(|(k, rooms): (_, &Vec<Point>)| rooms.iter().enumerate().map(move |(turn, &room)| (turn, k, room))).collect();
    turns.sort_unstable();
    let mut asked = BTreeSet::new();
    turns.into_iter().map(|(.., room)| room).filter(|&room| asked.insert(room)).take(times).collect()
}

/// What tells passages apart: the items and kills that all dreams to some room took, and the amounts that matter for this end: those that any dream took to come
/// there, or where an item for it is won, for having none of what most need makes it less likely. By all that saves hold hardly any two tries would compare (which doors
/// she opened is held as well), and the ways would be too many to find.
fn tell_apart(world: &World, end: &Dreamt) -> BTreeSet<Win> {
    let items = |dreamt: &Dreamt| dreamt.takes().into_iter().filter(|thing| !thing.is_amount());
    let won: BTreeSet<u32> = items(end).flat_map(|item| where_won(world, &item)).collect();
    let on_the_way = ends(world).filter(|(room, _)| world.rooms.get(room).is_some_and(|room| won.contains(room))).map(|(_, dreamt)| dreamt);
    let amounts = on_the_way.chain([end.clone()]).flat_map(|dreamt| dreamt.took).flatten().filter(Thing::is_amount);
    let items = ends(world).filter(|(_, dreamt)| dreamt.is_sure()).flat_map(|(_, dreamt)| items(&dreamt).collect::<Vec<_>>());
    amounts.chain(items).map(|thing| (thing.byte, thing.bits)).collect()
}

/// Where tries won it, and where a boss dies of it, if only in dreams yet.
fn where_won(world: &World, thing: &Thing) -> BTreeSet<u32> {
    let his = world.bosses.iter().filter(|boss| boss.death.iter().any(|(byte, bits, now)| *byte == thing.byte && bits & now & thing.bits != 0 && !thing.is_amount()));
    his.filter_map(|boss| world.rooms.get(&boss.room).copied()).chain(world.roads.won_from(To::Won(thing.byte, thing.bits))).collect()
}

/// A room where dreams came to an end from.
struct Door {
    room: u32,
    /// None: nobody stood there yet
    to: Option<u32>,
    /// What the tries of all dreams there cost until they came, in tries of play; not what was asked of what happened in them
    tries: u64,
    came: u64,
}

impl Door {
    /// How many tries one passage cost, whatever they took; None: none is told of any more.
    fn price(&self) -> Option<u64> {
        (self.came > 0).then(|| self.tries.div_ceil(self.came))
    }
}

fn doors(world: &World, end: Point, dreamt: &Dreamt) -> Vec<Door> {
    let a_try = (world.frames - world.dreamt).div_ceil(world.tries.max(1)).max(1);
    dreamt.from.iter().filter_map(|from| {
        let askings = world.asked_for(end, *from);
        let came = askings.iter().filter(|dream| dream.came_to(end).is_some()).count() as u64;
        let tries = askings.iter().map(|dream| dream.frames_until(end)).sum::<u64>().div_ceil(a_try).max(1);
        Some(Door { room: *world.rooms.get(from)?, to: world.rooms.get(&end).copied(), tries, came })
    }).collect()
}

fn through(doors: &[Door]) -> LastSteps {
    doors.iter().map(|door| LastStep { in_dreams: door.price(), ..LastStep::to(door.room, None) }).collect()
}

/// What to win first, and where: the items she lacks, for all who lack one have to go on once it is won, and an amount is used up on the way to the rest; else any
/// amount of which a dream took more than she holds. on: the ways on from there, by what she then holds. Whatever else that dream took: if the amount alone doesn't
/// help, who holds as much and fails makes it dear.
fn winning(world: &World, amounts: &[Thing], Means { lacks, holding }: &Means, mut on: impl FnMut(&Holding) -> Arc<Far>) -> LastSteps {
    let items: Vec<&Thing> = lacks.iter().filter(|thing| !thing.is_amount()).collect();
    let wanted = if items.is_empty() { amounts.iter().collect() } else { items };
    wanted.into_iter().flat_map(|thing| {
        let win = (thing.byte, thing.bits);
        let [upto, held] = if thing.is_amount() { [thing.least, level(thing.least)] } else { [1, thing.bits] };
        let on = on(&holding.with(win, held));
        let rooms = if least(holding.much(win)) < upto { where_won(world, thing) } else { BTreeSet::new() };
        rooms.into_iter().filter_map(move |room| {
            // Who has an item may find a way out of where nobody left with it
            let then = on.get(&room).map(Step::price).or((!thing.is_amount()).then_some(0))?;
            Some(LastStep { upto, then, ..LastStep::to(room, Some(To::Won(win.0, win.1))) })
        })
    }).collect()
}

/// Saves by what they lack and hold: where each stands, and all that she holds
type Alike<'a> = BTreeMap<Means, Vec<(Id, (u32, Point), &'a [u8])>>;

fn alike<'a>(world: &'a World, takes: &[Thing], things: &BTreeSet<(usize, u8)>) -> Alike<'a> {
    let mut by_held: FxHashMap<&[u8], Vec<_>> = FxHashMap::default(); // saves are many, what they hold is mostly the same
    for (id, save) in world.archive.with_sleepers() {
        by_held.entry(&save.visit.held).or_default().extend(world.where_in(&save.place).map(|stands| (id, stands, &save.visit.held[..])));
    }
    let mut all = Alike::new();
    by_held.into_iter().for_each(|(held, saves)| all.entry(Means::of(takes, things, &world.archive.hoard, held)).or_default().extend(saves));
    all
}

/// Her first step on a way, and how much she has still to win on it. None: there is no way from that room, or she has all that is to be won.
pub fn begins<'a>(far: &'a Far, room: u32, hoard: &Hoard, held: &[u8]) -> Option<(&'a Step, u8)> {
    let step = far.get(&room)?;
    let lacks = roads::won(step.last.to).map_or(1, |(byte, bits)| step.last.upto.saturating_sub(value(hoard, held, byte) & bits));
    (lacks > 0).then_some((step, lacks))
}

/// Those who go for the same with the same, asleep or awake.
pub struct Crowd {
    pub means: Means,
    /// Whether they go to win what they lack first, or more of an amount
    pub fetches: bool,
    /// The price from every room
    pub far: Arc<Far>,
    /// Each with her price: how many tries she is away from the end, by way of what she goes to win
    pub saves: Vec<(Id, Price)>,
}

/// Who goes toward an end, and how many more know no way. Who lacks more items than another who has a way stays, and who lacks any goes on only from next door.
fn crowds(world: &World, doors: &[Door], takes: &[Thing], amounts: &[Thing], things: &BTreeSet<(usize, u8)>, ways: &mut Ways) -> (Vec<Crowd>, usize) {
    let mut kinds: Vec<_> = alike(world, takes, things).into_iter().collect();
    kinds.sort_by_key(|(means, _)| means.lacks.len());
    let (mut crowds, mut lost): (Vec<Crowd>, usize) = (Vec::new(), 0);
    for (means, saves) in kinds {
        let has_a_way = |crowd: &Crowd| crowd.fetches || crowd.means.lacks_no_item();
        let fetches = means.lacks_no_item() || !crowds.iter().any(|crowd| has_a_way(crowd) && crowd.means.lacks.len() < means.lacks.len() && crowd.means.lacks.is_subset(&means.lacks));
        let go_on: Vec<_> = saves.iter().filter(|(_, (room, _), _)| means.goes_on(doors.iter().any(|door| door.room == *room))).copied().collect();
        let mut know_no_way = if fetches { saves.clone() } else { Vec::new() };
        let on = if go_on.is_empty() { Arc::default() } else { ways.find(&through(doors), &means.holding) };
        let won = if fetches {
            let first = winning(world, amounts, &means, |holding| ways.find(&through(doors), holding));
            ways.find(&first, &means.holding)
        } else { Arc::default() };
        let mut her = Compared::new(&means.holding);
        for (fetches, saves, far) in [(false, go_on, on), (true, if fetches { saves } else { Vec::new() }, won)] {
            know_no_way.retain(|(_, (room, _), _)| !far.contains_key(room));
            let mut prices: FxHashMap<((u32, Point), u8), Price> = FxHashMap::default(); // many stand on one spot
            let mut price = |stands: (u32, Point), held| begins(&far, stands.0, &world.archive.hoard, held)
                .map(|(step, lacks)| *prices.entry((stands, lacks)).or_insert_with(|| world.roads.price(step, lacks, stands, &mut her)));
            let saves: Vec<(Id, Price)> = saves.iter().filter_map(|&(id, stands, held)| Some((id, price(stands, held)?))).collect();
            if !saves.is_empty() {
                crowds.push(Crowd { means: means.clone(), fetches, far, saves });
            }
        }
        lost += know_no_way.len();
    }
    (crowds, lost)
}

/// What a try toward a goal went for.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Aim {
    pub end: Point,
    /// For it, of what dreams took there
    pub lacks: Vec<Thing>,
    /// Whether she went to win some of that, not to the end itself
    pub fetches: bool,
    /// How many tries her way was reckoned to cost
    pub price: u64,
    /// Of them, how many more than the nearest of those who go for the same
    pub beyond: u64,
}

/// A save that goes, and how often it was tried when that was found.
#[derive(Clone, Copy)]
pub struct Goer {
    pub id: Id,
    /// Without a boss's health
    pub place: Place,
    pub price: Price,
    pub tries: u64,
}

impl Goer {
    pub fn of(id: Id, save: &Save, price: Price) -> Self {
        Goer { id, place: save.place.without_health(), price, tries: save.tries }
    }
}

pub struct Party {
    pub means: Means,
    pub fetches: bool,
    /// The price from every room
    pub far: Arc<Far>,
    /// Each save's part of the turns, but for the half that is the front's
    pub turns: Vec<(Goer, u64)>,
}

/// Who goes toward a sure end.
pub struct Going {
    pub end: Point,
    pub takes: Vec<Thing>,
    /// What tells passages apart on the way there
    pub things: BTreeSet<(usize, u8)>,
    /// The rooms that dreams came to it from
    pub doors: BTreeSet<Point>,
    pub parties: Vec<Party>,
    /// How many more know no way
    pub lost: usize,
}

/// weight: any save's.
pub fn going(world: &World, weight: &dyn Fn(&Save) -> u64) -> Vec<Going> {
    // What dreams showed goes on being known once somebody has come there another way.
    let came_there = ends_of(&world.dreams).into_iter().filter(|(room, dreamt)| world.rooms.contains_key(room) && dreamt.is_sure());
    let passages: Passages = came_there.flat_map(|(room, dreamt)| doors(world, room, &dreamt)).filter_map(|door| Some(((door.room, door.to?), door.price()?))).collect();
    let mut all_ways: BTreeMap<BTreeSet<(usize, u8)>, Ways> = BTreeMap::new(); // ends that take the same amounts share them
    sure_ends(world).map(|(end, dreamt)| {
        let takes = dreamt.takes();
        let things = tell_apart(world, &dreamt);
        let ways = all_ways.entry(things.clone()).or_insert_with_key(|things| Ways::new(&world.roads, things.clone(), &passages));
        let doors = doors(world, end, &dreamt);
        let (crowds, lost) = crowds(world, &doors, &takes, &dreamt.amounts(), &things, ways);
        let party = |Crowd { means, fetches, far, saves }: Crowd| {
            let goers = saves.into_iter().map(|(id, price)| {
                let save = world.archive.find(id).expect("of the archive");
                (Goer::of(id, save, price), weight(save))
            });
            Party { turns: turns(goers.collect()), means, fetches, far }
        };
        Going { end, takes, things, doors: dreamt.from, parties: crowds.into_iter().map(party).collect(), lost }
    }).collect()
}

/// Equal for ever wider rings around the nearest, each twice as wide as the one before, if the nearest are stuck: a price is a guess, lowest where nobody like
/// her has tried yet. By what a save is beyond the nearest, not by the whole price: the last step may cost all of them so much that no walk shows beside it.
fn turns(saves: Vec<(Goer, u64)>) -> Vec<(Goer, u64)> {
    let least = saves.iter().map(|(goer, _)| goer.price.tries()).min().unwrap_or(0);
    let ring = |goer: &Goer| (goer.price.tries() - least).max(1).ilog2();
    let mut rings: BTreeMap<u32, u64> = BTreeMap::new();
    saves.iter().for_each(|(goer, weight)| *rings.entry(ring(goer)).or_default() += weight);
    let turns = |goer: &Goer, weight: u64| (((1u64 << 40) as f64 * weight as f64 / (rings.len() as u64 * rings[&ring(goer)]) as f64) as u64).max(1);
    saves.into_iter().map(|(goer, weight)| { let turns = turns(&goer, weight); (goer, turns) }).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::lend::End;
    use crate::counts::Entry;
    use crate::dreams::{Boss, Dream, Found, Move};
    use crate::keep::Visit;
    use crate::world::Tried;
    use crate::packed::Packed;

    const HIS: Thing = Thing { byte: 0, bits: 1, least: 1 };
    const HERS: Thing = Thing { byte: 1, bits: 2, least: 2 };
    const START: Point = [0, 0];
    const HIS_ROOM: Point = [2, 0];
    const HER_ROOM: Point = [7, 7];
    const STATUES: Point = [1, 0];
    const BEHIND: Point = [9, 9];

    fn all() -> BTreeSet<Win> {
        BTreeSet::from([(0, 1), (0, 128), (1, 2), (2, 255)])
    }

    fn nothing() -> Holding {
        Holding::new(all().into_iter().map(|thing| (thing, 0)))
    }

    /// His kill is won in HIS_ROOM, hers in HER_ROOM; roads lead there and to the statues from START, where the saves stand, by number from 1.
    fn world(saves: &[[u8; 3]]) -> World {
        let mut world = World::new(vec![0; 3], &[], 100);
        let entry = |byte, mask, kind| Entry { byte, mask, kind };
        let hoard = vec![entry(0, 1, Kind::Item), entry(0, 128, Kind::Item), entry(1, 2, Kind::Supply), entry(2, 255, Kind::Proven)];
        world.archive.rehoard(Hoard(hoard), Vec::new());
        world.bosses = vec![Boss { room: HIS_ROOM, health: crate::dreams::Move::down(9), death: vec![(0, 1, 1)], signs: Vec::new() }, Boss { room: HER_ROOM, health: crate::dreams::Move::down(9), death: vec![(1, 2, 2)], signs: Vec::new() }];
        world.rooms = FxHashMap::from_iter([(START, 0), (STATUES, 1), (HIS_ROOM, 2), (HER_ROOM, 3)]);
        world.roads.things = all();
        world.roads.tried(0, &nothing());
        [1, 2, 3].into_iter().for_each(|to| world.roads.came(0, &nothing(), To::Room(to)));
        for (id, memory) in (1..).zip(saves) {
            let place = Place::Scroll { room: START, cell: [id as i64, 0], health: None };
            let visit = Visit { held: world.archive.hoard.held(memory), length: 1 };
            world.archive.offer(Id(id), Save { place, visit, parent: Id(0), position: [0, 0], look: 0, at: 0, tries: 0, found: 0, ground: Id(id), before: None, came_in: None, state: Packed::default() });
        }
        world
    }

    fn dream(world: &mut World, took: &[Thing], times: usize) {
        for _ in 0..times {
            world.dreams.push(Dream { tries: Some(0), ..came(STATUES, BEHIND, took) });
        }
    }

    fn all_took(things: &[Thing]) -> Dreamt {
        Dreamt { took: vec![things.to_vec()], ..Dreamt::default() }
    }

    /// With its first try.
    fn came(from: Point, end: Point, took: &[Thing]) -> Dream {
        Dream { room: from, ends: vec![End { room: end, took: took.to_vec(), at: 1 }], ..Dream::default() }
    }

    fn behind(world: &World) -> Dreamt {
        ends_of(&world.dreams).remove(&BEHIND).expect("dreams came there")
    }

    /// Each with the price of her way: who goes to the end lacking nothing, and who fetches.
    fn goers(world: &World) -> [BTreeMap<u64, u64>; 2] {
        let parties: Vec<Party> = going(&world.for_who_goes(), &|_| 1).into_iter().flat_map(|going| going.parties).collect();
        [false, true].map(|fetches| parties.iter().filter(|party| party.fetches == fetches).flat_map(|party| &party.turns).map(|(goer, _)| (goer.id.0, goer.price.tries())).collect())
    }

    fn ids(goers: [BTreeMap<u64, u64>; 2]) -> [Vec<u64>; 2] {
        goers.map(|goers| goers.into_keys().collect())
    }

    #[test]
    fn who_holds_all_goes_there_and_who_lacks_a_kill_where_it_is_won() {
        let mut world = world(&[]);
        dream(&mut world, &[HIS, HERS], 3);
        world.roads.tried(1, &nothing());
        world.roads.came(1, &nothing(), To::Won(0, 1));
        [0, 2].into_iter().for_each(|room| world.roads.came(room, &nothing(), To::Won(2, 255)));
        let amount = Thing { byte: 2, bits: 255, least: 4 };
        let on = |_: &Holding| Far::from_iter([(0, 7.into()), (1, 5.into())]).into();
        let steps = |lacks: &[Thing]| winning(&world, &[amount], &Means { lacks: lacks.iter().copied().collect(), holding: nothing() }, on).into_iter().map(|step| (step.room, step.to, step.upto, step.then)).collect::<Vec<_>>();
        let (his, hers) = ([(1, Some(To::Won(0, 1)), 1, 5), (2, Some(To::Won(0, 1)), 1, 0)], (3, Some(To::Won(1, 2)), 1, 0));
        assert_eq!([steps(&[HIS]), steps(&[HERS]), steps(&[HIS, HERS])], [his.to_vec(), vec![hers], vec![his[0], his[1], hers]], "his was won once by a try from the statues");
        assert_eq!([steps(&[amount]), steps(&[amount, HIS])], [vec![(0, Some(To::Won(2, 255)), 4, 7)], his.to_vec()], "from his room nobody knows a way on, and she would use the amount up on her way to him");
    }

    /// Each of these holds so much, there.
    fn world_of(saves: &[([u8; 3], Point)]) -> World {
        let mut world = world(&saves.iter().map(|&(memory, _)| memory).collect::<Vec<_>>());
        dream(&mut world, &[HIS, HERS], 3);
        for ((id, save), &(_, room)) in world.archive.all_mut().zip(saves) {
            save.place = Place::Scroll { room, cell: [id.0 as i64, 0], health: None };
        }
        world
    }

    fn goers_of(saves: &[([u8; 3], Point)]) -> [Vec<u64>; 2] {
        ids(goers(&world_of(saves)))
    }

    #[test]
    fn who_holds_too_little_of_an_amount_goes_on_and_fills_up() {
        let of = |saves: &[[u8; 3]]| {
            let mut world = world(saves);
            dream(&mut world, &[HIS, Thing { byte: 2, bits: 255, least: 4 }], 3);
            world.roads.came(0, &nothing(), To::Won(2, 255));
            ids(goers(&world))
        };
        assert_eq!(of(&[[1, 0, 3], [0, 0, 9]]), [vec![1], vec![1, 2]], "without the item she only fetches");
        assert_eq!(of(&[[1, 0, 3], [1, 2, 4]]), [vec![1, 2], vec![1]], "though another holds enough");
    }

    /// Who stands at the statues with too little: the one place to fill up is the start, and from there she has to come back.
    #[test]
    fn filling_up_costs_the_way_on_from_there_as_well() {
        let mut world = world_of(&[([1, 0, 3], STATUES)]);
        world.dreams.clear();
        dream(&mut world, &[HIS, Thing { byte: 2, bits: 255, least: 4 }], 3);
        world.roads.came(0, &nothing(), To::Won(2, 255));
        world.roads.tried(1, &nothing());
        world.roads.came(1, &nothing(), To::Room(0));
        let [on, fills_up] = goers(&world);
        assert_eq!(fills_up[&1], on[&1] + 3, "back to the start, filled up there, and to the statues again");
    }

    #[test]
    fn who_holds_less_than_any_dream_took_fills_up_whatever_else_that_took() {
        let amount = |least| Thing { byte: 2, bits: 255, least };
        let of = |took: &[Thing]| {
            let mut world = world(&[[1, 0, 4], [1, 0, 30]]);
            dream(&mut world, &[HIS, amount(4)], 4);
            dream(&mut world, took, 1);
            world.roads.came(0, &nothing(), To::Won(2, 255));
            ids(goers(&world))
        };
        assert_eq!([of(&[HIS, amount(9)]), of(&[HIS, HERS, amount(9)])], [[vec![1, 2], vec![1]], [vec![1, 2], vec![1]]], "who holds thirty has more than any dream took");
        assert_eq!([of(&[HIS]), of(&[HIS, amount(4)])], [[vec![1, 2], vec![]], [vec![1, 2], vec![]]]);
    }

    /// Ten tries for one, where they stand
    #[test]
    fn each_goes_for_all_that_she_herself_still_lacks() {
        let mut world = world(&[[1, 0, 4], [1, 0, 7]]);
        dream(&mut world, &[HIS, Thing { byte: 2, bits: 255, least: 40 }], 3);
        world.roads.came(0, &nothing(), To::Won(2, 255));
        let [on, before] = goers(&world);
        (0..9).for_each(|_| world.roads.tried(0, &nothing()));
        let [_, after] = goers(&world);
        assert_eq!([1, 2].map(|id| before[&id] - on[&id]), [36, 33], "a try for one");
        assert!(after[&1] - after[&2] == 30, "{after:?}");
    }

    /// Dreams took 1 or 40, she holds 3, and nobody ever came through.
    #[test]
    fn filling_up_costs_the_way_on_as_who_holds_that_much() {
        let mut world = world(&[[1, 0, 3]]);
        (world.frames, world.tries) = (1400, 1); // as long as a try of a dream
        [1, 40].into_iter().for_each(|least| dream(&mut world, &[HIS, Thing { byte: 2, bits: 255, least }], 3));
        world.roads.came(0, &nothing(), To::Won(2, 255));
        let mut price_after_vain_tries_with = |much| {
            (0..500).for_each(|_| world.roads.tried(1, &Holding::new([((0, 1), 1), ((2, 255), level(much))])));
            goers(&world).map(|goers| goers[&1])
        };
        let [on, fills_up] = price_after_vain_tries_with(3);
        assert!(on > 500 && fills_up < 50, "{on} {fills_up}: only who held as little has failed");
        let [on, fills_up] = price_after_vain_tries_with(40);
        assert!(on > 1000 && fills_up > 500 && fills_up < on, "{on} {fills_up}: who held as much failed too, and fewer times than she");
    }

    #[test]
    fn who_lacks_more_than_another_stays() {
        let of = |saves: &[[u8; 3]]| goers_of(&saves.iter().map(|&memory| (memory, START)).collect::<Vec<_>>());
        assert_eq!(of(&[[1, 0, 0], [0, 2, 0], [0, 0, 0]]), [vec![], vec![1, 2]]);
        assert_eq!(of(&[[1, 0, 0], [0, 2, 0], [1, 2, 0]]), [vec![3], vec![]], "one holds all: a second needn't fetch");
        assert_eq!(of(&[[0, 0, 0]]), [vec![], vec![1]]);
    }

    #[test]
    fn what_is_missing_is_told_by_how_much_is_held() {
        let world = world(&[]);
        let five = Thing { byte: 2, bits: 255, least: 5 };
        let of = |memory: &[u8]| holds(&[HERS, five], &world.archive.hoard, &world.archive.hoard.held(memory));
        assert_eq!([of(&[1, 3, 9]), of(&[1, 1, 5]), of(&[1, 2, 4])], [[2, 5], [0, 5], [2, 4]]);
        assert_eq!([lacks(&[HERS, five], &[2, 5]), lacks(&[HERS, five], &[0, 4])], [BTreeSet::new(), BTreeSet::from([HERS, five])]);
    }

    #[test]
    fn vain_tries_lengthen_the_way_for_who_compares_with_them() {
        let mut world = world(&[[1, 0, 1], [1, 0, 9], [0, 2, 0]]);
        dream(&mut world, &[HIS, HERS, Thing { byte: 2, bits: 255, least: 1 }], 3);
        let far = |world: &World| goers(world)[1].values().copied().collect::<Vec<_>>();
        assert_eq!(far(&world), [2, 2, 2], "one passage and one try to win");
        for _ in 0..99 {
            let vain = Tried { held: world.archive.hoard.held(&[1, 0, 1]), came: vec![START], ..Tried::default() };
            world.tried(vain);
        }
        assert_eq!(far(&world), [101, 101, 52], "the third holds no kill of theirs: the one like her came through");
    }

    #[test]
    fn who_stays_around_where_she_won_it_makes_it_no_dearer_for_who_still_needs_it() {
        let mut world = world(&[[1, 0, 0]]);
        dream(&mut world, &[HIS, HERS], 3);
        let mut tries = |times, memory: &[u8], most: &[u8]| for _ in 0..times {
            let [held, most] = [memory, most].map(|bytes| world.archive.hoard.held(bytes));
            world.tried(Tried { held, came: vec![HER_ROOM], most, ..Tried::default() });
            assert_eq!(goers(&world)[1], BTreeMap::from([(1, 2)]), "a passage and a try to win");
        };
        tries(5, &[1, 0, 0], &[1, 2, 0]);
        tries(100, &[1, 2, 0], &[1, 2, 0]);
    }

    #[test]
    fn a_bit_that_counts_as_part_of_an_amount_by_now_goes_on_telling_who_won_it() {
        let mut world = world(&[[1, 0, 0]]);
        dream(&mut world, &[HIS, HERS], 3);
        world.archive.rehoard(Hoard([(0, 1, Kind::Item), (1, 255, Kind::Proven)].map(|(byte, mask, kind)| Entry { byte, mask, kind }).to_vec()), vec![vec![1, 0]]);
        world.bosses.clear();
        world.tried(Tried { held: vec![0, 0], came: vec![HER_ROOM], most: vec![0, 6], ..Tried::default() });
        assert_eq!([(0, 1), (1, 2)].map(|(byte, bits)| world.roads.won_from(To::Won(byte, bits)).collect::<Vec<_>>()), [vec![], vec![3]]);
        (0..1000).for_each(|_| world.roads.tried(3, &Holding::new([((0, 1), 1), ((0, 128), 0), ((1, 2), 2), ((2, 255), 0)])));
        assert_eq!(goers(&world)[1], BTreeMap::from([(1, 2)]));
    }

    #[test]
    fn a_kill_whose_byte_nobody_reads_any_more_tells_no_passages_apart() {
        let mut world = world(&[]);
        dream(&mut world, &[HIS, HERS], 3);
        assert_eq!(tell_apart(&world, &all_took(&[])), BTreeSet::from([(0, 1), (1, 2)]));
        world.archive.rehoard(Hoard(vec![Entry { byte: 0, mask: 1, kind: Kind::Item }]), Vec::new());
        assert_eq!(tell_apart(&world, &all_took(&[])), BTreeSet::from([(0, 1)]));
    }

    #[test]
    fn who_lacks_an_item_that_dreams_took_somewhere_learns_nothing_from_those_who_had_it() {
        let mut world = world(&[[1, 0, 0], [129, 0, 0]]);
        dream(&mut world, &[HIS, HERS], 3);
        for memory in [[1, 0, 0], [129, 0, 0]] {
            for _ in 0..30 {
                let came = if memory[0] == 129 { vec![START, HER_ROOM] } else { vec![START] };
                world.tried(Tried { held: world.archive.hoard.held(&memory), came, ..Tried::default() });
            }
        }
        assert_eq!(goers(&world)[1], BTreeMap::from([(1, 3), (2, 3)]), "no dream took it anywhere");
        let dream_more = |world: &mut World, times| {
            world.dreams.extend(vec![came(STATUES, HER_ROOM, &[Thing { byte: 0, bits: 128, least: 128 }]); times]);
            goers(world)[1].clone()
        };
        assert_eq!(dream_more(&mut world, 2), BTreeMap::from([(1, 3), (2, 3)]), "two may be wrong");
        assert_eq!(dream_more(&mut world, 1), BTreeMap::from([(1, 18), (2, 3)]));
    }

    /// The vain tries of who held it say nothing of it, so she would never learn from her own.
    #[test]
    fn what_is_an_item_or_kill_no_more_tells_nobody_apart() {
        let mut world = world(&[]);
        dream(&mut world, &[HIS, HERS], 3);
        world.dreams.extend(vec![came(START, HER_ROOM, &[HIS]); 3]);
        assert_eq!(tell_apart(&world, &all_took(&[HIS, HERS])), BTreeSet::from([(0, 1), (1, 2)]));
        world.bosses.pop();
        assert_eq!(tell_apart(&world, &all_took(&[HIS, HERS])), BTreeSet::from([(0, 1)]));
    }

    /// As a byte that seemed a supply for a while.
    #[test]
    fn an_end_that_takes_what_counts_no_more_is_asked_anew_until_dreams_come_without_it() {
        let mut world = world(&[[1, 0, 1]]);
        world.archive.played = FxHashMap::from_iter([(START, 5)]);
        world.dreams.push(Dream { room: START, frames: 9, ..Dream::default() });
        let amount = Thing { byte: 2, bits: 255, least: 1 };
        dream(&mut world, &[amount], 10);
        let ends_and_next_asked = |world: &World| (going(world, &|_| 1).len(), to_ask(world, &[START, STATUES], 1)[0]);
        assert_eq!(ends_and_next_asked(&world).0, 1);
        let hoard = world.archive.hoard.clone();
        let without = Hoard(hoard.0.iter().map(|entry| Entry { kind: if entry.byte == 2 { Kind::Supply } else { entry.kind }, ..*entry }).collect());
        world.archive.rehoard(without, vec![vec![1, 0, 0, 1]]);
        assert_eq!(ends_and_next_asked(&world), (0, STATUES));
        let mut again = world.clone();
        again.archive.rehoard(hoard, vec![vec![1, 0, 0, 1]]);
        assert_eq!(ends_and_next_asked(&again).0, 1, "it counts again");
        dream(&mut world, &[HIS], 3);
        assert_eq!(sure_ends(&world).map(|(_, dreamt)| dreamt.takes()).collect::<Vec<_>>(), [[HIS]]);
        assert!(tell_apart(&world, &all_took(&[HIS])).contains(&(HIS.byte, HIS.bits)));
    }

    #[test]
    fn what_was_won_on_the_way_and_nobody_can_be_seen_to_hold_isnt_asked_for() {
        let mut world = world(&[[1, 0, 1]]);
        let (amount, unseen) = (Thing { byte: 2, bits: 255, least: 1 }, Thing { byte: 5, bits: 4, least: 4 });
        world.bosses[0].death.push((5, 4, 4));
        dream(&mut world, &[HIS, unseen, amount], 3);
        let takes = |world: &World| sure_ends(world).map(|(_, dreamt)| dreamt.takes()).collect::<Vec<_>>();
        assert_eq!(takes(&world), [[HIS, amount]]);
        world.roads.came(1, &nothing(), To::Won(2, 255));
        dream(&mut world, &[HIS, unseen, Thing { least: 9, ..amount }], 1);
        let parties: Vec<(bool, bool)> = going(&world, &|_| 1)[0].parties.iter().map(|party| (party.fetches, party.means.lacks.is_empty())).collect();
        assert_eq!(parties, [(false, true), (true, true)], "she goes on as she is, or fills up first");
        world.archive.hoard.0.push(Entry { byte: 5, mask: 4, kind: Kind::Supply });
        assert_eq!(takes(&world), [vec![HIS, amount, unseen]], "it shows now");
    }

    #[test]
    fn what_a_dream_took_is_told_of_when_it_counts_no_more() {
        let mut world = world(&[]);
        let boss = std::mem::take(&mut world.bosses).remove(0);
        world.archive.rehoard(Hoard([(1, 2, Kind::Item), (1, 4, Kind::Item), (2, 255, Kind::Proven)].map(|(byte, mask, kind)| Entry { byte, mask, kind }).to_vec()), Vec::new());
        world.roads.things = BTreeSet::from([(1, 2), (2, 255), (3, 1)]);
        let gone = |next: &[(u32, u8, Kind)]| needed_and_gone(&world, &Hoard(next.iter().map(|&(byte, mask, kind)| Entry { byte, mask, kind }).collect()));
        assert_eq!(gone(&[]), ["1&2", "2&255"], "nobody took 1&4, and 3&1 didn't count before");
        assert_eq!(gone(&[(1, 2, Kind::Supply), (2, 255, Kind::Supply)]), ["1&2"], "a supply in doubt is still on the list");
        assert!(gone(&[(1, 255, Kind::Item), (2, 255, Kind::Proven)]).is_empty(), "the byte is one whole number now");
        world.archive.rehoard(Hoard(vec![Entry { byte: 0, mask: 255, kind: Kind::Proven }]), Vec::new());
        (world.bosses, world.roads.things) = (vec![boss], BTreeSet::from([(0, 1)]));
        assert!(needed_and_gone(&world, &Hoard(Vec::new())).is_empty(), "his mark counts, now that it's no supply");
    }

    #[test]
    fn a_bit_counts_as_part_of_its_byte_too() {
        let mut world = world(&[]);
        world.bosses.clear();
        dream(&mut world, &[Thing { byte: 1, bits: 2, least: 2 }], 3);
        for (mask, kind, ends) in [(255, Kind::Item, 1), (2, Kind::Item, 1), (4, Kind::Item, 0), (2, Kind::Supply, 0)] {
            world.archive.rehoard(Hoard(vec![Entry { byte: 1, mask, kind }]), Vec::new());
            assert_eq!(sure_ends(&world).count(), ends, "{mask} {kind:?}");
        }
    }

    #[test]
    fn what_dreams_showed_of_a_passage_goes_on_being_known_once_somebody_stood_behind_it() {
        const FAR: Point = [20, 20];
        let mut world = world(&[[1, 0, 0]]);
        dream(&mut world, &[HIS], 3);
        world.dreams.iter_mut().for_each(|dream| dream.tries = Some(1));
        world.rooms.insert(BEHIND, 4);
        world.roads.tried(1, &nothing());
        world.dreams.extend(vec![Dream { tries: Some(1), ..came(BEHIND, FAR, &[HIS]) }; 3]);
        assert_eq!(goers(&world)[0], BTreeMap::from([(1, 1 + 1400 + 1400)]), "to the statues, through them and on, though no try but that of who held nothing began there");
        world.dreams.push(Dream { ends: Vec::new(), tries: Some(99), ..world.dreams[0].clone() });
        assert_eq!(goers(&world)[0], BTreeMap::from([(1, 1 + 1400 + 1400)]), "of a room somebody stood in no dream is told any more");
    }

    #[test]
    fn who_goes_on_from_next_door_without_an_item_keeps_nobody_from_fetching() {
        let mut world = world_of(&[([1, 0, 0], STATUES), ([0, 0, 0], START)]);
        world.rooms.remove(&HER_ROOM);
        assert_eq!(ids(goers(&world)), [vec![1], vec![2]], "hers is won nowhere");
    }

    #[test]
    fn so_does_an_amount_that_it_took_to_come_where_an_item_for_the_end_is_won() {
        let mut world = world(&[]);
        let held = |much| Holding::new([((2, 255), much)]);
        for (much, tries, came) in [(1, 300, 0), (3, 30, 30)] {
            (0..tries).for_each(|_| world.roads.tried(0, &held(much)));
            (0..came).for_each(|_| world.roads.came(0, &held(much), To::Room(2)));
        }
        let far = |world: &World| Ways::new(&world.roads, tell_apart(world, &all_took(&[HIS, HERS])), &Passages::new()).find(&LastSteps::from([LastStep::to(2, None)]), &held(3))[&0].price();
        let whatever_she_holds = far(&world);
        world.dreams.extend(vec![came(STATUES, HIS_ROOM, &[Thing { byte: 2, bits: 255, least: 3 }]); 3]);
        assert!(far(&world) < whatever_she_holds);
    }

    #[test]
    fn an_amount_tells_passages_apart_for_the_ends_that_any_dream_took_it_to() {
        let mut world = world(&[]);
        for (much, came) in [(1, 0), (3, 3), (9, 30)] {
            for k in 0..30 {
                world.tried(Tried { held: world.archive.hoard.held(&[0, 0, much]), came: if k < came { vec![START, HER_ROOM] } else { vec![START] }, ..Tried::default() });
            }
        }
        let far = |dreamt: Dreamt| [1, 3, 9].map(|much| {
            let holding = holding(&BTreeSet::from([(2, 255)]), &world.archive.hoard, &world.archive.hoard.held(&[0, 0, much]));
            Ways::new(&world.roads, tell_apart(&world, &dreamt), &Passages::new()).find(&LastSteps::from([LastStep::to(3, None)]), &holding)[&0].price()
        });
        let ([few, some, many], others) = (far(Dreamt { took: vec![vec![HERS], vec![HIS, Thing { byte: 2, bits: 255, least: 4 }]], ..Dreamt::default() }), far(all_took(&[HIS, HERS])));
        assert!(few > some && some > many, "{few} {some} {many}");
        assert!(others.iter().all(|tries| *tries == others[0]), "{others:?}");
    }

    #[test]
    fn who_holds_all_but_knows_no_way_keeps_nobody_at_home() {
        let mut world = world_of(&[([1, 0, 0], START), ([1, 2, 0], HER_ROOM)]);
        assert_eq!(ids(goers(&world)), [vec![], vec![1]]);
        assert_eq!(going(&world, &|_| 1)[0].lost, 1);
        world.roads.tried(3, &nothing());
        world.roads.came(3, &nothing(), To::Room(0));
        assert_eq!(ids(goers(&world)), [vec![2], vec![]]);
    }

    #[test]
    fn who_knows_no_way_is_counted() {
        let mut world = world(&[[1, 0, 0], [1, 0, 1]]);
        dream(&mut world, &[HIS, HERS], 3);
        world.rooms.remove(&HER_ROOM);
        assert!(ids(goers(&world)).iter().all(Vec::is_empty));
        let lost = going(&world.for_who_goes(), &|_| 1).into_iter().map(|going| (going.end, going.lost)).collect();
        assert!(told(&world, &lost)[0].ends_with("; 2 know no way"));
    }

    #[test]
    fn two_dreams_are_not_sure_and_a_room_somebody_stood_in_is_no_end() {
        let mut world = world(&[[1, 0, 0]]);
        dream(&mut world, &[HIS], 2);
        assert!(going(&world, &|_| 1).is_empty());
        dream(&mut world, &[HIS], 1);
        assert_eq!(ids(goers(&world)), [vec![1], vec![]]);
        world.rooms.insert(BEHIND, 4);
        assert!(going(&world, &|_| 1).is_empty() && told(&world, &BTreeMap::new()).is_empty());
    }

    #[test]
    fn all_dreams_there_together_tell_what_the_last_step_costs() {
        let amount = |least| Thing { byte: 2, bits: 255, least };
        let mut world = world(&[]);
        (world.frames, world.dreamt, world.tries) = (15_000, 5_000, 100); // a try of play is 100 frames, one of a dream 1400
        dream(&mut world, &[amount(10)], 1);
        dream(&mut world, &[amount(20)], 1);
        dream(&mut world, &[HIS, amount(12)], 2);
        world.dreams.iter_mut().for_each(|dream| dream.tries = Some(20));
        let vain = |room| Dream { room, tries: Some(40), frames: 999_999, ..Dream::default() };
        world.dreams.extend([vain(STATUES), vain(HIS_ROOM)]);
        world.dreams.push(Dream { tries: Some(120), ..came(STATUES, BEHIND, &[amount(40)]) });
        for (at, dream) in [3, 20, 1, 7, 120].into_iter().zip(world.dreams.iter_mut().filter(|dream| !dream.ends.is_empty())) {
            dream.ends[0].at = at;
        }
        let world = world.for_who_goes();
        let doors = doors(&world, BEHIND, &behind(&world));
        let all: u64 = (3 + 20 + 1 + 7 + 40 + 120) * 1400 / 100;
        assert_eq!(doors.iter().map(Door::price).collect::<Vec<_>>(), [Some(all.div_ceil(5))], "nor what was asked of what happened in the tries, nor the tries after she came, are any part of it");
    }

    /// The statues were asked three times until one came, and more often since.
    #[test]
    fn once_somebody_stands_there_only_what_was_asked_until_the_last_came_counts() {
        let mut world = world(&[]);
        (world.frames, world.tries) = (10_000, 100);
        world.dreams = (0..9).map(|k| Dream { room: if k == 0 { START } else { STATUES }, tries: Some(1), ..if k == 3 { came(STATUES, BEHIND, &[HIS]) } else { Dream::default() } }).collect();
        let price = |world: &World| doors(world, BEHIND, &behind(world))[0].price();
        assert_eq!(price(&world), Some(8 * 1400 / 100), "nobody stands there: all of them");
        world.rooms.insert(BEHIND, 4);
        assert_eq!(price(&world), Some(3 * 1400 / 100));
    }

    #[test]
    fn a_room_takes_what_every_dream_there_took_and_the_least_of_it() {
        let mut world = world(&[[1, 0, 0], [0, 0, 0]]);
        let of_his = |least| [Thing { byte: 2, bits: 255, least }, HIS, HERS];
        dream(&mut world, &of_his(9), 2);
        dream(&mut world, &of_his(4), 1);
        assert_eq!(behind(&world).takes(), [HIS, HERS, Thing { byte: 2, bits: 255, least: 4 }]);
        assert_eq!(ids(goers(&world)), [vec![], vec![1]], "she has his");
        dream(&mut world, &[HERS, Thing { byte: 2, bits: 255, least: 5 }], 1);
        assert_eq!(behind(&world).takes(), [HERS, Thing { byte: 2, bits: 255, least: 4 }], "one did without his");
        assert_eq!(ids(goers(&world)), [vec![], vec![1, 2]]);
    }

    #[test]
    fn an_amount_is_not_needed_because_all_came_with_it() {
        let mut world = world(&[]);
        dream(&mut world, &[], 3);
        let amount = Thing { byte: 2, bits: 255, least: 4 };
        dream(&mut world, &[amount], 5);
        assert_eq!(behind(&world).takes(), [], "nobody asked without it");
    }

    #[test]
    fn the_least_dreamt_room_is_next_by_turns_with_unsure_ends_and_names_in_doubt() {
        let mut world = world(&[]);
        world.archive.played = FxHashMap::from_iter([(START, 5), (HIS_ROOM, 9), (HER_ROOM, 1)]);
        let asked = |world: &World, times| to_ask(world, &[START, HIS_ROOM, HER_ROOM, STATUES], times);
        assert!(asked(&world, 0).is_empty());
        assert_eq!(asked(&world, 9), [HIS_ROOM, START, HER_ROOM, STATUES], "each once a round");
        world.dreams.push(Dream { room: HIS_ROOM, frames: 1, ..Dream::default() });
        assert_eq!(asked(&world, 2), [START, HER_ROOM]);
        dream(&mut world, &[HIS], 1);
        world.dreams.push(Dream { room: STATUES, frames: 9, ..Dream::default() });
        assert_eq!(asked(&world, 3), [STATUES, START, HER_ROOM], "one end is unsure");
        dream(&mut world, &[HIS], 2);
        assert_eq!(asked(&world, 4), [START, HER_ROOM, HIS_ROOM, STATUES], "now it is sure");
        world.dreams.push(Dream { room: STATUES, found: vec![Found { number: Move::down(9), marks: Vec::new(), wins: 7, tries: 7 }], ..Dream::default() });
        assert_eq!(asked(&world, 4), [STATUES, START, HER_ROOM, HIS_ROOM], "a name nobody asked again");
        assert_eq!(to_ask(&world, &[START], 2), [START], "a room where nobody is awake takes nobody's turn");
    }

    #[test]
    fn a_holding_says_how_much_of_each_thing_whatever_its_byte_is_taken_for_and_nothing_of_a_byte_nobody_reads() {
        let things = BTreeSet::from([(0, 4), (1, 255), (2, 1), (3, 2), (3, 8), (4, 255)]);
        let hoard = |kinds: [Kind; 3]| Hoard((0..).zip([(4, kinds[0]), (255, kinds[1]), (255, Kind::Supply), (255, kinds[2])]).map(|(byte, (mask, kind))| Entry { byte, mask, kind }).collect());
        for kinds in [[Kind::Item, Kind::Proven, Kind::Supply], [Kind::Supply, Kind::Supply, Kind::Item]] {
            let of = |held: &[u8]| holding(&things, &hoard(kinds), held);
            assert_eq!(of(&[4, 5, 9, 3]), Holding::new([((0, 4), 4), ((1, 255), 3), ((2, 1), 1), ((3, 2), 2), ((3, 8), 0)]));
            assert_eq!(of(&[0; 4]), Holding::new([((0, 4), 0), ((1, 255), 0), ((2, 1), 0), ((3, 2), 0), ((3, 8), 0)]));
        }
        let by_bits = Hoard([1, 4].map(|mask| Entry { byte: 0, mask, kind: Kind::Item }).to_vec());
        assert_eq!(holding(&BTreeSet::from([(0, 1), (0, 2), (0, 4), (0, 255)]), &by_bits, &[1, 4]), Holding::new([((0, 1), 1), ((0, 4), 4)]), "its other bits nobody reads");
    }

    #[test]
    fn a_kill_is_held_whatever_its_byte_is_taken_for() {
        let hoard = |mask, kind| Hoard(vec![Entry { byte: 0, mask, kind }]);
        assert_eq!([value(&hoard(1, Kind::Supply), &[1], 0), value(&hoard(255, Kind::Supply), &[129], 0), value(&hoard(1, Kind::Item), &[1], 1)], [1, 129, 0]);
    }

    #[test]
    fn every_ring_has_equal_turns() {
        let of = |saves: &[(u64, u64)]| {
            let goer = |beyond| Goer { id: Id(1), place: Place::Scroll { room: START, cell: [0, 0], health: None }, price: Price::from(9 + beyond), tries: 0 };
            turns(saves.iter().map(|&(beyond, weight)| (goer(beyond), weight)).collect()).into_iter().map(|(_, turns)| turns as f64 / (1u64 << 40) as f64).collect::<Vec<_>>()
        };
        let is = |turns: Vec<f64>, right: &[f64]| turns.len() == right.len() && turns.iter().zip(right).all(|(turns, right)| (turns - right).abs() < 1e-6);
        assert!(is(of(&[(0, 9), (4, 100), (3, 5), (7, 300)]), &[1.0 / 3.0, 1.0 / 12.0, 1.0 / 3.0, 0.25]));
        assert!(is(of(&[(0, 1), (9, 3), (1, 1)]), &[0.25, 0.5, 0.25]));
        assert!(of(&[]).is_empty());
    }
}
