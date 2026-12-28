//! Goals, worked backward from an end: a room that dreams came to and nobody stood in (lend.rs). Who holds all it takes goes there; who lacks something goes
//! where that was won. Who lacks more items than another stays, unless she stands next door.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use crate::archive::Save;
use crate::counts::{level, Entry, Held, Hoard, Kind};
use crate::dreams::{Win, A_PIECE};
use crate::lend::{self, End, Thing, A_LOOK};
use crate::lines::Id;
use crate::place::{Place, Point};
use crate::roads::{Far, Holding, LastStep, LastSteps, Passages, To, Ways};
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
        Means { lacks: lacks(takes, &holds(takes, hoard, held)), holding: holding(things, level, hoard, held) }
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
    /// How many came without each doubted thing, and how many with all, at equal odds
    came: BTreeMap<Option<Thing>, usize>,
}

impl Dreamt {
    /// Three dreams: the fewest of which one may be wrong and most are still right.
    pub fn is_sure(&self) -> bool {
        surely(self.took.len()) >= 1.0
    }

    /// Without those that took what counts no more: dreams are lent what counts at the time, and what doesn't today nobody can hold or win.
    fn of_today(&self, today: &BTreeSet<Win>) -> Dreamt {
        let counts = |thing: &Thing| today.iter().any(|&(byte, bits)| byte == thing.byte && bits & thing.bits == thing.bits);
        Dreamt { took: self.took.iter().filter(|took| took.iter().all(counts)).cloned().collect(), ..self.clone() }
    }

    /// What most took, as far as new buttons need it. Before they tell, what enough dreams did without isn't taken: who has none may only need more tries, and
    /// else she would never go.
    pub fn takes(&self) -> Vec<Thing> {
        let did_without = |thing: &Thing| self.took.iter().filter(|took| !took.iter().any(|took| (took.byte, took.bits) == (thing.byte, thing.bits))).count();
        lend::takes(&self.took).into_iter().filter(|thing| self.needs(thing).unwrap_or_else(|| surely(did_without(thing)) < 1.0)).collect()
    }

    /// Whether new buttons come there less than half as often without it; None: not enough came to say, or it was never left out.
    fn needs(&self, thing: &Thing) -> Option<bool> {
        if thing.is_amount() {
            return None;
        }
        let of = |without| self.came.get(&without).copied().unwrap_or(0);
        let (without, with) = (of(Some(*thing)), of(None));
        if 2.0 * surely(without) > with as f64 {
            Some(false)
        } else {
            (2.0 * at_most(without) < surely(with)).then_some(true)
        }
    }

    fn doubted(&self) -> impl Iterator<Item = Thing> + '_ {
        lend::takes(&self.took).into_iter().filter(|thing| self.is_sure() && !thing.is_amount())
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

/// And as many as they may well stand for.
fn at_most(times: usize) -> f64 {
    times as f64 + (times as f64 + 1.0).sqrt()
}

/// came: those of an asking of the room from. doubting: whether that left things out by turns.
pub fn dreamt(ends: &mut Ends, from: Point, came: &[End], doubting: bool) {
    for end in came {
        let dreamt = ends.entry(end.room).or_default();
        dreamt.from.insert(from);
        dreamt.took.push(end.took.clone());
        if doubting {
            *dreamt.came.entry(end.without).or_default() += 1;
        }
    }
}

/// Every room that dreams came to, by those of today.
fn ends(world: &World) -> impl Iterator<Item = (Point, Dreamt)> + '_ {
    let today = what_counts(world);
    world.ends.iter().map(move |(room, dreamt)| (*room, dreamt.of_today(&today)))
}

pub fn taken<'a>(ends: impl IntoIterator<Item = &'a End, IntoIter: 'a>) -> impl Iterator<Item = Win> + 'a {
    ends.into_iter().flat_map(|end| &end.took).map(|thing| (thing.byte, thing.bits))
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
        let came = dreamt.came.iter().map(|(without, times)| format!("{times} without {}", without.as_ref().map_or("any loss".into(), thing))).collect::<Vec<_>>();
        let lost = lost.get(&room).unwrap_or(&0);
        format!("{},{} takes {}, by {} dreams ({}); {lost} know no way", room[0], room[1], dreamt.takes().iter().map(thing).collect::<Vec<_>>().join(" "), dreamt.took.len(), came.join(", "))
    }).collect()
}

/// What a byte of a save's memory held, as far as its entries tell.
fn value(hoard: &Hoard, held: &[u8], byte: usize) -> u8 {
    hoard.0.iter().zip(held).filter(|(entry, _)| entry.byte as usize == byte).fold(0, |value, (_, held)| value | held)
}

/// The bits that a boss's death sets.
fn kills(world: &World) -> BTreeSet<Win> {
    let bits = |&(byte, bits, now): &(usize, u8, u8)| (0..8).map(|bit| 1 << bit).filter(move |bit| bits & now & bit != 0).map(move |bit| (byte, bit));
    let supplies: Vec<usize> = world.archive.hoard.of(Kind::Proven).map(|k| world.archive.hoard.0[k].byte as usize).collect();
    world.bosses.iter().flat_map(|boss| &boss.death).flat_map(bits).filter(|(byte, _)| !supplies.contains(byte)).collect()
}

/// The items, kills and proven supplies of today.
fn what_counts(world: &World) -> BTreeSet<Win> {
    let hoard = &world.archive.hoard;
    let entries = hoard.items().chain(hoard.of(Kind::Proven).map(|k| hoard.0[k]));
    entries.map(|entry| (entry.byte as usize, entry.mask)).chain(kills(world)).collect()
}

/// How much is held of each of these things, whatever its byte is taken for, an amount by this measure. Of a byte that the hoard doesn't tell of, nothing is said.
pub fn holding(things: &BTreeSet<Win>, measure: impl Fn(u8) -> u8, hoard: &Hoard, held: &[u8]) -> Holding {
    let mut told: BTreeMap<usize, (u8, u8)> = BTreeMap::new();
    for (entry, held) in hoard.0.iter().zip(held).filter(|(entry, _)| things.range((entry.byte as usize, 0)..=(entry.byte as usize, 255)).next().is_some()) {
        let (mask, value) = told.entry(entry.byte as usize).or_default();
        (*mask, *value) = (*mask | entry.mask, *value | held);
    }
    Holding::new(things.iter().filter_map(|&(byte, bits)| {
        let (mask, value) = *told.get(&byte)?;
        (mask & bits == bits).then(|| ((byte, bits), if bits == 255 { measure(value) } else { value & bits }))
    }))
}

/// What is won when an entry rises by these bits.
pub fn won(entry: &Entry, bits: u8) -> impl Iterator<Item = To> {
    let (byte, is_amount) = (entry.byte as usize, entry.is_amount());
    let parts = (0..8).map(|bit| 1 << bit).filter(move |bit| !is_amount && bits & bit != 0);
    (is_amount && bits != 0).then_some(255).into_iter().chain(parts).map(move |bits| To::Won(byte, bits))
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
    let bits = items.chain(kills(world)).filter(|&(byte, bits)| value(hoard, &some, byte) & bits != 0).map(|(byte, bits)| Thing { byte, bits, least: bits });
    let amounts = hoard.of(Kind::Proven).filter(|&k| most[k] > 1).map(|k| Thing { byte: hoard.0[k].byte as usize, bits: 255, least: most[k] });
    bits.chain(amounts).collect::<BTreeSet<_>>().into_iter().collect()
}

/// Which rooms to lend in for so many frames, and whether only to look. Looks at all rooms and whole pieces have had equal frames in the end; of the pieces
/// every other one is for a room from which an end was dreamt that isn't sure yet, or not what it takes, the rest for rooms where dreams left a mark. Of each kind those asked least
/// first, then those played longest. awake: the rooms where somebody could begin.
pub fn to_ask(world: &World, awake: &[Point], frames: u64) -> Vec<(Point, bool)> {
    let (mut pieces, mut looks): (FxHashMap<Point, usize>, FxHashMap<Point, usize>) = Default::default();
    world.lendings.iter().for_each(|lending| *if lending.looked { &mut looks } else { &mut pieces }.entry(lending.room).or_default() += 1);
    let least_asked = |rooms: BTreeSet<Point>, asked: &FxHashMap<Point, usize>| {
        let mut rooms: Vec<Point> = rooms.into_iter().filter(|room| awake.contains(room)).collect();
        rooms.sort_by_key(|room| (asked.get(room).copied(), std::cmp::Reverse(world.archive.played.get(room))));
        rooms
    };
    let unsure = least_asked(open_ends(world).filter(|(_, dreamt)| !dreamt.is_sure() || dreamt.doubted().any(|thing| dreamt.needs(&thing).is_none())).flat_map(|(_, dreamt)| dreamt.from).collect(), &pieces);
    let askings = world.lendings.iter().map(|lending| (lending.room, &lending.left)).chain(world.dreams.iter().map(|dream| (dream.room, &dream.left)));
    let marked = least_asked(askings.filter(|(_, marks)| !marks.is_empty()).map(|(room, _)| room).collect(), &pieces);
    let mut to_look = least_asked(world.archive.played.keys().copied().collect(), &looks).into_iter();
    let (mut unsure, mut marked) = (unsure.iter().cycle(), marked.iter().cycle());
    let spent = |looked: bool| world.lendings.iter().filter(|lending| lending.looked == looked).map(|lending| lending.frames).sum::<u64>();
    let (mut looking, mut in_pieces, mut left) = (spent(true), spent(false), frames);
    let mut asked = Vec::new();
    while left > 0 {
        let turns = if asked.len() % 2 == 0 { [&mut unsure, &mut marked] } else { [&mut marked, &mut unsure] };
        let next = if in_pieces > looking { None } else { turns.into_iter().find_map(Iterator::next) };
        let (room, price) = match next {
            Some(room) => { in_pieces += A_PIECE; ((*room, false), A_PIECE) }
            None => { let Some(room) = to_look.next() else { break }; looking += A_LOOK; ((room, true), A_LOOK) }
        };
        asked.push(room);
        left = left.saturating_sub(price);
    }
    asked
}

/// Of these things those that a sure end dreamt from this room may only seem to take.
pub fn doubted(world: &World, room: Point, things: &[Thing]) -> Vec<Thing> {
    let doubted = open_ends(world).filter(|(_, dreamt)| dreamt.from.contains(&room)).flat_map(|(_, dreamt)| dreamt.doubted().collect::<Vec<_>>());
    doubted.filter(|thing| things.contains(thing)).collect::<BTreeSet<_>>().into_iter().collect()
}

/// What tells passages apart: the items and kills that most dreams to some room took, and the amounts that matter for this end: those it takes, and those
/// that most dreams took to come where an item for it is won. By all that saves hold hardly any two tries would compare (which doors she opened is held as well), and the ways
/// would be too many to find.
fn tell_apart(world: &World, takes: &[Thing]) -> BTreeSet<(usize, u8)> {
    let taken = |dreamt: &Dreamt| lend::takes(&dreamt.took);
    let won: BTreeSet<u32> = takes.iter().filter(|thing| !thing.is_amount()).flat_map(|item| where_won(world, item)).collect();
    let on_the_way = ends(world).filter(|(room, _)| world.rooms.get(room).is_some_and(|room| won.contains(room))).flat_map(|(_, dreamt)| taken(&dreamt));
    let amounts = on_the_way.chain(takes.iter().copied()).filter(Thing::is_amount);
    let items = ends(world).filter(|(_, dreamt)| dreamt.is_sure()).flat_map(|(_, dreamt)| taken(&dreamt)).filter(|thing| !thing.is_amount()).map(|thing| (thing.byte, thing.bits));
    let things = amounts.map(|thing| (thing.byte, thing.bits)).chain(items).collect();
    let hoard = &world.archive.hoard;
    holding(&things, level, hoard, &vec![0; hoard.0.len()]).things() // of what the hoard doesn't tell of no try can say anything
}

fn where_won(world: &World, thing: &Thing) -> BTreeSet<u32> {
    numbers(world, world.gained_in(thing).into_keys()).chain(world.roads.won_from(To::Won(thing.byte, thing.bits))).collect()
}

fn numbers<'a>(world: &'a World, rooms: impl IntoIterator<Item = Point> + 'a) -> impl Iterator<Item = u32> + 'a {
    rooms.into_iter().filter_map(|room| world.rooms.get(&room).copied())
}

/// A room where dreams came to an end from.
struct Door<'a> {
    room: u32,
    /// None: nobody stood there yet
    to: Option<u32>,
    /// How many tries of play all dreams there cost
    tries: u64,
    /// What those took who came
    took: Vec<&'a [Thing]>,
}

impl Door<'_> {
    /// How many tries one passage cost, whatever they took; None: none is told of any more.
    fn price(&self) -> Option<u64> {
        (!self.took.is_empty()).then(|| self.tries.div_ceil(self.took.len() as u64))
    }
}

fn are_held<'a>(things: impl Iterator<Item = &'a Thing>, much: &Holding) -> bool {
    Holding::new(things.map(|thing| ((thing.byte, thing.bits), if thing.is_amount() { thing.least } else { thing.bits }))).is_within(much)
}

fn doors<'a>(world: &'a World, end: Point, dreamt: &Dreamt) -> Vec<Door<'a>> {
    let a_try = (world.frames - world.dreamt).div_ceil(world.tries.max(1)).max(1);
    dreamt.from.iter().filter_map(|from| {
        let askings = world.asked_for(end, *from);
        let took = askings.iter().flat_map(|(_, ends)| *ends).filter(|came| came.room == end).map(|came| &came.took[..]).collect();
        let tries = askings.iter().map(|(frames, _)| frames).sum::<u64>().div_ceil(a_try).max(1);
        Some(Door { room: *world.rooms.get(from)?, to: world.rooms.get(&end).copied(), tries, took })
    }).collect()
}

fn through(doors: &[Door]) -> LastSteps {
    doors.iter().map(|door| ((door.room, None), LastStep { in_dreams: door.price(), then: 0 })).collect()
}

/// What to win, and in which rooms, for who holds this much and lacks these of what an end takes: an item; or more of an amount, if a dream took more and no item that
/// she lacks. on: the price of going on as she is. After filling up that is still to come: how much cheaper it gets nobody knows, and it is used up again. All who
/// lack an item have to go on once it is won.
fn winning(world: &World, doors: &[Door], takes: &[Thing], lacked: &BTreeSet<Thing>, much: &Holding, on: &Far) -> LastSteps {
    let took_more = |thing: &Thing| {
        let key = (thing.byte, thing.bits);
        let could_be_hers = |took: &&[Thing]| are_held(took.iter().filter(|thing| !thing.is_amount()), much);
        doors.iter().flat_map(|door| &door.took).copied().filter(could_be_hers).flatten().any(|took| (took.byte, took.bits) == key && took.least > much.much(key))
    };
    // An amount comes last: it is used up on the way to the rest.
    let step = |room, thing: &Thing, then| ((room, Some(To::Won(thing.byte, thing.bits))), LastStep { in_dreams: None, then });
    if lacked.iter().all(Thing::is_amount) {
        let amounts = takes.iter().filter(|thing| thing.is_amount() && (lacked.contains(thing) || took_more(thing)));
        amounts.flat_map(|thing| where_won(world, thing).into_iter().filter_map(move |room| Some(step(room, thing, *on.get(&room)?)))).collect()
    } else {
        lacked.iter().filter(|thing| !thing.is_amount()).flat_map(|item| where_won(world, item).into_iter().map(move |room| step(room, item, 0))).collect()
    }
}

/// Saves that lack and hold the same, by levels.
struct Alike {
    means: Means,
    /// What each of them holds at least, of each amount apart: levels are too coarse for what dreams took
    least: Held,
    saves: Vec<(Id, u32)>,
}

fn alike(world: &World, takes: &[Thing], things: &BTreeSet<(usize, u8)>) -> Vec<Alike> {
    let hoard = &world.archive.hoard;
    let mut all: Vec<Alike> = Vec::new();
    let mut numbers: FxHashMap<Means, usize> = FxHashMap::default();
    let mut number_of: FxHashMap<&[u8], usize> = FxHashMap::default(); // saves are many, what they hold is mostly the same
    for (id, save) in world.archive.with_sleepers() {
        let Some(&room) = save.place.room().and_then(|room| world.rooms.get(&room)) else { continue };
        let number = *number_of.entry(&save.visit.held).or_insert_with_key(|held| {
            let means = Means::of(takes, things, hoard, held);
            let number = *numbers.entry(means.clone()).or_insert_with(|| {
                all.push(Alike { means, least: held.to_vec(), saves: Vec::new() });
                all.len() - 1
            });
            all[number].least.iter_mut().zip(*held).for_each(|(least, held)| *least = (*least).min(*held));
            number
        });
        all[number].saves.push((id, room));
    }
    all
}

/// Those who go for the same with the same, asleep or awake.
pub struct Crowd {
    pub means: Means,
    /// Whether they go to win what they lack first, or more of an amount
    pub fetches: bool,
    /// The price from every room
    pub far: Arc<Far>,
    /// Each with her price: how many tries she is away from the end, or from winning what she lacks
    pub saves: Vec<(Id, u64)>,
}

/// Who goes toward an end, and how many more know no way. Who lacks more items than another who has a way stays, and who lacks any goes on only from next door.
fn crowds(world: &World, doors: &[Door], takes: &[Thing], things: &BTreeSet<(usize, u8)>, ways: &mut Ways) -> (Vec<Crowd>, usize) {
    let mut kinds = alike(world, takes, things);
    kinds.sort_by_key(|alike| alike.means.lacks.len());
    let (mut crowds, mut lost): (Vec<Crowd>, usize) = (Vec::new(), 0);
    for Alike { means, least, saves } in kinds {
        let much = holding(things, |amount| amount, &world.archive.hoard, &least);
        let has_a_way = |crowd: &Crowd| crowd.fetches || crowd.means.lacks_no_item();
        let fetches = means.lacks_no_item() || !crowds.iter().any(|crowd| has_a_way(crowd) && crowd.means.lacks.len() < means.lacks.len() && crowd.means.lacks.is_subset(&means.lacks));
        let go_on: Vec<(Id, u32)> = saves.iter().filter(|(_, room)| means.goes_on(doors.iter().any(|door| door.room == *room))).copied().collect();
        let mut know_no_way = if fetches { saves.clone() } else { Vec::new() };
        let on = if go_on.is_empty() { Arc::default() } else { ways.find(&through(doors), &means.holding) };
        let won = if fetches { ways.find(&winning(world, doors, takes, &means.lacks, &much, &on), &means.holding) } else { Arc::default() };
        for (fetches, saves, far) in [(false, go_on, on), (true, if fetches { saves } else { Vec::new() }, won)] {
            know_no_way.retain(|(_, room)| !far.contains_key(room));
            let saves: Vec<(Id, u64)> = saves.iter().filter_map(|&(id, room)| Some((id, *far.get(&room)?))).collect();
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
    pub price: u64,
    pub tries: u64,
}

impl Goer {
    pub fn of(id: Id, save: &Save, price: u64) -> Self {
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
    let came_there = world.ends.iter().filter(|(room, dreamt)| world.rooms.contains_key(*room) && dreamt.is_sure());
    let passages: Passages = came_there.flat_map(|(room, dreamt)| doors(world, *room, dreamt)).filter_map(|door| Some(((door.room, door.to?), door.price()?))).collect();
    let mut all_ways: BTreeMap<BTreeSet<(usize, u8)>, Ways> = BTreeMap::new(); // ends that take the same amounts share them
    sure_ends(world).map(|(end, dreamt)| {
        let takes = dreamt.takes();
        let things = tell_apart(world, &takes);
        let ways = all_ways.entry(things.clone()).or_insert_with_key(|things| Ways::new(&world.roads, things.clone(), &passages));
        let doors = doors(world, end, &dreamt);
        let (crowds, lost) = crowds(world, &doors, &takes, &things, ways);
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
    let least = saves.iter().map(|(goer, _)| goer.price).min().unwrap_or(0);
    let ring = |goer: &Goer| (goer.price - least).max(1).ilog2();
    let mut rings: BTreeMap<u32, u64> = BTreeMap::new();
    saves.iter().for_each(|(goer, weight)| *rings.entry(ring(goer)).or_default() += weight);
    let turns = |goer: &Goer, weight: u64| (((1u64 << 40) as f64 * weight as f64 / (rings.len() as u64 * rings[&ring(goer)]) as f64) as u64).max(1);
    saves.into_iter().map(|(goer, weight)| { let turns = turns(&goer, weight); (goer, turns) }).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::counts::Entry;
    use crate::dreams::{Boss, Dream};
    use crate::keep::Visit;
    use crate::lend::Lending;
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
        let hoard = vec![entry(0, 1, Kind::Item), entry(0, 128, Kind::Item), entry(1, 2, Kind::Unsure), entry(2, 255, Kind::Proven)];
        world.archive.rehoard(Hoard(hoard), Vec::new());
        world.bosses = vec![Boss { room: HIS_ROOM, health: 9, death: vec![(0, 1, 1)] }, Boss { room: HER_ROOM, health: 9, death: vec![(1, 2, 2)] }];
        world.rooms = FxHashMap::from_iter([(START, 0), (STATUES, 1), (HIS_ROOM, 2), (HER_ROOM, 3)]);
        world.roads.things = all();
        world.roads.tried(0, &nothing());
        [1, 2, 3].into_iter().for_each(|to| world.roads.came(0, &nothing(), To::Room(to)));
        for (id, memory) in (1..).zip(saves) {
            let place = Place::Scroll { room: START, cell: [id as i64, 0], health: None };
            let visit = Visit { held: world.archive.hoard.held(memory), length: 1 };
            world.archive.offer(Id(id), Save { place, visit, parent: Id(0), position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 0, found: 0, ground: Id(id), came_in: None, state: Packed::default() });
        }
        world
    }

    fn dream(world: &mut World, took: &[Thing], times: usize) {
        for _ in 0..times {
            let lending = Lending { room: STATUES, looked: false, doubted: Vec::new(), left: vec![(0, 1, 1)], ends: vec![End { room: BEHIND, took: took.to_vec(), without: None }], frames: 0, seed: 0 };
            dreamt(&mut world.ends, STATUES, &lending.ends, false);
            world.lendings.push(lending);
        }
    }

    /// Each with the price of her way: who goes to the end lacking nothing, and who fetches.
    fn goers(world: &World) -> [BTreeMap<u64, u64>; 2] {
        let parties: Vec<Party> = going(&world.for_who_goes(), &|_| 1).into_iter().flat_map(|going| going.parties).collect();
        [false, true].map(|fetches| parties.iter().filter(|party| party.fetches == fetches).flat_map(|party| &party.turns).map(|(goer, _)| (goer.id.0, goer.price)).collect())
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
        world.gained.entry((2, 255)).or_default().extend([(START, 1), (HIS_ROOM, 1)]);
        let doors = doors(&world, BEHIND, &world.ends[&BEHIND]);
        let steps = |lacked: &[Thing]| winning(&world, &doors, lacked, &lacked.iter().copied().collect(), &Holding::default(), &Far::from_iter([(0, 7)])).into_iter().map(|((room, to), step)| (room, to, step.then)).collect::<Vec<_>>();
        let (his, hers) = ([(1, Some(To::Won(0, 1)), 0), (2, Some(To::Won(0, 1)), 0)], (3, Some(To::Won(1, 2)), 0));
        assert_eq!([steps(&[HIS]), steps(&[HERS]), steps(&[HIS, HERS])], [his.to_vec(), vec![hers], vec![his[0], his[1], hers]], "his was won once by a try from the statues");
        let amount = Thing { byte: 2, bits: 255, least: 4 };
        assert_eq!([steps(&[amount]), steps(&[amount, HIS])], [vec![(0, Some(To::Won(2, 255)), 7)], his.to_vec()], "from his room nobody knows a way on, and she would use the amount up on her way to him");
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
            world.gained.entry((2, 255)).or_default().insert(START, 1);
            ids(goers(&world))
        };
        assert_eq!(of(&[[1, 0, 3], [0, 0, 9]]), [vec![1], vec![1, 2]], "without the item she only fetches");
        assert_eq!(of(&[[1, 0, 3], [1, 2, 4]]), [vec![1, 2], vec![1]], "though another holds enough");
    }

    /// Who stands at the statues with too little: the one place to fill up is the start, and from there she has to come back.
    #[test]
    fn filling_up_costs_the_way_on_from_there_as_well() {
        let mut world = world_of(&[([1, 0, 3], STATUES)]);
        world.ends.clear();
        dream(&mut world, &[HIS, Thing { byte: 2, bits: 255, least: 4 }], 3);
        world.gained.entry((2, 255)).or_default().insert(START, 1);
        world.roads.tried(1, &nothing());
        world.roads.came(1, &nothing(), To::Room(0));
        let [on, fills_up] = goers(&world);
        assert_eq!(fills_up[&1], on[&1] + 3, "back to the start, filled up there, and to the statues again");
    }

    #[test]
    fn who_holds_the_bare_need_fills_up_if_a_dream_she_could_follow_took_more() {
        let amount = |least| Thing { byte: 2, bits: 255, least };
        let of = |took: &[Thing]| {
            let mut world = world(&[[1, 0, 4], [1, 0, 30]]);
            dream(&mut world, &[HIS, amount(4)], 4);
            dream(&mut world, took, 1);
            world.lendings.iter_mut().for_each(|lending| lending.frames = 100);
            world.gained.entry((2, 255)).or_default().insert(START, 1);
            let parties = going(&world.for_who_goes(), &|_| 1).into_iter().flat_map(|going| going.parties);
            parties.map(|party| (party.fetches, party.turns.iter().map(|(goer, _)| goer.id.0).collect::<Vec<_>>())).collect::<Vec<_>>()
        };
        assert_eq!(of(&[HIS, amount(9)]), [(false, vec![1]), (true, vec![1]), (false, vec![2])], "who holds thirty has more than any dream took");
        assert_eq!(of(&[HIS, HERS, amount(9)]), [(false, vec![1]), (false, vec![2])], "more alone wouldn't do");
        assert_eq!(of(&[HIS, amount(4)]), [(false, vec![1]), (false, vec![2])]);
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
        let mut tries = |times, memory: &[u8], won: &[u8]| for _ in 0..times {
            let [held, won] = [memory, won].map(|bytes| world.archive.hoard.held(bytes));
            world.tried(Tried { held, came: vec![HER_ROOM], won, ..Tried::default() });
            assert_eq!(goers(&world)[1], BTreeMap::from([(1, 2)]), "a passage and a try to win");
        };
        tries(5, &[1, 0, 0], &[0, 2, 0]);
        tries(100, &[1, 2, 0], &[0; 3]);
    }

    #[test]
    fn a_bit_that_counts_as_part_of_an_amount_by_now_goes_on_telling_who_won_it() {
        let mut world = world(&[[1, 0, 0]]);
        dream(&mut world, &[HIS, HERS], 3);
        world.archive.rehoard(Hoard([(0, 1, Kind::Item), (1, 255, Kind::Proven)].map(|(byte, mask, kind)| Entry { byte, mask, kind }).to_vec()), vec![vec![1, 0]]);
        world.bosses.clear();
        world.tried(Tried { held: vec![0, 0], came: vec![HER_ROOM], won: vec![0, 6], ..Tried::default() });
        assert_eq!([(0, 1), (1, 2)].map(|(byte, bits)| world.roads.won_from(To::Won(byte, bits)).collect::<Vec<_>>()), [vec![], vec![3]]);
        (0..1000).for_each(|_| world.roads.tried(3, &Holding::new([((0, 1), 1), ((0, 128), 0), ((1, 2), 2), ((2, 255), 0)])));
        assert_eq!(goers(&world)[1], BTreeMap::from([(1, 2)]));
    }

    #[test]
    fn a_kill_whose_byte_nobody_reads_any_more_tells_no_passages_apart() {
        let mut world = world(&[]);
        dream(&mut world, &[HIS, HERS], 3);
        assert_eq!(tell_apart(&world, &[]), BTreeSet::from([(0, 1), (1, 2)]));
        world.archive.rehoard(Hoard(vec![Entry { byte: 0, mask: 1, kind: Kind::Item }]), Vec::new());
        assert_eq!(tell_apart(&world, &[]), BTreeSet::from([(0, 1)]));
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
            let took = vec![Thing { byte: 0, bits: 128, least: 128 }];
            dreamt(&mut world.ends, STATUES, &vec![End { room: HER_ROOM, took, without: None }; times], false);
            goers(world)[1].clone()
        };
        assert_eq!(dream_more(&mut world, 2), BTreeMap::from([(1, 3), (2, 3)]), "two may be wrong");
        assert_eq!(dream_more(&mut world, 1), BTreeMap::from([(1, 18), (2, 3)]));
    }

    /// The vain tries of who held it say nothing of it, so she would never learn from her own.
    #[test]
    fn what_is_an_item_or_kill_no_more_tells_nobody_apart() {
        let mut world = world(&[]);
        dream(&mut world, &[HIS, HERS], 4);
        dream(&mut world, &[HIS], 3);
        assert_eq!(tell_apart(&world, &[HIS, HERS]), BTreeSet::from([(0, 1), (1, 2)]));
        world.bosses.pop();
        assert_eq!(tell_apart(&world, &[HIS, HERS]), BTreeSet::from([(0, 1)]));
    }

    /// As a byte that seemed a supply for a while.
    #[test]
    fn an_end_that_takes_what_counts_no_more_is_asked_anew_until_dreams_come_without_it() {
        let mut world = world(&[[1, 0, 1]]);
        world.archive.played = FxHashMap::from_iter([(START, 5)]);
        world.lendings.push(Lending { room: START, looked: true, doubted: Vec::new(), left: Vec::new(), ends: Vec::new(), frames: 9 * A_LOOK, seed: 0 });
        let amount = Thing { byte: 2, bits: 255, least: 1 };
        dream(&mut world, &[amount], 10);
        let ends_and_next_asked = |world: &World| (going(world, &|_| 1).len(), to_ask(world, &[START, STATUES], 1)[0]);
        assert_eq!(ends_and_next_asked(&world).0, 1);
        let hoard = world.archive.hoard.clone();
        let without = Hoard(hoard.0.iter().map(|entry| Entry { kind: if entry.byte == 2 { Kind::Unsure } else { entry.kind }, ..*entry }).collect());
        world.archive.rehoard(without, vec![vec![1, 0, 0, 1]]);
        assert_eq!(ends_and_next_asked(&world), (0, (STATUES, false)));
        let mut again = world.clone();
        again.archive.rehoard(hoard, vec![vec![1, 0, 0, 1]]);
        assert_eq!(ends_and_next_asked(&again).0, 1, "it counts again");
        dream(&mut world, &[HIS], 3);
        assert_eq!(sure_ends(&world).map(|(_, dreamt)| dreamt.takes()).collect::<Vec<_>>(), [[HIS]]);
        assert!(tell_apart(&world, &[HIS]).contains(&(HIS.byte, HIS.bits)));
    }

    #[test]
    fn a_bit_counts_as_part_of_its_byte_too() {
        let mut world = world(&[]);
        world.bosses.clear();
        dream(&mut world, &[Thing { byte: 1, bits: 2, least: 2 }], 3);
        for (mask, kind, ends) in [(255, Kind::Item, 1), (2, Kind::Item, 1), (4, Kind::Item, 0), (2, Kind::Unsure, 0)] {
            world.archive.rehoard(Hoard(vec![Entry { byte: 1, mask, kind }]), Vec::new());
            assert_eq!(sure_ends(&world).count(), ends, "{mask} {kind:?}");
        }
    }

    #[test]
    fn what_dreams_showed_of_a_passage_goes_on_being_known_once_somebody_stood_behind_it() {
        const FAR: Point = [20, 20];
        let mut world = world(&[[1, 0, 0]]);
        dream(&mut world, &[HIS], 3);
        world.lendings.iter_mut().for_each(|lending| lending.frames = 100);
        world.rooms.insert(BEHIND, 4);
        world.roads.tried(1, &nothing());
        let beyond = vec![End { room: FAR, took: vec![HIS], without: None }; 3];
        dreamt(&mut world.ends, BEHIND, &beyond, false);
        world.lendings.push(Lending { room: BEHIND, ends: beyond, ..world.lendings[0].clone() });
        assert_eq!(goers(&world)[0], BTreeMap::from([(1, 1 + 100 + 34)]), "to the statues, through them and on, though no try but that of who held nothing began there");
        world.lendings.push(Lending { ends: Vec::new(), frames: 9999, ..world.lendings[0].clone() });
        assert_eq!(goers(&world)[0], BTreeMap::from([(1, 1 + 100 + 34)]), "of a room somebody stood in no dream is told any more");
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
        let far = |world: &World| Ways::new(&world.roads, tell_apart(world, &[HIS, HERS]), &Passages::new()).find(&LastSteps::from([((2, None), LastStep::default())]), &held(3))[&0];
        let whatever_she_holds = far(&world);
        dreamt(&mut world.ends, STATUES, &vec![End { room: HIS_ROOM, took: vec![Thing { byte: 2, bits: 255, least: 3 }], without: None }; 3], false);
        assert!(far(&world) < whatever_she_holds);
    }

    #[test]
    fn an_amount_tells_passages_apart_for_the_ends_that_take_it() {
        let mut world = world(&[]);
        for (much, came) in [(1, 0), (3, 3), (9, 30)] {
            for k in 0..30 {
                world.tried(Tried { held: world.archive.hoard.held(&[0, 0, much]), came: if k < came { vec![START, HER_ROOM] } else { vec![START] }, ..Tried::default() });
            }
        }
        let far = |takes: &[Thing]| [1, 3, 9].map(|much| {
            let holding = holding(&BTreeSet::from([(2, 255)]), level, &world.archive.hoard, &world.archive.hoard.held(&[0, 0, much]));
            Ways::new(&world.roads, tell_apart(&world, takes), &Passages::new()).find(&LastSteps::from([((3, None), LastStep::default())]), &holding)[&0]
        });
        let ([few, some, many], others) = (far(&[Thing { byte: 2, bits: 255, least: 4 }]), far(&[HIS, HERS]));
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
    fn what_new_buttons_do_without_is_not_taken() {
        let mut world = world(&[[1, 0, 0], [0, 2, 0]]);
        dream(&mut world, &[HIS, HERS], 2);
        assert!(doubted(&world, STATUES, &[HIS, HERS]).is_empty(), "not sure yet");
        dream(&mut world, &[HIS, HERS], 1);
        assert_eq!([doubted(&world, STATUES, &[HIS, HERS]), doubted(&world, STATUES, &[HIS]), doubted(&world, START, &[HIS])], [vec![HIS, HERS], vec![HIS], vec![]]);
        let mut came = |without, times| {
            for _ in 0..times {
                let ends = vec![End { room: BEHIND, took: vec![HIS, HERS], without }];
                dreamt(&mut world.ends, STATUES, &ends, true);
            }
            let end = &world.ends[&BEHIND];
            (end.takes(), [HIS, HERS].map(|thing| end.needs(&thing)))
        };
        assert_eq!(came(None, 4), (vec![HIS, HERS], [None, None]));
        assert_eq!(came(Some(HERS), 3), (vec![HIS, HERS], [None, None]), "three of four may be luck");
        assert_eq!(came(None, 1), (vec![HIS, HERS], [Some(true), None]));
        assert_eq!(came(Some(HERS), 2), (vec![HIS], [Some(true), Some(false)]));
        assert_eq!(ids(goers(&world)), [vec![1], vec![]], "who lacks only hers has all it takes");
    }

    /// Asked of the statues, for as long as so many tries of play: three came with her kill, his or both and so much of the supply.
    #[test]
    fn all_dreams_there_together_tell_what_the_last_step_costs() {
        let amount = |least| Thing { byte: 2, bits: 255, least };
        let mut world = world(&[]);
        (world.frames, world.dreamt, world.tries) = (15_000, 5_000, 100);
        dream(&mut world, &[amount(10)], 1);
        dream(&mut world, &[amount(20)], 1);
        dream(&mut world, &[HIS, amount(12)], 2);
        world.lendings.iter_mut().for_each(|lending| lending.frames = 20_000);
        let vain = |room| Lending { room, looked: true, doubted: Vec::new(), left: Vec::new(), ends: Vec::new(), frames: 40_000, seed: 0 };
        world.lendings.extend([vain(STATUES), vain(HIS_ROOM)]);
        let ends = vec![End { room: BEHIND, took: vec![amount(40)], without: None }];
        world.dreams.extend([true, false].map(|both| Dream { room: STATUES, both, frames: 120_000, ends: if both { ends.clone() } else { Vec::new() }, ..Dream::default() }));
        dreamt(&mut world.ends, STATUES, &ends, false);
        let world = world.for_who_goes();
        let doors = doors(&world, BEHIND, &world.ends[&BEHIND]);
        let all: u64 = (4 * 20_000 + 40_000 + 120_000) / 100;
        assert_eq!(doors.iter().map(Door::price).collect::<Vec<_>>(), [Some(all.div_ceil(5))]);
    }

    /// The statues were asked three times in each way until one came, and more often since.
    #[test]
    fn what_was_asked_in_vain_in_one_way_counts_though_who_came_was_asked_in_the_other() {
        let ends = vec![End { room: BEHIND, took: vec![HIS], without: None }];
        for came_lent in [true, false] {
            let mut world = world(&[]);
            (world.frames, world.tries) = (10_000, 100);
            world.rooms.insert(BEHIND, 4);
            let came = |lent: bool, k: usize| if lent == came_lent && k == 3 { ends.clone() } else { Vec::new() };
            for k in 0..9 {
                let (room, late) = (if k == 0 { START } else { STATUES }, |lent| if lent == came_lent { 100 } else { 0 });
                world.lendings.push(Lending { room, looked: false, doubted: Vec::new(), left: Vec::new(), ends: came(true, k), frames: 10_000 + late(true), seed: 0 });
                world.dreams.push(Dream { room, both: true, frames: 10_000 + late(false), ends: came(false, k), ..Dream::default() });
            }
            dreamt(&mut world.ends, STATUES, &ends, false);
            assert_eq!(doors(&world, BEHIND, &world.ends[&BEHIND])[0].price(), Some((3 * 10_100 + 3 * 10_000) / 100));
        }
    }

    #[test]
    fn what_three_dreams_did_without_is_not_taken_until_new_buttons_tell() {
        let mut world = world(&[[1, 0, 0], [0, 0, 0]]);
        dream(&mut world, &[HIS, HERS], 4);
        dream(&mut world, &[HERS], 2);
        let takes = |world: &World| world.ends[&BEHIND].takes();
        assert_eq!(takes(&world), [HIS, HERS], "of two one may be wrong");
        assert_eq!(ids(goers(&world)), [vec![], vec![1]], "she has his");
        dream(&mut world, &[HERS], 1);
        assert_eq!(takes(&world), [HERS]);
        assert_eq!(ids(goers(&world)), [vec![], vec![1, 2]]);
        let end = |without| End { room: BEHIND, took: vec![HIS, HERS], without };
        dreamt(&mut world.ends, STATUES, &vec![end(None); 5], true);
        assert_eq!(takes(&world), [HIS, HERS]);
    }

    #[test]
    fn an_amount_is_not_needed_because_all_came_with_it() {
        let mut world = world(&[]);
        dream(&mut world, &[], 3);
        let amount = Thing { byte: 2, bits: 255, least: 4 };
        dreamt(&mut world.ends, STATUES, &vec![End { room: BEHIND, took: vec![amount], without: None }; 5], true);
        assert_eq!(world.ends[&BEHIND].takes(), [], "nobody asked without it");
    }

    #[test]
    fn looks_and_pieces_get_equal_frames_and_unsure_ends_every_other_piece() {
        let mut world = world(&[]);
        world.archive.played = FxHashMap::from_iter([(START, 5), (HIS_ROOM, 9), (HER_ROOM, 1)]);
        let asked = |world: &World, frames| to_ask(world, &[START, HIS_ROOM, HER_ROOM, STATUES], frames);
        assert!(asked(&world, 0).is_empty());
        assert_eq!(asked(&world, 2 * A_LOOK), [(HIS_ROOM, true), (START, true)]);
        let lending = |room, looked, left, frames| Lending { room, looked, doubted: Vec::new(), left: if left { vec![(0, 1, 1)] } else { Vec::new() }, ends: Vec::new(), frames, seed: 0 };
        world.lendings.push(lending(HIS_ROOM, true, false, A_LOOK));
        world.lendings.push(lending(START, true, true, A_LOOK));
        assert_eq!(asked(&world, 1), [(START, false)], "dear as it is, a piece is due");
        world.lendings.push(lending(START, false, true, A_PIECE));
        assert_eq!(asked(&world, 1), [(HER_ROOM, true)]);
        world.lendings.push(lending(HER_ROOM, true, false, 4 * A_PIECE));
        dream(&mut world, &[HIS], 1);
        assert_eq!(asked(&world, 2 * A_PIECE), [(STATUES, false), (START, false)]);
        assert_eq!(to_ask(&world, &[START], A_PIECE), [(START, false)], "a room where nobody is awake takes nobody's turn");
    }

    #[test]
    fn a_mark_is_followed_up_whichever_way_of_dreaming_left_it() {
        let mut world = world(&[]);
        world.archive.played = FxHashMap::from_iter([(START, 5), (HIS_ROOM, 9)]);
        world.lendings.push(Lending { room: START, looked: true, doubted: Vec::new(), left: Vec::new(), ends: Vec::new(), frames: A_LOOK, seed: 0 });
        let asked = |world: &World| to_ask(world, &[START, HIS_ROOM], 1);
        assert_eq!(asked(&world), [(HIS_ROOM, true)]);
        world.dreams.push(Dream { room: START, both: true, left: vec![(0, 1, 1)], ..Dream::default() });
        assert_eq!(asked(&world), [(START, false)]);
    }

    #[test]
    fn a_holding_says_how_much_of_each_thing_whatever_its_byte_is_taken_for_and_nothing_of_a_byte_nobody_reads() {
        let things = BTreeSet::from([(0, 4), (1, 255), (2, 1), (3, 2), (3, 8), (4, 255)]);
        let hoard = |kinds: [Kind; 3]| Hoard((0..).zip([(4, kinds[0]), (255, kinds[1]), (255, Kind::Supply), (255, kinds[2])]).map(|(byte, (mask, kind))| Entry { byte, mask, kind }).collect());
        for kinds in [[Kind::Item, Kind::Proven, Kind::Unsure], [Kind::Unsure, Kind::Supply, Kind::Item]] {
            let of = |held: &[u8]| holding(&things, level, &hoard(kinds), held);
            assert_eq!(of(&[4, 5, 9, 3]), Holding::new([((0, 4), 4), ((1, 255), 3), ((2, 1), 1), ((3, 2), 2), ((3, 8), 0)]));
            assert_eq!(of(&[0; 4]), Holding::new([((0, 4), 0), ((1, 255), 0), ((2, 1), 0), ((3, 2), 0), ((3, 8), 0)]));
        }
        let by_bits = Hoard([1, 4].map(|mask| Entry { byte: 0, mask, kind: Kind::Item }).to_vec());
        assert_eq!(holding(&BTreeSet::from([(0, 1), (0, 2), (0, 4), (0, 255)]), level, &by_bits, &[1, 4]), Holding::new([((0, 1), 1), ((0, 4), 4)]), "its other bits nobody reads");
    }

    #[test]
    fn a_kill_is_held_whatever_its_byte_is_taken_for() {
        let hoard = |mask, kind| Hoard(vec![Entry { byte: 0, mask, kind }]);
        assert_eq!([value(&hoard(1, Kind::Unsure), &[1], 0), value(&hoard(255, Kind::Supply), &[129], 0), value(&hoard(1, Kind::Item), &[1], 1)], [1, 129, 0]);
    }

    #[test]
    fn every_ring_has_equal_turns() {
        let of = |saves: &[(u64, u64)]| {
            let goer = |beyond| Goer { id: Id(1), place: Place::Scroll { room: START, cell: [0, 0], health: None }, price: 9 + beyond, tries: 0 };
            turns(saves.iter().map(|&(beyond, weight)| (goer(beyond), weight)).collect()).into_iter().map(|(_, turns)| turns as f64 / (1u64 << 40) as f64).collect::<Vec<_>>()
        };
        let is = |turns: Vec<f64>, right: &[f64]| turns.len() == right.len() && turns.iter().zip(right).all(|(turns, right)| (turns - right).abs() < 1e-6);
        assert!(is(of(&[(0, 9), (4, 100), (3, 5), (7, 300)]), &[1.0 / 3.0, 1.0 / 12.0, 1.0 / 3.0, 0.25]));
        assert!(is(of(&[(0, 1), (9, 3), (1, 1)]), &[0.25, 0.5, 0.25]));
        assert!(of(&[]).is_empty());
    }
}
